"""An installed copy runs without a terminal: the game server behind a small window.

On Windows the window is this module's (``run_in_window``, made with Tk), opened by the Start menu's shortcut. On a Mac
it's the app's own (``installers/macos/PicturePlayoff.m``), which runs the server as its child: ``run_for_app`` tells it
how things go, one line of JSON at a time, and stops when the app is gone. Both show the address players join, and
closing either one stops the game. What a terminal would show goes to a log file in the data folder.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import io
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, NoReturn

from . import config, i18n, instances
from .i18n import Msg

log = logging.getLogger(__name__)

LOG_BYTES = 1_000_000  # per file; the two before it are kept
QUIT_SECONDS = 10.0  # stopping takes about a second: after this long, the process ends anyway

Tell = Callable[..., None]  # tell(event, **facts)


# --------------------------------------------------------------------- the log
class _Lines(io.TextIOBase):
    """Stands in for stdout and stderr, which a program without a console doesn't have: printed lines go to the log."""

    def __init__(self, name: str, level: int):
        self._log = logging.getLogger(name)
        self._level = level
        self._rest = ""
        self._lock = threading.Lock()

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        with self._lock:
            *lines, self._rest = (self._rest + text).split("\n")
        for line in lines:
            if line.strip():
                self._log.log(self._level, "%s", line.rstrip())
        return len(text)


def log_to_file(data_dir: Path, level: str) -> Path:
    """Send the log, and whatever is printed, to ``logs/pictureplayoff.log`` in the data folder."""
    path = data_dir / "logs" / "pictureplayoff.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=LOG_BYTES, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[handler], force=True)
    logging.raiseExceptions = False  # a full disk mustn't stop the game: logging errors would be printed, and so logged
    sys.stdout, sys.stderr = _Lines("stdout", logging.INFO), _Lines("stderr", logging.WARNING)
    return path


# ---------------------------------------------------------------------- a run
class Run:
    """One run of the game without a terminal. Calling it serves until the game is stopped, and ``tell`` hears:

    - ``ready`` with ``url`` (the game on this computer) and ``join`` (the addresses for everyone else, best first),
    - ``running`` with ``url``: a copy with the same data folder runs already, so this one ends,
    - ``failed`` with ``problem``: it couldn't start, or it broke,
    - ``stopped``.
    """

    def __init__(self, options: argparse.Namespace, tell: Tell):
        self.options = options
        self.tell = tell
        self.log_path: Path | None = None
        self.server: Any = None
        self._stopping = False

    def __call__(self) -> None:
        try:
            self._serve()
        except BaseException as error:  # SystemExit too: another program took the port meanwhile
            log.exception("PicturePlayoff couldn't run")
            problem = "" if isinstance(error, SystemExit) else f"{type(error).__name__}: {error}"
            self.tell("failed", problem=problem, log=str(self.log_path or ""))

    def _serve(self) -> None:
        from . import __version__, serving

        options = self.options
        paths = config.Paths.from_data_dir(options.data_dir)
        self.log_path = log_to_file(paths.data, options.log_level)
        log.info("Starting PicturePlayoff %s", __version__)
        port, running = instances.pick_port(options.host, options.port, paths.data)
        url = f"http://localhost:{port}"
        if running:
            self.tell("running", url=url)
            return
        os.environ["PICTUREPLAYOFF_DATA_DIR"] = str(paths.data)
        os.environ["PICTUREPLAYOFF_PORT"] = str(port)

        def ready() -> None:
            join = instances.join_urls(options.host, port, options.public_url)
            self.tell("ready", url=url, join=join, log=str(self.log_path))

        self.server = serving.GameServer(options.host, port, options.log_level, console=False, on_ready=ready)
        if not self._stopping:
            self.server.run()
        self.tell("stopped")

    def stop(self) -> None:
        """From any thread. Asked before the server is up, it ends as soon as it is."""
        self._stopping = True
        if self.server is not None:
            self.server.stop()

    def games_in_play(self) -> int:
        return self.server.ctx.rooms.in_play() if self.server is not None else 0


