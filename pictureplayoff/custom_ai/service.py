"""The game's side of a custom AI: its folder, loading its adapter, calling it, and what its checks found.

- **The folder** is ``custom-ai`` in the data folder, or ``PICTUREPLAYOFF_CUSTOM_AI_DIR`` (only this computer's
  environment or ``.env`` sets it: no request can move it).
- **Its signature** is a hash of every file that changes what it does (custom_ai.json, its code, its prompt files),
  the saved keys and the game's version. A check is good for the signature it ran with, so the Settings page shows
  "Changed" as soon as a file is edited ("Game updated" after an update: each check keeps the version it ran on), and
  a game only starts on a custom AI that passed as it is now.
- **Its prompt files** are tried each time the folder loads (``prompt_files.review``): a file that would fail its
  requests stops its job at once, since the game's own update can rename the inputs a file uses.
- **Loading** runs ``adapter.py`` as a package under a name made from the signature: the adapter can import its own
  modules (``from . import comfy``), nothing clashes with the game's, and a changed folder loads fresh. It never uses
  ``importlib.reload``, which keeps old globals.
- **Calls** run in this service's own threads, at most ``at_once`` at a time per job, and the game waits ``timeout``
  seconds. A call that never returns can't be stopped (Python can't stop a thread): the game gives up on it.
- **Errors** become the game's provider errors, and the keys' values are scrubbed from every message.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import logging
import os
import re
import sys
import threading
import time
import traceback
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

from .. import __version__, config
from ..i18n import Msg
from ..providers.base import (
    NO_ACCESS,
    NO_BALANCE,
    STANDING_PROBLEMS,
    UNREACHABLE,
    WRONG_KEY,
    ContentBlocked,
    ProviderError,
    TransientProviderError,
    VoiceNotFound,
)
from ..util import now_iso
from . import contract, prompt_files
from .contract import (
    CONTRACT,
    JOBS,
    MUSIC,
    PICTURES,
    REQUIRED_JOBS,
    TEXT,
    VIDEOS,
    VOICES,
    Busy,
    Context,
    Failed,
    Refused,
    UnknownVoice,
)
from .manifest import FILE_NAME, Manifest, ManifestError
from .manifest import read as read_manifest

if TYPE_CHECKING:
    from ..settings import SettingsService

log = logging.getLogger(__name__)
adapter_log = logging.getLogger("pictureplayoff.custom_ai.adapter")

FOLDER_NAME = "custom-ai"
FOLDER_VARIABLE = "PICTUREPLAYOFF_CUSTOM_AI_DIR"
ADAPTER_FILE = "adapter.py"
STATUS_DIR = ".status"
CHECKS_FILE = "checks.json"
# The folder's files the game writes and rewrites (folder.py): never part of what the custom AI does.
GAME_FILES = ("AGENTS.md", "CLAUDE.md", "README.md")
REPLACED_DIRS = ("reference", "examples")  # the game writes them anew when it updates
SKIPPED_DIRS = {*REPLACED_DIRS, STATUS_DIR, "__pycache__", ".git", ".venv", "node_modules"}
SIGNED_SUFFIXES = {".py", ".json", ".yaml", ".yml", ".toml", ".txt"}
MAX_SIGNED_FILES = 400
MAX_HASHED_BYTES = 5 * 1024 * 1024  # a bigger file counts by its size and time, not its contents
FUNCTIONS = {TEXT: "write", PICTURES: "paint", VOICES: "speak", MUSIC: "compose", VIDEOS: "film"}  # each job's main one
NEEDED = {TEXT: ("write",), PICTURES: ("paint",), VOICES: ("design_voice", "speak"), MUSIC: ("compose",),
          VIDEOS: ("film",)}  # what adapter.py must have for each job it does
OPTIONAL = {VOICES: ("clone_voice", "delete_voice")}  # what it may have besides
# What a ``Failed`` problem is, as the game's provider errors say it (providers/base.py).
PROBLEM_OF = {contract.WRONG_KEY: WRONG_KEY, contract.NO_BALANCE: NO_BALANCE, contract.NO_ACCESS: NO_ACCESS,
              contract.UNREACHABLE: UNREACHABLE}
# The problems that stay on Home's "Needs attention" until a request works again. For a custom AI that includes a
# server that doesn't answer: on this computer, it's usually one that isn't running.
CUSTOM_STANDING = (*STANDING_PROBLEMS, UNREACHABLE)
HOST_PORT = re.compile(r"host='([^']+)', port=(\d+)")


def doesnt(job: str) -> str:
    """What a request is told when the custom AI doesn't do ``job``."""
    return {
        TEXT: Msg("Your custom AI doesn't write text."),
        PICTURES: Msg("Your custom AI doesn't paint pictures."),
        VOICES: Msg("Your custom AI doesn't do voices."),
        MUSIC: Msg("Your custom AI doesn't make music."),
        VIDEOS: Msg("Your custom AI doesn't make videos."),
    }[job]


