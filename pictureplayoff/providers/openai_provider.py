"""OpenAI: text through the Responses API, pictures through the Images API.

Picture requests are the ones the original PicturePlayoff used in production, plus the least strict moderation
OpenAI allows (``openai_image_moderation``); a picture its safety system refuses says whether it refused the prompt
or the finished picture, and why (``ContentBlocked``). Text requests send the
system prompt as a developer message and ask for detail in bios, votes and commentary (``DETAILED_TASKS``); character
text gets the voice add-on (``prompts.openai_voice_addon``, OpenAI's only).
Model names and picture settings are editable on the Settings page.
"""

from __future__ import annotations

import base64
import binascii
import io
import logging
import re
from collections.abc import Callable, Mapping
from typing import Any

import requests

from ..content import prompts
from ..i18n import Msg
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
    NOT_IN_COUNTRY,
    SPEND_LIMIT,
    UNREACHABLE,
    VERIFY_IDENTITY,
    WRONG_KEY,
    ContentBlocked,
    ImageInput,
    ImageProvider,
    KeyCheck,
    ProviderError,
    ProviderNotConfigured,
    TextProvider,
    TransientProviderError,
    short_answer,
)
from .problems import sentence

log = logging.getLogger(__name__)

API_BASE_URL = "https://api.openai.com/v1"  # fixed: the Settings page has no address to change
TEXT_TIMEOUT_SECONDS = 120
IMAGE_TIMEOUT_SECONDS = 600
PORTRAIT_SIZE = "1024x1024"  # AI character portraits use the picture model at this size
MAX_REFERENCE_BYTES = 50 * 1024 * 1024
TERMINAL_429_CODES = {
    "billing_hard_limit_reached",
    "credit_balance_exhausted",
    "insufficient_quota",
    "organization_spend_limit_exceeded",
    "organization_usage_limit_exceeded",
    "project_spend_limit_exceeded",
}
# A picture the safety system refused: the error says whether it refused the prompt or the finished picture
# (``moderation_details``), and its message names the categories too ("safety_violations=[sexual].").
MODERATION_BLOCKED = "moderation_blocked"
SAFETY_VIOLATIONS = re.compile(r"safety_violations=\[([^\]]*)\]")

# Bios, votes and commentary: OpenAI's models answer as briefly as a prompt allows, so these ask for the most detail
# ("text.verbosity") and let the prompts set the length (a vote's judging thinks it through in its thought_process, and
# its feedback has a word cap of its own). Chat lines are short now, each with its word cap (ai/chatter.py), so they keep
# the model's default, like topics, scenes, styles and deck topics.
DETAILED_TASKS = frozenset({"vote", "observe", "profile"})
# OpenAI's models follow the character prompts to the letter, so its character text also gets the voice add-on.
# A chat line (CHAT_LINE_TASKS, shared with every provider) gets it at the end of the developer message, where it
# outranks the JSON format the system prompt gives: at the end of the user message, the model kept to that format and
# left out the hidden "angle". Votes and commentary have no system prompt, so theirs goes at the end of the request.
# Bios keep their prompt as it is.
# Their answer has "paint" and "music" too.
LOUNGE_TASKS = frozenset({"lounge_hello", "lounge_chat", "lounge_picture", "lounge_style", "lounge_idle"})
JUDGE_TASKS = frozenset({"vote", "observe"})
# OpenAI's prompt cache (GPT-5.6 and later). Only the characters' chat lines have a developer message: the character
# prompt each of a character's lines starts with, the same all game. The breakpoint at its end is the one place a
# request saves to the cache, and later lines read it back at a twentieth of the input price ($0.05 per million tokens
# for GPT-6.1 Terra), each read keeping it 30 minutes more. OpenAI's default (implicit) mode reads it back too, but it
# also saves the rest of each request, which changes every time and is never read again, at the cache-write price
# ($1.25 instead of $1.00). Measured on real chat lines (2026-12-04): both modes read the 1,622-token character prompt
# from the cache, and only the default paid to save the rest. Explicit mode saves nothing else, so a request without a
# developer message isn't cached at all, and neither is a developer message under 1,024 tokens. A model that refuses
# these fields (one chosen with Override, from before GPT-5.6, which caches by itself) is asked again without them.
CACHE_OPTIONS = {"mode": "explicit"}
CACHE_BREAKPOINT = {"mode": "explicit"}

