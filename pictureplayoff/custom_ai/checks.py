"""Checking a custom AI: real requests made the way the game makes them, and what came back.

| Job | What its check does |
| --- | --- |
| Text | asks for one word ("Reply with one word: Ready"), then for a picture idea for a sample topic, read by the game's own code (``agents.write_scene``); when custom_ai.json says it sees pictures, asks what color a red circle is |
| Pictures | one scene and one portrait, which Pillow must open (small or far-from-square ones get a warning); with ``people_photos``, one picture with a photo attached |
| Voices | designs a voice from a description and has it say a line (with audio tags when it acts them out); with ``clone_voice``, copies that voice from a longer recording of it; with ``delete_voice``, deletes the voices it made |
| Music | composes one piece as long as a game's, from a sample plan |
| Videos | makes one video of the check's own picture (minutes, and money on a paid service) |

The thorough check (``tasks=True``) also sends a sample of every text task (``samples``) and reads each answer the way a
game does. Everything is kept in ``.status/checks.json`` with the signature it ran with (``CustomAI.save_checks``), and
the pictures, audio and video the check made are saved next to it, for the host and their coding agent to look at.
Each job's result is kept as soon as it's checked, so the Settings page shows it while the next job is tried.
"""

from __future__ import annotations

import io
import time
from collections.abc import Callable, Sequence
from typing import Any

from PIL import Image as PILImage
from PIL import ImageDraw

from ..ai import agents
from ..content import prompts
from ..i18n import Msg
from ..media import audio_kind, picture_suffix
from ..providers.base import (
    FRAME_START,
    KEY_TEST_PROMPT,
    ImageInput,
    MusicIdea,
    MusicSection,
    ProviderError,
    VideoRequest,
    short_answer,
)
from ..util import now_iso
from . import samples
from .contract import JOBS, MUSIC, PICTURES, TEXT, VIDEOS, VOICES
from .providers import CHECK_TASK, video_codec
from .service import STATUS_DIR, CustomAI, JobCheck

Say = Callable[[str], None]

VISION_QUESTION = "What color is the circle in this picture? Answer with one word."
SCENE = "A red fox reading a newspaper on a park bench in the morning, pigeons gathered around its feet."
PORTRAIT = (
    "Captain Biscuit: a retired pirate who now runs a seaside bakery. A weathered old pirate with a white beard dusted "
    "with flour and an eye patch, smiling, on a plain warm background. Square portrait, head and shoulders."
)
PEOPLE_SCENE = "Sam waves from the deck of a small sailing boat on a sunny day."
SMALL_SIDE = 768  # narrower pictures look blurry on a TV
VOICE_DESCRIPTION = (
    "A warm, gravelly old sea captain in his seventies, with a slow, friendly way of speaking and a faint Scottish "
    "accent."
)
VOICE_LINE = "Ahoy! Captain Biscuit here. Let's see whose picture takes the crown tonight."
TAGGED_LINE = "[laughs] Ahoy! Captain Biscuit here. [whispers] Let's see whose picture takes the crown tonight."
# Long enough to copy a voice from: a service may want ten seconds of speech or more.
RECORDING_TEXT = (
    "Ahoy there, everyone! Captain Biscuit here, back from forty years at sea. These days I bake bread by the harbor, "
    "and every morning the gulls line up for the crusts. Tonight we play a game of pictures: describe one, the AI "
    "paints it, and everybody votes for the best. I've got a good feeling about this one. Hoist the sails!"
)
MUSIC_PLAN = MusicIdea(
    title="Harbor Waltz", tone="everyday", prompt="A gentle accordion waltz for a sunny morning at a seaside bakery.",
    styles=["gentle waltz", "accordion and strings", "3/4 time", "warm and sunny", "acoustic recording"],
    avoid=["vocals", "drums"],
    sections=[MusicSection("Theme", 6, ["accordion melody"]), MusicSection("Ending", 4, ["strings swell", "slows down"])],
)
VIDEO_PROMPT = (
    "Image 1 comes to life: the fox folds its newspaper, looks up and smiles, and the pigeons around its feet flutter "
    "up into the morning light. The camera slowly pushes in. Soft park sounds."
)


def _quiet(_line: str) -> None:
    pass


def red_circle() -> ImageInput:
    """The vision check's picture: a red circle on white."""
    image = PILImage.new("RGB", (256, 256), "white")
    ImageDraw.Draw(image).ellipse((48, 48, 208, 208), fill=(220, 20, 30))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return ImageInput(buffer.getvalue(), "image/png", "circle.png", alt="a red circle on a white background")


def _failed(custom: CustomAI, signature: str, job: str, error: Exception, started: float) -> JobCheck:
    return JobCheck(
        False, signature, message=str(error), seconds=time.monotonic() - started, at=now_iso(),
        trace=custom.last_trace.get(job, ""),
    )


