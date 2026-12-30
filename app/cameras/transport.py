"""Play, pause, seek and speed for video files.

All video files share one transport, so several angles of the same match
stay together.
"""
import threading
import time


class Transport:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._cond = threading.Condition()
        self._anchor_pos = 0.0
        self._anchor_clock = clock()
        self.playing = False
        self.rate = 1.0
        self.duration = 0.0
        # Goes up on every jump, so that readers know to seek.
        self.generation = 0

    def _position(self) -> float:
        if not self.playing:
            return self._anchor_pos
        return self._anchor_pos + (self._clock() - self._anchor_clock) * self.rate

    def _set(self, pos: float) -> None:
        self._anchor_pos = max(0.0, min(pos, self.duration) if self.duration else pos)
        self._anchor_clock = self._clock()

    def position(self) -> float:
        with self._cond:
            return self._position()

    def snapshot(self) -> dict:
        with self._cond:
            pos = self._position()
            return {
                "pos": min(pos, self.duration) if self.duration else pos,
                "playing": self.playing,
                "rate": self.rate,
                "duration": self.duration,
            }

    def play(self) -> None:
        with self._cond:
            if self.playing:
                return
            if self.duration and self._anchor_pos >= self.duration - 0.05:
                self._set(0.0)
                self.generation += 1
            self._anchor_clock = self._clock()
            self.playing = True
            self._cond.notify_all()

    def pause(self) -> None:
        with self._cond:
            self._set(self._position())
            self.playing = False
            self._cond.notify_all()

    def set_rate(self, rate: float) -> None:
        with self._cond:
            self._set(self._position())
            self.rate = rate
            self._cond.notify_all()

    def seek(self, pos: float) -> None:
        with self._cond:
            self._set(pos)
            self.generation += 1
            self._cond.notify_all()

    def hold_back(self, pos: float, generation: int) -> None:
        """Slow down to a reader that cannot keep up, instead of skipping frames."""
        with self._cond:
            if generation == self.generation and pos < self._position():
                self._set(pos)

    def wait(self, timeout: float) -> None:
        with self._cond:
            self._cond.wait(timeout)
