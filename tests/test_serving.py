"""Starting and stopping the game server: every way of stopping it is quick, tells the open pages and saves properly,
whatever the AI is doing. The game runs here as it does for real, in a process of its own."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import requests

from pictureplayoff import config, desktop, instances

from .test_api import free_port, wait_phase

ROOT = Path(config.__file__).resolve().parent.parent
QUICK = 8.0  # seconds, on a busy test machine (it takes about 0.3)


class Game:
    """The game in a process of its own, on a data folder and a port of its own."""

    def __init__(self, data_dir: Path, *options: str, port: int | None = None, delay: str = "0", **pipes: Any):
        self.data_dir = data_dir
        self.port = port or free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.command = [sys.executable, "-m", "pictureplayoff", "--host", "127.0.0.1", "--port", str(self.port),
                        "--data-dir", str(data_dir), "--no-browser"]
        self.env = {**os.environ, "PICTUREPLAYOFF_TEXT_PROVIDER": "demo", "PICTUREPLAYOFF_IMAGE_PROVIDER": "demo",
                    "PICTUREPLAYOFF_DEMO_DELAY": delay, "PICTUREPLAYOFF_UPDATE_CHECK": "0", "NO_PROXY": "127.0.0.1,localhost"}
        pipes = pipes or {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        self.process = subprocess.Popen([*self.command, *options], cwd=ROOT, env=self.env, **pipes)

    def wait_up(self) -> Game:
        until(lambda: self.answers() or self.process.poll() is not None, "the game to start")
        assert self.process.poll() is None, "it ended at once"
        return self

    def answers(self) -> bool:
        try:
            return requests.get(f"{self.url}/api/health", timeout=1).ok
        except requests.RequestException:
            return False

    def play(self) -> requests.Session:
        """Three people start a game and send their descriptions: the (slow) demo AI is painting."""
        players = [requests.Session() for _ in range(3)]
        for player in players:
            player.trust_env = False
        host = players[0]
        room = host.post(f"{self.url}/api/rooms", json={"name": "Nora"}).json()
        path = f"{self.url}/api/rooms/{room['code']}"
        for player, name in zip(players[1:], ("Derek", "Mira"), strict=True):
            player.post(f"{path}/join", json={"name": name})
        host.post(f"{path}/start")
        wait_phase(host, path, "ready")
        host.post(f"{path}/round", json={"artMode": "default"})
        for player in players:
            if player.get(path).json()["me"]["isChooser"]:
                player.post(f"{path}/topic", json={"topic": "Robots at a picnic"})
        for player in players:
            assert player.post(f"{path}/draw", json={"prompt": "A robot with a sandwich"}).ok
        return host


def until(done: Callable[[], bool], what: str, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while not done():
        assert time.monotonic() < deadline, f"Timed out waiting for {what}"
        time.sleep(0.02)


@pytest.fixture
def start(tmp_path: Path) -> Iterator[Callable[..., Game]]:
    games: list[Game] = []

    def begin(*options: str, data_dir: Path | None = None, **more: Any) -> Game:
        games.append(Game(data_dir or tmp_path / "data", *options, **more))
        return games[-1]

    yield begin
    for game in games:
        if game.process.poll() is None:
            game.process.kill()
        game.process.wait()


def ways_to_stop() -> list[Any]:
    def by(number: str) -> Callable[[Game], Any]:
        return lambda game: game.process.send_signal(getattr(signal, number))

    ways = [
        ("--stop", lambda game: subprocess.run([*game.command, "--stop"], cwd=ROOT, env=game.env, check=True)),
        ("Settings", lambda game: requests.post(f"{game.url}/api/stop").raise_for_status()),
    ]
    if os.name == "posix":
        ways += [("Ctrl+C", by("SIGINT")), ("closing the terminal", by("SIGHUP")), ("a service manager", by("SIGTERM"))]
    return [pytest.param(stop, id=name) for name, stop in ways]


# ------------------------------------------------------------------- stopping
@pytest.mark.parametrize("stop", ways_to_stop())
def test_every_way_of_stopping_is_quick_and_proper(start, stop):
    game = start(delay="60").wait_up()
    game.play()  # three pictures under way, for a minute each
    page = requests.get(f"{game.url}/api/events", stream=True, timeout=30)
    lines = page.iter_lines()
    assert next(lines).startswith(b"retry")

    before = time.monotonic()
    stop(game)
    game.process.wait(timeout=30)
    took = time.monotonic() - before
    assert took < QUICK, f"it took {took:.1f} s: something waited for the AI, or for the open page"
    assert b"event: stopped" in list(lines), "the open page hears that the game has stopped"
    assert not list(game.data_dir.glob("pictureplayoff.db-*")), "the database was closed, not cut off"


def test_a_game_that_is_played_is_counted(start):
    game = start(delay="60").wait_up()
    assert requests.get(f"{game.url}/api/health").json()["gamesInPlay"] == 0
    host = game.play()
    assert requests.get(f"{game.url}/api/health").json()["gamesInPlay"] == 1
    boot = host.get(f"{game.url}/api/bootstrap").json()
    assert boot["canStop"] is True


def test_stop_says_when_nothing_runs_and_leaves_no_folder(tmp_path):
    command = [sys.executable, "-m", "pictureplayoff", "--port", str(free_port()), "--data-dir", str(tmp_path / "none"), "--stop"]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0 and "isn't running" in result.stdout
    assert not (tmp_path / "none").exists()


def test_stop_only_means_this_data_folder_from_the_source_code(monkeypatch, tmp_path):
    answers = {
        8000: {"dataDir": str(tmp_path / "mine"), "program": str(config.PACKAGE_DIR)},
        8001: {"dataDir": str(tmp_path / "other"), "program": str(config.PACKAGE_DIR)},
        8002: {"dataDir": str(tmp_path / "third"), "program": "/somewhere/else"},
    }
    monkeypatch.setattr(instances, "_about", answers.get)
    assert instances.running_copies(8000, tmp_path / "mine") == [8000]
    # An installed copy means whatever runs from its files, for anyone: its installer is about to replace them.
    monkeypatch.setattr(config, "BUILD_INFO", {"platform": "windows"})
    assert instances.running_copies(8000, tmp_path / "nothing here") == [8000, 8001]


# ------------------------------------------------------------------- starting
def test_a_port_someone_listens_on_is_not_free(monkeypatch):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        assert not instances.port_free("127.0.0.1", port)
        # On Windows, SO_REUSEADDR would share a port that's in use, and the game would start on it and fail.
        asked = []

        class Socket(socket.socket):
            def setsockopt(self, *option: Any) -> None:
                asked.append(option[1])

        monkeypatch.setattr(instances.socket, "socket", Socket)
        monkeypatch.setattr(instances.os, "name", "nt")
        assert not instances.port_free("127.0.0.1", port)
        assert asked == []


@pytest.mark.parametrize("address", ["127.0.0.1", "0.0.0.0"])
def test_a_program_on_either_kind_of_address_has_the_port(address):
    """Only this computer's, or everyone's: a Mac would let the game share the port with the first kind."""
    with socket.socket() as taken:
        taken.bind((address, 0))
        taken.listen()
        port = taken.getsockname()[1]
        for host in ("0.0.0.0", "127.0.0.1"):
            assert instances.pick_port(host, port)[0] != port


def test_a_busy_port_makes_the_game_take_the_next_one(start):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        game = start(port=port)
        game.port, game.url = port + 1, f"http://127.0.0.1:{port + 1}"
        until(game.answers, "the game on the next port")


# ----------------------------------------------------- for the Mac app (--app)
def test_the_mac_app_hears_how_it_goes_and_takes_the_game_with_it(start, tmp_path):
    pipes = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    game = start("--app", **pipes)
    ready = json.loads(game.process.stdout.readline())
    assert ready["event"] == "ready" and ready["url"] == f"http://localhost:{game.port}"
    assert ready["join"] == [], "started for this computer only"
    assert Path(ready["log"]).parent == game.data_dir.resolve() / "logs"

    second = start("--app", port=game.port, **pipes)
    assert json.loads(second.process.stdout.readline()) == {"event": "running", "url": ready["url"]}
    assert second.process.wait(timeout=30) == 0

    game.process.stdin.close()  # the app has quit, or it was forced to
    assert json.loads(game.process.stdout.readline())["event"] == "stopped"
    game.process.wait(timeout=30)
    assert "Application shutdown complete" in Path(ready["log"]).read_text(encoding="utf-8")


def test_the_mac_app_hears_why_the_game_cannot_start(start, tmp_path):
    folder = tmp_path / "broken"
    folder.mkdir()
    (folder / "pictureplayoff.db").write_text("This was never a database." * 100, encoding="utf-8")
    game = start("--app", data_dir=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    failed = json.loads(game.process.stdout.readline())
    assert failed["event"] == "failed" and "not a database" in failed["problem"]
    assert "Traceback" in Path(failed["log"]).read_text(encoding="utf-8")
    game.process.wait(timeout=30)


def test_printed_lines_go_to_the_log(caplog):
    lines = desktop._Lines("printed", 20)
    with caplog.at_level(20, logger="printed"):
        print("one line", file=lines)
        print("half a li", end="", file=lines)
        print("ne\n\nthe last, not finished yet", end="", file=lines)
    assert [record.message for record in caplog.records] == ["one line", "half a line"]
