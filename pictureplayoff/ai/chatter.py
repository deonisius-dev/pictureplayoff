"""The chat's director: which AI characters speak, when, and how much, in a game's chat and in the Lounge.

People in a group chat don't all answer every message. Most messages get one answer or none, a name gets that
person's answer, and messages are mostly short, now and then long. So no AI request decides who speaks: the
director is plain code.

- **A character named in a message always answers**, and a message to everyone gets several of them.
- **Otherwise one character answers, sometimes two.** Who is drawn by how long each has been quiet.
- **A line may get answered.** The character a line was said to (or one it names) may answer it, and so may someone
  else now and then, up to ``EXCHANGE_MAX`` AI lines in a row. Characters with history (``ties``: one's bio or memory
  names the other) turn to each other more often.
- **The room never goes dead.** While people write their pictures, a line comes whenever the chat has been quiet for
  a while (the game's ``_waiting_talk``, with ``WAITING_*``), to another character, a person, or the room. The Lounge
  has its own (``lounge.py``'s ``_idle_talk``, with ``LOUNGE_QUIET``): a few lines while its page is open, mostly
  between the characters, until the person does something again.

How much they all talk is the game's Chattiness (the lobby's AI players setting, or the Lounge's: Quiet, Normal or
Chatty): how often a line nobody asked for comes, and how long a line may be (``SPEAK_UP``, ``CAP_SCALES``).

Every line gets a ``Brief``: what it's for (whom it's for, what they said) and a word cap drawn for the moment, so
lengths vary the way people's do. Pauses between lines are uneven too, mostly short and sometimes long, and a line
takes as long to come as reading the one before and typing it would.

Tests make it instant and predictable: ``PACE = 0``, a seeded ``rng``, and ``CHIME_INS`` off (the optional lines: a
word on the topic, lines while people write their pictures, reactions to the results).
"""

from __future__ import annotations

import math
import random
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar

from ..config import DEFAULT_ROUNDS
from .audio_tags import without_tags

T = TypeVar("T")

rng = random.Random()
PACE = 1.0  # every pause is multiplied by this: tests set 0
CHIME_INS = True  # the optional lines (topic, while people write, after the results): tests switch them off

# ----------------------------------------------------------------- chattiness
# Chattiness is one setting for every AI character in a game (the lobby's AI players, ``RoomOptions.chattiness``) or in
# the Lounge, the functions' ``level``. Normal is every number below as it stands. It changes how often the characters
# speak up when nobody named them, and how long a line may be; a character named in a message, and a person's message,
# always get an answer. Until 2026-12-18 each character had a Chattiness of its own, which only weighed who spoke
# against the others: the same for everyone, it would change nothing but the lengths. So now it scales the chances
# of every line nobody asked for (a second answer, a follow-up, a word on the topic, the talk while people write), how
# many of them there may be, and the quiet before one.
QUIET = "quiet"
NORMAL = "normal"
CHATTY = "chatty"
CHATTINESS = (QUIET, NORMAL, CHATTY)
SPEAK_UP = {QUIET: 0.4, NORMAL: 1.0, CHATTY: 1.6}  # how often a line nobody asked for comes, against Normal
CHANCE_MAX = 0.85  # however chatty they are, a line that may come isn't certain to: the chat never turns into a machine
CAP_SCALES = {QUIET: 0.75, NORMAL: 1.0, CHATTY: 1.25}


def chattiness(value: Any) -> str:
    """A Chattiness setting as stored: Normal for anything else (an old one, a typo)."""
    text = str(value or "").strip().lower()
    return text if text in CHATTINESS else NORMAL


def chance(normal: float, level: str = NORMAL) -> float:
    """How often a line nobody asked for comes at this Chattiness, when it comes ``normal`` of the time at Normal."""
    rate = SPEAK_UP.get(level, 1.0)
    return normal * rate if rate <= 1.0 else min(max(normal, CHANCE_MAX), normal * rate)


def count(normal: int, level: str = NORMAL, least: int = 1) -> int:
    """How many lines a moment may have at this Chattiness, when it's ``normal`` at Normal."""
    return max(least, round(normal * SPEAK_UP.get(level, 1.0)))


def stretch(level: str = NORMAL) -> float:
    """How much longer the chat stays quiet before someone speaks up by themselves, against Normal."""
    return 1.0 / SPEAK_UP.get(level, 1.0)


