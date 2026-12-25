"""The chat's director: who among the AI characters answers, how long their lines are, and when they pause."""

from __future__ import annotations

import random
from collections import Counter

import pytest

from pictureplayoff.ai import chatter
from pictureplayoff.ai.audio_tags import spoken_line, without_tags
from pictureplayoff.ai.chatter import CHATTY, NORMAL, QUIET, Speaker


def cast(*names: str) -> list[Speaker]:
    return [Speaker(id=name.lower().replace(" ", "-"), name=name) for name in names]


def ids(*names: str) -> list[str]:
    return [name.lower().replace(" ", "-") for name in names]


ENGLISH = cast("Mira", "Sherlock Holmes", "Gen Z girl", "67 Meme Kid", "Princess Donut", "Salvador Dalí")
RUSSIAN = cast("Алиса", "Ленин", "Пал Палыч", "Баронесса Ксения", "Мира")


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("Mira, what do you think?", ["Mira"]),
        ("I love the mirrors in this one", []),
        ("Mira's picture was great", ["Mira"]),
        ("Holmes, any clues?", ["Sherlock Holmes"]),
        ("sherlock??", ["Sherlock Holmes"]),
        ("Holmes and Mira, stop it", ["Sherlock Holmes", "Mira"]),
        ("That girl is fast", []),
        ("gen z girl, hi", ["Gen Z girl"]),
        ("Gen Z, what's up", ["Gen Z girl"]),
        ("my kid loves memes", []),
        ("meme kid, your turn", ["67 Meme Kid"]),
        ("Donut!", ["Princess Donut"]),
        ("dali, your move", ["Salvador Dalí"]),
    ],
)
def test_names_in_a_message_mention_their_characters(text: str, named: list[str]) -> None:
    assert chatter.mentions(text, ENGLISH) == ids(*named)


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("Алисе понравится", ["Алиса"]),
        ("с Алисой не поспоришь", ["Алиса"]),
        ("спроси Ленина", ["Ленин"]),
        ("я из Ленинграда", []),
        ("Палычу привет", ["Пал Палыч"]),
        ("а что скажет Ксении?", ["Баронесса Ксения"]),
        ("Баронессе слово", ["Баронесса Ксения"]),
        ("мир прекрасен", []),
        ("мировой рекорд", []),
        ("Мире привет", ["Мира"]),
    ],
)
def test_russian_names_are_mentioned_in_their_other_forms(text: str, named: list[str]) -> None:
    assert chatter.mentions(text, RUSSIAN) == ids(*named)


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("我觉得达利画得最好", ["达利"]),
        ("悟空，你怎么看？", ["孙悟空"]),
        ("Mira在月球上跳舞", ["Mira"]),
        ("张明你好", ["张明"]),
        ("不明白", []),
        ("空调太冷了", []),
    ],
)
def test_chinese_names_are_found_inside_a_sentence(text: str, named: list[str]) -> None:
    """Chinese is written without spaces: a name counts by two of its letters in a row, or in full."""
    assert chatter.mentions(text, cast("达利", "孙悟空", "Mira", "张明")) == ids(*named)


def test_a_one_word_name_counts_even_when_it_is_an_everyday_word() -> None:
    assert chatter.mentions("Is the princess late?", cast("Princess")) == ["princess"]
    assert chatter.mentions("Is the princess late?", cast("Princess Donut")) == [], "an everyday word alone isn't enough"


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("Princess, your turn", ["Princess Donut"]),
        ("тема огонь, кот, к тебе гости без стука?", ["Чеширский Кот"]),
        ("Кот!", ["Чеширский Кот"]),
        ("girl, you good?", ["Gen Z girl"]),
        ("Nice one, kid.", ["67 Meme Kid"]),
        ("кот вообще где", []),
        ("my kid loves memes", []),
        ("67, you there?", []),
    ],
)
def test_an_everyday_word_of_a_name_counts_when_it_calls_out_to_someone(text: str, named: list[str]) -> None:
    speakers = cast("Princess Donut", "Чеширский Кот", "Gen Z girl", "67 Meme Kid")
    assert chatter.mentions(text, speakers) == ids(*named)


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("it's just a drawing game vlad", ["Vladimir Harkonen"]),
        ("Harkonnen you fiend", ["Vladimir Harkonen"]),
        ("einstien is slow", ["Albert Einstein"]),
        ("sherl, any clues?", ["Sherlock Holmes"]),
        ("these homes are creepy", []),
        ("donuts are great", []),
        ("Carlos is here", []),
    ],
)
def test_names_count_by_their_short_forms_and_with_a_letter_off(text: str, named: list[str]) -> None:
    speakers = cast("Vladimir Harkonen", "Albert Einstein", "Sherlock Holmes", "Princess Donut", "Carl")
    assert chatter.mentions(text, speakers) == ids(*named)


