"""Google Gemini: text, pictures ("Nano Banana") and winner videos via ``google-genai``.

The calls mirror the ones the original PicturePlayoff used: text and pictures
from its Gemini era, and winner videos from its current Gemini Omni version.
Text and pictures set Gemini's adjustable safety filters to the Settings page's
level (off unless raised there); videos have no such setting.

A winner video goes to Gemini Omni through the Interactions API: the images first (the winning picture, then the
photos of the people in it), then one text block saying what each image is for and what happens. Omni infers from
those words whether the picture is the opening frame or a reference for a new clip, as its guide recommends (a
``task`` would only lock the mode down). It keeps up to 6 reference images apart, for at most 2 people, and doesn't
mix an opening frame with reference images, so a clip that opens on the picture gets the picture alone. Its guide
names images in plain words ("the second image"), never with tags. Nothing is stored at Google (``store``): the
people's photos aren't kept in its history.
"""

from __future__ import annotations

import base64
import binascii
import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import requests

from ..i18n import Msg, join
from .base import (
    BLOCKED_INPUT,
    BLOCKED_OUTPUT,
    BUSY,
    CHAT_LINE_TASKS,
    KEY_TEST_MAX_TOKENS,
    KEY_TEST_PROMPT,
    KEY_TEST_TIMEOUT_SECONDS,
    NO_ACCESS,
    NO_BALANCE,
    NO_PAYMENT,
    NOT_IN_COUNTRY,
    REAL_PEOPLE,
    SPEND_LIMIT,
    UNREACHABLE,
    VERIFY_IDENTITY,
    VERIFY_PHONE,
    WRONG_KEY,
    ContentBlocked,
    ImageInput,
    ImageProvider,
    KeyCheck,
    NoPicture,
    ProviderError,
    ProviderNotConfigured,
    TextProvider,
    TransientProviderError,
    VideoProvider,
    VideoRequest,
    join_words,
    rename_images,
    short_answer,
)
from .problems import sentence

log = logging.getLogger(__name__)

