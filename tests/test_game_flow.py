"""End-to-end game engine tests on the offline demo providers."""

from __future__ import annotations

import asyncio
import io
import json
import random
import re
import threading
import time
from collections import Counter

import pytest
from PIL import Image

from pictureplayoff import config, i18n
from pictureplayoff.ai import agents, chatter
from pictureplayoff.ai.audio_tags import without_tags
from pictureplayoff.alphabets import language_of_name, screen_language
from pictureplayoff.content import prompts
from pictureplayoff.context import AppContext
from pictureplayoff.db.repos import MUSIC_STOPPED
from pictureplayoff.game import manager as manager_module
from pictureplayoff.game import room as room_module
from pictureplayoff.game import videos
from pictureplayoff.game.models import (
    ART_DEFAULT,
    ART_THEME,
    CHAT_CHIME,
    CHAT_COMMENT,
    CHAT_FINAL,
    CHAT_GREETING,
    CHAT_RECAP,
    CHAT_VIDEO,
    CHAT_VIDEO_FAILED,
    CHAT_VOTE,
    DRAWING,
    FINAL,
    LOBBY,
    PLAYER_COLORS,
    READY,
    RESULTS,
    TOPIC,
    VOTING,
    ArtChoice,
    RoomOptions,
)
from pictureplayoff.game.room import GameError
from pictureplayoff.game.view import build_view
from pictureplayoff.i18n import Msg, translate
from pictureplayoff.library import NO_VOICE_ROOM, LibraryError, VoiceRoomNeeded
from pictureplayoff.providers import (
    BLOCKED_INPUT,
    BLOCKED_OUTPUT,
    REAL_PEOPLE,
    ContentBlocked,
    ImageInput,
    MusicProvider,
    NoPicture,
    ProviderError,
    ProviderNotConfigured,
    TransientProviderError,
    VideoPerson,
    VideoProvider,
    VideoRequest,
    VoiceLimitReached,
    VoiceNotFound,
    VoiceProvider,
    demo_provider,
)
from pictureplayoff.providers.demo_provider import DemoImageProvider, DemoTextProvider, DemoVoiceProvider, _scene_text
from pictureplayoff.providers.elevenlabs_provider import ElevenLabsVoiceProvider
from pictureplayoff.providers.xai_provider import XAIVideoProvider

from .helpers import DEMO_ENV, make_context, wait_for


@pytest.fixture(autouse=True)
def quick_ai_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    """AI greetings, talk between rounds and reactions to the crowning wait for the show on screen; the tests don't."""
    monkeypatch.setattr(room_module, "GREETING_DELAY_SECONDS", 0)
    monkeypatch.setattr(room_module, "RECAP_CHAT_DELAY_SECONDS", 0)
    monkeypatch.setattr(room_module, "FINAL_CHAT_DELAY_SECONDS", 0)
    monkeypatch.setattr(room_module, "FINAL_RETRY_DELAY_SECONDS", 0)


def _chat(room, kind: str, round_number: int | None = None) -> list:
    return [m for m in room.chat if m.kind == kind and (round_number is None or m.round_number == round_number)]


async def _three_humans(data_dir, rounds: int = 2):
    """A game needs at least three players: the host and two guests."""
    ctx = await make_context(data_dir)
    room, host = await ctx.rooms.create("Derek", "session-host")
    guest = await room.add_human("Anya", "session-guest")
    third = await room.add_human("Sam", "session-sam")
    await room.update_options(host.id, {"rounds": rounds})
    await room.start(host.id)
    await wait_for(lambda: room.phase == READY, label="ready")
    return ctx, room, host, guest, third


async def _everyone_draws(room, *players) -> None:
    for player in players:
        await room.submit_prompt(player.id, f"{player.name}'s idea", [])
    await wait_for(lambda: room.phase == VOTING, label="voting")


async def _open_round(room, host, topic: str = "Robots at a tea party") -> None:
    await room.start_round(host.id)
    chooser = room.players[room.current.chooser_id]
    if chooser.is_human:
        await room.choose_topic(chooser.id, topic)
    await wait_for(lambda: room.phase == DRAWING, label="drawing")


def _other_picture(room, player) -> str:
    ballot = build_view(room, player)["round"]["ballot"]
    return next(item["id"] for item in ballot if not item["isMine"])


