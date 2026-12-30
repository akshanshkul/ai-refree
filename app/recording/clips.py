"""Cuts event clips, one at a time, on a background thread."""
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import av

from app.cameras.base import SourceError
from app.cameras.file import VideoFile
from app.recording.recorder import Recorder
from app.recording.video_writer import VideoWriter

log = logging.getLogger(__name__)


def clip_window(event_t: float, before: float, after: float) -> tuple[float, float]:
    """Start and end of the clip around an event, in match time."""
    return max(0.0, event_t - before), event_t + after


def cut_clip(source: Path | str, target: Path, start: float, end: float) -> tuple[float, float]:
    """Copy start..end of `source` into a new file.

    Times are in seconds of the source file. Returns the real start and the
    duration, which can be shorter than asked if the video begins late or ends early.
    """
    video = VideoFile(source)
    writer = None
    try:
        frame = video.frame_at(start)
        if frame is not None and video.time_of(frame) < start - 1.5 / video.fps:
            frame = video.next()  # start is in a gap, or after the end
        first = last = None
        while frame is not None and (t := video.time_of(frame)) <= end:
            if first is None:
                first = t
                writer = VideoWriter(target, crf=20, threads=2)
            writer.write(t - first, video.image(frame))
            last = t
            frame = video.next()
        if first is None:
            raise SourceError("There is no video at the time of this event")
        return first, last - first + 1 / video.fps
    finally:
        if writer:
            writer.close()
        video.close()


def make_seekable(path: Path) -> None:
    """Rewrite a finished recording as a normal MP4, without re-encoding."""
    temp = path.with_suffix(".tmp.mp4")
    with av.open(str(path)) as src, av.open(str(temp), "w", options={"movflags": "faststart"}) as dst:
        in_stream = src.streams.video[0]
        out_stream = dst.add_stream_from_template(in_stream)
        for packet in src.demux(in_stream):
            if packet.dts is not None:
                packet.stream = out_stream
                dst.mux(packet)
    os.replace(temp, path)


@dataclass
class ClipJob:
    clip_id: int
    source: Path
    target: Path
    start: float  # match time
    end: float
    source_start_t: float = 0.0  # match time at which the source begins
    recorder: Recorder | None = None  # set while the source is still being recorded
    created: float = field(default_factory=time.monotonic)

    def ready(self) -> bool:
        if self.recorder is None or self.recorder.closed.is_set() or self.recorder.written_t >= self.end:
            return True
        # The camera was lost: use what was recorded.
        return time.monotonic() - self.created > (self.end - self.start) + 15


class ClipWorker:
    def __init__(self, on_done: Callable[[int, str, float, float], None]):
        """on_done(clip_id, status, start_t, duration)"""
        self._on_done = on_done
        self._jobs: list[ClipJob | Callable[[], None]] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="clips", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=20)

    def add(self, job: ClipJob | Callable[[], None]) -> None:
        with self._lock:
            self._jobs.append(job)

    def _next(self):
        with self._lock:
            for i, job in enumerate(self._jobs):
                if not isinstance(job, ClipJob) or job.ready():
                    return self._jobs.pop(i)
        return None

    def _run(self) -> None:
        while not self._stop.is_set():
            job = self._next()
            if job is None:
                self._stop.wait(0.1)
                continue
            try:
                if isinstance(job, ClipJob):
                    self._cut(job)
                else:
                    job()
            except Exception:
                log.exception("Background job failed")

    def _cut(self, job: ClipJob) -> None:
        offset = job.source_start_t
        if job.recorder is not None:
            offset = job.recorder.start_t or 0.0
        try:
            start, duration = cut_clip(job.source, job.target, job.start - offset, job.end - offset)
        except Exception as exc:
            log.warning("Clip %s failed: %s", job.clip_id, exc)
            self._on_done(job.clip_id, "failed", job.start, 0.0)
        else:
            self._on_done(job.clip_id, "ready", start + offset, duration)
