"""Running the game server: whoever starts it, and however it's stopped.

A terminal runs it (``__main__``), and so do the window of an installed Windows copy and the Mac app (``desktop``). It's
stopped by Ctrl+C, by closing the terminal, by a button in the window, the app or Settings, or by an installer that has
to replace its files (``--stop``). All of them end the same way: open pages hear that the game has stopped, everything is
saved, and the process is gone in about a second, whatever the AI was doing.
"""

from __future__ import annotations

import contextlib
import logging
import os
import signal
import socket
import sys
import threading
from collections.abc import Callable
from typing import Any, NoReturn

import uvicorn

CONSOLE_CLOSE_SECONDS = 4.5  # Windows ends a program 5 s after its console window is closed


class _Uvicorn(uvicorn.Server):
    """Uvicorn, telling the open pages first: it waits for their live connections, which never end by themselves."""

    on_ready: Callable[[], None] | None = None

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if self.started and self.on_ready is not None:
            self.on_ready()

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        self.config.app.state.ctx.hub.close()  # type: ignore[union-attr]
        await super().shutdown(sockets=sockets)


class GameServer:
    """One run of the game server. ``run`` serves until ``stop`` (from any thread), Ctrl+C or a signal."""

    def __init__(self, host: str, port: int, log_level: str = "info", console: bool = True,
                 on_ready: Callable[[], None] | None = None):
        from .app import create_app  # it opens the database: a folder that can't be written fails here

        self.app = create_app()
        self.ctx = self.app.state.ctx
        self.ctx.stop = self.stop
        self.stopped = threading.Event()
        # Without a console, the server's own lines go where the game's go: the log file.
        logs: dict[str, Any] = {} if console else {"log_config": None}
        self._server = _Uvicorn(uvicorn.Config(
            self.app,
            host=host,
            port=port,
            log_level=log_level,
            access_log=log_level == "debug",  # one line per request is only useful when debugging
            timeout_graceful_shutdown=3,
            **logs,
        ))
        self._server.on_ready = on_ready

    @property
    def started(self) -> bool:
        return self._server.started

    def run(self) -> None:
        """SystemExit when the server can't start (another program took the port meanwhile)."""
        try:
            self._server.run()
        except KeyboardInterrupt:  # Ctrl+C: by now the server has closed down properly
            pass
        finally:
            self.stopped.set()
        if not self.started:
            raise SystemExit(3)

    def stop(self) -> None:
        self._server.should_exit = True

    def stop_with_the_terminal(self) -> None:
        """Closing the terminal window stops the game like Ctrl+C does, instead of cutting it off."""
        if hasattr(signal, "SIGHUP"):
            if signal.getsignal(signal.SIGHUP) != signal.SIG_IGN:  # started with nohup, it's meant to go on
                signal.signal(signal.SIGHUP, lambda *_: self.stop())
        elif os.name == "nt":
            with contextlib.suppress(Exception):  # stopping abruptly is safe too: the game saves as it goes
                self._stop_with_the_console()

    def _stop_with_the_console(self) -> None:
        import ctypes

        closing = {2, 5, 6}  # the window was closed, the person signs out, Windows shuts down

        @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)  # type: ignore[attr-defined]
        def handler(event: int) -> int:
            if event not in closing:
                return 0  # Ctrl+C is Python's to handle
            self.stop()
            self.stopped.wait(CONSOLE_CLOSE_SECONDS)
            return 1

        self._console_handler = handler  # Windows keeps calling it: it must not be garbage collected
        ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, 1)  # type: ignore[attr-defined]


def leave(code: int = 0) -> NoReturn:
    """End the process at once, after the server has stopped and everything is saved. A normal exit would wait for the
    threads of AI calls still under way, and an answer (or a finished video) can take minutes."""
    logging.shutdown()
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.flush()
    os._exit(code)
