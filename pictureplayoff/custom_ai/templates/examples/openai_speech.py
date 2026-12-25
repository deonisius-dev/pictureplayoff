"""Voices from a server with an OpenAI-style /audio/speech: Venice (tts-kokoro and others), or Kokoro-FastAPI or
LocalAI on this computer. Their models have voices of their own, so design_voice() picks the one that fits each
character best, and nothing is copied or deleted. Copy design_voice() and speak() into adapter.py.

custom_ai.json:

    "jobs": {"voices": {"audio_tags": false, "at_once": 2, "timeout": 60}},
    "secrets": [{"name": "speech_key", "label": "API key"}],     (a local server needs none: leave it out)
    "options": {
      "speech_url": "http://127.0.0.1:8880/v1",                  Venice: https://api.venice.ai/api/v1
      "speech_model": "kokoro",                                   Venice: tts-kokoro
      "speech_voices": {
        "af_sky": "young American woman, bright",
        "am_adam": "American man, warm",
        "bf_emma": "British woman, calm",
        "bm_george": "older British man, deep"
      },
      "speech_format": "mp3"                                      mp3 or wav: iPhones can't play opus
    }

List the model's voices with a few words each (its documentation lists them): design_voice() asks your own text job to
pick from them. OpenAI's own /v1/audio/speech models shut down on January 6, 2027.
"""

from __future__ import annotations

import json

import requests

from pictureplayoff.custom_ai import Context, Failed, Speech, UnknownVoice, VoiceDesign


def _voices(ctx: Context) -> dict[str, str]:
    listed = ctx.option("speech_voices", {})
    if isinstance(listed, dict):
        return {str(name): str(about) for name, about in listed.items()}
    return {str(name): "" for name in listed or []}


def design_voice(request: VoiceDesign, ctx: Context) -> str:
    voices = _voices(ctx)
    if not voices:
        raise Failed('List the model\'s voices in custom_ai.json: "options": {"speech_voices": {"name": "about"}}.')
    if len(voices) == 1:
        return next(iter(voices))
    menu = "\n".join(f"- {name}: {about}" if about else f"- {name}" for name, about in voices.items())
    answer = ctx.write(
        f"Pick the voice that fits this character best.\n\nCharacter: {request.name}\n"
        f"Their voice: {request.description}\nThey speak {request.language or 'English'}.\n\n"
        f"Voices (name: what it sounds like):\n{menu}\n\n"
        'Answer with one JSON object: {"voice": "<one of the names>"}',
        json=True,
    )
    try:
        chosen = str(json.loads(answer[answer.find("{"): answer.rfind("}") + 1]).get("voice", ""))
    except ValueError:
        chosen = ""
    return chosen if chosen in voices else next(iter(voices))


def speak(request: Speech, ctx: Context) -> bytes:
    voices = _voices(ctx)
    if voices and request.voice_id not in voices:
        raise UnknownVoice(f"{request.voice_id} isn't one of this model's voices any more.")
    base = str(ctx.option("speech_url", "http://127.0.0.1:8880/v1")).rstrip("/")
    key = ctx.secret("speech_key")
    body = {
        "model": ctx.option("speech_model", "kokoro"),
        "voice": request.voice_id,
        "input": request.text[:4096],
        "response_format": ctx.option("speech_format", "mp3"),
    }
    response = requests.post(
        f"{base}/audio/speech", json=body, timeout=ctx.timeout,
        headers={"Authorization": f"Bearer {key}"} if key else {},
    )
    response.raise_for_status()
    return response.content
