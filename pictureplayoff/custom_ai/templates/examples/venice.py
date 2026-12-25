"""Venice (venice.ai): pictures from its own /image/generate (prompts up to 7,500 characters or more, where its
OpenAI-style /images/generations takes 1,500), music from its audio queue, and winner videos from its video queue.
Venice also does text (openai_compatible.py, with https://api.venice.ai/api/v1) and voices (openai_speech.py, model
tts-kokoro). Copy what you use into adapter.py.

custom_ai.json:

    "jobs": {
      "pictures": {"at_once": 2, "timeout": 300},
      "music": {"seconds": 30, "timeout": 600},
      "videos": {"seconds": 5, "timeout": 1800}          H3's videos: 5 to 15 seconds
    },
    "secrets": [{"name": "venice_key", "label": "Venice API key", "link": "https://venice.ai/settings/api"}],
    "options": {
      "venice_picture_model": "qwen-image-2",
      "venice_picture_sizing": "aspect_ratio",           "width_height" for models that take pixels (venice-sd35)
      "venice_music_model": "elevenlabs-music",
      "venice_video_model": "minimax-h3-image-to-video",
      "venice_video_resolution": "768P"
    }

Each model has its own limits (prompt length, sizes, lengths): GET https://api.venice.ai/api/v1/models?type=image (or
music, video) lists them, and needs no key. A field a model doesn't take is refused with a 400.
"""

from __future__ import annotations

import base64
import time

import requests

from pictureplayoff.custom_ai import (
    END,
    PORTRAIT,
    START,
    Busy,
    Context,
    Failed,
    MusicRequest,
    PictureRequest,
    Refused,
    VideoRequest,
)

API = "https://api.venice.ai/api/v1"


def _headers(ctx: Context) -> dict[str, str]:
    key = ctx.secret("venice_key")
    if not key:
        raise Failed("Paste your Venice API key in PicturePlayoff's Settings (AI settings, Custom AI).", problem="wrong_key")
    return {"Authorization": f"Bearer {key}"}


def _checked(response: requests.Response) -> requests.Response:
    """Venice's errors: 422 is its content policy; 401, 402, 429 and 5xx PicturePlayoff reads by itself."""
    if response.status_code == 422:
        try:
            said = str(response.json().get("error") or "")
        except ValueError:
            said = ""
        raise Refused(said or "Venice's content policy refused this.", stage="input")
    response.raise_for_status()
    return response


def paint(request: PictureRequest, ctx: Context) -> bytes:
    prompt = f"{request.prompt}\n\n{request.style}".strip() if request.style else request.prompt
    body = {"model": ctx.option("venice_picture_model", "qwen-image-2"), "prompt": prompt[:7500], "format": "png",
            "hide_watermark": True}
    square = request.kind == PORTRAIT
    if ctx.option("venice_picture_sizing", "aspect_ratio") == "width_height":
        body.update(width=1024, height=1024 if square else 768)
    else:
        body["aspect_ratio"] = "1:1" if square else "4:3"
    response = _checked(requests.post(f"{API}/image/generate", json=body, headers=_headers(ctx), timeout=ctx.timeout))
    images = response.json().get("images") or []
    if not images:
        raise Failed("Venice answered without a picture.")
    return base64.b64decode(images[0])


def _collect(ctx: Context, kind: str, body: dict, download_url: str = "") -> bytes:
    """A queued piece of music or video: ask for it until it's done, then let Venice delete its copy."""
    deadline = time.monotonic() + ctx.timeout
    pause = float(ctx.option("venice_poll_seconds", 5))
    while time.monotonic() < deadline:
        response = _checked(requests.post(f"{API}/{kind}/retrieve", json=body, headers=_headers(ctx), timeout=120))
        if response.headers.get("Content-Type", "").startswith(("audio/", "video/")):
            data = response.content
            break
        status = str(response.json().get("status", "")).upper()
        if status == "COMPLETED" and download_url:
            done = requests.get(download_url, timeout=300)  # a link of its own: no key
            done.raise_for_status()
            data = done.content
            break
        if status in ("FAILED", "ERROR", "CANCELLED"):
            raise Failed(f"Venice couldn't make it: {response.json()}")
        time.sleep(pause)
    else:
        raise Busy(f"Venice took longer than {ctx.timeout:g} seconds. Raise this job's timeout in custom_ai.json.")
    try:
        requests.post(f"{API}/{kind}/complete", json=body, headers=_headers(ctx), timeout=30)
    except requests.RequestException:
        pass  # Venice deletes it later anyway
    return data


def compose(request: MusicRequest, ctx: Context) -> bytes:
    model = ctx.option("venice_music_model", "elevenlabs-music")
    parts = "; ".join(f"{part.name}: {', '.join(part.styles)}" for part in request.parts if part.styles)
    words = ", ".join([*request.styles, *(f"no {item}" for item in request.avoid)])
    prompt = " ".join(item for item in (request.prompt, words + "." if words else "", parts) if item)
    body = {"model": model, "prompt": prompt[:2000], "duration_seconds": request.seconds, "force_instrumental": True}
    queued = _checked(requests.post(f"{API}/audio/queue", json=body, headers=_headers(ctx), timeout=60)).json()
    return _collect(ctx, "audio", {"model": model, "queue_id": queued["queue_id"]})


def film(request: VideoRequest, ctx: Context) -> bytes:
    model = ctx.option("venice_video_model", "minimax-h3-image-to-video")
    picture = request.picture
    image = f"data:{picture.mime_type};base64,{base64.b64encode(picture.data).decode()}"
    body = {"model": model, "prompt": request.prompt[:2500], "duration": f"{request.seconds}s",
            "resolution": ctx.option("venice_video_resolution", "768P")}
    if request.frame == START:
        body["image_url"] = image
    elif request.frame == END:
        body["end_image_url"] = image
    else:  # REFERENCE: its world and look, with the people's photos after it
        photos = [f"data:{p.mime_type};base64,{base64.b64encode(p.data).decode()}" for person in request.people
                  for p in person.photos]
        body["reference_image_urls"] = [image, *photos]
    queued = _checked(requests.post(f"{API}/video/queue", json=body, headers=_headers(ctx), timeout=120)).json()
    return _collect(ctx, "video", {"model": model, "queue_id": queued["queue_id"]}, queued.get("download_url", ""))
