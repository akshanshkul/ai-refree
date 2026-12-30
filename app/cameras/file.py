"""Reads a video file frame by frame, with the exact time of every frame."""
from pathlib import Path

import av
import numpy as np

from app.cameras.base import SourceError


class VideoFile:
    def __init__(self, path: str | Path):
        try:
            self.container = av.open(str(path))
            self.stream = self.container.streams.video[0]
        except (av.FFmpegError, OSError, IndexError) as exc:
            raise SourceError(f"Cannot open video: {exc}") from exc
        self.stream.codec_context.thread_type = "AUTO"
        self.time_base = float(self.stream.time_base)
        self.start_pts = self.stream.start_time or 0
        self.fps = float(self.stream.average_rate or 30)
        if self.stream.duration:
            self.duration = self.stream.duration * self.time_base
        elif self.container.duration:
            self.duration = self.container.duration / av.time_base
        else:
            self.duration = 0.0
        self._frames = self.container.decode(self.stream)
        self._pushed_back: av.VideoFrame | None = None

    def time_of(self, frame: av.VideoFrame) -> float:
        return (frame.pts - self.start_pts) * self.time_base

    def next(self) -> av.VideoFrame | None:
        """The next frame, or None at the end of the file."""
        if self._pushed_back is not None:
            frame, self._pushed_back = self._pushed_back, None
            return frame
        while True:
            try:
                frame = next(self._frames)
            except (StopIteration, av.EOFError):
                return None
            except av.FFmpegError as exc:
                raise SourceError(f"Cannot read video: {exc}") from exc
            if frame.pts is not None:
                return frame

    def push_back(self, frame: av.VideoFrame) -> None:
        self._pushed_back = frame

    def seek(self, t: float) -> None:
        """Go to the last key frame at or before t."""
        self._pushed_back = None
        pts = self.start_pts + int(max(t, 0) / self.time_base)
        try:
            self.container.seek(pts, stream=self.stream, backward=True)
        except av.FFmpegError:
            self.container.seek(self.start_pts, stream=self.stream, backward=True)
        self._frames = self.container.decode(self.stream)

    def frame_at(self, t: float, seek: bool = True) -> av.VideoFrame | None:
        """The frame showing at time t. With seek=False, only reads forward."""
        if seek:
            self.seek(t)
        limit = t + 0.5 / self.fps
        last = None
        while (frame := self.next()) is not None:
            if self.time_of(frame) > limit:
                if last is None:
                    return frame
                self.push_back(frame)
                return last
            last = frame
        return last

    @staticmethod
    def image(frame: av.VideoFrame) -> np.ndarray:
        """BGR image, turned upright if the phone recorded it rotated."""
        image = frame.to_ndarray(format="bgr24")
        turns = round(frame.rotation / 90) % 4
        return np.ascontiguousarray(np.rot90(image, turns)) if turns else image

    def close(self) -> None:
        self.container.close()
