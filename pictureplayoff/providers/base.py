"""Provider interfaces shared by OpenAI, Google, ElevenLabs and the offline demo.

Providers are synchronous on purpose: the game engine runs them in worker
threads with ``asyncio.to_thread`` so slow HTTP calls never block the server.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# What stands between a key and the game, in one word the screens turn into a plain sentence and the button that fixes
# it (``ProviderError.problem``, ``KeyCheck.problem``; the sentences are in ``providers/problems.py``). The companies'
# replies differ; each provider reads its own into these.
WRONG_KEY = "wrong_key"  # the company doesn't know the key: cut short, mistyped, deleted or turned off there
NO_PAYMENT = "no_payment"  # the account can't pay for this yet (Google: no billing; ElevenLabs: the free plan)
NO_BALANCE = "no_balance"  # the money paid in advance (or the plan's credits) is used up
SPEND_LIMIT = "spend_limit"  # a spending limit the person set is reached
VERIFY_IDENTITY = "verify_identity"  # OpenAI wants an ID check (organization verification) before painting
VERIFY_PHONE = "verify_phone"  # Google wants a free project's phone checked; paid projects skip it
NOT_IN_COUNTRY = "not_in_country"  # the company doesn't serve where this computer is
NO_ACCESS = "no_access"  # the key may not use what the game needs (a restricted key, a model it can't use)
BUSY = "busy"  # the company is busy or rate-limiting: it passes
UNREACHABLE = "unreachable"  # no answer at all: this computer's internet, or the company is down
PROBLEMS = (
    WRONG_KEY, NO_PAYMENT, NO_BALANCE, SPEND_LIMIT, VERIFY_IDENTITY, VERIFY_PHONE, NOT_IN_COUNTRY, NO_ACCESS, BUSY,
    UNREACHABLE,
)
# The problems that stop every request until the person fixes something at the company: Home and the host's game
# screen show them ("Needs attention"). Busy and unreachable pass by themselves.
STANDING_PROBLEMS = (WRONG_KEY, NO_PAYMENT, NO_BALANCE, SPEND_LIMIT, VERIFY_IDENTITY, VERIFY_PHONE, NOT_IN_COUNTRY, NO_ACCESS)


class ProviderError(RuntimeError):
    """A provider call failed. ``str(error)`` is safe to show to players. ``problem`` is one of ``PROBLEMS`` when the
    provider knows what stands in the way (the key, the payment, the country…), else ""."""

    problem = ""

    def __init__(self, message: str = "", *, problem: str = ""):
        super().__init__(message)
        if problem:
            self.problem = problem


class ProviderNotConfigured(ProviderError):
    """The provider has no API key (or a required package is missing)."""


class TransientProviderError(ProviderError):
    """A temporary failure (timeout, rate limit, 5xx) that may succeed on retry."""

    def __init__(self, message: str, retry_after: float | None = None, *, problem: str = BUSY):
        super().__init__(message, problem=problem)
        self.retry_after = retry_after


class KeyCheck(tuple):
    """What a key check found: unpacks like ``(ok, message)``, and says what stands in the way in ``problem`` (one of
    ``PROBLEMS``, or "" when it works or the provider can't tell)."""

    problem: str

    def __new__(cls, ok: bool, message: str, problem: str = "") -> KeyCheck:
        check = super().__new__(cls, (ok, message))
        check.problem = "" if ok else problem
        return check

    @property
    def ok(self) -> bool:
        return bool(self[0])

    @property
    def message(self) -> str:
        return self[1]


class VoiceNotFound(ProviderError):
    """The voice isn't in the voice account (any more): deleted there, or the key is another account's."""


# Where a provider's safety system stopped a request (``ContentBlocked.stage``).
BLOCKED_INPUT = "input"  # the prompt (or its images): refused before anything was made, so quickly
BLOCKED_OUTPUT = "output"  # what was made from it: the whole picture was painted, then thrown away
# Why a request was refused (``ContentBlocked.categories``), when it's for showing or naming real people: a video's next
# try then goes without their photos (game.videos.ask_again).
REAL_PEOPLE = "real people"


class ContentBlocked(ProviderError):
    """The provider's safety system refused a request. ``stage`` says what it refused (``BLOCKED_INPUT`` or
    ``BLOCKED_OUTPUT``, "" when the provider doesn't say), and ``categories`` why, in the provider's own words
    ("sexual", "prohibited content"), when it says."""

    def __init__(self, message: str, *, stage: str = "", categories: Sequence[str] = ()):
        super().__init__(message)
        self.stage = stage if stage in (BLOCKED_INPUT, BLOCKED_OUTPUT) else ""
        self.categories = tuple(dict.fromkeys(str(item).strip() for item in categories if str(item).strip()))


class NoPicture(ProviderError):
    """The picture model stopped without a picture and without saying why (Gemini's ``IMAGE_OTHER`` and ``NO_IMAGE``,
    often with words saying "Here is the picture…"). In tests (2026-12-04) it came for revealing outfits, and a picture
    asked to be safe for work came through, so the game tries again as after a refusal (``game.pictures.paint``)."""


SAFETY_KEYWORDS = ("safety", "blocked", "moderation", "policy", "nsfw", "inappropriate", "harmful")


def is_safety_error(message: str) -> bool:
    lowered = (message or "").lower()
    return any(keyword in lowered for keyword in SAFETY_KEYWORDS)


# An AI character's chat lines, in a game and in the Lounge (the chat's director, ai/chatter.py, plans them): short and
# frequent. OpenAI adds its voice add-on to them, and Gemini thinks at "low" for them (Google's advice for real-time chat).
CHAT_LINE_TASKS = frozenset(
    {
        "chat", "greeting", "recap", "final", "chime_in",
        "lounge_hello", "lounge_chat", "lounge_picture", "lounge_style", "lounge_idle",
    }
)

# The Settings page "Test" button sends one tiny, real request: a text model writes one word.
# That proves more than listing models: the key works, the account has credit, the model exists.
KEY_TEST_PROMPT = "Reply with one word: Ready"
KEY_TEST_MAX_TOKENS = 512  # reasoning models count their thinking in this limit too
KEY_TEST_TIMEOUT_SECONDS = 60


def short_answer(text: str, limit: int = 40) -> str:
    """The first line of a test answer, short enough to quote in one sentence."""
    lines = (text or "").strip().splitlines()
    line = " ".join(lines[0].split()) if lines else ""
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


@dataclass
class ImageInput:
    """An image passed to a model: a picture to judge or a people reference photo. A text model gets its ``label``
    right before it, so a request with several images can say which is which (an AI judge's ballot names each picture
    ``image_file=image_2``: left to count them, the judges mixed up pictures); without one, the image comes alone.
    ``alt`` is the image in words (a picture's description, a person's): a custom AI whose text model can't see
    pictures gets it instead of the image (``custom_ai.providers``)."""

    data: bytes
    mime_type: str = "image/jpeg"
    filename: str = "image.jpg"
    label: str = ""
    alt: str = ""

    @classmethod
    def from_path(cls, path: Path, alt: str = "") -> ImageInput:
        suffix = path.suffix.lower()
        mime = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".gif": "image/gif",
        }.get(suffix, "image/jpeg")
        return cls(data=path.read_bytes(), mime_type=mime, filename=path.name, alt=alt)