@pytest.mark.parametrize(
    ("text", "everyone"),
    [
        ("Hey everyone!", True),
        ("you guys rock", True),
        ("What do y'all think?", True),
        ("Всем привет", True),
        ("Все, смотрите!", True),
        ("Ребята, кто первый?", True),
        ("Bonjour tout le monde !", True),
        ("Hallo zusammen!", True),
        ("Was meint ihr alle?", True),
        ("¡Hola a todos!", True),
        ("Me gustan todos los cuadros", False),
        ("大家好！", True),
        ("Ich mag alle Bilder", False),
        ("这幅画真好", False),
        ("Всё хорошо", False),
        ("это всё", False),
        ("I like all of it", False),
        ("Mira, nice one", False),
    ],
)
def test_a_message_to_everyone_is_noticed(text: str, everyone: bool) -> None:
    assert chatter.addresses_everyone(text) is everyone


def test_named_characters_always_answer_even_in_a_quiet_game() -> None:
    speakers = cast("Mira", "Holmes", "Iris")
    for _ in range(50):
        assert chatter.draft_replies("Holmes and Iris, what now?", speakers, level=QUIET) == ids("Holmes", "Iris")


def test_a_message_to_everyone_gets_several_answers() -> None:
    speakers = cast("Mira", "Holmes", "Iris", "Dali", "Frida")
    game = chatter.draft_replies("Hey everyone, how is it going?", speakers)
    assert len(game) == chatter.EVERYONE_MAX and len(set(game)) == len(game)
    assert chatter.draft_replies("Everyone, Frida first!", speakers)[0] == "frida", "the named one answers first"
    assert sorted(chatter.draft_replies("Hey everyone!", speakers, lounge=True)) == sorted(ids("Mira", "Holmes", "Iris", "Dali", "Frida"))


def test_a_message_naming_nobody_gets_one_answer_or_two() -> None:
    speakers = cast("Mira", "Holmes", "Iris")
    counts = Counter(len(chatter.draft_replies("What a round!", speakers, last="mira")) for _ in range(2000))
    assert set(counts) == {1, 2}
    assert 0.65 < counts[1] / 2000 < 0.75, counts
    for _ in range(200):
        assert "mira" not in chatter.draft_replies("What a round!", speakers, last="mira"), "who spoke last doesn't open"
    assert chatter.draft_replies("Hi!", cast("Mira")) == ["mira"], "a lone AI player always answers"


def test_a_busy_chat_gives_a_message_to_nobody_one_answer() -> None:
    speakers = cast("Mira", "Holmes", "Iris")
    assert all(len(chatter.draft_replies("What a round!", speakers, busy=True)) == 1 for _ in range(200))
    assert chatter.draft_replies("Holmes and Iris, what now?", speakers, busy=True) == ids("Holmes", "Iris"), (
        "named players still answer"
    )


def test_the_talk_while_people_draw_goes_round_and_draws_the_quiet_in() -> None:
    rested = Speaker("rested", "Rested", quiet_for=240.0)
    talker = Speaker("talker", "Talker", quiet_for=0.0)
    first = Counter(chatter.pick_rested([rested, talker]) for _ in range(2000))
    assert first["rested"] / 2000 == pytest.approx(chatter.REST_MAX / (chatter.REST_MAX + 1), abs=0.03)
    assert chatter.drawn_in(0.0) == 1.0 and chatter.drawn_in(10_000.0) == chatter.DRAWN_IN_MAX


def test_a_line_that_opens_like_an_earlier_one_is_noticed() -> None:
    assert chatter.repeated_opener("[laughs] Such exquisite futility, Leto.", ["Such exquisite screeching."]) == "Such exquisite"
    assert chatter.repeated_opener("Мой дорогой Ленин!", ["мой дорогой кот"]) == "Мой дорогой"
    assert chatter.repeated_opener("Ah, Sam!", ["Ah, but no."]) == "", "one word in common is no habit"
    assert chatter.repeated_opener("Brilliant.", ["Brilliant."]) == "", "a one-word line has no opening to repeat"


