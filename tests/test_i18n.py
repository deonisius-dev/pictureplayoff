"""Translations: every text in the code has one in every language file, and they fit together.

The texts are found the way a translator would look for them: the literal strings given to t(), tm(),
tp() and tc() in the browser app, and the server's messages (``Msg``, the player-facing error classes,
setting labels and the ``{{t:...}}`` words in index.html), and the Mac app's ``T(@"...")``.
"""

from __future__ import annotations

import ast
import json
import plistlib
import re
from pathlib import Path

import pytest

from pictureplayoff import config, i18n
from pictureplayoff.game.models import CHAT_COMMENT, CHAT_VOTE
from pictureplayoff.game.room import opinion_headline, video_failed_text, video_ready_text
from pictureplayoff.game.view import build_view
from pictureplayoff.i18n import Msg, join, join_names, localize, stored, translate, translate_text

from .helpers import make_context

PACKAGE = Path(config.__file__).parent
STATIC = PACKAGE / "static"
LOCALES = STATIC / "locales"
LANGUAGE_FILES = sorted(LOCALES.glob("*.json"))
MAC_APP = PACKAGE.parent / "installers" / "macos"

# Plural forms each language needs (CLDR, as Intl.PluralRules reports them for whole numbers and "other").
# French and Spanish also have "many" (whole millions), which falls back to "other" in the browser and on the server.
PLURAL_FORMS = {
    "ru": {"one", "few", "many", "other"}, "fr": {"one", "other"}, "de": {"one", "other"}, "es": {"one", "other"},
    "zh": {"other"},
}
# The one lookup with a text that isn't in the code: the style library's theme names (see themeName()).
DYNAMIC_CALLS = {("components.js", "t(name)")}
# A section for texts that come from content (files on disk), so the code never names them.
CONTENT_SECTION = "Content"

JS_STRING = r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|`(?:[^`\\$]|\\.|\$(?!\{))*`'
JS_ONE = re.compile(r"(?<![\w.$])(t|tm)\(\s*(" + JS_STRING + r")")
JS_TWO = re.compile(r"(?<![\w.$])(tp|tc)\(\s*(" + JS_STRING + r")\s*,\s*(" + JS_STRING + r")")
JS_ANY = re.compile(r"(?<![\w.$])(?:t|tm|tp|tc)\(")
ERROR_CLASSES = {"GameError", "LibraryError", "MediaError", "ApiError"}
TAG = re.compile(r"<[^>]+>")
MAC_TEXT = re.compile(r'(?<!\w)T\(@"((?:[^"\\]|\\.)*)"\)')


def _js_literal(literal: str) -> str:
    escapes = {"n": "\n", "t": "\t"}

    def unescape(match: re.Match[str]) -> str:
        code = match.group(1)
        if code.startswith("u") and len(code) == 5:
            return chr(int(code[1:], 16))
        return escapes.get(code, code)

    return re.sub(r"\\(u[0-9a-fA-F]{4}|.)", unescape, literal[1:-1])


def browser_texts() -> tuple[dict[str, str], dict[str, str], list[str]]:
    """``(texts, plurals, dynamic)``: each plain text with a file it's in, each plural (keyed by its
    English plural) with its English singular, and calls whose text isn't a literal."""
    texts: dict[str, str] = {}
    plurals: dict[str, str] = {}
    dynamic: list[str] = []
    for path in sorted((STATIC / "js").rglob("*.js")):
        if path.name == "i18n.js":
            continue
        source = path.read_text(encoding="utf-8")
        for match in JS_ONE.finditer(source):
            texts.setdefault(_js_literal(match.group(2)), path.name)
        for match in JS_TWO.finditer(source):
            first, second = _js_literal(match.group(2)), _js_literal(match.group(3))
            if match.group(1) == "tp":
                plurals[second] = first
            else:
                texts.setdefault(f"{first}|{second}", path.name)
        for match in JS_ANY.finditer(source):
            if not re.match(r"\s*[\"'`]", source[match.end():]):
                call = source[match.start(): source.index(")", match.end()) + 1]
                if (path.name, call) not in DYNAMIC_CALLS:
                    dynamic.append(f"{path.name}:{source[: match.start()].count(chr(10)) + 1} {call}")
    return texts, plurals, dynamic


