"""Runs the match: states, referee marks, recordings, clips and results."""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select

from app.cameras.base import Frame
from app.cameras.manager import CameraManager
from app.config import settings
from app.db.models import Camera, Clip, Event, Match, Recording, Review, utcnow
from app.db.session import Session
from app.detectors import DETECTORS
from app.detectors.base import MatchContext
from app.detectors.runner import DetectorRunner
from app.events.hub import Hub
from app.match.state import EVENT_TYPES, NotAllowed, next_state, tally
from app.match.webhook import post_result
from app.recording.clips import ClipJob, ClipWorker, clip_window, make_seekable
from app.recording.recorder import Recorder

log = logging.getLogger(__name__)

GO_LEAD_IN_S = 3.0  # a repeated run starts this long before the saved Go


class NotFound(Exception):
    pass


def iso(value):
    return value.isoformat(timespec="seconds") + "Z" if value else None


def final_label(event: Event) -> dict:
    """What we believe happened, after any review."""
    review = event.reviews[-1] if event.reviews else None
    verdict = review.verdict if review else (None if event.source == "detector" else "correct")
    return {
        "verdict": verdict,
        "reviewed": review is not None,
        "type": (review and review.corrected_type) or event.type,
        "side": (review and review.corrected_side) or event.side,
        "t": review.corrected_t if review and review.corrected_t is not None else event.t,
        "note": review.note if review else "",
    }


def event_json(event: Event) -> dict:
    return {
        "id": event.id, "type": event.type, "side": event.side, "t": event.t,
        "source": event.source, "camera_id": event.camera_id,
        "confidence": event.confidence, "visibility": event.visibility,
        "model_version": event.model_version,
        "label": final_label(event),
        "clips": [
            {"id": c.id, "camera_id": c.camera_id, "status": c.status,
             "start_t": c.start_t, "duration": c.duration}
            for c in event.clips
        ],
    }


def match_json(match: Match) -> dict:
    events = [event_json(e) for e in match.events]
    counted = [e["label"] for e in events if e["label"]["verdict"] == "correct"]
    return {
        "id": match.id, "left_name": match.left_name, "right_name": match.right_name,
        "arm": match.arm, "table_name": match.table_name, "scoreboard_id": match.scoreboard_id,
        "state": match.state, "mode": match.mode, "camera_ids": match.camera_ids,
        "auto_go_t": match.auto_go_t, "go_t": match.go_t,
        "created_at": iso(match.created_at), "started_at": iso(match.started_at),
        "finished_at": iso(match.finished_at),
        "winner": match.winner, "reason": match.reason, "webhook_status": match.webhook_status,
        "events": events, "tally": tally(counted),
        "recordings": [
            {"id": r.id, "camera_id": r.camera_id, "status": r.status,
             "start_t": r.start_t, "dropped_frames": r.dropped_frames}
            for r in match.recordings
        ],
    }


@dataclass
class ActiveMatch:
    id: int
    mode: str
    camera_ids: list[int]
    t0: float  # time.monotonic() at match time 0; 0 for video files
    state: str = "setup"
    go_t: float | None = None
    auto_go_t: float | None = None
    last_event_t: float = 0.0
    recorders: dict[int, Recorder] = field(default_factory=dict)
    detector: DetectorRunner | None = None
    listeners: list = field(default_factory=list)  # (worker, callback)
    previous_t: float | None = None