def folder_for(data_dir: Path | None, env: Mapping[str, str]) -> Path | None:
    """Where the custom AI folder is (it may not exist yet). None without a data folder."""
    chosen = str(env.get(FOLDER_VARIABLE, "") or "").strip()
    if chosen:
        return Path(chosen).expanduser().resolve()
    return data_dir / FOLDER_NAME if data_dir is not None else None


@dataclass
class Loaded:
    """The adapter as it was loaded for one signature."""

    signature: str
    manifest: Manifest | None = None
    module: ModuleType | None = None
    error: str = ""  # why it didn't load, in one sentence ("" when it did)
    trace: str = ""  # the traceback lines from the folder's own files
    notes: tuple[str, ...] = ()  # for the coding agent: the check command prints them
    prompt_errors: dict[str, tuple[str, ...]] = field(default_factory=dict)  # by job: prompt files that would fail
    unused_prompts: tuple[str, ...] = ()  # prompt files no request reads

    def function(self, job: str) -> Any:
        """The job's main function (``FUNCTIONS``), or None."""
        return self.named(FUNCTIONS[job])

    def named(self, name: str) -> Any:
        found = getattr(self.module, name, None) if self.module is not None else None
        return found if callable(found) else None

    def does(self, job: str) -> bool:
        """Whether custom_ai.json lists the job and adapter.py has every function it needs."""
        return bool(self.manifest and self.manifest.offers(job)) and all(self.named(name) for name in NEEDED[job])


def pack(message: Any) -> Any:
    """A message as checks.json keeps it: a ``Msg`` with its English template and values, so it's shown in each
    viewer's language when read back (``unpack``); anything else as its text."""
    if isinstance(message, Msg) and type(message) is Msg:
        packed: dict[str, Any] = {
            "text": str.__str__(message), "template": message.template,
            "params": {key: value if isinstance(value, (int, float)) else str.__str__(str(value))
                       for key, value in message.params.items()},
        }
        if message.one is not None:
            packed["one"] = message.one
        return packed
    return str(message or "")


def unpack(stored: Any) -> str:
    if isinstance(stored, dict) and isinstance(stored.get("template"), str):
        params = stored.get("params") if isinstance(stored.get("params"), dict) else {}
        try:
            if isinstance(stored.get("one"), str):
                values = dict(params)
                return Msg.plural(int(values.pop("count", 0)), stored["one"], stored["template"], **values)
            return Msg(stored["template"], **params)
        except (KeyError, ValueError, IndexError):  # a message whose values don't fit its template any more
            return str(stored.get("text") or "")
    return Msg(stored) if isinstance(stored, str) and stored else ""


@dataclass
class JobCheck:
    """What a job's last check found, for the signature it ran with."""

    ok: bool
    signature: str
    message: str = ""
    detail: str = ""
    seconds: float = 0.0
    at: str = ""
    trace: str = ""
    warnings: list[str] = field(default_factory=list)
    version: str = field(default_factory=lambda: __version__)  # the game's, when it ran ("" from before checks kept it)

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "signature": self.signature, "message": pack(self.message), "detail": pack(self.detail),
                "seconds": round(self.seconds, 2), "at": self.at, "trace": self.trace,
                "warnings": [pack(item) for item in self.warnings], "version": self.version}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> JobCheck:
        return cls(
            ok=bool(data.get("ok")), signature=str(data.get("signature") or ""), message=unpack(data.get("message")),
            detail=unpack(data.get("detail")), seconds=float(data.get("seconds") or 0),
            at=str(data.get("at") or ""), trace=str(data.get("trace") or ""),
            warnings=[unpack(item) for item in data.get("warnings") or []], version=str(data.get("version") or ""),
        )

    def before_update(self) -> bool:
        """Whether the game was updated after this check ran (a check from before checks kept the version can't
        tell)."""
        return bool(self.version) and self.version != __version__


