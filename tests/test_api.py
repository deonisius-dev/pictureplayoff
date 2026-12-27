"""HTTP API tests against a real server running in a background thread."""

from __future__ import annotations

import http.client
import io
import json
import re
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import requests
import uvicorn
from PIL import Image

from pictureplayoff import __version__, config
from pictureplayoff.ai import agents
from pictureplayoff.app import create_app
from pictureplayoff.events import LIBRARY, PICTURES
from pictureplayoff.game import room as room_module
from pictureplayoff.instances import pick_port, running_here
from pictureplayoff.providers import ProviderError, VideoProvider
from pictureplayoff.web import sse

from .helpers import saved_game

SERVED: dict[str, object] = {}  # each test server's app by its address, for tests that swap a provider


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def base_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    with pytest.MonkeyPatch.context() as env:
        # Talk to the test server directly, even when an HTTP proxy is configured.
        env.setenv("NO_PROXY", "127.0.0.1,localhost")
        env.setenv("no_proxy", "127.0.0.1,localhost")
        yield from _serve(tmp_path_factory.mktemp("api-data"))


def _serve(data_dir, environ: dict[str, str] | None = None) -> Iterator[str]:
    environ = {"PICTUREPLAYOFF_DEMO_DELAY": "0.05", "PICTUREPLAYOFF_UPDATE_CHECK": "0", **(environ or {})}
    app = create_app(str(data_dir), environ=environ)
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    SERVED[url] = app
    for _ in range(200):
        try:
            requests.get(f"{url}/api/bootstrap", timeout=1)
            break
        except requests.ConnectionError:
            time.sleep(0.05)
    session = requests.Session()
    session.put(f"{url}/api/settings", json={"values": {"text_provider": "demo", "image_provider": "demo"}})
    yield url
    server.should_exit = True
    thread.join(timeout=10)


def wait_phase(session: requests.Session, url: str, phase: str, timeout: float = 20) -> dict:
    deadline = time.monotonic() + timeout
    view: dict = {}
    while time.monotonic() < deadline:
        view = session.get(url).json()
        if view["phase"] == phase:
            return view
        time.sleep(0.05)
    raise AssertionError(f"room never reached {phase} (stuck in {view.get('phase')})")


def photo() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (900, 1200), (180, 120, 90)).save(buffer, "JPEG")
    return buffer.getvalue()


def test_bootstrap_gives_a_session_and_admin_on_this_computer(base_url):
    session = requests.Session()
    boot = session.get(f"{base_url}/api/bootstrap").json()
    assert session.cookies.get("pp_session")
    assert boot["isAdmin"] is True
    assert boot["providers"]["demo"] is True


def test_the_page_that_opens_a_phones_share_sheet_can_be_another_or_none(base_url, monkeypatch):
    """A fork with a site of its own names its page, and an empty name is none. Without a word about it, the browser uses
    the one on the game's site."""
    assert requests.get(f"{base_url}/api/bootstrap").json()["sharePage"] is None
    env = SERVED[base_url].state.ctx.settings.env
    for page in ("https://games.example.com/share/", ""):
        monkeypatch.setitem(env, "PICTUREPLAYOFF_SHARE_PAGE", page)
        assert requests.get(f"{base_url}/api/bootstrap").json()["sharePage"] == page


def test_only_this_computer_shows_a_saved_picture(base_url, monkeypatch):
    """Someone saved a picture and doesn't know where it went: the game opens the folder, on the computer that has it.
    Nobody else can open windows there, and a name can't lead out of the folder."""
    shown = []
    monkeypatch.setattr("pictureplayoff.folders.show_file", lambda folder, name: shown.append((folder.name, name)) or "Mike (1).jpg")
    monkeypatch.setattr("pictureplayoff.folders.downloads", lambda: Path("/home/ann/Downloads"))
    url = f"{base_url}/api/share/show"
    assert requests.post(url, json={"name": "Mike.jpg"}).json() == {"name": "Mike (1).jpg"}
    assert shown == [("Downloads", "Mike.jpg")]
    for name in ("../Mike.jpg", "/etc/passwd", "a\\b.jpg", "", ".zshrc"):
        assert requests.post(url, json={"name": name}).status_code == 400, name
    assert requests.post(url, json={"name": "Mike.jpg"}, headers={"Origin": "https://elsewhere.example"}).status_code == 403
    with monkeypatch.context() as elsewhere:
        elsewhere.setattr("pictureplayoff.web.common.is_own_address", lambda _host: False)
        assert requests.post(url, json={"name": "Mike.jpg"}).status_code == 403
    assert len(shown) == 1


def test_health_tells_this_computer_which_data_folder_it_serves(base_url):
    info = requests.get(f"{base_url}/api/health").json()
    assert info["app"] == "PicturePlayoff" and info["version"] == __version__
    assert Path(info["dataDir"]).is_dir()


def test_a_second_start_opens_the_copy_that_already_runs(base_url):
    port = int(base_url.rsplit(":", 1)[1])
    data_dir = Path(requests.get(f"{base_url}/api/health").json()["dataDir"])
    assert running_here(port, data_dir)
    assert pick_port("127.0.0.1", port, data_dir) == (port, True)
    # Another data folder is another game: it starts its own server on the next free port.
    assert not running_here(port, data_dir / "elsewhere")
    other_port, running = pick_port("127.0.0.1", port, data_dir / "elsewhere")
    assert not running and other_port != port


def test_only_this_computer_can_stop_the_server(base_url, monkeypatch):
    ctx = SERVED[base_url].state.ctx
    url = f"{base_url}/api/stop"
    # Run by something else (here the tests, or --reload), it isn't the game's to stop.
    assert requests.get(f"{base_url}/api/bootstrap").json()["canStop"] is False
    assert requests.post(url).status_code == 409

    asked: list[bool] = []
    monkeypatch.setattr(ctx, "stop", lambda: asked.append(True))
    assert requests.get(f"{base_url}/api/bootstrap").json()["canStop"] is True
    assert requests.post(url, headers={"Origin": "https://evil.example"}).status_code == 403  # another site's page
    assert requests.post(url, headers={"Host": "evil.example"}).status_code == 403  # a name pointed at this computer
    assert requests.get(url).status_code == 404  # a link or a picture's address
    with monkeypatch.context() as elsewhere:
        elsewhere.setattr("pictureplayoff.web.common.is_own_address", lambda _host: False)
        assert requests.get(f"{base_url}/api/bootstrap").json()["canStop"] is False
        assert requests.post(url).status_code == 403  # another device, even an unlocked one
    assert not asked
    assert requests.post(url).status_code == 200 and asked == [True]


def live_events(page: requests.Response) -> Iterator[tuple[str, dict]]:
    """What a page hears on its live connection, event by event."""
    name = ""
    for line in page.iter_lines(decode_unicode=True):
        if line.startswith("event: "):
            name = line[7:]
        elif line.startswith("data: "):
            yield name, json.loads(line[6:])


def test_an_open_page_hears_when_a_new_version_is_out(base_url, monkeypatch):
    """The home page opens with the game, maybe before GitHub has answered, and can stay open for days: the answer comes
    to it, without a reload. Only admins' pages are told: nobody else can install an update."""
    ctx = SERVED[base_url].state.ctx
    release = {"tag_name": "v99.0.0", "html_url": "https://github.com/someone/pictureplayoff/releases/tag/v99.0.0"}
    # (monkeypatch puts all of it back: the other tests share this server.)
    for name, value in {"fetch": lambda _repository: release, "latest": "", "page_url": "", "checked_at": None}.items():
        monkeypatch.setattr(ctx.updates, name, value)
    requests.put(f"{base_url}/api/settings", json={"values": {"update_check": True}}).raise_for_status()

    def open_page(headers: dict[str, str] | None = None) -> requests.Response:
        # Less than the time between two heartbeats: a page that hears nothing fails here instead of waiting on.
        return requests.get(f"{base_url}/api/events", headers=headers, stream=True, timeout=sse.HEARTBEAT_SECONDS - 5)

    try:
        assert requests.get(f"{base_url}/api/bootstrap").json()["update"]["available"] is False
        with open_page() as home, open_page(device(base_url)) as phone:
            requests.post(f"{base_url}/api/updates/check").raise_for_status()  # as the server does by itself
            told = next(data for name, data in live_events(home) if name == "update")
            assert told["available"] and told["latest"] == "99.0.0" and told["url"] == release["html_url"]
            assert told == requests.get(f"{base_url}/api/bootstrap").json()["update"], "the same as a reload shows"
            on_phone, heard = live_events(phone), [""]
            for topic in (PICTURES, LIBRARY):  # what everyone hears, after it (a burst comes in its own order: so twice)
                ctx.hub.publish_threadsafe(topic)
                while heard[-1] != topic:
                    heard.append(next(on_phone)[0])
            assert "update" not in heard
            assert requests.get(f"{base_url}/api/bootstrap", headers=device(base_url)).json()["update"] is None
        with open_page() as later:  # the answer came between this page's own question and its live connection
            assert next(live_events(later)) == ("update", told)
    finally:
        requests.post(f"{base_url}/api/settings/reset/update_check").raise_for_status()


def test_pages_listen_for_every_live_event():
    """A page names the events it listens for (lib/api.js): one that isn't there is lost without an error."""
    server = (config.PACKAGE_DIR / "web" / "sse.py").read_text(encoding="utf-8")
    page = (config.STATIC_DIR / "js" / "lib" / "api.js").read_text(encoding="utf-8")
    listens = re.search(r"for \(const name of \[(.+?)\]\) \{\s+source\.addEventListener", page)
    assert listens and set(re.findall(r'_event\("(\w+)"', server)) == set(re.findall(r'"(\w+)"', listens[1]))


def test_update_status_is_shown_to_admins_and_checks_can_be_off(base_url):
    boot = requests.get(f"{base_url}/api/bootstrap").json()
    assert boot["install"] in ("source", "docker")
    update = boot["update"]
    assert update["current"] == __version__ and update["enabled"] is False  # switched off for the tests
    status = requests.post(f"{base_url}/api/updates/check", json={}).json()
    assert status["checkedAt"] is None and not status["available"]  # nothing was sent


def test_pages_are_served(base_url):
    for path in ("/", "/r/ABCD", "/watch/ABCD", "/settings", "/people", "/characters", "/gallery", "/art", "/art/lego",
                 "/lounge", "/gallery/lounge", "/studio", "/gallery/studio", "/characters/chat"):
        response = requests.get(base_url + path)
        assert response.status_code == 200
        assert "{{VERSION}}" not in response.text and '<div id="app">' in response.text
    assert requests.get(f"{base_url}/static/js/main.js").status_code == 200
    for raw_path in ("/media/../pictureplayoff.db", "/media/..%2Fpictureplayoff.db", "/media/%2e%2e/pictureplayoff.db"):
        assert raw_get(base_url, raw_path) == 404, raw_path


def raw_get(base_url: str, path: str) -> int:
    """Send a path exactly as written (HTTP clients usually clean up "..")."""
    host, port = base_url.removeprefix("http://").split(":")
    connection = http.client.HTTPConnection(host, int(port), timeout=5)
    try:
        connection.request("GET", path)
        return connection.getresponse().status
    finally:
        connection.close()


def test_api_keys_never_leave_the_server(base_url):
    session = requests.Session()
    secret = "sk-proj-very-secret-key-0000"
    saved = session.put(f"{base_url}/api/settings", json={"values": {"openai_api_key": secret}})
    assert saved.status_code == 200
    assert secret not in saved.text
    assert secret not in session.get(f"{base_url}/api/settings").text
    assert secret not in session.get(f"{base_url}/api/bootstrap").text
    assert session.post(f"{base_url}/api/settings/reset/openai_api_key").status_code == 200
    session.put(f"{base_url}/api/settings", json={"values": {"text_provider": "demo", "image_provider": "demo"}})


def test_cross_site_requests_are_blocked(base_url):
    target = f"{base_url}/api/settings"
    body = {"values": {"openai_text_model": "attacker-model"}}
    assert requests.put(target, json=body, headers={"Origin": "https://attacker.example"}).status_code == 403
    assert requests.put(target, json=body, headers={"Origin": "null"}).status_code == 403
    # A cross-site HTML form can only send form encodings, never application/json.
    as_form = requests.put(target, data=json.dumps(body), headers={"Content-Type": "text/plain"})
    assert as_form.status_code == 415
    assert requests.get(target).json()["items"]