# ----------------------------------------------------------------- the Mac app
def run_for_app(options: argparse.Namespace) -> NoReturn:
    """Serve for the Mac app: it reads each ``tell`` as a line of JSON, and holds this process's stdin open. When that
    closes, the app has quit (or was forced to), and the game stops with it."""
    from . import serving

    lines = os.fdopen(os.dup(1), "w", encoding="utf-8")
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)  # what Python prints goes to the log, and nothing else may end up between the app's lines
    os.close(nowhere)

    def tell(event: str, **facts: Any) -> None:
        with contextlib.suppress(OSError, ValueError):
            lines.write(json.dumps({"event": event, **facts}) + "\n")
            lines.flush()

    run = Run(options, tell)
    app = sys.stdin.buffer

    def follow_the_app() -> None:
        with contextlib.suppress(OSError, ValueError):
            app.read()
        run.stop()
        time.sleep(QUIT_SECONDS)
        serving.leave(1)

    threading.Thread(target=follow_the_app, name="app", daemon=True).start()
    run()
    serving.leave()


# ----------------------------------------------------------------- the window
NIGHT, FIELD, FLOOD, HAZE, AMBER, LIVE = "#0B1A45", "#183274", "#F3F6FF", "#A8B8E0", "#FFB81C", "#3BE38B"
STARTING, READY, STOPPING, FAILED = "starting", "ready", "stopping", "failed"


def computer_language() -> str:
    """The language of this computer's own screens, when the game speaks it: the installer picks its own the same way."""
    if os.name == "nt":
        import ctypes
        import locale

        code = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "")
    else:
        code = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or ""
    return i18n.language_of(code[:2])


def run_in_window(read_options: Callable[[], argparse.Namespace]) -> None:
    """Run the game in its window until that's closed, which ends the process. A second start only shows the game that
    runs already. It comes back when no window can be drawn here."""
    options, problem = None, ""
    try:
        options = read_options()
        port, running = instances.pick_port(options.host, options.port, config.data_folder(options.data_dir))
        if running:
            if not options.no_browser:
                webbrowser.open(f"http://localhost:{port}")
            return _leave(0)
    except (Exception, SystemExit) as error:  # a line in .env that makes no sense, say
        problem = f"{type(error).__name__}: {error}"
    with contextlib.suppress(Exception):
        _sharpen()
    try:
        import tkinter

        root = tkinter.Tk(className="PicturePlayoff")
    except Exception as error:  # no Tk in this Python, or no screen
        log.warning("No window: %s", error)
        return None
    window = Window(root, computer_language())
    if options is not None and not problem:
        window.start(options)
    else:
        window.hear("failed", problem=problem)
    root.mainloop()
    return _leave(window.exit_code)


def _leave(code: int) -> None:
    from .serving import leave

    leave(code)


def open_console() -> None:
    """A console for a program that started without one, to run in it instead of a window."""
    if os.name != "nt":
        return
    import ctypes

    ctypes.windll.kernel32.AllocConsole()
    sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)  # noqa: SIM115 - it stays open
    sys.stderr = open("CONOUT$", "w", encoding="utf-8", buffering=1)  # noqa: SIM115


def _sharpen() -> None:
    """Draw at the screen's own resolution: Windows blurs a program that doesn't say it can."""
    if os.name == "nt":
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)


