"""Showing a saved file (folders.py). Nothing here opens a window: what would be started is written down instead."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from pictureplayoff import folders


@pytest.fixture
def started(monkeypatch) -> list:
    commands: list = []
    monkeypatch.setattr(folders.subprocess, "Popen", lambda command, **_: commands.append(command))
    return commands


def saved(folder: Path, name: str, at: float) -> Path:
    path = folder / name
    path.write_bytes(b"x")
    os.utime(path, (at, at))
    return path


@pytest.mark.parametrize("copy", ["Mike turns 40 (1).jpg", "Mike turns 40(2).jpg", "Mike turns 40-1.jpg"])
def test_the_file_saved_last_is_the_one_shown(monkeypatch, tmp_path, started, copy):
    """Saved a second time, a browser gives it a number, each its own way. The first one may show another choice."""
    monkeypatch.setattr(sys, "platform", "darwin")
    saved(tmp_path, "Mike turns 40.jpg", 1000)
    newer = saved(tmp_path, copy, 2000)
    saved(tmp_path, "Mike turns 40 at the party.jpg", 3000)  # another picture
    assert folders.show_file(tmp_path, "Mike turns 40.jpg") == copy
    assert started == [["open", "-R", str(newer)]]


def test_the_folder_opens_when_the_file_isnt_there(monkeypatch, tmp_path, started):
    """Someone's browser saves elsewhere, or they have moved it: they still get somewhere."""
    monkeypatch.setattr(sys, "platform", "darwin")
    assert folders.show_file(tmp_path, "Mike turns 40.jpg") == ""
    assert started == [["open", str(tmp_path)]]


@pytest.mark.skipif(os.name == "nt", reason="Windows has its own way")
def test_linux_opens_the_folder(monkeypatch, tmp_path, started):
    monkeypatch.setattr(sys, "platform", "linux")
    saved(tmp_path, "Mike turns 40.jpg", 1000)
    assert folders.show_file(tmp_path, "Mike turns 40.jpg") == ""
    assert started == [["xdg-open", str(tmp_path)]]


def test_only_a_plain_name_is_a_file_name():
    for name in ("Mike turns 40 - PicturePlayoff.jpg", "“Кошки” и собаки.mp4", "周末.jpg"):
        assert folders.is_file_name(name), name
    for name in ("", ".", "..", ".ssh", "../secret.txt", "a/b.jpg", "a\\b.jpg", "C:x.jpg", 'a" & calc.jpg', "a\nb.jpg", "*.jpg"):
        assert not folders.is_file_name(name), name


def test_the_downloads_folder_is_found():
    assert folders.downloads().is_absolute()
