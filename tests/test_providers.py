"""Provider adapters: request shapes, error handling and the offline demo."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import re
import wave
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest
from PIL import Image

from pictureplayoff.ai import agents
from pictureplayoff.ai.audio_tags import LAUGH, opens_with
from pictureplayoff.content import prompts
from pictureplayoff.game import videos

# The key checks are imported as modules: pytest would collect a bare test_openai() as a test.
from pictureplayoff.providers import (
    elevenlabs_provider,
    google_provider,
    is_safety_error,
    openai_provider,
    xai_provider,
)
from pictureplayoff.providers.base import (
    ContentBlocked,
    ImageInput,
    MusicIdea,
    MusicSection,
    NoPicture,
    ProviderError,
    ProviderNotConfigured,
    TransientProviderError,
    VideoPerson,
    VideoRequest,
    VoiceNotFound,
    music_feel,
    rename_images,
)
from pictureplayoff.providers.demo_provider import (
    DemoImageProvider,
    DemoMusicProvider,
    DemoTextProvider,
    DemoVoiceProvider,
)
from pictureplayoff.providers.elevenlabs_provider import (
    ElevenLabsMusicProvider,
    ElevenLabsVoiceProvider,
    VoiceLimitReached,
)
from pictureplayoff.providers.openai_provider import OpenAIImageProvider, OpenAITextProvider
from pictureplayoff.providers.queue import MUSIC, SPEECH, VOICE, RequestQueue
from pictureplayoff.providers.xai_provider import XAIImageProvider, XAITextProvider, XAIVideoProvider
from pictureplayoff.settings import SPEC_BY_KEY

SETTINGS = {
    "openai_api_key": "sk-test-key-1234",
    "openai_text_model": "text-model",
    "openai_image_model": "image-model",
    "openai_image_size": "2048x1536",
    "openai_image_quality": "high",
    "openai_image_complexity": "high",
    "google_api_key": "AIza-test-key",
    "google_text_model": "gemini-test",
    "google_image_model": "gemini-image-test",
    "google_video_model": "omni-test",
    "google_video_duration_seconds": 8,
    "google_video_aspect_ratio": "16:9",
    "google_video_resolution": "720p",
    "xai_api_key": "xai-test-key-5678",
    "xai_text_model": "grok-test",
    "xai_image_model": "grok-image-test",
    "xai_image_aspect_ratio": "4:3",
    "xai_image_resolution": "2k",
    "xai_video_model": "grok-video-test",
    "xai_video_duration_seconds": 10,
    "xai_video_resolution": "720p",
    "elevenlabs_api_key": "el-test-key",
    "elevenlabs_tts_model": "eleven_v4_turbo",
    "demo_delay_seconds": 0,
}


def png_bytes(color=(200, 80, 40)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(buffer, "PNG")
    return buffer.getvalue()


class FakeResponse:
    def __init__(self, status: int, payload: Any, headers: dict[str, str] | None = None, content: bytes = b""):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}
        self.text = json.dumps(payload) if payload is not None else ""
        self.content = content or self.text.encode()

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("not JSON")
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f"{self.status_code} error", response=self)


class FakeSession:
    """Records requests instead of sending them."""

    def __init__(self, response: FakeResponse):
        self.response = response
        self.headers: dict[str, str] = {}
        self.calls: list[dict[str, Any]] = []

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"url": url, **kwargs})
        return self.response

    def close(self) -> None:
        pass


class ScriptedSession:
    """Answers each request from ``routes`` (a URL fragment -> a response, or a list used in turn)."""

    def __init__(self, routes: dict[str, FakeResponse | list[FakeResponse]]):
        self.routes = routes
        self.headers: dict[str, str] = {}
        self.calls: list[dict[str, Any]] = []
        self.closed = False

    def _answer(self, method: str, url: str, kwargs: dict[str, Any]) -> FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        for fragment, answer in self.routes.items():
            if fragment in url:
                return answer.pop(0) if isinstance(answer, list) else answer
        raise AssertionError(f"Unexpected request: {method} {url}")

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        return self._answer("GET", url, kwargs)

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        return self._answer("POST", url, kwargs)

    def close(self) -> None:
        self.closed = True


def no_requests() -> ScriptedSession:
    raise AssertionError("No request should be sent")


def make(provider_cls, response: FakeResponse, **overrides: Any):
    values = {**SETTINGS, **overrides}
    session = FakeSession(response)
    return provider_cls(values.get, session_factory=lambda: session), session


def text_payload(text: str) -> dict[str, Any]:
    return {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}


def test_openai_text_request_shape():
    provider, session = make(OpenAITextProvider, FakeResponse(200, text_payload('{"ok": true}')))
    image = ImageInput(data=png_bytes(), mime_type="image/png")
    out = provider.generate("Pick one", images=[image], system="Be fun", json_mode=True, temperature=0.8)
    assert out == '{"ok": true}'
    call = session.calls[0]
    assert call["url"] == "https://api.openai.com/v1/responses"
    body = call["json"]
    assert body["model"] == "text-model"
    # The system prompt comes first, as a developer message (GPT-6.2 reads a top-level "instructions" last).
    assert "instructions" not in body
    assert body["input"][0] == {"role": "developer", "content": [
        {"type": "input_text", "text": "Be fun", "prompt_cache_breakpoint": {"mode": "explicit"}}
    ]}
    assert body["prompt_cache_options"] == {"mode": "explicit"}, "it saves to the prompt cache only at the breakpoint"
    assert body["text"] == {"format": {"type": "json_object"}}, "no task: no verbosity"
    assert "temperature" not in body, "reasoning models reject temperature"
    assert "reasoning" not in body
    assert body["input"][1]["role"] == "user"
    content = body["input"][1]["content"]
    assert content[0] == {"type": "input_text", "text": "Pick one"}
    assert content[1]["image_url"].startswith("data:image/png;base64,")
    assert session.headers["Authorization"] == "Bearer sk-test-key-1234"


def test_openai_saves_only_the_character_prompt_to_its_prompt_cache():
    """A chat line's developer message (the character prompt, the same for all of a character's lines) is the one place
    OpenAI saves to its prompt cache: explicit mode, with a breakpoint at its end. OpenAI's default mode reads the
    character prompt back too, but it also saves the rest of each request, which changes every time, at the cache-write
    price. A request without a developer message isn't cached at all."""
    provider, session = make(OpenAITextProvider, FakeResponse(200, text_payload('{"message": "Hi"}')))
    for task in ("chat", "greeting", "lounge_chat"):
        provider.generate("Say hi", system="You are Dalí", json_mode=True, task=task)
        body = session.calls[-1]["json"]
        assert body["prompt_cache_options"] == {"mode": "explicit"}, task
        developer, user = body["input"]
        assert [part.get("prompt_cache_breakpoint") for part in developer["content"]] == [{"mode": "explicit"}], task
        assert developer["content"][0]["text"].startswith("You are Dalí"), "its voice add-on is saved with it"
        assert all("prompt_cache_breakpoint" not in part for part in user["content"]), "never the part that changes"
    image = ImageInput(data=png_bytes(), mime_type="image/png")
    for task in ("vote", "observe", "topic", "scene", "profile", "music_prompt"):
        provider.generate("Pick one", images=[image], json_mode=True, task=task)
        body = session.calls[-1]["json"]
        assert body["prompt_cache_options"] == {"mode": "explicit"}, task
        assert "prompt_cache_breakpoint" not in json.dumps(body), f"{task}: no breakpoint, so nothing is saved"


def test_openai_text_without_prompt_cache_fields_asks_again():
    """A model from before GPT-5.6 (one chosen with Override), whose cache works by itself, may refuse the prompt-cache
    fields: it gets the same request without them. One that refuses text.verbosity too loses both, one at a time."""

    def refusal(param: str) -> dict[str, Any]:
        return {"error": {"message": f"Unknown parameter: '{param}'.", "type": "invalid_request_error", "param": param,
                          "code": "unknown_parameter"}}

    session = ScriptedSession({"/responses": [
        FakeResponse(400, refusal("prompt_cache_options")), FakeResponse(200, text_payload('{"message": "Hello"}')),
    ]})
    provider = OpenAITextProvider(SETTINGS.get, session_factory=lambda: session)
    assert provider.generate("Say hello", system="Be fun", json_mode=True, task="chat") == '{"message": "Hello"}'
    first, second = (call["json"] for call in session.calls)
    assert "prompt_cache_options" in first and "prompt_cache_options" not in second
    assert second["input"] == [
        {"role": "developer", "content": [{"type": "input_text", "text": first["input"][0]["content"][0]["text"]}]},
        first["input"][1],
    ], "the same messages, without the breakpoint"
    assert second["text"] == first["text"] == {"format": {"type": "json_object"}}

    session = ScriptedSession({"/responses": [
        FakeResponse(400, refusal("text.verbosity")),
        FakeResponse(400, refusal("input[0].content[0].prompt_cache_breakpoint")),
        FakeResponse(200, text_payload('{"bio": "Hi"}')),
    ]})
    provider = OpenAITextProvider(SETTINGS.get, session_factory=lambda: session)
    assert provider.generate("Write a profile", system="Rules", json_mode=True, task="profile") == '{"bio": "Hi"}'
    last = session.calls[-1]["json"]
    assert len(session.calls) == 3 and last["text"] == {"format": {"type": "json_object"}}
    assert "prompt_cache" not in json.dumps(last)


def test_openai_text_logs_what_its_prompt_cache_read_and_saved(caplog):
    """With --log-level debug, each answer says how many of its input tokens OpenAI read from the prompt cache and
    saved to it, so a real game shows whether the cache works."""
    usage = {"input_tokens": 5100, "input_tokens_details": {"cached_tokens": 1900, "cache_write_tokens": 0}}
    provider, _ = make(OpenAITextProvider, FakeResponse(200, {**text_payload('{"message": "Hi"}'), "usage": usage}))
    with caplog.at_level(logging.DEBUG, logger="pictureplayoff.providers.openai_provider"):
        provider.generate("Say hi", system="You are Dalí", json_mode=True, task="chat")
    assert "OpenAI text-model chat: 5100 input tokens, 1900 read from the prompt cache, 0 saved to it" in caplog.text


def test_openai_character_text_asks_for_detail():
    """Bios, votes and commentary ask for the most detail; the prompts set the length. Chat lines are short now (each
    request gives its word cap), so they keep the default, like every other task."""
    provider, session = make(OpenAITextProvider, FakeResponse(200, text_payload('{"message": "Hi"}')))
    for task in ("chat", "greeting", "chime_in", "lounge_chat"):
        provider.generate("Say hi", system="You are Dalí", json_mode=True, task=task)
        assert session.calls[-1]["json"]["text"] == {"format": {"type": "json_object"}}, task
    for task in ("vote", "observe"):
        provider.generate("Pick one", json_mode=True, task=task)
        assert session.calls[-1]["json"]["text"] == {"verbosity": "high", "format": {"type": "json_object"}}, task
    provider.generate("Write a profile", task="profile")
    assert session.calls[-1]["json"]["text"] == {"verbosity": "high"}
    assert session.calls[-1]["json"]["input"] == [
        {"role": "user", "content": [{"type": "input_text", "text": "Write a profile"}]}
    ], "no system prompt: no developer message"
    for task in ("scene", "topic", "art_style", "deck_topics", "voice_prompt"):
        provider.generate("Something else", task=task)
        assert "text" not in session.calls[-1]["json"], task


def test_openai_character_text_gets_the_voice_addon():
    """OpenAI's models follow the character prompts to the letter, so its character text gets the voice add-on:
    a chat line at the end of the developer message (where it outranks the system prompt's JSON format), a vote or
    commentary at the end of the request. Other tasks keep their prompts as they are."""
    provider, session = make(OpenAITextProvider, FakeResponse(200, text_payload('{"message": "Hi"}')))

    def texts() -> list[str]:
        messages = session.calls[-1]["json"]["input"]
        return [part["text"] for message in messages for part in message["content"] if part["type"] == "input_text"]

    for task in ("chat", "greeting", "recap", "final", "chime_in"):
        provider.generate("Say hi", system="You are Dalí", json_mode=True, task=task)
        assert texts() == [f"You are Dalí\n\n{prompts.openai_voice_addon(chat_line=True)}", "Say hi"], task
    assert '"angle"' in prompts.openai_voice_addon(chat_line=True), "a chat line decides what it's for first"
    # A line in the Lounge keeps what a character can do there in its answer.
    for task in ("lounge_hello", "lounge_chat", "lounge_picture", "lounge_style", "lounge_idle"):
        provider.generate("Say hi", system="You are Dalí", json_mode=True, task=task)
        assert texts() == [f"You are Dalí\n\n{prompts.openai_voice_addon(chat_line=True, lounge=True)}", "Say hi"], task
    lounge = prompts.openai_voice_addon(chat_line=True, lounge=True)
    assert '"angle"' in lounge and '"paint":""' in lounge and '"music":false' in lounge

    image = ImageInput(data=png_bytes(), mime_type="image/png")
    for task in ("vote", "observe"):
        provider.generate("Pick one", images=[image], json_mode=True, task=task)
        assert texts() == [f"Pick one\n\n{prompts.openai_voice_addon(chat_line=False)}"], task
    assert '"angle"' not in prompts.openai_voice_addon(chat_line=False), "votes already think first"

    for task in ("profile", "topic", "scene", "memory", "art_style", "deck_topics", "voice_prompt", "lounge_scene", "lounge_diary", ""):
        provider.generate("Something else", system="Rules", task=task)
        assert texts() == ["Rules", "Something else"], task


def test_gemini_character_text_has_no_voice_addon(monkeypatch):
    """The voice add-on is OpenAI's only: Gemini gets the character prompts exactly as they are."""
    seen: dict[str, Any] = {}

    class FakeTypes:
        class Part:
            @staticmethod
            def from_text(text: str) -> dict[str, str]:
                return {"text": text}

            @staticmethod
            def from_bytes(mime_type: str, data: bytes) -> dict[str, int]:
                return {"bytes": len(data)}

        @staticmethod
        def Content(role: str, parts: list[Any]) -> dict[str, Any]:  # noqa: N802 - the SDK's name
            return {"role": role, "parts": parts}

        @staticmethod
        def GenerateContentConfig(**config: Any) -> dict[str, Any]:  # noqa: N802 - the SDK's name
            return config

        @staticmethod
        def SafetySetting(category: str, threshold: str) -> dict[str, str]:  # noqa: N802 - the SDK's name
            return {"category": category, "threshold": threshold}

    class FakeModels:
        @staticmethod
        def generate_content(model: str, contents: list[Any], config: dict[str, Any]) -> Any:
            seen.update(contents=contents, config=config)
            return type("Answer", (), {"text": '{"message": "Hola"}'})()

    monkeypatch.setattr(google_provider, "_sdk", lambda: (None, FakeTypes, None))
    monkeypatch.setattr(google_provider.GoogleTextProvider, "_client", lambda self: type("Client", (), {"models": FakeModels}))
    provider = google_provider.GoogleTextProvider(SETTINGS.get)
    for task in ("chat", "vote"):
        assert provider.generate("Say hi", system="You are Dalí", json_mode=True, task=task) == '{"message": "Hola"}'
        assert seen["config"]["system_instruction"] == [{"text": "You are Dalí"}], task
        assert seen["contents"][0]["parts"] == [{"text": "Say hi"}], task