SettingGetter = Callable[[str], Any]


class _OpenAIBase:
    def __init__(self, setting: SettingGetter, session_factory: Callable[[], requests.Session] = requests.Session):
        self.setting = setting
        self._session_factory = session_factory

    def _session(self) -> requests.Session:
        api_key = str(self.setting("openai_api_key") or "").strip()
        if not api_key:
            raise ProviderNotConfigured(Msg("Add your OpenAI API key in Settings."))
        session = self._session_factory()
        session.headers.update({"Authorization": f"Bearer {api_key}"})
        return session


class OpenAITextProvider(_OpenAIBase, TextProvider):
    id = "openai"
    label = "OpenAI"

    def generate(
        self,
        prompt: str,
        *,
        images: list[ImageInput] | None = None,
        system: str | None = None,
        json_mode: bool = False,
        temperature: float | None = None,  # reasoning models reject temperature, so it is not sent
        task: str = "",
        inputs: Mapping[str, str] | None = None,  # only a custom AI's prompt files use them
    ) -> str:
        system_text = (system or "").strip()
        if task in CHAT_LINE_TASKS and system_text:
            addon = prompts.openai_voice_addon(chat_line=True, lounge=task in LOUNGE_TASKS)
            system_text = f"{system_text}\n\n{addon}"
        elif task in JUDGE_TASKS:
            prompt = f"{prompt.rstrip()}\n\n{prompts.openai_voice_addon(chat_line=False)}"
        content: list[dict[str, Any]] = [{"type": "input_text", "text": prompt}]
        for image in images or []:
            if image.label:  # which picture this is, right before it
                content.append({"type": "input_text", "text": image.label})
            encoded = base64.b64encode(image.data).decode("ascii")
            content.append(
                {"type": "input_image", "image_url": f"data:{image.mime_type};base64,{encoded}", "detail": "high"}
            )
        messages: list[dict[str, Any]] = []
        if system_text:
            # First, as a developer message: from GPT-6.2 on, a top-level "instructions" is read after the input. Its
            # end is where the request saves to the prompt cache (CACHE_BREAKPOINT).
            messages.append({"role": "developer", "content": [
                {"type": "input_text", "text": system_text, "prompt_cache_breakpoint": dict(CACHE_BREAKPOINT)}
            ]})
        messages.append({"role": "user", "content": content})
        request_data: dict[str, Any] = {
            "model": self.setting("openai_text_model"),
            "input": messages,
            "prompt_cache_options": dict(CACHE_OPTIONS),
        }
        text_options: dict[str, Any] = {}
        if task in DETAILED_TASKS:
            text_options["verbosity"] = "high"
        if json_mode:
            text_options["format"] = {"type": "json_object"}
        if text_options:
            request_data["text"] = text_options

        response, payload = self._send(request_data)
        for _refused in range(2):  # an older model may refuse text.verbosity, the cache fields, or both (one at a time)
            if "verbosity" in request_data.get("text", {}) and _rejects_verbosity(response, payload):
                log.info("The text model %s has no text.verbosity; asking again without it", request_data["model"])
                request_data = _without_verbosity(request_data)
            elif "prompt_cache_options" in request_data and _rejects_cache_fields(response, payload):
                log.info("The text model %s takes no prompt-cache fields; asking again without them", request_data["model"])
                request_data = _without_cache_fields(request_data)
            else:
                break
            response, payload = self._send(request_data)
        error = payload.get("error")
        if response.status_code >= 400 or error:
            detail = error.get("message") if isinstance(error, dict) else error
            message = (
                f"OpenAI text request failed with status {response.status_code}: "
                f"{str(detail or response.text or 'Unknown error')[:500]}"
            )
            code = str(error.get("code") or "").strip().lower() if isinstance(error, dict) else ""
            kind = str(error.get("type") or "").strip().lower() if isinstance(error, dict) else ""
            problem = _problem_of(response.status_code, code, kind, str(detail or ""))
            if problem not in (NO_BALANCE, SPEND_LIMIT) and (
                response.status_code in (408, 409, 429) or response.status_code >= 500
            ):
                raise TransientProviderError(message)
            raise ProviderError(message, problem=problem)
        status = payload.get("status")
        if status and status != "completed":
            details = payload.get("incomplete_details") or {}
            reason = details.get("reason", "") if isinstance(details, dict) else str(details)
            raise ProviderError(f"OpenAI text response ended with status {status}" + (f": {reason}" if reason else "."))

        _log_cache(request_data["model"], task, payload)
        result = _output_text(payload)
        if not result:
            raise ProviderError("OpenAI did not return text.")
        return result

    def _send(self, request_data: dict[str, Any]) -> tuple[requests.Response, dict[str, Any]]:
        """POST one Responses API request; the response and its JSON body."""
        session = self._session()
        try:
            response = session.post(f"{API_BASE_URL}/responses", json=request_data, timeout=TEXT_TIMEOUT_SECONDS)
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise TransientProviderError(f"OpenAI text request failed: {exc}", problem=UNREACHABLE) from exc
        except requests.RequestException as exc:
            raise ProviderError(f"OpenAI text request failed: {exc}") from exc
        finally:
            session.close()
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(f"OpenAI returned a non-JSON text response (status {response.status_code}).") from exc
        if not isinstance(payload, dict):
            raise ProviderError("OpenAI returned an invalid text response.")
        return response, payload


