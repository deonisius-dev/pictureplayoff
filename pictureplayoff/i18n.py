"""Translations of the text players see.

PicturePlayoff's own text is written in English, in the code. Every other language is one JSON file in
``static/locales`` (``ru.json``), shared with the browser app. It maps each English text to its
translation, grouped in sections that only help people find their way around the file. A plural is an
object with one text per plural form (``one``, ``few``, ``many``, ``other``), keyed by the English
plural.

The browser translates its own text. The server's messages (why an action was refused, what an AI
player is doing, a chat headline) are ``Msg`` objects: English text that remembers its template and
values, so every response can be translated into the language of the browser that asked for it (the
``pp_lang`` cookie, sent with every request). Plain strings in a response are never translated: they
may be names, topics or chat that people typed.
"""

from __future__ import annotations

import json
import logging
import re
import time
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from . import config

log = logging.getLogger(__name__)

DEFAULT = "en"
COOKIE = "pp_lang"
LOCALES_DIR = config.STATIC_DIR / "locales"
PLACEHOLDER = re.compile(r"\{(\w+)\}")

# The language of the request being answered (set by ``web.common.api``).
current: ContextVar[str] = ContextVar("pictureplayoff_language", default=DEFAULT)


# ------------------------------------------------------------------ messages
class Msg(str):
    """English text that can be shown in each viewer's language.

    It is a ``str`` holding the English text, so logs, the database, the AI prompts and the tests can
    use it as text. ``Msg("Someone here is already called {name}.", name="Mira")``.
    """

    template: str
    one: str | None
    params: dict[str, Any]

    def __new__(cls, template: str, /, **params: Any) -> Msg:
        self = str.__new__(cls, fill(template, params, DEFAULT))
        self.template = template
        self.one = None
        self.params = params
        return self

    @classmethod
    def plural(cls, count: int, one: str, other: str, /, **params: Any) -> Msg:
        """A message about a count; ``count`` is a placeholder too. Keyed by ``other`` in a language file."""
        values = {"count": count, **params}
        self = str.__new__(cls, fill(one if count == 1 else other, values, DEFAULT))
        self.template = other
        self.one = one
        self.params = values
        return self

    def __str__(self) -> str:
        # ``str(error)`` stays a Msg, so a refused action still reaches the player in their language.
        return self


class Localized(Msg):
    """Content that carries its own translations, such as a shipped art style's name or description.

    Like a ``Msg`` it is a ``str`` holding the English text (for the database, logs and AI prompts), but
    it is translated from its own ``{language: text}`` dict, never from the language files:
    ``Localized("Maya art", {"ru": "Искусство майя"})``. A language it lacks shows the English text.
    """

    translations: dict[str, str]

    def __new__(cls, text: str, translations: dict[str, str] | None = None) -> Localized:
        self = str.__new__(cls, text)
        self.template = str.__str__(text)
        self.one = None
        self.params = {}
        self.translations = {str(code): str(value) for code, value in (translations or {}).items() if value}
        return self


def join(*parts: Any) -> Msg:
    """Sentences shown one after another, each translated on its own: ``join(Msg("It works."), extra)``."""
    kept = [part for part in parts if part]
    return Msg(" ".join(f"{{p{index}}}" for index in range(len(kept))), **{f"p{index}": part for index, part in enumerate(kept)})


def join_names(names: list[str]) -> str:
    """``["Mira"]`` -> ``Mira``; ``["Mira", "Iris", "Bob"]`` -> ``Mira, Iris and Bob`` (translated)."""
    if len(names) <= 1:
        return "".join(names)
    return Msg("{names} and {last}", names=", ".join(names[:-1]), last=names[-1])


def stored(text: str | None, *templates: str) -> Any:
    """A message read back from the database, where only its English text is kept.

    A fixed sentence is translated as it is. ``templates`` are messages that end in a ``{detail}`` (say,
    ``"The portrait could not be painted: {detail}"``): their start is matched and the detail kept.
    """
    if not text:
        return text or ""
    for template in templates:
        start, _, end = template.partition("{detail}")
        if not end and text.startswith(start) and len(text) > len(start):
            return Msg(template, detail=Msg(text[len(start):]))
    return Msg(text)


