"""Shared by the tests. Kept out of conftest.py, which pytest loads separately."""
import threading
import time

import numpy as np

from app.cameras.base import LiveSource, SourceError

FPS = 25


def numbered_frame(i: int, w=160, h=96) -> np.ndarray:
    """A frame that carries its own number as 10 black or white blocks."""
    img = np.full((h, w, 3), 90, np.uint8)
    for bit in range(10):
        img[16:80, bit * 16:bit * 16 + 16] = 255 if i >> bit & 1 else 0
    return img


def frame_number(img: np.ndarray) -> int:
    return sum(1 << bit for bit in range(10) if img[48, bit * 16 + 8].mean() > 127)


class FakeCamera(LiveSource):
    lost = threading.Event()

    def __init__(self, _source):
        self.i = 0

    def open(self):
        if self.lost.is_set():
            raise SourceError("Camera not found")

    def read(self):
        if self.lost.is_set():
            raise SourceError("Camera stopped sending video")
        time.sleep(1 / FPS)
        self.i += 1
        return numbered_frame(self.i % 1024)

    def close(self):
        pass


def wait_for(check, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if value := check():
            return value
        time.sleep(0.05)
    raise AssertionError("Timed out")