def test_full_game_with_ai_players(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
        holmes = await ctx.characters.create("Sherlock Holmes")
        iris = await ctx.characters.create("Iris", "amused art critic", role="observer")
        await wait_for(lambda: all(c["status"] == "ready" for c in ctx.characters.list()), label="characters")

        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        await room.add_ai(host.id, mira["id"], "contestant")
        await room.add_ai(host.id, holmes["id"], "contestant")
        await room.add_ai(host.id, iris["id"], "observer")
        await room.update_options(host.id, {"rounds": 2})
        assert room.start_blocker() == ""

        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        assert all(p.background for p in room.ai_players()), "AI players get a personality before round one"
        await wait_for(lambda: len(_chat(room, CHAT_GREETING)) == 3, label="greetings")
        assert {m.player_id for m in _chat(room, CHAT_GREETING)} == {p.id for p in room.ai_players()}, (
            "every AI player, commentators included, says hello"
        )

        ai_contestants = [p for p in room.contestants() if p.is_ai]
        for number, topic in ((1, "Penguins running a bakery"), (2, "A heist at the museum of lost socks")):
            # A topic of its own each round: the demo's scene for a topic can come out the same twice.
            await _open_round(room, host, topic)
            current = room.current
            assert current.number == number
            assert current.topic
            await room.submit_prompt(host.id, "A teapot sailing across a lake at dawn", [])
            await room.submit_prompt(guest.id, "Three penguins playing chess on an iceberg", [])
            await wait_for(lambda: room.phase == VOTING, label="voting")
            assert len(current.submissions) == 4

            await wait_for(lambda current=current: all(p.id in current.votes for p in ai_contestants), label="AI votes")
            assert not _chat(room, CHAT_VOTE, number), "AI votes stay out of the chat until the results"
            mira_player = ai_contestants[0]
            context = room._chat_context(mira_player)
            assert current.submissions[mira_player.id].prompt not in context, "the AI chat can't give its picture away"

            await room.vote(host.id, _other_picture(room, host))
            await room.vote(guest.id, _other_picture(room, guest))
            await wait_for(lambda: room.phase == RESULTS, label="results")
            await wait_for(lambda current=current: not current.commenting, label="observer comment")

            results = build_view(room, host)["round"]["results"]
            assert sum(s["votes"] for s in results["submissions"]) == 4, "every contestant votes once"
            assert results["winners"], "someone wins the round"
            assert results["comments"], "the observer comments on the round"

            votes = _chat(room, CHAT_VOTE, number)
            assert len(votes) == 2, "each AI vote is posted in the chat"
            for message in votes:
                voted = current.submission_by_id(current.votes[message.player_id].submission_id)
                assert message.headline == f"Voted for {room.players[voted.player_id].name}'s picture"
                assert message.text == current.votes[message.player_id].feedback
            await wait_for(lambda number=number: len(_chat(room, CHAT_COMMENT, number)) == 1, label="commentary in the chat")
            assert _chat(room, CHAT_COMMENT, number)[0].headline.startswith("Would have picked ")
            shown = {m["id"]: m for m in build_view(room, guest)["chat"]["messages"]}
            assert shown[votes[0].id]["picture"]["thumbUrl"], "the chat shows the picture a vote went to"

        await wait_for(lambda: bool(_chat(room, CHAT_RECAP)), label="talk about round 1")
        recaps = _chat(room, CHAT_RECAP)
        assert 1 <= len(recaps) <= chatter.EXCHANGE_MAX["normal"], "one AI player opens the talk, and another may answer"
        assert {m.round_number for m in recaps} == {2}, "as round 2 starts (round 1 has nothing to look back on)"
        assert TOPIC not in {m.phase for m in recaps}, "once Anya has picked round 2's topic"

        await room.finish(host.id)
        assert room.phase == FINAL
        final = build_view(room, host)
        assert final["final"]["champions"]
        assert sum(row["score"] for row in final["standings"]) >= 2
        await wait_for(lambda: len(_chat(room, CHAT_FINAL)) == 3, label="reactions to the crowning")
        assert "Final standings" in room._final_results()
        kinds = {row["kind"] for row in ctx.db.fetchall("SELECT kind FROM chat_messages WHERE game_id = ?", (room.game_id,))}
        assert {CHAT_GREETING, CHAT_RECAP, CHAT_VOTE, CHAT_COMMENT, CHAT_FINAL} <= kinds, "the gallery keeps the AI lines"

        archive = ctx.games.get_archive(room.game_id)
        assert len(archive["rounds"]) == 2
        assert len(archive["submissions"]) == 8
        assert len(archive["votes"]) == 8
        assert ctx.games.list_games()[0]["covers"], "the gallery shows winning pictures"
        await ctx.rooms.shutdown()

    run(scenario())


def test_one_retake_until_every_human_has_generated(data_dir, run):
    async def scenario():
        ctx, room, host, guest, third = await _three_humans(data_dir)
        await _open_round(room, host)
        current = room.current

        await room.submit_prompt(host.id, "First idea", [])
        await wait_for(lambda: host.id in current.submissions, label="host picture")
        assert room.can_retake(host.id), "the guests haven't generated yet, so the host may retake"

        await room.submit_prompt(host.id, "Better idea", [])
        await wait_for(lambda: host.id in current.submissions and host.id not in current.generating, label="retake")
        assert current.submissions[host.id].prompt == "Better idea"
        with pytest.raises(GameError, match="one retake"):
            await room.submit_prompt(host.id, "Third idea", [])

        await room.submit_prompt(guest.id, "Guest idea", [])
        assert not current.locked, "Sam hasn't generated yet"
        await room.submit_prompt(third.id, "Sam's idea", [])
        assert current.locked, "everyone has generated once, so pictures lock"
        await wait_for(lambda: room.phase == VOTING, label="voting")
        await ctx.rooms.shutdown()

    run(scenario())


def test_retakes_lock_once_everyone_has_clicked(data_dir, run):
    async def scenario():
        ctx, room, host, guest, third = await _three_humans(data_dir)
        await _open_round(room, host)
        await _everyone_draws(room, host, guest, third)
        with pytest.raises(GameError):
            await room.submit_prompt(host.id, "Too late", [])
        await ctx.rooms.shutdown()

    run(scenario())


def test_tie_gives_every_leader_a_win(data_dir, run):
    async def scenario():
        ctx, room, host, guest, third = await _three_humans(data_dir)
        await _open_round(room, host)
        await _everyone_draws(room, host, guest, third)
        pictures = room.current.submissions
        await room.vote(host.id, pictures[guest.id].id)
        await room.vote(guest.id, pictures[third.id].id)
        await room.vote(third.id, pictures[host.id].id)
        await wait_for(lambda: room.phase == RESULTS, label="results")
        assert sorted(room.current.winners) == sorted([host.id, guest.id, third.id])
        assert host.score == guest.score == third.score == 1
        await ctx.rooms.shutdown()

    run(scenario())


def test_voting_rules(data_dir, run):
    async def scenario():
        ctx, room, host, guest, third = await _three_humans(data_dir)
        await _open_round(room, host)
        await _everyone_draws(room, host, guest, third)

        ballot = build_view(room, host)["round"]["ballot"]
        assert all("playerId" not in item and "prompt" not in item for item in ballot), "ballots are anonymous"
        assert [item["number"] for item in ballot] == [1, 2, 3]

        own = next(item["id"] for item in ballot if item["isMine"])
        with pytest.raises(GameError, match="your own"):
            await room.vote(host.id, own)
        with pytest.raises(GameError, match="not in this round"):
            await room.vote(host.id, "nope")
        await room.vote(host.id, _other_picture(room, host))
        with pytest.raises(GameError, match="already voted"):
            await room.vote(host.id, _other_picture(room, host))
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_round_can_be_shared_once_its_results_are_in(data_dir, run):
    """The final reel's pictures come with what the share sheet needs (static/js/share.js): which picture it is, for a
    laptop's QR code, and who is in it, for asking them first. Until the results are in, there's nothing to share."""

    async def scenario():
        ctx, room, host, guest, third = await _three_humans(data_dir)
        await _open_round(room, host)
        await _everyone_draws(room, host, guest, third)
        assert build_view(room, guest)["history"] == [], "nothing while the vote is on"
        winner = _other_picture(room, host)
        await room.vote(host.id, winner)
        await room.close_voting(host.id)
        [round_] = build_view(room, guest)["history"]
        [picture] = round_["images"]
        assert picture["id"] == winner and picture["people"] == room.current.submission_by_id(winner).people
        assert round_["topic"] == "Robots at a tea party"
        await ctx.rooms.shutdown()

    run(scenario())


def test_host_can_force_and_close_voting(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        late = await room.add_human("Sam", "session-late")
        await room.update_options(host.id, {"rounds": 1})
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        await _open_round(room, host)

        with pytest.raises(GameError, match="No pictures"):
            await room.force_voting(host.id)
        await room.submit_prompt(host.id, "Host idea", [])
        await room.submit_prompt(guest.id, "Guest idea", [])
        await wait_for(lambda: len(room.current.submissions) == 2, label="two pictures")
        assert room.phase == DRAWING, "voting waits for Sam"
        with pytest.raises(GameError):
            await room.force_voting(guest.id)

        await room.force_voting(host.id)
        assert room.phase == VOTING
        assert late.id in room.current.skipped

        await room.vote(late.id, _other_picture(room, late))
        await room.close_voting(host.id)
        assert room.phase == RESULTS
        assert len(room.current.winners) == 1
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_starter_decks_come_with_the_game_one_per_language(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        decks = ctx.topics.decks()
        assert [(deck["id"], deck["language"], deck["starter"]) for deck in decks] == [
            ("starter:en", "en", True), ("starter:de", "de", True), ("starter:es", "es", True), ("starter:fr", "fr", True),
            ("starter:ru", "ru", True), ("starter:zh", "zh", True),
        ], "a fresh install has the Starter decks and nothing else: English first"
        assert all(deck["name"] == "Starter deck" for deck in decks)
        for deck in decks:
            lines = (config.STARTER_DECKS_DIR / f"{deck['language']}.txt").read_text(encoding="utf-8").splitlines()
            assert deck["topics"] == [line for line in lines if line], f"{deck['id']} holds every line: none repeats"
            assert all(len(topic) <= config.MAX_TOPIC_LENGTH and topic == topic.strip() for topic in deck["topics"])
            keys = [agents.topic_key(topic) for topic in deck["topics"]]
            assert len(set(keys)) == len(keys), f"{deck['id']} has no two topics that are nearly the same"
            # Short and general, like the topics AI writes (topic_deck_prompt): the players add the details.
            long = [topic for topic in deck["topics"] if len(agents.topic_key(topic).split()) > 4]
            assert not long, f"{deck['id']} has topics of more than 4 words: {long}"
        languages = {path.stem for path in (config.STATIC_DIR / "locales").glob("*.json")}
        assert languages <= {deck["language"] for deck in decks}, "every language the screens speak has a Starter deck"

        assert ctx.topics.default_decks("ru") == ["starter:ru"] and ctx.topics.default_decks("zh") == ["starter:zh"]
        assert ctx.topics.default_decks("it") == ["starter:en"], "a language without its own deck gets the English one"
        assert ctx.topics.default_decks() == ["starter:en"]

        for change in (
            lambda: ctx.topics.update_deck("starter:en", "Mine now", ["Karaoke"]),
            lambda: ctx.topics.delete_deck("starter:ru"),
        ):
            with pytest.raises(LibraryError, match="Starter decks come with the game"):
                change()
        for taken in ("Starter deck", "starter DECK", "Стартовая колода"):
            with pytest.raises(LibraryError, match="There is already a deck called"):
                ctx.topics.create_deck(taken, ["Karaoke"])
        copy = ctx.topics.create_deck("My office deck", ctx.topics.decks()[0]["topics"][:5] + ["Printer on fire"])
        assert copy["count"] == 6 and not copy["starter"] and copy["language"] is None, "a copy is the person's own"

        family = ctx.topics.create_deck("Family", ["Family picnic"])
        custom = [copy["id"], family["id"]]
        russian, host = await ctx.rooms.create("Аня", "session-ru", "Russian", "ru")
        english, _ = await ctx.rooms.create("Sam", "session-en", "", "en")
        assert russian.options.topic_decks == ["starter:ru", *custom]
        assert english.options.topic_decks == ["starter:en", *custom]
        await russian.update_options(host.id, {"topicDecks": ["starter:ru", family["id"]]})
        assert russian.options.topic_decks == ["starter:ru", family["id"]]
        russian_topics = next(deck["topics"] for deck in decks if deck["id"] == "starter:ru")
        assert ctx.topics.random(russian.options.topic_decks, exclude=russian_topics) == "Family picnic"
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_game_keeps_at_least_one_topic_deck(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Аня", "session-host", "Russian", "ru")
        family = ctx.topics.create_deck("Семейный вечер", ["Бабушкин рецепт"])
        await room.update_options(host.id, {"topicDecks": ["starter:en", "starter:ru", family["id"]]})
        assert room.options.topic_decks == ["starter:en", "starter:ru", family["id"]], "any decks, in deck order"
        for nothing in ([], ["no-such-deck"]):
            with pytest.raises(GameError, match="Keep at least one topic deck"):
                await room.update_options(host.id, {"topicDecks": nothing})
        await room.update_options(host.id, {"topicDecks": [family["id"]]})
        version = room.version

        ctx.topics.create_deck("Space", ["Moon picnic"])
        ctx.topics.delete_deck(family["id"])
        await room.forget_topic_deck(family["id"])
        assert room.options.topic_decks == ["starter:en"], "a game left without decks gets the English Starter deck"
        assert room.version > version, "and every screen sees it"
        assert ctx.topics.random([family["id"]]) in ctx.topics.starters["starter:en"].topics, "a deck deleted mid-game too"
        await ctx.rooms.shutdown()

    run(scenario())


def test_ai_writes_a_decks_topics_for_people_to_check(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        first = await ctx.topics.write_topics("Sci-fi adventures", "Space", [], "English")
        assert len(first) == config.AI_DECK_TOPICS == 50
        assert all(topic and len(topic) <= config.MAX_TOPIC_LENGTH for topic in first)
        assert [deck["id"] for deck in ctx.topics.decks()] == [
            "starter:en", "starter:de", "starter:es", "starter:fr", "starter:ru", "starter:zh",
        ], "nothing is saved"

        more = await ctx.topics.write_topics("Sci-fi adventures", "Space", first, "English")
        assert more and not {agents.topic_key(topic) for topic in more} & {agents.topic_key(topic) for topic in first}, (
            "more topics for the same deck leave out the ones it has"
        )
        from_name = await ctx.topics.write_topics("", "Office party", [], "")
        assert any("Office party" in topic for topic in from_name), "without a request, the deck's name says it"
        with pytest.raises(LibraryError, match="Say what the topics should be about"):
            await ctx.topics.write_topics("  ", "", [], "")

        prompt = prompts.topic_deck_prompt("Космос", "Космос", "Пикник на Луне", 50, "Russian")
        assert "Пикник на Луне" in prompt and "Write every topic in Russian, unless the request above" in prompt
        assert "only a name" in prompt and "with every topic in Russian unless" in prompt, (
            "a name (Star Wars) gets the screen's language, and the answer asks for it again: Gemini wrote English"
        )
        assert "1 to 4 words" in prompt and 'not "Culinary experiment with condensed milk"' in prompt, (
            "topics stay general: the players add the details"
        )
        await ctx.rooms.shutdown()

    run(scenario())


def test_ai_deck_topics_are_cleaned_and_new(monkeypatch):
    answer = {"topics": ["1. Robots on strike.", "- \"Moon picnic\"", "robots ON strike!", "Karaoke night", "", 7]}
    monkeypatch.setattr(DemoTextProvider, "_task_deck_topics", lambda self, prompt, system: json.dumps(answer))
    topics = agents.write_deck_topics(DemoTextProvider(), "Robots", existing=["Karaoke Night"], count=50)
    assert topics == ["Robots on strike", "Moon picnic", "7"], "numbering, quotes and repeats go"
    monkeypatch.setattr(DemoTextProvider, "_task_deck_topics", lambda self, prompt, system: json.dumps({"topics": []}))
    with pytest.raises(ProviderError):
        agents.write_deck_topics(DemoTextProvider(), "Robots")


def test_topics_are_plain_text_from_the_games_decks(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        family = ctx.topics.create_deck("Family night", ["Grandma's secret recipe", "Our dream vacation"])
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-guest")
        await room.add_human("Sam", "session-sam")
        await room.update_options(host.id, {"rounds": 3, "topicDecks": [family["id"], "no-such-deck"]})
        assert room.options.topic_decks == [family["id"]], "unknown decks are dropped"
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")

        await room.start_round(host.id)
        chooser = room.players[room.current.chooser_id]
        picks = {room.suggest_topic(chooser.id) for _ in range(20)}
        assert picks <= set(family["topics"]), "Random topic draws from the game's decks"
        room.topic_history.append("Our dream vacation")  # as if an earlier round played it
        assert {room.suggest_topic(chooser.id) for _ in range(10)} == {"Grandma's secret recipe"}, "played topics wait"

        await room.choose_topic(chooser.id, "? and ? at a rock concert")
        assert room.current.topic == "? and ? at a rock concert", "a ? is plain text, not a blank"
        await ctx.rooms.shutdown()

    run(scenario())


def _photo(color: tuple[int, int, int] = (180, 120, 90)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (300, 400), color).save(buffer, "JPEG")
    return buffer.getvalue()


def _image_model_takes(monkeypatch: pytest.MonkeyPatch, count: int) -> None:
    """The demo image model takes only ``count`` images (OpenAI takes 16, Google 14)."""
    monkeypatch.setattr(DemoImageProvider, "max_references", property(lambda self: count))


def test_people_tags_pick_who_can_appear(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        ctx.people.create("Derek", "", _photo(), None, ["Derek family"])
        ctx.people.create("Anya", "", _photo(), None, ["derek family ", "Friends"])
        ctx.people.create("Nora", "", _photo(), None, ["Nora and Paul"])
        assert ctx.people.tags() == ["Derek family", "Friends", "Nora and Paul"]
        assert ctx.people.names(["DEREK FAMILY"]) == ["Anya", "Derek"], "tags match ignoring case"

        room, host = await ctx.rooms.create("Host", "session-host")
        guest = await room.add_human("Guest", "session-guest")
        third = await room.add_human("Third", "session-third")
        await room.update_options(host.id, {"usePeople": True, "peopleTags": ["Derek family", " derek family"]})
        assert room.options.people_tags == ["Derek family"]
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        assert room.options.use_people
        await _open_round(room, host)
        await room.submit_prompt(host.id, "A picnic", ["Anya", "Nora"])
        assert room.current.generating[host.id]["people"] == ["Anya"], "people outside the tag are left out"
        for people in ([], ["Nora"]):
            with pytest.raises(GameError, match="at least one person"):
                await room.submit_prompt(guest.id, "A boat", people)  # with people references on, someone is in it
        assert guest.id not in room.current.first_clicked, "a refused picture doesn't count as a first try"
        await room.submit_prompt(guest.id, "A boat", ["derek "])
        assert room.current.generating[guest.id]["people"] == ["Derek"], "names match ignoring case"
        await room.submit_prompt(third.id, "A kite", ["Anya", "Derek"])
        await wait_for(lambda: room.phase == VOTING, label="voting")
        await ctx.rooms.shutdown()

        # A tag nobody has anymore: the game starts without people references.
        room, host = await ctx.rooms.create("Host", "session-host-2")
        await room.add_human("Guest", "session-guest-2")
        await room.add_human("Third", "session-third-2")
        await room.update_options(host.id, {"usePeople": True, "peopleTags": ["Book club"]})
        await room.start(host.id)
        assert room.options.use_people is False
        await ctx.rooms.shutdown()

    run(scenario())


def test_when_time_runs_out_a_picture_may_have_nobody_in_it(data_dir, run, monkeypatch):
    """Create picture needs someone from People in the picture, but when time runs out, what each player had
    picked is sent as it is, even nobody, so the round goes on."""
    monkeypatch.setattr(room_module, "SECONDS_PER_MINUTE", 0.3)  # the test's minutes are short
    monkeypatch.setattr(room_module, "TIMER_GRACE_SECONDS", 0)

    async def scenario():
        ctx = await make_context(data_dir)
        ctx.people.create("Derek", "", _photo(), None, [])
        room, host = await ctx.rooms.create("Host", "session-host")
        guest = await room.add_human("Guest", "session-guest")
        third = await room.add_human("Third", "session-third")
        await room.update_options(host.id, {"rounds": 1, "usePeople": True, "timer": True, "timerMinutes": 1})
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        await _open_round(room, host)
        current = room.current
        await room.submit_prompt(host.id, "A picnic with Derek", ["Derek"])
        await room.save_draft(guest.id, "A boat", [])
        await wait_for(lambda: current.time_up, label="time's up")
        assert current.auto_sent == {guest.id, third.id}
        await wait_for(lambda: room.phase == VOTING, label="voting")
        assert (current.submissions[guest.id].prompt, current.submissions[guest.id].people) == ("A boat", [])
        assert current.submissions[host.id].people == ["Derek"]
        await ctx.rooms.shutdown()

    run(scenario())


def test_players_pick_their_own_style_in_ai_player_choice_rounds(data_dir, run):
    """Default gameplay: people pick their own style, and the host's toggle lets AI players use theirs."""

    async def scenario():
        ctx = await make_context(data_dir)
        mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
        await wait_for(lambda: ctx.characters.list()[0]["status"] == "ready", label="character")
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        await room.add_ai(host.id, mira["id"], "contestant")
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")

        style = ctx.art_styles.themes[0]["styles"][0]
        await room.start_round(host.id, "ai_preferred")
        assert room.current.chooser_id == host.id
        assert (room.current.art_mode, room.current.art_style_name) == ("ai_preferred", "AI/player choice")
        await room.choose_topic(host.id, "A day at the zoo", "theme", style.id)
        assert room.current.art_mode == "ai_preferred", "in Default gameplay the topic comes without a style"
        assert room.phase == DRAWING

        with pytest.raises(GameError, match="style library"):
            await room.submit_prompt(host.id, "Lions", [], "theme", "no-such-style")
        await room.submit_prompt(host.id, "Lions reading newspapers", [], "theme", style.id)
        await room.submit_prompt(guest.id, "A penguin parade", [], "free")
        await wait_for(lambda: room.phase == VOTING, label="voting")

        submissions = room.current.submissions
        mira_player = next(p for p in room.players.values() if p.is_ai)
        assert submissions[host.id].art.name == style.name
        assert submissions[guest.id].art.name == "Freestyle"
        assert submissions[mira_player.id].art.name == "Signature style", "AI players keep their favorite style"
        request = room._picture_request(host, "Lions reading newspapers", [], submissions[host.id].art, 16)
        assert request.system_instruction == "", "a library style goes in the prompt itself"
        assert style.prompt in request.prompt and "Lions reading newspapers" in request.prompt
        assert room._style_instruction(guest, submissions[guest.id].art) == "", "freestyle sends no style instruction"
        assert "PREFERRED ART STYLE" in room._style_instruction(mira_player, submissions[mira_player.id].art)
        assert room._judged_style(room.current) == "", "AI judges aren't told about one shared style"
        ballot = build_view(room, host)["round"]["ballot"]
        assert all("artStyleName" not in item for item in ballot), "ballots stay anonymous"

        rows = ctx.db.fetchall("SELECT art_style_name FROM submissions ORDER BY art_style_name")
        assert sorted(row["art_style_name"] for row in rows) == sorted(["Freestyle", "Signature style", style.name])
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_host_can_pick_one_library_style_for_the_ai_players(data_dir, run):
    """Default gameplay, Custom: before a round the host picks one style from the library, and every AI player paints
    in it (its prompt in the picture's request, as for a person who picked it), while people still pick their own. The
    round is everyone's own choice: AI judges hear of no shared style, and the Gallery shows each picture's style."""

    async def scenario():
        ctx = await make_context(data_dir)
        mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
        await wait_for(lambda: ctx.characters.list()[0]["status"] == "ready", label="character")
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        mira_player = await room.add_ai(host.id, mira["id"], "contestant")
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")

        style = ctx.art_styles.get("warhammer-40k")
        with pytest.raises(GameError, match="Pick the art style the AI players paint in"):
            await room.start_round(host.id, "ai_theme", "no-such-style")
        await room.start_round(host.id, "ai_theme", style.id)
        current = room.current
        assert (current.art_mode, current.art_style_id, current.art_style_prompt) == ("ai_theme", style.id, style.prompt)
        shown = build_view(room, guest)["round"]["artStyle"]
        assert shown["name"] == "AI/player choice" and shown["aiStyle"] == {"id": style.id, "name": "Warhammer 40k"}
        assert translate(shown["description"], "ru").startswith("ИИ-игроки рисуют в стиле Warhammer 40k")
        await room.choose_topic(host.id, "A day at the zoo")
        await room.submit_prompt(host.id, "Lions reading newspapers", [], "free")
        await room.submit_prompt(guest.id, "A penguin parade", [])
        await wait_for(lambda: room.phase == VOTING, label="voting")

        art = current.submissions[mira_player.id].art
        assert (art.mode, art.style_id, art.name) == ("theme", style.id, style.name), "Mira paints in the host's pick"
        assert current.submissions[host.id].art.name == "Freestyle", "people pick their own"
        assert current.submissions[guest.id].art.name == "Photorealistic"
        request = room._picture_request(mira_player, "A zoo", [], art, 16)
        assert style.prompt in request.prompt and request.system_instruction == "", "painted as the library paints it"
        assert room._judged_style(current) == "", "AI judges aren't told about a shared style"
        assert all("artStyleName" not in item for item in build_view(room, host)["round"]["ballot"])
        assert ctx.db.fetchone("SELECT art_style_name FROM rounds")["art_style_name"] == "AI/player choice"
        await ctx.rooms.shutdown()

    run(scenario())


async def _play_round(room, *people) -> None:
    """Everyone creates a picture and votes (AI players by themselves), up to the results."""
    for player in people:
        await room.submit_prompt(player.id, f"{player.name}'s idea", [])
    await wait_for(lambda: room.phase == VOTING, label="voting")
    for player in people:
        await room.vote(player.id, _other_picture(room, player))
    await wait_for(lambda: room.phase == RESULTS, label="results")


def test_the_topic_chooser_picks_the_art_style(data_dir, run):
    """Style each round: a person who picks the topic picks everyone's art style with it; for an AI player,
    the host does."""

    async def scenario():
        ctx = await make_context(data_dir)
        mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
        await wait_for(lambda: ctx.characters.list()[0]["status"] == "ready", label="character")
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        mira_player = await room.add_ai(host.id, mira["id"], "contestant")
        await room.update_options(host.id, {"rounds": 3, "gameplay": "style_each_round"})
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        style = ctx.art_styles.themes[0]["styles"][0]

        # Round 1 is the host's: the art style comes with the topic, not with Start round.
        assert build_view(room, guest)["nextChooserId"] == host.id, "everyone sees who picks next"
        await room.start_round(host.id, "theme", style.id)
        assert room.current.art_mode == "default", "a person's round waits for their own pick"
        with pytest.raises(GameError, match="Pick an art style"):
            await room.choose_topic(host.id, "A day at the zoo")
        with pytest.raises(GameError, match="style library"):
            await room.choose_topic(host.id, "A day at the zoo", "theme", "no-such-style")
        assert room.phase == TOPIC and room.current.topic is None, "a bad style changes nothing"
        await room.choose_topic(host.id, "A day at the zoo", "theme", style.id)
        assert (room.current.art_mode, room.current.art_style_name) == ("theme", style.name)
        saved = ctx.db.fetchone("SELECT art_style_mode, art_style_name FROM rounds WHERE id = ?", (room.current.id,))
        assert saved == {"art_style_mode": "theme", "art_style_name": style.name}, "the gallery keeps it"
        await _play_round(room, host, guest)

        # Round 2 is Anya's. The host may choose for her, art style included.
        assert build_view(room, host)["nextChooserId"] == guest.id
        await room.start_round(host.id)
        with pytest.raises(GameError, match="someone else's turn"):
            await room.choose_topic(mira_player.id, "Robots", "theme", style.id)
        with pytest.raises(GameError, match="Pick an art style"):
            await room.choose_topic(host.id, "A rainy picnic", "ai_preferred")
        await room.choose_topic(host.id, "A rainy picnic", "default")
        assert (room.current.art_mode, room.current.art_style_name) == ("default", "")
        assert room._player_art(room.current, guest, "free", None).mode == "default", "nobody picks their own"
        assert room._player_art(room.current, guest, "theme", style.id).mode == "default"
        await _play_round(room, host, guest)

        # Round 3 is Mira's: an AI player picks the topic, so the host picks the art style.
        assert build_view(room, host)["nextChooserId"] == mira_player.id
        await room.start_round(host.id, "theme", style.id)
        assert (room.current.art_mode, room.current.art_style_name) == ("theme", style.name)
        await wait_for(lambda: room.phase == DRAWING, label="the AI's topic")
        assert room.current.art_style_name == style.name, "the AI's topic keeps the host's style"
        await ctx.rooms.shutdown()

    run(scenario())


def test_default_gameplay_ai_toggle(data_dir, run):
    """Default gameplay: nobody sets a style for everyone; the host only decides how AI players paint."""

    async def scenario():
        ctx, room, host, guest, third = await _three_humans(data_dir, rounds=2)
        await room.start_round(host.id, "ai_preferred")
        assert room.current.art_mode == "choice", "with no AI players there is nothing to switch on"
        assert build_view(room, guest)["round"]["artStyle"]["name"] == "Players' choice"
        await room.choose_topic(host.id, "Robots", "surprise")
        assert room.current.art_mode == "choice", "the topic comes without a style"
        await room.submit_prompt(guest.id, "A robot band", [], "free")
        await room.submit_prompt(third.id, "A robot chef", [])
        await room.submit_prompt(host.id, "A robot dog", [], "theme", "lego")
        await wait_for(lambda: room.phase == VOTING, label="voting")
        arts = {pid: sub.art for pid, sub in room.current.submissions.items()}
        assert (arts[guest.id].name, arts[third.id].name, arts[host.id].name) == ("Freestyle", "Photorealistic", "LEGO")
        assert arts[host.id].prompt == ctx.art_styles.get("lego").prompt, "the style's instructions come along"
        assert room._judged_style(room.current) == ""
        await ctx.rooms.shutdown()

    run(scenario())


def test_ai_players_paint_photorealistic_unless_the_host_says_otherwise(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
        await wait_for(lambda: ctx.characters.list()[0]["status"] == "ready", label="character")
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-guest")
        mira_player = await room.add_ai(host.id, mira["id"], "contestant")
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        await room.start_round(host.id)  # the toggle is off
        assert (room.current.art_mode, room.current.art_style_name) == ("choice", "Players' choice")
        await room.choose_topic(host.id, "A day at the zoo")
        await wait_for(lambda: mira_player.id in room.current.submissions, label="Mira's picture")
        art = room.current.submissions[mira_player.id].art
        assert art.name == "Photorealistic"
        assert room._style_instruction(mira_player, art) == prompts.DEFAULT_ART_STYLE_SYSTEM_INSTRUCTION
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_library_style_sends_one_prompt_with_its_reference_paintings(data_dir, run):
    """The style goes in the prompt itself, next to the scene: the people's photos come first, then the style's
    reference paintings. Pictures outside the library keep the original game's request."""

    async def scenario():
        ctx = await make_context(data_dir)
        ctx.people.create("Anya", "curly red hair", _photo(), _photo(), [])
        rubens = ctx.art_styles.get("baroque-early-18th-painting-peter-paul-rubens")
        assert rubens is not None and len(rubens.references) == 2
        room, host = await ctx.rooms.create("Derek", "session-host")
        art = ArtChoice(ART_THEME, rubens.id, rubens.name, rubens.prompt)
        scene = "Anya walks a Persian cat in a tiara down a red carpet"

        request = room._picture_request(host, scene, ["Anya"], art, 16)
        assert request.system_instruction == "", "every image model reads the style next to the scene"
        assert request.prompt.startswith(rubens.framing + "\n\n"), "it opens with what the picture is"
        order = [
            prompts.ART_STYLE_SCENE_HEADING, "PEOPLE (", prompts.ART_STYLE_HEADING, "HOW TO COMBINE THEM:",
            prompts.ART_STYLE_CLOSING,
        ]
        positions = [request.prompt.index(section) for section in order]
        assert positions == sorted(positions), "framing, scene, people, style, rules, closing"
        assert f"{prompts.ART_STYLE_SCENE_HEADING}\n{scene}\n\n" in request.prompt, "the player's words, untouched"
        assert "Anya = (input image 1),(curly red hair)" in request.prompt, "the original people format"
        assert "input image 2 is “Rubens, His Wife Helena Fourment" in request.prompt
        assert "input image 3 is “Wolf and Fox Hunt”" in request.prompt
        assert len(request.references) == 3, "Anya's front photo (her side photo goes to no AI), then the paintings"
        anya = ctx.people.repo.get_by_name("Anya")
        assert request.references[0].data == ctx.media.path(anya["front_image"]).read_bytes()
        assert request.references[1].data == rubens.references[0].path.read_bytes(), "the paintings follow the photos"
        assert _scene_text(request.prompt) == scene, "demo pictures still show the player's words"

        photo = ArtChoice(ART_DEFAULT, None, "Photorealistic")
        plain = room._picture_request(host, scene, ["Anya"], photo, 16)
        assert plain.system_instruction == prompts.DEFAULT_ART_STYLE_SYSTEM_INSTRUCTION
        assert plain.prompt == prompts.people_reference_image_prompt(scene, ["Anya = (input image 1),(curly red hair)"])
        assert len(plain.references) == 1, "only a library style brings paintings"
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_picture_sends_each_persons_front_photo_and_the_paintings_that_fit(data_dir, run):
    """Everyone in a picture brings one photo, their front one: a side photo, kept from earlier versions, goes to no AI.
    An image model takes only so many images (16 for OpenAI, 14 for Google): when everyone's photos and the style's
    reference paintings don't all fit, the style goes without its paintings (its words stay). A picture never has more
    people than the model takes images."""

    async def scenario():
        ctx = await make_context(data_dir)
        names = [f"Person {number}" for number in range(1, 18)]
        for name in names:
            ctx.people.create(name, "", _photo((200, 40, 40)), _photo((40, 40, 200)), [])
        first = ctx.people.repo.get_by_name("Person 1")
        front = ctx.media.path(first["front_image"]).read_bytes()
        assert first["side_image"] and ctx.media.path(first["side_image"]).read_bytes() != front, "People keeps both"
        [(_, _, photos)] = ctx.people.references(["Person 1"])
        assert [photo.data for photo in photos] == [front], "only the front photo goes to the AI"
        rubens = ctx.art_styles.get("baroque-early-18th-painting-peter-paul-rubens")
        art = ArtChoice(ART_THEME, rubens.id, rubens.name, rubens.prompt)
        photo = ArtChoice(ART_DEFAULT, None, "Photorealistic")
        room, host = await ctx.rooms.create("Derek", "session-host")

        everything = room._picture_request(host, "A feast", names[:14], art, 16)
        assert len(everything.references) == 16, "14 front photos and the 2 paintings fit in 16"
        assert "Person 1 = (input image 1),(No description)" in everything.prompt
        assert "Person 14 = (input image 14),(No description)" in everything.prompt
        assert "input image 15 is “Rubens" in everything.prompt and "input image 16 is “Wolf" in everything.prompt
        assert everything.references[0].data == front, "the front photo, never the side one"
        assert everything.references[14].data == rubens.references[0].path.read_bytes(), "the paintings follow the photos"

        words_only = room._picture_request(host, "A feast", names[:15], art, 16)
        assert len(words_only.references) == 15, "15 front photos and 2 paintings don't fit: the paintings go"
        assert "Style reference" not in words_only.prompt and "Person 15 = (input image 15)," in words_only.prompt
        assert words_only.prompt.startswith(rubens.framing) and prompts.ART_STYLE_HEADING in words_only.prompt, (
            "the style's words stay"
        )
        google = room._picture_request(host, "A feast", names[:13], art, 14)
        assert len(google.references) == 13 and "Style reference" not in google.prompt, "Google takes 14"

        crowd = room._picture_request(host, "A feast", names, photo, 16)
        assert len(crowd.references) == 16 and "Person 16 = (input image 16)," in crowd.prompt
        assert "Person 17" not in crowd.prompt, "never more people than the model takes images"
        pair = room._picture_request(host, "A feast", names[:2], photo, 16)
        assert "Person 2 = (input image 2),(No description)" in pair.prompt, "one photo each, though more would fit"
        assert len(pair.references) == 2
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_picture_has_no_more_people_than_the_image_model_takes(data_dir, run, monkeypatch):
    """Each person brings at least their front photo, so Create picture refuses more people than the image model
    takes images; the game never picks more for an AI player's picture either."""
    _image_model_takes(monkeypatch, 2)
    monkeypatch.setattr(config, "AI_CAST", (3, 3))  # three when it can, which it can't
    asked = _scripted_scenes(monkeypatch, {"Mira": [_scene("A family picnic", "Family!")]})

    async def scenario():
        ctx = await make_context(data_dir)
        for name in ("Anya", "Derek", "Nora"):
            ctx.people.create(name, "", _photo(), _photo(), [])
        assert ctx.providers.status()["image"]["maxPeople"] == 2, "the browsers' face chips stop there"
        characters = await _mira_and_holmes(ctx)
        room, host = await _host_and_two_ai_players(ctx, characters, rounds=1, options={"usePeople": True})
        await _open_round(room, host)
        with pytest.raises(GameError, match="up to 2 people") as refused:
            await room.submit_prompt(host.id, "A picnic", ["Anya", "Derek", "Nora"])
        assert translate(refused.value.args[0], "ru").startswith("На одной картинке может быть не больше 2 человек.")
        assert host.id not in room.current.first_clicked, "a refused picture doesn't count as a first try"
        await room.submit_prompt(host.id, "A picnic", ["Anya", "anya", "Derek"])
        assert room.current.generating[host.id]["people"] == ["Anya", "Derek"]
        mira = _by_name(room, "Mira")
        await wait_for(lambda: mira.id in room.current.submissions, label="Mira's picture")
        people = room.current.submissions[mira.id].people
        assert len(people) == 2 and set(people) <= {"Anya", "Derek", "Nora", "Mira", "Sherlock Holmes"}, (
            "never more than the image model takes"
        )
        assert "the game picked who is in your picture: two people" in asked["Mira"][0]
        await ctx.rooms.shutdown()

    run(scenario())


def test_when_time_runs_out_the_first_people_picked_are_in_the_picture(data_dir, run, monkeypatch):
    _image_model_takes(monkeypatch, 2)
    monkeypatch.setattr(room_module, "SECONDS_PER_MINUTE", 0.3)  # the test's minutes are short
    monkeypatch.setattr(room_module, "TIMER_GRACE_SECONDS", 0)

    async def scenario():
        ctx = await make_context(data_dir)
        for name in ("Anya", "Derek", "Nora"):
            ctx.people.create(name, "", _photo(), None, [])
        room, host = await ctx.rooms.create("Host", "session-host")
        guest = await room.add_human("Guest", "session-guest")
        await room.add_human("Third", "session-third")
        await room.update_options(host.id, {"rounds": 1, "usePeople": True, "timer": True, "timerMinutes": 1})
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        await _open_round(room, host)
        current = room.current
        await room.save_draft(guest.id, "A boat", ["Nora", "Nobody", "Derek", "Anya"])
        await wait_for(lambda: room.phase == VOTING, label="voting")
        assert guest.id in current.auto_sent
        assert current.submissions[guest.id].people == ["Nora", "Derek"], "the first ones picked who are in People"
        await ctx.rooms.shutdown()

    run(scenario())


def test_style_surprise_stays_secret_until_your_picture_is_painted(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        custom = await ctx.art_styles.create("Zebra neon")
        await wait_for(lambda: ctx.art_styles.public_style(custom["id"])["status"] == "ready", label="style")
        secret = ctx.art_styles.get(custom["id"])
        ctx.art_styles.random = lambda exclude=(), themes=(): secret  # the draw is random; this game's draw is known
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        third = await room.add_human("Sam", "session-sam")
        await room.update_options(host.id, {"rounds": 1, "gameplay": "style_each_round"})
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        await room.start_round(host.id)
        await room.choose_topic(host.id, "Robots", "surprise")
        assert (room.current.art_mode, room.current.art_style_id) == ("surprise", secret.id)
        saved = ctx.db.fetchone("SELECT art_style_mode, art_style_name FROM rounds WHERE id = ?", (room.current.id,))
        assert saved == {"art_style_mode": "surprise", "art_style_name": "Zebra neon"}

        gate = _hold_pictures(room, lambda player, _prompt: player.id == guest.id)
        secrets = [secret.id, "Zebra neon", secret.example_urls["imageUrl"], secret.example_urls["thumbUrl"]]

        def leaks(viewer) -> list[str]:
            text = json.dumps(build_view(room, viewer), ensure_ascii=False)
            return [item for item in secrets if item in text]

        for viewer in (host, guest, third, None):
            assert leaks(viewer) == [], "nobody knows the style yet, not even whoever picked the surprise"
        chat = room._chat_context(host)
        assert "a Style surprise" in chat and "Nobody knows it yet." in chat, "AI players know it's a surprise"
        assert "Zebra neon" not in chat, "but not which style it is"
        hidden = build_view(room, guest)["round"]["artStyle"]
        assert hidden["hidden"] is True and hidden["name"] == "Style surprise" and "id" not in hidden

        await room.submit_prompt(guest.id, "A robot band", [])
        assert build_view(room, guest)["round"]["mine"]["pendingArt"]["name"] == "Style surprise"
        assert leaks(guest) == [], "a picture being painted doesn't give it away"
        await room.submit_prompt(host.id, "A robot dog", [])
        await wait_for(lambda: host.id in room.current.submissions, label="the host's picture")
        mine = build_view(room, host)["round"]
        assert mine["artStyle"]["revealed"] is True and mine["artStyle"]["name"] == "Zebra neon"
        assert mine["mine"]["submission"]["art"]["name"] == "Zebra neon"
        assert mine["mine"]["canRetake"] is False
        request = room._picture_request(host, "A robot dog", [], room.current.submissions[host.id].art, 16)
        assert request.system_instruction == "" and secret.prompt in request.prompt
        assert request.prompt.startswith("A picture made entirely in this art style: Zebra neon."), "no framing: its name"
        assert request.references == [], "a custom style has no reference pictures"
        for viewer in (guest, third, None):
            assert leaks(viewer) == [], "seeing your own picture reveals it to you alone"
        with pytest.raises(GameError, match="no retakes"):
            await room.submit_prompt(host.id, "A robot cat", [])

        await ctx.art_styles.delete(custom["id"])  # deleting the style mid-round doesn't change the round
        assert room._round_art(room.current, third).prompt == secret.prompt
        late = room._picture_request(third, "A robot chef", [], room._round_art(room.current, third), 16)
        assert secret.prompt in late.prompt, "the copied instructions still paint the style"
        gate.set()
        await room.submit_prompt(third.id, "A robot chef", [])
        await wait_for(lambda: room.phase == VOTING, label="voting")
        assert room.current.submissions[third.id].art.name == "Zebra neon"
        assert build_view(room, None)["round"]["artStyle"]["name"] == "Zebra neon", "voting reveals it to all"
        assert room._judged_style(room.current).startswith("Zebra neon (a Style surprise:"), "judges know it was a surprise"
        assert "Zebra neon, which was a Style surprise" in room._chat_context(host)
        await ctx.rooms.shutdown()
        await ctx.art_styles.shutdown()

    run(scenario())


def test_an_ai_players_picture_being_painted_moves_their_progress_line(data_dir, run):
    """The progress strip's segment of a player whose picture is being painted is "generating", AI players too."""

    async def scenario():
        ctx = await make_context(data_dir)
        mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
        await wait_for(lambda: ctx.characters.list()[0]["status"] == "ready", label="character")
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-guest")
        mira_player = await room.add_ai(host.id, mira["id"], "contestant")
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        gate = _hold_pictures(room, lambda player, _prompt: player.is_ai)
        await room.start_round(host.id)
        await room.choose_topic(host.id, "A day at the zoo")

        def mira_state() -> str:
            return next(p["state"] for p in build_view(room, host)["players"] if p["id"] == mira_player.id)

        await wait_for(lambda: mira_state() == "generating", label="Mira's picture being painted")
        gate.set()
        await wait_for(lambda: mira_state() == "submitted", label="Mira's picture")
        assert not room.current.painting
        await ctx.rooms.shutdown()

    run(scenario())


def test_style_each_round_rules(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        third = await room.add_human("Sam", "session-sam")
        with pytest.raises(GameError, match="gameplay"):
            await room.update_options(host.id, {"gameplay": "chaos"})
        await room.update_options(host.id, {"rounds": 2, "gameplay": "style_each_round"})
        assert build_view(room, guest)["options"]["gameplay"] == "style_each_round", "everyone sees the gameplay"
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        with pytest.raises(GameError, match="locked"):
            await room.update_options(host.id, {"gameplay": "default"})

        # Round 1: everyone paints in the chooser's style and can't pick another.
        await room.start_round(host.id)
        await room.choose_topic(host.id, "Robots", "theme", "lego")
        await room.submit_prompt(guest.id, "A robot band", [], "free")
        await room.submit_prompt(host.id, "A robot dog", [])
        await room.submit_prompt(third.id, "A robot chef", [])
        await wait_for(lambda: room.phase == VOTING, label="voting")
        assert {sub.art.name for sub in room.current.submissions.values()} == {"LEGO"}
        assert room._judged_style(room.current) == "LEGO"
        for player in (host, guest, third):
            await room.vote(player.id, _other_picture(room, player))
        await wait_for(lambda: room.phase == RESULTS, label="results")

        # Round 2 is Anya's. She leaves before choosing: the round goes on, photorealistic.
        await room.start_round(host.id)
        assert room.current.chooser_id == guest.id
        await room.remove_player(guest.id, guest.id)
        await wait_for(lambda: room.phase == DRAWING, label="drawing")
        assert room.current.art_mode == "default" and room.current.topic
        await ctx.rooms.shutdown()

    run(scenario())


def test_style_each_round_takes_its_styles_from_the_themes_the_host_picked(data_dir, run):
    """A round's style and a Style surprise come from the host's themes of the style library (none: every theme)."""

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        third = await room.add_human("Sam", "session-sam")
        assert build_view(room, guest)["options"]["styleThemes"] == [], "every theme to start with"
        themes = ["theme:Games", "theme:Games", "theme:Nowhere", "custom"]
        await room.update_options(host.id, {"rounds": 2, "gameplay": "style_each_round", "styleThemes": themes})
        assert room.options.style_themes == ["theme:Games", "custom"], "themes the library has, once each"
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        assert room.options.style_themes == ["theme:Games", "custom"], "Games has styles, so the choice stays"
        games = {style.id for style in ctx.art_styles.in_themes(["theme:Games"])}
        assert "cartoon-1930s-cuphead" in games and "lego" not in games

        await room.start_round(host.id)
        with pytest.raises(GameError, match="isn't one of this game's art styles"):
            await room.choose_topic(host.id, "Robots", "theme", "lego")
        assert room.current.topic is None, "a style from another theme changes nothing"
        await room.choose_topic(host.id, "Robots", "theme", "minecraft")
        assert room.current.art_style_id == "minecraft"
        await _play_round(room, host, guest, third)

        await room.start_round(host.id)
        await room.choose_topic(guest.id, "A rainy picnic", "surprise")
        assert room.current.art_style_id in games - {"minecraft"}, "a surprise from these themes, not played yet"

        # Themes with no styles left (no custom styles yet) leave the whole library to the game.
        other, other_host = await ctx.rooms.create("Iris", "session-iris")
        for name in ("Bob", "Cy"):
            await other.add_human(name, f"session-{name}")
        await other.update_options(other_host.id, {"gameplay": "style_each_round", "styleThemes": ["custom"]})
        await other.start(other_host.id)
        assert other.options.style_themes == []
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_rematch_keeps_the_gameplay(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        for name in ("Anya", "Sam"):
            await room.add_human(name, f"session-{name}")
        await room.update_options(host.id, {"rounds": 1, "gameplay": "style_each_round", "styleThemes": ["theme:Games"]})
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        await room.start_round(host.id)
        await room.choose_topic(host.id, "Robots", "default")
        await _everyone_draws(room, *[p for p in room.ordered() if p.is_human])
        for player in room.ordered():
            await room.vote(player.id, _other_picture(room, player))
        await wait_for(lambda: room.phase == RESULTS, label="results")
        await room.finish(host.id)
        fresh = await ctx.rooms.rematch(room, host.id)
        assert fresh.options.gameplay == "style_each_round"
        assert fresh.options.style_themes == ["theme:Games"], "and its art styles"
        await ctx.rooms.shutdown()

    run(scenario())


def test_tied_records_share_a_place_and_the_next_place_follows(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, dali = await ctx.rooms.create("Dali", "session-dali")
        donut = await room.add_human("Donut", "session-donut")
        derek = await room.add_human("Derek", "session-derek")
        frida = await room.add_human("Frida", "session-frida")
        for player, wins, votes in ((dali, 3, 9), (donut, 2, 6), (derek, 2, 6), (frida, 1, 4)):
            player.score, player.votes_received = wins, votes

        places = {row["playerId"]: row["rank"] for row in room.standings()}
        assert [places[p.id] for p in (dali, donut, derek, frida)] == [1, 2, 2, 3], "not 1, 2, 2, 4"
        assert room.champions() == [dali.id]
        assert "2. Donut" in room._final_results() and "3. Frida" in room._final_results(), "AI players hear it too"

        dali.score, dali.votes_received = 2, 6  # a three-way tie at the top
        places = {row["playerId"]: row["rank"] for row in room.standings()}
        assert [places[p.id] for p in (dali, donut, derek, frida)] == [1, 1, 1, 2]
        assert room.champions() == [dali.id, donut.id, derek.id], "co-champions"
        await ctx.rooms.shutdown()

    run(scenario())


ENGLISH_SET = ["Salvador Dali", "Cheshire Cat", "Dracula", "Napoleon", "Cleopatra", "Susan", "Cthulhu", "Carl",
               "Princess Donut"]
# Every screen language's set, English's first, then by code (load_starter_characters), each in its file's order.
STARTER_SETS = {
    "en": ENGLISH_SET,
    "de": ["Albrecht Dürer", "Kaiserin Sisi", "Mephisto", "Frau Holle", "Baron Münchhausen", "Gartenzwerg Gustav",
           "Schaffnerin Sabine"],
    "es": ["Diego Velázquez", "Don Quijote", "La Catrina", "Ratón Pérez", "Doña Lucrecia", "Don Tranquilino",
           "Tía Mercedes"],
    "fr": ["Claude Monet", "Arsène Lupin", "La Joconde", "Marie-Antoinette", "Maître Renard", "La Cigale", "Marcel"],
    "ru": ["Иван Шишкин", "Сальвадор Дали", "Баба-Яга", "Кот Бегемот", "Воланд", "Маркиза", "Стелла Звёздная"],
    "zh": ["齐白石", "苏东坡", "林黛玉", "刘姥姥", "猪八戒", "琉璃", "朵朵"],
}
# Who in each set knows whom: one's bio names the other (their profileHint asked for it), so the chat pairs them.
STARTER_TIES = (
    ("Carl", "Princess Donut"),
    ("Albrecht Dürer", "Mephisto"), ("Kaiserin Sisi", "Mephisto"), ("Frau Holle", "Schaffnerin Sabine"),
    ("Baron Münchhausen", "Schaffnerin Sabine"), ("Gartenzwerg Gustav", "Albrecht Dürer"),
    ("Diego Velázquez", "Don Quijote"), ("Don Quijote", "La Catrina"), ("La Catrina", "Ratón Pérez"),
    ("Ratón Pérez", "Don Tranquilino"), ("Doña Lucrecia", "Tía Mercedes"), ("Tía Mercedes", "Diego Velázquez"),
    ("Arsène Lupin", "La Joconde"), ("Arsène Lupin", "Marie-Antoinette"), ("Claude Monet", "La Joconde"),
    ("Maître Renard", "La Cigale"), ("La Cigale", "Marcel"), ("Marie-Antoinette", "Marcel"),
    ("Иван Шишкин", "Сальвадор Дали"), ("Кот Бегемот", "Воланд"), ("Маркиза", "Кот Бегемот"),
    ("Баба-Яга", "Кот Бегемот"), ("Стелла Звёздная", "Воланд"),
    ("齐白石", "苏东坡"), ("齐白石", "刘姥姥"), ("林黛玉", "刘姥姥"), ("苏东坡", "猪八戒"), ("琉璃", "猪八戒"),
    ("朵朵", "林黛玉"),
)
PROFILE_SECTIONS = ("Most Known For", "Creativity and Artistic Preferences", "Sense of Humor")  # ai_background_prompt's
# Everyday words, and letters, that only one of the screen languages written in Latin letters uses: which one a text
# is in. The profiles' section titles are English ("Moral and Ethical Orientation"), so a few English words are in all.
LATIN_WORDS = {
    "en": "the and with of his her is was who".split(),
    "de": "der die das und ist nicht mit sie ein eine sich auf im".split(),
    "es": "el los las una con del por y su sus muy".split(),
    "fr": "le les une est et dans avec pour qui sur au aux il elle".split(),
}
LATIN_LETTERS = {"de": "äöüß", "es": "ñáíóú¿¡", "fr": "èêàçùûîôœ"}


def written_in(text: str) -> str:
    """The screen language ``text`` is written in, as far as its alphabet and its everyday words tell."""
    if re.search("[а-яё]", text, re.IGNORECASE):
        return "ru"
    if re.search("[\u4e00-\u9fff]", text):
        return "zh"
    folded = text.casefold()
    words = re.findall(r"\w+", folded)
    score = {code: sum(word in vocabulary for word in words) for code, vocabulary in LATIN_WORDS.items()}
    for code, letters in LATIN_LETTERS.items():
        score[code] += sum(folded.count(letter) for letter in letters)
    return max(score, key=score.__getitem__)


def test_the_ai_characters_that_come_with_the_game(data_dir, run, monkeypatch):
    """A fresh install has a set of AI characters for each screen language (content/characters), ready to play: a
    profile and summary written by the game's own prompts, a portrait, no voice yet. The lists show the set in the
    screen's language, English's in a language without one. Their bios name each other, so the chat's director has
    them turn to each other (chatter.ties), and a restart puts nobody in twice."""
    monkeypatch.setattr(config, "STARTER_CHARACTERS_DIR", config.CONTENT_DIR / "characters")

    async def scenario():
        ctx = await make_context(data_dir)
        assert ctx.characters.starter_languages() == list(STARTER_SETS)
        for language, names in STARTER_SETS.items():
            assert [c["name"] for c in ctx.characters.listed(language)] == names, f"{language}: in their file's order"
        assert [c["name"] for c in ctx.characters.listed("it")] == ENGLISH_SET, "a language without a set: English's"
        everyone = ctx.characters.list()
        assert len(everyone) == sum(map(len, STARTER_SETS.values())), "no set has a name another one has"
        for view in everyone:
            row = ctx.characters.get_row(view["id"])
            language = view["language"]
            assert view["starter"] and view["status"] == "ready" and not view["error"]
            assert view["speaks"] == screen_language(language), f"{view['name']} speaks its set's language"
            assert view["portraitUrl"] and ctx.media.exists(row["portrait_image"])
            with Image.open(ctx.media.path(row["portrait_image"])) as portrait:
                assert portrait.size == config.PORTRAIT_SIZE, f"{view['name']}'s portrait is the library's size"
            assert not view["voice"]["ready"], "a voice comes with its first game"
            assert 0 < len(view["summary"]) <= agents.SUMMARY_MAX and len(view["name"]) <= config.MAX_NAME_LENGTH
            assert all(section in view["background"] for section in PROFILE_SECTIONS), view["name"]
            assert row["portrait_description"] and row["art_style"]
            for text in (view["background"], view["summary"], row["art_style"]):
                assert written_in(text) == language, f"{view['name']} speaks its set's language: {text[:80]}"

        ties = chatter.ties([(c["id"], c["name"], c["background"]) for c in everyone])
        by_name = {c["name"]: c["id"] for c in everyone}
        for one, other in STARTER_TIES:
            assert by_name[other] in ties[by_name[one]], f"{one} and {other} know each other"

        again = AppContext.build(config.Paths.from_data_dir(data_dir), environ=DEMO_ENV)
        assert len(again.characters.list()) == len(everyone), "a restart puts nobody in twice"
        again.db.close()
        await ctx.rooms.shutdown()

    run(scenario())


def _starter_set(folder, language, entries):
    """A set of characters coming with the game, as content/characters keeps them: ``entries`` are (key, name,
    background), each with a small portrait of its own."""
    (folder / language).mkdir(parents=True, exist_ok=True)
    listed = []
    for index, (key, name, background) in enumerate(entries):
        Image.new("RGB", (512, 512), (40 * index, 90, 160)).save(folder / language / f"{key}.jpg", "JPEG")
        listed.append({"key": key, "name": name, "description": f"{name}, who comes with the game.",
                       "summary": f"{name} in one sentence.", "background": background,
                       "portraitDescription": f"{name} smiling.", "artStyle": "Gouache on paper."})
    (folder / f"{language}.json").write_text(json.dumps(listed, ensure_ascii=False), encoding="utf-8")
    return listed


def test_characters_that_come_with_the_game_stay_deleted_and_update_only_while_unchanged(data_dir, run, monkeypatch,
                                                                                          tmp_path):
    """Each character that comes with the game goes into the library once. One called like a character people
    already made stays out (theirs stays); one people deleted never comes back; a newer version replaces one nobody
    changed, and leaves one that was changed (here its description, before they were locked) as it is. A Chattiness of
    its own, from before it was the game's, changes nothing."""
    folder = tmp_path / "characters"
    english = _starter_set(folder, "en", [("ada", "Ada", "Ada paints."), ("bo", "Bo", "Bo sings.")])
    russian = _starter_set(folder, "ru", [("vera", "Вера", "Вера рисует.")])

    async def boot():
        ctx = await make_context(data_dir)
        return ctx

    async def scenario():
        ctx = await boot()  # the folder isn't set yet: an empty library, where people make their own "BO"
        ctx.characters.repo.insert({"id": "theirs", "name": "BO", "description": "", "status": "ready",
                                    "created_at": "2026-11-01T10:00:00.000Z", "updated_at": "2026-11-01T10:00:00.000Z"})
        ctx.db.close()
        monkeypatch.setattr(config, "STARTER_CHARACTERS_DIR", folder)

        ctx = await boot()
        names = {c["name"]: c for c in ctx.characters.list()}
        assert set(names) == {"Ada", "BO", "Вера"}, "their own BO stays, and the Bo that comes with the game stays out"
        assert (names["Ada"]["starter"], names["Ada"]["language"]) == (True, "en")
        assert (names["BO"]["starter"], names["BO"]["language"]) == (False, None)
        assert [c["name"] for c in ctx.characters.listed("en")] == ["Ada", "BO"], "the newest first, people's own too"
        assert [c["name"] for c in ctx.characters.listed("ru")] == ["Вера", "BO"]
        ctx.characters.repo.update(names["Вера"]["id"], description="Моя Вера.")  # changed before they were locked
        ctx.characters.repo.update(names["Ada"]["id"], chattiness="chatty")  # set when each character had its own
        ada_portrait = ctx.characters.get_row(names["Ada"]["id"])["portrait_image"]
        ctx.db.close()

        english[0]["summary"], russian[0]["summary"] = "Ada, newer.", "Вера, новее."
        Image.new("RGB", (512, 512), "white").save(folder / "en" / "ada.jpg", "JPEG")
        (folder / "en.json").write_text(json.dumps(english), encoding="utf-8")
        (folder / "ru.json").write_text(json.dumps(russian, ensure_ascii=False), encoding="utf-8")
        ctx = await boot()
        ada = ctx.characters.get_row(names["Ada"]["id"])
        assert ada["summary"] == "Ada, newer." and ada["portrait_image"] != ada_portrait, "nobody changed Ada"
        assert not ctx.media.exists(ada_portrait), "her old portrait goes"
        vera = ctx.characters.get_row(names["Вера"]["id"])
        assert (vera["summary"], vera["description"]) == ("Вера in one sentence.", "Моя Вера."), "Вера stays as people made her"

        await ctx.characters.delete(names["Ada"]["id"])
        ctx.db.close()
        ctx = await boot()
        assert sorted(c["name"] for c in ctx.characters.list()) == ["BO", "Вера"], "a deleted one never comes back"
        await ctx.rooms.shutdown()

    run(scenario())


def test_characters_that_come_with_the_game_cant_be_edited_but_get_voices_and_updates(data_dir, run, monkeypatch,
                                                                                    tmp_path):
    """A character that comes with the game can't be edited (its name and description, a change asked of AI, a new
    personality or portrait): a newer version of the game may update it, which only happens while it's
    exactly what was put there. Its voice can still be made, its memory reset, and it can be deleted; and a newer
    version still replaces one with a voice, which keeps it."""
    folder = tmp_path / "characters"
    english = _starter_set(folder, "en", [("ada", "Ada", "Ada paints.")])
    monkeypatch.setattr(config, "STARTER_CHARACTERS_DIR", folder)

    async def scenario():
        ctx = await make_context(data_dir)
        ada = ctx.characters.list()[0]
        before = ctx.characters.get_row(ada["id"])
        for change in (
            ctx.characters.update(ada["id"], "Ada Lovelace", "a mathematician", False),
            ctx.characters.update(ada["id"], "Ada", "Ada, who comes with the game.", True),
            ctx.characters.edit(ada["id"], "much more menacing"),
            ctx.characters.regenerate(ada["id"], ["portrait"]),
        ):
            with pytest.raises(LibraryError, match="comes with the game and can't be edited"):
                await change
        assert translate(Msg("{name} comes with the game and can't be edited: a new version of PicturePlayoff may "
                             "update them.", name="Ada"), "ru").startswith("Персонаж Ada входит в игру")
        row = ctx.characters.get_row(ada["id"])
        assert row == before and ada["id"] not in ctx.characters._jobs, "nothing changed, nothing is being made"

        url = await ctx.characters.voice_sample(ada["id"])  # Create voice, on its page
        row = ctx.characters.get_row(ada["id"])
        assert url and row["voice_id"] and ctx.characters.public(row)["voice"]["ready"], "its voice can be made"
        await ctx.memories.reset(ada["id"])  # Reset memory, on its page
        ctx.db.close()

        english[0]["summary"] = "Ada, newer."
        (folder / "en.json").write_text(json.dumps(english), encoding="utf-8")
        ctx = await make_context(data_dir)
        newer = ctx.characters.get_row(ada["id"])
        assert newer["summary"] == "Ada, newer.", "a voice and a reset memory don't keep a newer version out"
        assert newer["voice_id"] == row["voice_id"], "and it keeps its voice"

        await ctx.characters.delete(ada["id"])
        assert not ctx.characters.list(), "it can be deleted"
        await ctx.rooms.shutdown()

    run(scenario())


def test_characters_the_game_no_longer_comes_with_leave_the_library_unless_they_have_a_voice(data_dir, run, monkeypatch,
                                                                                            tmp_path):
    """A newer version that no longer comes with a character takes it out of the library while it's exactly what was put
    there (and a later version may bring it back). One with a voice (it took a voice of the ElevenLabs plan) stays, as
    the person's own: listed with the characters people made, and editable."""
    folder = tmp_path / "characters"
    _starter_set(folder, "en", [("ada", "Ada", "Ada paints."), ("bo", "Bo", "Bo sings.")])
    monkeypatch.setattr(config, "STARTER_CHARACTERS_DIR", folder)

    async def scenario():
        ctx = await make_context(data_dir)
        names = {c["name"]: c for c in ctx.characters.list()}
        ada_portrait = ctx.characters.get_row(names["Ada"]["id"])["portrait_image"]
        await ctx.characters.voice_sample(names["Bo"]["id"])  # Create voice, on Bo's page
        ctx.db.close()

        _starter_set(folder, "en", [("cy", "Cy", "Cy dances.")])  # the next version comes with Cy instead
        ctx = await make_context(data_dir)
        listed = {c["name"]: c for c in ctx.characters.list()}
        assert set(listed) == {"Bo", "Cy"}, "Ada left the library"
        assert not ctx.media.exists(ada_portrait), "and her portrait with her"
        assert listed["Cy"]["starter"] and listed["Bo"]["voice"]["ready"]
        assert not listed["Bo"]["starter"] and listed["Bo"]["language"] is None, "Bo, with a voice, stays as theirs"
        await ctx.characters.update(listed["Bo"]["id"], "Bo", "A singer.", False)
        assert ctx.characters.get_row(listed["Bo"]["id"])["description"] == "A singer.", "theirs now: it can be edited"
        ctx.db.close()

        _starter_set(folder, "en", [("cy", "Cy", "Cy dances."), ("ada", "Ada", "Ada paints.")])
        ctx = await make_context(data_dir)
        assert sorted(c["name"] for c in ctx.characters.list()) == ["Ada", "Bo", "Cy"], "a later version brings Ada back"
        ctx.db.close()

        (folder / "en" / "ada.jpg").unlink()  # a set that still lists Ada, but can't put her in
        ctx = await make_context(data_dir)
        assert sorted(c["name"] for c in ctx.characters.list()) == ["Ada", "Bo", "Cy"], "one a set still lists stays"
        ctx.db.close()
        (folder / "en.json").write_text("[{broken", encoding="utf-8")  # a set that can't be read at all
        ctx = await make_context(data_dir)
        assert sorted(c["name"] for c in ctx.characters.list()) == ["Ada", "Bo", "Cy"], "nothing of it leaves"
        await ctx.rooms.shutdown()

    run(scenario())


def test_each_ai_character_speaks_the_language_of_the_alphabet_its_name_is_written_in(data_dir, run):
    """A character gets its language when it's made, from the alphabet of its name (Latin letters English, Cyrillic
    Russian, kana Japanese…; a name without letters, the screen's language), and its profile is written in it. In a game
    or the Lounge it writes and talks in it wherever the AI language is left to each AI; a game's AI language still
    wins. Renamed in another alphabet, it follows the new name."""
    asked: list[str] = []

    class Recording(DemoTextProvider):
        def generate(self, prompt, **kwargs):
            if kwargs.get("task") == "profile":
                asked.append(prompt)
            return super().generate(prompt, **kwargs)

    async def scenario():
        ctx = await make_context(data_dir)
        recording = Recording()
        ctx.providers.text = lambda: recording
        dali = await ctx.characters.create("Salvador Dalí")
        napoleon = await ctx.characters.create("Наполеон")
        hokusai = await ctx.characters.create("葛飾ほくさい")
        token = i18n.current.set("ru")  # made on a Russian screen
        try:
            number = await ctx.characters.create("42")
        finally:
            i18n.current.reset(token)
        assert [c["speaks"] for c in (dali, napoleon, hokusai, number)] == ["English", "Russian", "Japanese", "Russian"]
        await wait_for(lambda: len(asked) == 4, label="four profiles")
        assert sum("Write all natural-language JSON string values in English." in p for p in asked) == 1
        assert sum("Write all natural-language JSON string values in Russian." in p for p in asked) == 2

        room, host = await ctx.rooms.create("Derek", "session-host")
        player = await room.add_ai(host.id, napoleon["id"], "contestant")
        assert player.speaks == "Russian" and room._persona(player).language == "Russian", "each AI's own"
        await room.update_options(host.id, {"aiLanguage": "German"})
        assert room._persona(player).language == "German", "the game's AI language wins"

        await wait_for(lambda: dali["id"] not in ctx.characters._jobs, label="Dali made")
        await ctx.characters.update(dali["id"], "Сальвадор Дали", "", False)
        assert ctx.characters.public(ctx.characters.get_row(dali["id"]))["speaks"] == "Russian", "renamed in Cyrillic"
        ctx.characters.repo.update(napoleon["id"], speaks="")  # as if made before characters had a language
        ctx.characters.fill_languages()
        assert ctx.characters.get_row(napoleon["id"])["speaks"] == "Russian", "the server fills it in"
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_latin_name_speaks_the_language_of_a_latin_screen():
    """A name in Latin letters made on a French, German or Spanish screen speaks its language; made on any other screen, or
    with no screen to go by, English. Other alphabets decide wherever the name is made."""
    made_on = [language_of_name("Napoléon", screen_language(code)) for code in ("en", "fr", "de", "es", "ru", "zh", None)]
    assert made_on == ["English", "French", "German", "Spanish", "English", "English", "English"]
    assert language_of_name("Napoléon") == "English"
    assert language_of_name("李白", screen_language("fr")) == "Chinese"
    assert language_of_name("Воланд", screen_language("de")) == "Russian"
    assert language_of_name("Dali", "French") == "French", "renamed in Latin letters, a French character stays French"


def test_a_summary_keeps_a_quote_it_ends_with():
    assert agents.unquoted("  “A fashion critic with a razor tongue.”  ") == "A fashion critic with a razor tongue."
    assert agents.unquoted("«Кот, который гуляет сам по себе»") == "Кот, который гуляет сам по себе"
    ending = "Wonderland's furious monarch who screams, 'Off with their heads!'"
    assert agents.unquoted(ending) == ending, "the quote it ends with isn't the sentence's own quotation marks"
    assert agents.unquoted(f'"{ending}"') == ending


def test_characters_from_before_summaries_get_theirs_but_not_from_the_demo(data_dir, run):
    """A character made before characters had a one-sentence summary gets one once the server runs, from its profile.
    The offline demo's AI text doesn't write them: it can't sum up a real character, and its sentence would stay."""

    class Summing(DemoTextProvider):
        id = "summing"

        def generate(self, prompt, **kwargs):
            assert kwargs.get("task") == "character_summary"
            assert "Mira is best known as" in prompt, "it's summed up from its profile"
            return '{"summary": "  “A fashion critic with a razor tongue.”  "}'

    async def scenario():
        ctx = await make_context(data_dir)
        mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
        await wait_for(lambda: ctx.characters.get_row(mira["id"])["status"] == "ready", label="Mira")
        # A job leaves _jobs a loop turn after "ready", and write_missing_summaries skips a character with a job.
        await wait_for(lambda: not ctx.characters._jobs, label="Mira's job")
        assert ctx.characters.get_row(mira["id"])["summary"], "a new character is summed up with its profile"
        ctx.characters.repo.update(mira["id"], summary="")  # as if made before summaries
        await ctx.characters.write_missing_summaries()
        assert ctx.characters.get_row(mira["id"])["summary"] == "", "not with the offline demo's AI text"

        summing = Summing()
        ctx.providers.text = lambda: summing
        ctx.providers.text_ready = lambda: True
        await ctx.characters.write_missing_summaries()
        assert ctx.characters.public(ctx.characters.get_row(mira["id"]))["summary"] == "A fashion critic with a razor tongue."
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_new_ai_players_portrait_reaches_the_lobby(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        character = await ctx.characters.create("Mira", "sarcastic fashion critic")
        player = await room.add_ai(host.id, character["id"], "contestant")
        assert player.avatar_rel is None and player.activity, "the portrait isn't painted yet"
        version = room.version
        await wait_for(lambda: player.avatar_rel is not None, label="portrait in the lobby")
        assert player.activity == "" and player.background
        assert room.version > version, "lobby screens get the new portrait"
        assert build_view(room, host)["players"][1]["avatarUrl"]
        await ctx.rooms.shutdown()

    run(scenario())


def test_ai_players_greet_and_always_answer_the_chat(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
        await wait_for(lambda: ctx.characters.list()[0]["status"] == "ready", label="character")
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-guest")
        mira_player = await room.add_ai(host.id, mira["id"], "contestant")
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        await wait_for(lambda: _chat(room, CHAT_GREETING), label="greeting")
        greeting = _chat(room, CHAT_GREETING)[0]
        assert greeting.player_id == mira_player.id and "Mira" in greeting.text

        for text in ("Good luck everyone!", "Mira, what are you painting first?"):
            await room.post_chat(host.id, text)
            await wait_for(lambda: room.chat[-1].player_id == mira_player.id, label="AI reply")
            reply = room.chat[-1]
            assert reply.text and not reply.no_response and reply.kind == "", "AI players always answer"
        assert not any(m.no_response for m in room.chat)
        with pytest.raises(GameError):
            await room.post_chat(host.id, "   ")
        await ctx.rooms.shutdown()

    run(scenario())


def test_start_waits_while_a_new_ai_player_is_created(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-guest")
        character = await ctx.characters.create("Mira", "sarcastic fashion critic")
        await room.add_ai(host.id, character["id"], "contestant")
        assert room.start_blocker() == "Please wait while Mira is being created."
        assert build_view(room, host)["startBlocker"] == room.start_blocker()
        with pytest.raises(GameError, match="being created"):
            await room.start(host.id)

        await wait_for(lambda: room.start_blocker() == "", label="character ready")
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        await ctx.rooms.shutdown()

    run(scenario())


def test_one_game_at_a_time_per_person(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        with pytest.raises(GameError, match=f"already in a game \\(room {room.code}\\)"):
            await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-guest")
        with pytest.raises(GameError, match="already in a game"):
            await ctx.rooms.create("Anya", "session-guest")
        assert ctx.rooms.summaries("session-host")[0]["active"] is True

        other, _ = await ctx.rooms.create("Sam", "session-sam")
        assert other.code != room.code, "someone else can still host"
        await room.close(host.id)
        again, _ = await ctx.rooms.create("Derek", "session-host")
        assert again.phase == "lobby", "once the game is over, its host can host again"
        await ctx.rooms.shutdown()

    run(scenario())


def test_removing_a_tag_takes_it_off_everyone(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        ctx.people.create("Derek", "", _photo(), None, ["Derek family"])
        ctx.people.create("Anya", "", _photo(), None, ["derek family", "Friends"])
        room, host = await ctx.rooms.create("Host", "session-host")
        await room.update_options(host.id, {"usePeople": True, "peopleTags": ["Derek family", "Friends"]})

        assert ctx.people.remove_tag(" DEREK  family ") == 2
        assert ctx.people.tags() == ["Friends"]
        assert [p["tags"] for p in ctx.people.list()] == [["Friends"], []], "the people stay, only the tag goes"
        await room.forget_people_tag("derek family")
        assert room.options.people_tags == ["Friends"], "the lobby stops using the deleted tag"
        assert ctx.people.remove_tag("Nobody has this") == 0
        with pytest.raises(LibraryError):
            ctx.people.remove_tag("   ")
        await ctx.rooms.shutdown()

    run(scenario())


def test_rematch_keeps_everyone(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        third = await room.add_human("Sam", "session-sam")
        await room.update_options(host.id, {"rounds": 1})
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        await _open_round(room, host)
        await _everyone_draws(room, host, guest, third)
        for player in (host, guest, third):
            await room.vote(player.id, _other_picture(room, player))
        await wait_for(lambda: room.phase == RESULTS, label="results")
        await room.finish(host.id)

        fresh = await ctx.rooms.rematch(room, host.id)
        assert fresh.phase == "lobby"
        assert [p.name for p in fresh.ordered()] == ["Derek", "Anya", "Sam"]
        assert fresh.host.name == "Derek"
        assert fresh.player_for_session(guest.session_hash) is not None, "the guest keeps their seat"
        await ctx.rooms.shutdown()

    run(scenario())


def test_team_colors_are_picked_for_everyone(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        for index in range(8):
            await room.add_human(f"Guest {index}", f"session-{index}")
        colors = [player.color for player in room.ordered()]
        assert len(set(colors)) == len(colors) and set(colors) <= set(PLAYER_COLORS), "nobody shares a color"
        await room.update_player(host.id, {"color": colors[1]})
        assert host.color == colors[0], "nobody picks their own"
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_new_game_starts_with_the_hosts_last_settings(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        family = ctx.topics.create_deck("Family night", ["Grandma's birthday"])
        room, host = await ctx.rooms.create("Derek", "session-host")
        assert room.options.rounds == config.DEFAULT_ROUNDS == 4 and family["id"] in room.options.topic_decks
        mira = await ctx.characters.create("Mira")
        settings = {
            "rounds": 3, "timer": True, "timerMinutes": 5, "gameplay": "style_each_round", "usePeople": True,
            "aiLanguage": "German", "topicDecks": ["starter:en"], "aiPictures": "artistic", "chattiness": "quiet",
        }
        await room.update_options(host.id, settings)
        await room.add_ai(host.id, mira["id"], "observer")
        await room.close(host.id)
        office = ctx.topics.create_deck("Office party", ["The printer strikes back"])

        again, host = await ctx.rooms.create("Derek", "session-host")
        options = again.options.as_dict()
        assert {key: options[key] for key in settings if key != "topicDecks"} == {
            key: value for key, value in settings.items() if key != "topicDecks"
        }, "the host's last settings"
        assert options["topicDecks"] == ["starter:en", office["id"]], "a deck left out stays out; one made since is in"
        assert [p.character_id for p in again.observers()] == [mira["id"]], "and the same commentator"
        other, _ = await ctx.rooms.create("Olga", "session-olga")
        assert other.options.as_dict() == {**options, **{
            "rounds": 4, "timer": False, "timerMinutes": 3, "gameplay": "default", "usePeople": False, "aiLanguage": "",
            "topicDecks": ["starter:en", family["id"], office["id"]], "aiPictures": "humorous", "chattiness": "normal",
        }}, "another browser's game starts as a new game does"
        assert not other.observers()

        await again.close(host.id)
        russian, _ = await ctx.rooms.create("Derek", "session-host", "Russian", "ru")
        assert russian.options.ai_language == "Russian", "another screen language: the AI language follows it"
        assert russian.options.topic_decks == ["starter:ru", office["id"]], "and so does the only Starter deck"
        assert russian.options.rounds == 3

        junk = {"options": {
            "rounds": 99, "timer": "yes", "timerMinutes": "lots", "gameplay": "chaos", "usePeople": 1,
            "peopleTags": ["Nobody here"], "styleThemes": ["theme:Nowhere"], "topicDecks": ["gone"], "videos": True,
            "aiPictures": "spicy", "chattiness": "loud",
        }, "language": "en", "decks": "?"}
        fresh = RoomOptions(topic_decks=ctx.topics.default_decks("en"))
        assert ctx.rooms.remembered(fresh, junk, "en").as_dict() == fresh.as_dict(), (
            "what doesn't hold any more is as in a new game, and videos need their AI service set up"
        )
        for before in ("roast", "default"):  # how it was saved while it was the Roast mode switch
            saved = {"options": {"aiPictures": before}, "language": "en"}
            assert ctx.rooms.remembered(fresh, saved, "en").ai_pictures == "humorous", "Humorous is the default now"
        await ctx.rooms.shutdown()

    run(scenario())


def test_remembered_rounds_left_at_the_default_follow_a_new_one(data_dir, run):
    """A host's saved settings say which default rounds they were saved under: rounds still at it follow this version's
    default, so the 6 rounds every game had before December 2026 become 4. Only a number the host picked is kept."""

    async def scenario():
        ctx = await make_context(data_dir)
        fresh = RoomOptions(topic_decks=ctx.topics.default_decks("en"))

        def rounds(saved: dict) -> int:
            return ctx.rooms.remembered(fresh, saved, "en").rounds

        assert rounds({"options": {"rounds": 6}, "language": "en"}) == 4, "saved before: 6 was the default then"
        assert rounds({"options": {"rounds": 3}, "language": "en"}) == 3, "a number the host picked"
        assert rounds({"options": {"rounds": 6}, "defaultRounds": 4, "language": "en"}) == 6, "picked once it was 4"
        assert rounds({"options": {"rounds": 4}, "defaultRounds": 4, "language": "en"}) == config.DEFAULT_ROUNDS

        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.update_options(host.id, {"rounds": 7})
        assert ctx.games.host_settings("session-host")["defaultRounds"] == config.DEFAULT_ROUNDS
        await ctx.rooms.shutdown()

    run(scenario())


def test_restore_defaults_puts_the_lobby_back_as_a_new_game_starts(data_dir, run):
    """The lobby's Restore defaults: every game setting as a new game has it, in the host's screen language, and the
    commentator leaves (off is its default). The AI players stay, and the host's next game starts this way too."""

    async def scenario():
        ctx = await make_context(data_dir)
        mira = await ctx.characters.create("Mira")
        iris = await ctx.characters.create("Iris", role="observer")
        family = ctx.topics.create_deck("Family night", ["Grandma's birthday"])
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        await room.add_ai(host.id, mira["id"], "contestant")
        await room.add_ai(host.id, iris["id"], "observer")
        await room.update_options(host.id, {
            "rounds": 9, "timer": True, "timerMinutes": 7, "gameplay": "style_each_round", "usePeople": True,
            "aiLanguage": "German", "topicDecks": ["starter:en"], "styleThemes": ["custom"], "aiPictures": "artistic",
            "chattiness": "chatty",
        })
        with pytest.raises(GameError, match="Only the host"):
            await room.restore_defaults(guest.id)

        await room.restore_defaults(host.id, "Russian", "ru")
        assert room.options.as_dict() == RoomOptions(
            ai_language="Russian", topic_decks=["starter:ru", family["id"]]
        ).as_dict(), "as a new game starts on a Russian screen"
        assert not room.observers(), "the commentator leaves"
        assert [p.character_id for p in room.ai_players()] == [mira["id"]], "the AI players stay"
        saved = ctx.db.fetchone("SELECT total_rounds, options FROM games WHERE id = ?", (room.game_id,))
        assert saved["total_rounds"] == config.DEFAULT_ROUNDS and json.loads(saved["options"]) == room.options.as_dict()

        await room.close(host.id)
        again, host = await ctx.rooms.create("Derek", "session-host", "Russian", "ru")
        assert again.options.as_dict() == room.options.as_dict() and not again.observers(), "and so does the next game"
        await again.close(host.id)

        ctx2, started, host2, _, _ = await _three_humans(data_dir)
        with pytest.raises(GameError, match="locked"):
            await started.restore_defaults(host2.id)
        await ctx.rooms.shutdown()
        await ctx2.rooms.shutdown()

    run(scenario())


def test_back_to_home_after_the_crowning_sends_everyone_home(data_dir, run):
    """After the crowning, the host's Back to Home closes the room: there's no next game, and every player's
    screen goes back to the home page. A game ended earlier just says it's over."""

    async def scenario():
        ctx, room, host, guest, third = await _three_humans(data_dir, rounds=1)
        await _open_round(room, host)
        await _everyone_draws(room, host, guest, third)
        for player in (host, guest, third):
            await room.vote(player.id, _other_picture(room, player))
        await wait_for(lambda: room.phase == RESULTS, label="results")
        await room.finish(host.id)
        assert build_view(room, guest)["sentHome"] is False
        with pytest.raises(GameError, match="Only the host"):
            await room.close(guest.id)

        await room.close(host.id)
        view = build_view(room, guest)
        assert view["phase"] == "closed" and view["sentHome"] is True, "everyone goes back to the home page"
        assert view["closedReason"] == "The host ended the game."
        with pytest.raises(GameError, match="rematch"):
            await ctx.rooms.rematch(room, host.id)

        other, other_host = await ctx.rooms.create("Vera", "session-vera")
        await other.close(other_host.id)
        assert build_view(other, other_host)["sentHome"] is False
        await ctx.rooms.shutdown()

    run(scenario())


def test_lobby_rules(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        assert room.start_blocker() == (
            "You need at least 3 players to start. Add 2 more players: invite people with the URL or QR code, "
            "or add AI players."
        ), "the lobby says exactly what's missing"
        with pytest.raises(GameError):
            await room.add_human("derek", "session-other")  # names are unique, ignoring case
        guest = await room.add_human("Anya", "session-guest")
        assert "Add 1 more player:" in room.start_blocker()
        with pytest.raises(GameError, match="at least 3 players"):
            await room.start(host.id)
        await room.add_human("Sam", "session-sam")
        assert room.start_blocker() == ""
        with pytest.raises(GameError):
            await room.start(guest.id)  # only the host starts the game
        with pytest.raises(GameError):
            await room.update_options(host.id, {"rounds": 99})
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_lobby_names_the_company_to_set_up(data_dir, run):
    """When a key is what stands in the way of starting, the lobby says whose: its button opens that company's
    setup page (/setup/<company>), and none when the fix isn't a key."""
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-anya")
        await room.add_human("Sam", "session-sam")
        assert room.setup_needed() == "" and build_view(room, host)["startBlockerSetup"] == ""
        await room.update_options(host.id, {"voices": True})
        ctx.settings.update({"text_provider": "google", "image_provider": "google"})
        assert room.start_blocker() and room.setup_needed() == "google", "text and pictures come first"
        ctx.settings.update({"google_api_key": "AQ.test-key-1234567890"})
        assert room.setup_needed() == "elevenlabs", "then the voices"
        assert build_view(room, host)["startBlockerSetup"] == "elevenlabs"
        await ctx.rooms.shutdown()

    run(scenario())


def test_an_ai_players_scene_is_asked_for_in_the_games_language():
    """The language once more where the answer is asked for: with only "Write your output in Spanish." up above, Gemini
    wrote 16 of 28 descriptions in English (2026-12-10), and 0 of 28 with it. Without a language, the original."""
    spanish = prompts.ai_image_prompt("Mira", "Mira loves hats.", "Pizza", "none", language="Spanish")
    asked = json.loads(spanish.split("RETURN JSON ONLY:")[1])
    assert asked["prompt"] == "The image-generation prompt in Spanish (about 100 - 160 words)."
    assert asked["why"].startswith("A couple of conversational in-character sentences in Spanish (about 50 to 60 words)")
    assert "Write your output in Spanish." in spanish, "the rule stays where it was"
    plain = prompts.ai_image_prompt("Mira", "Mira loves hats.", "Pizza", "none")
    assert json.loads(plain.split("RETURN JSON ONLY:")[1])["prompt"] == "The image-generation prompt (about 100 - 160 words)."
    names_language = ("Write your output in the same language used for the AI contestant name above. For example, if"
                      " the name is written in Russian, write in Russian. If the language is unclear, use English.")
    unnamed = spanish.replace(" in Spanish (", " (").replace("Write your output in Spanish.", names_language)
    assert unnamed == plain, "nothing else changes"


def test_prompts_keep_the_names_language_unless_the_host_picks_one():
    default = prompts.ai_topic_prompt("Mira", "A critic.", "none")
    assert "same language used for the AI contestant name above" in default
    spanish = prompts.ai_topic_prompt("Mira", "A critic.", "none", "Spanish")
    assert "Write your output in Spanish." in spanish and "same language used for" not in spanish

    vote = prompts.ai_vote_prompt("Mira", "A critic.", "Cats", "1. submission_id=a", "none", "", "Spanish")
    assert "JSON string values in Spanish" in vote and "submission_id exactly" in vote
    observe = prompts.ai_observer_commentary_prompt("Iris", "A critic.", "Cats", "1. x", "none", "", "Spanish")
    assert "JSON string values in Spanish" in observe

    assert "Spanish" not in prompts.ai_chat_system_prompt("Mira", "Mira", "A critic."), "no language rule by default"
    assert "Write every message in Spanish" in prompts.ai_chat_system_prompt("Mira", "Mira", "A critic.", language="Spanish")
    for build in (prompts.ai_greeting_user_prompt, prompts.ai_final_user_prompt):
        args = ("context", "chat") if build is prompts.ai_greeting_user_prompt else ("context", "results", "chat")
        assert "same language used for your character name" in build(*args)
        assert "Write the message in Spanish." in build(*args, language="Spanish")


def test_ai_players_speak_the_language_the_host_picks(data_dir, run, monkeypatch):
    seen: list[tuple[str, str]] = []
    original = DemoTextProvider.generate

    def spy(self, prompt, **kwargs):
        seen.append((kwargs.get("task", ""), f"{kwargs.get('system') or ''}\n{prompt}"))
        return original(self, prompt, **kwargs)

    monkeypatch.setattr(DemoTextProvider, "generate", spy)

    async def scenario():
        ctx = await make_context(data_dir)
        mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
        await wait_for(lambda: ctx.characters.list()[0]["status"] == "ready", label="character")
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        mira_player = await room.add_ai(host.id, mira["id"], "contestant")
        await room.update_options(host.id, {"rounds": 1, "aiLanguage": "  Español\n"})
        assert room.options.ai_language == "Español", "the language is one tidy line"
        assert build_view(room, guest)["options"]["aiLanguage"] == "Español"
        seen.clear()  # the character's profile was written before the game picked a language

        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        with pytest.raises(GameError, match="locked"):
            await room.update_options(host.id, {"aiLanguage": "German"})
        await wait_for(lambda: _chat(room, CHAT_GREETING), label="greeting")

        await _open_round(room, host)
        await room.submit_prompt(host.id, "A teapot sailing across a lake", [])
        await room.submit_prompt(guest.id, "Penguins playing chess", [])
        await wait_for(lambda: room.phase == VOTING, label="voting")
        await wait_for(lambda: mira_player.id in room.current.votes, label="AI vote")

        asked = {task: text for task, text in seen}
        assert {"greeting", "scene", "vote"} <= set(asked)
        assert "Write every message in Español" in asked["greeting"]
        assert "Write your output in Español." in asked["scene"]
        assert "JSON string values in Español" in asked["vote"]
        assert not any("same language used for" in text for text in asked.values())
        await ctx.rooms.shutdown()

    run(scenario())


def _hold_pictures(room, should_hold, result=None):
    """Make some pictures wait until the returned event is set; then they come out as ``result``
    (``(None, error)`` to fail), or are painted as usual."""
    gate = asyncio.Event()
    render = room._render

    async def held(round_id, player, prompt, people, art):
        if should_hold(player, prompt):
            await gate.wait()
            if result is not None:
                return result
        return await render(round_id, player, prompt, people, art)

    room._render = held
    return gate


def test_a_time_limit_sends_what_people_wrote(data_dir, run, monkeypatch):
    """When the writing time runs out, whatever each player has typed is sent; an empty box sends the topic.
    After that nobody starts a picture, and one that fails is skipped so the round goes on."""
    monkeypatch.setattr(room_module, "SECONDS_PER_MINUTE", 0.3)  # the test's minutes are short
    monkeypatch.setattr(room_module, "TIMER_GRACE_SECONDS", 0)

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        third = await room.add_human("Sam", "session-sam")
        assert room.options.timer is False and room.options.timer_minutes == 3, "off by default, 3 minutes when on"
        for minutes in (0, 1000):
            with pytest.raises(GameError, match="between 1 and 999 minutes"):
                await room.update_options(host.id, {"timerMinutes": minutes})
        await room.update_options(host.id, {"rounds": 1, "timer": True, "timerMinutes": 2})
        assert build_view(room, guest)["options"]["timerMinutes"] == 2
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        await _open_round(room, host, "A day at the beach")
        current = room.current

        timer = build_view(room, guest)["round"]["timer"]
        assert timer["seconds"] == 120 and 0 < timer["endsInMs"] <= 600 and timer["timeUp"] is False
        gate = _hold_pictures(room, lambda player, prompt: player.id == third.id, (None, Msg("Sam's picture failed.")))
        await room.submit_prompt(host.id, "A sandcastle on fire", [])
        await room.save_draft(guest.id, "A crab running a lemonade stand", [])
        assert build_view(room, guest)["round"]["mine"]["draft"] == "A crab running a lemonade stand", "a reload keeps it"
        assert "lemonade" not in json.dumps(build_view(room, host)), "nobody else sees what someone is writing"

        await wait_for(lambda: current.time_up, label="time's up")
        assert current.auto_sent == {guest.id, third.id}, "the host had sent theirs already"
        assert current.locked, "everyone has a picture on the way, so nobody retakes"
        sam = build_view(room, third)["round"]["mine"]
        assert sam["autoSent"] and sam["generating"] and sam["pendingPrompt"] == "A day at the beach. Make it fun and interesting."
        with pytest.raises(GameError, match="Time's up"):
            await room.submit_prompt(third.id, "A late idea", [])
        await wait_for(lambda: guest.id in current.submissions, label="Anya's picture")
        assert current.submissions[guest.id].prompt == "A crab running a lemonade stand"
        assert room.phase == DRAWING, "voting waits for Sam's picture"

        gate.set()  # Sam's picture fails: after time's up, the round goes on without it
        await wait_for(lambda: room.phase == VOTING, label="voting")
        assert third.id in current.skipped and third.id not in current.submissions
        assert len(build_view(room, third)["round"]["ballot"]) == 2
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_topic_stands_in_for_an_empty_description():
    assert room_module.topic_prompt("A day at the beach") == "A day at the beach. Make it fun and interesting."
    assert room_module.topic_prompt("What's in the box?") == "What's in the box? Make it fun and interesting."
    assert room_module.topic_prompt("") == "Make it fun and interesting."


def test_a_failed_retake_keeps_the_first_picture_and_voting_still_starts(data_dir, run):
    async def scenario():
        ctx, room, host, guest, third = await _three_humans(data_dir)
        await _open_round(room, host)
        current = room.current
        await room.submit_prompt(host.id, "First idea", [])
        await wait_for(lambda: host.id in current.submissions, label="host picture")
        failed = (None, Msg("The picture could not be created: {detail}", detail="busy"))
        gate = _hold_pictures(room, lambda player, prompt: prompt == "Retake idea", failed)

        await room.submit_prompt(host.id, "Retake idea", [])
        await room.submit_prompt(guest.id, "Guest idea", [])
        await room.submit_prompt(third.id, "Sam's idea", [])
        await wait_for(lambda: guest.id in current.submissions and third.id in current.submissions, label="guests")
        assert room.phase == DRAWING, "voting waits for the host's retake"
        gate.set()
        await wait_for(lambda: room.phase == VOTING, label="voting")
        assert current.submissions[host.id].prompt == "First idea"
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_blocked_picture_says_whether_the_prompt_or_the_picture_was_blocked(data_dir, run, monkeypatch):
    """A finished picture the safety filter threw away may pass another time; a refused prompt needs other words.
    Either way the player hears why, when the provider says, in their own language."""
    async def scenario():
        ctx, room, host, guest, third = await _three_humans(data_dir)
        verdicts = {
            "A duel at dawn": ContentBlocked("OpenAI's safety system blocked the finished picture (violence).",
                                             stage="output", categories=["violence"]),
            "Something edgy": ContentBlocked("Google's safety filter blocked the prompt (SAFETY).", stage="input"),
        }

        def refuse(prompt, **kwargs):
            raise next(verdict for idea, verdict in verdicts.items() if idea in prompt)

        monkeypatch.setattr(ctx.providers.image(), "generate_scene", refuse)
        await _open_round(room, host)
        current = room.current
        await room.submit_prompt(host.id, "A duel at dawn", [])
        await room.submit_prompt(guest.id, "Something edgy", [])
        await wait_for(lambda: host.id in current.errors and guest.id in current.errors, label="refused")
        assert current.errors[host.id] == (
            "The AI's safety filter blocked the finished picture. Try again, or describe it a little differently. "
            "Flagged as: violence"
        )
        assert translate(current.errors[host.id], "ru").endswith("Причина: violence")
        assert current.errors[guest.id] == "The AI's safety filter blocked this prompt. Try describing it differently."
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_refused_picture_gets_one_more_go_asked_to_be_safe_for_work(data_dir, run, monkeypatch):
    """The filters refuse innocent party pictures too. A refused picture, or one the model stopped without saying why
    (Gemini's IMAGE_OTHER), is asked once more with one sentence at the end of its prompt: asked again as it was, it was
    nearly always refused again. The player's description stays theirs, and other failures aren't asked again."""
    asked_ai = _spy_on_ai_text(monkeypatch)

    async def scenario():
        ctx, room, host, guest, third = await _three_humans(data_dir)
        image = ctx.providers.image()
        painter = image.generate_scene
        refusals = {
            "A zombie at the office party": [ContentBlocked("OpenAI's safety system blocked the finished picture.",
                                                            stage="output", categories=["violence"])],
            "A day at the beach": [NoPicture("Gemini did not return an image (it stopped with IMAGE_OTHER).")],
            "A bank heist": [ProviderError("The picture model is down."), ProviderError("The picture model is down.")],
        }
        asked: list[str] = []

        def paint(prompt, **kwargs):
            asked.append(prompt)
            waiting = next(errors for idea, errors in refusals.items() if idea in prompt)
            if waiting:
                raise waiting.pop(0)
            return painter(prompt, **kwargs)

        monkeypatch.setattr(image, "generate_scene", paint)
        await _open_round(room, host)
        current = room.current
        for player, idea in zip((host, guest, third), refusals, strict=True):
            await room.submit_prompt(player.id, idea, [])
        await wait_for(lambda: {host.id, guest.id} <= set(current.submissions) and third.id in current.errors,
                       label="painted")
        for idea in ("A zombie at the office party", "A day at the beach"):
            assert [prompt for prompt in asked if idea in prompt] == [idea, f"{idea}\n\n{prompts.SAFE_PICTURE}"]
        assert current.submissions[host.id].prompt == "A zombie at the office party", "the description stays theirs"
        assert [prompt for prompt in asked if "heist" in prompt] == ["A bank heist"], "only refusals are asked again"
        assert current.errors[third.id] == "The picture could not be created: The picture model is down."
        assert "safe_rewrite" not in {task for task, _ in asked_ai}, "a finished picture refused keeps its words"
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_picture_refused_twice_is_asked_for_in_other_words(data_dir, run, monkeypatch):
    """A prompt refused for its words still has them with a sentence added: OpenAI refused "a bikini" next to a
    person's photo whatever followed. Nor does a sentence say how a scene stays decent: an outdoor shower behind a
    curtain was painted and thrown away, with the sentence too. So when the sentence's go is refused as well, AI
    rewrites the description (the same people, scene and core idea, in harmless words) for a last go, on its own: no
    sentence after it. It comes last because it tones down more of the scene. The player's description stays theirs,
    and a rewrite that fails ends the tries with the refusal."""
    asked_ai = _spy_on_ai_text(monkeypatch)
    rewrite = DemoTextProvider._task_safe_rewrite

    def flaky_rewrite(self, prompt, system):
        if "tiny" in prompt:
            raise TransientProviderError("The text model is busy.")
        return rewrite(self, prompt, system)

    monkeypatch.setattr(DemoTextProvider, "_task_safe_rewrite", flaky_rewrite)

    async def scenario():
        ctx, room, host, guest, third = await _three_humans(data_dir)
        image = ctx.providers.image()
        painter = image.generate_scene
        refused = ContentBlocked("OpenAI's safety system blocked the prompt (sexual).", stage="input",
                                 categories=["sexual"])
        thrown_away = ContentBlocked("OpenAI's safety system blocked the finished picture (sexual).", stage="output",
                                     categories=["sexual"])
        asked: list[str] = []

        def paint(prompt, **kwargs):
            asked.append(prompt)
            if "Everyone is dressed for the occasion" in prompt:
                return painter(prompt, **kwargs)  # AI's rewrite: the demo's adds that line
            if "bikini" in prompt:
                raise refused  # the words
            if "shower" in prompt:
                raise thrown_away  # the picture painted from them
            return painter(prompt, **kwargs)

        monkeypatch.setattr(image, "generate_scene", paint)
        await _open_round(room, host)
        current = room.current
        await room.submit_prompt(host.id, "Susan is in a bikini", [])
        await room.submit_prompt(guest.id, "The mayor is in a tiny bikini", [])
        await room.submit_prompt(third.id, "Susan takes an outdoor shower behind a curtain", [])
        await wait_for(lambda: {host.id, third.id} <= set(current.submissions) and guest.id in current.errors,
                       label="painted")
        for idea, label in (("Susan is in a bikini", "the words"), ("Susan takes an outdoor shower behind a curtain",
                                                                    "the picture")):
            assert [prompt for prompt in asked if idea in prompt] == [
                idea, f"{idea}\n\n{prompts.SAFE_PICTURE}",
                f"{idea}. Everyone is dressed for the occasion, and nobody gets hurt.",
            ], f"{label} refused: as written, with the sentence, then AI's rewrite (the demo's) alone"
        assert [prompt for prompt in asked if "mayor" in prompt] == [
            "The mayor is in a tiny bikini", f"The mayor is in a tiny bikini\n\n{prompts.SAFE_PICTURE}"
        ], "no rewrite, no third go"
        assert current.errors[guest.id] == (
            "The AI's safety filter blocked this prompt. Try describing it differently. Flagged as: sexual"
        )
        rewrites = [request for task, request in asked_ai if task == "safe_rewrite"]
        assert len(rewrites) == 3
        assert any(request.endswith(f"{prompts.SAFE_REWRITE_HEADING}\nSusan is in a bikini") for request in rewrites)
        assert current.submissions[host.id].prompt == "Susan is in a bikini", "the description stays theirs"
        await ctx.rooms.shutdown()

    run(scenario())


class _Video(VideoProvider):
    """A winner video provider that answers at once, or once ``gate`` is set (it's called in a worker thread). It
    takes the winning picture with up to ``photos`` of the people in it, and keeps what it got."""

    def __init__(self, gate: threading.Event | None = None, photos: int = 6):
        self.gate = gate
        self.photos = photos
        self.calls = 0
        self.requests: list[VideoRequest] = []

    def max_references(self):
        return self.photos

    def generate_video(self, request):
        self.calls += 1
        self.requests.append(request)
        if self.gate is not None:
            self.gate.wait(5)
        return b"\x00\x00\x00\x18ftypmp42 not really a video"


def _with_videos(ctx, monkeypatch, provider: _Video | None = None) -> None:
    provider = provider or _Video()
    monkeypatch.setattr(ctx.providers, "video", lambda: provider)
    monkeypatch.setattr(ctx.providers, "video_ready", lambda: True)


async def _play_video_round(room, host, winner, others, topic: str = "Robots at a tea party") -> None:
    """Everyone draws, and ``winner`` takes the round: the others vote for them, and they vote for the first other."""
    await _open_round(room, host, topic)
    await _everyone_draws(room, winner, *others)
    pictures = room.current.submissions
    for voter in others:
        await room.vote(voter.id, pictures[winner.id].id)
    await room.vote(winner.id, pictures[others[0].id].id)
    await wait_for(lambda: room.phase == RESULTS, label="results")


async def _video_game(data_dir, monkeypatch, rounds: int = 2, provider: _Video | None = None):
    ctx = await make_context(data_dir)
    _with_videos(ctx, monkeypatch, provider)
    room, host = await ctx.rooms.create("Derek", "session-host")
    guest = await room.add_human("Anya", "session-guest")
    third = await room.add_human("Sam", "session-sam")
    await room.update_options(host.id, {"rounds": rounds, "videos": True})
    await room.start(host.id)
    await wait_for(lambda: room.phase == READY, label="ready")
    return ctx, room, host, guest, third


def test_winner_videos_need_the_key_of_the_ai_that_makes_them(data_dir, run):
    """Google makes the winner videos unless Settings picks Grok. Until that AI has its key, a game with videos
    on can't start, and the lobby says which key is missing, with a way to Settings."""

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-guest")
        await room.add_human("Sam", "session-sam")
        await room.update_options(host.id, {"videos": True})
        assert room.start_blocker() == (
            "Google Gemini is selected for winner videos, but its API key isn't saved in Settings. "
            "Add it there or switch videos off."
        )
        assert build_view(room, host)["startBlockerSettings"] is True, "the lobby links to Settings"
        ctx.settings.update({"video_provider": "xai"})
        assert room.start_blocker().startswith("xAI Grok is selected for winner videos")
        ctx.settings.update({"xai_api_key": "xai-test-key-123456"})
        assert room.start_blocker() == ""
        assert isinstance(ctx.providers.video(), XAIVideoProvider)
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_winning_picture_becomes_the_highlight_video(data_dir, run, monkeypatch):
    """Nobody picks it: the winning picture's video starts with the results. When it's ready, the chat says so."""

    async def scenario():
        ctx, room, host, guest, third = await _video_game(data_dir, monkeypatch)
        await _play_video_round(room, host, guest, (host, third))
        current = room.current
        winning = current.submissions[guest.id]
        video = build_view(room, third)["round"]["results"]["video"]
        assert video["status"] in ("generating", "ready") and video["playerId"] == guest.id
        assert video["submissionId"] == winning.id
        assert not {"pickerIds", "chosenBy", "endsInMs"} & set(video), "there's no pick to wait for"
        await wait_for(lambda: _chat(room, CHAT_VIDEO), label="the video's message")

        message = _chat(room, CHAT_VIDEO)[0]
        assert current.video["status"] == "ready"
        saved = ctx.db.fetchone("SELECT video_status, video_submission_id FROM rounds WHERE id = ?", (current.id,))
        assert saved == {"video_status": "ready", "video_submission_id": winning.id}, "the gallery keeps it"
        assert message.player_id is None, "the game itself says it"
        assert message.text == "The highlight video of Anya's winning picture from round 1 is ready. Watch it in this game's Gallery."
        assert translate(message.text, "ru").startswith("Видео по победной картинке игрока Anya из раунда 1 готово.")
        shown = next(m for m in build_view(room, host)["chat"]["messages"] if m["id"] == message.id)
        assert shown["kind"] == CHAT_VIDEO and shown["round"] == 1 and shown["picture"]["id"] == winning.id
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_crowning_waits_for_the_highlight_videos(data_dir, run, monkeypatch):
    """The next round doesn't wait for a video, but the crowning waits for every one still being made: once the
    champion is crowned, the room may close and take an unfinished video with it."""

    async def scenario():
        gate = threading.Event()
        provider = _Video(gate)
        ctx, room, host, guest, third = await _video_game(data_dir, monkeypatch, provider=provider)
        await _play_video_round(room, host, guest, (host, third))
        first = room.current
        assert build_view(room, host)["videosPending"] == [1]
        await _play_video_round(room, host, third, (host, guest), "Robots on holiday")  # the game goes on meanwhile
        second = room.current
        await wait_for(lambda: provider.calls == 2, label="both videos started")
        assert build_view(room, guest)["videosPending"] == [1, 2], "everyone sees what the crowning waits for"
        with pytest.raises(GameError, match="The highlight video is still being made"):
            await room.finish(host.id)
        assert room.phase == RESULTS

        gate.set()
        await wait_for(lambda: len(_chat(room, CHAT_VIDEO)) == 2, label="both videos")
        assert (first.video["status"], second.video["status"]) == ("ready", "ready")
        assert build_view(room, host)["videosPending"] == []
        await room.finish(host.id)
        assert room.phase == FINAL and "videosPending" not in build_view(room, host)
        await ctx.rooms.shutdown()

    run(scenario())


class _FlakyVideo(_Video):
    """A winner video provider that fails its first ``failures`` requests (with ``error``), then answers."""

    def __init__(self, failures: int, error: Exception | None = None):
        super().__init__()
        self.failures = failures
        self.error = error or ProviderError("Gemini video generation ended with status failed: the request was blocked.")

    def generate_video(self, request):
        if self.calls + 1 <= self.failures:
            self.calls += 1
            self.requests.append(request)
            raise self.error
        return super().generate_video(request)


async def _failing_video_round(data_dir, monkeypatch, provider: _FlakyVideo):
    """Anya wins a one-round game, and her picture's video is made by ``provider``."""
    ctx, room, host, guest, third = await _video_game(data_dir, monkeypatch, rounds=1)
    monkeypatch.setattr(ctx.providers, "video", lambda: provider)
    monkeypatch.setattr(room_module, "VIDEO_RETRY_DELAY_SECONDS", 0)
    await _play_video_round(room, host, guest, (host, third))
    return ctx, room, host, room.current


def test_a_failed_highlight_video_gets_a_second_try(data_dir, run, monkeypatch):
    """The video model sometimes fails a request at random (its moderation most of all): it's asked once more."""

    async def scenario():
        flaky = _FlakyVideo(failures=1)
        ctx, room, host, current = await _failing_video_round(data_dir, monkeypatch, flaky)
        await wait_for(lambda: _chat(room, CHAT_VIDEO), label="the video's message")
        assert flaky.calls == 2 and current.video["status"] == "ready"
        assert build_view(room, host)["round"]["results"]["video"]["attempt"] == 2, "the results say it tried again"
        assert not _chat(room, CHAT_VIDEO_FAILED)
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_highlight_video_that_fails_twice_says_so_in_the_chat(data_dir, run, monkeypatch):
    """Simply, so nobody waits for it: the results and the Gallery show the video model's error."""

    async def scenario():
        flaky = _FlakyVideo(failures=2)
        ctx, room, host, current = await _failing_video_round(data_dir, monkeypatch, flaky)
        await wait_for(lambda: current.video["status"] == "failed", label="the video to fail")
        assert flaky.calls == 2, "two tries, no more"
        assert build_view(room, host)["round"]["results"]["video"]["error"].endswith("the request was blocked.")
        saved = ctx.db.fetchone("SELECT video_status, video_error FROM rounds WHERE id = ?", (current.id,))
        assert saved["video_status"] == "failed" and saved["video_error"].endswith("the request was blocked."), (
            "the gallery shows why"
        )
        assert not _chat(room, CHAT_VIDEO), "no video, no message that it's ready"
        [message] = _chat(room, CHAT_VIDEO_FAILED)
        assert message.player_id is None and message.round_number == 1
        assert message.text == (
            "The highlight video of Anya's winning picture from round 1 couldn't be made. The Gallery says why."
        ), "a simple line: the error itself stays out of the chat"
        assert translate(message.text, "ru").startswith("Не удалось сделать видео по победной картинке игрока Anya")
        shown = next(m for m in build_view(room, host)["chat"]["messages"] if m["id"] == message.id)
        assert shown["kind"] == CHAT_VIDEO_FAILED and shown["picture"]["id"] == current.submissions[current.winners[0]].id
        await room.finish(host.id)  # a video that couldn't be made doesn't hold up the crowning
        assert room.phase == FINAL
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_highlight_video_without_a_key_is_not_tried_again(data_dir, run, monkeypatch):
    """A missing key fails the same way every time."""

    async def scenario():
        flaky = _FlakyVideo(failures=2, error=ProviderNotConfigured("Add your Google AI (Gemini) API key in Settings."))
        ctx, room, host, current = await _failing_video_round(data_dir, monkeypatch, flaky)
        await wait_for(lambda: current.video["status"] == "failed", label="the video to fail")
        assert flaky.calls == 1
        assert len(_chat(room, CHAT_VIDEO_FAILED)) == 1
        await ctx.rooms.shutdown()

    run(scenario())


async def _people_video_round(data_dir, monkeypatch, provider: _Video):
    """A one-round game with people in the pictures and winner videos, which Anya wins with Grandma and Bob in her
    picture: ``(ctx, room, Anya's picture)`` once the results are in."""
    ctx = await make_context(data_dir)
    _with_videos(ctx, monkeypatch, provider)
    monkeypatch.setattr(room_module, "VIDEO_RETRY_DELAY_SECONDS", 0)
    ctx.people.create("Grandma", "loves knitting", _photo(), _photo((40, 40, 200)), [])
    ctx.people.create("Bob", "", _photo((200, 40, 40)), None, [])
    room, host = await ctx.rooms.create("Derek", "session-host")
    guest = await room.add_human("Anya", "session-guest")
    third = await room.add_human("Sam", "session-sam")
    await room.update_options(host.id, {"rounds": 1, "videos": True, "usePeople": True})
    await room.start(host.id)
    await wait_for(lambda: room.phase == READY, label="ready")
    await _open_round(room, host, "Hobbies")
    await room.submit_prompt(guest.id, "Grandma knits a sweater for Bob's robot", ["Grandma", "Bob"])
    for player in (host, third):
        await room.submit_prompt(player.id, f"{player.name}'s idea", ["Bob"])
    await wait_for(lambda: room.phase == VOTING, label="voting")
    pictures = room.current.submissions
    for voter in (host, third):
        await room.vote(voter.id, pictures[guest.id].id)
    await room.vote(guest.id, pictures[host.id].id)
    await wait_for(lambda: room.phase == RESULTS, label="results")
    return ctx, room, pictures[guest.id]


def test_the_winner_video_is_planned_from_the_picture_and_the_people_in_it(data_dir, run, monkeypatch):
    """AI looks at the winning picture and the photos of the people in it, and plans a short story that tells the
    picture's moment anew, the picture a reference, never a frame of the clip. The video model gets the same images in
    the same order (the picture first), and a prompt that says what each image is, naming nobody. The plan is kept
    with the round."""
    asked: list[dict] = []
    generate = DemoTextProvider.generate

    def spy(self, prompt, **kwargs):
        if kwargs.get("task") == "video_prompt":
            asked.append({"prompt": prompt, **kwargs})
        return generate(self, prompt, **kwargs)

    monkeypatch.setattr(DemoTextProvider, "generate", spy)

    async def scenario():
        provider = _Video()
        ctx, room, winning = await _people_video_round(data_dir, monkeypatch, provider)
        await wait_for(lambda: _chat(room, CHAT_VIDEO), label="the video's message")
        [request] = provider.requests
        display = ctx.media.path(ctx.media.variant_rel(winning.image_rel, "display"))
        assert request.picture.data == display.read_bytes(), "image 1 is the winning picture's display copy"
        photos = [photo.data for _, _, found in ctx.people.references(["Grandma", "Bob"]) for photo in found]
        assert [person.name for person in request.people] == ["Grandma", "Bob"], "in the order Anya picked them"
        assert [photo.data for photo in request.references] == photos, "Grandma's front photo, then Bob's"
        grandma = ctx.people.repo.get_by_name("Grandma")
        assert photos[0] == ctx.media.path(grandma["front_image"]).read_bytes() and len(photos) == 2, (
            "her side photo goes to no AI"
        )
        assert request.frame == "reference", "never a frame of the clip"
        assert request.prompt.startswith("Image 1 is a reference, not a frame of this video")
        assert "Image 2 is a photo of a real person in image 1" in request.prompt
        assert "Image 3 is a photo of a real person in image 1" in request.prompt
        assert "Image 4" not in request.prompt
        assert "Grandma" not in request.prompt and "Bob" not in request.prompt, "the video model gets no names"
        assert "No dialogue" in request.prompt and "No captions" in request.prompt

        [plan] = asked
        assert [image.data for image in plan["images"]] == [request.picture.data, *photos], "AI sees what the model gets"
        assert "Grandma knits a sweater for Bob's robot" in plan["prompt"] and "Hobbies" in plan["prompt"]
        assert "- Grandma: image 2, a photo of a real person. About them: loves knitting" in plan["prompt"]
        assert "Anya" not in plan["prompt"], "the plan is about the picture, not who made it"
        assert 'Use "reference" for "frame"' in plan["prompt"] and '"start"' not in plan["prompt"]

        saved = ctx.db.fetchone("SELECT video_status, video_idea FROM rounds WHERE id = ?", (room.current.id,))
        idea = json.loads(saved["video_idea"])
        assert saved["video_status"] == "ready" and idea["frame"] == request.frame
        assert idea["people"] == ["Grandma", "Bob"] and idea["sent"] == request.prompt and idea["prompt"] in request.prompt
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_winner_video_whose_plan_fails_is_made_the_original_way(data_dir, run, monkeypatch):
    """The plan only makes the video better: when AI can't plan it, the winning picture is the first frame and its
    description the prompt, as in the original game."""
    monkeypatch.setattr(DemoTextProvider, "_task_video_prompt", lambda self, prompt, system: "Not a plan at all.")

    async def scenario():
        provider = _Video()
        ctx, room, host, guest, third = await _video_game(data_dir, monkeypatch, rounds=1, provider=provider)
        await _play_video_round(room, host, guest, (host, third))
        await wait_for(lambda: _chat(room, CHAT_VIDEO), label="the video's message")
        [request] = provider.requests
        winning = room.current.submissions[guest.id]
        assert (request.frame, request.people) == ("start", [])
        assert request.prompt == prompts.video_fallback_prompt(winning.prompt)
        saved = ctx.db.fetchone("SELECT video_status, video_idea FROM rounds WHERE id = ?", (room.current.id,))
        assert saved == {"video_status": "ready", "video_idea": None}
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_video_whose_photos_were_refused_is_tried_without_them(data_dir, run, monkeypatch):
    """The video model may refuse a request for the people's photos (Gemini Omni turns down recognizable people): AI
    plans it anew for the second try, without them, and like any video the safety filter refused, asked to keep it safe
    for work: AI's plan and the video model's prompt both end with the same words. AI still hears who is in the picture,
    so it can tell them apart and keeps their names out of the prompt."""

    async def scenario():
        refused = ContentBlocked(
            "Input blocked: we can't create videos with real people's names or likenesses.", stage=BLOCKED_INPUT,
            categories=[REAL_PEOPLE],
        )
        flaky = _FlakyVideo(failures=1, error=refused)
        asked = _spy_on_ai_text(monkeypatch)
        ctx, room, winning = await _people_video_round(data_dir, monkeypatch, flaky)
        await wait_for(lambda: _chat(room, CHAT_VIDEO), label="the video's message")
        first, second = flaky.requests
        assert [person.name for person in first.people] == ["Grandma", "Bob"] and "a photo of a real person" in first.prompt
        assert second.people == [] and "a real person" not in second.prompt, "the second try goes without them"
        assert not first.prompt.endswith(prompts.SAFE_VIDEO) and second.prompt.endswith(f"\n\n{prompts.SAFE_VIDEO}")
        plans = [request for task, request in asked if task == "video_prompt"]
        assert len(plans) == 2 and not plans[0].endswith(prompts.SAFE_VIDEO) and plans[1].endswith(prompts.SAFE_VIDEO)
        assert "- Grandma: image 2, a photo of a real person. About them: loves knitting" in plans[0]
        assert "- Grandma: no images of their own" in plans[1] and "- Bob: no images of their own" in plans[1]
        assert room.current.video["status"] == "ready"
        saved = json.loads(ctx.db.scalar("SELECT video_idea FROM rounds WHERE id = ?", (room.current.id,)))
        assert saved["people"] == [] and saved["refused"] == [str(refused)], "why it went without them is kept"
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_refused_video_keeps_the_peoples_photos_until_it_is_refused_again(data_dir, run, monkeypatch):
    """A refusal that doesn't name the people may be about what happens in the video: the second try is asked to be safe
    for work and keeps their photos, and only a third one goes without them. Before, the photos went at the first
    refusal, whatever it was about."""

    async def scenario():
        refused = ContentBlocked("Request blocked due to prohibited content guidelines.", stage=BLOCKED_INPUT,
                                 categories=["prohibited content"])
        flaky = _FlakyVideo(failures=2, error=refused)
        ctx, room, winning = await _people_video_round(data_dir, monkeypatch, flaky)
        await wait_for(lambda: _chat(room, CHAT_VIDEO), label="the video's message")
        sent = [[person.name for person in request.people] for request in flaky.requests]
        assert sent == [["Grandma", "Bob"], ["Grandma", "Bob"], []]
        assert [request.prompt.endswith(prompts.SAFE_VIDEO) for request in flaky.requests] == [False, True, True]
        assert not _chat(room, CHAT_VIDEO_FAILED) and len(_chat(room, CHAT_VIDEO)) == 1, "one message: it's ready"
        await ctx.rooms.shutdown()

    run(scenario())


def test_how_a_failed_video_is_asked_for_again():
    """Every failed try leads to one different enough to be worth it, and the tries always end."""
    picture = ImageInput(b"picture", "image/png")
    anya = VideoPerson("Anya", "", [ImageInput(b"anya", "image/png")])
    with_photos, alone = (VideoRequest("A clip", picture, "reference", people) for people in ([anya], []))
    names = ContentBlocked("real people's likenesses", stage=BLOCKED_INPUT, categories=[REAL_PEOPLE])
    scene = ContentBlocked("prohibited content", stage=BLOCKED_INPUT, categories=["prohibited content"])
    unsaid = ContentBlocked("moderated")  # Grok doesn't say what it refused
    thrown_away = ContentBlocked("the video was filtered out", stage=BLOCKED_OUTPUT, categories=[REAL_PEOPLE])
    broken = ProviderError("Gemini video generation ended with status failed.")
    first = videos.Ask()

    assert videos.ask_again(first, names, with_photos) == videos.Ask(safer=True, photos=False)
    assert videos.ask_again(first, scene, with_photos) == videos.Ask(safer=True)
    assert videos.ask_again(first, unsaid, with_photos) == videos.Ask(safer=True)
    assert videos.ask_again(first, thrown_away, with_photos) == videos.Ask(safer=True), "it was taken with the photos"
    assert videos.ask_again(first, names, alone) == videos.Ask(safer=True), "there were no photos to leave out"
    for error in (names, scene, unsaid):
        assert videos.ask_again(videos.Ask(safer=True), error, with_photos) == videos.Ask(safer=True, photos=False)
        assert videos.ask_again(videos.Ask(safer=True), error, alone) is None, "nothing left to change"
    assert videos.ask_again(videos.Ask(safer=True), thrown_away, with_photos) is None
    assert videos.ask_again(first, broken, with_photos) == videos.Ask(again=True), "as it was, once"
    assert videos.ask_again(videos.Ask(again=True), broken, with_photos) is None
    assert videos.ask_again(videos.Ask(again=True), scene, with_photos) == videos.Ask(safer=True, again=True), (
        "a refusal after a random failure still gets its safer try"
    )
    assert videos.ask_again(first, ProviderNotConfigured("No key"), None) is None


def test_a_video_that_failed_for_another_reason_is_tried_again_as_it_was(data_dir, run, monkeypatch):
    """Only a safety refusal asks the second try to be safe for work: a video model that failed at random is asked
    again as before, with the people's photos."""

    async def scenario():
        flaky = _FlakyVideo(failures=1, error=ProviderError("Gemini video generation ended with status failed."))
        ctx, room, winning = await _people_video_round(data_dir, monkeypatch, flaky)
        await wait_for(lambda: _chat(room, CHAT_VIDEO), label="the video's message")
        first, second = flaky.requests
        assert [person.name for person in second.people] == ["Grandma", "Bob"]
        assert prompts.SAFE_VIDEO not in first.prompt + second.prompt
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_video_takes_everyones_photo_or_nobodys():
    """One photo each (People's front photo, an AI player's portrait) when the picture shows no more people than the
    video model keeps apart and takes photos of (Gemini Omni: 2). With more, nobody's: the picture alone shows them,
    since some photos made the rest strangers and all of them mixed faces up. The images are numbered after the
    picture."""
    photo = ImageInput(b"photo")
    people = [
        VideoPerson("Anya", "", [photo, ImageInput(b"side")]), VideoPerson("Bob", "", [photo]),
        VideoPerson("Mira", "", [photo], portrait=True), VideoPerson("Nobody", "", []),
    ]
    everyone = videos.fit_people(people, 13, 13)
    assert [(person.name, len(person.photos)) for person in everyone] == [("Anya", 1), ("Bob", 1), ("Mira", 1)]
    assert everyone[0].photos == [photo], "a second photo never goes along"
    assert videos.fit_people(people, 5, 2) == [], "3 people with photos, and the model keeps 2 apart"
    assert videos.fit_people(people, 2, 13) == [], "3 people with photos, and the model takes 2"
    two = videos.fit_people(people[:2] + people[3:], 5, 2)
    assert [(person.name, len(person.photos)) for person in two] == [("Anya", 1), ("Bob", 1)], "nobody without one counts"
    assert videos.fit_people(people[:1], 0, 2) == []
    legend = videos.images_legend(people[:2], two)
    assert [(entry.name, entry.numbers) for entry in legend] == [("Anya", [2]), ("Bob", [3])]
    alone = videos.images_legend(people, [])
    assert [(entry.name, entry.numbers) for entry in alone] == [("Anya", []), ("Bob", []), ("Mira", []), ("Nobody", [])]



def test_a_new_game_speaks_the_language_of_the_hosts_screen(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, _host = await ctx.rooms.create("Борис", "session-host", "  Russian ")
        assert room.options.ai_language == "Russian", "the browser sends its language: the AI language starts there"
        assert json.loads(ctx.games.get_archive(room.game_id)["game"]["options"])["aiLanguage"] == "Russian"
        english, _ = await ctx.rooms.create("Sam", "session-sam")
        assert english.options.ai_language == "", "in English, each AI keeps the language of its name"
        await ctx.rooms.shutdown()

    run(scenario())



def _spy_on_ai_text(monkeypatch) -> list[tuple[str, str]]:
    """Every request the demo AI gets, as ``(task, system and prompt)``."""
    seen: list[tuple[str, str]] = []
    original = DemoTextProvider.generate

    def spy(self, prompt, **kwargs):
        seen.append((kwargs.get("task", ""), f"{kwargs.get('system') or ''}\n{prompt}"))
        return original(self, prompt, **kwargs)

    monkeypatch.setattr(DemoTextProvider, "generate", spy)
    return seen


async def _mira_and_holmes(ctx) -> tuple[dict, dict]:
    mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
    holmes = await ctx.characters.create("Sherlock Holmes")
    await wait_for(lambda: all(c["status"] == "ready" for c in ctx.characters.list()), label="characters")
    return mira, holmes


async def _host_and_two_ai_players(ctx, characters, *, rounds: int = 2, options: dict | None = None):
    """A game of the host and two AI players: round 1's topic is the host's, round 2's the first AI player's."""
    room, host = await ctx.rooms.create("Derek", "session-host")
    for character in characters:
        await room.add_ai(host.id, character["id"], "contestant")
    await room.update_options(host.id, {"rounds": rounds, **(options or {})})
    await room.start(host.id)
    await wait_for(lambda: room.phase == READY, label="ready")
    return room, host


async def _play_the_round(room, host, topic: str = "Robots at a tea party") -> None:
    """Open the next round, and everyone creates and votes (the AI players by themselves)."""
    await _open_round(room, host, topic)
    if host.id not in room.current.submissions:
        await room.submit_prompt(host.id, "A teapot sailing across a lake at dawn", [])
    await wait_for(lambda: room.phase == VOTING, label="voting")
    await room.vote(host.id, _other_picture(room, host))
    await wait_for(lambda: room.phase == RESULTS, label="results")


def test_ai_players_talk_about_the_last_round_once_the_next_topic_is_picked(data_dir, run, monkeypatch):
    """One AI player opens the talk about the last round as the next one starts, and another may answer it (here it
    does), hearing what the first said."""
    seen = _spy_on_ai_text(monkeypatch)
    monkeypatch.setattr(chatter, "RECAP_ANSWER", 1.0)

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx))
        await _play_the_round(room, host, "Penguins running a bakery")
        assert not _chat(room, CHAT_RECAP), "round 1 has no last round to talk about"
        await wait_for(lambda: room.chat_responder_id is None and not room._chat_queue, label="AI votes in the chat")

        await room.start_round(host.id)
        assert room.phase == TOPIC and not any(step.moment == CHAT_RECAP for step in room._chat_queue), (
            "not while Mira thinks of a topic"
        )
        await wait_for(lambda: room.phase == DRAWING, label="Mira picks the topic")
        await wait_for(lambda: len(_chat(room, CHAT_RECAP)) == 2, label="talk about round 1")
        first, second = _chat(room, CHAT_RECAP)
        assert first.player_id != second.player_id and {first.round_number, second.round_number} == {2}
        assert {first.phase, second.phase} == {DRAWING}, "the round has started: everyone is creating"
        asked = [text for task, text in seen if task == "recap"]
        assert len(asked) == 2, "an opener and its answer"
        assert "Your message now: start the talk about how the last round went." in asked[0]
        assert f"Your message now: answer {first.author_name}'s comment about the last round." in asked[1]
        assert f"Current topic: {room.current.topic}" in asked[0], "they know the new topic"
        assert "How the last round went:" in asked[0] and "topic: Penguins running a bakery" in asked[0]
        assert "voted for" in asked[0] and "vote" in asked[0], "with every picture's votes"
        assert first.text not in asked[0] and first.text in asked[1], "the second one hears what the first said"
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_ai_players_react_to_the_crowning_together():
    reaction = prompts.ai_final_user_prompt("context", "results", "Mira (AI): What a game!")
    assert "If others have already reacted in the chat, keep the conversation going" in reaction
    recap = prompts.ai_round_recap_user_prompt("context", "Round 1 of 6, topic: Robots", "No chat messages yet.")
    assert "How the last round went:\nRound 1 of 6, topic: Robots" in recap
    assert "keep the conversation going" in recap
    assert "not about the picture you will make for the new topic" in recap, "pictures stay anonymous"
    assert "same language used for your character name" in recap
    assert "Write the message in Spanish." in prompts.ai_round_recap_user_prompt("c", "r", "t", "Spanish")


async def _three_ai_players(ctx) -> list[dict]:
    characters = [
        await ctx.characters.create(name, description)
        for name, description in (("Mira", "sarcastic fashion critic"), ("Sherlock Holmes", ""), ("Iris", "amused art critic"))
    ]
    await wait_for(lambda: all(c["status"] == "ready" for c in ctx.characters.list()), label="characters")
    return characters


def test_the_director_picks_who_answers_a_person(data_dir, run, monkeypatch):
    """Not every AI player answers every message (ai/chatter.py): a player named in it always does, one or two others
    otherwise, and a message to everyone gets several. Every line's request says what it's for and how long it is."""
    seen = _spy_on_ai_text(monkeypatch)
    for name in ("FOLLOW_TARGET", "FOLLOW_NAMED", "FOLLOW_QUESTION", "FOLLOW_PILE"):
        monkeypatch.setattr(chatter, name, 0.0)  # who answers the person, without the AI players answering each other

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _three_ai_players(ctx))
        mira, holmes, iris = room.ai_players()
        await wait_for(room.chat_idle, label="greetings")

        async def answers(text: str) -> list:
            count = len(room.chat)
            await room.post_chat(host.id, text)
            await wait_for(lambda: room.chat_idle() and len(room.chat) > count + 1, label=text)
            return room.chat[count + 1 :]

        monkeypatch.setattr(chatter, "ONE_REPLY", 1.0)
        for _ in range(5):
            assert len(await answers("What a lovely day for painting.")) == 1, "one AI player answers a message to nobody"
        monkeypatch.setattr(chatter, "ONE_REPLY", 0.0)
        assert len(await answers("Nice weather for it.")) == 2, "or two of them"
        assert (await answers("Iris, what do you think?"))[0].player_id == iris.id, "a player named always answers"
        everyone = await answers("Hey everyone, ready?")
        assert {line.player_id for line in everyone} == {mira.id, holmes.id, iris.id}, "said to everyone, all answer"
        asked = [text for task, text in seen if task == "chat"]
        assert any("Your message now: Derek spoke to you by name: answer them." in text for text in asked)
        assert any('Derek said: "Iris, what do you think?"' in text for text in asked), "it hears what it answers"
        assert all(" at most " in text and "Staying silent is not an option" in text for text in asked)
        greetings = [text for task, text in seen if task == "greeting"]
        assert greetings and all(" at most " in text for text in greetings)
        await ctx.rooms.shutdown()

    run(scenario())


def test_people_chat_while_ai_players_type_and_no_line_is_left_behind(data_dir, run, monkeypatch):
    """Send is never locked: a message that comes while an AI player types plans the answers still waiting anew (a named
    player's stays), and the chat's worker never leaves a planned line behind, however messages and lines cross."""

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _three_ai_players(ctx))
        iris = room.ai_players()[2]
        await wait_for(room.chat_idle, label="greetings")
        gate = threading.Event()
        original = agents.chat_turn

        def slow_turn(*args, **kwargs):
            gate.wait(5)
            return original(*args, **kwargs)

        monkeypatch.setattr(agents, "chat_turn", slow_turn)
        monkeypatch.setattr(chatter, "ONE_REPLY", 0.0)  # two answer each message that names nobody
        await room.post_chat(host.id, "Iris, you go first.")
        await wait_for(lambda: room.chat_responder_id == iris.id, label="Iris types")
        await room.post_chat(host.id, "Never mind. Who else is here?")  # sent while she types
        latest = room.chat[-1]
        waiting = [step for step in room._chat_queue if step.moment == "reply"]
        assert waiting and all(step.trigger == latest.id for step in waiting), "the answers waiting are for the newest"
        gate.set()
        await wait_for(room.chat_idle, label="answers")
        assert any(m.player_id == iris.id and m.kind == "" for m in room.chat), "the named player still answered"

        monkeypatch.setattr(agents, "chat_turn", original)
        monkeypatch.setattr(chatter, "ONE_REPLY", 1.0)
        for number in range(30):
            count = len(room.chat)
            await room.post_chat(host.id, f"Message {number}")
            if number % 3 == 0:
                await room.post_chat(host.id, f"And one more, {number}")  # two at once: one answer for both
            await wait_for(room.chat_idle, label=f"the answer to message {number}")
            new = [m for m in room.chat[count:] if m.player_id and room.players[m.player_id].is_ai]
            assert len(new) == 1, f"message {number} got its answer"
        await ctx.rooms.shutdown()

    run(scenario())


def test_anyone_may_pause_the_ai_chat_for_everyone_and_anyone_may_resume_it(data_dir, run, monkeypatch):
    """Pause chat: a person stops the AI players' chat for everyone (to think in peace), and anyone may resume it.
    Meanwhile the AI players say nothing: the line being written and the ones planned go, a message gets no answer,
    and everyone sees who paused it. Resumed, they answer again."""

    async def scenario():
        ctx = await make_context(data_dir)
        mira, holmes = await _mira_and_holmes(ctx)
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        for character in (mira, holmes):
            await room.add_ai(host.id, character["id"], "contestant")
        assert not build_view(room, host)["chat"]["canPause"], "the AI players don't chat in the lobby"
        with pytest.raises(GameError, match="once the game starts"):
            await room.pause_chat(host.id, True)
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        await wait_for(room.chat_idle, label="greetings")
        mira_player = room.ai_players()[0]
        with pytest.raises(GameError, match="Only people"):
            await room.pause_chat(mira_player.id, True)

        gate = threading.Event()
        original = agents.chat_turn

        def slow_turn(*args, **kwargs):
            gate.wait(5)
            return original(*args, **kwargs)

        monkeypatch.setattr(agents, "chat_turn", slow_turn)
        monkeypatch.setattr(chatter, "ONE_REPLY", 0.0)  # two answer a message that names nobody
        count = len(room.chat)
        await room.post_chat(host.id, "What is everyone painting today?")
        await wait_for(lambda: room.chat_responder_id is not None, label="an AI player types")
        await room.pause_chat(guest.id, True)
        view = build_view(room, host)["chat"]
        assert view["paused"] and view["pausedBy"] == guest.id and view["responderId"] is None, "everyone sees who"
        assert build_view(room, guest)["chat"]["canPause"]
        gate.set()
        await wait_for(room.chat_idle, label="the lines planned are dropped")
        assert len(room.chat) == count + 1, "the line being written and the one planned after it never showed"

        await room.post_chat(host.id, "Mira, are you there?")
        assert room.chat_idle() and not room._chat_queue, "while it's paused, nothing is planned"
        await room.pause_chat(host.id, True)
        assert room.chat_paused_by == guest.id, "pausing a paused chat changes nothing"
        await room.pause_chat(host.id, False)  # anyone may resume it
        assert not build_view(room, guest)["chat"]["paused"]
        await room.post_chat(host.id, "Mira, are you there now?")
        await wait_for(lambda: any(m.player_id == mira_player.id for m in room.chat[count + 3 :]), label="Mira answers")
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_paused_ai_chat_reads_nothing_aloud_and_the_crowning_resumes_it(data_dir, run, monkeypatch):
    """Paused, no line waits for its voice (the host's device reads nothing aloud by itself then): the ones waiting
    show at once, and the AI votes after the results don't wait either. The crowning resumes it: the game is over,
    and every AI player reacts to it (read aloud again), then writes its diary."""

    async def scenario():
        ctx = await make_context(data_dir)
        _with_voices(ctx, monkeypatch)
        characters = await _mira_and_holmes(ctx)
        room, host = await ctx.rooms.create("Derek", "session-host")
        for character in characters:
            await room.add_ai(host.id, character["id"], "contestant")
        await room.update_options(host.id, {"voices": True, "rounds": 1})
        room.connect(host.id, +1)  # the host's device reads the lines aloud
        await room.start(host.id)
        await wait_for(lambda: any(m.held for m in room.chat), label="a hello waits for its voice")
        await room.pause_chat(host.id, True)
        assert not any(m.held for m in room.chat), "the lines waiting for their voice show at once"
        await wait_for(room.chat_idle, label="the chat stops")

        await _play_the_round(room, host)
        await wait_for(lambda: len(_chat(room, CHAT_VOTE)) == 2, label="the AI votes show with the results")
        assert not any(m.held for m in room.chat), "nothing waits for its voice while the chat is paused"
        over: list[str] = []
        monkeypatch.setattr(ctx.memories, "game_over", lambda game_id: over.append(game_id))
        await room.finish(host.id)
        assert not room.chat_paused and not build_view(room, host)["chat"]["paused"], "the crowning resumes it"
        await wait_for(lambda: len(_chat(room, CHAT_FINAL)) == 2, label="every AI player reacts to the crowning")
        assert any(m.held for m in _chat(room, CHAT_FINAL)), "read aloud again"
        for message in _chat(room, CHAT_FINAL):
            if message.held:
                await room.show_chat(host.id, message.id)
        await wait_for(lambda: over, label="the diaries")
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_planned_line_whose_moment_has_passed_is_dropped(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx))
        mira = room.ai_players()[0]
        await _play_the_round(room, host)
        talk = chatter.Step(CHAT_RECAP, mira.id, round_id=room.current.id, phases=(DRAWING, VOTING))
        assert not room._chat_step_valid(talk), "the results are in: the talk as the round started is over"
        assert room._chat_step_valid(chatter.Step("reply", mira.id)), "an answer to a person is never late"
        assert not room._chat_step_valid(chatter.Step(CHAT_CHIME, mira.id, round_id="an-old-round", phases=(RESULTS,)))
        await room.close(host.id)
        assert not room._chat_step_valid(chatter.Step("reply", mira.id)) and room.chat_idle(), "a closed room says nothing"
        await ctx.rooms.shutdown()

    run(scenario())


def test_ai_players_chime_in_during_a_round_without_giving_their_pictures_away(data_dir, run, monkeypatch):
    """Now and then an AI player says a word on the round's topic, something while people write, and reacts to the
    results. Until the results, none of it hears what anyone painted, and it's told never to hint at its own."""
    seen = _spy_on_ai_text(monkeypatch)
    for name, value in (("CHIME_INS", True), ("TOPIC_LINE", 1.0), ("RESULTS_SECOND", 0.0), ("PEOPLE_TALKING", 0.0),
                        ("FOLLOW_TARGET", 0.0), ("FOLLOW_PILE", 0.0)):
        monkeypatch.setattr(chatter, name, value)
    monkeypatch.setattr(chatter, "waiting_quiet", lambda someone_done=False, level="normal": 0.3)

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx), rounds=1)
        room.connect(host.id, +1)  # someone follows the game: optional lines need a reader
        await wait_for(room.chat_idle, label="greetings")
        await _open_round(room, host)
        await wait_for(lambda: len(_chat(room, CHAT_CHIME)) >= 2 and room.chat_idle(), label="a word on the topic, then one more")
        secret = "A purple walrus juggling teacups on a unicycle"
        await room.submit_prompt(host.id, secret, [])
        await wait_for(lambda: room.phase == VOTING, label="voting")
        before = [text for task, text in seen if task == "chime_in"]
        assert any("This round's topic was just revealed" in text for text in before)
        assert any("Everyone is writing and painting their pictures" in text and "Pictures finished so far:" in text
                   for text in before)
        assert all("Never say or hint what you will paint" in text for text in before)
        assert not any(secret in text for text in before), "nothing anyone painted, before the results"
        assert not any(m.phase == VOTING for m in _chat(room, CHAT_CHIME)), "nothing while people vote"

        await room.vote(host.id, _other_picture(room, host))
        await wait_for(lambda: room.phase == RESULTS, label="results")
        await wait_for(lambda: any(m.phase == RESULTS for m in _chat(room, CHAT_CHIME)), label="a reaction to the results")
        after = [text for task, text in seen if task == "chime_in"][len(before):]
        assert after and "This round's results are in" in after[-1] and secret in after[-1], "the results are public now"
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_talk_while_people_draw_goes_to_each_other_and_never_nags_anyone(data_dir, run):
    """While people write, the AI players' lines go to each other more than to people: a person is spoken to at most
    WAITING_TO_PEOPLE times a round, whoever is still working once, and nobody twice running. Characters with history
    turn to each other more often: a bio that names another, or earlier games played together (the memory's lines about
    everyone in the game don't count, or everyone would be tied to everyone)."""

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _three_ai_players(ctx), rounds=1)
        mira, holmes, iris = room.ai_players()
        mira.background += "\nShe has never forgiven Sherlock Holmes."
        iris.memory = (
            "The people in this game:\n- Derek: your first game together.\n- Mira: 2 earlier games together.\n"
            "- Sherlock Holmes: your first game together."
        )
        room.connect(host.id, +1)
        await wait_for(room.chat_idle, label="greetings")
        await _open_round(room, host)
        assert room._history_ties()[mira.id] == {holmes.id, iris.id} and room._history_ties()[holmes.id] == {mira.id}
        assert room._met[iris.id] == {mira.id}, "she played earlier games with Mira, and only with her"

        current = room.current
        await wait_for(lambda: all(p.id in current.submissions for p in room.ai_players()), label="the AI pictures")
        room._drawing_since -= 600  # long into the round: the host is the one still writing
        steps = [room._waiting_step(current) for _ in range(30)]
        said = room._ambient[current.id]
        assert [(step.aim, step.data["to"]) for step in steps] == said
        assert sum(1 for _aim, to in said if to == host.id) <= chatter.WAITING_TO_PEOPLE, "nobody nags the host"
        assert sum(1 for aim, _to in said if aim == "waiting_slow") <= 1
        assert all(not to or to != before for (_aim, to), (_aim_before, before) in zip(said[1:], said[:-1], strict=True)), (
            "never the same one twice running"
        )
        assert sum(1 for aim, to in said if aim == "waiting_to" and room.players[to].is_ai) > len(said) / 3
        await ctx.rooms.shutdown()

    run(scenario())


def test_while_the_host_lingers_on_the_results_one_more_line_comes(data_dir, run, monkeypatch):
    """Once the reactions to the results are said and the chat has been quiet a while, one more line comes, once."""
    for name, value in (("CHIME_INS", True), ("RESULTS_SECOND", 0.0), ("PEOPLE_TALKING", 0.0), ("RESULTS_LULL", (0.2, 0.3)),
                        ("FOLLOW_TARGET", 0.0), ("FOLLOW_NAMED", 0.0), ("FOLLOW_QUESTION", 0.0), ("FOLLOW_PILE", 0.0),
                        ("TOPIC_LINE", 0.0), ("WAITING_LINES", 0)):
        monkeypatch.setattr(chatter, name, value)

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx), rounds=1)
        room.connect(host.id, +1)
        await wait_for(room.chat_idle, label="greetings")
        await _play_the_round(room, host)
        await wait_for(lambda: len([m for m in _chat(room, CHAT_CHIME) if m.phase == RESULTS]) == 2, label="the lull")
        await asyncio.sleep(1.0)
        assert len([m for m in _chat(room, CHAT_CHIME) if m.phase == RESULTS]) == 2, "once a round"
        await ctx.rooms.shutdown()

    run(scenario())


def test_ai_votes_show_one_after_another_once_the_results_are_in(data_dir, run, monkeypatch):
    """The AI votes are saved with the results, and show in the chat one after another once the winner's reveal has
    played, the commentator's pick last. Until then nobody sees them."""

    async def scenario():
        ctx = await make_context(data_dir)
        mira, holmes = await _mira_and_holmes(ctx)
        iris = await ctx.characters.create("Iris", "amused art critic", role="observer")
        await wait_for(lambda: all(c["status"] == "ready" for c in ctx.characters.list()), label="Iris")
        room, host = await ctx.rooms.create("Derek", "session-host")
        for character, role in ((mira, "contestant"), (holmes, "contestant"), (iris, "observer")):
            await room.add_ai(host.id, character["id"], role)
        await room.update_options(host.id, {"rounds": 1})
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY and room.chat_idle(), label="ready")
        await _open_round(room, host)
        await room.submit_prompt(host.id, "A teapot sailing across a lake at dawn", [])
        await wait_for(lambda: room.phase == VOTING, label="voting")
        current = room.current
        await wait_for(lambda: len(current.votes) == 2 and not current.commenting, label="the AI judges")
        monkeypatch.setattr(chatter, "PACE", 0.05)  # the reveal's pauses, a twentieth as long
        await room.vote(host.id, _other_picture(room, host))
        await wait_for(lambda: room.phase == RESULTS, label="results")

        saved = ctx.db.fetchall(
            "SELECT kind FROM chat_messages WHERE game_id = ? AND kind IN ('vote', 'comment')", (room.game_id,)
        )
        assert len(saved) == 3, "saved with the results"

        def shown() -> list[dict]:
            return [m for m in build_view(room, host)["chat"]["messages"] if m["kind"] in ("vote", "comment")]

        assert not shown(), "nobody sees them before the winner's reveal has played"
        await wait_for(lambda: len(shown()) == 3, label="the votes show")
        assert [m["kind"] for m in shown()] == ["vote", "vote", "comment"], "the commentator's pick last"
        await ctx.rooms.shutdown()

    run(scenario())


def test_an_ai_judges_words_go_with_the_picture_it_named(data_dir, run, monkeypatch):
    """An AI judge names its pick twice, by image_file and by submission_id. Here the two disagree, asked again too:
    the vote (and the commentator's pick) counts for the picture its image_file names, the one its words are about,
    and the chat says so with its words."""
    asked: list[str] = []

    def mixed_up(self, prompt, system):
        asked.append(prompt)
        (first, name), (second, _name) = re.findall(r"submission_id=(\w+) image_file=(\w+)", prompt)[:2]
        return json.dumps({"thought_process": "The first one.", "feedback": f"About {first}", "image_file": name,
                           "submission_id": second})

    monkeypatch.setattr(DemoTextProvider, "_task_vote", mixed_up)
    monkeypatch.setattr(DemoTextProvider, "_task_observe", mixed_up)

    async def scenario():
        ctx = await make_context(data_dir)
        mira, holmes = await _mira_and_holmes(ctx)
        iris = await ctx.characters.create("Iris", "amused art critic", role="observer")
        await wait_for(lambda: all(c["status"] == "ready" for c in ctx.characters.list()), label="Iris")
        room, host = await ctx.rooms.create("Derek", "session-host")
        for character, role in ((mira, "contestant"), (holmes, "contestant"), (iris, "observer")):
            await room.add_ai(host.id, character["id"], role)
        await room.update_options(host.id, {"rounds": 1})
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY and room.chat_idle(), label="ready")
        await _open_round(room, host)
        await room.submit_prompt(host.id, "A teapot sailing across a lake at dawn", [])
        await wait_for(lambda: room.phase == VOTING, label="voting")
        current = room.current
        await wait_for(lambda: len(current.votes) == 2 and not current.commenting, label="the AI judges")
        assert len(asked) == 6, "each judge was asked again: its two names disagreed"
        for opinion in [*current.votes.values(), *current.comments.values()]:
            assert opinion.feedback == f"About {opinion.submission_id}", "its words go with the picture they're about"
        await room.vote(host.id, _other_picture(room, host))
        await wait_for(lambda: len(_chat(room, CHAT_VOTE) + _chat(room, CHAT_COMMENT)) == 3, label="the chat")
        for message in _chat(room, CHAT_VOTE) + _chat(room, CHAT_COMMENT):
            assert message.text == f"About {message.submission_id}", "and the chat names that picture's maker"
        await ctx.rooms.shutdown()

    run(scenario())


def test_an_ai_judge_naming_no_picture_on_its_ballot_votes_with_a_generic_comment(data_dir, run, monkeypatch):
    """An AI judge that names no picture on its ballot, asked twice, still votes so the round can end: for a picture
    at random, with a comment about none in particular. Its own words, about a picture it didn't name, go nowhere."""

    def lost(self, prompt, system):
        return json.dumps({"thought_process": "Hmm.", "feedback": "That fiery dragon is the one!",
                           "image_file": "image_9", "submission_id": "not-on-the-ballot"})

    monkeypatch.setattr(DemoTextProvider, "_task_vote", lost)

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx), rounds=1)
        await _play_the_round(room, host)
        votes = [vote for vote in room.current.votes.values() if room.players[vote.voter_id].is_ai]
        assert len(votes) == 2
        for vote in votes:
            assert vote.feedback == agents.fallback_vote_feedback(room.players[vote.voter_id].name)
        await wait_for(lambda: len(_chat(room, CHAT_VOTE)) == 2, label="the votes in the chat")
        assert not any("dragon" in message.text for message in room.chat)
        await ctx.rooms.shutdown()

    run(scenario())


def test_with_voices_the_chat_waits_for_its_lines_to_be_read(data_dir, run, monkeypatch):
    """With AI voices on, the next line is written once at most one line waits for its voice, so the chat doesn't run
    ahead of what the host's device reads aloud."""
    monkeypatch.setattr(room_module, "HELD_CHECK_SECONDS", 0.02)

    async def scenario():
        ctx = await make_context(data_dir)
        _with_voices(ctx, monkeypatch)
        characters = await _three_ai_players(ctx)
        room, host = await ctx.rooms.create("Derek", "session-host")
        for character in characters:
            await room.add_ai(host.id, character["id"], "contestant")
        await room.update_options(host.id, {"voices": True})
        room.connect(host.id, +1)  # the host's device reads the lines aloud
        await room.start(host.id)
        await wait_for(lambda: len(_chat(room, CHAT_GREETING)) == 2, label="two hellos")
        await asyncio.sleep(0.3)
        hellos = _chat(room, CHAT_GREETING)
        assert len(hellos) == 2 and all(m.held for m in hellos), "the third waits while two wait for their voices"
        await room.show_chat(host.id, hellos[0].id)  # the first one's voice started
        await wait_for(lambda: len(_chat(room, CHAT_GREETING)) == 3, label="the third hello")
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_reaction_to_the_crowning_that_fails_is_asked_for_again(data_dir, run, monkeypatch):
    """Every AI player has its say once the champion is crowned: a reaction that fails (the text model was busy, say)
    is asked for again."""

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx), rounds=1)
        await _play_the_round(room, host)
        original = agents.react_to_final
        tries: list[str] = []

        def react(text, persona, *args, **kwargs):
            tries.append(persona.name)
            if tries.count(persona.name) < room_module.FINAL_ATTEMPTS:  # busy until its last try
                raise TransientProviderError("Gemini request failed: 503 overloaded")
            return original(text, persona, *args, **kwargs)

        monkeypatch.setattr(agents, "react_to_final", react)
        await room.finish(host.id)
        await wait_for(lambda: len(_chat(room, CHAT_FINAL)) == 2, label="both react to the crowning")
        assert {m.author_name for m in _chat(room, CHAT_FINAL)} == {"Mira", "Sherlock Holmes"}
        assert len(tries) == 2 * room_module.FINAL_ATTEMPTS
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_diaries_are_written_even_when_a_reaction_to_the_crowning_fails(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx), rounds=1)
        await _play_the_round(room, host)
        over: list[str] = []
        monkeypatch.setattr(ctx.memories, "game_over", lambda game_id: over.append(game_id))
        original = agents.react_to_final
        failed: list[str] = []

        def react(text, persona, *args, **kwargs):
            if not failed or persona.name == failed[0]:  # one of them fails every time it's asked
                failed.append(persona.name)
                raise ProviderError("The AI did not write a chat message.")
            return original(text, persona, *args, **kwargs)

        monkeypatch.setattr(agents, "react_to_final", react)
        await room.finish(host.id)
        await wait_for(lambda: room.chat_idle() and over, label="the diaries")
        assert len(failed) == room_module.FINAL_ATTEMPTS, "asked for again, then left out"
        assert over == [room.game_id] and len(_chat(room, CHAT_FINAL)) == 1, "one reacted, and the diaries came anyway"
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_reactions_to_the_crowning_come_even_when_the_ai_chat_is_paused_meanwhile(data_dir, run, monkeypatch):
    """A pause pressed while the AI players react to the crowning stops their answers to people, not those reactions:
    every AI player has its say once the champion is crowned, as the AI votes show with the results."""

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx), rounds=1)
        await _play_the_round(room, host)
        await wait_for(room.chat_idle, label="the talk about the results")
        gate = threading.Event()
        original = agents.react_to_final

        def slow_react(*args, **kwargs):
            gate.wait(5)
            return original(*args, **kwargs)

        monkeypatch.setattr(agents, "react_to_final", slow_react)
        await room.finish(host.id)
        await wait_for(lambda: room.chat_responder_id is not None, label="the first reaction is being written")
        await room.pause_chat(host.id, True)
        assert room.chat_responder_id is not None, "still typing: that line comes"
        await room.post_chat(host.id, "Well played, everyone!")
        gate.set()
        await wait_for(lambda: len(_chat(room, CHAT_FINAL)) == 2 and room.chat_idle(), label="both react")
        answers = [m for m in room.chat if m.kind == "" and m.player_id != host.id and m.phase == FINAL]
        assert not answers, "while it's paused, nobody answers the message"
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_game_has_one_commentator(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        iris = await ctx.characters.create("Iris", "amused art critic", role="observer")
        bob = await ctx.characters.create("Bob Ross", role="observer")
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        first = await room.add_ai(host.id, iris["id"], "observer")
        second = await room.add_ai(host.id, bob["id"], "observer")
        assert [p.name for p in room.observers()] == ["Bob Ross"], "a new commentator takes the place of the last"
        assert first.id not in room.players and second.id in room.players
        stored = {row["id"] for row in ctx.db.fetchall("SELECT id FROM game_players WHERE game_id = ?", (room.game_id,))}
        assert first.id not in stored and second.id in stored
        with pytest.raises(GameError, match="Only the host"):
            await room.add_ai(guest.id, iris["id"], "observer")
        await room.remove_player(host.id, second.id)
        assert room.observers() == [], "switching the commentator off removes them"
        await ctx.rooms.shutdown()

    run(scenario())


def test_ai_players_remember_their_topics_across_games(data_dir, run, monkeypatch):
    seen = _spy_on_ai_text(monkeypatch)

    async def scenario():
        ctx = await make_context(data_dir)
        characters = await _mira_and_holmes(ctx)
        mira = characters[0]
        room, host = await _host_and_two_ai_players(ctx, characters)
        await _play_the_round(room, host)
        await room.start_round(host.id)
        await wait_for(lambda: room.phase == DRAWING, label="Mira's topic")
        first_topic = room.current.topic
        assert ctx.characters.past_topics(mira["id"]) == [first_topic], "kept with the character, not the game"
        await room.close(host.id)

        seen.clear()
        again, host = await _host_and_two_ai_players(ctx, characters)
        await _play_the_round(again, host)
        await again.start_round(host.id)
        await wait_for(lambda: again.phase == DRAWING, label="Mira's topic in the next game")
        asked = [text for task, text in seen if task == "topic"]
        assert asked and first_topic in asked[0], "the topic prompt lists the topics Mira picked before"
        assert again.current.topic != first_topic, "so she picks a new one"
        assert ctx.characters.past_topics(mira["id"]) == [first_topic, again.current.topic]
        await ctx.rooms.shutdown()

    run(scenario())


def test_an_ai_topic_that_repeats_an_old_one_is_not_used(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir)
        characters = await _mira_and_holmes(ctx)
        mira = characters[0]
        room, host = await _host_and_two_ai_players(ctx, characters)
        ctx.characters.remember_topic(mira["id"], "Dinosaurs running a coffee shop", "an-earlier-game")
        monkeypatch.setattr(DemoTextProvider, "_task_topic", lambda self, prompt, system: "dinosaurs running a coffee shop!")
        await _play_the_round(room, host)
        await room.start_round(host.id)
        await wait_for(lambda: room.phase == DRAWING, label="the round goes on with a topic from the decks")
        assert room.current.topic.lower() != "dinosaurs running a coffee shop"
        assert ctx.characters.past_topics(mira["id"]) == ["Dinosaurs running a coffee shop"], "a deck topic isn't hers"
        await ctx.rooms.shutdown()

    run(scenario())


class _ScriptedText:
    """A text provider that answers from a list, and keeps the prompts it got."""

    def __init__(self, *answers: str):
        self.answers = list(answers)
        self.prompts: list[str] = []

    def generate(self, prompt: str, **_kwargs) -> str:
        self.prompts.append(prompt)
        return self.answers.pop(0)


def test_choosing_a_topic_avoids_the_ones_already_used():
    mira = agents.Persona(name="Mira", seed="Mira", background="A critic.")
    own = [f"Old topic {number}" for number in range(150)]
    text = _ScriptedText("Old topic 3.", "A circus on the moon")
    assert agents.choose_topic(text, mira, ["Robots at a tea party"], own) == "A circus on the moon"
    listed = text.prompts[0].split("Previous topics:\n", 1)[1].splitlines()[0]
    assert "Old topic 149" in listed and "Robots at a tea party" in listed, "this game's and her newest own topics"
    assert "Old topic 3," not in listed, f"only the newest {agents.TOPIC_MEMORY} of her own are listed"
    assert "2 to 5 words" in text.prompts[0] and "The uninvited guest" in text.prompts[0], (
        "her topic is a short hook that leaves the picture open"
    )
    assert "Don't give the answer away" in text.prompts[0] and "Don't name an abstract concept" in text.prompts[0], (
        "not a topic that holds its own joke or an abstract idea: every AI player would paint the same picture"
    )
    assert len(text.prompts) == 2, "a repeat of any of them gets one more try"
    with pytest.raises(ProviderError):
        agents.choose_topic(_ScriptedText("robots at a TEA party", "Old topic 7"), mira, ["Robots at a tea party"], own)
    assert agents.topic_key("  A Day, at the BEACH! ") == agents.topic_key("a day at the beach")


def _scene(prompt: str, why: str, people: list[str] | None = None) -> str:
    return json.dumps({"prompt": prompt, "why": why, "people_references": people or []})


def _scripted_scenes(monkeypatch, scripts: dict[str, list]) -> dict[str, list[str]]:
    """The demo AI's scene answers for some characters, in order (an exception is raised); the others write the
    demo's own. Returns every scene request, by the name of the character asking."""
    asked: dict[str, list[str]] = {}
    original = DemoTextProvider._task_scene

    def scene(self, prompt: str, system: str) -> str:
        name = prompt.split("with this name:\n", 1)[1].splitlines()[0].split(":", 1)[0]
        asked.setdefault(name, []).append(prompt)
        answers = scripts.get(name)
        if not answers:
            return original(self, prompt, system)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(DemoTextProvider, "_task_scene", scene)
    return asked


def _refuse_pictures(room, refuse) -> list[tuple[str, str]]:
    """The image model turns down the pictures ``refuse(player, prompt)`` picks, as a safety filter would.
    Returns every picture asked for, as ``(player name, prompt)``."""
    asked: list[tuple[str, str]] = []
    render = room._render

    async def judged(round_id, player, prompt, people, art):
        asked.append((player.name, prompt))
        if refuse(player, prompt):
            return None, Msg("The AI's safety filter blocked this prompt. Try describing it differently.")
        return await render(round_id, player, prompt, people, art)

    room._render = judged
    return asked


def _by_name(room, name: str):
    return next(p for p in room.players.values() if p.name == name)


def test_an_ai_player_gets_a_second_try_at_its_scene(data_dir, run, monkeypatch):
    """An answer that isn't a scene, or a scene the image model turns down, is written again before the AI
    player falls back on the simple scene."""
    asked = _scripted_scenes(
        monkeypatch,
        {
            "Mira": ["Sorry, prose only.", _scene("A lighthouse knitting a scarf", "Lighthouses get cold.")],
            "Sherlock Holmes": [
                _scene("A forbidden duel on a rooftop", "Danger sharpens the mind."),
                _scene("A violin recital for pigeons", "The pigeons were riveted."),
            ],
        },
    )

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx), rounds=1)
        painted = _refuse_pictures(room, lambda player, prompt: "forbidden" in prompt)
        await _open_round(room, host, "A day at the beach")
        mira, holmes, current = _by_name(room, "Mira"), _by_name(room, "Sherlock Holmes"), room.current
        await wait_for(lambda: {mira.id, holmes.id} <= set(current.submissions), label="the AI players' pictures")
        assert current.submissions[mira.id].prompt == "A lighthouse knitting a scarf", "her own scene, not the fallback"
        assert current.submissions[mira.id].why == "Lighthouses get cold."
        assert current.submissions[holmes.id].prompt == "A violin recital for pigeons"
        assert ("Sherlock Holmes", "A forbidden duel on a rooftop") in painted, "the first one was turned down"
        assert len(asked["Mira"]) == 2 and len(asked["Sherlock Holmes"]) == 2, "one more try each"
        assert "- A forbidden duel on a rooftop" in asked["Sherlock Holmes"][1], "the new scene steers clear of it"
        assert not current.errors and not current.skipped and not current.painting
        await ctx.rooms.shutdown()

    run(scenario())


# An AI's picture description is asked for in up to 160 words: more than a person's 800 characters hold.
_LONG_SCENE = " ".join(["A lighthouse in a striped scarf knits another scarf for the moon."] * 16)


def test_ai_descriptions_are_kept_up_to_their_own_length():
    """A game's scene, a Lounge character's and a refused one rewritten are kept whole up to
    ``config.MAX_AI_PROMPT_LENGTH``, past a person's limit; a longer one is cut on a whole word."""
    assert config.MAX_PROMPT_LENGTH < len(_LONG_SCENE) < config.MAX_AI_PROMPT_LENGTH
    mira = agents.Persona(name="Mira", seed="Mira", background="A critic.")
    assert agents.write_scene(_ScriptedText(_scene(_LONG_SCENE, "Cold.")), mira, "Winter", [])["prompt"] == _LONG_SCENE
    lounge = agents.write_lounge_scene(_ScriptedText(_scene(_LONG_SCENE, "Cold.")), mira, "Derek", "A cozy lighthouse")
    assert lounge["prompt"] == _LONG_SCENE
    assert agents.safer_description(_ScriptedText(_LONG_SCENE), "A lighthouse in a bikini") == _LONG_SCENE
    longer = f"{_LONG_SCENE} {_LONG_SCENE}"
    cut = agents.write_scene(_ScriptedText(_scene(longer, "Cold.")), mira, "Winter", [])["prompt"]
    assert cut.endswith("...") and len(cut) <= config.MAX_AI_PROMPT_LENGTH + 3 and longer.startswith(cut[:-3])


def test_an_ai_players_long_scene_is_saved_and_painted_whole(data_dir, run, monkeypatch):
    """Cut at 800 characters until 2026-12-07, 43% of the AI players' scenes since 2026-11-30 lost their last sentence,
    in the picture viewer and for the image model too. Now all of it is saved and painted."""
    _scripted_scenes(monkeypatch, {"Mira": [_scene(_LONG_SCENE, "Lighthouses get cold.")]})

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx), rounds=1)
        image = ctx.providers.image()
        painter = image.generate_scene
        asked: list[str] = []

        def paint(prompt, **kwargs):
            asked.append(prompt)
            return painter(prompt, **kwargs)

        monkeypatch.setattr(image, "generate_scene", paint)
        await _open_round(room, host, "A day at the beach")
        mira, current = _by_name(room, "Mira"), room.current
        await wait_for(lambda: mira.id in current.submissions, label="Mira's picture")
        assert current.submissions[mira.id].prompt == _LONG_SCENE
        assert any(_LONG_SCENE in prompt for prompt in asked), "the image model gets all of it"
        saved = ctx.games.get_archive(room.game_id)["submissions"]
        assert _LONG_SCENE in [row["prompt"] for row in saved], "and the Gallery shows all of it"
        await ctx.rooms.shutdown()

    run(scenario())