# ---------------------------------------------------------------- who answers
ONE_REPLY = 0.7  # a message that names nobody gets one AI answer this often in a game, else two (``replies_one``)
LOUNGE_ONE_REPLY = 0.6  # in the Lounge, where the characters came to talk
EVERYONE_MAX = 3  # a message to everyone gets this many AI answers in a game (in the Lounge: every guest)
ASIDE_SILENT = 0.5  # a message that names only people (a word between them) goes unanswered this often
FOLLOW_TARGET = 0.6  # an AI line said to another character gets that character's answer this often
FOLLOW_NAMED = 0.65  # an AI line naming another character gets that character's answer this often
FOLLOW_QUESTION = 0.3  # an AI question naming nobody gets another character's answer this often
FOLLOW_PILE = 0.12  # an AI line to nobody in particular gets another character's quick take this often
FOLLOW_DECAY = 0.7  # each line further into an exchange, an answer is this much less likely (it winds down)
# AI lines in a row in one exchange (after a person's message, or at a moment of the game), by Chattiness.
EXCHANGE_MAX = {QUIET: 2, NORMAL: 3, CHATTY: 4}
# A character turns to someone it has history with (its bio or its memory names them, or theirs names it: Harkonen and
# Duke Leto, Alice and the Cheshire Cat, last game's rival) this much more often than to anyone else.
TIE_BOOST = 2.5
# The longer a character has been quiet, the likelier it is picked: its weight grows by one for every
# QUIET_BONUS_SECONDS, up to QUIET_BONUS_MAX more (one that hasn't spoken yet has the most).
QUIET_BONUS_SECONDS = 60.0
QUIET_BONUS_MAX = 1.5
# Who starts a line while people draw goes round more evenly: its weight grows by one every REST_SECONDS it has been
# quiet, up to REST_MAX times, so nobody holds the floor (a line to someone also draws a quiet one in: ``drawn_in``).
REST_SECONDS = 30.0
REST_MAX = 8.0
DRAWN_IN_MAX = 3.0
# When the chat is busy (BUSY_LINES AI lines in the last BUSY_SECONDS), a message naming nobody gets one answer, and
# lines get no follow-ups: people talking fast don't need a flood.
BUSY_LINES = 3
BUSY_SECONDS = 30.0
# A line said to someone a character has played earlier games with brings an earlier game to mind this often.
HISTORY_NUDGE = 0.4

# ------------------------------------------------------- the moments of a game
GREETING_CERTAIN = 4  # this many AI players say hello as a game starts; each one past them, GREETING_EXTRA of the time
GREETING_EXTRA = 0.5
RECAP_ANSWER = 0.5  # the talk about the last round: one opener, answered by another AI player this often
TOPIC_LINE = 0.6  # round 1: an AI player says something about the topic this often
TOPIC_LINE_LATER = 0.4  # later rounds, after the talk about the last round
# While people write and paint, the AI players keep the room going: once the chat has been quiet for a while, one of
# them says something (to another AI player, to a person, about the wait or the game), which may start a little
# exchange. People are concentrating at first, so the quiet it waits for is longer until someone's picture is in.
WAITING_LINES = 8  # at most this many such lines start a talk, a round (a long wait for one slow picture needs more)
WAITING_QUIET = (25.0, 45.0)  # seconds of quiet in the chat before one, while everyone is still writing
WAITING_QUIET_DONE = (15.0, 30.0)  # once a person's picture is in and they're waiting for the others
WAITING_LULL = 0.3  # now and then a longer lull, up to LULL_SCALE times as long, so it never keeps a beat
LULL_SCALE = 1.4
WAITING_TO_PEOPLE = 1  # of them, at most this many are said to a person a round (the AI players talk among themselves)
WAITING_LIKELY = 4.5  # about how many there are in a round (its length and people's chat decide; measured): for the estimate
WAITING_SLOW_AFTER = 90.0  # seconds into the pictures before anyone says something to whoever is still working
WAITING_MIN_LEFT = 30.0  # with a time limit: none when less than this is left
PEOPLE_TALKING = 20.0  # a person chatted this recently: no optional line now, their talk comes first
RESULTS_SECOND = 0.5  # after the votes: one AI player reacts to the results, and a second one this often
RESULTS_TO = 0.6  # the first reaction turns to someone (the winner, a voter, a rival) this often, else to the room
RESULTS_LULL = (45.0, 65.0)  # seconds of quiet while the host lingers on the results before one more line (once)
RESULTS_LULL_LIKELY = 0.4  # about how often a host lingers that long: for the estimate
# The aims of lines said to someone who didn't just speak: their request quotes that person's last line, if recent.
QUOTED_AIMS = frozenset({"waiting_to", "waiting_slow", "results_to"})
OPTIONAL_PER_ROUND = 14  # optional lines a round at most in each of its moments (while people write, after the results)
FOLLOW_UPS = 0.35  # about how many follow-ups an exchange gets: for the cost estimate
RESULTS_DELAY = 2.5  # seconds: the votes start showing once the winner's reveal has played
REVEAL_GAP = (2.0, 4.0)  # seconds between two votes showing in the chat

