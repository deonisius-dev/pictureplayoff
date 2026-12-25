"""One sample of every AI text request the game makes, built and read by the game's own code (``ai.agents``).

The custom AI folder's reference requests come from these, answered by the demo AI (``folder.write_reference``), and
so does the thorough check (``checks.run``, ``--tasks``), which sends each one to the custom AI and reads its answer the
way a game does. ``tests/test_custom_ai.py`` checks that every task has one.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..ai import agents
from ..ai.chatter import Brief
from ..content import prompts
from ..providers.base import FRAME_REFERENCE, ImageInput, TextProvider, person_alt
from ..providers.demo_provider import render_portrait, render_poster

NAME = "Captain Biscuit"
SEED = f"{NAME}: a retired pirate who now runs a seaside bakery"
BACKGROUND = (
    "Captain Biscuit sailed the seven seas for forty years before trading his cutlass for a rolling pin. He runs a "
    "tiny bakery on the harbor, tells tall tales to every customer and still shouts \"Ahoy!\" when the oven timer "
    "rings. He loves bold colors, a good storm and anything with cinnamon."
)
PORTRAIT = "A weathered old pirate with a white beard dusted with flour, an eye patch, a baker's apron over a red coat."
ART_STYLE = "Bold storybook watercolor with salty blues and warm bread browns."
PERSONA = agents.Persona(name=NAME, seed=SEED, background=BACKGROUND, art_style=ART_STYLE, language="English")
OBSERVER = agents.Persona(
    name=NAME, seed=SEED, background=BACKGROUND, art_style=ART_STYLE, role="observer", language="English"
)
TOPIC = "A surprise at the bakery"
PICTURES = (
    ("sub-a", "A walrus in a tuxedo juggling croissants behind a bakery counter while customers cheer."),
    ("sub-b", "A tiny dragon toasting bagels with its breath for a queue of sleepy office workers at dawn."),
)
GAME = (
    f"Game: 3 rounds, now round 2. Topic: {TOPIC}. Players: Sam (person), Alex (person), {NAME} (AI player). "
    "Scores: Sam 1 round win, Alex 0, Captain Biscuit 0."
)
TRANSCRIPT = "Sam: Who painted the walrus?! That's genius.\nAlex: I bet it was the Captain."
LOUNGE = f"Here: Sam (the host) and {NAME}. Pictures made here: 1."
LOUNGE_TRANSCRIPT = "Sam: Captain, what do you think of the dragon picture?"
BRIEF = Brief(words=20, aim="answer", target="Sam", quote="Who painted the walrus?! That's genius.")


def picture(description: str) -> ImageInput:
    """A sample picture: a poster the demo AI paints, with its description as its words (``ImageInput.alt``)."""
    return ImageInput(render_poster(description, (640, 480), seed=description), "image/png", "sample.png",
                      alt=description)


def entries() -> list[tuple[str, ImageInput]]:
    return [(submission_id, picture(description)) for submission_id, description in PICTURES]


def photo(name: str, description: str) -> ImageInput:
    """A sample person's photo: a portrait the demo AI paints."""
    return ImageInput(render_portrait(name), "image/png", "photo.png", alt=person_alt(name, description))


def _video(text: TextProvider) -> Any:
    people = [prompts.VideoImages("the walrus", "a walrus in a tuxedo", [])]
    return agents.write_video(
        text, topic=TOPIC, scene=PICTURES[0][1], style="", people=people, images=[picture(PICTURES[0][1])],
        seconds=8, frames=(FRAME_REFERENCE,),
    )


