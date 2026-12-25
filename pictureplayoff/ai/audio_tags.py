"""Audio tags: how an AI character's line is said, written into the line itself.

With AI voices on, AI players write the lines they say aloud with audio tags for the speech model: short
directions in square brackets, in English, such as ``[laughs]``, ``[whispers]`` or ``[strong German accent]``.
ElevenLabs' Eleven v3 and v4 models act them out (older ones would read them aloud: the provider takes them out
for those). The voice reads a line with its tags; everyone reads it without them.

A character never sees the tags it used before (the chat it reads has the words alone), so it fell into opening every
line with the same sound: replayed on saved games (2026-12-03), Gemini opened every line of Harkonen, the Cheshire Cat
and Einstein with ``[chuckles]``, and of Carl with ``[sighs]``. The rules now say a laugh comes after what it reacts
to, and ``calm_opening_sounds`` keeps a laugh or a sigh before a line's first word from becoming a habit.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from ..util import clean_text

# A tag and the spaces around it: a few words in square brackets, on one line.
TAG = re.compile(r"[ \t]*\[[^\[\]\n]{1,80}\][ \t]*")
# A tag's words, without its brackets.
TAG_WORDS = re.compile(r"\[([^\[\]\n]{1,80})\]")
# The tags before a line's first word: its accent tag, and whatever the line opens with.
OPENING = re.compile(r"^\s*(?:\[[^\[\]\n]{1,80}\]\s*)+")
# A laugh, however it's written: [laughs], [chuckles darkly], [giggling], [cackles]…
LAUGH = re.compile(r"\b(?:laugh|chuckl|giggl|snicker|chortl|cackl|guffaw|titter)", re.I)
# A sigh: [sighs], [sighing heavily], [deep sigh]… (not [insightful]).
SIGH = re.compile(r"\bsigh", re.I)
# The sounds a character falls into opening its lines with. Each opens its lines at most once in SOUND_GAP of them: a
# line that opens with one when one of the character's last SOUND_GAP - 1 lines opened with the same is read without it.
OPENING_SOUNDS = (LAUGH, SIGH)
SOUND_GAP = 4
# What a tag leaves no space before or after when it's taken out: punctuation that closes or opens words.
CLOSERS = frozenset(",.!?;:…)]}»”’")
OPENERS = frozenset("([{«“‘")


def without_tags(text: str) -> str:
    """``text`` as people read it: its audio tags taken out, with the spaces around them tidied up."""
    out = str(text or "")
    while True:
        match = TAG.search(out)
        if match is None:
            break
        before, after = out[: match.start()], out[match.end() :]
        joined = not before or not after or before.endswith("\n") or after.startswith("\n")
        gap = "" if joined or after[0] in CLOSERS or before[-1] in OPENERS else " "
        out = before + gap + after
    return re.sub(r"\n{3,}", "\n\n", out).strip()


@dataclass(frozen=True)
class Line:
    """An AI character's line: ``text`` for everyone to read, and ``speech`` for its voice when the line has
    audio tags (empty: the voice reads ``text``)."""

    text: str
    speech: str = ""


def spoken_line(raw: str, max_chars: int | None = None) -> Line:
    """An AI answer as a line: shown without its tags (cut at ``max_chars``) and read aloud with them. A line too
    long to show in full is read aloud as it's shown, without tags."""
    speech = clean_text(raw, None)
    full = without_tags(speech)
    text = clean_text(full, max_chars)
    if not text or text != full or speech == text:
        return Line(text)
    return Line(text, speech)


def opening_tags(speech: str) -> list[str]:
    """The words of the audio tags before a line's first word: its accent tag, and whatever the line opens with."""
    lead = OPENING.match(str(speech or ""))
    return TAG_WORDS.findall(lead.group(0)) if lead else []


def opens_with(speech: str, sound: re.Pattern[str]) -> bool:
    """Whether a line's voice makes ``sound`` (``LAUGH``, ``SIGH``) before its first word ("[strong German accent]
    [chuckles] Ah, …")."""
    return any(sound.search(tag) for tag in opening_tags(speech))


def calm_opening_sounds(speech: str, earlier: Sequence[str]) -> str:
    """``speech`` (a line with its audio tags) without the laugh or the sigh before its first word when one of the
    character's ``earlier`` lines (their speech, oldest first; its last ``SOUND_GAP - 1`` count) opened with the same
    sound, so a laugh or a sigh before the words stays a moment rather than a habit. Each sound is its own: a laugh
    after lines that opened with a sigh stays. The line's other opening tags stay, and so do the sounds after its
    first word. The words everyone reads don't change."""
    recent = list(earlier)[-(SOUND_GAP - 1):]
    habits = [
        sound for sound in OPENING_SOUNDS
        if opens_with(speech, sound) and any(opens_with(line, sound) for line in recent)
    ]
    if not habits:
        return speech
    lead = OPENING.match(speech)
    assert lead is not None  # it opens with one
    kept = [f"[{tag}]" for tag in opening_tags(speech) if not any(sound.search(tag) for sound in habits)]
    return " ".join([*kept, speech[lead.end():]])
