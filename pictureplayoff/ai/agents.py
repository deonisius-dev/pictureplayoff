"""What AI characters do: write a profile, pick topics, imagine pictures, vote, comment, chat.

Every function is synchronous (run it in a worker thread), sends one of the
original PicturePlayoff prompts through the configured text provider and
validates the answer. Callers decide how to fall back when a call fails;
the original game's fallback lines are available here too.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any

from .. import config
from ..content import prompts
from ..custom_ai.tasks import call_inputs
from ..i18n import Msg
from ..providers import ImageInput, MusicIdea, MusicSection, ProviderError, TextProvider, VideoIdea
from ..util import clean_line, clean_text
from .audio_tags import Line, spoken_line, without_tags
from .chatter import Brief, trim_words

log = logging.getLogger(__name__)

TOPIC_MEMORY = 100  # how many of a character's own earlier topics its topic prompt lists (the newest ones)
# The longest chat line kept from an AI character. The chat's lines are short now (each request gives its line at
# most a few dozen words, ai.chatter), but a model that runs on is cut here, past the 600 characters people may type
# (MAX_CHAT_LENGTH), which Russian lines reach first.
AI_MESSAGE_MAX = 900
VOICE_DESCRIPTION_MAX = 1000  # ElevenLabs designs a voice from a description of 20 to 1,000 characters


@dataclass(frozen=True)
class VoiceProfile:
    """A character's voice as AI worked it out (``write_voice``): the description the voice is designed from, and
    what the lines it reads aloud need for their audio tags. Every value but the description is in English."""

    description: str = ""
    gender: str = ""
    age: str = ""  # as the description gives it, such as "elderly, in her 80s"
    language: str = ""  # the character's native language, such as "German"
    accent: str = ""  # a regional accent it has in its own language too, such as "thick Scottish accent"
    foreign_accent: str = ""  # the accent it has in any other language, such as "strong German accent"

    def details(self) -> dict[str, str]:
        """Everything but the description (a character keeps that on its own)."""
        return {
            "gender": self.gender,
            "age": self.age,
            "language": self.language,
            "accent": self.accent,
            "foreign_accent": self.foreign_accent,
        }

    @classmethod
    def from_details(cls, details: dict[str, Any], description: str = "") -> VoiceProfile:
        def value(key: str) -> str:
            return str(details.get(key) or "")

        return cls(
            description=description,
            gender=value("gender"),
            age=value("age"),
            language=value("language"),
            accent=value("accent"),
            foreign_accent=value("foreign_accent"),
        )


@dataclass
class Persona:
    """An AI character as seen by the prompts."""

    name: str
    seed: str
    background: str = ""
    art_style: str = ""
    role: str = "contestant"  # contestant | observer
    # The game's AI language from the lobby, else the language the character speaks (from its name's alphabet, set when
    # it was made). Empty: the prompts' own rule, the language of the name.
    language: str = ""
    # Set when the character's lines are read aloud by a voice that acts out audio tags: they're written with
    # them, and this voice's accent opens them. None: no audio tags.
    voice: VoiceProfile | None = None
    # What it remembers of earlier games (memory.MemoryService.memory), for its chat lines only: never its topics,
    # pictures or votes. Empty: nothing.
    memory: str = ""


def seed_description(name: str, description: str = "") -> str:
    """The text the prompts call the character "name": ``Name`` or ``Name: description``."""
    name = (name or "").strip()
    description = (description or "").strip()
    return f"{name}: {description}" if description else name


def _built(builder: Callable[..., str], *args: Any, **kwargs: Any) -> tuple[str, dict[str, str]]:
    """A prompt, and the values it was built from by name: a custom AI's prompt files can use them
    (``custom_ai.prompt_files``)."""
    return builder(*args, **kwargs), call_inputs(builder, *args, **kwargs)


def load_json_object(raw_text: str) -> dict[str, Any]:
    raw_text = (raw_text or "").strip()
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as error:
        start = raw_text.find("{")
        end = raw_text.rfind("}")
        if start < 0 or end <= start:
            raise ProviderError("The AI answer was not valid JSON.") from error
        try:
            parsed = json.loads(raw_text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise ProviderError("The AI answer was not valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise ProviderError("The AI answer was not a JSON object.")
    return parsed


def clean_topic(text: str) -> str:
    cleaned = (text or "").strip().strip('"').strip("'").strip()
    cleaned = cleaned.splitlines()[0] if cleaned else ""
    cleaned = cleaned.rstrip(".!?;:")
    if ":" in cleaned and len(cleaned.split(":", 1)[0].split()) <= 3:
        cleaned = cleaned.split(":", 1)[1].strip()
    words = cleaned.split()
    if len(words) > 10:
        cleaned = " ".join(words[:10])
    return cleaned


# ------------------------------------------------------------------ profile
def build_profile(text: TextProvider, seed: str, role: str = "contestant", language: str = "") -> dict[str, str]:
    """``language``: the one the character speaks (``alphabets.language_of_name``), which its profile is written in."""
    request, inputs = _built(prompts.ai_background_prompt, seed, role, language)
    raw = text.generate(request, task="profile", inputs=inputs)
    data = load_json_object(raw)
    profile = {
        "background": clean_text(data.get("background", ""), None),
        "portrait": clean_text(data.get("portrait", ""), 1200),
        "art_style": clean_text(data.get("art_style", ""), 1200),
    }
    if not all(profile.values()):
        raise ProviderError("The AI profile is missing a background, portrait, or art style.")
    return profile


CHANGE_MAX = 600  # the longest change someone may ask for (the box on the AI characters page)


def edit_profile(
    text: TextProvider, seed: str, current: dict[str, str], change: str, role: str = "contestant"
) -> dict[str, str]:
    """The character's profile (``current``: its description, background, portrait and art_style) rewritten by AI
    with a change its maker asked for, such as "much more menacing and evil". An empty description stays empty, and
    one the answer leaves out stays as it was."""
    prompt, inputs = _built(
        prompts.ai_character_edit_prompt,
        seed,
        current.get("description", ""),
        current.get("background", ""),
        current.get("portrait", ""),
        current.get("art_style", ""),
        clean_text(change, CHANGE_MAX),
        role,
    )
    data = load_json_object(text.generate(prompt, json_mode=True, task="character_edit", inputs=inputs))
    profile = {
        "background": clean_text(data.get("background", ""), None),
        "portrait": clean_text(data.get("portrait", ""), 1200),
        "art_style": clean_text(data.get("art_style", ""), 1200),
    }
    if not all(profile.values()):
        raise ProviderError("The AI profile is missing a background, portrait, or art style.")
    before = current.get("description", "")
    after = " ".join(str(data.get("description") or "").split())[: config.MAX_DESCRIPTION_LENGTH]
    profile["description"] = (after or before) if before else ""
    return profile


SUMMARY_MAX = 200  # the longest a character's one-sentence summary may be, in characters
QUOTE_PAIRS = {'"': '"', "'": "'", "«": "»", "“": "”", "„": "“"}  # an opening quotation mark and its closing one


def unquoted(text: str) -> str:
    """``text`` without the quotation marks around all of it, if it has them. A quote at only one end stays: the
    sentence ends with one ("… and screams, 'Off with their heads!'")."""
    text = text.strip()
    while len(text) >= 2 and QUOTE_PAIRS.get(text[0]) == text[-1]:
        text = text[1:-1].strip()
    return text


def write_summary(text: TextProvider, seed: str, background: str) -> str:
    """The character summed up in one sentence (``prompts.ai_character_summary_prompt``), from its profile and in its
    language: the lists of characters show it under the name."""
    request, inputs = _built(prompts.ai_character_summary_prompt, seed, background)
    data = load_json_object(text.generate(request, json_mode=True, task="character_summary", inputs=inputs))
    summary = unquoted(" ".join(str(data.get("summary") or "").split()))
    if not summary:
        raise ProviderError("The AI answer had no summary.")
    return clean_text(summary, SUMMARY_MAX)


def fallback_profile(name: str, seed: str, role: str = "contestant") -> dict[str, str]:
    fallback_role = "game observer" if role == "observer" else "image maker"
    return {
        "background": (
            f"{name} is a vivid, opinionated {fallback_role} shaped by this idea: "
            f"{seed}. They favor bold scenes, memorable details, and a clear mood."
        ),
        "portrait": (
            f"{name}, shown as a recognizable square avatar inspired by this idea: "
            f"{seed}. Use a clear face, distinctive silhouette, expressive clothing, "
            f"and a simple background that makes the character identity easy to read."
        ),
        "art_style": (
            "A characterful mixed-media illustration with deliberate color choices, readable "
            "composition, tactile texture, and rendering details that suit the contestant's point of view."
        ),
    }


NOTES_MAX = 400  # the longest a character maker's own words about its portrait or its voice may be


def portrait_prompt(seed: str, portrait_description: str, role: str = "contestant", notes: str = "") -> str:
    """The image model's request for a character's portrait. ``notes``: what its maker wants in it, in their own words
    (``CharacterService`` keeps them), which win where they differ from the portrait description."""
    return prompts.ai_character_portrait_prompt(seed, portrait_description, role, clean_text(notes, NOTES_MAX))


# ---------------------------------------------------------------- art style
def build_art_style(text: TextProvider, name: str, notes: str = "", language: str = "") -> dict[str, str]:
    """A custom art style: the image model's instructions, a description for players and a sample scene.
    ``language``: the one of the screen it's made on, which its texts are written in unless its name is written in
    words of another language. Empty: the language of its name."""
    request, inputs = _built(prompts.custom_art_style_prompt, name, notes, language)
    raw = text.generate(request, json_mode=True, task="art_style", inputs=inputs)
    data = load_json_object(raw)
    style = {
        "prompt": clean_text(data.get("prompt", ""), 4000),
        "description": clean_text(data.get("artStyleDescription", ""), 3000),
        "example_prompt": clean_text(data.get("exampleImagePrompt", ""), 300),
    }
    if not all(style.values()):
        raise ProviderError("The AI art style is missing its prompt, description or sample scene.")
    return style


# ------------------------------------------------------------------- voices
NO_ACCENT = {"", "-", "none", "no", "no accent", "n/a", "na", "neutral", "standard", "native", "null"}
ACCENT_NAME = re.compile(r"[A-Za-z' -]+")


def clean_accent(value: Any) -> str:
    """An accent the way an audio tag names it ("thick Scottish accent"), or "" for none. A bare name such as
    "Cockney" gets "accent" added."""
    accent = clean_line(str(value or "").strip().strip("[]"), 60)
    if accent.casefold() in NO_ACCENT:
        return ""
    if ACCENT_NAME.fullmatch(accent) and "accent" not in accent.casefold():
        accent = f"{accent} accent"
    return accent


def write_voice(text: TextProvider, name: str, background: str, portrait: str = "", notes: str = "") -> VoiceProfile:
    """The character's voice, worked out by AI from its profile: a description to design it from (its language,
    gender and age first, as ElevenLabs' voice design guide recommends), and its native language and accents
    for the audio tags of its lines. ``notes``: what its maker wants the voice to sound like, in their own words,
    which the description and the details follow."""
    request, inputs = _built(prompts.ai_voice_prompt, name, background, portrait, clean_text(notes, NOTES_MAX))
    raw = text.generate(request, json_mode=True, task="voice_prompt", inputs=inputs)
    try:
        data = load_json_object(raw)
    except ProviderError:
        # A voice prompt alone, the way the original game asked for one, still describes the voice.
        data = {} if raw.lstrip().startswith("{") else {"voice_prompt": raw}

    def detail(key: str, limit: int) -> str:
        return clean_line(str(data.get(key) or ""), limit)

    description = clean_text(str(data.get("voice_prompt") or ""), VOICE_DESCRIPTION_MAX)
    if len(description) < 20:
        description = clean_text(f"An expressive, characterful voice for {name}. {description}", VOICE_DESCRIPTION_MAX)
    return VoiceProfile(
        description=description,
        gender=detail("gender", 40),
        age=detail("age", 60),
        language=detail("language", 40),
        accent=clean_accent(data.get("accent")),
        foreign_accent=clean_accent(data.get("foreign_accent")),
    )


def audio_tag_rules(persona: Persona, feedback: bool = False) -> str:
    """The audio tag rules for a character whose lines are read aloud with them, else ""."""
    voice = persona.voice
    if voice is None:
        return ""
    return prompts.audio_tag_rules(voice.language, voice.accent, voice.foreign_accent, feedback)


# ------------------------------------------------------------------- rounds
def topic_key(topic: str) -> str:
    """A topic as it's compared for repeats: case, spaces and punctuation don't count."""
    return " ".join(re.sub(r"[^\w\s]", " ", topic.casefold()).split())


def choose_topic(
    text: TextProvider, persona: Persona, previous_topics: Sequence[str], own_topics: Sequence[str] = ()
) -> str:
    """The topic for the next round. ``previous_topics`` are this game's so far, ``own_topics`` the ones this
    character picked in every game (oldest first). The prompt lists both, so the character comes up with a
    new one. A topic it already used is asked for again once; a second repeat is an error, and the caller
    falls back to a topic from the decks."""
    listed: dict[str, str] = {}
    for topic in [*list(own_topics)[-TOPIC_MEMORY:], *previous_topics]:
        if topic_key(topic):
            listed.setdefault(topic_key(topic), topic.strip())
    previous = ", ".join(listed.values()) or "none"
    used = {topic_key(topic) for topic in [*own_topics, *previous_topics]}
    request, inputs = _built(prompts.ai_topic_prompt, persona.seed, persona.background, previous, persona.language)
    for _attempt in range(2):
        topic = clean_topic(text.generate(request, task="topic", inputs=inputs))
        if not topic:
            raise ProviderError("The AI did not suggest a topic.")
        if topic_key(topic) not in used:
            return topic
        log.info("%s suggested a topic it has used before (%s), so it gets another try", persona.name, topic)
    raise ProviderError("The AI only suggested topics it has used before.")


# -------------------------------------------------------------- topic decks
DECK_TOPICS_LISTED = 300  # how many of a deck's topics the prompt for more lists (the newest ones)
LIST_MARKER = re.compile(r"^\s*(?:[-*•–]|\d{1,3}[.)])\s+")


def clean_deck_topic(item: Any) -> str:
    """One topic from AI's list: no numbering or bullet, quotes, second line or punctuation at the end."""
    text = str(item or "").strip()
    text = text.splitlines()[0] if text else ""
    text = LIST_MARKER.sub("", text).strip().strip('"').strip("'").strip("«»“”").strip()
    return clean_line(text.rstrip(".!;:,"), config.MAX_TOPIC_LENGTH)


