#!/usr/bin/env python3
"""Check that a built installer really works: start the bundled game server and play one round.

    python installers/smoke_test.py dist/PicturePlayoff-1.2.0-macOS.pkg     the Mac app inside the package
    python installers/smoke_test.py "C:\\PicturePlayoff"                     a Windows install (Setup.exe /S /D=...)

The Mac app is tested on Apple silicon and, when Rosetta is there, on Intel too. Then the app itself is started the way
people start it, with its window, and stopped again. Each run uses the offline demo AI and a temporary data folder, and
needs nothing but this Python's standard library.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import plistlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

NATIVE_MODULES = ["sqlite3", "ssl", "PIL._imaging", "pydantic_core", "cryptography.hazmat.bindings._rust",
                  "google.genai", "uvicorn", "starlette", "multipart", "charset_normalizer", "websockets"]
DEMO = {"PICTUREPLAYOFF_TEXT_PROVIDER": "demo", "PICTUREPLAYOFF_IMAGE_PROVIDER": "demo",
        "PICTUREPLAYOFF_DEMO_DELAY": "0", "PICTUREPLAYOFF_UPDATE_CHECK": "0"}


def check(condition: object, message: str) -> None:
    if not condition:
        raise SystemExit(f"FAILED: {message}")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Client:
    """One browser: its own cookies, talking JSON to the game."""

    def __init__(self, base: str):
        self.base = base
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                  urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method: str, path: str, body: object = None) -> tuple[int, object]:
        data = None if body is None else json.dumps(body).encode()
        headers = {"Content-Type": "application/json"} if data is not None else {}
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(request, timeout=30) as response:
                status, raw, kind = response.status, response.read(), response.headers.get("Content-Type", "")
        except urllib.error.HTTPError as error:
            status, raw, kind = error.code, error.read(), error.headers.get("Content-Type", "")
        return status, json.loads(raw) if "json" in kind else raw.decode("utf-8", "replace")

    def ok(self, method: str, path: str, body: object = None) -> dict:
        status, data = self.call(method, path, body)
        check(status == 200, f"{method} {path} answered {status}: {data}")
        return data


def wait_phase(client: Client, room: str, phase: str, timeout: float = 60) -> dict:
    deadline = time.monotonic() + timeout
    view: dict = {}
    while time.monotonic() < deadline:
        view = client.ok("GET", room)
        if view["phase"] == phase:
            return view
        time.sleep(0.1)
    raise SystemExit(f"FAILED: the game never reached {phase} (stuck in {view.get('phase')})")


def wait_answer(base: str, process: subprocess.Popen, what: str) -> dict:
    """What the game on this address says about itself, as soon as it's up."""
    started = time.monotonic()
    while True:
        check(process.poll() is None, f"{what} keeps running")
        try:
            return Client(base).ok("GET", "/api/health")
        except (OSError, SystemExit):
            check(time.monotonic() - started < 90, f"{what} starts within 90 seconds")
            time.sleep(0.25)


def play_a_round(base: str) -> None:
    host, guest, third = Client(base), Client(base), Client(base)
    room = host.ok("POST", "/api/rooms", {"name": "Host"})
    path = f"/api/rooms/{room['code']}"
    guest.ok("POST", f"{path}/join", {"name": "Guest"})
    third.ok("POST", f"{path}/join", {"name": "Third"})
    host.ok("PATCH", f"{path}/options", {"rounds": 1})
    host.ok("POST", f"{path}/start")
    wait_phase(host, path, "ready")
    host.ok("POST", f"{path}/round", {"artMode": "default"})
    players = (host, guest, third)
    for player in players:
        if player.ok("GET", path)["me"]["isChooser"]:
            player.ok("POST", f"{path}/topic", {"topic": "Robots at a picnic"})
    wait_phase(host, path, "drawing")
    for number, player in enumerate(players):
        player.ok("POST", f"{path}/draw", {"prompt": f"Picture number {number + 1}"})
    wait_phase(host, path, "voting")
    for player in players:
        ballot = player.ok("GET", path)["round"]["ballot"]
        mine = next(index for index, item in enumerate(ballot) if item["isMine"])
        pick = ballot[(mine + 1) % len(ballot)]
        status, _ = player.call("GET", pick["thumbUrl"])
        check(status == 200, "the pictures are served")
        player.ok("POST", f"{path}/vote", {"submissionId": pick["id"]})
    results = wait_phase(host, path, "results")["round"]["results"]
    check(sorted(item["votes"] for item in results["submissions"]) == [1, 1, 1], "every vote counted")
    host.ok("POST", f"{path}/finish")
    check(host.ok("GET", path)["final"]["champions"], "a champion was crowned")


