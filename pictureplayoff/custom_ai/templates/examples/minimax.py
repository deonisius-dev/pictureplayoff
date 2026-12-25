"""MiniMax (minimax.io): voices designed from a description or copied from a recording (speech-2.8), winner videos from
MiniMax-H3, and pictures from image-01. Its text models work with openai_compatible.py. Its music API takes no new
users since August 20, 2026 (Venice sells MiniMax music: venice.py). Copy what you use into adapter.py.

custom_ai.json:

    "jobs": {
      "voices": {"audio_tags": true, "at_once": 3, "timeout": 60},
      "videos": {"seconds": 6, "timeout": 1800},              H3's videos: 4 to 15 seconds
      "pictures": {"people_photos": 1, "timeout": 300}
    },
    "secrets": [{"name": "minimax_key", "label": "MiniMax API key", "link": "https://platform.minimax.io"}],
    "options": {
      "minimax_url": "https://api.minimax.io",               in US West, https://api-uw.minimax.io speaks sooner
      "minimax_speech_model": "speech-2.8-hd",
      "minimax_video_model": "MiniMax-H3",
      "minimax_video_resolution": "768P"
    }

speech-2.8 acts out sounds written in round brackets, like (laughs) and (sighs): speak() turns PicturePlayoff's
[laughs] into (laughs), and leaves out the tags it doesn't know ([whispers], an accent). A copied voice that isn't used
for 7 days is deleted by MiniMax: speak() then raises UnknownVoice, and the game makes a new one. A recording to copy
must be MP3, M4A or WAV, 10 seconds to 5 minutes long.
"""

from __future__ import annotations

import base64
import re
import time
import uuid

import requests

from pictureplayoff.custom_ai import (
    PORTRAIT,
    START,
    Busy,
    Context,
    Failed,
    PictureRequest,
    Refused,
    Speech,
    UnknownVoice,
    VideoRequest,
    Voice,
    VoiceDesign,
    VoiceSample,
)

SOUNDS = {
    "laughs": "laughs", "laughing": "laughs", "laugh": "laughs", "chuckles": "chuckle", "chuckle": "chuckle",
    "sighs": "sighs", "sigh": "sighs", "gasps": "gasps", "coughs": "coughs", "clears throat": "clear-throat",
    "groans": "groans", "exhales": "exhale", "inhales": "inhale", "breathes": "breath", "sniffs": "sniffs",
    "hums": "humming", "humming": "humming", "snorts": "snorts", "sneezes": "sneezes",
}
TAG = re.compile(r"\s*\[([^\]]{1,40})\]\s*")


def _base(ctx: Context) -> str:
    return str(ctx.option("minimax_url", "https://api.minimax.io")).rstrip("/")


def _headers(ctx: Context) -> dict[str, str]:
    key = ctx.secret("minimax_key")
    if not key:
        raise Failed("Paste your MiniMax API key in PicturePlayoff's Settings (AI settings, Custom AI).", problem="wrong_key")
    return {"Authorization": f"Bearer {key}"}


def _checked(data: dict) -> dict:
    """MiniMax answers 200 and says what went wrong in base_resp: its status codes as PicturePlayoff's errors."""
    status = int((data.get("base_resp") or {}).get("status_code") or 0)
    said = str((data.get("base_resp") or {}).get("status_msg") or "")
    if status == 0:
        return data
    if status in (1004, 2049):
        raise Failed(f"MiniMax doesn't accept the API key: {said}", problem="wrong_key")
    if status == 1008:
        raise Failed("Your MiniMax balance is used up. Top it up at platform.minimax.io.", problem="no_balance")
    if status in (1001, 1002, 1039):
        raise Busy(f"MiniMax is busy: {said}")
    if status in (1026, 1027):
        raise Refused(f"MiniMax's safety filter refused this: {said}", stage="input" if status == 1026 else "output")
    if status in (2042, 20132):
        raise UnknownVoice(f"MiniMax doesn't have this voice any more: {said}")
    raise Failed(f"MiniMax said: {said} ({status})")


def _post(ctx: Context, path: str, body: dict) -> dict:
    response = requests.post(f"{_base(ctx)}{path}", json=body, headers=_headers(ctx), timeout=ctx.timeout)
    response.raise_for_status()
    return _checked(response.json())


def _sounds(text: str) -> str:
    """[laughs] becomes (laughs); a tag speech-2.8 doesn't act out is left out."""
    def swap(match: re.Match) -> str:
        sound = SOUNDS.get(match.group(1).strip().lower())
        return f" ({sound}) " if sound else " "
    return TAG.sub(swap, text).strip()


def design_voice(request: VoiceDesign, ctx: Context) -> str:
    sample = request.sample_text or f"Hi, I'm {request.name}. Let's play."
    return str(_post(ctx, "/v1/voice_design", {"prompt": request.description, "preview_text": sample[:500]})["voice_id"])


