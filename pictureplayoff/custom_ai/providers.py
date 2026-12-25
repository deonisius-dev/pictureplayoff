"""The custom AI as the game's providers (``providers/base.py``): text, pictures, voices, music and videos, so the game,
the Lounge and the AI characters page use it like any company's.

What they add around the adapter's ``write`` and ``paint``:

- the folder's prompt files (``prompt_files``), and each task's answer schema and inputs (``tasks``);
- for a text model that can't see pictures (custom_ai.json: ``"sees_pictures": false``), each attached picture in
  words instead: its label and its description (``ImageInput.alt``);
- answers cleaned of ``<think>`` blocks and code fences, and one more try when an answer the game reads as JSON isn't;
- pictures checked before the game saves them: Pillow must open them, and anything that isn't PNG, JPEG or WebP is
  turned into PNG.

Voices, music and videos are checked the same way: audio must be MP3, WAV or M4A (every screen plays them, iPhones
included), and a video MP4.
"""

from __future__ import annotations

import io
import logging
import re
from collections.abc import Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from PIL import Image as PILImage

from .. import alphabets
from ..i18n import Msg
from ..media import audio_kind
from ..providers.base import (
    ImageInput,
    ImageProvider,
    MusicIdea,
    MusicProvider,
    ProviderError,
    TextProvider,
    VideoProvider,
    VoiceProvider,
    sample_line,
)
from ..providers.base import VideoRequest as GameVideoRequest
from . import contract, prompt_files
from .contract import MUSIC, PICTURES, PORTRAIT, SCENE, TEXT, VIDEOS, VOICES, Image, PictureRequest, TextRequest
from .prompt_files import PromptFileError
from .tasks import TASKS

if TYPE_CHECKING:
    from .service import CustomAI

log = logging.getLogger(__name__)

ADAPTER_TASK = "adapter"  # a request the adapter made itself (ctx.write)
CHECK_TASK = "check"  # a request of the checks (checks.py)
THINKING = re.compile(r"<think(?:ing)?>.*?</think(?:ing)?>", re.S | re.I)
FENCED = re.compile(r"^```[A-Za-z0-9_-]*[ \t]*\n(.*?)\n?```$", re.S)
JSON_REMINDER = (
    "Your last answer wasn't one JSON object the game could read. Answer again with only the JSON object, nothing "
    "before or after it."
)
DESCRIBED = "The pictures can't be shown to you, so each one is described in words instead:"
MAX_TEXT = 200_000
MAX_PICTURE_BYTES = 50 * 1024 * 1024
MIN_PICTURE_SIDE = 64
KEPT_FORMATS = {"PNG", "JPEG", "WEBP"}  # the kinds of picture the game stores as they come (media.picture_suffix)
PLAYABLE_AUDIO = {".mp3", ".wav", ".m4a", ".aac"}  # what every screen's browser plays, iPhones and iPads included
MAX_AUDIO_BYTES = 50 * 1024 * 1024
MAX_VIDEO_BYTES = 500 * 1024 * 1024
MAX_VOICE_ID = 300


def clean_answer(text: str) -> str:
    """An answer without a reasoning model's thinking (``<think>…</think>``) or a code fence around it."""
    text = THINKING.sub("", text).strip()
    fenced = FENCED.match(text)
    return fenced.group(1).strip() if fenced else text


def reads_as_json(text: str) -> bool:
    """Whether the game's reader (``agents.load_json_object``) finds a JSON object in an answer."""
    import json

    for candidate in (text, text[text.find("{"): text.rfind("}") + 1] if "{" in text else ""):
        try:
            if isinstance(json.loads(candidate), dict):
                return True
        except ValueError:
            continue
    return False


def described(prompt: str, images: list[ImageInput]) -> str:
    """A request's pictures in words, for a model that can't see them: each one's label and description."""
    lines = [
        f"{image.label or f'Picture {number}'}: {image.alt or '(no description)'}"
        for number, image in enumerate(images, start=1)
    ]
    return f"{prompt.rstrip()}\n\n{DESCRIBED}\n" + "\n".join(lines)