# ------------------------------------------------------------ the Lounge's own talk
# Nobody draws in the Lounge, but a get-together doesn't go dead either: once the conversation has been quiet this long
# (seconds, now and then a longer lull, as while people draw in a game), a character says something on its own. The
# person may be reading or thinking, so it waits a little longer than a game does.
LOUNGE_QUIET = (30.0, 50.0)

# -------------------------------------------------------------------- lengths
# A line's word cap is drawn for its moment: (words, weight), shortest first. A line comes out about as long as its
# cap, so the caps make the rhythm: mostly a quick line or a sentence or two, now and then a word or two, and about one
# line in twelve takes the floor (36 words or more: the talk about the last round and the crowning have the most).
# Every cap was raised by a fifth on 2026-12-05, when the lines felt cut short. The word counts that sort a cap into a
# quick line, a message or the floor (``prompts.QUICK_WORDS``, ``prompts.FLOOR_WORDS``, ``LONG_LINE``) moved with them,
# so each cap keeps its wording: change them together.
CAPS: dict[str, tuple[tuple[int, float], ...]] = {
    "reply": ((6, 0.13), (11, 0.27), (17, 0.27), (26, 0.25), (42, 0.06), (66, 0.02)),
    "follow": ((6, 0.2), (11, 0.3), (17, 0.27), (26, 0.18), (42, 0.05)),
    "greeting": ((10, 0.25), (17, 0.35), (26, 0.28), (42, 0.12)),
    "recap": ((18, 0.3), (30, 0.4), (42, 0.2), (60, 0.1)),
    "recap_answer": ((10, 0.3), (17, 0.35), (26, 0.27), (42, 0.08)),
    "topic": ((7, 0.35), (12, 0.35), (19, 0.2), (30, 0.1)),
    "waiting": ((7, 0.2), (12, 0.3), (19, 0.27), (30, 0.17), (48, 0.06)),
    "results": ((6, 0.2), (11, 0.3), (17, 0.25), (26, 0.17), (42, 0.08)),
    "final": ((14, 0.25), (24, 0.3), (38, 0.3), (60, 0.15)),
    "vote": ((18, 0.25), (26, 0.35), (36, 0.25), (48, 0.15)),
    "comment": ((22, 0.25), (30, 0.35), (42, 0.25), (54, 0.15)),
    "lounge_reply": ((10, 0.2), (17, 0.3), (26, 0.25), (42, 0.15), (66, 0.1)),
    "lounge_hello": ((12, 0.3), (19, 0.4), (30, 0.3)),
    "lounge_picture": ((7, 0.25), (12, 0.35), (19, 0.25), (30, 0.15)),
    "lounge_style": ((10, 0.25), (14, 0.35), (22, 0.25), (36, 0.15)),
    "lounge_idle": ((10, 0.25), (17, 0.3), (26, 0.25), (42, 0.14), (60, 0.06)),
}
MIN_WORDS = 5
LONG_LINE = 36  # words: a line this long has the floor; the line after it is a short one (``cap(..., short=True)``)
# What a vote's (or a commentator's pick's) feedback does, as its prompt says it (``prompts.VOTE_SHAPES``):
# (shape, weight).
VOTE_SHAPES = (("pick", 0.4), ("others", 0.4), ("verdict", 0.2))


@dataclass(frozen=True)
class Speaker:
    """An AI character the director may pick. ``quiet_for``: seconds since its last line (``math.inf``: none yet)."""

    id: str
    name: str
    quiet_for: float = math.inf

    @property
    def weight(self) -> float:
        return 1.0 + min(QUIET_BONUS_MAX, max(0.0, self.quiet_for) / QUIET_BONUS_SECONDS)


@dataclass(frozen=True)
class Brief:
    """What one line is for, as its prompt says it (``prompts.chat_brief``): ``aim`` (a key of ``prompts.CHAT_AIMS``),
    whom it answers (``target``) and what they said (``quote``), a fact it turns on (``focus``, a key of
    ``prompts.CHAT_FOCUS``), and at most how many words it has (``words``). A vote's feedback has a ``shape``
    instead of an aim (a key of ``prompts.VOTE_SHAPES``)."""

    words: int
    aim: str = ""
    target: str = ""
    quote: str = ""
    focus: str = ""
    shape: str = ""
    avoid: str = ""  # opening words its earlier lines started with: this one starts differently


@dataclass
class Step:
    """One line the director has planned. It waits in its chat's queue until ``not_before`` (``time.time()``), and
    the highest ``priority`` goes first (the oldest first among equals, by ``seq``). ``phases`` and ``round_id``:
    where it may still be said (empty: anywhere but a closed room). ``exchange`` groups the lines of one exchange,
    so a follow-up knows what was said before it; ``act`` (the Lounge) marks a line that answers the person, the
    only kind that may start a picture or music. ``data`` holds what the moment needs (the pictures a reaction
    looks at, say)."""

    moment: str
    speaker: str
    seq: int = 0
    priority: int = 0
    not_before: float = 0.0
    round_id: str = ""
    phases: tuple[str, ...] = ()
    trigger: str = ""
    exchange: int = 0
    aim: str = ""
    named: bool = False
    act: bool = False
    data: dict[str, Any] = field(default_factory=dict)


