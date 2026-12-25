"""``python -m pictureplayoff custom-ai``: the custom AI's commands, for the host's coding agent.

    custom-ai check [--job JOB] [--tasks] [--json]    check it as the Settings page does; exit 1 on failure
    custom-ai requests [--task NAME]                  a real request of a task or function (or the list of them)
    custom-ai rehearse [--rounds N] [--skip JOB]      a short game of three AI players on it: how it held up
    custom-ai new                                     make the folder, as the Settings page's button does

It opens the game's own database (for the keys typed in Settings) next to a running game, which keeps working: the
results go to the folder's ``.status/checks.json``, and the Settings page shows them within seconds.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys

from .. import config
from ..db import MIGRATIONS, Database
from ..db.repos import SettingsRepo
from ..settings import SettingsService, load_env_file
from .contract import JOBS
from .service import CustomAI, folder_for


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m pictureplayoff custom-ai",
                                     description="Check and set up PicturePlayoff's custom AI.")
    parser.add_argument("--data-dir", help="PicturePlayoff's data folder (default: this install's own).")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="Send real requests, the way the game does, and say what failed.")
    check.add_argument("--job", action="append", choices=JOBS, help="Only this job: text, pictures, voices, music or "
                       "videos.")
    check.add_argument("--tasks", action="store_true", help="Also send every one of the game's text requests.")
    check.add_argument("--json", action="store_true", help="Print the results as JSON.")
    requests = commands.add_parser("requests", help="Show a real request of a task, as the game makes it.")
    requests.add_argument("--task", help="The task, such as scene or vote (default: list them).")
    rehearse = commands.add_parser("rehearse", help="Play a short game on it with three AI players, and say how it "
                                   "went: how long each request took, and which failed.")
    rehearse.add_argument("--rounds", type=int, default=1, choices=(1, 2, 3), help="How many rounds (default 1).")
    rehearse.add_argument("--skip", action="append", choices=("voices", "music", "videos"),
                          help="Leave this job out (by default the game has every job that passed its check).")
    rehearse.add_argument("--minutes", type=float, default=30, help="Give up after this long (default 30).")
    rehearse.add_argument("--json", action="store_true", help="Print the results as JSON.")
    commands.add_parser("new", help="Make the custom AI folder, with AGENTS.md and the starting files.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logging.getLogger("pictureplayoff.custom_ai.adapter").setLevel(logging.INFO)
    logging.getLogger("pictureplayoff.settings").setLevel(logging.ERROR)  # notes about company keys, not for this
    env = {**load_env_file(config.env_file_candidates()), **os.environ}
    paths = config.Paths.from_data_dir(args.data_dir or env.get("PICTUREPLAYOFF_DATA_DIR") or None)
    db = Database(paths.db)
    db.migrate(MIGRATIONS)
    try:
        settings = SettingsService(SettingsRepo(db))
        custom = CustomAI(settings, folder_for(paths.data, settings.env))
        if args.command == "new":
            return _new(custom, paths.data)
        if not custom.exists():
            print(f"There's no custom AI folder yet ({custom.folder}). Make it in PicturePlayoff's Settings, or run: "
                  f"{custom.command()} new")
            return 1
        if args.command == "requests":
            return _requests(custom, args.task)
        if args.command == "rehearse":
            return _rehearse(custom, args)
        return _check(custom, args.job or list(JOBS), args.tasks, args.json)
    finally:
        db.close()


def _new(custom: CustomAI, data_dir: object) -> int:
    from .folder import create

    written = create(custom, data_dir)  # type: ignore[arg-type]
    print(f"The custom AI folder is ready: {custom.folder}")
    if written:
        print("Starting files: " + ", ".join(written))
    print("Next: open it in your coding agent and ask it to read AGENTS.md.")
    return 0


def _requests(custom: CustomAI, task: str | None) -> int:
    from .folder import job_requests
    from .tasks import TASKS

    functions = job_requests()
    if not task:
        for spec in TASKS.values():
            print(f"{spec.name}: {spec.about}")
        print(f"\nAnd the functions of voices, music and videos: {', '.join(functions)}")
        return 0
    if task not in TASKS and task not in functions:
        print(f"There's no task called {task}. The tasks: {', '.join(TASKS)}; the functions: {', '.join(functions)}")
        return 1
    path = custom.path("reference", "requests", f"{task}.json")
    if path.is_file():
        print(path.read_text(encoding="utf-8"))
        return 0
    from .folder import sample_requests

    print(json.dumps({**sample_requests(), **functions}.get(task, {}), indent=2, ensure_ascii=False))
    return 0


def _rehearse(custom: CustomAI, args: argparse.Namespace) -> int:
    from .rehearse import rehearse, report

    logging.getLogger("pictureplayoff").setLevel(logging.ERROR)  # the game's own notes: the report says what matters
    logging.getLogger("pictureplayoff.custom_ai.adapter").setLevel(logging.INFO)
    if not custom.can_play():
        print(f"{custom.missing_for_play()} Run: {custom.command()} check")
        return 1
    skipped = set(args.skip or [])
    features = {job: custom.job_ready(job) and job not in skipped for job in ("voices", "music", "videos")}
    say = (lambda _line: None) if args.json else (lambda line: print(line, flush=True))
    with_ = [job for job, on in features.items() if on]
    say(f"A {args.rounds}-round game on your custom AI" + (f", with {' and '.join(with_)}" if with_ else "")
        + ". It sends real requests, as a game does.")
    found = asyncio.run(rehearse(custom.path(), custom.secrets(), args.rounds, features["voices"], features["music"],
                                 features["videos"], args.minutes, say))
    if args.json:
        print(json.dumps(found.as_dict(), indent=2, ensure_ascii=False))
    else:
        print()
        for line in report(found):
            print(line)
    sys.stdout.flush()
    return 1 if found.problem else 0


def _check(custom: CustomAI, jobs: list[str], tasks: bool, as_json: bool) -> int:
    from .checks import run, summary

    say = (lambda _line: None) if as_json else (lambda line: print(line, flush=True))
    results = run(custom, jobs, tasks=tasks, say=say)
    loaded = custom.loaded()
    task_results = (custom.checks_file().get("tasks") or {}).get("results") if tasks else None
    failed = [job for job, check in results.items() if not check.ok]
    if tasks and isinstance(task_results, dict):
        failed += [name for name, result in task_results.items() if not result.get("ok")]
    if as_json:
        print(json.dumps({
            "ok": not failed and bool(results),
            "jobs": {job: check.as_dict() for job, check in results.items()},
            "tasks": task_results,
            "notes": list(loaded.notes),
        }, indent=2, ensure_ascii=False))
    else:
        print()
        for note in loaded.notes:
            print(f"note: {note}")
        if not results:
            print("custom_ai.json lists no jobs yet: add \"text\" and \"pictures\" to its \"jobs\".")
        for line in summary(results):
            print(line)
        for job, check in results.items():
            if not check.ok and check.trace:
                print(f"\n{job} traceback (the custom AI folder's files):\n{check.trace}")
        if isinstance(task_results, dict):
            passed = sum(1 for result in task_results.values() if result.get("ok"))
            print(f"\ntasks: {passed} of {len(task_results)} answered the way the game needs")
            for name, result in task_results.items():
                if not result.get("ok"):
                    print(f"  {name}: {result.get('message')}")
    sys.stdout.flush()
    return 1 if failed or not results else 0
