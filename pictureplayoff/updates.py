"""Tell the host when a newer PicturePlayoff is out.

When it starts, and once a day while it runs, the server asks GitHub for the latest release of
``config.RELEASES_REPOSITORY``. The request carries no data about the games or the people playing.
Only admin screens show the answer: Settings → About, and a note on the home page. Pages that are
open already hear it on their live connection (web/sse.py). The ``update_check`` setting (or
``PICTUREPLAYOFF_UPDATE_CHECK=0``) turns it off, and an empty repository disables it entirely.

Updating itself stays in the player's hands: they download the new installer (or code) and run it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import Callable
from typing import Any

import requests

from . import __version__, config
from .events import UPDATES, EventHub
from .i18n import Msg

log = logging.getLogger(__name__)

CHECK_EVERY = 24 * 3600.0
RETRY_AFTER = 5 * 60.0  # after a check that failed: a laptop that just woke up may still be joining the Wi-Fi
TIMEOUT = 10

# The download that fits this copy, as named by installers/build.py.
ASSET_SUFFIX = {"windows": "-Windows-Setup.exe", "macos": "-macOS.pkg"}

Fetch = Callable[[str], dict[str, Any]]


def version_key(text: str) -> tuple[int, ...] | None:
    """``(1, 2, 0)`` for "v1.2.0" or "1.2"; None for anything that isn't a plain version number."""
    match = re.fullmatch(r"[vV]?(\d+(?:\.\d+){0,3})", str(text or "").strip())
    if not match:
        return None
    parts = [int(part) for part in match.group(1).split(".")]
    return tuple(parts + [0] * (4 - len(parts)))


def is_newer(candidate: str, current: str = __version__) -> bool:
    new, old = version_key(candidate), version_key(current)
    return new is not None and old is not None and new > old


def fetch_latest_release(repository: str) -> dict[str, Any]:
    """GitHub's latest published release (drafts and pre-releases never count)."""
    response = requests.get(
        f"https://api.github.com/repos/{repository}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": f"PicturePlayoff/{__version__}"},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("unexpected answer from GitHub")
    return data


def _github_link(value: Any) -> str:
    """Only links into GitHub are passed on to the browser."""
    text = str(value or "")
    return text if text.startswith("https://github.com/") else ""


class UpdateChecker:
    """Remembers the newest release and checks again once a day while the server runs."""

    def __init__(self, settings: Any, install: str, fetch: Fetch = fetch_latest_release, repository: str | None = None,
                 hub: EventHub | None = None):
        self.settings = settings
        self.install = install
        self.fetch = fetch
        self.hub = hub
        self._repository = repository
        self.latest = ""
        self.page_url = ""
        self.download_url = ""
        self.checked_at: float | None = None
        self.error: str = ""
        self._task: asyncio.Task[None] | None = None

    @property
    def repository(self) -> str:
        return (config.RELEASES_REPOSITORY if self._repository is None else self._repository).strip().strip("/")

    @property
    def enabled(self) -> bool:
        return bool(self.repository) and bool(self.settings.get("update_check"))

    # ------------------------------------------------------------ background
    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self) -> None:
        # The first check starts with the server: the home page opens then, and its host may be in a game a moment later.
        while True:
            if self.enabled:
                await self.check()
            await asyncio.sleep(RETRY_AFTER if self.error else CHECK_EVERY)

    # ----------------------------------------------------------------- check
    async def check(self) -> dict[str, Any]:
        """Ask GitHub now. Never raises: a failure is remembered as a message for the About page.
        With update checks off nothing is sent, not even when asked."""
        if not self.enabled:
            return self.status()
        try:
            release = await asyncio.to_thread(self.fetch, self.repository)
            self._remember(release)
            self.error = ""
        except Exception as exc:  # offline, rate limited, no release yet, an odd answer
            log.info("Could not check for a new PicturePlayoff version: %s", exc)
            self.error = Msg("Couldn't check for updates. Is this computer online?")
        self.checked_at = time.time()
        if self.hub is not None:
            self.hub.publish(UPDATES)
        return self.status()

    def _remember(self, release: dict[str, Any]) -> None:
        tag = str(release.get("tag_name") or "")
        if version_key(tag) is None:
            raise ValueError(f"the latest release has no version number ({tag!r})")
        self.latest = tag.strip().lstrip("vV")
        self.page_url = _github_link(release.get("html_url")) or f"https://github.com/{self.repository}/releases/latest"
        suffix = ASSET_SUFFIX.get(self.install)
        self.download_url = ""
        for asset in release.get("assets") or []:
            if suffix and isinstance(asset, dict) and str(asset.get("name") or "").endswith(suffix):
                self.download_url = _github_link(asset.get("browser_download_url"))
                break

    def status(self) -> dict[str, Any]:
        return {
            "configured": bool(self.repository),
            "enabled": self.enabled,
            "install": self.install,
            "current": __version__,
            "latest": self.latest,
            "available": self.enabled and is_newer(self.latest),  # switched off, it stops telling
            "url": self.page_url,
            "downloadUrl": self.download_url,
            "checkedAt": self.checked_at,
            "error": self.error,
        }
