"""Small helpers shared across the code base."""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timezone
from typing import Any


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_id() -> str:
    return uuid.uuid4().hex


def new_token(nbytes: int = 24) -> str:
    return secrets.token_urlsafe(nbytes)


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def loads(value: str | None, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def clean_text(text: Any, max_chars: int | None) -> str:
    """Trim whitespace and stray code fences; cut long text on a word boundary."""
    cleaned = str(text or "").strip().strip("`").strip()
    if max_chars is None or len(cleaned) <= max_chars:
        return cleaned
    cut = cleaned[:max_chars].rsplit(" ", 1)[0].strip()
    return (cut or cleaned[:max_chars]) + "..."


def clean_line(text: Any, max_chars: int) -> str:
    """Collapse whitespace into single spaces and enforce a maximum length."""
    collapsed = " ".join(str(text or "").split())
    return collapsed[:max_chars].strip()
