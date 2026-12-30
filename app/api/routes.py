import asyncio
import shutil
from pathlib import Path

import cv2
import numpy as np
from fastapi import APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import func, select

from app.api.schemas import CameraIn, CameraPatch, EventIn, FinishIn, LabelIn, MatchIn, ReviewIn, TransportIn
from app import labels
from app.cameras.manager import MAX_CAMERAS, check_source
from app.config import settings
from app.db.models import Camera, Clip, Match, Recording
from app.db.session import Session
from app.match.state import EVENT_TYPES
from app.vision.overlay import annotated_jpeg
from app.vision.table import find_table, trained

router = APIRouter(prefix="/api")
VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mts"}


def camera_json(camera: Camera, statuses: dict) -> dict:
    status = statuses.get(camera.id, {"status": "off", "message": ""})
    return {
        "id": camera.id, "name": camera.name, "position": camera.position, "kind": camera.kind,
        "source": camera.source, "enabled": camera.enabled,
        # Marks made before the parts were renamed have to be made again.
        "calibration": camera.calibration if camera.calibration and camera.calibration.keys() == labels.PARTS.keys() else None,
        "go_marks": camera.go_marks, **status,
    }


def all_cameras(app) -> list[dict]:
    statuses = app.state.cameras.statuses()
    with Session() as db:
        return [camera_json(c, statuses) for c in db.scalars(select(Camera).order_by(Camera.id))]


def cameras_changed(app) -> list[dict]:
    cameras = all_cameras(app)
    app.state.hub.send({"type": "cameras", "cameras": cameras})
    return cameras


# ---- general ----

@router.get("/status")
def status(request: Request):
    active = request.app.state.matches.active
    return {
        "event_types": EVENT_TYPES,
        "active_match_id": active.id if active else None,
        "free_gb": round(shutil.disk_usage(settings.data_dir).free / 1e9, 1),
        "show_detection": settings.show_detection,
        "detector": settings.detector,
        "webhook": bool(settings.webhook_url),
        "database": settings.db_url.split(":")[0].split("+")[0],
    }


@router.get("/videos")
def videos():
    """Video files in the videos folder, to pick from."""
    settings.video_dir.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in settings.video_dir.iterdir() if p.suffix.lower() in VIDEO_SUFFIXES)
    return {"folder": str(settings.video_dir), "files": [{"name": p.name, "path": str(p)} for p in files]}


# ---- cameras ----

def get_camera(db, camera_id: int) -> Camera:
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise HTTPException(404, "No such camera")
    return camera


def check_room(db) -> None:
    if db.scalar(select(func.count()).select_from(Camera).where(Camera.enabled)) >= MAX_CAMERAS:
        raise HTTPException(409, f"Up to {MAX_CAMERAS} cameras can be on. Turn one off first")


def check_not_in_match(request: Request, camera_id: int) -> None:
    active = request.app.state.matches.active
    if active and camera_id in active.camera_ids:
        raise HTTPException(409, "This camera is in use. Finish the match first")


@router.get("/cameras")
def list_cameras(request: Request):
    return all_cameras(request.app)


@router.post("/cameras", status_code=201)
def add_camera(request: Request, body: CameraIn):
    try:
        source = check_source(body.kind, body.source)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with Session() as db:
        check_room(db)
        camera = Camera(**{**body.model_dump(), "source": source}, enabled=True, go_marks=[])
        db.add(camera)
        db.commit()
        request.app.state.cameras.start(camera)
        camera_id = camera.id
    return next(c for c in cameras_changed(request.app) if c["id"] == camera_id)


@router.patch("/cameras/{camera_id}")
def change_camera(request: Request, camera_id: int, body: CameraPatch):
    changes = body.model_dump(exclude_unset=True)
    manager = request.app.state.cameras
    with Session() as db:
        camera = get_camera(db, camera_id)
        turn = changes.get("enabled")
        switched = turn is not None and turn != camera.enabled
        if switched:
            if turn:
                check_room(db)
            else:
                check_not_in_match(request, camera_id)
        for key, value in changes.items():
            if value is not None or key == "calibration":
                setattr(camera, key, value)
        db.commit()
        if switched:
            manager.start(camera) if turn else manager.stop(camera_id)
    return next(c for c in cameras_changed(request.app) if c["id"] == camera_id)