def _cast_in(request: str) -> list[str]:
    """The people an AI player's scene request says the game picked for its picture."""
    listed = request.split(f"{prompts.AI_CAST_HEADING}\n", 1)[1].split("\n\n", 1)[0]
    return [line[2:] for line in listed.splitlines()]


def test_with_people_on_the_game_picks_who_is_in_an_ai_players_picture(data_dir, run, monkeypatch):
    """People references on: the game picks who is in an AI player's picture (``draw_cast``), and the AI player writes
    its scene around them: its request names them and nobody else from the game, and they stay for every try, the
    simple scene too. A scene that doesn't name them is painted with them all the same."""
    monkeypatch.setattr(config, "AI_CAST", (2, 2))
    asked = _scripted_scenes(
        monkeypatch,
        {
            "Mira": [
                _scene("A forbidden lighthouse party", "Lighthouses get lonely."),
                _scene("A knitting circle on the pier", "Everyone knits."),
            ],
            "Sherlock Holmes": ["Sorry, prose only.", "Still prose."],
        },
    )

    async def scenario():
        ctx = await make_context(data_dir)
        for name in ("Grandma Rosa", "Uncle Max", "Aunt Olga"):
            ctx.people.create(name, "", _photo(), None, [])
        characters = await _mira_and_holmes(ctx)
        room, host = await _host_and_two_ai_players(ctx, characters, rounds=1, options={"usePeople": True, "aiPictures": "artistic"})
        _refuse_pictures(room, lambda player, prompt: "forbidden" in prompt)
        await _open_round(room, host, "A day at the beach")
        mira, holmes, current = _by_name(room, "Mira"), _by_name(room, "Sherlock Holmes"), room.current
        await wait_for(lambda: {mira.id, holmes.id} <= set(current.submissions), label="the AI players' pictures")
        pool = ["Aunt Olga", "Grandma Rosa", "Uncle Max", "Mira", "Sherlock Holmes"]
        assert room._people_names() == pool

        hers = current.submissions[mira.id]
        assert len(hers.people) == 2 and set(hers.people) <= set(pool), "two of them, as the game drew"
        assert hers.prompt == "A knitting circle on the pier", "her second scene: the first was turned down"
        assert len(asked["Mira"]) == 2 and all(_cast_in(request) == hers.people for request in asked["Mira"]), (
            "the same two on every try, and nobody else from the game"
        )
        first = asked["Mira"][0]
        assert "the game picked who is in your picture: two people, and no one else from this game." in first
        assert "people_references" not in first and "Choose at least one" not in first, "she doesn't choose them"
        assert "AI player" not in first and "is you" not in first, "a plain list of people, AI players like anyone else"
        assert _frame_in(first) == "", "who is in each picture already sets them apart, and their faces stay near"
        assert _lens_in(first) in prompts.SCENE_LENSES, "how her own world shows is drawn all the same"
        assert len({_lens_in(request) for request in asked["Mira"]}) == 1, "the same on her second try"

        his = current.submissions[holmes.id]
        assert len(asked["Sherlock Holmes"]) == 2 and len(his.people) == 2, "two tries at a scene, then the simple one"
        assert _cast_in(asked["Sherlock Holmes"][0]) == his.people
        assert his.prompt == agents.fallback_scene("Sherlock Holmes", "A day at the beach", his.people)["prompt"]
        assert f"with {his.people[0]} and {his.people[1]} as the clear central subjects" in his.prompt
        assert not current.errors and not current.skipped
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_game_picks_one_to_three_people_for_an_ai_players_picture():
    pool = ["Anya", "Derek", "Nora", "Mira", "Iris"]
    rng = random.Random(7)
    counts: Counter[int] = Counter()
    for _ in range(300):
        cast = room_module.draw_cast(pool, 16, rng)
        assert cast == [name for name in pool if name in cast] and len(set(cast)) == len(cast), "in the pool's order"
        counts[len(cast)] += 1
    assert set(counts) == {1, 2, 3} and min(counts.values()) > 60, "one, two or three, about as often each"
    assert {name for _ in range(100) for name in room_module.draw_cast(pool, 16, rng)} == set(pool), "anyone of them"
    assert {len(room_module.draw_cast(["Anya", "Derek"], 16, rng)) for _ in range(50)} == {1, 2}, "no more than there are"
    assert all(len(room_module.draw_cast(pool, 2, rng)) <= 2 for _ in range(50)), "nor than the image model takes"
    assert room_module.draw_cast(["Anya"], 16, rng) == ["Anya"]
    assert room_module.draw_cast([], 16, rng) == [] and room_module.draw_cast(pool, 0, rng) == [], "nobody to draw"