def test_python(command: list[str], platform: str, label: str) -> None:
    print(f"--- {label}: {' '.join(command)}", flush=True)
    imports = "import json, " + ", ".join(NATIVE_MODULES) + "; from pictureplayoff import config; " \
              "print(json.dumps([config.install_kind(), config.BUILD_INFO]))"
    result = subprocess.run([*command, "-I", "-B", "-c", imports], capture_output=True, text=True, timeout=120)
    check(result.returncode == 0, f"the bundled packages import:\n{result.stderr}")
    kind, info = json.loads(result.stdout)
    check(kind == platform and info and info["platform"] == platform, f"it knows it was installed ({kind}, {info})")
    print(f"    imports fine, installed as {kind} (version {info['version']}, Python {info['python']})", flush=True)

    # Another program listens on the wanted port: the game takes the next one.
    with tempfile.TemporaryDirectory() as data, socket.socket() as taken:
        wanted = free_port()
        taken.bind(("0.0.0.0", wanted))
        taken.listen()
        port = wanted + 1
        base = f"http://127.0.0.1:{port}"
        env = {**os.environ, **DEMO}
        server = subprocess.Popen([*command, "-I", "-B", "-m", "pictureplayoff", "--no-browser", "--host", "127.0.0.1",
                                   "--port", str(wanted), "--data-dir", data], env=env)
        try:
            started = time.monotonic()
            health = wait_answer(base, server, "the server")
            client = Client(base)
            print(f"    server answered after {time.monotonic() - started:.1f}s", flush=True)
            check(Path(health["dataDir"]) == Path(data).resolve(), "it uses the data folder it was given")
            status, page = client.call("GET", "/")
            check(status == 200 and '<div id="app">' in page, "the web app is served")
            check(client.call("GET", "/static/js/main.js")[0] == 200, "the scripts are served")
            boot = client.ok("GET", "/api/bootstrap")
            check(boot["install"] == platform, "the About page says how it was installed")
            play_a_round(base)
            print("    played a demo round: topic, pictures, votes, champion", flush=True)

            again = [*command, "-I", "-B", "-m", "pictureplayoff", "--open-if-running", "--no-browser",
                     "--host", "127.0.0.1", "--port", str(wanted)]
            same = subprocess.run([*again, "--data-dir", data], env=env, capture_output=True, text=True, timeout=60)
            check(same.returncode == 0, f"a second start finds the running game: {same.stdout}{same.stderr}")
            with tempfile.TemporaryDirectory() as other:
                different = subprocess.run([*again, "--data-dir", other], env=env, capture_output=True, timeout=60)
            check(different.returncode == 3, "another data folder is another game")
            print("    a second start opens the running game instead of starting another", flush=True)
        finally:
            server.terminate()
            try:
                server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                server.kill()