def write_deck_topics(
    text: TextProvider,
    about: str,
    deck_name: str = "",
    existing: Sequence[str] = (),
    count: int = 50,
    language: str = "",
) -> list[str]:
    """New topics for a topic deck: what ``about`` asks for, ``count`` at most, none already in ``existing`` (or
    nearly the same, see ``topic_key``). ``language`` is used when the request is only a name or its own language
    is unclear."""
    listed = [topic.strip() for topic in existing if topic.strip()][-DECK_TOPICS_LISTED:]
    request, inputs = _built(prompts.topic_deck_prompt, about, deck_name, "\n".join(listed) or "none", count, language)
    data = load_json_object(text.generate(request, json_mode=True, task="deck_topics", inputs=inputs))
    items = data.get("topics")
    if not isinstance(items, list):
        raise ProviderError(Msg("The AI answer had no list of topics."))
    used = {topic_key(topic) for topic in existing}
    topics: list[str] = []
    for item in items:
        topic = clean_deck_topic(item)
        key = topic_key(topic)
        if key and key not in used:
            used.add(key)
            topics.append(topic)
        if len(topics) >= count:
            break
    if not topics:
        raise ProviderError(Msg("The AI didn't write any new topics."))
    return topics


def write_scene(
    text: TextProvider,
    persona: Persona,
    topic: str,
    previous_prompts: Sequence[str],
    cast: Sequence[str] = (),
    frame: str = "",
    lens: str = "",
    mood: str = "",
    people_notes: Sequence[str] = (),
) -> dict[str, Any]:
    """An AI player's picture for the round. ``cast``: who is in it, picked by the game (people references on:
    ``game.room.draw_cast``), AI players and people alike. ``frame``: how the game framed it this round
    (``game.room.deal_frames``). ``lens``: how the character's own world shows in it (``game.room.draw_lens``).
    ``mood``: how the game's AI players paint (``game.models.AI_PICTURES``: humorous or artistic; "": the original's
    request), and ``people_notes`` say who the people in a humorous one are ("Name: their description"). With a
    ``cast``, the character is in its own picture only when it's one of them."""
    previous = "\n".join(f"- {prompt}" for prompt in list(previous_prompts)[-8:]) or "none"
    request, inputs = _built(
        prompts.ai_image_prompt,
        persona.seed,
        persona.background,
        topic,
        previous,
        list(cast) if cast else None,
        persona.language,
        frame=frame,
        lens=lens,
        mood=mood,
        people_notes=list(people_notes),
        painter_picked=not cast or persona.name in cast,
    )
    data = load_json_object(text.generate(request, task="scene", inputs=inputs))
    scene = clean_text(data.get("prompt", ""), config.MAX_AI_PROMPT_LENGTH)
    if not scene:
        raise ProviderError("The AI did not describe a picture.")
    return {"prompt": scene, "why": clean_text(data.get("why", ""), 600), "people": list(cast)}


