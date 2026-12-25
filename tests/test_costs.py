"""What a game costs: the price tables, and the host's estimate in the lobby."""

from __future__ import annotations

import io
from datetime import date

import pytest
from PIL import Image

from pictureplayoff import config, costs
from pictureplayoff.ai import chatter
from pictureplayoff.content import prompts
from pictureplayoff.game.models import READY
from pictureplayoff.game.view import build_view
from pictureplayoff.settings import SPEC_BY_KEY

from .helpers import make_context, saved_game, wait_for

NOV = date(2026, 11, 27)


def _photo() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (300, 400), (180, 120, 90)).save(buffer, "JPEG")
    return buffer.getvalue()


# --------------------------------------------------------------- the tables
def test_every_default_model_and_picture_setting_has_a_price():
    """A version that changes a default model or picture setting has to price it here too."""
    for provider in ("openai", "google", "xai"):
        assert costs.default_model(provider, "text") in costs.TEXT_MODELS
        assert costs.default_model(provider, "image") in costs.PICTURE_MODELS
    for provider in ("google", "xai"):
        assert costs.default_model(provider, "video") in costs.VIDEO_MODELS
    for key, value in costs.PRICED_SETTINGS.items():
        assert SPEC_BY_KEY[key].default == value, f"the prices are for {key} = {value}"
    assert SPEC_BY_KEY["elevenlabs_tts_model"].default == costs.SPEECH_MODEL
    assert SPEC_BY_KEY["elevenlabs_voice_design_model"].default == costs.VOICE_DESIGN_MODEL
    assert SPEC_BY_KEY["elevenlabs_music_model"].default in costs.MUSIC_MODELS
    for keys in (*costs.TEXT_SETTINGS.values(), *costs.PICTURE_SETTINGS.values(), *costs.VIDEO_SETTINGS.values(),
                 costs.VOICE_SETTINGS, costs.VIDEO_LENGTH.values(), costs.MUSIC_SETTINGS, (costs.MUSIC_LENGTH,)):
        assert all(key in SPEC_BY_KEY for key in keys)


def test_pictures_and_videos_cost_what_the_providers_publish():
    prompt = costs.PROMPT_TOKENS
    # OpenAI: 2,223 output tokens for 2048x1536 at high quality, $30 per million; text in at $5.
    assert costs.picture_cost("openai") == pytest.approx(0.06669 + prompt * 5 / 1e6)
    # Google: $0.0504 for a 2K picture, plus the prompt and about 2,400 tokens of thinking at "medium" (measured on
    # Nano Banana 3), $0.00168 per image sent in.
    google = costs.picture_cost("google")
    assert google == pytest.approx(0.0504 + 2400 * 7.5 / 1e6 + prompt * 1.5 / 1e6)
    with_one = costs.picture_cost("google", people=1)
    assert with_one - google == pytest.approx(0.00168 + costs.PERSON_TOKENS * 1.5 / 1e6), "one photo a person"
    # Measured on 2026-12-08: two AI players' portraits sent with a photorealistic picture came to 7.1¢ and 8.0¢.
    assert 0.07 < costs.picture_cost("google", people=2) < 0.08
    # xAI: $0.06 for a new 2K picture; with images sent in it's served at medium, $0.08, plus $0.01 an image.
    assert costs.picture_cost("xai") == pytest.approx(0.06)
    assert costs.picture_cost("xai", people=2) == pytest.approx(0.08 + 2 * 0.01)
    assert costs.picture_cost("xai", people=2, references=2, style=True) == pytest.approx(0.08 + 4 * 0.01)
    assert costs.picture_cost("demo", people=3) == 0
    # Videos: Google's 720p is 5,792 tokens a second at $12 per million, plus the picture and AI's prompt sent in;
    # Grok's is $0.14 a second, plus $0.01 an image sent in. The photos of the people in the picture go along too.
    assert costs.video_cost("google", 10) == pytest.approx(0.69504 + (1120 + 600) * 1.5 / 1e6)
    assert costs.video_cost("google", 10, photos=4) - costs.video_cost("google", 10) == pytest.approx(4 * 0.00168)
    assert costs.video_cost("xai", 10) == pytest.approx(1.41)
    assert costs.video_cost("xai", 4) == pytest.approx(0.57)
    assert costs.video_cost("xai", 10, photos=3) == pytest.approx(1.44)


