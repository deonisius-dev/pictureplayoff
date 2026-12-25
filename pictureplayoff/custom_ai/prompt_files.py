"""A custom AI's own prompts: the files in its folder's ``prompts/``, which wrap or replace the game's.

| File | Applies to |
| --- | --- |
| ``prompts/<task>.md`` | the request of that task |
| ``prompts/<task>.system.md`` | its system part (chat lines and the Lounge have one) |
| ``prompts/_all.md``, ``prompts/_all.system.md`` | every text request, after the task's own file |
| ``prompts/picture.md``, ``prompts/portrait.md`` | pictures and portraits |

A file with ``${prompt}`` (``${system}`` in a system file) wraps the game's own text: it goes where the placeholder is.
A file without it replaces the game's text, filled in from the task's inputs (``tasks.inputs_of``) by name. ``_all``
files and picture files always wrap. The placeholders are Python's ``string.Template``: ``$name`` or ``${name}``, and
``$$`` for a dollar sign, so the braces of a JSON example stay as they are.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from string import Template

from ..i18n import Msg
from .contract import PICTURES, TEXT
from .tasks import TASKS, inputs_of

FOLDER = "prompts"
ALL = "_all"
PICTURE_FILES = {"picture": ("prompt", "style"), "portrait": ("prompt",)}


class PromptFileError(ValueError):
    """A prompt file that can't be used, said so the host's coding agent can fix it."""


def placeholders(text: str) -> list[str]:
    """The names a template uses, in order, each once (``Template.get_identifiers`` is Python 3.11+)."""
    names: list[str] = []
    for match in Template.pattern.finditer(text):
        name = match.group("named") or match.group("braced")
        if match.group("invalid") is not None:
            raise PromptFileError("has a $ that isn't a placeholder: write $$ for a dollar sign")
        if name and name not in names:
            names.append(name)
    return names


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise PromptFileError(f"{FOLDER}/{path.name} can't be read: {exc}") from exc


def _names(text: str, where: str) -> list[str]:
    try:
        return placeholders(text)
    except PromptFileError as exc:
        raise PromptFileError(f"{where} {exc}.") from exc


def _fill(path: Path, part: str, current: str, inputs: dict[str, str], task: str) -> str:
    """A task's own prompt file applied: it wraps ``current`` when it has ``${part}``, else replaces it."""
    text = _read(path)
    if text is None:
        return current
    where = f"{FOLDER}/{path.name}"
    names = _names(text, where)
    values = {part: current, **{name: value for name, value in inputs.items() if name != part}}
    unknown = [name for name in names if name not in values]
    if unknown:
        raise PromptFileError(
            f"{where} uses {', '.join(f'${{{name}}}' for name in unknown)}, which the {task} request doesn't have. "
            f"It has: {', '.join(f'${{{name}}}' for name in values)}."
        )
    return Template(text).substitute(values).strip()


def _wrap(path: Path, part: str, current: str) -> str:
    """An ``_all`` file applied: it always wraps, and can only use ``${part}`` (every request has other inputs)."""
    text = _read(path)
    if text is None:
        return current
    where = f"{FOLDER}/{path.name}"
    names = _names(text, where)
    if part not in names:
        raise PromptFileError(f"{where} must contain ${{{part}}}: it adds to every request's {part}, where that goes.")
    others = [name for name in names if name != part]
    if others:
        raise PromptFileError(
            f"{where} uses {', '.join(f'${{{name}}}' for name in others)}: an {ALL} file can only use ${{{part}}}, "
            "since every request has other inputs."
        )
    return Template(text).substitute({part: current}).strip()


def apply_text(folder: Path, task: str, prompt: str, system: str, inputs: dict[str, str]) -> tuple[str, str]:
    """A text request's prompt and system part with the folder's prompt files applied."""
    directory = folder / FOLDER
    if not directory.is_dir():
        return prompt, system
    if task in TASKS:
        prompt = _fill(directory / f"{task}.md", "prompt", prompt, inputs, task)
        system = _fill(directory / f"{task}.system.md", "system", system, inputs, task)
    prompt = _wrap(directory / f"{ALL}.md", "prompt", prompt)
    system = _wrap(directory / f"{ALL}.system.md", "system", system)
    return prompt, system


def apply_picture(folder: Path, kind: str, prompt: str, style: str) -> tuple[str, str]:
    """A picture's prompt and art style with ``prompts/picture.md`` (or ``portrait.md``) applied. A file that places
    ``${style}`` itself takes the style into the prompt, so the request's ``style`` is empty then."""
    text = _read(folder / FOLDER / f"{kind}.md")
    if text is None:
        return prompt, style
    where = f"{FOLDER}/{kind}.md"
    names = _names(text, where)
    allowed = PICTURE_FILES.get(kind, ("prompt",))
    if "prompt" not in names:
        raise PromptFileError(f"{where} must contain ${{prompt}}: it's what to paint.")
    unknown = [name for name in names if name not in allowed]
    if unknown:
        raise PromptFileError(
            f"{where} uses {', '.join(f'${{{name}}}' for name in unknown)}. It can use "
            f"{', '.join(f'${{{name}}}' for name in allowed)}."
        )
    filled = Template(text).substitute(prompt=prompt, style=style).strip()
    return filled, "" if "style" in names else style


@dataclass(frozen=True)
class Review:
    """What's wrong with a folder's prompt files, found without sending anything."""

    # By job (TEXT or PICTURES): files that would fail every request they apply to, such as a placeholder the
    # request doesn't have. They stop that job until they're fixed.
    errors: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # Files no request reads: a name no task has (a typo, or a task an update renamed). Only a warning.
    unused: tuple[str, ...] = ()


def review(folder: Path) -> Review:
    """Try every file in the folder's ``prompts/`` the way its requests would use it. The game's own update can
    rename a task or its inputs, so this runs each time the folder loads, not only when someone checks it."""
    directory = folder / FOLDER
    if not directory.is_dir():
        return Review()
    errors: dict[str, list[str]] = {}
    unused: list[str] = []
    for path in sorted(directory.iterdir()):
        if path.is_dir() or path.name.startswith("."):
            continue
        where = f"{FOLDER}/{path.name}"
        if path.suffix != ".md":
            unused.append(Msg("{file} isn't used: prompt files end in .md.", file=where))
            continue
        stem = path.name[: -len(".md")]
        system = stem.endswith(".system")
        task = stem[: -len(".system")] if system else stem
        part = "system" if system else "prompt"
        job = PICTURES if task in PICTURE_FILES and not system else TEXT
        try:
            if job == PICTURES:
                apply_picture(folder, task, "", "")
            elif task == ALL:
                _wrap(path, part, "")
            elif task not in TASKS:
                unused.append(Msg("{file} isn't used: no request is called {task}. reference/tasks.md lists them.",
                                  file=where, task=task))
            else:
                _fill(path, part, "", {name: "" for name in inputs_of(task)}, task)
        except PromptFileError as exc:
            errors.setdefault(job, []).append(str(exc))
    return Review({job: tuple(found) for job, found in errors.items()}, tuple(unused))
