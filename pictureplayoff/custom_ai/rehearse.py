"""``python -m pictureplayoff custom-ai rehearse``: a short game on the custom AI, played the way a real one is, to see
how it holds up: how long each request took, which ones failed (the game then went on without them: a line left
out, a vote picked for the AI player, a picture missing), and how long a round took.

Three of the AI characters that come with the game play, and one person, whose part the command plays: it picks the
topic on its turn, describes a picture and votes. It runs in a folder of its own that's thrown away afterwards, so the
host's games, characters and Gallery stay as they are; only the custom AI's keys come from the game's settings.
"""

from __future__ import annotations

import asyncio
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .. import config
from .service import FUNCTIONS

TOPICS = ("Penguins running a bakery", "A heist at the museum of lost socks", "Dragons at a job interview")
IDEAS = (
    "A teapot sailing across a lake at dawn",
    "Three penguins playing chess on an iceberg",
    "A cat conducting an orchestra of mice",
)
PERSON = "Rehearsal"
# AI players made for the rehearsal when the game has fewer than three of its own characters (its AI makes them).
STAND_INS = (
    ("Captain Biscuit", "a retired pirate who runs a seaside bakery"),
    ("Madame Zora", "a fortune teller who is always slightly wrong"),
    ("Professor Quill", "an absent-minded inventor of useless machines"),
)


@dataclass
class Call:
    """One request to the custom AI."""

    job: str
    what: str  # the text task (scene, vote…), or the function (paint, speak…)
    seconds: float
    error: str = ""


@dataclass
class Rehearsal:
    """What a rehearsal found."""

    calls: list[Call] = field(default_factory=list)
    rounds: list[float] = field(default_factory=list)  # each round's seconds, from its start to its results
    seconds: float = 0.0  # the whole game's
    problem: str = ""  # why it couldn't be played through ("" when it was)

    def as_dict(self) -> dict[str, Any]:
        return {"ok": not self.problem, "problem": self.problem, "seconds": round(self.seconds, 1),
                "rounds": [round(item, 1) for item in self.rounds], "requests": summary(self.calls),
                "calls": [asdict(call) for call in self.calls]}


def summary(calls: list[Call]) -> list[dict[str, Any]]:
    """The requests by job and task: how many, how many failed, the slowest and the average, and the first error."""
    groups: dict[tuple[str, str], list[Call]] = {}
    for call in calls:
        groups.setdefault((call.job, call.what), []).append(call)
    rows = []
    for (job, what), items in groups.items():
        failed = [item for item in items if item.error]
        rows.append({
            "job": job, "what": what, "sent": len(items), "failed": len(failed),
            "slowest": round(max(item.seconds for item in items), 1),
            "average": round(sum(item.seconds for item in items) / len(items), 1),
            "error": failed[0].error if failed else "",
        })
    return rows


def _record(custom: Any, calls: list[Call]) -> None:
    """Every request to the custom AI goes into ``calls``, with how long it took and how it ended."""
    original = custom.call

    def recorded(job: str, request: Any, function_name: str = "") -> Any:
        what = getattr(request, "task", "") or function_name or FUNCTIONS[job]
        started = time.monotonic()
        try:
            result = original(job, request, function_name)
        except Exception as error:
            calls.append(Call(job, what, time.monotonic() - started, str(error)[:300]))
            raise
        calls.append(Call(job, what, time.monotonic() - started))
        return result

    custom.call = recorded


LINES_READ = 6  # AI lines a rehearsal has read aloud, at most: a player's screen asks for each one it shows


async def _read_aloud(room: Any, deadline: float, read: set[str]) -> None:
    """Have the AI players' newest lines read aloud, as a player's screen asks for them (a failure is in the calls)."""
    from ..game import GameError

    for message in list(room.chat):
        if len(read) >= LINES_READ:
            return
        if message.id in read or room.voice_speaker(message) is None:
            continue
        read.add(message.id)
        try:
            await asyncio.wait_for(room.chat_voice(message.id), timeout=max(1.0, deadline - time.monotonic()))
        except (GameError, asyncio.TimeoutError):
            pass


class Stalled(Exception):
    """The game didn't get where it should within the time it was given."""


async def _until(condition: Callable[[], bool], deadline: float, waiting_for: str) -> None:
    while not condition():
        if time.monotonic() > deadline:
            raise Stalled(waiting_for)
        await asyncio.sleep(0.2)


