"""A game room: lobby, AI preparation, rounds, voting, results and the champion ceremony.

Concurrency model
-----------------
Everything runs on the asyncio event loop. Public coroutines take
``self.lock`` while they change state. Slow AI work (text, pictures, voices,
videos) runs in background tasks that call providers in worker threads and
re-take the lock to apply their result, after checking that the round they
were working for is still the current one.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import logging
import math
import random
import shutil
import time
from collections import defaultdict
from collections.abc import Awaitable, Iterable, Sequence
from typing import TYPE_CHECKING, Any

from .. import config, i18n
from ..ai import agents, chatter
from ..ai.audio_tags import Line, calm_opening_sounds
from ..content import prompts
from ..events import ROOMS, room_topic
from ..i18n import Msg, join_names
from ..library import LibraryError, stored_error
from ..media import audio_suffix
from ..memory import acquaintances
from ..providers import (
    ContentBlocked,
    ImageInput,
    ProviderError,
    ProviderNotConfigured,
    TransientProviderError,
    VideoIdea,
    VideoPerson,
    VideoProvider,
    VideoRequest,
    VoiceNotFound,
    is_safety_error,
    person_alt,
)
from ..providers.base import music_feel
from ..providers.queue import MUSIC, SPEECH
from ..settings import KEY_NAMES
from ..util import clean_line, clean_text, dumps, new_id, now_iso
from . import videos
from .models import (
    AI,
    AI_PICTURES,
    AI_PICTURES_HUMOROUS,
    ART_AI_PREFERRED,
    ART_AI_THEME,
    ART_CHOICE,
    ART_CHOICE_NAME,
    ART_DEFAULT,
    ART_FREE,
    ART_SURPRISE,
    ART_THEME,
    CHAT_CHIME,
    CHAT_COMMENT,
    CHAT_FINAL,
    CHAT_GREETING,
    CHAT_RECAP,
    CHAT_VIDEO,
    CHAT_VIDEO_FAILED,
    CHAT_VOTE,
    CLOSED,
    CONTESTANT,
    DRAWING,
    FINAL,
    GAMEPLAY_STYLE_EACH_ROUND,
    GAMEPLAYS,
    HUMAN,
    LOBBY,
    OBSERVER,
    PEOPLE_PICK_MODES,
    PLAYER_COLORS,
    PLAYERS_CHOICE_NAME,
    PREPARING,
    READY,
    RESULTS,
    SHARED_STYLE_MODES,
    STYLE_SURPRISE_NAME,
    TOPIC,
    VOTING,
    ArtChoice,
    ChatMessage,
    Comment,
    Player,
    RoomOptions,
    Round,
    Submission,
    Vote,
)
from .pictures import (
    MAX_RETRY_DELAY_SECONDS,
    PictureRequest,
    failure_message,
    library_style,
    paint,
    picture_request,
    too_many_people,
)

if TYPE_CHECKING:
    from ..content.art_styles import ArtStyle
    from ..context import AppContext

log = logging.getLogger(__name__)

# An AI player's own scene gets a second try when its answer isn't a valid scene or its picture fails;
# after that the simple fallback scene is painted, and the player is skipped if even that fails.
SCENE_ATTEMPTS = 2
SCENE_RETRY_DELAY_SECONDS = 2.0  # before asking again when the text model was busy or timed out
HOST_TAKEOVER_SECONDS = 45
GREETING_DELAY_SECONDS = 1.0  # AI players say hello once the line-up is on screen
RECAP_CHAT_DELAY_SECONDS = 3.0  # talk about the last round once the new topic's reveal has played
# And react to the crowning once the champion ceremony has played (champion() in director.js: a 2.6-second drumroll,
# then 7.5 seconds of podium): sooner, the first reactions came in under it, and nobody saw them.
FINAL_CHAT_DELAY_SECONDS = 10.0
# Every AI player has its say once the champion is crowned: a reaction that fails (the text model was busy, say) is
# asked for again, this many tries in all.
FINAL_ATTEMPTS = 3
FINAL_RETRY_DELAY_SECONDS = 2.0
# With a time limit, phones send what their player has typed when the countdown reaches zero; the
# server waits this long for it before sending everyone's descriptions.
TIMER_GRACE_SECONDS = 2.0
SECONDS_PER_MINUTE = 60  # the time limit is set in minutes (the tests make them short)
VIDEO_RETRY_DELAY_SECONDS = 5.0  # before a video that failed is asked for again (how: ``videos.ask_again``)
# The crowning waits for a highlight video this long at most: a custom AI's video can take many minutes on one GPU.
# Then the host may crown the champion, and the video still comes, to the chat and the Gallery: making it outlives
# the room.
VIDEO_WAIT_SECONDS = 300.0
VOICE_RETRY_DELAY_SECONDS = 1.5  # a line read aloud gets one more try when the voice service was busy
# With AI voices on, the host's device reads the AI players' lines aloud, one after another, and each line shows
# in the chat once its voice starts. A line still waiting shows by itself when the host's device is gone for
# HOST_AWAY_SECONDS, or when it has waited VOICE_HOLD_SECONDS since the line before it was shown (no line
# takes that long to say): the host's device has stopped reading them, so every line waiting shows then.
VOICE_HOLD_SECONDS = 90.0
HOST_AWAY_SECONDS = 5.0
HELD_CHECK_SECONDS = 1.0
# With music on, every picture gets a soundtrack as soon as it's painted: AI plans it from the description and the
# music model composes it (ElevenLabs). One that fails is tried again, AI's plan too (the music model refuses some
# plans, and a new one may do), except when the key or the plan can't make music at all.
MUSIC_ATTEMPTS = 3
MUSIC_RETRY_DELAY_SECONDS = 5.0
# A picture counts as done once its music is in too, or couldn't be made, so the vote starts with every picture's
# music. It waits for a picture's music this long at most (ElevenLabs could hang): then the picture counts as done
# without it, and its music still comes.
MUSIC_WAIT_SECONDS = 240.0
# The host's Play all with music shows the ballot's pictures one after another on every player's screen, and the host's
# device plays their music. When that device stops saying how it goes (it went to sleep or closed), the show ends
# for everyone: PLAYBACK_GRACE_SECONDS after the picture on screen should have ended, or once the host's device has
# been gone PLAYBACK_AWAY_SECONDS while it's paused. A picture without music stays PLAYBACK_QUIET_SECONDS (the
# browser's QUIET_MS).
PLAYBACK_GRACE_SECONDS = 15.0
PLAYBACK_AWAY_SECONDS = 30.0
PLAYBACK_QUIET_SECONDS = 8.0
PLAYBACK_CHECK_SECONDS = 1.0
PLAYBACK_OPS = ("start", "go", "next", "pause", "play", "stop")

PHOTOREALISTIC = Msg("Photorealistic")
FREESTYLE = Msg("Freestyle")
SIGNATURE_STYLE = Msg("Signature style")
FIXED_STYLE_NAMES = {
    str(name): name
    for name in (PHOTOREALISTIC, FREESTYLE, SIGNATURE_STYLE, ART_CHOICE_NAME, PLAYERS_CHOICE_NAME, STYLE_SURPRISE_NAME)
}

# What AI players are told a Style surprise is: while it's being played, and afterwards (judging, chat).
SURPRISE_RULES = (
    "a random art style from the style library that nobody knows while writing their descriptions, not even "
    "whoever picked the surprise; each player sees it only once their own picture is painted, and there are no retakes"
)
SURPRISE_EXPLAINED = (
    "a Style surprise: a random art style from the style library that nobody knew while writing their descriptions, "
    "not even whoever picked the surprise; each player only saw it once their own picture was painted, and there "
    "were no retakes"
)

# The AI chat. Its director (ai/chatter.py) plans which AI players speak, when and how much: a player named in a
# person's message always answers, otherwise one or two do, and each moment of the game (the greeting, the talk about
# the last round, a word on the topic, lines while people write, reactions to the results, the crowning) gets a few
# short lines. The planned lines wait in one queue and are said one at a time, the most urgent first.
CHAT_REPLY = "reply"
CHAT_TRANSCRIPT_LINES = 30  # how much of the chat each line is written from (the lines are short)
# What goes first when several planned lines are due: the game's big moments, the talk as a round starts, answers to
# people, then the optional lines.
SAY_NOW = 30
SAY_SOON = 20
SAY_REPLY = 10
SAY_LATER = 0
# With AI voices on, the next line is written only once at most VOICE_AHEAD lines wait for their voice, so the chat
# doesn't run ahead of what the host's device reads aloud; after VOICE_PACE_SECONDS it goes on anyway.
VOICE_AHEAD = 1
VOICE_PACE_SECONDS = 20.0
WAITING_TICK_SECONDS = 2.0  # while people write, how often the AI chat checks whether it has been quiet long enough
QUOTE_RECENT_SECONDS = 90.0  # a line said to someone quotes their last line if it's this recent (older: a late reply)
LONG_LINE_SECONDS = 30.0  # a long AI line said this recently makes the next one short
REPEAT_LOOKBACK = 6  # a line opening like one of its character's last this many lines gets one more try


def draw_cast(names: Iterable[str], most: int, rng: Any = random) -> list[str]:
    """Who an AI player's picture shows, with people references on: one to three of ``names`` (``config.AI_CAST``),
    never more than there are or than ``most`` (the image model's limit), the count and the people drawn at random,
    kept in ``names``' order. Nobody when there's nobody to draw. The AI player writes its scene around them: left to
    choose, it put the same few people in every round's picture, often the same one as the other AI players."""
    pool = list(dict.fromkeys(names))
    fewest, most_drawn = config.AI_CAST
    top = min(most_drawn, len(pool), most)
    if top < 1:
        return []
    picked = set(rng.sample(pool, rng.randint(min(fewest, top), top)))
    return [name for name in pool if name in picked]


def draw_lens(rng: Any = random) -> str:
    """How the character's own world shows in an AI player's picture (a key of ``prompts.SCENE_LENSES``), drawn at
    random for each picture: its era (the topic as someone from its time and place would picture it), or touches of
    its world in the topic's own. With the original's request, a character from the past painted the model's own
    default world instead: Napoleon's cargo spaceships for "Traffic jam"."""
    return rng.choice(list(prompts.SCENE_LENSES))


def deal_frames(order: Sequence[str], round_number: int, painters: int) -> list[str]:
    """How each AI player's picture is framed this round (``prompts.SCENE_FRAMES``, in ``order``: the game's own,
    shuffled once): close, middle and wide shared out among the AI players in seat order, three AI players getting all
    three, and each AI player's moving on to the next one every round. Left alone, they all painted the topic's most
    typical picture."""
    return [order[(seat + round_number - 1) % len(order)] for seat in range(painters)]


class GameError(ValueError):
    """A player-facing reason an action was refused (a plain English sentence, or a ``Msg``)."""


def art_name(name: str | None, style: Any = None) -> str:
    """A style name read back from the database, translated when it can be: the game's own names, and a
    library style's name when ``style`` (looked up by the stored id) still has that name."""
    if style is not None and name and str.__str__(style.name) == name:
        return style.name
    return FIXED_STYLE_NAMES.get(name or "", name or "")


def opinion_headline(kind: str, author: str | None) -> Msg:
    """The line above an AI vote or a commentator's pick in the chat."""
    if kind == CHAT_VOTE:
        return Msg("Voted for {name}'s picture", name=author) if author else Msg("Voted for a picture")
    return Msg("Would have picked {name}'s picture", name=author) if author else Msg("Would have picked a picture")


def video_ready_text(author: str | None, round_number: int, winning: bool = True) -> Msg:
    """What the game says in the chat once a round's winner video is ready. ``winning``: it's of a winning
    picture, as every video is now (in games from version 1.1.0, the winner could pick any picture of the round)."""
    if author and winning:
        return Msg(
            "The highlight video of {name}'s winning picture from round {number} is ready. Watch it in this game's Gallery.",
            name=author, number=round_number,
        )
    if author:
        return Msg(
            "The highlight video of {name}'s picture from round {number} is ready. Watch it in this game's Gallery.",
            name=author, number=round_number,
        )
    return Msg("The highlight video from round {number} is ready. Watch it in this game's Gallery.", number=round_number)


def video_failed_text(author: str | None, round_number: int) -> Msg:
    """What the game says in the chat when a round's winner video couldn't be made, even on its last try, so
    nobody waits for it. It keeps it simple: the results and the Gallery show the video model's own error."""
    if author:
        return Msg(
            "The highlight video of {name}'s winning picture from round {number} couldn't be made. The Gallery says why.",
            name=author, number=round_number,
        )
    return Msg("The highlight video from round {number} couldn't be made. The Gallery says why.", number=round_number)


def voice_failure(exc: Exception, custom: bool = False) -> str:
    """What players read when an AI player's line couldn't be read aloud (``custom``: by a custom AI)."""
    if isinstance(exc, ProviderNotConfigured) and exc.args and isinstance(exc.args[0], str):
        return exc.args[0]  # "Add your ElevenLabs API key in Settings."
    detail = str(exc)
    if custom:
        if isinstance(exc, TransientProviderError):
            return Msg("Your custom AI's voices are busy right now. Press play again in a moment.")
        return Msg("This line couldn't be read aloud: {detail}", detail=detail[:300])
    if any(code in detail.lower() for code in ("quota_exceeded", "insufficient_credits")):
        return Msg(
            "The ElevenLabs credits are used up, so the AI players can't speak right now. "
            "They refill with your plan, or you can upgrade it."
        )
    if isinstance(exc, TransientProviderError):
        return Msg("ElevenLabs is busy right now. Press play again in a moment.")
    return Msg("This line couldn't be read aloud: {detail}", detail=detail[:300])


def music_failure(exc: Exception, custom: bool = False) -> str:
    """What players read when a picture's music couldn't be made (read back from the database: ``stored_music_error``).
    ``custom``: a custom AI composed it."""
    if isinstance(exc, ProviderError) and exc.args and isinstance(exc.args[0], Msg):
        return exc.args[0]  # said in plain words already ("Music needs a paid ElevenLabs plan (Starter or above).")
    if isinstance(exc, TransientProviderError):
        if custom:
            return Msg("Your custom AI was too busy to compose this picture's music.")
        return Msg("ElevenLabs was too busy to compose this picture's music.")
    return Msg("The music couldn't be made: {detail}", detail=str(exc)[:300] or type(exc).__name__)


def stored_music_error(text: str | None) -> str:
    """Why a picture's music couldn't be made, read back from the database, translated where it can be."""
    return i18n.stored(text, "The music couldn't be made: {detail}")


def _seconds(value: Any) -> float | None:
    """A length in seconds that a browser sent, if it is one."""
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    return seconds if 0 < seconds <= 3600 else None


def topic_prompt(topic: str | None) -> str:
    """The description sent for someone whose box was empty when time ran out: the topic itself, with a nudge."""
    topic = (topic or "").strip()
    if not topic:
        return "Make it fun and interesting."
    return f"{topic}{'' if topic[-1] in '.!?…' else '.'} Make it fun and interesting."


class GamePeople:
    """Who one game's pictures can show, for ``game.pictures.picture_request``: someone from People with their
    photos, or an AI player in the game with their portrait (``GameRoom.pictured_ai``)."""

    def __init__(self, room: GameRoom):
        self.room = room

    def references(self, names: Iterable[str]) -> list[tuple[str, str, list[ImageInput]]]:
        pictured = {player.name: player for player in self.room.pictured_ai()}
        media = self.room.ctx.media
        found: list[tuple[str, str, list[ImageInput]]] = []
        for name in names:
            player = pictured.get(name)
            if player is None:
                found += self.room.ctx.people.references([name])
                continue
            try:
                portrait = ImageInput.from_path(media.path(player.avatar_rel or ""), person_alt(player.name, player.description))
            except OSError as exc:  # a portrait that went missing never stops the picture
                log.warning("Skipping %s's portrait: %s", player.name, exc)
                continue
            found.append((player.name, player.description, [portrait]))
        return found


class GameRoom:
    def __init__(self, ctx: AppContext, code: str, *, options: RoomOptions | None = None):
        self.ctx = ctx
        self.code = code
        self.game_id = new_id()
        self.phase = LOBBY
        self.options = options or RoomOptions()
        self.players: dict[str, Player] = {}
        self.host_id: str | None = None
        self.rounds: list[Round] = []
        self.chat: list[ChatMessage] = []
        self.topic_history: list[str] = []
        self.prompt_history: dict[str, list[str]] = defaultdict(list)
        # How AI players' pictures are framed, in an order of its own per game (``deal_frames``).
        self.frame_order = random.sample(prompts.SCENE_FRAMES, len(prompts.SCENE_FRAMES))
        self.vote_history: dict[str, list[str]] = defaultdict(list)
        self.observer_history: dict[str, list[str]] = defaultdict(list)
        self.lock = asyncio.Lock()
        self.version = 0
        self.created_at = now_iso()
        self.last_activity = time.time()
        self.closed_reason = ""
        self.sent_home = False  # the host closed the room after the crowning: everyone goes back to the home page
        self.chat_responder_id: str | None = None
        # Pause chat: the person who paused the AI players' chat for everyone. They say nothing until someone resumes it.
        self.chat_paused_by: str | None = None
        self._tasks: set[asyncio.Task] = set()
        # Background work that outlives the room closing: the music still being composed (the Gallery keeps it).
        self._lasting: set[asyncio.Task] = set()
        self._music_tasks: dict[str, asyncio.Task] = {}  # picture (submission) id -> its music being made
        # The AI chat: the lines its director planned (ai/chatter.py) and the worker that says them (see "the AI chat").
        self._chat_task: asyncio.Task | None = None
        self._chat_queue: list[chatter.Step] = []
        self._chat_wake: asyncio.Event | None = None  # wakes the worker when a line is planned
        self._chat_writing: chatter.Step | None = None  # the planned line being written now (chat_responder_id's)
        self._chat_seq = 0
        self._exchange = 0  # the last exchange started (a person's message and its answers, a moment of the game)
        self._exchanges: dict[int, list[tuple[str, str]]] = {}  # an exchange's AI lines so far: (who, which message)
        self._spoke_at: dict[str, float] = {}  # when each AI player's last line showed
        self._last_speaker = ""  # the AI player who spoke last
        self._next_line_at = 0.0  # the next AI line shows no sooner than this (time.time())
        self._person_spoke_at = 0.0  # when a person last chatted
        self._last_line_at = 0.0  # when the chat last showed a line, anyone's
        self._last_ai_words = 0  # how long the last AI line was: a long one is followed by a short one
        self._shown_at: dict[str, float] = {}  # chat message id -> when it showed (time.time())
        self._drawing_since = 0.0  # when this round's pictures started (its topic was picked)
        self._ties: dict[str, set[str]] | None = None  # who has history with whom (chatter.ties), worked out once
        self._met: dict[str, set[str]] = {}  # whom each AI player has played earlier games with (its memory says)
        self._optional: dict[str, int] = defaultdict(int)  # a round's optional lines planned so far
        self._ambient: dict[str, list[tuple[str, str]]] = defaultdict(list)  # a round's lines while people write
        self._voice_turn: asyncio.Event | None = None  # set when a held line shows: its voice started
        self._reveal_task: asyncio.Task | None = None  # shows lines at their time (the AI votes after the results)
        self._reveal_until = 0.0  # the last of those shows then
        self._voice_tasks: dict[str, asyncio.Task] = {}  # chat message id -> its line being read aloud
        self._voice_failures: dict[str, str] = {}  # chat message id -> why it couldn't be read aloud
        self._chat_order = 0  # the last place a chat line took
        self._held_task: asyncio.Task | None = None  # shows held lines nobody will read aloud
        self._last_shown_at = 0.0  # when the last held line was shown
        self.finished_at: str | None = None
        ctx.games.create_game(self.game_id, code, self.options.rounds, self.options.as_dict())

    # =================================================================== basics
    @property
    def current(self) -> Round | None:
        return self.rounds[-1] if self.rounds else None

    @property
    def host(self) -> Player | None:
        return self.players.get(self.host_id or "")

    def ordered(self) -> list[Player]:
        return sorted(self.players.values(), key=lambda player: player.seat)

    def contestants(self, active_only: bool = True) -> list[Player]:
        return [p for p in self.ordered() if p.is_contestant and (p.active or not active_only)]

    def observers(self) -> list[Player]:
        return [p for p in self.ordered() if p.is_observer and p.active]

    def ai_players(self) -> list[Player]:
        return [p for p in self.ordered() if p.is_ai and p.active]

    def human_contestants(self) -> list[Player]:
        return [p for p in self.contestants() if p.is_human]

    def player_for_session(self, session_hash: str | None) -> Player | None:
        if not session_hash:
            return None
        for player in self.players.values():
            if player.session_hash == session_hash:
                return player
        return None

    def _touch(self, rooms: bool = False) -> None:
        self.version += 1
        self.last_activity = time.time()
        self.ctx.hub.publish(room_topic(self.code))
        if rooms:
            self.ctx.hub.publish(ROOMS)

    def _spawn(self, coro: Awaitable[Any], label: str, lasting: bool = False) -> asyncio.Task:
        """Run ``coro`` in the background. A ``lasting`` task goes on when the room closes (or makes way for a
        rematch): only the server shutting down, or the room's cleanup, stops it."""
        task = asyncio.ensure_future(coro)
        tasks = self._lasting if lasting else self._tasks
        tasks.add(task)

        def done(finished: asyncio.Task) -> None:
            tasks.discard(finished)
            if finished.cancelled():
                return
            error = finished.exception()
            if error is not None:
                log.error("Background task %s in room %s failed", label, self.code, exc_info=error)

        task.add_done_callback(done)
        return task

    def _persona(self, player: Player) -> agents.Persona:
        """An AI player as the prompts see it, speaking the language the host picked (if any). When its lines are
        read aloud by a voice that acts out audio tags, it writes them with tags, in its voice's accent."""
        voice = None
        if self.options.voices and player.voice_id and self.ctx.providers.voice().audio_tags:
            voice = player.voice_profile or agents.VoiceProfile()
        return player.persona(self.options.ai_language, voice)

    def _require_host(self, player_id: str) -> Player:
        player = self.players.get(player_id)
        if player is None or player.id != self.host_id:
            raise GameError("Only the host can do that.")
        return player

    def _require_player(self, player_id: str) -> Player:
        player = self.players.get(player_id)
        if player is None or player.left:
            raise GameError("You are not part of this game.")
        return player

    def _next_seat(self) -> int:
        return max((player.seat for player in self.players.values()), default=-1) + 1

    def _next_color(self) -> str:
        """A team color nobody in the game wears, picked at random: nobody picks their own."""
        used = {player.color for player in self.players.values() if not player.left}
        return random.choice([color for color in PLAYER_COLORS if color not in used] or PLAYER_COLORS)

    def _media_folder(self) -> str:
        return f"games/{self.game_id}"

    def _persist_player(self, player: Player) -> None:
        self.ctx.games.add_player(
            {
                "id": player.id,
                "game_id": self.game_id,
                "seat": player.seat,
                "name": player.name,
                "kind": player.kind,
                "role": player.role,
                "is_host": int(player.is_host),
                "color": player.color,
                "character_id": player.character_id,
                "avatar_image": player.avatar_rel,
                "description": player.description,
                "background": player.background,
                "art_style": player.art_style,
                "joined_at": now_iso(),
            }
        )

    def _snapshot_avatar(self, source_rel: str | None, player_id: str) -> str | None:
        """Copy an avatar into the game folder so the gallery survives later edits."""
        if not source_rel or not self.ctx.media.exists(source_rel):
            return None
        suffix = "." + source_rel.rsplit(".", 1)[-1]
        rel = f"{self._media_folder()}/avatars/{player_id}{suffix}"
        target = self.ctx.media.path(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copyfile(self.ctx.media.path(source_rel), target)
        except OSError as exc:
            log.warning("Could not copy avatar %s: %s", source_rel, exc)
            return source_rel
        return rel

    # ==================================================================== lobby
    def _validate_name(self, name: str, exclude_id: str | None = None) -> str:
        cleaned = clean_line(name, config.MAX_NAME_LENGTH)
        if not cleaned:
            raise GameError("Enter a name.")
        for player in self.players.values():
            if player.id != exclude_id and not player.left and player.name.lower() == cleaned.lower():
                raise GameError(Msg("Someone here is already called {name}. Pick another name.", name=player.name))
        return cleaned

    async def add_human(self, name: str, session_hash: str, host: bool = False) -> Player:
        async with self.lock:
            existing = self.player_for_session(session_hash)
            if existing is not None and not existing.left:
                return existing
            if self.phase != LOBBY:
                raise GameError("This game has already started. You can watch it on the big screen view.")
            if len(self.contestants()) >= config.MAX_CONTESTANTS:
                raise GameError(
                    Msg.plural(config.MAX_CONTESTANTS, "The game is full ({count} player).", "The game is full ({count} players).")
                )
            clean_name = self._validate_name(name)
            player = Player(
                id=new_id(),
                name=clean_name,
                kind=HUMAN,
                role=CONTESTANT,
                seat=self._next_seat(),
                color=self._next_color(),
                is_host=host,
                session_hash=session_hash,
            )
            self.players[player.id] = player
            if host:
                self.host_id = player.id
            self._persist_player(player)
            self._touch(rooms=True)
            return player

    async def add_ai(self, by: str, character_id: str, role: str) -> Player:
        async with self.lock:
            self._require_host(by)
            if self.phase != LOBBY:
                raise GameError("AI players can only be added in the lobby.")
            role = OBSERVER if role == OBSERVER else CONTESTANT
            try:
                character = self.ctx.characters.get_row(character_id)
            except LibraryError as exc:
                raise GameError(str(exc)) from exc
            if any(p.character_id == character_id and not p.left for p in self.players.values()):
                raise GameError(Msg("{name} is already in this game.", name=character["name"]))
            if role == CONTESTANT and len(self.contestants()) >= config.MAX_CONTESTANTS:
                raise GameError(
                    Msg.plural(config.MAX_CONTESTANTS, "The game is full ({count} player).", "The game is full ({count} players).")
                )
            if role == OBSERVER:
                self._make_room_in_the_booth()
            name = character["name"]
            taken = {p.name.lower() for p in self.players.values() if not p.left}
            suffix = 2
            while name.lower() in taken:
                name = f"{character['name']} {suffix}"
                suffix += 1
            player = Player(
                id=new_id(),
                name=name,
                kind=AI,
                role=role,
                seat=self._next_seat(),
                color=self._next_color(),
                character_id=character_id,
                description=character["description"],
                background=character["background"],
                art_style=character["art_style"],
                avatar_rel=character["portrait_image"],
                voice_id=character["voice_id"],
                speaks=self.ctx.characters.speaks(character),
            )
            player.activity = self._character_activity(character)
            self.players[player.id] = player
            self._persist_player(player)
            # Its newest games get their diaries now if they have none, so the character remembers them as this
            # game starts.
            self.ctx.memories.catch_up(character_id)
            if role == OBSERVER:
                self._remember_settings()  # the commentator is one of the lobby's settings
            self._touch(rooms=True)
            return player

    def _make_room_in_the_booth(self) -> None:
        """The game has one commentator (``MAX_OBSERVERS``): choosing another one in the lobby takes their place."""
        observers = self.observers()
        for old in observers[: max(0, len(observers) - config.MAX_OBSERVERS + 1)]:
            self.players.pop(old.id, None)
            self.ctx.games.delete_player(old.id)

    @staticmethod
    def _character_activity(row: dict[str, Any]) -> str:
        if row["status"] in ("queued", "generating"):
            return Msg(row["status_detail"]) if row["status_detail"] else Msg("Getting ready")
        return ""

    async def refresh_character(self, character_id: str) -> None:
        """A character in the lobby changed in the library (say, its new portrait is ready): copy it over."""
        async with self.lock:
            if self.phase != LOBBY:
                return
            players = [p for p in self.players.values() if p.character_id == character_id and not p.left]
            row = self.ctx.characters.repo.get(character_id) if players else None
            if row is None:
                return
            for player in players:
                player.avatar_rel = row["portrait_image"]
                player.description = row["description"]
                player.background = row["background"]
                player.art_style = row["art_style"]
                player.voice_id = row["voice_id"]
                player.speaks = self.ctx.characters.speaks(row)
                player.activity = self._character_activity(row)
                self.ctx.games.update_player(
                    player.id,
                    avatar_image=player.avatar_rel,
                    description=player.description,
                    background=player.background,
                    art_style=player.art_style,
                )
            self._touch(rooms=True)

    async def remove_player(self, by: str, player_id: str) -> None:
        async with self.lock:
            requester = self._require_player(by)
            target = self.players.get(player_id)
            if target is None:
                return
            if requester.id != self.host_id and requester.id != target.id:
                raise GameError("Only the host can remove other players.")
            if self.phase == LOBBY:
                self.players.pop(target.id, None)
                self.ctx.games.delete_player(target.id)
                if target.id == self.host_id:
                    self._pick_new_host()
                elif target.role == OBSERVER:
                    self._remember_settings()
            else:
                target.left = True
                self.ctx.games.update_player(target.id, left_at=now_iso())
                if target.id == self.host_id:
                    self._pick_new_host()
                self._after_departure()
            self._touch(rooms=True)

    def _pick_new_host(self) -> None:
        for player in self.ordered():
            if player.is_human and not player.left and player.id != self.host_id:
                old = self.host
                if old:
                    old.is_host = False
                    self.ctx.games.update_player(old.id, is_host=0)
                player.is_host = True
                self.host_id = player.id
                self.ctx.games.update_player(player.id, is_host=1)
                return
        self.host_id = None
        if self.phase != CLOSED:
            self._close(Msg("Everyone left the game."))

    def _after_departure(self) -> None:
        """Someone left mid-game: make sure the round does not wait for them."""
        if self.phase == DRAWING:
            self._maybe_start_voting()
        elif self.phase == VOTING:
            self._maybe_finish_voting()
        elif self.phase == TOPIC:
            current = self.current
            chooser = self.players.get(current.chooser_id or "") if current else None
            if current and chooser and chooser.left:
                topic = self._random_topic()
                self._begin_drawing(topic)

    async def claim_host(self, player_id: str) -> None:
        async with self.lock:
            player = self._require_player(player_id)
            if not player.is_human:
                raise GameError("Only people can host.")
            host = self.host
            if host and not host.left:
                offline_for = time.time() - (host.disconnected_at or time.time())
                if host.connections > 0 or offline_for < HOST_TAKEOVER_SECONDS:
                    raise GameError(Msg("{name} is still connected as host.", name=host.name))
                host.is_host = False
                self.ctx.games.update_player(host.id, is_host=0)
            player.is_host = True
            self.host_id = player.id
            self.ctx.games.update_player(player.id, is_host=1)
            self._touch(rooms=True)

    async def update_options(self, by: str, changes: dict[str, Any]) -> None:
        async with self.lock:
            self._require_host(by)
            if self.phase != LOBBY:
                raise GameError("Settings are locked once the game starts.")
            if "gameplay" in changes and changes["gameplay"] not in GAMEPLAYS:
                raise GameError("Pick a gameplay from the list.")
            if "aiPictures" in changes and changes["aiPictures"] not in AI_PICTURES:
                raise GameError("Pick Humorous or Artistic.")
            if "chattiness" in changes and changes["chattiness"] not in chatter.CHATTINESS:
                raise GameError("Pick Quiet, Normal or Chatty.")
            if "rounds" in changes:
                rounds = int(changes["rounds"])
                if not config.MIN_ROUNDS <= rounds <= config.MAX_ROUNDS:
                    raise GameError(
                        Msg("Choose between {min} and {max} rounds.", min=config.MIN_ROUNDS, max=config.MAX_ROUNDS)
                    )
                self.options.rounds = rounds
            if "usePeople" in changes:
                self.options.use_people = bool(changes["usePeople"])
            if "peopleTags" in changes:
                self.options.people_tags = self.ctx.people.clean_tags(changes["peopleTags"] or [])
            if "topicDecks" in changes:
                decks = self.ctx.topics.valid_deck_ids(changes["topicDecks"] or [])
                if not decks:
                    raise GameError("Keep at least one topic deck for Random topic.")
                self.options.topic_decks = decks
            if "voices" in changes:
                self.options.voices = bool(changes["voices"])
            if "videos" in changes:
                self.options.videos = bool(changes["videos"])
            if "music" in changes:
                self.options.music = bool(changes["music"])
            if "aiLanguage" in changes:
                self.options.ai_language = clean_line(str(changes["aiLanguage"] or ""), config.MAX_LANGUAGE_LENGTH)
            if "timerMinutes" in changes:
                minutes = int(changes["timerMinutes"])
                if not config.MIN_TIMER_MINUTES <= minutes <= config.MAX_TIMER_MINUTES:
                    raise GameError(Msg(
                        "Choose between {min} and {max} minutes.", min=config.MIN_TIMER_MINUTES, max=config.MAX_TIMER_MINUTES
                    ))
                self.options.timer_minutes = minutes
            if "timer" in changes:
                self.options.timer = bool(changes["timer"])
            if "gameplay" in changes:
                self.options.gameplay = changes["gameplay"]
            if "styleThemes" in changes:
                self.options.style_themes = self.ctx.art_styles.valid_theme_ids(changes["styleThemes"] or [])
            if "aiPictures" in changes:
                self.options.ai_pictures = changes["aiPictures"]
            if "chattiness" in changes:
                self.options.chattiness = changes["chattiness"]
            self.ctx.games.update_game(self.game_id, total_rounds=self.options.rounds, options=self.options.as_dict())
            self._remember_settings()
            self._touch()

    async def restore_defaults(self, by: str, ai_language: str = "", language: str = "") -> None:
        """The lobby's Restore defaults: every game setting as a new game without remembered settings has it
        (RoomManager.create), and the commentator leaves (off is its default). ``ai_language`` is the language the
        host's screen is in (the browser sends it, empty for English), and the decks are a new game's for the screen
        language ``language``. The host's next game starts this way too."""
        async with self.lock:
            self._require_host(by)
            if self.phase != LOBBY:
                raise GameError("Settings are locked once the game starts.")
            self.options = RoomOptions(
                ai_language=clean_line(ai_language, config.MAX_LANGUAGE_LENGTH),
                topic_decks=self.ctx.topics.default_decks(language),
            )
            for observer in self.observers():
                self.players.pop(observer.id, None)
                self.ctx.games.delete_player(observer.id)
            self.ctx.games.update_game(self.game_id, total_rounds=self.options.rounds, options=self.options.as_dict())
            self._remember_settings()
            self._touch(rooms=True)

    def _remember_settings(self) -> None:
        """The host's next game starts with these lobby settings (RoomManager.create): the options, the commentator,
        the screen language they were picked in (``i18n.current``, the request's), the decks there were then, so a
        deck made since starts selected, as in a new game, and the default rounds then, so rounds left at it follow a
        later version's."""
        host = self.host
        if host is None or not host.session_hash or self.phase != LOBBY:
            return
        commentator = next((p for p in self.observers() if p.character_id), None)
        self.ctx.games.save_host_settings(host.session_hash, {
            "options": self.options.as_dict(),
            "defaultRounds": config.DEFAULT_ROUNDS,  # rounds still at it follow a later version's default
            "language": i18n.current.get(),
            "decks": [deck["id"] for deck in self.ctx.topics.decks(with_topics=False)],
            "commentator": commentator.character_id if commentator else None,
        })

    async def update_player(self, player_id: str, changes: dict[str, Any]) -> None:
        async with self.lock:
            player = self._require_player(player_id)
            if not player.is_human:
                raise GameError("Only people can change their own card.")
            fields: dict[str, Any] = {}
            if "name" in changes and self.phase == LOBBY:
                player.name = self._validate_name(changes["name"], exclude_id=player.id)
                fields["name"] = player.name
            self.ctx.games.update_player(player.id, **fields)
            self._touch()

    def ai_getting_ready(self) -> list[Player]:
        """AI players whose character is still being created in the library (their lobby activity says so)."""
        if self.phase != LOBBY:
            return []
        return [p for p in self.ai_players() if p.activity]

    async def forget_people_tag(self, tag: str) -> None:
        """A tag was deleted on the People page: a lobby that picked it stops using it."""
        async with self.lock:
            if self.phase != LOBBY:
                return
            kept = [t for t in self.options.people_tags if t.lower() != tag.lower()]
            if kept == self.options.people_tags:
                return
            self.options.people_tags = kept
            self.ctx.games.update_game(self.game_id, options=self.options.as_dict())
            self._touch()

    async def forget_topic_deck(self, deck_id: str) -> None:
        """A topic deck was deleted in Settings: a game that picked it stops using it. One left with no deck gets
        the English Starter deck, so its Random topic still has topics (see TopicService.game_decks)."""
        async with self.lock:
            if deck_id not in self.options.topic_decks:
                return
            self.options.topic_decks = self.ctx.topics.game_decks(d for d in self.options.topic_decks if d != deck_id)
            self.ctx.games.update_game(self.game_id, options=self.options.as_dict())
            self._touch()

    def _require_startable(self, by: str) -> None:
        self._require_host(by)
        if self.phase != LOBBY:
            raise GameError("The game has already started.")
        blocker = self.start_blocker()
        if blocker:
            raise GameError(blocker)

    def start_blocker(self) -> str:
        missing = config.MIN_CONTESTANTS - len(self.contestants())
        if missing > 0:
            return Msg.plural(
                missing,
                "You need at least {min} players to start. Add {count} more player: invite people with the URL or "
                "QR code, or add AI players.",
                "You need at least {min} players to start. Add {count} more players: invite people with the URL or "
                "QR code, or add AI players.",
                min=config.MIN_CONTESTANTS,
            )
        creating = self.ai_getting_ready()
        if creating:
            return Msg.plural(
                len(creating), "Please wait while {names} is being created.", "Please wait while {names} are being created.",
                names=join_names([p.name for p in creating]),
            )
        blocker = self.ctx.providers.missing_for_play()
        if blocker:
            return blocker
        custom = self.ctx.providers.custom_on()  # a custom AI says what its voices, music or videos need
        if self.options.voices and not self.ctx.providers.voice_ready():
            if custom:
                return self.ctx.providers.custom.missing_for("voices")
            return Msg("AI voices need an ElevenLabs API key. Add it in Settings or switch voices off.")
        if self.options.music and not self.ctx.providers.music_ready():
            if custom:
                return self.ctx.providers.custom.missing_for("music")
            return Msg("Music needs an ElevenLabs API key. Add it in Settings or switch music off.")
        if self.options.videos:
            return self.ctx.providers.missing_for_videos()
        return ""

    def setup_needed(self) -> str:
        """The company whose key would clear ``start_blocker``: the one chosen for text or pictures without a key, then
        ElevenLabs for voices or music, then the one chosen for winner videos. "" when a key isn't the fix."""
        providers = self.ctx.providers
        if providers.custom_on():
            return ""  # no company's key is the fix: Settings says what the custom AI needs
        if providers.missing_for_play():
            return providers.missing_play_provider()
        if (self.options.voices and not providers.voice_ready()) or (self.options.music and not providers.music_ready()):
            return "elevenlabs"
        if self.options.videos and not providers.video_ready():
            video = str(self.ctx.settings.get("video_provider"))
            return video if video in KEY_NAMES else ""
        return ""

    async def start(self, by: str, voice_check: bool = True) -> None:
        """``voice_check``: with AI voices on, first make sure the voice account has room for every AI player's voice
        (``CharacterService.check_voice_room``, which raises ``VoiceRoomNeeded`` so the host can pick voices to delete).
        The host may start without that: then a voice there's no room for is left out of this game."""
        if voice_check and self.options.voices:
            async with self.lock:
                self._require_startable(by)
                characters = [p.character_id for p in self.ai_players() if p.character_id]
            await self.ctx.characters.check_voice_room(characters, self.ctx.rooms.characters_in_use())
        async with self.lock:
            self._require_startable(by)
            if self.options.use_people and (not self._people_names() or not self._max_people()):
                # Nobody to put in the pictures (no People and no AI player), or a picture model that takes no photos
                # (a custom AI's people_photos: 0).
                self.options.use_people = False
            if self.options.style_themes and not self.ctx.art_styles.in_themes(self.options.style_themes):
                self.options.style_themes = []  # the chosen themes hold no style any more: the whole library it is
            self.phase = PREPARING
            self.ctx.games.update_game(
                self.game_id, status="playing", started_at=now_iso(), options=self.options.as_dict(),
                total_rounds=self.options.rounds,
            )
            for player in self.ai_players():
                player.prep_state = "working"
                player.activity = Msg("Warming up")
            self._touch(rooms=True)
            self._spawn(self._prepare_ai(), "prepare")

    async def _prepare_ai(self) -> None:
        players = self.ai_players()

        async def prepare(player: Player) -> None:
            role = OBSERVER if player.is_observer else CONTESTANT
            row = None
            if player.character_id:
                player.activity = Msg("Writing backstory")
                self._touch()
                try:
                    row = await self.ctx.characters.ensure_ready(player.character_id, role)
                except LibraryError:
                    row = None
            async with self.lock:
                if row is not None and row["status"] == "ready" and row["background"]:
                    player.background = row["background"]
                    player.art_style = row["art_style"]
                    player.description = row["description"]
                    player.avatar_rel = row["portrait_image"]
                    player.voice_id = row["voice_id"]
                    player.speaks = self.ctx.characters.speaks(row)
                else:
                    fallback = agents.fallback_profile(player.name, player.persona().seed, role)
                    player.background = player.background or fallback["background"]
                    player.art_style = player.art_style or fallback["art_style"]
                    player.prep_note = stored_error((row or {}).get("error")) or Msg("Profile unavailable, using a stand-in bio.")
                self._touch()
            if player.character_id:
                # What it remembers of earlier games, for its chat lines in this one: a diary still being written
                # (of the game just played, say, before a rematch) is waited for a little.
                if self.ctx.memories.writing(player.character_id):
                    player.activity = Msg("Remembering earlier games")
                    self._touch()
                await self.ctx.memories.settle(player.character_id)
                others = [p for p in self.ordered() if p.id != player.id and not p.left]
                player.memory = self.ctx.memories.memory(player.character_id, others)
            if self.options.voices and player.character_id:
                # Voices are only made here, as a game starts. One made for an earlier game is checked first (the
                # account may not have it any more), and no voice of a character in an open game is removed to
                # make room for a new one.
                if not player.voice_id:
                    player.activity = Msg("Designing voice")
                    self._touch()
                player.voice_id = await self.ctx.characters.ensure_voice(
                    player.character_id, self.ctx.rooms.characters_in_use(), check=True
                )
                player.voice_profile = self.ctx.characters.profile_of(self.ctx.characters.repo.get(player.character_id))
                if not player.voice_id:
                    player.prep_note = Msg("Voice unavailable this game.")
            async with self.lock:
                player.avatar_rel = self._snapshot_avatar(player.avatar_rel, player.id)
                self.ctx.games.update_player(
                    player.id,
                    avatar_image=player.avatar_rel,
                    description=player.description,
                    background=player.background,
                    art_style=player.art_style,
                )
                if player.character_id:
                    self.ctx.characters.touch(player.character_id)
                player.prep_state = "ready"
                player.activity = ""
                self._touch()

        await asyncio.gather(*(prepare(player) for player in players), return_exceptions=True)
        async with self.lock:
            if self.phase == PREPARING:
                self.phase = READY
                self._touch(rooms=True)
                self._plan_greeting()

    # =================================================================== rounds
    def _shared_style(self, mode: str | None, style_id: str | None) -> tuple[str, str | None, str, str]:
        """Style each round: the style everyone paints in, as ``(mode, style id, name, prompt)``.

        Photorealistic, one library style, or a Style surprise drawn right now (a style this game hasn't
        used yet, when there is one). Library styles come from the themes the host picked in the lobby
        (``style_themes``; empty: every theme). The prompt is copied, so the round keeps its style even if a
        custom style is deleted while it's being played.
        """
        if mode == ART_THEME:
            style = self.ctx.art_styles.get(style_id)
            if style is None:
                raise GameError("Choose a style from the style library.")
            if self.options.style_themes and style.theme_id not in self.options.style_themes:
                raise GameError("That style isn't one of this game's art styles. Pick another one.")
            return ART_THEME, style.id, style.name, style.prompt
        if mode == ART_SURPRISE:
            style = self.ctx.art_styles.random(exclude=self._styles_used(), themes=self.options.style_themes)
            if style is None:
                raise GameError("The style library is empty, so there is nothing to surprise everyone with.")
            return ART_SURPRISE, style.id, style.name, style.prompt
        if mode == ART_DEFAULT:
            return ART_DEFAULT, None, "", ""
        raise GameError("Pick an art style for this round.")

    def _choice_style(self, mode: str | None, style_id: str | None = None) -> tuple[str, str | None, str, str]:
        """Default gameplay: every person picks their own style, and the host picks how AI players paint (with AI
        players in the game): photorealistic pictures (Default), each in their own favorite style (AI preferred), or
        all in one library style (Custom: its prompt is copied, so a custom style deleted mid-round still paints)."""
        if any(player.is_ai for player in self.contestants()):
            if mode == ART_AI_PREFERRED:
                return ART_AI_PREFERRED, None, ART_CHOICE_NAME, ""
            if mode == ART_AI_THEME:
                style = self.ctx.art_styles.get(style_id)
                if style is None:
                    raise GameError("Pick the art style the AI players paint in.")
                return ART_AI_THEME, style.id, style.name, style.prompt
        return ART_CHOICE, None, PLAYERS_CHOICE_NAME, ""

    def _styles_used(self) -> set[str]:
        return {r.art_style_id for r in self.rounds if r.art_mode in SHARED_STYLE_MODES and r.art_style_id}

    def _set_round_art(self, current: Round, art: tuple[str, str | None, str, str]) -> None:
        current.art_mode, current.art_style_id, current.art_style_name, current.art_style_prompt = art
        self.ctx.games.update_round(current.id, art_style_mode=art[0], art_style_id=art[1], art_style_name=art[2])

    def next_chooser(self) -> Player | None:
        """Who picks the next round's topic: the active contestants take turns in seat order."""
        contestants = self.contestants()
        if not contestants or len(self.rounds) >= self.options.rounds:
            return None
        return contestants[len(self.rounds) % len(contestants)]

    async def start_round(self, by: str, art_mode: str | None = ART_DEFAULT, art_style_id: str | None = None) -> None:
        """Open the next round.

        Default gameplay: ``art_mode`` is the host's choice of how AI players paint: "ai_preferred" in their
        favorite style, "ai_theme" all in the library style ``art_style_id``, anything else photorealistic pictures.
        People always pick their own.
        Style each round: the host's style counts when an AI player picks the topic; a person who picks the
        topic picks the style with it (``choose_topic``), so the round is photorealistic until then.
        """
        async with self.lock:
            self._require_host(by)
            if self.phase not in (READY, RESULTS):
                raise GameError("A round is already in progress.")
            if len(self.rounds) >= self.options.rounds:
                raise GameError("That was the last round. Crown the champion!")
            chooser = self.next_chooser()
            if chooser is None:
                raise GameError("There are no contestants left.")
            if self.options.gameplay != GAMEPLAY_STYLE_EACH_ROUND:
                art = self._choice_style(art_mode, art_style_id)
            elif chooser.is_ai:
                art = self._shared_style(art_mode, art_style_id)
            else:
                art = (ART_DEFAULT, None, "", "")
            mode, style_id, style_name, style_prompt = art
            number = len(self.rounds) + 1
            round_ = Round(
                id=new_id(),
                number=number,
                chooser_id=chooser.id,
                art_mode=mode,
                art_style_id=style_id,
                art_style_name=style_name,
                art_style_prompt=style_prompt,
            )
            self.rounds.append(round_)
            self.phase = TOPIC
            self.ctx.games.create_round(
                {
                    "id": round_.id,
                    "game_id": self.game_id,
                    "number": number,
                    "chooser_player_id": chooser.id,
                    "art_style_mode": mode,
                    "art_style_id": style_id,
                    # The AI players' own style shows with their pictures: the round was everyone's own choice.
                    "art_style_name": ART_CHOICE_NAME if mode == ART_AI_THEME else style_name,
                    "status": TOPIC,
                    "started_at": round_.started_at,
                }
            )
            self._touch(rooms=True)
            if chooser.is_ai:
                self._spawn(self._ai_topic(round_.id, chooser.id), "ai-topic")

    def _random_topic(self) -> str:
        """A topic from this game's decks that hasn't been played yet (when there is one)."""
        return self.ctx.topics.random(self.options.topic_decks, exclude=self.topic_history)

    def suggest_topic(self, player_id: str) -> str:
        current = self.current
        if self.phase != TOPIC or current is None:
            raise GameError("It is not time to pick a topic.")
        if player_id not in (current.chooser_id, self.host_id):
            raise GameError("It is someone else's turn to pick the topic.")
        return self._random_topic()

    async def choose_topic(
        self, player_id: str, topic: str, art_mode: str | None = None, art_style_id: str | None = None
    ) -> None:
        """A person locks in the round's topic, and in Style each round the art style everyone uses with it
        (required; Default gameplay ignores it). The host may do it on their behalf."""
        async with self.lock:
            current = self.current
            if self.phase != TOPIC or current is None:
                raise GameError("It is not time to pick a topic.")
            chooser = self.players.get(current.chooser_id or "")
            if player_id != current.chooser_id and not (player_id == self.host_id and chooser and chooser.is_human):
                raise GameError("It is someone else's turn to pick the topic.")
            cleaned = clean_line(topic, config.MAX_TOPIC_LENGTH)
            if not cleaned:
                raise GameError("Type a topic or tap Random topic.")
            if self.options.gameplay == GAMEPLAY_STYLE_EACH_ROUND:
                self._set_round_art(current, self._shared_style(art_mode, art_style_id))
            self._begin_drawing(cleaned)

    async def _ai_topic(self, round_id: str, player_id: str) -> None:
        player = self.players[player_id]
        player.activity = Msg("Choosing a topic")
        self._touch()
        await asyncio.sleep(random.uniform(0.8, 1.6))  # let the round intro play
        # Its own topics from every game so far, so it doesn't pick one of them again.
        own_topics = self.ctx.characters.past_topics(player.character_id) if player.character_id else []
        try:
            topic = await asyncio.to_thread(
                agents.choose_topic,
                self.ctx.providers.text(),
                self._persona(player),
                list(self.topic_history),
                own_topics,
            )
        except Exception as exc:
            log.error("AI topic failed for %s: %s", player.name, exc)
            topic = ""
        async with self.lock:
            player.activity = ""
            current = self.current
            if self.phase != TOPIC or current is None or current.id != round_id:
                self._touch()
                return
            topic = clean_line(topic, config.MAX_TOPIC_LENGTH)
            if topic and player.character_id:
                self.ctx.characters.remember_topic(player.character_id, topic, self.game_id)
            self._begin_drawing(topic or self._random_topic())

    def _begin_drawing(self, topic: str) -> None:
        current = self.current
        assert current is not None
        current.topic = topic
        self.topic_history.append(topic)
        self.phase = DRAWING
        self._drawing_since = time.time()
        for player in self.players.values():
            player.activity = ""
        if self.options.timer:
            current.deadline = time.time() + self.options.timer_minutes * SECONDS_PER_MINUTE
            self._spawn(self._writing_timer(current.id, current.deadline), "writing-timer")
        self.ctx.games.update_round(current.id, topic=topic, status=DRAWING)
        self._touch(rooms=True)
        # Each AI player's picture is framed its own way (``deal_frames``), so they don't all come out as the topic's
        # most typical picture. With People in the pictures, who is in each one already sets them apart.
        painters = [player for player in self.contestants() if player.is_ai]
        frames = deal_frames(self.frame_order, current.number, len(painters))
        if self._people_names():
            frames = [""] * len(painters)
        for player, frame in zip(painters, frames, strict=True):
            self._spawn(self._ai_draw(current.id, player.id, frame), "ai-draw")
        # The round has really started: from the second round on, the AI players talk about the last one, and now and
        # then one says a word on the new topic, or something while people write.
        self._plan_round_talk()
        if chatter.CHIME_INS and self.ai_players():
            self._spawn(self._waiting_talk(current.id), "waiting-talk")

    # ------------------------------------------------------------------ drawing
    def can_retake(self, player_id: str) -> bool:
        current = self.current
        player = self.players.get(player_id)
        if self.phase != DRAWING or current is None or player is None or not player.is_human:
            return False
        return (
            current.art_mode != ART_SURPRISE  # a second try would mean writing for a style you've now seen
            and player_id in current.submissions
            and player_id not in current.generating
            and not current.locked
            and player_id not in current.retake_used
        )

    def _people_names(self) -> list[str]:
        """Who this game's pictures can show (people references on): everyone in People, or only people with the
        tags the host picked, then the AI players in the game (``pictured_ai``)."""
        if not self.options.use_people:
            return []
        people = self.ctx.people.names(self.options.people_tags)
        return [*people, *(player.name for player in self.pictured_ai(people))]

    def pictured_ai(self, people: list[str] | None = None) -> list[Player]:
        """The AI players this game's pictures can show (people references on): each one in the game, the
        commentator too, with their portrait as their photo. One called like someone in this game's People
        (``people``: their names) stays out, since the name is that person's, and so does one without a portrait."""
        if not self.options.use_people:
            return []
        names = self.ctx.people.names(self.options.people_tags) if people is None else people
        taken = {name.lower() for name in names}
        pictured = []
        for player in self.ai_players():
            if player.name.lower() in taken or not player.avatar_rel or not self.ctx.media.exists(player.avatar_rel):
                continue
            taken.add(player.name.lower())
            pictured.append(player)
        return pictured

    def _people_notes(self, names: Iterable[str]) -> list[str]:
        """Who the people in an AI player's Humorous picture are, for its scene request ("Name: who they are"): their
        description on the People page, or an AI player's one-sentence summary (its description when it has none).
        Someone with neither isn't listed. A joke builds on them: who is married to whom, a habit."""
        pictured = {player.name: player for player in self.pictured_ai()}
        notes = []
        for name in names:
            player = pictured.get(name)
            if player is not None:
                row = self.ctx.characters.repo.get(player.character_id) if player.character_id else None
                about = (row["summary"] if row else "") or player.description
            else:
                row = self.ctx.people.repo.get_by_name(name)
                about = row["description"] if row else ""
            about = clean_line(about, config.MAX_DESCRIPTION_LENGTH)
            if about:
                notes.append(f"{name}: {about}")
        return notes

    def _max_people(self) -> int:
        """How many people one picture can have: as many as the image model in Settings takes images."""
        return self.ctx.providers.image().max_people

    def _normalize_people(self, names: Iterable[str] | None, prompt_text: str = "") -> list[str]:
        available = self._people_names()
        if not available:
            return []
        lookup = {name.lower(): name for name in available}
        selected: list[str] = []
        for name in names or []:
            match = lookup.get(str(name).strip().lower())
            if match and match not in selected:
                selected.append(match)
        for name in available:
            if prompt_text and name in prompt_text and name not in selected:
                selected.append(name)
        return selected

    def _round_art(self, current: Round, player: Player) -> ArtChoice:
        """The style a picture gets from the round's setting."""
        if current.art_mode in SHARED_STYLE_MODES:
            return ArtChoice(current.art_mode, current.art_style_id, current.art_style_name, current.art_style_prompt)
        if current.art_mode == ART_AI_PREFERRED and player.is_ai:
            return ArtChoice(ART_AI_PREFERRED, None, SIGNATURE_STYLE)
        if current.art_mode == ART_AI_THEME and player.is_ai:  # the library style the host picked for AI players
            return ArtChoice(ART_THEME, current.art_style_id, current.art_style_name, current.art_style_prompt)
        return ArtChoice(ART_DEFAULT, None, PHOTOREALISTIC)

    def _player_art(self, current: Round, player: Player, mode: str | None, style_id: str | None) -> ArtChoice:
        """In "Players' choice" and "AI/player choice" rounds people pick their own style; otherwise the
        round decides."""
        if current.art_mode not in PEOPLE_PICK_MODES or not player.is_human:
            return self._round_art(current, player)
        if mode == ART_THEME:
            style = self.ctx.art_styles.get(style_id)
            if style is None:
                raise GameError("Pick a style from the style library first.")
            return ArtChoice(ART_THEME, style.id, style.name, style.prompt)
        if mode == ART_FREE:
            return ArtChoice(ART_FREE, None, FREESTYLE)
        return ArtChoice(ART_DEFAULT, None, PHOTOREALISTIC)

    async def submit_prompt(
        self,
        player_id: str,
        prompt: str,
        people: list[str] | None,
        art_mode: str | None = None,
        art_style_id: str | None = None,
    ) -> None:
        async with self.lock:
            current = self.current
            if self.phase != DRAWING or current is None:
                raise GameError("It is not time to create pictures.")
            player = self._require_player(player_id)
            if not player.is_contestant:
                raise GameError("Only contestants create pictures.")
            if player.is_ai:
                raise GameError("AI players submit automatically.")
            if current.time_up:
                raise GameError("Time's up: this round's pictures are already in.")
            if player_id in current.generating:
                raise GameError("Your picture is still being created.")
            cleaned = clean_text(prompt, None)[: config.MAX_PROMPT_LENGTH].strip()
            if not cleaned:
                raise GameError("Describe your picture first.")
            art = self._player_art(current, player, art_mode, art_style_id)
            if player_id in current.submissions:
                if current.art_mode == ART_SURPRISE:
                    raise GameError("There are no retakes in a Style surprise round.")
                if current.locked:
                    raise GameError("Pictures are locked in: everyone has generated once.")
                if player_id in current.retake_used:
                    raise GameError("You already used your one retake this round.")
            # With people references on, every picture a person creates has someone from People in it, and no
            # more people than the image model takes images. (When time runs out, what they had picked is sent
            # as it is, even nobody: see _time_up.)
            selected = self._normalize_people(people)
            if self._people_names() and not selected:
                raise GameError("Pick at least one person to put in your picture.")
            if len(selected) > self._max_people():
                raise GameError(too_many_people(self._max_people()))
            self._send_prompt(current, player, cleaned, people, art)
            self._touch()

    def _send_prompt(
        self, current: Round, player: Player, prompt: str, people: Iterable[str] | None, art: ArtChoice
    ) -> None:
        """Start painting a person's description: they pressed Create picture, or time ran out (then the
        first people they picked are in it, as many as the image model takes)."""
        selected = self._normalize_people(people)[: self._max_people()]
        previous = current.submissions.pop(player.id, None)
        if previous is not None:
            current.retake_used.add(player.id)
        if player.id not in current.first_clicked:
            current.first_clicked.add(player.id)
            humans = {p.id for p in self.human_contestants()}
            if humans and humans <= current.first_clicked:
                current.locked = True
        current.errors.pop(player.id, None)
        current.drafts.pop(player.id, None)
        current.generating[player.id] = {"prompt": prompt, "people": selected, "art": art, "since": time.time()}
        self._spawn(self._human_draw(current.id, player.id, prompt, selected, previous, art), "human-draw")

    async def save_draft(
        self,
        player_id: str,
        prompt: str,
        people: list[str] | None,
        art_mode: str | None = None,
        art_style_id: str | None = None,
    ) -> None:
        """With a time limit, a person's phone keeps what they have written so far here, so it can be sent
        for them when time runs out, even if the phone is asleep by then. Nobody else ever sees it."""
        async with self.lock:
            current = self.current
            if self.phase != DRAWING or current is None or current.deadline is None or current.time_up:
                return
            player = self._require_player(player_id)
            if not (player.is_human and player.is_contestant):
                return
            current.drafts[player.id] = {
                "prompt": clean_text(prompt, None)[: config.MAX_PROMPT_LENGTH],
                "people": [str(name) for name in people or []][:20],
                "artMode": art_mode,
                "artStyleId": art_style_id,
            }

    async def _writing_timer(self, round_id: str, deadline: float) -> None:
        await asyncio.sleep(max(0.0, deadline - time.time()) + TIMER_GRACE_SECONDS)
        async with self.lock:
            current = self.current
            if self.phase != DRAWING or current is None or current.id != round_id or current.time_up:
                return
            self._time_up(current)
            self._touch()

    def _time_up(self, current: Round) -> None:
        """The time limit ran out: send what everyone still writing has typed. An empty box sends the
        topic itself, with a nudge. From now on nobody starts a picture, and one that fails is skipped."""
        current.time_up = True
        for player in self.human_contestants():
            if player.id in current.submissions or player.id in current.generating or player.id in current.skipped:
                continue
            draft = current.drafts.get(player.id) or {}
            prompt = clean_text(draft.get("prompt"), None)[: config.MAX_PROMPT_LENGTH].strip() or topic_prompt(current.topic)
            try:
                art = self._player_art(current, player, draft.get("artMode"), draft.get("artStyleId"))
            except GameError:  # the style they had picked is gone from the library
                art = self._round_art(current, player)
            current.auto_sent.add(player.id)
            self._send_prompt(current, player, prompt, draft.get("people"), art)
        self._maybe_start_voting()

    async def _human_draw(
        self,
        round_id: str,
        player_id: str,
        prompt: str,
        people: list[str],
        previous: Submission | None,
        art: ArtChoice,
    ) -> None:
        player = self.players[player_id]
        rel, error = await self._render(round_id, player, prompt, people, art)
        async with self.lock:
            current = self.current
            stale = self.phase != DRAWING or current is None or current.id != round_id
            if stale:
                if rel:
                    self.ctx.media.delete(rel)
                if current is not None and current.id == round_id:
                    current.generating.pop(player_id, None)
                self._touch()
                return
            current.generating.pop(player_id, None)
            if rel:
                self._store_submission(current, player, prompt, rel, people=people, art=art)
                if previous is not None:
                    self.ctx.media.delete(previous.image_rel)
                    self._drop_music(previous)  # the retake gets music of its own
            else:
                current.errors[player_id] = error
                if previous is not None and player_id not in current.submissions:
                    current.submissions[player_id] = previous
                    current.retake_used.discard(player_id)
                elif current.time_up and player_id not in current.submissions:
                    current.skipped.add(player_id)  # time ran out: the round goes on without this picture
            # A failed retake keeps the earlier picture, so the round may be complete either way.
            self._maybe_start_voting()
            self._touch()

    def _store_submission(
        self,
        current: Round,
        player: Player,
        prompt: str,
        rel: str,
        *,
        why: str = "",
        people: list[str] | None = None,
        art: ArtChoice | None = None,
    ) -> Submission:
        art = art or self._round_art(current, player)
        submission = Submission(
            id=new_id(), player_id=player.id, prompt=prompt, image_rel=rel, why=why,
            people=list(people or []), art=art,
        )
        current.submissions[player.id] = submission
        current.errors.pop(player.id, None)
        self.ctx.games.upsert_submission(
            {
                "id": submission.id,
                "round_id": current.id,
                "player_id": player.id,
                "prompt": prompt,
                "why": why,
                "people_refs": submission.people,
                "art_style_id": art.style_id,
                "art_style_name": art.name,
                "image_path": rel,
                "sort_key": 0,
                # A retake takes the earlier picture's place in the database: its music goes too.
                "music_status": None,
                "music_path": None,
                "music_error": None,
                "music_idea": None,
                "created_at": submission.created_at,
            }
        )
        if self.options.music:
            self._start_music(current, submission)
        return submission

    async def _ai_draw(self, round_id: str, player_id: str, frame: str = "") -> None:
        """An AI player writes a scene and it's painted. An answer that isn't a valid scene, or a scene that
        isn't painted (a safety filter, say), gets a second try (``SCENE_ATTEMPTS``). After that the simple
        fallback scene is painted, and the player is skipped if even that fails. With people references on,
        the game picks who is in the picture first (``draw_cast``: one to three people, at random), and every
        try, the simple scene too, is about them. ``frame``: how the game framed its picture this round
        (``deal_frames``), the same for every try, as is how the character's own world shows in it (``draw_lens``:
        drawn for this picture)."""
        player = self.players[player_id]
        round_ = self.current
        if round_ is None or round_.id != round_id:
            return
        topic = round_.topic or ""
        people = draw_cast(self._people_names(), self._max_people())
        # Humorous pictures (the lobby's AI players) say who the people in them are, and bring the character's own world
        # in their own way (prompts.ROAST_RULES, prompts.COMEDY_RULES), so no lens is drawn: its rules would keep a
        # character from laughing at itself when the game picked it for its own picture.
        mood = self.options.ai_pictures
        humorous = mood == AI_PICTURES_HUMOROUS
        lens = "" if humorous else draw_lens()
        notes = self._people_notes(people) if humorous else []
        log.debug(
            "%s's picture for round %s: %s%s, frame %s",
            player.name, round_.number, mood, f", lens {lens}" if lens else "", frame or "none",
        )
        art = self._round_art(round_, player)
        scene: dict[str, Any] = agents.fallback_scene(player.name, topic, people)  # until the AI writes its own
        rel: str | None = None
        error = ""
        unpainted: list[str] = []  # listed with its earlier prompts, so the next try is a different scene
        for attempt in range(1, SCENE_ATTEMPTS + 1):
            if not self._still_drawing(round_id):
                break
            player.activity = Msg("Imagining a picture")
            self._touch()
            try:
                scene = await asyncio.to_thread(
                    agents.write_scene,
                    self.ctx.providers.text(),
                    self._persona(player),
                    topic,
                    [*self.prompt_history[player_id], *unpainted],
                    people,
                    frame,
                    lens,
                    mood,
                    notes,
                )
            except Exception as exc:
                log.warning("AI scene failed for %s (try %s of %s): %s", player.name, attempt, SCENE_ATTEMPTS, exc)
                if attempt < SCENE_ATTEMPTS and isinstance(exc, TransientProviderError):
                    await asyncio.sleep(min(exc.retry_after or SCENE_RETRY_DELAY_SECONDS, MAX_RETRY_DELAY_SECONDS))
                continue
            if not self._still_drawing(round_id):
                break
            rel, error = await self._ai_paint(round_, player, scene["prompt"], people, art)
            if rel:
                break
            log.warning("AI picture failed for %s (try %s of %s): %s", player.name, attempt, SCENE_ATTEMPTS, error)
            unpainted.append(scene["prompt"])
        if not rel and self._still_drawing(round_id):
            log.warning("Painting a simpler scene for %s", player.name)
            # About the people the game picked for it. The AI's own explanation stays, when it wrote one: it's what the
            # character had in mind.
            scene = {**scene, "prompt": agents.fallback_scene(player.name, topic, people)["prompt"]}
            rel, error = await self._ai_paint(round_, player, scene["prompt"], people, art)
        async with self.lock:
            player.activity = ""
            round_.painting.discard(player_id)
            current = self.current
            if self.phase != DRAWING or current is None or current.id != round_id:
                if rel:
                    self.ctx.media.delete(rel)
                self._touch()
                return
            if rel:
                self._store_submission(
                    current, player, scene["prompt"], rel, why=scene["why"], people=people, art=art,
                )
                history = self.prompt_history[player_id]
                # Its next scene requests list it so it paints something else: its start says what it was.
                history.append(clean_text(scene["prompt"], 800))
                del history[:-12]
            else:
                current.errors[player_id] = error
                current.skipped.add(player_id)
            self._maybe_start_voting()
            self._touch()

    def _still_drawing(self, round_id: str) -> bool:
        """Whether this round still takes pictures: it's the current round, and voting hasn't started."""
        current = self.current
        return self.phase == DRAWING and current is not None and current.id == round_id

    async def _ai_paint(
        self, round_: Round, player: Player, prompt: str, people: list[str], art: ArtChoice
    ) -> tuple[str | None, str]:
        """Paint one of an AI player's scenes. Meanwhile their segment of the progress strip moves, like a
        person's; it moves back if the picture fails and they try again."""
        player.activity = Msg("Painting")
        round_.painting.add(player.id)
        self._touch()
        rel, error = await self._render(round_.id, player, prompt, people, art)
        if not rel:
            round_.painting.discard(player.id)
        return rel, error

    def _style_instruction(self, player: Player, art: ArtChoice) -> str:
        """The system instruction for a picture outside the style library. A library style (or a Style
        surprise) goes in the prompt itself instead: see ``_picture_request``."""
        if art.mode == ART_DEFAULT:
            return prompts.DEFAULT_ART_STYLE_SYSTEM_INSTRUCTION
        if art.mode == ART_AI_PREFERRED and player.is_ai:
            art_style = clean_text(player.art_style, 1200)
            return prompts.ai_preferred_art_style_instruction(art_style) if art_style else ""
        return ""  # freestyle: the player described the look in the prompt

    def _library_style(self, art: ArtChoice) -> tuple[str, ArtStyle | None]:
        """A library style's instructions and the style itself. The instructions were copied into the round
        or the picture when the style was chosen, so a custom style deleted mid-round still paints."""
        return library_style(self.ctx.art_styles, art)

    def _picture_request(
        self, player: Player, prompt: str, people: list[str], art: ArtChoice, limit: int
    ) -> PictureRequest:
        """Everything the image model gets for one picture (see ``game.pictures``, shared with the Lounge).
        ``limit`` is how many images the model takes."""
        instruction = "" if self._library_style(art)[0] else self._style_instruction(player, art)
        return picture_request(self.ctx.art_styles, GamePeople(self), prompt, people, art, limit, instruction)

    async def _render(
        self, round_id: str, player: Player, prompt: str, people: list[str], art: ArtChoice
    ) -> tuple[str | None, str]:
        """Generate one picture. Returns ``(media_rel, "")`` or ``(None, error_message)``."""
        current = self.current
        if current is None or current.id != round_id:
            return None, Msg("The round moved on.")
        provider = self.ctx.providers.image()
        request = self._picture_request(player, prompt, people, art, provider.max_references)
        user_tag = hashlib.sha256(f"{self.ctx.settings.instance_secret}:{player.id}".encode()).hexdigest()

        async def rewritten() -> PictureRequest:
            """The request again, from AI's rewrite of a description the safety filter refused for its words."""
            description = await asyncio.to_thread(agents.safer_description, self.ctx.providers.text(), prompt)
            return self._picture_request(player, description, people, art, provider.max_references)

        try:
            data = await paint(provider, request, user_tag=user_tag, who=player.name, rewrite=rewritten)
            self.ctx.providers.note(provider.id)  # the key works (again): the host's warning goes with the next view
            rel = await asyncio.to_thread(self.ctx.media.save_picture, data, self._media_folder(), f"r{current.number}-")
            return rel, ""
        except ProviderNotConfigured as exc:
            return None, str(exc)
        except ProviderError as exc:  # transient errors too, once the tries are used up
            error: Exception = exc
            self.ctx.providers.note(provider.id, exc)  # the key, the payment…: the host sees it and its fix
        except Exception as exc:  # never let one picture crash the round
            log.exception("Unexpected picture error for %s", player.name)
            error = exc
        message = str(error)
        log.error("Picture failed for %s: %s", player.name, message)
        blocked = isinstance(error, ContentBlocked) or is_safety_error(message)
        if art.mode == ART_SURPRISE and not blocked and not getattr(error, "problem", ""):
            return None, Msg("The picture could not be created. Try again.")  # the provider's words might give the style away
        return None, failure_message(error, provider.id)

    def _waiting_on(self) -> list[Player]:
        current = self.current
        if current is None:
            return []
        return [
            p for p in self.contestants()
            if p.id not in current.submissions and p.id not in current.skipped
        ]

    def _maybe_start_voting(self) -> None:
        current = self.current
        if self.phase != DRAWING or current is None:
            return
        if current.generating:
            pending = [pid for pid in current.generating if pid not in current.submissions]
            if pending:
                return
        if self._waiting_on():
            return
        if any(self.music_holds(submission) for submission in current.submissions.values()):
            return  # a picture is done once its music is in too
        self._start_voting()

    async def force_voting(self, by: str) -> None:
        async with self.lock:
            self._require_host(by)
            current = self.current
            if self.phase != DRAWING or current is None:
                raise GameError("Voting can only be started while pictures are being created.")
            if not current.submissions:
                raise GameError("No pictures are ready yet.")
            for player in self._waiting_on():
                current.skipped.add(player.id)
                current.generating.pop(player.id, None)
            self._start_voting()
            self._touch()

    def _start_voting(self) -> None:
        current = self.current
        assert current is not None
        submissions = list(current.submissions.values())
        order = list(range(1, len(submissions) + 1))
        random.shuffle(order)
        for submission, key in zip(submissions, order, strict=True):
            submission.sort_key = key
            self.ctx.games.update_submission(submission.id, sort_key=key)
        current.generating.clear()
        self.phase = VOTING
        self.ctx.games.update_round(current.id, status=VOTING)
        self._touch(rooms=True)
        if not submissions:
            self._finish_round()
            return
        for player in self.contestants():
            if player.is_ai and self._eligible(current, player):
                self._spawn(self._ai_vote(current.id, player.id), "ai-vote")
        for observer in self.observers():
            current.commenting.add(observer.id)
            self._spawn(self._ai_observe(current.id, observer.id), "ai-observe")
        self._maybe_finish_voting()

    # ------------------------------------------------------------------- voting
    @staticmethod
    def _judged_style(round_: Round) -> str:
        """The shared style AI judges are told about (none when people pick their own). A Style surprise
        says so: judges vote once every picture is painted, when everyone has seen it."""
        if round_.art_mode == ART_SURPRISE:
            return f"{round_.art_style_name} ({SURPRISE_EXPLAINED})"
        return round_.art_style_name if round_.art_mode in SHARED_STYLE_MODES else ""

    def _style_context(self, round_: Round) -> str:
        """What a Style each round round's style was, for the AI players' chat ("" when people pick their own)."""
        if round_.art_mode == ART_SURPRISE:
            if not round_.finished_at and self.phase in (TOPIC, DRAWING):
                return f"a Style surprise: {SURPRISE_RULES}. Nobody knows it yet."
            return f"{round_.art_style_name}, which was {SURPRISE_EXPLAINED}"
        if round_.art_mode == ART_THEME:
            return f"{round_.art_style_name}, picked for every picture"
        if round_.art_mode == ART_DEFAULT and self.options.gameplay == GAMEPLAY_STYLE_EACH_ROUND:
            return "photorealistic, picked for every picture"
        return ""

    @staticmethod
    def _eligible(current: Round, player: Player) -> list[Submission]:
        return [s for s in current.submissions.values() if s.player_id != player.id]

    def voters(self) -> list[Player]:
        current = self.current
        if current is None:
            return []
        return [p for p in self.contestants() if self._eligible(current, p)]

    async def vote(self, player_id: str, submission_id: str) -> None:
        async with self.lock:
            current = self.current
            if self.phase != VOTING or current is None:
                raise GameError("Voting is closed.")
            player = self._require_player(player_id)
            if not player.is_contestant:
                raise GameError("Only contestants vote.")
            if player_id in current.votes:
                raise GameError("You already voted this round.")
            submission = current.submission_by_id(submission_id)
            if submission is None:
                raise GameError("That picture is not in this round.")
            if submission.player_id == player_id:
                raise GameError("You can't vote for your own picture.")
            self._record_vote(current, player, submission)
            self._touch()

    def _record_vote(
        self, current: Round, player: Player, submission: Submission, feedback: str = "", thought: str = "",
        speech: str = "",
    ) -> None:
        vote = Vote(
            id=new_id(), voter_id=player.id, submission_id=submission.id, feedback=feedback, thought=thought,
            speech=speech,
        )
        current.votes[player.id] = vote
        self.ctx.games.add_vote(
            {
                "id": vote.id,
                "round_id": current.id,
                "voter_player_id": player.id,
                "submission_id": submission.id,
                "feedback": feedback,
                "thought_process": thought,
                "created_at": vote.created_at,
            }
        )
        if player.is_ai and feedback:
            history = self.vote_history[player.id]
            history.append(feedback)
            del history[:-12]
        self._maybe_finish_voting()

    def _maybe_finish_voting(self) -> None:
        current = self.current
        if self.phase != VOTING or current is None:
            return
        if all(p.id in current.votes for p in self.voters()):
            self._finish_round()

    def _judge_inputs(self, submissions: list[Submission]) -> list[tuple[str, ImageInput]]:
        entries = []
        for submission in submissions:
            display = self.ctx.media.variant_rel(submission.image_rel, "display")
            rel = display if self.ctx.media.exists(display) else submission.image_rel
            # Its description goes with it, for a custom AI that can't see pictures: the judge reads that instead.
            entries.append((submission.id, ImageInput.from_path(self.ctx.media.path(rel), submission.prompt)))
        return entries

    async def _ai_vote(self, round_id: str, player_id: str) -> None:
        await asyncio.sleep(random.uniform(0.5, 2.0))
        player = self.players[player_id]
        current = self.current
        if self.phase != VOTING or current is None or current.id != round_id or player_id in current.votes:
            return
        eligible = self._eligible(current, player)
        if not eligible:
            return
        player.activity = Msg("Studying the pictures")
        self._touch()
        try:
            entries = await asyncio.to_thread(self._judge_inputs, eligible)
            result = await asyncio.to_thread(
                agents.judge,
                self.ctx.providers.text(),
                self._persona(player),
                current.topic or "",
                entries,
                self.vote_history[player_id][-5:],
                self._judged_style(current),
                feedback=self._feedback_brief(CHAT_VOTE),
            )
            chosen = {s.id: s for s in eligible}[result["submission_id"]]  # always one on its ballot (agents.judge)
        except Exception as exc:
            log.error("AI vote failed for %s: %s", player.name, exc)
            # A picture at random, with a comment about none in particular: never the judge's words about another.
            chosen = random.choice(eligible)
            result = {"feedback": agents.fallback_vote_feedback(player.name), "thought_process": ""}
        feedback = result["feedback"] or f"{player.name} chose the image that best matched the topic with the strongest visual idea."
        speech = result.get("speech", "") if result["feedback"] else ""
        async with self.lock:
            player.activity = ""
            current = self.current
            if self.phase != VOTING or current is None or current.id != round_id or player_id in current.votes:
                self._touch()
                return
            self._record_vote(current, player, chosen, feedback, result.get("thought_process", ""), speech)
            self._touch()

    async def _ai_observe(self, round_id: str, observer_id: str) -> None:
        await asyncio.sleep(random.uniform(0.5, 2.0))
        observer = self.players[observer_id]
        round_ = next((r for r in self.rounds if r.id == round_id), None)
        if round_ is None:
            return
        submissions = list(round_.submissions.values())
        if not submissions:
            round_.commenting.discard(observer_id)
            return
        observer.activity = Msg("Writing commentary")
        self._touch()
        try:
            entries = await asyncio.to_thread(self._judge_inputs, submissions)
            result = await asyncio.to_thread(
                agents.judge,
                self.ctx.providers.text(),
                self._persona(observer),
                round_.topic or "",
                entries,
                self.observer_history[observer_id][-5:],
                self._judged_style(round_),
                True,
                feedback=self._feedback_brief(CHAT_COMMENT),
            )
            chosen = {s.id: s for s in submissions}[result["submission_id"]]  # always one on its ballot (agents.judge)
        except Exception as exc:
            log.error("Observer commentary failed for %s: %s", observer.name, exc)
            # A picture at random, with a comment about none in particular: never the judge's words about another.
            chosen = random.choice(submissions)
            result = {"feedback": agents.fallback_observer_feedback(observer.name)}
        feedback = result["feedback"] or agents.fallback_observer_feedback(observer.name)
        speech = result.get("speech", "") if result["feedback"] else ""
        async with self.lock:
            observer.activity = ""
            comment = Comment(
                id=new_id(), observer_id=observer_id, submission_id=chosen.id, feedback=feedback, speech=speech
            )
            round_.comments[observer_id] = comment
            round_.commenting.discard(observer_id)
            history = self.observer_history[observer_id]
            history.append(feedback)
            del history[:-12]
            self.ctx.games.upsert_observer_comment(
                {
                    "id": comment.id,
                    "round_id": round_.id,
                    "observer_player_id": observer_id,
                    "submission_id": chosen.id,
                    "feedback": feedback,
                    "created_at": comment.created_at,
                }
            )
            if round_.finished_at and self.phase != CLOSED:  # the results are out already: it's said after the votes
                self._post_opinion(round_, observer, chosen.id, feedback, CHAT_COMMENT, speech, self._next_reveal())
            self._touch()

    async def close_voting(self, by: str) -> None:
        async with self.lock:
            self._require_host(by)
            if self.phase != VOTING:
                raise GameError("Voting is not open.")
            self._finish_round()
            self._touch()

    # ----------------------------------------------------- Play all with music
    # With music on, the host's Play all with music shows the ballot full screen on every player's device at once, one
    # picture after another, each with its music, and back to the ballot after the last one, to vote. Only the host's
    # device plays the music (one of the host's pages: the one that pressed a control last, ``conductor``), so the room
    # hears it once. That page says when a picture's music has ended (``next``), and when the host pauses it, plays it
    # again, steps to another picture or stops the show; everyone's screen follows. Anyone may still open a picture
    # by themselves outside the show, and hear its music on their own device.
    @staticmethod
    def ballot(current: Round) -> list[Submission]:
        """The round's pictures in the order the ballot shows them."""
        return sorted(current.submissions.values(), key=lambda submission: submission.sort_key)

    async def playback(
        self,
        by: str,
        op: str,
        page: str = "",
        playback_id: str = "",
        index: int | None = None,
        elapsed: float | None = None,
        duration: float | None = None,
    ) -> None:
        """One of the host's pages runs the show (``op``): ``start`` it, ``go`` to another picture, ``next`` once the
        music of the picture on screen (``index``) ended, ``pause`` it or ``play`` it (again, or its music started:
        how far it is, ``elapsed``, and how long, ``duration``), or ``stop`` it. The page (``page``) plays the music from
        then on. Requests for a show that's over, or for a picture that isn't on any more, change nothing."""
        async with self.lock:
            self._require_host(by)
            current = self.current
            if op not in PLAYBACK_OPS:
                raise GameError("Something went wrong.")
            if op == "start":
                self._start_playback(current, page)
                self._touch()
                return
            playback = current.playback if current is not None and self.phase == VOTING else None
            if playback is None or playback["id"] != playback_id:
                return  # that show is over
            now = time.time()
            elapsed = min(max(float(elapsed or 0.0), 0.0), 3600.0)
            if op == "stop":
                current.playback = None
            elif op == "next":  # the music of the picture on screen ended
                if index != playback["index"]:
                    return
                if index >= playback["count"] - 1:
                    current.playback = None  # that was every picture: now everyone votes
                else:
                    self._playback_at(playback, index + 1, now)
            elif op == "go":
                if not isinstance(index, int) or not 0 <= index < playback["count"]:
                    return
                self._playback_at(playback, index, now)
            else:  # paused, or playing (again) from where it is
                if index != playback["index"]:
                    return
                length = _seconds(duration) or playback["duration"]
                playback.update(paused=op == "pause", elapsed=elapsed, since=now, duration=length)
            if current.playback is not None:
                playback["conductor"] = page or playback["conductor"]  # this page plays the music now
            self._touch()

    def _start_playback(self, current: Round | None, page: str) -> None:
        if self.phase != VOTING or current is None:
            raise GameError("Voting is closed.")
        if not self.options.music:
            raise GameError("This game has no music.")
        if self.music_pending(current):
            raise GameError("The music is still being composed. Play all with music works once it's in.")
        pictures = self.ballot(current)
        if not any((submission.music or {}).get("status") == "ready" for submission in pictures):
            raise GameError("None of these pictures has music.")
        playback_id = new_id()
        current.playback = {
            "id": playback_id, "count": len(pictures), "conductor": page, "host": self.host_id,
            "index": 0, "paused": False, "elapsed": 0.0, "since": time.time(), "duration": None,
        }
        self._spawn(self._watch_playback(playback_id), "playback")

    @staticmethod
    def _playback_at(playback: dict[str, Any], index: int, now: float) -> None:
        playback.update(index=index, paused=False, elapsed=0.0, since=now, duration=None)

    def _playback_stalled(self, current: Round, playback: dict[str, Any], now: float) -> bool:
        """Whether the host's device stopped running the show: the picture on screen overstayed its music, or the
        show is paused and the host's device is gone (or someone else is the host now)."""
        host = self.host
        if host is None or host.id != playback["host"] or host.left:
            return True
        if playback["paused"]:
            return host.connections == 0 and now - (host.disconnected_at or now) >= PLAYBACK_AWAY_SECONDS
        length = playback["duration"]
        if not length:
            pictures = self.ballot(current)
            on = pictures[playback["index"]] if playback["index"] < len(pictures) else None
            ready = on is not None and (on.music or {}).get("status") == "ready"
            length = float(self.ctx.providers.music_seconds()) if ready else PLAYBACK_QUIET_SECONDS
        return now - playback["since"] > max(0.0, length - playback["elapsed"]) + PLAYBACK_GRACE_SECONDS

    async def _watch_playback(self, playback_id: str) -> None:
        while True:
            await asyncio.sleep(PLAYBACK_CHECK_SECONDS)
            async with self.lock:
                current = self.current
                playback = current.playback if current is not None and self.phase == VOTING else None
                if playback is None or playback["id"] != playback_id:
                    return
                if self._playback_stalled(current, playback, time.time()):
                    log.warning("Play all with music stopped in room %s: the host's device stopped playing it", self.code)
                    current.playback = None
                    self._touch()
                    return

    # ------------------------------------------------------------------ results
    def _finish_round(self) -> None:
        current = self.current
        assert current is not None
        counts = current.tally()
        top = max(counts.values(), default=0)
        winners = []
        for submission in current.submissions.values():
            votes = counts.get(submission.id, 0)
            player = self.players.get(submission.player_id)
            if player is None:
                continue
            player.votes_received += votes
            if top > 0 and votes == top:
                winners.append(player.id)
                player.score += 1
            self.ctx.games.update_player(player.id, score=player.score, votes_received=player.votes_received)
        current.winners = winners
        current.finished_at = now_iso()
        current.playback = None  # Play all with music ends with the vote
        self.phase = RESULTS
        self.ctx.games.update_round(current.id, status=RESULTS, winner_player_ids=winners, finished_at=current.finished_at)
        for player in self.players.values():
            if player.is_contestant:
                player.activity = ""
        self._post_round_opinions(current)
        self._plan_results_talk(current)
        if self.options.videos and winners:
            self._start_video(current, self._winning_picture(current))
        self._touch(rooms=True)

    def _post_round_opinions(self, current: Round) -> None:
        """AI votes and commentators' picks go to the chat once the results are in, never during voting:
        "Mira voted for #2" would hint at who made which picture, since nobody votes for their own. They're saved
        at once, and show one after another once the winner's reveal has played (``reveal_at``)."""
        at = max(time.time() + chatter.results_delay(), self._reveal_until)
        for vote in current.votes.values():
            voter = self.players.get(vote.voter_id)
            if voter is not None and voter.is_ai and vote.feedback:
                self._post_opinion(current, voter, vote.submission_id, vote.feedback, CHAT_VOTE, vote.speech, at)
                at += chatter.reveal_gap()
        for comment in current.comments.values():
            observer = self.players.get(comment.observer_id)
            if observer is not None and comment.feedback:
                self._post_opinion(
                    current, observer, comment.submission_id, comment.feedback, CHAT_COMMENT, comment.speech, at
                )
                at += chatter.reveal_gap()
        self._reveal_until = at

    def _post_opinion(
        self,
        round_: Round,
        speaker: Player,
        submission_id: str | None,
        text: str,
        kind: str,
        speech: str = "",
        reveal_at: float = 0.0,
    ) -> None:
        submission = round_.submission_by_id(submission_id or "")
        author = self.players.get(submission.player_id) if submission else None
        headline = opinion_headline(kind, author.name if author else None)
        self._add_chat(
            speaker, text, kind=kind, headline=headline, submission_id=submission.id if submission else None,
            round_number=round_.number, speech=speech, reveal_at=reveal_at,
        )

    # -------------------------------------------------------------------- music
    # With music on, every picture gets a soundtrack as soon as it's painted: AI plans it from the picture itself and
    # its description (``agents.write_music``: its mood, its sound, and at most soft wordless voices in one part) and
    # the music model composes it. A picture counts as done once its music is in too, or couldn't be made
    # (``music_holds``): the vote starts with every picture's music, so Play all with music works from its first
    # moment. The music has no words, and its plan never learns who made the picture; when the vote starts before all
    # of it is in (the host started it, or a piece took longer than ``MUSIC_WAIT_SECONDS``), the ballot gets the
    # round's music only once all of it is in (``music_pending``), so the moment a piece is ready can't say whose
    # picture it is. A retake gets music of its own. The music still being composed when the room closes goes on, and
    # the Gallery gets it.
    def _start_music(self, round_: Round, submission: Submission) -> None:
        submission.music = {"status": "composing", "since": time.time()}
        self.ctx.games.update_submission(submission.id, music_status="composing")
        task = self._spawn(self._make_music(round_, submission), "music", lasting=True)
        self._music_tasks[submission.id] = task
        task.add_done_callback(lambda done: self._forget_music_task(submission.id, done))
        self._spawn(self._music_wait(round_.id), "music-wait")

    async def _music_wait(self, round_id: str) -> None:
        """Once a picture's music has taken ``MUSIC_WAIT_SECONDS``, the vote stops waiting for it."""
        await asyncio.sleep(MUSIC_WAIT_SECONDS + 0.05)
        async with self.lock:
            current = self.current
            if self.phase == DRAWING and current is not None and current.id == round_id:
                self._maybe_start_voting()
                self._touch()

    def music_holds(self, submission: Submission) -> bool:
        """Whether the vote waits for this picture's music: it's still being composed, for less than
        ``MUSIC_WAIT_SECONDS``."""
        music = submission.music or {}
        return music.get("status") == "composing" and time.time() - music.get("since", 0.0) < MUSIC_WAIT_SECONDS

    def _forget_music_task(self, submission_id: str, task: asyncio.Task) -> None:
        if self._music_tasks.get(submission_id) is task:
            del self._music_tasks[submission_id]

    def _drop_music(self, submission: Submission) -> None:
        """A picture that's gone (a retake took its place): its music goes with it, made or still being composed."""
        task = self._music_tasks.pop(submission.id, None)
        if task is not None:
            task.cancel()
        music, submission.music = submission.music, None
        if music and music.get("rel"):
            self.ctx.media.delete(music["rel"])

    def music_pending(self, round_: Round) -> bool:
        """Whether some of the round's music is still being composed."""
        return any((s.music or {}).get("status") == "composing" for s in round_.submissions.values())

    def _picture_style(self, submission: Submission) -> str:
        """The picture's art style as the plans of its music and video see it: a library style's (English) name,
        photorealistic, or an AI player's own favorite style. Nothing for a picture in its maker's own words: they
        describe the look."""
        art = submission.art
        if art.mode == ART_DEFAULT:
            return "Photorealistic"
        if art.mode in SHARED_STYLE_MODES:  # a library style, the round's or the player's own pick
            return str.__str__(art.name) if art.name else ""
        player = self.players.get(submission.player_id)
        if art.mode == ART_AI_PREFERRED and player is not None and player.is_ai:
            return clean_line(player.art_style, 200)
        return ""

    def _picture_input(self, submission: Submission) -> ImageInput | None:
        """The picture as the plans of its music and video look at it, and the video model gets it: its display copy,
        as AI judges get it (1600 px, plenty for a video), else the original."""
        display = self.ctx.media.variant_rel(submission.image_rel, "display")
        rel = display if self.ctx.media.exists(display) else submission.image_rel
        try:
            return ImageInput.from_path(self.ctx.media.path(rel), submission.prompt)
        except OSError as exc:  # the music's plan is made from the description alone then
            log.warning("Can't read the picture %s: %s", rel, exc)
            return None

    async def _make_music(self, round_: Round, submission: Submission) -> None:
        music = submission.music
        seconds = self.ctx.providers.music_seconds()
        picture = await asyncio.to_thread(self._picture_input, submission)
        rel = ""
        for attempt in range(1, MUSIC_ATTEMPTS + 1):
            try:
                idea = await asyncio.to_thread(
                    agents.write_music,
                    self.ctx.providers.text(),
                    round_.topic or "",
                    submission.prompt,
                    self._picture_style(submission),
                    submission.people,
                    self.options.ai_language,
                    seconds,
                    picture,
                )
                provider = self.ctx.providers.music()
                async with self.ctx.providers.audio.turn(MUSIC):  # one ElevenLabs account makes a few things at once
                    data = await asyncio.to_thread(provider.compose, idea, seconds)
                rel = self.ctx.media.new_rel(
                    self._media_folder(), audio_suffix(data, provider.audio_suffix), prefix=f"r{round_.number}-music-"
                )
                await asyncio.to_thread(self.ctx.media.write_bytes, rel, data)
                break
            except Exception as exc:
                # No key, or an account that can't make music, fails the same way every time.
                if attempt < MUSIC_ATTEMPTS and not isinstance(exc, ProviderNotConfigured):
                    log.warning("Music for %s's picture failed (try %s), trying again: %s",
                                self._player_name(submission), attempt, exc)
                    wait = exc.retry_after if isinstance(exc, TransientProviderError) and exc.retry_after else None
                    await asyncio.sleep(min(wait or MUSIC_RETRY_DELAY_SECONDS, MAX_RETRY_DELAY_SECONDS))
                    continue
                log.error("Music for %s's picture failed: %s", self._player_name(submission), exc)
                async with self.lock:
                    if submission.music is music:
                        message = music_failure(exc, self.ctx.providers.custom_on())
                        music.update(status="failed", error=message)
                        self.ctx.games.update_submission(
                            submission.id, music_status="failed", music_error=str.__str__(message)[:500]
                        )
                        self._maybe_start_voting()  # the picture is done without music
                        self._touch()
                return
        async with self.lock:
            # A retake took the picture's place meanwhile, or the game left the Gallery once it was over.
            gone = self.phase == CLOSED and self.ctx.games.game_picture(self.game_id, submission.id) is None
            if submission.music is not music or gone:
                self.ctx.media.delete(rel)
                return
            plan = idea.as_dict()
            music.update(status="ready", rel=rel, title=idea.title, tone=idea.tone, vocals=idea.vocals, feel=music_feel(plan))
            self.ctx.games.update_submission(
                submission.id, music_status="ready", music_path=rel, music_idea=dumps(plan)
            )
            self._maybe_start_voting()  # the picture is done
            self._touch()

    def _player_name(self, submission: Submission) -> str:
        player = self.players.get(submission.player_id)
        return player.name if player else "someone"

    # ------------------------------------------------------------ winner video
    # With winner videos on, a winning picture of each round (a random one in a tie) becomes a short video. AI plans
    # it first (``game.videos``: where the picture sits in a short story, and the prompt), and the video model gets
    # the picture and the photos of the people in it, so they look like themselves. It takes minutes, so the game
    # goes on meanwhile, and the chat says when it's ready, or that it couldn't be made. Only the crowning waits for
    # it: once the champion is crowned, the host may close the room or start a rematch, and either would take an
    # unfinished video with it.
    @staticmethod
    def _winning_picture(current: Round) -> Submission:
        return random.choice([s for s in current.submissions.values() if s.player_id in current.winners])

    def _start_video(self, current: Round, submission: Submission) -> None:
        current.video = {
            "status": "generating", "submissionId": submission.id, "playerId": submission.player_id, "since": time.time(),
        }
        self.ctx.games.update_round(current.id, video_status="generating", video_submission_id=submission.id)
        self._spawn(self._make_video(current.id, submission), "video", lasting=True)
        self._spawn(self._video_wait(), "video-wait")

    async def _video_wait(self) -> None:
        """Once a highlight video has taken ``VIDEO_WAIT_SECONDS``, the crowning stops waiting for it."""
        await asyncio.sleep(VIDEO_WAIT_SECONDS + 0.05)
        async with self.lock:
            self._touch()

    def videos_in_progress(self) -> list[int]:
        """The rounds whose highlight video is still being made, by number."""
        return [r.number for r in self.rounds if (r.video or {}).get("status") == "generating"]

    def video_holds(self, video: dict[str, Any] | None) -> bool:
        """Whether the crowning waits for this highlight video: it's being made, for less than ``VIDEO_WAIT_SECONDS``."""
        video = video or {}
        return video.get("status") == "generating" and time.time() - video.get("since", 0.0) < VIDEO_WAIT_SECONDS

    def videos_holding(self) -> list[int]:
        """The rounds whose highlight video the crowning still waits for, by number."""
        return [r.number for r in self.rounds if self.video_holds(r.video)]

    def _require_videos_done(self) -> None:
        """The crowning waits until every highlight video is made, couldn't be, or has taken ``VIDEO_WAIT_SECONDS``."""
        if self.videos_holding():
            raise GameError("The highlight video is still being made. Crown the champion once it's done.")

    async def _make_video(self, round_id: str, submission: Submission) -> None:
        round_ = next((r for r in self.rounds if r.id == round_id), None)
        if round_ is None or round_.video is None:
            return
        picture = await asyncio.to_thread(self._picture_input, submission)
        people = self._video_people(submission)  # like a picture's request: it reads the room
        style = self._picture_style(submission)
        ask = videos.Ask()  # how it's asked for: another way after a failed try
        attempt = 1
        refusals: list[str] = []  # why the safety filter refused the tries before, kept with the video's plan
        while True:
            request: VideoRequest | None = None
            try:
                if picture is None:
                    raise ProviderError("The winning picture's file is missing.")
                provider = self.ctx.providers.video()
                idea, request = await asyncio.to_thread(
                    self._plan_video, round_, submission, provider, picture, people, style, ask
                )
                data = await asyncio.to_thread(provider.generate_video, request)
                rel = self.ctx.media.new_rel(self._media_folder(), ".mp4", prefix=f"r{round_.number}-video-")
                await asyncio.to_thread(self.ctx.media.write_bytes, rel, data)
                if self.ctx.providers.custom_on():
                    self.ctx.providers.note(provider.id)  # it works: a problem noted before is gone
                break
            except Exception as exc:
                if self.ctx.providers.custom_on() and request is not None:
                    self.ctx.providers.note(self.ctx.providers.video().id, exc)  # a server down, a key refused…
                again = videos.ask_again(ask, exc, request) if self.phase != CLOSED else None
                if again is not None:
                    log.warning("Winner video failed for round %s (try %s), trying again: %s", round_.number, attempt, exc)
                    ask, attempt = again, attempt + 1
                    refusals += [str(exc)[:300]] if isinstance(exc, ContentBlocked) else []
                    async with self.lock:
                        round_.video["attempt"] = attempt  # the results say it's trying once more
                        self._touch()
                    await asyncio.sleep(VIDEO_RETRY_DELAY_SECONDS)
                    continue
                log.error("Winner video failed for round %s: %s", round_.number, exc)
                async with self.lock:
                    round_.video.update(status="failed", error=str(exc)[:300])
                    self.ctx.games.update_round(round_.id, video_status="failed", video_error=str(exc)[:500])
                    # The chat says so in a line, so nobody waits for it; the results and the Gallery say why.
                    self._post_video_news(round_, submission, CHAT_VIDEO_FAILED)
                    self._touch()
                return
        async with self.lock:
            round_.video.update(status="ready", rel=rel)
            plan = videos.record(idea, request, refusals)
            self.ctx.games.update_round(round_.id, video_status="ready", video_path=rel, video_idea=plan)
            # The game has usually moved on by now, so the chat says where to find it.
            self._post_video_news(round_, submission, CHAT_VIDEO)
            self._touch()

    def _video_people(self, submission: Submission) -> list[VideoPerson]:
        """The people in the winning picture, with their photo, in the order its maker picked them: someone from
        People with their front photo, an AI player in this game with their portrait."""
        portraits = {player.name for player in self.pictured_ai()}
        return [
            VideoPerson(name, description, photos, portrait=name in portraits)
            for name, description, photos in GamePeople(self).references(submission.people)
        ]

    def _plan_video(
        self,
        round_: Round,
        submission: Submission,
        provider: VideoProvider,
        picture: ImageInput,
        people: list[VideoPerson],
        style: str,
        ask: videos.Ask,
    ) -> tuple[VideoIdea | None, VideoRequest]:
        """AI's plan of the winner video, and the video model's request from it (in a worker thread). When the plan
        fails, the video is made the original way: from the picture as its first frame and its description. ``ask``:
        how to ask for it, once a try failed (``videos.ask_again``)."""
        try:
            idea, request = videos.plan(
                self.ctx.providers.text(),
                provider,
                topic=round_.topic or "",
                scene=submission.prompt,
                style=style,
                people=people,
                picture=picture,
                ask=ask,
            )
        except Exception as exc:  # the plan only makes the video better: it never stops it
            log.warning("AI's plan of the winner video for round %s failed, making it the original way: %s",
                        round_.number, exc)
            return None, videos.fallback(submission.prompt, picture, ask.safer)
        log.info("Winner video for round %s: the picture is its %s frame. Story: %s", round_.number, idea.frame, idea.story)
        log.debug("Winner video prompt for round %s:\n%s", round_.number, request.prompt)
        return idea, request

    def _post_video_news(self, round_: Round, submission: Submission, kind: str) -> None:
        """The game's own chat message about a round's video: ready to watch (``CHAT_VIDEO``), or it couldn't be
        made (``CHAT_VIDEO_FAILED``)."""
        if self.phase == CLOSED:
            return
        author = self.players.get(submission.player_id)
        name = author.name if author else None
        text = video_ready_text(name, round_.number) if kind == CHAT_VIDEO else video_failed_text(name, round_.number)
        self._add_chat(None, text, kind=kind, submission_id=submission.id, round_number=round_.number)

    # ------------------------------------------------------------------ voices
    # With AI voices on, every AI player's line in the chat can be read aloud in its character's voice. A line is
    # read aloud the first time a device asks for it: the host's device, to play it by itself, or anyone's, because
    # someone pressed play. So lines nobody hears cost nothing, and every device after the first gets the same clip.
    def voice_speaker(self, message: ChatMessage) -> Player | None:
        """The AI player whose voice reads ``message`` aloud, or None when it isn't read aloud."""
        if not self.options.voices or message.no_response or not message.text.strip():
            return None
        player = self.players.get(message.player_id or "")
        return player if player is not None and player.is_ai and player.voice_id else None

    async def chat_voice(self, message_id: str, again: bool = False) -> str:
        """A chat message read aloud: its clip's media path, made now if nobody has asked for it before. When it
        couldn't be made, the next request hears why too, unless ``again`` (someone pressed play) tries again."""
        async with self.lock:
            message = next((m for m in self.chat if m.id == message_id), None)
            if message is None:
                raise GameError("That message isn't in this game's chat.")
            if message.audio_rel:
                return message.audio_rel
            speaker = self.voice_speaker(message)
            if speaker is None:
                raise GameError("This message isn't read aloud.")
            failure = self._voice_failures.get(message_id)
            if failure and not again:
                raise GameError(failure)
            task = self._voice_tasks.get(message_id)
            if task is None:
                task = self._spawn(self._read_aloud(message, speaker), "voice")
                self._voice_tasks[message_id] = task
        rel, failure = await asyncio.shield(task)
        if rel is None:
            raise GameError(failure)
        return rel

    async def _read_aloud(self, message: ChatMessage, speaker: Player) -> tuple[str | None, str]:
        """One message's clip: (its media path, "") or (None, why it couldn't be made)."""
        voice_id = speaker.voice_id or ""
        voice = self.ctx.providers.voice()
        said = message.speech or message.text  # with its audio tags, which only the voice gets
        queue = self.ctx.providers.audio  # a line goes ahead of the music waiting for the voice service
        try:
            try:
                async with queue.turn(SPEECH):
                    audio = await asyncio.to_thread(voice.speak, voice_id, said)
            except TransientProviderError as exc:
                log.warning("Reading %s's line aloud failed, trying again: %s", speaker.name, exc)
                await asyncio.sleep(VOICE_RETRY_DELAY_SECONDS)
                async with queue.turn(SPEECH):
                    audio = await asyncio.to_thread(voice.speak, voice_id, said)
            rel = self.ctx.media.new_rel(
                f"{self._media_folder()}/audio", audio_suffix(audio, voice.audio_suffix), prefix=f"{message.kind or CHAT_REPLY}-"
            )
            await asyncio.to_thread(self.ctx.media.write_bytes, rel, audio)
        except VoiceNotFound:
            log.warning("%s's voice %s isn't in the voice account any more", speaker.name, voice_id)
            if self.ctx.providers.custom_on():
                failure = Msg(
                    "{name}'s voice isn't in your custom AI any more, so {name} stays quiet in this game. "
                    "A new voice is made when the next game starts.",
                    name=speaker.name,
                )
            else:
                failure = Msg(
                    "{name}'s voice isn't in the ElevenLabs account any more, so {name} stays quiet in this game. "
                    "A new voice is made when the next game starts.",
                    name=speaker.name,
                )
            async with self.lock:
                self._voice_tasks.pop(message.id, None)
                self._voice_failures[message.id] = failure
                if speaker.voice_id == voice_id:
                    speaker.voice_id = None  # nothing more is read aloud with it in this game
                    self._touch()
                self._show_unvoiced(message)
            if speaker.character_id:
                self.ctx.characters.forget_voice(speaker.character_id, voice_id)
            return None, failure
        except Exception as exc:  # whatever went wrong, the line stays unspoken and the chat goes on
            log.error("Reading %s's line aloud failed: %s", speaker.name, exc)
            failure = voice_failure(exc, self.ctx.providers.custom_on())
            async with self.lock:
                self._voice_tasks.pop(message.id, None)
                self._voice_failures[message.id] = failure
                self._show_unvoiced(message)
            return None, failure
        async with self.lock:
            self._voice_tasks.pop(message.id, None)
            self._voice_failures.pop(message.id, None)
            message.audio_rel = rel
            self.ctx.games.update_chat(message.id, audio=rel)
            self._touch()
        return rel, ""

    async def forget_memory(self, character_id: str) -> None:
        """The character's memory was reset: it forgets the earlier games in this game too (this game itself stays in
        its chat context)."""
        async with self.lock:
            for player in self.players.values():
                if player.character_id == character_id:
                    player.memory = ""

    async def refresh_voice(self, character_id: str) -> None:
        """A character playing in this game got a new voice in the library, or lost its voice: its lines are read
        aloud with that from now on (and written in its accent)."""
        async with self.lock:
            row = self.ctx.characters.repo.get(character_id)
            voice_id = row["voice_id"] if row else None
            profile = self.ctx.characters.profile_of(row)
            changed = False
            for player in self.players.values():
                if player.character_id != character_id or player.left:
                    continue
                if profile is not None:
                    player.voice_profile = profile
                if player.voice_id != voice_id:
                    player.voice_id = voice_id
                    changed = True
            if changed:
                self._touch()

    # With AI voices on, the host's device reads the AI players' lines aloud (no other device plays them by
    # itself, so the room doesn't echo), and a line shows in the chat as its voice starts: it waits ("held")
    # until the host's device says it started, or won't. A line shows by itself once nobody is going to read it
    # aloud: it couldn't be made, its voice is gone, the host's device is gone, or it waited too long.
    def _holds_for_voice(self, message: ChatMessage) -> bool:
        """Whether a new line waits for its voice: it's read aloud, and the host's device is there to do it (not
        while the AI chat is paused: nothing is read aloud by itself then)."""
        host = self.host
        return (
            self.voice_speaker(message) is not None and host is not None and not host.left and host.connections > 0
            and not self.chat_paused
        )

    def _place(self, message: ChatMessage) -> None:
        """A line takes its place in the chat: after every line shown before it."""
        self._chat_order += 1
        message.order = self._chat_order
        self._last_line_at = self._shown_at[message.id] = time.time()

    def _show(self, message: ChatMessage) -> None:
        message.held = False
        self._place(message)
        self._last_shown_at = time.time()
        if self._voice_turn is not None:  # the AI chat may write its next line now
            self._voice_turn.set()

    def _show_unvoiced(self, message: ChatMessage) -> None:
        """A held line that couldn't be read aloud shows at once (the lock is held)."""
        if message.held:
            self._show(message)
            self._touch()

    async def show_chat(self, player_id: str, message_id: str) -> None:
        """The host's device started reading a held line aloud, or isn't going to: everyone sees it now."""
        async with self.lock:
            self._require_host(player_id)
            message = next((m for m in self.chat if m.id == message_id), None)
            if message is None:
                raise GameError("That message isn't in this game's chat.")
            if message.held:
                self._show(message)
                self._touch()

    def _watch_held(self) -> None:
        if self._held_task is None or self._held_task.done():
            self._held_task = self._spawn(self._show_held_lines(), "held-lines")

    async def _show_held_lines(self) -> None:
        """While lines wait for their voice: show the ones nobody will read aloud (the host's device is gone, or
        the line's voice is), and all of them once the oldest has waited ``VOICE_HOLD_SECONDS`` since the line
        before it was shown. The host's device has stopped reading them then (a line paused on it, say), so the
        lines behind it don't wait that long again, one after another."""
        while True:
            await asyncio.sleep(HELD_CHECK_SECONDS)
            async with self.lock:
                held = [m for m in self.chat if m.held]
                if not held:
                    return
                now = time.time()
                host = self.host
                away = host is None or host.left or (
                    host.connections == 0 and now - (host.disconnected_at or 0.0) >= HOST_AWAY_SECONDS
                )
                due = [m for m in held if away or self.voice_speaker(m) is None]
                if not due and now - max(held[0].held_at, self._last_shown_at) >= VOICE_HOLD_SECONDS:
                    due = held
                for message in due:
                    self._show(message)
                if due:
                    self._touch()

    def standings(self) -> list[dict[str, Any]]:
        """Contestants by round wins, then votes received. Equal records share a place, and the next
        record takes the next place: 1, 2, 2, 3 (never 1, 2, 2, 4)."""
        ranked = sorted(self.contestants(active_only=False), key=lambda p: (-p.score, -p.votes_received, p.seat))
        rows = []
        previous: tuple[int, int] | None = None
        rank = 0
        for player in ranked:
            key = (player.score, player.votes_received)
            if key != previous:
                rank += 1
                previous = key
            rows.append({"playerId": player.id, "rank": rank, "score": player.score, "votesReceived": player.votes_received})
        return rows

    def champions(self) -> list[str]:
        table = self.standings()
        if not table or table[0]["score"] == 0:
            return []
        return [row["playerId"] for row in table if row["rank"] == 1]

    async def finish(self, by: str) -> None:
        async with self.lock:
            self._require_host(by)
            if self.phase != RESULTS:
                raise GameError("Finish the current round first.")
            self._require_videos_done()
            self.phase = FINAL
            self.finished_at = now_iso()
            self.chat_paused_by = None  # paused to think during the game: it's over, and every AI player has its say
            self.ctx.games.update_game(self.game_id, status="finished", finished_at=self.finished_at)
            self._touch(rooms=True)
            self._plan_final()

    # ------------------------------------------------------------------ closing
    def _close(self, reason: str) -> None:
        self.phase = CLOSED
        self.closed_reason = reason
        for task in list(self._tasks):
            task.cancel()
        self._chat_queue.clear()
        for message in self.chat:  # a vote still waiting for its time shows now: the chat is complete
            if message.reveal_at:
                message.reveal_at = 0.0
                self._place(message)
        if self.finished_at is not None:
            self.ctx.memories.game_over(self.game_id)  # its diaries, if the reactions to the crowning weren't all in
        if self.finished_at is None:
            status = "abandoned" if self.rounds else "lobby"
            if status == "lobby":
                self.ctx.games.delete_game(self.game_id)
                self.ctx.media.delete_folder(self._media_folder())
            else:
                self.ctx.games.update_game(self.game_id, status=status)
        self._touch(rooms=True)

    async def close(self, by: str | None, reason: str = Msg("The host ended the game.")) -> None:
        async with self.lock:
            if by is not None:
                self._require_host(by)
            if self.phase == CLOSED:
                return
            # After the crowning, the host's Back to Home ends the party: there's no next game, and every
            # player's screen goes back to the home page (the view's sentHome).
            self.sent_home = by is not None and self.phase == FINAL
            self._close(reason)

    def lasting_work(self) -> bool:
        """Whether background work that outlives the room is still going (music being composed)."""
        return any(not task.done() for task in self._lasting)

    async def shutdown(self, keep_lasting: bool = False) -> None:
        """Stop every task. ``keep_lasting``: not the lasting ones (a rematch: the last game's music still comes)."""
        for task in [*self._tasks, *([] if keep_lasting else self._lasting)]:
            task.cancel()
        if self._chat_task:
            self._chat_task.cancel()

    # --------------------------------------------------------------------- chat
    async def post_chat(self, player_id: str, text: str) -> None:
        async with self.lock:
            player = self._require_player(player_id)
            if not player.is_human:
                raise GameError("Only people can chat.")
            cleaned = clean_text(text, None)[: config.MAX_CHAT_LENGTH].strip()
            if not cleaned:
                raise GameError("Type a message first.")
            message = self._add_chat(player, cleaned)
            self._person_spoke_at = time.time()
            self._touch()
            if self.phase not in (LOBBY, PREPARING, CLOSED):
                self._plan_replies(message, player)

    @property
    def chat_paused(self) -> bool:
        return self.chat_paused_by is not None

    async def pause_chat(self, player_id: str, paused: bool) -> None:
        """Pause chat: any person in the game stops the AI players' chat for everyone (to think in peace, say), and
        anyone may resume it. While it's paused the AI players say nothing: the lines they planned go, nothing new is
        planned, and the lines waiting for their voice show at once (the host's device reads nothing aloud by itself
        then). People still chat, and the AI votes and picks still show with the results, as the reactions to the
        crowning do (the crowning resumes it: ``finish``). Resumed, the AI players answer the next message, and the
        talk while people write goes on."""
        async with self.lock:
            player = self._require_player(player_id)
            if not player.is_human:
                raise GameError("Only people can pause the chat.")
            if self.phase == CLOSED:
                raise GameError("This game is over.")
            if self.phase in (LOBBY, PREPARING):
                raise GameError("The AI players start chatting once the game starts.")
            if paused == self.chat_paused:
                return
            self.chat_paused_by = player.id if paused else None
            if paused:
                for message in self.chat:
                    if message.held:
                        self._show(message)
                writing = self._chat_writing
                if writing is None or not self._said_while_paused(writing):
                    self.chat_responder_id = None  # the line being written now is dropped
                if self._chat_wake is not None:
                    self._chat_wake.set()  # the worker drops the lines it planned
            self._touch()

    def _add_chat(
        self,
        player: Player | None,
        text: str,
        *,
        kind: str = "",
        headline: str = "",
        submission_id: str | None = None,
        round_number: int | None = None,
        speech: str = "",
        reveal_at: float = 0.0,
    ) -> ChatMessage:
        """A line in the chat. ``speech`` is an AI player's line with its audio tags, for its voice only: everyone
        reads ``text``; a laugh or a sigh before its first words goes when one of the player's last lines opened with
        the same (``calm_opening_sounds``). ``reveal_at``: the line is saved now but shows only then (``time.time()``)."""
        if speech and player is not None:
            earlier = [message.speech for message in self.chat if message.player_id == player.id]
            speech = calm_opening_sounds(speech, earlier)
        current = self.current
        message = ChatMessage(
            id=new_id(),
            player_id=player.id if player else None,
            author_name=player.name if player else "PicturePlayoff",
            text=text,
            round_number=round_number if round_number is not None else (current.number if current else 0),
            phase=self.phase,
            kind=kind,
            headline=headline,
            submission_id=submission_id,
            speech=speech if speech != text else "",
        )
        if reveal_at > time.time():
            message.reveal_at = reveal_at
            self._watch_reveals()
        elif self._holds_for_voice(message):
            message.held, message.held_at = True, time.time()
            self._watch_held()
        else:
            self._place(message)
        self.chat.append(message)
        self.ctx.games.add_chat(
            {
                "id": message.id,
                "game_id": self.game_id,
                "player_id": message.player_id,
                "author_name": message.author_name,
                "text": message.text,
                "no_response": 0,
                "round_number": message.round_number,
                "phase": message.phase,
                "kind": kind,
                "headline": headline,
                "submission_id": submission_id,
                "created_at": message.created_at,
            }
        )
        return message

    # ------------------------------------------------------------- the AI chat
    # The director (ai/chatter.py) plans the AI players' lines as Steps in ``_chat_queue``, and one worker (``_ai_chat``)
    # says them one at a time, the most urgent due line first. Each line is written when its turn comes, from the chat
    # as it is then, so it hears the ones before it. A person's new message plans its answers anew (the ones still
    # waiting for an earlier message go, but a named player's); a big moment of the game (a new round, the results,
    # the crowning) drops the small talk still waiting; a line whose moment has passed (its phase or round is over) is
    # dropped. Who answers whom, and how long each line may be, is the director's: see ai/chatter.py.
    def chat_idle(self) -> bool:
        """Whether the AI chat has nothing planned and nobody writing a line."""
        return not self._chat_queue and self.chat_responder_id is None

    def _speakers(self) -> list[chatter.Speaker]:
        """The AI players as the director sees them: their names and how long each has been quiet."""
        now = time.time()
        return [
            chatter.Speaker(player.id, player.name, now - self._spoke_at.get(player.id, -math.inf))
            for player in self.ai_players()
        ]

    def _often(self, normal: float) -> bool:
        """Whether a line nobody asked for comes this time: ``normal`` of the time at Normal Chattiness."""
        return chatter.rng.random() < chatter.chance(normal, self.options.chattiness)

    def _human_names(self, but: str | None = None) -> list[str]:
        return [p.name for p in self.players.values() if p.is_human and not p.left and p.id != but]

    def _people_here(self) -> bool:
        """Whether a person follows the game right now: an optional line needs someone to read it."""
        return any(p.is_human and not p.left and p.connections > 0 for p in self.players.values())

    def _optional_room(self, round_id: str, phase: str = DRAWING) -> bool:
        """Whether a round's moment (while people write, or after the results) has room for another optional line:
        each has its own ``OPTIONAL_PER_ROUND``, so the talk while people draw never leaves the results unanswered."""
        return self._optional[f"{round_id}:{phase}"] < self._optional_most()

    def _optional_most(self) -> int:
        return chatter.count(chatter.OPTIONAL_PER_ROUND, self.options.chattiness)

    def _count_optional(self, round_id: str, phase: str = DRAWING, lines: int = 1) -> None:
        self._optional[f"{round_id}:{phase}"] += lines

    def _busy(self) -> bool:
        """Whether the AI players have been talking a lot just now (``chatter.BUSY_LINES`` chat lines, votes aside, in
        the last ``BUSY_SECONDS``): then a message naming nobody gets one answer, and lines get no follow-ups."""
        since = time.time() - chatter.BUSY_SECONDS
        recent = 0
        for message in reversed(self.chat):
            shown = self._shown_at.get(message.id, 0.0)
            if shown and shown < since:
                break
            player = self.players.get(message.player_id or "")
            if shown and player is not None and player.is_ai and message.kind not in (CHAT_VOTE, CHAT_COMMENT):
                recent += 1
        return recent >= chatter.count(chatter.BUSY_LINES, self.options.chattiness, least=2)

    def _new_exchange(self) -> int:
        self._exchange += 1
        self._exchanges[self._exchange] = []
        for old in [number for number in self._exchanges if number <= self._exchange - 50]:
            del self._exchanges[old]
        return self._exchange

    def _find_chat(self, message_id: str) -> ChatMessage | None:
        return next((message for message in reversed(self.chat) if message.id == message_id), None) if message_id else None

    def _plan(self, steps: Iterable[chatter.Step]) -> None:
        """Queue the director's planned lines and make sure the worker says them (the lock is held). Nothing is awaited
        between queueing them and checking the worker, so no line is left behind."""
        planned = False
        for step in steps:
            if self.chat_paused and not self._said_while_paused(step):
                self._after_step(step, None)  # it goes, as if its moment had passed
                continue
            self._chat_seq += 1
            step.seq = self._chat_seq
            self._chat_queue.append(step)
            planned = True
        if not planned:
            return
        if self._chat_task is None or self._chat_task.done():
            self._chat_task = self._spawn(self._ai_chat(), "chat")
        elif self._chat_wake is not None:
            self._chat_wake.set()

    @staticmethod
    def _said_while_paused(step: chatter.Step) -> bool:
        """The reactions to the crowning come even while the AI chat is paused, as the AI votes do with the results:
        every AI player has its say once the champion is crowned."""
        return step.moment == CHAT_FINAL

    def _drop_small_talk(self) -> None:
        """A big moment of the game takes over (a new round's talk, the results, the crowning): answers and optional
        lines still waiting go, but a player's answer to a person who named it."""
        self._chat_queue = [
            step for step in self._chat_queue
            if not ((step.moment == CHAT_REPLY and not step.named) or step.moment == CHAT_CHIME)
        ]

    # ------------------------------------------------------------- the AI chat: planning
    def _plan_replies(self, message: ChatMessage, poster: Player) -> None:
        """A person posted: the players it names answer, or else one or two others (the director picks). Answers
        still waiting for an earlier message make way, but a named player's."""
        speakers = self._speakers()
        if not speakers:
            return
        self._chat_queue = [step for step in self._chat_queue if not (step.moment == CHAT_REPLY and not step.named)]
        waiting = {step.speaker for step in self._chat_queue if step.moment == CHAT_REPLY}
        named = set(chatter.mentions(message.text, speakers))
        drafted = chatter.draft_replies(
            message.text, speakers, people=self._human_names(but=poster.id), last=self._last_speaker, busy=self._busy(),
            level=self.options.chattiness,
        )
        exchange = self._new_exchange()
        when = time.time() + chatter.reading(chatter.count_words(message.text))
        self._plan(
            chatter.Step(
                CHAT_REPLY, speaker_id, priority=SAY_REPLY, not_before=when, trigger=message.id, exchange=exchange,
                aim="answer_named" if speaker_id in named else "answer", named=speaker_id in named,
                data={"cap": "reply"},
            )
            for speaker_id in drafted
            if speaker_id not in waiting
        )

    def _plan_follow_up(self, step: chatter.Step, message: ChatMessage) -> None:
        """After an AI player's line: a player it named may answer it, or someone its question was for. Not after a
        greeting or a reaction to the crowning, which everyone gets to say anyway."""
        if not step.exchange or step.moment in (CHAT_GREETING, CHAT_FINAL) or self._busy():
            return
        moment_phase = step.phases[0] if step.phases else self.phase
        if step.moment == CHAT_CHIME and not self._optional_room(step.round_id, moment_phase):
            return
        planned = [other.speaker for other in self._chat_queue if other.exchange == step.exchange]
        spoken = [speaker for speaker, _message_id in self._exchanges.get(step.exchange, [])]
        to = self.players.get(step.data.get("to_id", ""))
        target = chatter.follow_up(
            message.text, step.speaker, self._speakers(), [*spoken, *planned], self._human_names(),
            to=to.id if to is not None and to.is_ai else "", to_person=to is not None and to.is_human,
            ties=self._history_ties().get(step.speaker, set()), level=self.options.chattiness,
        )
        if target is None or target in planned:
            return
        if step.moment == CHAT_CHIME:
            self._count_optional(step.round_id, moment_phase)
        recap = step.moment == CHAT_RECAP
        self._plan([
            chatter.Step(
                step.moment, target, priority=step.priority, round_id=step.round_id, phases=step.phases,
                trigger=message.id, exchange=step.exchange, aim="recap_answer" if recap else "answer_ai",
                data={"cap": "recap_answer" if recap else "follow", "situation": step.data.get("situation", "")},
            )
        ])

    def _plan_greeting(self) -> None:
        """The game starts: the AI players say hello (four of them, and some of the rest; ``chatter.greeters``)."""
        exchange = self._new_exchange()
        when = time.time() + GREETING_DELAY_SECONDS
        self._plan(
            chatter.Step(
                CHAT_GREETING, speaker_id, priority=SAY_NOW, not_before=when, exchange=exchange, aim="hello",
                data={"cap": "greeting"},
            )
            for speaker_id in chatter.greeters(self._speakers(), self.options.chattiness)
        )

    def _last_finished(self) -> Round | None:
        return next((round_ for round_ in reversed(self.rounds) if round_.finished_at), None)

    def _round_reasons(self, round_: Round | None, last: bool) -> tuple[dict[str, float], dict[str, str]]:
        """Who has most to say about a finished round, as weights for the director, and the fact each line turns on:
        an AI player whose picture won, one whose picture got no votes, the commentator. ``last``: it's the round
        before (the talk as the next one starts), else the one whose results just came in."""
        boost: dict[str, float] = {}
        focus: dict[str, str] = {}
        if round_ is None:
            return boost, focus
        counts = round_.tally()
        for submission in round_.submissions.values():
            player = self.players.get(submission.player_id)
            if player is None or not player.is_ai or player.left:
                continue
            if player.id in round_.winners:
                boost[player.id], focus[player.id] = 2.0, "won" if last else "won_now"
            elif counts.get(submission.id, 0) == 0:
                boost[player.id], focus[player.id] = 1.6, "no_votes" if last else "no_votes_now"
        for observer in self.observers():
            boost.setdefault(observer.id, 1.4)
            focus.setdefault(observer.id, "commentator")
        return boost, focus

    def _plan_round_talk(self) -> None:
        """A round's topic is picked. From the second round on, one AI player opens the talk about the last round (the
        one with most to say: its picture won or got no votes, or it's the commentator), and another may answer; and
        now and then one says a word on the new topic (the player who picked it, when that's an AI player)."""
        current = self.current
        speakers = self._speakers()
        if current is None or not speakers or self.chat_paused:
            return
        self._drop_small_talk()
        when = time.time() + RECAP_CHAT_DELAY_SECONDS
        steps: list[chatter.Step] = []
        if current.number > 1:
            exchange = self._new_exchange()
            boost, focus = self._round_reasons(self._last_finished(), last=True)
            opener = chatter.pick(speakers, 1, boost)[0]
            talk = {"round_id": current.id, "phases": (DRAWING, VOTING), "exchange": exchange, "not_before": when}
            steps.append(chatter.Step(
                CHAT_RECAP, opener, priority=SAY_SOON, aim="recap_open",
                data={"cap": "recap", "focus": focus.get(opener, "")}, **talk,
            ))
            others = [speaker for speaker in speakers if speaker.id != opener]
            if others and self._often(chatter.RECAP_ANSWER):
                steps.append(chatter.Step(
                    CHAT_RECAP, chatter.pick(others)[0], priority=SAY_SOON, aim="recap_answer",
                    data={"cap": "recap_answer"}, **talk,
                ))
        usual = chatter.TOPIC_LINE if current.number == 1 else chatter.TOPIC_LINE_LATER
        if chatter.CHIME_INS and self._people_here() and self._optional_room(current.id) and self._often(usual):
            talkers = {step.speaker for step in steps}
            chooser = self.players.get(current.chooser_id or "")
            if chooser is not None and chooser.is_ai and chooser.active and chooser.id not in talkers:
                speaker_id = chooser.id
            else:
                speaker_id = chatter.pick([s for s in speakers if s.id not in talkers] or speakers)[0]
            self._count_optional(current.id)
            steps.append(chatter.Step(
                CHAT_CHIME, speaker_id, priority=SAY_LATER, not_before=when, round_id=current.id, phases=(DRAWING,),
                exchange=self._new_exchange(), aim="topic",
                data={"cap": "topic", "situation": "topic", "focus": "chooser" if speaker_id == current.chooser_id else ""},
            ))
        self._plan(steps)

    async def _waiting_talk(self, round_id: str) -> None:
        """While people write and paint, the AI players keep the room going: once the chat has been quiet for a while
        (``chatter.waiting_quiet``: longer while everyone is still writing), one of them says something, to another AI
        player, to a person, about the wait or about the game, and a line to someone may start a little exchange
        (its follow-ups). ``WAITING_LINES`` such lines a round at most (fewer in a quiet game, more in a chatty one);
        none while people chat or the AI chat is busy, close to the time limit, or with nobody following."""
        level = self.options.chattiness
        openers = 0
        quiet: float | None = None
        quiet_done = False
        while openers < chatter.count(chatter.WAITING_LINES, level):
            await asyncio.sleep(max(0.05, WAITING_TICK_SECONDS * chatter.PACE))
            async with self.lock:
                current = self.current
                if self.phase != DRAWING or current is None or current.id != round_id:
                    return
                someone_done = any(p.is_human and self._picture_done(current, p) for p in self.contestants())
                if quiet is None or (someone_done and not quiet_done):
                    quiet, quiet_done = chatter.waiting_quiet(someone_done, level), someone_done
                if time.time() - max(self._last_line_at, self._drawing_since) < quiet:
                    continue
                if not self._room_for_small_talk(current):
                    continue
                step = self._waiting_step(current)
                if step is None:
                    return
                self._count_optional(current.id)
                self._plan([step])
                openers += 1
                quiet = None

    @staticmethod
    def _picture_done(current: Round, player: Player) -> bool:
        """Whether a contestant is done writing this round: their picture is in or being painted (or they were skipped)."""
        return any(player.id in found for found in (current.submissions, current.generating, current.painting, current.skipped))

    def _history_ties(self) -> dict[str, set[str]]:
        """Who has history with whom in this game (``chatter.ties``): an AI player's bio or diary names them, or
        theirs names it, or they played earlier games together (``memory.acquaintances``; its lines about the people
        in this game name all of them, so they don't count as naming anyone). Worked out once the AI players have their
        memory, as the first round starts."""
        if self._ties is None:
            here = [p for p in self.ordered() if not p.left]
            ids = {p.name.casefold(): p.id for p in here}
            known = []
            for p in here:
                text, met = acquaintances(p.memory) if p.is_ai else ("", set())
                known.append((p.id, p.name, f"{p.background}\n{text}" if p.is_ai else ""))
                self._met[p.id] = {ids[name.casefold()] for name in met if name.casefold() in ids}
            ties = chatter.ties(known)
            for player_id, others in self._met.items():
                for other in others:
                    ties.setdefault(player_id, set()).add(other)
                    ties.setdefault(other, set()).add(player_id)
            self._ties = ties
        return self._ties

    def _waiting_step(self, current: Round) -> chatter.Step | None:
        """A line while people write: who says it (not who spoke last), and what it's for, drawn from what the
        moment has: something to another AI player (one it has history with likelier), to a person, to someone still
        working once others are done, about the game so far, or to the room. People are spoken to at most
        ``WAITING_TO_PEOPLE`` times a round, someone still working once, and never the same one twice in a row: the
        room doesn't nag anyone."""
        speakers = self._speakers()
        pool = [speaker for speaker in speakers if speaker.id != self._last_speaker] or speakers
        if not pool:
            return None
        speaker_id = chatter.pick_rested(pool)
        ties = self._history_ties().get(speaker_id, set())
        quiet = {speaker.id: speaker.quiet_for for speaker in speakers}

        def weights(players: list[Player]) -> dict[str, float]:
            # One it has history with, and an AI player who has been quiet a while (it draws them in), likelier.
            return {
                p.id: (chatter.TIE_BOOST if p.id in ties else 1.0) * chatter.drawn_in(quiet.get(p.id, 0.0))
                for p in players
            }

        said = self._ambient[current.id]  # this round's lines while people write: aims and whom they were to
        last_to = said[-1][1] if said else ""
        others = [p for p in self.ordered() if not p.left and p.id != speaker_id and p.id != last_to]
        ai = [p for p in others if p.is_ai]
        people = [p for p in others if p.is_human and p.connections > 0]
        done = [p for p in self.contestants() if self._picture_done(current, p)]
        working = [p for p in self.contestants() if not self._picture_done(current, p) and p.id != speaker_id]
        to_people = sum(1 for _aim, to in said if (player := self.players.get(to)) is not None and player.is_human)
        options: list[tuple[str, list[Player], float]] = []
        if ai:
            options.append(("waiting_to", ai, 0.5))
        if people and to_people < chatter.WAITING_TO_PEOPLE:
            options.append(("waiting_to", people, 0.15))
        slow = [p for p in working if p.id != last_to]
        if (
            done and slow and time.time() - self._drawing_since >= chatter.WAITING_SLOW_AFTER
            and not any(aim == "waiting_slow" for aim, _to in said) and to_people < chatter.WAITING_TO_PEOPLE
        ):
            options.append(("waiting_slow", slow, 0.25))
        if current.number > 1:
            options.append(("waiting_game", [], 0.15))
        options.append(("waiting", [], 0.1))
        aim, targets, _weight = chatter.choose(options, [weight for _aim, _targets, weight in options])
        to = ""
        if targets:
            boost = weights(targets)
            to = chatter.choose(targets, [boost[p.id] for p in targets]).id
        said.append((aim, to))
        return chatter.Step(
            CHAT_CHIME, speaker_id, priority=SAY_LATER, round_id=current.id, phases=(DRAWING,),
            exchange=self._new_exchange(), aim=aim, data={"cap": "waiting", "situation": "waiting", "to": to},
        )

    def _room_for_small_talk(self, current: Round) -> bool:
        now = time.time()
        if self.chat_paused or not self._people_here() or not self.chat_idle() or not self._optional_room(current.id):
            return False
        if now - self._person_spoke_at < chatter.PEOPLE_TALKING:
            return False  # people are talking: their chat comes first
        return not current.deadline or current.deadline - now >= chatter.WAITING_MIN_LEFT

    def _plan_results_talk(self, round_: Round) -> None:
        """The results are in: once the votes have shown in the chat, one AI player reacts (the one with most to say),
        and now and then a second."""
        speakers = self._speakers()
        if not chatter.CHIME_INS or not speakers or not self._people_here():
            return
        if self.chat_paused:  # no reactions now; once it's resumed, one may come while the host lingers
            self._spawn(self._results_lull(round_.id), "results-lull")
            return
        count = 2 if len(speakers) > 1 and self._often(chatter.RESULTS_SECOND) else 1
        count = min(count, self._optional_most() - self._optional[f"{round_.id}:{RESULTS}"])
        if count <= 0:
            return
        self._drop_small_talk()
        boost, focus = self._round_reasons(round_, last=False)
        chosen = chatter.pick(speakers, count, boost)
        self._count_optional(round_.id, RESULTS, len(chosen))
        when = max(time.time(), self._reveal_until) + chatter.gap()
        exchange = self._new_exchange()
        steps = []
        for index, speaker_id in enumerate(chosen):
            to = self._results_target(round_, speaker_id) if index == 0 else ""
            steps.append(chatter.Step(
                CHAT_CHIME, speaker_id, priority=SAY_SOON, not_before=when, round_id=round_.id, phases=(RESULTS,),
                exchange=exchange, aim="results_to" if to else "results",
                data={"cap": "results", "situation": "results", "focus": focus.get(speaker_id, ""), "to": to},
            ))
        self._plan(steps)
        self._spawn(self._results_lull(round_.id), "results-lull")

    async def _results_lull(self, round_id: str) -> None:
        """While the host lingers on a round's results: once the chat has been quiet for ``RESULTS_LULL`` (the
        reactions said), one more line on the results or the game so far, often to someone, once a round at most."""
        quiet = chatter.results_lull(self.options.chattiness)
        while True:
            await asyncio.sleep(max(0.05, WAITING_TICK_SECONDS * chatter.PACE))
            async with self.lock:
                current = self.current
                if self.phase != RESULTS or current is None or current.id != round_id:
                    return
                now = time.time()
                if (
                    self.chat_paused or any(message.reveal_at for message in self.chat) or not self.chat_idle()
                    or not self._people_here()
                ):
                    continue
                if now - self._last_line_at < quiet or now - self._person_spoke_at < chatter.PEOPLE_TALKING:
                    continue
                speakers = self._speakers()
                pool = [speaker for speaker in speakers if speaker.id != self._last_speaker] or speakers
                if not pool or not self._optional_room(round_id, RESULTS):
                    return
                speaker_id = chatter.pick_rested(pool)
                to = self._results_target(current, speaker_id)
                self._count_optional(round_id, RESULTS)
                self._plan([chatter.Step(
                    CHAT_CHIME, speaker_id, priority=SAY_LATER, round_id=round_id, phases=(RESULTS,),
                    exchange=self._new_exchange(), aim="results_to" if to else "results_more",
                    data={"cap": "results", "situation": "results", "to": to},
                )])
                return

    def _results_target(self, round_: Round, speaker_id: str) -> str:
        """Whom the first reaction to a round's results turns to, ``RESULTS_TO`` of the time (else the room): the
        winner, someone whose vote is about its picture (who voted for it, or whom it voted for), or someone it has
        history with, likelier than anyone else."""
        if chatter.rng.random() >= chatter.RESULTS_TO:
            return ""
        own = round_.submissions.get(speaker_id)
        ties = self._history_ties().get(speaker_id, set())
        weights: dict[str, float] = {}
        for player in self.ordered():
            if player.left or player.id == speaker_id:
                continue
            weight = 0.5
            if player.id in round_.winners:
                weight += 2.0
            vote = round_.votes.get(player.id)
            if own and vote and vote.submission_id == own.id:
                weight += 1.0  # voted for its picture
            mine = round_.votes.get(speaker_id)
            theirs = round_.submissions.get(player.id)
            if mine and theirs and mine.submission_id == theirs.id:
                weight += 1.0  # it voted for theirs
            if player.id in ties:
                weight *= chatter.TIE_BOOST
            weights[player.id] = weight
        if not weights:
            return ""
        ids = list(weights)
        return chatter.choose(ids, [weights[player_id] for player_id in ids])

    def _plan_final(self) -> None:
        """The champion is crowned: once the ceremony has played, every AI player reacts, one after another (a
        reaction that fails is asked for again, and a paused AI chat doesn't stop them); then each one writes its
        diary."""
        speakers = self._speakers()
        if not speakers:
            return
        self._drop_small_talk()
        champions = set(self.champions())
        exchange = self._new_exchange()
        when = time.time() + FINAL_CHAT_DELAY_SECONDS
        self._plan(
            chatter.Step(
                CHAT_FINAL, speaker_id, priority=SAY_NOW, not_before=when, phases=(FINAL,), exchange=exchange,
                aim="final", data={"cap": "final", "focus": "champion" if speaker_id in champions else ""},
            )
            for speaker_id in chatter.pick(speakers, len(speakers))
        )

    def _feedback_brief(self, kind: str) -> chatter.Brief:
        """How long an AI judge's feedback is and what it does, drawn for each one (its judging doesn't change)."""
        return chatter.Brief(words=chatter.cap(kind, self.options.chattiness), shape=chatter.vote_shape())

    # ------------------------------------------------------------- the AI chat: saying
    async def _ai_chat(self) -> None:
        """The AI chat's worker: it says the planned lines one at a time, the most urgent due line first.

        It never leaves a line behind: its only way out is finding the queue empty, and nothing is awaited after that
        check; whatever plans a line queues it without awaiting anything, then makes sure this worker runs (``_plan``).
        A line not due yet stays in the queue while the worker waits for it (or for a new one to be planned), so a
        queue with anything in it always means the chat isn't done."""
        self._chat_wake = asyncio.Event()
        try:
            while self._chat_queue:
                if self.chat_paused:  # every line planned goes, as if its moment had passed (not the crowning's)
                    dropped = next((s for s in self._chat_queue if not self._said_while_paused(s)), None)
                    if dropped is not None:
                        self._chat_queue.remove(dropped)
                        self._after_step(dropped, None)
                        continue
                step = self._due_step()
                if step is None:
                    await self._chat_pause(min(step.not_before for step in self._chat_queue) - time.time())
                    continue
                if self._voices_behind():
                    await self._chat_pause_for_voices()
                    continue
                self._chat_queue.remove(step)
                player = self.players.get(step.speaker)
                if player is None or player.left or not self._chat_step_valid(step):
                    self._after_step(step, None)
                    continue
                self.chat_responder_id, self._chat_writing = player.id, step
                self._touch()
                started = time.time()
                line = await self._ai_chat_line(player, step)
                # The pause after the line before (this one was written meanwhile), and as long as typing it takes.
                typed = started + chatter.typing(chatter.count_words(line.text)) if line is not None else 0.0
                wait = max(self._next_line_at, typed) - time.time()
                if line is not None and wait > 0:
                    await asyncio.sleep(wait)
                async with self.lock:
                    if self.phase == CLOSED:
                        return
                    message = None
                    if line is not None and self._chat_step_valid(step):
                        message = self._add_chat(player, line.text, kind=self._chat_kind(step), speech=line.speech)
                        self._spoke(player, step, message)
                    self._after_step(step, message)
                    self._touch()
        finally:
            self.chat_responder_id = self._chat_writing = None
            self._chat_wake = None
            self._touch()

    def _due_step(self) -> chatter.Step | None:
        """The planned line to say next: the most urgent one that's due, the oldest first among equals."""
        now = time.time()
        due = [step for step in self._chat_queue if step.not_before <= now]
        return max(due, key=lambda step: (step.priority, -step.seq)) if due else None

    async def _chat_pause(self, seconds: float) -> None:
        """Wait until the next planned line is due, or until a new one is planned."""
        wake = self._chat_wake
        if wake is None:
            return
        wake.clear()
        if self.chat_responder_id is not None:
            self.chat_responder_id = None
            self._touch()
        try:
            await asyncio.wait_for(wake.wait(), timeout=max(0.0, seconds))
        except asyncio.TimeoutError:
            pass

    def _voices_behind(self) -> bool:
        """With AI voices on: whether more lines wait for their voice than the chat runs ahead (``VOICE_AHEAD``), the
        newest for less than ``VOICE_PACE_SECONDS`` (after that the chat goes on anyway)."""
        if not self.options.voices:
            return False
        held = [message.held_at for message in self.chat if message.held]
        return len(held) > VOICE_AHEAD and time.time() - max(held) < VOICE_PACE_SECONDS

    async def _chat_pause_for_voices(self) -> None:
        """Wait a second, or until a held line shows (its voice started)."""
        self._voice_turn = asyncio.Event()
        try:
            await asyncio.wait_for(self._voice_turn.wait(), timeout=1.0)
        except asyncio.TimeoutError:
            pass
        finally:
            self._voice_turn = None

    def _chat_step_valid(self, step: chatter.Step) -> bool:
        """Whether a planned line's moment is still on: the room's open, the AI chat isn't paused (or the line comes
        anyway: ``_said_while_paused``), and its phase and round are still the ones."""
        if self.phase == CLOSED or (step.phases and self.phase not in step.phases):
            return False
        if self.chat_paused and not self._said_while_paused(step):
            return False
        current = self.current
        return not step.round_id or (current is not None and current.id == step.round_id)

    @staticmethod
    def _chat_kind(step: chatter.Step) -> str:
        return "" if step.moment == CHAT_REPLY else step.moment

    def _spoke(self, player: Player, step: chatter.Step, message: ChatMessage) -> None:
        now = time.time()
        self._spoke_at[player.id] = now
        self._last_speaker = player.id
        self._last_ai_words = chatter.count_words(message.text)
        self._next_line_at = now + chatter.gap(chatter.count_words(message.text))
        if step.exchange:
            self._exchanges.setdefault(step.exchange, []).append((player.id, message.id))

    def _after_step(self, step: chatter.Step, message: ChatMessage | None) -> None:
        """After a planned line was said (``message``) or dropped: its follow-up, if the director wants one; and once
        every reaction to the crowning is done (or couldn't be), the AI players' diaries."""
        if message is not None:
            self._plan_follow_up(step, message)
        pending = [*self._chat_queue, *([self._chat_writing] if self._chat_writing is not None else [])]
        if step.moment == CHAT_FINAL and not any(other.moment == CHAT_FINAL and other is not step for other in pending):
            self.ctx.memories.game_over(self.game_id)
        if self._chat_writing is None or self._chat_writing is step:  # not while another line is being written
            self.chat_responder_id = self._chat_writing = None

    def _brief(self, player: Player, step: chatter.Step) -> chatter.Brief:
        """What a planned line is for, worked out as it's written: whom it answers and what they said, the fact it
        turns on, and at most how many words it has (drawn now, by its moment and the game's Chattiness: a question
        put to it by name may get a longer answer, and right after a long line comes a short one)."""
        aim = step.aim
        trigger = self._find_chat(step.trigger)
        after_long = self._last_ai_words >= chatter.LONG_LINE and time.time() - self._last_line_at < LONG_LINE_SECONDS
        asked = step.named and trigger is not None and trigger.text.rstrip().endswith("?")
        lines = self._exchanges.get(step.exchange, [])
        before = self._find_chat(lines[-1][1]) if lines else None
        if step.moment == CHAT_REPLY and aim == "answer" and before is not None:
            # The second to answer a person: the line before it, half the time, or the person's message its own way.
            if chatter.rng.random() < 0.5:
                aim, trigger = "answer_ai", before
            else:
                aim = "add"
        elif aim == "recap_answer" and trigger is None:
            trigger = before
            if trigger is None:
                aim = "recap_open"  # the opener couldn't say its line: this one opens the talk
        elif aim == "hello" and any(message.kind == CHAT_GREETING for message in self.chat) and chatter.rng.random() < 0.5:
            aim = "hello_answer"
        elif aim == "results" and before is not None and chatter.rng.random() < 0.5:
            aim, trigger = "answer_ai", before  # the second to react answers the first
        target, quote = (trigger.author_name, trigger.text) if trigger is not None else ("", "")
        to = trigger.player_id if trigger is not None else step.data.get("to", "")
        addressed = self.players.get(to or "")
        if trigger is None and addressed is not None:
            target = addressed.name
            last = self._last_line_of(addressed.id) if aim in chatter.QUOTED_AIMS else None
            quote = last.text if last is not None else ""
        step.data["to_id"] = to or ""  # whom it was said to: they may answer it (_plan_follow_up)
        focus = step.data.get("focus", "")
        if (
            not focus and aim in chatter.QUOTED_AIMS and to in self._met.get(player.id, set())
            and chatter.rng.random() < chatter.HISTORY_NUDGE
        ):
            focus = "history"  # they've played earlier games together: one may come to mind
        kind = step.data.get("cap", "reply")
        if aim == "answer_ai" and kind in ("reply", "results"):
            kind = "follow"  # answering the AI player who just spoke: banter is quicker
        words = chatter.cap(kind, self.options.chattiness, longer=asked and not after_long, short=after_long)
        return chatter.Brief(words=words, aim=aim, target=target, quote=quote, focus=focus)

    def _last_line_of(self, player_id: str) -> ChatMessage | None:
        """A player's last line in the chat, if it showed in the last ``QUOTE_RECENT_SECONDS``: what a line said to them
        answers."""
        since = time.time() - QUOTE_RECENT_SECONDS
        for message in reversed(self.chat):
            if message.player_id == player_id and message.order and not message.held and not message.reveal_at:
                shown = self._shown_at.get(message.id, 0.0)
                return message if shown >= since else None
        return None

    async def _ai_chat_line(self, player: Player, step: chatter.Step) -> Line | None:
        """One chat line from an AI player, written from the chat as it is now. A line that opens the way one of its
        recent lines did (a habit, "Such exquisite…") is written once more, asked to start differently. AI players
        always answer; a failed call is logged and skipped, but a reaction to the crowning is asked for again
        (``FINAL_ATTEMPTS``): every AI player has its say then."""
        brief = self._brief(player, step)
        line = await self._write_chat_line(player, step, brief)
        tries = 1
        while line is None and step.moment == CHAT_FINAL and tries < FINAL_ATTEMPTS:
            await asyncio.sleep(FINAL_RETRY_DELAY_SECONDS)
            if player.left or not self._chat_step_valid(step):
                return None
            tries += 1
            line = await self._write_chat_line(player, step, brief)
        if line is None:
            return None
        earlier = [
            message.text for message in self.chat[-CHAT_TRANSCRIPT_LINES:]
            if message.player_id == player.id and message.kind not in (CHAT_VOTE, CHAT_COMMENT)
        ][-REPEAT_LOOKBACK:]
        habit = chatter.repeated_opener(line.text, earlier)
        if habit:
            again = await self._write_chat_line(player, step, dataclasses.replace(brief, avoid=habit))
            line = again or line
        return line

    async def _write_chat_line(self, player: Player, step: chatter.Step, brief: chatter.Brief) -> Line | None:
        persona = self._persona(player)
        context = self._chat_context(player)
        transcript = self._chat_transcript()
        try:
            provider = self.ctx.providers.text()
            if step.moment == CHAT_GREETING:
                return await asyncio.to_thread(agents.greet, provider, persona, context, transcript, brief)
            if step.moment == CHAT_RECAP:
                return await asyncio.to_thread(
                    agents.recap_round, provider, persona, context, self._last_round(), transcript, brief
                )
            if step.moment == CHAT_FINAL:
                return await asyncio.to_thread(
                    agents.react_to_final, provider, persona, context, self._final_results(), transcript, brief
                )
            if step.moment == CHAT_CHIME:
                situation = step.data.get("situation", "waiting")
                details = self._last_round() if situation == "results" else ""
                return await asyncio.to_thread(
                    agents.chime_in, provider, persona, context, situation, transcript, brief, details
                )
            return await asyncio.to_thread(agents.chat_turn, provider, persona, context, transcript, brief)
        except Exception as exc:
            log.error("AI chat (%s) failed for %s: %s", step.moment, player.name, exc)
            return None

    # ------------------------------------------------------------- lines shown at their time
    def _watch_reveals(self) -> None:
        if self._reveal_task is None or self._reveal_task.done():
            self._reveal_task = self._spawn(self._reveal_lines(), "reveal-lines")

    async def _reveal_lines(self) -> None:
        """Show the lines waiting for their time (the AI votes after the results, one after another), each once it
        comes: into the chat, or held for its voice like any AI line."""
        while True:
            waiting = [message.reveal_at for message in self.chat if message.reveal_at]
            if not waiting:
                return
            await asyncio.sleep(max(0.0, min(waiting) - time.time()))
            async with self.lock:
                now = time.time()
                due = [message for message in self.chat if message.reveal_at and message.reveal_at <= now]
                for message in due:
                    message.reveal_at = 0.0
                    if self._holds_for_voice(message):
                        message.held, message.held_at = True, now
                        self._watch_held()
                    else:
                        self._place(message)
                if due:
                    self._touch()

    def _next_reveal(self) -> float:
        """When a line said now about the results shows: after the votes still to show."""
        at = max(time.time(), self._reveal_until) + chatter.reveal_gap()
        self._reveal_until = at
        return at

    def _chat_transcript(self) -> str:
        """The chat as the AI players read it: in the order it shows (lines still held for their voice last, as said;
        lines waiting for their time left out), the newest ``CHAT_TRANSCRIPT_LINES``."""
        shown = sorted((m for m in self.chat if not m.held and not m.reveal_at), key=lambda m: m.order)
        held = [m for m in self.chat if m.held]
        window = [*shown, *held][-CHAT_TRANSCRIPT_LINES:]
        if not window:
            return "No chat messages yet."
        lines = []
        for message in window:
            author = message.author_name
            player = self.players.get(message.player_id or "")
            if player and player.id == self.host_id:
                author = f"{author} (Host)"
            elif player and player.is_ai:
                author = f"{author} (AI)"
            text = "[decided not to respond]" if message.no_response else message.text
            if message.headline:
                text = f"[{message.headline}] {text}"
            lines.append(f"{author}: {text}")
        return "\n".join(lines)

    def _chat_context(self, viewer: Player) -> str:
        player_lines = []
        for player in self.ordered():
            if player.left:
                continue
            roles = []
            if player.id == self.host_id:
                roles.append("Host")
            roles.append("AI" if player.is_ai else "Human")
            roles.append("Observer" if player.is_observer else "Contestant")
            player_lines.append(
                f"- {player.name} ({', '.join(roles)}): wins={player.score}, votes_received={player.votes_received}"
            )
        current = self.current
        style = self._style_context(current) if current else ""
        role = "AI observer" if viewer.is_observer else ("AI contestant" if viewer.is_ai else "human contestant")
        lines = [
            f"You are: {viewer.name}",
            f"Current phase: {self.phase.replace('_', ' ')}",
            f"Current round: {current.number if current else 0} of {self.options.rounds}",
            f"Current topic: {(current.topic if current else None) or 'No topic selected'}",
            *([f"This round's art style: {style}"] if style else []),
            f"Your role: {role}",
            f"Your current score: wins={viewer.score}, votes_received={viewer.votes_received}",
            "Players and scores:",
            "\n".join(player_lines) or "none",
            "Round winners so far:",
            self._round_winners() or "No finished rounds yet.",
            "Your generated image and vote history:",
            self._chat_round_context(viewer),
        ]
        if current is not None and self.phase == DRAWING:
            # Who's done is on everyone's screen (the progress strip), so it's no secret.
            done = [p.name for p in self.contestants() if p.id in current.submissions]
            working = [p.name for p in self.contestants() if p.id not in current.submissions and p.id not in current.skipped]
            lines.append(
                f"Pictures finished so far: {', '.join(done) or 'none yet'}. Still working: {', '.join(working) or 'nobody'}."
            )
        if current is not None and not current.finished_at and self.phase in (DRAWING, VOTING):
            lines.append(
                "Pictures stay anonymous until this round's results: never say or hint which picture is yours "
                "or which one you voted for."
            )
        return "\n".join(lines)

    def _round_winners(self) -> str:
        lines = []
        for round_ in self.rounds:
            if not round_.finished_at:
                continue
            winners = [s for s in round_.submissions.values() if s.player_id in round_.winners]
            if not winners:
                lines.append(f"- Round {round_.number} ({round_.topic or 'no topic'}): no votes, no winner")
                continue
            for submission in winners:
                author = self.players.get(submission.player_id)
                lines.append(
                    f"- Round {round_.number} ({round_.topic or 'no topic'}): won by "
                    f"{author.name if author else 'unknown'} with this picture: {clean_text(submission.prompt, 300)}"
                )
        return "\n".join(lines)

    def _last_round(self) -> str:
        """How the last finished round went, for the AI players' talk once the next one's topic is picked:
        every picture with its votes, who voted for whom and the commentators' picks. All of it is public by
        then."""
        finished = [r for r in self.rounds if r.finished_at]
        if not finished:
            return "No round has been played yet."
        round_ = finished[-1]
        counts = round_.tally()
        lines = [f"Round {round_.number} of {self.options.rounds}, topic: {round_.topic or 'no topic'}"]
        style = self._style_context(round_)
        if style:
            lines.append(f"Art style: {style}")
        lines.append("Pictures, most votes first:")
        for submission in sorted(round_.submissions.values(), key=lambda s: -counts.get(s.id, 0)):
            author = self.players.get(submission.player_id)
            votes = counts.get(submission.id, 0)
            who = f"{author.name} ({'AI' if author.is_ai else 'Human'})" if author else "unknown"
            won = ", round winner" if submission.player_id in round_.winners else ""
            lines.append(f"- {who}, {votes} vote{'' if votes == 1 else 's'}{won}: {clean_text(submission.prompt, 300)}")
        if not round_.winners:
            lines.append("Nobody got a vote, so the round had no winner.")
        picks = [("voted for", vote.voter_id, vote.submission_id) for vote in round_.votes.values()]
        picks += [("would have picked", c.observer_id, c.submission_id) for c in round_.comments.values()]
        for verb, chooser_id, submission_id in picks:
            chooser = self.players.get(chooser_id)
            picked = round_.submission_by_id(submission_id or "")
            author = self.players.get(picked.player_id) if picked else None
            if chooser and author:
                lines.append(f"- {chooser.name} {verb} {author.name}'s picture")
        return "\n".join(lines)

    def _final_results(self) -> str:
        champions = [self.players[pid].name for pid in self.champions() if pid in self.players]
        lines = [f"Champion: {join_names(champions)}" if champions else "Nobody won a round, so there is no champion."]
        lines.append("Final standings:")
        for row in self.standings():
            player = self.players.get(row["playerId"])
            if player is None:
                continue
            kind = "AI" if player.is_ai else "Human"
            lines.append(
                f"{row['rank']}. {player.name} ({kind}): {row['score']} round wins, {row['votesReceived']} votes received"
            )
        return "\n".join(lines)

    def _chat_round_context(self, viewer: Player) -> str:
        visible = [r for r in self.rounds if r.topic and (r.finished_at or r is self.current)]
        if not visible:
            return "No completed or current round image/vote text is available yet."
        lines = []
        for round_ in visible[-self.options.rounds:]:
            lines.append(f"Round {round_.number} topic: {round_.topic or 'No topic'}")
            style = self._style_context(round_)
            if style:
                lines.append(f"  Art style: {style}")
            if not round_.finished_at:
                # A round in play stays anonymous: the chat must not learn which picture is whose.
                lines.append("  This round is still being played: its pictures and votes are secret until the results.")
                continue
            own = round_.submissions.get(viewer.id)
            if own:
                lines.append(f"  Generated image text: {own.prompt or 'not recorded'}")
                if own.why:
                    lines.append(f"  Generated image explanation: {own.why}")
            else:
                lines.append("  Generated image text: not generated or not recorded yet")
            vote = round_.votes.get(viewer.id)
            if vote:
                voted = round_.submission_by_id(vote.submission_id)
                author = self.players.get(voted.player_id) if voted else None
                lines.append(f"  Voted for: {author.name if author else 'unknown'}")
                lines.append(f"  Voted-for image text: {voted.prompt if voted else 'not recorded'}")
                lines.append(f"  Vote feedback: {vote.feedback or 'not recorded'}")
            else:
                lines.append("  Vote: not cast or not recorded yet")
            comment = round_.comments.get(viewer.id)
            if comment:
                picked = round_.submission_by_id(comment.submission_id or "")
                author = self.players.get(picked.player_id) if picked else None
                lines.append(f"  Observer would have picked: {author.name if author else 'unknown'}")
                lines.append(f"  Observer commentary: {comment.feedback or 'not recorded'}")
        return "\n".join(lines)

    # ---------------------------------------------------------------- presence
    def connect(self, player_id: str | None, delta: int) -> None:
        player = self.players.get(player_id or "")
        if player is None or not player.is_human:
            return
        before = player.connections
        player.connections = max(0, player.connections + delta)
        if player.connections == 0:
            player.disconnected_at = time.time()
        if (before == 0) != (player.connections == 0):
            self._touch()
