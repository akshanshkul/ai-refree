"""Starts and stops cameras to match what is enabled in the database."""
import threading
from pathlib import Path
from typing import Callable

from sqlalchemy import select

from app.cameras.live import NetworkSource, UsbSource
from app.cameras.transport import Transport
from app.cameras.workers import FileWorker, LiveWorker, Worker
from app.db.models import Camera
from app.db.session import Session

MAX_CAMERAS = 4
LIVE_SOURCES = {"usb": UsbSource, "network": NetworkSource}


class CameraManager:
    def __init__(self, on_status: Callable[[], None]):
        self.transport = Transport()
        self.workers: dict[int, Worker] = {}
        self._on_status = on_status
        self._lock = threading.RLock()

    def start_enabled(self) -> None:
        with Session() as db:
            for camera in db.scalars(select(Camera).where(Camera.enabled)):
                self.start(camera)

    def start(self, camera: Camera) -> None:
        with self._lock:
            self.stop(camera.id)
            notify = lambda _id: self._on_status()  # noqa: E731
            if camera.kind == "file":
                worker = FileWorker(camera.id, notify, camera.source, self.transport)
            else:
                worker = LiveWorker(camera.id, notify, LIVE_SOURCES[camera.kind](camera.source))
            self.workers[camera.id] = worker
            worker.start()
            if isinstance(worker, FileWorker):
                worker.opened.wait(5)
                self._update_duration()

    def stop(self, camera_id: int) -> None:
        with self._lock:
            worker = self.workers.pop(camera_id, None)
            if worker:
                worker.stop()
                self._update_duration()

    def stop_all(self) -> None:
        for camera_id in list(self.workers):
            self.stop(camera_id)

    def _update_duration(self, main_id: int | None = None) -> None:
        files = {i: w.duration for i, w in self.workers.items() if isinstance(w, FileWorker)}
        self.transport.duration = files.get(main_id) or max(files.values(), default=0.0)

    def use_as_main(self, camera_id: int) -> None:
        """The main video decides how long playback runs."""
        self._update_duration(camera_id)

    def step(self, frames: int, camera_id: int | None = None) -> None:
        worker = self.workers.get(camera_id) or next(
            (w for w in self.workers.values() if isinstance(w, FileWorker)), None)
        fps = worker.fps if isinstance(worker, FileWorker) else 30.0
        self.transport.pause()
        base = self.transport.position()
        if worker and worker.latest and abs(worker.latest.t - base) < 1.5 / fps:
            base = worker.latest.t
        self.transport.seek(base + frames / fps)

    def statuses(self) -> dict[int, dict]:
        return {i: {"status": w.status, "message": w.message} for i, w in list(self.workers.items())}


def check_source(kind: str, source: str) -> str:
    """Return a cleaned source, or raise ValueError with a message for the user."""
    source = source.strip().strip('"')
    if kind == "usb":
        if not source.isdigit():
            raise ValueError("A USB camera needs a number: 0 for the first camera, 1 for the second")
    elif kind == "network":
        if not source.lower().startswith(("rtsp://", "rtsps://", "http://", "https://")):
            raise ValueError("A network camera address starts with rtsp:// or http://")
    else:
        path = Path(source)
        if not path.is_file():
            raise ValueError(f"No video file at {source}")
        source = str(path.resolve())
    return source
