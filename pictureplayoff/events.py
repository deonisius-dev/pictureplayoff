"""In-process publish/subscribe used by the Server-Sent Events stream.

Publishing only marks topics as "dirty" for each subscriber; the SSE loop
then builds fresh state. Bursts of changes (several AI players finishing at
once) therefore collapse into a single update per client.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable

ROOMS = "rooms"
LIBRARY = "library"
SETTINGS = "settings"
PICTURES = "pictures"  # a picture outside the games (the Lounge's) was added, painted, got music, failed or was deleted
UPDATES = "updates"  # GitHub answered whether a newer version is out (only an admin's pages follow it)
STOPPING = "stopping"  # the server is stopping: every live connection hears it, whatever it follows (EventHub.close)


def room_topic(code: str) -> str:
    return f"room:{code}"


def lounge_topic(owner: str) -> str:
    """One browser's conversation in the Lounge (``owner`` is its session hash; only its own pages subscribe)."""
    return f"lounge:{owner}"


class Subscription:
    def __init__(self, topics: Iterable[str]):
        self.topics = set(topics)
        self.dirty: set[str] = set()
        self._event = asyncio.Event()

    def notify(self, topic: str) -> None:
        self.dirty.add(topic)
        self._event.set()

    async def wait(self, timeout: float) -> set[str]:
        try:
            await asyncio.wait_for(self._event.wait(), timeout)
        except asyncio.TimeoutError:
            return set()
        return self.drain()

    def drain(self) -> set[str]:
        self._event.clear()
        dirty, self.dirty = self.dirty, set()
        return dirty


class EventHub:
    def __init__(self) -> None:
        self._subscriptions: set[Subscription] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self.closing = False

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self, topics: Iterable[str]) -> Subscription:
        subscription = Subscription(topics)
        self._subscriptions.add(subscription)
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        self._subscriptions.discard(subscription)

    def publish(self, topic: str) -> None:
        for subscription in list(self._subscriptions):
            if topic in subscription.topics:
                subscription.notify(topic)

    def close(self) -> None:
        """The server is stopping: each live connection tells its page and ends (web/sse.py), so stopping doesn't have to
        wait for connections that stay open as long as their page does."""
        self.closing = True
        for subscription in list(self._subscriptions):
            subscription.notify(STOPPING)

    def publish_threadsafe(self, topic: str) -> None:
        if self._loop is None:
            return
        self._loop.call_soon_threadsafe(self.publish, topic)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscriptions)