def fallback_scene(name: str, topic: str, people: Sequence[str] = ()) -> dict[str, Any]:
    """The simple scene painted when an AI player's own scenes didn't work out. With ``people`` (people
    references on: the ones the game picked for its picture), they are what it's about."""
    names = list(people)
    subject = "a clear central subject"
    if names:
        listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
        subject = f"{listed} as the clear central {'subject' if len(names) == 1 else 'subjects'}"
    return {
        "prompt": (
            f"A scene inspired by {topic}, with {subject}, specific surroundings, "
            f"visible action, and several memorable details."
        ),
        "why": (
            f"{name} leaned into the round topic with a clear central idea and memorable details. "
            "They wanted an image that would be easy to read at a glance but still feel playful."
        ),
        "people": names,
    }


JUDGE_ATTEMPTS = 2  # a judge whose answer names two different pictures, or none on its ballot, is asked once more
_NUMBER = re.compile(r"\d+")


def _ballot_pick(data: dict[str, Any], ids: Sequence[str]) -> tuple[int | None, bool]:
    """The picture a judge's answer picks (its place in ``ids``), and whether that's sure. The answer names it twice:
    by its ``image_file`` (``image_3``: the name right before the picture it looked at) and by its ``submission_id``
    (copied from the ballot's line for that name). Both the same picture, or only one of them a picture on the
    ballot: sure. Two different pictures: the image_file's, unsure (an id copied from the line next to it is the
    likelier slip). Neither: None."""
    submission_id = str(data.get("submission_id") or "").strip()
    by_id = ids.index(submission_id) if submission_id in ids else None
    number = _NUMBER.search(str(data.get("image_file") or ""))  # "image_3", "Image 3" or 3
    by_file = int(number.group()) - 1 if number and 0 < int(number.group()) <= len(ids) else None
    if by_file is None or by_id is None:
        pick = by_id if by_file is None else by_file
        return pick, pick is not None
    return by_file, by_file == by_id


