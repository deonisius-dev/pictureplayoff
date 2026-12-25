"""Pictures from a server with an OpenAI-style /v1/images/generations: LocalAI or vLLM-Omni on this computer, or a
hosted service that offers one. Copy paint() into adapter.py.

custom_ai.json:

    "jobs": {"pictures": {"people_photos": 0, "at_once": 1, "timeout": 300}},
    "secrets": [{"name": "picture_key", "label": "API key"}],     (a local server needs none: leave it out)
    "options": {
      "picture_url": "http://127.0.0.1:8080/v1",
      "picture_model": "flux.1-dev",
      "picture_size": "1024x768",                  scenes are 4:3; portraits are always square
      "picture_max_characters": 0                  cut longer prompts (Venice's takes 1,500); 0: no limit
    }
"""

from __future__ import annotations

import base64

import requests

from pictureplayoff.custom_ai import PORTRAIT, Context, Failed, PictureRequest


def paint(request: PictureRequest, ctx: Context) -> bytes:
    prompt = f"{request.prompt}\n\n{request.style}".strip() if request.style else request.prompt
    limit = int(ctx.option("picture_max_characters", 0) or 0)
    if limit and len(prompt) > limit:
        prompt = ctx.write(
            f"Shorten this picture description to under {limit} characters. Keep every person, object and action, and "
            f"the art style. Answer with the description only.\n\n{prompt}"
        )[:limit]
    base = str(ctx.option("picture_url", "http://127.0.0.1:8080/v1")).rstrip("/")
    key = ctx.secret("picture_key")
    body = {
        "model": ctx.option("picture_model"),
        "prompt": prompt,
        "n": 1,
        "size": "1024x1024" if request.kind == PORTRAIT else ctx.option("picture_size", "1024x768"),
        "response_format": "b64_json",
    }
    response = requests.post(
        f"{base}/images/generations", json=body, timeout=ctx.timeout,
        headers={"Authorization": f"Bearer {key}"} if key else {},
    )
    response.raise_for_status()
    items = response.json().get("data") or []
    if items and items[0].get("b64_json"):
        return base64.b64decode(items[0]["b64_json"])
    if items and items[0].get("url"):
        picture = requests.get(items[0]["url"], timeout=ctx.timeout)
        picture.raise_for_status()
        return picture.content
    raise Failed("The picture server answered without a picture.")
