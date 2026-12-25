"""Command line entry point: ``python -m pictureplayoff`` or ``pictureplayoff``."""

from __future__ import annotations

import argparse
import logging
import os
import socket
import sys
import threading
import time
import webbrowser

from . import __version__, config, instances


def _enable_ansi() -> None:
    if os.name == "nt":  # turns on ANSI colors in the classic Windows console
        os.system("")


def _set_window_title() -> None:
    """Name the terminal window (or tab) after the game rather than the program running it."""
    if sys.stdout.isatty():
        _enable_ansi()
        print("\x1b]0;PicturePlayoff\x07", end="", flush=True)


def _banner(host: str, port: int, open_browser: bool, lan_urls: list[str]) -> None:
    # Wait until the server accepts connections, then print how to join.
    for _ in range(200):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                break
        except OSError:
            time.sleep(0.1)
    local_url = f"http://localhost:{port}"
    lines = ["", "  PicturePlayoff is running!", "", f"  On this computer:   {local_url}"]
    if lan_urls:
        lines.append(f"  On your network:    {lan_urls[0]}   <- open this on the players' devices")
        for extra in lan_urls[1:3]:
            lines.append(f"                      {extra}")
    elif host in ("127.0.0.1", "localhost"):
        lines.append("  Only this computer can join (started with --host 127.0.0.1).")
    print("\n".join(lines), flush=True)
    if lan_urls and sys.stdout.isatty():
        try:
            from .qr import QrCode

            _enable_ansi()
            print("\n  Scan to join:\n", flush=True)
            for row in QrCode(lan_urls[0], ecl="M").to_terminal(border=3).splitlines():
                print("  " + row, flush=True)
        except Exception:  # never let the banner break startup
            pass
    print("\n  Press Ctrl+C to stop the game server.\n", flush=True)
    if open_browser:
        try:
            webbrowser.open(local_url)
        except Exception:
            pass


def parse_options(arguments: list[str]) -> argparse.Namespace:
    from .settings import load_env_file

    # Settings from a .env file work like environment variables (real ones win).
    env = {**load_env_file(config.env_file_candidates()), **os.environ}
    parser = argparse.ArgumentParser(prog="pictureplayoff", description="Run the PicturePlayoff game server.")
    parser.add_argument("--host", default=env.get("PICTUREPLAYOFF_HOST", "0.0.0.0"),
                        help="Address to listen on (default 0.0.0.0 = whole local network; 127.0.0.1 = this computer only).")
    parser.add_argument("--port", type=int, default=int(env.get("PICTUREPLAYOFF_PORT") or 8000),
                        help="Port to listen on (default 8000; the next free port is used if it is busy).")
    parser.add_argument("--data-dir", default=env.get("PICTUREPLAYOFF_DATA_DIR"),
                        help="Where the database and pictures are stored (default: the data folder next to the code, "
                             "or your own app data folder when PicturePlayoff was installed).")
    parser.add_argument("--no-browser", action="store_true", help="Do not open a browser window on start.")
    parser.add_argument("--reload", action="store_true", help="Restart when code changes (for development).")
    parser.add_argument("--log-level", default=env.get("PICTUREPLAYOFF_LOG_LEVEL", "info"),
                        choices=["critical", "error", "warning", "info", "debug"])
    parser.add_argument("--stop", action="store_true",
                        help="Stop the PicturePlayoff that is running with this data folder, then exit.")
    parser.add_argument("--version", action="version", version=f"PicturePlayoff {__version__}")
    # Show a game that already runs, or exit with code 3 without starting one.
    parser.add_argument("--open-if-running", action="store_true", help=argparse.SUPPRESS)
    # How the installed copies run it, without a terminal (desktop.py): in a window of its own (Windows), or for the
    # Mac app, which has the window.
    parser.add_argument("--window", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--app", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args(arguments)
    options.public_url = env.get("PICTUREPLAYOFF_PUBLIC_URL", "")
    return options


def main(argv: list[str] | None = None) -> None:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments[:1] == ["custom-ai"]:  # the custom AI's commands, for the host's coding agent (custom_ai/cli.py)
        from .custom_ai.cli import main as custom_ai

        # The adapter's calls run in daemon threads, so one that never returned doesn't keep the command from ending.
        raise SystemExit(custom_ai(arguments[1:]))
    if "--window" in arguments:  # an installed copy on Windows, with no console to say that something is wrong
        from .desktop import open_console, run_in_window

        run_in_window(lambda: parse_options(arguments))  # it comes back only when no window can be drawn here
        open_console()

    args = parse_options(arguments)
    if args.stop:
        raise SystemExit(_stop(args))
    try:
        import uvicorn

        from . import serving
    except ImportError:
        print("Missing dependencies. Run: pip install -r requirements.txt", file=sys.stderr)
        raise SystemExit(1) from None

    if args.app:
        from .desktop import run_for_app

        run_for_app(args)

    paths = config.Paths.from_data_dir(args.data_dir)
    port, running = instances.pick_port(args.host, args.port, paths.data)
    if args.open_if_running and not running:
        raise SystemExit(3)
    if running:
        url = f"http://localhost:{port}"
        print(f"PicturePlayoff is already running on this computer: {url}")
        if not args.no_browser:
            print("Opening it in your browser.")
            webbrowser.open(url)
        return
    if port != args.port:
        print(f"Port {args.port} is busy, using {port} instead.")
    _set_window_title()
    os.environ["PICTUREPLAYOFF_DATA_DIR"] = str(paths.data)
    os.environ["PICTUREPLAYOFF_PORT"] = str(port)

    logging.basicConfig(level=args.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    urls = instances.join_urls(args.host, port, args.public_url)
    threading.Thread(target=_banner, args=(args.host, port, not args.no_browser, urls), daemon=True).start()
    if args.reload:  # Uvicorn runs the game in a second process, and starts it again whenever the code changes
        uvicorn.run(
            "pictureplayoff.app:create_app",
            factory=True,
            host=args.host,
            port=port,
            reload=True,
            reload_dirs=[str(config.PACKAGE_DIR)],
            log_level=args.log_level,
            access_log=args.log_level == "debug",
            timeout_graceful_shutdown=3,
        )
        return
    server = serving.GameServer(args.host, port, args.log_level)
    server.stop_with_the_terminal()
    server.run()
    serving.leave()


def _stop(args: argparse.Namespace) -> int:
    stopped = instances.stop_running(args.port, config.data_folder(args.data_dir))
    if stopped is None:
        print("PicturePlayoff isn't running.")
    elif stopped:
        print("PicturePlayoff has stopped.")
    else:
        print("PicturePlayoff is running, but it can't be stopped from here. Close its window instead.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    main()