def test_with_people_on_the_ai_players_can_be_in_the_pictures_too(data_dir, run, monkeypatch):
    """People references on: the AI players in the game can be in the pictures, the commentator too, each with
    their portrait as their photo. One called like someone in People stays out: the name is that person's. An AI
    player's scene prompt lists the AI players the game picked for it like anyone else, itself included."""
    asked = _scripted_scenes(monkeypatch, {"Mira": [_scene("Mira and Iris at a picnic", "Friends!")]})
    pools: list[list[str]] = []

    def cast(names, most, rng=random):
        pools.append(list(names))
        return ["Mira", "Iris"]

    monkeypatch.setattr(room_module, "draw_cast", cast)

    async def scenario():
        ctx = await make_context(data_dir)
        ctx.people.create("Derek", "", _photo(), _photo(), [])
        ctx.people.create("Sherlock Holmes", "the real one", _photo(), None, [])
        mira, holmes = await _mira_and_holmes(ctx)
        iris = await ctx.characters.create("Iris", "amused art critic", role="observer")
        await wait_for(lambda: ctx.characters.get_row(iris["id"])["status"] == "ready", label="Iris")
        room, host = await ctx.rooms.create("Anya", "session-host")
        await room.add_human("Guest", "session-guest")
        for character in (mira, holmes):
            await room.add_ai(host.id, character["id"], "contestant")
        await room.add_ai(host.id, iris["id"], "observer")
        await room.update_options(host.id, {"rounds": 1, "usePeople": True})
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        assert room._people_names() == ["Derek", "Sherlock Holmes", "Mira", "Iris"], (
            "People first, then the AI players: the AI Sherlock Holmes stays out, the name is a person's from People"
        )

        await _open_round(room, host, "A day at the beach")
        await room.submit_prompt(host.id, "Mira dancing on the sand", ["mira"])
        assert room.current.generating[host.id]["people"] == ["Mira"], "an AI player alone is someone in the picture"
        mira_player = _by_name(room, "Mira")
        await wait_for(lambda: mira_player.id in room.current.submissions, label="Mira's picture")
        assert room.current.submissions[mira_player.id].people == ["Mira", "Iris"]
        assert pools[0] == ["Derek", "Sherlock Holmes", "Mira", "Iris"], "drawn from everyone the pictures can show"
        request = asked["Mira"][0]
        assert _cast_in(request) == ["Mira", "Iris"] and "- Derek" not in request
        assert "AI player" not in request and "is you" not in request, "they're people in the picture like anyone else"

        iris_player = _by_name(room, "Iris")
        photo = ArtChoice(ART_DEFAULT, None, "Photorealistic")
        picture = room._picture_request(host, "Iris and Sherlock Holmes at a picnic", ["Iris", "Sherlock Holmes"], photo, 16)
        assert "Iris = (input image 1),(amused art critic)" in picture.prompt, "the original people format"
        assert "Sherlock Holmes = (input image 2),(the real one)" in picture.prompt, "the person from People"
        assert picture.references[0].data == ctx.media.path(iris_player.avatar_rel).read_bytes(), "her portrait"
        await ctx.rooms.shutdown()

        # Nobody in People has the game's tag, but the AI players are there to put in the pictures.
        again, host = await ctx.rooms.create("Anya", "session-host-2")
        await again.add_human("Guest", "session-guest-2")
        await again.add_ai(host.id, mira["id"], "contestant")
        await again.update_options(host.id, {"usePeople": True, "peopleTags": ["Book club"]})
        await again.start(host.id)
        assert again.options.use_people is True and again._people_names() == ["Mira"]
        await ctx.rooms.shutdown()

    run(scenario())


