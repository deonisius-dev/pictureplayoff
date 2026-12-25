"""Every AI text request the game makes, by its task name: what it's for, the prompt builders its request comes from,
the JSON object the game reads from the answer, and whether it may attach pictures.

A custom AI gets this with each request (``TextRequest.schema``), and its prompt files can use a task's inputs: the
parameters of its builders, by name (``inputs_of``), with the values the game built the prompt from
(``call_inputs``, which ``ai.agents`` passes to every request). A new AI request needs its task here:
``tests/test_custom_ai.py`` checks that every task the demo AI answers is listed.
"""

from __future__ import annotations

import dataclasses
import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..content import prompts

STR: dict[str, Any] = {"type": "string"}


def _list(items: dict[str, Any] = STR) -> dict[str, Any]:
    return {"type": "array", "items": items}


def _object(**properties: dict[str, Any]) -> dict[str, Any]:
    """A strict JSON Schema object: every key required and no others, as strict structured outputs want (Venice,
    OpenAI-style ``json_schema`` with ``strict``). The game still reads answers leniently."""
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


MESSAGE = _object(message=STR)
LOUNGE_MESSAGE = _object(message=STR, paint=STR, music={"type": "boolean"})
BALLOT = _object(thought_process=STR, feedback=STR, image_file=STR, submission_id=STR)
DIARY = _object(memory=STR)
MUSIC = _object(
    scene=STR,
    title=STR,
    tone=STR,
    styles=_list(),
    avoid=_list(),
    sections=_list(_object(name=STR, seconds={"type": "number"}, styles=_list(), voices=STR)),
    prompt=STR,
)


@dataclass(frozen=True)
class Task:
    name: str
    about: str  # what the game asks for, in one sentence
    builders: tuple[Callable[..., str], ...]  # its prompt builders, the system prompt's first when it has one
    answer: dict[str, Any] | None  # the JSON object the game reads; None: plain text
    pictures: bool = False  # whether its requests may attach pictures

    @property
    def json(self) -> bool:
        return self.answer is not None


CHAT_SYSTEM = prompts.ai_chat_system_prompt
LOUNGE_SYSTEM = prompts.ai_lounge_system_prompt

