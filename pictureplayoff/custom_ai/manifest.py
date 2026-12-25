"""custom_ai.json: what a custom AI does, the keys it needs and its limits.

JSON, because the game still runs on Python 3.10, which has no TOML reader. ``read`` turns the file into a
``Manifest``, or raises ``ManifestError`` with one plain sentence per problem, naming the field. Fields it doesn't know
are kept as notes, not errors, so a folder made for a newer version still loads.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .contract import CONTRACT, JOBS, LATER_JOBS, MUSIC, PICTURES, SUPPORTED_CONTRACTS, TEXT, VIDEOS, VOICES

FILE_NAME = "custom_ai.json"
MAX_AT_ONCE = 16
TIMEOUTS = (5, 3600)  # the shortest and longest a job may wait for one request, in seconds
DEFAULT_TIMEOUTS = {TEXT: 120, PICTURES: 300, VOICES: 60, MUSIC: 300, VIDEOS: 1800}
MAX_PEOPLE_PHOTOS = 16
SECONDS = {MUSIC: (5, 180), VIDEOS: (2, 60)}  # the shortest and longest piece of music and winner video, in seconds
DEFAULT_SECONDS = {MUSIC: 30, VIDEOS: 8}
# What the lobby's estimate can count, in US dollars.
PRICES = ("text_per_million_tokens", "picture", "voice_per_thousand_characters", "music_per_minute", "video_per_second")
# What each job's settings may say besides "at_once" and "timeout".
JOB_SETTINGS = {TEXT: ("sees_pictures",), PICTURES: ("people_photos",), VOICES: ("audio_tags",), MUSIC: ("seconds",),
                VIDEOS: ("seconds", "people_photos")}
SECRET_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,39}$")
MAX_SECRETS = 8


class ManifestError(ValueError):
    """custom_ai.json is missing or wrong: one sentence per problem."""

    def __init__(self, problems: list[str]):
        super().__init__(" ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Job:
    at_once: int = 1  # how many requests at the same time (a single-GPU server takes one)
    timeout: float = 120  # how long to wait for one request, in seconds
    sees_pictures: bool = False  # text: whether the model can look at images
    people_photos: int = 0  # pictures and videos: how many people's photos one request can take
    audio_tags: bool = False  # voices: whether speak() acts out tags such as [laughs]
    seconds: int = 0  # music and videos: how long each one is


@dataclass(frozen=True)
class Secret:
    name: str
    label: str
    link: str = ""


@dataclass(frozen=True)
class Manifest:
    contract: int = CONTRACT
    name: str = ""
    jobs: dict[str, Job] = field(default_factory=dict)
    secrets: tuple[Secret, ...] = ()
    options: dict[str, Any] = field(default_factory=dict)
    prices: dict[str, float] = field(default_factory=dict)
    local: bool = False  # everything runs on this computer: the lobby says "free on this computer"
    notes: tuple[str, ...] = ()  # things it ignored, for the check to show

    def offers(self, job: str) -> bool:
        return job in self.jobs

    def job(self, job: str) -> Job:
        return self.jobs.get(job) or Job(timeout=DEFAULT_TIMEOUTS.get(job, 120), seconds=DEFAULT_SECONDS.get(job, 0))


def read(path: Path) -> Manifest:
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ManifestError([f"There's no {FILE_NAME} in the custom AI folder."]) from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ManifestError([f"{FILE_NAME} can't be read: {exc}"]) from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ManifestError([f"{FILE_NAME} isn't valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})."]) from exc
    return parse(data)


def parse(data: Any) -> Manifest:
    if not isinstance(data, dict):
        raise ManifestError([f"{FILE_NAME} must be one JSON object."])
    problems: list[str] = []
    notes: list[str] = []
    contract = data.get("contract", CONTRACT)
    if contract not in SUPPORTED_CONTRACTS:
        problems.append(
            f"{FILE_NAME} is for custom AI contract {contract}, and this version of PicturePlayoff reads contract "
            f"{', '.join(str(number) for number in SUPPORTED_CONTRACTS)}. AGENTS.md says what changed."
        )
    name = data.get("name", "")
    if not isinstance(name, str):
        problems.append('"name" must be text.')
        name = ""
    jobs = _jobs(data.get("jobs", {}), problems, notes)
    secrets = _secrets(data.get("secrets", []), problems)
    options = data.get("options", {})
    if not isinstance(options, dict):
        problems.append('"options" must be an object of names and values.')
        options = {}
    prices = _prices(data.get("prices", {}), problems, notes)
    local = data.get("local", False)
    if not isinstance(local, bool):
        problems.append('"local" must be true or false.')
        local = False
    known = {"contract", "name", "jobs", "secrets", "options", "prices", "local"}
    notes += [f'"{key}" isn\'t something this version reads: it\'s ignored.' for key in data if key not in known]
    if problems:
        raise ManifestError(problems)
    return Manifest(
        contract=int(contract), name=name.strip()[:60], jobs=jobs, secrets=secrets, options=dict(options),
        prices=prices, local=local, notes=tuple(notes),
    )


def _whole(value: Any, low: int, high: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _number(value: Any, low: float, high: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high


def _jobs(raw: Any, problems: list[str], notes: list[str]) -> dict[str, Job]:
    if not isinstance(raw, dict):
        problems.append('"jobs" must be an object, such as {"text": {}, "pictures": {}}.')
        return {}
    jobs: dict[str, Job] = {}
    for name, settings in raw.items():
        if name in LATER_JOBS:
            notes.append(f'"jobs.{name}": this version of PicturePlayoff doesn\'t use custom {name} yet: it\'s ignored.')
            continue
        if name not in JOBS:
            problems.append(f'"jobs.{name}" isn\'t a job. The jobs are: {", ".join(JOBS)}.')
            continue
        if not isinstance(settings, dict):
            problems.append(f'"jobs.{name}" must be an object, such as {{"at_once": 1}}.')
            continue
        where = f"jobs.{name}"
        job = Job(timeout=DEFAULT_TIMEOUTS[name])
        at_once = settings.get("at_once", job.at_once)
        if not _whole(at_once, 1, MAX_AT_ONCE):
            problems.append(f'"{where}.at_once" must be a whole number from 1 to {MAX_AT_ONCE}.')
            at_once = job.at_once
        timeout = settings.get("timeout", job.timeout)
        if not _number(timeout, *TIMEOUTS):
            problems.append(f'"{where}.timeout" must be a number of seconds from {TIMEOUTS[0]} to {TIMEOUTS[1]}.')
            timeout = job.timeout
        sees = settings.get("sees_pictures", False)
        if name == TEXT and not isinstance(sees, bool):
            problems.append(f'"{where}.sees_pictures" must be true or false.')
            sees = False
        photos = settings.get("people_photos", 0)
        if name in (PICTURES, VIDEOS) and not _whole(photos, 0, MAX_PEOPLE_PHOTOS):
            problems.append(f'"{where}.people_photos" must be a whole number from 0 to {MAX_PEOPLE_PHOTOS}.')
            photos = 0
        tags = settings.get("audio_tags", False)
        if name == VOICES and not isinstance(tags, bool):
            problems.append(f'"{where}.audio_tags" must be true or false.')
            tags = False
        seconds = settings.get("seconds", DEFAULT_SECONDS.get(name, 0))
        if name in SECONDS and not _whole(seconds, *SECONDS[name]):
            low, high = SECONDS[name]
            problems.append(f'"{where}.seconds" must be a whole number of seconds from {low} to {high}.')
            seconds = DEFAULT_SECONDS[name]
        allowed = {"at_once", "timeout", *JOB_SETTINGS[name]}
        notes += [f'"{where}.{key}" isn\'t something this version reads: it\'s ignored.' for key in settings
                  if key not in allowed]
        jobs[name] = Job(
            at_once=int(at_once), timeout=float(timeout),
            sees_pictures=bool(sees) if name == TEXT else False,
            people_photos=int(photos) if name in (PICTURES, VIDEOS) else 0,
            audio_tags=bool(tags) if name == VOICES else False,
            seconds=int(seconds) if name in SECONDS else 0,
        )
    return jobs


def _secrets(raw: Any, problems: list[str]) -> tuple[Secret, ...]:
    if not isinstance(raw, list):
        problems.append('"secrets" must be a list, such as [{"name": "venice_key", "label": "Venice API key"}].')
        return ()
    secrets: list[Secret] = []
    for index, item in enumerate(raw[:MAX_SECRETS]):
        if not isinstance(item, dict):
            problems.append(f'"secrets[{index}]" must be an object with a "name" and a "label".')
            continue
        name = item.get("name")
        if not isinstance(name, str) or not SECRET_NAME.match(name):
            problems.append(f'"secrets[{index}].name" must be a short name of letters, digits and _, such as venice_key.')
            continue
        if any(secret.name == name for secret in secrets):
            problems.append(f'"secrets" lists {name} twice.')
            continue
        label = item.get("label", name)
        link = item.get("link", "")
        if not isinstance(label, str) or not isinstance(link, str):
            problems.append(f'"secrets[{index}]": "label" and "link" must be text.')
            continue
        if link and not link.startswith(("https://", "http://")):
            problems.append(f'"secrets[{index}].link" must be a web address.')
            link = ""
        secrets.append(Secret(name=name, label=label.strip()[:60] or name, link=link.strip()))
    if len(raw) > MAX_SECRETS:
        problems.append(f'"secrets" can list {MAX_SECRETS} keys at most.')
    return tuple(secrets)


def _prices(raw: Any, problems: list[str], notes: list[str]) -> dict[str, float]:
    if not isinstance(raw, dict):
        problems.append('"prices" must be an object, such as {"picture": 0.01}.')
        return {}
    prices: dict[str, float] = {}
    for key, value in raw.items():
        if key not in PRICES:
            notes.append(f'"prices.{key}" isn\'t a price this version counts: it\'s ignored.')
            continue
        if not _number(value, 0, 1000):
            problems.append(f'"prices.{key}" must be a number of US dollars, 0 or more.')
            continue
        prices[key] = float(value)
    return prices