def person_alt(name: str, description: str = "") -> str:
    """Someone's photo (or an AI player's portrait) in words, for ``ImageInput.alt``: their name and description."""
    name = " ".join((name or "").split())
    description = " ".join((description or "").split())
    return f"{name}: {description}" if description else name


class TextProvider(ABC):
    id = "text"
    label = "Text"

    @abstractmethod
    def generate(
        self,
        prompt: str,
        *,
        images: list[ImageInput] | None = None,
        system: str | None = None,
        json_mode: bool = False,
        temperature: float | None = None,
        task: str = "",
        inputs: Mapping[str, str] | None = None,
    ) -> str:
        """Return the model's text. ``task`` names the request for logging and the demo provider. ``inputs`` are the
        values its prompt was built from, by name (``custom_ai.tasks.call_inputs``): only a custom AI's prompt files
        use them."""


class ImageProvider(ABC):
    id = "image"
    label = "Images"

    @abstractmethod
    def generate_scene(
        self,
        prompt: str,
        *,
        references: list[ImageInput] | None = None,
        system_instruction: str | None = None,
        user_tag: str | None = None,
    ) -> bytes:
        """Return encoded image bytes (PNG or JPEG) for a game picture."""

    @abstractmethod
    def generate_portrait(self, prompt: str) -> bytes:
        """Return encoded image bytes for a square character portrait."""

    @property
    def max_references(self) -> int:
        """How many images one picture may attach: the people's photos and a style's reference pictures."""
        return 16

    @property
    def max_people(self) -> int:
        """How many people one picture can have: one photo each fills every image the model takes. Before that,
        ``game.pictures.fit_images`` leaves out a style's reference pictures."""
        return self.max_references