def test_gemini_chat_lines_think_at_low(monkeypatch):
    """A chat line is short and should come quickly: Gemini thinks at "low" for it (Google's advice for real-time chat).
    Everything else keeps the model's default, and a model without thinking levels is asked again without one."""
    calls: list[dict[str, Any]] = []
    refuse: list[str] = []

    class FakeTypes:
        class Part:
            @staticmethod
            def from_text(text: str) -> dict[str, str]:
                return {"text": text}

        @staticmethod
        def ThinkingConfig(thinking_level: str) -> dict[str, str]:  # noqa: N802 - the SDK's name
            return {"thinking_level": thinking_level}

        @staticmethod
        def Content(role: str, parts: list[Any]) -> dict[str, Any]:  # noqa: N802 - the SDK's name
            return {"role": role, "parts": parts}

        @staticmethod
        def GenerateContentConfig(**config: Any) -> dict[str, Any]:  # noqa: N802 - the SDK's name
            return config

        @staticmethod
        def SafetySetting(category: str, threshold: str) -> dict[str, str]:  # noqa: N802 - the SDK's name
            return {"category": category, "threshold": threshold}

    class FakeModels:
        @staticmethod
        def generate_content(model: str, contents: list[Any], config: dict[str, Any]) -> Any:
            calls.append(dict(config))
            if refuse and "thinking_config" in config:
                raise RuntimeError(refuse[0])
            return type("Answer", (), {"text": '{"message": "Hola"}'})()

    monkeypatch.setattr(google_provider, "_sdk", lambda: (None, FakeTypes, None))
    monkeypatch.setattr(google_provider.GoogleTextProvider, "_client", lambda self: type("Client", (), {"models": FakeModels}))
    provider = google_provider.GoogleTextProvider(SETTINGS.get)
    for task in ("chat", "greeting", "recap", "final", "chime_in", "lounge_chat", "lounge_picture", "lounge_idle"):
        provider.generate("Say hi", system="You are Dalí", json_mode=True, task=task)
        assert calls[-1]["thinking_config"] == {"thinking_level": "low"}, task
    for task in ("vote", "observe", "scene", "topic", "profile", "music_prompt", ""):
        provider.generate("Something else", json_mode=True, task=task)
        assert "thinking_config" not in calls[-1], task

    refuse.append("400 INVALID_ARGUMENT: Thinking level is not supported for this model.")
    count = len(calls)
    assert provider.generate("Say hi", system="You are Dalí", json_mode=True, task="chat") == '{"message": "Hola"}'
    assert len(calls) == count + 2 and "thinking_config" not in calls[-1], "asked again without a thinking level"
    refuse[0] = "500 INTERNAL: something else broke"
    with pytest.raises(ProviderError):
        provider.generate("Say hi", system="You are Dalí", json_mode=True, task="chat")


def test_openai_text_without_verbosity_support_asks_again():
    """A model without text.verbosity (before GPT-5) gets the same request without it."""
    refusal = {
        "error": {
            "message": "Unsupported parameter: 'text.verbosity' is not supported with this model.",
            "type": "invalid_request_error",
            "param": "text.verbosity",
            "code": "unsupported_parameter",
        }
    }
    session = ScriptedSession(
        {"/responses": [FakeResponse(400, refusal), FakeResponse(200, text_payload('{"message": "Hello"}'))]}
    )
    provider = OpenAITextProvider(SETTINGS.get, session_factory=lambda: session)
    out = provider.generate("Say hello", system="Be fun", json_mode=True, task="profile")
    assert out == '{"message": "Hello"}'
    first, second = (call["json"] for call in session.calls)
    assert first["text"] == {"verbosity": "high", "format": {"type": "json_object"}}
    assert second["text"] == {"format": {"type": "json_object"}}
    assert second["input"] == first["input"]

    # Any other refusal is reported as it is, without a second request.
    session = ScriptedSession({"/responses": [FakeResponse(400, {"error": {"message": "bad", "param": "input"}})]})
    provider = OpenAITextProvider(SETTINGS.get, session_factory=lambda: session)
    with pytest.raises(ProviderError):
        provider.generate("Say hello", task="greeting")
    assert len(session.calls) == 1


def test_openai_text_errors():
    provider, _ = make(OpenAITextProvider, FakeResponse(500, {"error": {"message": "boom"}}))
    with pytest.raises(TransientProviderError):
        provider.generate("hi")
    provider, _ = make(OpenAITextProvider, FakeResponse(400, {"error": {"message": "bad"}}))
    with pytest.raises(ProviderError):
        provider.generate("hi")
    provider, _ = make(OpenAITextProvider, FakeResponse(200, text_payload("x")), openai_api_key="")
    with pytest.raises(ProviderNotConfigured):
        provider.generate("hi")


def test_openai_image_generation_without_references():
    encoded = base64.b64encode(png_bytes()).decode()
    provider, session = make(OpenAIImageProvider, FakeResponse(200, {"data": [{"b64_json": encoded}]}))
    data = provider.generate_scene("A teapot at sea", system_instruction="ART STYLE: Photorealistic", user_tag="room-1")
    assert data.startswith(b"\x89PNG")
    call = session.calls[0]
    assert call["url"].endswith("/images/generations")
    body = call["json"]
    assert body["prompt"] == "ART STYLE: Photorealistic\n\nA teapot at sea"
    assert body["model"] == "image-model" and body["size"] == "2048x1536"
    assert body["output_format"] == "png" and body["n"] == 1
    assert body["safety_identifier"] == "room-1"
    assert body["complexity"] == "high"
    assert body["moderation"] == "low", "the least strict moderation OpenAI allows"


def test_portraits_use_the_picture_model_at_1024_square():
    encoded = base64.b64encode(png_bytes()).decode()
    provider, session = make(OpenAIImageProvider, FakeResponse(200, {"data": [{"b64_json": encoded}]}))
    provider.generate_portrait("Mira, smiling")
    body = session.calls[0]["json"]
    assert (body["model"], body["size"]) == ("image-model", "1024x1024"), "no separate portrait model or size"

    google = google_provider.GoogleImageProvider(SETTINGS.get)
    seen: dict[str, Any] = {}
    google._generate = lambda prompt, **kwargs: seen.update(kwargs) or b"png"  # no SDK call
    google.generate_portrait("Mira, smiling")
    assert (seen["model"], seen["aspect_ratio"], seen["image_size"]) == ("gemini-image-test", "1:1", "1K")


def test_openai_image_edit_sends_references_as_multipart():
    encoded = base64.b64encode(png_bytes()).decode()
    provider, session = make(
        OpenAIImageProvider, FakeResponse(200, {"data": [{"b64_json": encoded}]}), openai_image_complexity=""
    )
    refs = [ImageInput(data=png_bytes(), mime_type="image/png", filename="front.png")]
    provider.generate_scene("Derek on stage", references=refs)
    call = session.calls[0]
    assert call["url"].endswith("/images/edits")
    assert [name for name, _ in call["files"]] == ["image[]"]
    assert "complexity" not in call["data"], "an empty complexity is not sent"
    assert call["data"]["moderation"] == "low", "pictures with people in them too"


def test_openai_moderation_is_low_unless_raised_in_settings():
    assert SPEC_BY_KEY["openai_image_moderation"].default == "low"
    encoded = base64.b64encode(png_bytes()).decode()
    provider, session = make(
        OpenAIImageProvider, FakeResponse(200, {"data": [{"b64_json": encoded}]}), openai_image_moderation="auto"
    )
    provider.generate_portrait("Mira, smiling")
    assert session.calls[0]["json"]["moderation"] == "auto"


def test_openai_blocks_say_what_was_blocked_and_why():
    """A refused picture says whether the prompt or the finished picture was refused, and the categories: from
    ``moderation_details``, or from the message when that's all there is. It isn't retried."""
    refusal = "Your request was rejected by the safety system. safety_violations=[sexual]."
    error = {"code": "moderation_blocked", "type": "image_generation_user_error", "message": refusal,
             "moderation_details": {"moderation_stage": "output", "categories": ["sexual"]}}
    provider, _ = make(OpenAIImageProvider, FakeResponse(400, {"error": error}, {"x-request-id": "req_42"}))
    with pytest.raises(ContentBlocked) as info:
        provider.generate_scene("A kiss at sunset")
    blocked = info.value
    assert (blocked.stage, blocked.categories) == ("output", ("sexual",))
    assert str(blocked).startswith("OpenAI's safety system blocked the finished picture (sexual). OpenAI image request")
    assert "req_42" in str(blocked) and not isinstance(blocked, TransientProviderError)

    error = {"code": "moderation_blocked", "message": "Rejected. safety_violations=[violence, self-harm]."}
    provider, _ = make(OpenAIImageProvider, FakeResponse(400, {"error": error}))
    with pytest.raises(ContentBlocked) as info:
        provider.generate_scene("A duel")
    assert (info.value.stage, info.value.categories) == ("", ("violence", "self-harm"))
    assert str(info.value).startswith("OpenAI's safety system blocked the picture (violence, self-harm). ")

    error = {"code": "moderation_blocked", "message": "Rejected.", "moderation_details": {"moderation_stage": "input"}}
    provider, _ = make(OpenAIImageProvider, FakeResponse(400, {"error": error}))
    with pytest.raises(ContentBlocked) as info:
        provider.generate_scene("Something edgy")
    assert (info.value.stage, info.value.categories) == ("input", ())
    assert str(info.value).startswith("OpenAI's safety system blocked the prompt. ")


@pytest.mark.parametrize(
    ("status", "error", "headers", "transient"),
    [
        (429, {"code": "rate_limit_exceeded", "type": "rate_limit_error"}, {}, True),
        (429, {"code": "insufficient_quota", "type": "insufficient_quota"}, {}, False),
        (429, {"code": "", "type": ""}, {"Retry-After": "3"}, True),
        (503, {"message": "overloaded"}, {}, True),
        (400, {"code": "moderation_blocked", "message": "safety"}, {}, False),
    ],
)
def test_openai_image_error_classification(status, error, headers, transient):
    provider, _ = make(OpenAIImageProvider, FakeResponse(status, {"error": error}, headers))
    with pytest.raises(ProviderError) as info:
        provider.generate_scene("x")
    assert isinstance(info.value, TransientProviderError) is transient


# ----------------------------------------------- the Settings page "Test" button
def check(module_check, routes: dict[str, Any], **overrides: Any) -> tuple[bool, str, ScriptedSession]:
    session = ScriptedSession(routes)
    ok, message = module_check({**SETTINGS, **overrides}.get, session_factory=lambda: session)
    return ok, message, session


def test_openai_key_test_asks_the_text_model_for_one_word():
    ok, message, session = check(openai_provider.test_openai, {"/responses": FakeResponse(200, text_payload("Ready."))})
    assert ok, message
    assert "text-model answered “Ready.”" in message and "credit" in message
    call = session.calls[0]
    assert call["url"] == "https://api.openai.com/v1/responses", "a real generation, not a free model list"
    assert call["json"]["model"] == "text-model"
    assert call["json"]["max_output_tokens"] <= 1024, "the test stays cheap"
    assert session.headers["Authorization"] == "Bearer sk-test-key-1234" and session.closed


