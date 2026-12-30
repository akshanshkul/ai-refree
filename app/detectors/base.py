"""Plug-in point for automatic judging.

To add a detector: subclass Detector, then register it in DETECTORS in
app/detectors/__init__.py and set DETECTOR in .env.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.cameras.base import Frame


@dataclass(frozen=True)
class MatchContext:
    match_id: int
    state: str
    go_t: float | None  # match time of the latest Go


@dataclass(frozen=True)
class Detection:
    type: str  # a key of EVENT_TYPES
    side: str | None  # "left", "right" or None
    t: float  # match time
    confidence: float  # 0 to 1
    # 0 to 1. Below 0.5 the dashboard shows "cannot judge", never a guess.
    visibility: float


class Detector(ABC):
    version: str

    @abstractmethod
    def process(self, frame: Frame, t: float, calibration: dict | None, context: MatchContext) -> list[Detection]:
        """Look at one frame. `t` is the match time of the frame.

        Runs on its own thread. If it is slow it misses frames, and playback
        and recording carry on.
        """