def test_chattiness_changes_how_often_lines_nobody_asked_for_come() -> None:
    """One setting for every AI player in a game, so it changes how much they all talk, not who of them does: a quiet
    game has fewer second answers, follow-ups, hellos and lines while people write, a chatty one more. Normal is every
    number as it stands."""
    speakers = cast("Mira", "Holmes", "Iris", "Dali", "Frida", "Alice")

    def share(happens) -> float:
        return sum(bool(happens()) for _ in range(3000)) / 3000

    second, follow, aside, lone = {}, {}, {}, {}
    for level in chatter.CHATTINESS:
        second[level] = share(lambda level=level: len(chatter.draft_replies("What a round!", speakers, level=level)) == 2)
        follow[level] = share(lambda level=level: chatter.follow_up("Nice try.", "mira", speakers, ["mira"], to="holmes", level=level))
        aside[level] = share(lambda level=level: chatter.draft_replies("Anya, nice one!", speakers, people=["Anya"], level=level))
        lone[level] = share(lambda level=level: chatter.follow_up("What a day.", "mira", speakers, ["mira"], level=level))
    for rates in (second, follow, aside, lone):
        assert rates[QUIET] < rates[NORMAL] < rates[CHATTY]
    assert second[NORMAL] == pytest.approx(1 - chatter.ONE_REPLY, abs=0.04)
    assert follow[NORMAL] == pytest.approx(chatter.FOLLOW_TARGET, abs=0.04)
    assert follow[CHATTY] == pytest.approx(chatter.CHANCE_MAX, abs=0.04), "however chatty, never every time"

    assert min(len(chatter.greeters(speakers, CHATTY)) for _ in range(200)) == 6, "everyone says hello"
    assert min(len(chatter.greeters(speakers, QUIET)) for _ in range(200)) == 2
    assert [len(chatter.draft_replies("Hey everyone!", speakers, level=level)) for level in chatter.CHATTINESS] == [2, 3, 5]
    assert [chatter.count(chatter.OPTIONAL_PER_ROUND, level) for level in chatter.CHATTINESS] == [6, 14, 22]
    spoken = ["mira", "holmes", "mira", "holmes"]  # an exchange stops after two lines, three, or four
    for level, most in chatter.EXCHANGE_MAX.items():
        again = [chatter.follow_up("Holmes?", "mira", speakers, spoken[:lines], level=level) for lines in (most - 1, most) for _ in range(100)]
        assert any(again[:100]) and not any(again[100:]), level


def test_a_person_always_gets_an_answer_however_quiet_the_game() -> None:
    speakers = cast("Mira", "Holmes", "Iris")
    assert all(chatter.draft_replies("What a round!", speakers, level=QUIET) for _ in range(300))
    assert all(chatter.draft_replies("Hi!", cast("Mira"), level=QUIET) == ["mira"] for _ in range(50))


def test_characters_quiet_for_longer_are_likelier_to_speak() -> None:
    rested = Speaker("rested", "Rested", quiet_for=300.0)
    busy = Speaker("busy", "Busy", quiet_for=0.0)
    assert rested.weight == pytest.approx(1 + chatter.QUIET_BONUS_MAX) and busy.weight == 1.0
    first = Counter(chatter.pick([rested, busy])[0] for _ in range(2000))
    assert first["rested"] > first["busy"] * 2


def test_a_word_between_people_often_gets_no_ai_answer() -> None:
    speakers = cast("Mira", "Holmes")
    answers = Counter(len(chatter.draft_replies("Anya, nice one!", speakers, people=["Anya"])) for _ in range(1000))
    assert set(answers) == {0, 1} and 0.4 < answers[0] / 1000 < 0.6


def test_a_line_naming_another_character_may_get_its_answer() -> None:
    speakers = cast("Mira", "Holmes", "Iris")
    answers = Counter(chatter.follow_up("Holmes, you're wrong.", "mira", speakers, ["mira"]) for _ in range(2000))
    assert set(answers) == {"holmes", None}
    assert answers["holmes"] / 2000 == pytest.approx(chatter.FOLLOW_NAMED, abs=0.04)
    full = ["mira", "holmes", "mira"]
    assert all(chatter.follow_up("Holmes, you're wrong.", "mira", speakers, full) is None for _ in range(100))
    assert all(chatter.follow_up("Mira, I agree with myself.", "mira", cast("Mira"), ["mira"]) is None for _ in range(50))


