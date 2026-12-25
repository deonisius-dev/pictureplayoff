"""A line for a service that takes only so many requests at once.

One ElevenLabs account makes only so many things at once (its plan's concurrency): a request past that is refused
(429 ``concurrent_limit_exceeded``). Everything the game asks of it goes through one ``RequestQueue``
(``ProviderRegistry.audio``): the AI players' lines read aloud, the voices it designs or clones, and the pictures'
music, in every game and on the AI characters page. A request waits for its turn, and when a turn comes free the
most urgent one waiting gets it: a line read aloud first (a room is waiting to hear it, and it takes a second or
two), then a voice being made, then music (the game goes on while it's composed). Requests of the same kind go in
the order they came.
"""

from __future__ import annotations

import asyncio
import heapq
import itertools
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

# What a request is, most urgent first.
SPEECH = 0  # an AI player's line, or a character's sample, read aloud
VOICE = 1  # a voice designed, or cloned from a recording
MUSIC = 2  # a picture's music


class RequestQueue:
    """At most ``limit`` requests at a time, the most urgent waiting one next. Only for the event loop's own tasks."""

    def __init__(self, limit: int):
        self.limit = max(1, int(limit))
        self.busy = 0  # requests running now
        self._waiting: list[tuple[int, int, asyncio.Future[None]]] = []  # (priority, arrival, its turn)
        self._arrivals = itertools.count()

    @property
    def waiting(self) -> int:
        return sum(1 for _priority, _arrival, turn in self._waiting if not turn.done())

    @asynccontextmanager
    async def turn(self, priority: int) -> AsyncIterator[None]:
        """Wait for a turn (``priority``: ``SPEECH``, ``VOICE`` or ``MUSIC``), and hold it while the request runs."""
        await self._acquire(priority)
        try:
            yield
        finally:
            self._release()

    async def _acquire(self, priority: int) -> None:
        if self.busy < self.limit and not self.waiting:
            self.busy += 1
            return
        turn: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        entry = (priority, next(self._arrivals), turn)
        heapq.heappush(self._waiting, entry)
        try:
            await turn
        except asyncio.CancelledError:
            if turn.done() and not turn.cancelled():
                self._release()  # its turn came as it was called off: the next one gets it
            else:
                self._waiting.remove(entry)
                heapq.heapify(self._waiting)
            raise

    def _release(self) -> None:
        """A request is over: its turn goes straight to the most urgent one waiting, or comes free."""
        while self._waiting:
            _priority, _arrival, turn = heapq.heappop(self._waiting)
            if not turn.done():
                turn.set_result(None)
                return
        self.busy -= 1