def test_gemini_text_costs_twice_as_much_from_2027():
    before = costs.text_cost("google", "chat", day=date(2026, 12, 31))
    after = costs.text_cost("google", "chat", day=date(2027, 1, 1))
    assert after == pytest.approx(2 * before)
    call = costs.TEXT_CALLS["chat"]
    assert before == pytest.approx((call.prompt * 0.75 + (call.answer + call.thinking) * 3.75) / 1e6)
    # A picture to judge adds what the model counts it as: 1,120 tokens for Gemini, 2,280 for OpenAI.
    assert costs.text_cost("google", "vote", 1, NOV) - costs.text_cost("google", "vote", 0, NOV) == pytest.approx(1120 * 0.75 / 1e6)
    assert costs.text_cost("openai", "vote", 1, NOV) - costs.text_cost("openai", "vote", 0, NOV) == pytest.approx(2280 * 1 / 1e6)
    assert costs.text_cost("demo", "vote", 5) == 0


def test_openai_character_text_is_priced_with_its_voice_addon():
    """OpenAI's chat lines, votes and commentary carry its voice add-on, and a chat line's answer starts with the
    hidden angle. Gemini's don't (above), and no other OpenAI request does."""
    rates = costs.TEXT_MODELS[costs.default_model("openai", "text")].rates_on(NOV)

    def plain(task: str) -> float:
        call = costs.TEXT_CALLS[task]
        return (call.prompt * rates.input + (call.answer + call.thinking) * rates.output) / 1e6

    assert set(costs.OPENAI_ADDON) == {"chat", "greeting", "recap", "final", "chime_in", "vote", "observe"}
    for task, (sent, written) in costs.OPENAI_ADDON.items():
        addon = (sent * rates.input + written * rates.output) / 1e6
        assert costs.text_cost("openai", task, day=NOV) == pytest.approx(plain(task) + addon), task
    for task in ("topic", "scene", "memory", "voice_prompt"):
        assert costs.text_cost("openai", task, day=NOV) == pytest.approx(plain(task)), task
    # Its price follows its wording, at about 4 characters a token: a longer add-on needs a new price here.
    assert costs.OPENAI_ADDON["chat"][0] == pytest.approx(len(prompts.openai_voice_addon(chat_line=True)) / 4, rel=0.1)
    assert costs.OPENAI_ADDON["vote"][0] == pytest.approx(len(prompts.openai_voice_addon(chat_line=False)) / 4, rel=0.1)


def test_photos_that_dont_fit_are_left_out_as_the_game_leaves_them_out():
    """A photo a person (side photos go to no AI), and the style's reference pictures while they fit."""
    assert costs.fit(2, 1, 16) == (2, 1), "everything fits"
    assert costs.fit(3, 2, 5) == (3, 2), "a photo each and the paintings fit in 5"
    assert costs.fit(3, 2, 4) == (3, 0), "the style's reference pictures go first"
    assert costs.fit(7, 0, 5) == (5, 0), "never more people than the model takes images"