def check_text(custom: CustomAI, signature: str, say: Say = _quiet) -> JobCheck:
    provider = custom.text
    started = time.monotonic()
    try:
        say("Text: one word…")
        provider.generate(KEY_TEST_PROMPT, task=CHECK_TASK)
        say("Text: a picture idea…")
        idea_started = time.monotonic()
        agents.write_scene(
            provider, samples.PERSONA, samples.TOPIC, [], frame=prompts.SCENE_FRAMES[1], mood=prompts.HUMOROUS
        )
        seconds = f"{time.monotonic() - idea_started:.1f}"
        if not provider.sees_pictures():
            detail = Msg("A picture idea in {seconds} s. Reads descriptions instead of pictures.", seconds=seconds)
            return JobCheck(True, signature, detail=detail, seconds=time.monotonic() - started, at=now_iso())
        say("Text: what's in a picture…")
        answer = provider.generate(VISION_QUESTION, images=[red_circle()], task=CHECK_TASK)
        if "red" not in answer.casefold():
            return JobCheck(False, signature, message=Msg(
                "Your text AI says it sees pictures, but it didn't see a red circle (it answered “{answer}”). Set "
                "sees_pictures to false in custom_ai.json, or use a model that sees pictures.",
                answer=short_answer(answer),
            ), seconds=time.monotonic() - started, at=now_iso())
        detail = Msg("A picture idea in {seconds} s. Sees pictures.", seconds=seconds)
        return JobCheck(True, signature, detail=detail, seconds=time.monotonic() - started, at=now_iso())
    except ProviderError as error:
        return _failed(custom, signature, TEXT, error, started)


def _size(data: bytes) -> tuple[int, int]:
    with PILImage.open(io.BytesIO(data)) as picture:
        return picture.size