def test_an_ai_players_scene_prompt_lists_the_people_the_game_picked():
    """A plain list of the people to use: nothing about who of them is an AI player (itself included), or whether they
    were in its earlier pictures."""
    two = prompts.ai_image_prompt("Mira", "Mira loves hats.", "A picnic", "- Derek at a picnic", ["Derek", "Mira"])
    people = two.split("People References", 1)[1].split("Write your output", 1)[0]
    assert people == (
        " are enabled for this game, and the game picked who is in your picture: two people, and no one else from this"
        f" game.\n{prompts.AI_CAST_HEADING}\n- Derek\n- Mira\n\nGive each of them a clearly visible part in the scene,"
        " and use these exact names in the scene prompt.\nDo not invent people reference names, translate names, shorten"
        " names, or use nicknames.\n\n\n"
    )
    assert "people_references" not in two and "AI player" not in two and "earlier pictures" not in two
    one = prompts.ai_image_prompt("Mira", "Mira loves hats.", "A picnic", "none", ["Derek"])
    assert "your picture: one person, and no one else" in one and "Give this person a clearly visible part" in one


@pytest.mark.parametrize("mood", ["humorous", "artistic", ""])
def test_a_character_the_game_did_not_pick_is_told_to_stay_out_of_its_picture(mood):
    """People references on: an AI player is in its own picture only when the game picked it for it, like anyone else.
    When it didn't, the request says so right after the names of those it picked, and nothing else in it changes."""
    def scene_request(cast, **kwargs) -> str:
        return prompts.ai_image_prompt("Mira", "Mira loves hats.", "A picnic", "none", cast, mood=mood,
                                       people_notes=["Derek: Loves bingo"], **kwargs)

    plain = scene_request(["Derek"])
    assert prompts.NOT_PICKED not in plain and "you yourself" not in plain, "no invitation into it either"
    assert scene_request(["Derek"], painter_picked=False) == plain.replace(
        "or use nicknames.\n", f"or use nicknames.\n{prompts.NOT_PICKED}\n", 1
    )
    assert prompts.NOT_PICKED not in scene_request(None, painter_picked=False), "people references off: nobody is picked"


