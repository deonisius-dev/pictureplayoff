"""The window of an installed Windows copy: what it does with what it hears, and when it asks. Tk is played by a mock, so
this runs everywhere (many Pythons come without Tk); installers/smoke_test.py opens the real window on Windows."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from pictureplayoff import config, desktop, i18n


class FakeRun:
    def __init__(self, games: int = 0):
        self.games = games
        self.asked_to_stop = False

    def games_in_play(self) -> int:
        return self.games

    def stop(self) -> None:
        self.asked_to_stop = True


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    urls: list[str] = []
    monkeypatch.setattr(desktop.webbrowser, "open", urls.append)
    return urls


@pytest.fixture
def window(monkeypatch: pytest.MonkeyPatch, opened: list[str]) -> desktop.Window:
    tk = MagicMock()
    for name in ("tkinter", "tkinter.font", "tkinter.messagebox"):
        monkeypatch.setitem(sys.modules, name, tk if name == "tkinter" else getattr(tk, name.split(".")[1]))
    root = MagicMock()
    root.winfo_reqwidth.return_value, root.winfo_reqheight.return_value = 380, 600
    root.winfo_screenwidth.return_value, root.winfo_screenheight.return_value = 1920, 1080
    made = desktop.Window(root, "en")
    made.run = FakeRun()  # type: ignore[assignment]
    return made


def tell(window: desktop.Window, event: str, **facts: Any) -> None:
    window.hear(event, **facts)
    window._listen()


def question(answer: bool) -> MagicMock:
    ask = sys.modules["tkinter.messagebox"].askokcancel
    ask.return_value = answer
    return ask


def test_once_the_game_runs_it_opens_and_the_window_shows_how_to_join(window, opened):
    tell(window, "ready", url="http://localhost:8000", join=["http://192.168.1.20:8000", "http://172.17.0.1:8000"], log="x.log")
    assert window.state == desktop.READY
    assert opened == ["http://localhost:8000"]
    window.address.insert.assert_called_with(0, "http://192.168.1.20:8000")
    assert "qr" in window._pictures


def options(**more: Any) -> argparse.Namespace:
    return argparse.Namespace(**{"host": "0.0.0.0", "port": 8000, "data_dir": None, "no_browser": False, **more})


def test_a_second_start_shows_the_running_game_without_a_window(monkeypatch, opened):
    left = []
    tk = MagicMock()
    monkeypatch.setitem(sys.modules, "tkinter", tk)
    monkeypatch.setattr(desktop.instances, "pick_port", lambda *_: (8001, True))
    monkeypatch.setattr("pictureplayoff.serving.leave", left.append)
    desktop.run_in_window(options)
    assert opened == ["http://localhost:8001"] and left == [0]
    tk.Tk.assert_not_called()


def test_when_two_start_at_once_the_slower_one_gives_way(window, opened):
    tell(window, "running", url="http://localhost:8001")
    assert opened == ["http://localhost:8001"]
    window.root.destroy.assert_called_once()
    assert window.exit_code == 0


def test_closed_while_it_starts_it_stays_closed(window, opened):
    window.close()
    assert window.run.asked_to_stop and window.state == desktop.STOPPING
    tell(window, "ready", url="http://localhost:8000", join=[])
    assert window.state == desktop.STOPPING and opened == []


def test_return_presses_the_button_that_has_the_keyboard(window):
    window.main_button, window.stop_button = MagicMock(), MagicMock()
    window._return_key(argparse.Namespace(widget=window.root))
    window.main_button.invoke.assert_not_called()  # still starting: there's nothing to open
    window.state = desktop.READY
    window._return_key(argparse.Namespace(widget=window.stop_button))
    window.stop_button.invoke.assert_called_once()
    window._return_key(argparse.Namespace(widget=window.root))
    window.main_button.invoke.assert_called_once()


def test_no_browser_means_none_even_the_second_time(window, opened):
    window.no_browser = True
    tell(window, "ready", url="http://localhost:8000", join=[])
    tell(window, "running", url="http://localhost:8000")
    assert opened == []


def test_closing_stops_the_game_and_the_window_goes_with_it(window):
    tell(window, "ready", url="http://localhost:8000", join=[])
    ask = question(True)
    window.close()
    assert window.run.asked_to_stop and window.state == desktop.STOPPING
    ask.assert_not_called()  # nobody is playing: no question
    window.root.destroy.assert_not_called()  # it waits until everything is saved
    tell(window, "stopped")
    window.root.destroy.assert_called_once()


def test_a_game_that_is_played_is_worth_a_question(window):
    tell(window, "ready", url="http://localhost:8000", join=[])
    window.run.games = 1
    ask = question(False)
    window.close()
    ask.assert_called_once()
    assert not window.run.asked_to_stop and window.state == desktop.READY
    question(True)
    window.close()
    assert window.run.asked_to_stop


def test_a_game_that_cannot_start_says_so_and_stays_until_it_is_read(window, opened):
    tell(window, "failed", problem="DatabaseError: file is not a database", log="x.log")
    assert window.state == desktop.FAILED and window.exit_code == 1 and opened == []
    window.hint.configure.assert_any_call(text="DatabaseError: file is not a database")
    window.root.deiconify.assert_called_once()  # at once, not only when the window would have shown anyway
    window.root.destroy.assert_not_called()
    window.close()
    window.root.destroy.assert_called_once()


def test_a_mistake_in_the_options_shows_in_the_window_too(monkeypatch, opened):
    tk = MagicMock()
    monkeypatch.setitem(sys.modules, "tkinter", tk)
    monkeypatch.setitem(sys.modules, "tkinter.font", tk.font)
    heard = []
    monkeypatch.setattr(desktop.Window, "hear", lambda self, event, **facts: heard.append((event, facts)))
    monkeypatch.setattr("pictureplayoff.serving.leave", lambda code: heard.append(("left", code)))

    def broken() -> argparse.Namespace:
        raise ValueError("invalid literal for int() with base 10: 'eight thousand'")

    desktop.run_in_window(broken)
    assert heard[0][0] == "failed" and "eight thousand" in heard[0][1]["problem"]


def test_without_a_window_the_caller_falls_back_to_a_console(monkeypatch):
    broken = MagicMock()
    broken.Tk.side_effect = RuntimeError("no display name and no $DISPLAY environment variable")
    monkeypatch.setitem(sys.modules, "tkinter", broken)
    monkeypatch.setattr(desktop.instances, "pick_port", lambda *_: (8000, False))
    monkeypatch.setattr("pictureplayoff.serving.leave", lambda code: pytest.fail("it has to come back"))
    desktop.run_in_window(options)


@pytest.mark.parametrize("lang, expected", [("ru_RU.UTF-8", "ru"), ("zh_CN.UTF-8", "zh"), ("pt_BR.UTF-8", "en"), ("", "en")])
def test_the_window_speaks_the_computers_language(monkeypatch, lang, expected):
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.delenv("LC_MESSAGES", raising=False)
    monkeypatch.setenv("LANG", lang)
    if desktop.os.name != "nt":
        assert desktop.computer_language() == expected


def test_every_state_of_the_window_is_translated(window):
    for language in i18n.catalogs.languages():
        window.language = language
        for state in (desktop.STARTING, desktop.READY, desktop.STOPPING, desktop.FAILED):
            window.state = state
            window._draw()
            words = window.status.configure.call_args.kwargs["text"]
            assert words and (language == "en" or not words.endswith(("is starting…", "couldn't start", "Stopping…")))


# ------------------------------------------------------------ in a terminal
def test_commands_for_a_terminal_use_the_python_that_can_print(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "executable", str(tmp_path / "PicturePlayoff.exe"))
    assert config.console_python() == str(tmp_path / "PicturePlayoff.exe")
    (tmp_path / "python.exe").touch()  # an installed Windows copy has both
    assert config.console_python() == str(tmp_path / "python.exe")
    monkeypatch.setattr(sys, "executable", "/usr/bin/python3")
    assert config.console_python() == str(Path("/usr/bin/python3"))