def test_app(program: list[str], python: list[str], label: str) -> None:
    """Start the game the way people do, in its own window, and stop it the way an installer does."""
    print(f"--- {label}: {' '.join(program)}", flush=True)
    with tempfile.TemporaryDirectory() as data:
        port = free_port()
        env = {**os.environ, **DEMO, "PICTUREPLAYOFF_DATA_DIR": data, "PICTUREPLAYOFF_PORT": str(port)}
        app = subprocess.Popen([*program, "--no-browser"], env=env)
        try:
            wait_answer(f"http://127.0.0.1:{port}", app, "the app")
            second = subprocess.run([*program, "--no-browser"], env=env, timeout=60)
            check(second.returncode == 0 and app.poll() is None, "a second start leaves the running game alone and ends")
            started = time.monotonic()
            stop = subprocess.run([*python, "-I", "-B", "-m", "pictureplayoff", "--stop"], env=env, capture_output=True,
                                  text=True, timeout=60)
            check(stop.returncode == 0, f"the running game can be stopped: {stop.stdout}{stop.stderr}")
            try:
                code = app.wait(timeout=20)
            except subprocess.TimeoutExpired:
                code = "still there after 20 seconds"
            check(code == 0, f"the window goes with the game (it ended with {code})")
            log = (Path(data) / "logs" / "pictureplayoff.log").read_text(encoding="utf-8")
            check("Application shutdown complete" in log, f"it stopped properly:\n{log}")
            print(f"    started in its window, and was gone {time.monotonic() - started:.1f}s after it was stopped", flush=True)
        finally:
            if app.poll() is None:
                app.kill()


def mac_archs(path: Path) -> set[str]:
    return set(subprocess.run(["lipo", "-archs", str(path)], capture_output=True, text=True).stdout.split())


def test_mac_package(package: Path) -> None:
    with tempfile.TemporaryDirectory() as folder:
        expanded = Path(folder) / "expanded"
        subprocess.run(["pkgutil", "--expand-full", str(package), str(expanded)], check=True)
        apps = list(expanded.glob("*/Payload/PicturePlayoff.app"))
        check(len(apps) == 1, "the package holds PicturePlayoff.app")
        contents = apps[0] / "Contents"
        info = plistlib.loads((contents / "Info.plist").read_bytes())
        print(f"--- PicturePlayoff.app {info['CFBundleShortVersionString']} ({info['CFBundleIdentifier']})", flush=True)
        app = contents / "MacOS" / "PicturePlayoff"
        for program in (app, contents / "Resources" / "start-server"):
            check(os.access(program, os.X_OK), f"{program.name} can run")
        python = contents / "Resources" / "python" / "bin" / "python3"
        archs = mac_archs(python)
        check({"arm64", "x86_64"} <= archs or archs == {"arm64"}, f"Python is built for Macs ({archs})")
        check(mac_archs(app) == archs, f"the app is built for the same Macs ({mac_archs(app)})")
        machine = os.uname().machine
        test_python([str(python)], "macos", f"Mac app ({machine})")
        if machine == "arm64" and "x86_64" in archs:
            if subprocess.run(["arch", "-x86_64", "/usr/bin/true"], capture_output=True).returncode == 0:
                test_python(["arch", "-x86_64", str(python)], "macos", "Mac app (Intel, through Rosetta)")
            else:
                print("--- skipped the Intel check: Rosetta is not installed", flush=True)
        test_app([str(app)], [str(python)], "PicturePlayoff.app")


def test_windows_install(folder: Path) -> None:
    python, program = folder / "python" / "python.exe", folder / "python" / "PicturePlayoff.exe"
    for file in (python, program, folder / "Uninstall PicturePlayoff.exe"):
        check(file.is_file(), f"{file} exists")
    test_python([str(python)], "windows", "Windows install")
    if sys.platform == "win32":
        test_app([str(program), "-I", "-m", "pictureplayoff", "--window"], [str(python)], "PicturePlayoff.exe")


def main() -> None:
    parser = argparse.ArgumentParser(description="Start a built PicturePlayoff and play a demo round with it.")
    parser.add_argument("target", type=Path, help="a .pkg file, or a folder PicturePlayoff was installed in on Windows")
    target = parser.parse_args().target.resolve()
    if target.suffix == ".pkg":
        check(shutil.which("pkgutil"), "pkgutil is needed (run this on a Mac)")
        test_mac_package(target)
    elif target.is_dir():
        test_windows_install(target)
    else:
        parser.error("give a .pkg file or a Windows install folder")
    print("All good.", flush=True)


if __name__ == "__main__":
    main()