def test_the_demo_ai_puts_everyone_the_game_picked_in_its_scene():
    request = prompts.ai_image_prompt("Mira", "Mira loves hats.", "A day at the beach", "none", ["Grandma Rosa", "Uncle Max"])
    scene = json.loads(DemoTextProvider().generate(request, task="scene"))
    assert scene["prompt"].startswith("Grandma Rosa and Uncle Max and "), "everyone the game picked"
    assert set(scene) == {"prompt", "why"}, "it doesn't choose anyone"
    plain = prompts.ai_image_prompt("Mira", "Mira loves hats.", "A day at the beach", "none")
    assert prompts.AI_CAST_HEADING not in plain and "People References" not in plain, "people references off"
    assert "Grandma" not in json.loads(DemoTextProvider().generate(plain, task="scene"))["prompt"]
    assert agents.fallback_scene("Mira", "A picnic")["prompt"].startswith("A scene inspired by A picnic, with a clear central")
    assert "with Ann and Bo as the clear central subjects" in agents.fallback_scene("Mira", "A picnic", ["Ann", "Bo"])["prompt"]


def _frame_in(request: str) -> str:
    """How an AI player's scene request says its picture is framed ("": not at all)."""
    match = re.search(r"How your picture is framed this round \(the game picked it, [^)]*\): (.+?)\.\n", request)
    return match.group(1) if match else ""


def test_an_ai_players_scene_prompt_says_how_its_picture_is_framed():
    """The tested block, right after the topic; without a frame, the original request."""
    framed = prompts.ai_image_prompt("Mira", "Mira loves hats.", "Pizza", "none", frame=prompts.SCENE_FRAMES[0])
    assert (
        "Round topic:\nPizza\n\nHow your picture is framed this round (the game picked it, so the players' pictures"
        " don't all look alike): close: the main subject fills most of the picture.\nKeep your own idea for the"
        " picture: only frame it this way.\n\nPrevious image prompts"
    ) in framed
    assert _frame_in(framed) == prompts.SCENE_FRAMES[0]
    plain = prompts.ai_image_prompt("Mira", "Mira loves hats.", "Pizza", "none")
    assert _frame_in(plain) == "" and "Round topic:\nPizza\n\nPrevious image prompts" in plain
    rule = prompts.scene_frame_rule(prompts.SCENE_FRAMES[0])
    assert framed.replace(f"\n{rule}\n", "", 1) == plain, "nothing else changes"
    scene = json.loads(DemoTextProvider().generate(framed, task="scene"))
    assert "inspired by 'Pizza'" in scene["prompt"], "the demo still finds the topic"


def test_the_ai_players_pictures_are_framed_their_own_way_each_round():
    """Close, middle and wide shared out in seat order, three AI players getting all three, and each one's moving on
    every round; more AI players than frames start over."""
    order = list(prompts.SCENE_FRAMES)
    assert room_module.deal_frames(order, 1, 3) == order
    assert room_module.deal_frames(order, 2, 3) == [order[1], order[2], order[0]], "each moves on to the next"
    for players in (1, 2, 3, 5):
        for number in range(1, 7):
            dealt = room_module.deal_frames(order, number, players)
            assert len(dealt) == players and len(set(dealt)) == min(players, 3)
    assert [room_module.deal_frames(order, number, 2)[0] for number in (1, 2, 3)] == order, "all three in a game"
    assert room_module.deal_frames(order, 1, 0) == []


def test_each_ai_players_picture_is_framed_its_own_way(data_dir, run, monkeypatch):
    """Every round, each AI player's scene request says how its picture is framed: no two the same, each moving on
    the next round, the same on a second try, and nobody sees it: it's only in the request."""
    asked = _scripted_scenes(monkeypatch, {"Mira": ["Sorry, prose only."]})  # her first answer isn't a scene

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx), rounds=2)
        assert sorted(room.frame_order) == sorted(prompts.SCENE_FRAMES)
        await _open_round(room, host, "A day at the beach")
        await room.submit_prompt(host.id, "A sandcastle on fire", [])
        await wait_for(lambda: room.phase == VOTING, label="voting")
        shown = json.dumps(build_view(room, host), ensure_ascii=False)
        assert not any(frame in shown for frame in prompts.SCENE_FRAMES), "never shown"
        await room.vote(host.id, _other_picture(room, host))
        await wait_for(lambda: room.phase == RESULTS, label="results")
        await _play_the_round(room, host)  # Mira picks round 2's topic
        topics = [round_.topic for round_ in room.rounds]

        hers, his = asked["Mira"], asked["Sherlock Holmes"]
        assert len(hers) == 3 and len(his) == 2, "her first answer wasn't a scene: a second try in round 1"
        assert _frame_in(hers[0]) == _frame_in(hers[1]), "the second try keeps it"
        for number, (mine, theirs) in enumerate(((hers[1], his[0]), (hers[2], his[1])), start=1):
            for request in (mine, theirs):
                assert f"Round topic:\n{topics[number - 1]}\n\nHow your picture is framed this round" in request
            assert {_frame_in(mine), _frame_in(theirs)} <= set(prompts.SCENE_FRAMES)
            assert _frame_in(mine) != _frame_in(theirs), f"round {number}: framed their own ways"
        assert _frame_in(hers[2]) != _frame_in(hers[1]), "hers moves on in round 2"
        await ctx.rooms.shutdown()

    run(scenario())


def _lens_in(request: str) -> str:
    """Which of ``prompts.SCENE_LENSES`` an AI player's scene request carries ("": the original's two sentences)."""
    found = [lens for lens, words in prompts.SCENE_LENSES.items() if words in request]
    assert len(found) <= 1, "one at a time"
    return found[0] if found else ""


def test_an_ai_players_scene_prompt_says_how_its_own_world_shows():
    """One of the two tested wordings, word for word, in place of the original's two sentences that kept a character
    out of its own era and home world; without one, the original request."""
    plain = prompts.ai_image_prompt("Napoleon", "Napoleon loves order.", "Traffic jam", "none")
    assert prompts.SCENE_LENS_ORIGINAL in plain and _lens_in(plain) == ""
    for lens in ("era", "touches"):
        request = prompts.ai_image_prompt("Napoleon", "Napoleon loves order.", "Traffic jam", "none", lens=lens)
        assert _lens_in(request) == lens and "not making a documentary" not in request
        assert request.replace(prompts.SCENE_LENSES[lens], prompts.SCENE_LENS_ORIGINAL, 1) == plain, "nothing else"
        scene = json.loads(DemoTextProvider().generate(request, task="scene"))
        assert "inspired by 'Traffic jam'" in scene["prompt"], "the demo still finds the topic"
    assert prompts.SCENE_LENSES["era"] == (
        "The character knows what the topic means, but imagines it the way someone from their own world and time would:"
        " let the places, era, people, clothes and things they know show in the picture itself, or show something they"
        " never knew the way they would picture or misunderstand it.\n" + prompts.LENS_NOT_THE_SUBJECT
    )
    assert prompts.SCENE_LENSES["touches"] == (
        "The character knows what the topic means, and the picture shows it the way the players would recognize it, in"
        " the world it belongs to (a modern topic stays modern). Their own world shows through in it: a detail, custom,"
        " building, piece of clothing or way of seeing things from their own time and place, the way they would picture"
        " it.\n" + prompts.LENS_NOT_THE_SUBJECT
    )
    assert prompts.LENS_NOT_THE_SUBJECT == (
        "Their background is the lens, not the subject: don't paint their own famous moments, canon events, uniforms,"
        " signature props or a portrait of themselves unless the round topic strongly and naturally calls for them."
    )


def test_how_a_characters_own_world_shows_is_drawn_at_random():
    """Era or touches, about half each."""
    rng = random.Random(7)
    drawn = [room_module.draw_lens(rng) for _ in range(400)]
    assert set(drawn) == {"era", "touches"} == set(prompts.SCENE_LENSES)
    assert 150 < drawn.count("era") < 250, "about half each"


def test_each_ai_players_picture_gets_its_own_draw(data_dir, run, monkeypatch):
    """In a game whose AI players paint artistic pictures, how the character's own world shows is drawn for each picture:
    every scene request carries one, a second try keeps the picture's, and nobody sees it: it's only in the request."""
    asked = _scripted_scenes(monkeypatch, {"Mira": ["Sorry, prose only."]})  # her first answer isn't a scene
    drawn: list[str] = []
    script = iter(["era", "touches", "touches", "era"])

    def scripted(rng=None):
        drawn.append(next(script))
        return drawn[-1]

    monkeypatch.setattr(room_module, "draw_lens", scripted)

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(
            ctx, await _mira_and_holmes(ctx), rounds=2, options={"aiPictures": "artistic"}
        )
        await _open_round(room, host, "A day at the beach")
        await room.submit_prompt(host.id, "A sandcastle on fire", [])
        await wait_for(lambda: room.phase == VOTING, label="voting")
        shown = json.dumps(build_view(room, host), ensure_ascii=False)
        assert "the lens, not the subject" not in shown and "Lean towards art" not in shown, "never shown"
        await room.vote(host.id, _other_picture(room, host))
        await wait_for(lambda: room.phase == RESULTS, label="results")
        await _play_the_round(room, host)  # Mira picks round 2's topic

        hers, his = asked["Mira"], asked["Sherlock Holmes"]
        assert len(hers) == 3 and len(his) == 2, "her first answer wasn't a scene: a second try in round 1"
        assert len(drawn) == 4, "one draw for each picture, not for each try"
        assert _lens_in(hers[0]) == _lens_in(hers[1]), "the second try keeps it"
        for mine, theirs in ((hers[1], his[0]), (hers[2], his[1])):
            assert {_lens_in(mine), _lens_in(theirs)} == {"era", "touches"}, "each picture its own draw"
        assert not any("not making a documentary" in request for request in hers + his), "never the original's"
        assert all(prompts.SCENE_ARTISTIC in request for request in hers + his), "leaning towards art, every one"
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_humorous_scene_prompt_with_people_is_the_tested_one():
    """Humorous, with people in the picture: the tested block in place of the original's call for imagination and the
    character's own world, no variety list, an explanation that owns the joke, and who the people in the picture are
    under their names. Everything else is the original's request, which is as it was."""
    cast = ["Grandma Rosa", "Uncle Max", "Mira"]
    notes = ["Grandma Rosa: Loves bingo, wife of Uncle Max", "Mira: A sarcastic fashion critic."]

    def scene_request(**kwargs) -> str:
        return prompts.ai_image_prompt("Dracula", "Dracula bio.", "Secret ingredient", "- earlier", cast, "Russian",
                                       **kwargs)

    plain = scene_request()
    assert prompts.ROAST_RULES not in plain and prompts.WHO_THEY_ARE_HEADING not in plain
    assert f"{prompts.SCENE_INSPIRATION}\n{prompts.SCENE_LENS_ORIGINAL}\n" in plain and prompts.SCENE_VARIETY in plain
    assert scene_request(people_notes=notes) == plain, "who they are is for Humorous only"
    roast = scene_request(mood="humorous", people_notes=notes)
    assert roast == (
        plain.replace(f"{prompts.SCENE_INSPIRATION}\n{prompts.SCENE_LENS_ORIGINAL}\n", prompts.ROAST_RULES, 1)
        .replace(f"{prompts.SCENE_VARIETY}\n", "", 1)
        .replace(prompts.SCENE_TALK, prompts.ROAST_TALK, 1)
        .replace(
            "or use nicknames.\n",
            "or use nicknames.\nWho they are:\n- Grandma Rosa: Loves bingo, wife of Uncle Max\n"
            "- Mira: A sarcastic fashion critic.\n",
            1,
        )
    ), "the tested request, word for word"
    assert scene_request(mood="humorous", people_notes=notes, lens="era") == roast, "no lens: it would forbid self-mockery"
    assert prompts.WHO_THEY_ARE_HEADING not in scene_request(mood="humorous"), "nobody described: no heading"
    assert prompts.ROAST_RULES.startswith(
        "ROAST MODE: you're playing to make the room laugh at someone, in your own style: anyone who sees the picture "
        "should know at once that you painted it."
    )
    for tested in (
        "what about them here would strike you, of all beings, as ridiculous?",
        "Then paint it the way your world would see it, literally: a pirate paints a mutiny, a chef a kitchen disaster, "
        "a detective a crime scene.",
        "who, what they're getting wrong, and the touch of your world that turns it into a joke",
        "never their bodies or looks (weight, height, hair, skin), their health, race or religion, not even through a "
        "gift, a product or a sign: everyone pictured should laugh too.",
    ):
        assert tested in prompts.ROAST_RULES
    scene = json.loads(DemoTextProvider().generate(roast, task="scene"))
    assert scene["prompt"].startswith("Grandma Rosa and Uncle Max and Mira, caught "), "the demo roasts them too"
    assert scene["why"].startswith("Sorry, Grandma Rosa: 'Secret ingredient' made me do it.")


def test_humorous_without_people_and_artistic_scene_prompts():
    """Without anyone in the picture, Humorous asks for a funny picture of the topic: there's nobody to tease, the
    request names no people, and the character stays out of it too. Artistic is the original's request with one thing
    more: it leans towards art, and the character's own world shows in it as before. Both are framed as ever."""
    def scene_request(**kwargs) -> str:
        return prompts.ai_image_prompt("Dracula", "Dracula bio.", "Secret ingredient", "- earlier", None, "Russian",
                                       frame=prompts.SCENE_FRAMES[0], **kwargs)

    plain = scene_request(lens="era")
    assert scene_request(lens="era", mood="artistic") == plain.replace(
        f"{prompts.SCENE_INSPIRATION}\n", f"{prompts.SCENE_INSPIRATION}\n{prompts.SCENE_ARTISTIC}\n", 1
    ), "the original's request, leaning towards art"
    funny = scene_request(mood="humorous")
    assert funny == (
        scene_request().replace(f"{prompts.SCENE_INSPIRATION}\n{prompts.SCENE_LENS_ORIGINAL}\n", prompts.COMEDY_RULES, 1)
        .replace(f"{prompts.SCENE_VARIETY}\n", "", 1).replace(prompts.SCENE_TALK, prompts.COMEDY_TALK, 1)
    )
    assert prompts.ROAST_RULES not in funny and "People References" not in funny and "ROAST" not in funny
    assert "neither are you: don't put yourself in it, not by name and not by description either." in funny
    assert "you yourself" not in funny and "or on you" not in funny, "and nothing in it invites the character in"
    assert "a portrait of themselves unless" in plain, "Artistic keeps it out in the lens's words"
    assert scene_request(mood="humorous", lens="era", people_notes=["Ann: loves bingo"]) == funny, "nobody to describe"
    for request in (funny, scene_request(mood="artistic")):
        assert _frame_in(request) == prompts.SCENE_FRAMES[0], "framed as ever"
    joke = json.loads(DemoTextProvider().generate(funny, task="scene"))
    assert joke["prompt"].startswith("The proudest guest at the party, caught "), "the demo jokes too"


def test_without_people_a_humorous_game_paints_funny_pictures(data_dir, run, monkeypatch):
    """Humorous is how AI players paint in a new game. With People in pictures off, every AI player's scene request
    asks for a funny picture of the topic, framed its own way, with no lens of its own world drawn."""
    asked = _scripted_scenes(monkeypatch, {})
    monkeypatch.setattr(room_module, "draw_lens", lambda rng=None: pytest.fail("no lens for a humorous picture"))

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx), rounds=1)
        assert room.options.ai_pictures == "humorous" and not room.options.use_people
        await _open_round(room, host, "Secret ingredient")
        await room.submit_prompt(host.id, "A frog in the soup", [])
        await wait_for(lambda: room.phase == VOTING, label="voting")
        requests = [asked[name][0] for name in ("Mira", "Sherlock Holmes")]
        assert all(prompts.COMEDY_RULES in request and prompts.ROAST_RULES not in request for request in requests)
        assert len({_frame_in(request) for request in requests} - {""}) == 2, "each framed its own way"
        assert "HUMOR MODE" not in json.dumps(build_view(room, host)), "never shown"
        await ctx.rooms.shutdown()

    run(scenario())


def test_with_people_in_a_humorous_game_every_ai_player_makes_fun_of_them(data_dir, run, monkeypatch):
    """Humorous with People in pictures on, one setting for the whole game: every AI player's scene request makes fun of
    the people in its picture, saying who they are (their People description, an AI player's summary; nobody without
    one), with no lens of its own world drawn. Nobody sees any of it: it's only in the request."""
    monkeypatch.setattr(config, "AI_CAST", (3, 3))
    asked = _scripted_scenes(monkeypatch, {})
    lenses: list[str] = []
    monkeypatch.setattr(room_module, "draw_lens", lambda rng=None: lenses.append("era") or "era")

    async def scenario():
        ctx = await make_context(data_dir)
        ctx.people.create("Grandma Rosa", "Loves bingo, wife of Uncle Max", _photo(), None, [])
        ctx.people.create("Uncle Max", "", _photo(), None, [])
        characters = await _mira_and_holmes(ctx)
        room, host = await _host_and_two_ai_players(
            ctx, characters, rounds=1, options={"usePeople": True, "aiPictures": "humorous"}
        )
        await _open_round(room, host, "Secret ingredient")
        await room.submit_prompt(host.id, "Uncle Max baking a cake with a frog inside", ["Uncle Max"])
        await wait_for(lambda: room.phase == VOTING, label="voting")
        shown = json.dumps(build_view(room, host), ensure_ascii=False)
        assert "ROAST MODE" not in shown and "Who they are" not in shown, "never shown"

        about = {"Grandma Rosa": "Loves bingo, wife of Uncle Max"}
        for character in characters:
            summary = ctx.characters.repo.get(character["id"])["summary"]
            assert summary, "the demo sums up every character"
            about[character["name"]] = summary
        for name in ("Mira", "Sherlock Holmes"):
            request = asked[name][0]
            assert prompts.ROAST_RULES in request and prompts.SCENE_INSPIRATION not in request
            assert _lens_in(request) == "" and prompts.SCENE_LENS_ORIGINAL not in request
            cast = _cast_in(request)
            assert len(cast) == 3 and set(cast) <= {"Grandma Rosa", "Uncle Max", "Mira", "Sherlock Holmes"}
            assert (prompts.NOT_PICKED in request) == (name not in cast), "in its own picture only when it's picked"
            listed = request.split(f"{prompts.WHO_THEY_ARE_HEADING}\n", 1)[1].split("\n\n", 1)[0].splitlines()
            assert listed == [f"- {person}: {about[person]}" for person in cast if person in about], (
                "who they are, in the cast's order; Uncle Max has no description"
            )
            picture = room.current.submissions[_by_name(room, name).id]
            assert picture.why.startswith("Sorry, "), "the demo's joke, owned"
        assert not lenses, "no lens drawn for a humorous picture"
        await ctx.rooms.shutdown()

    run(scenario())


@pytest.mark.parametrize("pictures", ["humorous", "artistic"])
def test_an_ai_player_is_in_its_own_picture_only_when_the_game_picked_it(data_dir, run, monkeypatch, pictures):
    """People references on: the game picks who is in an AI player's picture, and its painter is one of them or not, like
    anyone else. When it isn't, its request tells it to stay out. Only the people picked have their photos sent with the
    picture, even when a scene names its painter all the same."""
    monkeypatch.setattr(room_module, "draw_cast", lambda names, most, rng=None: ["Uncle Max", "Mira"])
    asked = _scripted_scenes(monkeypatch, {
        "Mira": [_scene("Mira, scowling through a monocle, judges Uncle Max's baking", "Darling, no.")],
        "Sherlock Holmes": [_scene("Sherlock Holmes hunts Uncle Max's lost cake under Mira's hats", "Obvious.")],
    })

    async def scenario():
        ctx = await make_context(data_dir)
        ctx.people.create("Uncle Max", "Bakes on Sundays", _photo(), None, [])
        room, host = await _host_and_two_ai_players(
            ctx, await _mira_and_holmes(ctx), rounds=1, options={"usePeople": True, "aiPictures": pictures}
        )
        painted: dict[str, list[str]] = {}
        render = room._render

        async def spy(round_id, player, prompt, people, art):
            painted[player.name] = list(people)
            return await render(round_id, player, prompt, people, art)

        room._render = spy
        await _open_round(room, host, "Secret ingredient")
        mira, holmes, current = _by_name(room, "Mira"), _by_name(room, "Sherlock Holmes"), room.current
        await wait_for(lambda: {mira.id, holmes.id} <= set(current.submissions), label="the AI players' pictures")
        assert prompts.NOT_PICKED not in asked["Mira"][0], "the game picked her"
        assert prompts.NOT_PICKED in asked["Sherlock Holmes"][0], "but not him"
        for player in (mira, holmes):
            assert painted[player.name] == ["Uncle Max", "Mira"]
            assert current.submissions[player.id].people == ["Uncle Max", "Mira"]
        await ctx.rooms.shutdown()

    run(scenario())


def test_how_the_ai_players_paint_and_talk_is_the_hosts_to_pick_in_the_lobby(data_dir, run):
    """Only the host picks how the AI players paint (Humorous or Artistic) and how much they talk (Quiet, Normal or
    Chatty), and only in the lobby; everyone sees what's picked."""

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        assert (room.options.ai_pictures, room.options.chattiness) == ("humorous", "normal"), "a new game's"
        for change, picks in (({"aiPictures": "artistic"}, "Humorous or Artistic"), ({"chattiness": "quiet"}, "Quiet, Normal or Chatty")):
            [(name, value)] = change.items()
            with pytest.raises(GameError, match="Only the host"):
                await room.update_options(guest.id, change)
            for wrong in ("spicy", "", None):
                with pytest.raises(GameError, match=picks):
                    await room.update_options(host.id, {name: wrong})
            await room.update_options(host.id, change)
            assert build_view(room, guest)["options"][name] == value, "everyone sees it"
        mira = await ctx.characters.create("Mira")
        await wait_for(lambda: ctx.characters.get_row(mira["id"])["status"] == "ready", label="Mira")
        await room.add_ai(host.id, mira["id"], "contestant")
        await room.start(host.id)
        for change in ({"aiPictures": "humorous"}, {"chattiness": "normal"}):
            with pytest.raises(GameError, match="locked"):
                await room.update_options(host.id, change)
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_games_chattiness_reaches_every_line(data_dir, run, monkeypatch):
    """One Chattiness for every AI player in the game: the director draws every line's length and every chance by it, for
    the hellos, the answers, the votes and the crowning alike, and an AI character has none of its own."""
    levels: dict[str, set[str]] = {"cap": set(), "chance": set()}
    cap, chance = chatter.cap, chatter.chance
    monkeypatch.setattr(chatter, "cap", lambda kind, level="none", **more: levels["cap"].add(f"{kind}:{level}") or cap(kind, level, **more))
    monkeypatch.setattr(chatter, "chance", lambda normal, level="none": levels["chance"].add(level) or chance(normal, level))

    async def scenario():
        ctx = await make_context(data_dir)
        characters = await _mira_and_holmes(ctx)
        room, host = await _host_and_two_ai_players(ctx, characters, rounds=1, options={"chattiness": "chatty"})
        await wait_for(lambda: len(_chat(room, CHAT_GREETING)) == 2 and room.chat_idle(), label="hellos")
        await room.post_chat(host.id, "Ready?")
        await wait_for(lambda: _chat(room, "") and room.chat_idle(), label="an answer")
        await _play_the_round(room, host, "Secret ingredient")
        await room.finish(host.id)
        await wait_for(lambda: len(_chat(room, CHAT_FINAL)) == 2 and room.chat_idle(), label="the crowning")
        kinds = {entry.split(":")[0] for entry in levels["cap"]}
        assert {"greeting", "vote", "final"} <= kinds and kinds & {"reply", "follow"}
        assert {entry.split(":")[1] for entry in levels["cap"]} == {"chatty"} == levels["chance"], "nothing else decides"
        assert all("chattiness" not in character for character in ctx.characters.list())
        await ctx.rooms.shutdown()

    run(scenario())


def test_after_two_tries_an_ai_player_paints_the_simple_scene(data_dir, run, monkeypatch):
    """Two tries at its own scene, never more. Then the simple scene is painted, and if even that fails, the
    round goes on without that AI player."""
    monkeypatch.setattr(room_module, "SCENE_RETRY_DELAY_SECONDS", 0)
    asked = _scripted_scenes(
        monkeypatch,
        {"Mira": [TransientProviderError("The text model is busy."), _scene("A forbidden gala", "Glamour!")]},
    )

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx), rounds=1)
        painted = _refuse_pictures(
            room, lambda player, prompt: "forbidden" in prompt or player.name == "Sherlock Holmes"
        )
        await _open_round(room, host, "A day at the beach")
        mira, holmes, current = _by_name(room, "Mira"), _by_name(room, "Sherlock Holmes"), room.current
        await wait_for(lambda: mira.id in current.submissions and holmes.id in current.skipped, label="AI players done")
        simple = agents.fallback_scene("Mira", "A day at the beach")["prompt"]
        assert current.submissions[mira.id].prompt == simple, "a busy model, then a refused scene: the simple one"
        assert current.submissions[mira.id].why == "Glamour!", "with what she had in mind"
        assert len(asked["Mira"]) == 2 and len(asked["Sherlock Holmes"]) == 2, "two tries at a scene, never more"
        his = [prompt for name, prompt in painted if name == "Sherlock Holmes"]
        assert len(his) == 3 and his[-1] == simple, "his two scenes, then the simple one"
        assert holmes.id not in current.submissions and current.errors[holmes.id]
        assert room.phase == DRAWING and not current.painting, "the round only waits for the host now"
        await room.submit_prompt(host.id, "A sandcastle on fire", [])
        await wait_for(lambda: room.phase == VOTING, label="voting without Holmes")
        assert len(build_view(room, host)["round"]["ballot"]) == 2
        await ctx.rooms.shutdown()

    run(scenario())



# ------------------------------------------------------------------ voices
class _Voices(VoiceProvider):
    """An ElevenLabs account in the tests: room for ``slots`` voices, and it can lose one (take it out of ``alive``)."""

    id = "elevenlabs"
    audio_suffix = ".mp3"

    def __init__(self, slots: int = 30, fail: Exception | None = None, audio_tags: bool = False, reports: bool = True):
        self.slots = slots
        self.reports = reports  # False: the account doesn't say how full it is (a key without User: Read)
        self.fail = fail  # the next line read aloud fails like this
        self.audio_tags = audio_tags  # True: a speech model that acts out audio tags, as Eleven v4 Turbo does
        self.alive: set[str] = set()
        self.made = 0
        self.descriptions: list[str] = []  # what each voice was designed from
        self.spoken: list[tuple[str, str]] = []
        self.deleted: list[str] = []
        self.clones: list[tuple[bytes, str]] = []  # each recording a voice was cloned from, with its file name
        self.clone_fail: Exception | None = None  # the next clone fails like this
        self.lock = threading.Lock()

    def create_voice(self, description: str, name: str) -> str:
        with self.lock:
            if len(self.alive) >= self.slots:
                raise VoiceLimitReached("ElevenLabs voice creation failed with status 400: voice_limit_reached")
            self.descriptions.append(description)
            self.made += 1
            voice_id = f"voice-{self.made}"
            self.alive.add(voice_id)
            return voice_id

    def clone_voice(self, audio: bytes, filename: str, name: str) -> str:
        with self.lock:
            if self.clone_fail is not None:
                failure, self.clone_fail = self.clone_fail, None
                raise failure
            if len(self.alive) >= self.slots:
                raise VoiceLimitReached("ElevenLabs voice cloning failed with status 400: voice_limit_reached")
            self.clones.append((audio, filename))
            voice_id = f"clone-{len(self.clones)}"
            self.alive.add(voice_id)
            return voice_id

    def speak(self, voice_id: str, text: str) -> bytes:
        if self.fail is not None:
            failure, self.fail = self.fail, None
            raise failure
        if voice_id not in self.alive:
            raise VoiceNotFound(f"No voice {voice_id}")
        self.spoken.append((voice_id, text))
        return b"ID3 " + text.encode()

    def delete_voice(self, voice_id: str) -> bool:
        with self.lock:
            self.deleted.append(voice_id)
            if voice_id not in self.alive:
                return False
            self.alive.discard(voice_id)
            return True

    def voice_exists(self, voice_id: str) -> bool | None:
        return voice_id in self.alive

    def voice_slots(self) -> tuple[int, int] | None:
        return (len(self.alive), self.slots) if self.reports else None


def _with_voices(ctx, monkeypatch, voices: _Voices | None = None) -> _Voices:
    voices = voices or _Voices()
    monkeypatch.setattr(ctx.providers, "voice", lambda: voices)
    monkeypatch.setattr(ctx.providers, "voice_ready", lambda: True)
    return voices


def _shown(room, message, viewer=None) -> dict:
    return next(m for m in build_view(room, viewer)["chat"]["messages"] if m["id"] == message.id)


def test_ai_lines_in_the_chat_are_read_aloud_only_when_someone_plays_them(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir)
        voices = _with_voices(ctx, monkeypatch)
        mira, holmes = await _mira_and_holmes(ctx)
        assert ctx.characters.get_row(mira["id"])["voice_id"] is None, "a new character has no voice yet"
        room, host = await _host_and_two_ai_players(ctx, [mira, holmes], options={"voices": True})
        assert all(p.voice_id for p in room.ai_players()) and voices.made == 2, "voices are made as the game starts"
        await wait_for(lambda: len(_chat(room, CHAT_GREETING)) == 2, label="greetings")
        assert voices.spoken == [], "nothing is read aloud until a device plays it"
        hello = _chat(room, CHAT_GREETING)[0]
        assert _shown(room, hello, host)["voice"] is True and _shown(room, hello, host)["audioUrl"] == ""

        # Devices that play it at the same time get the same clip, read aloud once, and it's kept.
        first, second = await asyncio.gather(room.chat_voice(hello.id), room.chat_voice(hello.id))
        assert first == second and first.endswith(".mp3") and ctx.media.exists(first)
        assert voices.spoken == [(room.players[hello.player_id].voice_id, hello.text)]
        assert await room.chat_voice(hello.id) == first and len(voices.spoken) == 1
        assert _shown(room, hello)["audioUrl"] == ctx.media.url(first), "the big screen has it too"

        # People speak for themselves.
        await room.post_chat(host.id, "Good luck, both of you!")
        said = next(m for m in room.chat if m.player_id == host.id)
        assert _shown(room, said, host)["voice"] is False
        with pytest.raises(GameError, match="isn't read aloud"):
            await room.chat_voice(said.id)

        # Pictures and votes record nothing: a vote is read aloud from the chat, once the results are in.
        await wait_for(lambda: room.chat_responder_id is None and not room._chat_queue, label="AI answers")
        before = len(voices.spoken)
        await _play_the_round(room, host)
        await wait_for(lambda: len(_chat(room, CHAT_VOTE)) == 2, label="AI votes in the chat")
        assert len(voices.spoken) == before, "the round itself made no clips"
        vote = _chat(room, CHAT_VOTE)[0]
        assert await room.chat_voice(vote.id) and voices.spoken[-1][1] == vote.text and len(voices.spoken) == before + 1
        results = build_view(room, host)["round"]["results"]
        assert not any("udio" in key for item in results["submissions"] + results["votes"] for key in item)
        await ctx.rooms.shutdown()

    run(scenario())


