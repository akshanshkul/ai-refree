"""The one interface that every kind of camera sits behind."""
from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Frame:
    camera_id: int
    seq: int
    # Seconds, never decreasing while playing. Video time for a file,
    # time.monotonic() for a live camera.
    t: float
    image: np.ndarray  # BGR, height x width x 3


class SourceError(Exception):
    """The camera or file could not be opened or read."""


class LiveSource(ABC):
    """A camera that delivers frames at its own pace."""

    @abstractmethod
    def open(self) -> None: ...

    @abstractmethod
    def read(self) -> np.ndarray:
        """Block until the next frame. Raise SourceError if the camera is lost."""

    @abstractmethod
    def close(self) -> None: ...
