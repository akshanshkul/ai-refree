"""One thread per camera. It reads frames and hands them to its listeners."""
import logging
import threading
import time
from typing import Callable

import cv2

from app.cameras.base import Frame, LiveSource, SourceError
from app.cameras.file import VideoFile
from app.cameras.transport import Transport

log = logging.getLogger(__name__)


class Worker:
    def __init__(self, camera_id: int, on_status: Callable[[int], None]):
        self.camera_id = camera_id
        self.status = "starting"  # starting, ok, lost
        self.message = ""
        self.latest: Frame | None = None
        self.listeners: list[Callable[[Frame], None]] = []
        self._on_status = on_status
        self._seq = 0
        self._stop = threading.Event()
        self._jpeg_lock = threading.Lock()
        self._jpeg: tuple[int, int, bytes] | None = None
        self._thread = threading.Thread(target=self._run, name=f"camera-{camera_id}", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=8)

    def _run(self) -> None:
        raise NotImplementedError

    def _set_status(self, status: str, message: str = "") -> None:
        if (status, message) != (self.status, self.message):
            self.status, self.message = status, message
            try:
                self._on_status(self.camera_id)
            except Exception:
                # For example the database is away. The camera must go on.
                log.exception("Could not report the camera status")

    def _publish(self, t: float, image) -> None:
        self._seq += 1
        frame = Frame(self.camera_id, self._seq, t, image)
        self.latest = frame
        for listener in list(self.listeners):
            try:
                listener(frame)
            except Exception:
                # One failing listener must not stop the camera.
                log.exception("Frame listener failed")

    def jpeg(self, width: int = 0) -> tuple[int, bytes] | None:
        """The latest frame as JPEG. width=0 keeps the full size."""
        frame = self.latest
        if frame is None:
            return None
        with self._jpeg_lock:
            if self._jpeg and self._jpeg[:2] == (frame.seq, width):
                return frame.seq, self._jpeg[2]
            image = frame.image
            h, w = image.shape[:2]
            if 0 < width < w:
                image = cv2.resize(image, (width, round(h * width / w)), interpolation=cv2.INTER_AREA)
            data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
            self._jpeg = (frame.seq, width, data)
            return frame.seq, data


class LiveWorker(Worker):
    RETRY_S = (1, 2, 5)

    def __init__(self, camera_id, on_status, source: LiveSource):
        super().__init__(camera_id, on_status)
        self.source = source

    def _run(self) -> None:
        failures = 0
        while not self._stop.is_set():
            try:
                self.source.open()
                while not self._stop.is_set():
                    image = self.source.read()
                    t = time.monotonic()
                    failures = 0
                    self._set_status("ok")
                    self._publish(t, image)
            except Exception as exc:
                if not isinstance(exc, SourceError):
                    log.exception("Camera %s failed", self.camera_id)
                self._set_status("lost", str(exc))
                self._stop.wait(self.RETRY_S[min(failures, len(self.RETRY_S) - 1)])
                failures += 1
            finally:
                self.source.close()


class FileWorker(Worker):
    # How far playback may run ahead of decoding before it is slowed down.
    MAX_LAG_S = 0.25

    def __init__(self, camera_id, on_status, path: str, transport: Transport):
        super().__init__(camera_id, on_status)
        self.path = path
        self.transport = transport
        self.duration = 0.0
        self.fps = 30.0
        self.opened = threading.Event()

    def _run(self) -> None:
        video = None
        try:
            video = VideoFile(self.path)
            self.duration, self.fps = video.duration, video.fps
            self.opened.set()
            self._play(video)
        except Exception as exc:
            if not isinstance(exc, SourceError):
                log.exception("Video of camera %s failed", self.camera_id)
            self._set_status("lost", str(exc))
        finally:
            self.opened.set()
            if video:
                video.close()

    def _play(self, video: VideoFile) -> None:
        transport = self.transport
        generation = -1
        shown_t = None
        while not self._stop.is_set():
            if generation != transport.generation:
                generation = transport.generation
                pos = transport.position()
                near = shown_t is not None and 0 < pos - shown_t < 1.0
                frame = video.frame_at(pos, seek=not near)
                if frame is None and near:
                    frame = video.frame_at(pos)
                if frame is not None:
                    shown_t = video.time_of(frame)
                    self._publish(shown_t, video.image(frame))
                self._set_status("ok")
                continue
            if not transport.playing:
                transport.wait(0.1)
                continue
            frame = video.next()
            if frame is None:
                if transport.position() >= min(transport.duration, self.duration) - 0.5:
                    if self.duration >= transport.duration - 0.5:
                        transport.pause()
                    else:
                        transport.wait(0.1)  # a shorter angle of the same match
                else:
                    transport.wait(0.05)
                continue
            t = video.time_of(frame)
            while transport.playing and generation == transport.generation and not self._stop.is_set():
                ahead = t - transport.position()
                if ahead <= 0:
                    break
                transport.wait(min(ahead / transport.rate, 0.1))
            if not transport.playing or generation != transport.generation:
                video.push_back(frame)
                continue
            if transport.position() - t > self.MAX_LAG_S:
                transport.hold_back(t, generation)
            shown_t = t
            self._publish(t, video.image(frame))
