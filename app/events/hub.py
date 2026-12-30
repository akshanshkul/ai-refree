"""Sends live updates to every open dashboard."""
import asyncio


class Hub:
    def __init__(self):
        self._loop: asyncio.AbstractEventLoop | None = None
        self._clients: dict[asyncio.Queue, int | None] = {}

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def join(self, match_id: int | None) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(200)
        self._clients[queue] = match_id
        return queue

    def leave(self, queue: asyncio.Queue) -> None:
        self._clients.pop(queue, None)

    def send(self, message: dict, match_id: int | None = None) -> None:
        """Safe to call from any thread."""
        if self._loop and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._deliver, message, match_id)

    def _deliver(self, message: dict, match_id: int | None) -> None:
        for queue, wanted in list(self._clients.items()):
            if wanted is None or wanted == match_id:
                if not queue.full():  # a stuck browser misses updates
                    queue.put_nowait(message)
