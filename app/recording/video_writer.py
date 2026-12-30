"""Writes H.264 MP4 that browsers can play, keeping each frame's real time."""
from fractions import Fraction
from pathlib import Path

import av
import cv2

TIME_BASE = Fraction(1, 90000)
KEY_FRAME_EVERY_S = 1.0


class VideoWriter:
    def __init__(self, path: Path, crf: int, threads: int = 0, live: bool = False):
        path.parent.mkdir(parents=True, exist_ok=True)
        # A fragmented file stays playable if the app or laptop stops
        # suddenly, and can be read while it is still being written.
        flags = "frag_keyframe+empty_moov+default_base_moof" if live else "faststart"
        self.container = av.open(str(path), "w", format="mp4", options={"movflags": flags, "flush_packets": "1"})
        self.crf, self.threads, self.live = crf, threads, live
        self.stream = None
        self.last_pts = -1
        self.last_key = None

    def _open_stream(self, image) -> None:
        h, w = image.shape[:2]
        self.stream = self.container.add_stream("libx264", rate=60)
        codec = self.stream.codec_context
        codec.width, codec.height = w - w % 2, h - h % 2
        codec.pix_fmt = "yuv420p"
        codec.time_base = TIME_BASE
        codec.thread_count = self.threads
        options = {"crf": str(self.crf), "preset": "ultrafast" if self.live else "veryfast"}
        if self.live:
            options["tune"] = "zerolatency"
        codec.options = options

    def write(self, t: float, image) -> None:
        """`t` is in seconds from the start of this file."""
        if self.stream is None:
            self._open_stream(image)
        w, h = self.stream.codec_context.width, self.stream.codec_context.height
        if image.shape[1] - w not in (0, 1) or image.shape[0] - h not in (0, 1):
            image = cv2.resize(image, (w, h))  # the camera came back with another size
        frame = av.VideoFrame.from_ndarray(image[:h, :w], format="bgr24")
        frame.pts = self.last_pts = max(round(t / TIME_BASE), self.last_pts + 1)
        frame.time_base = TIME_BASE
        if self.last_key is None or t - self.last_key >= KEY_FRAME_EVERY_S:
            frame.pict_type = av.video.frame.PictureType.I
            self.last_key = t
        self.container.mux(self.stream.encode(frame))

    def close(self) -> None:
        try:
            if self.stream is not None:
                self.container.mux(self.stream.encode(None))
        finally:
            self.container.close()
