"""The Lounge: people hang out with AI characters outside the games, chat, and create pictures together."""

from __future__ import annotations

import asyncio
import io
import json

import pytest
from PIL import Image

from pictureplayoff import lounge as lounge_module
from pictureplayoff import memory
from pictureplayoff.ai import chatter
from pictureplayoff.content import prompts
from pictureplayoff.events import lounge_topic
from pictureplayoff.game.models import ART_THEME, ArtChoice
from pictureplayoff.i18n import translate
from pictureplayoff.library import LibraryError
from pictureplayoff.lounge import (
    HOST_ID,
    IDLE_LINES,
    IDLE_LINES_ALONE,
    IDLE_TO_HOST,
    IDLE_WEIGHTS,
    MAX_GUESTS,
    MAX_PAINTING,
    MAX_WAITING,
)
from pictureplayoff.providers import ContentBlocked, ProviderError, VideoProvider, VideoRequest
from pictureplayoff.providers.demo_provider import DemoImageProvider, render_poster

from .helpers import make_context, saved_game, wait_for

FINISHED = "2026-11-20T18:00:00.000Z"


def _photo() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (300, 400), (180, 120, 90)).save(buffer, "JPEG")
    return buffer.getvalue()


class Easel:
    """Stands in for the image model: records every request, and can fail or wait when told to."""

    def __init__(self, ctx, monkeypatch: pytest.MonkeyPatch):
        self.calls: list[dict] = []
        self.fail: Exception | None = None
        self.gate: asyncio.Event | None = None
        self.loop = asyncio.get_running_loop()
        monkeypatch.setattr(ctx.providers.image(), "generate_scene", self.generate_scene)

    def generate_scene(self, prompt, *, references=None, system_instruction=None, user_tag=None):
        self.calls.append({"prompt": prompt, "references": references or [], "system": system_instruction, "user": user_tag})
        if self.gate is not None:  # runs in a worker thread: wait there until the test opens the gate
            asyncio.run_coroutine_threadsafe(self.gate.wait(), self.loop).result(timeout=15)
        if self.fail is not None:
            raise self.fail
        return render_poster("lounge", (320, 240), seed=prompt)


def _prompts(ctx, monkeypatch) -> list[dict]:
    """Every request the AI text gets from here on: its prompt, system prompt, images and task."""
    calls: list[dict] = []
    text = ctx.providers.text()
    original = text.generate

    def generate(prompt, **kwargs):
        calls.append({"prompt": prompt, **kwargs})
        return original(prompt, **kwargs)

    monkeypatch.setattr(text, "generate", generate)
    return calls


async def _characters(ctx, *names: str) -> list[dict]:
    made = [await ctx.characters.create(name, "") for name in names]
    await wait_for(lambda: all(c["status"] == "ready" for c in ctx.characters.list()), label="characters")
    return made


def status(ctx, picture_id: str) -> str:
    row = ctx.lounge.repo.get(picture_id)
    return row["status"] if row else "gone"


def newest(view: dict) -> dict:
    """The newest picture of a conversation."""
    return view["pictures"][-1]


def quiet(ctx, owner: str) -> bool:
    """Nobody is writing a line, and no picture of the conversation is on its way."""
    view = ctx.lounge.view(owner)
    return view["responderId"] is None and not ctx.lounge._lounges[owner].queue and all(
        p["status"] in ("ready", "error") and p["musicStatus"] != "composing" for p in view["pictures"]
    )


async def _close(ctx) -> None:
    await ctx.lounge.shutdown()
    await ctx.memories.shutdown()
    await ctx.rooms.shutdown()


# ================================================================== pictures
def test_a_picture_is_painted_like_a_game_picture(data_dir, run, monkeypatch):
    """The same request a game sends: the style's framing and reference paintings, the people's photos in the
    original format, and the description untouched. The picture keeps what it was made with."""

    async def scenario():
        ctx = await make_context(data_dir)
        easel = Easel(ctx, monkeypatch)
        ctx.people.create("Anya", "curly red hair", _photo(), _photo(), [])
        rubens = ctx.art_styles.get("baroque-early-18th-painting-peter-paul-rubens")
        scene = "Anya walks a Persian cat in a tiara down a red carpet"

        view = await ctx.lounge.create_picture("session-a", f"  {scene}  ", ["anya", "Nobody", "Anya"], "theme", rubens.id)
        picture = newest(view)
        assert picture["status"] == "queued" and picture["mine"] and picture["canDelete"] and picture["painter"] is None
        assert picture["people"] == ["Anya"], "names match People ignoring case; unknown names and repeats are dropped"
        assert picture["prompt"] == scene and picture["art"] == {"mode": "theme", "styleId": rubens.id, "name": rubens.name}
        assert view["messages"][-1] == {**view["messages"][-1], "authorId": HOST_ID, "kind": "picture", "pictureId": picture["id"]}
        assert view["guests"] == [] and view["me"]["name"] == "", "a picture alone starts a conversation without a name"
        await wait_for(lambda: status(ctx, picture["id"]) == "ready", label="painted")

        room, host = await ctx.rooms.create("Derek", "session-host")
        game = room._picture_request(host, scene, ["Anya"], ArtChoice(ART_THEME, rubens.id, rubens.name, rubens.prompt), 16)
        sent = easel.calls[0]
        assert sent["prompt"] == game.prompt and sent["system"] == game.system_instruction == ""
        assert [image.data for image in sent["references"]] == [image.data for image in game.references]
        assert len(sent["references"]) == 3, "Anya's front photo (her side photo goes to no AI), then the two paintings"
        assert sent["user"] and sent["user"] != ctx.settings.instance_secret, "providers get an anonymous tag"

        ready = ctx.lounge.list_pictures("session-a", mine=True)["pictures"][0]
        assert ready["id"] == picture["id"] and ready["status"] == "ready"
        assert ready["imageUrl"].startswith("/media/lounge/") and ready["thumbUrl"].endswith(".thumb.jpg")
        assert ctx.media.exists(ready["imageUrl"].removeprefix("/media/"))
        assert ctx.games.count_games() == 0, "the Lounge never makes a game"
        await room.close(host.id)
        await _close(ctx)

    run(scenario())


def test_photorealistic_and_your_own_words(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir)
        easel = Easel(ctx, monkeypatch)
        ctx.people.create("Anya", "", _photo(), None, [])
        photo = newest(await ctx.lounge.create_picture("session-a", "Anya on the moon", ["Anya"], "default", None))
        await wait_for(lambda: status(ctx, photo["id"]) == "ready", label="photorealistic")
        assert easel.calls[-1]["system"] == prompts.DEFAULT_ART_STYLE_SYSTEM_INSTRUCTION
        assert easel.calls[-1]["prompt"] == prompts.people_reference_image_prompt(
            "Anya on the moon", ["Anya = (input image 1),(No description)"]
        )
        assert photo["art"]["name"] == "Photorealistic"

        own = newest(await ctx.lounge.create_picture("session-a", "A watercolor fox", [], "free", None))
        await wait_for(lambda: status(ctx, own["id"]) == "ready", label="own words")
        assert easel.calls[-1] == {"prompt": "A watercolor fox", "references": [], "system": "", "user": easel.calls[0]["user"]}
        assert translate(own["art"]["name"], "ru") == "Свободный стиль", "the game's own style names translate"

        anything = newest(await ctx.lounge.create_picture("session-a", "A cat", [], "surprise", None))
        assert anything["art"]["mode"] == "default", "a mode the Lounge doesn't offer paints photorealistic"
        await wait_for(lambda: status(ctx, anything["id"]) == "ready", label="photo")
        await _close(ctx)

    run(scenario())


def test_what_the_lounge_refuses(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir)
        easel = Easel(ctx, monkeypatch)
        with pytest.raises(LibraryError, match="Describe your picture first"):
            await ctx.lounge.create_picture("session-a", "   ", [], "default", None)
        with pytest.raises(LibraryError, match="Pick a style from the style library first"):
            await ctx.lounge.create_picture("session-a", "A cat", [], "theme", "no-such-style")
        with pytest.raises(LibraryError, match="That character isn't in the Lounge"):
            await ctx.lounge.create_picture("session-a", "A cat", [], "own", None, painter="someone")
        assert ctx.lounge.view("session-a") is None, "nothing is started"

        # A few pictures are painted at once and more wait their turn; a browser may have only so many on their way.
        easel.gate = asyncio.Event()
        for n in range(MAX_WAITING):
            await ctx.lounge.create_picture("session-a", f"Cat {n}", [], "default", None)
        await wait_for(lambda: len(easel.calls) == MAX_PAINTING, label="painting")
        statuses = [p["status"] for p in ctx.lounge.view("session-a")["pictures"]]
        assert statuses.count("painting") == MAX_PAINTING and statuses.count("queued") == MAX_WAITING - MAX_PAINTING
        with pytest.raises(LibraryError) as refused:
            await ctx.lounge.create_picture("session-a", "One more cat", [], "default", None)
        assert str(refused.value) == f"You already have {MAX_WAITING} pictures on their way. Wait for one to finish."
        other = newest(await ctx.lounge.create_picture("session-b", "Someone else's cat", [], "default", None))
        easel.gate.set()
        await wait_for(lambda: all(p["status"] == "ready" for p in ctx.lounge.view("session-a")["pictures"]), label="all")
        await wait_for(lambda: status(ctx, other["id"]) == "ready", label="theirs")
        await ctx.lounge.create_picture("session-a", "Now there is room", [], "default", None)
        await _close(ctx)

    run(scenario())


