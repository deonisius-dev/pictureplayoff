"""The custom AI folder's files: the ones the game writes and rewrites, and the starting ones it writes once.

| File | Whose | What |
| --- | --- | --- |
| ``AGENTS.md``, ``CLAUDE.md`` | the game's | the brief for the host's coding agent; CLAUDE.md imports it (Claude Code reads AGENTS.md by itself only when no CLAUDE.md is in the folder or above it, and a source checkout has the game's own above ``data/``) |
| ``README.md`` | the game's | for the host: what the folder is |
| ``reference/`` | the game's | the contract, every task (``tasks.md``) and a real request of each (``requests/``), made with the demo AI, and a request of each voices, music and videos function |
| ``examples/`` | the game's | recipes to copy from |
| ``adapter.py``, ``custom_ai.json``, ``NOTES.md``, ``prompts/`` | the host's | written once, to start from; never again |

The game's files are written again whenever the game's version changes (``refresh``, at every start), so they always
match the game that reads the folder: the way Next.js keeps its users' agents on the docs of the version they have.
"""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path
from typing import Any

from .. import __version__, config
from ..providers.demo_provider import DemoTextProvider
from . import samples
from .contract import CONTRACT
from .prompt_files import FOLDER as PROMPTS
from .service import ADAPTER_FILE, STATUS_DIR, CustomAI
from .tasks import TASKS, inputs_of

log = logging.getLogger(__name__)

TEMPLATES = Path(__file__).resolve().parent / "templates"
CONTRACT_SOURCE = Path(__file__).resolve().parent / "contract.py"
STARTERS = (ADAPTER_FILE, "custom_ai.json", "NOTES.md")
STAMP = "game-files.json"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def agents_md(custom: CustomAI, data_dir: Path | None) -> str:
    """AGENTS.md for this install: its folder, and the check command with its own Python."""
    command = custom.command()
    if data_dir is not None and data_dir.resolve() != config.default_data_dir().resolve():
        command += f' --data-dir "{data_dir}"'
    text = (TEMPLATES / "AGENTS.md").read_text(encoding="utf-8")
    for marker, value in (("{{VERSION}}", __version__), ("{{CONTRACT}}", str(CONTRACT)),
                          ("{{FOLDER}}", str(custom.folder)), ("{{COMMAND}}", command)):
        text = text.replace(marker, value)
    return text


class _Recorder(DemoTextProvider):
    """The demo AI, keeping the first request of each task it answers and its answer."""

    def __init__(self) -> None:
        super().__init__(None)
        self.requests: dict[str, dict[str, Any]] = {}

    def generate(self, prompt: str, **kwargs: Any) -> str:
        answer = super().generate(prompt, **kwargs)
        task = str(kwargs.get("task") or "")
        if task and task not in self.requests:
            spec = TASKS.get(task)
            self.requests[task] = {
                "task": task,
                "about": spec.about if spec else "",
                "json": bool(spec and spec.json) or bool(kwargs.get("json_mode")),
                "schema": spec.answer if spec else None,
                "system": kwargs.get("system") or "",
                "prompt": prompt,
                "images": [
                    {"label": image.label, "alt": image.alt, "mime_type": image.mime_type, "bytes": len(image.data)}
                    for image in kwargs.get("images") or []
                ],
                "temperature": kwargs.get("temperature"),
                "inputs": dict(kwargs.get("inputs") or {}),
                "demo_answer": answer,
            }
        return answer


def sample_requests() -> dict[str, dict[str, Any]]:
    """A real request of every task, as the game makes it, answered by the demo AI."""
    recorder = _Recorder()
    for task, sample in samples.SAMPLES.items():
        try:
            sample(recorder)
        except Exception as error:  # a reference that can't be made never stops the rest
            log.warning("The sample %s request couldn't be made: %s", task, error)
    return recorder.requests