def _keep(custom: CustomAI, name: str, data: bytes) -> None:
    """A picture the check painted, kept in .status/ for the host and their coding agent to look at."""
    try:
        kind = (PILImage.open(io.BytesIO(data)).format or "png").lower()
        path = custom.path(STATUS_DIR, f"{name}.{'jpg' if kind == 'jpeg' else kind}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except (OSError, ValueError):
        pass


def check_pictures(custom: CustomAI, signature: str, say: Say = _quiet) -> JobCheck:
    provider = custom.pictures
    started = time.monotonic()
    warnings: list[str] = []
    try:
        say("Pictures: a scene…")
        scene_started = time.monotonic()
        scene = provider.generate_scene(SCENE, system_instruction=prompts.DEFAULT_ART_STYLE_SYSTEM_INSTRUCTION)
        scene_seconds = time.monotonic() - scene_started
        _keep(custom, "check-scene", scene)
        width, height = _size(scene)
        if width < SMALL_SIDE:
            warnings.append(Msg(
                "Its pictures are {width}×{height}: they look blurry on a TV. 1024 pixels wide or more looks better.",
                width=str(width), height=str(height),
            ))
        say("Pictures: a portrait…")
        portrait = provider.generate_portrait(PORTRAIT)
        _keep(custom, "check-portrait", portrait)
        side_a, side_b = _size(portrait)
        if not 0.8 <= side_a / max(1, side_b) <= 1.25:
            warnings.append(Msg(
                "Its portraits are {width}×{height}: the game cuts them square, so make them square.",
                width=str(side_a), height=str(side_b),
            ))
        photos = provider.max_references
        if photos:
            say("Pictures: one with a person's photo…")
            line = "Sam = (input image 1),(a cheerful person with short hair)"
            with_photo = provider.generate_scene(
                prompts.people_reference_image_prompt(PEOPLE_SCENE, [line]),
                references=[samples.photo("Sam", "a cheerful person with short hair")],
                system_instruction=prompts.DEFAULT_ART_STYLE_SYSTEM_INSTRUCTION,
            )
            _keep(custom, "check-people", with_photo)
            detail = Msg.plural(
                photos, "A picture in {seconds} s, {width}×{height}. Takes {count} person's photo.",
                "A picture in {seconds} s, {width}×{height}. Takes photos of up to {count} people.",
                seconds=f"{scene_seconds:.1f}", width=str(width), height=str(height),
            )
        else:
            detail = Msg("A picture in {seconds} s, {width}×{height}. Takes no photos of people.",
                         seconds=f"{scene_seconds:.1f}", width=str(width), height=str(height))
        return JobCheck(True, signature, detail=detail, seconds=time.monotonic() - started, at=now_iso(),
                        warnings=warnings)
    except ProviderError as error:
        return _failed(custom, signature, PICTURES, error, started)


def _keep_file(custom: CustomAI, name: str, data: bytes, suffix: str) -> None:
    """Audio or a video the check made, kept in .status/ for the host and their coding agent to hear or watch."""
    try:
        path = custom.path(STATUS_DIR, f"{name}{suffix}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    except OSError:
        pass


def check_voices(custom: CustomAI, signature: str, say: Say = _quiet) -> JobCheck:
    provider = custom.voices
    started = time.monotonic()
    warnings: list[str] = []
    made: list[str] = []
    try:
        say("Voices: a voice from a description…")
        voice_id = provider.create_voice(VOICE_DESCRIPTION, "PicturePlayoff Captain Biscuit")
        made.append(voice_id)
        say("Voices: a line in that voice…")
        line_started = time.monotonic()
        line = provider.speak(voice_id, TAGGED_LINE if provider.audio_tags else VOICE_LINE)
        seconds = f"{time.monotonic() - line_started:.1f}"
        _keep_file(custom, "check-voice", line, audio_kind(line))
        copies = provider.can_clone()
        if copies:
            say("Voices: a copy of that voice from a recording…")
            try:
                recording = provider.speak(voice_id, RECORDING_TEXT)
                copy_id = provider.clone_voice(recording, f"recording{audio_kind(recording)}", "PicturePlayoff Check copy")
                made.append(copy_id)
                copied = provider.speak(copy_id, VOICE_LINE)
                _keep_file(custom, "check-voice-copy", copied, audio_kind(copied))
            except ProviderError as error:
                copies = False
                warnings.append(Msg("Copying a voice from a recording didn't work: {error}", error=str(error)[:300]))
        if made and custom.loaded().named("delete_voice") is not None:
            say("Voices: deleting the check's voices…")
            for made_id in made:
                try:
                    provider.delete_voice(made_id)
                except ProviderError as error:
                    warnings.append(Msg("Deleting a voice didn't work: {error}", error=str(error)[:300]))
                    break
        tags = provider.audio_tags
        if tags and copies:
            detail = Msg("A line in {seconds} s. Acts out tags like [laughs] and copies voices from recordings.",
                         seconds=seconds)
        elif tags:
            detail = Msg("A line in {seconds} s. Acts out tags like [laughs].", seconds=seconds)
        elif copies:
            detail = Msg("A line in {seconds} s. Copies voices from recordings.", seconds=seconds)
        else:
            detail = Msg("A line in {seconds} s.", seconds=seconds)
        return JobCheck(True, signature, detail=detail, seconds=time.monotonic() - started, at=now_iso(),
                        warnings=warnings)
    except ProviderError as error:
        return _failed(custom, signature, VOICES, error, started)


def wav_seconds(data: bytes) -> float | None:
    """How long a WAV is, or None for audio of another kind (MP3's length can't be told without decoding it)."""
    if audio_kind(data) != ".wav":
        return None
    import wave

    try:
        with wave.open(io.BytesIO(data)) as sound:
            return sound.getnframes() / float(sound.getframerate() or 1)
    except (wave.Error, EOFError, ValueError):
        return None


def check_music(custom: CustomAI, signature: str, say: Say = _quiet) -> JobCheck:
    provider = custom.music
    started = time.monotonic()
    warnings: list[str] = []
    try:
        length = provider.seconds()
        say(f"Music: a {length}-second piece…")
        audio = provider.compose(MUSIC_PLAN, length)
        took = f"{time.monotonic() - started:.1f}"
        _keep_file(custom, "check-music", audio, audio_kind(audio))
        heard = wav_seconds(audio)
        if heard is not None and heard < length * 0.6:
            warnings.append(Msg("Its music is {heard} s long, but the game asked for {seconds} s.",
                                heard=f"{heard:.0f}", seconds=str(length)))
        detail = Msg("{seconds} s of music in {took} s.", seconds=str(length), took=took)
        return JobCheck(True, signature, detail=detail, seconds=time.monotonic() - started, at=now_iso(),
                        warnings=warnings)
    except ProviderError as error:
        return _failed(custom, signature, MUSIC, error, started)


def _check_picture(custom: CustomAI) -> ImageInput:
    """The video check's picture: the one the pictures check painted, else one drawn here."""
    for suffix in (".png", ".jpg", ".webp"):
        path = custom.path(STATUS_DIR, f"check-scene{suffix}")
        if path.is_file():
            data = path.read_bytes()
            kind = picture_suffix(data)
            return ImageInput(data, {".jpg": "image/jpeg", ".webp": "image/webp"}.get(kind, "image/png"),
                              f"picture{kind}", alt=SCENE)
    image = PILImage.new("RGB", (1024, 768), (120, 170, 220))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 560, 1024, 768), fill=(90, 150, 80))
    draw.ellipse((420, 330, 620, 530), fill=(210, 110, 40))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return ImageInput(buffer.getvalue(), "image/png", "picture.png", alt=SCENE)