def test_a_picture_has_no_more_people_than_the_image_model_takes(data_dir, run, monkeypatch):
    """As in a game: one front photo each, so no more people than the image model takes images (16 for OpenAI,
    14 for Google), and never a side photo."""
    monkeypatch.setattr(DemoImageProvider, "max_references", property(lambda self: 2))

    async def scenario():
        ctx = await make_context(data_dir)
        easel = Easel(ctx, monkeypatch)
        for name in ("Anya", "Derek", "Nora"):
            ctx.people.create(name, "", _photo(), _photo(), [])
        with pytest.raises(LibraryError, match="up to 2 people"):
            await ctx.lounge.create_picture("session-a", "A picnic", ["Anya", "Derek", "Nora"], "default", None)
        assert ctx.lounge.view("session-a") is None, "nothing is saved"
        view = await ctx.lounge.create_picture("session-a", "Anya and Derek at a picnic", ["Anya", "anya", "Derek"], "default", None)
        picture = newest(view)
        assert picture["people"] == ["Anya", "Derek"]
        await wait_for(lambda: status(ctx, picture["id"]) == "ready", label="painted")
        assert len(easel.calls[-1]["references"]) == 2, "their front photos"
        assert "Derek = (input image 2),(No description)" in easel.calls[-1]["prompt"]
        await _close(ctx)

    run(scenario())


def test_others_only_see_finished_pictures(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir)
        easel = Easel(ctx, monkeypatch)
        done = newest(await ctx.lounge.create_picture("session-a", "A lighthouse", [], "theme", "lego"))
        await wait_for(lambda: status(ctx, done["id"]) == "ready", label="painted")
        easel.gate = asyncio.Event()
        painting = newest(await ctx.lounge.create_picture("session-a", "A second lighthouse", [], "default", None))
        await wait_for(lambda: status(ctx, painting["id"]) == "painting", label="painting")

        everyone = ctx.lounge.list_pictures("session-b")
        assert [p["id"] for p in everyone["pictures"]] == [done["id"]] and everyone["total"] == 1
        assert not everyone["pictures"][0]["mine"] and not everyone["pictures"][0]["canDelete"]
        assert not everyone["pictures"][0]["canMusic"], "only its own browser may add music"
        assert ctx.lounge.list_pictures("session-b", admin=True)["pictures"][0]["canDelete"], "the host computer can delete any"
        assert ctx.lounge.list_pictures("session-b", mine=True) == {"pictures": [], "total": 0}
        assert ctx.lounge.list_pictures(None, mine=True) == {"pictures": [], "total": 0}, "no session, no pictures of its own"
        assert ctx.lounge.view("session-b") is None, "another browser never sees this conversation"
        mine = ctx.lounge.view("session-a")["pictures"]
        assert [p["id"] for p in mine] == [done["id"], painting["id"]], "its conversation shows the one being painted"
        assert mine[1]["imageUrl"] == "" and mine[0]["mine"] and "owner" not in json.dumps(mine)
        assert ctx.lounge.list_pictures("session-a", mine=True)["total"] == 1, "the Gallery lists finished pictures"
        page = ctx.lounge.list_pictures("session-b", limit=1, offset=0)
        assert [p["id"] for p in page["pictures"]] == [done["id"]] and page["total"] == 1
        easel.gate.set()
        await wait_for(lambda: status(ctx, painting["id"]) == "ready", label="second")
        await _close(ctx)

    run(scenario())


def test_a_picture_refused_for_its_words_is_painted_from_ai_s_rewrite(data_dir, run, monkeypatch):
    """As in a game: the filter refused the words themselves, with the safe-for-work sentence too, so AI rewrites the
    description (the same people, scene and core idea) for a last go, on its own. The picture keeps its maker's
    words."""
    async def scenario():
        ctx = await make_context(data_dir)
        easel = Easel(ctx, monkeypatch)
        painter = easel.generate_scene
        refused = ContentBlocked("OpenAI's safety system blocked the prompt (sexual).", stage="input",
                                 categories=["sexual"])

        def reads_the_words(prompt, **kwargs):
            easel.fail = None if "Everyone is dressed for the occasion" in prompt else refused
            return painter(prompt, **kwargs)

        monkeypatch.setattr(ctx.providers.image(), "generate_scene", reads_the_words)
        picture = newest(await ctx.lounge.create_picture("session-a", "Lena is in a bikini", [], "default", None))
        await wait_for(lambda: status(ctx, picture["id"]) == "ready", label="painted")
        assert [call["prompt"] for call in easel.calls] == [
            "Lena is in a bikini",
            "Lena is in a bikini\n\n" + prompts.SAFE_PICTURE,
            "Lena is in a bikini. Everyone is dressed for the occasion, and nobody gets hurt.",
        ], "as written, with the sentence, then the demo's rewrite alone"
        assert ctx.lounge.repo.get(picture["id"])["prompt"] == "Lena is in a bikini"
        await _close(ctx)

    run(scenario())


def test_failures_try_again_and_restarts(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir)
        easel = Easel(ctx, monkeypatch)
        easel.fail = ProviderError("Your request was rejected by the safety system.")
        blocked = newest(await ctx.lounge.create_picture("session-a", "Something edgy", [], "default", None))
        await wait_for(lambda: status(ctx, blocked["id"]) == "error", label="refused")
        failed = newest(ctx.lounge.view("session-a"))
        assert failed["error"] == "The AI's safety filter blocked this prompt. Try describing it differently."
        assert ctx.lounge.list_pictures("session-a", mine=True)["total"] == 0, "a failed picture isn't in the Gallery"

        easel.fail = ProviderError("Out of credit.")
        await ctx.lounge.retry(blocked["id"], "session-a")
        await wait_for(lambda: status(ctx, blocked["id"]) == "error", label="failed again")
        message = newest(ctx.lounge.view("session-a"))["error"]
        assert message == "The picture could not be created: Out of credit."
        assert translate(message, "ru").startswith("Не удалось создать картинку: ")

        # A finished picture the filter threw away says so, and why, in the player's language.
        easel.fail = ContentBlocked("OpenAI's safety system blocked the finished picture (sexual).", stage="output",
                                    categories=["sexual"])
        await ctx.lounge.retry(blocked["id"], "session-a")
        await wait_for(lambda: status(ctx, blocked["id"]) == "error", label="thrown away")
        message = newest(ctx.lounge.view("session-a"))["error"]
        assert message == ("The AI's safety filter blocked the finished picture. Try again, or describe it a little "
                           "differently. Flagged as: sexual")
        assert translate(message, "ru") == ("Фильтр безопасности ИИ заблокировал готовую картинку. Попробуйте ещё раз "
                                            "или опишите её немного иначе. Причина: sexual")

        easel.fail = None
        again = await ctx.lounge.retry(blocked["id"], "session-a")
        assert again["status"] == "queued" and again["error"] == ""
        await wait_for(lambda: status(ctx, blocked["id"]) == "ready", label="painted")
        assert (await ctx.lounge.retry(blocked["id"], "session-a"))["status"] == "ready", "a painted picture stays"

        # A custom style deleted since: Try again says so.
        style = await ctx.art_styles.create("Zebra neon")
        await wait_for(lambda: ctx.art_styles.get(style["id"]) is not None, label="style")
        easel.fail = ProviderError("Busy.")
        gone = newest(await ctx.lounge.create_picture("session-a", "A zebra", [], "theme", style["id"]))
        await wait_for(lambda: status(ctx, gone["id"]) == "error", label="failed")
        await ctx.art_styles.delete(style["id"])
        easel.fail = None
        await ctx.lounge.retry(gone["id"], "session-a")
        await wait_for(lambda: status(ctx, gone["id"]) == "error", label="no style")
        assert ctx.lounge.repo.get(gone["id"])["error"] == "That art style no longer exists."
        assert newest(ctx.lounge.view("session-a"))["art"]["name"] == "Zebra neon", "it keeps its style's name"

        # Closing PicturePlayoff while a picture is painted: after a restart it says so, and can be tried again.
        easel.gate = asyncio.Event()
        unfinished = newest(await ctx.lounge.create_picture("session-a", "A slow one", [], "default", None))
        await wait_for(lambda: status(ctx, unfinished["id"]) == "painting", label="painting")
        await ctx.lounge.shutdown()
        easel.gate.set()
        await ctx.rooms.shutdown()
        await ctx.art_styles.shutdown()
        again_ctx = await make_context(data_dir)
        assert "wasn't finished" in again_ctx.lounge.repo.get(unfinished["id"])["error"]
        assert again_ctx.lounge.repo.get(unfinished["id"])["status"] == "error"
        await _close(again_ctx)

    run(scenario())