# Where the winning picture sits in its video (``VideoIdea.frame``, ``VideoRequest.frame``): the clip opens on it and
# shows what happens next, builds up to it and lands on it, or tells its moment anew in its world and look. AI's plan
# always makes it a reference (``game.videos.PLAN_FRAMES``); only the original way (``game.videos.fallback``) opens
# on it.
FRAME_START = "start"
FRAME_END = "end"
FRAME_REFERENCE = "reference"


@dataclass
class VideoIdea:
    """A winner video as AI planned it (``ai.agents.write_video``), from the winning picture, its description and
    the people in it. Everything is in English: video models read English best."""

    frame: str  # where the winning picture sits in the clip: FRAME_START, FRAME_END or FRAME_REFERENCE
    prompt: str  # what happens, beat by beat: "the woman in red (image 2)", never a name (game.videos.unnamed)
    idea: str = ""  # what the picture's maker wanted everyone to see, as AI saw it
    story: str = ""  # the clip in one sentence, from its first moment to its last

    def as_dict(self) -> dict[str, Any]:
        return {"frame": self.frame, "idea": self.idea, "story": self.story, "prompt": self.prompt}


@dataclass
class VideoPerson:
    """Someone in the winning picture, for the video: their photos (from People; an AI player's portrait) are
    images 2, 3… of the request, in the order of ``VideoRequest.people``."""

    name: str
    description: str
    photos: list[ImageInput]
    portrait: bool = False  # an AI character's portrait, not photos of a real person


@dataclass
class VideoRequest:
    """Everything the video model gets for one winner video: image 1 is the winning picture, used as ``frame``
    says; the people's photos follow it, in order; ``prompt`` names them all (``prompts.winner_video_prompt``)."""

    prompt: str
    picture: ImageInput
    frame: str = FRAME_START
    people: list[VideoPerson] = field(default_factory=list)

    @property
    def references(self) -> list[ImageInput]:
        """The people's photos, images 2, 3… of the request."""
        return [photo for person in self.people for photo in person.photos]


class VideoProvider(ABC):
    id = "video"
    label = "Video"

    def max_references(self) -> int:
        """How many photos of the people in the picture one video may attach besides the picture itself (0: the
        people come from the picture alone)."""
        return 0

    def max_people(self) -> int:
        """How many people's photos may come along: a model may keep only so many likenesses apart. A picture with more
        people than that gets none of their photos (``photos_for``)."""
        return self.max_references()

    def photos_for(self, people: float) -> float:
        """How many people's photos one video sends for a picture with ``people`` in it (one each): all of them when
        the model keeps that many apart, else none, and the picture alone shows them (``game.videos.fit_people``)."""
        return people if people <= min(self.max_people(), self.max_references()) else 0

    def seconds(self) -> int:
        """How long its videos are (its length in Settings): AI plans the story to fill them."""
        return 8

    @abstractmethod
    def generate_video(self, request: VideoRequest) -> bytes:
        """Make the winner video. Returns MP4 bytes."""


