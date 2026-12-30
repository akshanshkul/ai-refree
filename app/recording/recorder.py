"""Records one live camera for one match, on its own thread."""
import logging
import queue
import threading
from pathlib import Path

from app.cameras.base import Frame
from app.recording.video_writer import VideoWriter

log = logging.getLogger(__name__)


class Recorder:
    QUEUE_FRAMES = 45

    def __init__(self, path: Path, t0: float, crf: int):
        self.path = path
        self.t0 = t0
        self.start_t: float | None = None  # match time of the first frame
        self.written_t = 0.0  # match time that is safely readable
        self.dropped = 0
        self.failed = ""
        self.closed = threading.Event()
        self._crf = crf
        self._queue: queue.Queue[Frame | None] = queue.Queue(self.QUEUE_FRAMES)
        self._thread = threading.Thread(target=self._run, name=f"recorder-{path.stem}", daemon=True)
        self._thread.start()

    def push(self, frame: Frame) -> None:
        """Called on the camera thread, so it never waits."""
        if self.closed.is_set():
            return
        try:
            self._queue.put_nowait(frame)
        except queue.Full:
            self.dropped += 1

    def close(self) -> None:
        if not self.closed.is_set():
            self._queue.put(None)
            self.closed.wait(15)

    def _run(self) -> None:
        writer = None
        try:
            writer = VideoWriter(self.path, self._crf, live=True)
            while (frame := self._queue.get()) is not None:
                t = frame.t - self.t0
                if self.start_t is None:
                    self.start_t = t
                key_before = writer.last_key
                writer.write(t - self.start_t, frame.image)
                if writer.last_key != key_before:
                    # A new key frame closes the fragment before it.
                    self.written_t = t
        except Exception as exc:
            log.exception("Recording failed")
            self.failed = str(exc) or type(exc).__name__
        finally:
            try:
                if writer:
                    writer.close()
            except Exception as exc:
                self.failed = self.failed or str(exc)
            self.closed.set()
            while not self._queue.empty():  # free the frames, unblock close()
                self._queue.get_nowait()