def test_openai_key_test_counts_an_answer_cut_short():
    cut = {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": []}
    ok, message, _ = check(openai_provider.test_openai, {"/responses": FakeResponse(200, cut)})
    assert ok and "text-model answered." in message, "the model ran and was billed, so the key works"


@pytest.mark.parametrize(
    ("status", "error", "expected", "problem"),
    [
        (401, {"message": "Incorrect API key provided", "code": "invalid_api_key"}, "didn't accept this key", "wrong_key"),
        (429, {"code": "insufficient_quota", "type": "insufficient_quota"}, "balance is empty", "no_balance"),
        (429, {"code": "api_key_spend_limit_exceeded"}, "spending limit is reached", "spend_limit"),
        (429, {"code": "rate_limit_exceeded", "type": "requests"}, "busy", "busy"),
        (400, {"code": "model_not_found", "message": "No such model"}, "can't use the text model “text-model”", ""),
        (403, {"message": "Project does not have access"}, "refused this key", "no_access"),
        (403, {"code": "unsupported_country_region_territory", "message": "Country, region, or territory not supported"},
         "isn't offered in your country", "not_in_country"),
    ],
)
def test_openai_key_test_explains_problems(status, error, expected, problem):
    found = openai_provider.test_openai(
        SETTINGS.get, session_factory=lambda: ScriptedSession({"/responses": FakeResponse(status, {"error": error})})
    )
    ok, message = found
    assert not ok and expected in message
    assert found.problem == problem


def test_key_tests_need_a_saved_key():
    for module_check, key in (
        (openai_provider.test_openai, "openai_api_key"),
        (google_provider.test_google, "google_api_key"),
        (xai_provider.test_xai, "xai_api_key"),
        (elevenlabs_provider.test_elevenlabs, "elevenlabs_api_key"),
    ):
        ok, message = module_check({**SETTINGS, key: ""}.get, session_factory=no_requests)
        assert not ok and "No " in message and "saved yet" in message


def test_google_key_test_asks_the_text_model_for_one_word():
    answer = {"candidates": [{"content": {"parts": [{"text": "Let me think", "thought": True}, {"text": "Ready"}]}}]}
    ok, message, session = check(google_provider.test_google, {":generateContent": FakeResponse(200, answer)})
    assert ok, message
    assert "gemini-test answered “Ready”" in message, "thoughts are not the answer"
    assert "billing" in message, "pictures need billing, which a text test can't see"
    call = session.calls[0]
    assert call["url"] == f"{google_provider.REST_API}/models/gemini-test:generateContent"
    assert call["json"]["generationConfig"]["maxOutputTokens"] <= 1024
    assert session.headers["x-goog-api-key"] == "AIza-test-key"


@pytest.mark.parametrize(
    ("status", "error", "expected", "problem"),
    [
        (400, {"message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT",
               "details": [{"reason": "API_KEY_INVALID"}]}, "didn't accept this key", "wrong_key"),
        (429, {"message": "You exceeded your current quota", "status": "RESOURCE_EXHAUSTED"}, "busy right now", "busy"),
        (429, {"message": "Quota exceeded for metric: generate_content_free_tier_requests, limit: 0",
               "status": "RESOURCE_EXHAUSTED"}, "only after you add a payment card", "no_payment"),
        (403, {"message": "Project must be verified before it can use the Gemini API Free tier.", "status": "PERMISSION_DENIED",
               "details": [{"reason": "FREE_TIER_VERIFICATION_REQUIRED"}]}, "Turning on payments skips this check", "verify_phone"),
        (402, {"message": "Prepayment credits are depleted."}, "balance has run out", "no_balance"),
        (400, {"message": "User location is not supported for the API use.", "status": "FAILED_PRECONDITION"},
         "isn't offered in your country", "not_in_country"),
        (404, {"message": "models/gemini-test not found", "status": "NOT_FOUND"}, "no text model called “gemini-test”", ""),
        (403, {"message": "Method doesn't allow unregistered callers", "status": "PERMISSION_DENIED"}, "refused this key", "no_access"),
    ],
)
def test_google_key_test_explains_problems(status, error, expected, problem):
    found = google_provider.test_google(
        SETTINGS.get, session_factory=lambda: ScriptedSession({":generateContent": FakeResponse(status, {"error": error})})
    )
    ok, message = found
    assert not ok and expected in message
    assert found.problem == problem


class FakeGemini:
    """Stands in for google-genai's client: keeps each request's config and answers with ``chunks`` (pictures) or
    ``text``, or raises ``error``."""

    def __init__(self, chunks: list[Any] | None = None, text: str = "Ready", error: Exception | None = None):
        self.chunks = chunks or []
        self.text = text
        self.error = error
        self.configs: list[Any] = []
        self.models = NS(generate_content_stream=self._stream, generate_content=self._content)

    def _stream(self, *, model: str, contents: Any, config: Any) -> Any:
        self.configs.append(config)
        if self.error:
            raise self.error
        return iter(self.chunks)

    def _content(self, *, model: str, contents: Any, config: Any) -> Any:
        self.configs.append(config)
        return NS(text=self.text, candidates=[])


def gemini(provider_cls, client: FakeGemini, **overrides: Any):
    provider = provider_cls({**SETTINGS, **overrides}.get)
    provider._client = lambda: client
    return provider


def painted(data: bytes = b"\x89PNG picture") -> Any:
    return NS(candidates=[NS(finish_reason="STOP", content=NS(parts=[NS(inline_data=NS(data=data))]))])


def test_gemini_safety_filters_are_off_unless_raised_in_settings():
    pytest.importorskip("google.genai")
    assert SPEC_BY_KEY["google_safety_threshold"].default == "off"
    client = FakeGemini([painted()])
    assert gemini(google_provider.GoogleImageProvider, client).generate_scene("A teapot") == b"\x89PNG picture"
    assert gemini(google_provider.GoogleTextProvider, client).generate("Hello") == "Ready"
    raised = gemini(google_provider.GoogleImageProvider, client, google_safety_threshold="block_low_and_above")
    raised.generate_scene("A teapot")
    levels = [[(item.category.value, item.threshold.value) for item in config.safety_settings] for config in client.configs]
    assert levels[0] == levels[1] == [(category, "OFF") for category in google_provider.SAFETY_CATEGORIES], (
        "pictures and text alike"
    )
    assert {threshold for _, threshold in levels[2]} == {"BLOCK_LOW_AND_ABOVE"}


def test_gemini_blocks_say_what_was_blocked_and_why():
    pytest.importorskip("google.genai")
    from google.genai import errors

    def refusal(*chunks: Any) -> ContentBlocked:
        with pytest.raises(ContentBlocked) as info:
            gemini(google_provider.GoogleImageProvider, FakeGemini(list(chunks))).generate_scene("A teapot")
        return info.value

    prompt = NS(prompt_feedback=NS(block_reason="PROHIBITED_CONTENT", block_reason_message=None, safety_ratings=None),
                candidates=None)
    blocked = refusal(prompt)
    assert (blocked.stage, blocked.categories) == ("input", ("prohibited content",))
    assert str(blocked) == "Google's safety filter blocked the prompt (PROHIBITED_CONTENT)."

    ratings = [NS(category="HARM_CATEGORY_SEXUALLY_EXPLICIT", blocked=True), NS(category="HARM_CATEGORY_HARASSMENT")]
    finished = NS(finish_reason="IMAGE_SAFETY", finish_message="Unable to show the generated image.",
                  safety_ratings=ratings, content=None)
    blocked = refusal(NS(candidates=[finished]))
    assert (blocked.stage, blocked.categories) == ("output", ("sexually explicit",))
    assert str(blocked) == "Google's safety filter blocked the finished picture (IMAGE_SAFETY): Unable to show the generated image."

    copied = refusal(NS(candidates=[NS(finish_reason="IMAGE_RECITATION", finish_message=None, safety_ratings=None,
                                       content=None)]))
    assert (copied.stage, copied.categories) == ("output", ("copyright",)), "too close to a famous character"

    def stopped(reason: str) -> ProviderError:
        with pytest.raises(ProviderError) as info:
            gemini(google_provider.GoogleImageProvider, FakeGemini([NS(candidates=[NS(finish_reason=reason)])])).generate_scene("x")
        return info.value

    quiet = stopped("IMAGE_OTHER")
    assert isinstance(quiet, NoPicture) and not isinstance(quiet, ContentBlocked), "no reason given: not called a block"
    assert "it stopped with IMAGE_OTHER" in str(quiet)
    assert type(stopped("MAX_TOKENS")) is ProviderError

    refused = errors.ClientError(400, {"error": {"code": 400, "message": "Input blocked: prohibited_content",
                                                  "status": "INVALID_ARGUMENT"}})
    with pytest.raises(ContentBlocked) as info:
        gemini(google_provider.GoogleImageProvider, FakeGemini(error=refused)).generate_scene("x")
    assert info.value.stage == "input" and is_safety_error(str(info.value))


def test_gemini_pictures_think_at_medium():
    """Pictures and portraits ask for "medium" thinking by name, so a new default can't change what they cost or how
    long they take. A picture model without thinking levels (one chosen with Override) is asked again without one."""
    pytest.importorskip("google.genai")
    from google.genai import errors

    client = FakeGemini([painted()])
    provider = gemini(google_provider.GoogleImageProvider, client)
    provider.generate_scene("A teapot")
    provider.generate_portrait("A vampire count")
    assert [config.thinking_config.thinking_level.value for config in client.configs] == ["MEDIUM", "MEDIUM"]

    no_levels = errors.ClientError(400, {"error": {"code": 400, "message": "Thinking level is not supported for this model.",
                                                    "status": "INVALID_ARGUMENT"}})

    class WithoutLevels(FakeGemini):
        def _stream(self, *, model: str, contents: Any, config: Any) -> Any:
            self.configs.append(config)

            def chunks() -> Any:  # google-genai sends the request when the stream is first read
                if config.thinking_config is not None:
                    raise no_levels
                yield from self.chunks

            return chunks()

    older = WithoutLevels([painted()])
    assert gemini(google_provider.GoogleImageProvider, older).generate_scene("A teapot") == b"\x89PNG picture"
    assert [config.thinking_config is None for config in older.configs] == [False, True], "asked again without one"

    refused = errors.ClientError(400, {"error": {"code": 400, "message": "Input blocked: prohibited_content",
                                                  "status": "INVALID_ARGUMENT"}})
    blocked = FakeGemini(error=refused)
    with pytest.raises(ContentBlocked):
        gemini(google_provider.GoogleImageProvider, blocked).generate_scene("x")
    assert len(blocked.configs) == 1, "only a refused thinking level is asked again"


def test_elevenlabs_key_test_reads_one_word_aloud():
    ok, message, session = check(elevenlabs_provider.test_elevenlabs, {
        "/v1/user/subscription": FakeResponse(200, {"character_count": 1200, "character_limit": 10000}),
        "/v1/text-to-speech/": FakeResponse(200, None, content=b"ID3 a tiny mp3"),
    })
    assert ok, message
    assert "8,800 credits are left" in message
    speech = session.calls[1]
    assert speech["url"].endswith(f"/v1/text-to-speech/{elevenlabs_provider.TEST_VOICE_ID}")
    assert speech["json"] == {"text": "Ready.", "model_id": "eleven_v4_turbo"}, "a few characters of credit"
    assert session.headers["xi-api-key"] == "el-test-key"


@pytest.mark.parametrize("missing_voice", [
    FakeResponse(404, {"detail": {"status": "voice_not_found", "message": "No such voice"}}),
    FakeResponse(403, {"detail": {"code": "voice_access_denied", "message": "Access denied"}}),
    FakeResponse(402, {"detail": {"code": "paid_plan_required", "message": "Free users cannot use library voices"}}),
    FakeResponse(402, {"detail": {"status": "payment_required", "message": "Free users cannot use library voices"}}),
])
def test_elevenlabs_key_test_falls_back_to_one_of_the_accounts_voices(missing_voice):
    no_permission = FakeResponse(401, {"detail": {"status": "missing_permissions", "message": "user_read"}})
    ok, message, session = check(elevenlabs_provider.test_elevenlabs, {
        "/v1/user/subscription": no_permission,
        "/v1/text-to-speech/": [missing_voice, FakeResponse(200, None, content=b"ID3")],
        "/v2/voices": FakeResponse(200, {"voices": [{"voice_id": "own-voice"}]}),
    })
    assert ok and "credits are left" not in message, "without permission to read credits, it doesn't guess"
    assert session.calls[-2]["params"] == {"voice_type": "personal", "page_size": 1}, "exclude shared library voices"
    assert session.calls[-1]["url"].endswith("/v1/text-to-speech/own-voice")


def test_elevenlabs_key_test_explains_how_to_get_a_first_voice():
    ok, message, session = check(elevenlabs_provider.test_elevenlabs, {
        "/v1/user/subscription": FakeResponse(200, {"character_count": 0, "character_limit": 10000}),
        "/v1/text-to-speech/": FakeResponse(403, {"detail": {"code": "voice_access_denied"}}),
        "/v2/voices": FakeResponse(200, {"voices": []}),
    })
    assert not ok and "Create voice" in message
    assert [call["method"] for call in session.calls] == ["GET", "POST", "GET"]


@pytest.mark.parametrize(
    ("routes", "expected", "problem"),
    [
        ({"/v1/user/subscription": FakeResponse(401, {"detail": {"status": "invalid_api_key", "message": "Invalid"}})},
         "didn't accept this key", "wrong_key"),
        ({"/v1/user/subscription": FakeResponse(200, {}),
          "/v1/text-to-speech/": FakeResponse(401, {"detail": {"code": "invalid_api_key", "message": "Invalid"}})},
         "didn't accept this key", "wrong_key"),
        ({"/v1/user/subscription": FakeResponse(200, {}),
          "/v1/text-to-speech/": FakeResponse(404, {"detail": {"code": "voice_not_found"}}),
          "/v2/voices": FakeResponse(403, {"detail": {"code": "insufficient_permissions", "message": "voices_read"}})},
         "Restrict Key switched off", "no_access"),
        ({"/v1/user/subscription": FakeResponse(200, {"character_count": 10000, "character_limit": 10000})},
         "credits are used up", "no_balance"),
        ({"/v1/user/subscription": FakeResponse(500, {"detail": "oops"}),
          "/v1/text-to-speech/": FakeResponse(401, {"detail": {"status": "quota_exceeded", "message": "0 credits"}})},
         "credits for this month are used up", "no_balance"),
        ({"/v1/user/subscription": FakeResponse(401, {"detail": {"status": "missing_permissions", "message": "x"}}),
          "/v1/text-to-speech/": FakeResponse(401, {"detail": {"status": "missing_permissions",
                                                               "message": "The key can't use text_to_speech."}})},
         "isn't allowed to do everything the game needs", "no_access"),
        ({"/v1/user/subscription": FakeResponse(200, {}),
          "/v1/text-to-speech/": FakeResponse(401, {"detail": {"code": "detected_unusual_activity"}})},
         "paid ElevenLabs plan", "no_payment"),
    ],
)
def test_elevenlabs_key_test_explains_problems(routes, expected, problem):
    found = elevenlabs_provider.test_elevenlabs(SETTINGS.get, session_factory=lambda: ScriptedSession(routes))
    ok, message = found
    assert not ok and expected in message
    assert found.problem == problem


def test_demo_providers_work_offline():
    text = DemoTextProvider(SETTINGS.get)
    profile = json.loads(text.generate("Create a profile for Mira", json_mode=True, task="profile"))
    assert profile
    vote = json.loads(
        text.generate("1. submission_id=abc image_file=image_1\n2. submission_id=def image_file=image_2", task="vote")
    )
    assert (vote["image_file"], vote["submission_id"]) in {("image_1", "abc"), ("image_2", "def")}, "named both ways"
    images = DemoImageProvider(SETTINGS.get)
    picture = Image.open(io.BytesIO(images.generate_scene("A teapot at sea")))
    assert picture.width > picture.height, "pictures are landscape"
    portrait = Image.open(io.BytesIO(images.generate_portrait("Mira")))
    assert portrait.width == portrait.height


# ------------------------------------------------------------------ AI judges
def test_a_labeled_image_comes_right_after_its_label(monkeypatch):
    """Every text model gets an image's label right before it, so a request with several images can say which is
    which (an AI judge's ballot); an image without a label comes alone, as before."""
    first = ImageInput(png_bytes(), "image/png", label="image_file=image_1")
    second = ImageInput(png_bytes((10, 20, 30)), "image/png", label="image_file=image_2")
    plain = ImageInput(png_bytes((90, 90, 90)), "image/png")
    for provider_cls in (OpenAITextProvider, XAITextProvider):
        provider, session = make(provider_cls, FakeResponse(200, text_payload('{"ok": true}')))
        provider.generate("Pick one", images=[first, second, plain], json_mode=True, task="vote")
        content = session.calls[0]["json"]["input"][-1]["content"]
        assert content[0]["text"].startswith("Pick one")
        assert [part.get("text") or part["type"] for part in content[1:]] == [
            "image_file=image_1", "input_image", "image_file=image_2", "input_image", "input_image",
        ], provider_cls.__name__

    seen: dict[str, Any] = {}

    class FakeTypes:
        class Part:
            @staticmethod
            def from_text(text: str) -> dict[str, str]:
                return {"text": text}

            @staticmethod
            def from_bytes(mime_type: str, data: bytes) -> dict[str, bytes]:
                return {"image": data}

        @staticmethod
        def Content(role: str, parts: list[Any]) -> dict[str, Any]:  # noqa: N802 - the SDK's name
            return {"role": role, "parts": parts}

        @staticmethod
        def GenerateContentConfig(**config: Any) -> dict[str, Any]:  # noqa: N802 - the SDK's name
            return config

        @staticmethod
        def SafetySetting(category: str, threshold: str) -> dict[str, str]:  # noqa: N802 - the SDK's name
            return {"category": category, "threshold": threshold}

    def generate_content(model: str, contents: list[Any], config: dict[str, Any]) -> Any:
        seen.update(contents=contents)
        return NS(text='{"ok": true}')

    client = NS(models=NS(generate_content=generate_content))
    monkeypatch.setattr(google_provider, "_sdk", lambda: (None, FakeTypes, None))
    monkeypatch.setattr(google_provider.GoogleTextProvider, "_client", lambda self: client)
    google_provider.GoogleTextProvider(SETTINGS.get).generate("Pick one", images=[first, second, plain], task="vote")
    assert seen["contents"][0]["parts"] == [
        {"text": "image_file=image_1"}, {"image": first.data}, {"text": "image_file=image_2"}, {"image": second.data},
        {"image": plain.data}, {"text": "Pick one"},
    ], "Gemini gets the images first, each after its label"


class _Judging(DemoTextProvider):
    """A text model that answers an AI judge from ``answers`` in turn (an answer, or an error to raise), and keeps
    what it was asked and shown."""

    def __init__(self, *answers: dict[str, Any] | Exception):
        super().__init__()
        self.answers = list(answers)
        self.asked: list[dict[str, Any]] = []

    def generate(self, prompt, **kwargs):
        self.asked.append({"prompt": prompt, **kwargs})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer)


def _judge(text: _Judging, observer: bool = False) -> dict[str, str]:
    """``text`` judges a ballot of three pictures: aaa, bbb and ccc."""
    entries = [(submission_id, ImageInput(png_bytes(), "image/png")) for submission_id in ("aaa", "bbb", "ccc")]
    return agents.judge(text, agents.Persona("Mira", "Mira"), "Cats", entries, [], observer=observer)


def _answer(image_file: Any, submission_id: str, feedback: str) -> dict[str, Any]:
    return {"thought_process": "Hmm.", "feedback": feedback, "image_file": image_file, "submission_id": submission_id}


def test_an_ai_judge_sees_each_picture_right_after_its_name():
    """The ballot names each picture image_file=image_1, image_2…, counting from 1 like its lines (the original counted
    the names from 0), each picture comes right after its name, and the answer names its pick both ways."""
    text = _Judging(_answer("image_2", "bbb", "The second one!"))
    vote = _judge(text)
    assert (vote["submission_id"], vote["feedback"]) == ("bbb", "The second one!") and len(text.asked) == 1
    request = text.asked[0]
    assert (
        "1. submission_id=aaa image_file=image_1\n2. submission_id=bbb image_file=image_2\n"
        "3. submission_id=ccc image_file=image_3"
    ) in request["prompt"]
    assert [image.label for image in request["images"]] == [f"image_file=image_{n}" for n in (1, 2, 3)]
    for observer in (False, True):
        text = _Judging(_answer("image_1", "aaa", "The first one."))
        _judge(text, observer)
        assert '"image_file":"<image_file of the submission you' in text.asked[0]["prompt"], "a commentator's too"


def test_an_ai_judge_whose_two_names_disagree_is_asked_again():
    """Now and then a judge's words were about one picture and its submission_id another's (copied from the line next
    to the one it meant): when its two names disagree, it's asked once more, and its words go with the picture it
    named right before it looked at it."""
    text = _Judging(_answer("image_3", "bbb", "The third, with the second's id."), _answer("image_3", "ccc", "The third!"))
    vote = _judge(text)
    assert (vote["submission_id"], vote["feedback"]) == ("ccc", "The third!") and len(text.asked) == 2
    # Disagreeing again: the image_file's picture, with the first answer's words.
    text = _Judging(_answer("image_3", "bbb", "The third one."), _answer("image_1", "bbb", "The first one."))
    vote = _judge(text)
    assert (vote["submission_id"], vote["feedback"]) == ("ccc", "The third one.")
    # Asked again for nothing: the first answer's pick stands.
    text = _Judging(_answer("image_3", "bbb", "The third one."), ProviderError("The AI answer was not valid JSON."))
    assert _judge(text)["submission_id"] == "ccc"


def test_an_ai_judge_naming_one_picture_on_its_ballot_is_taken_at_its_word():
    """An answer with only one of its two names on the ballot names that picture, with no second ask: an id it made
    up, an answer without its image_file (as before this version), or an image_file written another way."""
    for answer, picked in (
        (_answer("image_2", "a-made-up-id", "Two."), "bbb"),
        ({"thought_process": "Hmm.", "feedback": "Three.", "submission_id": "ccc"}, "ccc"),
        (_answer("Image 2", "", "Two."), "bbb"),
        (_answer(1, "", "One."), "aaa"),
        (_answer("image_0", "ccc", "Three."), "ccc"),
    ):
        text = _Judging(answer)
        assert _judge(text)["submission_id"] == picked and len(text.asked) == 1, answer


def test_an_ai_judge_naming_no_picture_on_its_ballot_is_an_error():
    """Asked twice and naming no picture on its ballot either time, the judge fails (the game then counts a picture at
    random with a comment about none in particular): its words never go with a picture they aren't about."""
    text = _Judging(_answer("image_7", "zzz", "Mine is best!"), _answer("", "", "Mine is best!"))
    with pytest.raises(ProviderError):
        _judge(text)
    assert len(text.asked) == 2


