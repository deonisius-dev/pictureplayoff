"""The custom AI contract, version 1: what PicturePlayoff hands a custom AI and what it takes back.

A host connects their own AI with a folder of its own (``custom_ai.folder``): its ``adapter.py`` has functions for the
jobs it does, which the game calls with a request from here and a ``Context``. Text and pictures are needed to play;
voices, music and videos are optional, and off in a game when the custom AI doesn't do them:

- ``write(request: TextRequest, ctx) -> str``: AI text (characters, topics, picture ideas, votes, chat).
- ``paint(request: PictureRequest, ctx) -> bytes``: every picture and AI portrait, as PNG, JPEG or WebP.
- Voices: ``design_voice(request: VoiceDesign, ctx) -> str`` (a voice id), ``speak(request: Speech, ctx) -> bytes``
  (MP3, WAV or M4A), and optionally ``clone_voice(request: VoiceSample, ctx) -> str`` and
  ``delete_voice(request: Voice, ctx) -> bool``.
- ``compose(request: MusicRequest, ctx) -> bytes``: a picture's music (MP3, WAV or M4A).
- ``film(request: VideoRequest, ctx) -> bytes``: a winner video (MP4).

An optional ``ready(ctx) -> str`` says whether the adapter's servers answer: "" when they do, else what isn't running.

Adapters import these names from ``pictureplayoff.custom_ai``. This module is public, so it only ever grows: a new field
gets a default and goes last, and nothing is renamed or removed (``tests/test_custom_ai.py`` freezes it). A change an
old adapter couldn't take gets a new ``CONTRACT`` number, and adapters made for the old one keep loading.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CONTRACT = 1  # the contract this version of PicturePlayoff writes its folders for
SUPPORTED_CONTRACTS = (1,)  # the contracts it loads

# The jobs, as custom_ai.json names them. Text and pictures are needed to play; the rest are optional.
TEXT = "text"
PICTURES = "pictures"
VOICES = "voices"
MUSIC = "music"
VIDEOS = "videos"
JOBS = (TEXT, PICTURES, VOICES, MUSIC, VIDEOS)
REQUIRED_JOBS = (TEXT, PICTURES)
LATER_JOBS: tuple[str, ...] = ()  # jobs a folder may list that this version ignores: none any more

# What a picture request is for (``PictureRequest.kind``).
SCENE = "scene"  # a game picture: 4:3
PORTRAIT = "portrait"  # an AI character's portrait: square

# Where the winning picture sits in its video (``VideoRequest.frame``).
START = "start"  # the video opens on it and shows what happens next
END = "end"  # the video builds up to it and lands on it
REFERENCE = "reference"  # the video tells its moment anew, in its world and look

# What stands in the way, when a ``Failed`` knows (``Failed.problem``): the host's Home page says "Needs attention"
# until a request works again.
WRONG_KEY = "wrong_key"  # the service doesn't know the key
NO_BALANCE = "no_balance"  # the money or credits paid in are used up
NO_ACCESS = "no_access"  # the key may not use this model or feature
UNREACHABLE = "unreachable"  # nothing answers: the server isn't running, or the address is wrong
PROBLEMS = (WRONG_KEY, NO_BALANCE, NO_ACCESS, UNREACHABLE)


@dataclass(frozen=True)
class Image:
    """A picture handed to the adapter: a round's picture for an AI judge, a person's photo for a picture."""

    data: bytes
    mime_type: str = "image/jpeg"
    label: str = ""  # what the request calls it ("image_file=image_2", "input image 1"), right before it
    alt: str = ""  # the picture in words, for a model that can't see pictures


@dataclass(frozen=True)
class TextRequest:
    """One request for AI text. ``prompt`` and ``system`` already have the folder's prompt files applied
    (``prompts/<task>.md``); ``game_prompt`` and ``game_system`` are the game's own, before them."""

    task: str  # what it's for: "scene", "vote", "chat"… (reference/tasks.md lists them all)
    prompt: str
    system: str = ""  # instructions that go before the prompt ("" for most tasks)
    images: tuple[Image, ...] = ()  # pictures to look at, each right after its label (never for a blind model)
    json: bool = False  # the game reads the answer as one JSON object
    schema: dict[str, Any] | None = None  # that object's JSON Schema (every key required, no other keys)
    inputs: dict[str, str] = field(default_factory=dict)  # the values the prompt was built from, by name
    temperature: float | None = None  # the game's suggestion; None: the model's own default
    game_prompt: str = ""
    game_system: str = ""


@dataclass(frozen=True)
class PictureRequest:
    """One picture to paint: a game picture or an AI character's portrait."""

    kind: str  # SCENE or PORTRAIT
    prompt: str  # what to paint (the folder's prompts/picture.md or prompts/portrait.md applied)
    style: str = ""  # the art style to paint it in; "" when the prompt has it already
    references: tuple[Image, ...] = ()  # people's photos, then a style's example pictures: "input image 1", 2…
    shape: str = "4:3"  # "4:3" for scenes, "1:1" for portraits
    game_prompt: str = ""  # the game's own prompt, before the prompt file