def _call_name(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return f"{_call_name(func.value)}.{func.attr}"
    return ""


def _text(node: ast.expr) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def server_texts() -> tuple[dict[str, str], dict[str, str], list[str]]:
    """``(texts, plurals, problems)`` for the server: ``Msg``, error messages, setting labels and the
    words in index.html."""
    texts: dict[str, str] = {}
    plurals: dict[str, str] = {}
    problems: list[str] = []
    for path in sorted(PACKAGE.rglob("*.py")):
        where = str(path.relative_to(PACKAGE))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), where)):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node.func).removeprefix("i18n.")
            first = node.args[0] if node.args else None
            if name in ("Msg", *ERROR_CLASSES) or name.split(".")[-1] in ERROR_CLASSES:
                if first is not None and _text(first) is not None:
                    texts.setdefault(_text(first), where)
                elif isinstance(first, ast.JoinedStr):
                    problems.append(f"{where}:{node.lineno}: use Msg(template, **values), not an f-string")
            elif name == "Msg.plural" and len(node.args) >= 3:
                one, other = _text(node.args[1]), _text(node.args[2])
                if other is not None:
                    plurals[other] = one or ""
            elif name == "SettingSpec":
                for keyword in node.keywords:
                    if keyword.arg in ("label", "help") and _text(keyword.value):
                        texts.setdefault(_text(keyword.value), where)
    index = (STATIC / "index.html").read_text(encoding="utf-8")
    for match in re.finditer(r"\{\{t:(.+?)\}\}", index):
        texts.setdefault(match.group(1), "static/index.html")
    return texts, plurals, problems


def mac_app_texts() -> dict[str, str]:
    """The Mac app's window and menus, and what macOS says for it (installers/build.py makes its files from these)."""
    texts = {match: "PicturePlayoff.m" for match in MAC_TEXT.findall((MAC_APP / "PicturePlayoff.m").read_text(encoding="utf-8"))}
    info = plistlib.loads((MAC_APP / "Info.plist").read_bytes())
    texts[info["NSLocalNetworkUsageDescription"]] = "Info.plist"
    return texts


def load_sections(path: Path) -> dict[str, dict]:
    def no_repeats(pairs):
        keys = [key for key, _ in pairs]
        repeated = {key for key in keys if keys.count(key) > 1}
        assert not repeated, f"{path.name} names these twice in one place: {sorted(repeated)}"
        return dict(pairs)

    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=no_repeats)


def all_texts() -> tuple[dict[str, str], dict[str, str]]:
    """Every plain text, and every plural (English plural -> English singular), in the whole app."""
    browser, browser_plurals, _ = browser_texts()
    server, server_plurals, _ = server_texts()
    return {**mac_app_texts(), **server, **browser}, {**server_plurals, **browser_plurals}


def placeholders(text: str) -> set[str]:
    return set(i18n.PLACEHOLDER.findall(text))


def english_of(key: str) -> str:
    """The English a key shows: "how to play|Host" (a word with its context) shows "Host"."""
    return key.split("|", 1)[1] if "|" in key else key


# ------------------------------------------------------------------ the files
def test_there_is_a_russian_translation():
    assert (LOCALES / "ru.json").is_file()
    assert "ru" in i18n.catalogs.languages()


def test_the_code_uses_literal_texts():
    _, _, dynamic = browser_texts()
    assert not dynamic, "t(), tm(), tp() and tc() need a literal string so it can be translated: " + ", ".join(dynamic)
    _, _, problems = server_texts()
    assert not problems, "\n".join(problems)


def test_plurals_are_used_the_same_way_everywhere():
    texts, plurals = all_texts()
    both = sorted(set(texts) & set(plurals))
    assert not both, f"used both as a count and as plain text (give one of them other words): {both}"