TASKS: dict[str, Task] = {task.name: task for task in (
    Task("profile", "A new AI character's background, portrait description and favorite art style.",
         (prompts.ai_background_prompt,), _object(background=STR, portrait=STR, art_style=STR)),
    Task("character_edit", "An AI character's profile rewritten with a change its maker asked for.",
         (prompts.ai_character_edit_prompt,), _object(description=STR, background=STR, portrait=STR, art_style=STR)),
    Task("character_summary", "An AI character summed up in one sentence, for the lists of characters.",
         (prompts.ai_character_summary_prompt,), _object(summary=STR)),
    Task("art_style", "A new art style: the picture model's instructions, a description and a sample scene.",
         (prompts.custom_art_style_prompt,), _object(prompt=STR, artStyleDescription=STR, exampleImagePrompt=STR)),
    Task("voice_prompt", "How an AI character sounds: a voice description, and its language and accents.",
         (prompts.ai_voice_prompt,),
         _object(gender=STR, age=STR, language=STR, accent=STR, foreign_accent=STR, voice_prompt=STR)),
    Task("topic", "The topic an AI player picks for a round: a few words, plain text.", (prompts.ai_topic_prompt,), None),
    Task("deck_topics", "Topics for a topic deck, from what someone asked for.",
         (prompts.topic_deck_prompt,), _object(topics=_list())),
    Task("scene", "An AI player's picture for the round: the picture model's description, and why it painted that.",
         (prompts.ai_image_prompt,), _object(prompt=STR, why=STR)),
    Task("vote", "An AI player's vote: it looks at the pictures, picks one and says why.",
         (prompts.ai_vote_prompt,), BALLOT, pictures=True),
    Task("observe", "The commentator's pick: the picture it would have voted for, and why.",
         (prompts.ai_observer_commentary_prompt,), BALLOT, pictures=True),
    Task("chat", "An AI player's line in a game's chat, answering what was said.",
         (CHAT_SYSTEM, prompts.ai_chat_user_prompt), MESSAGE),
    Task("greeting", "An AI player says hello as the game starts.", (CHAT_SYSTEM, prompts.ai_greeting_user_prompt), MESSAGE),
    Task("recap", "An AI player talks about how the last round went.", (CHAT_SYSTEM, prompts.ai_round_recap_user_prompt),
         MESSAGE),
    Task("final", "An AI player reacts to the champion's crowning.", (CHAT_SYSTEM, prompts.ai_final_user_prompt), MESSAGE),
    Task("chime_in", "An AI player chimes in at a moment of the game.", (CHAT_SYSTEM, prompts.ai_chime_in_user_prompt),
         MESSAGE),
    Task("memory", "An AI character's diary of a game that's over, which it remembers in later games.",
         (prompts.ai_diary_prompt,), DIARY),
    Task("music_prompt", "The plan of a picture's music (when music is on).", (prompts.music_prompt,), MUSIC,
         pictures=True),
    Task("safe_rewrite", "A refused picture description said again in harmless words, plain text.",
         (prompts.safe_rewrite_prompt,), None),
    Task("video_prompt", "The plan of a winner video (when videos are on).", (prompts.video_prompt,),
         _object(idea=STR, frame=STR, story=STR, prompt=STR), pictures=True),
    Task("lounge_hello", "An AI character says hello in the Lounge.",
         (LOUNGE_SYSTEM, prompts.ai_lounge_greeting_user_prompt), LOUNGE_MESSAGE),
    Task("lounge_chat", "An AI character's line in the Lounge, and whether it agreed to paint or make music.",
         (LOUNGE_SYSTEM, prompts.ai_lounge_chat_user_prompt), LOUNGE_MESSAGE),
    Task("lounge_picture", "An AI character reacts to pictures just made in the Lounge.",
         (LOUNGE_SYSTEM, prompts.ai_lounge_picture_user_prompt), LOUNGE_MESSAGE, pictures=True),
    Task("lounge_style", "An AI character reacts to an art style just created in the Lounge.",
         (LOUNGE_SYSTEM, prompts.ai_lounge_style_user_prompt), LOUNGE_MESSAGE, pictures=True),
    Task("lounge_idle", "An AI character says something when the Lounge has gone quiet.",
         (LOUNGE_SYSTEM, prompts.ai_lounge_idle_user_prompt), LOUNGE_MESSAGE),
    Task("lounge_scene", "The picture an AI character paints for the host in the Lounge.",
         (prompts.ai_lounge_scene_prompt,), _object(prompt=STR, why=STR, style=STR, people_references=_list())),
    Task("lounge_diary", "An AI character's diary of a Lounge get-together that's over.",
         (prompts.ai_lounge_diary_prompt,), DIARY),
)}


def inputs_of(task: str) -> list[str]:
    """The names a task's prompt files can use: its builders' parameters, in order, each once."""
    spec = TASKS.get(task)
    names: list[str] = []
    for builder in spec.builders if spec else ():
        for name in inspect.signature(builder).parameters:
            if name not in names:
                names.append(name)
    return names


def as_text(value: Any) -> str:
    """An input's value as a prompt file gets it."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, str):
        return value
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return ", ".join(f"{key}: {as_text(item)}" for key, item in dataclasses.asdict(value).items())
    if isinstance(value, tuple) and hasattr(value, "_fields"):  # a NamedTuple, such as prompts.VideoImages
        return ", ".join(f"{key}: {as_text(item)}" for key, item in zip(value._fields, value, strict=True))
    if isinstance(value, (list, tuple, set, frozenset)):
        return "\n".join(as_text(item) for item in value)
    return str(value)


def call_inputs(builder: Callable[..., str], *args: Any, **kwargs: Any) -> dict[str, str]:
    """A builder's arguments by its parameters' names, as text, defaults included."""
    bound = inspect.signature(builder).bind(*args, **kwargs)
    bound.apply_defaults()
    return {name: as_text(value) for name, value in bound.arguments.items()}
