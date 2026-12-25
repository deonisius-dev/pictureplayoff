"""The copies of PicturePlayoff on this computer: a port for a new one, and finding, opening and stopping those that run.

Only the standard library is needed here, so that a second start (which opens the first one's game) and ``--stop`` are
quick.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from . import config
from .netinfo import lan_addresses

log = logging.getLogger(__name__)

PORTS_TRIED = 20  # from the wanted one on
CONNECT_SECONDS = 0.5  # this computer answers at once; on Windows, asking a port nobody listens on takes 2 s otherwise
ANSWER_SECONDS = 2
STOP_SECONDS = 15.0  # how long ``--stop`` waits for the game to be gone


def listening(port: int) -> bool:
    """Whether any program answers on this port of this computer."""
    try:
        socket.create_connection(("127.0.0.1", port), timeout=CONNECT_SECONDS).close()
    except OSError:
        return False
    return True


def _ask(port: int, path: str, method: str = "GET") -> Any:
    """What the server on this computer's ``port`` answers (JSON). OSError or ValueError when it's not the game's."""
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never ask a proxy about localhost
    with opener.open(request, timeout=ANSWER_SECONDS) as response:
        return json.loads(response.read().decode("utf-8"))


def _about(port: int) -> dict[str, Any] | None:
    """What the PicturePlayoff on this port of this computer says about itself. None when there isn't one."""
    if not listening(port):
        return None
    try:
        info = _ask(port, "/api/health")
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) and info.get("app") == "PicturePlayoff" and info.get("dataDir") else None


def running_here(port: int, data_dir: Path) -> bool:
    """Whether PicturePlayoff with this data folder already answers on this port of this computer."""
    info = _about(port)
    return info is not None and Path(info["dataDir"]) == data_dir


def port_free(host: str, port: int) -> bool:
    """Whether the server could listen there: this asks the way asyncio does for it."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if os.name == "posix":  # a port the last run has just left counts as free
            # Never on Windows: there it means sharing a port that another program listens on.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host if host not in ("", "0.0.0.0") else "0.0.0.0", port))
        except OSError:
            return False
    return True


def pick_port(host: str, wanted: int, data_dir: Path | None = None) -> tuple[int, bool]:
    """``(port, already_running)``: the first free port from ``wanted`` on, or the port where
    PicturePlayoff with the same data folder already runs (a second double-click on the icon)."""
    for port in range(wanted, wanted + PORTS_TRIED):
        # Knock first. A Mac lets two programs have the same port when one of them only listens to this computer: the
        # game would get the players, and this computer's browser the other program.
        if listening(port):
            if data_dir is not None and running_here(port, data_dir):
                return port, True
        elif port_free(host, port):
            return port, False
    return wanted, False


def running_copies(wanted: int, data_dir: Path) -> list[int]:
    """The ports of the running copies that ``--stop`` means: the one with this data folder, and for an installed
    program, whatever runs from its files, for anyone at this computer (its installer is about to replace them)."""
    program = str(config.PACKAGE_DIR) if config.BUILD_INFO is not None else ""

    def ours(port: int) -> bool:
        info = _about(port)
        return info is not None and (Path(info["dataDir"]) == data_dir or (program != "" and info.get("program") == program))

    ports = range(wanted, wanted + PORTS_TRIED)
    with ThreadPoolExecutor(PORTS_TRIED) as threads:  # at once: Windows takes a while to say nobody listens on a port
        return [port for port, found in zip(ports, threads.map(ours, ports), strict=True) if found]


def stop_running(wanted: int, data_dir: Path, timeout: float = STOP_SECONDS) -> bool | None:
    """Stop those copies and wait until they're gone. None when there are none; False when one can't be stopped from here
    (a version from before it could be asked) or doesn't stop in time."""
    ports = running_copies(wanted, data_dir)
    if not ports:
        return None
    for port in ports:
        try:
            _ask(port, "/api/stop", "POST")
        except (OSError, ValueError) as exc:
            log.debug("The copy on port %s can't be asked to stop: %s", port, exc)
            return False
    deadline = time.monotonic() + timeout
    while any(_about(port) for port in ports):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.1)
    return True


def join_urls(host: str, port: int, public_url: str = "") -> list[str]:
    """The addresses players on other devices open, best first. Empty when only this computer can join."""
    public_url = public_url.strip().rstrip("/")
    if public_url:
        return [public_url]
    if host in ("0.0.0.0", "", "::"):
        return [f"http://{address}:{port}" for address in lan_addresses()]
    return []
