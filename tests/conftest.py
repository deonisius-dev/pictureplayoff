"""Shared fixtures. Every test gets its own temporary data folder and runs on the
offline demo providers, so no API keys or network access are needed."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def run() -> Callable[[Any], Any]:
    """Run a coroutine to completion (the suite doesn't need pytest-asyncio)."""
    return asyncio.run


@pytest.fixture(autouse=True)
def quick_chatter(monkeypatch: pytest.MonkeyPatch) -> None:
    """The chat's director (ai/chatter.py) without pauses, drawing the same way every run, without its optional lines
    (a test that wants them switches CHIME_INS on), and never too busy to answer (BUSY_LINES)."""
    import random

    from pictureplayoff.ai import chatter

    monkeypatch.setattr(chatter, "PACE", 0.0)
    monkeypatch.setattr(chatter, "CHIME_INS", False)
    monkeypatch.setattr(chatter, "BUSY_LINES", 10_000)  # lines come at once in tests: never "busy" unless a test says so
    monkeypatch.setattr(chatter, "rng", random.Random(1234))


@pytest.fixture(autouse=True, scope="session")
def no_starter_characters(tmp_path_factory: pytest.TempPathFactory) -> Any:
    """Every test starts with an empty library: the AI characters that come with the game (content/characters) stay
    out unless a test puts them in (it points ``config.STARTER_CHARACTERS_DIR`` at them). Session-wide, so the API
    tests' shared server starts without them too."""
    from pictureplayoff import config

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "STARTER_CHARACTERS_DIR", tmp_path_factory.mktemp("no-starter-characters"))
        yield


@pytest.fixture(autouse=True)
def no_env_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a developer's own .env file (with real API keys) out of the tests."""
    from pictureplayoff import config

    monkeypatch.setattr(config, "env_file_candidates", lambda: [])
    monkeypatch.delenv("PICTUREPLAYOFF_TRUST_NETWORK", raising=False)
    monkeypatch.delenv("PICTUREPLAYOFF_ADMIN_PIN", raising=False)