# ------------------------------------------------------------ the estimate
def test_the_host_sees_what_the_game_will_cost(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        guest = await room.add_human("Anya", "session-guest")
        await room.add_human("Sam", "session-sam")

        # The offline demo is free.
        assert build_view(room, host)["cost"]["perGame"] == 0
        assert build_view(room, host)["cost"]["creditsPerGame"] == 0
        assert "cost" not in build_view(room, guest), "only the host sees it"

        ctx.settings.update({"text_provider": "openai", "image_provider": "openai"})
        cost = costs.lobby_estimate(room, NOV)
        picture = costs.picture_cost("openai")
        assert [part["key"] for part in cost["round"]] == ["pictures"], "people only: no AI text"
        assert cost["round"][0]["count"] == 3 and cost["round"][0]["provider"] == "openai"
        assert cost["perRound"] == pytest.approx(3 * picture, abs=1e-4)
        assert cost["perGame"] == pytest.approx(config.DEFAULT_ROUNDS * 3 * picture, abs=1e-3)
        assert cost["retake"] == pytest.approx(picture, abs=1e-4) and cost["retakeCredits"] == 0
        assert cost["chatMessage"] == 0 and cost["once"] == [] and cost["custom"] == []
        assert cost["creditsPerRound"] == 0 and cost["creditsPerGame"] == 0, "no ElevenLabs: no credits"
        assert cost["checked"] == "2026-11-28"

        await room.update_options(host.id, {"rounds": 6})
        assert costs.lobby_estimate(room, NOV)["perGame"] == pytest.approx(6 * 3 * picture, abs=1e-3)

        await ctx.rooms.shutdown()

    run(scenario())


def test_ai_players_videos_voices_and_people_add_to_the_cost(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
        iris = await ctx.characters.create("Iris", "amused art critic", role="observer")
        await wait_for(lambda: all(c["status"] == "ready" for c in ctx.characters.list()), label="characters")
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-guest")
        await room.add_ai(host.id, mira["id"], "contestant")
        await room.add_ai(host.id, iris["id"], "observer")
        ctx.settings.update({"text_provider": "openai", "image_provider": "openai"})

        plain = costs.lobby_estimate(room, NOV)
        rounds = config.DEFAULT_ROUNDS
        writing = next(part for part in plain["round"] if part["key"] == "writing")
        text = lambda task, pictures=0: costs.text_cost("openai", task, pictures, NOV)  # noqa: E731
        # Mira picks the topic when it's her turn (the third seat: round 3 of 4), writes a picture idea and votes on the
        # other two pictures; Iris comments on all three. The chat's director plans the rest: one or two answers to a
        # chat message, the talk about the last round (an opener, maybe an answer) and a few optional lines a round, not
        # every AI player every time.
        topics = sum(1 for number in range(rounds) if number % 3 == 2)
        replies, recap_lines = chatter.expected_replies(2), chatter.expected_recap(2)
        chimes, greetings = chatter.expected_chime_ins(2, rounds), chatter.expected_greetings(2)
        assert 1 < replies < 2 and recap_lines == 1.5 and 0 < chimes <= chatter.OPTIONAL_PER_ROUND and greetings == 2
        expected = (topics / rounds * text("topic") + text("scene") + text("vote", 2) + text("observe", 3)
                    + recap_lines * text("recap") + replies * text("chat") + chimes * text("chime_in"))
        assert writing["cost"] == pytest.approx(expected, abs=1e-4)
        assert plain["chatMessage"] == pytest.approx(replies * text("chat"), abs=1e-4)
        # Once a game: they say hello and both react to the crowning, then write their diary of the game.
        assert plain["once"] == [
            {"key": "hello", "cost": pytest.approx(greetings * text("greeting") + 2 * text("final"), abs=1e-4),
             "provider": "openai"},
            {"key": "memory", "cost": pytest.approx(2 * text("memory"), abs=1e-4), "provider": "openai", "count": 2},
        ]
        assert plain["perGame"] == pytest.approx(
            rounds * plain["perRound"] - recap_lines * text("recap") + sum(part["cost"] for part in plain["once"]), abs=1e-3
        ), "round 1 has no last round to talk about"

        # A character that remembers earlier games sends that with each chat line: its hello, the talk about the last
        # round, its answers and its reaction to the crowning.
        saved_game(ctx, [{"name": "Derek", "score": 1, "votes": 1}, {"name": "Mira", "kind": "ai", "character_id": mira["id"]}],
                   votes=[("Mira", "Derek")])
        remembering = costs.lobby_estimate(room, NOV)
        recall = costs.memory_cost("openai", NOV)
        assert recall == pytest.approx(costs.MEMORY_TOKENS * 1.0 / 1e6), "GPT-6.1 Terra reads a million tokens for $1"
        # Mira remembers and Iris doesn't: half the lines, on average, carry a memory.
        assert remembering["chatMessage"] == pytest.approx(plain["chatMessage"] + replies * recall / 2, abs=1e-4)
        lines = rounds * (replies + chimes) + (rounds - 1) * recap_lines + greetings + 2
        assert remembering["perGame"] == pytest.approx(plain["perGame"] + lines * recall / 2, abs=1e-3), (
            "the answers and optional lines each round, the talk after every round but the last, the hellos and the crowning"
        )
        assert costs.memory_cost("demo") == 0
        await ctx.memories.reset(mira["id"])
        assert costs.lobby_estimate(room, NOV)["perGame"] == pytest.approx(plain["perGame"], abs=1e-4), (
            "a character whose memory is reset remembers nothing to send"
        )

        # A winner video is priced by its length, which is a setting of its own. AI plans it first, looking at the
        # winning picture.
        await room.update_options(host.id, {"videos": True})
        with_video = costs.lobby_estimate(room, NOV)
        video = next(part for part in with_video["round"] if part["key"] == "video")
        seconds = config.DEFAULT_VIDEO_SECONDS  # 13
        assert video == {"key": "video", "cost": pytest.approx(costs.video_cost("google", seconds), abs=1e-4),
                         "provider": "google", "seconds": seconds}
        plan = next(part for part in with_video["round"] if part["key"] == "videoPlan")
        assert plan == {"key": "videoPlan", "cost": pytest.approx(text("video_prompt", 1), abs=1e-4), "provider": "openai"}
        assert with_video["perRound"] == pytest.approx(plain["perRound"] + video["cost"] + plan["cost"], abs=3e-4)
        ctx.settings.update({"google_video_duration_seconds": 6, "video_provider": "xai", "xai_video_duration_seconds": 5})
        estimate = costs.lobby_estimate(room, NOV)
        video = next(part for part in estimate["round"] if part["key"] == "video")
        assert video["seconds"] == 5 and video["cost"] == pytest.approx(0.71)
        assert estimate["custom"] == [], "a video's length is priced as set"

        # Voices: Mira's and Iris's lines in the chat read aloud (a vote, a pick, the talk about the last round and an
        # answer each round; hello and the crowning once), written with audio tags (eleven_v4_turbo acts them out),
        # and a voice for each of them, once. ElevenLabs is counted in its credits (half a credit a character on a
        # Turbo model), never in the dollars.
        before = costs.lobby_estimate(room, NOV)
        await room.update_options(host.id, {"voices": True})
        estimate = costs.lobby_estimate(room, NOV)
        voices = next(part for part in estimate["round"] if part["key"] == "voices")
        said = lambda kind: costs.SPOKEN[kind] + costs.TAG_CHARACTERS  # noqa: E731
        spoken = (said("vote") + said("comment") + recap_lines * said("recap") + replies * said("reply")
                  + chimes * said("chime"))
        assert voices == {"key": "voices", "credits": round(spoken * 0.5), "provider": "elevenlabs",
                          "characters": round(spoken)}
        hello_voices = next(part for part in estimate["once"] if part["key"] == "helloVoices")
        hello_spoken = greetings * said("greeting") + 2 * said("final")
        assert hello_voices["characters"] == round(hello_spoken) and hello_voices["provider"] == "elevenlabs"
        assert hello_voices["credits"] == round(hello_spoken * 0.5) and "cost" not in hello_voices
        assert estimate["creditsPerRound"] == round(spoken * 0.5)
        assert estimate["creditsPerGame"] == round((rounds * spoken - recap_lines * said("recap") + hello_spoken) * 0.5 + 2 * 300), (
            "round 1 has no last round to talk about, and two voices are designed"
        )
        assert estimate["chatMessageCredits"] == round(replies * said("reply") * 0.5), "each answer is read aloud too"
        tagged = lambda task: costs.text_cost("openai", task, 0, NOV, tagged=True)  # noqa: E731
        extra = lambda task: tagged(task) - text(task)  # noqa: E731
        rates = costs.TEXT_MODELS[costs.default_model("openai", "text")].rates_on(NOV)
        assert extra("chat") == pytest.approx((costs.TAG_PROMPT * rates.input + costs.TAG_ANSWER * rates.output) / 1e6), (
            "the prompt says how to write the tags, and the answer has them"
        )
        assert extra("scene") == 0 and extra("topic") == 0, "picture ideas and topics aren't read aloud"
        assert estimate["chatMessage"] == pytest.approx(replies * tagged("chat"), abs=1e-4), "the voices aren't in the dollars"
        writing_voiced = next(part for part in estimate["round"] if part["key"] == "writing")
        assert writing_voiced["cost"] == pytest.approx(
            expected + extra("vote") + extra("observe") + recap_lines * extra("recap") + replies * extra("chat")
            + chimes * extra("chime_in"),
            abs=1e-4,
        )
        new_voices = next(part for part in estimate["once"] if part["key"] == "newVoices")
        assert new_voices == {"key": "newVoices", "credits": 2 * 300, "provider": "elevenlabs", "count": 2}
        profiles = next(part for part in estimate["once"] if part["key"] == "voiceProfiles")
        assert profiles == {"key": "voiceProfiles", "cost": pytest.approx(2 * text("voice_prompt"), abs=1e-4),
                            "provider": "openai", "count": 2}, "AI works out each new voice first, in dollars"
        extra_once = sum(part.get("cost", 0) for part in estimate["once"]) - sum(part["cost"] for part in before["once"])
        assert estimate["perGame"] - before["perGame"] == pytest.approx(
            rounds * (writing_voiced["cost"] - writing["cost"]) - recap_lines * extra("recap") + extra_once, abs=1e-3
        ), "the dollars only grow by what AI writes for the voices"
        ctx.characters.repo.update(mira["id"], voice_id="voice-1")
        new_voices = next(part for part in costs.lobby_estimate(room, NOV)["once"] if part["key"] == "newVoices")
        assert new_voices["count"] == 1, "a character keeps its voice"
        ctx.characters.repo.update(iris["id"], voice_prompt="A dry voice.", voice_profile="{}")
        once = costs.lobby_estimate(room, NOV)["once"]
        assert next(part for part in once if part["key"] == "newVoices")["credits"] == 300
        assert not any(part["key"] == "voiceProfiles" for part in once), "Iris's voice is worked out already"

        # A speech model of one's own that would read tags aloud gets lines without them.
        ctx.settings.update({"elevenlabs_tts_model": "eleven_multilingual_v2"})
        plain_voices = costs.lobby_estimate(room, NOV)
        assert next(part for part in plain_voices["round"] if part["key"] == "voices")["characters"] == round(
            costs.SPOKEN["vote"] + costs.SPOKEN["comment"] + recap_lines * costs.SPOKEN["recap"]
            + replies * costs.SPOKEN["reply"] + chimes * costs.SPOKEN["chime"]
        )
        assert {"setting": "Speech model", "provider": "elevenlabs"} in plain_voices["custom"]
        ctx.settings.update({"elevenlabs_tts_model": None})

        # People references: a picture is taken to show half of the people it can, the AI players among them.
        before = costs.lobby_estimate(room, NOV)["round"][0]
        assert before["people"] == 0
        ctx.people.create("Derek", "", _photo(), _photo())
        ctx.people.create("Anya", "", _photo(), None)
        await room.update_options(host.id, {"usePeople": True})
        estimate = costs.lobby_estimate(room, NOV)
        pictures = estimate["round"][0]
        assert [p.name for p in room.pictured_ai()] == ["Mira", "Iris"], "the commentator can be in the pictures too"
        # Half of Anya, Derek, Mira and Iris, with a photo each: Derek's side photo goes to no AI, and the AI players
        # bring their portraits.
        each = costs.picture_cost("openai", 2)
        assert pictures["people"] == 2 and pictures["cost"] > before["cost"]
        assert pictures["cost"] == pytest.approx(3 * each, abs=1e-4), "people's pictures and AI players' alike"
        assert pictures["each"] == pytest.approx(each, abs=1e-4) and estimate["retake"] == pytest.approx(each, abs=1e-4)

        # Once the game starts the estimate is gone.
        ctx.settings.update({"text_provider": "demo", "image_provider": "demo"})
        demo = costs.lobby_estimate(room, NOV)
        assert demo["creditsPerGame"] == 0 and not any("oice" in part["key"] for part in demo["round"] + demo["once"]), (
            "the offline demo's voices cost nothing"
        )
        await room.update_options(host.id, {"videos": False, "voices": False})
        await room.start(host.id)
        await wait_for(lambda: room.phase == READY, label="ready")
        assert "cost" not in build_view(room, host)
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_picture_is_priced_with_half_of_the_people_it_can_show_and_8_at_most(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        for number in range(1, 21):
            ctx.people.create(f"Person {number}", "", _photo(), None, ["Big family"] if number <= 3 else ["Friends"])
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-guest")
        await room.add_human("Sam", "session-sam")
        ctx.settings.update({"image_provider": "openai"})

        def people() -> float:
            return costs.lobby_estimate(room, NOV)["round"][0]["people"]

        assert people() == 0, "people references off"
        await room.update_options(host.id, {"usePeople": True})
        assert people() == 8, "half of 20 is 10: never more than 8"
        assert costs.lobby_estimate(room, NOV)["round"][0]["each"] == pytest.approx(costs.picture_cost("openai", 8), abs=1e-4)
        await room.update_options(host.id, {"peopleTags": ["Big family"]})
        assert people() == 1.5, "half of the three with the tag"
        ctx.people.create("Solo", "", _photo(), None, ["Just me"])
        await room.update_options(host.id, {"peopleTags": ["Just me"]})
        assert people() == 1, "a picture has someone in it"
        await room.update_options(host.id, {"peopleTags": []})
        ctx.settings.update({"image_provider": "xai"})
        assert people() == 5, "and never more than the picture model takes images (Grok: 5)"

        # A winner video gets the photos of the people in the winning picture too, as many as its model keeps apart:
        # Five people: Gemini Omni keeps 2 apart, so it gets the picture alone; Grok gets all five photos.
        await room.update_options(host.id, {"videos": True})
        ctx.settings.update({"text_provider": "openai"})

        def video() -> tuple[float, float]:
            parts = {part["key"]: part["cost"] for part in costs.lobby_estimate(room, NOV)["round"]}
            return parts["video"], parts["videoPlan"]

        seconds = config.DEFAULT_VIDEO_SECONDS
        assert video() == (pytest.approx(costs.video_cost("google", seconds, photos=0), abs=1e-4),
                           pytest.approx(costs.text_cost("openai", "video_prompt", 1, NOV), abs=1e-4))
        ctx.settings.update({"video_provider": "xai"})
        assert video() == (pytest.approx(costs.video_cost("xai", seconds, photos=5), abs=1e-4),
                           pytest.approx(costs.text_cost("openai", "video_prompt", 6, NOV), abs=1e-4))
        await ctx.rooms.shutdown()

    run(scenario())


def test_an_ai_players_picture_is_priced_with_the_people_the_game_picks_for_it(data_dir, run):
    """The game picks one to three people for an AI player's picture (``config.AI_CAST``): two on average, fewer with
    fewer to pick from, while a person's picture is taken to show half of everyone (8 at most)."""

    async def scenario():
        ctx = await make_context(data_dir)
        for number in range(1, 21):
            ctx.people.create(f"Person {number}", "", _photo(), None, ["Solo"] if number == 1 else ["Friends"])
        mira = await ctx.characters.create("Mira", "sarcastic fashion critic")
        await wait_for(lambda: all(c["status"] == "ready" for c in ctx.characters.list()), label="characters")
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-guest")
        await room.add_ai(host.id, mira["id"], "contestant")
        ctx.settings.update({"image_provider": "openai"})
        await room.update_options(host.id, {"usePeople": True})

        estimate = costs.lobby_estimate(room, NOV)
        pictures = estimate["round"][0]
        yours, hers = costs.picture_cost("openai", 8), costs.picture_cost("openai", 2)
        assert pictures["cost"] == pytest.approx(2 * yours + hers, abs=1e-4), "Derek's and Anya's with 8, Mira's with 2"
        assert pictures["each"] == pytest.approx((2 * yours + hers) / 3, abs=1e-4) and pictures["people"] == 6
        assert estimate["retake"] == pytest.approx(yours, abs=1e-4), "a retake is a person's picture"

        # Person 1 and Mira: a person's picture shows one of them, Mira's one or both.
        await room.update_options(host.id, {"peopleTags": ["Solo"]})
        pictures = costs.lobby_estimate(room, NOV)["round"][0]
        each = 2 * costs.picture_cost("openai", 1) + costs.picture_cost("openai", 1.5)
        assert pictures["cost"] == pytest.approx(each, abs=1e-4)
        await ctx.rooms.shutdown()

    run(scenario())


def test_the_estimate_names_overrides_it_cant_price(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-guest")
        ctx.settings.update({"image_provider": "openai", "openai_image_size": "1024x1024", "xai_image_model": "grok-x"})
        estimate = costs.lobby_estimate(room, NOV)
        assert estimate["custom"] == [{"setting": "Picture size", "provider": "openai"}], (
            "only the settings of the AI services this game uses"
        )
        assert estimate["round"][0]["each"] == pytest.approx(costs.picture_cost("openai"), abs=1e-4), (
            "an override keeps the default's price"
        )
        ctx.settings.update({"openai_image_size": "2048x1536"})
        assert costs.lobby_estimate(room, NOV)["custom"] == [], "a saved value that is the default has its price"
        await ctx.rooms.shutdown()

    run(scenario())


def test_every_pictures_music_adds_to_the_cost(data_dir, run):
    """Eleven Music takes about 900 ElevenLabs credits a minute, and AI plans each picture's music first (in dollars): a
    retake gets new music too. The offline demo's tunes are free."""

    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Derek", "session-host")
        await room.add_human("Anya", "session-guest")
        await room.add_human("Sam", "session-sam")
        await room.update_options(host.id, {"music": True})
        demo = costs.lobby_estimate(room, NOV)
        assert demo["perGame"] == 0 and demo["creditsPerGame"] == 0, "the demo composes its own tunes"

        ctx.settings.update({"text_provider": "openai", "image_provider": "openai"})
        cost = costs.lobby_estimate(room, NOV)
        plan = costs.text_cost("openai", "music_prompt", 1, day=NOV)  # AI's plan sees the picture
        assert costs.music_credits(30) == 450, "half a minute at about 900 credits a minute"
        music = next(part for part in cost["round"] if part["key"] == "music")
        assert music == {"key": "music", "credits": 3 * 450, "provider": "elevenlabs", "count": 3, "seconds": 30}
        plans = next(part for part in cost["round"] if part["key"] == "musicPlans")
        assert plans == {"key": "musicPlans", "cost": pytest.approx(3 * plan, abs=1e-4), "provider": "openai", "count": 3}
        assert cost["perRound"] == pytest.approx(3 * (costs.picture_cost("openai") + plan), abs=1e-4), (
            "the music's credits aren't in the dollars"
        )
        assert cost["creditsPerRound"] == 3 * 450 and cost["creditsPerGame"] == config.DEFAULT_ROUNDS * 3 * 450
        assert cost["retake"] == pytest.approx(costs.picture_cost("openai") + plan, abs=1e-4)
        assert cost["retakeCredits"] == 450
        assert [part["key"] for part in cost["round"]] == ["pictures", "musicPlans", "music"]

        ctx.settings.update({"elevenlabs_music_seconds": 60, "elevenlabs_music_model": "music_v2"})
        longer = costs.lobby_estimate(room, NOV)
        assert next(part for part in longer["round"] if part["key"] == "music")["seconds"] == 60, "priced as set"
        assert {entry["provider"] for entry in longer["custom"]} == {"elevenlabs"}, "a model of one's own has no price"
        await ctx.rooms.shutdown()

    run(scenario())


def test_a_chatty_game_costs_more_than_a_quiet_one(data_dir, run):
    """The lobby's Chattiness changes how many lines the AI players write and how long a voice reads them, so the estimate
    follows it. Pictures, topics and votes are the same."""
    async def scenario():
        ctx = await make_context(data_dir)
        for name in ("Mira", "Iris"):
            await ctx.characters.create(name)
        await wait_for(lambda: all(c["status"] == "ready" for c in ctx.characters.list()), label="characters")
        room, host = await ctx.rooms.create("Derek", "session-host")
        for character in ctx.characters.list():
            await room.add_ai(host.id, character["id"], "contestant")
        ctx.settings.update({"text_provider": "google", "image_provider": "google"})
        estimates = {}
        for level in chatter.CHATTINESS:
            await room.update_options(host.id, {"chattiness": level, "voices": True})
            estimates[level] = costs.lobby_estimate(room, NOV)
        quiet, normal, chatty = (estimates[level] for level in chatter.CHATTINESS)
        for key in ("perGame", "creditsPerGame", "chatMessage", "chatMessageCredits"):
            assert quiet[key] < normal[key] < chatty[key], key
        parts = [{part["key"]: part for part in estimate["round"]} for estimate in (quiet, normal, chatty)]
        assert len({part["pictures"]["cost"] for part in parts}) == 1, "the pictures cost the same"
        assert parts[0]["voices"]["characters"] < parts[2]["voices"]["characters"] / 2, "fewer lines, and shorter ones"
        await ctx.rooms.shutdown()

    run(scenario())
