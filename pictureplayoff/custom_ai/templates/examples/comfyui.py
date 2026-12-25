"""Pictures from ComfyUI on this computer: it runs a workflow exported with "Export (API)", whose text fields say
$PROMPT, $NEGATIVE, $WIDTH, $HEIGHT and $SEED where PicturePlayoff's values go. comfyui_workflow.json is a plain SDXL
one: copy it next to adapter.py, set its model (ckpt_name), or export your own. Copy paint() and ready() into adapter.py.

custom_ai.json:

    "jobs": {"pictures": {"people_photos": 0, "at_once": 1, "timeout": 300}},
    "options": {
      "comfyui_url": "http://127.0.0.1:8188",
      "comfyui_workflow": "comfyui_workflow.json",
      "shorten_prompts": true                      for SD 1.5 and SDXL, which read only 77 tokens; false for FLUX
    }

It asks ComfyUI every second whether the picture is done (/history): PicturePlayoff's Python has no WebSocket package.
"""

from __future__ import annotations

import json
import random
import time
import uuid
from typing import Any

import requests

from pictureplayoff.custom_ai import PORTRAIT, Context, Failed, PictureRequest

NEGATIVE = "text, watermark, signature, blurry, deformed hands"
SHORTEN = (
    "Rewrite this picture description as one comma-separated image prompt of at most 60 words: the main subject "
    "first, then the action, the setting and the art style. Answer with the prompt only.\n\n{description}"
)


def _url(ctx: Context) -> str:
    return str(ctx.option("comfyui_url", "http://127.0.0.1:8188")).rstrip("/")


def _filled(value: Any, values: dict[str, Any]) -> Any:
    """The workflow with each placeholder ("$PROMPT"…) replaced by its value."""
    if isinstance(value, dict):
        return {key: _filled(item, values) for key, item in value.items()}
    if isinstance(value, list):
        return [_filled(item, values) for item in value]
    if isinstance(value, str) and value in values:
        return values[value]
    return value


def paint(request: PictureRequest, ctx: Context) -> bytes:
    description = f"{request.prompt}\n\nArt style: {request.style}" if request.style else request.prompt
    prompt = ctx.write(SHORTEN.format(description=description)) if ctx.option("shorten_prompts", True) else description
    width, height = (1024, 1024) if request.kind == PORTRAIT else (1152, 864)
    workflow_file = ctx.folder / str(ctx.option("comfyui_workflow", "comfyui_workflow.json"))
    workflow = json.loads(workflow_file.read_text(encoding="utf-8"))
    values = {"$PROMPT": prompt, "$NEGATIVE": NEGATIVE, "$WIDTH": width, "$HEIGHT": height,
              "$SEED": random.randint(1, 2**31 - 1)}
    queued = requests.post(
        f"{_url(ctx)}/prompt", json={"prompt": _filled(workflow, values), "client_id": uuid.uuid4().hex}, timeout=30
    )
    if queued.status_code == 400:
        raise Failed(f"ComfyUI refused the workflow: {queued.text[:300]}")
    queued.raise_for_status()
    prompt_id = queued.json()["prompt_id"]
    deadline = time.monotonic() + ctx.timeout
    while time.monotonic() < deadline:
        history = requests.get(f"{_url(ctx)}/history/{prompt_id}", timeout=30).json().get(prompt_id)
        if history:
            for output in history.get("outputs", {}).values():
                for image in output.get("images", []):
                    picture = requests.get(f"{_url(ctx)}/view", params=image, timeout=60)
                    picture.raise_for_status()
                    return picture.content
            raise Failed("ComfyUI finished the workflow without a picture: does it end in a Save Image node?")
        time.sleep(1)
    raise Failed("ComfyUI didn't finish the picture in time.")


def ready(ctx: Context) -> str:
    try:
        requests.get(f"{_url(ctx)}/system_stats", timeout=5).raise_for_status()
    except requests.RequestException:
        return f"ComfyUI doesn't answer at {_url(ctx)}: start it, or fix comfyui_url in custom_ai.json."
    return ""