# ------------------------------------------------------------------- pauses
READING = 0.15  # seconds a word: the next line waits at least this long after a line, so people can read it


def gap(after_words: int = 0) -> float:
    """Seconds between two AI lines (counted from the last one shown; the next line is written meanwhile): mostly
    short, sometimes a few seconds, now and then a long pause, so the chat never keeps a beat; and never less than
    it takes to read the line before (``after_words`` long)."""
    roll = rng.random()
    if roll < 0.6:
        seconds = rng.uniform(0.8, 2.5)
    elif roll < 0.9:
        seconds = rng.uniform(2.5, 6.0)
    else:
        seconds = rng.uniform(6.0, 12.0)
    return max(seconds, READING * after_words) * PACE


def reading(words: int = 0) -> float:
    """Seconds before the first answer to a person's message (``words`` long) is written: time to read it, and to
    catch a quick second message that's answered with it."""
    return max(rng.uniform(0.8, 2.5), READING * words) * PACE


TYPING = 0.2  # seconds a word: a line shows no sooner than this long after its character started typing it
TYPING_MAX = 8.0


def typing(words: int) -> float:
    """Seconds a line of ``words`` takes to type: it shows no sooner (its character is "typing…" meanwhile), so a
    long line takes a moment more than a quick one."""
    return min(TYPING_MAX, TYPING * words) * PACE


def reveal_gap() -> float:
    """Seconds between two votes showing in the chat after the results."""
    return rng.uniform(*REVEAL_GAP) * PACE


def results_delay() -> float:
    """Seconds from the results to the first vote in the chat: the winner's reveal plays first."""
    return RESULTS_DELAY * PACE


def waiting_quiet(someone_done: bool = False, level: str = NORMAL) -> float:
    """Seconds of quiet in the chat before an AI player says something while people write their pictures: longer
    while everyone is still writing, shorter once someone is done and waiting; and now and then a longer lull. Longer
    in a quiet game, shorter in a chatty one."""
    low, high = WAITING_QUIET_DONE if someone_done else WAITING_QUIET
    seconds = rng.uniform(high, high * LULL_SCALE) if rng.random() < WAITING_LULL else rng.uniform(low, high)
    return seconds * stretch(level) * PACE


def results_lull(level: str = NORMAL) -> float:
    """Seconds of quiet while the host lingers on the results before one more line (``RESULTS_LULL``)."""
    return rng.uniform(*RESULTS_LULL) * stretch(level) * PACE


def lounge_quiet(level: str = NORMAL) -> float:
    """Seconds of quiet in the Lounge before a character says something on its own (``LOUNGE_QUIET``), and now and
    then a longer lull."""
    low, high = LOUNGE_QUIET
    seconds = rng.uniform(high, high * LULL_SCALE) if rng.random() < WAITING_LULL else rng.uniform(low, high)
    return seconds * stretch(level) * PACE


