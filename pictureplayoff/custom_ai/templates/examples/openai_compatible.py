"""Text from any server with an OpenAI-style chat API: Ollama, LM Studio, llama.cpp, vLLM and LocalAI on this computer,
or a service such as Venice, MiniMax or OpenRouter. Copy write() and ready() into adapter.py.

custom_ai.json:

    "jobs": {"text": {"sees_pictures": true, "at_once": 1, "timeout": 120}},
    "secrets": [{"name": "text_key", "label": "API key"}],        (a local server needs none: leave it out)
    "options": {
      "text_url": "http://127.0.0.1:11434/v1",    Ollama; LM Studio is http://127.0.0.1:1234/v1
      "text_model": "gemma3:27b",                 the model's name on that server
      "text_json": "json_schema",                 "json_schema", "json_object" or "none": what its response_format takes
      "text_extra": {}                            more fields for the request body, such as {"think": false}
    }
"""

from __future__ import annotations

import base64
from typing import Any

import requests

from pictureplayoff.custom_ai import Context, Failed, TextRequest


def _base(ctx: Context) -> str:
    return str(ctx.option("text_url", "http://127.0.0.1:11434/v1")).rstrip("/")


def _headers(ctx: Context) -> dict[str, str]:
    key = ctx.secret("text_key")
    return {"Authorization": f"Bearer {key}"} if key else {}


def _content(request: TextRequest) -> Any:
    """The user message: plain text, or text with each picture right after its label."""
    if not request.images:
        return request.prompt
    parts: list[dict[str, Any]] = [{"type": "text", "text": request.prompt}]
    for image in request.images:
        if image.label:
            parts.append({"type": "text", "text": image.label})
        encoded = base64.b64encode(image.data).decode("ascii")
        parts.append({"type": "image_url", "image_url": {"url": f"data:{image.mime_type};base64,{encoded}"}})
    return parts


def write(request: TextRequest, ctx: Context) -> str:
    messages = []
    if request.system:
        messages.append({"role": "system", "content": request.system})
    messages.append({"role": "user", "content": _content(request)})
    body: dict[str, Any] = {"model": ctx.option("text_model"), "messages": messages}
    if request.temperature is not None:
        body["temperature"] = request.temperature
    mode = ctx.option("text_json", "json_schema")
    if request.json and mode == "json_schema" and request.schema:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": request.task or "answer", "strict": True, "schema": request.schema},
        }
    elif request.json and mode in ("json_schema", "json_object"):
        body["response_format"] = {"type": "json_object"}
    body.update(ctx.option("text_extra", {}) or {})
    response = requests.post(f"{_base(ctx)}/chat/completions", json=body, headers=_headers(ctx), timeout=ctx.timeout)
    response.raise_for_status()
    data = response.json()
    try:
        return data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError) as error:
        raise Failed(f"The text server's answer had no message: {str(data)[:200]}") from error


def ready(ctx: Context) -> str:
    """An empty string when the server answers; else what to start."""
    try:
        requests.get(f"{_base(ctx)}/models", headers=_headers(ctx), timeout=5)
    except requests.RequestException:
        return f"Nothing answers at {_base(ctx)}: start the text server, or fix text_url in custom_ai.json."
    return ""