@pytest.mark.parametrize("path", LANGUAGE_FILES, ids=lambda path: path.stem)
def test_every_text_has_a_translation(path):
    sections = load_sections(path)
    entries: dict[str, object] = {}
    twice = []
    for section in sections.values():
        for key, value in section.items():
            if key in entries:
                twice.append(key)
            entries[key] = value
    assert not twice, f"{path.name} translates these in more than one section: {twice}"
    texts, plurals = all_texts()
    wanted = {**texts, **{key: "a count" for key in plurals}}
    missing = sorted(key for key in wanted if key not in entries)
    assert not missing, f"{path.name} has no translation for:\n" + "\n".join(f"  {key!r}  ({wanted[key]})" for key in missing)
    content = set(sections.get(CONTENT_SECTION, {}))
    unused = sorted(key for key in entries if key not in wanted and key not in content)
    assert not unused, f"{path.name} translates texts the code no longer has (or move them to {CONTENT_SECTION}):\n" + "\n".join(
        f"  {key!r}" for key in unused
    )


@pytest.mark.parametrize("path", LANGUAGE_FILES, ids=lambda path: path.stem)
def test_translations_keep_placeholders_markup_and_plural_forms(path):
    _, plurals = all_texts()
    forms_needed = PLURAL_FORMS.get(path.stem, {"one", "other"})
    problems = []
    for section in load_sections(path).values():
        for key, value in section.items():
            english = english_of(key)
            if key in plurals:
                if not isinstance(value, dict) or set(value) != forms_needed:
                    problems.append(f"{key!r} is a count: give one text for each plural form {sorted(forms_needed)}")
                    continue
                translations = list(value.values())
            elif isinstance(value, str):
                translations = [value]
            else:
                problems.append(f"{key!r} should be a single text")
                continue
            for text in translations:
                if not isinstance(text, str) or not text.strip():
                    problems.append(f"{key!r} has an empty translation")
                elif placeholders(text) != placeholders(english):
                    # Every plural form keeps {count} too: in many languages "one" also means 21, 31...
                    problems.append(f"{key!r}: use the placeholders {sorted(placeholders(english))}, not {sorted(placeholders(text))}")
                elif sorted(TAG.findall(text)) != sorted(TAG.findall(english)):
                    problems.append(f"{key!r}: keep the markup exactly as in English: {sorted(TAG.findall(english))}")
    assert not problems, f"{path.name}:\n" + "\n".join(problems)


def test_every_language_in_the_menu_has_a_file():
    source = (STATIC / "js" / "lib" / "i18n.js").read_text(encoding="utf-8")
    # `english` is the language's name for the AI prompts: a new game's AI language follows the host's screen.
    codes = re.findall(r'\{ code: "([\w-]+)", name: "[^"]+", english: "[A-Z][^"]+" \}', source)
    assert "en" in codes and "ru" in codes
    for code in codes:
        if code != i18n.DEFAULT:
            assert (LOCALES / f"{code}.json").is_file(), f"no translation file for {code}"
    assert sorted(codes) == sorted(i18n.catalogs.languages())
    assert "flag" not in source, "a language is named, never shown by a flag (the Starter decks too)"


# --------------------------------------------------------- server messages
def test_messages_are_english_text_that_translates():
    message = Msg("Someone here is already called {name}. Pick another name.", name="Mira")
    assert message == "Someone here is already called Mira. Pick another name."
    assert translate(message, "ru") == "Здесь уже есть игрок с именем Mira. Выберите другое имя."
    assert translate(message, "en") == message
    # str(error) keeps the message translatable all the way to the response.
    assert translate_text(str(ValueError(message)), "ru").startswith("Здесь уже есть игрок")
    # Fixed sentences from the code translate too; anything else (a name, a topic) stays as it is.
    assert translate_text("Only the host can do that.", "ru") == "Это может сделать только ведущий."
    assert translate_text("Mira", "ru") == "Mira"


def test_plural_messages_pick_the_right_form():
    def blocker(count: int) -> str:
        return translate(Msg.plural(count, "Please wait while {names} is being created.",
                                    "Please wait while {names} are being created.", names="Mira"), "ru")

    assert blocker(1) == "Подождите: Mira ещё создаётся."
    assert blocker(2) == "Подождите: Mira ещё создаются."
    assert [i18n.plural_category("ru", n) for n in (1, 2, 5, 11, 21, 22, 25, 111)] == [
        "one", "few", "many", "many", "one", "few", "many", "many",
    ]
    credits = Msg.plural(12345, "{count} credit is left this month.", "{count} credits are left this month.")
    assert credits == "12,345 credits are left this month."
    assert translate(credits, "ru") == "В этом месяце осталось 12 345 кредитов."