# ------------------------------------------------------------------ catalogs
class Catalogs:
    """The language files, read on first use and again whenever one changes on disk."""

    RECHECK_SECONDS = 2.0

    def __init__(self, folder: Path):
        self.folder = folder
        self._entries: dict[str, dict[str, Any]] = {}
        self._stamps: dict[str, float] = {}
        self._checked = 0.0

    def _refresh(self) -> None:
        now = time.monotonic()
        if self._entries and now - self._checked < self.RECHECK_SECONDS:
            return
        self._checked = now
        found: dict[str, float] = {}
        for path in sorted(self.folder.glob("*.json")) if self.folder.is_dir() else []:
            try:
                found[path.stem] = path.stat().st_mtime
            except OSError:
                continue
        for code in list(self._entries):
            if code not in found:
                del self._entries[code]
        for code, stamp in found.items():
            if self._stamps.get(code) != stamp or code not in self._entries:
                self._entries[code] = self._load(self.folder / f"{code}.json")
                self._stamps[code] = stamp
        self._entries.setdefault(DEFAULT, {})

    @staticmethod
    def _load(path: Path) -> dict[str, Any]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.error("Could not read the translation file %s: %s", path, exc)
            return {}
        entries: dict[str, Any] = {}
        for section in data.values() if isinstance(data, dict) else []:
            if isinstance(section, dict):
                entries.update(section)
        return entries

    def languages(self) -> list[str]:
        self._refresh()
        return [DEFAULT, *sorted(code for code in self._entries if code != DEFAULT)]

    def entries(self, lang: str) -> dict[str, Any]:
        self._refresh()
        return self._entries.get(lang, {})


catalogs = Catalogs(LOCALES_DIR)


def language_of(code: str | None) -> str:
    code = (code or "").strip().lower()
    return code if code in catalogs.languages() else DEFAULT


def request_language(request: Any) -> str:
    """The language a browser asked for (its ``pp_lang`` cookie); English by default."""
    return language_of(request.cookies.get(COOKIE))


# --------------------------------------------------------------- translating
def plural_category(lang: str, count: Any) -> str:
    """The plural form a whole number takes (the CLDR rules, as the browser's Intl.PluralRules)."""
    try:
        n = abs(int(count))
    except (TypeError, ValueError):
        return "other"
    if lang in ("ru", "uk", "be"):
        if n % 10 == 1 and n % 100 != 11:
            return "one"
        if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
            return "few"
        return "many"
    if lang in ("zh", "ja", "ko"):  # one form for every count
        return "other"
    if lang == "fr":  # 0 takes the singular too; CLDR's "many" (whole millions) falls back to "other", as in the browser
        return "one" if n in (0, 1) else "other"
    return "one" if n == 1 else "other"


# How each language groups the thousands of a whole number, as the browser writes them (Intl.NumberFormat); a
# no-break space for a language not listed (Russian, French).
THOUSANDS = {"en": ",", "zh": ",", "de": ".", "es": "."}


def _number(value: int, lang: str) -> str:
    return f"{value:,}".replace(",", THOUSANDS.get(lang, "\u00a0"))


def fill(template: str, params: dict[str, Any], lang: str = DEFAULT) -> str:
    """Put the values into ``{name}`` placeholders; unknown placeholders stay as they are."""
    if not params:
        return template

    def value(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in params:
            return match.group(0)
        item = params[name]
        if isinstance(item, int) and not isinstance(item, bool):
            return _number(item, lang)
        return str(item)

    return PLACEHOLDER.sub(value, template)


def translate(value: Any, lang: str | None = None) -> Any:
    """A ``Msg`` in the given language (the current request's by default). Anything else stays as it is."""
    lang = lang or current.get()
    if not isinstance(value, Msg) or lang == DEFAULT:
        return value
    if isinstance(value, Localized):  # before the language files: its English text may match a UI text
        return value.translations.get(lang) or value
    entry = catalogs.entries(lang).get(value.template)
    if value.one is not None:
        forms = entry if isinstance(entry, dict) else {}
        template = entry if isinstance(entry, str) else forms.get(plural_category(lang, value.params.get("count")))
        if not isinstance(template, str):
            template = forms.get("other")
        if not isinstance(template, str):
            template = value.one if value.params.get("count") == 1 else value.template
    else:
        template = entry if isinstance(entry, str) else value.template
    params = {key: translate(item, lang) for key, item in value.params.items()}
    return fill(template, params, lang)


def translate_text(text: Any, lang: str | None = None) -> str:
    """An error message in the given language: a ``Msg``, or a fixed English sentence from the code."""
    lang = lang or current.get()
    if isinstance(text, Msg):
        return translate(text, lang)
    text = "" if text is None else str(text)
    entry = catalogs.entries(lang).get(text) if lang != DEFAULT else None
    return entry if isinstance(entry, str) else text


def localize(value: Any, lang: str | None = None) -> Any:
    """A response with every ``Msg`` in it translated (dicts and lists are copied, not changed)."""
    lang = lang or current.get()
    if lang == DEFAULT:
        return value
    if isinstance(value, Msg):
        return translate(value, lang)
    if isinstance(value, dict):
        return {key: localize(item, lang) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [localize(item, lang) for item in value]
    return value
