"""Server-Sent Events: every open page gets live updates.

A page subscribes to the room it shows (if any) plus the "rooms", "library",
"settings" and "pictures" topics, and its browser's own conversation in the Lounge
(lounge.py). Room updates carry the full personalized view, and Lounge updates the
whole conversation, so the browser never has to ask "what changed?". Each view is in the
language the page asked for when it connected (the page reconnects after a change).
An admin's page also hears whether a newer version is out (updates.py).
The Lounge page says it's the Lounge (``lounge=1``): its characters only talk on their
own while one is open (``LoungeService.watch``).
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator

from starlette.requests import Request
from starlette.responses import StreamingResponse
from starlette.routing import Route

from .. import i18n
from ..events import LIBRARY, PICTURES, ROOMS, SETTINGS, UPDATES, lounge_topic, room_topic
from ..game.view import build_view
from .common import ctx_of, is_admin, read_session

log = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 15
COALESCE_SECONDS = 0.05


async def events(request: Request) -> StreamingResponse:
    ctx = ctx_of(request)
    code = (request.query_params.get("room") or "").strip().upper()
    shash = read_session(request)
    language = i18n.request_language(request)
    in_lounge = bool(shash) and request.query_params.get("lounge") == "1"  # the Lounge page is open

    def _event(name: str, payload: dict) -> str:
        data = json.dumps(i18n.localize(payload, language), ensure_ascii=False, separators=(",", ":"))
        return f"event: {name}\ndata: {data}\n\n"

    topics = {ROOMS, LIBRARY, SETTINGS, PICTURES}
    if code:
        topics.add(room_topic(code))
    if shash:
        topics.add(lounge_topic(shash))  # this browser's own conversation in the Lounge, never anyone else's
    admin = is_admin(request)
    if admin:
        topics.add(UPDATES)
    subscription = ctx.hub.subscribe(topics)
    presence: dict = {"room": None, "player": None}

    def room_payload() -> str:
        room = ctx.rooms.get(code)
        if room is None:
            _set_presence(None, None)
            return _event("room", {"missing": True, "code": code})
        player = room.player_for_session(shash)
        _set_presence(room, player.id if player else None)
        return _event("room", build_view(room, player))

    def _set_presence(room, player_id) -> None:
        if presence["room"] is room and presence["player"] == player_id:
            return
        if presence["room"] is not None and presence["player"]:
            presence["room"].connect(presence["player"], -1)
        presence["room"], presence["player"] = room, player_id
        if room is not None and player_id:
            room.connect(player_id, +1)

    async def stream() -> AsyncIterator[str]:
        try:
            if in_lounge:
                ctx.lounge.watch(shash, +1)
            yield "retry: 2500\n\n"
            if admin and ctx.updates.checked_at:  # GitHub may have answered since this page asked for its data
                yield _event("update", ctx.updates.status())
            if code:
                yield room_payload()
            while True:
                dirty = await subscription.wait(HEARTBEAT_SECONDS)
                if ctx.hub.closing:
                    yield _event("stopped", {})  # the page says so, and waits for the next start
                    return
                if not dirty:
                    yield ": ping\n\n"
                    continue
                await asyncio.sleep(COALESCE_SECONDS)
                dirty |= subscription.drain()
                for topic in sorted(dirty):
                    if topic.startswith("room:"):
                        yield room_payload()
                    elif topic == ROOMS:
                        yield _event("rooms", {"rooms": ctx.rooms.summaries(shash)})
                    elif topic == LIBRARY:
                        yield _event("library", {})
                    elif topic == PICTURES:
                        yield _event("pictures", {})  # the page asks for the pictures it shows
                    elif topic.startswith("lounge:"):
                        yield _event("lounge", {"lounge": ctx.lounge.view(shash)})
                    elif topic == SETTINGS:
                        yield _event("settings", {"providers": ctx.providers.status()})
                    elif topic == UPDATES:
                        yield _event("update", ctx.updates.status())
        except asyncio.CancelledError:
            raise
        finally:
            ctx.hub.unsubscribe(subscription)
            _set_presence(None, None)
            if in_lounge:
                ctx.lounge.watch(shash, -1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


ROUTES = [Route("/api/events", events)]