# ------------------------------------------------------------------ xAI (Grok)
def test_xai_text_request_shape():
    """The Responses API: the system prompt first as a system message, pictures as data URLs, nothing stored."""
    provider, session = make(XAITextProvider, FakeResponse(200, text_payload('{"ok": true}')))
    image = ImageInput(data=png_bytes(), mime_type="image/png")
    out = provider.generate("Pick one", images=[image], system="Be fun", json_mode=True, temperature=0.8, task="vote")
    assert out == '{"ok": true}'
    call = session.calls[0]
    assert call["url"] == "https://api.x.ai/v1/responses"
    body = call["json"]
    assert body["model"] == "grok-test"
    assert body["input"][0] == {"role": "system", "content": "Be fun"}
    content = body["input"][1]["content"]
    assert body["input"][1]["role"] == "user" and content[0] == {"type": "input_text", "text": "Pick one"}
    assert content[1]["type"] == "input_image" and content[1]["image_url"].startswith("data:image/png;base64,")
    assert body["text"] == {"format": {"type": "json_object"}}
    assert body["temperature"] == 0.8, "Grok's reasoning models take a temperature"
    assert body["store"] is False, "xAI would keep the answer for 30 days otherwise"
    assert "verbosity" not in json.dumps(body) and "reasoning" not in body
    assert session.headers["Authorization"] == "Bearer xai-test-key-5678"