class MatchService:
    def __init__(self, cameras: CameraManager, hub: Hub):
        self.cameras = cameras
        self.hub = hub
        self.active: ActiveMatch | None = None
        self.clips = ClipWorker(self._clip_done)
        self._lock = threading.RLock()
        self._closing: list[tuple[threading.Timer, ActiveMatch]] = []
        # Work that camera threads ask for, so that they never wait for a lock.
        self._from_cameras = ThreadPoolExecutor(1, "match")
        self._broadcast_lock = threading.Lock()
        self._refreshes = ThreadPoolExecutor(1, "refresh")
        self._webhooks = ThreadPoolExecutor(2, "webhook")

    # ---- start and stop of the app ----

    def start(self) -> None:
        self._recover()
        self.clips.start()

    def stop(self) -> None:
        with self._lock:
            if self.active:
                self._close_recordings(self.active)
                self.active = None
            for timer, active in self._closing:
                timer.cancel()
                self._close_recordings(active)
        self._from_cameras.shutdown(wait=False, cancel_futures=True)
        self._refreshes.shutdown(wait=False, cancel_futures=True)
        self._webhooks.shutdown(wait=False, cancel_futures=True)
        self.clips.stop()

    def _recover(self) -> None:
        """Tidy up after the app was closed or crashed during a match."""
        with Session() as db:
            for match in db.scalars(select(Match).where(Match.state != "finished")):
                match.state = "finished"
                match.reason = "interrupted"
                match.finished_at = utcnow()
            for recording in db.scalars(select(Recording).where(Recording.status == "recording")):
                path = Path(recording.path)
                recording.status = "ready" if path.exists() and path.stat().st_size > 0 else "failed"
            db.commit()
            pending = db.execute(
                select(Clip, Event, Recording)
                .join(Event, Clip.event_id == Event.id)
                .join(Recording, (Recording.match_id == Event.match_id) & (Recording.camera_id == Clip.camera_id))
                .where(Clip.status == "pending")
            ).all()
            for clip, event, recording in pending:
                self._queue_clip(clip, event.t, recording, None)

    # ---- reading ----

    def _get(self, db, match_id: int) -> Match:
        match = db.get(Match, match_id)
        if match is None:
            raise NotFound("No such match")
        return match

    def snapshot(self, match_id: int) -> dict:
        with Session() as db:
            return match_json(self._get(db, match_id))

    def _broadcast(self, match_id: int) -> dict:
        with self._broadcast_lock:  # so that an older reading never arrives last
            data = self.snapshot(match_id)
            self.hub.send({"type": "match", "match": data}, match_id)
        return data

    def _answer(self, match: Match) -> dict:
        """Show a button press at once, from what is already loaded.

        An online database can take a while to read again, so that happens
        afterwards. It picks up anything that changed meanwhile, such as a clip.
        """
        data = match_json(match)
        self.hub.send({"type": "match", "match": data}, match.id)
        self._refreshes.submit(self._broadcast, match.id)
        return data

    def now(self) -> float:
        """Match time right now. For a video, the time of the frame on screen."""
        active = self.active
        if active.mode == "live":
            return time.monotonic() - active.t0
        worker = self.cameras.workers.get(active.camera_ids[0])
        return worker.latest.t if worker and worker.latest else self.cameras.transport.position()

    def _pressed(self, match_id: int) -> float | None:
        active = self.active
        return self.now() if active and active.id == match_id else None

    def clock(self) -> dict | None:
        active = self.active
        if active is None:
            return None
        return {"match_id": active.id, "now": self.now(), "go_t": active.go_t, "state": active.state,
                "recording": {i: {"dropped": r.dropped, "failed": r.failed} for i, r in active.recorders.items()}}

    # ---- match flow ----

    def create(self, data: dict) -> dict:
        fields = dict(data)
        auto_go_t = fields.pop("auto_go_t", None)
        ids = fields["camera_ids"] = list(dict.fromkeys(data["camera_ids"]))
        with Session() as db:
            cameras = [db.get(Camera, i) for i in ids]
            if not cameras or any(c is None or not c.enabled for c in cameras):
                raise NotAllowed("Choose at least one camera that is turned on")
            kinds = {c.kind == "file" for c in cameras}
            if len(kinds) > 1:
                raise NotAllowed("Use either live cameras or video files in one match, not both")
            is_file = kinds.pop()
            match = Match(**fields, mode="file" if is_file else "live",
                          auto_go_t=auto_go_t if is_file else None)
            db.add(match)
            db.commit()
            return match_json(match)

    def setup(self, match_id: int) -> dict:
        """Open the match. Live cameras start recording here."""
        with self._lock:
            if self.active:
                raise NotAllowed("Finish the current match first")
            with Session() as db:
                match = self._get(db, match_id)
                match.state = next_state(match.state, "setup")
                match.started_at = utcnow()
                live = match.mode == "live"
                active = ActiveMatch(match.id, match.mode, match.camera_ids,
                                     t0=time.monotonic() if live else 0.0, auto_go_t=match.auto_go_t)
                calibrations = {}
                for camera_id in match.camera_ids:
                    camera = db.get(Camera, camera_id)
                    calibrations[camera_id] = camera.calibration
                    if live:
                        path = settings.data_dir / "matches" / str(match.id) / f"camera-{camera_id}.mp4"
                        active.recorders[camera_id] = Recorder(path, active.t0, settings.record_crf)
                        db.add(Recording(match_id=match.id, camera_id=camera_id, path=str(path), status="recording"))
                    else:
                        # The video file already is the full recording.
                        db.add(Recording(match_id=match.id, camera_id=camera_id, path=camera.source, status="ready"))
                db.commit()
            if settings.detector in DETECTORS:
                active.detector = DetectorRunner(
                    DETECTORS[settings.detector](), active.t0, calibrations,
                    lambda: MatchContext(active.id, active.state, active.go_t),
                    lambda *args: self._from_cameras.submit(self._detected, active, *args),
                )
            self.active = active
            for i, camera_id in enumerate(active.camera_ids):
                self._listen(active, camera_id, main=i == 0)
            if not live:
                self.cameras.use_as_main(active.camera_ids[0])
            return self._broadcast(match_id)

    def _listen(self, active: ActiveMatch, camera_id: int, main: bool) -> None:
        worker = self.cameras.workers.get(camera_id)
        if worker is None:
            return
        callbacks = []
        if camera_id in active.recorders:
            callbacks.append(active.recorders[camera_id].push)
        if active.detector:
            callbacks.append(active.detector.push)
        if main and active.auto_go_t is not None:
            callbacks.append(lambda frame: self._watch_auto_go(active, frame))
        for callback in callbacks:
            worker.listeners.append(callback)
            active.listeners.append((worker, callback))

    def _watch_auto_go(self, active: ActiveMatch, frame: Frame) -> None:
        previous, active.previous_t = active.previous_t, frame.t
        if (active.state == "ready" and self.cameras.transport.playing
                and previous is not None and previous < active.auto_go_t <= frame.t < previous + 1):
            self._from_cameras.submit(self._auto_go, active)

    def _auto_go(self, active: ActiveMatch) -> None:
        try:
            self.act(active.id, "go", t=active.auto_go_t, save_mark=False)
        except (NotAllowed, NotFound) as exc:
            log.info("Automatic Go skipped: %s", exc)

    def act(self, match_id: int, action: str, t: float | None = None, save_mark: bool = True) -> dict:
        """Ready, Go or Stop."""
        pressed = self._pressed(match_id)  # before anything slow, such as the database
        with self._lock:
            active = self._active(match_id)
            state = next_state(active.state, action)
            with Session() as db:
                match = self._get(db, match_id)
                match.state = state
                if action == "go":
                    go_t = pressed if t is None else t
                    match.go_t = go_t
                    if active.mode == "file" and save_mark:
                        camera = db.get(Camera, active.camera_ids[0])
                        # Pressing Go again near a saved mark replaces it.
                        marks = [m for m in camera.go_marks if abs(m - go_t) > 1.0]
                        camera.go_marks = sorted([*marks, round(go_t, 3)])
                    active.go_t = go_t
                db.commit()
                active.state = state
                return self._answer(match)

    def _active(self, match_id: int) -> ActiveMatch:
        if self.active is None or self.active.id != match_id:
            raise NotAllowed("This match is not open")
        return self.active

    def finish(self, match_id: int, winner: str | None, reason: str) -> dict:
        with self._lock:
            active = self._active(match_id)
            state = next_state(active.state, "finish")
            with Session() as db:
                match = self._get(db, match_id)
                match.state = state
                match.winner, match.reason = winner, reason
                match.finished_at = utcnow()
                match.webhook_status = "sending" if settings.webhook_url else "off"
                db.commit()
            active.state = state
            self.active = None
            if active.detector:
                active.detector.stop()
            if active.mode == "live":
                # Keep recording until the last clip has its full ending.
                wait = active.last_event_t + settings.clip_after_s + 0.2 - (time.monotonic() - active.t0)
                timer = threading.Timer(max(0.0, wait) if active.last_event_t else 0.0,
                                        self._close_recordings, [active])
                timer.daemon = True
                self._closing.append((timer, active))
                timer.start()
            else:
                self._stop_listening(active)
                self.cameras.transport.pause()
            data = self._broadcast(match_id)
        if settings.webhook_url:
            self._webhooks.submit(self._send_result, data)
        return data

    def repeat(self, match_id: int) -> dict:
        """Run the same video again, with Go at the same moment."""
        with Session() as db:
            old = self._get(db, match_id)
            if old.mode != "file" or old.go_t is None:
                raise NotAllowed("Only a match from a video file with a Go can be repeated")
            data = {k: getattr(old, k) for k in
                    ("left_name", "right_name", "arm", "table_name", "camera_ids")}
            data["auto_go_t"] = old.go_t
        with self._lock:
            if self.active:
                raise NotAllowed("Finish the current match first")
            new = self.create(data)
            self.setup(new["id"])
            transport = self.cameras.transport
            transport.pause()
            transport.seek(data["auto_go_t"] - GO_LEAD_IN_S)
            result = self.act(new["id"], "ready")
            transport.play()
            return result

    def _stop_listening(self, active: ActiveMatch) -> None:
        for worker, callback in active.listeners:
            if callback in worker.listeners:
                worker.listeners.remove(callback)
        active.listeners.clear()

    def _close_recordings(self, active: ActiveMatch) -> None:
        self._stop_listening(active)
        for recorder in active.recorders.values():
            recorder.close()
        for camera_id, recorder in active.recorders.items():
            usable = recorder.start_t is not None
            with Session() as db:
                recording = db.scalars(select(Recording).where(
                    Recording.match_id == active.id, Recording.camera_id == camera_id)).one()
                recording.status = "ready" if usable else "failed"
                recording.start_t = recorder.start_t or 0.0
                recording.dropped_frames = recorder.dropped
                db.commit()
            if usable:
                self.clips.add(lambda path=recorder.path: make_seekable(path))
        self._closing = [c for c in self._closing if c[1] is not active]
        self._broadcast(active.id)

    def _send_result(self, data: dict) -> None:
        payload = {k: data[k] for k in (
            "id", "scoreboard_id", "table_name", "left_name", "right_name", "arm",
            "winner", "reason", "started_at", "finished_at", "tally")}
        ok = post_result(settings.webhook_url, payload)
        with Session() as db:
            self._get(db, data["id"]).webhook_status = "sent" if ok else "failed"
            db.commit()
        self._broadcast(data["id"])

    # ---- events ----

    def mark(self, match_id: int, type: str, side: str | None, t: float | None = None,
             source: str = "referee", **detector_fields) -> dict:
        if type not in EVENT_TYPES:
            raise NotAllowed("Unknown event type")
        if t is None:
            t = self._pressed(match_id)  # before anything slow, such as the database
        with self._lock:
            active = self.active if self.active and self.active.id == match_id else None
            # Looked up before the database, so a recording that closes just now is not misread.
            recorders = self._recorders(match_id)
            with Session() as db:
                match = self._get(db, match_id)
                if active is None and (match.state != "finished" or t is None):
                    raise NotAllowed("This match is not open. Give the time of the event to add it afterwards")
                if active and match.state == "setup":
                    raise NotAllowed("Press Ready before marking events")
                if active and type == "pin" and source == "referee" and match.state == "ready":
                    raise NotAllowed("A pin needs a Go first")
                jobs = [(Clip(camera_id=r.camera_id, status="pending", start_t=0.0, duration=0.0), r)
                        for r in match.recordings]
                event = Event(type=type, side=side, t=t, source=source, clips=[c for c, _ in jobs], reviews=[],
                              **{"confidence": None, "visibility": None, "model_version": None, "camera_id": None,
                                 **detector_fields})
                match.events.append(event)
                match.events.sort(key=lambda e: e.t)
                stops = active and type == "pin" and source == "referee" and active.state == "live"
                if stops:
                    match.state = next_state(active.state, "stop")
                db.commit()
                for clip, recording in jobs:
                    self._queue_clip(clip, t, recording, recorders.get(recording.camera_id))
                if active:
                    active.last_event_t = max(active.last_event_t, t)
                    active.state = match.state
                return self._answer(match)

    def _recorders(self, match_id: int) -> dict[int, Recorder]:
        """The recorders that are still writing, by camera."""
        for active in [self.active, *(a for _, a in self._closing)]:
            if active and active.id == match_id:
                return active.recorders
        return {}

    def _queue_clip(self, clip: Clip, event_t: float, recording: Recording, recorder: Recorder | None) -> None:
        start, end = clip_window(event_t, settings.clip_before_s, settings.clip_after_s)
        target = settings.data_dir / "matches" / str(recording.match_id) / f"clip-{clip.id}.mp4"
        self.clips.add(ClipJob(clip.id, Path(recording.path), target, start, end,
                               source_start_t=recording.start_t, recorder=recorder))

    def _clip_done(self, clip_id: int, status: str, start_t: float, duration: float) -> None:
        with Session() as db:
            clip = db.get(Clip, clip_id)
            if clip is None:
                return
            event = db.get(Event, clip.event_id)
            clip.status, clip.start_t, clip.duration = status, start_t, duration
            clip.path = str(settings.data_dir / "matches" / str(event.match_id) / f"clip-{clip_id}.mp4")
            db.commit()
            match_id = event.match_id
        self._broadcast(match_id)

    def _detected(self, active: ActiveMatch, detection, camera_id: int, version: str) -> None:
        if self.active is not active:
            return
        self.mark(active.id, detection.type, detection.side, detection.t, source="detector",
                  camera_id=camera_id, confidence=detection.confidence,
                  visibility=detection.visibility, model_version=version)

    def review(self, event_id: int, data: dict) -> dict:
        with Session() as db:
            event = db.get(Event, event_id)
            if event is None:
                raise NotFound("No such event")
            db.add(Review(event_id=event_id, **data))
            db.commit()
            match_id = event.match_id
        return self._broadcast(match_id)