def test_whoever_a_line_was_said_to_may_answer_it_and_an_exchange_winds_down() -> None:
    speakers = cast("Mira", "Holmes", "Iris")
    first = Counter(chatter.follow_up("Nice try.", "mira", speakers, ["mira"], to="holmes") for _ in range(2000))
    assert set(first) == {"holmes", None}
    assert first["holmes"] / 2000 == pytest.approx(chatter.FOLLOW_TARGET, abs=0.04)
    second = Counter(chatter.follow_up("Nice try.", "holmes", speakers, ["mira", "holmes"], to="mira") for _ in range(2000))
    assert second["mira"] / 2000 == pytest.approx(chatter.FOLLOW_TARGET * chatter.FOLLOW_DECAY, abs=0.04)
    to_person = [chatter.follow_up("Holmes agrees?", "mira", speakers, ["mira"], to_person=True) for _ in range(200)]
    assert set(to_person) <= {"holmes", None}, "a line to a person gets an answer only from a character it names"
    alone = Counter(chatter.follow_up("What a day.", "mira", speakers, ["mira"]) for _ in range(4000))
    assert 1 - alone[None] / 4000 == pytest.approx(chatter.FOLLOW_PILE, abs=0.03), "now and then someone chimes in"
    assert all(chatter.follow_up("What a day.", "mira", speakers, ["holmes", "mira"]) is None for _ in range(200))


def test_characters_with_history_are_tied_by_their_bios_and_memories() -> None:
    ties = chatter.ties([
        ("harkonen", "Vladimir Harkonen", "He destroyed House Atreides."),
        ("leto", "Duke Leto Atreides", ""),
        ("donut", "Princess Donut", "Carl voted against me again."),
        ("carl", "Carl", ""),
        ("mira", "Mira", ""),
    ])
    assert ties["harkonen"] == {"leto"} and ties["leto"] == {"harkonen"}
    assert ties["donut"] == {"carl"} and ties["carl"] == {"donut"} and ties["mira"] == set()


def test_a_question_to_nobody_in_particular_may_get_answered() -> None:
    speakers = cast("Mira", "Holmes", "Iris")
    answers = Counter(chatter.follow_up("Who painted that?", "mira", speakers, ["mira"]) for _ in range(2000))
    assert None in answers and "mira" not in answers
    assert 1 - answers[None] / 2000 == pytest.approx(chatter.FOLLOW_QUESTION, abs=0.04)
    to_person = [chatter.follow_up("Anya, why?", "mira", speakers, ["mira"], people=["Anya"]) for _ in range(100)]
    assert set(to_person) == {None}, "a question to a person is theirs to answer"


def test_greetings_come_from_four_players_and_some_of_the_rest() -> None:
    assert sorted(chatter.greeters(cast("Mira", "Holmes"))) == ["holmes", "mira"]
    many = cast("A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8")
    sizes = [len(chatter.greeters(many)) for _ in range(500)]
    assert min(sizes) >= chatter.GREETING_CERTAIN and max(sizes) <= len(many)
    assert sum(sizes) / len(sizes) == pytest.approx(chatter.expected_greetings(len(many)), abs=0.2)


def test_word_caps_are_drawn_per_moment_and_follow_chattiness() -> None:
    normal = {chatter.cap("reply") for _ in range(500)}
    assert normal == {words for words, _weight in chatter.CAPS["reply"]}
    quiet = [chatter.cap("reply", QUIET) for _ in range(2000)]
    chatty = [chatter.cap("reply", CHATTY) for _ in range(2000)]
    assert sum(quiet) / len(quiet) < sum(chatty) / len(chatty)
    assert min(chatter.cap("results", QUIET) for _ in range(500)) >= chatter.MIN_WORDS
    assert max(normal) >= chatter.LONG_LINE, "now and then a character takes the floor"
    caps = [words for words, _weight in chatter.CAPS["reply"]]
    assert min(chatter.cap("reply", longer=True) for _ in range(300)) == caps[2], "a question by name: no curt answer"
    assert max(chatter.cap("reply", short=True) for _ in range(300)) < chatter.LONG_LINE, "after a long line, a short one"