def test_xai_text_skips_reasoning_and_reports_problems():
    reasoning_first = {"status": "completed", "output": [
        {"type": "reasoning", "summary": [{"type": "summary_text", "text": "Hmm"}]},
        {"type": "message", "content": [{"type": "output_text", "text": "Hello!"}]},
    ]}
    provider, _ = make(XAITextProvider, FakeResponse(200, reasoning_first))
    assert provider.generate("hi") == "Hello!"
    for status, body, error in (
        (429, {"code": "Too many requests", "error": "Rate limit reached"}, TransientProviderError),
        (503, None, TransientProviderError),
        (403, {"code": "Forbidden", "error": "Your team doesn't have any credits yet."}, ProviderError),
        (429, {"error": "You have run out of credits."}, ProviderError),
        (400, {"code": "Client specified an invalid argument", "error": "Bad input"}, ProviderError),
        (200, {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": []}, ProviderError),
    ):
        provider, _ = make(XAITextProvider, FakeResponse(status, body))
        with pytest.raises(error) as raised:
            provider.generate("hi")
        if error is ProviderError:
            assert not isinstance(raised.value, TransientProviderError), (status, body, "no point trying again")
    provider, _ = make(XAITextProvider, FakeResponse(400, {"error": "Bad input"}))
    with pytest.raises(ProviderError, match="status 400: Bad input"):
        provider.generate("hi")
    provider, _ = make(XAITextProvider, FakeResponse(200, text_payload("hi")), xai_api_key="")
    with pytest.raises(ProviderNotConfigured):
        provider.generate("hi")


def test_xai_picture_without_references():
    encoded = base64.b64encode(png_bytes()).decode()
    provider, session = make(XAIImageProvider, FakeResponse(200, {"data": [{"b64_json": encoded, "mime_type": "image/png"}]}))
    data = provider.generate_scene("A teapot at sea", system_instruction="ART STYLE: Photorealistic", user_tag="room-1")
    assert data.startswith(b"\x89PNG")
    call = session.calls[0]
    assert call["url"] == "https://api.x.ai/v1/images/generations"
    assert call["json"] == {
        "model": "grok-image-test",
        "prompt": "ART STYLE: Photorealistic\n\nA teapot at sea",  # the Images API has no system instruction
        "n": 1,
        "response_format": "b64_json",
        "aspect_ratio": "4:3",
        "resolution": "2k",
        "user": "room-1",
    }

    provider.generate_portrait("Mira, smiling")
    body = session.calls[1]["json"]
    assert (body["model"], body["aspect_ratio"], body["resolution"]) == ("grok-image-test", "1:1", "1k")


def test_xai_picture_edits_take_up_to_five_images_as_json():
    """One reference is ``image``, several are ``images``: xAI calls them <IMAGE_0>, <IMAGE_1>…, so the prompt
    says which "input image" (the game's own name) each one is."""
    encoded = base64.b64encode(png_bytes()).decode()
    provider, session = make(XAIImageProvider, FakeResponse(200, {"data": [{"b64_json": encoded}]}))
    assert provider.max_references == provider.max_people == 5
    front = ImageInput(data=png_bytes(), mime_type="image/jpeg", filename="front.jpg")

    provider.generate_scene("Anya = (input image 1),(Tall)\n\nAnya on stage", references=[front])
    body = session.calls[0]["json"]
    assert session.calls[0]["url"].endswith("/images/edits") and "files" not in session.calls[0]
    assert body["image"] == {"url": body["image"]["url"], "type": "image_url"} and "images" not in body
    assert body["image"]["url"].startswith("data:image/jpeg;base64,")
    assert "<IMAGE_0>" not in body["prompt"], "one image needs no names"

    gif = io.BytesIO()
    Image.new("RGB", (8, 8)).save(gif, "GIF")
    refs = [front, ImageInput(data=png_bytes(), mime_type="image/png"), ImageInput(data=gif.getvalue(), mime_type="image/gif")]
    provider.generate_scene("Anya = (input image 1, input image 2),(Tall)\nBo = (input image 3),(Short)", references=refs)
    body = session.calls[1]["json"]
    assert "image" not in body and [item["type"] for item in body["images"]] == ["image_url"] * 3
    assert [item["url"].split(";", 1)[0] for item in body["images"]] == ["data:image/jpeg", "data:image/png", "data:image/png"]
    assert body["prompt"].startswith("Anya = (input image 1, input image 2),(Tall)")
    assert body["prompt"].endswith(
        "(The attached images, in order: input image 1 is <IMAGE_0>, input image 2 is <IMAGE_1>, input image 3 is <IMAGE_2>.)"
    )
    with pytest.raises(ProviderError, match="at most 5"):
        provider.generate_scene("Too many", references=[front] * 6)
    assert len(session.calls) == 2, "nothing is sent for too many images"


def test_xai_picture_errors():
    for status, body, error in (
        (429, {"error": "Rate limited"}, TransientProviderError),
        (500, {"error": "Internal"}, TransientProviderError),
        (400, {"error": "Generated image rejected by content moderation."}, ProviderError),
        (200, {"data": []}, ProviderError),
        (200, {"data": [{"b64_json": "not base64!"}]}, ProviderError),
    ):
        provider, _ = make(XAIImageProvider, FakeResponse(status, body))
        with pytest.raises(error):
            provider.generate_scene("A teapot")
    provider, _ = make(XAIImageProvider, FakeResponse(400, {"error": "Generated image rejected by content moderation."}))
    with pytest.raises(ContentBlocked) as raised:
        provider.generate_scene("A teapot")
    assert raised.value.stage == "output", "a verdict on the picture it made"
    assert is_safety_error(str(raised.value)), "players get the friendly safety message"
    flagged = {"data": [{"b64_json": base64.b64encode(png_bytes()).decode(), "respect_moderation": False}]}
    provider, _ = make(XAIImageProvider, FakeResponse(200, flagged))
    with pytest.raises(ContentBlocked) as raised:
        provider.generate_scene("A teapot")
    assert raised.value.stage == "output"


class VideoSessions:
    """Every session the video provider opens, all answered from the same ``routes``."""

    def __init__(self, routes: dict[str, FakeResponse | list[FakeResponse]]):
        self.routes = routes
        self.made: list[ScriptedSession] = []

    def __call__(self) -> ScriptedSession:
        session = ScriptedSession(self.routes)
        self.made.append(session)
        return session

    @property
    def calls(self) -> list[dict[str, Any]]:
        return [call for session in self.made for call in session.calls]


def make_video(routes, **overrides: Any) -> tuple[XAIVideoProvider, VideoSessions, list[float]]:
    sessions = VideoSessions(routes)
    waited: list[float] = []
    clock = {"now": 0.0}

    def sleep(seconds: float) -> None:
        waited.append(seconds)
        clock["now"] += seconds

    provider = XAIVideoProvider({**SETTINGS, **overrides}.get, sessions, sleep=sleep, clock=lambda: clock["now"])
    return provider, sessions, waited


DONE = {"status": "done", "video": {"url": "https://vidgen.x.ai/bucket/xai-video-req-1.mp4", "duration": 10,
                                     "respect_moderation": True}, "model": "grok-video-test"}


def test_xai_video_is_a_job_that_is_polled_then_downloaded():
    picture = videos.fallback("Robots dancing", ImageInput(png_bytes(), "image/png", "winner.png"))
    mp4 = b"\x00\x00\x00\x18ftypmp42 a video"
    provider, sessions, waited = make_video({
        "/videos/generations": FakeResponse(200, {"request_id": "req-1"}),
        "/videos/req-1": [FakeResponse(202, {"status": "pending", "progress": 10}),
                          FakeResponse(503, {"error": "Service unavailable"}),  # one failed check isn't the end
                          FakeResponse(200, {"status": "pending", "progress": 70}),
                          FakeResponse(200, DONE)],
        "vidgen.x.ai": FakeResponse(200, None, content=mp4),
    })
    assert provider.generate_video(picture) == mp4
    start, *checks, download = sessions.calls
    assert start["method"] == "POST" and start["url"] == "https://api.x.ai/v1/videos/generations"
    body = start["json"]
    assert body["model"] == "grok-video-test" and body["duration"] == 10 and body["resolution"] == "720p"
    assert body["prompt"].startswith("SCENE: [Robots dancing]"), "the original game's prompt, when AI's plan failed"
    assert body["image"]["url"].startswith("data:image/png;base64,")
    assert "aspect_ratio" not in body and "reference_images" not in body, "image-to-video keeps the picture's ratio"
    assert [call["url"] for call in checks] == ["https://api.x.ai/v1/videos/req-1"] * 4
    assert waited == [5.0] * 4
    assert download["url"] == DONE["video"]["url"]
    api_session, download_session = sessions.made
    assert api_session.headers["Authorization"] == "Bearer xai-test-key-5678" and api_session.closed
    assert "Authorization" not in download_session.headers, "the API key isn't sent to the download link"


@pytest.mark.parametrize(
    ("answer", "error", "expected"),
    [
        ({"status": "failed", "error": {"code": "invalid_argument", "message": "Content blocked by moderation."}},
         ProviderError, "(invalid_argument): Content blocked by moderation."),
        ({"status": "failed", "error": {"code": "service_unavailable", "message": "Overloaded"}},
         TransientProviderError, "Overloaded"),
        ({"status": "done", "video": {"url": "", "respect_moderation": False}}, ProviderError, "moderation"),
        ({"status": "done", "video": {}}, ProviderError, "no address"),
        ({"status": "expired"}, ProviderError, "expired"),
    ],
)
def test_xai_video_failures(answer, error, expected):
    picture = videos.fallback("Robots dancing", ImageInput(png_bytes(), "image/png", "winner.png"))
    provider, sessions, _ = make_video({
        "/videos/generations": FakeResponse(200, {"request_id": "req-1"}),
        "/videos/req-1": FakeResponse(200, answer),
    })
    with pytest.raises(error, match=re.escape(expected)):
        provider.generate_video(picture)
    assert not any("vidgen" in call["url"] for call in sessions.calls)


def test_xai_video_gives_up_after_ten_minutes_and_needs_a_key():
    picture = videos.fallback("Robots dancing", ImageInput(png_bytes(), "image/png", "winner.png"))
    pending = FakeResponse(200, {"status": "pending", "progress": 50})
    provider, _, waited = make_video({
        "/videos/generations": FakeResponse(200, {"request_id": "req-1"}),
        "/videos/req-1": [pending] * 200,
    })
    with pytest.raises(ProviderError, match="wasn't done after 10 minutes"):
        provider.generate_video(picture)
    assert sum(waited) == 600
    provider, _, _ = make_video({"/videos/generations": FakeResponse(401, {"error": "Incorrect API key provided"})})
    with pytest.raises(ProviderError, match="status 401"):
        provider.generate_video(picture)
    provider, sessions, _ = make_video({}, xai_api_key="")
    with pytest.raises(ProviderNotConfigured):
        provider.generate_video(picture)
    assert not sessions.calls


def _winner_video(frame: str) -> VideoRequest:
    """A winner video with Anya's two photos and Mira's portrait after the winning picture (a 4:3 PNG)."""
    anya = [ImageInput(b"anya front", "image/jpeg", "front.jpg"), ImageInput(b"anya side", "image/jpeg", "side.jpg")]
    mira = [ImageInput(b"mira portrait", "image/png", "mira.png")]
    people = [VideoPerson("Anya", "", anya), VideoPerson("Mira", "", mira, portrait=True)]
    legend = videos.images_legend(people, people)
    plan = ("[00:00-00:03] The woman in red (images 2 and 3) hands the robot (image 4) a teapot in image 1's garden. "
            "Sound: birds.")
    prompt = prompts.winner_video_prompt(plan, frame, legend, "Photorealistic")
    return VideoRequest(prompt, ImageInput(png_bytes(), "image/png", "winner.png"), frame, people)


def _data(url: str) -> bytes:
    return base64.b64decode(url.split(",", 1)[1])


@pytest.mark.parametrize(
    ("frame", "pinned", "references", "picture", "anya", "mira"),
    [
        # Pinned first: the picture is <IMAGE_0> and the photos follow it.
        ("start", "image", [b"anya front", b"anya side", b"mira portrait"], "<IMAGE_0>", "<IMAGE_1> and <IMAGE_2>",
         "<IMAGE_3>"),
        # Pinned last: it has no tag, and the photos start at <IMAGE_0>.
        ("end", "last_frame", [b"anya front", b"anya side", b"mira portrait"], "the closing frame",
         "<IMAGE_0> and <IMAGE_1>", "<IMAGE_2>"),
        # A reference: the picture is the first reference image.
        ("reference", None, [png_bytes(), b"anya front", b"anya side", b"mira portrait"], "<IMAGE_0>",
         "<IMAGE_1> and <IMAGE_2>", "<IMAGE_3>"),
    ],
)
def test_xai_video_pins_the_picture_or_references_it_with_the_peoples_photos(frame, pinned, references, picture, anya, mira):
    """Grok Imagine 1.5 pins the winning picture as the first or last frame, or takes it as a reference, and the
    people's photos are reference images, which xAI tags <IMAGE_0>, <IMAGE_1>… by place. The prompt is rewritten to
    those tags, and the video is asked for in the picture's own aspect ratio, at 720p at most."""
    provider, sessions, _ = make_video({
        "/videos/generations": FakeResponse(200, {"request_id": "req-1"}),
        "/videos/req-1": FakeResponse(200, DONE),
        "vidgen.x.ai": FakeResponse(200, None, content=b"mp4"),
    }, xai_video_resolution="1080p", xai_video_duration_seconds=8)
    assert provider.generate_video(_winner_video(frame)) == b"mp4"
    body = sessions.calls[0]["json"]
    for field in ("image", "last_frame"):
        if field == pinned:
            assert _data(body[field]["url"]) == png_bytes(), "the winning picture, pinned"
        else:
            assert field not in body
    assert [_data(image["url"]) for image in body["reference_images"]] == references
    assert body["aspect_ratio"] == "4:3" and body["resolution"] == "720p", "references go up to 720p"
    assert body["duration"] == 8 and provider.seconds() == 8
    text = body["prompt"]
    assert f"The woman in red ({anya}) hands the robot ({mira}) a teapot in {picture}'s garden" in text
    assert f"{anya} are photos of a real person in {picture}" in text
    assert f"{mira} is the portrait of a character in {picture}" in text
    assert "Anya" not in text and "Mira" not in text, "nobody is named: Omni refuses names that look real"
    assert "image 1" not in text.lower() and "images 2" not in text.lower(), "every mention is xAI's"
    assert provider.max_references() == 13


def test_video_prompts_name_their_images_the_models_way():
    """Gemini Omni's guide names images in plain words, by place; xAI tags them. A number that isn't an image of the
    request stays as it is."""
    text = "Image 1 shows it. Images 2, 3 and 4 are photos. Bob (image 5) stands in image 1's yard in image 1980."
    assert rename_images(text, google_provider._omni_image_names) == (
        "The first image shows it. The second, third and fourth images are photos. Bob (the fifth image) stands in "
        "the first image's yard in image 1980."
    )
    assert xai_provider.video_image_tags(text, "end", 5) == (
        "The closing frame shows it. <IMAGE_0>, <IMAGE_1> and <IMAGE_2> are photos. Bob (<IMAGE_3>) stands in the "
        "closing frame's yard in image 1980."
    )
    assert xai_provider.video_image_tags(text, "start", 5).startswith("<IMAGE_0> shows it. <IMAGE_1>, <IMAGE_2> and")
    assert xai_provider.video_image_tags("Bob (image 5)", "reference", 4) == "Bob (image 5)", "not an image it got"


class FakeOmni:
    """The google-genai client's Interactions API, answering every video request with ``data`` (or raising ``error``)."""

    def __init__(self, data: bytes = b"mp4 bytes", status: str = "completed", error: Exception | None = None):
        self.data = data
        self.status = status
        self.error = error
        self.calls: list[dict[str, Any]] = []
        self.interactions = NS(create=self._create)

    def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        video = NS(type="video", data=base64.b64encode(self.data).decode())
        return NS(status=self.status, steps=[NS(type="model_output", content=[NS(type="text", text="Done."), video])])


def test_gemini_omni_gets_the_images_first_then_one_text_that_names_them():
    """The winning picture and the people's photos go first, then one text block that says what each is for, in plain
    words: Omni's guide asks for no tags, and no task unless prompting alone fails. Nothing is stored at Google."""
    client = FakeOmni()
    provider = gemini(google_provider.GoogleVideoProvider, client)
    request = _winner_video("end")
    assert provider.generate_video(request) == b"mp4 bytes"
    [call] = client.calls
    assert call["model"] == "omni-test" and call["store"] is False and call["response_modalities"] == ["video"]
    assert call["response_format"] == {"type": "video", "duration": "8s", "aspect_ratio": "16:9", "resolution": "720p"}
    assert "video_config" not in call["generation_config"], "Omni infers the mode from the words"
    *images, text = call["input"]
    assert [base64.b64decode(image["data"]) for image in images] == [png_bytes(), b"anya front", b"anya side",
                                                                     b"mira portrait"]
    assert [image["mime_type"] for image in images] == ["image/png", "image/jpeg", "image/jpeg", "image/png"]
    assert text["type"] == "text" and text["text"].startswith("This video ends exactly on the first image:")
    assert "The second and third images are photos of a real person in the first image" in text["text"]
    assert "The woman in red (the second and third images) hands the robot (the fourth image) a teapot" in text["text"]
    assert "The second, third and fourth images show 2 different people" in text["text"], "kept apart"
    assert "<" not in text["text"], "no tags: Omni's guide calls them deprecated"
    assert provider.seconds() == 8 and (provider.max_references(), provider.max_people()) == (5, 2)
    assert [provider.photos_for(people) for people in (0, 1, 1.5, 2, 3, 5)] == [0, 1, 1.5, 2, 0, 0], "all or none"

    refused = gemini(google_provider.GoogleVideoProvider, FakeOmni(status="failed"))
    with pytest.raises(ProviderError, match="ended with status failed: Done."):
        refused.generate_video(request)


class InteractionsError(Exception):
    """What google-genai's Interactions API raises: its own error classes (not ``errors.APIError``), with the HTTP
    status in ``status_code`` and Google's answer in ``body``."""

    def __init__(self, status: int, error: dict[str, Any]):
        super().__init__(f"Error code: {status} - {{'error': {error}}}")
        self.status_code = status
        self.body = {"error": error}


def test_gemini_omni_refusals_are_told_from_other_failures():
    """Omni's refusals, as they read in real games (November 2026): the finished video thrown away, the request
    refused, real people's likenesses or sensitive words refused. Each is a safety refusal, so the game asks the next
    try to be safe for work; a busy Omni passes, and anything else is a plain failure."""
    pytest.importorskip("google.genai")

    def failure(error: dict[str, Any], status: int = 400) -> ProviderError:
        provider = gemini(google_provider.GoogleVideoProvider, FakeOmni(error=InteractionsError(status, error)))
        with pytest.raises(ProviderError) as info:
            provider.generate_video(_winner_video("end"))
        return info.value

    feedback = "If you think this was an error, [send feedback](https://aistudio.google.com/docs/troubleshooting)."
    policy = "violated Google's [Generative AI Prohibited Use policy](https://policies.google.com/terms/generative-ai/use-policy)"
    filtered = failure({"code": "safety", "message": (
        f"Unable to show the generated video. The video was filtered out because it {policy}. Try rephrasing the "
        f"prompt. {feedback} Please modify input and try again."
    )})
    assert isinstance(filtered, ContentBlocked) and (filtered.stage, filtered.categories) == ("output", ())
    assert str(filtered) == (
        "Google's safety filter blocked the finished video: Unable to show the generated video. The video was filtered "
        "out because it violated Google's Generative AI Prohibited Use policy. Try rephrasing the prompt. Please modify "
        "input and try again."
    ), "Markdown links and the feedback form left out"
    prohibited = failure({"code": "prohibited_content",
                          "message": "Request blocked due to prohibited content guidelines. Please modify your input and retry."})
    assert isinstance(prohibited, ContentBlocked) and (prohibited.stage, prohibited.categories) == (
        "input", ("prohibited content",)
    )
    people = failure({"code": "content_blocked", "message": (
        f"Input blocked: Sorry, we can't create videos with real people's names or likenesses. Please remove the "
        f"reference and try again. {feedback}"
    )})
    assert isinstance(people, ContentBlocked) and (people.stage, people.categories) == ("input", ("real people",))
    words = failure({"code": "content_blocked", "message": (
        f"Input blocked: The prompt could not be submitted. The prompt contains sensitive words that {policy}."
    )})
    assert isinstance(words, ContentBlocked) and words.categories == ("sensitive words",)
    assert isinstance(failure({"message": "Resource exhausted.", "status": "RESOURCE_EXHAUSTED"}, 429),
                      TransientProviderError)
    assert type(failure({"code": "invalid_argument", "message": "Invalid duration."})) is ProviderError


def test_xai_key_test_asks_the_text_model_for_one_word():
    ok, message, session = check(xai_provider.test_xai, {"/responses": FakeResponse(200, text_payload("Ready."))})
    assert ok, message
    assert "grok-test answered “Ready.”" in message and "credit" in message
    call = session.calls[0]
    assert call["url"] == "https://api.x.ai/v1/responses", "a real generation, not a free model list"
    assert call["json"]["model"] == "grok-test" and call["json"]["store"] is False
    assert call["json"]["max_output_tokens"] <= 1024, "the test stays cheap"
    assert session.headers["Authorization"] == "Bearer xai-test-key-5678" and session.closed
    cut = {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": []}
    ok, message, _ = check(xai_provider.test_xai, {"/responses": FakeResponse(200, cut)})
    assert ok and "grok-test answered." in message, "the model ran and was billed, so the key works"


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        # What api.x.ai really answers a wrong key (checked by hand): 400, with the message as text.
        (400, {"code": "invalid-argument",
               "error": "Incorrect API key provided. You can obtain an API key from https://console.x.ai."},
         "xAI didn't accept this key"),
        (401, {"error": "Missing authentication"}, "xAI didn't accept this key"),
        (403, {"code": "The caller does not have permission to execute the specified operation",
               "error": "Your newly created team doesn't have any credits yet."}, "credit is used up"),
        (429, {"error": "Your team has reached its monthly spending limit."}, "spending limit is reached"),
        (404, {"code": "Some requested entity was not found",
               "error": "The model grok-test does not exist or your team does not have access to it."},
         "can't use the text model “grok-test”"),
        (429, {"code": "Too many requests", "error": "Rate limit reached"}, "busy"),
        (500, None, "busy right now"),
    ],
)
def test_xai_key_test_explains_problems(status, body, expected):
    ok, message, _ = check(xai_provider.test_xai, {"/responses": FakeResponse(status, body)})
    assert not ok and expected in message


# ------------------------------------------------------------------ voices
class _Requests:
    """Stands in for ``requests`` in the ElevenLabs voice provider: records each call, answers in turn."""

    def __init__(self, *answers: FakeResponse | Exception):
        self.answers = list(answers)
        self.calls: list[dict[str, Any]] = []

    def __call__(self, method: str):
        def send(url: str, **kwargs: Any) -> FakeResponse:
            self.calls.append({"method": method, "url": url, **kwargs})
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return send


def _elevenlabs(monkeypatch, *answers: FakeResponse | Exception, **settings: Any):
    fake = _Requests(*answers)
    for method in ("get", "post", "delete"):
        monkeypatch.setattr(elevenlabs_provider.requests, method, fake(method.upper()))
    return ElevenLabsVoiceProvider({**SETTINGS, **settings}.get), fake


def test_elevenlabs_reads_a_line_aloud_with_v4_turbo_as_mp3(monkeypatch):
    assert SPEC_BY_KEY["elevenlabs_tts_model"].default == "eleven_v4_turbo"
    assert SPEC_BY_KEY["elevenlabs_voice_design_model"].default == "eleven_ttv_v3", "the newest voice design model"
    assert "elevenlabs_output_format" not in SPEC_BY_KEY, "the game picks the audio format"
    provider, fake = _elevenlabs(monkeypatch, FakeResponse(200, None, content=b"ID3 speech"), elevenlabs_tts_model="")
    assert provider.speak("voice-1", "  Hello there  ") == b"ID3 speech"
    call = fake.calls[0]
    assert call["url"].endswith("/v1/text-to-speech/voice-1")
    assert call["params"] == {"output_format": "mp3_44100_128"}
    assert call["json"] == {"text": "Hello there", "model_id": "eleven_v4_turbo"}
    assert call["headers"]["xi-api-key"] == "el-test-key"
    assert provider.audio_suffix == ".mp3"


def test_elevenlabs_acts_out_audio_tags_with_v3_and_newer_and_never_reads_them_aloud(monkeypatch):
    acts = elevenlabs_provider.acts_out_tags
    assert acts("eleven_v4_turbo") and acts("eleven_v4") and acts("eleven_v3") and acts("eleven_v12_preview")
    assert not any(acts(model) for model in ("eleven_multilingual_v2", "eleven_flash_v2_5", "eleven_turbo_v2_5", ""))

    said = "[strong German accent] [excited] Wunderbar! [laughs]"
    provider, fake = _elevenlabs(monkeypatch, FakeResponse(200, None, content=b"ID3 a"), FakeResponse(200, None, content=b"ID3 b"))
    assert provider.audio_tags is True
    provider.speak("voice-1", said)
    assert fake.calls[0]["json"]["text"] == said, "Eleven v4 Turbo acts them out"

    older, fake = _elevenlabs(monkeypatch, FakeResponse(200, None, content=b"ID3 c"), elevenlabs_tts_model="eleven_flash_v2_5")
    assert older.audio_tags is False
    older.speak("voice-1", said)
    assert fake.calls[0]["json"] == {"text": "Wunderbar!", "model_id": "eleven_flash_v2_5"}, "an older model would say them"
    with pytest.raises(ProviderError, match="Nothing to say"):
        older.speak("voice-1", "[laughs]")


def test_the_demo_writes_voices_and_tagged_lines_as_ai_would():
    from pictureplayoff.content import prompts

    text = DemoTextProvider(SETTINGS.get)
    voice = json.loads(text.generate(prompts.ai_voice_prompt("Mira", "A critic."), json_mode=True, task="voice_prompt"))
    assert set(voice) == {"gender", "age", "language", "accent", "foreign_accent", "voice_prompt"}
    assert voice["voice_prompt"].startswith("Native English.") and voice["foreign_accent"].endswith("accent")

    rules = prompts.audio_tag_rules("English", "", "strong German accent")
    plain = json.loads(text.generate("Say something", system="You are Mira", json_mode=True, task="chat"))["message"]
    assert "[" not in plain, "no audio tags unless asked"
    for _ in range(20):
        tagged = json.loads(text.generate("Say something", system=f"You are Mira\n{rules}", json_mode=True, task="chat"))
        assert re.fullmatch(r"\[strong German accent\] (?:\[[a-z ]+\] [^\[]+|[^\[]+ \[(?:laughs|chuckles)\])", tagged["message"]), (
            "the accent tag first, then a mood, or a laugh after the words"
        )
        vote = json.loads(text.generate(f"submission_id=abc\n{prompts.audio_tag_rules(feedback=True)}", task="vote"))
        assert re.fullmatch(r"\[[a-z ]+\] [^\[]+|[^\[]+ \[(?:laughs|chuckles)\]", vote["feedback"]), "no accent: a mood"
        assert not opens_with(tagged["message"], LAUGH) and not opens_with(vote["feedback"], LAUGH), "never a laugh first"


def test_elevenlabs_clones_a_voice_from_a_recording(monkeypatch):
    provider, fake = _elevenlabs(monkeypatch, FakeResponse(200, {"voice_id": "clone-1", "requires_verification": False}))
    assert provider.clone_voice(b"ID3 grandpa", "characters/recordings/abc.MP3", "PicturePlayoff Grandpa") == "clone-1"
    call = fake.calls[0]
    assert (call["method"], call["url"]) == ("POST", "https://api.elevenlabs.io/v1/voices/add"), "Instant Voice Cloning"
    assert call["data"]["name"] == "PicturePlayoff Grandpa" and call["headers"] == {"xi-api-key": "el-test-key"}
    assert call["files"] == [("files", ("recording.mp3", b"ID3 grandpa", "audio/mpeg"))], "one file, as a form"

    protected = FakeResponse(200, {"voice_id": "clone-2", "requires_verification": True})
    provider, fake = _elevenlabs(monkeypatch, protected, FakeResponse(200, {}))
    with pytest.raises(ProviderError, match="verified before it can be used"):
        provider.clone_voice(b"RIFF", "a.wav", "PicturePlayoff Grandpa")
    assert fake.calls[1]["method"] == "DELETE" and fake.calls[1]["url"].endswith("/v1/voices/clone-2"), "it can't be used"

    free = FakeResponse(401, {"detail": {"status": "can_not_use_instant_voice_cloning",
                                         "message": "Your subscription doesn't include instant voice cloning."}})
    provider, _ = _elevenlabs(monkeypatch, free)
    with pytest.raises(ProviderError, match="needs a paid plan"):
        provider.clone_voice(b"RIFF", "a.wav", "x")
    full = FakeResponse(400, {"detail": {"status": "voice_limit_reached", "message": "You have reached your voice limit."}})
    provider, _ = _elevenlabs(monkeypatch, full)
    with pytest.raises(VoiceLimitReached):
        provider.clone_voice(b"RIFF", "a.wav", "x")


def test_elevenlabs_says_how_many_voices_the_account_keeps(monkeypatch):
    """How full the account is, from its subscription: the game asks before it makes a voice, and before a game with
    AI voices starts. A key that may not read it (or no answer) says nothing."""
    plan = FakeResponse(200, {"tier": "starter", "voice_slots_used": 9, "voice_limit": 10, "character_count": 1})
    provider, fake = _elevenlabs(monkeypatch, plan)
    assert provider.voice_slots() == (9, 10)
    call = fake.calls[0]
    assert (call["method"], call["url"]) == ("GET", "https://api.elevenlabs.io/v1/user/subscription")
    assert call["headers"] == {"xi-api-key": "el-test-key"}
    no_permission = FakeResponse(401, {"detail": {"status": "missing_permissions", "message": "user_read"}})
    provider, _ = _elevenlabs(monkeypatch, no_permission, FakeResponse(200, {"tier": "free"}))
    assert provider.voice_slots() is None and provider.voice_slots() is None


def test_elevenlabs_says_when_a_voice_is_gone(monkeypatch):
    gone = FakeResponse(404, {"detail": {"status": "voice_not_found", "message": "A voice with that ID does not exist"}})
    provider, fake = _elevenlabs(monkeypatch, gone, gone, gone)
    with pytest.raises(VoiceNotFound):
        provider.speak("lost", "Hello")
    assert provider.voice_exists("lost") is False
    assert provider.delete_voice("lost") is False, "deleting it freed no voice slot"
    assert [call["method"] for call in fake.calls] == ["POST", "GET", "DELETE"]
    assert fake.calls[1]["url"].endswith("/v1/voices/lost"), "a check makes no audio"
    # The offline demo's voices are never asked about.
    assert provider.voice_exists("demo-abc") is False and provider.delete_voice("demo-abc") is False
    with pytest.raises(VoiceNotFound):
        provider.speak("demo-abc", "Hello")
    assert len(fake.calls) == 3


def test_elevenlabs_keeps_a_voice_it_cant_check(monkeypatch):
    provider, _ = _elevenlabs(
        monkeypatch, FakeResponse(200, {"voice_id": "v1"}), FakeResponse(503, {"detail": "busy"}),
        elevenlabs_provider.requests.ConnectionError("offline"), FakeResponse(200, {}),
    )
    assert provider.voice_exists("v1") is True
    assert provider.voice_exists("v1") is None, "busy: can't tell, so the voice it has stays"
    assert provider.voice_exists("v1") is None, "offline too"
    assert provider.delete_voice("v1") is True


def test_the_demo_voice_murmurs_a_wav_of_its_own():
    voice = DemoVoiceProvider()
    mira, holmes = voice.create_voice("A warm voice", "Mira"), voice.create_voice("A dry voice", "Holmes")
    assert mira.startswith("demo-") and mira != holmes
    clip = voice.speak(mira, "Hello there, everyone! May the best picture win.")
    with wave.open(io.BytesIO(clip)) as wav:
        seconds = wav.getnframes() / wav.getframerate()
        assert wav.getnchannels() == 1 and 1.0 <= seconds <= 6.0
    assert clip == voice.speak(mira, "Hello there, everyone! May the best picture win."), "a line always sounds the same"
    assert clip != voice.speak(holmes, "Hello there, everyone! May the best picture win."), "each character its own"
    assert voice.audio_suffix == ".wav" and voice.voice_exists(mira) is True and voice.delete_voice(mira) is True
    with pytest.raises(ProviderError):
        voice.speak(mira, "   ")
    assert voice.audio_tags is True, "its lines get audio tags, as with ElevenLabs"
    assert voice.speak(mira, "[excited] Hello there, everyone! [laughs] May the best picture win.") == clip, (
        "a murmur has no laughs: only the words count"
    )


# ------------------------------------------------------------------- music
def _music(monkeypatch, *answers: FakeResponse | Exception, **settings: Any):
    fake = _Requests(*answers)
    monkeypatch.setattr(elevenlabs_provider.requests, "post", fake("POST"))
    return ElevenLabsMusicProvider({**SETTINGS, **settings}.get), fake


def _idea(voices: str = "aah") -> MusicIdea:
    return MusicIdea(
        title="The Key That Doesn't Fit",
        tone="magical",
        styles=["whimsical fairy-tale score", "84 BPM", "F Lydian", "celesta", "harp glissandi", "84 BPM"],
        avoid=["comical"],
        sections=[
            MusicSection("Garden maze", 12, ["solo celesta"]),
            MusicSection("The key turns", 18, ["strings swell"], voices),
        ],
        prompt="Whimsical fairy-tale score at 84 BPM in F Lydian with celesta, harp and strings",
        scene="A moonlit garden maze where a giant iron key meets a tiny lock",
    )


def test_eleven_music_composes_ais_plan_without_words(monkeypatch):
    """Every part is instrumental, but for soft wordless voices in one: its text is only their sound."""
    assert SPEC_BY_KEY["elevenlabs_music_model"].default == "music_v2_5", "the newest music model"
    assert SPEC_BY_KEY["elevenlabs_music_seconds"].default == 30
    provider, fake = _music(monkeypatch, FakeResponse(200, None, content=b"ID3 song"))
    assert provider.compose(_idea(), 30) == b"ID3 song" and provider.audio_suffix == ".mp3"
    [call] = fake.calls
    assert call["url"] == "https://api.elevenlabs.io/v1/music"
    assert call["params"] == {"output_format": "mp3_44100_128"}
    assert call["headers"]["xi-api-key"] == "el-test-key"
    body = call["json"]
    assert set(body) == {"composition_plan", "model_id"} and body["model_id"] == "music_v2_5"
    maze, key = body["composition_plan"]["chunks"]
    assert maze["text"] == "[Garden maze]" and key["text"] == "[The key turns]\n(aah)\n(aah)", "no words, only the sound"
    assert maze["duration_ms"] == 12000 and maze["duration_ms"] + key["duration_ms"] == 30000
    assert maze["positive_styles"] == [
        "whimsical fairy-tale score", "84 BPM", "F Lydian", "celesta", "harp glissandi", "solo celesta", "instrumental",
    ]
    assert maze["negative_styles"] == ["comical", "vocals", "lyrics"]
    assert key["positive_styles"][-1] == "airy wordless aah choir in the background"
    assert key["negative_styles"] == ["comical", "lyrics", "lead vocals", "spoken words"]
    assert "context_adherence" not in maze, "the first part keeps the default (high): it sets the piece's direction"
    assert key["context_adherence"] == "medium", "the later parts follow their own styles more, so the music moves on"


def test_an_instrumental_plan_says_so_and_avoids_vocals(monkeypatch):
    provider, fake = _music(monkeypatch, FakeResponse(200, None, content=b"ID3 tune"))
    idea = _idea(voices="")
    assert not idea.vocals
    provider.compose(idea, 30)
    chunks = fake.calls[0]["json"]["composition_plan"]["chunks"]
    assert all("instrumental" in chunk["positive_styles"] and "vocals" in chunk["negative_styles"] for chunk in chunks)
    assert [chunk["text"] for chunk in chunks] == ["[Garden maze]", "[The key turns]"], "nothing to sing"


def test_eleven_music_tries_the_plan_it_suggests_then_a_prompt(monkeypatch):
    """A plan naming a real artist is refused with a suggestion, which is tried; a plan it still doesn't take becomes one
    sentence, and a prompt it refuses, its own suggestion too."""
    suggested = {"chunks": [{"text": "[Song]", "duration_ms": 30000, "positive_styles": ["surf rock"], "negative_styles": []}]}
    refused_plan = FakeResponse(400, {"detail": {"status": "bad_composition_plan", "message": "Names an artist.",
                                                 "data": {"composition_plan_suggestion": suggested}}})
    invalid = FakeResponse(422, {"detail": [{"loc": ["body"], "msg": "bad chunk", "type": "value_error"}]})
    refused_prompt = FakeResponse(400, {"detail": {"status": "bad_prompt", "data": {"prompt_suggestion": "Surf rock, 150 BPM"}}})
    provider, fake = _music(monkeypatch, refused_plan, invalid, refused_prompt, FakeResponse(200, None, content=b"ID3 x"))
    assert provider.compose(_idea(), 30) == b"ID3 x"
    first, second, third, fourth = (call["json"] for call in fake.calls)
    assert second == {"composition_plan": suggested, "model_id": "music_v2_5"}
    assert third == {
        "prompt": "Whimsical fairy-tale score at 84 BPM in F Lydian with celesta, harp and strings. Only soft wordless "
                  "background vocals, no lyrics or words. 30 seconds long.",
        "music_length_ms": 30000, "model_id": "music_v2_5", "force_instrumental": False,
    }
    assert fourth == {**third, "prompt": "Surf rock, 150 BPM"}


def test_eleven_music_says_why_an_account_cant_make_music(monkeypatch):
    """The key, its permissions, the plan or the credits fail the same way every time: no other way is tried, and the
    game isn't asked to try again (ProviderNotConfigured)."""
    cases = [
        (FakeResponse(401, {"detail": {"status": "missing_permissions", "message": "music_generation"}}), "isn't allowed to make music"),
        (FakeResponse(402, {"detail": {"status": "paid_plan_required"}}), "needs a paid ElevenLabs plan"),
        (FakeResponse(401, {"detail": {"status": "quota_exceeded"}}), "credits are used up"),
        (FakeResponse(401, {"detail": {"status": "invalid_api_key"}}), "rejected this key"),
    ]
    for answer, said in cases:
        provider, fake = _music(monkeypatch, answer)
        with pytest.raises(ProviderNotConfigured, match=said):
            provider.compose(_idea(), 30)
        assert len(fake.calls) == 1
    provider, _ = _music(monkeypatch, FakeResponse(503, {"detail": "overloaded"}))
    with pytest.raises(TransientProviderError):
        provider.compose(_idea(), 30)
    refused = {"detail": {"status": "bad_prompt", "message": "Harmful."}}
    provider, fake = _music(monkeypatch, FakeResponse(400, {"detail": {"status": "bad_composition_plan"}}), FakeResponse(400, refused))
    with pytest.raises(ProviderError, match="wouldn't compose music"):
        provider.compose(_idea(), 30)
    assert "prompt" in fake.calls[1]["json"], "a plan it refused without a suggestion is tried as a sentence"
    with pytest.raises(ProviderNotConfigured, match="ElevenLabs API key"):
        ElevenLabsMusicProvider({}.get).compose(_idea(), 30)


def test_music_sections_fit_the_track_and_the_music_model():
    fit = elevenlabs_provider._durations
    assert fit([4, 26], 30000) == [4000, 26000]
    assert fit([1, 1, 28], 30000) == [3000, 3000, 24000], "at least 3 seconds each"
    assert sum(fit([5, 0, 0.5], 10000)) == 10000 and min(fit([5, 0, 0.5], 10000)) >= 3000
    assert fit([0, 0], 30000) == [15000, 15000], "no lengths planned: the same each"
    many = [MusicSection(f"Part {n}", 5, []) for n in range(6)]
    plan = elevenlabs_provider.composition_plan(MusicIdea("T", "epic", ["epic"], sections=many), 10)
    assert len(plan["chunks"]) == 3 and sum(chunk["duration_ms"] for chunk in plan["chunks"]) == 10000, "as many as fit"
    older = elevenlabs_provider.composition_plan(_idea(), 30, "music_v1")
    assert older["positive_global_styles"][0] == "whimsical fairy-tale score", "music_v1 takes its older shape of a plan"
    assert [section["lines"] for section in older["sections"]] == [[], ["(aah)", "(aah)"]]
    assert not any("context_adherence" in section for section in older["sections"]), "only chunks have it"
    assert older["sections"][0]["negative_local_styles"] == ["vocals", "lyrics"]


class _Answers(DemoTextProvider):
    """A text model that answers the music's plan with ``answer``, and keeps what it was asked and shown."""

    def __init__(self, answer: dict):
        super().__init__()
        self.answer = answer
        self.asked: list[dict[str, Any]] = []

    def generate(self, prompt, **kwargs):
        self.asked.append({"prompt": prompt, **kwargs})
        return json.dumps(self.answer)


def test_ais_music_plan_is_kept_to_music_without_words():
    """Lyrics the AI writes anyway are left out, and only one part of a short piece has voices: soft and wordless."""
    text = _Answers({
        "scene": "  A garden tea party for robots, on a bright spring afternoon ",
        "title": "  Tea Time Waltz  ", "tone": "Whimsical",
        "styles": ["chamber waltz", "chamber waltz", "", "92 BPM", *(f"style {n}" for n in range(20))],
        "avoid": "comical",
        "sections": [{"name": "Verse", "seconds": "12", "voices": "(Ooh)", "lyrics": ["Robots pour the tea"]},
                     "not a part", {"name": "Bloom", "seconds": 10, "voices": "aah"},
                     {"name": "Sing", "seconds": 8, "voices": "la la"}, *({"name": f"Part {n}", "seconds": 4} for n in range(3))],
        "prompt": "Whimsical chamber waltz at 92 BPM with pizzicato strings and celesta",
    })
    picture = ImageInput(png_bytes(), "image/png", "picture.png")
    idea = agents.write_music(text, "Robots at a tea party", "A robot pours tea", "Photorealistic", ["Derek"], "", 30, picture)
    asked = text.asked[0]
    assert asked["task"] == "music_prompt" and asked["json_mode"] is True, "its own task, so demo mode answers it"
    assert asked["images"] == [picture], "AI looks at the picture itself"
    assert "The picture is attached." in asked["prompt"] and "Never words, never lyrics, never a lead singer." in asked["prompt"]
    assert (idea.title, idea.tone, idea.scene) == ("Tea Time Waltz", "whimsical", "A garden tea party for robots, on a bright spring afternoon")
    assert idea.styles[:2] == ["chamber waltz", "92 BPM"] and len(idea.styles) == agents.MUSIC_STYLES, "no repeats, not too many"
    assert idea.avoid == ["comical"]
    assert len(idea.sections) == agents.MUSIC_SECTIONS and idea.sections[0].seconds == 12
    assert [section.voices for section in idea.sections] == ["ooh", "", "", ""], "one part with voices, and only a sound"
    assert idea.vocals and "lyrics" not in json.dumps(idea.as_dict()), "no words anywhere"

    long = agents.write_music(_Answers({"styles": ["ambient"], "sections": [
        {"name": "A", "voices": "mm"}, {"name": "B", "voices": "aah"}, {"name": "C", "voices": "ooh"}]}), "Fog", "Fog", seconds=60)
    assert [section.voices for section in long.sections] == ["mm", "aah", ""], "two parts at most in a long piece"
    quiet = agents.write_music(_Answers({"tone": "very very strange mood", "styles": ["ambient"],
                                         "sections": [{"name": "Drift"}]}), "Fog", "Fog")
    assert quiet.tone == "everyday" and not quiet.vocals and quiet.title == "Fog"
    assert _Answers({}).asked == [] and agents.write_music(_Answers({"styles": ["ambient"]}), "Fog", "Fog").sections[0].name == "Music"
    wrapped = agents.write_music(_Answers({"styles": ["ambient"], "sections": [[
        {"name": "Mist", "seconds": 7}, {"name": "Bloom", "seconds": 23, "voices": "aah"}]]}), "Fog", "Fog")
    assert [(part.name, part.seconds) for part in wrapped.sections] == [("Mist", 7), ("Bloom", 23)] and wrapped.vocals, (
        "Gemini now and then wraps the parts in one more list: they're kept, not lost to one 30-second block")
    with pytest.raises(ProviderError):
        agents.write_music(_Answers({"title": "Nothing"}), "Fog", "Fog")


def test_the_music_plan_changes_early_and_plays_on_to_the_end():
    """The music changes about 7 seconds in, so everyone is drawn in early, and its last part plays on to the very end:
    no silence before the picture's music is over. The example's three parts show that shape at every length."""
    for seconds in (10, 20, 30, 60):  # Settings' Music length goes from 10 to 60 seconds
        example = json.loads(prompts.music_prompt("Fog", "A foggy harbor", seconds=seconds).split("RETURN JSON ONLY:")[1])
        lengths = [part["seconds"] for part in example["sections"]]
        assert len(lengths) == 3 and sum(lengths) == seconds and min(lengths) >= 3, (seconds, lengths)
    request = prompts.music_prompt("Fog", "A foggy harbor", seconds=30)
    assert json.loads(request.split("RETURN JSON ONLY:")[1])["sections"][0]["seconds"] == 7
    assert "The first part lasts about 7 seconds" in request and "The last part plays on to the very end" in request


def test_the_music_plan_varies_its_key_and_briefs_each_part():
    """Left to choose, AI put nearly every piece in D minor, so each plan is offered three home notes at random. Each
    part is named by its role and says what plays in it ("just" when only some instruments do), as in Eleven Music's
    own examples: otherwise it plays every instrument of the piece all the time."""
    request = prompts.music_prompt("Fog", "A foggy harbor", notes=["F#", "Bb", "E"])
    assert "on one of these home notes, drawn at random so the pieces don't all sound alike: F#, Bb or E." in request
    offered: set[str] = set()
    for _ in range(40):
        line = next(line for line in prompts.music_prompt("Fog", "A fog").splitlines() if "home notes" in line)
        notes = line.split("alike: ")[1].split(".")[0].replace(" or ", ", ").split(", ")
        assert len(set(notes)) == 3 and set(notes) <= set(prompts.MUSIC_NOTES), notes
        offered |= set(notes)
    assert len(offered) >= 8, "different notes from plan to plan"
    example = json.loads(request.split("RETURN JSON ONLY:")[1])
    assert [part["name"] for part in example["sections"]] == ["Intro", "Theme", "Finale"], "named by their role"
    assert example["sections"][0]["styles"][0].startswith("just "), "a sparse part says so"
    assert 'Without "just", the music model plays every instrument' in request


def test_what_the_music_is_like_for_the_camera_moves():
    """The picture viewer moves over a picture to its music (static/js/motion.js): its mood, its tempo, its bars and how
    long its parts were planned, read from AI's plan. Nothing else of the plan: it goes out with the ballot."""
    idea = MusicIdea("Harbor at dawn", "Serene", ["slow ambient folk", "Lydian mode", "64 BPM", "felt piano"],
                     sections=[MusicSection("Intro", 7), MusicSection("Theme", 14.25), MusicSection("Finale", 0)])
    assert music_feel(idea.as_dict()) == {"tone": "serene", "bpm": 64, "beats": 4, "parts": [7.0, 14.2]}
    assert music_feel({"styles": ["Viennese waltz in 3/4", "about 92.5 bpm"]})["beats"] == 3
    assert music_feel({"styles": ["a gentle waltz", "88 BPM"]}) == {"tone": "", "bpm": 88, "beats": 3, "parts": []}
    assert music_feel({"styles": ["300 BPM", "12 bpm"], "sections": [{"seconds": "x"}, "7"]})["bpm"] == 0, (
        "no tempo it couldn't be")
    assert music_feel(None) == {} and music_feel("tense") == {}


def test_the_camera_moves_know_every_mood_ai_can_give_music():
    """Each mood a soundtrack can have (prompts.MUSIC_TONES) has its own way of shooting the picture in the picture
    viewer (TONE_STYLES in static/js/lib/moves.js): a new mood would otherwise only be guessed from its name."""
    script = (Path(__file__).resolve().parents[1] / "pictureplayoff/static/js/lib/moves.js").read_text(encoding="utf-8")
    block = re.search(r"export const TONE_STYLES = \{(.*?)\};", script, re.S)
    assert block, "TONE_STYLES is where it was"
    moods = dict(re.findall(r"(\w+): \"(\w+)\"", block.group(1)))
    assert set(moods) == set(prompts.MUSIC_TONES)
    table = re.search(r"^const STYLES = \{\n(.*?)^\};", script, re.S | re.M)
    assert table, "STYLES is where it was"
    styles = set(re.findall(r"^  (\w+): \{$", table.group(1), re.M))
    assert set(moods.values()) <= styles and len(styles) == 7, "every mood is shot in one of the seven ways"


def test_the_demo_plans_and_composes_a_tune_for_every_picture():
    request = prompts.music_prompt("A haunted house party", "Anya dances with a ghost", "", ["Anya"], "Russian", 30)
    idea = agents.write_music(DemoTextProvider(), "A haunted house party", "Anya dances with a ghost", people=["Anya"],
                              language="Russian")
    assert "Anya" in request and idea.tone == "spooky", "the demo hears the mood in the words"
    assert all(section.voices in ("", *prompts.MUSIC_VOICES) for section in idea.sections)
    audio = DemoMusicProvider().compose(idea, 30)
    with wave.open(io.BytesIO(audio)) as tune:
        assert tune.getnchannels() == 1 and 8 <= tune.getnframes() / tune.getframerate() <= 14, "a short demo tune"
    assert DemoMusicProvider().compose(idea, 30) == audio, "the same plan, the same tune"


PLAN = "[00:00-00:03] Grandma (images 2 and 3) knits at the window. [00:03-00:07] The yarn snags. Sound: clicks."


def test_ais_video_plan_picks_one_place_for_the_picture():
    """AI sees the winning picture and the people's photos, exactly as the video model gets them, and says where the
    picture sits in the clip: one of the places the video model can put it, else the first one offered."""
    text = _Answers({"idea": "  Grandma wins the knitting war ", "frame": " End. ", "story": "It unravels", "prompt": PLAN})
    images = [ImageInput(png_bytes(), "image/png", "picture.png"), ImageInput(b"front", "image/jpeg", "front.jpg")]
    people = [prompts.VideoImages("Grandma", "loves knitting", [2, 3])]
    idea = agents.write_video(text, topic="Hobbies", scene="Grandma knits", style="Photorealistic", people=people,
                              images=images, seconds=10, frames=["end", "start", "reference"])
    asked = text.asked[0]
    assert asked["task"] == "video_prompt" and asked["json_mode"] is True, "its own task, so demo mode answers it"
    assert asked["images"] == images and "Grandma: images 2 and 3, photos of a real person" in asked["prompt"]
    assert (idea.frame, idea.idea, idea.story, idea.prompt) == ("end", "Grandma wins the knitting war", "It unravels", PLAN)

    def frame(answer: str, frames: list[str]) -> str:
        return agents.write_video(_Answers({"frame": answer, "prompt": PLAN}), topic="", scene="", style="", people=[],
                                  images=[], seconds=10, frames=frames).frame

    assert frame("reference", ["end", "reference"]) == "reference"
    assert frame("end|start|reference", ["end", "start", "reference"]) == "end", "the example copied: the first one"
    assert frame("start", ["end", "reference"]) == "end", "a place the video model can't put it: the first one"
    with pytest.raises(ProviderError, match="didn't describe the video"):
        agents.write_video(_Answers({"frame": "end", "prompt": "Too short."}), topic="", scene="", style="", people=[],
                           images=[], seconds=10, frames=["end"])


def test_the_video_plan_offers_only_the_places_it_is_given():
    """Where the picture can sit, who has images (and who the video model keeps apart without any), and three timed
    beats that fill the clip. People are placed where they are in image 1 only when the clip may open on it."""
    people = [prompts.VideoImages("Anya", "", [2, 3]), prompts.VideoImages("Bob", "uncle", [])]
    request = prompts.video_prompt("Fog", "A foggy harbor", "", people, 10, ["end", "reference"])
    assert '- "end": ' in request and '- "reference": ' in request and '"start"' not in request
    assert "Bob: no images of their own" in request and 'like "the woman in the red coat (images 2 and 3)"' in request
    assert 'and say where they are in your shot (not where they stand in image 1), so the video model' in request
    assert "Write no names at all" in request, "the people list names them for AI, the prompt it writes doesn't"
    assert "[00:00-00:03] The setup" in request and "[00:03-00:07] The turn" in request
    assert "[00:07-00:10] The payoff" in request and "No captions, subtitles" in request
    example = json.loads(request.split("RETURN JSON ONLY:")[1])
    assert example["frame"] == "end|reference" and example["prompt"].startswith("[00:00-00:03]")
    alone = prompts.video_prompt("Fog", "A foggy harbor", "", [], 8, ["start"])
    assert 'Use "start" for "frame"' in alone and "None named: image 1 is the only image." in alone
    assert "describe them by where they are in the frame and how they look in image 1 (hair, clothes)," in alone
    assert "Write no names at all" in alone, "a name in the description stays out of the video too"
    assert "[00:06-00:08] The payoff" in alone
    for seconds in range(1, 16):  # xAI's videos may be as short as a second
        beats = prompts._video_beats(seconds)
        assert len(beats) == 3 and beats[-1].endswith(f"{seconds:02d}]" if seconds >= 3 else f"{seconds}.0s]")


def test_every_winner_video_takes_the_picture_as_a_reference():
    """AI's plan is offered one place for the picture: a reference, never a frame of the clip. Worded softer, Gemini
    Omni still opened on the picture every time (2026-12-06), so AI's plan and Omni are both told firmly, and people
    are placed in AI's own shot, not where they stand in the picture."""
    text = _Answers({"idea": "Chaos", "frame": "start", "story": "It falls apart", "prompt": PLAN})
    client = FakeOmni()
    provider = gemini(google_provider.GoogleVideoProvider, client)
    idea, request = videos.plan(
        text, provider, topic="Hobbies", scene="Grandma knits", style="Photorealistic",
        people=[VideoPerson("Grandma", "loves knitting", [ImageInput(b"grandma front", "image/jpeg", "front.jpg")])],
        picture=ImageInput(png_bytes(), "image/png", "winner.png"),
    )
    asked = text.asked[0]["prompt"]
    assert 'Use "reference" for "frame": ' in asked and '"start"' not in asked and '"end"' not in asked
    assert "Image 1 is never a frame of the video: its first shot is a camera setup of your own" in asked
    assert "and say where they are in your shot (not where they stand in image 1), so the video model" in asked
    assert idea.frame == request.frame == "reference", "AI's answer can't put the picture anywhere else"
    assert request.prompt.startswith("Image 1 is a reference, not a frame of this video: it shows the world")
    assert [person.name for person in request.people] == ["Grandma"], "one person: her photo comes along"
    assert "If image 1 shows people, animals or other beings, each of them keeps exactly the likeness" in request.prompt
    assert provider.generate_video(request) == b"mp4 bytes"
    *images, sent = client.calls[0]["input"]
    assert len(images) == 2, "the picture and Grandma's photo"
    assert sent["text"].startswith("The first image is a reference, not a frame of this video:")
    assert "The video never shows the first image's composition: its first frame is a different angle" in sent["text"]
    assert "If the first image shows people, animals or other beings" in sent["text"]

    # Three people: more than Omni keeps apart, so it gets the picture alone, and AI tells them apart by their look.
    family = _Answers({"idea": "Chaos", "frame": "reference", "story": "It falls apart", "prompt": PLAN})
    photo = ImageInput(b"front", "image/jpeg", "front.jpg")
    _, crowd = videos.plan(
        family, provider, topic="Hobbies", scene="A family knits", style="Photorealistic",
        people=[VideoPerson(name, "", [photo]) for name in ("Grandma", "Anya", "Bob")],
        picture=ImageInput(png_bytes(), "image/png", "winner.png"),
    )
    assert "- Grandma: no images of their own" in family.asked[0]["prompt"]
    assert "describe them by how they look in image 1" in family.asked[0]["prompt"]
    assert crowd.people == [] and "photo of a real person" not in crowd.prompt
    assert "If image 1 shows people, animals or other beings, each of them keeps exactly the likeness" in crowd.prompt
    assert "Keep every person looking like themselves" not in crowd.prompt, "that one is for people's photos"

    alone = _Answers({"idea": "Chaos", "frame": "reference", "story": "It falls apart", "prompt": PLAN})
    _, harbor = videos.plan(alone, provider, topic="Fog", scene="A foggy harbor", style="", people=[],
                            picture=ImageInput(png_bytes(), "image/png", "winner.png"))
    assert "If image 1 shows people, animals or other beings" in harbor.prompt, "a picture with nobody named too"
    assert ("describe them by how they look in image 1 (hair, clothes) and where they are in your shot (not where "
            "they stand in image 1)") in alone.asked[0]["prompt"]


def test_the_demo_plans_a_video_with_the_people_in_it():
    people = [prompts.VideoImages("Anya", "", [2, 3]), prompts.VideoImages("Mira", "", [4], True)]
    idea = agents.write_video(DemoTextProvider(), topic="Robots at a tea party", scene="Anya pours tea", style="",
                              people=people, images=[], seconds=10, frames=["end", "reference"])
    assert idea.frame in ("end", "reference")
    assert "the person from images 2 and 3 and the person from image 4" in idea.prompt and "Anya" not in idea.prompt
    assert idea.prompt.startswith("[00:00-00:03]")


def test_a_name_ai_leaves_in_the_video_prompt_is_taken_out():
    """Gemini Omni refuses names that look like real people's (an AI character called "Vladimir Harkonen" was enough):
    a name AI writes anyway becomes the person's images, whole or in part, any case for a name of several words. Words
    that only look like part of a name stay."""
    people = [
        prompts.VideoImages("Vladimir Harkonen", "", [2]), prompts.VideoImages("Iris", "", [3]),
        prompts.VideoImages("Gen Z girl", "", []), prompts.VideoImages("The Baron", "", [4]),
    ]
    plan = ("[00:00-00:03] VLADIMIR HARKONEN (image 2) lifts a toddler; Harkonen sighs. Iris's iris narrows. "
            "The Gen Z girl films it, like a little girl would. The camera finds The Baron. Vladimir's cape flaps.")
    assert videos.unnamed(plan, people) == (
        "[00:00-00:03] the person from image 2 (image 2) lifts a toddler; the person from image 2 sighs. the person from "
        "image 3's iris narrows. The someone films it, like a little girl would. The camera finds the person from "
        "image 4. the person from image 2's cape flaps."
    )
    assert videos.unnamed("Nobody here.", []) == "Nobody here."


def test_the_video_request_names_nobody_even_when_ais_plan_does():
    """What the video model gets, plan and image list alike, has no name in it; AI's plan as kept with the round is
    the one that was sent."""
    plan = "[00:00-00:03] Vladimir Harkonen (image 2) juggles plates. [00:03-00:07] Vladimir drops one. Sound: a crash."
    text = _Answers({"idea": "Chaos", "frame": "end", "story": "It falls apart", "prompt": plan})
    provider, sessions, _ = make_video({})
    portrait = ImageInput(b"portrait", "image/png", "portrait.png")
    idea, request = videos.plan(
        text, provider, topic="Circus", scene="Vladimir Harkonen juggles", style="Photorealistic",
        people=[VideoPerson("Vladimir Harkonen", "a pale baron", [portrait], portrait=True)],
        picture=ImageInput(png_bytes(), "image/png", "winner.png"),
    )
    assert "Vladimir Harkonen: image 2, the portrait of an AI character" in text.asked[0]["prompt"], "AI knows who"
    assert "Vladimir" not in request.prompt and "Harkonen" not in request.prompt
    assert "Image 2 is the portrait of a character in image 1" in request.prompt
    assert idea.prompt == "[00:00-00:03] the person from image 2 (image 2) juggles plates. [00:03-00:07] the person from " \
        "image 2 drops one. Sound: a crash." and idea.prompt in request.prompt
    assert not sessions.calls, "planning sends nothing to the video model"


# ------------------------------------------------------- the voice service's line
def test_the_voice_service_takes_two_requests_at_once_the_most_urgent_first(run):
    """An ElevenLabs account makes only so many things at once: the game sends it two, and when one is over, the most
    urgent one waiting goes next (a line read aloud, then a voice being made, then music), each kind in turn."""
    assert elevenlabs_provider.CONCURRENT_REQUESTS == 2

    async def scenario():
        line = RequestQueue(2)
        started: list[str] = []
        done = {name: asyncio.Event() for name in ("m1", "m2", "m3", "s1", "v1", "s2")}

        async def request(name: str, priority: int) -> None:
            async with line.turn(priority):
                started.append(name)
                await done[name].wait()

        tasks = [asyncio.ensure_future(request("m1", MUSIC)), asyncio.ensure_future(request("m2", MUSIC))]
        await asyncio.sleep(0)
        for name, priority in (("m3", MUSIC), ("s1", SPEECH), ("v1", VOICE), ("s2", SPEECH)):
            tasks.append(asyncio.ensure_future(request(name, priority)))
            await asyncio.sleep(0)
        assert started == ["m1", "m2"] and line.busy == 2 and line.waiting == 4
        for name in ("m1", "m2", "s1", "s2", "v1", "m3"):
            done[name].set()
            await asyncio.sleep(0.01)
        await asyncio.gather(*tasks)
        assert started == ["m1", "m2", "s1", "s2", "v1", "m3"], "the lines read aloud first, the music last"
        assert line.busy == 0 and line.waiting == 0

    run(scenario())


def test_a_request_called_off_gives_its_turn_to_the_next(run):
    async def scenario():
        line = RequestQueue(1)
        hold = asyncio.Event()
        ran: list[str] = []

        async def request(name: str, priority: int = MUSIC) -> None:
            async with line.turn(priority):
                ran.append(name)
                if name == "first":
                    await hold.wait()

        first = asyncio.ensure_future(request("first"))
        await asyncio.sleep(0)
        waiting = asyncio.ensure_future(request("called off"))
        last = asyncio.ensure_future(request("last"))
        await asyncio.sleep(0)
        waiting.cancel()  # called off while it waits: it never runs
        await asyncio.sleep(0)
        assert line.waiting == 1
        hold.set()
        await asyncio.gather(first, last)
        assert ran == ["first", "last"] and line.busy == 0

        # Called off just as its turn came: the turn goes on to the next one.
        held = line.turn(MUSIC)
        await held.__aenter__()
        unlucky = asyncio.ensure_future(request("unlucky"))
        after = asyncio.ensure_future(request("after"))
        await asyncio.sleep(0)
        await held.__aexit__(None, None, None)  # its turn passes to "unlucky", which hasn't run yet...
        unlucky.cancel()  # ...and is called off now
        await asyncio.gather(unlucky, after, return_exceptions=True)
        assert ran[-1] == "after" and "unlucky" not in ran and line.busy == 0 and line.waiting == 0

    run(scenario())


# ------------------------------------------- what stands in the way, in a word
def test_a_failed_request_says_what_stands_in_the_way():
    """A picture or a line that fails names its problem (providers/problems.py): Home, Settings and the host's game
    screen show it in plain words with its fix, and a problem only the person can fix isn't tried again."""
    cases = [
        (OpenAIImageProvider, FakeResponse(401, {"error": {"code": "invalid_api_key", "message": "Incorrect key"}}), "wrong_key"),
        (OpenAIImageProvider, FakeResponse(429, {"error": {"code": "insufficient_quota", "type": "insufficient_quota"}}), "no_balance"),
        (OpenAIImageProvider, FakeResponse(403, {"error": {"message": "Your organization must be verified to use the model."}}), "verify_identity"),
        (OpenAITextProvider, FakeResponse(429, {"error": {"code": "insufficient_quota", "type": "insufficient_quota", "message": "quota"}}), "no_balance"),
        (OpenAITextProvider, FakeResponse(401, {"error": {"code": "invalid_api_key", "message": "Incorrect key"}}), "wrong_key"),
    ]
    for provider_class, response, problem in cases:
        provider, _ = make(provider_class, response)
        with pytest.raises(ProviderError) as info:
            provider.generate_scene("x") if provider_class is OpenAIImageProvider else provider.generate("hi")
        assert info.value.problem == problem, (provider_class.__name__, response.status_code)
        assert not isinstance(info.value, TransientProviderError), "a key, a balance or an ID check doesn't pass by itself"
    provider, _ = make(OpenAITextProvider, FakeResponse(429, {"error": {"code": "rate_limit_exceeded", "message": "slow down"}}))
    with pytest.raises(TransientProviderError) as info:
        provider.generate("hi")
    assert info.value.problem == "busy"


def test_google_pictures_without_billing_need_a_card_not_another_try():
    """Google has no free tier for pictures: a picture without billing is refused as a used-up free quota, which
    trying again can't fix and billing does."""
    from google.genai import errors

    free = errors.ClientError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                                              "message": "Quota exceeded for metric: generate_content_free_tier_requests, limit: 0"}})
    with pytest.raises(ProviderError) as info:
        gemini(google_provider.GoogleImageProvider, FakeGemini(error=free)).generate_scene("x")
    assert info.value.problem == "no_payment" and not isinstance(info.value, TransientProviderError)
    wrong = errors.ClientError(400, {"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "API key not valid.",
                                               "details": [{"reason": "API_KEY_INVALID"}]}})
    with pytest.raises(ProviderError) as info:
        gemini(google_provider.GoogleImageProvider, FakeGemini(error=wrong)).generate_scene("x")
    assert info.value.problem == "wrong_key"
    busy = errors.ServerError(503, {"error": {"code": 503, "status": "UNAVAILABLE", "message": "overloaded"}})
    with pytest.raises(TransientProviderError) as info:
        gemini(google_provider.GoogleImageProvider, FakeGemini(error=busy)).generate_scene("x")
    assert info.value.problem == "busy"