def test_dns_rebinding_does_not_get_admin(base_url):
    rebinding = requests.get(f"{base_url}/api/bootstrap", headers={"Host": "attacker.example"}).json()
    assert rebinding["isAdmin"] is False
    blocked = requests.put(
        f"{base_url}/api/settings", json={"values": {"xai_video_duration_seconds": 3}}, headers={"Host": "attacker.example"}
    )
    assert blocked.status_code == 403


def test_people_need_a_front_photo(base_url):
    session = requests.Session()
    missing = session.post(f"{base_url}/api/people", data={"name": "Pat", "description": ""})
    assert missing.status_code == 400
    created = session.post(
        f"{base_url}/api/people",
        data={"name": "Pat", "description": "curly hair"},
        files={"front": ("front.jpg", photo(), "image/jpeg")},
    )
    assert created.status_code == 201, created.text
    person = created.json()
    image = session.get(base_url + person["frontUrl"])
    assert image.status_code == 200
    assert Image.open(io.BytesIO(image.content)).height <= 1600, "uploads are resized"
    assert session.delete(f"{base_url}/api/people/{person['id']}").status_code == 200


def test_a_round_over_http(base_url):
    host, guest, third = requests.Session(), requests.Session(), requests.Session()
    room = host.post(f"{base_url}/api/rooms", json={"name": "Derek"}).json()
    code = room["code"]
    room_url = f"{base_url}/api/rooms/{code}"
    assert room["me"]["isHost"] is True
    second = host.post(f"{base_url}/api/rooms", json={"name": "Derek"})
    assert second.status_code == 400 and code in second.json()["detail"], "one game at a time per person"
    assert host.get(f"{base_url}/api/rooms").json()["rooms"][0]["active"] is True

    assert guest.get(room_url).json()["me"] is None, "visitors see the room before joining"
    assert guest.post(f"{room_url}/join", json={"name": "derek"}).status_code == 400, "names are unique"
    assert guest.post(f"{room_url}/join", json={"name": "Anya"}).json()["me"]["name"] == "Anya"
    too_few = host.post(f"{room_url}/start")
    assert too_few.status_code == 400 and "at least 3 players" in too_few.json()["detail"]
    assert third.post(f"{room_url}/join", json={"name": "Sam"}).status_code == 200
    assert guest.post(f"{room_url}/start").status_code in (400, 403), "only the host starts"

    events: list[str] = []

    def listen() -> None:
        with guest.get(f"{base_url}/api/events?room={code}", stream=True, timeout=30) as stream:
            for line in stream.iter_lines(decode_unicode=True):
                if line.startswith("event:"):
                    events.append(line[6:].strip())
                if len(events) > 20:
                    return

    threading.Thread(target=listen, daemon=True).start()

    options = host.patch(f"{room_url}/options", json={"rounds": 1, "aiLanguage": " French "}).json()["options"]
    assert options["aiLanguage"] == "French", "the host picks the language AI players speak"
    assert options["gameplay"] == "default"
    bad = host.patch(f"{room_url}/options", json={"gameplay": "anything goes"})
    assert bad.status_code == 400 and "gameplay" in bad.json()["detail"]
    options = host.patch(f"{room_url}/options", json={"gameplay": "style_each_round"}).json()["options"]
    assert options["gameplay"] == "style_each_round", "whoever picks the topic will pick everyone's style"
    options = host.patch(f"{room_url}/options", json={"styleThemes": ["theme:Games", "theme:Nowhere"]}).json()["options"]
    assert options["styleThemes"] == ["theme:Games"], "styles from some themes only, ones the library has"
    assert host.patch(f"{room_url}/options", json={"styleThemes": []}).json()["options"]["styleThemes"] == []
    assert (options["aiPictures"], options["chattiness"]) == ("humorous", "normal"), "how AI players paint and talk"
    for name, value, russian in (("aiPictures", "artistic", "Выберите: с юмором или художественно."),
                                 ("chattiness", "chatty", "Выберите: мало, в меру или много.")):
        bad = host.patch(f"{room_url}/options", json={name: "spicy"}, cookies={"pp_lang": "ru"})
        assert bad.status_code == 400 and bad.json()["detail"] == russian
        assert host.patch(f"{room_url}/options", json={name: value}).json()["options"][name] == value
        assert guest.get(room_url).json()["options"][name] == value, "everyone sees it"
        assert guest.patch(f"{room_url}/options", json={name: value}).status_code in (400, 403)
    assert guest.patch(f"{room_url}/options", json={"aiLanguage": "German"}).status_code in (400, 403)
    assert host.post(f"{room_url}/start").status_code == 200
    chooser_id = wait_phase(host, room_url, "ready")["nextChooserId"]
    style = requests.get(f"{base_url}/api/art-styles").json()["themes"][0]["styles"][0]
    host.post(f"{room_url}/round", json={"artMode": "default"})
    for session in (host, guest, third):
        me = session.get(room_url).json()["me"]
        if me["isChooser"]:
            assert me["id"] == chooser_id, "the lobby said who picks first"
            picked = session.post(
                f"{room_url}/topic", json={"topic": "? at a rock concert", "artMode": "theme", "artStyleId": style["id"]}
            )
            assert picked.status_code == 200, picked.text
    drawing = wait_phase(host, room_url, "drawing")["round"]
    assert drawing["topic"] == "? at a rock concert", "topics are plain text"
    assert drawing["artStyle"]["name"] == style["name"], "whoever picks the topic picks the art style"
    assert guest.get(room_url).json()["round"]["artStyle"]["id"] == style["id"], "everyone sees it"

    host.post(f"{room_url}/draw", json={"prompt": "A guitar solo on the moon"})
    guest.post(f"{room_url}/draw", json={"prompt": "A crowd-surfing grandma"})
    third.post(f"{room_url}/draw", json={"prompt": "A drum kit made of jelly"})
    wait_phase(host, room_url, "voting")
    live = guest.get(f"{base_url}/api/games/{room['gameId']}").json()
    assert live["live"] is True
    assert not any(r["submissions"] for r in live["rounds"]), "the gallery can't reveal who made which picture"
    waiting = guest.get(f"{base_url}/api/gallery/pictures?limit=120").json()["pictures"]
    assert not any(p["gameId"] == room["gameId"] for p in waiting), "nor can the pictures shown while players wait"
    for session in (host, guest, third):
        # Everyone votes for the picture after their own, so each picture gets one vote.
        ballot = session.get(room_url).json()["round"]["ballot"]
        mine = next(index for index, item in enumerate(ballot) if item["isMine"])
        pick = ballot[(mine + 1) % len(ballot)]
        assert session.get(base_url + pick["thumbUrl"]).status_code == 200
        assert session.post(f"{room_url}/vote", json={"submissionId": pick["id"]}).status_code == 200

    results = wait_phase(host, room_url, "results")["round"]["results"]
    assert sorted(s["votes"] for s in results["submissions"]) == [1, 1, 1]
    assert len(results["winners"]) == 3, "a 1-1-1 split is a three-way tie"
    assert results["video"] is None and host.get(room_url).json()["videosPending"] == [], "winner videos are off"
    # Once the results are in, the round's pictures join the ones players see while they wait (the slideshow
    # and the two games), with their topic and who made them.
    shown = guest.get(f"{base_url}/api/gallery/pictures?limit=120").json()["pictures"]
    ours = [p for p in shown if p["gameId"] == room["gameId"]]
    assert sorted(p["author"]["name"] for p in ours) == ["Anya", "Derek", "Sam"]
    assert all(p["topic"] == "? at a rock concert" and p["round"] == 1 and p["isWinner"] for p in ours)
    assert all(p["author"]["kind"] == "human" and p["author"]["color"] for p in ours)
    assert guest.get(base_url + ours[0]["displayUrl"]).status_code == 200
    assert len(guest.get(f"{base_url}/api/gallery/pictures?limit=1").json()["pictures"]) == 1
    assert len(guest.get(f"{base_url}/api/gallery/pictures?limit=lots").json()["pictures"]) >= 3, "a bad limit is the default"
    assert host.post(f"{room_url}/finish").status_code == 200
    assert host.get(room_url).json()["final"]["champions"]
    assert "room" in events

    games = host.get(f"{base_url}/api/games").json()
    assert games["total"] >= 1
    detail = host.get(f"{base_url}/api/games/{games['games'][0]['id']}").json()
    assert detail["rounds"]
    assert all("kind" in message and "headline" in message for message in detail["chat"])
    assert host.post(f"{base_url}/api/rooms", json={"name": "Derek"}).status_code == 200, (
        "a crowned champion can host the next game"
    )


def test_hosting_again_brings_back_the_last_games_settings(base_url):
    host, other = requests.Session(), requests.Session()
    first = host.post(f"{base_url}/api/rooms", json={"name": "Vera"}).json()
    assert first["limits"]["defaultRounds"] == 4, "the lobby marks the settings that aren't at their default"
    room_url = f"{base_url}/api/rooms/{first['code']}"
    assert host.patch(f"{room_url}/options", json={"rounds": 2, "timer": True}).status_code == 200
    assert host.post(f"{room_url}/close").status_code == 200
    again = host.post(f"{base_url}/api/rooms", json={"name": "Vera"}).json()
    assert (again["options"]["rounds"], again["options"]["timer"]) == (2, True), "the host's last settings"
    theirs = other.post(f"{base_url}/api/rooms", json={"name": "Ivo"}).json()
    assert (theirs["options"]["rounds"], theirs["options"]["timer"]) == (4, False), "another browser's are its own"
    for session, room in ((host, again), (other, theirs)):
        assert session.post(f"{base_url}/api/rooms/{room['code']}/close").status_code == 200


def test_restore_defaults_puts_every_game_setting_back(base_url):
    """The lobby's Restore defaults: the host's game settings go back to a new game's, in the host's screen language,
    and the host's next game starts that way too."""
    host, guest = requests.Session(), requests.Session()
    room = host.post(f"{base_url}/api/rooms", json={"name": "Vera"}).json()
    room_url = f"{base_url}/api/rooms/{room['code']}"
    fresh = room["options"]
    changes = {"rounds": 9, "timer": True, "timerMinutes": 7, "gameplay": "style_each_round", "usePeople": True,
               "aiLanguage": "German", "aiPictures": "artistic", "chattiness": "quiet"}
    assert host.patch(f"{room_url}/options", json=changes).status_code == 200
    assert guest.post(f"{room_url}/join", json={"name": "Sam"}).status_code == 200
    refused = guest.post(f"{room_url}/options/defaults", json={})
    assert refused.status_code == 400 and "host" in refused.json()["detail"], "only the host"

    restored = host.post(f"{room_url}/options/defaults", json={"aiLanguage": ""}).json()
    assert restored["options"] == fresh, "as a new game starts"
    assert restored["options"]["rounds"] == restored["limits"]["defaultRounds"] == 4
    assert host.post(f"{room_url}/close").status_code == 200
    again = host.post(f"{base_url}/api/rooms", json={"name": "Vera"}).json()
    assert again["options"] == fresh, "and so does the host's next game"
    assert host.post(f"{base_url}/api/rooms/{again['code']}/close").status_code == 200


class _Video(VideoProvider):
    """A winner video provider that answers once ``gate`` is set (it's called in a worker thread)."""

    def __init__(self):
        self.gate = threading.Event()

    def generate_video(self, request):
        self.gate.wait(5)
        return b"\x00\x00\x00\x18ftypmp42 not really a video"