def test_an_ai_line_shows_once_the_hosts_device_starts_reading_it_aloud(data_dir, run, monkeypatch):
    """With AI voices on, the host's device reads the AI players' lines aloud, and each shows in the chat as its
    voice starts: until then only the host's devices get it. It shows by itself when nobody can read it: its
    voice couldn't be made, the host's device is gone, or it waited too long."""
    monkeypatch.setattr(room_module, "HELD_CHECK_SECONDS", 0.02)

    async def scenario():
        ctx = await make_context(data_dir)
        voices = _with_voices(ctx, monkeypatch)
        mira, holmes = await _mira_and_holmes(ctx)
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        for character in (mira, holmes):
            await room.add_ai(host.id, character["id"], "contestant")
        await room.update_options(host.id, {"voices": True})
        room.connect(host.id, +1)  # the host's device follows the game
        await room.start(host.id)
        await wait_for(lambda: len(_chat(room, CHAT_GREETING)) == 2, label="greetings")
        first, second = _chat(room, CHAT_GREETING)
        assert first.held and second.held, "both hellos wait for their voices"

        def ids(viewer) -> list[str]:
            return [m["id"] for m in build_view(room, viewer)["chat"]["messages"]]

        assert first.id not in ids(guest) and first.id not in ids(None), "nobody else sees a line before its voice"
        assert _shown(room, first, host)["held"] is True and _shown(room, first, host)["voice"] is True
        with pytest.raises(GameError, match="Only the host"):
            await room.show_chat(guest.id, first.id)
        assert await room.chat_voice(first.id), "the host's device reads it aloud"
        assert first.held, "a clip made doesn't show it: the voice has to start"

        await room.post_chat(guest.id, "Hi, everyone!")  # said while the hellos wait
        said = next(m for m in room.chat if m.player_id == guest.id)
        await room.show_chat(host.id, first.id)  # its voice started on the host's device
        assert not first.held and ids(guest).index(said.id) < ids(guest).index(first.id), (
            "a line comes in as it's read aloud, after what was said meanwhile"
        )
        await room.show_chat(host.id, first.id)  # again: nothing changes

        voices.fail = ProviderError("ElevenLabs speech failed with status 500: boom")
        with pytest.raises(GameError, match="couldn't be read aloud"):
            await room.chat_voice(second.id)
        assert not second.held and second.id in ids(guest), "a line whose voice couldn't be made shows without it"

        # The host's device goes: what waits shows by itself, and new lines don't wait any more.
        await wait_for(lambda: room.chat_responder_id is None and not room._chat_queue, label="AI answers")
        assert any(m.held for m in room.chat), "the answers to Anya wait for their voices too"
        monkeypatch.setattr(room_module, "HOST_AWAY_SECONDS", 0.05)
        room.connect(host.id, -1)
        await wait_for(lambda: not any(m.held for m in room.chat), label="lines show once the host's device is gone")
        count = len(room.chat)
        await room.post_chat(guest.id, "Still there?")
        await wait_for(lambda: room.chat_idle() and len(room.chat) >= count + 2, label="AI answers")
        assert not any(m.held for m in room.chat)

        # Back: a line nobody says has started shows once it has waited long enough after the last one shown.
        room.connect(host.id, +1)
        monkeypatch.setattr(room_module, "VOICE_HOLD_SECONDS", 0.2)
        await room.post_chat(guest.id, "Hello again!")
        await wait_for(lambda: any(m.held for m in room.chat), label="an answer waits")
        await wait_for(lambda: room.chat_responder_id is None and not any(m.held for m in room.chat), label="shown by itself")
        orders = [m.order for m in sorted(room.chat, key=lambda m: m.order)]
        assert len(set(orders)) == len(room.chat), "every line has a place of its own"
        await ctx.rooms.shutdown()

    run(scenario())


def test_lines_waiting_for_a_voice_that_never_starts_show_together(data_dir, run, monkeypatch):
    """The host's device is there but stopped reading the voices (a line paused on it, say): once the oldest line
    has waited VOICE_HOLD_SECONDS, every line waiting shows, in order, rather than one more each time."""
    monkeypatch.setattr(room_module, "HELD_CHECK_SECONDS", 0.02)

    async def scenario():
        ctx = await make_context(data_dir)
        _with_voices(ctx, monkeypatch)
        mira, holmes = await _mira_and_holmes(ctx)
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-guest")
        for character in (mira, holmes):
            await room.add_ai(host.id, character["id"], "contestant")
        await room.update_options(host.id, {"voices": True})
        room.connect(host.id, +1)  # the host's device follows the game, but never says a voice started
        await room.start(host.id)
        await wait_for(lambda: len(_chat(room, CHAT_GREETING)) == 2, label="greetings")
        first, second = _chat(room, CHAT_GREETING)
        assert first.held and second.held, "both hellos wait for their voices"

        monkeypatch.setattr(room_module, "VOICE_HOLD_SECONDS", 0.5)
        await wait_for(lambda: not first.held, label="the first hello shows by itself")
        assert not second.held, "the hello behind it doesn't wait VOICE_HOLD_SECONDS more"
        assert first.order < second.order, "they show in the order they were said"
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_line_that_couldnt_be_read_aloud_says_why_until_play_is_pressed(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir)
        voices = _with_voices(ctx, monkeypatch)
        room, _host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx), options={"voices": True})
        await wait_for(lambda: _chat(room, CHAT_GREETING), label="greeting")
        hello = _chat(room, CHAT_GREETING)[0]
        voices.fail = ProviderError('ElevenLabs speech failed with status 401: {"detail": {"status": "quota_exceeded"}}')
        with pytest.raises(GameError, match="credits are used up"):
            await room.chat_voice(hello.id)
        with pytest.raises(GameError, match="credits are used up"):
            await room.chat_voice(hello.id)  # a device playing it by itself: not asked again
        assert voices.spoken == []
        assert (await room.chat_voice(hello.id, again=True)).endswith(".mp3"), "someone pressed play"
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_voice_the_account_lost_is_made_again_when_the_next_game_starts(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir)
        voices = _with_voices(ctx, monkeypatch)
        characters = await _mira_and_holmes(ctx)
        room, _host = await _host_and_two_ai_players(ctx, characters, options={"voices": True})
        mira = next(p for p in room.ai_players() if p.name == "Mira")
        holmes = next(p for p in room.ai_players() if p.name == "Sherlock Holmes")
        lost_mira, lost_holmes = mira.voice_id, holmes.voice_id
        await wait_for(lambda: len(_chat(room, CHAT_GREETING)) == 2, label="greetings")

        # The account loses Mira's voice mid-game: she stays quiet for the rest of it.
        voices.alive.discard(lost_mira)
        hello = next(m for m in _chat(room, CHAT_GREETING) if m.player_id == mira.id)
        with pytest.raises(GameError, match="isn't in the ElevenLabs account any more"):
            await room.chat_voice(hello.id)
        assert mira.voice_id is None and ctx.characters.get_row(characters[0]["id"])["voice_id"] is None
        assert _shown(room, hello)["voice"] is False

        # Holmes's goes too, unnoticed. The next game checks each voice as it starts.
        voices.alive.discard(lost_holmes)
        again, host = await ctx.rooms.create("Anya", "session-anya")
        for character in characters:
            await again.add_ai(host.id, character["id"], "contestant")
        await again.update_options(host.id, {"voices": True})
        await again.start(host.id)
        await wait_for(lambda: again.phase == READY, label="the next game")
        new = {p.name: p.voice_id for p in again.ai_players()}
        assert set(new.values()) <= voices.alive and new["Sherlock Holmes"] != lost_holmes and voices.made == 4
        await ctx.rooms.shutdown()

    run(scenario())


async def _voice_room(coroutine) -> VoiceRoomNeeded:
    with pytest.raises(VoiceRoomNeeded) as refused:
        await coroutine
    return refused.value


def test_a_full_voice_account_asks_which_voices_go_before_the_game_starts(data_dir, run, monkeypatch):
    """With AI voices on and no room in the voice account for every AI player's voice, the game doesn't start: the
    host picks which characters' voices go (never one of a character in an open game). Nothing is deleted by itself.
    A voice the account had lost already frees nothing."""

    async def scenario():
        ctx = await make_context(data_dir)
        voices = _with_voices(ctx, monkeypatch, _Voices(slots=2))
        ghost = await ctx.characters.create("Ghost")
        iris = await ctx.characters.create("Iris", "amused art critic")
        mira, holmes = await _mira_and_holmes(ctx)
        ctx.characters.repo.update(ghost["id"], voice_id="voice-lost")
        await ctx.characters.voice_sample(iris["id"])  # Iris's voice, made by hand on the AI characters page
        assert voices.alive == {"voice-1"}

        room, host = await ctx.rooms.create("Derek", "session-host")
        for character in (mira, holmes):
            await room.add_ai(host.id, character["id"], "contestant")
        await room.update_options(host.id, {"voices": True})
        full = await _voice_room(room.start(host.id))
        assert full.waiting == ["Mira", "Sherlock Holmes"] and full.needed == 1 and full.slots == (1, 2)
        assert [choice["name"] for choice in full.choices] == ["Ghost", "Iris"], "least recently played first"
        assert full.view()["plansUrl"].startswith("https://elevenlabs.io/") and full.view()["limit"] == 2
        assert str(full) == "Your ElevenLabs account doesn't have room for every voice this game needs. Pick 1 voice to delete."
        assert room.phase == LOBBY and voices.deleted == [] and voices.made == 1, "nothing deleted, nothing designed"

        assert await ctx.characters.remove_voice(ghost["id"], ctx.rooms.characters_in_use()) is False, "it was gone"
        again = await _voice_room(room.start(host.id))
        assert [choice["name"] for choice in again.choices] == ["Iris"]
        with pytest.raises(LibraryError, match="is in a game right now"):
            await ctx.characters.remove_voice(mira["id"], ctx.rooms.characters_in_use())
        assert await ctx.characters.remove_voice(iris["id"], ctx.rooms.characters_in_use()) is True
        assert ctx.characters.get_row(iris["id"])["voice_id"] is None and voices.deleted == ["voice-lost", "voice-1"]

        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        assert all(p.voice_id for p in room.ai_players()) and {p.voice_id for p in room.ai_players()} == voices.alive
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_host_may_start_without_the_voices_there_is_no_room_for(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir)
        voices = _with_voices(ctx, monkeypatch, _Voices(slots=2))
        iris = await ctx.characters.create("Iris", "amused art critic")
        mira, holmes = await _mira_and_holmes(ctx)
        await ctx.characters.voice_sample(iris["id"])

        room, host = await ctx.rooms.create("Derek", "session-host")
        for character in (mira, holmes):
            await room.add_ai(host.id, character["id"], "contestant")
        await room.update_options(host.id, {"voices": True})
        await room.start(host.id, voice_check=False)
        await wait_for(lambda: room.phase == READY, label="ready")
        voiced = [p for p in room.ai_players() if p.voice_id]
        quiet = [p for p in room.ai_players() if not p.voice_id]
        assert len(voiced) == 1 and len(quiet) == 1, "the one free voice goes to whoever got there first"
        assert quiet[0].prep_note == "Voice unavailable this game."
        row = ctx.characters.get_row(quiet[0].character_id)
        assert row["voice_error"] == NO_VOICE_ROOM and row["voice_status"] == "none", "its page says why"
        assert voices.deleted == [] and voices.made == 2, "nothing deleted, and the full account designed nothing"
        await ctx.rooms.shutdown()

    run(scenario())


def test_create_voice_asks_which_voice_goes_when_the_account_is_full(data_dir, run, monkeypatch):
    """Create voice on a full account asks which voice goes: before designing anything when the account says it's
    full, or once ElevenLabs refuses the new voice when it can't say. Cloning may let the character's own voice go."""

    async def scenario():
        ctx = await make_context(data_dir)
        voices = _with_voices(ctx, monkeypatch, _Voices(slots=1))
        mira, holmes = await _mira_and_holmes(ctx)
        await ctx.characters.voice_sample(holmes["id"])

        full = await _voice_room(ctx.characters.voice_sample(mira["id"], ctx.rooms.characters_in_use()))
        assert full.waiting == ["Mira"] and [choice["name"] for choice in full.choices] == ["Sherlock Holmes"]
        assert str(full) == "Your ElevenLabs account is full: it has no room for Mira's voice. Pick a voice to delete."
        assert voices.made == 1, "nothing was designed"
        voices.reports = False
        await _voice_room(ctx.characters.voice_sample(mira["id"]))
        row = ctx.characters.get_row(mira["id"])
        assert (row["voice_id"], row["voice_status"], row["voice_error"]) == (None, "none", "")

        await ctx.characters.remove_voice(holmes["id"])
        assert (await ctx.characters.voice_sample(mira["id"])).endswith(".mp3")
        assert ctx.characters.get_row(mira["id"])["voice_id"] in voices.alive

        clone = await _voice_room(ctx.characters.set_recording(mira["id"], b"RIFF a recording", "Mira.wav"))
        assert [choice["name"] for choice in clone.choices] == ["Mira"], "the clone takes the place of Mira's own voice"
        assert ctx.characters.get_row(mira["id"])["voice_status"] == "ready", "as it was"
        await ctx.characters.remove_voice(mira["id"])
        await ctx.characters.set_recording(mira["id"], b"RIFF a recording", "Mira.wav")
        assert ctx.characters.get_row(mira["id"])["voice_id"] == "clone-1"
        await ctx.rooms.shutdown()

    run(scenario())


def test_new_voice_replaces_a_characters_voice_in_its_game_too(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir)
        voices = _with_voices(ctx, monkeypatch)
        mira, holmes = await _mira_and_holmes(ctx)
        room, _host = await _host_and_two_ai_players(ctx, [mira, holmes], options={"voices": True})
        player = next(p for p in room.ai_players() if p.name == "Mira")
        old = player.voice_id
        url = await ctx.characters.new_voice(mira["id"], ctx.rooms.characters_in_use())
        voice_id = ctx.characters.get_row(mira["id"])["voice_id"]
        assert voice_id not in (None, old) and old in voices.deleted and url.endswith(".mp3")
        await wait_for(lambda: player.voice_id == voice_id, label="the game follows the new voice")
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_voice_cloned_from_a_recording_keeps_its_own_accent(data_dir, run, monkeypatch):
    """A recording someone adds becomes the character's voice (a clone), in place of its designed one: its lines get
    no accent tag, since the clone has the recording's accent. Nothing changes when cloning fails."""

    async def scenario():
        ctx = await make_context(data_dir)
        voices = _with_voices(ctx, monkeypatch, _Voices(audio_tags=True))
        mira, holmes = await _mira_and_holmes(ctx)
        await ctx.characters.voice_sample(mira["id"])  # a designed voice first
        designed = ctx.characters.get_row(mira["id"])["voice_id"]
        assert designed == "voice-1"

        with pytest.raises(LibraryError, match="MP3, WAV"):
            await ctx.characters.set_recording(mira["id"], b"%PDF", "notes.pdf")
        voices.clone_fail = ProviderError("Your ElevenLabs plan can't clone voices.")
        with pytest.raises(LibraryError, match="couldn't be cloned: Your ElevenLabs plan can't clone voices"):
            await ctx.characters.set_recording(mira["id"], b"RIFF a recording", "Grandpa.WAV")
        row = ctx.characters.get_row(mira["id"])
        assert (row["voice_id"], row["voice_recording"], row["voice_status"]) == (designed, None, "ready"), "as it was"

        url = await ctx.characters.set_recording(mira["id"], b"RIFF a recording", "Grandpa.WAV")
        row = ctx.characters.get_row(mira["id"])
        assert row["voice_id"] == "clone-1" and designed in voices.deleted, "the clone takes the designed voice's place"
        assert voices.clones == [(b"RIFF a recording", "recording.wav")]
        assert ctx.media.read_bytes(row["voice_recording"]) == b"RIFF a recording" and url.endswith(".mp3")
        assert voices.spoken[-1][1].startswith("[playful] "), "the sample has no accent tag"
        view = next(c for c in ctx.characters.list() if c["id"] == mira["id"])["voice"]
        assert view["cloned"] is True and view["ready"] is True and not any(view["profile"].values())

        await ctx.characters.regenerate(mira["id"], ["profile"])
        await wait_for(lambda: ctx.characters.get_row(mira["id"])["status"] == "ready", label="a new personality")
        assert ctx.characters.get_row(mira["id"])["voice_id"] == "clone-1", "a new personality keeps the recording's voice"

        room, _host = await _host_and_two_ai_players(ctx, [mira, holmes], options={"voices": True})
        player = next(p for p in room.ai_players() if p.name == "Mira")
        rules = agents.audio_tag_rules(room._persona(player))
        assert player.voice_id == "clone-1" and prompts.AUDIO_TAGS_HEADING in rules and "accent tag" not in rules
        others = agents.audio_tag_rules(room._persona(next(p for p in room.ai_players() if p.name != "Mira")))
        assert "accent tag" in others, "a designed voice keeps its accent"

        # The account loses the clone: the next game clones the recording again.
        voices.alive.discard("clone-1")
        assert await ctx.characters.ensure_voice(mira["id"], check=True) == "clone-2"
        assert voices.clones[-1][0] == b"RIFF a recording"

        await ctx.characters.remove_recording(mira["id"])
        row = ctx.characters.get_row(mira["id"])
        assert row["voice_id"] is None and row["voice_recording"] is None and "clone-2" in voices.deleted
        assert ctx.characters.list()[0]["voice"]["cloned"] is False
        await wait_for(lambda: player.voice_id is None, label="the game follows")
        made = voices.made
        assert (await ctx.characters.ensure_voice(mira["id"])).startswith("voice-") and voices.made == made + 1, (
            "without a recording, the next voice is designed"
        )
        await ctx.rooms.shutdown()

    run(scenario())


def test_ai_changes_a_character_the_way_its_maker_asks(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir)
        voices = _with_voices(ctx, monkeypatch)
        mira, holmes = await _mira_and_holmes(ctx)
        await ctx.characters.voice_sample(mira["id"])
        before = ctx.characters.get_row(mira["id"])
        with pytest.raises(LibraryError, match="Say what should change"):
            await ctx.characters.edit(mira["id"], "   ")

        await ctx.characters.edit(mira["id"], "Much more menacing and evil")
        assert ctx.characters.get_row(mira["id"])["status"] in ("queued", "generating")
        await wait_for(lambda: ctx.characters.get_row(mira["id"])["status"] == "ready" and not ctx.characters._jobs, label="edit")
        after = ctx.characters.get_row(mira["id"])
        assert after["background"].startswith(before["background"]) and "Much more menacing and evil" in after["background"]
        assert after["description"] == "sarcastic fashion critic, now Much more menacing and evil", "its description follows"
        assert "menacing" in after["portrait_description"] and after["portrait_image"] != before["portrait_image"]
        assert after["voice_id"] is None and before["voice_id"] in voices.deleted, "its next voice fits the new profile"

        await ctx.characters.voice_sample(holmes["id"])
        kept = ctx.characters.get_row(holmes["id"])
        await ctx.characters.edit(holmes["id"], "Fond of cats", portrait=False, voice=False)
        await wait_for(lambda: not ctx.characters._jobs, label="edit")
        sherlock = ctx.characters.get_row(holmes["id"])
        assert sherlock["description"] == "", "an empty description stays empty"
        assert "Fond of cats" in sherlock["background"]
        assert (sherlock["portrait_image"], sherlock["voice_id"]) == (kept["portrait_image"], kept["voice_id"]), (
            "the portrait and the voice stay when asked to"
        )

        def refuse(*_args, **_kwargs):
            raise ProviderError("The AI service is busy.")

        monkeypatch.setattr(agents, "edit_profile", refuse)
        unchanged = ctx.characters.get_row(holmes["id"])["background"]
        await ctx.characters.edit(holmes["id"], "Loud")
        await wait_for(lambda: not ctx.characters._jobs, label="edit")
        failed = ctx.characters.get_row(holmes["id"])
        assert failed["status"] == "ready" and failed["background"] == unchanged, "it stays as it was"
        error = next(c for c in ctx.characters.list() if c["id"] == holmes["id"])["error"]
        assert error == "The change couldn't be made: The AI service is busy." and translate(error, "ru").startswith("Не удалось")
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_characters_portrait_and_voice_follow_what_its_maker_wants(data_dir, run, monkeypatch):
    """Under Edit, a character's maker can say what they want in its portrait ("older, in a top hat") and how its voice
    should sound ("deeper, with a French accent"), in their own words. Each is kept, and every new portrait or voice
    follows it: the image model gets it after the portrait description, and AI writes the voice's description with it.
    Without any, the prompts are as before."""
    seen = _spy_on_ai_text(monkeypatch)

    async def scenario():
        ctx = await make_context(data_dir)
        voices = _with_voices(ctx, monkeypatch)
        mira, holmes = await _mira_and_holmes(ctx)
        painted: list[str] = []
        image = ctx.providers.image()
        paint = image.generate_portrait
        monkeypatch.setattr(image, "generate_portrait", lambda prompt: painted.append(prompt) or paint(prompt))

        def view(character: dict) -> dict:
            return next(c for c in ctx.characters.list() if c["id"] == character["id"])

        async def portrait(notes: str | None) -> str:
            await ctx.characters.regenerate(mira["id"], ["portrait"], notes)
            await wait_for(lambda: not ctx.characters._jobs, label="portrait")
            return painted[-1]

        assert view(mira)["portraitNotes"] == "" and view(mira)["voiceNotes"] == ""
        assert prompts.PORTRAIT_NOTES_HEADING not in await portrait(None)
        wanted = await portrait("  Older,\n in a   top hat  ")
        assert f"Portrait description:\n{ctx.characters.get_row(mira['id'])['portrait_description']}\n\n" in wanted
        assert f"{prompts.PORTRAIT_NOTES_HEADING}\nOlder, in a top hat\n" in wanted, "after the portrait description"
        assert view(mira)["portraitNotes"] == "Older, in a top hat", "kept, and the box shows it next time"
        await ctx.characters.edit(mira["id"], "Much grumpier")
        await wait_for(lambda: not ctx.characters._jobs, label="edit")
        assert "Older, in a top hat" in painted[-1], "a change with AI paints its new portrait with them too"
        assert "Older, in a top hat" in await portrait(None), "a portrait made without the box keeps them"
        assert prompts.PORTRAIT_NOTES_HEADING not in await portrait(""), "an empty box takes them away"

        def voice_requests() -> list[str]:
            return [request for task, request in seen if task == "voice_prompt" and "\nSherlock Holmes\n" in request]

        await ctx.characters.voice_sample(holmes["id"], notes="Deeper, with a French accent")
        assert f"{prompts.VOICE_NOTES_HEADING}\n///\nDeeper, with a French accent\n///" in voice_requests()[-1]
        assert view(holmes)["voiceNotes"] == "Deeper, with a French accent" and voices.made == 1
        await ctx.characters.new_voice(holmes["id"], notes="Even deeper")
        assert "Even deeper" in voice_requests()[-1] and voices.made == 2, "New voice is written anew with them"
        await ctx.characters.voice_sample(holmes["id"])  # its sample: nothing changes
        assert len(voice_requests()) == 2 and view(holmes)["voiceNotes"] == "Even deeper"

        # A voice deleted to make room keeps its description for the next one, unless the box says something else now.
        await ctx.characters.remove_voice(holmes["id"])
        await ctx.characters.voice_sample(holmes["id"], notes="Even deeper")
        assert len(voice_requests()) == 2 and voices.made == 3, "the same words: the same description"
        await ctx.characters.remove_voice(holmes["id"])
        await ctx.characters.voice_sample(holmes["id"], notes="Squeaky and fast")
        assert "Squeaky and fast" in voice_requests()[-1] and len(voice_requests()) == 3
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_offline_demo_has_voices_of_its_own(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        assert ctx.providers.voice_ready() and isinstance(ctx.providers.voice(), DemoVoiceProvider), "no key needed"
        room, _host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx), options={"voices": True})
        await wait_for(lambda: _chat(room, CHAT_GREETING), label="greeting")
        rel = await room.chat_voice(_chat(room, CHAT_GREETING)[0].id)
        assert rel.endswith(".wav") and ctx.media.exists(rel)
        ctx.settings.update({"text_provider": "openai"})
        assert isinstance(ctx.providers.voice(), ElevenLabsVoiceProvider)
        assert not ctx.providers.voice_ready(), "with real AI text, ElevenLabs reads aloud, with its key"
        await ctx.rooms.shutdown()

    run(scenario())


# ------------------------------------------------------------- audio tags
def _acted(speech: str, accent: str) -> bool:
    """A demo line read aloud: its accent tag first, then a mood, or a laugh after its words (never before them)."""
    return re.fullmatch(rf"{re.escape(accent)} (?:\[[a-z ]+\] [^\[]+|[^\[]+ \[[a-z ]+\])", speech) is not None


def _requests_of(seen: list[tuple[str, str]], task: str, name: str) -> list[str]:
    """The requests of one task an AI character's lines went through, by the name its prompt gives."""
    return [request for kind, request in seen if kind == task and (f"Character name:\n{name}\n" in request or f"name:\n{name}" in request)]


def test_ai_lines_read_aloud_have_audio_tags_that_only_their_voice_gets(data_dir, run, monkeypatch):
    """With a voice that acts out audio tags, AI players write the lines it reads aloud with them: their accent first,
    then a mood or a laugh. Everyone reads the lines without them, the other AI players too."""
    seen = _spy_on_ai_text(monkeypatch)
    # The demo AI's moods are random, and a sigh that opens a second line is taken out (calm_opening_sounds): no sighs here.
    monkeypatch.setattr(demo_provider, "DEMO_MOODS", [mood for mood in demo_provider.DEMO_MOODS if mood != "[sighs]"])

    async def scenario():
        ctx = await make_context(data_dir)
        voices = _with_voices(ctx, monkeypatch, _Voices(audio_tags=True))
        mira, holmes = await _mira_and_holmes(ctx)
        room, host = await _host_and_two_ai_players(ctx, [mira, holmes], options={"voices": True})
        player = _by_name(room, "Mira")
        profile = ctx.characters.profile_of(ctx.characters.get_row(mira["id"]))
        assert profile is not None and player.voice_profile == profile, "worked out as her voice was made"
        accent = f"[{profile.foreign_accent}]"
        await wait_for(lambda: len(_chat(room, CHAT_GREETING)) == 2, label="greetings")

        greeting = _requests_of(seen, "greeting", "Mira")[0]
        assert prompts.AUDIO_TAGS_HEADING in greeting and accent in greeting, "her accent tag opens every line"
        hello = next(m for m in _chat(room, CHAT_GREETING) if m.player_id == player.id)
        assert "[" not in hello.text and _acted(hello.speech, accent) and without_tags(hello.speech) == hello.text
        shown = _shown(room, hello, host)
        assert shown["text"] == hello.text and "[" not in json.dumps(shown), "nobody's screen gets the tags"
        await room.chat_voice(hello.id)
        assert voices.spoken[-1] == (player.voice_id, hello.speech), "the voice reads it with them"
        saved = ctx.games.get_archive(room.game_id)["chat"]
        assert {row["text"] for row in saved} == {m.text for m in room.chat}, "the Gallery keeps what everyone read"
        assert "[" not in room._chat_transcript(), "the AI players hear each other's words"

        # Votes are read aloud once the results are in; a picture idea isn't read aloud at all.
        await wait_for(lambda: room.chat_responder_id is None and not room._chat_queue, label="AI answers")
        await _play_the_round(room, host)
        await wait_for(lambda: len(_chat(room, CHAT_VOTE)) == 2, label="AI votes in the chat")
        vote_requests = _requests_of(seen, "vote", "Mira")
        assert vote_requests and "start your feedback with" in vote_requests[0]
        assert "thought_process is never read aloud" in vote_requests[0]
        assert not any(prompts.AUDIO_TAGS_HEADING in request for task, request in seen if task in ("scene", "topic"))
        said = next(m for m in _chat(room, CHAT_VOTE) if m.player_id == player.id)
        assert _acted(said.speech, accent) and without_tags(said.speech) == said.text and "[" not in said.text
        results = build_view(room, host)["round"]["results"]
        assert all("[" not in vote["feedback"] for vote in results["votes"])
        assert room.current.votes[player.id].feedback == said.text
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_laugh_or_a_sigh_before_an_ai_players_words_never_becomes_a_habit(data_dir, run):
    """The model never sees the tags it used before, so a character fell into opening nearly every line with the same
    laugh or sigh. One before an AI player's words goes from its voice when one of its last lines opened with the same:
    chat lines, votes and picks alike (they all come into the chat through ``_add_chat``). Each player has their own."""

    async def scenario():
        ctx = await make_context(data_dir)
        room, _host = await _host_and_two_ai_players(ctx, await _mira_and_holmes(ctx))
        await wait_for(lambda: len(_chat(room, CHAT_GREETING)) == 2 and not room._chat_queue, label="greetings")
        mira, holmes = _by_name(room, "Mira"), _by_name(room, "Sherlock Holmes")
        async with room.lock:
            first = room._add_chat(mira, "Ah, Derek.", speech="[light Irish accent] [chuckles] Ah, Derek.")
            his = room._add_chat(holmes, "Elementary.", speech="[chuckles] Elementary.")
            again = room._add_chat(mira, "Again!", speech="[light Irish accent] [laughs] Again!", kind=CHAT_VOTE)
            alone = room._add_chat(mira, "Hm.", speech="[giggles] Hm.")
            after = room._add_chat(mira, "Ha. Fine.", speech="[light Irish accent] Ha. [laughs] Fine.")
            sighs = [room._add_chat(holmes, "Well.", speech="[sighs] Well.") for _ in range(2)]
        assert first.speech == "[light Irish accent] [chuckles] Ah, Derek.", "a laugh before the words, now and then"
        assert his.speech == "[chuckles] Elementary.", "each player has their own"
        assert (again.text, again.speech) == ("Again!", "[light Irish accent] Again!"), "not right after another"
        assert (alone.text, alone.speech) == ("Hm.", ""), "nothing left but the words: the voice reads them"
        assert after.speech == "[light Irish accent] Ha. [laughs] Fine.", "one after the words stays"
        assert [line.speech for line in sighs] == ["[sighs] Well.", ""], "a sigh before every line goes the same way"
        await ctx.rooms.shutdown()

    run(scenario())


def test_ai_lines_have_no_audio_tags_unless_a_voice_acts_them_out(data_dir, run, monkeypatch):
    seen = _spy_on_ai_text(monkeypatch)

    async def scenario():
        ctx = await make_context(data_dir)
        characters = await _mira_and_holmes(ctx)
        room, host = await _host_and_two_ai_players(ctx, characters)  # AI voices off
        await wait_for(lambda: len(_chat(room, CHAT_GREETING)) == 2, label="greetings")
        await room.close(host.id)
        _with_voices(ctx, monkeypatch)  # a speech model of one's own that would read the tags aloud
        room, _host = await _host_and_two_ai_players(ctx, characters, options={"voices": True})
        await wait_for(lambda: len(_chat(room, CHAT_GREETING)) == 2, label="greetings")
        assert all(p.voice_id for p in room.ai_players())
        assert not any(prompts.AUDIO_TAGS_HEADING in request for _task, request in seen)
        assert not any(m.speech for m in room.chat) and not any("[" in m.text for m in room.chat)
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_voice_is_designed_with_its_age_and_accent_first(data_dir, run, monkeypatch):
    """A voice's description and profile are worked out from the character's profile and portrait: the voice is
    designed from the description, and the AI characters page shows the profile."""
    seen = _spy_on_ai_text(monkeypatch)

    async def scenario():
        ctx = await make_context(data_dir)
        voices = _with_voices(ctx, monkeypatch, _Voices(audio_tags=True))
        granny = await ctx.characters.create("Granny Weatherwax", "an old witch")
        await wait_for(lambda: ctx.characters.get_row(granny["id"])["status"] == "ready", label="character")
        assert ctx.characters.public(ctx.characters.get_row(granny["id"]))["voice"]["profile"] is None

        await ctx.characters.voice_sample(granny["id"])
        row = ctx.characters.get_row(granny["id"])
        request = next(r for task, r in seen if task == "voice_prompt")
        assert row["portrait_description"] in request and "Elderly, in her 80s" in request and '"foreign_accent"' in request
        assert voices.descriptions == [row["voice_prompt"]] and row["voice_prompt"].startswith("Native English.")
        profile = ctx.characters.public(row)["voice"]["profile"]
        assert profile["language"] == "English" and profile["age"] and profile["foreignAccent"]
        opening = f"[{profile['accent']}] [playful] " if profile["accent"] else "[playful] "
        assert voices.spoken[-1][1] == f"{opening}Hi, Granny Weatherwax here. Let's see whose picture takes the crown tonight."

        # New voice: the old one goes, and the new one is worked out anew.
        await ctx.characters.new_voice(granny["id"])
        assert voices.made == 2 and len([task for task, _ in seen if task == "voice_prompt"]) == 2
        assert ctx.characters.get_row(granny["id"])["voice_profile"] is not None
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_voice_made_before_profiles_keeps_its_sound_and_gets_its_accent(data_dir, run, monkeypatch):
    seen = _spy_on_ai_text(monkeypatch)

    async def scenario():
        ctx = await make_context(data_dir)
        voices = _with_voices(ctx, monkeypatch, _Voices(audio_tags=True))
        mira, holmes = await _mira_and_holmes(ctx)
        for character, voice_id in ((mira, "voice-a"), (holmes, "voice-b")):
            voices.alive.add(voice_id)
            ctx.characters.repo.update(character["id"], voice_id=voice_id, voice_prompt="An old description.", voice_status="ready")
        room, _host = await _host_and_two_ai_players(ctx, [mira, holmes], options={"voices": True})
        assert voices.made == 0 and {p.voice_id for p in room.ai_players()} == {"voice-a", "voice-b"}, "they sound the same"
        row = ctx.characters.get_row(mira["id"])
        assert row["voice_profile"] is not None and row["voice_prompt"].startswith("Native English."), (
            "worked out for the tags, and for when the voice is made again"
        )
        assert _by_name(room, "Mira").voice_profile == ctx.characters.profile_of(row)
        await wait_for(lambda: len(_chat(room, CHAT_GREETING)) == 2, label="greetings")
        assert f"[{ctx.characters.profile_of(row).foreign_accent}]" in _requests_of(seen, "greeting", "Mira")[0]

        await room.close(_host.id)
        again, _ = await _host_and_two_ai_players(ctx, [mira, holmes], options={"voices": True})
        assert len([task for task, _ in seen if task == "voice_prompt"]) == 2, "worked out once"
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_voice_profile_takes_the_accent_as_a_tag_names_it():
    class Answer:
        def __init__(self, raw: str):
            self.raw = raw

        def generate(self, prompt: str, **_kwargs) -> str:
            return self.raw

    einstein = agents.write_voice(
        Answer(json.dumps({
            "gender": "male", "age": "elderly, in his 70s", "language": "German", "accent": "none",
            "foreign_accent": "[strong German accent]",
            "voice_prompt": "Native German. Male, elderly, in his 70s. Perfect audio quality. Persona: a kind genius.",
        })),
        "Albert Einstein", "A physicist.",
    )
    assert einstein.accent == "" and einstein.foreign_accent == "strong German accent" and einstein.language == "German"
    assert einstein.description.startswith("Native German. Male, elderly")
    assert agents.clean_accent("Cockney") == "Cockney accent" and agents.clean_accent("N/A") == ""
    assert agents.clean_accent("сильный немецкий акцент") == "сильный немецкий акцент"
    plain = agents.write_voice(Answer("A warm, raspy voice of an old sailor, speaking slowly."), "Popeye", "A sailor.")
    assert plain.description == "A warm, raspy voice of an old sailor, speaking slowly." and plain.language == "", (
        "a voice prompt alone, as the original game asked for"
    )
    broken = agents.write_voice(Answer('{"voice_prompt": "unfinished'), "Mira", "A critic.")
    assert broken.description.startswith("An expressive, characterful voice for Mira.")