def test_counts_and_numbers_in_french_german_spanish_and_chinese():
    assert [i18n.plural_category("fr", n) for n in (0, 1, 2, 1_000_000)] == ["one", "one", "other", "other"]
    assert [i18n.plural_category("de", n) for n in (0, 1, 2, 21)] == ["other", "one", "other", "other"]
    assert [i18n.plural_category("es", n) for n in (0, 1, 2, 21)] == ["other", "one", "other", "other"]
    assert {i18n.plural_category("zh", n) for n in (0, 1, 2, 21)} == {"other"}
    credits = Msg.plural(12345, "{count} credit is left this month.", "{count} credits are left this month.")
    assert "12.345" in translate(credits, "de") and "12.345" in translate(credits, "es")
    assert "12\u00a0345" in translate(credits, "fr")
    assert "12,345" in translate(credits, "zh")
    one = Msg.plural(1, "{count} credit is left this month.", "{count} credits are left this month.")
    assert "1" in translate(one, "zh") and translate(one, "zh") != one, "Chinese has one text for every count"
    assert translate(Msg("Only the host can do that."), "fr") != "Only the host can do that."


def test_values_inside_messages_are_translated_too():
    names = join_names(["Mira", "Iris", "Bob"])
    assert names == "Mira, Iris and Bob"
    assert translate(names, "ru") == "Mira, Iris и Bob"
    error = Msg("The picture could not be created: {detail}", detail=Msg("unknown error"))
    assert translate(error, "ru") == "Не удалось создать картинку: неизвестная ошибка"
    both = join(Msg("Saved."), "", Msg("Enter a name."))
    assert both == "Saved. Enter a name."


def test_stored_messages_translate_by_their_start():
    saved = "The portrait could not be painted: Add your OpenAI API key in Settings."
    message = stored(saved, "The portrait could not be painted: {detail}")
    assert message == saved
    assert translate(message, "ru") == "Не удалось нарисовать портрет: Добавьте свой API-ключ OpenAI в Настройках."
    assert stored("", "x: {detail}") == ""


def test_responses_only_translate_messages():
    view = {"activity": Msg("Painting"), "name": "Painting", "rows": [{"headline": Msg("Voted for a picture")}]}
    assert localize(view, "ru") == {"activity": "Рисует", "name": "Painting", "rows": [{"headline": "Голос за картинку"}]}
    assert localize(view, "en") is view


def test_a_room_seen_in_russian(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        room, host = await ctx.rooms.create("Аня", "session-a")
        view = localize(build_view(room, host), "ru")
        assert view["startBlocker"] == (
            "Чтобы начать, нужно минимум 3 игрока. Добавьте ещё 2 игрока: пригласите людей по ссылке или QR-коду "
            "либо добавьте ИИ-игроков."
        )
        assert build_view(room, host)["startBlocker"].startswith("You need at least 3 players"), "English by default"
        assert localize({"decks": ctx.topics.decks(with_topics=False)}, "ru")["decks"][0]["name"] == "Стартовая колода"
        await room.close(host.id)
        assert localize(build_view(room, host), "ru")["closedReason"] == "Ведущий завершил игру."
        await ctx.rooms.shutdown()

    run(scenario())


def test_chat_headlines_translate():
    assert translate(opinion_headline(CHAT_VOTE, "Аня"), "ru") == "Голос за картинку игрока Аня"
    assert translate(opinion_headline(CHAT_COMMENT, None), "ru") == "Выбор: картинка"
    assert opinion_headline(CHAT_VOTE, "Anya") == "Voted for Anya's picture"
    assert translate(video_ready_text(None, 2), "ru") == "Видео лучшего момента раунда 2 готово. Смотрите его в Галерее этой игры."
    assert translate(video_failed_text(None, 2), "ru") == (
        "Не удалось сделать видео лучшего момента раунда 2. Почему — смотрите в Галерее."
    )