def _video_round(base_url, provider, monkeypatch):
    """A one-round game with winner videos, which Anya wins: ``(host, guest, room_url, game_id, anya's picture)``."""
    ctx = SERVED[base_url].state.ctx
    monkeypatch.setattr(ctx.providers, "video", lambda: provider)
    monkeypatch.setattr(ctx.providers, "video_ready", lambda: True)
    host, guest, third = requests.Session(), requests.Session(), requests.Session()
    room = host.post(f"{base_url}/api/rooms", json={"name": "Dana"}).json()
    room_url = f"{base_url}/api/rooms/{room['code']}"
    guest.post(f"{room_url}/join", json={"name": "Anya"})
    third.post(f"{room_url}/join", json={"name": "Sam"})
    assert host.patch(f"{room_url}/options", json={"rounds": 1, "videos": True}).json()["options"]["videos"] is True
    assert host.post(f"{room_url}/start").status_code == 200
    wait_phase(host, room_url, "ready")
    host.post(f"{room_url}/round", json={"artMode": "choice"})
    assert host.post(f"{room_url}/topic", json={"topic": "Robots on holiday"}).status_code == 200, "the host picks first"
    wait_phase(host, room_url, "drawing")
    for session in (host, guest, third):
        assert session.post(f"{room_url}/draw", json={"prompt": "A robot on a beach"}).status_code == 200
    wait_phase(host, room_url, "voting")
    anyas = next(item["id"] for item in guest.get(room_url).json()["round"]["ballot"] if item["isMine"])
    hosts = next(item["id"] for item in host.get(room_url).json()["round"]["ballot"] if item["isMine"])
    for session in (host, third):
        session.post(f"{room_url}/vote", json={"submissionId": anyas})
    guest.post(f"{room_url}/vote", json={"submissionId": hosts})
    wait_phase(host, room_url, "results")
    return host, guest, room_url, room["gameId"], anyas


def test_the_crowning_waits_for_the_highlight_video_over_http(base_url, monkeypatch):
    provider = _Video()
    host, guest, room_url, game_id, anyas = _video_round(base_url, provider, monkeypatch)
    view = host.get(room_url).json()
    video = view["round"]["results"]["video"]
    assert (video["status"], video["submissionId"]) == ("generating", anyas), "the winning picture's video starts at once"
    assert view["videosPending"] == [1]
    waits = host.post(f"{room_url}/finish")
    assert waits.status_code == 400 and "still being made" in waits.json()["detail"], "the crowning waits for it"
    in_russian = host.post(f"{room_url}/finish", cookies={"pp_lang": "ru"}).json()["detail"]
    assert in_russian.startswith("Видео лучшего момента ещё делается")
    assert host.post(f"{room_url}/video", json={"submissionId": anyas}).status_code in (404, 405), "nobody picks it"

    provider.gate.set()
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and host.get(room_url).json()["videosPending"]:
        time.sleep(0.05)
    assert host.post(f"{room_url}/finish").status_code == 200
    chat = guest.get(f"{base_url}/api/games/{game_id}").json()["chat"]
    said = next(m["text"] for m in chat if m["kind"] == "video")
    assert said == "The highlight video of Anya's winning picture from round 1 is ready. Watch it in this game's Gallery."
    russian = requests.get(f"{base_url}/api/games/{game_id}", cookies={"pp_lang": "ru"}).json()["chat"]
    assert next(m["text"] for m in russian if m["kind"] == "video").startswith("Видео по победной картинке игрока Anya")


def test_an_admin_deletes_one_picture_from_the_gallery(base_url, monkeypatch):
    provider = _Video()
    host, guest, room_url, game_id, anyas = _video_round(base_url, provider, monkeypatch)
    pictures_url = f"{base_url}/api/games/{game_id}/pictures"
    playing = host.delete(f"{pictures_url}/{anyas}")
    assert playing.status_code == 400 and "still being played" in playing.json()["detail"]
    provider.gate.set()
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and host.get(room_url).json()["videosPending"]:
        time.sleep(0.05)
    assert host.post(f"{room_url}/finish").status_code == 200
    game = host.get(f"{base_url}/api/games/{game_id}").json()
    round_one = game["rounds"][0]
    picture = next(sub for sub in round_one["submissions"] if sub["id"] == anyas)
    video_url = round_one["video"]["url"]
    assert round_one["video"]["submissionId"] == anyas, "the gallery says which picture the video was made from"
    assert host.get(base_url + picture["imageUrl"]).status_code == 200 and host.get(base_url + video_url).status_code == 200

    stranger = requests.delete(f"{pictures_url}/{anyas}", headers={"Host": "attacker.example"})
    assert stranger.status_code in (400, 403), "only an admin deletes from the gallery"
    assert host.delete(f"{pictures_url}/nothing-here").status_code == 404
    assert host.delete(f"{pictures_url}/{anyas}").status_code == 200
    after = host.get(f"{base_url}/api/games/{game_id}").json()["rounds"][0]
    assert [sub["id"] for sub in after["submissions"]] == [sub["id"] for sub in round_one["submissions"] if sub["id"] != anyas]
    assert after["video"] is None, "the highlight video of that picture goes with it"
    assert host.get(base_url + picture["imageUrl"]).status_code == 404
    assert host.get(base_url + video_url).status_code == 404
    assert len(after["votes"]) == len(round_one["votes"]), "the votes it got stay with the round"
    assert host.delete(f"{pictures_url}/{anyas}").status_code == 404, "it's gone"
    assert host.post(f"{room_url}/close").status_code == 200


def test_the_gallery_movies_are_every_games_winner_videos(base_url, monkeypatch):
    """The Gallery's Movies: every winner video that was made, newest first, with its round's topic, the winning
    picture it was made from (its poster) and who made that picture. A video still being made isn't one yet."""
    provider = _Video()
    host, guest, room_url, game_id, anyas = _video_round(base_url, provider, monkeypatch)

    def ours() -> list[dict]:
        return [m for m in guest.get(f"{base_url}/api/gallery/movies").json()["movies"] if m.get("gameId") == game_id]

    assert ours() == [], "a video still being made isn't in Movies yet"
    provider.gate.set()
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and host.get(room_url).json()["videosPending"]:
        time.sleep(0.05)
    [movie] = ours()
    assert (movie["round"], movie["topic"], movie["pictureId"]) == (1, "Robots on holiday", anyas)
    assert (movie["author"]["name"], movie["author"]["kind"]) == ("Anya", "human"), "whose winning picture it is"
    assert movie["prompt"] == "A robot on a beach" and movie["madeAt"]
    assert guest.get(base_url + movie["videoUrl"]).status_code == 200
    assert guest.get(base_url + movie["thumbUrl"]).status_code == 200, "the winning picture is its poster"
    listed = guest.get(f"{base_url}/api/gallery/movies").json()
    assert listed["total"] == len(listed["movies"]) >= 1
    made = [m["madeAt"] for m in listed["movies"]]
    assert made == sorted(made, reverse=True), "newest first"
    assert len(guest.get(f"{base_url}/api/gallery/movies?limit=1").json()["movies"]) == 1
    assert guest.get(f"{base_url}/api/gallery/movies?limit=lots").status_code == 400

    # An admin may delete one, like a picture: not while its game is being played, and its picture stays.
    movie_url = f"{base_url}/api/games/{game_id}/rounds/1/movie"
    assert not movie["canDelete"], "its game is still being played"
    assert guest.delete(movie_url).status_code == 400
    assert host.post(f"{room_url}/close").status_code == 200
    assert ours()[0]["canDelete"], "this computer is an admin"
    phone = device(base_url)
    theirs = next(m for m in requests.get(f"{base_url}/api/gallery/movies", headers=phone).json()["movies"] if m["id"] == movie["id"])
    assert not theirs["canDelete"] and requests.delete(movie_url, headers=phone).status_code == 403, "a phone isn't one"
    assert guest.delete(movie_url).status_code == 200
    assert ours() == [] and guest.get(base_url + movie["videoUrl"]).status_code == 404, "the file goes too"
    [round_one] = guest.get(f"{base_url}/api/games/{game_id}").json()["rounds"]
    assert round_one["video"] is None and anyas in [sub["id"] for sub in round_one["submissions"]]
    assert guest.get(base_url + movie["thumbUrl"]).status_code == 200, "the winning picture stays"
    assert guest.delete(movie_url).status_code == 404, "it's gone"


def test_a_movie_says_which_real_people_are_in_it(base_url):
    """Whoever shares a movie is reminded to ask the people in it: the real ones, not the AI players."""
    ctx = SERVED[base_url].state.ctx
    game_id = saved_game(ctx, [{"name": "Derek", "score": 1}, {"name": "Iris", "kind": "ai"}])
    picture = ctx.db.fetchone(
        "SELECT s.id, s.round_id FROM submissions s JOIN game_players p ON p.id = s.player_id "
        "WHERE p.game_id = ? AND p.name = 'Derek'", (game_id,))
    ctx.games.update_submission(picture["id"], people_refs=json.dumps(["Nora", "iris"]))
    ctx.games.update_round(picture["round_id"], video_status="ready", video_path="r1.mp4", video_submission_id=picture["id"])
    movies = requests.get(f"{base_url}/api/gallery/movies").json()["movies"]
    assert [movie["people"] for movie in movies if movie.get("gameId") == game_id] == [["Nora"]]
    ctx.games.delete_game(game_id)


def test_a_lounge_pictures_movie_is_among_the_gallery_movies(base_url, monkeypatch):
    """A picture made in the Lounge gets a movie when its maker asks for one, told first what it takes. Once it's made,
    the Gallery's Movies list it among the winner videos, with its picture as its poster and never whose it is."""
    ctx = SERVED[base_url].state.ctx
    provider = _Video()
    monkeypatch.setattr(ctx.providers, "video", lambda: provider)
    monkeypatch.setattr(ctx.providers, "video_ready", lambda: True)
    maker = device(base_url)
    pictures = f"{base_url}/api/lounge/pictures"
    created = requests.post(pictures, headers=maker, json={"prompt": "A fox in a tuxedo at the opera", "artMode": "default"})
    picture = wait_picture(base_url, maker, created.json()["lounge"]["pictures"][-1]["id"])
    assert picture["canMovie"] and picture["movieStatus"] == "" and picture["movieUrl"] == ""
    assert picture["movie"]["seconds"] == provider.seconds() and picture["movie"]["provider"] == "Google Gemini"
    assert picture["movie"]["cost"] > 0, "what it costs, asked before it's made"
    theirs = next(p for p in requests.get(pictures, headers=device(base_url)).json()["pictures"] if p["id"] == picture["id"])
    assert not theirs["canMovie"] and theirs["movie"] is None, "only its maker may ask for one"

    started = requests.post(f"{pictures}/{picture['id']}/movie", headers=maker, json={})
    assert started.status_code == 200 and started.json()["movieStatus"] == "generating" and not started.json()["canMovie"]
    assert all(m["id"] != picture["id"] for m in requests.get(f"{base_url}/api/gallery/movies").json()["movies"])
    provider.gate.set()
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and not wait_picture(base_url, maker, picture["id"])["movieUrl"]:
        time.sleep(0.05)
    done = wait_picture(base_url, maker, picture["id"])
    assert done["movieStatus"] == "ready" and requests.get(base_url + done["movieUrl"]).status_code == 200
    listed = requests.get(f"{base_url}/api/gallery/movies", headers=device(base_url)).json()
    [movie] = [m for m in listed["movies"] if m["id"] == picture["id"]]
    assert movie["source"] == "lounge" and movie["videoUrl"] == done["movieUrl"] and movie["madeAt"]
    assert movie["prompt"] == "A fox in a tuxedo at the opera" and movie["painter"] is None
    assert movie["thumbUrl"] == done["thumbUrl"], "its picture is its poster"
    assert not {"owner", "mine", "lounge"} & set(movie), "never whose it is"
    assert listed["total"] >= 1

    # Its maker may delete the movie and keep the picture, then have another one made.
    movie_url = f"{pictures}/{picture['id']}/movie"
    [mine] = [m for m in requests.get(f"{base_url}/api/gallery/movies", headers=maker).json()["movies"] if m["id"] == picture["id"]]
    assert done["canDeleteMovie"] and mine["canDelete"] and not movie["canDelete"], "its maker's to delete, nobody else's"
    assert requests.delete(movie_url, headers=device(base_url)).status_code == 403
    gone = requests.delete(movie_url, headers=maker).json()
    assert (gone["movieStatus"], gone["movieUrl"], gone["canDeleteMovie"], gone["canMovie"]) == ("", "", False, True)
    assert gone["mine"] and requests.get(base_url + done["movieUrl"]).status_code == 404, "the file goes too"
    assert all(m["id"] != picture["id"] for m in requests.get(f"{base_url}/api/gallery/movies").json()["movies"])
    assert requests.delete(movie_url, headers=maker).status_code == 400, "no movie left to delete"
    assert requests.post(movie_url, headers=maker, json={}).status_code == 200
    while time.monotonic() < deadline and not wait_picture(base_url, maker, picture["id"])["movieUrl"]:
        time.sleep(0.05)
    done = wait_picture(base_url, maker, picture["id"])
    assert done["movieUrl"], "another one"

    assert requests.delete(f"{pictures}/{picture['id']}", headers=maker).status_code == 200
    assert requests.get(base_url + done["movieUrl"]).status_code == 404, "deleting the picture deletes its movie"
    assert all(m["id"] != picture["id"] for m in requests.get(f"{base_url}/api/gallery/movies").json()["movies"])
    assert requests.delete(f"{base_url}/api/lounge", headers=maker).status_code == 200