def test_deleting_a_picture_removes_its_files(data_dir, run, monkeypatch):
    async def scenario():
        ctx = await make_context(data_dir, elevenlabs_music_seconds=10)
        easel = Easel(ctx, monkeypatch)
        picture = newest(await ctx.lounge.create_picture("session-a", "A fox", [], "default", None))
        await wait_for(lambda: status(ctx, picture["id"]) == "ready", label="painted")
        await ctx.lounge.add_music(picture["id"])
        await wait_for(lambda: ctx.lounge.repo.get(picture["id"])["music_status"] == "ready", label="music")
        row = ctx.lounge.repo.get(picture["id"])
        assert ctx.media.exists(row["image_path"]) and ctx.media.exists(ctx.media.variant_rel(row["image_path"], "thumb"))
        assert ctx.media.exists(row["music_path"])
        await ctx.lounge.delete_picture(picture["id"])
        assert status(ctx, picture["id"]) == "gone" and not ctx.media.exists(row["image_path"])
        assert not ctx.media.exists(row["music_path"]) and not ctx.media.exists(ctx.media.variant_rel(row["image_path"], "thumb"))
        assert all(m["pictureId"] != picture["id"] for m in ctx.lounge.view("session-a")["messages"]), "it leaves the conversation"
        with pytest.raises(LibraryError, match="no longer exists"):
            ctx.lounge.get_picture(picture["id"])

        # Deleted while it was being painted: the picture that arrives is thrown away.
        easel.gate = asyncio.Event()
        late = newest(await ctx.lounge.create_picture("session-a", "A late fox", [], "default", None))
        await wait_for(lambda: status(ctx, late["id"]) == "painting", label="painting")
        await ctx.lounge.delete_picture(late["id"])
        easel.gate.set()
        await wait_for(lambda: not ctx.lounge._jobs and not ctx.lounge._music, label="job done")
        assert not [path for path in (ctx.paths.media / "lounge").rglob("*") if path.is_file()], "no files left behind"
        await _close(ctx)

    run(scenario())


# ==================================================================== guests
def test_characters_say_hello_then_answer_the_person(data_dir, run):
    """Each character says hello in turn as it comes in. Then they talk the way people do in a group chat (the chat's
    director, ai/chatter.py): one or two answer what the person says, the ones the person names always do, and every
    one does when it's said to everyone, each reading what was said before. One invited later says hello to the
    conversation going on."""

    async def scenario():
        ctx = await make_context(data_dir)
        mira, holmes, iris = await _characters(ctx, "Mira", "Sherlock Holmes", "Iris")
        updates = ctx.hub.subscribe([lounge_topic("browser-a")])
        view = await ctx.lounge.invite("browser-a", "  Derek  ", [mira["id"], holmes["id"], mira["id"]])
        assert view["me"] == {"id": HOST_ID, "name": "Derek", "color": view["me"]["color"]}
        assert [g["name"] for g in view["guests"]] == ["Mira", "Sherlock Holmes"], "each character comes once"
        assert all(g["avatarUrl"] and g["here"] for g in view["guests"]) and len({g["color"] for g in view["guests"]}) == 2
        assert "owner" not in json.dumps(view) and "browser-a" not in json.dumps(view), "whose it is stays on the server"

        current = lambda: ctx.lounge.view("browser-a")  # noqa: E731
        await wait_for(lambda: len(current()["messages"]) == 2 and quiet(ctx, "browser-a"), label="hellos")
        hellos = current()["messages"]
        assert {m["authorName"] for m in hellos} == {"Mira", "Sherlock Holmes"} and {m["kind"] for m in hellos} == {"hello"}
        assert updates.drain(), "its browser hears about every change"
        assert ctx.lounge.view("browser-b") is None, "another browser has no conversation, and never sees this one"

        after = await ctx.lounge.say("browser-a", "  How was your week?  ")
        assert after["messages"][-1] == {**after["messages"][-1], "authorId": HOST_ID, "authorName": "Derek", "text": "How was your week?"}
        await wait_for(lambda: len(current()["messages"]) >= 4 and quiet(ctx, "browser-a"), label="replies")
        replies = current()["messages"][3:]
        assert 1 <= len(replies) <= chatter.EXCHANGE_MAX["normal"], "one or two answer, and one may answer the other"
        assert {m["authorName"] for m in replies} <= {"Mira", "Sherlock Holmes"} and {m["kind"] for m in replies} == {""}

        async def answers(text: str) -> list[dict]:
            count = len(current()["messages"])
            await ctx.lounge.say("browser-a", text)
            await wait_for(lambda: len(current()["messages"]) > count + 1 and quiet(ctx, "browser-a"), label=text)
            return current()["messages"][count + 1 :]

        named = await answers("Holmes, what do you make of it?")
        assert named[0]["authorName"] == "Sherlock Holmes", "a character the person names answers first"
        everyone = await answers("Everyone, more tea?")
        assert {"Mira", "Sherlock Holmes"} <= {m["authorName"] for m in everyone}, "said to everyone, everyone answers"

        count = len(current()["messages"])
        await ctx.lounge.invite("browser-a", "Derek", [iris["id"]])
        await wait_for(lambda: len(current()["messages"]) == count + 1 and quiet(ctx, "browser-a"), label="Iris says hello")
        assert current()["messages"][-1]["authorName"] == "Iris" and current()["messages"][-1]["kind"] == "hello"
        await _close(ctx)

    run(scenario())


def test_the_characters_are_told_it_is_a_get_together_in_the_lounge(data_dir, run, monkeypatch):
    """The prompts are the Lounge's own (no game being played in them, though the characters know PicturePlayoff), name
    everyone who's there and keep the language."""

    async def scenario():
        ctx = await make_context(data_dir)
        mira, holmes = await _characters(ctx, "Mira", "Sherlock Holmes")
        calls = _prompts(ctx, monkeypatch)
        await ctx.lounge.invite("b", "Derek", [mira["id"], holmes["id"]], language="Spanish")
        await wait_for(lambda: len(ctx.lounge.view("b")["messages"]) == 2 and quiet(ctx, "b"), label="hellos")
        await ctx.lounge.say("b", "Who wants tea, everyone?")
        await wait_for(lambda: len(ctx.lounge.view("b")["messages"]) >= 5 and quiet(ctx, "b"), label="replies")

        assert {call["task"] for call in calls} == {"lounge_hello", "lounge_chat"}
        system = calls[-1]["system"]
        assert "you are at a get-together in the PicturePlayoff Lounge" in system and "Write every message in Spanish" in system
        assert '"paint":""' in system and '"music":false' in system, "what a character can do there"
        assert "and nothing they didn't ask for" in system, "a request is passed on as it was asked"
        assert "- Derek (human, the host, who invited everyone)" in calls[-1]["prompt"]
        assert "(AI character, that's you)" in calls[-1]["prompt"]
        assert "Derek (Host): Who wants tea, everyone?" in calls[-1]["prompt"]
        assert " at most " in calls[-1]["prompt"] and " words" in calls[-1]["prompt"], "each line's request ends with its brief"
        assert prompts.AUDIO_TAGS_HEADING not in system, "nothing is read aloud with voices off"
        await _close(ctx)

    run(scenario())


def test_the_characters_remember_the_games_they_played(data_dir, run, monkeypatch):
    """As in a game, each character brings its memory of earlier games along (memory.py): its record, its games with
    the person who invited it (known by name) and with the other guests (by character), and its diary."""

    async def scenario():
        ctx = await make_context(data_dir)
        mira, holmes = await _characters(ctx, "Mira", "Sherlock Holmes")
        game = saved_game(ctx, [
            {"name": "Derek", "score": 1, "votes": 2},
            {"name": "Mira", "kind": "ai", "character_id": mira["id"], "votes": 1},
            {"name": "Anya"},
        ], votes=[("Mira", "Derek"), ("Anya", "Derek"), ("Derek", "Mira")], finished_at=FINISHED)
        ctx.memories.repo.add_diary(mira["id"], game, "Derek stole the crown with his robots.", 5)
        calls = _prompts(ctx, monkeypatch)
        await ctx.lounge.invite("browser-a", "derek", [mira["id"], holmes["id"]])
        await wait_for(lambda: len(ctx.lounge.view("browser-a")["messages"]) == 2, label="hellos")

        hello = {call["system"].split("Character name:\n")[1].split("\n")[0]: call for call in calls}
        remembered = hello["Mira"]["system"]
        assert f"{prompts.MEMORY_HEADING}\nToday is " in remembered and "Your record in earlier games: played 1 game." in remembered
        assert "The people at this get-together:\n- derek: 1 earlier game together. derek was champion once." in remembered
        assert "- Sherlock Holmes: no games together yet." in remembered
        assert f"- {memory.day(FINISHED)}: Derek stole the crown with his robots." in remembered, "its diary"
        assert "- You remember the earlier games and get-togethers above." in remembered
        assert "you may bring that up" in hello["Mira"]["prompt"]
        assert prompts.MEMORY_HEADING not in hello["Sherlock Holmes"]["system"], "Holmes has played no game"
        await _close(ctx)

    run(scenario())


