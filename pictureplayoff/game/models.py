"""In-memory game state. The database keeps a write-through copy for the gallery."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .. import config
from ..ai.agents import Persona, VoiceProfile, seed_description
from ..ai.chatter import NORMAL
from ..content.prompts import ARTISTIC, HUMOROUS
from ..i18n import Msg
from ..util import now_iso

# Phases of a room, in the order a game normally visits them.
LOBBY = "lobby"
PREPARING = "preparing"
READY = "ready"
TOPIC = "topic"
DRAWING = "drawing"
VOTING = "voting"
RESULTS = "results"
FINAL = "final"
CLOSED = "closed"

HUMAN = "human"
AI = "ai"
CONTESTANT = "contestant"
OBSERVER = "observer"

# How a game picks art styles (the lobby's "Gameplay" setting).
# - default: every person picks a style for their own picture; before each round the host may let AI
#   players paint in their own favorite style.
# - style_each_round: whoever picks the topic picks one style everyone uses that round (or a Style surprise).
GAMEPLAY_DEFAULT = "default"
GAMEPLAY_STYLE_EACH_ROUND = "style_each_round"
GAMEPLAYS = (GAMEPLAY_DEFAULT, GAMEPLAY_STYLE_EACH_ROUND)

# How every AI player in a game paints (the lobby's AI players, How they paint): to make the room laugh (with People in the
# pictures at them or the situation: prompts.ROAST_RULES; without, prompts.COMEDY_RULES), or leaning towards art
# (prompts.SCENE_ARTISTIC).
AI_PICTURES_HUMOROUS = HUMOROUS
AI_PICTURES_ARTISTIC = ARTISTIC
AI_PICTURES = (AI_PICTURES_HUMOROUS, AI_PICTURES_ARTISTIC)

# Round art style modes.
# - default: everyone paints photorealistic pictures.
# - theme: one style from the library for everyone.
# - surprise: one random library style for everyone, which nobody sees until their own picture is painted.
# - choice ("Players' choice"), ai_preferred and ai_theme ("AI/player choice"): every person picks a style for their
#   own picture; AI players paint photorealistic pictures (choice, the host's Default), each in their favorite style
#   (ai_preferred, AI preferred) or all in one library style the host picked (ai_theme, Custom: the round's
#   art_style_id, art_style_name and art_style_prompt are that style).
ART_DEFAULT = "default"
ART_AI_PREFERRED = "ai_preferred"
ART_CHOICE = "choice"
ART_AI_THEME = "ai_theme"
ART_THEME = "theme"
ART_SURPRISE = "surprise"
ART_MODES = (ART_DEFAULT, ART_AI_PREFERRED, ART_CHOICE, ART_AI_THEME, ART_THEME, ART_SURPRISE)
PEOPLE_PICK_MODES = (ART_CHOICE, ART_AI_PREFERRED, ART_AI_THEME)  # every person picks their own style
SHARED_STYLE_MODES = (ART_THEME, ART_SURPRISE)  # one library style for everyone
# What a person can pick for their own picture. ``free`` means no style instruction:
# the player describes the look in their own words.
ART_FREE = "free"
PLAYER_ART_MODES = (ART_DEFAULT, ART_THEME, ART_FREE)
ART_CHOICE_NAME = Msg("AI/player choice")
PLAYERS_CHOICE_NAME = Msg("Players' choice")
STYLE_SURPRISE_NAME = Msg("Style surprise")

# A "team color" for every seat, picked to stay distinct on the dark arena background.
PLAYER_COLORS = (
    "#FF5A5F",  # coral red
    "#4FC3FF",  # sky
    "#B57BFF",  # violet
    "#2FE0B8",  # teal
    "#FF8A3D",  # orange
    "#FF5FB1",  # pink
    "#A6E22E",  # lime
    "#FFE15A",  # lemon
    "#7C9CFF",  # periwinkle
    "#7CF5C4",  # mint
    "#FF9EC7",  # rose
    "#E8C39E",  # sand
    "#C3F0FF",  # ice
)


@dataclass
class Player:
    id: str
    name: str
    kind: str
    role: str
    seat: int
    color: str
    is_host: bool = False
    session_hash: str | None = None
    character_id: str | None = None
    avatar_rel: str | None = None
    description: str = ""
    background: str = ""
    art_style: str = ""
    voice_id: str | None = None
    voice_profile: VoiceProfile | None = None  # its native language and accents, for its lines' audio tags
    # The language an AI player's character speaks (set from its name's alphabet when it was made): what it writes in
    # when the host leaves the AI language to each AI.
    speaks: str = ""
    memory: str = ""  # an AI player's memory of earlier games, worked out as the game starts (memory.py)
    score: int = 0
    votes_received: int = 0
    activity: str = ""
    prep_state: str = ""
    prep_note: str = ""
    connections: int = 0
    disconnected_at: float | None = None
    left: bool = False

    @property
    def is_ai(self) -> bool:
        return self.kind == AI

    @property
    def is_human(self) -> bool:
        return self.kind == HUMAN

    @property
    def is_contestant(self) -> bool:
        return self.role == CONTESTANT

    @property
    def is_observer(self) -> bool:
        return self.role == OBSERVER

    @property
    def active(self) -> bool:
        return not self.left

    def persona(self, language: str = "", voice: VoiceProfile | None = None) -> Persona:
        """The character as the prompts see it. ``language`` is the game's AI language (empty: the language the
        character speaks); ``voice`` is set when its lines are read aloud with audio tags."""
        return Persona(
            name=self.name,
            seed=seed_description(self.name, self.description),
            background=self.background,
            art_style=self.art_style,
            role=self.role,
            language=language or self.speaks,
            voice=voice,
            memory=self.memory,
        )


@dataclass
class ArtChoice:
    """The style one picture is painted in."""

    mode: str = ART_DEFAULT
    style_id: str | None = None
    name: str = ""
    prompt: str = ""  # a library style's instructions, copied when it's chosen (never shown to anyone)


@dataclass
class Submission:
    id: str
    player_id: str
    prompt: str
    image_rel: str
    why: str = ""
    people: list[str] = field(default_factory=list)
    art: ArtChoice = field(default_factory=ArtChoice)
    sort_key: int = 0
    # With music on, the picture's soundtrack (GameRoom._make_music): its "status" ("composing", "ready" or "failed"),
    # then its media path ("rel"), title, tone and whether it's sung, or why it couldn't be made ("error").
    music: dict[str, Any] | None = None
    created_at: str = field(default_factory=now_iso)


@dataclass
class Vote:
    id: str
    voter_id: str
    submission_id: str
    feedback: str = ""
    thought: str = ""
    speech: str = ""  # an AI player's feedback with its audio tags, read aloud once it's in the chat
    created_at: str = field(default_factory=now_iso)


@dataclass
class Comment:
    id: str
    observer_id: str
    submission_id: str | None
    feedback: str
    speech: str = ""  # the feedback with its audio tags, read aloud once it's in the chat
    created_at: str = field(default_factory=now_iso)


@dataclass
class Round:
    id: str
    number: int
    chooser_id: str | None
    art_mode: str = ART_DEFAULT
    art_style_id: str | None = None
    art_style_name: str = ""
    art_style_prompt: str = ""  # the round's library style instructions, copied when it's chosen
    topic: str | None = None
    submissions: dict[str, Submission] = field(default_factory=dict)  # by player id
    generating: dict[str, dict[str, Any]] = field(default_factory=dict)
    painting: set[str] = field(default_factory=set)  # AI players whose picture the image model is painting
    errors: dict[str, str] = field(default_factory=dict)
    first_clicked: set[str] = field(default_factory=set)
    retake_used: set[str] = field(default_factory=set)
    locked: bool = False
    skipped: set[str] = field(default_factory=set)
    votes: dict[str, Vote] = field(default_factory=dict)  # by voter id
    comments: dict[str, Comment] = field(default_factory=dict)  # by observer id
    commenting: set[str] = field(default_factory=set)
    winners: list[str] = field(default_factory=list)
    video: dict[str, Any] | None = None
    # With a time limit: when writing ends (``time.time()``), and whether it has run out.
    deadline: float | None = None
    time_up: bool = False
    # What each person still writing has typed so far, kept for when time runs out. Never shown to anyone else.
    drafts: dict[str, dict[str, Any]] = field(default_factory=dict)
    auto_sent: set[str] = field(default_factory=set)  # people whose description was sent when time ran out
    # With music on, during the vote: the host's Play all with music, on every player's screen (GameRoom.playback):
    # which ballot picture is on, whether it's paused, how far its music is, and the host's page that plays it.
    playback: dict[str, Any] | None = None
    started_at: str = field(default_factory=now_iso)
    finished_at: str | None = None

    def submission_by_id(self, submission_id: str) -> Submission | None:
        for submission in self.submissions.values():
            if submission.id == submission_id:
                return submission
        return None

    def tally(self) -> dict[str, int]:
        counts = {submission.id: 0 for submission in self.submissions.values()}
        for vote in self.votes.values():
            if vote.submission_id in counts:
                counts[vote.submission_id] += 1
        return counts


# What a chat message is about. Plain chat has no kind; the others are AI lines the game asks for.
CHAT_GREETING = "greeting"  # an AI player says hello when the game starts
CHAT_RECAP = "recap"  # as the next round starts, an AI player talks about how the last one went
CHAT_VOTE = "vote"  # an AI contestant's vote, posted once the round's results are in
CHAT_COMMENT = "comment"  # a commentator's would-be pick, posted once the round's results are in
CHAT_FINAL = "final"  # an AI player reacts to the champion's crowning
# An AI player chimes in at a moment of the game: a word on the round's topic, a line while people write their
# pictures, a reaction to the round's results (now and then: the chat's director, ai/chatter.py, decides).
CHAT_CHIME = "chime"
CHAT_VIDEO = "video"  # the game says a winner video is ready to watch in the Gallery
CHAT_VIDEO_FAILED = "video_failed"  # the game says a winner video couldn't be made (the Gallery says why)


@dataclass
class ChatMessage:
    id: str
    player_id: str | None
    author_name: str
    text: str
    no_response: bool = False  # only in games from before AI players always answered
    round_number: int = 0
    phase: str = ""
    kind: str = ""
    headline: str = ""  # shown above the text, like "Voted for Anya's picture"
    submission_id: str | None = None  # the picture a vote or comment is about
    # What the voice reads: an AI player's line with its audio tags ([laughs]), which ``text`` doesn't show. Empty:
    # the voice reads ``text``. Only the voice ever gets it.
    speech: str = ""
    audio_rel: str | None = None  # an AI player's line read aloud, made the first time someone plays it
    # With AI voices on, an AI player's line waits for its voice: nobody sees it until the host's device starts
    # reading it aloud (or can't). ``held_at`` is when it started waiting (``time.time()``).
    held: bool = False
    held_at: float = 0.0
    order: int = 0  # where the chat shows it: lines take their place once they're shown
    # A line that shows at a set time (``time.time()``): the AI votes after a round's results, one after another,
    # once the winner's reveal has played. Until then nobody sees it. 0: it shows as usual.
    reveal_at: float = 0.0
    created_at: str = field(default_factory=now_iso)


@dataclass
class RoomOptions:
    rounds: int = config.DEFAULT_ROUNDS
    use_people: bool = False
    people_tags: list[str] = field(default_factory=list)  # empty: everyone in People
    # The decks Random topic draws from (deck ids). A new game starts with the Starter deck in its host's language;
    # none (or only deleted ones): the English Starter deck (see TopicService.game_decks).
    topic_decks: list[str] = field(default_factory=list)
    voices: bool = False
    videos: bool = False
    music: bool = False  # every picture gets its own soundtrack (ElevenLabs)
    ai_language: str = ""  # the language AI players speak; empty: each one uses the language of its name
    timer: bool = False  # a time limit for writing descriptions
    timer_minutes: int = config.DEFAULT_TIMER_MINUTES
    gameplay: str = GAMEPLAY_DEFAULT  # how art styles are picked (GAMEPLAYS)
    # Style each round: the style library's themes a round's style comes from (theme ids, like
    # "theme:Games" or "custom"); empty: every theme.
    style_themes: list[str] = field(default_factory=list)
    ai_pictures: str = AI_PICTURES_HUMOROUS  # how every AI player paints (AI_PICTURES)
    chattiness: str = NORMAL  # how much every AI player talks in the chat (ai.chatter.CHATTINESS)

    def as_dict(self) -> dict[str, Any]:
        return {
            "rounds": self.rounds,
            "usePeople": self.use_people,
            "peopleTags": list(self.people_tags),
            "topicDecks": list(self.topic_decks),
            "voices": self.voices,
            "videos": self.videos,
            "music": self.music,
            "aiLanguage": self.ai_language,
            "timer": self.timer,
            "timerMinutes": self.timer_minutes,
            "gameplay": self.gameplay,
            "styleThemes": list(self.style_themes),
            "aiPictures": self.ai_pictures,
            "chattiness": self.chattiness,
        }

    def copy(self) -> RoomOptions:
        return RoomOptions(
            rounds=self.rounds,
            use_people=self.use_people,
            people_tags=list(self.people_tags),
            topic_decks=list(self.topic_decks),
            voices=self.voices,
            videos=self.videos,
            music=self.music,
            ai_language=self.ai_language,
            timer=self.timer,
            timer_minutes=self.timer_minutes,
            gameplay=self.gameplay,
            style_themes=list(self.style_themes),
            ai_pictures=self.ai_pictures,
            chattiness=self.chattiness,
        )