def judge(
    text: TextProvider,
    persona: Persona,
    topic: str,
    entries: Sequence[tuple[str, ImageInput]],
    previous_feedback: Sequence[str],
    art_style_name: str = "",
    observer: bool = False,
    feedback: Brief | None = None,
) -> dict[str, str]:
    """Vote (contestants) or pick a would-be favorite (observers) from attached pictures. The feedback is said in
    the chat: ``feedback`` is what everyone reads, and ``speech`` what its voice reads, with audio tags (empty:
    the voice reads ``feedback``). The ``feedback`` brief says how long it is and what it does (``shape``), drawn
    for each one (``ai.chatter``); the judging itself doesn't change with it.

    The ballot lists each picture's ``submission_id`` and its name, ``image_file=image_1``, counting from 1 like the
    ballot's lines, and each picture comes right after its name (``ImageInput.label``). The original counted the
    names from 0 and left the judge to count the pictures: now and then a judge's words were about one picture and
    its id another's. The answer names its pick both ways (``_ballot_pick``); one whose two names disagree, or that
    names nothing on the ballot, is asked for once more (``JUDGE_ATTEMPTS``). The ``submission_id`` returned is
    always on the ballot: a judge that never names a picture there is an error, so its words never go with a
    picture they aren't about."""
    ids = [submission_id for submission_id, _image in entries]
    lines: list[str] = []
    images: list[ImageInput] = []
    for number, (submission_id, image) in enumerate(entries, start=1):
        name = f"image_file=image_{number}"
        lines.append(f"{number}. submission_id={submission_id} {name}")
        images.append(replace(image, label=name))
    previous = "\n".join(f"- {comment}" for comment in previous_feedback if comment.strip()) or "none"
    build = prompts.ai_observer_commentary_prompt if observer else prompts.ai_vote_prompt
    words = feedback.words if feedback else prompts.FEEDBACK_WORDS
    request, inputs = _built(
        build,
        persona.seed, persona.background, topic, "\n".join(lines), previous, art_style_name, persona.language,
        audio_tag_rules(persona, feedback=True), words, (feedback.shape if feedback else "") or "others",
    )
    task = "observe" if observer else "vote"
    picked: tuple[dict[str, Any], int] | None = None
    for attempt in range(1, JUDGE_ATTEMPTS + 1):
        try:
            data = load_json_object(
                text.generate(request, images=images, json_mode=True, temperature=0.8, task=task, inputs=inputs)
            )
        except ProviderError:
            if picked is None:
                raise
            break  # asked again for nothing: the first answer's pick stands
        index, sure = _ballot_pick(data, ids)
        if index is not None and (picked is None or sure):
            picked = (data, index)
        if sure:
            break
        log.warning(
            "%s's %s named image_file %r and submission_id %r (attempt %d of %d)", persona.name, task,
            data.get("image_file"), data.get("submission_id"), attempt, JUDGE_ATTEMPTS,
        )
    if picked is None:
        raise ProviderError("The AI judge didn't say which picture it picked.")
    data, index = picked
    said = spoken_line(trim_words(str(data.get("feedback") or ""), words))
    return {
        "submission_id": ids[index],
        "feedback": said.text,
        "speech": said.speech,
        "thought_process": without_tags(clean_text(data.get("thought_process", ""), None)),
    }


