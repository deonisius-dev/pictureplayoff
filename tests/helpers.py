"""Helpers shared by the tests: a demo-mode app context and a polling wait."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pictureplayoff import config
from pictureplayoff.context import AppContext

DEMO_ENV = {"PICTUREPLAYOFF_DEMO_DELAY": "0"}


async def make_context(data_dir: Path, environ: dict[str, str] | None = None, **settings: Any) -> AppContext:
    """Build an app context bound to the running event loop, using demo providers."""
    ctx = AppContext.build(config.Paths.from_data_dir(data_dir), environ={**DEMO_ENV, **(environ or {})})
    ctx.hub.bind_loop(asyncio.get_running_loop())
    ctx.settings.update({"text_provider": "demo", "image_provider": "demo", **settings})
    return ctx


async def wait_for(predicate: Callable[[], bool], timeout: float = 15.0, label: str = "condition") -> None:
    """Poll until ``predicate`` is true, letting background game tasks run."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"Timed out waiting for {label}")


def saved_game(
    ctx: AppContext,
    players: list[dict[str, Any]],
    votes: list[tuple[str, str]] = (),  # type: ignore[assignment]
    finished_at: str = "2026-11-20T18:00:00.000Z",
) -> str:
    """A finished game straight into the database, the way the game saves one: ``players`` are dicts with a
    ``name`` and optionally ``kind`` (human), ``role`` (contestant), ``character_id``, ``score`` and ``votes``;
    ``votes`` are (voter name, author name) pairs, all in one round. Returns the game's id."""
    from pictureplayoff.util import new_id

    game_id = new_id()
    ctx.games.create_game(game_id, "TEST", 1, {})
    ids: dict[str, str] = {}
    for seat, player in enumerate(players):
        ids[player["name"]] = new_id()
        ctx.games.add_player({
            "id": ids[player["name"]], "game_id": game_id, "seat": seat, "name": player["name"],
            "kind": player.get("kind", "human"), "role": player.get("role", "contestant"),
            "is_host": 1 if seat == 0 else 0, "color": "#FFFFFF", "character_id": player.get("character_id"),
            "score": player.get("score", 0), "votes_received": player.get("votes", 0), "joined_at": finished_at,
        })
    round_id = new_id()
    winners = [ids[p["name"]] for p in players if p.get("score")]
    ctx.games.create_round({
        "id": round_id, "game_id": game_id, "number": 1, "chooser_player_id": ids[players[0]["name"]],
        "topic": "Robots at a tea party", "status": "results", "winner_player_ids": json.dumps(winners),
        "started_at": finished_at,
    })
    pictures: dict[str, str] = {}
    for player in players:
        if player.get("role", "contestant") != "contestant":
            continue
        pictures[player["name"]] = new_id()
        ctx.games.upsert_submission({
            "id": pictures[player["name"]], "round_id": round_id, "player_id": ids[player["name"]],
            "prompt": f"{player['name']}'s picture", "image_path": "x.png", "created_at": finished_at,
        })
    for voter, author in votes:
        ctx.games.add_vote({
            "id": new_id(), "round_id": round_id, "voter_player_id": ids[voter],
            "submission_id": pictures[author], "created_at": finished_at,
        })
    ctx.games.update_game(game_id, status="finished", finished_at=finished_at)
    return game_id