# -------------------------------------------------------------------- names
# Chinese, Japanese and Korean letters, written without spaces between words: each one is a word of its own, so a name
# is found in the middle of a sentence ("我觉得达利画得最好") by two of its letters in a row, or in full.
UNSPACED = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af"
WORD = re.compile(rf"[{UNSPACED}]|(?:(?![{UNSPACED}])\w)+")
# Words that make up names but are everyday words too ("Gen Z girl", "67 Meme Kid", "Princess Donut"): on their own
# they don't count as a mention. A name made of them is still mentioned by two of its words in a row, or in full.
COMMON = frozenset(
    """
    a an the and or of in on at to for with from by de da di del della la le les el los las van von der den du des
    mr mrs ms miss mister madam madame sir lady lord dame dr doc doctor prof professor king queen prince princess duke
    duchess count countess baron captain capt general sergeant officer agent chef master saint st san santa uncle aunt
    auntie granny grandma grandpa grandmother grandfather mom mum dad mama papa girl boy kid kids guy man woman baby
    bot robot cat dog big little lil old young new great good bad real super mega mini meme gen
    monsieur madame mademoiselle roi reine comte comtesse duc duchesse capitaine docteur maitre tonton tata mamie papi
    chat chien petit petite grand grande vieux vieille jeune
    senor senora senorita don dona rey reina principe princesa conde condesa duque duquesa capitan doctora maestro
    tio tia abuelo abuela abuelita gato gata perro pequeno pequena grande viejo vieja joven nuevo nueva
    die das dem ein eine herr frau fraulein konig konigin prinz prinzessin graf grafin herzog herzogin kapitan doktor
    meister onkel tante oma opa katze kater hund klein kleine kleiner gross grosse grosser alt alte alter jung junge
    дед дедушка баба бабушка тетя дядя мистер миссис доктор профессор капитан король королева принц принцесса граф
    графиня барон товарищ господин госпожа мадам кот кошка пес собака девочка мальчик девушка парень бот робот
    """.split()
)
CYRILLIC_ENDINGS = "аеиоуыэюяь"  # a Cyrillic name's last letter that its other forms change (Алиса → Алисе, Алису)
# The endings a Cyrillic name takes in its other forms (after ``fold``, where й is и): Алисе, Алисой, Ленину, Холмсом.
CYRILLIC_FORMS = frozenset(
    ("а", "я", "у", "ю", "е", "и", "ы", "ои", "ою", "еи", "ею", "ом", "ем", "ам", "ям", "ами", "ями", "ах", "ях", "ов", "ев")
)
# Words that speak to everyone in a chat, in the screens' languages. "всё" (everything) isn't one, and German "alle"
# and Spanish "todos" only open a message ("alle Bilder", "todos los cuadros" are all the pictures).
EVERYONE = re.compile(
    r"\b(?:everyone|everybody|all of you|you all|y'?all|each of you|you guys|guys|folks)\b"
    r"|\b(?:всем|вы все|ребята|народ|каждый из вас)\b|^\s*все\b"
    r"|\b(?:tout le monde|vous tous|vous toutes|chacun d['’]entre vous|les amis|les gars)\b"
    r"|\b(?:ihr alle|euch allen|alle zusammen|hallo zusammen|leute|jeder von euch)\b|^\s*alle\b"
    r"|\b(?:todo el mundo|a todos|ustedes|vosotros|chicos|chicas|gente|cada uno de ustedes)\b|^\s*todos\b"
    r"|大家|各位|你们",
    re.IGNORECASE | re.MULTILINE,
)


