"""xAI (Grok): text through the Responses API, pictures through the Images API and winner videos through the
Videos API, all with raw ``requests`` like the OpenAI adapter. Grok is an alternative to OpenAI and Google,
never the default.

- **Text** sends the system prompt as a ``system`` message first in ``input``, and asks xAI not to store the
  answer (``store``: xAI keeps responses for 30 days otherwise, and the game never reads them back).
- **Pictures** with people or a style's reference pictures go to the edits endpoint, as base64 data URLs in
  a JSON body: one image as ``image``, several as ``images``, at most five (``max_references``). xAI names
  several images ``<IMAGE_0>``, ``<IMAGE_1>``…, while the game's prompts call them "input image 1",
  "input image 2"… (the original game's people-reference format), so a closing line maps one to the other.
- **A winner video** is a job: the request returns an id, the job is polled until it's done, and the video
  is downloaded from the temporary address it gives (a plain link: the API key isn't sent there). The winning
  picture is the first of the ``reference_images`` (AI's plan always makes it a reference), or it's pinned as the
  first frame (``image``: the original way) or the last (``last_frame``), as ``VideoRequest.frame`` says; the photos
  of the people in it are reference images too, up to 14 images in all on ``grok-imagine-video-1.5``. xAI tags reference images ``<IMAGE_0>``,
  ``<IMAGE_1>``… by place (a pinned first frame takes ``<IMAGE_0>``; a pinned last frame has no tag), while the
  game's video prompts call them "image 1" (the picture), "images 2 and 3"…, so ``video_image_tags`` rewrites them.
- **Moderation** has no setting at xAI (its ``guidelines`` only make chat stricter), so nothing is sent to lower
  it. A picture or video it blocks comes back as ``ContentBlocked``.

Model names, sizes and the video length are editable on the Settings page.
"""

from __future__ import annotations

import base64
import binascii
import io
import logging
import math
import time
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import quote

import requests

from ..i18n import Msg
from .base import (
    BLOCKED_OUTPUT,
    BUSY,
    FRAME_END,
    FRAME_REFERENCE,
    KEY_TEST_MAX_TOKENS,
    KEY_TEST_PROMPT,
    KEY_TEST_TIMEOUT_SECONDS,
    NO_ACCESS,
    NO_BALANCE,
    NOT_IN_COUNTRY,
    SPEND_LIMIT,
    UNREACHABLE,
    WRONG_KEY,
    ContentBlocked,
    ImageInput,
    ImageProvider,
    KeyCheck,
    ProviderError,
    ProviderNotConfigured,
    TextProvider,
    TransientProviderError,
    VideoProvider,
    VideoRequest,
    is_safety_error,
    join_words,
    rename_images,
    short_answer,
)
from .problems import sentence

log = logging.getLogger(__name__)