def fallback_vote_feedback(name: str) -> str:
    return f"{name} picked the image with the clearest mood and most memorable composition."


def fallback_observer_feedback(name: str) -> str:
    return (
        f"{name} would have picked the image with the clearest mood and most memorable composition, "
        "while the others did not land quite as strongly."
    )


# --------------------------------------------------------------------- chat
# Every chat line is planned by the chat's director (ai.chatter), whose brief ends its request: what the line is for
# and at most how many words it has. A line that runs far past its words is cut back to whole sentences.
def brief_text(brief: Brief | None) -> str:
    """A line's brief as its request says it (``prompts.chat_brief``), or nothing."""
    if brief is None:
        return ""
    return prompts.chat_brief(brief.words, brief.aim, brief.target, brief.quote, brief.focus, brief.avoid)


def _said(raw: Any, brief: Brief | None) -> Line:
    """An answer's message as a line: cut back to whole sentences when it runs far past its brief's words, then shown
    without its audio tags and read aloud with them."""
    message = str(raw or "")
    if brief is not None:
        message = trim_words(message, brief.words)
    return spoken_line(message, AI_MESSAGE_MAX)


def _message(
    text: TextProvider, system: str, request: str, task: str, brief: Brief | None = None,
    inputs: dict[str, str] | None = None,
) -> Line:
    """One in-character chat line, shown without audio tags and read aloud with them. AI characters always
    answer: an empty answer (or one with nothing but tags) is an error."""
    data = load_json_object(
        text.generate(request, system=system, json_mode=True, temperature=0.85, task=task, inputs=inputs)
    )
    line = _said(data.get("message"), brief)
    if not line.text:
        raise ProviderError("The AI did not write a chat message.")
    return line


def _chat_message(
    text: TextProvider, persona: Persona, request: str, task: str, brief: Brief | None = None,
    inputs: dict[str, str] | None = None,
) -> Line:
    """One chat line from an AI player in a game. ``inputs``: what its request was built from."""
    system, system_inputs = _built(
        prompts.ai_chat_system_prompt,
        persona.seed or persona.name,
        persona.name,
        persona.background or persona.seed,
        "observer" if persona.role == "observer" else "contestant",
        persona.language,
        audio_tag_rules(persona),
        persona.memory,
    )
    return _message(text, system, request, task, brief, {**system_inputs, **(inputs or {})})


def chat_turn(
    text: TextProvider, persona: Persona, game_context: str, transcript: str, brief: Brief | None = None
) -> Line:
    """The character's reply in the chat: to a person, or to another character who just spoke (``brief``)."""
    request, inputs = _built(prompts.ai_chat_user_prompt, game_context, transcript, brief_text(brief))
    return _chat_message(text, persona, request, "chat", brief, inputs)


def greet(text: TextProvider, persona: Persona, game_context: str, transcript: str, brief: Brief | None = None) -> Line:
    """The character says hello as the game starts."""
    request, inputs = _built(
        prompts.ai_greeting_user_prompt, game_context, transcript, persona.language, bool(persona.memory), brief_text(brief)
    )
    return _chat_message(text, persona, request, "greeting", brief, inputs)


def recap_round(
    text: TextProvider,
    persona: Persona,
    game_context: str,
    last_round: str,
    transcript: str,
    brief: Brief | None = None,
) -> Line:
    """Once the next round's topic is picked, the character talks about how the last round went and how the
    game is going: it opens that talk, or answers what was said (``brief``)."""
    request, inputs = _built(
        prompts.ai_round_recap_user_prompt, game_context, last_round, transcript, persona.language, brief_text(brief)
    )
    return _chat_message(text, persona, request, "recap", brief, inputs)


