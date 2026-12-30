"""USB and network cameras, through OpenCV. All OS differences live here."""
import sys

import cv2
import numpy as np

from app.cameras.base import LiveSource, SourceError
from app.config import settings


def usb_backends() -> list[int]:
    if sys.platform == "win32":
        return [cv2.CAP_DSHOW, cv2.CAP_MSMF]
    if sys.platform.startswith("linux"):
        return [cv2.CAP_V4L2]
    return [cv2.CAP_ANY]


class OpenCVSource(LiveSource):
    def __init__(self, source: str):
        self.source = source
        self.cap: cv2.VideoCapture | None = None

    def _candidates(self):
        raise NotImplementedError

    def open(self) -> None:
        for cap in self._candidates():
            if cap.isOpened() and cap.read()[0]:
                self.cap = cap
                return
            cap.release()
        raise SourceError("Camera not found or not sending video")

    def read(self) -> np.ndarray:
        ok, image = self.cap.read()
        if not ok or image is None:
            raise SourceError("Camera stopped sending video")
        return image

    def close(self) -> None:
        if self.cap is not None:
            self.cap.release()
            self.cap = None


class UsbSource(OpenCVSource):
    """`source` is the camera number: 0 is the first camera, 1 the second."""

    def _candidates(self):
        for backend in usb_backends():
            cap = cv2.VideoCapture(int(self.source), backend)
            # Most USB cameras reach 1080p60 only with MJPEG.
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, settings.camera_width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, settings.camera_height)
            cap.set(cv2.CAP_PROP_FPS, settings.camera_fps)
            yield cap


class NetworkSource(OpenCVSource):
    """`source` is an rtsp:// or http:// address."""

    def _candidates(self):
        yield cv2.VideoCapture(
            self.source,
            cv2.CAP_FFMPEG,
            [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000],
        )