class Window:
    """The game's window on Windows: whether it runs, how players join, and two buttons. ``hear`` takes what the run
    tells, from its own thread; everything else happens in the window's."""

    def __init__(self, root: Any, language: str):
        import tkinter
        import tkinter.font

        self.tk = tkinter
        self.root = root
        self.language = language
        self.state = STARTING
        self.exit_code = 0
        self.run: Run | None = None
        self.no_browser = False
        self.url = ""
        self.log_path = ""
        self._news: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue()
        self._pictures: dict[str, Any] = {}  # Tk only borrows a picture: it goes blank once nothing else holds it
        self.scale = root.winfo_fpixels("1i") / 96 if os.name == "nt" else 1.0
        self.family = tkinter.font.nametofont("TkDefaultFont").actual("family")
        root.withdraw()
        root.title("PicturePlayoff")
        root.configure(bg=NIGHT)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Return>", self._return_key)
        with contextlib.suppress(Exception):
            icon = config.STATIC_DIR / "img" / "icon-512.png"
            root.iconphoto(True, *[self._picture(f"icon-{size}", _png(icon, size)) for size in (256, 48, 32, 16)])
        self._build()
        root.after(1, self._appear)
        root.after(50, self._listen)

    # ------------------------------------------------------------- how it looks
    def _px(self, pixels: float) -> int:
        return round(pixels * self.scale)

    def _text(self, message: str) -> str:
        return i18n.translate_text(message, self.language)

    def _picture(self, name: str, png: bytes) -> Any:
        self._pictures[name] = self.tk.PhotoImage(master=self.root, data=base64.b64encode(png))
        return self._pictures[name]

    def _label(self, parent: Any, size: int, color: str = FLOOD, bold: bool = False, wrap: int = 320) -> Any:
        return self.tk.Label(parent, bg=NIGHT, fg=color, font=(self.family, size, "bold" if bold else "normal"),
                             wraplength=self._px(wrap), justify="center")

    def _button(self, text: str, command: Callable[[], None], main: bool = False) -> Any:
        back, front = (AMBER, NIGHT) if main else (FIELD, FLOOD)
        return self.tk.Button(
            self.root, text=text, command=command, bg=back, fg=front, activebackground=back, activeforeground=front,
            disabledforeground=HAZE, font=(self.family, 11, "bold" if main else "normal"), relief="flat", bd=0,
            highlightthickness=self._px(2), highlightbackground=NIGHT, highlightcolor=FLOOD, cursor="hand2",
            padx=self._px(14), pady=self._px(8),
        )

    def _build(self) -> None:
        tk, px = self.tk, self._px
        head = tk.Frame(self.root, bg=NIGHT)
        head.pack(padx=px(32), pady=(px(24), px(14)))
        with contextlib.suppress(Exception):
            logo = _png(config.STATIC_DIR / "img" / "icon-512.png", px(52))
            tk.Label(head, image=self._picture("logo", logo), bg=NIGHT).pack(side="left", padx=(0, px(10)))
        for word, color in (("Picture", FLOOD), ("Playoff", AMBER)):
            tk.Label(head, text=word, fg=color, bg=NIGHT, font=(self.family, 20, "bold"), bd=0, padx=0).pack(side="left")
        self.status = self._label(self.root, 12, bold=True)
        self.status.pack(padx=px(32))
        self.code = tk.Label(self.root, bg=NIGHT, bd=0)
        self.address = tk.Entry(self.root, font=(self.family, 13, "bold"), justify="center", relief="flat", bd=0, width=28,
                                fg=AMBER, readonlybackground=NIGHT, state="readonly", highlightthickness=0)
        self.hint = self._label(self.root, 10, HAZE)
        self.main_button = self._button("", self.open, main=True)
        self.stop_button = self._button(self._text(Msg("Stop PicturePlayoff")), self.close)
        self.note = self._label(self.root, 9, HAZE)
        self.end = tk.Frame(self.root, bg=NIGHT, height=px(24), width=px(380))
        self._draw()

    def _draw(self) -> None:
        """Lay the window out for its state."""
        px = self._px
        for part in (self.code, self.address, self.hint, self.main_button, self.stop_button, self.note, self.end):
            part.pack_forget()
        texts = {
            STARTING: Msg("PicturePlayoff is starting…"),
            READY: Msg("PicturePlayoff is running"),
            STOPPING: Msg("Stopping…"),
            FAILED: Msg("PicturePlayoff has stopped") if self.url else Msg("PicturePlayoff couldn't start"),
        }
        self.status.configure(text=self._text(texts[self.state]), fg=LIVE if self.state == READY else FLOOD)
        if self.state in (READY, FAILED):
            if self.state == READY and "qr" in self._pictures:
                self.code.configure(image=self._pictures["qr"])
                self.code.pack(pady=(px(16), px(8)))
                self.address.pack(padx=px(24))
            self.hint.pack(padx=px(32), pady=(px(8), 0))
            self.main_button.pack(padx=px(32), pady=(px(20), 0), fill="x")
        if self.state == READY:
            self.main_button.configure(text=self._text(Msg("Open in your browser")), command=self.open)
            self.stop_button.pack(padx=px(32), pady=(px(8), 0), fill="x")
            self.note.configure(text=self._text(Msg("Closing this window stops the game.")))
            self.note.pack(padx=px(32), pady=(px(10), 0))
        elif self.state == FAILED:
            self.main_button.configure(text=self._text(Msg("Show the log")), command=self.show_log)
        self.end.pack()

    def _appear(self) -> None:
        """In the middle of the screen, a little above its center."""
        if self.state == "gone":
            return
        self.root.update_idletasks()
        width, height = self.root.winfo_reqwidth(), self.root.winfo_reqheight()
        left = (self.root.winfo_screenwidth() - width) // 2
        top = max(0, (self.root.winfo_screenheight() - max(height, self._px(560))) * 2 // 5)
        self.root.geometry(f"+{left}+{top}")
        self.root.deiconify()
        with contextlib.suppress(Exception):
            _dark_title_bar(self.root)

    # -------------------------------------------------------------- what happens
    def start(self, options: argparse.Namespace) -> None:
        self.no_browser = options.no_browser
        self.run = Run(options, self.hear)
        threading.Thread(target=self.run, name="game", daemon=True).start()

    def hear(self, event: str, **facts: Any) -> None:
        self._news.put((event, facts))

    def _listen(self) -> None:
        with contextlib.suppress(queue.Empty):
            while True:
                event, facts = self._news.get_nowait()
                self._react(event, facts)
        if self.state != "gone":
            self.root.after(50, self._listen)

    def _react(self, event: str, facts: dict[str, Any]) -> None:
        self.url = facts.get("url") or self.url
        self.log_path = facts.get("log") or self.log_path
        if event == "running":  # another copy was quicker
            self._open_by_itself()
            self._leave()
        elif event == "ready" and self.state == STARTING:  # not when it was closed meanwhile
            join = facts.get("join") or []
            self._show_address(join[0] if join else "")
            self._become(READY)
            self.main_button.focus_set()
            self._open_by_itself()
        elif event == "failed":
            problem = str(facts.get("problem") or "")
            self.hint.configure(text=problem or self._text(Msg("Its log says why.")))
            self.exit_code = 1
            self._become(FAILED)
            self._appear()
        elif event == "stopped":
            self._leave()

    def _show_address(self, address: str) -> None:
        if address:
            from .qr import QrCode

            self._picture("qr", _qr_png(QrCode(address, ecl="M"), self._px(196)))
            self.address.configure(state="normal")
            self.address.delete(0, "end")
            self.address.insert(0, address)
            self.address.configure(state="readonly", width=max(28, len(address) + 2))
            hint = Msg("Players scan this code, or type the address in their browser. They need the same Wi-Fi as this computer.")
        else:
            hint = Msg("This computer isn't on a network, so nobody else can join yet.")
        self.hint.configure(text=self._text(hint))

    def _become(self, state: str) -> None:
        self.state = state
        self._draw()

    def open(self) -> None:
        with contextlib.suppress(Exception):
            webbrowser.open(self.url)

    def _open_by_itself(self) -> None:
        if not self.no_browser:
            self.open()

    def _return_key(self, event: Any) -> None:
        """Return presses the button that has the keyboard, or else the main one."""
        if self.state in (READY, FAILED):
            (self.stop_button if event.widget is self.stop_button else self.main_button).invoke()

    def show_log(self) -> None:
        if self.log_path:
            with contextlib.suppress(Exception):
                if os.name == "nt":
                    os.startfile(self.log_path)  # type: ignore[attr-defined]
                else:
                    subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", self.log_path])

    def close(self) -> None:
        """The window's × and its Stop button. A game being played is worth a question first."""
        if self.state == STOPPING:
            return
        if self.state == FAILED or self.run is None:
            self._leave()
            return
        if self.run.games_in_play() and not self._sure():
            return
        self._become(STOPPING)
        self.run.stop()
        self.root.after(int(QUIT_SECONDS * 1000), self._leave)

    def _sure(self) -> bool:
        from tkinter import messagebox

        return messagebox.askokcancel(
            self._text(Msg("Stop PicturePlayoff?")),
            self._text(Msg("A game is being played, and stopping ends it for everyone. Its finished rounds stay in the Gallery.")),
            icon="warning", default="cancel", parent=self.root,
        )

    def _leave(self) -> None:
        self.state = "gone"
        with contextlib.suppress(Exception):
            self.root.destroy()


def _png(path: Path, size: int) -> bytes:
    from PIL import Image

    with Image.open(path) as image:
        out = io.BytesIO()
        image.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS).save(out, "PNG")
        return out.getvalue()


def _qr_png(code: Any, size: int) -> bytes:
    """The code about ``size`` pixels wide, every square a whole number of pixels so that phones read it easily."""
    from PIL import Image

    border = 3
    side = code.size + 2 * border
    image = Image.new("L", (side, side), 255)
    for y in range(code.size):
        for x in range(code.size):
            if code.modules[y][x]:
                image.putpixel((x + border, y + border), 0)
    zoom = max(2, size // side)
    out = io.BytesIO()
    image.resize((side * zoom, side * zoom), Image.Resampling.NEAREST).save(out, "PNG")
    return out.getvalue()


def _dark_title_bar(root: Any) -> None:
    """The window's title bar in dark, like the rest of it (Windows 10 and 11)."""
    if os.name == "nt":
        import ctypes

        on = ctypes.c_int(1)
        frame = ctypes.c_void_p(int(root.wm_frame(), 16))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(frame, 20, ctypes.byref(on), ctypes.sizeof(on))