def react_to_final(
    text: TextProvider,
    persona: Persona,
    game_context: str,
    final_results: str,
    transcript: str,
    brief: Brief | None = None,
) -> Line:
    """The character reacts to the champion's crowning."""
    request, inputs = _built(
        prompts.ai_final_user_prompt, game_context, final_results, transcript, persona.language, brief_text(brief)
    )
    return _chat_message(text, persona, request, "final", brief, inputs)


def chime_in(
    text: TextProvider,
    persona: Persona,
    game_context: str,
    situation: str,
    transcript: str,
    brief: Brief | None = None,
    details: str = "",
) -> Line:
    """The character chimes in at a moment of the game (``situation``, a key of ``prompts.CHIME_SITUATIONS``): the
    round's topic, while people write their pictures, or the round's results (``details``: how the round went)."""
    request, inputs = _built(
        prompts.ai_chime_in_user_prompt, game_context, situation, transcript, persona.language, brief_text(brief), details
    )
    return _chat_message(text, persona, request, "chime_in", brief, inputs)


# ------------------------------------------------------------------- memory
DIARY_MAX = 1200  # the longest diary entry kept (the prompt asks for about 90 words at most)


def write_diary(text: TextProvider, persona: Persona, game: str) -> str:
    """The character's diary of a game that's over (``game``: what happened in it, ``memory.game_digest``), which
    its chat prompts in later games include. Nothing reads it aloud, so audio tags are taken out."""
    request, inputs = _built(
        prompts.ai_diary_prompt,
        persona.seed or persona.name,
        persona.name,
        persona.background or persona.seed,
        game,
        "observer" if persona.role == "observer" else "contestant",
        persona.language,
    )
    data = load_json_object(text.generate(request, json_mode=True, task="memory", inputs=inputs))
    diary = clean_text(without_tags(str(data.get("memory") or "")), DIARY_MAX)
    if not diary:
        raise ProviderError("The AI did not write a diary entry.")
    return diary


# -------------------------------------------------------------------- music
# With music on, every picture gets a soundtrack: AI plans it from the picture itself and its description
# (prompts.music_prompt), and the music model composes the plan. These keep the plan to what the music model takes,
# and to music without words: instrumental, but for soft wordless voices in at most one part (two in a long piece).
MUSIC_STYLES = 14  # styles for the whole piece
MUSIC_SECTION_STYLES = 4  # more for one part
MUSIC_AVOID = 6
MUSIC_SECTIONS = 4
MUSIC_TITLE = 80
MUSIC_SCENE = 300


def _music_phrases(value: Any, limit: int) -> list[str]:
    items = value if isinstance(value, list) else [value] if isinstance(value, str) else []
    phrases: list[str] = []
    for item in items:
        phrase = clean_line(str(item or ""), 100).strip(" ,;.")
        if phrase and phrase.casefold() not in {kept.casefold() for kept in phrases}:
            phrases.append(phrase)
    return phrases[:limit]


def _music_seconds(value: Any) -> float:
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 0.0


def _music_parts(value: Any) -> list[Any]:
    """The plan's parts: a list of objects, which Gemini now and then wraps in one more list. Left as it came, the
    music would lose every part and be composed as one block."""
    items = value if isinstance(value, list) else []
    return [part for item in items for part in (item if isinstance(item, list) else [item])]


def _music_voices(value: Any) -> str:
    """A part's wordless voices: "ooh", "aah" or "mm" (a hum), else none."""
    sound = str(value or "").strip().strip("()").lower()
    return sound if sound in prompts.MUSIC_VOICES else ""


def write_music(
    text: TextProvider,
    topic: str,
    scene: str,
    style: str = "",
    people: Sequence[str] = (),
    language: str = "",
    seconds: int = config.DEFAULT_MUSIC_SECONDS,
    picture: ImageInput | None = None,
) -> MusicIdea:
    """The plan of a picture's music, from the picture itself (``picture``, attached), its description (``scene``),
    the round's topic, its art style and who is in it. ``language`` is the game's AI language, for the title. Lyrics
    the AI writes anyway are left out: the music has no words."""
    request, inputs = _built(prompts.music_prompt, topic, scene, style, list(people), language, seconds)
    raw = text.generate(request, images=[picture] if picture else None, json_mode=True, task="music_prompt", inputs=inputs)
    data = load_json_object(raw)
    styles = _music_phrases(data.get("styles"), MUSIC_STYLES)
    prompt = clean_text(str(data.get("prompt") or ""), 600)
    if not styles and not prompt:
        raise ProviderError("The AI didn't describe any music.")
    voiced = 1 if seconds <= 40 else 2  # the most parts that may have voices
    sections: list[MusicSection] = []
    for part in _music_parts(data.get("sections")):
        if not isinstance(part, dict) or len(sections) >= MUSIC_SECTIONS:
            continue
        voices = _music_voices(part.get("voices"))
        if voices and sum(1 for kept in sections if kept.voices) >= voiced:
            voices = ""
        sections.append(MusicSection(
            name=clean_line(str(part.get("name") or ""), 40) or "Music",
            seconds=_music_seconds(part.get("seconds")),
            styles=_music_phrases(part.get("styles"), MUSIC_SECTION_STYLES),
            voices=voices,
        ))
    tone = clean_line(str(data.get("tone") or ""), 30).lower()
    return MusicIdea(
        title=clean_line(str(data.get("title") or ""), MUSIC_TITLE) or clean_line(topic, MUSIC_TITLE),
        tone=tone if tone in prompts.MUSIC_TONES or (tone and len(tone.split()) <= 2) else "everyday",
        styles=styles,
        avoid=_music_phrases(data.get("avoid"), MUSIC_AVOID),
        sections=sections or [MusicSection("Music", float(seconds))],
        prompt=prompt,
        scene=clean_line(str(data.get("scene") or ""), MUSIC_SCENE),
    )