def job_requests() -> dict[str, dict[str, Any]]:
    """A request of each voices, music and videos function, as the game makes them (the checks' own), with what it
    returns. Bytes are described, not included."""
    from dataclasses import asdict

    from . import checks
    from .contract import MusicPart, MusicRequest, Speech, VoiceDesign, VoiceSample

    plan = checks.MUSIC_PLAN
    picture = {"data": "<the winning picture's bytes: PNG, JPEG or WebP, 4:3>", "mime_type": "image/png",
               "label": "image 1", "alt": checks.SCENE}
    sample = asdict(VoiceSample(name="PicturePlayoff Captain Biscuit", audio=b""))
    sample["audio"] = "<a recording's bytes: about a minute of speech>"
    return {
        "design_voice": {"request": asdict(VoiceDesign(
            name="PicturePlayoff Captain Biscuit", description=checks.VOICE_DESCRIPTION, language="English",
            sample_text="Hi, Captain Biscuit here. Let's see whose picture takes the crown tonight.",
        )), "returns": "a voice id that speak() understands, as text"},
        "speak": {"request": asdict(Speech(voice_id="<what design_voice() returned>", text=checks.TAGGED_LINE,
                                           language="English")),
                  "returns": "MP3, WAV or M4A bytes (the text has [tags] only with \"audio_tags\": true)"},
        "clone_voice": {"request": sample, "returns": "a voice id that speak() understands, as text"},
        "delete_voice": {"request": {"voice_id": "<a voice id>", "name": ""}, "returns": "True when it was deleted"},
        "compose": {"request": asdict(MusicRequest(
            prompt=plan.prompt, seconds=30, title=plan.title, tone=plan.tone, styles=tuple(plan.styles),
            avoid=tuple(plan.avoid), parts=tuple(MusicPart(part.name, part.seconds, tuple(part.styles), part.voices)
                                                 for part in plan.sections),
        )), "returns": "MP3, WAV or M4A bytes, about 30 seconds long"},
        "film": {"request": {"prompt": checks.VIDEO_PROMPT, "picture": picture, "frame": "start", "people": [],
                             "seconds": 8},
                 "returns": "MP4 bytes (H.264 plays on every screen)"},
    }


def tasks_md() -> str:
    lines = [
        "# The game's AI text requests",
        "",
        f"Written by PicturePlayoff {__version__}. `requests/<task>.json` has a real request of each, as the game makes "
        "it, with the demo AI's answer. A prompt file can use a task's inputs by name (`${name}`), and `${prompt}` "
        "(`${system}` in a system file) for the game's own text.",
        "",
        "| Task | What it's for | The answer | Pictures attached |",
        "| --- | --- | --- | --- |",
    ]
    for task in TASKS.values():
        answer = "JSON: " + ", ".join(f"`{key}`" for key in task.answer["properties"]) if task.answer else "plain text"
        lines.append(f"| `{task.name}` | {task.about} | {answer} | {'yes' if task.pictures else ''} |")
    lines += ["", "## Inputs", ""]
    for task in TASKS.values():
        lines.append(f"- `{task.name}`: " + ", ".join(f"`${{{name}}}`" for name in inputs_of(task.name)))
    return "\n".join(lines) + "\n"


def write_game_files(custom: CustomAI, data_dir: Path | None) -> None:
    folder = custom.path()
    _write(folder / "AGENTS.md", agents_md(custom, data_dir))
    _write(folder / "CLAUDE.md", "@AGENTS.md\n")
    _write(folder / "README.md", (TEMPLATES / "README.md").read_text(encoding="utf-8"))
    reference = folder / "reference"
    if reference.is_dir():
        shutil.rmtree(reference)
    _write(reference / "contract.py", CONTRACT_SOURCE.read_text(encoding="utf-8"))
    _write(reference / "tasks.md", tasks_md())
    for task, request in {**sample_requests(), **job_requests()}.items():
        _write(reference / "requests" / f"{task}.json", json.dumps(request, indent=2, ensure_ascii=False) + "\n")
    examples = folder / "examples"
    if examples.is_dir():
        shutil.rmtree(examples)
    shutil.copytree(TEMPLATES / "examples", examples, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    _write(folder / STATUS_DIR / STAMP, json.dumps({"version": __version__, "contract": CONTRACT}) + "\n")


def create(custom: CustomAI, data_dir: Path | None) -> list[str]:
    """Make the folder with everything in it. Returns the starting files it wrote (an existing one is kept)."""
    folder = custom.path()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / PROMPTS).mkdir(exist_ok=True)
    written = []
    for name in STARTERS:
        target = folder / name
        if not target.exists():
            shutil.copyfile(TEMPLATES / name, target)
            written.append(name)
    write_game_files(custom, data_dir)
    return written


def refresh(custom: CustomAI, data_dir: Path | None) -> bool:
    """Write the game's files again when this version of the game hasn't yet. Returns whether it did."""
    if not custom.exists():
        return False
    try:
        stamp = json.loads(custom.path(STATUS_DIR, STAMP).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        stamp = {}
    agents = custom.path("AGENTS.md")
    current = agents.is_file() and agents.read_text(encoding="utf-8") == agents_md(custom, data_dir)
    if isinstance(stamp, dict) and stamp.get("version") == __version__ and current:
        return False
    write_game_files(custom, data_dir)
    return True
