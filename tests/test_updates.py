"""The update check, how an installed copy finds its data, and spotting a copy that already runs.

Nothing here touches the network: GitHub's answers are canned.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pictureplayoff import __version__, config, updates
from pictureplayoff.events import UPDATES
from pictureplayoff.updates import UpdateChecker, is_newer, version_key

from .helpers import wait_for

# The real lookup: conftest.py swaps it out so a developer's own .env can't leak into the tests.
REAL_ENV_FILE_CANDIDATES = config.env_file_candidates


class Settings:
    def __init__(self, on: bool = True):
        self.on = on

    def get(self, key: str) -> bool:
        assert key == "update_check"
        return self.on


def release(tag: str, *assets: str, page: str = "https://github.com/someone/pictureplayoff/releases/tag/x") -> dict:
    return {
        "tag_name": tag,
        "html_url": page,
        "assets": [{"name": name, "browser_download_url": f"https://github.com/someone/pictureplayoff/releases/download/{tag}/{name}"}
                   for name in assets],
    }


def test_version_numbers_compare_as_numbers():
    assert version_key("v1.2.0") == (1, 2, 0, 0)
    assert version_key("1.10") == (1, 10, 0, 0)
    assert version_key("v1.2.0-beta") is None and version_key("") is None
    assert is_newer("1.10.0", "1.9.3") and is_newer("v2", "1.99")
    assert not is_newer("1.0.0", "1.0") and not is_newer("nightly", "1.0.0")


def test_a_newer_release_offers_the_installer_for_this_computer(run):
    asked = []

    def fetch(repository):
        asked.append(repository)
        return release("v99.0.0", "PicturePlayoff-99.0.0-macOS.pkg", "PicturePlayoff-99.0.0-Windows-Setup.exe")

    checker = UpdateChecker(Settings(), "windows", fetch, repository="someone/pictureplayoff")
    status = run(checker.check())
    assert asked == ["someone/pictureplayoff"]
    assert status["available"] and status["latest"] == "99.0.0" and status["current"] == __version__
    assert status["downloadUrl"].endswith("/PicturePlayoff-99.0.0-Windows-Setup.exe")
    assert status["url"].startswith("https://github.com/") and status["checkedAt"] and not status["error"]

    mac = UpdateChecker(Settings(), "macos", fetch, repository="someone/pictureplayoff")
    assert run(mac.check())["downloadUrl"].endswith("-macOS.pkg")
    # From source or Docker there is no installer to offer: the release page explains the rest.
    source = run(UpdateChecker(Settings(), "source", fetch, repository="someone/pictureplayoff").check())
    assert source["available"] and source["downloadUrl"] == ""


def test_the_same_version_is_not_an_update(run):
    checker = UpdateChecker(Settings(), "windows", lambda _repo: release(f"v{__version__}"), repository="a/b")
    status = run(checker.check())
    assert not status["available"] and status["latest"] == __version__


def test_only_links_into_github_reach_the_browser(run):
    def fetch(_repo):
        data = release("v99.0.0", page="https://evil.example/release")
        data["assets"] = [{"name": "PicturePlayoff-99.0.0-Windows-Setup.exe", "browser_download_url": "https://evil.example/x.exe"}]
        return data

    status = run(UpdateChecker(Settings(), "windows", fetch, repository="a/b").check())
    assert status["url"] == "https://github.com/a/b/releases/latest"
    assert status["downloadUrl"] == ""


def test_a_failed_check_is_a_message_not_a_crash(run):
    def offline(_repo):
        raise OSError("network is unreachable")

    status = run(UpdateChecker(Settings(), "macos", offline, repository="a/b").check())
    assert status["error"] and not status["available"] and status["checkedAt"]
    odd = run(UpdateChecker(Settings(), "macos", lambda _repo: {"tag_name": "latest"}, repository="a/b").check())
    assert odd["error"] and not odd["available"]


def test_nothing_is_sent_when_checks_are_off_or_no_repository_is_set(run, monkeypatch):
    def never(_repo):
        raise AssertionError("must not ask GitHub")

    off = UpdateChecker(Settings(on=False), "windows", never, repository="a/b")
    assert run(off.check())["enabled"] is False
    # A newer version found before checks were switched off isn't announced anymore.
    settings = Settings()
    found = UpdateChecker(settings, "windows", lambda _repo: release("v99.0.0"), repository="a/b")
    assert run(found.check())["available"]
    settings.on = False
    assert not found.status()["available"]
    monkeypatch.setattr(config, "RELEASES_REPOSITORY", "")
    unset = UpdateChecker(Settings(), "windows", never)
    status = run(unset.check())
    assert status["configured"] is False and status["enabled"] is False and status["checkedAt"] is None


def test_the_check_starts_with_the_server_and_tries_again_after_a_failure(run, monkeypatch):
    """The home page opens with the server, so its note can't wait. The first check may fail, though: a laptop that just
    woke up is still joining the Wi-Fi. Open pages hear every answer."""
    monkeypatch.setattr(updates, "RETRY_AFTER", 0)
    answers = [OSError("no Wi-Fi yet"), release("v99.0.0")]
    asked, told = [], []

    def fetch(repository):
        asked.append(repository)
        answer = answers.pop(0)
        if isinstance(answer, OSError):
            raise answer
        return answer

    class Pages:
        """In place of the event hub: what open pages are told, as it happens."""

        def publish(self, topic: str) -> None:
            told.append((topic, checker.status()))

    checker = UpdateChecker(Settings(), "windows", fetch, repository="a/b", hub=Pages())

    async def scenario():
        checker.start()
        await wait_for(lambda: len(told) == 2)
        await checker.stop()

    run(scenario())
    (_, failed), (topic, found) = told
    assert topic == UPDATES
    assert failed["error"] and not failed["available"]
    assert found["available"] and not found["error"]
    assert asked == ["a/b", "a/b"], "once it knows, it asks again a day later"


# ------------------------------------------------------------ installed copies
def test_an_installed_copy_keeps_its_data_in_the_user_folder(monkeypatch):
    monkeypatch.setattr(config, "BUILD_INFO", None)
    assert config.default_data_dir() == config.PROJECT_DIR / "data"  # a download or git clone
    assert config.install_kind() in ("source", "docker")

    monkeypatch.setattr(config, "BUILD_INFO", {"platform": "windows", "version": __version__})
    data = config.default_data_dir()
    assert data != config.PROJECT_DIR / "data" and data.name.lower() == "pictureplayoff"
    assert config.install_kind() == "windows"


def test_an_installed_copy_reads_env_from_its_data_folder(monkeypatch):
    monkeypatch.setattr(config, "BUILD_INFO", {"platform": "macos"})
    assert REAL_ENV_FILE_CANDIDATES() == [config.default_data_dir() / ".env"]
    monkeypatch.setattr(config, "BUILD_INFO", None)
    assert Path.cwd() / ".env" in REAL_ENV_FILE_CANDIDATES()


@pytest.mark.parametrize("words, expected", [("0", False), ("off", False), ("no", False), ("1", True), ("on", True)])
def test_update_checks_can_be_switched_off_from_the_environment(tmp_path, words, expected):
    from .test_settings import make_settings

    settings = make_settings(tmp_path, {"PICTUREPLAYOFF_UPDATE_CHECK": words})
    assert settings.get("update_check") is expected
    settings.update({"update_check": not expected})
    assert settings.get("update_check") is (not expected)


def test_update_check_setting_rejects_other_words(tmp_path):
    from .test_settings import make_settings

    settings = make_settings(tmp_path)
    assert settings.get("update_check") is True
    with pytest.raises(ValueError):
        settings.update({"update_check": "sometimes"})