def test_pauses_are_uneven_and_vanish_in_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    assert chatter.gap() == 0.0 and chatter.reading() == 0.0 and chatter.typing(40) == 0.0, "tests run without pauses"
    monkeypatch.setattr(chatter, "PACE", 1.0)
    gaps = [chatter.gap() for _ in range(2000)]
    assert min(gaps) >= 0.8 and max(gaps) <= 12.0
    assert sum(1 for seconds in gaps if seconds < 2.5) / len(gaps) == pytest.approx(0.6, abs=0.05)
    assert any(seconds > 6.0 for seconds in gaps), "now and then a long pause"
    assert min(chatter.gap(50) for _ in range(200)) >= 50 * chatter.READING, "a long line gets time to be read"
    assert chatter.reading(40) >= 40 * chatter.READING
    assert chatter.typing(10) == pytest.approx(10 * chatter.TYPING) and chatter.typing(500) == chatter.TYPING_MAX


def test_the_lounge_waits_a_little_longer_than_a_game_before_its_characters_talk_on_their_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert chatter.lounge_quiet() == 0.0, "tests run without pauses"
    monkeypatch.setattr(chatter, "PACE", 1.0)
    quiet = [chatter.lounge_quiet() for _ in range(2000)]
    low, high = chatter.LOUNGE_QUIET
    assert min(quiet) >= low and max(quiet) <= high * chatter.LULL_SCALE
    assert any(seconds > high for seconds in quiet), "now and then a longer lull, so it never keeps a beat"
    assert low > chatter.WAITING_QUIET[0], "the person may be reading or thinking"


def test_a_quiet_game_stays_quiet_longer_before_someone_speaks_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chatter, "PACE", 1.0)
    for quiet_of in (chatter.waiting_quiet, chatter.lounge_quiet, chatter.results_lull):
        average = {}
        for level in chatter.CHATTINESS:
            seconds = [quiet_of(level=level) for _ in range(1000)]
            average[level] = sum(seconds) / len(seconds)
        assert average[QUIET] == pytest.approx(average[NORMAL] * 2.5, rel=0.06)
        assert average[CHATTY] == pytest.approx(average[NORMAL] / 1.6, rel=0.06)


def test_a_line_far_past_its_cap_is_cut_back_to_whole_sentences() -> None:
    short = "[laughs] Nice one. Truly."
    assert chatter.trim_words(short, 3) == short, "within twice the cap, a line stays as it is"
    long = "[excited] What a picture! It has everything. [whispers] Even the cat. And a moon, and a boat, and a band."
    trimmed = chatter.trim_words(long, 3)
    assert trimmed == "[excited] What a picture!"
    line = spoken_line(trimmed)
    assert line.text == "What a picture!" and line.speech == trimmed and without_tags(line.speech) == line.text
    assert chatter.trim_words("One endless sentence with far too many words in it for any cap at all", 3).startswith("One endless")


def test_the_estimate_counts_what_the_director_does() -> None:
    speakers = cast("Mira", "Holmes", "Iris")
    trials = 4000
    replies = sum(len(chatter.draft_replies("What a round!", speakers)) for _ in range(trials)) / trials
    assert replies == pytest.approx(chatter.expected_replies(3) - chatter.FOLLOW_UPS, abs=0.05)
    assert chatter.expected_replies(1) == 1.0 and chatter.expected_replies(0) == 0.0
    assert chatter.expected_recap(1) == 1.0 and chatter.expected_recap(3) == 1 + chatter.RECAP_ANSWER
    assert 0 < chatter.expected_chime_ins(3) <= chatter.OPTIONAL_PER_ROUND
    for level in (QUIET, CHATTY):
        replies = sum(len(chatter.draft_replies("What a round!", speakers, level=level)) for _ in range(trials)) / trials
        counted = chatter.expected_replies(3, level=level) - chatter.chance(chatter.FOLLOW_UPS, level)
        assert replies == pytest.approx(counted, abs=0.05)
    talk = [chatter.expected_chime_ins(3, level=level) for level in chatter.CHATTINESS]
    assert talk == sorted(talk) and talk[0] < talk[2] / 2, "a chatty game's estimate counts more lines"


def test_chattiness_reads_any_stored_value() -> None:
    assert [chatter.chattiness(value) for value in ("quiet", "CHATTY", "", None, "loud")] == [QUIET, CHATTY, NORMAL, NORMAL, NORMAL]


def test_the_test_fixture_seeds_the_director() -> None:
    assert isinstance(chatter.rng, random.Random) and chatter.CHIME_INS is False
