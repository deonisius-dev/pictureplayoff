"""Your custom AI for PicturePlayoff: the starting adapter, for your coding agent to replace (AGENTS.md says how).

PicturePlayoff calls write() for AI text and paint() for pictures once custom_ai.json lists "text" and "pictures".
"""

from __future__ import annotations

from pictureplayoff.custom_ai import Context, Failed, PictureRequest, TextRequest


def write(request: TextRequest, ctx: Context) -> str:
    raise Failed("write() isn't written yet: ask your coding agent to connect your text model (see AGENTS.md).")


def paint(request: PictureRequest, ctx: Context) -> bytes:
    raise Failed("paint() isn't written yet: ask your coding agent to connect your picture model (see AGENTS.md).")