class CustomTextProvider(TextProvider):
    id = "custom_text"  # the registry's note() tells the jobs apart by it
    label = "Custom AI"

    def __init__(self, service: CustomAI):
        self.service = service

    def sees_pictures(self) -> bool:
        manifest = self.service.manifest()
        return bool(manifest and manifest.job(TEXT).sees_pictures)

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
        spec = TASKS.get(task)
        wants_json = json_mode or bool(spec and spec.json)
        values = dict(inputs or {})
        try:
            asked, instructions = prompt_files.apply_text(self.service.path(), task, prompt, system or "", values)
        except PromptFileError as error:
            raise ProviderError(str(error)) from error
        pictures = list(images or [])
        if pictures and not self.sees_pictures():
            asked, pictures = described(asked, pictures), []
        request = TextRequest(
            task=task or ADAPTER_TASK,
            prompt=asked,
            system=instructions,
            images=tuple(Image(data=image.data, mime_type=image.mime_type, label=image.label, alt=image.alt)
                         for image in pictures),
            json=wants_json,
            schema=spec.answer if spec else None,
            inputs=values,
            temperature=temperature,
            game_prompt=prompt,
            game_system=system or "",
        )
        answer = self._ask(request)
        if wants_json and not reads_as_json(answer):
            log.info("The custom AI's %s answer wasn't JSON; asking once more", request.task)
            answer = self._ask(replace(request, prompt=f"{request.prompt.rstrip()}\n\n{JSON_REMINDER}"))
        return answer

    def _ask(self, request: TextRequest) -> str:
        raw = self.service.call(TEXT, request)
        if not isinstance(raw, str):
            raise ProviderError(Msg("Your custom AI's write() returned {kind}, not text.", kind=type(raw).__name__))
        answer = clean_answer(raw)
        if not answer:
            raise ProviderError(Msg("Your custom AI's write() answered with nothing."))
        return answer[:MAX_TEXT]