class OpenAIImageProvider(_OpenAIBase, ImageProvider):
    id = "openai"
    label = "OpenAI"

    @property
    def max_references(self) -> int:
        return 16  # the Images API takes up to 16 images to edit

    def generate_scene(
        self,
        prompt: str,
        *,
        references: list[ImageInput] | None = None,
        system_instruction: str | None = None,
        user_tag: str | None = None,
    ) -> bytes:
        return self._generate(
            prompt,
            model=str(self.setting("openai_image_model")),
            size=str(self.setting("openai_image_size")),
            references=references,
            system_instruction=system_instruction,
            safety_identifier=user_tag,
        )

    def generate_portrait(self, prompt: str) -> bytes:
        """An AI character's portrait: the picture model, square (the library keeps a 512px copy)."""
        return self._generate(prompt, model=str(self.setting("openai_image_model")), size=PORTRAIT_SIZE)

    def _generate(
        self,
        prompt: str,
        *,
        model: str,
        size: str,
        references: list[ImageInput] | None = None,
        system_instruction: str | None = None,
        safety_identifier: str | None = None,
    ) -> bytes:
        full_prompt = "\n\n".join(part.strip() for part in (system_instruction, prompt) if (part or "").strip())
        if not full_prompt:
            raise ProviderError("Cannot generate a picture from an empty prompt.")
        references = references or []
        if len(references) > self.max_references:
            raise ProviderError(f"OpenAI supports at most {self.max_references} reference images.")

        request_data: dict[str, Any] = {
            "model": model,
            "prompt": full_prompt,
            "quality": str(self.setting("openai_image_quality") or "high"),
            "size": size,
            "output_format": "png",
            "background": "opaque",
            "moderation": str(self.setting("openai_image_moderation") or "low"),  # low: the least strict there is
            "n": 1,
        }
        complexity = str(self.setting("openai_image_complexity") or "").strip()
        if complexity:
            request_data["complexity"] = complexity
        if (safety_identifier or "").strip():
            request_data["safety_identifier"] = safety_identifier.strip()[:128]  # type: ignore[union-attr]

        log.info(
            "OpenAI image request model=%s size=%s quality=%s references=%s",
            model,
            size,
            request_data["quality"],
            len(references),
        )
        session = self._session()
        try:
            if references:
                files = [
                    ("image[]", _prepare_reference(reference, index)) for index, reference in enumerate(references)
                ]
                response = session.post(
                    f"{API_BASE_URL}/images/edits",
                    data={key: str(value) for key, value in request_data.items()},
                    files=files,
                    timeout=IMAGE_TIMEOUT_SECONDS,
                )
            else:
                response = session.post(
                    f"{API_BASE_URL}/images/generations", json=request_data, timeout=IMAGE_TIMEOUT_SECONDS
                )
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise TransientProviderError(f"OpenAI image request failed: {exc}", problem=UNREACHABLE) from exc
        except requests.RequestException as exc:
            raise ProviderError(f"OpenAI image request failed: {exc}") from exc
        finally:
            session.close()

        _raise_for_image_response(response)
        return _image_bytes(response)