API_BASE_URL = "https://api.x.ai/v1"  # fixed: the Settings page has no address to change
TEXT_TIMEOUT_SECONDS = 180  # Grok's reasoning models think before they answer
IMAGE_TIMEOUT_SECONDS = 600
MAX_REFERENCES = 5  # xAI's image edits take up to five images
PORTRAIT_ASPECT_RATIO = "1:1"  # AI character portraits use the picture model, square: 1k at 1:1
PORTRAIT_RESOLUTION = "1k"
VIDEO_TIMEOUT_SECONDS = 600  # a video job that isn't done in ten minutes has failed
# grok-imagine-video-1.5 takes up to 14 reference images. The winning picture always counts as one: whether a pinned
# first or last frame counts isn't documented.
MAX_VIDEO_IMAGES = 14
# A video made with reference images or a pinned last frame takes the aspect ratio it's asked for (only plain
# image-to-video keeps the picture's own), and goes up to 720p.
VIDEO_ASPECT_RATIOS = ("1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "21:9", "5:2")
REFERENCE_RESOLUTIONS = ("480p", "720p")
VIDEO_POLL_SECONDS = 5.0
VIDEO_REQUEST_TIMEOUT_SECONDS = 60
VIDEO_DOWNLOAD_TIMEOUT_SECONDS = 300
TRANSIENT_STATUSES = {408, 409, 429, 500, 502, 503, 504}
TRANSIENT_JOB_CODES = {"service_unavailable", "internal_error"}
# xAI doesn't document how it says the prepaid credits ran out (403 or 429), only that requests are refused.
NO_CREDIT_WORDS = ("credit", "spending limit", "billing", "balance", "licenses")

SettingGetter = Callable[[str], Any]


class _XAIBase:
    def __init__(self, setting: SettingGetter, session_factory: Callable[[], requests.Session] = requests.Session):
        self.setting = setting
        self._session_factory = session_factory

    def _session(self) -> requests.Session:
        api_key = str(self.setting("xai_api_key") or "").strip()
        if not api_key:
            raise ProviderNotConfigured(Msg("Add your xAI API key in Settings."))
        session = self._session_factory()
        session.headers.update({"Authorization": f"Bearer {api_key}"})
        return session


class XAITextProvider(_XAIBase, TextProvider):
    id = "xai"
    label = "xAI Grok"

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
        content: list[dict[str, Any]] = [{"type": "input_text", "text": prompt}]
        for image in images or []:
            if image.label:  # which picture this is, right before it
                content.append({"type": "input_text", "text": image.label})
            content.append({"type": "input_image", "image_url": _data_url(image), "detail": "high"})
        messages: list[dict[str, Any]] = []
        system_text = (system or "").strip()
        if system_text:
            messages.append({"role": "system", "content": system_text})
        messages.append({"role": "user", "content": content})
        request_data: dict[str, Any] = {"model": str(self.setting("xai_text_model")), "input": messages, "store": False}
        if temperature is not None:
            request_data["temperature"] = temperature
        if json_mode:
            request_data["text"] = {"format": {"type": "json_object"}}

        session = self._session()
        try:
            response = session.post(f"{API_BASE_URL}/responses", json=request_data, timeout=TEXT_TIMEOUT_SECONDS)
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise TransientProviderError(f"xAI text request failed: {exc}", problem=UNREACHABLE) from exc
        except requests.RequestException as exc:
            raise ProviderError(f"xAI text request failed: {exc}") from exc
        finally:
            session.close()
        _raise_for_status(response, "text")
        payload = _json(response, "text")
        status = payload.get("status")
        if status and status != "completed":
            details = payload.get("incomplete_details") or {}
            reason = details.get("reason", "") if isinstance(details, dict) else str(details)
            raise ProviderError(f"xAI text response ended with status {status}" + (f": {reason}" if reason else "."))
        result = _output_text(payload)
        if not result:
            raise ProviderError("Grok did not return text.")
        return result


class XAIImageProvider(_XAIBase, ImageProvider):
    id = "xai"
    label = "xAI Grok"

    @property
    def max_references(self) -> int:
        return MAX_REFERENCES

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
            aspect_ratio=str(self.setting("xai_image_aspect_ratio") or "4:3"),
            resolution=str(self.setting("xai_image_resolution") or "2k"),
            references=references,
            system_instruction=system_instruction,
            user=user_tag,
        )

    def generate_portrait(self, prompt: str) -> bytes:
        """An AI character's portrait: the picture model, square (the library keeps a 512px copy)."""
        return self._generate(prompt, aspect_ratio=PORTRAIT_ASPECT_RATIO, resolution=PORTRAIT_RESOLUTION)

    def _generate(
        self,
        prompt: str,
        *,
        aspect_ratio: str,
        resolution: str,
        references: list[ImageInput] | None = None,
        system_instruction: str | None = None,
        user: str | None = None,
    ) -> bytes:
        # The Images API has no system instruction, so it opens the prompt (as OpenAI's does).
        full_prompt = "\n\n".join(part.strip() for part in (system_instruction, prompt) if (part or "").strip())
        if not full_prompt:
            raise ProviderError("Cannot generate a picture from an empty prompt.")
        references = references or []
        if len(references) > self.max_references:
            raise ProviderError(f"xAI supports at most {self.max_references} reference images.")
        model = str(self.setting("xai_image_model"))
        request_data: dict[str, Any] = {
            "model": model,
            "prompt": full_prompt,
            "n": 1,
            "response_format": "b64_json",
            "aspect_ratio": aspect_ratio,
            "resolution": resolution,
        }
        if (user or "").strip():
            request_data["user"] = user.strip()[:128]  # type: ignore[union-attr]
        endpoint = "generations"
        if references:
            images = [{"url": _data_url(reference, index), "type": "image_url"} for index, reference in enumerate(references)]
            if len(images) == 1:
                request_data["image"] = images[0]
            else:
                request_data["images"] = images
                request_data["prompt"] = _name_the_images(full_prompt, len(images))
            endpoint = "edits"

        log.info(
            "xAI image request model=%s resolution=%s aspect_ratio=%s references=%s",
            model, resolution, aspect_ratio, len(references),
        )
        session = self._session()
        try:
            response = session.post(f"{API_BASE_URL}/images/{endpoint}", json=request_data, timeout=IMAGE_TIMEOUT_SECONDS)
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise TransientProviderError(f"xAI image request failed: {exc}", problem=UNREACHABLE) from exc
        except requests.RequestException as exc:
            raise ProviderError(f"xAI image request failed: {exc}") from exc
        finally:
            session.close()
        _raise_for_status(response, "image")
        return _image_bytes(_json(response, "image"))