@dataclass(frozen=True)
class VoiceDesign:
    """A new voice for an AI character (``design_voice``), from the voice the game's text AI imagined for them. Return
    an id that ``speak`` understands: a service's voice id, or the name of one of your model's own voices."""

    name: str  # the character's name, to name the voice by in an account
    description: str  # the voice in words: age, gender, accent, pace, character ("a gravelly old sea captain…")
    sample_text: str = ""  # a line for them to say, for a service that designs a voice from a sample
    language: str = ""  # the language they speak, in English: "English", "Russian"…


@dataclass(frozen=True)
class VoiceSample:
    """A recording of someone speaking, to copy their voice from (``clone_voice``)."""

    name: str
    audio: bytes
    filename: str = "recording.mp3"  # says the recording's kind: .mp3, .wav, .m4a, .webm…


@dataclass(frozen=True)
class Speech:
    """A line for an AI character to say (``speak``)."""

    voice_id: str  # what design_voice or clone_voice returned
    text: str  # with audio tags ([laughs], [whispers]) only when custom_ai.json says "audio_tags": true
    language: str = ""  # the line's language, in English: "English", "Russian"…


@dataclass(frozen=True)
class Voice:
    """A voice the adapter made, to delete (``delete_voice``) when its character is deleted or gets a new one."""

    voice_id: str
    name: str = ""


@dataclass(frozen=True)
class MusicPart:
    """One part of a picture's music, in order: it may start sparse, change its color halfway, build to its ending."""

    name: str  # "intro", "theme", "ending"…
    seconds: float  # as planned: fit the parts to the request's length
    styles: tuple[str, ...] = ()  # what changes in this part ("strings swell")
    voices: str = ""  # soft wordless voices in it: "ooh", "aah" or "mm" ("" for none). The music never has words.


@dataclass(frozen=True)
class MusicRequest:
    """A picture's music, as the game's text AI planned it (``compose``). Instrumental, and in English but for its
    title."""

    prompt: str  # the whole piece in one sentence, for a model that takes one prompt
    seconds: int  # how long it must be
    title: str = ""
    tone: str = ""  # its mood in one word: magical, everyday, spooky…
    styles: tuple[str, ...] = ()  # genre, era, mood, tempo, key, instruments and recording, as short phrases
    avoid: tuple[str, ...] = ()  # what it must not have
    parts: tuple[MusicPart, ...] = ()


@dataclass(frozen=True)
class VideoPerson:
    """Someone in the winning picture. Their photos follow the picture in the request: images 2, 3…"""

    name: str
    description: str
    photos: tuple[Image, ...] = ()
    portrait: bool = False  # an AI character's portrait, not photos of a real person


@dataclass(frozen=True)
class VideoRequest:
    """A winner video (``film``). The prompt calls the winning picture "image 1" and the people's photos "image 2",
    "image 3"…, and never names anyone."""

    prompt: str  # what happens, beat by beat, in English
    picture: Image  # the winning picture (4:3)
    frame: str = START  # START, END or REFERENCE
    people: tuple[VideoPerson, ...] = ()
    seconds: int = 8  # how long it should be (custom_ai.json: videos.seconds)


class CustomAIError(Exception):
    """What an adapter raises when a request can't be done. Its message is shown to the host, so say what happened
    and what to do: "ComfyUI has no model called flux1-dev. Download it, or change model in custom_ai.json."."""


class Busy(CustomAIError):
    """Try again later: rate limits, a busy server, a timeout."""

    def __init__(self, message: str = "", retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class Refused(CustomAIError):
    """A safety filter said no. ``stage``: "input" when it refused the prompt, "output" when it refused what was made
    ("" when it doesn't say); ``categories``: why, in the service's own words."""

    def __init__(self, message: str = "", stage: str = "", categories: Sequence[str] = ()):
        super().__init__(message)
        self.stage = stage
        self.categories = tuple(categories)


class UnknownVoice(CustomAIError):
    """``speak`` raises it when it doesn't know the voice id any more (deleted in the service's account, or a model
    without that voice): the game designs a new voice for the character."""


class Failed(CustomAIError):
    """Anything else. ``problem`` (one of ``PROBLEMS``) when the host must fix something at the service first."""

    def __init__(self, message: str = "", problem: str = ""):
        super().__init__(message)
        self.problem = problem if problem in PROBLEMS else ""


class Context:
    """What the adapter's functions get besides their request."""

    def __init__(
        self,
        *,
        folder: Path,
        secrets: dict[str, str],
        options: dict[str, Any],
        timeout: float,
        log: logging.Logger,
        writer: Callable[..., str] | None = None,
    ):
        self.folder = folder  # the custom AI folder
        self.timeout = timeout  # how long the game waits for this call, in seconds: give every request a timeout
        self.log = log  # lines go to PicturePlayoff's log
        self._secrets = secrets
        self._options = options
        self._writer = writer

    def secret(self, name: str) -> str:
        """A key listed in custom_ai.json's "secrets", as the host typed it in Settings ("" until they do)."""
        return self._secrets.get(name, "")

    def option(self, name: str, default: Any = None) -> Any:
        """A value from custom_ai.json's "options"."""
        return self._options.get(name, default)

    def write(self, prompt: str, *, system: str = "", json: bool = False) -> str:
        """Ask the custom AI's own text job (``write``), for example to shorten a picture prompt for a model that
        reads only 77 tokens. Not inside ``write`` itself: call your model directly there."""
        if self._writer is None:
            raise Failed("ctx.write() can't be used inside write(): call your text model directly.")
        return self._writer(prompt, system=system, json=json)