# -------------------------------------------------------------------- video
# With winner videos on, AI plans each round's winner video (game.videos): it looks at the winning picture and the
# photos of the people in it, finds what the picture's maker wanted everyone to see, and writes the video prompt.
VIDEO_PROMPT_MAX = 2400  # the prompt AI writes for the video model, in characters (it's asked for 110 to 170 words)
VIDEO_LINE_MAX = 400


def safer_description(text: TextProvider, description: str) -> str:
    """A picture description an image model's safety filter refused twice (its words, or the picture painted from
    them), rewritten so it takes it (task ``safe_rewrite``): the same people and scene, keeping its core idea, in
    harmless words ("a swimsuit" for "a bikini"). Raises ``ProviderError`` when the answer has no description in it.
    It's kept to an AI player's length: an AI player's description is rewritten too, about as long as it was."""
    request, inputs = _built(prompts.safe_rewrite_prompt, description)
    answer = text.generate(request, task="safe_rewrite", inputs=inputs)
    rewritten = clean_text(answer.strip().strip("\"'“”«»").strip(), config.MAX_AI_PROMPT_LENGTH)
    if not rewritten:
        raise ProviderError("The AI didn't rewrite the description.")
    return rewritten


def write_video(
    text: TextProvider,
    *,
    topic: str,
    scene: str,
    style: str,
    people: Sequence[prompts.VideoImages],
    images: Sequence[ImageInput],
    seconds: int,
    frames: Sequence[str],
    safer: bool = False,
    lounge: bool = False,
) -> VideoIdea:
    """The plan of a round's winner video, from the winning picture and the people's photos (``images``: the picture
    first, then the photos ``people`` numbers, exactly as the video model gets them), its description (``scene``),
    the round's topic and its art style. ``frames`` says where the picture may sit in the clip (the game offers only
    a reference: ``game.videos.PLAN_FRAMES``): an answer that doesn't name exactly one of them gets the first. Everything comes back in
    English: video models read it best. ``safer``: the video model's safety filter refused the last plan, so this
    one is asked to be safe for work (``prompts.SAFE_VIDEO``). ``lounge``: the movie of a picture made in the Lounge,
    which has no round or topic (``prompts.LOUNGE_VIDEO_INTRO``)."""
    request, inputs = _built(prompts.video_prompt, topic, scene, style, list(people), seconds, list(frames), lounge)
    if safer:
        request = prompts.safe_for_work(request, prompts.SAFE_VIDEO)
    raw = text.generate(request, images=list(images) or None, json_mode=True, task="video_prompt", inputs=inputs)
    data = load_json_object(raw)
    prompt = clean_text(str(data.get("prompt") or ""), VIDEO_PROMPT_MAX)
    if len(prompt.split()) < 10:
        raise ProviderError("The AI didn't describe the video.")
    answer = clean_line(str(data.get("frame") or ""), 60).lower()
    named = [frame for frame in frames if re.search(rf"\b{re.escape(frame)}\b", answer)]
    return VideoIdea(
        frame=named[0] if len(named) == 1 else frames[0],
        prompt=prompt,
        idea=clean_line(str(data.get("idea") or ""), VIDEO_LINE_MAX),
        story=clean_line(str(data.get("story") or ""), VIDEO_LINE_MAX),
    )


# ------------------------------------------------------------------- lounge
# The Lounge (lounge.py): people hang out with AI characters outside the games, a get-together with no game being
# played, though the characters know PicturePlayoff and remember the games they played (``persona.memory``). There they
# also paint the pictures the host asks for, have music made for the newest picture, and react to new pictures and to
# the art styles created there. With AI voices on in the Lounge, its lines are read aloud and get audio tags
# (``persona.voice``), as in a game.
LOUNGE_PAINT_MAX = 400  # the longest request a character passes on to its own picture


@dataclass(frozen=True)
class LoungeReply:
    """A character's reply in the Lounge: its line, and what it agreed to do (``paint``: what the host asked it to
    paint, "" for nothing; ``music``: music for the newest picture)."""

    line: Line
    paint: str = ""
    music: bool = False


def _lounge_message(
    text: TextProvider,
    persona: Persona,
    request: str,
    task: str,
    images: list[ImageInput] | None = None,
    brief: Brief | None = None,
    inputs: dict[str, str] | None = None,
) -> LoungeReply:
    system, system_inputs = _built(
        prompts.ai_lounge_system_prompt,
        persona.seed or persona.name,
        persona.name,
        persona.background or persona.seed,
        persona.language,
        persona.memory,
        audio_tag_rules(persona),
    )
    raw = text.generate(
        request, images=images or None, system=system, json_mode=True, temperature=0.85, task=task,
        inputs={**system_inputs, **(inputs or {})},
    )
    data = load_json_object(raw)
    line = _said(data.get("message"), brief)
    if not line.text:
        raise ProviderError("The AI did not write a chat message.")
    paint = data.get("paint")
    music = data.get("music")
    return LoungeReply(
        line=line,
        paint=clean_text(without_tags(paint), LOUNGE_PAINT_MAX) if isinstance(paint, str) else "",
        music=music is True or (isinstance(music, str) and music.strip().lower() == "true"),
    )


