"""Showing a folder on this computer, or a file in it: in Finder, in Explorer or in a Linux file manager.

A browser saves a file without saying where it went. On the computer running the game, the share sheet can show it
(static/js/share.js), and the Custom AI settings open their folder the same way.
"""

from __future__ import annotations

import contextlib
import os
import re
import subprocess
import sys
from pathlib import Path

# A browser that already has a file of that name adds a number: Chrome and Edge "name (1).jpg", Firefox "name(1).jpg",
# Safari "name-1.jpg".
NUMBERED = ("{stem} ({n}){ending}", "{stem}({n}){ending}", "{stem}-{n}{ending}")
MOST_COPIES = 40


def open_folder(folder: Path) -> None:
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(folder)])
    elif os.name == "nt":
        os.startfile(str(folder))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(folder)])


def downloads() -> Path:
    """Where browsers save files, unless someone has told theirs otherwise."""
    if os.name == "nt":  # it can be moved to another drive, and Windows remembers where
        import winreg

        with contextlib.suppress(OSError), winreg.OpenKey(  # type: ignore[attr-defined]
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",  # type: ignore[attr-defined]
        ) as key:
            place, _ = winreg.QueryValueEx(key, "{374DE290-123F-4565-9164-39C4925E467B}")  # type: ignore[attr-defined]
            return Path(os.path.expandvars(place))
    elif sys.platform != "darwin":  # "Téléchargements", "Загрузки": Linux names it in the person's language
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            place = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, timeout=3).stdout.strip()
            if place and Path(place) != Path.home():
                return Path(place)
    return Path.home() / "Downloads"


def is_file_name(name: str) -> bool:
    """Whether it's just a name: no way to another folder, and nothing a system reads as more than a name."""
    return bool(name) and not name.startswith(".") and not re.search(r'[\\/:*?"<>|\x00-\x1f]', name)


def newest(folder: Path, name: str) -> Path | None:
    """The file saved under this name last. It looks for each name a browser may have given it, and never lists the
    folder: a Mac asks people for permission before a program may do that."""
    stem, ending = os.path.splitext(name)
    names = [name] + [pattern.format(stem=stem, n=n, ending=ending) for n in range(1, MOST_COPIES) for pattern in NUMBERED]
    found = []
    for path in (folder / one for one in names):
        with contextlib.suppress(OSError):
            found.append((path.stat().st_mtime, path))
    return max(found)[1] if found else None


def show_file(folder: Path, name: str) -> str:
    """Open the folder with this file marked in it, and give the name it really has. When it isn't there, or this computer
    can't mark a file, the folder opens all the same and the answer is ""."""
    path = newest(folder, name)
    if path is None or (sys.platform != "darwin" and os.name != "nt"):
        open_folder(folder)
        return ""
    if sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)])
    else:
        subprocess.Popen(f'explorer /select,"{path}"')  # Explorer wants exactly this, quotes and all
    return path.name
