"""The tour's sample round (``static/tour``, made by ``tools/tour.py``, played on ``/tour`` by screens/tour.js): every
file it names is there, the AI characters in it are ones that come with the game, and every vote is on its ballot."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pictureplayoff import config

TOUR = config.STATIC_DIR / "tour"
ROUNDS = sorted(TOUR.glob("*.json"))
YOU = "you"


def test_english_has_a_round():
    assert (TOUR / "en.json").is_file()  # a screen language without a round of its own gets English's


@pytest.mark.parametrize("path", ROUNDS, ids=lambda path: path.stem)
def test_a_round_is_whole(path: Path):
    tour = json.loads(path.read_text(encoding="utf-8"))
    starters = json.loads((config.CONTENT_DIR / "characters" / f"{path.stem}.json").read_text(encoding="utf-8"))
    names = {entry["key"]: entry["name"] for entry in starters}
    assert tour["topic"].strip()
    assert tour["players"][0]["id"] == YOU
    cast = tour["players"][1:]
    assert len(cast) == 3
    for player in cast:
        assert names.get(player["id"]) == player["name"], f"{player['id']} isn't a character that comes with the game"
        assert (TOUR / player["portrait"]).is_file()
        assert (TOUR / tour["pictures"][player["id"]]["picture"]).is_file()
        assert tour["pictures"][player["id"]]["prompt"].strip()
    ids = {player["id"] for player in cast}
    assert tour["chooser"] in ids
    assert sorted(tour["ballot"]) == sorted([YOU, *ids])
    assert len(tour["options"]) == 3
    for option in tour["options"]:
        assert option["prompt"].strip()
        assert (TOUR / option["picture"]).is_file()
        votes = tour["votes"][option["id"]]
        assert set(votes) == ids, "every AI character votes on every ballot the newcomer can make"
        for voter, vote in votes.items():
            assert vote["for"] in tour["ballot"] and vote["for"] != voter
            assert vote["text"].strip()


@pytest.mark.parametrize("path", ROUNDS, ids=lambda path: path.stem)
def test_the_newcomer_can_win(path: Path):
    # The descriptions were picked, and the votes kept, so that two of the three AI characters vote for the newcomer's
    # picture (tools/tour.py): with their own vote, they win the round or share it.
    tour = json.loads(path.read_text(encoding="utf-8"))
    for option in tour["options"]:
        votes = tour["votes"][option["id"]].values()
        assert sum(1 for vote in votes if vote["for"] == YOU) >= 2, option["id"]