def clone_voice(request: VoiceSample, ctx: Context) -> str:
    upload = requests.post(
        f"{_base(ctx)}/v1/files/upload", data={"purpose": "voice_clone"}, headers=_headers(ctx), timeout=ctx.timeout,
        files={"file": (request.filename, request.audio)},
    )
    upload.raise_for_status()
    file_id = _checked(upload.json())["file"]["file_id"]
    voice_id = f"PicturePlayoff{uuid.uuid4().hex[:16]}"  # 8 to 256 letters and digits, starting with a letter
    _post(ctx, "/v1/voice_clone", {"file_id": file_id, "voice_id": voice_id})
    return voice_id


def speak(request: Speech, ctx: Context) -> bytes:
    body = {
        "model": ctx.option("minimax_speech_model", "speech-2.8-hd"),
        "text": _sounds(request.text),
        "stream": False,
        "voice_setting": {"voice_id": request.voice_id},
        "audio_setting": {"format": "mp3", "sample_rate": 32000, "bitrate": 128000, "channel": 1},
        "language_boost": request.language if request.language in ("English", "Russian") else "auto",
    }
    return bytes.fromhex(_post(ctx, "/v1/t2a_v2", body)["data"]["audio"])


def delete_voice(request: Voice, ctx: Context) -> bool:
    kind = "voice_generation" if request.voice_id.startswith("ttv-") else "voice_cloning"
    _post(ctx, "/v1/delete_voice", {"voice_type": kind, "voice_id": request.voice_id})
    return True


def _data_url(data: bytes, mime_type: str) -> str:
    return f"data:{mime_type};base64,{base64.b64encode(data).decode()}"


def film(request: VideoRequest, ctx: Context) -> bytes:
    picture = request.picture
    content: list[dict] = [{"type": "text", "text": request.prompt[:7000]}]
    if request.frame == START:  # the video opens on the picture
        content.append({"type": "image_url", "image_url": {"url": _data_url(picture.data, picture.mime_type)},
                        "role": "first_frame"})
    else:  # its world and look (H3 takes up to 9 reference images), with the people's photos after it
        images = [picture, *(photo for person in request.people for photo in person.photos)][:9]
        content += [{"type": "image_url", "image_url": {"url": _data_url(image.data, image.mime_type)},
                     "role": "reference_image"} for image in images]
    body = {"model": ctx.option("minimax_video_model", "MiniMax-H3"), "content": content,
            "resolution": ctx.option("minimax_video_resolution", "768P"), "duration": max(4, min(15, request.seconds))}
    started = requests.post(f"{_base(ctx)}/v2/video_generation", json=body, headers=_headers(ctx), timeout=120)
    if started.status_code == 422:
        raise Refused("MiniMax's safety filter refused this video.", stage="input")
    started.raise_for_status()  # 401 wrong key, 402 no balance, 429 busy: PicturePlayoff reads these
    task_id = started.json()["task_id"]
    deadline = time.monotonic() + ctx.timeout
    pause = float(ctx.option("minimax_poll_seconds", 10))
    while time.monotonic() < deadline:
        polled = requests.get(f"{_base(ctx)}/v2/query/video_generation/{task_id}", headers=_headers(ctx), timeout=60)
        polled.raise_for_status()
        task = polled.json().get("task") or {}
        if task.get("status") == "succeeded":
            video = requests.get(task["content"]["url"], timeout=300)  # a signed link: no key
            video.raise_for_status()
            return video.content
        if task.get("status") in ("failed", "cancelled"):
            raise Failed(f"MiniMax couldn't make the video: {(task.get('error') or {}).get('message', task.get('status'))}")
        time.sleep(pause)
    raise Busy(f"MiniMax took longer than {ctx.timeout:g} seconds. Raise the videos' timeout in custom_ai.json.")


def paint(request: PictureRequest, ctx: Context) -> bytes:
    prompt = f"{request.prompt}\n\n{request.style}".strip() if request.style else request.prompt
    if len(prompt) > 1500:  # image-01 reads 1,500 characters
        prompt = ctx.write(
            "Shorten this picture description to under 1,500 characters. Keep every person, object and action, and the "
            f"art style. Answer with the description only.\n\n{prompt}"
        )[:1500]
    body = {"model": "image-01", "prompt": prompt, "aspect_ratio": "1:1" if request.kind == PORTRAIT else "4:3",
            "response_format": "base64", "n": 1}
    if request.references:  # one person's photo: image-01 keeps one face
        photo = request.references[0]
        body["subject_reference"] = [{"type": "character", "image_file": _data_url(photo.data, photo.mime_type)}]
    return base64.b64decode(_post(ctx, "/v1/image_generation", body)["data"]["image_base64"][0])