def check_videos(custom: CustomAI, signature: str, say: Say = _quiet) -> JobCheck:
    provider = custom.videos
    started = time.monotonic()
    warnings: list[str] = []
    try:
        length = provider.seconds()
        say(f"Videos: a {length}-second video (this can take minutes)…")
        video = provider.generate_video(VideoRequest(prompt=VIDEO_PROMPT, picture=_check_picture(custom),
                                                     frame=FRAME_START))
        took = f"{time.monotonic() - started:.0f}"
        _keep_file(custom, "check-video", video, ".mp4")
        codec = video_codec(video)
        if codec in ("h265", "av1", "vp9"):
            warnings.append(Msg("Its videos are {codec}, which some browsers can't play. H.264 plays on every screen.",
                                codec=codec.upper().replace("H265", "H.265")))
        photos = provider.max_references()
        if photos:
            detail = Msg.plural(
                photos, "A {seconds}-second video in {took} s. Takes {count} person's photo.",
                "A {seconds}-second video in {took} s. Takes photos of up to {count} people.",
                seconds=str(length), took=took,
            )
        else:
            detail = Msg("A {seconds}-second video in {took} s.", seconds=str(length), took=took)
        return JobCheck(True, signature, detail=detail, seconds=time.monotonic() - started, at=now_iso(),
                        warnings=warnings)
    except ProviderError as error:
        return _failed(custom, signature, VIDEOS, error, started)


CHECKS: dict[str, Callable[[CustomAI, str, Say], JobCheck]] = {
    TEXT: check_text, PICTURES: check_pictures, VOICES: check_voices, MUSIC: check_music, VIDEOS: check_videos,
}


def check_tasks(custom: CustomAI, say: Say = _quiet) -> dict[str, Any]:
    """Every text task once, read the way a game reads it."""
    results: dict[str, Any] = {}
    for task, sample in samples.SAMPLES.items():
        say(f"Task {task}…")
        started = time.monotonic()
        try:
            sample(custom.text)
        except ProviderError as error:
            results[task] = {"ok": False, "seconds": round(time.monotonic() - started, 2), "message": str(error)}
            continue
        results[task] = {"ok": True, "seconds": round(time.monotonic() - started, 2), "message": ""}
    return results


def run(custom: CustomAI, jobs: Sequence[str] = JOBS, tasks: bool = False, say: Say = _quiet) -> dict[str, JobCheck]:
    """Check the jobs the custom AI does (of ``jobs``), keep what they found, and return it."""
    signature = custom.signature()
    loaded = custom.loaded()
    results: dict[str, JobCheck] = {}
    wanted = [job for job in jobs if job in CHECKS]
    if loaded.error or loaded.manifest is None:
        for job in wanted:
            results[job] = JobCheck(False, signature, message=loaded.error, trace=loaded.trace, at=now_iso())
        custom.save_checks(results)
        return results
    wanted = [job for job in wanted if loaded.manifest.offers(job)]
    not_ready = ready_problem(custom)
    for job in wanted:
        if loaded.prompt_errors.get(job):  # every request they apply to would fail: no need to send one
            results[job] = JobCheck(False, signature, message=" ".join(loaded.prompt_errors[job]), at=now_iso())
        elif not_ready:
            results[job] = JobCheck(False, signature, message=not_ready, trace=custom.last_trace.get("ready", ""),
                                    at=now_iso())
        else:
            results[job] = CHECKS[job](custom, signature, say)
        custom.save_checks({job: results[job]})  # the Settings page shows it while the next job is tried
        custom.checking.discard(job)
    task_results = None
    if tasks and results.get(TEXT) is not None and results[TEXT].ok:
        task_results = {"signature": signature, "at": now_iso(), "results": check_tasks(custom, say)}
        custom.save_checks({}, task_results)
    return results


def ready_problem(custom: CustomAI) -> str:
    """What the adapter's ``ready(ctx)`` says stands in the way ("" when its servers answer, or it has none)."""
    loaded = custom.loaded()
    ready = getattr(loaded.module, "ready", None)
    if not callable(ready):
        return ""
    try:
        answer = ready(custom.context(TEXT, loaded))
    except Exception as error:  # any failure there means it isn't ready
        from .service import folder_trace

        custom.last_trace["ready"] = custom.scrub(folder_trace(error, custom.folder))
        return Msg("Your custom AI's ready() failed: {error}", error=f"{type(error).__name__}: {custom.scrub(str(error))}")
    if answer:
        return Msg("Your custom AI isn't ready: {reason}", reason=custom.scrub(str(answer)))
    return ""


def summary(results: dict[str, JobCheck]) -> list[str]:
    """One line per job, for the check command."""
    lines = []
    for job, check in results.items():
        if check.ok:
            lines.append(f"{job}: ok ({check.detail})" + "".join(f"\n  warning: {item}" for item in check.warnings))
        else:
            lines.append(f"{job}: FAILED: {check.message}")
    return lines