def test_inviting_needs_a_name_and_characters_that_are_ready(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        (mira,) = await _characters(ctx, "Mira")
        lounge = ctx.lounge

        async def refused(coroutine) -> str:
            with pytest.raises(LibraryError) as error:
                await coroutine
            return str(error.value)

        assert await refused(lounge.invite("b", " ", [mira["id"]])) == "Enter your name first."
        assert await refused(lounge.invite("b", "Derek", [])) == "Pick at least one AI character to invite."
        assert await refused(lounge.invite("b", "Derek", ["nope"])) == "That AI character no longer exists."
        many = await refused(lounge.invite("b", "Derek", [f"id-{n}" for n in range(MAX_GUESTS + 1)]))
        assert many == f"Up to {MAX_GUESTS} characters can be in the Lounge at a time."
        assert translate(many, "ru") == f"В Салоне одновременно может быть до {MAX_GUESTS} персонажей."
        new = await ctx.characters.create("Iris", "")
        if ctx.characters.get_row(new["id"])["status"] != "ready":
            late = await refused(lounge.invite("b", "Derek", [new["id"]]))
            assert late.startswith("Iris isn't ready to chat yet")
        await wait_for(lambda: all(c["status"] == "ready" for c in ctx.characters.list()), label="Iris")

        assert await refused(lounge.say("b", "Hello?")) == "This conversation has ended. Start a new one."
        await lounge.create_picture("b", "A cat", [], "default", None)
        assert await refused(lounge.say("b", "Hello?")) == "Invite someone first: there's nobody here to talk to."
        await lounge.invite("b", "Derek", [mira["id"]])
        assert await refused(lounge.say("b", "   ")) == "Type a message first."
        assert await refused(lounge.invite("b", "Derek", [mira["id"]])) == "Pick at least one AI character to invite."
        await _close(ctx)

    run(scenario())


def _speaker(call: dict) -> str:
    """Who a chat line's request is for: its character's name."""
    return call["system"].split("Character name:\n", 1)[1].split("\n", 1)[0]


def _aim(call: dict) -> str:
    """What a chat line's brief says it's for."""
    return call["prompt"].split("Your message now: ", 1)[1].split("\n", 1)[0]


def test_the_characters_talk_among_themselves_when_it_goes_quiet(data_dir, run, monkeypatch):
    """While a Lounge page is open, the get-together doesn't go dead: once it has been quiet for a while, a character
    says something on its own, to another character mostly, now and then to the person or everyone, as AI players do
    while people draw. A few lines at most until the person does something again, and none while no Lounge page is
    open: opening one picks the talk up again."""
    monkeypatch.setattr(chatter, "CHIME_INS", True)  # the chat's optional lines, which the tests switch off

    async def scenario():
        ctx = await make_context(data_dir)
        mira, holmes = await _characters(ctx, "Mira", "Sherlock Holmes")
        calls = _prompts(ctx, monkeypatch)
        own = lambda: [call for call in calls if call["task"] == "lounge_idle"]  # noqa: E731
        lounge = ctx.lounge
        await lounge.invite("b", "Derek", [mira["id"], holmes["id"]])
        state = lounge._lounges["b"]
        await wait_for(lambda: len(lounge.view("b")["messages"]) == 2 and quiet(ctx, "b"), label="hellos")
        assert not own() and state.idle_task is None, "no Lounge page is open: they wait"

        def talked(count: int) -> bool:
            return len(own()) == count and quiet(ctx, "b") and state.idle_task is not None and state.idle_task.done()

        lounge.watch("b", +1)  # the Lounge page opens
        await wait_for(lambda: talked(IDLE_LINES), label="their own talk")
        first = own()[0]
        assert "Nobody has said anything at the get-together for a little while." in first["prompt"]
        assert "you are at a get-together in the PicturePlayoff Lounge" in first["system"] and first["prompt"].rstrip().endswith(
            "Return JSON only."
        )
        whom = ("Mira.", "Sherlock Holmes.", "Derek.", "everyone here.")
        aims = [_aim(call) for call in own()]
        assert all(aim.startswith(tuple(f"say something to {name}" for name in whom)) for aim in aims), aims
        assert all(not _aim(call).startswith(f"say something to {_speaker(call)}.") for call in own()), "never to itself"
        assert sum(aim.startswith("say something to Derek.") for aim in aims) <= IDLE_TO_HOST, "mostly among themselves"
        targets = [to for _aim, to in state.idle_said]
        assert all(not one or one != other for one, other in zip(targets, targets[1:], strict=False)), "never twice running"
        said = lounge.view("b")["messages"][2:]
        assert len(said) >= IDLE_LINES and {m["kind"] for m in said} == {""}, "plain messages in the chat"
        assert {m["authorName"] for m in said} <= {"Mira", "Sherlock Holmes"}

        await lounge.say("b", "Sorry, I was making tea. What did I miss?")
        await wait_for(lambda: talked(2 * IDLE_LINES), label="the person's message gives them a few more")

        lounge.watch("b", -1)  # the page closes
        count = len(lounge.view("b")["messages"])
        await lounge.say("b", "Back in a bit!")
        await wait_for(lambda: len(lounge.view("b")["messages"]) > count + 1 and quiet(ctx, "b"), label="answers")
        assert len(own()) == 2 * IDLE_LINES and state.idle_task.done(), "nobody is there to hear them"

        lounge.watch("b", +1)  # open again
        await wait_for(lambda: talked(3 * IDLE_LINES), label="the talk picks up again")

        # The Lounge's Chattiness, one setting for all of them, says how much: a few more at once, or just one.
        await lounge.update("b", chattiness="chatty")
        more = chatter.count(IDLE_LINES, "chatty") - IDLE_LINES
        assert more == 2
        await wait_for(lambda: talked(3 * IDLE_LINES + more), label="chattier: two more")
        await lounge.update("b", chattiness="quiet")
        await lounge.say("b", "Let's keep it down.")
        await wait_for(lambda: talked(3 * IDLE_LINES + more + 1), label="quiet: one line of their own")
        await _close(ctx)

    run(scenario())


def test_a_character_turning_to_another_names_them_and_may_get_its_answer(data_dir, run, monkeypatch):
    """A line said on its own to another character names them and quotes what they said last, as a game's lines while
    people draw do, and the one it was said to may answer it. Nobody asked for anything, so nothing is painted or
    composed, whatever the line says."""
    monkeypatch.setattr(chatter, "CHIME_INS", True)
    monkeypatch.setattr(chatter, "FOLLOW_TARGET", 1.0)
    for kind in ("host", "pictures", "room"):
        monkeypatch.setitem(IDLE_WEIGHTS, kind, 0.0)  # always to another character

    async def scenario():
        ctx = await make_context(data_dir)
        mira, holmes = await _characters(ctx, "Mira", "Sherlock Holmes")
        calls = _prompts(ctx, monkeypatch)
        text = ctx.providers.text()
        spied = text.generate

        def generate(prompt, **kwargs):
            answer = spied(prompt, **kwargs)
            if kwargs.get("task") != "lounge_idle":
                return answer
            return json.dumps({"message": json.loads(answer)["message"], "paint": "a cat on a piano", "music": True})

        monkeypatch.setattr(text, "generate", generate)
        ctx.lounge.watch("b", +1)  # the page is open before the conversation starts
        await ctx.lounge.invite("b", "Derek", [mira["id"], holmes["id"]])
        state = ctx.lounge._lounges["b"]
        await wait_for(lambda: quiet(ctx, "b") and state.idle_task is not None and state.idle_task.done(), label="talk")

        at = next(index for index, call in enumerate(calls) if call["task"] == "lounge_idle")
        opener, answer = calls[at], calls[at + 1]
        speaker = _speaker(opener)
        other = "Sherlock Holmes" if speaker == "Mira" else "Mira"
        assert _aim(opener) == f"say something to {other}."
        assert f'{other} said earlier: "' in opener["prompt"], "what they said last (their hello, a moment ago)"
        assert answer["task"] == "lounge_chat" and _speaker(answer) == other, "the one it was said to answers"
        assert _aim(answer) == f"answer {speaker}, who just spoke."
        assert not [call for call in calls if call["task"] in ("lounge_scene", "music_prompt")], "nobody asked for it"
        assert ctx.lounge.view("b")["pictures"] == []
        await _close(ctx)

    run(scenario())


def test_a_character_alone_picks_the_talk_up_once(data_dir, run, monkeypatch):
    """With one character there, it keeps the conversation going once (to the person or everyone: nobody else is
    there), then waits for the person."""
    monkeypatch.setattr(chatter, "CHIME_INS", True)

    async def scenario():
        ctx = await make_context(data_dir)
        (mira,) = await _characters(ctx, "Mira")
        calls = _prompts(ctx, monkeypatch)
        ctx.lounge.watch("b", +1)
        await ctx.lounge.invite("b", "Derek", [mira["id"]])
        state = ctx.lounge._lounges["b"]
        await wait_for(lambda: quiet(ctx, "b") and state.idle_task is not None and state.idle_task.done(), label="talk")
        own = [call for call in calls if call["task"] == "lounge_idle"]
        assert len(own) == IDLE_LINES_ALONE
        assert _aim(own[0]) in ("say something to Derek.", "say something to everyone here.")
        await _close(ctx)

    run(scenario())


# ================================================================ painting
def test_a_character_paints_what_it_is_asked_for(data_dir, run, monkeypatch):
    """Asked with the picture form or in the chat, a character writes the description itself, in its own favorite
    style unless another one was picked, shows it with a few words, and the others react to it (they see it)."""

    async def scenario():
        ctx = await make_context(data_dir)
        easel = Easel(ctx, monkeypatch)
        ctx.people.create("Derek", "tall, glasses", _photo(), None, [])
        mira, holmes = await _characters(ctx, "Mira", "Sherlock Holmes")
        await ctx.lounge.invite("b", "Derek", [mira["id"], holmes["id"]])
        await wait_for(lambda: quiet(ctx, "b") and len(ctx.lounge.view("b")["messages"]) == 2, label="hellos")
        calls = _prompts(ctx, monkeypatch)

        # The picture form: Mira paints it, with Derek and Holmes in it, in her own style.
        view = await ctx.lounge.create_picture("b", "A dragon having tea", ["Derek", "Sherlock Holmes"], "own", None, painter=mira["id"])
        picture = newest(view)
        assert picture["status"] == "writing" and picture["painter"] == {"name": "Mira", "characterId": mira["id"]}
        assert picture["request"] == "A dragon having tea" and picture["art"]["name"] == "Signature style"
        assert view["messages"][-1]["authorId"] == mira["id"] and view["messages"][-1]["kind"] == "picture"
        await wait_for(lambda: status(ctx, picture["id"]) == "ready", label="Mira's picture")
        scene = next(call for call in calls if call["task"] == "lounge_scene")
        assert "Derek, who invited everyone, asked you to paint a picture." in scene["prompt"]
        assert f"{prompts.LOUNGE_REQUEST_HEADING}\nA dragon having tea" in scene["prompt"]
        assert "Derek wants Derek and Sherlock Holmes in the picture" in scene["prompt"]
        assert "Mira and Sherlock Holmes are AI characters here in the Lounge, pictured by their portraits. Mira is you." in scene["prompt"]
        sent = easel.calls[-1]
        mira_row = ctx.characters.get_row(mira["id"])
        assert sent["system"] == prompts.ai_preferred_art_style_instruction(mira_row["art_style"]), "Mira's own style"
        assert "Derek = (input image 1),(tall, glasses)" in sent["prompt"]
        assert "Sherlock Holmes = (input image 2)" in sent["prompt"] and len(sent["references"]) == 2, "Holmes's portrait"
        painted = newest(ctx.lounge.view("b"))
        assert painted["people"] == ["Derek", "Sherlock Holmes"] and painted["why"]
        await wait_for(lambda: quiet(ctx, "b"), label="reactions")
        messages = ctx.lounge.view("b")["messages"]
        shown = next(m for m in messages if m["pictureId"] == picture["id"])
        assert shown["text"] == painted["why"], "Mira shows it with her own words"
        reactions = [call for call in calls if call["task"] == "lounge_picture"]
        assert len(reactions) == 1 and "Character name:\nSherlock Holmes\n" in reactions[0]["system"], "the others react"
        assert len(reactions[0]["images"]) == 1 and "Mira painted it for Derek" in reactions[0]["prompt"]
        assert messages[-1]["authorName"] == "Sherlock Holmes"

        # In the chat: asked by name, Holmes agrees and paints it; Mira only answers.
        await ctx.lounge.say("b", "Sherlock Holmes, please paint us a foggy street in London")
        await wait_for(lambda: len(ctx.lounge.view("b")["pictures"]) == 2, label="Holmes's picture")
        second = newest(ctx.lounge.view("b"))
        assert second["painter"]["name"] == "Sherlock Holmes" and "foggy street" in second["request"]
        await wait_for(lambda: quiet(ctx, "b"), label="painted and reacted")
        assert status(ctx, second["id"]) == "ready"
        assert [call["task"] for call in calls].count("lounge_scene") == 2
        assert "Pictures made at this get-together, oldest to newest:\n1. Mira painted it for Derek" in calls[-1]["prompt"]
        await _close(ctx)

    run(scenario())


def test_only_an_answer_to_the_person_starts_a_picture(data_dir, run, monkeypatch):
    """A character paints what the person asks for when it answers them. One that answers another character instead
    (a follow-up: here every line names the other one) never paints the same request again, even when it agrees to."""
    monkeypatch.setattr(chatter, "FOLLOW_NAMED", 1.0)

    async def scenario():
        ctx = await make_context(data_dir)
        mira, holmes = await _characters(ctx, "Mira", "Sherlock Holmes")
        await ctx.lounge.invite("b", "Derek", [mira["id"], holmes["id"]])
        await wait_for(lambda: quiet(ctx, "b") and len(ctx.lounge.view("b")["messages"]) == 2, label="hellos")
        calls = _prompts(ctx, monkeypatch)
        text = ctx.providers.text()
        spied = text.generate

        def generate(prompt, **kwargs):
            if kwargs.get("task") != "lounge_chat":
                return spied(prompt, **kwargs)
            spied(prompt, **kwargs)  # keep the call
            other = "Sherlock Holmes" if "Character name:\nMira\n" in (kwargs.get("system") or "") else "Mira"
            return json.dumps({"message": f"{other}, you paint one too!", "paint": "a cat on a piano", "music": False})

        monkeypatch.setattr(text, "generate", generate)
        await ctx.lounge.say("b", "Mira, paint a cat on a piano")
        await wait_for(lambda: quiet(ctx, "b") and len([c for c in calls if c["task"] == "lounge_chat"]) == chatter.EXCHANGE_MAX["normal"],
                       label="Mira, then Holmes and Mira answering each other")
        assert len([call for call in calls if call["task"] == "lounge_scene"]) == 1, "one picture, the one Mira was asked for"
        assert len(ctx.lounge.view("b")["pictures"]) == 1
        await _close(ctx)

    run(scenario())


def test_the_persons_pictures_get_reactions_and_music(data_dir, run, monkeypatch):
    """The characters react to the person's pictures too. With the Music option on, every picture gets music of its
    own (as a game picture), and any picture can get it with its button, or when a character is asked in the chat."""

    async def scenario():
        ctx = await make_context(data_dir, elevenlabs_music_seconds=10)
        Easel(ctx, monkeypatch)
        (mira,) = await _characters(ctx, "Mira")
        calls = _prompts(ctx, monkeypatch)
        alone = newest(await ctx.lounge.create_picture("b", "A lighthouse at dawn", [], "default", None))
        await wait_for(lambda: status(ctx, alone["id"]) == "ready", label="painted alone")
        assert alone["musicStatus"] == "" and ctx.lounge.view("b")["options"] == {"voices": False, "music": False, "chattiness": "normal"}

        await ctx.lounge.add_music(alone["id"])
        await wait_for(lambda: ctx.lounge.repo.get(alone["id"])["music_status"] == "ready", label="music by its button")
        music = next(call for call in calls if call["task"] == "music_prompt")
        assert f"{prompts.MUSIC_SCENE_HEADING}\nA lighthouse at dawn" in music["prompt"] and len(music["images"]) == 1
        done = newest(ctx.lounge.view("b"))
        assert done["musicUrl"].startswith("/media/lounge/music/") and done["musicTitle"] and not done["canMusic"]
        assert done["musicFeel"]["tone"] in prompts.MUSIC_TONES and done["musicFeel"]["bpm"] > 0, "it moves with its music"

        await ctx.lounge.invite("b", "Derek", [mira["id"]])
        await wait_for(lambda: quiet(ctx, "b"), label="hello")
        assert not [call for call in calls if call["task"] == "lounge_picture"], "a picture made before isn't news"
        await ctx.lounge.update("b", music=True)
        second = newest(await ctx.lounge.create_picture("b", "A cat on a piano", [], "free", None))
        await wait_for(lambda: quiet(ctx, "b") and ctx.lounge.repo.get(second["id"])["music_status"] == "ready", label="music by itself")
        reaction = next(call for call in calls if call["task"] == "lounge_picture")
        assert "Derek created it: A cat on a piano" in reaction["prompt"], "Mira sees Derek's picture"

        await ctx.lounge.update("b", music=False)
        third = newest(await ctx.lounge.create_picture("b", "A quiet harbor", [], "default", None))
        await wait_for(lambda: quiet(ctx, "b"), label="no music")
        assert ctx.lounge.repo.get(third["id"])["music_status"] is None
        await ctx.lounge.say("b", "Mira, can you make music for it?")
        await wait_for(lambda: ctx.lounge.repo.get(third["id"])["music_status"] == "ready", label="music asked in the chat")
        await _close(ctx)

    run(scenario())


class Camera(VideoProvider):
    """Stands in for the video model: keeps every request, and refuses (``refuse``) or waits (``gate``) when told to."""

    def __init__(self, loop: asyncio.AbstractEventLoop):
        self.loop = loop
        self.requests: list[VideoRequest] = []
        self.refuse: list[Exception] = []  # the next requests fail like these, one each
        self.gate: asyncio.Event | None = None

    def max_references(self) -> int:
        return 6

    def max_people(self) -> int:
        return 2

    def seconds(self) -> int:
        return 13

    def generate_video(self, request):
        self.requests.append(request)
        if self.gate is not None:  # runs in a worker thread: wait there until the test opens the gate
            asyncio.run_coroutine_threadsafe(self.gate.wait(), self.loop).result(timeout=15)
        if self.refuse:
            raise self.refuse.pop(0)
        return b"\x00\x00\x00\x18ftypmp42 not really a movie"


def _camera(ctx, monkeypatch) -> Camera:
    camera = Camera(asyncio.get_running_loop())
    monkeypatch.setattr(ctx.providers, "video", lambda: camera)
    monkeypatch.setattr(ctx.providers, "video_ready", lambda: True)
    monkeypatch.setattr(lounge_module, "VIDEO_RETRY_DELAY_SECONDS", 0)
    return camera


def movie_status(ctx, picture_id: str) -> str:
    row = ctx.lounge.repo.get(picture_id)
    return (row["video_status"] or "") if row else "gone"


def test_a_picture_gets_a_movie_when_its_maker_asks(data_dir, run, monkeypatch):
    """Like a game's winning picture gets its highlight video: AI plans it from the picture and the photos of the people
    in it (told it's a picture from the Lounge, with no round or topic), then the video model makes it. Only the
    picture's maker may ask for one, told first what it takes; nothing makes one by itself. The characters hear about it,
    the Gallery's Movies list it, and deleting the picture deletes it."""

    async def scenario():
        ctx = await make_context(data_dir)
        Easel(ctx, monkeypatch)
        camera = _camera(ctx, monkeypatch)
        calls = _prompts(ctx, monkeypatch)
        ctx.people.create("Anya", "curly red hair", _photo(), None, [])
        (mira,) = await _characters(ctx, "Mira")
        await ctx.lounge.invite("b", "Derek", [mira["id"]])
        picture = newest(await ctx.lounge.create_picture("b", "Anya and Mira dance at the opera", ["Anya", "Mira"], "default", None))
        await wait_for(lambda: quiet(ctx, "b"), label="painted")
        ready = newest(ctx.lounge.view("b"))
        assert ready["canMovie"] and ready["movieStatus"] == "" and ready["movieUrl"] == "" and ready["movieError"] == ""
        assert ready["movie"]["seconds"] == 13 and ready["movie"]["provider"] == "Google Gemini"
        assert 0.5 < ready["movie"]["cost"] < 2, "Omni's 13 seconds and AI's plan, in dollars"
        assert movie_status(ctx, picture["id"]) == "", "nothing makes one by itself"
        everyone = ctx.lounge.list_pictures("session-other")["pictures"][0]
        assert not everyone["canMovie"] and everyone["movie"] is None

        camera.gate = asyncio.Event()
        made = await ctx.lounge.add_movie(picture["id"])
        assert made["movieStatus"] == "generating" and not made["canMovie"] and made["movie"] is None
        again = await ctx.lounge.add_movie(picture["id"])
        assert again["movieStatus"] == "generating", "asked twice, it's made once"
        row = ctx.lounge.repo.get(picture["id"])
        assert "A short movie of it is being made." in ctx.lounge._picture_line(ctx.lounge._lounges["b"], row)
        camera.gate.set()
        await wait_for(lambda: movie_status(ctx, picture["id"]) == "ready", label="movie")
        assert len(camera.requests) == 1

        plan = next(call for call in calls if call["task"] == "video_prompt")
        assert plan["prompt"].lstrip().startswith(prompts.LOUNGE_VIDEO_INTRO.format(seconds=13).splitlines()[0])
        assert prompts.VIDEO_TOPIC_HEADING not in plan["prompt"] and "won this round" not in plan["prompt"]
        assert f"{prompts.VIDEO_SCENE_HEADING}\nAnya and Mira dance at the opera" in plan["prompt"]
        assert "- Mira: image 3, the portrait of an AI character. About them:" in plan["prompt"]
        assert len(plan["images"]) == 3, "the picture, Anya's front photo and Mira's portrait, as the video model gets them"
        request = camera.requests[0]
        assert [person.name for person in request.people] == ["Anya", "Mira"] and request.people[1].portrait
        assert "Anya" not in request.prompt and "Mira" not in request.prompt, "the video model gets no names"

        done = newest(ctx.lounge.view("b"))
        assert done["movieUrl"].startswith("/media/lounge/movies/") and done["movieUrl"].endswith(".mp4")
        assert not done["canMovie"] and ctx.media.exists(done["movieUrl"].removeprefix("/media/"))
        row = ctx.lounge.repo.get(picture["id"])
        assert json.loads(row["video_idea"])["people"] == ["Anya", "Mira"] and row["video_made_at"]
        assert "Derek had a short movie made of it." in ctx.lounge._picture_line(ctx.lounge._lounges["b"], row)
        [movie] = ctx.games.movies()
        assert (movie["source"], movie["id"], movie["video_path"]) == ("lounge", picture["id"], row["video_path"])
        assert ctx.games.count_movies() == 1

        await ctx.lounge.delete_picture(picture["id"])
        assert not ctx.media.exists(row["video_path"]) and ctx.games.count_movies() == 0
        await _close(ctx)

    run(scenario())


def test_a_movie_that_fails_says_why_and_can_be_tried_again(data_dir, run, monkeypatch):
    """A movie the video model refuses gets a second try, asked to be safe for work, and a third one without the people's
    photos when it was refused at its start with them. When that fails too, the picture says why and can ask again. A
    movie still being made when PicturePlayoff closes says so after the restart."""

    async def scenario():
        ctx = await make_context(data_dir)
        Easel(ctx, monkeypatch)
        camera = _camera(ctx, monkeypatch)
        ctx.people.create("Anya", "curly red hair", _photo(), None, [])
        picture = newest(await ctx.lounge.create_picture("b", "Anya at the beach", ["Anya"], "default", None))
        await wait_for(lambda: status(ctx, picture["id"]) == "ready", label="painted")

        refused = ContentBlocked("Gemini Omni refused the request: real people's likenesses.", stage="input")
        camera.refuse = [refused, refused, refused]
        await ctx.lounge.add_movie(picture["id"])
        await wait_for(lambda: movie_status(ctx, picture["id"]) == "failed", label="refused three times")
        first, second, third = camera.requests
        assert [person.name for person in first.people] == [person.name for person in second.people] == ["Anya"]
        assert third.people == [], "the last one without her photo"
        assert prompts.SAFE_VIDEO not in first.prompt
        assert prompts.SAFE_VIDEO in second.prompt and prompts.SAFE_VIDEO in third.prompt
        failed = newest(ctx.lounge.view("b"))
        assert failed["movieError"] == "The AI's safety filter refused this movie. Try again, or make a movie of another picture."
        assert translate(failed["movieError"], "ru").startswith("Фильтр безопасности ИИ отклонил этот фильм")
        assert failed["canMovie"] and failed["movieUrl"] == ""

        camera.refuse = [ProviderError("Gemini video generation ended with status failed."), ProviderError("Again.")]
        await ctx.lounge.add_movie(picture["id"])
        await wait_for(lambda: movie_status(ctx, picture["id"]) == "failed" and len(camera.requests) == 5, label="failed")
        message = newest(ctx.lounge.view("b"))["movieError"]
        assert message == "The movie couldn't be made: Again." and translate(message, "ru") == "Не удалось снять фильм: Again."

        await ctx.lounge.add_movie(picture["id"])
        await wait_for(lambda: movie_status(ctx, picture["id"]) == "ready", label="third time lucky")
        assert newest(ctx.lounge.view("b"))["movieError"] == ""

        # Closing PicturePlayoff while a movie is made: after the restart it says so, and can be asked for again.
        other = newest(await ctx.lounge.create_picture("b", "A slow fox", [], "default", None))
        await wait_for(lambda: status(ctx, other["id"]) == "ready", label="painted")
        camera.gate = asyncio.Event()
        await ctx.lounge.add_movie(other["id"])
        await wait_for(lambda: len(camera.requests) == 7, label="filming")
        await ctx.lounge.shutdown()
        camera.gate.set()
        await ctx.rooms.shutdown()
        await ctx.art_styles.shutdown()
        restarted = await make_context(data_dir)
        assert movie_status(restarted, other["id"]) == "failed"
        stopped = restarted.lounge.picture_view(restarted.lounge.repo.get(other["id"]), "b")
        assert stopped["movieError"] == "The movie wasn't finished: PicturePlayoff stopped while it was being made. Try again."
        assert stopped["canMovie"]
        await _close(restarted)

    run(scenario())


def test_a_movie_asked_for_again_the_moment_it_failed_is_made(data_dir, run, monkeypatch):
    """Once a movie's failure is announced, it isn't being made any more: a "Try again" that comes right then isn't
    taken for the same request twice."""

    async def scenario():
        ctx = await make_context(data_dir)
        Easel(ctx, monkeypatch)
        camera = _camera(ctx, monkeypatch)
        picture = newest(await ctx.lounge.create_picture("b", "A slow fox", [], "default", None))
        await wait_for(lambda: status(ctx, picture["id"]) == "ready", label="painted")
        announce, again = ctx.lounge._picture_changed, []

        def ask_at_once(row):
            announce(row)
            if row["video_status"] == "failed":
                again.append(asyncio.create_task(ctx.lounge.add_movie(picture["id"])))

        monkeypatch.setattr(ctx.lounge, "_picture_changed", ask_at_once)
        camera.refuse = [ProviderError("Down."), ProviderError("Still down.")]  # a failed movie is tried twice
        await ctx.lounge.add_movie(picture["id"])
        await wait_for(lambda: movie_status(ctx, picture["id"]) == "ready", label="made when asked again")
        assert len(again) == 1 and len(camera.requests) == 3
        await _close(ctx)

    run(scenario())


def test_an_art_style_created_in_the_lounge_gets_the_characters_reactions(data_dir, run, monkeypatch):
    """The person can create an art style in the Lounge: it goes into the style library like one made on the Art page,
    with a line in the conversation. Once it's ready, one or two characters react to it (two here), seeing its example
    picture and reading its description; from then on they all know it, and one asked to paint in it by name paints in
    that style."""
    monkeypatch.setattr(chatter, "LOUNGE_ONE_REPLY", 0.0)  # two react, not one
    # and nobody answers a reaction that asks something (the demo's "Who's brave enough to paint the first picture in
    # it?"), so the two reactions are the last lines
    monkeypatch.setattr(chatter, "FOLLOW_QUESTION", 0.0)

    async def scenario():
        ctx = await make_context(data_dir)
        easel = Easel(ctx, monkeypatch)
        mira, holmes = await _characters(ctx, "Mira", "Sherlock Holmes")
        await ctx.lounge.invite("b", "Derek", [mira["id"], holmes["id"]])
        await wait_for(lambda: quiet(ctx, "b") and len(ctx.lounge.view("b")["messages"]) == 2, label="hellos")
        calls = _prompts(ctx, monkeypatch)

        data = await ctx.lounge.create_style("b", "  Neon noir ", "rainy city nights in glowing pinks and teals")
        style = data["style"]
        assert style["name"] == "Neon noir" and style["custom"] and style["status"] == "queued"
        line = data["lounge"]["messages"][-1]
        assert line["kind"] == "style" and line["styleId"] == style["id"] and line["authorId"] == HOST_ID
        assert line["text"] == "Neon noir" and not line["voice"] and line["style"]["id"] == style["id"]
        with pytest.raises(LibraryError, match="already a style called"):
            await ctx.lounge.create_style("c", "neon NOIR")
        assert ctx.lounge.view("c") is None, "a refused style starts no conversation"

        reacted = lambda: [call for call in calls if call["task"] == "lounge_style"]  # noqa: E731
        await wait_for(lambda: len(reacted()) == 2 and quiet(ctx, "b"), label="both react once it's ready")
        row = ctx.art_styles.get_row(style["id"])
        assert row["status"] == "ready" and ctx.art_styles.get(style["id"]) is not None, "it's in the style library"
        prompt = reacted()[0]["prompt"]
        assert "Name: Neon noir\nCreated by Derek, who described it as: rainy city nights in glowing pinks and teals" in prompt
        assert f"Description:\n{row['description']}\nExample picture (attached): {row['example_prompt']}" in prompt
        assert "\n\nYour own favorite art style, to compare with:\n" in prompt and "Look at the example picture itself" in prompt
        assert "[Derek created a new art style: Neon noir]" in prompt, "the chat says what happened"
        example = ctx.media.variant_rel(row["example_image"], "display")
        assert [image.data for image in reacted()[0]["images"]] == [ctx.media.path(example).read_bytes()], "they see it"
        assert "at a get-together in the PicturePlayoff Lounge" in reacted()[0]["system"], "the get-together's own rules"
        view = ctx.lounge.view("b")
        assert [m["authorId"] for m in view["messages"][-2:]] != [HOST_ID, HOST_ID]
        assert {m["authorName"] for m in view["messages"][-2:]} == {"Mira", "Sherlock Holmes"}
        assert view["messages"][-3]["style"]["status"] == "ready" and view["messages"][-3]["style"]["example"]

        # They know it from now on, and asked to paint in it by name, Mira does.
        await ctx.lounge.say("b", "Mira, paint a rainy street in Neon noir, please")
        await wait_for(lambda: len(ctx.lounge.view("b")["pictures"]) == 1, label="Mira's picture")
        chat = next(call for call in calls if call["task"] == "lounge_chat")
        assert "Art styles Derek created at this get-together for the style library, oldest to newest:\n- Neon noir: " in chat["prompt"]
        picture = newest(ctx.lounge.view("b"))
        await wait_for(lambda: status(ctx, picture["id"]) == "ready" and quiet(ctx, "b"), label="painted in Neon noir")
        scene = next(call for call in calls if call["task"] == "lounge_scene")
        assert f"{prompts.LOUNGE_LIBRARY_STYLES}\n- Neon noir\n" in scene["prompt"]
        painted = newest(ctx.lounge.view("b"))
        assert painted["art"] == {"mode": "theme", "styleId": style["id"], "name": "Neon noir"}, "the library's style"
        sent = easel.calls[-1]
        assert row["prompt"] in sent["prompt"] and not sent["system"], "painted with the style's own instructions"

        # Deleted from the library, it leaves the conversation, as a deleted picture does.
        await ctx.art_styles.delete(style["id"])
        assert not any(m["kind"] == "style" for m in ctx.lounge.view("b")["messages"])
        assert not [line for line in ctx.lounge.repo.lines(view["id"]) if line["style_id"]]

        # Created with nobody here, it's old news for whoever comes later.
        alone = await ctx.lounge.create_style("d", "Claymation", name="Anya")
        assert alone["lounge"]["me"]["name"] == "Anya", "a style starts a conversation too"
        await wait_for(lambda: ctx.art_styles.get_row(alone["style"]["id"])["status"] == "ready", label="Claymation")
        await ctx.lounge.invite("d", "Anya", [mira["id"]])
        await wait_for(lambda: quiet(ctx, "d") and len(ctx.lounge.view("d")["messages"]) == 2, label="hello")
        assert len(reacted()) == 2, "nobody reacts to it later"
        await _close(ctx)

    run(scenario())


def test_voices_read_the_characters_lines_aloud(data_dir, run):
    """With AI voices on, every character gets its voice (made as when a game starts), its lines get audio tags for it,
    and a line is read aloud the first time the browser asks."""

    async def scenario():
        ctx = await make_context(data_dir)
        (mira,) = await _characters(ctx, "Mira")
        await ctx.lounge.update("b", voices=True, name="Derek")
        await ctx.lounge.invite("b", "Derek", [mira["id"]])
        await wait_for(lambda: ctx.lounge.view("b")["guests"][0]["voice"] == "ready" and quiet(ctx, "b"), label="voice")
        await ctx.lounge.say("b", "Hello there!")
        await wait_for(lambda: len(ctx.lounge.view("b")["messages"]) == 3 and quiet(ctx, "b"), label="reply")
        lines = ctx.lounge._lounges["b"].lines
        assert lines[-1].speech.startswith("[") and "[" not in lines[-1].text, "only the voice gets the audio tags"
        assert lines[0].kind == "hello" and lines[0].speech.startswith("["), "the hello waited for the voice"
        view = ctx.lounge.view("b")
        assert [m["voice"] for m in view["messages"]] == [True, False, True], "the person's lines aren't read aloud"
        rel = await ctx.lounge.line_voice("b", lines[-1].id)
        assert ctx.media.exists(rel) and ctx.lounge.view("b")["messages"][-1]["audioUrl"] == ctx.media.url(rel)
        assert await ctx.lounge.line_voice("b", lines[-1].id) == rel, "made once"
        with pytest.raises(LibraryError, match="isn't read aloud"):
            await ctx.lounge.line_voice("b", lines[1].id)

        await ctx.lounge.update("b", voices=False)
        assert not any(m["voice"] for m in ctx.lounge.view("b")["messages"])
        with pytest.raises(LibraryError, match="ElevenLabs"):
            ctx.settings.update({"text_provider": "openai"})
            await ctx.lounge.update("b", voices=True)
        await _close(ctx)

    run(scenario())


def test_a_laugh_or_a_sigh_before_a_characters_words_never_becomes_a_habit(data_dir, run):
    """A laugh or a sigh before a character's words goes from its voice when one of its last lines opened with the
    same, as in a game's chat (``calm_opening_sounds``). The words everyone reads stay as they are."""

    async def scenario():
        ctx = await make_context(data_dir)
        (mira,) = await _characters(ctx, "Mira")
        await ctx.lounge.invite("b", "Derek", [mira["id"]])
        await wait_for(lambda: quiet(ctx, "b"), label="hello")
        lounge = ctx.lounge._lounges["b"]
        guest = lounge.guests[0]
        first = ctx.lounge._add(lounge, guest.id, guest.name, "Ha, hello!", speech="[chuckles] Ha, hello!")
        again = ctx.lounge._add(lounge, guest.id, guest.name, "Again!", speech="[excited] [laughs] Again!")
        sighs = [ctx.lounge._add(lounge, guest.id, guest.name, "Well.", speech="[sighs] Well.") for _ in range(2)]
        assert first.speech == "[chuckles] Ha, hello!", "now and then"
        assert (again.text, again.speech) == ("Again!", "[excited] Again!"), "not right after another"
        assert [line.speech for line in sighs] == ["[sighs] Well.", ""], "a sigh before the words isn't a habit either"
        await _close(ctx)

    run(scenario())


# =================================================================== memory
def test_ending_has_every_character_write_its_diary(data_dir, run, monkeypatch):
    """Ending the conversation (or a character going home) has each character write a diary of it, which it remembers
    from then on, in the Lounge and in games. The conversation is forgotten once they're written; its pictures stay."""

    async def scenario():
        ctx = await make_context(data_dir)
        Easel(ctx, monkeypatch)
        mira, holmes, iris = await _characters(ctx, "Mira", "Sherlock Holmes", "Iris")
        calls = _prompts(ctx, monkeypatch)
        await ctx.lounge.invite("b", "Derek", [mira["id"], holmes["id"]])
        await wait_for(lambda: quiet(ctx, "b") and len(ctx.lounge.view("b")["messages"]) == 2, label="hellos")
        await ctx.lounge.say("b", "Let's talk about pirates")
        picture = newest(await ctx.lounge.create_picture("b", "A pirate ship in a bathtub", [], "default", None))
        await wait_for(lambda: quiet(ctx, "b") and status(ctx, picture["id"]) == "ready", label="talked")

        view = await ctx.lounge.send_home("b", holmes["id"])
        assert [g["here"] for g in view["guests"]] == [True, False]
        assert view["messages"][-1]["kind"] == "note" and view["messages"][-1]["text"] == "Sherlock Holmes went home."
        assert translate(view["messages"][-1]["text"], "ru") == "Sherlock Holmes уходит домой."
        await wait_for(lambda: ctx.memories.view(holmes["id"])["diary"], label="Holmes's diary")
        await ctx.lounge.invite("b", "Derek", [iris["id"]])  # Iris comes after the talk: nothing to remember yet
        await wait_for(lambda: quiet(ctx, "b"), label="Iris says hello")

        await ctx.lounge.end("b")
        assert ctx.lounge.view("b") is None
        await wait_for(lambda: ctx.memories.view(mira["id"])["diary"], label="Mira's diary")
        await wait_for(lambda: not ctx.lounge.repo.ended(), label="forgotten")
        diary = next(call for call in calls if call["task"] == "lounge_diary" and "Character name:\nMira\n" in call["prompt"])
        assert "Who was there: Derek (Human, the host), Mira (you), Sherlock Holmes (AI), Iris (AI)" in diary["prompt"]
        assert "Derek created a picture: A pirate ship in a bathtub" in diary["prompt"]
        assert "Derek: Let's talk about pirates" in diary["prompt"]
        assert "Leave out anything private or sensitive" in diary["prompt"]
        assert ctx.memories.view(mira["id"])["diary"][0]["lounge"] is True
        assert not ctx.memories.view(iris["id"])["diary"], "nothing happened while Iris was there"
        assert ctx.lounge.list_pictures("b", mine=True)["total"] == 1, "its pictures stay in the Gallery"
        assert not ctx.lounge.repo.lines(view["id"]), "its lines are gone"

        # Mira remembers it, in the Lounge and in a game.
        remembered = ctx.memories.memory(mira["id"], [], lounge=True)
        assert "Your diary of earlier games and get-togethers in the PicturePlayoff Lounge, newest first:" in remembered
        assert ", in the Lounge: " in remembered
        room, host = await ctx.rooms.create("Derek", "session-host")
        assert "in the Lounge" in ctx.memories.memory(mira["id"], list(room.players.values()))
        await room.close(host.id)

        await ctx.memories.reset(mira["id"])
        assert ctx.memories.memory(mira["id"], []) == "" and not ctx.memories.view(mira["id"])["diary"], "a reset forgets it"
        await _close(ctx)

    run(scenario())


def test_a_conversation_survives_a_restart(data_dir, run, monkeypatch):
    """A conversation is kept until it's ended: after a restart it's still there. One that ended before its diaries were
    written gets them at the next start, and one left quiet for long ends by itself."""

    async def scenario():
        ctx = await make_context(data_dir)
        Easel(ctx, monkeypatch)
        (mira,) = await _characters(ctx, "Mira")
        await ctx.lounge.update("b", music=True, name="Derek", language="Italian", chattiness="chatty")
        await ctx.lounge.invite("b", "Derek", [mira["id"]])
        await wait_for(lambda: quiet(ctx, "b"), label="hello")
        await ctx.lounge.say("b", "Ciao!")
        await wait_for(lambda: quiet(ctx, "b") and len(ctx.lounge.view("b")["messages"]) == 3, label="reply")
        before = ctx.lounge.view("b")
        await _close(ctx)

        ctx = await make_context(data_dir)
        after = ctx.lounge.view("b")
        assert after["id"] == before["id"] and after["messages"] == before["messages"] and after["language"] == "Italian"
        assert after["options"] == {"voices": False, "music": True, "chattiness": "chatty"}
        assert [g["name"] for g in after["guests"]] == ["Mira"]
        await ctx.lounge.say("b", "Still here?")
        await wait_for(lambda: quiet(ctx, "b") and len(ctx.lounge.view("b")["messages"]) == 5, label="answered after the restart")

        # Ended, but closed before the diary was written: the next start writes it.
        gate = asyncio.Event()
        loop = asyncio.get_running_loop()
        text = ctx.providers.text()
        original = text.generate

        def slow(prompt, **kwargs):
            if kwargs.get("task") == "lounge_diary":
                asyncio.run_coroutine_threadsafe(gate.wait(), loop).result(timeout=15)
            return original(prompt, **kwargs)

        monkeypatch.setattr(text, "generate", slow)
        await ctx.lounge.end("b")
        await wait_for(lambda: ctx.memories.writing(mira["id"]), label="writing")
        await _close(ctx)
        gate.set()
        assert ctx.lounge.repo.ended(), "kept until its diaries are written"

        ctx = await make_context(data_dir)
        assert ctx.lounge.view("b") is None
        ctx.lounge.start()
        await wait_for(lambda: ctx.memories.view(mira["id"])["diary"], label="written at the start")
        await wait_for(lambda: not ctx.lounge.repo.ended(), label="forgotten")

        # Left quiet for long, a conversation ends by itself.
        await ctx.lounge.invite("c", "Anya", [mira["id"]])
        await wait_for(lambda: quiet(ctx, "c"), label="hello")
        await ctx.lounge.sweep(now=__import__("time").time() + 25 * 3600)
        assert ctx.lounge.view("c") is None
        await _close(ctx)

    run(scenario())
