"""Feeds frames to the detector without ever slowing down the cameras."""
import logging
import threading
from typing import Callable

from app.cameras.base import Frame
from app.detectors.base import Detection, Detector, MatchContext

log = logging.getLogger(__name__)


class DetectorRunner:
    def __init__(
        self,
        detector: Detector,
        t0: float,
        calibrations: dict[int, dict | None],
        context: Callable[[], MatchContext],
        on_detection: Callable[[Detection, int, str], None],
    ):
        self._detector = detector
        self._t0 = t0
        self._calibrations = calibrations
        self._context = context
        self._on_detection = on_detection
        self._latest: dict[int, Frame] = {}
        self._cond = threading.Condition()
        self._stopped = False
        self._thread = threading.Thread(target=self._run, name="detector", daemon=True)
        self._thread.start()

    def push(self, frame: Frame) -> None:
        with self._cond:
            self._latest[frame.camera_id] = frame  # an unread older frame is dropped
            self._cond.notify()

    def stop(self) -> None:
        with self._cond:
            self._stopped = True
            self._cond.notify()

    def _run(self) -> None:
        while True:
            with self._cond:
                while not self._latest and not self._stopped:
                    self._cond.wait()
                if self._stopped:
                    return
                frames, self._latest = self._latest, {}
            for camera_id, frame in frames.items():
                try:
                    found = self._detector.process(
                        frame, frame.t - self._t0, self._calibrations.get(camera_id), self._context())
                    for detection in found:
                        self._on_detection(detection, camera_id, self._detector.version)
                except Exception:
                    log.exception("Detector failed on a frame")
