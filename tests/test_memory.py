"""What AI characters remember of earlier games: their record, their diary, and resetting it (memory.py)."""

from __future__ import annotations

from pictureplayoff import memory
from pictureplayoff.content import prompts
from pictureplayoff.game.models import AI, HUMAN, Player

from .helpers import make_context, saved_game, wait_for

DAY_1 = "2026-11-10T18:00:00.000Z"
DAY_2 = "2026-11-12T18:00:00.000Z"
DAY_3 = "2026-11-14T18:00:00.000Z"


def _person(name: str, kind: str = HUMAN, character_id: str | None = None) -> Player:
    return Player(id=name, name=name, kind=kind, role="contestant", seat=0, color="#FFFFFF", character_id=character_id)


async def _mira(ctx):
    mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
    await wait_for(lambda: ctx.characters.get_row(mira["id"])["status"] == "ready", label="Mira")
    return mira["id"]


def test_a_characters_record_and_the_people_it_played_with(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        mira = await _mira(ctx)
        iris = await ctx.characters.create("Iris", "amused art critic")
        await wait_for(lambda: ctx.characters.get_row(iris["id"])["status"] == "ready", label="Iris")
        assert ctx.memories.memory(mira, [_person("Anya")]) == "", "nothing to remember before a first game"

        # Anya won the first game, Mira the second ("anya" typed in lower case is still Anya), and then Mira was the
        # commentator of a game Anya won.
        saved_game(ctx, [
            {"name": "Anya", "score": 1, "votes": 2},
            {"name": "Mira", "kind": AI, "character_id": mira, "votes": 1},
            {"name": "Iris", "kind": AI, "character_id": iris["id"], "votes": 0},
        ], votes=[("Mira", "Anya"), ("Iris", "Anya"), ("Anya", "Mira")], finished_at=DAY_1)
        saved_game(ctx, [
            {"name": "anya", "votes": 0},
            {"name": "Mira", "kind": AI, "character_id": mira, "score": 1, "votes": 1},
        ], votes=[("anya", "Mira"), ("Mira", "anya")], finished_at=DAY_2)
        saved_game(ctx, [
            {"name": "Anya", "score": 1, "votes": 1},
            {"name": "Sam", "votes": 0},
            {"name": "Mira", "kind": AI, "role": "observer", "character_id": mira},
        ], votes=[("Sam", "Anya")], finished_at=DAY_3)
        saved_game(ctx, [{"name": "Anya", "score": 1, "votes": 1}, {"name": "Sam"}], finished_at=DAY_3)  # no Mira

        remembered = ctx.memories.memory(mira, [_person("Anya"), _person("Boris"), _person("Iris", AI, iris["id"])])
        lines = remembered.splitlines()
        assert lines[0].startswith("Today is ")
        assert lines[1] == (
            "Your record in earlier games: played 2 games, champion once "
            f"(the last time on {memory.day(DAY_2)}), commentated 1 game."
        )
        assert lines[2] == f"Your last game, on {memory.day(DAY_3)}: you were the commentator, and Anya was champion."
        assert lines[3] == "The people in this game:"
        assert lines[4] == (
            "- Anya: 3 earlier games together. Anya was champion twice. Anya finished ahead of you once and you "
            "finished ahead of Anya once. You voted for Anya's pictures twice and Anya voted for your pictures twice."
        )
        assert lines[5] == "- Boris: your first game together."
        assert lines[6] == "- Iris: 1 earlier game together. You finished ahead of Iris once.", (
            "an AI player is known by its character"
        )
        assert "diary" not in remembered, "no diary written yet"

        view = ctx.memories.view(mira)
        assert view == {"games": 3, "champion": 1, "diary": [], "writing": False}
        page = next(c for c in ctx.characters.list() if c["id"] == mira)
        assert page["memory"] == view, "the AI characters page shows it"
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_diary_prompt_tells_the_game_as_it_happened(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        mira = await _mira(ctx)
        game_id = saved_game(ctx, [
            {"name": "Derek", "votes": 1},
            {"name": "Anya", "score": 1, "votes": 2},
            {"name": "Mira", "kind": AI, "character_id": mira, "votes": 0},
            {"name": "Iris", "kind": AI, "role": "observer"},
        ], votes=[("Derek", "Anya"), ("Anya", "Derek"), ("Mira", "Anya")], finished_at=DAY_1)
        mira_player = next(p for p in ctx.games.get_archive(game_id)["players"] if p["name"] == "Mira")
        chat = [
            ("Derek", "Good luck, everyone!", 0, ""),
            ("Mira", "I see a masterpiece coming.", 0, "greeting"),
            ("Mira", "", 1, ""),  # decided not to answer
            (None, "The highlight video of Anya's winning picture is ready.", 0, "video"),
        ]
        players = {p["name"]: p["id"] for p in ctx.games.get_archive(game_id)["players"]}
        for number, (author, text, no_response, kind) in enumerate(chat):
            ctx.games.add_chat({
                "id": f"m{number}", "game_id": game_id, "player_id": players.get(author or ""),
                "author_name": author or "", "text": text, "no_response": no_response, "kind": kind,
                "created_at": f"2026-11-10T17:0{number}:00.000Z",
            })

        digest = memory.game_digest(ctx.games.get_archive(game_id), mira_player["id"])
        lines = digest.splitlines()
        assert lines[0] == f"Played on {memory.day(DAY_1)}: 1 round."
        assert lines[1] == "Champion: Anya (Human)"
        assert lines[2:6] == [
            "Final standings:",
            "1. Anya (Human): 1 round win, 2 votes received",
            "2. Derek (Human, Host): 0 round wins, 1 vote received",
            "3. Mira (you): 0 round wins, 0 votes received",
        ]
        assert "Commentator: Iris (AI)" in lines
        assert "Round 1, topic: Robots at a tea party, picked by Derek (Human, Host)" in lines
        assert "- Anya (Human), 2 votes, round winner: Anya's picture" in lines
        assert "- Mira (you) voted for Anya (Human)'s picture" in lines
        assert lines[-3:] == [
            "Chat, oldest to newest:",
            "Derek (Human, Host): Good luck, everyone!",
            "Mira (you): I see a masterpiece coming.",
        ], "no silent turns and no video news"
        await ctx.rooms.shutdown()

    run(scenario())


def test_games_without_a_diary_get_one_and_only_the_newest_are_kept(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        mira = await _mira(ctx)
        days = [f"2026-11-{day:02d}T18:00:00.000Z" for day in range(1, 8)]
        games = [
            saved_game(ctx, [{"name": "Anya", "score": 1, "votes": 1}, {"name": "Mira", "kind": AI, "character_id": mira}],
                       votes=[("Mira", "Anya")], finished_at=day)
            for day in days
        ]

        ctx.memories.catch_up(mira)  # as when Mira joins a game
        assert ctx.memories.writing(mira)
        assert ctx.memories.view(mira)["writing"]
        await ctx.memories.settle(mira)
        diary = ctx.memories.view(mira)["diary"]
        assert [entry["date"] for entry in diary] == [memory.day(day) for day in reversed(days[-memory.DIARY_GAMES:])], (
            "the newest games get a diary, newest first"
        )
        assert all("Anya" in entry["text"] for entry in diary), "the demo's diary names the champion"
        assert not ctx.memories.writing(mira)

        # One more diary (an older game's, as if it was written late) still keeps the newest five.
        ctx.memories.repo.add_diary(mira, games[0], "An old game.", memory.DIARY_GAMES)
        assert len(ctx.memories.view(mira)["diary"]) == memory.DIARY_GAMES
        assert "An old game." not in [entry["text"] for entry in ctx.memories.view(mira)["diary"]]

        remembered = ctx.memories.memory(mira, [_person("Anya")])
        assert remembered.splitlines()[-memory.DIARY_GAMES - 1] == "Your diary of earlier games, newest first:"
        assert f"- {memory.day(days[-1])}: {diary[0]['text']}" in remembered

        ctx.games.delete_game(games[-1])
        assert len(ctx.memories.view(mira)["diary"]) == memory.DIARY_GAMES - 1, "deleting a game forgets its diary"
        assert ctx.memories.view(mira)["games"] == len(days) - 1
        await ctx.rooms.shutdown()

    run(scenario())


def test_resetting_a_characters_memory_forgets_every_game_so_far(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        mira = await _mira(ctx)
        ctx.characters.remember_topic(mira, "Haunted kitchen")
        saved_game(ctx, [{"name": "Anya", "score": 1, "votes": 1}, {"name": "Mira", "kind": AI, "character_id": mira}],
                   votes=[("Mira", "Anya")], finished_at=DAY_1)
        ctx.memories.catch_up(mira)
        await ctx.memories.settle(mira)
        assert ctx.memories.view(mira)["games"] == 1 and ctx.memories.view(mira)["diary"]

        await ctx.memories.reset(mira)
        assert ctx.memories.view(mira) == {"games": 0, "champion": 0, "diary": [], "writing": False}
        assert ctx.memories.memory(mira, [_person("Anya")]) == ""
        assert ctx.characters.past_topics(mira) == ["Haunted kitchen"], "it still doesn't pick its old topics again"
        ctx.memories.catch_up(mira)
        assert not ctx.memories.writing(mira), "the games before the reset stay forgotten"

        # A game after the reset counts again.
        saved_game(ctx, [{"name": "Anya"}, {"name": "Mira", "kind": AI, "character_id": mira, "score": 1, "votes": 1}],
                   votes=[("Anya", "Mira")], finished_at="2099-01-01T18:00:00.000Z")
        assert ctx.memories.view(mira)["games"] == 1
        assert "you were champion" in ctx.memories.memory(mira, [])
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_chat_prompt_adds_the_memory_after_the_bio():
    plain = prompts.ai_chat_system_prompt("Mira: a critic", "Mira", "Mira loves hats.")
    assert prompts.MEMORY_HEADING not in plain and "earlier games" not in plain, "no memory: the prompt as before"
    remembered = prompts.ai_chat_system_prompt("Mira: a critic", "Mira", "Mira loves hats.", memory="Your record: 2 games.")
    assert f"Mira loves hats.\n\n{prompts.MEMORY_HEADING}\nYour record: 2 games.\n\nStay fully in character" in remembered
    assert "- You remember the earlier games above. Bring them up now and then" in remembered
    assert remembered.replace(f"\n\n{prompts.MEMORY_HEADING}\nYour record: 2 games.", "").replace(
        "\n- You remember the earlier games above. Bring them up now and then, when the moment calls for it: someone "
        "you have played with before, a rematch, a rivalry or a running joke. Only mention what you remember there, "
        "and most of the time, talk about this game.", ""
    ) == plain, "the memory and its rule are all that's added"
    greeting = prompts.ai_greeting_user_prompt("context", "chat")
    assert "earlier game" not in greeting
    assert "you may bring up an earlier game with them" in prompts.ai_greeting_user_prompt("context", "chat", remembers=True)