def test_every_picture_plays_its_music_in_the_game_and_the_gallery(base_url):
    """With music on, the ballot gets the round's music once all of it is in, the results and the Gallery play it, and
    deleting a picture deletes its music."""
    host, guest, third = requests.Session(), requests.Session(), requests.Session()
    room = host.post(f"{base_url}/api/rooms", json={"name": "Dana"}).json()
    room_url = f"{base_url}/api/rooms/{room['code']}"
    guest.post(f"{room_url}/join", json={"name": "Anya"})
    third.post(f"{room_url}/join", json={"name": "Sam"})
    assert host.patch(f"{room_url}/options", json={"rounds": 1, "music": True}).json()["options"]["music"] is True
    assert host.post(f"{room_url}/start").status_code == 200
    wait_phase(host, room_url, "ready")
    host.post(f"{room_url}/round", json={"artMode": "choice"})
    assert host.post(f"{room_url}/topic", json={"topic": "Robots on holiday"}).status_code == 200
    wait_phase(host, room_url, "drawing")
    for session in (host, guest, third):
        assert session.post(f"{room_url}/draw", json={"prompt": "A robot on a beach"}).status_code == 200
    wait_phase(host, room_url, "voting")
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and guest.get(room_url).json()["round"]["musicPending"]:
        time.sleep(0.05)
    ballot = guest.get(room_url).json()["round"]["ballot"]
    assert all(item["musicUrl"] for item in ballot), "the ballot has it once all of it is in"
    played = guest.get(base_url + ballot[0]["musicUrl"])
    assert played.status_code == 200 and played.headers["content-type"].startswith("audio/")

    # The host's Play all with music: every player's screen follows it.
    refused = guest.post(f"{room_url}/playback", json={"op": "start", "page": "guest-page"})
    assert refused.status_code == 400 and refused.json()["detail"] == "Only the host can do that."
    started = host.post(f"{room_url}/playback", json={"op": "start", "page": "host-page"}).json()["round"]["playback"]
    assert started["index"] == 0 and started["conductor"] == "host-page"
    host.post(f"{room_url}/playback", json={"op": "next", "page": "host-page", "playbackId": started["id"], "index": 0})
    show = guest.get(room_url).json()["round"]["playback"]
    assert show["index"] == 1 and show["id"] == started["id"] and "conductor" not in show
    assert host.post(f"{room_url}/playback", json={"op": "stop", "playbackId": started["id"]}).status_code == 200
    assert "playback" not in guest.get(room_url).json()["round"]

    assert host.post(f"{room_url}/close-voting").status_code == 200
    results = guest.get(room_url).json()["round"]["results"]["submissions"]
    assert all(sub["musicStatus"] == "ready" and sub["musicTitle"] for sub in results)
    assert host.post(f"{room_url}/finish").status_code == 200
    pictures = host.get(f"{base_url}/api/games/{room['gameId']}").json()["rounds"][0]["submissions"]
    assert {sub["musicUrl"] for sub in pictures} == {item["musicUrl"] for item in ballot}, "the Gallery plays it too"
    assert all(sub["musicTitle"] and sub["musicStatus"] == "ready" for sub in pictures)
    feels = {item["musicUrl"]: item["musicFeel"] for item in ballot}
    assert all(sub["musicFeel"] == feels[sub["musicUrl"]] and sub["musicFeel"]["tone"] for sub in pictures), (
        "and moves with it as it did in the game"
    )

    gone = pictures[0]
    assert host.delete(f"{base_url}/api/games/{room['gameId']}/pictures/{gone['id']}").status_code == 200
    assert host.get(base_url + gone["musicUrl"]).status_code == 404, "its music goes with it"
    assert host.post(f"{room_url}/close").status_code == 200


class _BlockedVideo:
    """A winner video provider whose every request is refused."""

    calls = 0

    def generate_video(self, request):
        _BlockedVideo.calls += 1
        raise ProviderError("Gemini video generation ended with status failed: blocked by moderation.")


def test_the_chat_and_the_gallery_say_a_highlight_video_failed(base_url, monkeypatch):
    monkeypatch.setattr(room_module, "VIDEO_RETRY_DELAY_SECONDS", 0)
    host, guest, room_url, game_id, anyas = _video_round(base_url, _BlockedVideo(), monkeypatch)
    deadline = time.monotonic() + 15
    video = {}
    while time.monotonic() < deadline and video.get("status") != "failed":
        video = host.get(room_url).json()["round"]["results"]["video"]
        time.sleep(0.05)
    assert video["status"] == "failed" and _BlockedVideo.calls == 2, "tried twice"
    said = next(m for m in guest.get(room_url).json()["chat"]["messages"] if m["kind"] == "video_failed")
    assert said["text"] == "The highlight video of Anya's winning picture from round 1 couldn't be made. The Gallery says why."
    assert said["picture"]["id"] == anyas
    game = host.get(f"{base_url}/api/games/{game_id}").json()
    assert game["rounds"][0]["video"]["status"] == "failed"
    assert game["rounds"][0]["video"]["error"] == "Gemini video generation ended with status failed: blocked by moderation."
    russian = requests.get(f"{base_url}/api/games/{game_id}", cookies={"pp_lang": "ru"}).json()["chat"]
    assert next(m["text"] for m in russian if m["kind"] == "video_failed").startswith("Не удалось сделать видео")
    assert host.post(f"{room_url}/finish").status_code == 200, "a failed video doesn't hold up the crowning"
    assert host.post(f"{room_url}/close").status_code == 200


