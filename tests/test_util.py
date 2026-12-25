"""Small helpers: text cleanup."""

from pictureplayoff.ai.audio_tags import (
    LAUGH,
    SIGH,
    SOUND_GAP,
    Line,
    calm_opening_sounds,
    opening_tags,
    opens_with,
    spoken_line,
    without_tags,
)
from pictureplayoff.util import clean_line, clean_text


def test_audio_tags_are_for_the_voice_and_people_read_the_words():
    said = "[strong German accent] [excited] Wunderbar! That picture [laughs] is mine.\n[sighs] Or so I hoped…"
    assert without_tags(said) == "Wunderbar! That picture is mine.\nOr so I hoped…"
    assert without_tags("Well, that went well. [laughs]") == "Well, that went well."
    assert without_tags("Great [sighs]! And [whispers], quietly, («[giggles] hush»)") == "Great! And, quietly, («hush»)"
    assert without_tags("Hello[laughs]there") == "Hello there"
    assert without_tags("Quoi ? Non !") == "Quoi ? Non !", "spaces of the line's own stay"
    assert without_tags("(laughs) *waves* [an unclosed tag") == "(laughs) *waves* [an unclosed tag", "only tags go"
    assert without_tags("[laughs] [sighs]") == ""

    assert spoken_line("  [excited] Hello there!  ") == Line("Hello there!", "[excited] Hello there!")
    assert spoken_line("Hello there!") == Line("Hello there!"), "no tags: the voice reads the text"
    assert spoken_line("[laughs]") == Line(""), "nothing to read"
    long = spoken_line("[excited] " + "word " * 300, 900)
    assert long.text.endswith("...") and long.speech == "", "a line cut to fit is read aloud as it's shown"


def test_a_laugh_or_a_sigh_before_the_words_stays_a_moment_and_never_a_habit():
    """The model never sees the tags it used before, so a character fell into opening every line with the same laugh
    or sigh: one before the words goes when one of the character's last lines opened with the same."""
    accent = "[strong German accent]"
    calm = calm_opening_sounds
    first = f"{accent} [chuckles] Ah, Derek. Such quaint company."
    assert opening_tags(first) == ["strong German accent", "chuckles"] and opens_with(first, LAUGH)
    assert not opens_with(f"{accent} Ah, Derek. [laughs]", LAUGH) and not opens_with("Ha! [laughs]", LAUGH)
    assert opens_with("[laughing softly] Oh no.", LAUGH) and opens_with("[delighted] [cackles] Mine!", LAUGH)
    assert opens_with("[sighs heavily] Fine.", SIGH) and opens_with("[deep sigh] Fine.", SIGH)
    assert not opens_with("[insightful] Indeed.", SIGH) and not opens_with("[sighs] Fine.", LAUGH)
    assert not opens_with("", LAUGH) and opening_tags("No tags.") == []

    assert calm(first, []) == first, "a laugh before the words, now and then"
    assert calm(first, ["[sighs] Fine.", f"{accent} Hello. [laughs]"]) == first, "one after the words doesn't count"
    again = f"{accent} [delighted] [chuckles] Ah, Derek!"
    assert calm(again, [first]) == f"{accent} [delighted] Ah, Derek!", "not right after another: its other tags stay"
    assert calm("[giggles] Oh no.", [first, "a", "b"]) == "Oh no."
    assert SOUND_GAP == 4 and calm("[giggles] Oh no.", [first, "a", "b", "c"]) == "[giggles] Oh no.", (
        "three lines without one since: a laugh before the words again"
    )
    later = f"{accent} Ah, Derek. [chuckles] Such quaint company."
    assert calm(later, [first]) == later, "a laugh after its first words stays"
    assert without_tags(calm(again, [first])) == without_tags(again), "the words everyone reads don't change"

    sigh = "[sighs] Of course the cat won."
    assert calm(sigh, ["[sighs] Fine.", "x"]) == "Of course the cat won.", "a sigh before every line is a habit too"
    assert calm(sigh, [first]) == sigh and calm(first, [sigh]) == first, "each sound is its own"
    assert calm("[sighs] [laughs] Fine.", ["[sighs] No.", "[chuckles] Ha."]) == "Fine.", "both, when both are habits"
    assert calm("[sighs] [laughs] Fine.", ["[sighs] No."]) == "[laughs] Fine."


def test_clean_text_trims_fences_and_cuts_on_words():
    assert clean_text("```hello```", None) == "hello"
    assert clean_text("one two three four", 9) == "one two..."
    assert clean_line("  lots   of\n space ", 50) == "lots of space"
    assert clean_line("abcdef", 3) == "abc"