SettingGetter = Callable[[str], Any]
TRANSIENT_CODES = {408, 429, 500, 502, 503, 504}
VIDEO_TIMEOUT_SECONDS = 600
VIDEO_MAX_OUTPUT_TOKENS = 65536
# Gemini Omni takes up to 6 reference images (the winning picture is one of them), "up to 3 images per character for
# up to 2 characters" by Google's guide. A picture of 1 or 2 people sends their photos; one of 3 or more sends the
# picture alone (VideoProvider.photos_for): with 2 of 5 people's photos a movie kept only those 2 likenesses, with all
# 5 one man's face spread to another, and with none all 5 stayed themselves, since the picture was painted from their
# photos (2026-12-09/10).
OMNI_MAX_IMAGES = 6
OMNI_MAX_PEOPLE = 2
ORDINALS = ("", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
REST_API = "https://generativelanguage.googleapis.com/v1beta"
# AI character portraits use the picture model, square: 1K at 1:1 is 1024x1024.
PORTRAIT_ASPECT_RATIO = "1:1"
PORTRAIT_IMAGE_SIZE = "1K"
# The safety filters Gemini lets an app set. Its jailbreak filter keeps Google's default, which is off: sending it
# isn't documented for the picture models. Child safety and prohibited content are always blocked.
SAFETY_CATEGORIES = (
    "HARM_CATEGORY_HARASSMENT",
    "HARM_CATEGORY_HATE_SPEECH",
    "HARM_CATEGORY_SEXUALLY_EXPLICIT",
    "HARM_CATEGORY_DANGEROUS_CONTENT",
)
# Why Gemini stopped without a picture, when its safety system stopped it (any other reason isn't a block). Recitation
# is a picture too close to someone else's work: a famous character, say.
BLOCKING_FINISH_REASONS = frozenset(
    {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "IMAGE_SAFETY", "IMAGE_PROHIBITED_CONTENT", "RECITATION",
     "IMAGE_RECITATION"}
)
# The block reasons that say why by themselves (SAFETY and IMAGE_SAFETY leave it to the safety ratings).
BLOCK_REASON_WORDS = {
    "PROHIBITED_CONTENT": "prohibited content",
    "IMAGE_PROHIBITED_CONTENT": "prohibited content",
    "RECITATION": "copyright",
    "IMAGE_RECITATION": "copyright",
    "BLOCKLIST": "blocked terms",
    "SPII": "personal information",
    "JAILBREAK": "jailbreak",
}
# Gemini stopping without a picture and without saying why (``NoPicture``): it did for revealing outfits in tests.
QUIET_STOPS = frozenset({"IMAGE_OTHER", "NO_IMAGE"})


def _sdk():
    try:
        from google import genai  # type: ignore
        from google.genai import errors, types  # type: ignore
    except ImportError as exc:  # pragma: no cover - depends on the environment
        raise ProviderNotConfigured(
            Msg("Google features need the google-genai package. Run: pip install google-genai")
        ) from exc
    return genai, types, errors


def google_sdk_installed() -> bool:
    try:
        _sdk()
    except ProviderNotConfigured:
        return False
    return True


class _GoogleBase:
    def __init__(self, setting: SettingGetter):
        self.setting = setting

    def _client(self):
        api_key = str(self.setting("google_api_key") or "").strip()
        if not api_key:
            raise ProviderNotConfigured(Msg("Add your Google AI (Gemini) API key in Settings."))
        genai, _types, _errors = _sdk()
        try:
            return genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        except Exception as exc:
            raise ProviderError(f"Could not start the Gemini client: {exc}") from exc

    def _safety_settings(self, types: Any) -> list[Any]:
        """Gemini's adjustable safety filters at the Settings page's level: off unless raised there."""
        threshold = str(self.setting("google_safety_threshold") or "off").upper()
        return [types.SafetySetting(category=category, threshold=threshold) for category in SAFETY_CATEGORIES]

    @staticmethod
    def _wrap(exc: Exception) -> ProviderError:
        _genai, _types, errors = _sdk()
        if isinstance(exc, ProviderError):
            return exc
        if isinstance(exc, getattr(errors, "APIError", ())):
            code = getattr(exc, "code", None)
            return _api_error(exc, code if isinstance(code, int) else 0, str(getattr(exc, "status", "") or ""), str(exc))
        if isinstance(getattr(exc, "status_code", None), int):
            # The Interactions API (Gemini Omni's videos) raises google-genai's other error classes: the HTTP status in
            # ``status_code``, Google's answer in ``body`` ({"error": {"message": …, "code": "prohibited_content"}}).
            body = getattr(exc, "body", None)
            error = body.get("error") if isinstance(body, dict) and isinstance(body.get("error"), dict) else {}
            message = str(error.get("message") or exc)
            return _api_error(exc, exc.status_code, str(error.get("status") or ""), message, str(error.get("code") or ""))
        if isinstance(exc, (requests.ConnectionError, requests.Timeout, ConnectionError, TimeoutError)):
            return TransientProviderError(f"Gemini request failed: {exc}", problem=UNREACHABLE)
        return ProviderError(f"Gemini request failed: {exc}")


# An AI character's chat lines think at "low": Google's advice for real-time chat, and a short line needs little
# thought, so they come quicker and cost less. Everything else keeps the model's default ("medium" on Gemini 3.8 Flash).
QUICK_THINKING = "low"
# Pictures and portraits think at "medium", Nano Banana 3's default, asked for by name so that a new default can't
# change what a picture costs or how long it takes. Measured on 2026-12-08 on four game pictures, "high" thought about
# 5,450 tokens against 2,370, cost about 2.3¢ more a picture (+31%) and took 18 seconds longer, without clearly
# better pictures.
PICTURE_THINKING = "medium"


def _thinking(types: Any, level: str) -> Any | None:
    """Gemini's thinking at ``level``, or None with an SDK too old for thinking levels."""
    try:
        return types.ThinkingConfig(thinking_level=level)
    except Exception:  # an older google-genai, or no ThinkingConfig at all
        return None


def _quick_thinking(types: Any, task: str) -> Any | None:
    """The thinking a request asks for: "low" for a chat line (``CHAT_LINE_TASKS``), else None (the model's default).
    An SDK too old for thinking levels gets None too."""
    return _thinking(types, QUICK_THINKING) if task in CHAT_LINE_TASKS else None


def _rejects_thinking(exc: Exception) -> bool:
    """Whether Gemini refused a request because its model takes no thinking level (an older model chosen with Override)."""
    message = str(exc).lower()
    return "thinking" in message and any(word in message for word in ("not supported", "unsupported", "invalid", "unknown"))


class GoogleTextProvider(_GoogleBase, TextProvider):
    id = "google"
    label = "Google Gemini"

    def generate(
        self,
        prompt: str,
        *,
        images: list[ImageInput] | None = None,
        system: str | None = None,
        json_mode: bool = False,
        temperature: float | None = None,
        task: str = "",
        inputs: Mapping[str, str] | None = None,  # only a custom AI's prompt files use them
    ) -> str:
        _genai, types, _errors = _sdk()
        client = self._client()
        parts: list[Any] = []
        for image in images or []:
            if image.label:  # which picture this is, right before it
                parts.append(types.Part.from_text(text=image.label))
            parts.append(types.Part.from_bytes(mime_type=image.mime_type, data=image.data))
        parts.append(types.Part.from_text(text=prompt))
        config_kwargs: dict[str, Any] = {
            "temperature": 0.9 if temperature is None else temperature,
            "response_modalities": ["TEXT"],
            "safety_settings": self._safety_settings(types),
        }
        if json_mode:
            config_kwargs["response_mime_type"] = "application/json"
        if (system or "").strip():
            config_kwargs["system_instruction"] = [types.Part.from_text(text=system)]
        thinking = _quick_thinking(types, task)
        if thinking is not None:
            config_kwargs["thinking_config"] = thinking

        def ask() -> Any:
            return client.models.generate_content(
                model=str(self.setting("google_text_model")),
                contents=[types.Content(role="user", parts=parts)],
                config=types.GenerateContentConfig(**config_kwargs),
            )

        try:
            try:
                response = ask()
            except Exception as exc:
                if thinking is None or not _rejects_thinking(exc):
                    raise
                log.info("The text model %s has no thinking levels; asking again without one", self.setting("google_text_model"))
                config_kwargs.pop("thinking_config")
                response = ask()
        except Exception as exc:
            raise self._wrap(exc) from exc
        text = getattr(response, "text", None)
        if text:
            return text.strip()
        chunks: list[str] = []
        for candidate in getattr(response, "candidates", None) or []:
            content = getattr(candidate, "content", None)
            for part in getattr(content, "parts", None) or []:
                part_text = getattr(part, "text", None)
                if part_text:
                    chunks.append(part_text)
        result = "\n".join(chunks).strip()
        if not result:
            raise ProviderError("Gemini did not return text.")
        return result


class GoogleImageProvider(_GoogleBase, ImageProvider):
    id = "google"
    label = "Google Gemini"

    @property
    def max_references(self) -> int:
        return 14  # Gemini's image models take up to 14 reference images

    def generate_scene(
        self,
        prompt: str,
        *,
        references: list[ImageInput] | None = None,
        system_instruction: str | None = None,
        user_tag: str | None = None,
    ) -> bytes:
        if len(references or []) > self.max_references:
            raise ProviderError(f"Google supports at most {self.max_references} reference images.")
        return self._generate(
            prompt,
            model=str(self.setting("google_image_model")),
            aspect_ratio=str(self.setting("google_image_aspect_ratio") or "4:3"),
            image_size=str(self.setting("google_image_size") or "2K"),
            references=references,
            system_instruction=system_instruction,
        )

    def generate_portrait(self, prompt: str) -> bytes:
        """An AI character's portrait: the picture model, square (the library keeps a 512px copy)."""
        return self._generate(
            prompt,
            model=str(self.setting("google_image_model")),
            aspect_ratio=PORTRAIT_ASPECT_RATIO,
            image_size=PORTRAIT_IMAGE_SIZE,
        )

    def _generate(
        self,
        prompt: str,
        *,
        model: str,
        aspect_ratio: str,
        image_size: str,
        references: list[ImageInput] | None = None,
        system_instruction: str | None = None,
    ) -> bytes:
        _genai, types, _errors = _sdk()
        client = self._client()
        parts = [types.Part.from_bytes(data=image.data, mime_type=image.mime_type) for image in references or []]
        parts.append(types.Part.from_text(text=prompt))
        config_kwargs: dict[str, Any] = {
            "response_modalities": ["IMAGE", "TEXT"],
            "safety_settings": self._safety_settings(types),
            "image_config": types.ImageConfig(aspect_ratio=aspect_ratio, image_size=image_size),
        }
        if (system_instruction or "").strip():
            config_kwargs["system_instruction"] = system_instruction.strip()  # type: ignore[union-attr]
        thinking = _thinking(types, PICTURE_THINKING)
        if thinking is not None:
            config_kwargs["thinking_config"] = thinking

        def paint() -> _Painted:
            # The stream sends the request when it's first read, so a refusal comes while reading it.
            return _read_picture(client.models.generate_content_stream(
                model=model,
                contents=[types.Content(role="user", parts=parts)],
                config=types.GenerateContentConfig(**config_kwargs),
            ))

        try:
            try:
                painted = paint()
            except Exception as exc:
                if thinking is None or not _rejects_thinking(exc):
                    raise
                log.info("The picture model %s has no thinking levels; painting again without one", model)
                config_kwargs.pop("thinking_config")
                painted = paint()
        except Exception as exc:
            raise self._wrap(exc) from exc
        if painted.image is not None:
            return painted.image
        prompt_block = painted.prompt_block
        if prompt_block is not None:
            raise _blocked(
                BLOCKED_INPUT, _name(prompt_block.block_reason), getattr(prompt_block, "block_reason_message", None),
                getattr(prompt_block, "safety_ratings", None),
            )
        finished = painted.finished
        reason = _name(getattr(finished, "finish_reason", None))
        if reason in BLOCKING_FINISH_REASONS:
            raise _blocked(
                BLOCKED_OUTPUT, reason, getattr(finished, "finish_message", None),
                getattr(finished, "safety_ratings", None),
            )
        response_text = " ".join(painted.text).strip()
        stopped = f" (it stopped with {reason})" if reason and reason != "STOP" else ""
        failed = NoPicture if reason in QUIET_STOPS else ProviderError
        raise failed(f"Gemini did not return an image{stopped}. Response text: {response_text or 'No response received.'}")


@dataclass
class _Painted:
    """What a picture request's stream brought: the picture, or what says why there's none."""

    image: bytes | None = None
    text: list[str] = field(default_factory=list)  # what Gemini wrote instead
    prompt_block: Any = None  # the prompt feedback, when the safety system refused the prompt
    finished: Any = None  # the candidate that says why it stopped


def _read_picture(stream: Any) -> _Painted:
    """Read a picture request's stream up to the picture, skipping Gemini's thoughts."""
    painted = _Painted()
    for chunk in stream:
        feedback = getattr(chunk, "prompt_feedback", None)
        if getattr(feedback, "block_reason", None):
            painted.prompt_block = feedback
        chunk_text = getattr(chunk, "text", None)
        if chunk_text:
            painted.text.append(chunk_text)
        candidates = getattr(chunk, "candidates", None)
        if not candidates:
            continue
        if getattr(candidates[0], "finish_reason", None):
            painted.finished = candidates[0]
        content = getattr(candidates[0], "content", None)
        for part in getattr(content, "parts", None) or []:
            if getattr(part, "thought", False):
                continue
            inline_data = getattr(part, "inline_data", None)
            if inline_data and getattr(inline_data, "data", None):
                data = inline_data.data
                if isinstance(data, str):
                    try:
                        data = base64.b64decode(data)
                    except (binascii.Error, ValueError):
                        data = data.encode("utf-8")
                painted.image = bytes(data)
                return painted
            part_text = getattr(part, "text", None)
            if part_text:
                painted.text.append(part_text)
    return painted


class GoogleVideoProvider(_GoogleBase, VideoProvider):
    id = "google"
    label = "Google Gemini Omni"

    def max_references(self) -> int:
        return OMNI_MAX_IMAGES - 1

    def max_people(self) -> int:
        return OMNI_MAX_PEOPLE

    def seconds(self) -> int:
        return int(self.setting("google_video_duration_seconds"))

    def generate_video(self, request: VideoRequest) -> bytes:
        client = self._client()
        interactions = getattr(client, "interactions", None)
        if interactions is None or not callable(getattr(interactions, "create", None)):
            raise ProviderError(
                "Winner videos need a newer google-genai package. Run: pip install --upgrade google-genai"
            )
        images = [request.picture, *request.references]
        log.info("Starting Gemini Omni video generation: the picture as its %s frame, with %s photos",
                 request.frame, len(request.references))
        try:
            interaction = interactions.create(
                model=str(self.setting("google_video_model")),
                input=[
                    *({"type": "image", "data": base64.b64encode(image.data).decode("ascii"), "mime_type": _mime(image)}
                      for image in images),
                    {"type": "text", "text": rename_images(request.prompt, _omni_image_names)},
                ],
                store=False,
                generation_config={"max_output_tokens": VIDEO_MAX_OUTPUT_TOKENS},
                response_modalities=["video"],
                response_format={
                    "type": "video",
                    "duration": f"{self.seconds()}s",
                    "aspect_ratio": str(self.setting("google_video_aspect_ratio") or "16:9"),
                    "resolution": str(self.setting("google_video_resolution") or "720p"),
                },
                timeout=VIDEO_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            raise self._wrap(exc) from exc

        text_parts: list[str] = []
        video_data = None
        for step in getattr(interaction, "steps", None) or []:
            if getattr(step, "type", None) != "model_output":
                continue
            for part in getattr(step, "content", None) or []:
                if getattr(part, "type", None) == "text" and getattr(part, "text", None):
                    text_parts.append(part.text)
                elif getattr(part, "type", None) == "video" and getattr(part, "data", None):
                    video_data = part.data
        detail = " ".join(text_parts).strip()[:1000]
        status = getattr(interaction, "status", None)
        if status and status != "completed":
            raise ProviderError(f"Gemini video generation ended with status {status}" + (f": {detail}" if detail else "."))
        if not video_data:
            raise ProviderError("No video returned from Gemini" + (f": {detail}" if detail else "."))
        try:
            video_bytes = base64.b64decode(video_data, validate=True)
        except (binascii.Error, ValueError, TypeError) as exc:
            raise ProviderError("Gemini returned invalid video data.") from exc
        if not video_bytes:
            raise ProviderError("Gemini returned an empty video.")
        return video_bytes


def _omni_image_names(numbers: list[int], plural: bool) -> str | None:
    """Omni's guide names images by their place, in plain words: "the first image", "the second and third images"."""
    if any(not 0 < number < len(ORDINALS) for number in numbers):
        return None
    return "the " + join_words([ORDINALS[number] for number in numbers]) + (" images" if len(numbers) > 1 else " image")


def _mime(image: ImageInput) -> str:
    """What Omni takes: PNG, JPEG or WebP (the game's pictures and photos are one of those)."""
    mime = (image.mime_type or "").lower()
    return mime if mime in ("image/png", "image/jpeg", "image/webp") else "image/jpeg"


def _name(value: Any) -> str:
    """An enum the SDK gives (or a value it doesn't know yet) as its name: "IMAGE_SAFETY"."""
    return str(getattr(value, "value", value) or "").strip().upper() if value is not None else ""


def _api_error(exc: Exception, status: int, state: str, message: str, code: str = "") -> ProviderError:
    """A failed Gemini request (HTTP ``status``, its status word ``state``, Google's ``message`` and error ``code``):
    a safety refusal, a passing problem, or what stands in the way."""
    refused = _refusal(status, message, code)
    if refused is not None:
        return refused
    problem = _problem_of(status, state, message)
    # Pictures without billing (Google has no free tier for them) or a spending cap: trying again won't help.
    if status in TRANSIENT_CODES and problem not in (NO_PAYMENT, NO_BALANCE, SPEND_LIMIT):
        return TransientProviderError(f"Gemini request failed: {exc}")
    return ProviderError(f"Gemini request failed: {exc}", problem=problem)


def _refusal(status: int, message: str, code: str = "") -> ContentBlocked | None:
    """Gemini's safety system refusing a request, as a 400 says it: the prompt or its images ("Input blocked: …", and
    Omni's ``prohibited_content`` and ``content_blocked``), or a finished video it threw away (Omni's ``safety``: "The
    video was filtered out…"). None: it isn't one."""
    lowered = message.lower()
    code = code.strip().lower()
    if status != 400:
        return None
    if code == "safety" or "filtered out" in lowered:
        stage = BLOCKED_OUTPUT
    elif code in ("prohibited_content", "content_blocked") or _input_blocked(lowered):
        stage = BLOCKED_INPUT
    else:
        return None
    categories = [words for phrase, words in REFUSAL_WORDS.items() if phrase in lowered or phrase == code]
    what = "the prompt" if stage == BLOCKED_INPUT else "the finished video" if "video" in lowered else "the finished picture"
    # Its answer links its policy and a feedback form, in Markdown: the words alone read better on a player's screen.
    plain = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", " ".join(message.split()))
    plain = re.sub(r"\s*If you think this was an error, send feedback\.", "", plain).strip()
    return ContentBlocked(f"Google's safety filter blocked {what}: {plain}"[:500], stage=stage, categories=categories)


# What a refusal says about why, in the categories' words (``ContentBlocked.categories``): Omni's answers and codes.
REFUSAL_WORDS = {
    "real people": REAL_PEOPLE,
    "sensitive words": "sensitive words",
    "prohibited_content": "prohibited content",
    "prohibited content": "prohibited content",
}


def _input_blocked(message: str) -> bool:
    """Whether a 400 from Gemini is its safety system refusing the prompt ("Input blocked: …", "Request blocked due
    to prohibited content guidelines.")."""
    lowered = message.lower()
    return "input blocked" in lowered or "blocked due to safety" in lowered or "blocked due to prohibited" in lowered


def _blocked(stage: str, reason: str, message: Any, ratings: Any) -> ContentBlocked:
    """What Gemini's safety system refused (the prompt or the finished picture) and why: the reason when it says why
    by itself, and the filters that blocked it."""
    categories = [BLOCK_REASON_WORDS[reason]] if reason in BLOCK_REASON_WORDS else []
    for rating in ratings or []:
        category = _name(getattr(rating, "category", None)).removeprefix("HARM_CATEGORY_")
        if getattr(rating, "blocked", False) and category:
            categories.append(category.lower().replace("_", " "))
    what = "the prompt" if stage == BLOCKED_INPUT else "the finished picture"
    detail = " ".join(str(message or "").split())[:300]
    text = f"Google's safety filter blocked {what} ({reason or 'no reason given'})" + (f": {detail}" if detail else ".")
    return ContentBlocked(text, stage=stage, categories=categories)


def test_google(
    setting: SettingGetter, session_factory: Callable[[], requests.Session] = requests.Session
) -> KeyCheck:
    """A real but tiny request: the text model writes one word (a fraction of a cent, or free).

    It goes straight to the REST API, so it works even before google-genai is installed.
    """
    api_key = str(setting("google_api_key") or "").strip()
    if not api_key:
        return KeyCheck(False, Msg("No Google AI API key saved yet."))
    model = str(setting("google_text_model") or "").strip().removeprefix("models/")
    if not model:
        return KeyCheck(False, Msg("Set a Google text model under Models and picture settings first."))
    request_data = {
        "contents": [{"role": "user", "parts": [{"text": KEY_TEST_PROMPT}]}],
        "generationConfig": {"maxOutputTokens": KEY_TEST_MAX_TOKENS},
    }
    session = session_factory()
    session.headers.update({"x-goog-api-key": api_key})
    try:
        response = session.post(
            f"{REST_API}/models/{quote(model, safe='')}:generateContent",
            json=request_data,
            timeout=KEY_TEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        return KeyCheck(False, Msg("Could not reach Google AI: {detail}", detail=str(exc)), UNREACHABLE)
    finally:
        session.close()

    try:
        payload = response.json()
    except ValueError:
        payload = None
    if response.status_code >= 400 or not isinstance(payload, dict):
        return _test_problem(response, payload, model)
    chunks = []
    for candidate in payload.get("candidates") or []:
        content = candidate.get("content") if isinstance(candidate, dict) else None
        for part in (content or {}).get("parts") or []:
            if isinstance(part, dict) and not part.get("thought") and isinstance(part.get("text"), str):
                chunks.append(part["text"])
    answer = " ".join(chunks).strip()
    works = (
        Msg("It works: {model} answered “{answer}”. The key is valid and can write text.", model=model, answer=short_answer(answer))
        if answer else Msg("It works: {model} answered. The key is valid and can write text.", model=model)
    )
    return KeyCheck(True, join(
        works,
        Msg("Pictures and winner videos also need billing turned on for the key's project."),
        "" if google_sdk_installed() else Msg("Install the google-genai package too: run pip install google-genai and restart."),
    ))


def _test_problem(response: requests.Response, payload: Any, model: str) -> KeyCheck:
    """Say what a failed key test means, in plain words, and what stands in the way."""
    error = payload.get("error") if isinstance(payload, dict) else None
    error = error if isinstance(error, dict) else {}
    message = str(error.get("message") or "").strip()
    state = str(error.get("status") or "").strip().upper()
    reasons = " ".join(str(item.get("reason") or "") for item in error.get("details") or [] if isinstance(item, dict))
    status = response.status_code
    if status == 404 or state == "NOT_FOUND":
        return KeyCheck(False, Msg(
            "The key works, but Google has no text model called “{model}” for it. "
            "Check the model name under Models and picture settings.",
            model=model,
        ))
    problem = _problem_of(status, state, f"{message} {reasons}")
    plain = sentence("google", problem)
    if plain is not None:
        return KeyCheck(False, plain, problem)
    detail = (message or (getattr(response, "text", "") or "").strip())[:300] or Msg("no details given")
    return KeyCheck(False, Msg("Google answered with status {status}: {detail}", status=str(status), detail=detail), problem)


def _problem_of(status: int, state: str, message: str) -> str:
    """What stands in the way, from a Gemini API error's HTTP status, its status word (``RESOURCE_EXHAUSTED``…) and
    its words, reasons included (``base.PROBLEMS``), or "".

    Google has no free tier for pictures or videos: without billing a picture is refused as a used-up free quota
    ("generate_content_free_tier_requests, limit: 0"), which billing fixes, so it reads as ``NO_PAYMENT``."""
    words = message.lower()
    state = state.upper()
    if "api_key_invalid" in words or "api key not valid" in words or "api key expired" in words or "leaked" in words:
        return WRONG_KEY
    if status == 401 or state == "UNAUTHENTICATED":
        return WRONG_KEY
    if status == 402:
        return NO_BALANCE
    if "free_tier_verification" in words or "must be verified before it can use the gemini api free tier" in words:
        return VERIFY_PHONE
    if "location is not supported" in words or "not supported in your country" in words:
        return NOT_IN_COUNTRY
    if status == 429 or state == "RESOURCE_EXHAUSTED":
        if "free_tier" in words or "free tier" in words:
            return NO_PAYMENT
        if "spend" in words:
            return SPEND_LIMIT
        return BUSY
    if status == 403 or state == "PERMISSION_DENIED":
        if "billing" in words or "prepay" in words or "balance" in words:
            return NO_BALANCE
        if "verif" in words:
            return VERIFY_IDENTITY
        return NO_ACCESS
    if status >= 500:
        return BUSY
    return ""