@router.delete("/cameras/{camera_id}", status_code=204)
def delete_camera(request: Request, camera_id: int):
    check_not_in_match(request, camera_id)
    with Session() as db:
        camera = get_camera(db, camera_id)
        if db.scalar(select(Recording.id).where(Recording.camera_id == camera_id).limit(1)):
            raise HTTPException(409, "This camera has recorded matches. Turn it off instead")
        request.app.state.cameras.stop(camera_id)
        db.delete(camera)
        db.commit()
    cameras_changed(request.app)


def get_worker(request: Request, camera_id: int):
    worker = request.app.state.cameras.workers.get(camera_id)
    if worker is None:
        raise HTTPException(404, "This camera is off")
    return worker


@router.get("/cameras/{camera_id}/frame.jpg")
def camera_frame(request: Request, camera_id: int, width: int = 0):
    result = get_worker(request, camera_id).jpeg(min(max(width, 0), 3840))
    if result is None:
        raise HTTPException(503, "No picture yet")
    return Response(result[1], media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/cameras/{camera_id}/stream")
async def camera_stream(request: Request, camera_id: int, detect: bool = False):
    get_worker(request, camera_id)
    manager = request.app.state.cameras

    async def frames():
        shown, times = None, 0
        while (worker := manager.workers.get(camera_id)) is not None:
            frame = worker.latest
            times = times + 1 if frame is shown else 1
            shown = frame
            # Browsers show a picture only once the next one arrives. A paused video
            # has no next one, so each picture that stays is sent a second time.
            if frame is not None and times <= 2:
                if detect and settings.show_detection:
                    if times == 1:
                        data = await asyncio.to_thread(annotated_jpeg, frame.image, settings.preview_width)
                else:
                    _, data = await asyncio.to_thread(worker.jpeg, settings.preview_width)
                yield b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(data) + data + b"\r\n"
            await asyncio.sleep(1 / settings.preview_fps)

    return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store"})


@router.post("/transport")
def control_playback(request: Request, body: TransportIn):
    """Play, pause, seek, frame step and speed for video files."""
    manager = request.app.state.cameras
    transport = manager.transport
    active = request.app.state.matches.active
    if body.action in ("seek", "step", "rate") and body.value is None:
        raise HTTPException(422, "This action needs a value")
    if body.action == "play":
        transport.play()
    elif body.action == "pause":
        transport.pause()
    elif body.action == "seek":
        transport.seek(body.value)
    elif body.action == "step":
        manager.step(int(body.value), active.camera_ids[0] if active else None)
    elif body.action == "rate":
        if not 0.1 <= body.value <= 2:
            raise HTTPException(422, "Speed must be between 0.1 and 2")
        transport.set_rate(body.value)
    else:
        transport.seek(0)
    return transport.snapshot()


# ---- matches ----

@router.get("/matches")
def list_matches():
    with Session() as db:
        matches = db.scalars(select(Match).order_by(Match.id.desc()).limit(200))
        return [{
            "id": m.id, "left_name": m.left_name, "right_name": m.right_name, "arm": m.arm,
            "state": m.state, "winner": m.winner, "reason": m.reason, "mode": m.mode,
            "created_at": m.created_at.isoformat() + "Z", "event_count": len(m.events),
            "to_review": sum(not e.reviews for e in m.events),
        } for m in matches]


@router.post("/matches", status_code=201)
def create_match(request: Request, body: MatchIn):
    return request.app.state.matches.create(body.model_dump())


@router.get("/matches/{match_id}")
def get_match(request: Request, match_id: int):
    return request.app.state.matches.snapshot(match_id)


@router.post("/matches/{match_id}/setup")
def setup_match(request: Request, match_id: int):
    return request.app.state.matches.setup(match_id)


@router.post("/matches/{match_id}/ready")
def ready(request: Request, match_id: int):
    return request.app.state.matches.act(match_id, "ready")


@router.post("/matches/{match_id}/go")
def go(request: Request, match_id: int):
    data = request.app.state.matches.act(match_id, "go")
    if data["mode"] == "file":
        cameras_changed(request.app)  # the Go mark was saved with the video
    return data


@router.post("/matches/{match_id}/stop")
def stop(request: Request, match_id: int):
    return request.app.state.matches.act(match_id, "stop")


@router.post("/matches/{match_id}/finish")
def finish(request: Request, match_id: int, body: FinishIn):
    if (body.winner is None) != (body.reason == "no_result"):
        raise HTTPException(422, "Choose a winner, or finish with no result")
    return request.app.state.matches.finish(match_id, body.winner, body.reason)


@router.post("/matches/{match_id}/repeat", status_code=201)
def repeat(request: Request, match_id: int):
    return request.app.state.matches.repeat(match_id)


@router.post("/matches/{match_id}/events", status_code=201)
def mark_event(request: Request, match_id: int, body: EventIn):
    return request.app.state.matches.mark(match_id, body.type, body.side, body.t)


@router.post("/matches/{match_id}/missed-event", status_code=201)
def missed_event(request: Request, match_id: int, body: EventIn):
    return request.app.state.matches.mark(match_id, body.type, body.side, body.t, source="missed")


@router.post("/events/{event_id}/review")
def review_event(request: Request, event_id: int, body: ReviewIn):
    return request.app.state.matches.review(event_id, body.model_dump())


# ---- video ----

def video_response(path: str) -> FileResponse:
    if not path or not Path(path).is_file():
        raise HTTPException(404, "The video file is missing")
    kind = "video/webm" if path.lower().endswith(".webm") else "video/mp4"
    return FileResponse(path, media_type=kind, headers={"Cache-Control": "no-cache"})


@router.get("/clips/{clip_id}/video")
def clip_video(clip_id: int):
    with Session() as db:
        clip = db.get(Clip, clip_id)
    if clip is None or clip.status != "ready":
        raise HTTPException(404, "This clip is not ready")
    return video_response(clip.path)


@router.get("/recordings/{recording_id}/video")
def recording_video(recording_id: int):
    with Session() as db:
        recording = db.get(Recording, recording_id)
    if recording is None or recording.status != "ready":
        raise HTTPException(404, "This recording is not ready")
    return video_response(recording.path)


# ---- table pictures to label ----

@router.get("/images")
def list_images():
    return {**labels.list_images(), "can_suggest": trained()}


@router.get("/images/file/{name:path}")
def image_file(name: str):
    return FileResponse(labels.image_path(name), headers={"Cache-Control": "no-cache"})


@router.get("/images/label/{name:path}")
def get_label(name: str):
    return labels.read_label(name)


@router.get("/images/suggest/{name:path}")
def suggest_label(name: str):
    """What the table finder sees, for the user to correct. A part that it does not find has only None."""
    path = labels.image_path(name)
    if not trained():
        raise HTTPException(409, "The table finder is not trained yet")
    image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise HTTPException(422, "This picture cannot be opened")
    table = find_table(image) or {}
    return {"points": {part: table.get(part) or [None] * count for part, count in labels.PARTS.items()}}


@router.put("/images/label/{name:path}")
def put_label(name: str, body: LabelIn):
    return labels.save_label(name, body.status, body.points)


# ---- live updates ----

async def live_updates(ws: WebSocket, match_id: int | None) -> None:
    await ws.accept()
    app = ws.app
    queue = app.state.hub.join(match_id)

    async def ticks():
        while True:
            await ws.send_json({"type": "tick", "transport": app.state.cameras.transport.snapshot(),
                                "clock": app.state.matches.clock()})
            try:
                message = await asyncio.wait_for(queue.get(), 0.1)
                await ws.send_json(message)
                while not queue.empty():
                    await ws.send_json(queue.get_nowait())
            except asyncio.TimeoutError:
                pass

    async def until_closed():
        while True:
            await ws.receive_text()

    tasks = [asyncio.create_task(ticks()), asyncio.create_task(until_closed())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            if (exc := task.exception()) and not isinstance(exc, (WebSocketDisconnect, RuntimeError)):
                raise exc
    finally:
        for task in tasks:
            task.cancel()
        app.state.hub.leave(queue)


@router.websocket("/live")
async def live_all(ws: WebSocket):
    await live_updates(ws, None)


@router.websocket("/matches/{match_id}/live")
async def live_match(ws: WebSocket, match_id: int):
    await live_updates(ws, match_id)