class CustomImageProvider(ImageProvider):
    id = "custom_pictures"
    label = "Custom AI"

    def __init__(self, service: CustomAI):
        self.service = service

    @property
    def max_references(self) -> int:
        manifest = self.service.manifest()
        return manifest.job(PICTURES).people_photos if manifest else 0

    def generate_scene(
        self,
        prompt: str,
        *,
        references: list[ImageInput] | None = None,
        system_instruction: str | None = None,
        user_tag: str | None = None,
    ) -> bytes:
        return self.paint(SCENE, prompt, list(references or []), system_instruction or "")

    def generate_portrait(self, prompt: str) -> bytes:
        return self.paint(PORTRAIT, prompt, [], "")

    def paint(self, kind: str, prompt: str, references: list[ImageInput], style: str) -> bytes:
        limit = self.max_references
        if len(references) > limit:
            raise ProviderError(Msg("Your custom AI takes {count} photos in one picture at most.", count=limit))
        try:
            asked, style = prompt_files.apply_picture(self.service.path(), kind, prompt, style)
        except PromptFileError as error:
            raise ProviderError(str(error)) from error
        request = PictureRequest(
            kind=kind,
            prompt=asked,
            style=style,
            references=tuple(
                Image(data=image.data, mime_type=image.mime_type, label=f"input image {number}", alt=image.alt)
                for number, image in enumerate(references, start=1)
            ),
            shape="1:1" if kind == PORTRAIT else "4:3",
            game_prompt=prompt,
        )
        return self.checked(self.service.call(PICTURES, request))

    def checked(self, data: Any) -> bytes:
        """The adapter's picture as the game stores it, or a ``ProviderError`` saying what came back instead."""
        if isinstance(data, (bytearray, memoryview)):
            data = bytes(data)
        if not isinstance(data, bytes):
            raise ProviderError(Msg("Your custom AI's paint() returned {kind}, not the picture's bytes.",
                                    kind=type(data).__name__))
        if not data:
            raise ProviderError(Msg("Your custom AI's paint() returned no picture."))
        if len(data) > MAX_PICTURE_BYTES:
            raise ProviderError(Msg("Your custom AI's picture is over {size} MB.", size=MAX_PICTURE_BYTES // (1024 * 1024)))
        try:
            with PILImage.open(io.BytesIO(data)) as picture:
                picture.load()
                width, height = picture.size
                kind = (picture.format or "").upper()
                if min(width, height) < MIN_PICTURE_SIDE:
                    raise ProviderError(Msg("Your custom AI's picture is only {width}×{height} pixels.", width=width,
                                            height=height))
                if kind in KEPT_FORMATS:
                    return data
                converted = picture if picture.mode in ("RGB", "RGBA", "L", "LA", "P") else picture.convert("RGB")
                buffer = io.BytesIO()
                converted.save(buffer, format="PNG")
                return buffer.getvalue()
        except ProviderError:
            raise
        except Exception as error:  # Pillow raises many kinds of errors for what isn't a picture
            start = self.service.scrub(data[:60].decode("utf-8", errors="replace"))
            raise ProviderError(Msg(
                "Your custom AI's paint() returned {count} bytes that aren't a picture. They start with: {start}",
                count=len(data), start=start,
            )) from error


def _bytes(service: CustomAI, data: Any, function: str) -> bytes:
    if isinstance(data, (bytearray, memoryview)):
        data = bytes(data)
    if not isinstance(data, bytes):
        raise ProviderError(Msg("Your custom AI's {function}() returned {kind}, not the file's bytes.", function=function,
                                kind=type(data).__name__))
    if not data:
        raise ProviderError(Msg("Your custom AI's {function}() returned nothing.", function=function))
    return data


def _start(service: CustomAI, data: bytes) -> str:
    return service.scrub(data[:60].decode("utf-8", errors="replace"))


def checked_audio(service: CustomAI, data: Any, function: str) -> bytes:
    """Audio from the adapter as the game stores it, or a ``ProviderError`` saying what came back instead."""
    data = _bytes(service, data, function)
    if len(data) > MAX_AUDIO_BYTES:
        raise ProviderError(Msg("Your custom AI's audio is over {size} MB.", size=MAX_AUDIO_BYTES // (1024 * 1024)))
    kind = audio_kind(data)
    if kind in PLAYABLE_AUDIO:
        return data
    if kind:
        raise ProviderError(Msg(
            "Your custom AI's {function}() returned {kind} audio, which iPhones and iPads can't play. Return MP3, WAV or "
            "M4A.", function=function, kind=kind[1:].upper(),
        ))
    raise ProviderError(Msg("Your custom AI's {function}() returned {count} bytes that aren't audio. They start with: "
                            "{start}", function=function, count=len(data), start=_start(service, data)))


def checked_video(service: CustomAI, data: Any) -> bytes:
    """A video from the adapter as the game stores it: an MP4, or a ``ProviderError`` saying what came back."""
    data = _bytes(service, data, "film")
    if len(data) > MAX_VIDEO_BYTES:
        raise ProviderError(Msg("Your custom AI's video is over {size} MB.", size=MAX_VIDEO_BYTES // (1024 * 1024)))
    if data[4:8] == b"ftyp":
        return data
    if data[:4] == b"\x1a\x45\xdf\xa3":
        raise ProviderError(Msg("Your custom AI's film() returned a WebM video. Return an MP4 (H.264), which every "
                                "screen plays."))
    raise ProviderError(Msg("Your custom AI's film() returned {count} bytes that aren't an MP4 video. They start with: "
                            "{start}", count=len(data), start=_start(service, data)))


def video_codec(data: bytes) -> str:
    """The video's codec, from its MP4 sample description: "h264", "h265", "av1", "vp9" or "" when it can't tell."""
    for code, name in ((b"avc1", "h264"), (b"avc3", "h264"), (b"hvc1", "h265"), (b"hev1", "h265"), (b"av01", "av1"),
                       (b"vp09", "vp9")):
        if code in data:
            return name
    return ""


class CustomVoiceProvider(VoiceProvider):
    """The custom AI's voices: ``design_voice`` and ``speak``, and ``clone_voice`` and ``delete_voice`` when it has
    them. It has no limit on voices that the game can see: a custom AI that has one says so in its errors."""

    id = "custom_voices"
    label = "Custom AI"
    audio_suffix = ".mp3"  # only a fallback: the game names each line by what its bytes are (media.audio_suffix)

    def __init__(self, service: CustomAI):
        self.service = service

    @property  # type: ignore[override]
    def audio_tags(self) -> bool:
        manifest = self.service.manifest()
        return bool(manifest and manifest.job(VOICES).audio_tags)

    def can_clone(self) -> bool:
        return self.service.loaded().named("clone_voice") is not None

    def create_voice(self, description: str, name: str) -> str:
        character = name.removeprefix("PicturePlayoff ").strip() or name
        language = alphabets.language_of_name(character)
        _, sample = sample_line(language, character)
        request = contract.VoiceDesign(name=name, description=description, sample_text=sample, language=language)
        return self._voice_id(self.service.call(VOICES, request, "design_voice"), "design_voice")

    def clone_voice(self, audio: bytes, filename: str, name: str) -> str:
        if not self.can_clone():
            raise ProviderError(Msg("Your custom AI can't copy a voice from a recording."))
        request = contract.VoiceSample(name=name, audio=audio, filename=filename)
        return self._voice_id(self.service.call(VOICES, request, "clone_voice"), "clone_voice")

    def speak(self, voice_id: str, text: str) -> bytes:
        request = contract.Speech(voice_id=voice_id, text=text, language=alphabets.language_of_name(text))
        return checked_audio(self.service, self.service.call(VOICES, request, "speak"), "speak")

    def delete_voice(self, voice_id: str) -> bool:
        if self.service.loaded().named("delete_voice") is None:
            return False  # a model's own voices, say: nothing to delete
        return bool(self.service.call(VOICES, contract.Voice(voice_id=voice_id), "delete_voice"))

    def _voice_id(self, answer: Any, function: str) -> str:
        voice_id = answer.strip() if isinstance(answer, str) else ""
        if not voice_id or len(voice_id) > MAX_VOICE_ID or "\n" in voice_id:
            raise ProviderError(Msg("Your custom AI's {function}() must return the voice's id as one short line of text.",
                                    function=function))
        return voice_id


class CustomMusicProvider(MusicProvider):
    """The custom AI's music: ``compose``, with AI's plan for the picture's music."""

    id = "custom_music"
    label = "Custom AI"
    audio_suffix = ".mp3"  # only a fallback: the game names each piece by what its bytes are

    def __init__(self, service: CustomAI):
        self.service = service

    def seconds(self) -> int:
        """How long each piece is (custom_ai.json's music.seconds)."""
        manifest = self.service.manifest()
        return (manifest.job(MUSIC) if manifest else contract_job(MUSIC)).seconds

    def compose(self, idea: MusicIdea, seconds: int) -> bytes:
        request = contract.MusicRequest(
            prompt=idea.prompt or ", ".join(idea.styles), seconds=int(seconds), title=idea.title, tone=idea.tone,
            styles=tuple(idea.styles), avoid=tuple(idea.avoid),
            parts=tuple(contract.MusicPart(name=part.name, seconds=float(part.seconds), styles=tuple(part.styles),
                                           voices=part.voices) for part in idea.sections),
        )
        return checked_audio(self.service, self.service.call(MUSIC, request), "compose")


class CustomVideoProvider(VideoProvider):
    """The custom AI's winner videos and Lounge movies: ``film``. The game's prompt calls the winning picture "image 1"
    and the people's photos "image 2", "image 3"…, and each image is labeled that way."""

    id = "custom_videos"
    label = "Custom AI"

    def __init__(self, service: CustomAI):
        self.service = service

    def _job(self) -> Any:
        manifest = self.service.manifest()
        return manifest.job(VIDEOS) if manifest else contract_job(VIDEOS)

    def max_references(self) -> int:
        return self._job().people_photos

    def seconds(self) -> int:
        return self._job().seconds

    def generate_video(self, request: GameVideoRequest) -> bytes:
        picture = request.picture
        number = 2
        people = []
        for person in request.people:
            photos = []
            for photo in person.photos:
                photos.append(Image(data=photo.data, mime_type=photo.mime_type, label=f"image {number}", alt=photo.alt))
                number += 1
            people.append(contract.VideoPerson(name=person.name, description=person.description, photos=tuple(photos),
                                               portrait=person.portrait))
        if number - 2 > self.max_references():
            raise ProviderError(Msg("Your custom AI takes {count} photos in one video at most.",
                                    count=self.max_references()))
        filmed = self.service.call(VIDEOS, contract.VideoRequest(
            prompt=request.prompt, seconds=self.seconds(), frame=request.frame, people=tuple(people),
            picture=Image(data=picture.data, mime_type=picture.mime_type, label="image 1", alt=picture.alt),
        ))
        return checked_video(self.service, filmed)


def contract_job(job: str) -> Any:
    """A job's settings when custom_ai.json can't be read: the defaults."""
    from .manifest import Manifest

    return Manifest().job(job)