# "image 1", "Images 2 and 3", "images 2, 3 and 4": how the game's video prompts name the images of a request.
IMAGE_MENTION = re.compile(r"\b([Ii]mages?) (\d+(?:(?:, | and )\d+)*)\b")


def rename_images(text: str, render: Callable[[list[int], bool], str | None]) -> str:
    """The game's video prompts call the images of a request "image 1" (the winning picture), "images 2 and 3"…;
    each video model has its own way of naming them. ``render(numbers, plural)`` gives the words for one mention
    (None: leave it as it is), capitalized here when the mention was ("Image 1 shows…")."""

    def rename(match: re.Match[str]) -> str:
        words = render([int(number) for number in re.findall(r"\d+", match.group(2))], match.group(1).lower() == "images")
        if not words:
            return match.group(0)
        return words[0].upper() + words[1:] if match.group(1)[0] == "I" else words

    return IMAGE_MENTION.sub(rename, text)


def join_words(words: list[str]) -> str:
    """"a", "a and b", "a, b and c"."""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


# The line a character's new voice says first (its sample on the AI characters page), in the screens' languages.
SAMPLE_LINES = {
    "English": "Hi, {name} here. Let's see whose picture takes the crown tonight.",
    "Russian": "Привет, это {name}. Посмотрим, чья картина сегодня победит.",
    "French": "Salut, c'est {name}. Voyons quelle image décrochera la couronne ce soir.",
    "German": "Hallo, hier ist {name}. Mal sehen, wessen Bild heute Abend die Krone holt.",
    "Spanish": "Hola, soy {name}. Veamos qué imagen se lleva la corona esta noche.",
    "Chinese": "你好，我是{name}。看看今晚谁的画能夺冠吧！",
}


def sample_line(language: str, name: str) -> tuple[str, str]:
    """``(language, line)``: the sample line in ``language`` (in English, "French"), or in English when the game has
    none in it."""
    language = language if language in SAMPLE_LINES else "English"
    return language, SAMPLE_LINES[language].replace("{name}", name)


class VoiceProvider(ABC):
    id = "voice"
    label = "Voice"
    audio_suffix = ".mp3"  # the kind of audio ``speak`` returns, as a file name ends
    # Whether ``speak`` acts out audio tags ([laughs], [strong German accent]): then AI players write the lines it
    # reads aloud with them (see ai.audio_tags).
    audio_tags = False

    @abstractmethod
    def create_voice(self, description: str, name: str) -> str:
        """Design a reusable voice from a text description; return its id."""

    def clone_voice(self, audio: bytes, filename: str, name: str) -> str:
        """A reusable voice cloned from a recording of someone speaking (``filename`` says its kind, such as
        ``recording.mp3``); return its id. The clone has the recording's own accent."""
        raise ProviderError("This voice service can't clone voices.")

    def can_clone(self) -> bool:
        """Whether ``clone_voice`` works with this service."""
        return type(self).clone_voice is not VoiceProvider.clone_voice

    @abstractmethod
    def speak(self, voice_id: str, text: str) -> bytes:
        """Return the audio of ``text`` read by ``voice_id`` (``audio_suffix`` says which kind). Raises
        ``VoiceNotFound`` when that voice isn't in the account any more."""

    @abstractmethod
    def delete_voice(self, voice_id: str) -> bool:
        """Remove a voice created by PicturePlayoff. False when it wasn't there (any more)."""

    def voice_exists(self, voice_id: str) -> bool | None:
        """Whether the voice is still in the account, without making any audio. None: that can't be told now."""
        return None

    def voice_slots(self) -> tuple[int, int] | None:
        """How full the account is: (voices it has now, voices its plan keeps). None: it can't be told now, or
        there's no limit."""
        return None