def lounge_hello(
    text: TextProvider, persona: Persona, lounge: str, transcript: str, late: bool = False, brief: Brief | None = None
) -> Line:
    """The character says hello as it arrives in the Lounge (``late``: the others are already talking)."""
    request, inputs = _built(
        prompts.ai_lounge_greeting_user_prompt, lounge, transcript, persona.language, bool(persona.memory), late,
        brief_text(brief),
    )
    return _lounge_message(text, persona, request, "lounge_hello", brief=brief, inputs=inputs).line


def lounge_reply(
    text: TextProvider, persona: Persona, lounge: str, transcript: str, brief: Brief | None = None
) -> LoungeReply:
    """The character's next line in the Lounge, answering the host or a guest who just spoke (``brief``), and
    whether it agreed to paint something or have music made."""
    request, inputs = _built(prompts.ai_lounge_chat_user_prompt, lounge, transcript, brief_text(brief))
    return _lounge_message(text, persona, request, "lounge_chat", brief=brief, inputs=inputs)


def lounge_idle(
    text: TextProvider, persona: Persona, lounge: str, transcript: str, brief: Brief | None = None
) -> Line:
    """The character says something on its own once the conversation in the Lounge has gone quiet for a while: to
    another guest, the host, about the pictures made there or to everyone (``brief``). Nobody asked it anything, so
    it never paints or has music made."""
    request, inputs = _built(prompts.ai_lounge_idle_user_prompt, lounge, transcript, persona.language, brief_text(brief))
    return _lounge_message(text, persona, request, "lounge_idle", brief=brief, inputs=inputs).line


def lounge_react(
    text: TextProvider,
    persona: Persona,
    lounge: str,
    pictures: str,
    transcript: str,
    images: Sequence[ImageInput],
    brief: Brief | None = None,
) -> Line:
    """The character reacts to the pictures just made in the Lounge (attached, as ``pictures`` describes them)."""
    request, inputs = _built(
        prompts.ai_lounge_picture_user_prompt, lounge, pictures, transcript, persona.language, max(1, len(images)),
        brief_text(brief),
    )
    return _lounge_message(text, persona, request, "lounge_picture", list(images), brief, inputs).line


def lounge_style(
    text: TextProvider,
    persona: Persona,
    lounge: str,
    styles: str,
    transcript: str,
    images: Sequence[ImageInput],
    count: int = 1,
    brief: Brief | None = None,
) -> Line:
    """The character reacts to the art styles just created in the Lounge (``count`` of them, as ``styles`` describes
    them), seeing their example pictures (attached in that order) and comparing them with its own favorite style."""
    request, inputs = _built(
        prompts.ai_lounge_style_user_prompt, lounge, styles, transcript, persona.language, max(1, count), len(images),
        clean_text(persona.art_style, 600), brief_text(brief),
    )
    return _lounge_message(text, persona, request, "lounge_style", list(images), brief, inputs).line


def write_lounge_scene(
    text: TextProvider,
    persona: Persona,
    host_name: str,
    request: str,
    people_names: Sequence[str] = (),
    picked: Sequence[str] = (),
    style: str = "",
    ai_names: Sequence[str] = (),
    library_styles: Sequence[str] = (),
) -> dict[str, Any]:
    """The picture a character paints for the host in the Lounge: the image model's description (``prompt``), what it
    says as it shows it (``why``), an art style the host asked for in their words (``style``: only when the character
    paints in its own style, see ``style``; the exact name of one of ``library_styles``, the styles created at this
    get-together, when one of them was asked for) and who is in it (``people``)."""
    prompt, inputs = _built(
        prompts.ai_lounge_scene_prompt,
        persona.seed,
        persona.background,
        host_name,
        clean_text(request, LOUNGE_PAINT_MAX),
        list(people_names) or None,
        list(picked),
        persona.language,
        style,
        persona.name,
        list(ai_names),
        list(library_styles) or None,
    )
    data = load_json_object(text.generate(prompt, json_mode=True, task="lounge_scene", inputs=inputs))
    scene = clean_text(without_tags(str(data.get("prompt") or "")), config.MAX_AI_PROMPT_LENGTH)
    if not scene:
        raise ProviderError("The AI did not describe a picture.")
    people = data.get("people_references") or []
    if isinstance(people, str):
        people = [people]
    return {
        "prompt": scene,
        "why": clean_text(without_tags(str(data.get("why") or "")), 600),
        "style": clean_line(str(data.get("style") or ""), 120),
        "people": [str(name).strip() for name in people if str(name).strip()],
    }


def write_lounge_diary(text: TextProvider, persona: Persona, conversation: str) -> str:
    """The character's diary of a get-together in the Lounge that's over (``conversation``: what happened there,
    ``lounge.conversation_digest``), which its chat prompts include from then on. Nothing reads it aloud."""
    request, inputs = _built(
        prompts.ai_lounge_diary_prompt, persona.seed or persona.name, persona.name, persona.background or persona.seed,
        conversation, persona.language,
    )
    data = load_json_object(text.generate(request, json_mode=True, task="lounge_diary", inputs=inputs))
    diary = clean_text(without_tags(str(data.get("memory") or "")), DIARY_MAX)
    if not diary:
        raise ProviderError("The AI did not write a diary entry.")
    return diary