async def rehearse(
    folder: Path,
    secrets: dict[str, str],
    rounds: int = 1,
    voices: bool = False,
    music: bool = False,
    videos: bool = False,
    minutes: float = 30,
    say: Callable[[str], None] = lambda line: None,
) -> Rehearsal:
    """Play a game of ``rounds`` on the custom AI in ``folder``, with the features asked for. ``minutes``: how long the
    whole game may take before the rehearsal gives up."""
    from ..context import AppContext
    from ..game.models import DRAWING, READY, RESULTS, VOTING
    from ..game.view import build_view

    found = Rehearsal()
    started = time.monotonic()
    deadline = started + minutes * 60
    with tempfile.TemporaryDirectory(prefix="pictureplayoff-rehearsal-") as scratch:
        environ = {"PICTUREPLAYOFF_CUSTOM_AI_DIR": str(folder), "PICTUREPLAYOFF_AI_SOURCE": "custom"}
        ctx = AppContext.build(config.Paths.from_data_dir(Path(scratch)), environ=environ)
        ctx.hub.bind_loop(asyncio.get_running_loop())
        try:
            custom = ctx.providers.custom
            ctx.settings.set_internal("custom_ai_secrets", dict(secrets))
            _record(custom, found.calls)
            if not custom.can_play():
                found.problem = str(custom.missing_for_play())
                return found
            players = [view for view in ctx.characters.listed("en") if view["status"] == "ready"][:3]
            for name, about in STAND_INS[: 3 - len(players)]:
                players.append(await ctx.characters.create(name, about))
            ids = {player["id"] for player in players}
            await _until(lambda: all(row["status"] in ("ready", "error") for row in ctx.characters.list()
                                     if row["id"] in ids), deadline, "the AI players' portraits")
            broken = [row for row in ctx.characters.list() if row["id"] in ids and row["status"] == "error"]
            if broken:
                found.problem = f"{broken[0]['name']} couldn't be made: {broken[0].get('error') or 'no reason given'}"
                return found
            room, host = await ctx.rooms.create(PERSON, "rehearsal")
            for player in players:
                await room.add_ai(host.id, player["id"], "contestant")
            await room.update_options(host.id, {"rounds": rounds, "voices": voices, "music": music,
                                                "videos": videos, "usePeople": False})
            blocker = room.start_blocker()
            if blocker:
                found.problem = str(blocker)
                return found
            say(f"{len(players)} AI players and you: {', '.join(player['name'] for player in players)}.")
            await room.start(host.id, voice_check=False)
            await _until(lambda: room.phase == READY, deadline, "the AI players to get ready")
            read: set[str] = set()
            for number in range(1, rounds + 1):
                round_started = time.monotonic()
                await room.start_round(host.id)
                chooser = room.players[room.current.chooser_id]
                if chooser.is_human:
                    await room.choose_topic(chooser.id, TOPICS[(number - 1) % len(TOPICS)])
                await _until(lambda: room.phase == DRAWING, deadline, f"round {number}'s topic")
                say(f"Round {number}: {room.current.topic}")
                await room.submit_prompt(host.id, IDEAS[(number - 1) % len(IDEAS)], [])
                await _until(lambda: room.phase == VOTING, deadline, f"round {number}'s pictures")
                ballot = build_view(room, host)["round"]["ballot"]
                await room.vote(host.id, next(item["id"] for item in ballot if not item["isMine"]))
                await _until(lambda: room.phase == RESULTS, deadline, f"round {number}'s votes")
                found.rounds.append(time.monotonic() - round_started)
                say(f"Round {number}: {found.rounds[-1]:.0f} s from its start to its results.")
                if voices:
                    await _read_aloud(room, deadline, read)
            if videos:
                say("Waiting for the winner videos…")
                await _until(lambda: not room.videos_in_progress(), deadline, "the winner videos")
            await room.finish(host.id)
            if music:
                await _until(lambda: not room.lasting_work(), deadline, "the music")
        except Stalled as stalled:
            found.problem = f"The game waited too long for {stalled}."
        finally:
            await ctx.rooms.shutdown()
            ctx.db.close()
    found.seconds = time.monotonic() - started
    return found


def report(found: Rehearsal) -> list[str]:
    """The rehearsal for the check command's reader: one line a request kind, slowest first."""
    lines = []
    if found.rounds:
        each = ", ".join(f"{seconds:.0f} s" for seconds in found.rounds)
        lines.append(f"Rounds, from their start to their results: {each}. The whole game: {found.seconds:.0f} s.")
    rows = sorted(summary(found.calls), key=lambda row: -row["slowest"])
    if rows:
        lines.append("")
        lines.append("Requests (sent, failed, slowest, average):")
        for row in rows:
            line = (f"  {row['job']} · {row['what']}: {row['sent']} sent, {row['failed']} failed, "
                    f"slowest {row['slowest']:.1f} s, average {row['average']:.1f} s")
            lines.append(line + (f"\n    first failure: {row['error']}" if row["error"] else ""))
    if any(row["failed"] for row in rows):
        lines.append("")
        lines.append("A request that failed made the game go on without it: a line left out, a vote picked for the "
                     "AI player, a picture or its music missing.")
    if found.problem:
        lines.append("")
        lines.append(f"It couldn't be played through: {found.problem}")
    return lines