class XAIVideoProvider(_XAIBase, VideoProvider):
    id = "xai"
    label = "xAI Grok Imagine"

    def __init__(
        self,
        setting: SettingGetter,
        session_factory: Callable[[], requests.Session] = requests.Session,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        super().__init__(setting, session_factory)
        self._sleep = sleep
        self._clock = clock

    def max_references(self) -> int:
        return MAX_VIDEO_IMAGES - 1  # the winning picture is one of them

    def seconds(self) -> int:
        return int(self.setting("xai_video_duration_seconds"))

    def generate_video(self, request: VideoRequest) -> bytes:
        """Make the winner video. The winning picture is pinned as its first frame (``image``) or its last
        (``last_frame``), or it's the first reference image, as ``request.frame`` says; the people's photos are
        reference images. Plain image-to-video keeps the picture's aspect ratio by itself (``aspect_ratio`` is ignored
        there); anything else is sent the picture's own, as close as xAI has it, and goes up to 720p."""
        picture = {"url": _data_url(request.picture)}
        references = [{"url": _data_url(photo, index + 1)} for index, photo in enumerate(request.references)]
        request_data: dict[str, Any] = {
            "model": str(self.setting("xai_video_model")),
            "prompt": video_image_tags(request.prompt, request.frame, 1 + len(request.references)),
            "duration": self.seconds(),
            "resolution": str(self.setting("xai_video_resolution") or "720p"),
        }
        if request.frame == FRAME_END:
            request_data["last_frame"] = picture
        elif request.frame == FRAME_REFERENCE:
            references.insert(0, picture)
        else:
            request_data["image"] = picture
        if references:
            request_data["reference_images"] = references
        if references or "image" not in request_data:
            request_data["aspect_ratio"] = _aspect_ratio(request.picture)
            if request_data["resolution"] not in REFERENCE_RESOLUTIONS:
                request_data["resolution"] = REFERENCE_RESOLUTIONS[-1]
        log.info(
            "Starting xAI video generation model=%s duration=%ss: the picture as its %s frame, with %s photos",
            request_data["model"], request_data["duration"], request.frame, len(request.references),
        )
        session = self._session()
        try:
            request_id = self._start(session, request_data)
            address = self._wait(session, request_id)
        finally:
            session.close()
        return self._download(address)

    def _start(self, session: requests.Session, request_data: dict[str, Any]) -> str:
        try:
            response = session.post(
                f"{API_BASE_URL}/videos/generations", json=request_data, timeout=VIDEO_REQUEST_TIMEOUT_SECONDS
            )
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise TransientProviderError(f"xAI video request failed: {exc}") from exc
        except requests.RequestException as exc:
            raise ProviderError(f"xAI video request failed: {exc}") from exc
        _raise_for_status(response, "video")
        request_id = str(_json(response, "video").get("request_id") or "").strip()
        if not request_id:
            raise ProviderError("xAI did not start the video: its answer had no request id.")
        return request_id

    def _wait(self, session: requests.Session, request_id: str) -> str:
        """Poll the job until it's done; the address of the finished video. A check that fails on the way
        (a timeout, a busy server) doesn't end the job: the next one may get through."""
        deadline = self._clock() + VIDEO_TIMEOUT_SECONDS
        url = f"{API_BASE_URL}/videos/{quote(request_id, safe='')}"
        while True:
            self._sleep(VIDEO_POLL_SECONDS)
            try:
                response = session.get(url, timeout=VIDEO_REQUEST_TIMEOUT_SECONDS)
            except requests.RequestException as exc:
                log.warning("Checking on the xAI video failed, checking again: %s", exc)
                response = None
            if response is not None and response.status_code != 202:  # 202: still being made
                try:
                    _raise_for_status(response, "video")
                except TransientProviderError as exc:
                    log.warning("Checking on the xAI video failed, checking again: %s", exc)
                else:
                    payload = _json(response, "video")
                    status = str(payload.get("status") or "").strip().lower()
                    if status == "done":
                        return _video_address(payload)
                    if status == "failed":
                        raise _job_error(payload)
                    if status == "expired":
                        raise ProviderError("xAI's video job expired before it was done.")
            if self._clock() >= deadline:
                raise ProviderError(f"xAI's video wasn't done after {VIDEO_TIMEOUT_SECONDS // 60} minutes.")

    def _download(self, address: str) -> bytes:
        session = self._session_factory()  # a plain session: the address is a download link, not the API
        try:
            response = session.get(address, timeout=VIDEO_DOWNLOAD_TIMEOUT_SECONDS)
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise TransientProviderError(f"Downloading the xAI video failed: {exc}") from exc
        except requests.RequestException as exc:
            raise ProviderError(f"Downloading the xAI video failed: {exc}") from exc
        finally:
            session.close()
        if response.status_code >= 400:
            message = f"Downloading the xAI video failed with status {response.status_code}."
            if response.status_code in TRANSIENT_STATUSES:
                raise TransientProviderError(message)
            raise ProviderError(message)
        data = response.content or b""
        if not data:
            raise ProviderError("xAI returned an empty video.")
        return data


def test_xai(
    setting: SettingGetter, session_factory: Callable[[], requests.Session] = requests.Session
) -> KeyCheck:
    """A real but tiny request: the text model writes one word. That proves the key works, the account has
    credits and it can use the text model the game is set to. It costs a fraction of a cent."""
    api_key = str(setting("xai_api_key") or "").strip()
    if not api_key:
        return KeyCheck(False, Msg("No xAI API key saved yet."))
    model = str(setting("xai_text_model") or "").strip()
    if not model:
        return KeyCheck(False, Msg("Set an xAI text model under Models and picture settings first."))
    request_data = {
        "model": model,
        "input": [{"role": "user", "content": KEY_TEST_PROMPT}],
        "max_output_tokens": KEY_TEST_MAX_TOKENS,
        "store": False,
    }
    session = session_factory()
    session.headers.update({"Authorization": f"Bearer {api_key}"})
    try:
        response = session.post(f"{API_BASE_URL}/responses", json=request_data, timeout=KEY_TEST_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        return KeyCheck(False, Msg("Could not reach xAI: {detail}", detail=str(exc)), UNREACHABLE)
    finally:
        session.close()

    if response.status_code >= 400:
        return _test_problem(response, model)
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        return KeyCheck(False, Msg("xAI answered with status {status}: {detail}", status=str(response.status_code),
                                   detail=Msg("no details given")))
    status = payload.get("status") or "completed"
    if status not in ("completed", "incomplete"):
        return KeyCheck(
            False, Msg("xAI accepted the key, but the test answer ended with status “{status}”. Try again.", status=status)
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


def _test_problem(response: requests.Response, model: str) -> KeyCheck:
    """Say what a failed key test means, in plain words, and what stands in the way. xAI's error bodies aren't
    documented, so this goes by the status and a few words of the message."""
    code, message = _error_parts(response)
    status = response.status_code
    words = f"{code} {message}".lower()
    if status == 404 or ("model" in words and ("not found" in words or "not exist" in words)):
        return KeyCheck(False, Msg(
            "The key works, but this account can't use the text model “{model}”. "
            "Check the model name under Models and picture settings.",
            model=model,
        ))
    problem = _problem_of(status, words)
    plain = sentence("xai", problem)
    if plain is not None:
        return KeyCheck(False, plain, problem)
    return KeyCheck(False, Msg("xAI answered with status {status}: {detail}", status=str(status),
                               detail=message[:300] or Msg("no details given")), problem)


def _problem_of(status: int, words: str) -> str:
    """What stands in the way, from an xAI error's status and lower-cased words (``base.PROBLEMS``), or ""."""
    if status == 401 or (status == 400 and ("api key" in words or "api-key" in words)):  # a wrong key can be a 400
        return WRONG_KEY
    if "spending limit" in words:
        return SPEND_LIMIT
    if _no_credit(words):
        return NO_BALANCE
    if "country" in words or "region" in words:
        return NOT_IN_COUNTRY
    if status == 403 or "permission" in words:
        return NO_ACCESS
    if status in TRANSIENT_STATUSES:
        return BUSY
    return ""


# ----------------------------------------------------------------- helpers
def _no_credit(words: str) -> bool:
    return any(word in words for word in NO_CREDIT_WORDS)


def _error_parts(response: requests.Response) -> tuple[str, str]:
    """``(code, message)`` of an xAI error, whatever the body's shape: ``{"code", "error"}`` with the message as
    text, an ``error`` object with ``code`` and ``message``, or plain text."""
    try:
        payload = response.json()
    except ValueError:
        payload = None
    code = message = ""
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            code = str(error.get("code") or error.get("type") or "")
            message = str(error.get("message") or "")
        elif error:
            message = str(error)
        code = code or str(payload.get("code") or "")
        message = message or str(payload.get("message") or payload.get("detail") or "")
    message = message or (getattr(response, "text", "") or "")
    return code.strip(), " ".join(message.split())[:500]


def _raise_for_status(response: requests.Response, what: str) -> None:
    """A failed request as a ``TransientProviderError`` (busy, rate limited, timed out) or a ``ProviderError``."""
    if response.status_code < 400:
        return
    code, message = _error_parts(response)
    detail = ": ".join(part for part in (code, message) if part) or "No error details returned."
    text = f"xAI {what} request failed with status {response.status_code}: {detail}"
    headers = getattr(response, "headers", {}) or {}
    retry_after = _retry_after_seconds(headers.get("Retry-After") or headers.get("retry-after"))
    if response.status_code in TRANSIENT_STATUSES and not _no_credit(f"{code} {message}".lower()):
        raise TransientProviderError(text, retry_after=retry_after)
    if response.status_code == 400 and is_safety_error(f"{code} {message}"):
        # Its moderation, which has no setting: "Generated image rejected by content moderation." is a verdict on
        # the picture it made.
        raise ContentBlocked(text, stage=BLOCKED_OUTPUT if "generated" in message.lower() else "")
    raise ProviderError(text, problem=_problem_of(response.status_code, f"{code} {message}".lower()))


def _retry_after_seconds(raw_value: Any) -> float | None:
    try:
        seconds = float(str(raw_value).strip())
    except (TypeError, ValueError):
        return None
    return seconds if seconds >= 0 else None


def _json(response: requests.Response, what: str) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderError(f"xAI returned a non-JSON {what} response (status {response.status_code}).") from exc
    if not isinstance(payload, dict):
        raise ProviderError(f"xAI returned an invalid {what} response.")
    return payload


def _output_text(payload: dict[str, Any]) -> str:
    """The text of a Responses API answer (reasoning items are skipped). A refusal raises ``ProviderError``."""
    chunks: list[str] = []
    for output in payload.get("output") or []:
        if not isinstance(output, dict) or output.get("type") != "message":
            continue
        for part in output.get("content") or []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "refusal":
                raise ProviderError(f"Grok refused the text request: {part.get('refusal') or 'No reason provided.'}")
            if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                chunks.append(part["text"])
    return "\n".join(chunks).strip()


def _data_url(image: ImageInput, index: int = 0) -> str:
    """An image as a base64 data URL. xAI takes JPEG, PNG and WebP; anything else is sent as a PNG."""
    raw = image.data
    if not raw:
        raise ProviderError(f"Image {index + 1} is empty.")
    mime = (image.mime_type or "image/jpeg").lower().split(";", 1)[0]
    if mime not in ("image/jpeg", "image/png", "image/webp"):
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as source:
            converted = io.BytesIO()
            source.convert("RGBA").save(converted, format="PNG")
            raw = converted.getvalue()
        mime = "image/png"
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def _name_the_images(prompt: str, count: int) -> str:
    """The prompt with a closing line that gives each "input image N" (the game's name for it) xAI's own name
    for the attached image, ``<IMAGE_N-1>``."""
    names = ", ".join(f"input image {index + 1} is <IMAGE_{index}>" for index in range(count))
    return f"{prompt}\n\n(The attached images, in order: {names}.)"


def _image_bytes(payload: dict[str, Any]) -> bytes:
    data = payload.get("data")
    first = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else None
    if first is not None and first.get("respect_moderation") is False:  # a verdict on the picture it made
        raise ContentBlocked("xAI's moderation blocked the finished picture.", stage=BLOCKED_OUTPUT)
    encoded = first.get("b64_json") if first else None
    if not encoded or not isinstance(encoded, str):
        raise ProviderError("xAI did not return image data.")
    if encoded.startswith("data:"):
        encoded = encoded.split(",", 1)[-1]
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ProviderError("xAI returned invalid base64 image data.") from exc
    if not image_bytes:
        raise ProviderError("xAI returned an empty image.")
    return image_bytes


def video_image_tags(prompt: str, frame: str, images: int) -> str:
    """The game's video prompts call the request's ``images`` "image 1" (the winning picture), "images 2 and 3"…; xAI
    tags its reference images ``<IMAGE_0>``, ``<IMAGE_1>``… by place. A picture pinned as the first frame takes
    ``<IMAGE_0>``, and so does one sent as the first reference image, so either way image n is ``<IMAGE_n-1>``. A
    pinned last frame has no tag: it's "the closing frame", and the photos start at ``<IMAGE_0>``. A number that
    isn't one of the images stays as it is."""
    shift = 2 if frame == FRAME_END else 1

    def tags(numbers: list[int], plural: bool) -> str | None:
        if any(not 0 < number <= images for number in numbers):
            return None
        names = ["the closing frame" if number == 1 and frame == FRAME_END else f"<IMAGE_{number - shift}>"
                 for number in numbers]
        return join_words(names)

    return rename_images(prompt, tags)


def _aspect_ratio(image: ImageInput) -> str:
    """The aspect ratio xAI has that's closest to the picture's own ("4:3" for the game's pictures)."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(image.data)) as opened:
            width, height = opened.size
    except Exception:  # the picture is checked when it's sent: a ratio never stops the video
        return "16:9"
    shape = math.log(width / height) if width and height else 0.0
    return min(VIDEO_ASPECT_RATIOS, key=lambda ratio: abs(math.log(_ratio(ratio)) - shape))


def _ratio(ratio: str) -> float:
    width, height = ratio.split(":")
    return int(width) / int(height)


def _video_address(payload: dict[str, Any]) -> str:
    video = payload.get("video") if isinstance(payload.get("video"), dict) else {}
    if video.get("respect_moderation") is False:
        raise ContentBlocked("xAI's moderation blocked the finished video.", stage=BLOCKED_OUTPUT)
    address = str(video.get("url") or "").strip()
    if not address.startswith("https://"):
        raise ProviderError("xAI finished the video but gave no address to download it from.")
    return address


def _job_error(payload: dict[str, Any]) -> ProviderError:
    error = payload.get("error") if isinstance(payload.get("error"), dict) else {}
    code = str(error.get("code") or "").strip()
    message = " ".join(str(error.get("message") or "").split())[:500] or "No reason given."
    text = "xAI video generation failed" + (f" ({code})" if code else "") + f": {message}"
    if code in TRANSIENT_JOB_CODES:
        return TransientProviderError(text)
    return ProviderError(text)