def test_each_problem_reads_as_a_plain_sentence_for_its_company():
    from pictureplayoff.providers.base import PROBLEMS
    from pictureplayoff.providers.base import ProviderError as Failure
    from pictureplayoff.providers.problems import explain, sentence

    for company in ("google", "openai", "xai", "elevenlabs"):
        for problem in ("wrong_key", "no_balance", "busy", "unreachable", "not_in_country", "no_access"):
            assert sentence(company, problem), (company, problem)
    from pictureplayoff.providers.problems import SENTENCES

    assert {problem for _, problem in SENTENCES} <= set(PROBLEMS)
    assert explain(Failure("raw words", problem="wrong_key"), "google").startswith("Google didn't accept this key.")
    assert explain(Failure("raw words"), "google") == "raw words", "no problem named: the provider's own words"
    assert explain(Failure("raw words", problem="wrong_key"), "demo") == "raw words"


# -------------------------------------------------- the custom AI's example recipes
# The folder's examples/ (custom_ai/templates/examples): what a host's coding agent copies from. They call requests'
# functions directly, so each test swaps the module's requests for one answering from a ScriptedSession.
def _example(name: str, routes: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> tuple[Any, ScriptedSession]:
    import importlib.util

    import requests

    from pictureplayoff import custom_ai

    path = Path(custom_ai.__file__).parent / "templates" / "examples" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"example_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    session = ScriptedSession(routes)
    fake = NS(post=session.post, get=session.get, RequestException=requests.RequestException)
    monkeypatch.setattr(module, "requests", fake)
    return module, session


def _ctx(tmp_path: Path, options: dict[str, Any], secrets: dict[str, str] | None = None, writes: list | None = None):
    from pictureplayoff import custom_ai

    def writer(prompt: str, system: str = "", json: bool = False) -> str:
        (writes if writes is not None else []).append(prompt)
        return "A fox on a bench, morning light, watercolor"

    return custom_ai.Context(folder=tmp_path, secrets=secrets or {}, options=options, timeout=30,
                             log=logging.getLogger("test"), writer=writer)


def test_the_openai_style_text_example_sends_pictures_and_schemas(tmp_path, monkeypatch):
    from pictureplayoff import custom_ai

    answer = FakeResponse(200, {"choices": [{"message": {"content": '{"prompt": "A fox", "why": "Fun"}'}}]})
    module, session = _example("openai_compatible", {"/chat/completions": answer, "/models": FakeResponse(200, {})},
                               monkeypatch)
    ctx = _ctx(tmp_path, {"text_url": "http://127.0.0.1:1234/v1/", "text_model": "gemma3:27b",
                          "text_extra": {"think": False}}, {"text_key": "sk-local"})
    image = custom_ai.Image(png_bytes(), "image/png", label="image_file=image_1", alt="A fox")
    request = custom_ai.TextRequest(task="vote", prompt="Pick one", system="You are Mira.", images=(image,), json=True,
                                    schema={"type": "object"}, temperature=0.8)
    assert module.write(request, ctx) == '{"prompt": "A fox", "why": "Fun"}'
    call = session.calls[0]
    assert call["url"] == "http://127.0.0.1:1234/v1/chat/completions"
    assert call["headers"] == {"Authorization": "Bearer sk-local"} and call["timeout"] == 30
    body = call["json"]
    assert body["model"] == "gemma3:27b" and body["temperature"] == 0.8 and body["think"] is False
    assert body["messages"][0] == {"role": "system", "content": "You are Mira."}
    parts = body["messages"][1]["content"]
    assert [part["type"] for part in parts] == ["text", "text", "image_url"] and parts[1]["text"] == "image_file=image_1"
    assert parts[2]["image_url"]["url"].startswith("data:image/png;base64,")
    assert body["response_format"]["json_schema"] == {"name": "vote", "strict": True, "schema": {"type": "object"}}
    assert module.ready(ctx) == ""


def test_the_openai_style_pictures_example_shortens_long_prompts(tmp_path, monkeypatch):
    from pictureplayoff import custom_ai

    picture = base64.b64encode(png_bytes()).decode()
    module, session = _example("openai_images", {"/images/generations": FakeResponse(200, {"data": [{"b64_json": picture}]})},
                               monkeypatch)
    writes: list[str] = []
    ctx = _ctx(tmp_path, {"picture_url": "http://127.0.0.1:8080/v1", "picture_model": "flux.1-dev",
                          "picture_max_characters": 60}, writes=writes)
    scene = custom_ai.PictureRequest(kind="scene", prompt="A fox reading a newspaper " * 5, style="Watercolor")
    assert module.paint(scene, ctx) == png_bytes()
    body = session.calls[0]["json"]
    assert body["size"] == "1024x768" and body["response_format"] == "b64_json" and len(body["prompt"]) <= 60
    assert writes and "Watercolor" in writes[0], "too long: its own text job shortens it, style and all"
    module.paint(custom_ai.PictureRequest(kind="portrait", prompt="Mira", shape="1:1"), ctx)
    assert session.calls[1]["json"]["size"] == "1024x1024"


def test_the_comfyui_example_runs_its_workflow(tmp_path, monkeypatch):
    import shutil

    from pictureplayoff import custom_ai

    examples = Path(custom_ai.__file__).parent / "templates" / "examples"
    shutil.copy(examples / "comfyui_workflow.json", tmp_path / "comfyui_workflow.json")
    image = {"filename": "PicturePlayoff_0001.png", "subfolder": "", "type": "output"}
    module, session = _example("comfyui", {
        "/prompt": FakeResponse(200, {"prompt_id": "p1"}),
        "/history/p1": FakeResponse(200, {"p1": {"outputs": {"9": {"images": [image]}}}}),
        "/view": FakeResponse(200, None, content=png_bytes()),
        "/system_stats": FakeResponse(200, {}),
    }, monkeypatch)
    ctx = _ctx(tmp_path, {"comfyui_url": "http://127.0.0.1:8188"})
    assert module.paint(custom_ai.PictureRequest(kind="scene", prompt="A fox", style="Watercolor"), ctx) == png_bytes()
    workflow = session.calls[0]["json"]["prompt"]
    assert workflow["6"]["inputs"]["text"] == "A fox on a bench, morning light, watercolor", "shortened for 77 tokens"
    assert (workflow["5"]["inputs"]["width"], workflow["5"]["inputs"]["height"]) == (1152, 864)
    assert isinstance(workflow["3"]["inputs"]["seed"], int)
    assert session.calls[2]["params"] == image
    assert module.ready(ctx) == ""



def _asked(writes: list[str], answer: str):
    """A custom AI's ctx.write that answers ``answer``, keeping what it was asked."""
    def writer(prompt: str, system: str = "", json: bool = False) -> str:
        writes.append(prompt)
        return answer
    return writer


def test_the_openai_style_speech_example_picks_a_voice_and_speaks(tmp_path, monkeypatch):
    from pictureplayoff import custom_ai

    module, session = _example("openai_speech", {"/audio/speech": FakeResponse(200, None, content=b"ID3voice")},
                               monkeypatch)
    writes: list[str] = []
    voices = {"af_sky": "young American woman, bright", "bm_george": "older British man, deep"}
    ctx = custom_ai.Context(folder=tmp_path, secrets={"speech_key": "sk-v"}, timeout=30, log=logging.getLogger("t"),
                            options={"speech_url": "https://api.venice.ai/api/v1", "speech_model": "tts-kokoro",
                                     "speech_voices": voices},
                            writer=_asked(writes, '{"voice": "bm_george"}'))
    design = custom_ai.VoiceDesign(name="PicturePlayoff Captain", description="A gravelly old sea captain")
    assert module.design_voice(design, ctx) == "bm_george"
    assert "older British man, deep" in writes[0] and "gravelly old sea captain" in writes[0]
    assert module.speak(custom_ai.Speech(voice_id="bm_george", text="Ahoy!"), ctx) == b"ID3voice"
    call = session.calls[0]
    assert call["url"] == "https://api.venice.ai/api/v1/audio/speech" and call["headers"] == {"Authorization": "Bearer sk-v"}
    assert call["json"] == {"model": "tts-kokoro", "voice": "bm_george", "input": "Ahoy!", "response_format": "mp3"}
    with pytest.raises(custom_ai.UnknownVoice):
        module.speak(custom_ai.Speech(voice_id="am_gone", text="Hi"), ctx)  # the game designs a new voice


def test_the_venice_example_paints_composes_and_films(tmp_path, monkeypatch):
    from pictureplayoff import custom_ai

    picture = base64.b64encode(png_bytes()).decode()
    module, session = _example("venice", {
        "/image/generate": [FakeResponse(200, {"images": [picture]}), FakeResponse(422, {"error": "Not allowed"})],
        "/audio/queue": FakeResponse(200, {"queue_id": "a1", "status": "QUEUED"}),
        "/audio/retrieve": [FakeResponse(200, {"status": "PROCESSING"}),
                            FakeResponse(200, None, headers={"Content-Type": "audio/mpeg"}, content=b"ID3music")],
        "/audio/complete": FakeResponse(200, {}),
        "/video/queue": FakeResponse(200, {"queue_id": "v1"}),
        "/video/retrieve": FakeResponse(200, None, headers={"Content-Type": "video/mp4"}, content=b"....ftypisom"),
        "/video/complete": FakeResponse(200, {}),
    }, monkeypatch)
    ctx = _ctx(tmp_path, {"venice_poll_seconds": 0}, {"venice_key": "vk"})
    assert module.paint(custom_ai.PictureRequest(kind="scene", prompt="A fox", style="Watercolor"), ctx) == png_bytes()
    body = session.calls[0]["json"]
    assert body["aspect_ratio"] == "4:3" and body["prompt"] == "A fox\n\nWatercolor" and body["format"] == "png"
    with pytest.raises(custom_ai.Refused, match="Not allowed"):
        module.paint(custom_ai.PictureRequest(kind="portrait", prompt="Mira"), ctx)
    music = custom_ai.MusicRequest(prompt="A gentle waltz", seconds=30, styles=("waltz",), avoid=("drums",),
                                   parts=(custom_ai.MusicPart("Theme", 30, ("accordion",)),))
    assert module.compose(music, ctx) == b"ID3music"
    queued = next(call for call in session.calls if call["url"].endswith("/audio/queue"))["json"]
    assert queued["duration_seconds"] == 30 and queued["force_instrumental"] and "no drums" in queued["prompt"]
    assert sum(call["url"].endswith("/audio/retrieve") for call in session.calls) == 2, "asked until it's done"
    image = custom_ai.Image(png_bytes(), "image/png", label="image 1")
    film = custom_ai.VideoRequest(prompt="Image 1 comes to life", picture=image, frame="start", seconds=5)
    assert module.film(film, ctx) == b"....ftypisom"
    video = next(call for call in session.calls if call["url"].endswith("/video/queue"))["json"]
    assert video["duration"] == "5s" and video["image_url"].startswith("data:image/png;base64,")


def test_the_minimax_example_speaks_with_its_own_sounds_and_films(tmp_path, monkeypatch):
    from pictureplayoff import custom_ai

    ok = {"base_resp": {"status_code": 0, "status_msg": "success"}}
    module, session = _example("minimax", {
        "/v1/voice_design": FakeResponse(200, {**ok, "voice_id": "ttv-voice-1", "trial_audio": "00"}),
        "/v1/t2a_v2": [FakeResponse(200, {**ok, "data": {"audio": b"ID3line".hex(), "status": 2}}),
                       FakeResponse(200, {"base_resp": {"status_code": 2042, "status_msg": "no such voice"}}),
                       FakeResponse(200, {"base_resp": {"status_code": 1004, "status_msg": "bad key"}})],
        "/v1/files/upload": FakeResponse(200, {**ok, "file": {"file_id": 77}}),
        "/v1/voice_clone": FakeResponse(200, ok),
        "/v2/video_generation": FakeResponse(200, {"task_id": "t1"}),
        "/v2/query/video_generation/t1": [FakeResponse(200, {"task": {"status": "running"}}),
                                          FakeResponse(200, {"task": {"status": "succeeded",
                                                                      "content": {"url": "https://cdn.example/v.mp4"}}})],
        "cdn.example": FakeResponse(200, None, content=b"....ftypisom"),
    }, monkeypatch)
    ctx = _ctx(tmp_path, {"minimax_poll_seconds": 0}, {"minimax_key": "mk"})
    design = custom_ai.VoiceDesign(name="PicturePlayoff Mira", description="A sly, warm voice", sample_text="Hello there")
    assert module.design_voice(design, ctx) == "ttv-voice-1"
    assert session.calls[0]["json"] == {"prompt": "A sly, warm voice", "preview_text": "Hello there"}
    line = custom_ai.Speech(voice_id="ttv-voice-1", text="[laughs] Well, [whispers] look at that.", language="English")
    assert module.speak(line, ctx) == b"ID3line"
    sent = session.calls[1]["json"]
    assert sent["text"] == "(laughs) Well, look at that." and sent["language_boost"] == "English"
    with pytest.raises(custom_ai.UnknownVoice):
        module.speak(line, ctx)
    with pytest.raises(custom_ai.Failed) as refused:
        module.speak(line, ctx)
    assert refused.value.problem == "wrong_key"
    copy = module.clone_voice(custom_ai.VoiceSample(name="Mira", audio=b"ID3rec", filename="recording.mp3"), ctx)
    assert copy.startswith("PicturePlayoff") and session.calls[-1]["json"] == {"file_id": 77, "voice_id": copy}
    image = custom_ai.Image(png_bytes(), "image/png", label="image 1")
    film = custom_ai.VideoRequest(prompt="Image 1 comes to life", picture=image, frame="reference", seconds=20)
    assert module.film(film, ctx) == b"....ftypisom"
    body = next(call for call in session.calls if call["url"].endswith("/v2/video_generation"))["json"]
    assert body["duration"] == 15 and body["content"][1]["role"] == "reference_image", "H3 makes 4 to 15 seconds"