@dataclass
class MusicSection:
    """One part of a picture's music, in order: it may start sparse, change its color halfway, build to its ending."""

    name: str
    seconds: float  # as AI planned it: the provider fits the parts to the track's length
    styles: list[str] = field(default_factory=list)  # what changes in this part, in English ("strings swell")
    # Soft wordless voices in the background of this part: "ooh" or "aah" (a choir) or "mm" (a hum); "": none. The
    # music never has words.
    voices: str = ""


@dataclass
class MusicIdea:
    """A picture's music as AI planned it (``ai.agents.write_music``), for the music model to compose. It's
    instrumental, but for soft wordless voices in at most one part. Everything but the title is in English: the music
    model reads its styles in English only."""

    title: str  # its name, in the game's language
    tone: str  # its mood in one word, like magical, everyday or spooky (prompts.MUSIC_TONES)
    styles: list[str]  # genre, era, mood, tempo, key, instruments and recording, as short phrases
    avoid: list[str] = field(default_factory=list)  # what the music must not have
    sections: list[MusicSection] = field(default_factory=list)
    prompt: str = ""  # the whole piece in one sentence: what the music model gets when a plan isn't taken
    scene: str = ""  # the picture's world and feeling as AI heard it (kept with the plan)

    @property
    def vocals(self) -> bool:
        """Whether a part has wordless voices in the background."""
        return any(section.voices for section in self.sections)

    def as_dict(self) -> dict[str, Any]:
        return {
            "title": self.title, "tone": self.tone, "scene": self.scene, "vocals": self.vocals,
            "styles": list(self.styles), "avoid": list(self.avoid), "prompt": self.prompt,
            "sections": [
                {"name": s.name, "seconds": s.seconds, "styles": list(s.styles), "voices": s.voices}
                for s in self.sections
            ],
        }


# The tempo a music plan's styles give ("92 BPM").
_BPM = re.compile(r"(\d{2,3}(?:[.,]\d+)?)\s*bpm", re.IGNORECASE)
_THREE = re.compile(r"\b3/4\b|waltz", re.IGNORECASE)


def music_feel(idea: Any) -> dict[str, Any]:
    """What a picture's music is like, from AI's plan of it (``MusicIdea.as_dict``, as saved): its mood ("tense"), its
    tempo in beats a minute (0 when the plan doesn't say), the beats in its bars (3 for a waltz, else 4) and how long
    its parts were planned, in seconds. The picture viewer moves over the picture to it (static/js/motion.js), and
    the game sends it with the music during the vote too (``game.view``): nothing else from the plan, so no title, no
    scene, nothing a description could be read from. Empty without a plan."""
    if not isinstance(idea, dict):
        return {}
    styles = [str(style) for style in idea.get("styles") or [] if isinstance(style, str)]
    bpm = 0
    for style in styles:
        match = _BPM.search(style)
        if match and 40 <= (tempo := float(match.group(1).replace(",", "."))) <= 240:
            bpm = round(tempo)
            break
    parts: list[float] = []
    for section in idea.get("sections") or []:
        try:
            seconds = float(section.get("seconds") or 0) if isinstance(section, dict) else 0.0
        except (TypeError, ValueError):
            seconds = 0.0
        if seconds > 0:
            parts.append(round(seconds, 1))
    return {
        "tone": str(idea.get("tone") or "").strip().lower()[:30],
        "bpm": bpm,
        "beats": 3 if any(_THREE.search(style) for style in styles) else 4,
        "parts": parts[:8],
    }


class MusicProvider(ABC):
    id = "music"
    label = "Music"
    audio_suffix = ".mp3"  # the kind of audio ``compose`` returns, as a file name ends

    @abstractmethod
    def compose(self, idea: MusicIdea, seconds: int) -> bytes:
        """Return the soundtrack of ``idea``, ``seconds`` long (``audio_suffix`` says which kind of audio)."""
