"""The language an AI character speaks, from the alphabet its name is written in.

A character gets its language when it's made (``CharacterService.create``), and the prompts use it wherever the game or
the Lounge leaves the AI language to each AI ("Each AI's own"). Before, the prompts told the AI to write "in the language
the name is written in", and the AI guessed: a name in Latin letters could come out Spanish ("Salvador Dalí") or French
("Napoleon"). Now the alphabet decides, the same way every time: Latin letters are English, Cyrillic is Russian, and so
on. A name without letters (digits, emoji) takes the language of the screen it was made on, and so does a name in Latin
letters made on a screen in a language written in them: "Napoleon" made on a French screen speaks French.
"""

from __future__ import annotations

import unicodedata

# A word in a letter's Unicode name ("CYRILLIC SMALL LETTER A") → the language of a character named in that alphabet.
# The first that matches wins.
SCRIPTS: tuple[tuple[str, str], ...] = (
    ("LATIN", "English"),
    ("CYRILLIC", "Russian"),
    ("GREEK", "Greek"),
    ("ARMENIAN", "Armenian"),
    ("GEORGIAN", "Georgian"),
    ("HEBREW", "Hebrew"),
    ("ARABIC", "Arabic"),
    ("DEVANAGARI", "Hindi"),
    ("BENGALI", "Bengali"),
    ("GURMUKHI", "Punjabi"),
    ("GUJARATI", "Gujarati"),
    ("TAMIL", "Tamil"),
    ("TELUGU", "Telugu"),
    ("KANNADA", "Kannada"),
    ("MALAYALAM", "Malayalam"),
    ("SINHALA", "Sinhala"),
    ("THAI", "Thai"),
    ("LAO", "Lao"),
    ("KHMER", "Khmer"),
    ("MYANMAR", "Burmese"),
    ("ETHIOPIC", "Amharic"),
    ("HANGUL", "Korean"),
    ("HIRAGANA", "Japanese"),
    ("KATAKANA", "Japanese"),
    ("CJK", "Chinese"),
)

# Letters only some languages of an alphabet have: a Cyrillic name with "ї" is Ukrainian, not Russian.
CYRILLIC_LETTERS: tuple[tuple[str, str], ...] = (
    ("ў", "Belarusian"),
    ("ієїґ", "Ukrainian"),
    ("ђћџљњј", "Serbian"),
    ("әғқңұ", "Kazakh"),
)
ARABIC_LETTERS: tuple[tuple[str, str], ...] = (("پچژگ", "Persian"),)
REFINED = {"Russian": CYRILLIC_LETTERS, "Arabic": ARABIC_LETTERS}

DEFAULT_LANGUAGE = "English"
# The screen languages' own names in English, for a name without letters.
SCREEN_LANGUAGES = {"en": "English", "de": "German", "es": "Spanish", "fr": "French", "ru": "Russian", "zh": "Chinese"}
# The screen languages written in Latin letters: a Latin name made on a screen in one of them speaks its language.
LATIN_LANGUAGES = frozenset({"English", "French", "German", "Spanish"})


def _script(char: str) -> str:
    """The language of the alphabet a letter belongs to, or ""."""
    try:
        words = set(unicodedata.name(char).replace("-", " ").split())
    except ValueError:
        return ""
    return next((language for word, language in SCRIPTS if word in words), "")


def language_of_name(name: str, fallback: str = DEFAULT_LANGUAGE) -> str:
    """The language a character called ``name`` speaks: the one of the alphabet most of its letters are in (a name with
    Japanese kana is Japanese, even with more kanji than kana). ``fallback``: the language of the screen it's made on (or
    the one it spoke before it was renamed), for a name with no letters, and for a name in Latin letters when that
    language is written in them (French, German, Spanish)."""
    counts: dict[str, int] = {}
    for char in str(name or ""):
        if char.isalpha():
            language = _script(char)
            if language:
                counts[language] = counts.get(language, 0) + 1
    if not counts:
        return fallback or DEFAULT_LANGUAGE
    if "Japanese" in counts:
        return "Japanese"
    language = max(counts, key=counts.__getitem__)  # the first one seen wins a tie
    if language == DEFAULT_LANGUAGE and fallback in LATIN_LANGUAGES:
        return fallback
    letters = str(name).casefold()
    for marks, refined in REFINED.get(language, ()):
        if any(mark in letters for mark in marks):
            return refined
    return language


def screen_language(code: str | None) -> str:
    """A screen language's name in English ("ru": "Russian"), for a character's name without letters."""
    return SCREEN_LANGUAGES.get((code or "").strip().lower(), DEFAULT_LANGUAGE)
