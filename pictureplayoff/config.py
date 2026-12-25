"""Static application configuration: file locations and game limits.

Runtime-editable settings (API keys, model names, providers) live in the
database and are managed by :mod:`pictureplayoff.settings`.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACKAGE_DIR.parent
STATIC_DIR = PACKAGE_DIR / "static"
CONTENT_DIR = PACKAGE_DIR / "content"
BUNDLED_THEMES_DIR = CONTENT_DIR / "themes"
# The Starter decks for "Random topic", one per language: ``decks/<language code>.txt``, one topic per line.
# They come with the game and can't be changed in it (a new version may update them).
STARTER_DECKS_DIR = CONTENT_DIR / "decks"
# The AI characters that come with the game, one set per screen language: ``characters/<language code>.json``, with
# each one's portrait in ``characters/<language code>/<key>.jpg``. They go into the library once (library.py).
STARTER_CHARACTERS_DIR = CONTENT_DIR / "characters"

# Where new versions are published, as "owner/name" on GitHub. The update check asks it for the latest
# release once a day (see updates.py). A fork sets its own repository here; empty turns the check off.
RELEASES_REPOSITORY = "deonisius-dev/pictureplayoff"


def _read_build_info() -> dict[str, Any] | None:
    """What installers/build.py wrote into an installed copy: platform, version, Python. None when
    PicturePlayoff runs from a download, a git clone, pip or Docker."""
    try:
        info = json.loads((PACKAGE_DIR / "build-info.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) else None


BUILD_INFO = _read_build_info()


def install_kind() -> str:
    """How this copy was installed: "windows" or "macos" (the installers), "docker" or "source"."""
    if BUILD_INFO is not None:
        return str(BUILD_INFO.get("platform") or "installer")
    if Path("/.dockerenv").exists():
        return "docker"
    return "source"


def console_python() -> str:
    """The Python that runs this copy, for a command typed in a terminal. An installed Windows copy runs as
    PicturePlayoff.exe, which can't print to one: its python.exe is in the same folder."""
    program = Path(sys.executable or "python")
    console = program.with_name("python.exe")
    return str(console if program.suffix.lower() == ".exe" and console.is_file() else program)


# Game limits (kept identical to the original PicturePlayoff where they existed).
MIN_CONTESTANTS = 3
MAX_CONTESTANTS = 10
MAX_OBSERVERS = 1  # the commentator: a new one takes the place of the last
DEFAULT_ROUNDS = 4  # 6 until December 2026
MIN_ROUNDS = 1
MAX_ROUNDS = 12
# With people references on, the game picks who is in an AI player's picture: this many of the people its pictures
# can show, at random (``game.room.draw_cast``), never more than there are or than the image model takes.
AI_CAST = (1, 3)

MAX_NAME_LENGTH = 30
MAX_TOPIC_LENGTH = 120
MAX_PROMPT_LENGTH = 800  # a person's picture description
# An AI player's picture description, and a character's in the Lounge. Its request asks for up to 160 words, which
# 800 characters doesn't hold: until 2026-12-07 it was cut there, and 43% of the AI pictures since 2026-11-30 lost
# their last sentence, for the image model too. 1,600 holds 160 words in any language.
MAX_AI_PROMPT_LENGTH = 1600
MAX_CHAT_LENGTH = 600
MAX_DESCRIPTION_LENGTH = 600
MAX_STYLE_NAME_LENGTH = 60  # custom art styles (the shipped ones have longer names)
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_TAG_LENGTH = 30
MAX_TAGS_PER_PERSON = 12
MAX_DECK_NAME_LENGTH = 40
MAX_DECK_REQUEST_LENGTH = 300  # what a new deck's topics should be about, for AI to write them
AI_DECK_TOPICS = 50  # how many topics AI writes for a deck at a time
MAX_LANGUAGE_LENGTH = 40  # the language AI players speak, typed by the host
# The optional time limit for writing descriptions, in whole minutes (up to three digits).
DEFAULT_TIMER_MINUTES = 3
MIN_TIMER_MINUTES = 1
MAX_TIMER_MINUTES = 999
# A winner video is this long by default, and this long at most, whichever AI makes it (Settings: its length). Both
# video models take up to 15 seconds: Gemini Omni 3 to 15, Grok Imagine 1 to 15.
DEFAULT_VIDEO_SECONDS = 13
MAX_VIDEO_SECONDS = 15
# With music on, every picture gets a soundtrack this long (Settings, ElevenLabs: its length).
DEFAULT_MUSIC_SECONDS = 30
MIN_MUSIC_SECONDS = 10
MAX_MUSIC_SECONDS = 60

def default_data_dir() -> Path:
    """``./data`` next to the code when running from a download or git clone; otherwise (the
    Windows and Mac installers, or pip) the usual per-user application folder, which updates never touch."""
    from_source = (PROJECT_DIR / "pyproject.toml").is_file() or (PROJECT_DIR / "start.sh").is_file()
    if from_source and BUILD_INFO is None:
        return PROJECT_DIR / "data"
    home = Path.home()
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / "PicturePlayoff"
    if (home / "Library" / "Application Support").is_dir():
        return home / "Library" / "Application Support" / "PicturePlayoff"
    return Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share") / "pictureplayoff"


def data_folder(data_dir: str | os.PathLike[str] | None = None) -> Path:
    """The data folder in use (it may not be there yet)."""
    raw = data_dir or os.environ.get("PICTUREPLAYOFF_DATA_DIR") or default_data_dir()
    return Path(raw).expanduser().resolve()


PORTRAIT_SIZE = (512, 512)
DISPLAY_IMAGE_MAX = 1600
THUMB_IMAGE_MAX = 560
PERSON_IMAGE_MAX = 1600


@dataclass(frozen=True)
class Paths:
    """Folders used for everything PicturePlayoff stores on disk."""

    data: Path
    db: Path
    media: Path
    themes: Path

    @classmethod
    def from_data_dir(cls, data_dir: str | os.PathLike[str] | None = None) -> Paths:
        data = data_folder(data_dir)
        paths = cls(
            data=data,
            db=data / "pictureplayoff.db",
            media=data / "media",
            themes=data / "themes",
        )
        for folder in (paths.data, paths.media, paths.themes):
            folder.mkdir(parents=True, exist_ok=True)
        return paths


def env_file_candidates() -> list[Path]:
    """Places where a ``.env`` file is picked up, in priority order. An installed copy only reads the one
    in its data folder: an update replaces the program folder, and the data folder stays."""
    if BUILD_INFO is not None:
        return [default_data_dir() / ".env"]
    candidates = [Path.cwd() / ".env", PROJECT_DIR / ".env"]
    unique: list[Path] = []
    for candidate in candidates:
        if candidate not in unique:
            unique.append(candidate)
    return unique