def fold(text: str) -> str:
    """``text`` for matching names: lower case, without accents (Dalí → dali, Ёжик → ежик)."""
    decomposed = unicodedata.normalize("NFKD", str(text or "").casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _words(text: str) -> list[str]:
    return WORD.findall(fold(text))


def _cyrillic(word: str) -> bool:
    return any("а" <= char <= "я" for char in word)


def _same(name_word: str, word: str) -> bool:
    """Whether ``word`` (in a message) is ``name_word`` (of a name): the same word, or for a Cyrillic name of four
    letters or more, one of its forms, its stem with a name's ending (Алиса → Алисе, Ленин → Ленину, Палыч → Палычу;
    but Мира isn't мир or мировой). A Latin name has to match in full ("Mira" isn't "mirror"); its possessive is fine
    ("Mira's" is "mira" and "s")."""
    if word == name_word:
        return True
    if len(name_word) < 4 or not _cyrillic(name_word):
        return False
    stem = name_word[:-1] if name_word[-1] in CYRILLIC_ENDINGS else name_word
    return word.startswith(stem) and word[len(stem) :] in CYRILLIC_FORMS


def _distinctive(name_word: str) -> bool:
    """A name's word that mentions it on its own: three letters or more, not a number, not an everyday word."""
    return len(name_word) >= 3 and not name_word.isdigit() and name_word not in COMMON


NICKNAME_MIN = 4  # a short form of a long name word has at least this many letters ("vlad" for Vladimir)
LONG_NAME_WORD = 6  # a name word this long can be shortened, or misspelled by a letter ("Harkonnen", "Einstien")


def _one_edit(a: str, b: str) -> bool:
    """Whether two different words are one letter apart: one added, dropped or changed, or two swapped."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
        swapped = len(diff) == 2 and diff[1] == diff[0] + 1 and (a[diff[0]], a[diff[1]]) == (b[diff[1]], b[diff[0]])
        return len(diff) == 1 or swapped
    short, long = (a, b) if len(a) < len(b) else (b, a)
    return any(long[:i] + long[i + 1 :] == short for i in range(len(long)))


def _nickname(name_word: str, word: str) -> bool:
    """Whether ``word`` is what people write for a long, distinctive name word: its beginning ("vlad", "sherl"), or
    the word with one letter off ("harkonnen" for Harkonen, "einstien" for Einstein)."""
    if len(name_word) < LONG_NAME_WORD or len(word) < NICKNAME_MIN or _cyrillic(name_word) != _cyrillic(word):
        return False
    if name_word.startswith(word):
        return True
    return len(word) >= LONG_NAME_WORD and word[:2] == name_word[:2] and _one_edit(word, name_word)


def _called(text: str) -> set[int]:
    """The indexes of the words a message calls out to someone with, set off by punctuation on both sides: "Kot, ...",
    "..., kid!", "Princess, your turn" (the words of ``fold(text)``, as ``_words`` gives them)."""
    folded = fold(text)
    found: set[int] = set()
    for index, match in enumerate(WORD.finditer(folded)):
        before, after = folded[: match.start()].rstrip(), folded[match.end() :].lstrip()
        if (not before or before[-1] in ",.!?;:—-") and (not after or after[0] in ",.!?"):
            found.add(index)
    return found


def _find(tokens: Sequence[str], name: Sequence[str], called: set[int] = frozenset()) -> int | None:  # type: ignore[assignment]
    """Where a name (its words) is mentioned in a message's words: the index of the first word that does, or None.
    A one-word name counts on its own; a longer name by a distinctive word, or by two of its words in a row. A long
    distinctive word also counts by its beginning or with a letter off, as people write names in a chat; and any word
    of it counts when the message calls out to someone with it (``called``: "Кот, …" for the Cheshire Cat)."""
    for at, word in enumerate(tokens):
        for index, name_word in enumerate(name):
            if not _same(name_word, word):
                if _distinctive(name_word) and _nickname(name_word, word):
                    return at
                continue
            pair = index + 1 < len(name) and at + 1 < len(tokens) and _same(name[index + 1], tokens[at + 1])
            if len(name) == 1 or pair or _distinctive(name_word) or (at in called and not name_word.isdigit()):
                return at
    return None


def mentions(text: str, speakers: Sequence[Speaker]) -> list[str]:
    """The speakers named in ``text`` (their ids), in the order they're mentioned."""
    tokens = _words(text)
    called = _called(text)
    found: dict[str, int] = {}
    if tokens:
        for speaker in speakers:
            name = _words(speaker.name)
            at = _find(tokens, name, called) if name else None
            if at is not None:
                found[speaker.id] = at
    return sorted(found, key=lambda speaker_id: found[speaker_id])


def names_anyone(text: str, names: Iterable[str]) -> bool:
    """Whether ``text`` mentions any of ``names`` (people, for an aside between them)."""
    tokens = _words(text)
    return bool(tokens) and any(_find(tokens, _words(name)) is not None for name in names if _words(name))


def addresses_everyone(text: str) -> bool:
    """Whether a message speaks to everyone ("everyone", "guys", "всем", "ребята"…)."""
    return bool(EVERYONE.search(str(text or "").casefold()))


# ------------------------------------------------------------------ drafting
def _weighted(items: Sequence[T], weights: Sequence[float]) -> T:
    total = sum(weights)
    if total <= 0:
        return rng.choice(list(items))
    roll = rng.random() * total
    for item, weight in zip(items, weights, strict=True):
        roll -= weight
        if roll < 0:
            return item
    return items[-1]


def choose(items: Sequence[T], weights: Sequence[float]) -> T:
    """One of ``items``, drawn by its weight."""
    return _weighted(items, weights)


def pick(speakers: Sequence[Speaker], count: int = 1, boost: dict[str, float] | None = None) -> list[str]:
    """``count`` of ``speakers`` (their ids), drawn by weight without repeats: ones quiet for longer first.
    ``boost`` multiplies some of the weights (the round's winner, say)."""
    pool = list(speakers)
    chosen: list[str] = []
    while pool and len(chosen) < count:
        weights = [speaker.weight * (boost or {}).get(speaker.id, 1.0) for speaker in pool]
        speaker = _weighted(pool, weights)
        chosen.append(speaker.id)
        pool.remove(speaker)
    return chosen


def replies_one(lounge: bool = False, level: str = NORMAL) -> float:
    """How often a message that names nobody gets one answer (``ONE_REPLY``, ``LOUNGE_ONE_REPLY``), else two."""
    return 1.0 - chance(1.0 - (LOUNGE_ONE_REPLY if lounge else ONE_REPLY), level)


def draft_replies(
    text: str,
    speakers: Sequence[Speaker],
    *,
    people: Iterable[str] = (),
    last: str = "",
    lounge: bool = False,
    busy: bool = False,
    level: str = NORMAL,
) -> list[str]:
    """Who answers a person's message ``text`` (their ids, in the order they answer).

    Every character it names answers. A message to everyone gets ``EVERYONE_MAX`` of them in a game (named ones
    first) and every guest in the Lounge. A message that names only people (``people``: everyone else's names) is a
    word between them: ``ASIDE_SILENT`` of the time nobody answers, else one does. Otherwise one character answers,
    or two (only one when the chat is ``busy``), picked by weight; ``last``, who spoke last, doesn't open unless named.
    ``level``: the game's Chattiness (fewer of them speak up in a quiet one, but a person always gets an answer).
    """
    if not speakers:
        return []
    named = mentions(text, speakers)
    if addresses_everyone(text):
        rest = pick([speaker for speaker in speakers if speaker.id not in named], len(speakers))
        everyone = named + rest
        return everyone if lounge else everyone[: max(len(named), count(EVERYONE_MAX, level, least=2))]
    if named:
        return named
    if names_anyone(text, people):
        if rng.random() < 1.0 - chance(1.0 - ASIDE_SILENT, level):
            return []
        answers = 1
    else:
        answers = 1 if len(speakers) == 1 or busy or rng.random() < replies_one(lounge, level) else 2
    pool = [speaker for speaker in speakers if speaker.id != last] or list(speakers)
    return pick(pool, answers)


def pick_rested(speakers: Sequence[Speaker]) -> str:
    """Who starts a line while people draw (an id): the longer one has been quiet, the likelier (``REST_SECONDS``,
    ``REST_MAX``), so the talk goes round and nobody holds the floor."""
    weights = [min(REST_MAX, 1.0 + max(0.0, speaker.quiet_for) / REST_SECONDS) for speaker in speakers]
    return _weighted(list(speakers), weights).id


def drawn_in(quiet_for: float) -> float:
    """How much likelier a character is to be spoken to for having been quiet ``quiet_for`` seconds: it draws them in
    (up to ``DRAWN_IN_MAX`` times)."""
    return min(DRAWN_IN_MAX, 1.0 + max(0.0, quiet_for) / QUIET_BONUS_SECONDS)


def follow_up(
    text: str,
    speaker_id: str,
    speakers: Sequence[Speaker],
    spoken: Sequence[str],
    people: Iterable[str] = (),
    *,
    to: str = "",
    to_person: bool = False,
    ties: Iterable[str] = (),
    level: str = NORMAL,
) -> str | None:
    """Who answers an AI character's line ``text``, if anyone. The character it was said to (``to``, another AI
    character) answers ``FOLLOW_TARGET`` of the time; a character it names, ``FOLLOW_NAMED``; and when it was said to
    nobody in particular, a question gets someone else's answer ``FOLLOW_QUESTION`` of the time, and a lone line (the
    exchange's only one) someone's quick take ``FOLLOW_PILE`` of the time (likelier from one of its ``ties``). A line to a person
    (``to_person``, or one naming one of ``people``) is theirs to answer. Each line further into the exchange, an
    answer is ``FOLLOW_DECAY`` times less likely. ``spoken``: who said this exchange's AI lines so far, in order; an
    exchange stops at ``EXCHANGE_MAX`` lines. ``level``: the game's Chattiness (a quiet one has fewer of them all)."""
    if len(spoken) >= EXCHANGE_MAX.get(level, EXCHANGE_MAX[NORMAL]):
        return None
    others = [speaker for speaker in speakers if speaker.id != speaker_id]
    if not others:
        return None
    decay = FOLLOW_DECAY ** max(0, len(spoken) - 1)
    if to and any(speaker.id == to for speaker in others):
        return to if rng.random() < chance(FOLLOW_TARGET, level) * decay else None
    named = mentions(text, others)
    if named:
        return named[0] if rng.random() < chance(FOLLOW_NAMED, level) * decay else None
    if to_person or names_anyone(text, people):
        return None
    if text.rstrip().endswith("?"):
        return pick(others)[0] if rng.random() < chance(FOLLOW_QUESTION, level) * decay else None
    if len(spoken) == 1 and rng.random() < chance(FOLLOW_PILE, level):  # a lone line, not one of several already planned
        return pick(others, 1, {speaker_id: TIE_BOOST for speaker_id in ties})[0]
    return None


def ties(characters: Sequence[tuple[str, str, str]]) -> dict[str, set[str]]:
    """Who has history with whom among AI characters (``characters``: their id, name, and what they know: bio and
    memory): two characters are tied when either one's text names the other (Harkonen's bio names House Atreides,
    Princess Donut's diary names Carl). For each id, the ids it's tied to."""
    speakers = [Speaker(character_id, name) for character_id, name, _text in characters]
    found: dict[str, set[str]] = {character_id: set() for character_id, _name, _text in characters}
    for character_id, _name, text in characters:
        for other in mentions(text, [speaker for speaker in speakers if speaker.id != character_id]):
            found[character_id].add(other)
            found[other].add(character_id)
    return found


def greeters(speakers: Sequence[Speaker], level: str = NORMAL) -> list[str]:
    """Who says hello as a game starts, in order: ``GREETING_CERTAIN`` of the AI players, and each one past them
    ``GREETING_EXTRA`` of the time (fewer in a quiet game, more in a chatty one)."""
    order = pick(speakers, len(speakers))
    sure = count(GREETING_CERTAIN, level)
    certain, rest = order[:sure], order[sure:]
    return certain + [speaker_id for speaker_id in rest if rng.random() < chance(GREETING_EXTRA, level)]


def cap(kind: str, level: str = NORMAL, *, longer: bool = False, short: bool = False) -> int:
    """A line's word cap, drawn for its moment (``CAPS``): a little longer in a chatty game, shorter in a quiet one
    (``level``, its Chattiness). ``longer``: the moment invites more (a question put to the character by name), so the shortest caps are
    left out; ``short``: the line before was a long one, so only the shorter half is drawn from."""
    options = CAPS[kind]
    if short:
        options = options[: max(1, (len(options) + 1) // 2)]
    elif longer and len(options) > 3:
        options = options[2:]
    words = _weighted([words for words, _weight in options], [weight for _words, weight in options])
    return max(MIN_WORDS, round(words * CAP_SCALES.get(level, 1.0)))


def vote_shape() -> str:
    """What a vote's feedback does this time (``VOTE_SHAPES``)."""
    return _weighted([shape for shape, _weight in VOTE_SHAPES], [weight for _shape, weight in VOTE_SHAPES])


# ------------------------------------------------------------------- repeats
def opener(text: str) -> str:
    """A line's first two words, as a character's habit shows in them ("such exquisite", "ah but")."""
    return " ".join(_words(without_tags(text))[:2])


def repeated_opener(text: str, earlier: Iterable[str]) -> str:
    """The opening words of ``text``, as written, when it opens the way one of the character's ``earlier`` lines did
    (ignoring case and accents), else "": a habit a character falls into in short lines, which its next try is asked
    to avoid."""
    start = opener(text)
    if len(start.split()) < 2 or not any(opener(line) == start for line in earlier):
        return ""
    return " ".join(WORD.findall(without_tags(text))[:2])


# ------------------------------------------------------------------- lengths
SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def count_words(text: str) -> int:
    """Words in a line as people read it (audio tags don't count)."""
    return len(WORD.findall(without_tags(text)))


def trim_words(raw: str, limit: int) -> str:
    """A line far past its cap cut back to its first sentences: the ones that fit in about one and a half times
    ``limit``, and always the first one (a sentence is never cut). Audio tags stay with their sentence, so the
    voice's version still matches the words. A line within twice its cap stays as it is."""
    if limit <= 0 or count_words(raw) <= 2 * limit:
        return raw
    kept: list[str] = []
    words = 0
    for sentence in SENTENCE_END.split(str(raw).strip()):
        count = count_words(sentence)
        if kept and words + count > limit * 1.5:
            break
        kept.append(sentence)
        words += count
    return " ".join(kept)


# ------------------------------------------------------- what the estimate counts
def expected_replies(ai_count: int, lounge: bool = False, level: str = NORMAL) -> float:
    """About how many AI lines a person's message that names nobody gets, follow-ups included."""
    if ai_count <= 0:
        return 0.0
    if ai_count == 1:
        return 1.0
    one = replies_one(lounge, level)
    return one + 2 * (1 - one) + chance(FOLLOW_UPS, level)


def expected_greetings(ai_count: int, level: str = NORMAL) -> float:
    """About how many AI players say hello as a game starts."""
    sure = count(GREETING_CERTAIN, level)
    return min(ai_count, sure) + chance(GREETING_EXTRA, level) * max(0, ai_count - sure)


def expected_recap(ai_count: int, level: str = NORMAL) -> float:
    """About how many AI lines talk about the last round as a round after the first starts."""
    if ai_count <= 0:
        return 0.0
    return 1.0 + (chance(RECAP_ANSWER, level) if ai_count > 1 else 0.0)


def expected_chime_ins(ai_count: int, rounds: int = DEFAULT_ROUNDS, level: str = NORMAL) -> float:
    """About how many optional lines a round gets on average (a word on the topic, lines while people write,
    reactions to the results), follow-ups included, within ``OPTIONAL_PER_ROUND``. The talk while people write comes
    after a quiet that a quiet game stretches and a chatty one cuts short, so it scales like the chances."""
    if ai_count <= 0:
        return 0.0
    rounds = max(1, rounds)
    follow = 1.0 + (chance(FOLLOW_UPS, level) if ai_count > 1 else 0.0)  # a line and the answers it gets
    topic = (chance(TOPIC_LINE, level) + chance(TOPIC_LINE_LATER, level) * (rounds - 1)) / rounds * follow
    waiting = WAITING_LIKELY / stretch(level) * follow
    second = chance(RESULTS_SECOND, level) if ai_count > 1 else 0.0
    results = (1.0 + second + chance(RESULTS_LULL_LIKELY, level)) * follow
    return min(float(count(OPTIONAL_PER_ROUND, level)), topic + waiting + results)