def test_the_accent_tag_follows_the_language_a_character_speaks():
    rule = prompts._accent_rule
    assert rule("German", "", "strong German accent", "every message") == (
        "When you write in any language other than German, your native language, start every message with your accent "
        "tag, [strong German accent]. In German you sound like the native speaker you are, so leave the accent tag out."
    )
    assert rule("English", "thick Scottish accent", "", "every message") == (
        "Start every message with your accent tag, [thick Scottish accent], whatever language you write in."
    ), "a regional accent is heard in other languages too"
    assert rule("English", "Cockney accent", "strong English accent", "your feedback") == (
        "When you write in English, your native language, start your feedback with your accent tag, [Cockney accent]. "
        "In any other language, start your feedback with [strong English accent]."
    )
    assert rule("", "", "strong French accent", "every message") == "Start every message with your accent tag, [strong French accent]."
    assert rule("German", "", "", "every message") == ""
    rules = prompts.audio_tag_rules()
    assert rules.startswith(prompts.AUDIO_TAGS_HEADING) and "- Add one to three tags" in rules and "accent tag" not in rules
    assert "no sound effects" in rules and "[laughs]" in rules


# --------------------------------------------------------------------- memory
async def _crowning(room, *people) -> None:
    """One round to the crowning: the people draw and vote, and so do the AI players."""
    host = room.players[room.host_id]
    await _open_round(room, host)
    for person in people:
        await room.submit_prompt(person.id, f"{person.name}'s picture of robots", [])
    await wait_for(lambda: room.phase == VOTING, label="voting")
    await wait_for(lambda: all(p.id in room.current.votes for p in room.contestants() if p.is_ai), label="AI votes")
    for person in people:
        await room.vote(person.id, _other_picture(room, person))
    await wait_for(lambda: room.phase == RESULTS, label="results")
    await room.finish(host.id)


def test_ai_players_remember_earlier_games_in_their_chat_only(data_dir, run, monkeypatch):
    seen: list[tuple[str, str]] = []
    original = DemoTextProvider.generate

    def spy(self, prompt, **kwargs):
        seen.append((kwargs.get("task", ""), f"{kwargs.get('system') or ''}\n{prompt}"))
        return original(self, prompt, **kwargs)

    monkeypatch.setattr(DemoTextProvider, "generate", spy)

    async def scenario():
        ctx = await make_context(data_dir)
        mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
        await wait_for(lambda: ctx.characters.list()[0]["status"] == "ready", label="character")
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        mira_player = await room.add_ai(host.id, mira["id"], "contestant")
        await room.update_options(host.id, {"rounds": 1})
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        assert mira_player.memory == "", "Mira's first game: nothing to remember yet"
        await _crowning(room, host, guest)

        # Once Mira has reacted to the crowning, it writes its diary of the game.
        await wait_for(lambda: ctx.memories.view(mira["id"])["diary"], label="Mira's diary")
        assert _chat(room, CHAT_FINAL), "after its reaction to the crowning"
        diary = ctx.memories.view(mira["id"])["diary"][0]["text"]
        champion = room.players[room.champions()[0]].name
        assert champion in diary, "the demo's diary names the champion"
        diary_prompt = next(text for task, text in seen if task == "memory")
        assert "Mira (you)" in diary_prompt and "Derek (Human, Host)" in diary_prompt
        assert "Anya's picture of robots" in diary_prompt, "the diary looks back on the pictures"
        assert ctx.memories.view(mira["id"])["games"] == 1

        fresh = await ctx.rooms.rematch(room, host.id)
        await fresh.add_human("Sam", "session-sam")
        seen.clear()
        await fresh.start(fresh.host_id)
        await wait_for(lambda: fresh.phase == READY, label="rematch ready")
        remembered = fresh.ai_players()[0].memory
        assert "Your record in earlier games: played 1 game" in remembered
        assert "- Derek: 1 earlier game together." in remembered and "- Anya: 1 earlier game together." in remembered
        assert "- Sam: your first game together." in remembered
        assert diary in remembered

        await wait_for(lambda: _chat(fresh, CHAT_GREETING), label="greeting")
        greeting = next(text for task, text in seen if task == "greeting")
        assert prompts.MEMORY_HEADING in greeting and diary in greeting
        assert "you may bring up an earlier game with them" in greeting
        people = [p for p in fresh.ordered() if p.is_human]
        await _open_round(fresh, fresh.players[fresh.host_id])
        for person in people:
            await fresh.submit_prompt(person.id, f"{person.name}'s idea", [])
        await wait_for(lambda: fresh.phase == VOTING, label="voting")
        await wait_for(lambda: fresh.ai_players()[0].id in fresh.current.votes, label="AI vote")
        asked = dict(seen)
        for task in ("scene", "vote"):
            assert prompts.MEMORY_HEADING not in asked[task] and diary not in asked[task], (
                f"the {task} prompt doesn't know what Mira remembers: no guessing whose picture is whose"
            )

        # Resetting Mira's memory reaches the game it's playing too.
        await ctx.memories.reset(mira["id"])
        await ctx.rooms.forget_memory(mira["id"])
        assert fresh.ai_players()[0].memory == ""
        assert ctx.memories.view(mira["id"])["games"] == 0
        await ctx.rooms.shutdown()

    run(scenario())


# ---------------------------------------------------------------------- music
class _Music(MusicProvider):
    """Composes in a worker thread like ElevenLabs: records each plan, fails with ``failures`` in turn, and with
    ``gate`` its first piece waits for it."""

    id = "elevenlabs"
    audio_suffix = ".mp3"

    def __init__(self, failures=(), gate: threading.Event | None = None):
        self.failures = list(failures)
        self.gate = gate
        self.ideas: list = []
        self.lock = threading.Lock()

    def compose(self, idea, seconds):
        with self.lock:
            self.ideas.append((idea, seconds))
            first = len(self.ideas) == 1
            failure = self.failures.pop(0) if self.failures else None
        if failure is not None:
            raise failure
        if first and self.gate is not None:
            self.gate.wait(10)
        return b"ID3 " + idea.title.encode()


async def _music_round(data_dir, monkeypatch=None, music: _Music | None = None, options: dict | None = None):
    """Three people in round 1 of a game with music, drawing (the host picked the topic)."""
    ctx = await make_context(data_dir)
    if music is not None:
        monkeypatch.setattr(ctx.providers, "music", lambda: music)
    room, host = await ctx.rooms.create("Derek", "session-host")
    guest = await room.add_human("Anya", "session-guest")
    third = await room.add_human("Sam", "session-sam")
    await room.update_options(host.id, {"rounds": 1, "music": True, **(options or {})})
    await room.start(host.id)
    await wait_for(lambda: room.phase == READY, label="ready")
    await _open_round(room, host)
    return ctx, room, host, guest, third


def _music_of(room, player) -> dict:
    submission = room.current.submissions.get(player.id)
    return (submission.music or {}) if submission else {}


def test_every_picture_gets_music_of_its_own(data_dir, run):
    """AI plans each picture's music from its description, and the music model composes it as soon as the picture is
    painted: the results, the reel and the chat's pictures play it, and the Gallery keeps it."""

    async def scenario():
        ctx, room, host, guest, third = await _music_round(data_dir)
        await _everyone_draws(room, host, guest, third)
        await wait_for(lambda: not room.music_pending(room.current), label="the music")
        for player in (host, guest, third):
            music = _music_of(room, player)
            assert music["status"] == "ready" and ctx.media.exists(music["rel"]) and music["rel"].endswith(".wav")
            assert music["title"] and music["tone"] in prompts.MUSIC_TONES
        ballot = build_view(room, host)["round"]["ballot"]
        assert all(item["musicUrl"].startswith("/media/games/") for item in ballot), "the ballot's pictures have it"
        assert not {"musicTitle", "musicStatus", "musicError"} & {key for item in ballot for key in item}, (
            "during the vote, only where to play it"
        )
        # And what it's like, for the camera moves over the picture: what anyone hears in it anyway, nothing more.
        for item in ballot:
            feel = item["musicFeel"]
            assert set(feel) == {"tone", "bpm", "beats", "parts"} and feel["tone"] in prompts.MUSIC_TONES
            assert feel["bpm"] > 0 and feel["parts"] and all(part > 0 for part in feel["parts"])
            assert feel["beats"] in (3, 4), "a waltz (the demo's styles have some) in 3, anything else in 4"

        await room.vote(host.id, _other_picture(room, host))
        await room.close_voting(host.id)
        results = build_view(room, guest)["round"]["results"]["submissions"]
        assert all(sub["musicStatus"] == "ready" and sub["musicUrl"] and sub["musicTitle"] for sub in results)
        feels = {item["id"]: item["musicFeel"] for item in ballot}
        assert all(sub["musicFeel"] == feels[sub["id"]] for sub in results), "the results move with it alike"
        if room.current.winners:
            reel = build_view(room, guest)["history"][0]["images"][0]
            assert reel["musicUrl"] and reel["musicFeel"]["tone"], "the final reel plays it too"
        saved = ctx.db.fetchall("SELECT music_status, music_path, music_idea FROM submissions")
        assert {row["music_status"] for row in saved} == {"ready"} and all(row["music_path"] for row in saved)
        assert json.loads(saved[0]["music_idea"])["sections"], "the plan it was composed from is kept"
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_vote_waits_for_every_pictures_music(data_dir, run, monkeypatch):
    """A picture is done once its music is in too (or couldn't be made): until then its player is still at work
    ("composing"), and the vote starts with every picture's music, ready for Play all with music."""

    async def scenario():
        gate = threading.Event()
        music = _Music(gate=gate)
        ctx, room, host, guest, third = await _music_round(data_dir, monkeypatch, music)
        for player in (host, guest, third):
            await room.submit_prompt(player.id, f"{player.name}'s idea", [])
        ready = lambda: sum(_music_of(room, p).get("status") == "ready" for p in (host, guest, third))  # noqa: E731
        await wait_for(lambda: ready() == 2 and len(room.current.submissions) == 3, label="two pieces of music")
        await asyncio.sleep(0.1)
        assert room.phase == DRAWING, "every picture is painted, but one's music is still being composed"
        states = {p["id"]: p["state"] for p in build_view(room, host)["players"]}
        waiting = next(p for p in (host, guest, third) if _music_of(room, p)["status"] == "composing")
        assert states[waiting.id] == "composing" and list(states.values()).count("submitted") == 2
        mine = build_view(room, waiting)["round"]["mine"]
        assert mine["submission"]["musicStatus"] == "composing" and not mine["generating"], "its picture shows meanwhile"

        gate.set()
        await wait_for(lambda: room.phase == VOTING, label="the vote, with the last piece of music")
        view = build_view(room, guest)["round"]
        assert view["musicPending"] is False and all(item["musicUrl"].endswith(".mp3") for item in view["ballot"])
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_vote_waits_for_music_no_longer_than_its_limit(data_dir, run, monkeypatch):
    """ElevenLabs could hang: after MUSIC_WAIT_SECONDS a picture counts as done without its music, which still comes.
    The ballot then gets the round's music all at once, when the last of it is in: which one was ready first could say
    whose picture it is (everyone saw who finished first)."""
    monkeypatch.setattr(room_module, "MUSIC_WAIT_SECONDS", 0.4)

    async def scenario():
        gate = threading.Event()
        music = _Music(gate=gate)
        ctx, room, host, guest, third = await _music_round(data_dir, monkeypatch, music)
        await _everyone_draws(room, host, guest, third)  # the vote starts once the wait is over
        view = build_view(room, guest)["round"]
        assert view["musicPending"] is True
        assert [item["musicUrl"] for item in view["ballot"]] == ["", "", ""], "none of it, not even the music that's ready"
        assert [item["musicFeel"] for item in view["ballot"]] == [{}, {}, {}], "nor what it's like"

        gate.set()
        await wait_for(lambda: not room.music_pending(room.current), label="the last piece")
        view = build_view(room, guest)["round"]
        assert view["musicPending"] is False and all(item["musicUrl"].endswith(".mp3") for item in view["ballot"])
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_host_can_start_the_vote_while_music_is_coming(data_dir, run, monkeypatch):
    """Start voting now keeps the pictures whose music is still being composed: they're painted."""

    async def scenario():
        gate = threading.Event()
        music = _Music(gate=gate)
        ctx, room, host, guest, third = await _music_round(data_dir, monkeypatch, music)
        for player in (host, guest, third):
            await room.submit_prompt(player.id, f"{player.name}'s idea", [])
        await wait_for(lambda: len(room.current.submissions) == 3 and len(music.ideas) == 3, label="the pictures")
        await room.force_voting(host.id)
        assert room.phase == VOTING and not room.current.skipped, "nobody is skipped for their music"
        assert build_view(room, guest)["round"]["musicPending"] is True
        gate.set()
        await wait_for(lambda: not room.music_pending(room.current), label="the music")
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_retake_gets_music_of_its_own(data_dir, run, monkeypatch):
    """The earlier picture's music goes with it, finished or still being composed."""

    async def scenario():
        gate = threading.Event()
        music = _Music(gate=gate)
        ctx, room, host, guest, third = await _music_round(data_dir, monkeypatch, music)
        await room.submit_prompt(host.id, "A robot pours the tea", [])
        await wait_for(lambda: len(music.ideas) == 1, label="its music being composed")
        first = room.current.submissions[host.id]
        assert first.music["status"] == "composing"

        await room.submit_prompt(host.id, "A robot spills the tea", [])  # the retake
        await wait_for(lambda: _music_of(room, host).get("status") == "ready", label="the retake's music")
        retake = room.current.submissions[host.id]
        assert retake is not first and first.music is None, "the earlier picture's music was dropped"
        gate.set()  # the earlier music comes now, too late: nothing keeps it
        await asyncio.sleep(0.1)
        folder = ctx.media.path(room._media_folder())
        assert [path.name for path in folder.glob("*-music-*")] == [retake.music["rel"].rsplit("/", 1)[1]]
        saved = ctx.db.fetchone("SELECT id, music_status, music_path FROM submissions WHERE player_id = ?", (host.id,))
        assert saved == {"id": retake.id, "music_status": "ready", "music_path": retake.music["rel"]}

        await room.submit_prompt(guest.id, "Teacups on parade", [])
        await wait_for(lambda: _music_of(room, guest).get("status") == "ready", label="Anya's music")
        old = _music_of(room, guest)["rel"]
        await room.submit_prompt(guest.id, "Teacups on strike", [])
        await wait_for(lambda: _music_of(room, guest).get("rel") not in (None, old), label="Anya's new music")
        assert not ctx.media.exists(old), "finished music goes with its picture too"
        await ctx.rooms.shutdown()

    run(scenario())


def test_music_that_cant_be_made_says_why_and_the_game_goes_on(data_dir, run, monkeypatch):
    """An ElevenLabs plan that can't make music fails the same way every time: one try each, and the results and
    the Gallery say why."""

    async def scenario():
        no_plan = ProviderNotConfigured(Msg("Music needs a paid ElevenLabs plan (Starter or above)."))
        music = _Music(failures=[no_plan] * 3)
        ctx, room, host, guest, third = await _music_round(data_dir, monkeypatch, music)
        await _everyone_draws(room, host, guest, third)
        await wait_for(lambda: not room.music_pending(room.current), label="the music to fail")
        assert len(music.ideas) == 3, "never tried again"
        view = build_view(room, host)["round"]
        assert view["musicPending"] is False and [item["musicUrl"] for item in view["ballot"]] == ["", "", ""]

        await room.close_voting(host.id)
        results = build_view(room, host)["round"]["results"]["submissions"]
        assert {sub["musicError"] for sub in results} == {"Music needs a paid ElevenLabs plan (Starter or above)."}
        assert all(sub["musicStatus"] == "failed" and sub["musicUrl"] == "" for sub in results)
        assert translate(results[0]["musicError"], "ru").startswith("Для музыки нужен платный тариф")
        saved = ctx.db.fetchone("SELECT music_status, music_error FROM submissions LIMIT 1")
        assert saved == {"music_status": "failed", "music_error": "Music needs a paid ElevenLabs plan (Starter or above)."}
        await ctx.rooms.shutdown()

    run(scenario())


def test_music_that_fails_is_tried_again(data_dir, run, monkeypatch):
    """The music model refuses or fails some plans at random: AI plans it anew, up to three tries."""
    monkeypatch.setattr(room_module, "MUSIC_RETRY_DELAY_SECONDS", 0)

    async def scenario():
        music = _Music(failures=[ProviderError("ElevenLabs music failed with status 500."), TransientProviderError("busy")])
        ctx, room, host, guest, third = await _music_round(data_dir, monkeypatch, music)
        await room.submit_prompt(host.id, "A robot pours the tea", [])
        await wait_for(lambda: _music_of(room, host).get("status") == "ready", label="the music")
        assert len(music.ideas) == 3

        failing = _Music(failures=[ProviderError("ElevenLabs music failed with status 500.")] * 3)
        monkeypatch.setattr(ctx.providers, "music", lambda: failing)
        await room.submit_prompt(guest.id, "Teacups on parade", [])
        await wait_for(lambda: _music_of(room, guest).get("status") == "failed", label="the music to fail")
        assert len(failing.ideas) == 3, "three tries, no more"
        assert _music_of(room, guest)["error"] == (
            "The music couldn't be made: ElevenLabs music failed with status 500."
        )
        await ctx.rooms.shutdown()

    run(scenario())


def test_music_needs_an_elevenlabs_key(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-guest")
        await room.add_human("Sam", "session-sam")
        await room.update_options(host.id, {"music": True})
        assert room.options.music is True and room.start_blocker() == "", "the offline demo composes its own tunes"
        monkeypatch.setattr(ctx.providers, "music_ready", lambda: False)
        assert room.start_blocker() == "Music needs an ElevenLabs API key. Add it in Settings or switch music off."
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_music_plan_sees_the_picture_but_never_whose_it_is(data_dir, run, monkeypatch):
    """AI gets the picture itself, the topic, the description, the style and who's in it, never its maker. The music
    has no words (only its title is in the game's language), so it can't say whose picture it is during the vote."""
    asked: list[dict] = []
    generate = DemoTextProvider.generate

    def spy(self, prompt, **kwargs):
        if kwargs.get("task") == "music_prompt":
            asked.append({"prompt": prompt, **kwargs})
        return generate(self, prompt, **kwargs)

    monkeypatch.setattr(DemoTextProvider, "generate", spy)

    async def scenario():
        ctx, room, host, guest, third = await _music_round(data_dir, options={"aiLanguage": "Russian"})
        await room.submit_prompt(guest.id, "Робот наливает чай утке", [])
        await wait_for(lambda: asked, label="the music's plan")
        prompt, images = asked[0]["prompt"], asked[0]["images"]
        assert "Робот наливает чай утке" in prompt and "Robots at a tea party" in prompt and "Photorealistic" in prompt
        assert not any(name in prompt for name in ("Anya", "Derek", "Sam")), "nothing says who made it"
        assert "Write the title in Russian" in prompt and "Never words, never lyrics" in prompt
        picture = ctx.media.path(ctx.media.variant_rel(room.current.submissions[guest.id].image_rel, "display"))
        assert len(images) == 1 and images[0].data == picture.read_bytes(), "AI looks at the picture's display copy"
        await wait_for(lambda: _music_of(room, guest).get("status") == "ready", label="the music")
        await ctx.rooms.shutdown()

    run(scenario())


def test_music_still_being_composed_reaches_the_gallery_after_the_game(data_dir, run, monkeypatch):
    """Closing the room (or a rematch), and cleaning it up, doesn't stop the music on its way: the Gallery gets it."""

    async def scenario():
        gate = threading.Event()
        music = _Music(gate=gate)
        ctx, room, host, guest, third = await _music_round(data_dir, monkeypatch, music)
        await room.submit_prompt(host.id, "A robot pours the tea", [])
        await wait_for(lambda: music.ideas, label="its music being composed")
        await room.close(host.id)
        monkeypatch.setattr(manager_module, "CLOSED_GRACE_SECONDS", -1)
        await ctx.rooms.sweep()
        assert room.code not in ctx.rooms.rooms and room.lasting_work(), "the room is cleaned up, its music goes on"
        gate.set()
        await wait_for(lambda: _music_of(room, host).get("status") == "ready", label="the music")
        saved = ctx.db.fetchone("SELECT music_status, music_path FROM submissions WHERE player_id = ?", (host.id,))
        assert saved["music_status"] == "ready" and ctx.media.exists(saved["music_path"])
        await ctx.rooms.shutdown()

    run(scenario())


def test_music_the_server_stopped_composing_says_so(data_dir, run):
    async def scenario():
        ctx, room, host, guest, third = await _music_round(data_dir, monkeypatch=None)
        await room.submit_prompt(host.id, "A robot pours the tea", [])
        await wait_for(lambda: _music_of(room, host).get("status") == "ready", label="the music")
        ctx.games.update_submission(room.current.submissions[host.id].id, music_status="composing", music_path=None)
        await ctx.rooms.shutdown()
        ctx.games.close_unfinished_games()  # as the next start does
        saved = ctx.db.fetchone("SELECT music_status, music_error FROM submissions WHERE player_id = ?", (host.id,))
        assert saved == {"music_status": "failed", "music_error": str(MUSIC_STOPPED)}

    run(scenario())


def test_a_hosts_next_game_keeps_music_on(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.update_options(host.id, {"music": True})
        await room.close(host.id)
        again, _ = await ctx.rooms.create("Derek", "session-host")
        assert again.options.music is True, "a new game starts with the host's last settings"
        await again.close(again.host_id)
        monkeypatch.setattr(ctx.providers, "music_ready", lambda: False)
        third, _ = await ctx.rooms.create("Derek", "session-host")
        assert third.options.music is False, "not without the key it needs"
        await ctx.rooms.shutdown()

    run(scenario())


def test_no_picture_plays_its_music_before_the_vote(data_dir, run):
    """Your own picture's music is composed while the others make theirs, but it plays from the vote on, like
    everyone's: until then its title shows, and nothing to play."""

    async def scenario():
        ctx, room, host, guest, third = await _music_round(data_dir)
        await room.submit_prompt(host.id, "Derek's idea", [])
        await wait_for(lambda: _music_of(room, host).get("status") == "ready", label="Derek's music")
        mine = build_view(room, host)["round"]["mine"]["submission"]
        assert mine["musicStatus"] == "ready" and mine["musicTitle"], "it says it has music"
        assert mine["musicUrl"] == "", "but it plays once voting starts"

        await _everyone_draws(room, guest, third)
        await wait_for(lambda: not room.music_pending(room.current), label="the music")
        ballot = build_view(room, host)["round"]["ballot"]
        assert all(item["musicUrl"] for item in ballot), "the vote plays every picture's music, Derek's too"
        await ctx.rooms.shutdown()

    run(scenario())


class _SlowMusic(_Music):
    """Composes only once ``gate`` opens, every piece of it."""

    def __init__(self, gate: threading.Event):
        super().__init__()
        self.gate = gate
        self.at_once = 0
        self.most = 0

    def compose(self, idea, seconds):
        with self.lock:
            self.at_once += 1
            self.most = max(self.most, self.at_once)
        try:
            self.gate.wait(10)
            return super().compose(idea, seconds)
        finally:
            with self.lock:
                self.at_once -= 1


def test_the_voice_and_music_service_makes_two_things_at_once(data_dir, run, monkeypatch):
    """One ElevenLabs account makes only so many things at once: the pictures' music waits its turn with the lines read
    aloud and the voices being made (ProviderRegistry.audio), two at a time."""

    async def scenario():
        gate = threading.Event()
        music = _SlowMusic(gate)
        ctx, room, host, guest, third = await _music_round(data_dir, monkeypatch, music)
        assert ctx.providers.audio.limit == 2
        for player in (host, guest, third):
            await room.submit_prompt(player.id, f"{player.name}'s idea", [])
        await wait_for(lambda: ctx.providers.audio.waiting == 1, label="the third piece waiting its turn")
        assert ctx.providers.audio.busy == 2 and music.at_once == 2
        gate.set()
        await wait_for(lambda: room.phase == VOTING, label="the vote, with every picture's music")
        assert music.most == 2, "never more than two at once"
        assert ctx.providers.audio.busy == 0 and ctx.providers.audio.waiting == 0
        await ctx.rooms.shutdown()

    run(scenario())


async def _music_vote(data_dir, monkeypatch=None, music: _Music | None = None):
    """Three people voting in a game with music, every picture's music in."""
    ctx, room, host, guest, third = await _music_round(data_dir, monkeypatch, music)
    await _everyone_draws(room, host, guest, third)
    await wait_for(lambda: not room.music_pending(room.current), label="the music")
    return ctx, room, host, guest, third


def test_the_hosts_play_all_with_music_shows_on_every_screen(data_dir, run):
    """Play all with music is the host's: every player's screen shows the same picture, one after another, and the
    host's page that runs it plays the music (it says when each one ends, or that the host paused it, stepped to
    another picture or stopped it)."""

    async def scenario():
        ctx, room, host, guest, third = await _music_vote(data_dir)
        with pytest.raises(GameError, match="Only the host"):
            await room.playback(guest.id, "start", "guest-page")
        await room.playback(host.id, "start", "page-1")
        show = build_view(room, guest)["round"]["playback"]
        assert show["index"] == 0 and show["count"] == 3 and show["paused"] is False and show["durationMs"] == 0
        assert "conductor" not in show, "only the host's pages learn which of them plays the music"
        assert build_view(room, host)["round"]["playback"]["conductor"] == "page-1"
        show_id = show["id"]

        # Its music started on the host's page, and ended: the next picture, on every screen.
        await room.playback(host.id, "play", "page-1", show_id, index=0, elapsed=0.2, duration=12.5)
        assert build_view(room, third)["round"]["playback"]["durationMs"] == 12500
        await room.playback(host.id, "next", "page-1", show_id, index=0)
        assert build_view(room, third)["round"]["playback"]["index"] == 1
        await room.playback(host.id, "next", "page-1", show_id, index=0)
        assert room.current.playback["index"] == 1, "a picture that isn't on any more doesn't move it again"
        await room.playback(host.id, "next", "page-1", "an-older-show", index=1)
        assert room.current.playback["index"] == 1, "nor does an older show"

        # Paused for everyone, and played again from another of the host's pages, which plays the music from then on.
        await room.playback(host.id, "pause", "page-1", show_id, index=1, elapsed=5)
        paused = build_view(room, guest)["round"]["playback"]
        assert paused["paused"] is True and paused["elapsedMs"] == 5000
        await room.playback(host.id, "play", "page-2", show_id, index=1, elapsed=5, duration=30)
        assert room.current.playback["conductor"] == "page-2" and room.current.playback["paused"] is False
        await asyncio.sleep(0.05)
        assert build_view(room, guest)["round"]["playback"]["elapsedMs"] > 5000, "it goes on from where it was"

        # The host steps to another picture; after the last one, back to the ballot, to vote.
        await room.playback(host.id, "go", "page-2", show_id, index=2)
        assert room.current.playback["index"] == 2 and room.current.playback["duration"] is None
        await room.playback(host.id, "next", "page-2", show_id, index=2)
        assert room.current.playback is None and "playback" not in build_view(room, guest)["round"]

        # Or the host stops it; the results end it too.
        await room.playback(host.id, "start", "page-2")
        await room.playback(host.id, "stop", "page-2", room.current.playback["id"])
        assert room.current.playback is None
        await room.playback(host.id, "start", "page-2")
        await room.close_voting(host.id)
        assert room.phase == RESULTS and room.current.playback is None
        with pytest.raises(GameError, match="Voting is closed"):
            await room.playback(host.id, "start", "page-2")
        await ctx.rooms.shutdown()

    run(scenario())


def test_play_all_with_music_waits_for_the_music(data_dir, run, monkeypatch):
    async def scenario():
        gate = threading.Event()
        ctx, room, host, guest, third = await _music_round(data_dir, monkeypatch, _Music(gate=gate))
        for player in (host, guest, third):
            await room.submit_prompt(player.id, f"{player.name}'s idea", [])
        await wait_for(lambda: len(room.current.submissions) == 3, label="the pictures")
        await room.force_voting(host.id)
        with pytest.raises(GameError, match="still being composed"):
            await room.playback(host.id, "start", "page-1")
        gate.set()
        await wait_for(lambda: not room.music_pending(room.current), label="the music")
        await room.playback(host.id, "start", "page-1")
        assert room.current.playback is not None
        await ctx.rooms.shutdown()

    run(scenario())


def test_play_all_with_music_ends_when_the_hosts_device_stops_playing_it(data_dir, run, monkeypatch):
    """A show nobody runs any more (the host's device went to sleep, or closed) doesn't hold every screen: it ends once
    the picture on screen has overstayed its music, or once the host's device is gone while it's paused."""
    monkeypatch.setattr(room_module, "PLAYBACK_CHECK_SECONDS", 0.05)
    monkeypatch.setattr(room_module, "PLAYBACK_GRACE_SECONDS", 0.2)
    monkeypatch.setattr(room_module, "PLAYBACK_AWAY_SECONDS", 0.2)

    async def scenario():
        ctx, room, host, guest, third = await _music_vote(data_dir)
        await room.playback(host.id, "start", "page-1")
        show_id = room.current.playback["id"]
        await room.playback(host.id, "play", "page-1", show_id, index=0, elapsed=0, duration=0.3)
        await wait_for(lambda: room.current.playback is None, label="the show over")
        assert room.phase == VOTING, "back to the ballot"

        await room.playback(host.id, "start", "page-1")
        show_id = room.current.playback["id"]
        await room.playback(host.id, "pause", "page-1", show_id, index=0, elapsed=1)
        await asyncio.sleep(0.5)
        assert room.current.playback is not None, "a pause holds while the host's device is there"
        room.players[host.id].connections = 0
        room.players[host.id].disconnected_at = time.time() - 60  # long gone
        await wait_for(lambda: room.current.playback is None, label="the show over once the host's device is gone")
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_game_without_music_has_no_play_all(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        third = await room.add_human("Sam", "session-sam")
        await room.update_options(host.id, {"rounds": 1, "music": False})
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        await _open_round(room, host)
        await _everyone_draws(room, host, guest, third)
        with pytest.raises(GameError, match="no music"):
            await room.playback(host.id, "start", "page-1")
        await ctx.rooms.shutdown()

    run(scenario())


def test_each_voice_service_keeps_its_own_voices(data_dir, run):
    """A character's voice belongs to the service that made it: switching to a custom AI and back finds each one
    again, instead of making a new one and leaving the old one in an account. Deleting the character deletes them
    all."""
    from pictureplayoff.custom_ai.checks import run as check

    from .test_custom_ai import EVERY_JOB, FULL, write_folder

    async def scenario():
        ctx = await make_context(data_dir)
        mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
        await wait_for(lambda: ctx.characters.get_row(mira["id"])["status"] == "ready", label="Mira")
        demo_voice = await ctx.characters.ensure_voice(mira["id"])
        assert demo_voice and demo_voice.startswith("demo-")
        write_folder(ctx.paths.data / "custom-ai", FULL, EVERY_JOB)
        await asyncio.to_thread(check, ctx.providers.custom)

        ctx.settings.update({"ai_source": "custom"})
        assert ctx.characters.get_row(mira["id"])["voice_id"] is None, "the demo's voice waits for the demo"
        custom_voice = await ctx.characters.ensure_voice(mira["id"])
        assert custom_voice and custom_voice.startswith("custom-")
        ctx.settings.update({"ai_source": "companies"})
        assert ctx.characters.get_row(mira["id"])["voice_id"] == demo_voice, "back on the demo, its own voice is back"
        ctx.settings.update({"ai_source": "custom"})
        assert ctx.characters.get_row(mira["id"])["voice_id"] == custom_voice, "and the custom AI's, on the custom AI"

        deleted = ctx.providers.custom.loaded().module.DELETED
        await ctx.characters.delete(mira["id"])
        assert custom_voice in deleted, "deleting the character deletes its voice"
        assert not ctx.characters.repo.parked_voices(), "and the ones it kept for the other services"
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_game_on_a_custom_ai_that_cant_see_pictures(data_dir, run):
    """A custom AI writes, paints and judges. One whose text model can't see pictures votes from their descriptions,
    and its votes reach the chat only with the results, as every AI vote does. It doesn't do voices: the start
    says so."""
    from pictureplayoff.custom_ai import TextRequest
    from pictureplayoff.custom_ai.checks import run as check

    from .test_custom_ai import write_folder

    async def scenario():
        ctx = await make_context(data_dir)
        jobs = {"text": {"sees_pictures": False, "at_once": 4}, "pictures": {"at_once": 4}}
        write_folder(ctx.paths.data / "custom-ai", jobs=jobs)
        await asyncio.to_thread(check, ctx.providers.custom)
        ctx.settings.update({"ai_source": "custom"})
        mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
        holmes = await ctx.characters.create("Sherlock Holmes")
        await wait_for(lambda: all(c["status"] == "ready" for c in ctx.characters.list()), label="characters")
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_ai(host.id, mira["id"], "contestant")
        await room.add_ai(host.id, holmes["id"], "contestant")
        await room.update_options(host.id, {"rounds": 1, "voices": True})
        assert "Your custom AI doesn't do voices" in room.start_blocker()
        await room.update_options(host.id, {"voices": False})
        assert room.start_blocker() == ""

        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        await _open_round(room, host, "Penguins running a bakery")
        current = room.current
        await room.submit_prompt(host.id, "A teapot sailing across a lake at dawn", [])
        await wait_for(lambda: room.phase == VOTING, label="voting")
        ai_contestants = [p for p in room.contestants() if p.is_ai]
        await wait_for(lambda: all(p.id in current.votes for p in ai_contestants), label="AI votes")
        seen = ctx.providers.custom.loaded().module.SEEN
        votes = [item for item in seen if isinstance(item, TextRequest) and item.task == "vote"]
        assert votes and all(not item.images for item in votes), "no pictures for a model that can't see them"
        assert all("A teapot sailing across a lake at dawn" in item.prompt for item in votes), "it reads the descriptions"
        assert not _chat(room, CHAT_VOTE, 1), "and its votes wait for the results"
        await ctx.rooms.shutdown()

    run(scenario())