def folder_trace(error: BaseException, folder: Path | None) -> str:
    """The lines of a traceback in the folder's own files (and the error itself): what a coding agent needs."""
    frames = traceback.extract_tb(error.__traceback__)
    if folder is not None:
        frames = traceback.StackSummary.from_list(
            [frame for frame in frames if Path(frame.filename).resolve().is_relative_to(folder.resolve())]
        )
    lines = traceback.format_list(frames) + traceback.format_exception_only(type(error), error)
    return "".join(lines).strip()


class CustomAI:
    def __init__(self, settings: SettingsService, folder: Path | None):
        from .providers import (
            CustomImageProvider,
            CustomMusicProvider,
            CustomTextProvider,
            CustomVideoProvider,
            CustomVoiceProvider,
        )

        self.settings = settings
        self.folder = folder
        self.text = CustomTextProvider(self)
        self.pictures = CustomImageProvider(self)
        self.voices = CustomVoiceProvider(self)
        self.music = CustomMusicProvider(self)
        self.videos = CustomVideoProvider(self)
        self._lock = threading.RLock()
        self._loaded: Loaded | None = None
        self._hashes: dict[Path, tuple[float, int, str]] = {}
        self._limits: dict[str, tuple[int, threading.BoundedSemaphore]] = {}
        self._checks: tuple[float, dict[str, Any]] | None = None
        self.checking: set[str] = set()  # the jobs a check from Settings is trying now
        self.check_task: Any = None  # that check, running in the background (the Settings page's)
        self.last_trace: dict[str, str] = {}  # each job's last failure, as folder_trace says it

    # ---------------------------------------------------------------- folder
    def exists(self) -> bool:
        return self.folder is not None and self.folder.is_dir()

    def path(self, *parts: str) -> Path:
        if self.folder is None:
            raise ProviderError(Msg("Custom AI needs a data folder."))
        return self.folder.joinpath(*parts)

    def _signed_files(self) -> list[Path]:
        if not self.exists():
            return []
        assert self.folder is not None
        found: list[Path] = []
        for root, dirs, files in os.walk(self.folder):
            dirs[:] = sorted(name for name in dirs if name not in SKIPPED_DIRS and not name.startswith("."))
            here = Path(root)
            in_prompts = here.relative_to(self.folder).parts[:1] == ("prompts",)
            for name in sorted(files):
                path = here / name
                if path.suffix in SIGNED_SUFFIXES or (in_prompts and path.suffix == ".md"):
                    found.append(path)
                if len(found) >= MAX_SIGNED_FILES:
                    return found
        return found

    def _hash(self, path: Path) -> str:
        try:
            stat = path.stat()
        except OSError:
            return "missing"
        cached = self._hashes.get(path)
        if cached and cached[0] == stat.st_mtime and cached[1] == stat.st_size:
            return cached[2]
        if stat.st_size > MAX_HASHED_BYTES:
            value = f"{stat.st_size}:{stat.st_mtime}"
        else:
            try:
                value = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                value = "unreadable"
        self._hashes[path] = (stat.st_mtime, stat.st_size, value)
        return value

    def signature(self) -> str:
        """What the custom AI is now: "" when there's no folder."""
        if not self.exists():
            return ""
        assert self.folder is not None
        digest = hashlib.sha256(f"{__version__}|{CONTRACT}".encode())
        with self._lock:
            for path in self._signed_files():
                digest.update(path.relative_to(self.folder).as_posix().encode())
                digest.update(self._hash(path).encode())
        secrets = sorted(self.secrets().items())
        digest.update(hashlib.sha256(json.dumps(secrets).encode()).hexdigest().encode())
        return digest.hexdigest()[:16]

    # --------------------------------------------------------------- loading
    def loaded(self) -> Loaded:
        signature = self.signature()
        with self._lock:
            if self._loaded is not None and self._loaded.signature == signature:
                return self._loaded
            previous = self._loaded
            self._loaded = self._load(signature)
            if previous is not None and previous.module is not None:
                self._forget_module(previous.module.__name__)
            return self._loaded

    def _load(self, signature: str) -> Loaded:
        if not signature:
            return Loaded(signature, error=Msg("The custom AI folder isn't set up yet."))
        assert self.folder is not None
        try:
            manifest = read_manifest(self.folder / FILE_NAME)
        except ManifestError as error:
            return Loaded(signature, error=str(error))
        review = prompt_files.review(self.folder)
        notes = (*manifest.notes, *review.unused)
        adapter = self.folder / ADAPTER_FILE
        if not adapter.is_file():
            return Loaded(signature, manifest, error=f"There's no {ADAPTER_FILE} in the custom AI folder.")
        name = f"pictureplayoff_custom_ai_{signature}"
        spec = importlib.util.spec_from_file_location(name, adapter, submodule_search_locations=[str(self.folder)])
        if spec is None or spec.loader is None:
            return Loaded(signature, manifest, error=f"{ADAPTER_FILE} can't be loaded.")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException as error:  # a broken adapter (even one that calls exit()) never takes the game down
            self._forget_module(name)
            if isinstance(error, KeyboardInterrupt):
                raise
            log.warning("The custom AI's adapter didn't load: %s", error)
            return Loaded(
                signature, manifest, error=f"{ADAPTER_FILE} didn't load: {type(error).__name__}: {self.scrub(str(error))}",
                trace=self.scrub(folder_trace(error, self.folder)), notes=notes,
            )
        borrowed = sorted({key.split(".")[1] for key in sys.modules
                           if key.startswith(f"{name}.") and key.split(".")[1] in REPLACED_DIRS})
        if borrowed:
            notes += (
                f"Your custom AI imports from {' and '.join(f'{part}/' for part in borrowed)}, which PicturePlayoff "
                "replaces when it updates: copy what you need into your own files instead.",
            )
        loaded = Loaded(signature, manifest, module, notes=notes, prompt_errors=review.errors,
                        unused_prompts=review.unused)
        missing = [
            f'custom_ai.json says it does {job}, but {ADAPTER_FILE} has no {name}(request, ctx) function.'
            for job in JOBS if manifest.offers(job) for name in NEEDED[job] if loaded.named(name) is None
        ]
        if missing:
            loaded.error = " ".join(missing)
        return loaded

    @staticmethod
    def _forget_module(name: str) -> None:
        for key in [key for key in sys.modules if key == name or key.startswith(f"{name}.")]:
            sys.modules.pop(key, None)

    def manifest(self) -> Manifest | None:
        return self.loaded().manifest

    def offers(self, job: str) -> bool:
        manifest = self.manifest()
        return manifest is not None and manifest.offers(job)

    # ---------------------------------------------------------------- calling
    def _limit(self, job: str, at_once: int) -> threading.BoundedSemaphore:
        with self._lock:
            current = self._limits.get(job)
            if current is None or current[0] != at_once:
                current = (at_once, threading.BoundedSemaphore(at_once))
                self._limits[job] = current
            return current[1]

    def context(self, job: str, loaded: Loaded) -> Context:
        manifest = loaded.manifest or Manifest()
        writer = None if job == TEXT else self._write_for_adapter
        assert self.folder is not None
        return Context(
            folder=self.folder, secrets=self.secrets(), options=dict(manifest.options), timeout=manifest.job(job).timeout,
            log=adapter_log, writer=writer,
        )

    def _write_for_adapter(self, prompt: str, *, system: str = "", json: bool = False) -> str:
        return self.text.generate(prompt, system=system or None, json_mode=json, task="adapter")

    def call(self, job: str, request: Any, function_name: str = "") -> Any:
        """Run one of the job's functions (its main one unless ``function_name`` says) with ``request``; the game's
        provider errors when it fails."""
        loaded = self.loaded()
        if loaded.error or loaded.manifest is None:
            raise ProviderError(Msg("Your custom AI doesn't load: {error}", error=loaded.error or "?"))
        name = function_name or FUNCTIONS[job]
        function = loaded.named(name)
        if function is None or not loaded.manifest.offers(job):
            raise ProviderError(doesnt(job))
        settings = loaded.manifest.job(job)
        ctx = self.context(job, loaded)
        limit = self._limit(job, settings.at_once)
        limit.acquire()
        try:
            try:
                result = run_for(settings.timeout, function, request, ctx)
            except TimeoutError as error:
                self.last_trace[job] = ""
                raise TransientProviderError(Msg(
                    "Your custom AI took longer than {seconds} seconds to answer. Raise its timeout in custom_ai.json "
                    "if it needs longer.", seconds=f"{settings.timeout:g}",
                )) from error
            except Exception as error:
                self.last_trace[job] = self.scrub(folder_trace(error, self.folder))
                raise self._translate(error, name) from error
        finally:
            limit.release()
        self.last_trace[job] = ""
        return result

    def _translate(self, error: Exception, function: str) -> ProviderError:
        """An adapter's exception as the game's provider error."""
        said = self.scrub(str(error)).strip()
        if isinstance(error, Busy):
            return TransientProviderError(said or Msg("Your custom AI is busy. Try again in a moment."), error.retry_after)
        if isinstance(error, UnknownVoice):
            return VoiceNotFound(said or Msg("Your custom AI doesn't know this voice any more."))
        if isinstance(error, Refused):
            return ContentBlocked(said or Msg("Your custom AI's safety filter refused this."), stage=error.stage,
                                  categories=error.categories)
        if isinstance(error, Failed):
            return ProviderError(said or Msg("Your custom AI couldn't do this."), problem=PROBLEM_OF.get(error.problem, ""))
        if isinstance(error, ProviderError):
            return error
        try:
            import requests
        except ImportError:  # pragma: no cover - requests comes with the game
            requests = None  # type: ignore[assignment]
        if requests is not None:
            if isinstance(error, requests.Timeout):
                return TransientProviderError(Msg("Your custom AI's server didn't answer in time."))
            if isinstance(error, requests.ConnectionError):
                found = HOST_PORT.search(str(error))
                address = f"{found.group(1)}:{found.group(2)}" if found else Msg("its server")
                return ProviderError(Msg("Your custom AI can't reach {address}. Is it running?", address=address),
                                     problem=UNREACHABLE)
            if isinstance(error, requests.HTTPError) and error.response is not None:
                return self._http_error(error.response)
        detail = f"{type(error).__name__}: {said}" if said else type(error).__name__
        return ProviderError(Msg("Your custom AI's {function}() failed: {error}", function=function, error=detail))

    def _http_error(self, response: Any) -> ProviderError:
        status = int(getattr(response, "status_code", 0) or 0)
        body = self.scrub(str(getattr(response, "text", "") or ""))[:300].strip()
        url = self.scrub(str(getattr(response, "url", "") or "")).split("?")[0]
        message = Msg("Your custom AI's server answered {status} for {url}: {body}", status=status, url=url or "?",
                      body=body or "no details")
        if status in (408, 409, 425, 429) or status >= 500:
            return TransientProviderError(message)
        problem = {401: WRONG_KEY, 402: NO_BALANCE, 403: NO_ACCESS}.get(status, "")
        return ProviderError(message, problem=problem)

    # ---------------------------------------------------------------- secrets
    def secrets(self) -> dict[str, str]:
        saved = self.settings.internal("custom_ai_secrets")
        return {str(name): str(value) for name, value in saved.items()} if isinstance(saved, dict) else {}

    def save_secret(self, name: str, value: str | None) -> None:
        secrets = self.secrets()
        if value:
            secrets[name] = value
        else:
            secrets.pop(name, None)
        self.settings.set_internal("custom_ai_secrets", secrets)

    def scrub(self, text: str) -> str:
        for value in self.secrets().values():
            if len(value) >= 4:
                text = text.replace(value, "•••")
        return text

    # ---------------------------------------------------------------- checks
    def _checks_path(self) -> Path:
        return self.path(STATUS_DIR, CHECKS_FILE)

    def checks_file(self) -> dict[str, Any]:
        """What ``.status/checks.json`` says (the Settings page's checks and the check command's both write it)."""
        if not self.exists():
            return {}
        path = self._checks_path()
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return {}
        with self._lock:
            if self._checks is not None and self._checks[0] == mtime:
                return self._checks[1]
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            data = data if isinstance(data, dict) else {}
            self._checks = (mtime, data)
            return data

    def check_of(self, job: str) -> JobCheck | None:
        found = (self.checks_file().get("jobs") or {}).get(job)
        return JobCheck.from_dict(found) if isinstance(found, dict) else None

    def save_checks(self, jobs: Mapping[str, JobCheck], tasks: Mapping[str, Any] | None = None) -> None:
        """Keep what a check found, next to the earlier results of the jobs it didn't check."""
        with self._lock:
            data = dict(self.checks_file())
            stored = dict(data.get("jobs") or {})
            stored.update({job: check.as_dict() for job, check in jobs.items()})
            data["jobs"] = stored
            if tasks is not None:
                data["tasks"] = dict(tasks)
            path = self._checks_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            temporary.replace(path)
            self._checks = None
        for job, check in jobs.items():
            if check.ok:
                self.clear_problem(job)

    def job_ready(self, job: str) -> bool:
        """Whether the job passed its check as the custom AI is now."""
        loaded = self.loaded()
        if loaded.error or not loaded.does(job):
            return False
        if loaded.prompt_errors.get(job):
            return False
        check = self.check_of(job)
        return check is not None and check.ok and check.signature == loaded.signature

    def can_play(self) -> bool:
        return all(self.job_ready(job) for job in REQUIRED_JOBS)

    def missing_for_play(self) -> str:
        """Why a game can't start on the custom AI, for the host, or ""."""
        if not self.exists():
            return Msg("Custom AI is on, but its folder isn't set up yet. Set it up in Settings.")
        loaded = self.loaded()
        if loaded.error:
            return Msg("Your custom AI doesn't load. Settings says why.")
        for job in REQUIRED_JOBS:
            if self.job_ready(job):
                continue
            if not self.offers(job):
                return Msg("Your custom AI must do text and pictures to play. Settings says what's missing.")
            if loaded.prompt_errors.get(job):
                return Msg("A prompt file in your custom AI needs fixing. Settings says what's wrong.")
            check = self.check_of(job)
            if check is None:
                return Msg("Your custom AI hasn't been checked yet. Check it in Settings.")
            if check.signature != loaded.signature and check.before_update():
                return Msg("PicturePlayoff was updated since your custom AI's last check. Check it again in Settings.")
            if check.signature != loaded.signature:
                return Msg("Your custom AI changed since its last check. Check it again in Settings.")
            return Msg("Your custom AI didn't pass its check. Settings says why.")
        return ""

    def cant(self, job: str) -> str:
        """Why voices, music or videos (``job``) can't be made now, outside a lobby: "" when they can."""
        if self.job_ready(job):
            return ""
        if not self.loaded().does(job):
            return doesnt(job)
        return {
            VOICES: Msg("Your custom AI's voices haven't passed a check. Check them in Settings."),
            MUSIC: Msg("Your custom AI's music hasn't passed a check. Check it in Settings."),
            VIDEOS: Msg("Your custom AI's videos haven't passed a check. Check them in Settings."),
        }[job]

    def missing_for(self, job: str) -> str:
        """Why a game can't have voices, music or videos (``job``) on the custom AI, and what to do: "" when it can."""
        if self.job_ready(job):
            return ""
        if self.loaded().does(job):
            return {
                VOICES: Msg("Your custom AI's voices haven't passed a check. Check them in Settings, or switch voices off "
                            "to start."),
                MUSIC: Msg("Your custom AI's music hasn't passed a check. Check it in Settings, or switch music off to "
                           "start."),
                VIDEOS: Msg("Your custom AI's videos haven't passed a check. Check them in Settings, or switch videos "
                            "off to start."),
            }[job]
        return {
            VOICES: Msg("Your custom AI doesn't do voices. Switch voices off to start."),
            MUSIC: Msg("Your custom AI doesn't make music. Switch music off to start."),
            VIDEOS: Msg("Your custom AI doesn't make winner videos. Switch videos off to start."),
        }[job]

    # --------------------------------------------------------------- problems
    def problems(self) -> dict[str, dict[str, Any]]:
        saved = self.settings.internal("custom_ai_problems")
        return {str(job): dict(entry) for job, entry in saved.items() if isinstance(entry, dict)} if isinstance(saved, dict) else {}

    def note(self, job: str, error: BaseException | None = None) -> bool:
        """What a request in a game or the Lounge found out: a problem only the host can fix, or that the job works again.
        Returns whether that changed anything."""
        problems = self.problems()
        if error is None:
            if job not in problems:
                return False
            return self.clear_problem(job)
        problem = getattr(error, "problem", "")
        if problem not in CUSTOM_STANDING:
            return False
        entry = {"problem": problem, "message": self.scrub(str(error)), "at": now_iso()}
        before = problems.get(job)
        if before and before.get("problem") == problem and before.get("message") == entry["message"]:
            return False
        problems[job] = entry
        self.settings.set_internal("custom_ai_problems", problems)
        return True

    def clear_problem(self, job: str) -> bool:
        problems = self.problems()
        if job not in problems:
            return False
        problems.pop(job)
        self.settings.set_internal("custom_ai_problems", problems)
        return True

    # ---------------------------------------------------------------- views
    def state(self, loaded: Loaded) -> str:
        """Where the host is with it: "none" (no folder yet), "template" (its custom_ai.json offers no job yet: the
        coding agent hasn't started) or "written"."""
        if not self.exists():
            return "none"
        if loaded.manifest is not None and not loaded.manifest.jobs and not loaded.error:
            return "template"
        return "written"

    def _row(self, job: str, loaded: Loaded) -> dict[str, Any]:
        offered = bool(loaded.manifest and loaded.manifest.offers(job))
        check = self.check_of(job)
        message = ""
        if job in self.checking:
            status = "checking"
        elif not offered:
            status = "missing"
        elif loaded.error:
            status, message = "failed", loaded.error
        elif loaded.prompt_errors.get(job):
            status, message = "failed", " ".join(loaded.prompt_errors[job])
        elif check is None:
            status = "unchecked"
        elif check.signature != loaded.signature:
            status = "updated" if check.before_update() else "changed"
        elif check.ok:
            status = "ok"
        else:
            status, message = "failed", check.message
        problem = self.problems().get(job)
        if status == "ok" and problem:
            status, message = "attention", str(problem.get("message") or "")
        manifest = loaded.manifest
        settings = manifest.job(job) if manifest is not None and offered else None
        warnings = [*check.warnings, *(loaded.unused_prompts if job == TEXT else ())] if check is not None else []
        return {
            "job": job,
            "required": job in REQUIRED_JOBS,
            "status": status,
            "message": message,
            "detail": check.detail if check is not None and status in ("ok", "attention", "changed", "updated") else "",
            "warnings": warnings if status == "ok" else [],
            "at": check.at if check is not None else "",
            "seesPictures": bool(settings and settings.sees_pictures),
            "peoplePhotos": settings.people_photos if settings is not None else 0,
            "audioTags": bool(settings and settings.audio_tags),
            "clones": job == VOICES and loaded.named("clone_voice") is not None,
            "seconds": settings.seconds if settings is not None else 0,
        }

    def _tasks_summary(self, signature: str) -> dict[str, Any] | None:
        tasks = self.checks_file().get("tasks")
        if not isinstance(tasks, dict) or not isinstance(tasks.get("results"), dict):
            return None
        results = tasks["results"]
        failed = sorted(name for name, result in results.items() if not (isinstance(result, dict) and result.get("ok")))
        return {
            "passed": len(results) - len(failed), "total": len(results), "failed": failed,
            "at": str(tasks.get("at") or ""), "current": tasks.get("signature") == signature,
        }

    def view(self) -> dict[str, Any]:
        """The custom AI as every screen may see it, with no folder path, traceback or key (``details`` has those, for
        admins)."""
        if self.folder is None:
            return {"available": False}
        loaded = self.loaded()
        manifest = loaded.manifest
        rows = [self._row(job, loaded) for job in JOBS]
        saved = self.secrets()
        return {
            "available": True,
            "state": self.state(loaded),
            "name": manifest.name if manifest is not None else "",
            "error": loaded.error if self.exists() else "",
            "rows": rows,
            "tasks": self._tasks_summary(loaded.signature),
            "canPlay": all(row["status"] in ("ok", "attention") for row in rows if row["required"]),
            "attention": any(row["status"] == "attention" for row in rows),
            "checking": sorted(self.checking),
            "secrets": [
                {"name": secret.name, "label": secret.label, "link": secret.link, "isSet": bool(saved.get(secret.name)),
                 "masked": self.settings.mask(saved.get(secret.name, ""))}
                for secret in (manifest.secrets if manifest is not None else ())
            ],
            "local": bool(manifest and manifest.local),
            "prices": dict(manifest.prices) if manifest is not None else {},
        }

    def command(self) -> str:
        """The check command for this install: its own Python, and the data folder when it isn't the default."""
        python = config.console_python()
        quoted = f'"{python}"' if " " in python else python
        return f"{quoted} -m pictureplayoff custom-ai"

    def details(self, data_dir: Path | None = None) -> dict[str, Any]:
        """What only admins see: where the folder is, the check command, and each failure in full for the coding
        agent (``report``)."""
        loaded = self.loaded()
        command = self.command() + (f' --data-dir "{data_dir}"' if data_dir is not None else "")
        reports: dict[str, str] = {}
        for job in JOBS:
            row = self._row(job, loaded)
            check = self.check_of(job)
            trace = loaded.trace if loaded.error else (check.trace if check is not None else "")
            if row["status"] in ("failed", "attention"):
                lines = [
                    f"PicturePlayoff {__version__}, custom AI contract {CONTRACT}",
                    f"Job: {job} ({FUNCTIONS[job]} in {ADAPTER_FILE})",
                    f"Problem: {row['message']}",
                ]
                if trace:
                    lines += ["", "Traceback (the custom AI folder's files only):", trace]
                lines += ["", f"Check it again: {command} check --job {job}"]
                reports[job] = self.scrub("\n".join(lines))
        return {
            "folder": str(self.folder) if self.folder is not None else "",
            "exists": self.exists(),
            "command": command,
            "notes": list(loaded.notes),
            "reports": reports,
            "version": __version__,
            "contract": CONTRACT,
        }

    # --------------------------------------------------------------- watching
    def fingerprint(self) -> tuple[Any, ...]:
        """What the Settings page would show differently when it changes: the signature, the checks file, the jobs being
        checked and the problems requests found. The server compares it every few seconds."""
        if not self.exists():
            return ("",)
        try:
            mtime = self._checks_path().stat().st_mtime
        except OSError:
            mtime = 0.0
        problems = json.dumps(self.problems(), sort_keys=True)
        return (self.signature(), mtime, tuple(sorted(self.checking)), problems)



def run_for(timeout: float, function: Any, *args: Any) -> Any:
    """``function(*args)`` in a thread of its own, waited for ``timeout`` seconds (``TimeoutError`` after that). The
    thread is a daemon: one that never returns can't hold up quitting the game."""
    done = threading.Event()
    outcome: dict[str, Any] = {}

    def target() -> None:
        try:
            outcome["result"] = function(*args)
        except Exception as error:
            outcome["error"] = error
        except BaseException as error:  # exit() in an adapter ends its call, never the game
            outcome["error"] = RuntimeError(f"{type(error).__name__} in the custom AI's code")
        finally:
            done.set()

    threading.Thread(target=target, name="custom-ai", daemon=True).start()
    if not done.wait(timeout):
        raise TimeoutError(f"no answer in {timeout:g} seconds")
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("result")


def timed(function: Any, *args: Any, **kwargs: Any) -> tuple[Any, float]:
    """A call's result and how many seconds it took."""
    started = time.monotonic()
    result = function(*args, **kwargs)
    return result, time.monotonic() - started