def test_openai(
    setting: SettingGetter, session_factory: Callable[[], requests.Session] = requests.Session
) -> KeyCheck:
    """A real but tiny request: the text model writes one word.

    Listing models only shows that a key exists. Writing text also proves that the account
    has credit and can use the text model the game is set to. It costs a fraction of a cent.
    """
    api_key = str(setting("openai_api_key") or "").strip()
    if not api_key:
        return KeyCheck(False, Msg("No OpenAI API key saved yet."))
    model = str(setting("openai_text_model") or "").strip()
    if not model:
        return KeyCheck(False, Msg("Set an OpenAI text model under Models and picture settings first."))
    request_data = {
        "model": model,
        "input": [{"role": "user", "content": [{"type": "input_text", "text": KEY_TEST_PROMPT}]}],
        "max_output_tokens": KEY_TEST_MAX_TOKENS,
    }
    session = session_factory()
    session.headers.update({"Authorization": f"Bearer {api_key}"})
    try:
        response = session.post(f"{API_BASE_URL}/responses", json=request_data, timeout=KEY_TEST_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        return KeyCheck(False, Msg("Could not reach OpenAI: {detail}", detail=str(exc)), UNREACHABLE)
    finally:
        session.close()

    try:
        payload = response.json()
    except ValueError:
        payload = None
    error = payload.get("error") if isinstance(payload, dict) else None
    if response.status_code >= 400 or error or not isinstance(payload, dict):
        return _test_problem(response, error, model)
    status = payload.get("status") or "completed"
    if status not in ("completed", "incomplete"):
        return KeyCheck(
            False, Msg("OpenAI accepted the key, but the test answer ended with status “{status}”. Try again.", status=status)
        )
    # "incomplete" (it ran out of tokens while thinking) still means the model ran and was billed.
    try:
        answer = _output_text(payload)
    except ProviderError:
        answer = ""
    if answer:
        return KeyCheck(True, Msg(
            "It works: {model} answered “{answer}”. The key is valid and the account has credit.",
            model=model, answer=short_answer(answer),
        ))
    return KeyCheck(True, Msg("It works: {model} answered. The key is valid and the account has credit.", model=model))


def _test_problem(response: requests.Response, error: Any, model: str) -> KeyCheck:
    """Say what a failed key test means, in plain words, and what stands in the way."""
    code = kind = detail = ""
    if isinstance(error, dict):
        code = str(error.get("code") or "").strip().lower()
        kind = str(error.get("type") or "").strip().lower()
        detail = str(error.get("message") or "").strip()
    elif error:
        detail = str(error).strip()
    status = response.status_code
    if code == "model_not_found":
        return KeyCheck(False, Msg(
            "The key works, but this account can't use the text model “{model}”. "
            "Check the model name under Models and picture settings.",
            model=model,
        ))
    problem = _problem_of(status, code, kind, detail)
    plain = sentence("openai", problem)
    if plain is not None:
        return KeyCheck(False, plain, problem)
    detail = (detail or (getattr(response, "text", "") or "").strip())[:300] or Msg("no details given")
    return KeyCheck(False, Msg("OpenAI answered with status {status}: {detail}", status=str(status), detail=detail), problem)


SPEND_LIMIT_CODES = {
    "api_key_spend_limit_exceeded",
    "billing_hard_limit_reached",
    "organization_spend_limit_exceeded",
    "organization_usage_limit_exceeded",
    "project_spend_limit_exceeded",
}


def _problem_of(status: int, code: str, kind: str, message: str) -> str:
    """What stands in the way, from an OpenAI error's status, code, type and words (``base.PROBLEMS``), or ""."""
    words = f"{code} {kind} {message}".lower()
    if status == 401 or code == "invalid_api_key":
        return WRONG_KEY
    if code in ("insufficient_quota", "credit_balance_exhausted") or kind == "insufficient_quota":
        return NO_BALANCE
    if code in SPEND_LIMIT_CODES:
        return SPEND_LIMIT
    if "verif" in words and ("organization" in words or "verified" in words):
        return VERIFY_IDENTITY
    if code == "unsupported_country_region_territory" or "country, region, or territory" in words:
        return NOT_IN_COUNTRY
    if status == 403:
        return NO_ACCESS
    if status in (408, 409, 429) or status >= 500:
        return BUSY
    return ""


# ----------------------------------------------------------------- helpers
def _refused_for(response: requests.Response, payload: dict[str, Any], name: str) -> bool:
    """Whether OpenAI refused the request (400) over a field whose name has ``name`` in it."""
    error = payload.get("error")
    if response.status_code != 400 or not isinstance(error, dict):
        return False
    return name in f"{error.get('param') or ''} {error.get('message') or ''}".lower()


def _rejects_verbosity(response: requests.Response, payload: dict[str, Any]) -> bool:
    """Whether OpenAI refused the request because the model has no ``text.verbosity`` (models before GPT-5)."""
    return _refused_for(response, payload, "verbosity")


def _rejects_cache_fields(response: requests.Response, payload: dict[str, Any]) -> bool:
    """Whether OpenAI refused the request's prompt-cache fields (``prompt_cache_options``, ``prompt_cache_breakpoint``):
    a model from before GPT-5.6, whose cache works by itself."""
    return _refused_for(response, payload, "prompt_cache")


def _without_verbosity(request_data: dict[str, Any]) -> dict[str, Any]:
    """The same request without ``text.verbosity`` (its JSON format stays)."""
    data = {key: value for key, value in request_data.items() if key != "text"}
    text = {key: value for key, value in request_data.get("text", {}).items() if key != "verbosity"}
    if text:
        data["text"] = text
    return data


def _without_cache_fields(request_data: dict[str, Any]) -> dict[str, Any]:
    """The same request without its prompt-cache fields: the options, and the developer message's breakpoint."""
    data = {key: value for key, value in request_data.items() if key != "prompt_cache_options"}
    data["input"] = [
        {**message, "content": [
            {key: value for key, value in part.items() if key != "prompt_cache_breakpoint"} for part in message["content"]
        ]}
        for message in request_data["input"]
    ]
    return data


def _log_cache(model: str, task: str, payload: dict[str, Any]) -> None:
    """How much of the request OpenAI read from its prompt cache and saved to it (``--log-level debug``)."""
    usage = payload.get("usage")
    details = usage.get("input_tokens_details") if isinstance(usage, dict) else None
    if not isinstance(details, dict):
        return
    log.debug(
        "OpenAI %s %s: %s input tokens, %s read from the prompt cache, %s saved to it",
        model, task or "text", usage.get("input_tokens"), details.get("cached_tokens") or 0,
        details.get("cache_write_tokens") or 0,
    )


def _output_text(payload: dict[str, Any]) -> str:
    """The text of a Responses API answer. A refusal raises ``ProviderError``."""
    chunks: list[str] = []
    for output in payload.get("output") or []:
        if not isinstance(output, dict) or output.get("type") != "message":
            continue
        for part in output.get("content") or []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "refusal":
                raise ProviderError(f"OpenAI refused the text request: {part.get('refusal') or 'No reason provided.'}")
            if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                chunks.append(part["text"])
    return "\n".join(chunks).strip()


def _raise_for_image_response(response: requests.Response) -> None:
    if response.status_code < 400:
        return
    detail = ""
    error_code = ""
    error_type = ""
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            error_code = str(error.get("code") or "").strip().lower()
            error_type = str(error.get("type") or "").strip().lower()
            parts = [str(error.get(key) or "").strip() for key in ("code", "type", "message")]
            detail = ": ".join(part for part in parts if part)
        elif error:
            detail = str(error).strip()
    if not detail:
        detail = (getattr(response, "text", "") or "").strip()
    if len(detail) > 500:
        detail = detail[:500] + "..."
    message = f"OpenAI image request failed with status {response.status_code}: {detail or 'No error details returned.'}"
    headers = getattr(response, "headers", {}) or {}
    request_id = str(headers.get("x-request-id") or headers.get("X-Request-Id") or "").strip()
    if request_id:
        message = f"{message} (request ID: {request_id})"
    if error_code == MODERATION_BLOCKED:
        raise _blocked(payload, message)

    retry_after = _retry_after_seconds(headers.get("Retry-After") or headers.get("retry-after"))
    terminal_429 = response.status_code == 429 and (
        error_code in TERMINAL_429_CODES or error_type == "insufficient_quota"
    )
    transient_429 = response.status_code == 429 and not terminal_429 and (
        error_type == "rate_limit_error" or error_code == "slow_down" or "rate_limit" in error_code
        or retry_after is not None
    )
    if response.status_code in {408, 409} or response.status_code >= 500 or transient_429:
        raise TransientProviderError(message, retry_after=retry_after)
    problem = _problem_of(response.status_code, error_code, error_type, detail)
    raise ProviderError(message, problem=problem)


def _blocked(payload: dict[str, Any], message: str) -> ContentBlocked:
    """A picture OpenAI's safety system refused, with what it refused (the prompt or the finished picture) and why,
    as far as the error says."""
    error = payload.get("error") if isinstance(payload.get("error"), dict) else {}
    details = error.get("moderation_details") or payload.get("moderation_details")
    details = details if isinstance(details, dict) else {}
    stage = str(details.get("moderation_stage") or "").strip().lower()
    found = details.get("categories")
    categories = [str(item) for item in found] if isinstance(found, list) else []
    if not categories:
        named = SAFETY_VIOLATIONS.search(str(error.get("message") or ""))
        categories = [part.strip(" '\"") for part in named.group(1).split(",")] if named else []
    what = {BLOCKED_INPUT: "the prompt", BLOCKED_OUTPUT: "the finished picture"}.get(stage, "the picture")
    reasons = ", ".join(item for item in categories if item.strip())
    return ContentBlocked(
        f"OpenAI's safety system blocked {what}" + (f" ({reasons})" if reasons else "") + f". {message}",
        stage=stage,
        categories=categories,
    )


def _retry_after_seconds(raw_value: Any) -> float | None:
    if raw_value is None:
        return None
    try:
        seconds = float(str(raw_value).strip())
    except (TypeError, ValueError):
        return None
    return seconds if seconds >= 0 else None


def _image_bytes(response: requests.Response) -> bytes:
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderError("OpenAI returned a non-JSON image response.") from exc
    data = payload.get("data") if isinstance(payload, dict) else None
    encoded = data[0].get("b64_json") if isinstance(data, list) and data and isinstance(data[0], dict) else None
    if not encoded:
        raise ProviderError("OpenAI did not return image data.")
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except (binascii.Error, TypeError, ValueError) as exc:
        raise ProviderError("OpenAI returned invalid base64 image data.") from exc
    if not image_bytes:
        raise ProviderError("OpenAI returned an empty image.")
    return image_bytes


def _prepare_reference(image: ImageInput, index: int) -> tuple[str, bytes, str]:
    raw = image.data
    if not raw:
        raise ProviderError(f"Reference image {index + 1} is empty.")
    mime = (image.mime_type or "image/jpeg").lower().split(";", 1)[0]
    extension_by_mime = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
    if mime == "image/gif":
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as source:
            converted = io.BytesIO()
            source.convert("RGBA").save(converted, format="PNG")
            raw = converted.getvalue()
        mime = "image/png"
    extension = extension_by_mime.get(mime)
    if extension is None:
        raise ProviderError(f"Reference image {index + 1} must be a PNG, JPEG, WebP, or GIF file.")
    if len(raw) >= MAX_REFERENCE_BYTES:
        raise ProviderError(f"Reference image {index + 1} must be smaller than 50 MB.")
    stem = (image.filename or f"image_{index}").rsplit(".", 1)[0] or f"image_{index}"
    return f"{stem}{extension}", raw, mime