SAMPLES: dict[str, Callable[[TextProvider], Any]] = {
    "profile": lambda text: agents.build_profile(text, SEED, "contestant", "English"),
    "character_edit": lambda text: agents.edit_profile(
        text, SEED, {"description": "a retired pirate who now runs a seaside bakery", "background": BACKGROUND,
                     "portrait": PORTRAIT, "art_style": ART_STYLE},
        "Make him much grumpier about seagulls.",
    ),
    "character_summary": lambda text: agents.write_summary(text, SEED, BACKGROUND),
    "art_style": lambda text: agents.build_art_style(text, "Harbor linocut", "bold carved lines, two inks"),
    "voice_prompt": lambda text: agents.write_voice(text, NAME, BACKGROUND, PORTRAIT),
    "topic": lambda text: agents.choose_topic(text, PERSONA, ["A rainy picnic"]),
    "deck_topics": lambda text: agents.write_deck_topics(
        text, "Things that go wrong at weddings", "Weddings", count=10, language="English"
    ),
    "scene": lambda text: agents.write_scene(
        text, PERSONA, TOPIC, ["A cat steering a pirate ship through a storm"], frame=prompts.SCENE_FRAMES[1],
        mood=prompts.HUMOROUS,
    ),
    "vote": lambda text: agents.judge(text, PERSONA, TOPIC, entries(), []),
    "observe": lambda text: agents.judge(text, OBSERVER, TOPIC, entries(), [], observer=True),
    "chat": lambda text: agents.chat_turn(text, PERSONA, GAME, TRANSCRIPT, BRIEF),
    "greeting": lambda text: agents.greet(text, PERSONA, GAME, "", Brief(words=15, aim="hello")),
    "recap": lambda text: agents.recap_round(
        text, PERSONA, GAME, "Round 1: Sam's flying teapot won with 2 votes.", "", Brief(words=20, aim="recap_open")
    ),
    "final": lambda text: agents.react_to_final(
        text, PERSONA, GAME, "Sam is the champion with 2 round wins.", "", Brief(words=20, aim="final")
    ),
    "chime_in": lambda text: agents.chime_in(text, PERSONA, GAME, "topic", "", Brief(words=15, aim="topic")),
    "memory": lambda text: agents.write_diary(
        text, PERSONA, "Sam won the game. Your walrus picture got 1 vote. Alex laughed at your seagull joke."
    ),
    "music_prompt": lambda text: agents.write_music(
        text, TOPIC, PICTURES[0][1], "", [], "English", 30, picture(PICTURES[0][1])
    ),
    "safe_rewrite": lambda text: agents.safer_description(text, "A pirate in a tiny swimsuit sunbathing on the oven."),
    "video_prompt": _video,
    "lounge_hello": lambda text: agents.lounge_hello(text, PERSONA, LOUNGE, "", brief=Brief(words=15, aim="lounge_hello")),
    "lounge_chat": lambda text: agents.lounge_reply(
        text, PERSONA, LOUNGE, LOUNGE_TRANSCRIPT, Brief(words=20, aim="answer", target="Sam", quote=LOUNGE_TRANSCRIPT)
    ),
    "lounge_picture": lambda text: agents.lounge_react(
        text, PERSONA, LOUNGE, f"Picture 1: Sam created it: {PICTURES[1][1]}", LOUNGE_TRANSCRIPT,
        [picture(PICTURES[1][1])], Brief(words=20, aim="lounge_picture"),
    ),
    "lounge_style": lambda text: agents.lounge_style(
        text, PERSONA, LOUNGE, "Name: Harbor linocut\nCreated by Sam\nDescription:\nBold carved lines in two inks.",
        LOUNGE_TRANSCRIPT, [picture("A lighthouse in a storm, as a two-ink linocut")], 1,
        Brief(words=20, aim="lounge_style"),
    ),
    "lounge_idle": lambda text: agents.lounge_idle(
        text, PERSONA, LOUNGE, LOUNGE_TRANSCRIPT, Brief(words=15, aim="lounge_room")
    ),
    "lounge_scene": lambda text: agents.write_lounge_scene(
        text, PERSONA, "Sam", "Paint all of us having a picnic on your ship", ["Sam"], [], "", [NAME], []
    ),
    "lounge_diary": lambda text: agents.write_lounge_diary(
        text, PERSONA, "Sam asked you to paint a picnic on your ship, and loved it."
    ),
}