def test_qr_code_endpoint(base_url):
    response = requests.get(f"{base_url}/api/qr.svg", params={"text": "http://192.168.1.2:8000/r/ABCD"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")


def test_art_styles_and_topics(base_url):
    themes = requests.get(f"{base_url}/api/art-styles").json()["themes"]
    assert len(themes) >= 5
    assert themes[-1]["id"] == "custom", "custom styles come last, in their own group"
    shipped = [style for theme in themes[:-1] for style in theme["styles"]]
    assert len(shipped) == 85
    for style in shipped:
        if style["example"] is None:
            assert style["exampleUrl"] == "", "a style whose picture isn't painted yet (NO_EXAMPLE_YET) shows none"
            continue
        assert style["exampleUrl"] == f"/api/art-styles/example/{style['id']}"
        example = requests.head(base_url + style["exampleUrl"])
        assert example.status_code == 200 and example.headers["content-type"].startswith("image/"), style["id"]
    assert requests.get(f"{base_url}/api/art-styles/example/missing-style").status_code == 404
    russian = requests.get(f"{base_url}/api/art-styles", cookies={"pp_lang": "ru"}).json()["themes"]
    maya = next(style for theme in russian for style in theme["styles"] if style["id"] == "maya-art")
    assert maya["name"] == "Искусство майя" and "maya art" in maya["search"], "translated, and found in English"
    decks = requests.get(f"{base_url}/api/topics").json()["decks"]
    starters = [deck for deck in decks if deck["starter"]]
    assert [(deck["id"], deck["language"], deck["name"]) for deck in starters] == [
        ("starter:en", "en", "Starter deck"), ("starter:de", "de", "Starter deck"), ("starter:es", "es", "Starter deck"),
        ("starter:fr", "fr", "Starter deck"), ("starter:ru", "ru", "Starter deck"), ("starter:zh", "zh", "Starter deck"),
    ]
    for starter in starters:
        assert starter["count"] == len(starter["topics"]) >= 190
        assert not any(" ? " in f" {text} " for text in starter["topics"]), "the starter topics have no blanks"
    russian = requests.get(f"{base_url}/api/topics", cookies={"pp_lang": "ru"}).json()["decks"]
    assert {deck["name"] for deck in russian if deck["starter"]} == {"Стартовая колода"}


def test_custom_art_styles_over_http(base_url):
    session = requests.Session()
    created = session.post(f"{base_url}/api/art-styles", json={"name": "Velvet glitch", "description": "90s VHS"})
    assert created.status_code == 201, created.text
    style = created.json()
    assert style["id"].startswith("custom-") and style["notes"] == "90s VHS"
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        themes = session.get(f"{base_url}/api/art-styles").json()["themes"]
        custom = next(s for s in themes[-1]["styles"] if s["id"] == style["id"])
        if custom["status"] == "ready":
            break
        time.sleep(0.05)
    assert custom["status"] == "ready" and custom["usable"] and custom["example"]["imageUrl"]
    assert session.get(base_url + custom["example"]["thumbUrl"]).status_code == 200

    again = session.post(f"{base_url}/api/art-styles", json={"name": "velvet GLITCH"})
    assert again.status_code == 400 and "already a style" in again.json()["detail"]
    assert session.post(f"{base_url}/api/art-styles", json={"name": " "}).status_code == 400
    prompt = session.get(f"{base_url}/api/art-styles/{style['id']}/prompt").json()["prompt"]
    assert prompt.startswith("Most Important Aspects of This Art"), "See the prompt shows what the image model gets"
    lego = session.get(f"{base_url}/api/art-styles/lego/prompt").json()["prompt"]
    assert "LEGO" in lego
    assert session.get(f"{base_url}/api/art-styles/no-such-style/prompt").status_code == 404
    assert session.get(f"{base_url}/api/art-styles").json()["photorealisticPrompt"] == "ART STYLE: Photorealistic"
    shipped = session.delete(f"{base_url}/api/art-styles/lego")
    assert shipped.status_code == 400 and "come with the game" in shipped.json()["detail"]
    assert session.post(f"{base_url}/api/art-styles/{style['id']}/example").status_code == 200
    assert session.delete(f"{base_url}/api/art-styles/{style['id']}").status_code == 200
    themes = session.get(f"{base_url}/api/art-styles").json()["themes"]
    assert all(s["id"] != style["id"] for s in themes[-1]["styles"])
    assert session.post(f"{base_url}/api/art-styles/{style['id']}/retry").status_code == 400


def device(base_url: str) -> dict[str, str]:
    """Headers for a browser on another device: its own session, and a Host that isn't this computer, so it
    isn't an admin. (The cookie is sent by hand: requests files cookies under the Host header.)"""
    token = requests.get(f"{base_url}/api/bootstrap").cookies["pp_session"]
    return {"Host": "studio.example", "Cookie": f"pp_session={token}"}


def wait_picture(url: str, headers: dict[str, str], picture_id: str, timeout: float = 20) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        pictures = requests.get(f"{url}/api/lounge", headers=headers).json()["lounge"]["pictures"]
        picture = next((p for p in pictures if p["id"] == picture_id), None)
        if picture and picture["status"] in ("ready", "error"):
            return picture
        time.sleep(0.05)
    raise AssertionError("the Lounge picture was never painted")


def test_the_lounge_page_says_it_is_open(base_url):
    """The Lounge page's live connection says it's the Lounge: its characters only talk on their own while one is open
    (LoungeService.watch). Other pages of the same browser don't count."""
    from pictureplayoff.web.common import session_hash

    ctx = SERVED[base_url].state.ctx
    headers = device(base_url)
    owner = session_hash(headers["Cookie"].split("=", 1)[1])

    def watching() -> int:
        return ctx.lounge._watching.get(owner, 0)

    with requests.get(f"{base_url}/api/events", headers=headers, stream=True, timeout=30) as other_page:
        assert next(other_page.iter_lines(decode_unicode=True)).startswith("retry:")
        assert watching() == 0, "another page isn't the Lounge"
        with requests.get(f"{base_url}/api/events?lounge=1", headers=headers, stream=True, timeout=30) as lounge_page:
            assert next(lounge_page.iter_lines(decode_unicode=True)).startswith("retry:")
            assert watching() == 1
        deadline = time.monotonic() + 10
        while watching():
            assert time.monotonic() < deadline, "the server never noticed the Lounge page closing"
            time.sleep(0.05)


def test_lounge_pictures_over_http(base_url):
    """Anyone can create pictures in the Lounge; each belongs to the browser that made it. Other devices see it in the
    Gallery once it's painted and can't change it, unless they are the computer running PicturePlayoff."""
    maker, other = device(base_url), device(base_url)
    pictures = f"{base_url}/api/lounge/pictures"
    pat = requests.post(
        f"{base_url}/api/people", data={"name": "Studio Pat", "description": ""}, files={"front": ("f.jpg", photo(), "image/jpeg")}
    ).json()
    created = requests.post(
        pictures, headers=maker,
        json={"prompt": "Studio Pat flying a LEGO kite", "people": ["studio pat"], "artMode": "theme", "artStyleId": "lego"},
    )
    assert created.status_code == 201, created.text
    picture = created.json()["lounge"]["pictures"][-1]
    assert picture["people"] == ["Studio Pat"] and picture["art"]["name"] == "LEGO" and picture["mine"]
    painted = wait_picture(base_url, maker, picture["id"])
    assert painted["status"] == "ready" and requests.get(base_url + painted["displayUrl"]).status_code == 200

    seen = requests.get(pictures, headers=other).json()
    theirs = next(p for p in seen["pictures"] if p["id"] == picture["id"])
    assert not theirs["mine"] and not theirs["canDelete"] and theirs["prompt"] == "Studio Pat flying a LEGO kite"
    assert requests.get(pictures, params={"mine": 1}, headers=other).json()["total"] == 0
    assert requests.get(f"{base_url}/api/lounge", headers=other).json()["lounge"] is None, "nor its conversation"
    refused = requests.delete(f"{pictures}/{picture['id']}", headers=other)
    assert refused.status_code == 403 and "another device" in refused.json()["detail"]
    assert requests.post(f"{pictures}/{picture['id']}/retry", headers=other).status_code == 403
    assert requests.post(f"{pictures}/{picture['id']}/music", headers=other, json={}).status_code == 403
    russian = requests.delete(f"{pictures}/{picture['id']}", headers={**other, "Cookie": other["Cookie"] + "; pp_lang=ru"})
    assert russian.json()["detail"].startswith("Эта картинка создана на другом устройстве")
    here = requests.get(pictures).json()["pictures"]
    assert next(p for p in here if p["id"] == picture["id"])["canDelete"], "the computer running it can delete any"

    empty = requests.post(pictures, json={"prompt": " ", "artMode": "default"}, headers=maker)
    assert empty.status_code == 400 and empty.json()["detail"] == "Describe your picture first."
    unknown = requests.post(pictures, json={"prompt": "A cat", "artMode": "theme", "artStyleId": "nope"}, headers=maker)
    assert unknown.status_code == 400
    assert requests.get(pictures, params={"limit": "many"}).status_code == 400

    music = requests.post(f"{pictures}/{picture['id']}/music", headers=maker, json={})
    assert music.status_code == 200 and music.json()["musicStatus"] == "composing", music.text
    assert requests.post(f"{pictures}/{picture['id']}/movie", headers=other, json={}).status_code == 403
    no_key = requests.post(f"{pictures}/{picture['id']}/movie", headers=maker, json={})
    assert no_key.status_code == 400, "the demo makes no movies"
    assert no_key.json()["detail"] == "Google Gemini makes the movies, but its API key isn't saved in Settings."
    assert requests.delete(f"{pictures}/{picture['id']}", headers=maker).status_code == 200, "its maker may delete it"
    assert all(p["id"] != picture["id"] for p in requests.get(pictures, headers=other).json()["pictures"])
    assert requests.delete(f"{pictures}/{picture['id']}", headers=maker).status_code == 400, "it's gone"
    assert requests.get(base_url + painted["imageUrl"]).status_code == 404, "and so are its files"
    assert requests.delete(f"{base_url}/api/lounge", headers=maker).status_code == 200
    requests.delete(f"{base_url}/api/people/{pat['id']}")


def test_a_characters_memory_can_be_reset_over_http(base_url):
    """Reset memory, on the AI characters page: the character forgets every game it played so far."""
    character = requests.post(f"{base_url}/api/characters", json={"name": "Forgetful Fred"}).json()
    try:
        assert character["memory"] == {"games": 0, "champion": 0, "diary": [], "writing": False}
        reset = requests.delete(f"{base_url}/api/characters/{character['id']}/memory")
        assert reset.status_code == 200
        assert reset.json()["id"] == character["id"] and reset.json()["memory"]["games"] == 0
        missing = requests.delete(f"{base_url}/api/characters/nobody/memory")
        assert missing.status_code == 400 and missing.json()["detail"] == "That AI character no longer exists."
    finally:
        requests.delete(f"{base_url}/api/characters/{character['id']}")


def test_the_lounge_has_its_own_chattiness_and_characters_have_none(base_url):
    """How much the characters talk: one setting for everyone in the Lounge (Quiet, Normal or Chatty), as in a game. An
    AI character has none of its own any more."""
    me = device(base_url)
    url = f"{base_url}/api/lounge"
    started = requests.patch(url, headers=me, json={"name": "Derek"}).json()["lounge"]
    assert started["options"]["chattiness"] == "normal"
    assert requests.patch(url, headers=me, json={"chattiness": "quiet"}).json()["lounge"]["options"]["chattiness"] == "quiet"
    assert requests.patch(url, headers=me, json={"music": False}).json()["lounge"]["options"]["chattiness"] == "quiet"
    wrong = requests.patch(url, headers=me, json={"chattiness": "loud"})
    assert wrong.status_code == 400 and wrong.json()["detail"] == "Pick Quiet, Normal or Chatty."
    assert requests.get(url, headers=me).json()["lounge"]["options"]["chattiness"] == "quiet"
    assert requests.delete(url, headers=me).status_code == 200
    again = requests.patch(url, headers=me, json={"name": "Derek"}).json()["lounge"]
    assert again["options"]["chattiness"] == "quiet", "the next conversation starts with it"
    assert requests.delete(url, headers=me).status_code == 200

    character = requests.post(f"{base_url}/api/characters", json={"name": "Chatty Cathy"}).json()
    try:
        assert "chattiness" not in character
        gone = requests.put(f"{base_url}/api/characters/{character['id']}/chattiness", json={"chattiness": "chatty"})
        assert gone.status_code in (404, 405)
    finally:
        requests.delete(f"{base_url}/api/characters/{character['id']}")


def _character_when_ready(base_url: str, character_id: str) -> dict:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        found = next(c for c in requests.get(f"{base_url}/api/characters").json()["characters"] if c["id"] == character_id)
        if found["status"] == "ready" and not found["busy"]:
            return found
        time.sleep(0.05)
    raise AssertionError("the character never got ready")


def test_a_character_is_summed_up_in_one_sentence_over_http(base_url):
    """With its personality, AI sums a new character up in one sentence, for the lists of characters; a change asked of
    AI sums it up anew."""
    character = requests.post(f"{base_url}/api/characters", json={"name": "Grandma Olga"}).json()
    url = f"{base_url}/api/characters/{character['id']}"
    try:
        assert character["summary"] == "", "not written yet"
        ready = _character_when_ready(base_url, character["id"])
        summary = ready["summary"]
        assert summary.startswith("A ") and summary.endswith(".") and "Grandma Olga" not in summary, (
            "one sentence about them, and their name shows above it"
        )
        assert requests.post(f"{url}/edit", json={"change": "Much grumpier", "portrait": False}).status_code == 200
        assert _character_when_ready(base_url, character["id"])["summary"], "written again for the changed character"
    finally:
        requests.delete(url)


def test_ai_changes_a_character_and_a_recording_gives_it_a_voice_over_http(base_url):
    character = requests.post(f"{base_url}/api/characters", json={"name": "Stalin"}).json()
    url = f"{base_url}/api/characters/{character['id']}"
    try:
        before = _character_when_ready(base_url, character["id"])
        assert requests.post(f"{url}/edit", json={"change": ""}).status_code in (400, 422)
        edited = requests.post(f"{url}/edit", json={"change": "A lot more menacing", "portrait": False})
        assert edited.status_code == 200 and edited.json()["status"] in ("queued", "generating")
        after = _character_when_ready(base_url, character["id"])
        assert "A lot more menacing" in after["background"] and after["portraitUrl"] == before["portraitUrl"]

        assert requests.post(f"{url}/recording").status_code == 400, "no file"
        bad = requests.post(f"{url}/recording", files={"recording": ("notes.txt", b"hello", "text/plain")})
        assert bad.status_code == 400 and "MP3, WAV" in bad.json()["detail"]
        cloned = requests.post(f"{url}/recording", files={"recording": ("grandpa.m4a", b"a recording", "audio/mp4")})
        assert cloned.status_code == 200 and cloned.json()["url"].endswith(".wav"), "the demo's murmur, in the new voice"
        voice = _character_when_ready(base_url, character["id"])["voice"]
        assert voice["cloned"] is True and voice["ready"] is True
        removed = requests.delete(f"{url}/recording").json()["voice"]
        assert removed["cloned"] is False and removed["ready"] is False, "the next voice is designed"
    finally:
        requests.delete(url)


def test_a_full_voice_account_asks_which_voice_goes_over_http(base_url, monkeypatch):
    """With the voice account full, Create voice and Start the game answer 409 with what the browser needs to ask
    which voices may go (never one of a character in an open game); deleting one makes room, and the host may also
    start without the voices there's no room for."""
    ctx = SERVED[base_url].state.ctx
    made = [requests.post(f"{base_url}/api/characters", json={"name": name}).json() for name in ("Iris", "Mira", "Holmes")]
    iris, mira, holmes = (_character_when_ready(base_url, character["id"]) for character in made)
    assert requests.post(f"{base_url}/api/characters/{iris['id']}/voice-sample", json={}).status_code == 200
    voiced = lambda: sum(1 for c in ctx.characters.list() if c["voice"]["ready"])  # noqa: E731
    monkeypatch.setattr(ctx.providers.voice(), "voice_slots", lambda: (voiced(), 1))  # a plan that keeps one voice
    try:
        full = requests.post(f"{base_url}/api/characters/{mira['id']}/voice-sample", json={})
        assert full.status_code == 409
        assert full.json()["detail"] == "Your ElevenLabs account is full: it has no room for Mira's voice. Pick a voice to delete."
        room = full.json()["voiceRoom"]
        assert room["waiting"] == ["Mira"] and room["needed"] == 1 and (room["used"], room["limit"]) == (1, 1)
        assert [choice["name"] for choice in room["choices"]] == ["Iris"] and room["plansUrl"].startswith("https://")
        assert requests.delete(f"{base_url}/api/characters/{iris['id']}/voice").json() == {"freed": True}
        assert requests.post(f"{base_url}/api/characters/{mira['id']}/voice-sample", json={}).status_code == 200

        host = requests.Session()
        code = host.post(f"{base_url}/api/rooms", json={"name": "Derek"}).json()["code"]
        room_url = f"{base_url}/api/rooms/{code}"
        for character in (mira, holmes):
            assert host.post(f"{room_url}/ai", json={"characterId": character["id"]}).status_code == 200
        assert host.patch(f"{room_url}/options", json={"voices": True}).status_code == 200
        refused = host.post(f"{room_url}/start", json={})
        assert refused.status_code == 409 and refused.json()["voiceRoom"]["waiting"] == ["Holmes"]
        assert refused.json()["voiceRoom"]["choices"] == [], "Mira is in this game, so her voice stays"
        kept = requests.delete(f"{base_url}/api/characters/{mira['id']}/voice")
        assert kept.status_code == 400 and "is in a game right now" in kept.json()["detail"]
        assert host.post(f"{room_url}/start", json={"voiceCheck": False}).status_code == 200
        view = wait_phase(host, room_url, "ready")
        notes = {p["name"]: p.get("prepNote") for p in view["players"] if p["kind"] == "ai"}
        assert notes["Holmes"] == "Voice unavailable this game.", notes
        assert host.post(f"{room_url}/close").status_code == 200
    finally:
        for character in made:
            requests.delete(f"{base_url}/api/characters/{character['id']}")


def test_a_conversation_in_the_lounge_over_http(base_url):
    """Each browser has its own conversation in the Lounge: nobody else sees it, and it's gone once it ends."""
    host, other = device(base_url), device(base_url)
    lounge_url = f"{base_url}/api/lounge"
    character = requests.post(f"{base_url}/api/characters", json={"name": "Chatty Pat"}).json()

    def status() -> str:
        listed = requests.get(f"{base_url}/api/characters").json()["characters"]
        return next(c["status"] for c in listed if c["id"] == character["id"])

    deadline = time.monotonic() + 20
    while status() != "ready":
        assert time.monotonic() < deadline, "the character was never created"
        time.sleep(0.05)
    limits = requests.get(f"{base_url}/api/bootstrap").json()["limits"]
    assert limits["maxGuests"] == 6 and limits["maxLanguage"] == 40, "the Lounge knows both"

    nobody = requests.post(f"{lounge_url}/guests", headers=host, json={"name": "Derek", "characterIds": []})
    assert nobody.status_code == 400 and nobody.json()["detail"] == "Pick at least one AI character to invite."
    in_russian = {**host, "Cookie": host["Cookie"] + "; pp_lang=ru"}
    unnamed = requests.post(f"{lounge_url}/guests", headers=in_russian, json={"name": " ", "characterIds": [character["id"]]})
    assert unnamed.json()["detail"] == "Сначала введите имя."
    started = requests.post(f"{lounge_url}/guests", headers=host, json={"name": "Derek", "characterIds": [character["id"]], "aiLanguage": ""})
    assert started.status_code == 201, started.text
    lounge = started.json()["lounge"]
    assert [g["name"] for g in lounge["guests"]] == ["Chatty Pat"] and lounge["me"]["name"] == "Derek"
    assert requests.get(lounge_url, headers=other).json()["lounge"] is None, "another device never sees it"

    def wait_messages(count: int) -> dict:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            view = requests.get(lounge_url, headers=host).json()["lounge"]
            if len(view["messages"]) >= count and view["responderId"] is None:
                return view
            time.sleep(0.05)
        raise AssertionError(f"the conversation never reached {count} messages")

    assert wait_messages(1)["messages"][0]["kind"] == "hello"
    said = requests.post(f"{lounge_url}/chat", headers=host, json={"text": "Lovely to see you!"})
    assert said.status_code == 200 and said.json()["lounge"]["messages"][-1]["text"] == "Lovely to see you!"
    assert wait_messages(3)["messages"][-1]["authorName"] == "Chatty Pat"
    assert requests.post(f"{lounge_url}/chat", headers=other, json={"text": "Me too?"}).status_code == 400

    options = requests.patch(lounge_url, headers=host, json={"music": True, "aiLanguage": "French"})
    assert options.status_code == 200 and options.json()["lounge"]["options"]["music"] is True
    assert options.json()["lounge"]["language"] == "French"
    line = wait_messages(3)["messages"][-1]
    unvoiced = requests.post(f"{lounge_url}/lines/{line['id']}/voice", headers=host, json={})
    assert unvoiced.status_code == 400, "voices are off"
    home = requests.delete(f"{lounge_url}/guests/{character['id']}", headers=host)
    assert home.status_code == 200 and home.json()["lounge"]["guests"][0]["here"] is False

    assert requests.delete(lounge_url, headers=host).status_code == 200
    assert requests.get(lounge_url, headers=host).json()["lounge"] is None
    gone = requests.post(f"{lounge_url}/chat", headers=host, json={"text": "Hello?"})
    assert gone.status_code == 400 and gone.json()["detail"] == "This conversation has ended. Start a new one."
    requests.delete(f"{base_url}/api/characters/{character['id']}")


def test_an_art_style_created_in_the_lounge_over_http(base_url):
    """An art style created in the Lounge starts the browser's conversation, with a line about it there only, and goes
    into the style library for everyone, like one made on the Art page."""
    host, other = device(base_url), device(base_url)
    lounge_url = f"{base_url}/api/lounge"
    body = {"name": "Lounge noir", "description": "rainy nights", "myName": "Derek", "aiLanguage": ""}
    created = requests.post(f"{lounge_url}/styles", headers=host, json=body)
    assert created.status_code == 201, created.text
    style, lounge = created.json()["style"], created.json()["lounge"]
    assert style["name"] == "Lounge noir" and style["custom"] and lounge["me"]["name"] == "Derek"
    line = lounge["messages"][-1]
    assert line["kind"] == "style" and line["styleId"] == style["id"] and line["style"]["id"] == style["id"]
    assert requests.get(lounge_url, headers=other).json()["lounge"] is None, "another device never sees the conversation"
    again = requests.post(f"{lounge_url}/styles", headers=other, json={**body, "name": "lounge NOIR"})
    assert again.status_code == 400 and again.json()["detail"] == "There is already a style called lounge NOIR."
    assert requests.post(f"{lounge_url}/styles", headers=other, json={"name": ""}).status_code == 400

    deadline = time.monotonic() + 20
    while requests.get(lounge_url, headers=host).json()["lounge"]["messages"][-1]["style"]["status"] != "ready":
        assert time.monotonic() < deadline, "the style was never made"
        time.sleep(0.05)
    themes = requests.get(f"{base_url}/api/art-styles", headers=other).json()["themes"]
    custom = next(theme for theme in themes if theme["id"] == "custom")
    assert any(item["id"] == style["id"] and item["usable"] for item in custom["styles"]), "in everyone's style library"

    assert requests.delete(f"{base_url}/api/art-styles/{style['id']}").status_code == 200
    assert not [m for m in requests.get(lounge_url, headers=host).json()["lounge"]["messages"] if m["kind"] == "style"]
    assert requests.delete(lounge_url, headers=host).status_code == 200

def test_topic_decks(base_url):
    session = requests.Session()
    created = session.post(f"{base_url}/api/topic-decks", json={"name": "Office party", "topics": ["Karaoke", " karaoke ", ""]})
    assert created.status_code == 201, created.text
    deck = created.json()
    assert deck["topics"] == ["Karaoke"], "blank lines and repeats are dropped"
    assert session.post(f"{base_url}/api/topic-decks", json={"name": "office PARTY"}).status_code == 400, "names are unique"

    url = f"{base_url}/api/topic-decks/{deck['id']}"
    saved = session.put(url, json={"name": "Office night", "topics": ["Karaoke", "Chair races"]}).json()
    assert saved["name"] == "Office night" and saved["count"] == 2
    listed = session.get(f"{base_url}/api/topics").json()["decks"]
    assert any(d["id"] == deck["id"] and d["topics"] == ["Karaoke", "Chair races"] for d in listed)

    foreign = {"Host": "attacker.example"}
    assert session.put(url, json={"name": "Hacked"}, headers=foreign).status_code == 403, "editing decks is admin-only"
    assert session.delete(url, headers=foreign).status_code == 403
    assert session.delete(url).status_code == 200
    assert all(d["id"] != deck["id"] for d in session.get(f"{base_url}/api/topics").json()["decks"])

    starter = f"{base_url}/api/topic-decks/starter:en"
    for refused in (session.put(starter, json={"name": "Mine", "topics": ["Karaoke"]}), session.delete(starter)):
        assert refused.status_code == 400 and "Starter decks come with the game" in refused.json()["detail"]
    in_russian = session.delete(starter, cookies={"pp_lang": "ru"}).json()["detail"]
    assert in_russian.startswith("Стартовые колоды"), "refused in the screen's language"
    taken = session.post(f"{base_url}/api/topic-decks", json={"name": "Стартовая колода", "topics": ["Karaoke"]})
    assert taken.status_code == 400, "no deck of someone's own takes the Starter decks' name, in any language"


def test_ai_writes_topics_for_a_new_deck(base_url):
    session = requests.Session()
    ideas = f"{base_url}/api/topic-ideas"
    written = session.post(ideas, json={"about": "Sci-fi adventures", "name": "Space", "language": "English"})
    assert written.status_code == 200, written.text
    topics = written.json()["topics"]
    assert len(topics) == 50 and len({topic.lower() for topic in topics}) == 50
    more = session.post(ideas, json={"about": "Sci-fi adventures", "name": "Space", "topics": topics}).json()["topics"]
    assert more and not set(more) & set(topics), "the deck's topics aren't written again"
    assert not any(deck["name"] == "Space" for deck in session.get(f"{base_url}/api/topics").json()["decks"]), (
        "nothing is saved until the deck is"
    )
    empty = session.post(ideas, json={"about": " ", "name": ""}, cookies={"pp_lang": "ru"})
    assert empty.status_code == 400 and empty.json()["detail"] == "Напишите, о чём должны быть темы."
    foreign = session.post(ideas, json={"about": "Pirates"}, headers={"Host": "attacker.example"})
    assert foreign.status_code == 403, "writing topics is admin-only, like editing decks"


def test_a_new_game_draws_topics_from_the_starter_deck_in_its_hosts_language(base_url):
    english, russian = requests.Session(), requests.Session()
    russian.cookies.set("pp_lang", "ru")
    room = russian.post(f"{base_url}/api/rooms", json={"name": "Аня", "aiLanguage": "Russian"}).json()
    assert room["options"]["topicDecks"] == ["starter:ru"]
    room_url = f"{base_url}/api/rooms/{room['code']}"
    changed = russian.patch(f"{room_url}/options", json={"topicDecks": ["starter:en", "starter:ru"]})
    assert changed.json()["options"]["topicDecks"] == ["starter:en", "starter:ru"], "the English deck too, if they like"
    refused = russian.patch(f"{room_url}/options", json={"topicDecks": []})
    assert refused.status_code == 400 and refused.json()["detail"] == "Оставьте хотя бы одну колоду для «Случайной темы»."
    assert russian.post(f"{room_url}/close").status_code == 200
    room = english.post(f"{base_url}/api/rooms", json={"name": "Sam"}).json()
    assert room["options"]["topicDecks"] == ["starter:en"]
    assert english.post(f"{base_url}/api/rooms/{room['code']}/close").status_code == 200


def test_hosts_can_deselect_one_deck_from_a_large_custom_library(base_url):
    topics = SERVED[base_url].state.ctx.topics
    custom = [topics.create_deck(f"Custom deck {n}", [f"Topic {n}"])["id"] for n in range(51)]
    try:
        host = requests.Session()
        room = host.post(f"{base_url}/api/rooms", json={"name": "Sam"}).json()
        assert room["options"]["topicDecks"] == ["starter:en", *custom]
        url = f"{base_url}/api/rooms/{room['code']}"
        chosen = ["starter:en", *custom[1:]]
        response = host.patch(f"{url}/options", json={"topicDecks": chosen})
        assert response.json()["options"]["topicDecks"] == chosen
        assert host.get(url).json()["options"]["topicDecks"] == chosen
        assert host.post(f"{url}/close").status_code == 200
    finally:
        for deck_id in custom:
            topics.delete_deck(deck_id)


def test_people_tags(base_url):
    session = requests.Session()
    created = session.post(
        f"{base_url}/api/people",
        data={"name": "Tagged", "description": "", "tags": json.dumps(["Smith family", " smith  family", "Office"])},
        files={"front": ("front.jpg", photo(), "image/jpeg")},
    ).json()
    assert created["tags"] == ["Smith family", "Office"]
    assert "Smith family" in session.get(f"{base_url}/api/people").json()["tags"]
    url = f"{base_url}/api/people/{created['id']}"
    kept = session.post(url, data={"name": "Tagged", "description": "new"}).json()
    assert kept["tags"] == ["Smith family", "Office"], "no tags field keeps the tags"
    changed = session.post(url, data={"name": "Tagged", "description": "", "tags": json.dumps([])}).json()
    assert changed["tags"] == []
    assert session.post(url, data={"name": "Tagged", "tags": "not json"}).status_code == 400
    assert session.delete(url).status_code == 200


def test_removing_a_people_tag(base_url):
    session = requests.Session()
    made = [
        session.post(
            f"{base_url}/api/people",
            data={"name": name, "description": "", "tags": json.dumps(tags)},
            files={"front": ("front.jpg", photo(), "image/jpeg")},
        ).json()
        for name, tags in (("Tag One", ["Book club", "Neighbors"]), ("Tag Two", ["book CLUB"]))
    ]
    removed = session.post(f"{base_url}/api/people/tags/remove", json={"tag": "book club"})
    assert removed.status_code == 200, removed.text
    assert removed.json()["changed"] == 2
    assert "Book club" not in removed.json()["tags"]
    people = {p["id"]: p for p in session.get(f"{base_url}/api/people").json()["people"]}
    assert [people[p["id"]]["tags"] for p in made] == [["Neighbors"], []], "the people stay"
    assert session.post(f"{base_url}/api/people/tags/remove", json={"tag": ""}).status_code == 400
    for person in made:
        session.delete(f"{base_url}/api/people/{person['id']}")


def test_key_test_needs_a_saved_key(base_url):
    url = f"{base_url}/api/settings/test/openai"
    assert requests.post(url, json={}).json() == {"ok": False, "message": "No OpenAI API key saved yet.", "problem": ""}
    assert requests.post(url, json={}, headers={"Host": "attacker.example"}).status_code == 403, "it may cost money"
    grok = requests.post(f"{base_url}/api/settings/test/xai", json={}).json()
    assert grok == {"ok": False, "message": "No xAI API key saved yet.", "problem": ""}
    assert requests.post(f"{base_url}/api/settings/test/nobody", json={}).status_code == 404


def test_unknown_room_is_a_clear_404(base_url):
    response = requests.get(f"{base_url}/api/rooms/ZZZZ")
    assert response.status_code == 404
    assert "detail" in response.json()


def test_server_messages_follow_the_language_cookie(base_url):
    """Each browser picks its own language (the pp_lang cookie); the server answers in it."""
    english, russian, unknown = requests.Session(), requests.Session(), requests.Session()
    russian.cookies.set("pp_lang", "ru")
    unknown.cookies.set("pp_lang", "xx")

    assert english.get(f"{base_url}/api/rooms/ZZZZ").json()["detail"] == "That game is not running anymore."
    assert russian.get(f"{base_url}/api/rooms/ZZZZ").json()["detail"] == "Эта игра уже не идёт."
    assert unknown.get(f"{base_url}/api/rooms/ZZZZ").json()["detail"] == "That game is not running anymore."

    # A message with values and a plural: the lobby's start blocker.
    room = russian.post(f"{base_url}/api/rooms", json={"name": "Аня"}).json()
    assert room["startBlocker"].startswith("Чтобы начать, нужно минимум 3 игрока. Добавьте ещё 2 игрока")
    assert room["startBlockerSettings"] is False
    view = english.get(f"{base_url}/api/rooms/{room['code']}").json()
    assert view["startBlocker"].startswith("You need at least 3 players to start. Add 2 more players")

    # A refused action, and a key test result.
    refused = russian.post(f"{base_url}/api/rooms/{room['code']}/round", json={})  # still in the lobby
    assert refused.status_code == 400
    assert refused.json()["detail"] == "Раунд уже идёт."
    test = russian.post(f"{base_url}/api/settings/test/openai", json={}).json()
    assert test == {"ok": False, "message": "API-ключ OpenAI ещё не сохранён.", "problem": ""}
    assert russian.post(f"{base_url}/api/rooms/{room['code']}/close").status_code == 200

    # The page itself, before the app starts.
    page = russian.get(f"{base_url}/").text
    assert '<html lang="ru">' in page and "Перейти к содержимому" in page and "{{t:" not in page
    assert '<html lang="en">' in english.get(f"{base_url}/").text

    # The translations are code: browsers check for a new copy every time.
    catalog = requests.get(f"{base_url}/static/locales/ru.json")
    assert catalog.status_code == 200 and catalog.headers["Cache-Control"] == "no-cache"
    assert catalog.json()["Common"]["Lobby"] == "Лобби"


def test_a_new_art_style_is_written_in_the_screens_language(base_url, monkeypatch):
    # AI writes a style after the answer, in the background: the language of the screen that asked (its pp_lang cookie)
    # goes along, so "Van Gogh" made on a French screen isn't written in English.
    asked: list[str] = []
    build = agents.build_art_style

    def written(text, name, notes="", language=""):
        asked.append(language)
        return build(text, name, notes, language)

    monkeypatch.setattr(agents, "build_art_style", written)
    made = requests.post(f"{base_url}/api/art-styles", json={"name": "Van Gogh"}, cookies={"pp_lang": "fr"})
    assert made.status_code == 201, made.text
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and not asked:
        time.sleep(0.05)
    assert asked == ["French"]
    assert requests.delete(f"{base_url}/api/art-styles/{made.json()['id']}").ok


def test_browsers_check_the_tours_pictures_each_time(base_url):
    # tools/tour.py paints a tour picture again under its old name: kept for a week, the old picture showed under the
    # new one's words and votes.
    picture = requests.get(f"{base_url}/static/tour/ru/kot-begemot.jpg")
    assert picture.status_code == 200 and picture.headers["Cache-Control"] == "no-cache"
    again = requests.get(f"{base_url}/static/tour/ru/kot-begemot.jpg", headers={"If-None-Match": picture.headers["ETag"]})
    assert again.status_code == 304, "an unchanged picture is a short answer"
    icon = requests.get(f"{base_url}/static/img/icon-192.png")
    assert icon.status_code == 200 and icon.headers["Cache-Control"] == "public, max-age=604800", "other pictures keep a week"


def test_a_new_game_and_its_time_limit_over_http(base_url):
    host, guest, third = requests.Session(), requests.Session(), requests.Session()
    room = host.post(f"{base_url}/api/rooms", json={"name": "Vera", "aiLanguage": " Russian "}).json()
    assert room["options"]["aiLanguage"] == "Russian", "a new game speaks the language of the host's screen"
    assert room["options"]["timer"] is False and room["options"]["timerMinutes"] == 3
    room_url = f"{base_url}/api/rooms/{room['code']}"
    assert host.patch(f"{room_url}/options", json={"timerMinutes": 1000}).status_code == 400, "three digits at most"
    options = host.patch(f"{room_url}/options", json={"rounds": 1, "timer": True, "timerMinutes": 999}).json()["options"]
    assert options["timer"] is True and options["timerMinutes"] == 999
    guest.post(f"{room_url}/join", json={"name": "Omar"})
    third.post(f"{room_url}/join", json={"name": "Kai"})
    assert guest.put(f"{room_url}/draft", json={"prompt": "Too early"}).status_code == 200, "ignored outside a timed round"

    assert host.post(f"{room_url}/start").status_code == 200
    wait_phase(host, room_url, "ready")
    host.post(f"{room_url}/round", json={})
    for session in (host, guest, third):
        if session.get(room_url).json()["me"]["isChooser"]:
            session.post(f"{room_url}/topic", json={"topic": "Space cats"})
    timer = wait_phase(guest, room_url, "drawing")["round"]["timer"]
    assert timer["seconds"] == 999 * 60 and timer["timeUp"] is False and timer["endsInMs"] > 0
    assert guest.put(f"{room_url}/draft", json={"prompt": "A cat astronaut", "people": []}).status_code == 200
    assert guest.get(room_url).json()["round"]["mine"]["draft"] == "A cat astronaut", "a reload keeps it"
    assert "A cat astronaut" not in host.get(room_url).text, "nobody else sees it"
    assert host.post(f"{room_url}/close").status_code == 200


def test_a_model_override_goes_back_to_the_default(base_url):
    session = requests.Session()
    saved = session.put(f"{base_url}/api/settings", json={"values": {"openai_text_model": "my-own-model"}}).json()
    entry = next(item for item in saved["items"] if item["key"] == "openai_text_model")
    assert entry["value"] == "my-own-model" and entry["source"] == "saved"
    reset = session.post(f"{base_url}/api/settings/reset/openai_text_model", json={}).json()
    entry = next(item for item in reset["items"] if item["key"] == "openai_text_model")
    assert entry["source"] == "default" and entry["value"] == entry["default"], "this version's default again"
    assert reset["canEdit"] is True and "providers" in reset


def test_ai_lines_are_read_aloud_over_http(base_url):
    """A line is read aloud when a device asks for it, the big screen too (it has no player), and served from media."""
    host = requests.Session()
    created = [requests.post(f"{base_url}/api/characters", json={"name": name}).json() for name in ("Vox", "Echo")]

    def ready() -> bool:
        listed = {c["id"]: c for c in requests.get(f"{base_url}/api/characters").json()["characters"]}
        return all(listed[c["id"]]["status"] == "ready" for c in created)

    deadline = time.monotonic() + 20
    while not ready():
        assert time.monotonic() < deadline, "the characters were never created"
        time.sleep(0.05)
    code = host.post(f"{base_url}/api/rooms", json={"name": "Derek"}).json()["code"]
    room_url = f"{base_url}/api/rooms/{code}"
    for character in created:
        assert host.post(f"{room_url}/ai", json={"characterId": character["id"]}).status_code == 200
    assert host.patch(f"{room_url}/options", json={"voices": True}).json()["options"]["voices"] is True
    assert host.post(f"{room_url}/start").status_code == 200
    wait_phase(host, room_url, "ready")

    deadline = time.monotonic() + 20
    while not (hello := next((m for m in host.get(room_url).json()["chat"]["messages"] if m["kind"] == "greeting"), None)):
        assert time.monotonic() < deadline, "nobody said hello"
        time.sleep(0.05)
    assert hello["voice"] is True and hello["audioUrl"] == ""
    screen = requests.post(f"{room_url}/chat/{hello['id']}/voice", json={})  # the big screen: no session
    assert screen.status_code == 200, screen.text
    clip = requests.get(f"{base_url}{screen.json()['url']}")
    assert clip.status_code == 200 and clip.headers["content-type"].startswith("audio/"), "the demo murmurs a WAV"
    assert host.post(f"{room_url}/chat/{hello['id']}/voice", json={}).json()["url"] == screen.json()["url"]

    assert host.post(f"{room_url}/chat", json={"text": "Hello, robots!"}).status_code == 200
    mine = next(m for m in host.get(room_url).json()["chat"]["messages"] if m["text"] == "Hello, robots!")
    refused = host.post(f"{room_url}/chat/{mine['id']}/voice", json={})
    assert refused.status_code == 400 and refused.json()["detail"] == "This message isn't read aloud."

    # Pause chat: a person in the game pauses the AI players' chat for everyone; someone who isn't playing can't.
    assert requests.post(f"{room_url}/chat/pause", json={"paused": True}).status_code == 403
    assert host.post(f"{room_url}/chat/pause", json={"paused": True}).status_code == 200
    view = host.get(room_url).json()
    assert view["chat"]["paused"] is True and view["chat"]["pausedBy"] == view["me"]["id"] and view["chat"]["canPause"]
    assert host.post(f"{room_url}/chat/pause", json={"paused": False}).status_code == 200
    assert host.get(room_url).json()["chat"]["paused"] is False
    assert host.post(f"{room_url}/close").status_code == 200
    for character in created:
        requests.delete(f"{base_url}/api/characters/{character['id']}")


def test_while_the_hosts_device_follows_the_game_ai_lines_wait_for_their_voices(base_url):
    """With the host's live updates open, an AI player's line goes to the host's device first: everyone else (and
    the Gallery) gets it once that device says its voice started."""
    host, guest = requests.Session(), requests.Session()
    created = [requests.post(f"{base_url}/api/characters", json={"name": name}).json() for name in ("Nova", "Pip")]
    deadline = time.monotonic() + 20
    while not all(c["status"] == "ready" for c in requests.get(f"{base_url}/api/characters").json()["characters"]
                  if c["id"] in {made["id"] for made in created}):
        assert time.monotonic() < deadline, "the characters were never created"
        time.sleep(0.05)
    code = host.post(f"{base_url}/api/rooms", json={"name": "Derek"}).json()["code"]
    room_url = f"{base_url}/api/rooms/{code}"
    assert guest.post(f"{room_url}/join", json={"name": "Anya"}).status_code == 200
    for character in created:
        assert host.post(f"{room_url}/ai", json={"characterId": character["id"]}).status_code == 200
    assert host.patch(f"{room_url}/options", json={"voices": True}).status_code == 200
    events = host.get(f"{base_url}/api/events?room={code}", stream=True, timeout=30)  # the host's device
    try:
        deadline = time.monotonic() + 10
        while guest.get(room_url).json().get("hostOffline", True):
            assert time.monotonic() < deadline, "the host's device never showed up"
            time.sleep(0.05)
        assert host.post(f"{room_url}/start").status_code == 200
        deadline = time.monotonic() + 20
        while not (hello := next((m for m in host.get(room_url).json()["chat"]["messages"] if m["kind"] == "greeting"), None)):
            assert time.monotonic() < deadline, "nobody said hello"
            time.sleep(0.05)
        assert hello["held"] is True and hello["voice"] is True

        def seen(session) -> set[str]:
            return {m["id"] for m in session.get(room_url).json()["chat"]["messages"]}

        game_id = host.get(room_url).json()["gameId"]
        archive = {m["id"] for m in requests.get(f"{base_url}/api/games/{game_id}").json()["chat"]}
        assert hello["id"] not in seen(guest) and hello["id"] not in archive, "nobody else has it yet"
        refused = guest.post(f"{room_url}/chat/{hello['id']}/shown", json={})
        assert refused.status_code == 400 and refused.json()["detail"] == "Only the host can do that."
        assert host.post(f"{room_url}/chat/{hello['id']}/shown", json={}).status_code == 200
        assert hello["id"] in seen(guest)
        assert hello["id"] in {m["id"] for m in requests.get(f"{base_url}/api/games/{game_id}").json()["chat"]}
    finally:
        events.close()
    assert host.post(f"{room_url}/close").status_code == 200
    for character in created:
        requests.delete(f"{base_url}/api/characters/{character['id']}")


# ------------------------------------------------------------- the setup page
def test_the_setup_page_checks_a_key_before_keeping_it(tmp_path_factory):
    """POST /api/setup/key: a key's shape says whose it is, a tiny real request checks it, and only then is it kept.
    A key its company doesn't know isn't kept; a key that works but can't pay for pictures yet is (paying is the next
    step). The company set up there writes and paints from then on. Its own server: keys stay out of the other tests."""
    from pictureplayoff.providers import KeyCheck
    from pictureplayoff.providers.base import ProviderError
    from pictureplayoff.providers.problems import sentence

    serving = _serve(tmp_path_factory.mktemp("setup-data"))
    url = next(serving)
    ctx = SERVED[url].state.ctx

    def fake_test(provider_id, key=None):
        for word, problem in (("WRONG", "wrong_key"), ("NOPAY", "no_payment")):
            if word in (key or ""):
                return KeyCheck(False, sentence(provider_id, problem), problem)
        return KeyCheck(True, "It works.")

    ctx.providers.test = fake_test
    try:
        def post(body):
            response = requests.post(f"{url}/api/setup/key", json=body)
            assert response.status_code == 200, response.text
            return response.json()

        wrong = post({"key": "AQ." + "WRONG" * 8})
        assert (wrong["saved"], wrong["problem"]) == (False, "wrong_key") and "didn't accept" in wrong["message"]
        assert not ctx.settings.has("google_api_key"), "a key its company doesn't know isn't kept"
        assert post({"key": "my-own-key-" + "x" * 30})["problem"] == "unknown_shape"
        assert post({"key": "sk-ant-api03-" + "x" * 30})["problem"] == "other_company"
        assert post({"key": "AQ.short"})["problem"] == "cut_short"

        nopay = post({"key": '  "AQ.' + "NOPAY" * 8 + '"\n'})
        assert (nopay["saved"], nopay["provider"], nopay["problem"]) == (True, "google", "no_payment")
        assert ctx.settings.get("google_api_key") == "AQ." + "NOPAY" * 8, "kept without what came with the copying"
        assert (ctx.settings.get("text_provider"), ctx.settings.get("image_provider")) == ("google", "google")
        checks = requests.get(f"{url}/api/bootstrap").json()["providers"]["checks"]
        assert checks["google"]["problem"] == "no_payment" and checks["google"]["standing"]
        assert "payment card" in checks["google"]["message"]

        picked = post({"key": "my-own-key-" + "z" * 30, "provider": "xai"})
        assert (picked["saved"], picked["provider"]) == (True, "xai"), "the person said whose it is"
        openai = post({"key": "sk-proj-" + "y" * 40, "provider": "xai"})
        assert (openai["ok"], openai["provider"]) == (True, "openai"), "its shape wins over the page's company"
        assert (ctx.settings.get("text_provider"), ctx.settings.get("image_provider")) == ("openai", "openai")

        # The first picture: what stands in the way when it can't be painted, kept for Home and Settings.
        async def refused(owner, prompt, provider_id=""):
            raise ProviderError("free tier limit 0", problem="no_payment")

        ctx.lounge.first_picture = refused
        failed = requests.post(f"{url}/api/setup/first-picture", json={"provider": "google"}).json()
        assert (failed["ok"], failed["problem"]) == (False, "no_payment")
        assert failed["message"].startswith("Your key works, but Google paints pictures only")

        refused_host = {"Host": "attacker.example"}
        assert requests.post(f"{url}/api/setup/key", json={"key": "AQ." + "x" * 40}, headers=refused_host).status_code == 403
        assert requests.post(f"{url}/api/setup/first-picture", json={}, headers=refused_host).status_code == 403
    finally:
        next(serving, None)


def test_each_screen_language_lists_the_characters_that_come_with_the_game_in_it(tmp_path_factory, monkeypatch):
    """Every AI character that comes with the game is in /api/characters (an AI player in a game is always found),
    marked with its set's language. Home counts the ones in the screen's language, and bootstrap says which languages
    have a set: the lists show the screen's, else English's (components.listedCharacters). Its own server: the other
    tests start with an empty library."""
    monkeypatch.setattr(config, "STARTER_CHARACTERS_DIR", config.CONTENT_DIR / "characters")
    serving = _serve(tmp_path_factory.mktemp("starter-data"))
    url = next(serving)
    try:
        listed = requests.get(f"{url}/api/characters").json()["characters"]
        languages = ["en", "de", "es", "fr", "ru", "zh"]  # English's first: a language without a set shows it
        assert len(listed) == 9 + 7 * 5 and all(c["starter"] and c["status"] == "ready" for c in listed)
        assert sorted({c["language"] for c in listed}) == sorted(languages)
        english = requests.get(f"{url}/api/bootstrap").json()
        russian = requests.get(f"{url}/api/bootstrap", cookies={"pp_lang": "ru"}).json()
        assert english["starterLanguages"] == russian["starterLanguages"] == languages
        assert (english["counts"]["characters"], russian["counts"]["characters"]) == (9, 7)
        portrait = requests.get(url + listed[0]["portraitUrl"])
        assert portrait.status_code == 200 and portrait.headers["content-type"] == "image/jpeg"

        # They can't be edited (a new version may update them), in any way the AI characters page could ask.
        dali = next(c for c in listed if c["name"] == "Salvador Dali")
        character_url = f"{url}/api/characters/{dali['id']}"
        refused = [
            requests.put(character_url, json={"name": "Dali", "description": "", "regenerate": False}),
            requests.put(character_url, json={"name": "Dali", "description": ""}, cookies={"pp_lang": "ru"}),
            requests.post(f"{character_url}/edit", json={"change": "much more menacing"}),
            requests.post(f"{character_url}/regenerate", json={"parts": ["portrait"]}),
        ]
        assert [answer.status_code for answer in refused] == [400] * 4
        assert "comes with the game and can't be edited" in refused[0].json()["detail"]
        assert refused[1].json()["detail"].startswith("Персонаж Salvador Dali входит в игру")
        after = next(c for c in requests.get(f"{url}/api/characters").json()["characters"] if c["id"] == dali["id"])
        assert (after["name"], after["portraitUrl"]) == (dali["name"], dali["portraitUrl"])
        assert requests.delete(f"{character_url}/memory").status_code == 200, "its memory can still be reset"
    finally:
        next(serving, None)


def test_the_first_picture_is_painted_and_kept_in_the_gallery(base_url):
    """The setup page's test picture is painted at once (here by the offline demo) and kept with this browser's
    pictures in the Gallery's Lounge section, without starting a conversation."""
    session = requests.Session()
    data = session.post(f"{base_url}/api/setup/first-picture", json={}).json()
    assert data["ok"] and data["picture"]["status"] == "ready" and data["picture"]["displayUrl"]
    assert data["prompt"] and data["picture"]["prompt"] == data["prompt"]
    mine = session.get(f"{base_url}/api/lounge/pictures", params={"mine": 1}).json()["pictures"]
    assert data["picture"]["id"] in [picture["id"] for picture in mine]
    assert session.get(f"{base_url}/api/lounge").json().get("lounge") in (None, {}), "no conversation starts for it"
    session.delete(f"{base_url}/api/lounge/pictures/{data['picture']['id']}")


def test_custom_ai_runs_only_once_this_computer_switches_it_on(tmp_path_factory):
    """The custom AI folder's code runs in the game: creating the folder, showing it and switching the game to it only
    work on this computer (an admin elsewhere, here a trusted network, isn't enough), and only once its text and
    pictures pass their checks. Its keys are masked like the companies', and no screen gets the folder's place but
    an admin's. Its own server: the custom AI stays out of the other tests."""
    from .test_custom_ai import write_folder

    serving = _serve(tmp_path_factory.mktemp("custom-ai-api"), {"PICTUREPLAYOFF_TRUST_NETWORK": "1"})
    url = next(serving)
    ctx = SERVED[url].state.ctx
    try:
        elsewhere = {"Host": "studio.example"}
        assert requests.get(f"{url}/api/custom-ai", headers=elsewhere).status_code == 200
        refused = requests.post(f"{url}/api/custom-ai/folder", headers=elsewhere)
        assert refused.status_code == 403 and "computer running PicturePlayoff" in refused.json()["detail"]
        made = requests.post(f"{url}/api/custom-ai/folder")
        assert made.status_code == 200, made.text
        assert made.json()["state"] == "template" and made.json()["folder"].endswith("custom-ai")
        assert "folder" not in requests.get(f"{url}/api/bootstrap").json()["providers"]["custom"]
        assert requests.put(f"{url}/api/settings", json={"values": {"ai_source": "custom"}}).status_code == 400
        assert requests.post(f"{url}/api/custom-ai/use", json={"on": True}).status_code == 400, "not checked yet"

        write_folder(ctx.providers.custom.path(), secrets=[{"name": "demo_key", "label": "Demo key"}])
        saved = requests.put(f"{url}/api/custom-ai/secrets", json={"values": {"demo_key": "abc-secret-987654"}})
        assert saved.status_code == 200 and saved.json()["secrets"][0]["masked"] == "abc…7654"
        assert "abc-secret-987654" not in requests.get(f"{url}/api/settings").text
        assert requests.put(f"{url}/api/custom-ai/secrets", json={"values": {"other": "x"}}).status_code == 400
        checked = requests.post(f"{url}/api/custom-ai/check", json={})
        assert checked.status_code == 200 and checked.json()["checking"], "it checks in the background"
        deadline = time.monotonic() + 20
        while (view := requests.get(f"{url}/api/custom-ai").json())["checking"] and time.monotonic() < deadline:
            time.sleep(0.05)
        assert view["canPlay"], view

        assert requests.post(f"{url}/api/custom-ai/use", json={"on": True}, headers=elsewhere).status_code == 403
        on = requests.post(f"{url}/api/custom-ai/use", json={"on": True})
        assert on.status_code == 200 and on.json()["providers"]["source"] == "custom"
        off = requests.post(f"{url}/api/custom-ai/use", json={"on": False}, headers=elsewhere)
        assert off.status_code == 200 and off.json()["providers"]["source"] == "companies", "any admin switches back"
    finally:
        next(serving, None)

