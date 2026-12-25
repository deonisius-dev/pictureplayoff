"""The Lounge: where people hang out with AI characters outside the games, and create pictures.

Someone opens the Lounge and creates pictures on their own (Photorealistic, "Your own words" or any style in the
library, with anyone from People, exactly as a player's own picture in a game), or invites AI characters over: up to
``MAX_GUESTS`` at a time, each saying hello as it comes in. The characters talk the way people do in a group chat (the
chat's director, ``ai.chatter``, picks who speaks): one or two answer whatever the person says (every one the person
names, and all of them when it's said to everyone), in character and in short lines, each reading what was said before
it, and one or two react to each new picture (they see it, as the AI judges of a game do). While the Lounge page is
open, the get-together doesn't go dead either: once it has been quiet for a while, a character says something on its
own, mostly to another character (``_idle_talk``), a few times until the person does something again.
A character also paints the pictures the person asks it for, from the picture form or just by asking in the chat
(``agents.lounge_reply``'s ``paint``): it writes the description itself (``agents.write_lounge_scene``), in its own
favorite style unless another one was picked, and shows it with a few words.
The person can also create an art style there for the style library (the same custom style the Art page makes, with
AI's description and example picture): once it's ready, every character reacts to it, seeing its example picture and
reading its description (``agents.lounge_style``), and a character asked to paint in it by name does.
Any picture can get music of its own, the way a game picture gets it (``agents.write_music``, then the music model):
by itself with the Music option on, with the picture's button, or when a character is asked for it in the chat. Its
maker can also ask for a short movie of it, the way a game's winning picture gets its highlight video (``game.videos``:
AI plans it, then the video model makes it), with the picture's Create movie. With
AI voices on, the characters' lines are read aloud in their voices (made as in a game), the first time the browser asks
for one. How much the characters talk is the conversation's Chattiness (Quiet, Normal or Chatty), as in a game.
No game is being played: no rounds, votes or scores, and the prompts say so (``ai_lounge_*``).

A conversation belongs to the browser that started it (its session) and is kept in the database until it's ended, so a
restart doesn't lose it. Ending it, or leaving it quiet for ``IDLE_HOURS``, has every character there write a diary of
it (``MemoryService.lounge_over``), which it remembers from then on with its diary of the games; a character that goes
home earlier writes its diary then. The conversation is forgotten once the diaries are written (an ended one waits in
the database until then, so a restart still gets them written). Each guest is a copy of its character as it was when
it came in, so editing or deleting the character later doesn't touch the conversation.

The pictures stay in the Gallery's Lounge section after the conversation, with their music (the table keeps the name of
the Studio, which the Lounge replaced: its pictures are the Lounge's now). A picture belongs to the browser that made it:
that browser sees it while it's being painted, may add music to it and may delete it, and so may an admin. Everyone else
only sees finished pictures. Who painted a picture is shown when it was a character; the person's name never is.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from . import config, costs
from .ai import agents, chatter
from .ai.audio_tags import calm_opening_sounds
from .alphabets import language_of_name
from .content import prompts
from .content.art_styles import ArtStyle
from .db.repos import MOVIE_STOPPED, MUSIC_STOPPED, LoungeRepo
from .events import PICTURES, EventHub, lounge_topic
from .game import videos
from .game.models import ART_AI_PREFERRED, ART_DEFAULT, ART_FREE, ART_THEME, PLAYER_COLORS, ArtChoice
from .game.pictures import (
    MAX_RETRY_DELAY_SECONDS,
    PictureRequest,
    failure_message,
    paint,
    picture_request,
    too_many_people,
)
from .game.room import (
    FREESTYLE,
    MUSIC_ATTEMPTS,
    MUSIC_RETRY_DELAY_SECONDS,
    PHOTOREALISTIC,
    QUOTE_RECENT_SECONDS,
    SIGNATURE_STYLE,
    VIDEO_RETRY_DELAY_SECONDS,
    VOICE_RETRY_DELAY_SECONDS,
    art_name,
    music_failure,
    stored_music_error,
    voice_failure,
)
from .i18n import Msg, stored
from .library import ArtStyleService, CharacterService, LibraryError, PeopleService
from .media import MediaStore, audio_suffix
from .memory import Acquaintance, MemoryService, acquaintances, day
from .providers import (
    PROVIDER_LABELS,
    ContentBlocked,
    ImageInput,
    ProviderError,
    ProviderNotConfigured,
    ProviderRegistry,
    TransientProviderError,
    VideoIdea,
    VideoPerson,
    VideoProvider,
    VideoRequest,
    VoiceNotFound,
    person_alt,
)
from .providers.base import music_feel
from .providers.problems import explain
from .providers.queue import MUSIC, SPEECH
from .settings import SettingsService
from .util import clean_line, clean_text, dumps, loads, new_id, now_iso

if TYPE_CHECKING:
    from .game.manager import RoomManager

log = logging.getLogger(__name__)

MAX_GUESTS = 6  # characters in one conversation at a time
MAX_PAINTING = 3  # pictures one browser has painted at the same time (more wait their turn)
MAX_WAITING = 6  # pictures one browser may have on their way at once (waiting, being written or painted)
MAX_LINES = 300  # kept per conversation; the oldest go first
TRANSCRIPT_LINES = 30  # how much of the conversation the characters read (short lines), like the AI players in a game
DIGEST_LINES = 80  # how much of it a character's diary is written from
PICTURES_LISTED = 8  # the newest pictures the characters are told about
PEOPLE_LISTED = 40  # the most people a character's picture prompt lists
REACT_TO = 3  # the most new pictures one reaction looks at
LONG_LINE_SECONDS = 30.0  # a long line said this recently makes the next one short
IDLE_HOURS = 24.0  # a conversation nobody touched for this long is over: its characters write their diaries
VOICE_WAIT_SECONDS = 30.0  # with AI voices on, a character's next line waits this long at most for its voice to be ready
SWEEP_SECONDS = 600.0
HOST_ID = "host"  # the person whose conversation it is, as the author of their messages
HOST_COLOR = PLAYER_COLORS[0]
WORKING = ("queued", "generating")  # a character still being created (or created again)
MEDIA_FOLDER = "lounge"
READY = "ready"
ERROR = "error"
UNFINISHED = ("queued", "writing", "painting")
OWN_STYLE = "own"  # what the browser sends for a character's own favorite style
STYLES_LISTED = 8  # the newest art styles created here the characters are told about
# The characters' own talk while it's quiet (``LoungeService._idle_talk``). It only runs while a Lounge page of the
# browser is open, and stops after a few lines until the person does something again, so the characters never talk on
# and on to an empty room (each line is an AI request). How many is at Normal Chattiness (``chatter.count``).
IDLE_TICK_SECONDS = 1.0  # how often they check whether it has been quiet long enough (``chatter.lounge_quiet``)
IDLE_LINES = 3  # lines the characters start on their own, at most, until the person does something again
IDLE_LINES_ALONE = 1  # with one character there: it picks the talk up once, then waits for the person
IDLE_TO_HOST = 1  # of those lines, at most this many are said to the person: the characters mostly talk among themselves
# What a line said on its own is for, and how often: to another character, to the person, about the pictures made
# here, or to everyone.
IDLE_WEIGHTS = {"guest": 0.55, "host": 0.15, "pictures": 0.15, "room": 0.15}
# With AI voices on, the page reads the lines aloud one after another, so the quiet starts once they've been heard:
# about this long for each line to start (its clip is made first), and for each of its words.
SPOKEN_START_SECONDS = 1.5
SPOKEN_WORD_SECONDS = 0.4

# Lines: a message (""), a character's hello, a picture (by the person or a character, with its card), an art style
# the person created (with its card), or a note from the Lounge itself: a character went home, or its picture has to wait.
HELLO = "hello"
PICTURE = "picture"
STYLE = "style"
WENT_HOME = "home"
BUSY = "busy"
NOTES = (WENT_HOME, BUSY)


def note_text(kind: str, name: str) -> Msg:
    """A note from the Lounge itself, about the character called ``name``."""
    if kind == WENT_HOME:
        return Msg("{name} went home.", name=name)
    return Msg("{name} has to wait: too many pictures are on their way.", name=name)
# What the characters are asked for: hellos (of the ones who just came in), replies to the latest messages,
# reactions to the newest pictures and to the art styles created here, and lines said on their own when it has gone
# quiet. The chat's director (ai/chatter.py) plans who says each line; a hello goes first, then answers to the person,
# then reactions, then the characters' own talk.
REPLY = "reply"
REACT = "react"
REACT_STYLE = "react-style"
IDLE = "idle"
PRIORITIES = {HELLO: 30, REPLY: 10, REACT: 5, REACT_STYLE: 5, IDLE: 1}
CAPS = {
    HELLO: "lounge_hello", REPLY: "lounge_reply", REACT: "lounge_picture", REACT_STYLE: "lounge_style", IDLE: "lounge_idle",
}
AIMS = {HELLO: "lounge_hello", REACT: "lounge_picture", REACT_STYLE: "lounge_style"}


def stored_picture_error(text: str | None) -> str:
    """A picture's saved error message, ready to translate (see ``i18n.stored``)."""
    return stored(
        text,
        "The picture could not be created: {detail}",
        "Unexpected error: {detail}",
        "The AI's safety filter blocked the finished picture. Try again, or describe it a little differently. "
        "Flagged as: {detail}",
        "The AI's safety filter blocked this prompt. Try describing it differently. Flagged as: {detail}",
    )


# A picture's movie (``LoungeService.add_movie``): being made, ready to watch, or why it couldn't be made.
MAKING = "generating"
FAILED = "failed"


def movie_failure(exc: BaseException, provider: str) -> str:
    """Why a picture's movie couldn't be made, as its maker reads it (read back from the database:
    ``stored_movie_error``): a plain sentence when the AI's key is what stands in the way."""
    if isinstance(exc, ContentBlocked):
        return Msg("The AI's safety filter refused this movie. Try again, or make a movie of another picture.")
    if provider == "custom_videos" and exc.args and isinstance(exc.args[0], Msg):
        return exc.args[0]  # a custom AI's errors say what happened already ("Your custom AI can't reach …")
    if getattr(exc, "problem", ""):
        return explain(exc, provider)
    if isinstance(exc, TransientProviderError):
        return Msg("The AI that makes the movies was too busy. Try again in a minute.")
    return Msg("The movie couldn't be made: {detail}", detail=str(exc)[:300] or type(exc).__name__)


def stored_movie_error(text: str | None) -> str:
    """Why a picture's movie couldn't be made, read back from the database, translated where it can be."""
    return stored(text, "The movie couldn't be made: {detail}")


# ====================================================================== state
@dataclass
class Guest:
    """A character in the Lounge: a copy of it as it was when it came in. Its id is its character's (a character
    comes once at a time), and it stays after it went home (``present``), for its lines' name and face."""

    id: str
    name: str
    description: str
    background: str
    art_style: str
    avatar_rel: str
    color: str
    since: str  # when it first came into this conversation: its diary covers what happened from then
    present: bool = True
    voice_id: str | None = None
    voice_profile: dict[str, str] | None = None  # agents.VoiceProfile.details(), for its lines' audio tags
    voice_state: str = ""  # "working" while its voice is made, "ready", "none" (no room or it failed), "" (voices off)
    speaks: str = ""  # the language its character speaks (set from its name's alphabet when it was made)
    # What it remembers of earlier games and get-togethers, worked out before its next line (None: not yet). Worked out
    # anew when someone comes or goes, since it lists the people here.
    memory: str | None = None

    @property
    def character_id(self) -> str:
        return self.id

    def saved(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("memory")
        return data

    @classmethod
    def load(cls, data: dict[str, Any]) -> Guest:
        known = {name: data[name] for name in cls.__dataclass_fields__ if name in data and name != "memory"}
        return cls(**known)

    def voice(self) -> agents.VoiceProfile | None:
        return agents.VoiceProfile.from_details(self.voice_profile) if self.voice_profile is not None else None

    def language(self, chosen: str = "") -> str:
        """What it talks and writes in: the Lounge's language (``chosen``), else the one its character speaks."""
        return chosen or self.speaks or language_of_name(self.name)


@dataclass
class LoungeLine:
    id: str
    seq: int
    author_id: str
    author_name: str
    text: str
    kind: str = ""
    speech: str = ""  # a character's line with its audio tags, for its voice only
    picture_id: str | None = None
    audio_rel: str | None = None  # the line read aloud, once the browser asked for it
    created_at: str = field(default_factory=now_iso)
    style_id: str | None = None  # an art style the person created here (its text is the style's name)


@dataclass
class Lounge:
    id: str
    owner: str
    host_name: str
    language: str  # the language the characters speak; empty: each one the language of its name
    voices: bool = False
    music: bool = False
    chattiness: str = chatter.NORMAL  # how much the characters talk (chatter.CHATTINESS), one setting for all of them
    guests: list[Guest] = field(default_factory=list)
    lines: list[LoungeLine] = field(default_factory=list)
    created_at: str = field(default_factory=now_iso)
    # Not kept in the database: what's going on right now.
    responder_id: str | None = None  # the character writing its line right now
    version: int = 0
    queue: list[chatter.Step] = field(default_factory=list)  # the lines the director planned, said by ``task``
    task: asyncio.Task | None = None
    wake: asyncio.Event | None = None  # wakes ``task`` when a line is planned
    seq: int = 0
    exchange: int = 0  # the last exchange started (a message and its answers, a reaction)
    exchanges: dict[int, list[tuple[str, str]]] = field(default_factory=dict)  # its lines so far: (who, which line)
    spoke_at: dict[str, float] = field(default_factory=dict)  # when each character's last line was said
    last_speaker: str = ""
    next_line_at: float = 0.0  # the next character's line comes no sooner than this (time.time())
    last_words: int = 0  # how long the last character's line was: a long one is followed by a short one
    last_line_at: float = 0.0  # when it was said
    reacted: set[str] = field(default_factory=set)  # pictures and styles the characters reacted to (or that need none)
    voice_tasks: dict[str, asyncio.Task] = field(default_factory=dict)
    voice_failures: dict[str, str] = field(default_factory=dict)
    voice_setup: dict[str, asyncio.Task] = field(default_factory=dict)  # guest id -> its voice being made ready
    idle_task: asyncio.Task | None = None  # the characters' own talk while it's quiet (``LoungeService._idle_talk``)
    # The lines they started on their own since the person last did something: (aim, whom to). None: the person did
    # nothing since the server started, so the characters wait for them.
    idle_said: list[tuple[str, str]] | None = None
    quiet_since: float = 0.0  # when the last line came (anyone's), or a Lounge page opened: the quiet counts from then
    heard_until: float = 0.0  # with AI voices on, about when the lines said so far have been read aloud
    ended: bool = False

    def here(self) -> list[Guest]:
        return [guest for guest in self.guests if guest.present]

    def guest(self, guest_id: str | None) -> Guest | None:
        return next((guest for guest in self.guests if guest.id == guest_id), None)

    def next_seq(self) -> int:
        return (self.lines[-1].seq + 1) if self.lines else 1

    def options(self) -> dict[str, Any]:
        return {"voices": self.voices, "music": self.music, "chattiness": self.chattiness}


@dataclass
class Commission:
    """A picture a character paints for the person: what they asked for, who they picked for it and in which style
    (``style_name``: "" for the character's own), with everything the character needs from the conversation."""

    guest: Guest
    host_name: str
    language: str
    request: str
    picked: list[str]
    style_name: str = ""
    people: list[str] = field(default_factory=list)  # who the picture can show
    pictured: dict[str, tuple[str, str]] = field(default_factory=dict)  # the characters here: name -> (description, portrait)
    styles: dict[str, str] = field(default_factory=dict)  # the art styles created here that can paint: name -> style id


class LoungePeople:
    """Who a picture in the Lounge can show, for ``game.pictures.picture_request``: someone from People with their
    photos, or one of the characters there with its portrait (``pictured``: name -> (description, portrait))."""

    def __init__(self, people: PeopleService, media: MediaStore, pictured: dict[str, tuple[str, str]]):
        self.people = people
        self.media = media
        self.pictured = pictured

    def references(self, names: Iterable[str]) -> list[tuple[str, str, list[ImageInput]]]:
        found: list[tuple[str, str, list[ImageInput]]] = []
        for name in names:
            character = self.pictured.get(name)
            if character is None:
                found += self.people.references([name])
                continue
            description, portrait = character
            try:
                portrait_input = ImageInput.from_path(self.media.path(portrait), person_alt(name, description))
                found.append((name, description, [portrait_input]))
            except OSError as exc:  # a portrait that went missing never stops the picture
                log.warning("Skipping %s's portrait: %s", name, exc)
        return found


# ===================================================================== digest
def conversation_digest(
    lounge: Lounge, guest: Guest, pictures: list[dict[str, Any]], styles: list[dict[str, Any]] | None = None
) -> str:
    """A conversation in the Lounge as ``guest``'s diary prompt tells it: who was there, the pictures made, the art
    styles created (``styles``: their rows in the style library) and what was said, from when it came in. "you" is the
    guest."""

    def who(author_id: str, name: str) -> str:
        if author_id == guest.id:
            return f"{name} (you)"
        return name

    people = [f"{lounge.host_name or 'The host'} (Human, the host)"] + [
        f"{other.name} (you)" if other is guest else f"{other.name} (AI)" for other in lounge.guests
    ]
    lines = [f"Met in the PicturePlayoff Lounge on {day(guest.since)}.", f"Who was there: {', '.join(people)}"]
    made = [row for row in pictures if row["status"] == READY and (row["created_at"] or "") >= guest.since]
    if made:
        lines.append("Pictures made:")
        for row in made:
            if row["character_id"]:
                painter = who(row["character_id"], row["painter_name"])
                head = f"- {painter} painted a picture for {lounge.host_name or 'the host'}"
                if row["request"]:
                    head += f", who asked for: {clean_text(row['request'], 160)}"
            else:
                head = f"- {lounge.host_name or 'The host'} created a picture"
            music = loads(row["music_idea"], {}) if row["music_status"] == READY else {}
            extra = f", with music: {music.get('title')}" if music.get("title") else ""
            lines.append(f"{head}: {clean_text(row['prompt'], 200)}{extra}")
    created = {line.style_id for line in lounge.lines if line.kind == STYLE and line.created_at >= guest.since}
    styled = [row for row in styles or [] if row["id"] in created and row["prompt"]]
    if styled:
        lines.append("Art styles created for the style library:")
        for row in styled:
            look = _look(row, 200)
            lines.append(f"- {lounge.host_name or 'The host'} created {row['name']}" + (f": {look}" if look else ""))
    said = [line for line in lounge.lines if line.created_at >= guest.since and line.text.strip()]
    if said:
        lines += ["", "What was said, oldest to newest:"]
        for line in said[-DIGEST_LINES:]:
            if line.kind in NOTES:
                lines.append(f"[{line.text}]")
            elif line.kind == STYLE:
                lines.append(f"[{lounge.host_name or 'The host'} created a new art style: {line.text}]")
            else:
                lines.append(f"{who(line.author_id, line.author_name)}: {clean_text(line.text, 300)}")
    return "\n".join(lines)


# ==================================================================== service
class LoungeService:
    def __init__(
        self,
        repo: LoungeRepo,
        characters: CharacterService,
        people: PeopleService,
        art_styles: ArtStyleService,
        media: MediaStore,
        providers: ProviderRegistry,
        settings: SettingsService,
        hub: EventHub,
        memories: MemoryService | None = None,
    ):
        self.repo = repo
        self.characters = characters
        self.people = people
        self.art_styles = art_styles
        self.media = media
        self.providers = providers
        self.settings = settings
        self.hub = hub
        self.memories = memories  # what each character remembers of the games and conversations it had
        self.rooms: RoomManager | None = None  # set by the context: the characters in open games keep their voices
        self._lounges: dict[str, Lounge] = {}  # the conversations loaded, by owner (the browser's session hash)
        self._jobs: dict[str, asyncio.Task] = {}  # picture id -> its painting
        self._music: dict[str, asyncio.Task] = {}  # picture id -> its music being composed
        self._movies: dict[str, asyncio.Task] = {}  # picture id -> its movie being made
        self._slots: dict[str, asyncio.Semaphore] = {}  # owner -> its pictures being painted
        self._last_options: dict[str, dict[str, Any]] = {}  # owner -> the options of its last conversation
        self._watching: dict[str, int] = {}  # owner -> its Lounge pages open now (their live connections, web/sse.py)
        self._tasks: set[asyncio.Task] = set()
        self._janitor: asyncio.Task | None = None
        self._recover()

    # ---------------------------------------------------------------- start
    def _recover(self) -> None:
        """Pictures a restart interrupted say so, so they can be tried again, and so do music and movies that weren't
        finished."""
        for row in self.repo.working():
            message = Msg("This picture wasn't finished because PicturePlayoff was closed. Press Try again.")
            self.repo.update(row["id"], status=ERROR, error=message)
        for row in self.repo.composing():
            self.repo.update(row["id"], music_status="failed", music_error=str.__str__(MUSIC_STOPPED))
        for row in self.repo.filming():
            self.repo.update(row["id"], video_status=FAILED, video_error=str.__str__(MOVIE_STOPPED))

    def start(self) -> None:
        """Once the server runs: conversations that ended get their diaries written, and quiet ones end."""
        if self._janitor is None:
            self._janitor = asyncio.create_task(self._sweep_forever())

    async def _sweep_forever(self) -> None:
        try:
            for row in self.repo.ended():
                self._finish_ended(row)
            while True:
                await self.sweep()
                await asyncio.sleep(SWEEP_SECONDS)
        except asyncio.CancelledError:
            raise
        except Exception:  # the Lounge keeps working without its janitor
            log.exception("The Lounge's janitor stopped")

    async def sweep(self, now: float | None = None) -> None:
        """Conversations nobody touched for ``IDLE_HOURS`` are over: their characters write their diaries."""
        cutoff = (now or time.time()) - IDLE_HOURS * 3600
        for row in self.repo.lounges():
            if _stamp(row["updated_at"]) < cutoff:
                lounge = self._lounges.get(row["owner"])
                if lounge is not None and lounge.task is not None and not lounge.task.done():
                    continue  # a character is still writing
                await self.end(row["owner"])

    async def shutdown(self) -> None:
        if self._janitor is not None:
            self._janitor.cancel()
        tasks = [*self._jobs.values(), *self._music.values(), *self._movies.values(), *self._tasks]
        for lounge in self._lounges.values():
            lounge.ended = True
            tasks += [task for task in (lounge.task, lounge.idle_task, *lounge.voice_tasks.values()) if task is not None]
        self._lounges.clear()
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _spawn(self, coro: Any, name: str) -> asyncio.Task:
        task = asyncio.create_task(coro, name=f"lounge-{name}")
        self._tasks.add(task)

        def done(finished: asyncio.Task) -> None:
            self._tasks.discard(finished)
            if not finished.cancelled() and finished.exception() is not None:
                log.error("A Lounge task failed (%s)", name, exc_info=finished.exception())

        task.add_done_callback(done)
        return task

    # ---------------------------------------------------------------- views
    def view(self, owner: str | None) -> dict[str, Any] | None:
        """The browser's conversation as it sees it, or None when it has none."""
        lounge = self._get(owner)
        return self.public(lounge) if lounge else None

    def public(self, lounge: Lounge) -> dict[str, Any]:
        """A conversation for its own browser. Whose it is (the session) is never in it."""
        rows = self.repo.pictures_of(lounge.id)
        voiced = {guest.id for guest in lounge.guests if lounge.voices and guest.voice_id}
        return {
            "id": lounge.id,
            "me": {"id": HOST_ID, "name": lounge.host_name, "color": HOST_COLOR},
            "language": lounge.language,
            "options": lounge.options(),
            "guests": [
                {
                    "id": guest.id,
                    "characterId": guest.id,
                    "name": guest.name,
                    "description": guest.description,
                    "avatarUrl": self.media.url(guest.avatar_rel) if guest.avatar_rel else "",
                    "color": guest.color,
                    "here": guest.present,
                    "voice": guest.voice_state if lounge.voices else "",
                }
                for guest in lounge.guests
            ],
            "messages": [
                {
                    "id": line.id,
                    "authorId": line.author_id,
                    "authorName": line.author_name,
                    "text": note_text(line.kind, line.author_name) if line.kind in NOTES else line.text,
                    "kind": "note" if line.kind in NOTES else line.kind,
                    "pictureId": line.picture_id,
                    "styleId": line.style_id,
                    "style": self._style_view(line.style_id) if line.kind == STYLE else None,
                    "voice": line.author_id in voiced and line.kind not in NOTES and line.kind != STYLE and bool(line.text),
                    "audioUrl": self.media.url(line.audio_rel) if line.audio_rel else "",
                    "createdAt": line.created_at,
                }
                for line in lounge.lines
            ],
            "pictures": [self.picture_view(row, lounge.owner) for row in rows],
            "responderId": lounge.responder_id,
            "version": lounge.version,
        }

    def picture_view(self, row: dict[str, Any], viewer: str | None, admin: bool = False) -> dict[str, Any]:
        """One picture as a browser sees it: who made it is never shown (only whether it was this browser), and who
        painted it only when it was a character."""
        mine = bool(viewer) and row["owner"] == viewer
        style = self.art_styles.get(row["art_style_id"]) if row["art_style_id"] else None
        urls = self.media.image_urls(row["image_path"]) if row["image_path"] else {"imageUrl": "", "displayUrl": "", "thumbUrl": ""}
        music_status = row["music_status"] or ""
        idea = loads(row["music_idea"], {}) if music_status == READY else {}
        movie_status = row["video_status"] or ""
        can_movie = (mine or admin) and row["status"] == READY and movie_status in ("", FAILED)
        return {
            "id": row["id"],
            "prompt": row["prompt"],
            "request": row["request"] or "",
            "why": row["why"] or "",
            "people": loads(row["people_refs"], []),
            "art": {"mode": row["art_style_mode"], "styleId": row["art_style_id"], "name": art_name(row["art_style_name"], style)},
            "painter": {"name": row["painter_name"], "characterId": row["character_id"]} if row["character_id"] else None,
            "status": row["status"],
            "error": stored_picture_error(row["error"]),
            "createdAt": row["created_at"],
            "mine": mine,
            "canDelete": mine or admin,
            "canMusic": (mine or admin) and row["status"] == READY and music_status in ("", "failed"),
            "musicStatus": music_status,
            "musicUrl": self.media.url(row["music_path"]) if music_status == READY and row["music_path"] else "",
            "musicFeel": music_feel(idea) if music_status == READY and row["music_path"] else {},
            "musicTitle": str(idea.get("title") or "") if music_status == READY else "",
            "musicError": stored_music_error(row["music_error"]) if music_status == "failed" else "",
            # Its movie (add_movie): being made, ready to watch, or why it couldn't be made. Its maker may ask for one,
            # told first what it takes (``movie``: its length, the AI that makes it and about what it costs).
            "canMovie": can_movie,
            "movieStatus": movie_status,
            "movieUrl": self.media.url(row["video_path"]) if movie_status == READY and row["video_path"] else "",
            "movieError": stored_movie_error(row["video_error"]) if movie_status == FAILED else "",
            "movie": self.movie_terms(len(loads(row["people_refs"], []))) if can_movie else None,
            "canDeleteMovie": (mine or admin) and movie_status == READY and bool(row["video_path"]),
            **urls,
        }

    def list_pictures(
        self, viewer: str | None, *, mine: bool = False, limit: int = 48, offset: int = 0, admin: bool = False,
    ) -> dict[str, Any]:
        """Finished pictures, newest first: everyone's, or (``mine``) this browser's."""
        if mine and not viewer:
            return {"pictures": [], "total": 0}
        owner = viewer if mine else None
        rows = self.repo.list(owner, True, limit, offset)
        return {"pictures": [self.picture_view(row, viewer, admin) for row in rows], "total": self.repo.count(owner, True)}

    def get_picture(self, picture_id: str) -> dict[str, Any]:
        row = self.repo.get(picture_id)
        if row is None:
            raise LibraryError("That picture no longer exists.")
        return row

    def characters_in_use(self) -> set[str]:
        """The characters in a conversation going on: their voices stay when a voice slot is needed."""
        used = {guest.id for lounge in self._lounges.values() for guest in lounge.here()}
        for row in self.repo.lounges():
            if row["owner"] not in self._lounges:
                used |= {str(data.get("id")) for data in loads(row["guests"], []) if data.get("present")}
        return used

    def _protected(self) -> set[str]:
        in_games = self.rooms.characters_in_use(lounge=False) if self.rooms is not None else set()
        return in_games | self.characters_in_use()

    # ------------------------------------------------------------ loading
    def _get(self, owner: str | None) -> Lounge | None:
        if not owner:
            return None
        lounge = self._lounges.get(owner)
        if lounge is not None:
            return lounge
        row = self.repo.lounge_of(owner)
        if row is None:
            return None
        lounge = self._load(row)
        self._lounges[owner] = lounge
        return lounge

    def _load(self, row: dict[str, Any]) -> Lounge:
        options = loads(row["options"], {}) or {}
        lounge = Lounge(
            id=row["id"],
            owner=row["owner"],
            host_name=row["host_name"],
            language=row["language"],
            voices=bool(options.get("voices")),
            music=bool(options.get("music")),
            chattiness=chatter.chattiness(options.get("chattiness")),
            guests=[Guest.load(data) for data in loads(row["guests"], []) if isinstance(data, dict)],
            created_at=row["created_at"],
        )
        lounge.lines = [
            LoungeLine(
                id=line["id"], seq=line["seq"], author_id=line["author_id"], author_name=line["author_name"],
                text=line["text"], kind=line["kind"], speech=line["speech"], picture_id=line["picture_id"],
                audio_rel=line["audio"], created_at=line["created_at"], style_id=line["style_id"],
            )
            for line in self.repo.lines(lounge.id)
        ]
        lounge.reacted = {picture["id"] for picture in self.repo.pictures_of(lounge.id)}  # old news after a restart
        # So are the styles that were ready; one finished after the restart (Try again) still gets its reactions.
        lounge.reacted |= {row["id"] for row in self._style_rows(lounge) if row["status"] == READY}
        for guest in lounge.guests:
            if guest.voice_state == "working":
                guest.voice_state = ""  # made anew when it next matters
        return lounge

    def _ensure(self, owner: str, host_name: str = "", language: str | None = None) -> Lounge:
        """The browser's conversation, started now when it has none."""
        lounge = self._get(owner)
        if lounge is not None:
            if host_name and host_name != lounge.host_name:
                lounge.host_name = host_name
                self.repo.update_lounge(lounge.id, host_name=host_name)
            return lounge
        options = self._last_options.get(owner, {})
        lounge = Lounge(
            id=new_id(),
            owner=owner,
            host_name=host_name,
            language=clean_line(language or "", config.MAX_LANGUAGE_LENGTH),
            voices=bool(options.get("voices")) and self.providers.voice_ready(),
            music=bool(options.get("music")) and self.providers.music_ready(),
            chattiness=chatter.chattiness(options.get("chattiness")),
        )
        self.repo.insert_lounge(
            {
                "id": lounge.id,
                "owner": owner,
                "host_name": lounge.host_name,
                "language": lounge.language,
                "options": lounge.options(),
                "guests": [],
                "created_at": lounge.created_at,
                "updated_at": lounge.created_at,
            }
        )
        self._lounges[owner] = lounge
        return lounge

    def _save_guests(self, lounge: Lounge) -> None:
        self.repo.update_lounge(lounge.id, guests=[guest.saved() for guest in lounge.guests])

    def _changed(self, lounge: Lounge) -> None:
        lounge.version += 1
        self.hub.publish(lounge_topic(lounge.owner))

    def _add(
        self, lounge: Lounge, author_id: str, author_name: str, text: str, kind: str = "", speech: str = "",
        picture_id: str | None = None, style_id: str | None = None,
    ) -> LoungeLine:
        # A laugh or a sigh before its first words goes when one of the character's last lines opened with the same.
        if speech:
            speech = calm_opening_sounds(speech, [line.speech for line in lounge.lines if line.author_id == author_id])
        line = LoungeLine(
            new_id(), lounge.next_seq(), author_id, author_name, text, kind,
            speech if speech and speech != text else "", picture_id, style_id=style_id,
        )
        lounge.lines.append(line)
        self.repo.add_line(
            {
                "id": line.id, "lounge_id": lounge.id, "seq": line.seq, "author_id": line.author_id,
                "author_name": line.author_name, "kind": line.kind, "text": line.text, "speech": line.speech,
                "picture_id": line.picture_id, "style_id": line.style_id, "created_at": line.created_at,
            }
        )
        if len(lounge.lines) > MAX_LINES:
            del lounge.lines[:-MAX_LINES]
            self.repo.trim_lines(lounge.id, MAX_LINES)
        self.repo.update_lounge(lounge.id)  # it isn't quiet
        lounge.quiet_since = time.time()
        return line

    def _require(self, owner: str | None) -> Lounge:
        lounge = self._get(owner)
        if lounge is None:
            raise LibraryError("This conversation has ended. Start a new one.")
        return lounge

    # ---------------------------------------------------------------- guests
    def _character(self, character_id: str) -> dict[str, Any]:
        row = self.characters.get_row(character_id)
        if not row["background"] or row["status"] in WORKING:
            raise LibraryError(
                Msg("{name} isn't ready to chat yet. Wait until their portrait and personality are done.", name=row["name"])
            )
        return row

    def _color(self, lounge: Lounge) -> str:
        taken = {guest.color for guest in lounge.guests if guest.present}
        free = [color for color in PLAYER_COLORS[1:] if color not in taken]
        return free[0] if free else PLAYER_COLORS[1 + len(lounge.guests) % (len(PLAYER_COLORS) - 1)]

    async def invite(
        self, owner: str, name: str, character_ids: Iterable[str], language: str | None = None, skip_room: bool = False
    ) -> dict[str, Any]:
        """Characters come over: each says hello as it comes in. Starts the conversation when there's none. With AI
        voices on, the voice account must have room for their voices (``VoiceRoomNeeded``), unless ``skip_room``: then
        the ones there's no room for come without one."""
        host_name = clean_line(name, config.MAX_NAME_LENGTH)
        if not host_name:
            raise LibraryError("Enter your name first.")
        lounge = self._get(owner)
        here = {guest.id for guest in lounge.here()} if lounge else set()
        ids = [cid for cid in dict.fromkeys(str(value).strip() for value in character_ids or []) if cid and cid not in here]
        if not ids:
            raise LibraryError("Pick at least one AI character to invite.")
        if len(here) + len(ids) > MAX_GUESTS:
            raise LibraryError(
                Msg.plural(
                    MAX_GUESTS,
                    "Up to {count} character can be in the Lounge at a time.",
                    "Up to {count} characters can be in the Lounge at a time.",
                )
            )
        if not self.providers.text_ready():
            raise LibraryError(self.providers.missing_for_play())  # names the AI text, the first thing it checks
        rows = [self._character(cid) for cid in ids]
        voices = lounge.voices if lounge else bool(self._last_options.get(owner, {}).get("voices"))
        if voices and self.providers.voice_ready() and not skip_room:
            await self.characters.check_voice_room(ids, self._protected())
        lounge = self._ensure(owner, host_name, language)
        late = any(line.kind != HELLO for line in lounge.lines)
        stamp = now_iso()
        for row in rows:
            guest = lounge.guest(row["id"])
            portrait = row["portrait_image"] or ""
            if guest is None:
                guest = Guest(
                    id=row["id"], name=row["name"], description=row["description"] or "", background=row["background"],
                    art_style=row["art_style"] or "", avatar_rel=portrait, color=self._color(lounge), since=stamp,
                    speaks=self.characters.speaks(row),
                )
                lounge.guests.append(guest)
            else:  # back again: as the character is now, and its diary still covers it all
                guest.name, guest.description, guest.background = row["name"], row["description"] or "", row["background"]
                guest.art_style, guest.avatar_rel = row["art_style"] or "", portrait
                guest.speaks = self.characters.speaks(row)
                guest.color = self._color(lounge)
                guest.present = True
            guest.voice_state = ""
            if self.memories is not None:  # a diary of a game that has none yet, as when the character joins a game
                self.memories.catch_up(guest.id)
            self.characters.touch(guest.id)
        self._forget_memories(lounge)
        self._save_guests(lounge)
        if lounge.voices:
            for guest_id in ids:
                self._set_up_voice(lounge, lounge.guest(guest_id))
        self._queue(lounge, HELLO, tuple(ids), late=late)
        self._engaged(lounge)
        self._changed(lounge)
        return self.public(lounge)

    async def send_home(self, owner: str, guest_id: str) -> dict[str, Any]:
        """A character goes home: it writes its diary of the conversation so far."""
        lounge = self._require(owner)
        guest = lounge.guest(guest_id)
        if guest is None or not guest.present:
            raise LibraryError("That character isn't in the Lounge.")
        guest.present = False
        self._add(lounge, guest.id, guest.name, str.__str__(note_text(WENT_HOME, guest.name)), WENT_HOME)
        self._forget_memories(lounge)
        self._save_guests(lounge)
        self._remember(lounge, [guest], now_iso())
        self._changed(lounge)
        return self.public(lounge)

    @staticmethod
    def _forget_memories(lounge: Lounge) -> None:
        """Someone came or went: each character works out what it remembers about the people here anew."""
        for guest in lounge.guests:
            guest.memory = None

    async def update(
        self,
        owner: str,
        *,
        name: str | None = None,
        language: str | None = None,
        voices: bool | None = None,
        music: bool | None = None,
        chattiness: str | None = None,
        skip_room: bool = False,
    ) -> dict[str, Any]:
        """The conversation's options: the person's name, the language the characters speak, AI voices, music for every
        picture and how much the characters talk. Starts the conversation when there's none."""
        if chattiness is not None and chattiness not in chatter.CHATTINESS:
            raise LibraryError("Pick Quiet, Normal or Chatty.")
        if voices and not self.providers.voice_ready():
            if self.providers.custom_on():
                raise LibraryError(self.providers.custom.cant("voices"))
            raise LibraryError(Msg("AI voices need an ElevenLabs API key. Add it in Settings or switch voices off."))
        if music and not self.providers.music_ready():
            if self.providers.custom_on():
                raise LibraryError(self.providers.custom.cant("music"))
            raise LibraryError(Msg("Music needs an ElevenLabs API key. Add it in Settings or switch music off."))
        current = self._get(owner)
        if voices and not (current and current.voices) and current and current.here() and not skip_room:
            await self.characters.check_voice_room([guest.id for guest in current.here()], self._protected())
        lounge = self._ensure(owner, clean_line(name or "", config.MAX_NAME_LENGTH), language)
        if language is not None:
            lounge.language = clean_line(language, config.MAX_LANGUAGE_LENGTH)
        turned_on = bool(voices) and not lounge.voices
        if voices is not None:
            lounge.voices = voices
        if music is not None:
            lounge.music = music
        if chattiness is not None:
            lounge.chattiness = chattiness
        self._last_options[owner] = lounge.options()
        self.repo.update_lounge(lounge.id, language=lounge.language, options=lounge.options())
        if turned_on:
            for guest in lounge.here():
                self._set_up_voice(lounge, guest)
        elif voices is False:
            for task in lounge.voice_tasks.values():
                task.cancel()
        self._keep_talking(lounge)  # chattier than before: they may have a few more lines of their own
        self._changed(lounge)
        return self.public(lounge)

    async def say(self, owner: str, text: str) -> dict[str, Any]:
        """The person's message: the characters it names answer it, or else one or two of them (ai/chatter.py)."""
        lounge = self._require(owner)
        if not lounge.here():
            raise LibraryError("Invite someone first: there's nobody here to talk to.")
        cleaned = clean_text(text, None)[: config.MAX_CHAT_LENGTH].strip()
        if not cleaned:
            raise LibraryError("Type a message first.")
        line = self._add(lounge, HOST_ID, lounge.host_name, cleaned)
        self._queue(lounge, REPLY, trigger=line.id)
        self._engaged(lounge)
        self._changed(lounge)
        return self.public(lounge)

    async def end(self, owner: str | None) -> None:
        """The conversation is over: every character there writes its diary of it, and then it's forgotten (its
        pictures stay in the Gallery). A character still writing is stopped, and its line dropped."""
        lounge = self._get(owner)
        if lounge is None:
            return
        self._lounges.pop(lounge.owner, None)
        self._last_options[lounge.owner] = lounge.options()
        lounge.ended = True
        if lounge.idle_task is not None:
            lounge.idle_task.cancel()
        if lounge.task is not None and not lounge.task.done():
            lounge.task.cancel()
            await asyncio.gather(lounge.task, return_exceptions=True)
        for task in lounge.voice_tasks.values():
            task.cancel()
        ended_at = now_iso()
        self.repo.update_lounge(lounge.id, ended_at=ended_at)
        diaries = self._remember(lounge, lounge.here(), ended_at)
        self._spawn(self._forget_when_written(lounge.id, diaries), "forget")
        self._changed(lounge)  # its pages hear that it's over

    def _finish_ended(self, row: dict[str, Any]) -> None:
        """A conversation that ended before a restart: the diaries still missing are written, then it's forgotten."""
        lounge = self._load(row)
        waiting = [
            guest for guest in lounge.here()
            if self.memories is None or not self.memories.has_visit(guest.id, lounge.id)
        ]
        diaries = self._remember(lounge, waiting, row["ended_at"] or now_iso())
        self._spawn(self._forget_when_written(lounge.id, diaries), "forget")

    async def _forget_when_written(self, lounge_id: str, diaries: list[asyncio.Task]) -> None:
        if diaries:
            await asyncio.gather(*diaries, return_exceptions=True)
        self.repo.delete_lounge(lounge_id)
        self.media.delete_folder(f"{MEDIA_FOLDER}/{lounge_id}")  # its lines read aloud

    def _worth_remembering(self, lounge: Lounge, guest: Guest) -> bool:
        """Whether something happened while the guest was there: the person said something, or a picture was made."""
        return any(
            line.created_at >= guest.since and (line.author_id == HOST_ID or line.kind == PICTURE) for line in lounge.lines
        )

    def _remember(self, lounge: Lounge, guests: list[Guest], happened_at: str) -> list[asyncio.Task]:
        """The guests write their diaries of the conversation (the ones it was worth it for)."""
        if self.memories is None:
            return []
        pictures = self.repo.pictures_of(lounge.id)
        styles = self._style_rows(lounge)
        tasks = []
        for guest in guests:
            if not self._worth_remembering(lounge, guest):
                continue
            persona = agents.Persona(
                name=guest.name,
                seed=agents.seed_description(guest.name, guest.description),
                background=guest.background,
                language=guest.language(lounge.language),
            )
            digest = conversation_digest(lounge, guest, pictures, styles)
            tasks.append(self.memories.lounge_over(guest.id, lounge.id, persona, digest, happened_at))
        return tasks

    # -------------------------------------------------------------- pictures
    def _art(self, mode: str | None, style_id: str | None, painter: Guest | None) -> ArtChoice:
        """The style of a picture: what a person can pick for their own picture in a game (a library style,
        Photorealistic or "Your own words": no style instruction), and for a character's picture its own favorite style
        (the default) instead of "Your own words"."""
        if mode == ART_THEME:
            style = self.art_styles.get(style_id)
            if style is None:
                raise LibraryError("Pick a style from the style library first.")
            return ArtChoice(ART_THEME, style.id, style.name, style.prompt)
        if painter is not None:
            if mode == ART_DEFAULT:
                return ArtChoice(ART_DEFAULT, None, PHOTOREALISTIC)
            return ArtChoice(ART_AI_PREFERRED, None, SIGNATURE_STYLE)
        if mode == ART_FREE:
            return ArtChoice(ART_FREE, None, FREESTYLE)
        return ArtChoice(ART_DEFAULT, None, PHOTOREALISTIC)

    def _pictured(self, lounge: Lounge | None) -> dict[str, tuple[str, str]]:
        """The characters in the Lounge a picture can show, by their portraits: name -> (description, portrait). One
        called like someone in People stays out, since the name is that person's."""
        if lounge is None:
            return {}
        taken = {name.lower() for name in self.people.names()}
        pictured: dict[str, tuple[str, str]] = {}
        for guest in lounge.here():
            if guest.name.lower() in taken or not guest.avatar_rel or not self.media.exists(guest.avatar_rel):
                continue
            taken.add(guest.name.lower())
            pictured[guest.name] = (guest.description, guest.avatar_rel)
        return pictured

    def _people(self, names: Iterable[str] | None, pictured: dict[str, tuple[str, str]], strict: bool = True) -> list[str]:
        """The chosen people who can be in the picture (matched ignoring case), each once, in the order chosen: no more
        than the image model takes images (``ImageProvider.max_people``), as in a game. ``strict``: more is refused
        (the person picked them); otherwise the first ones are kept (a character picked them)."""
        known = {name.lower(): name for name in [*self.people.names(), *pictured]}
        selected: list[str] = []
        for name in names or []:
            match = known.get(str(name).strip().lower())
            if match and match not in selected:
                selected.append(match)
        limit = self.providers.image().max_people
        if len(selected) > limit:
            if strict:
                raise LibraryError(too_many_people(limit))
            selected = selected[:limit]
        return selected

    def _check_room(self, owner: str) -> None:
        if len(self.repo.working(owner)) >= MAX_WAITING:
            raise LibraryError(
                Msg.plural(
                    MAX_WAITING,
                    "You already have {count} picture on its way. Wait for it to finish.",
                    "You already have {count} pictures on their way. Wait for one to finish.",
                )
            )

    async def create_picture(
        self,
        owner: str,
        prompt: str,
        people: Iterable[str] | None,
        art_mode: str | None,
        art_style_id: str | None,
        painter: str | None = None,
        name: str = "",
        language: str | None = None,
    ) -> dict[str, Any]:
        """A new picture in the browser's conversation (started now when there's none): painted from the description as
        it is, or by a character there (``painter``), which writes the description from what was asked for (``prompt``),
        with the people picked in it."""
        cleaned = clean_text(prompt, None)[: config.MAX_PROMPT_LENGTH].strip()
        current = self._get(owner)
        guest = current.guest(painter) if current and painter else None
        if painter and (guest is None or not guest.present):
            raise LibraryError("That character isn't in the Lounge.")
        if not cleaned:
            raise LibraryError(
                Msg("Tell {name} what to paint first.", name=guest.name) if guest else Msg("Describe your picture first.")
            )
        art = self._art(art_mode, art_style_id, guest)
        pictured = self._pictured(current)
        names = self._people(people, pictured)
        self._check_room(owner)
        lounge = self._ensure(owner, clean_line(name, config.MAX_NAME_LENGTH), language)
        if guest is None:
            row = self._insert_picture(lounge, cleaned, names, art)
            self._add(lounge, HOST_ID, lounge.host_name, "", PICTURE, picture_id=row["id"])
            self._start_painting(row["id"], pictured)
        else:
            self._commission(lounge, guest, cleaned, names, art, pictured)
        self._engaged(lounge)
        self._changed(lounge)
        return self.public(lounge)

    async def first_picture(self, owner: str, prompt: str, provider_id: str = "") -> dict[str, Any]:
        """The setup page's first picture: painted at once by ``provider_id``'s picture model (else the AI chosen for
        pictures), Photorealistic with nobody in it, the proof that painting works. It's kept with this browser's
        pictures in the Gallery, and no conversation starts for it. Raises the provider's error when it couldn't be
        painted."""
        provider = self.providers.image_for(provider_id) if provider_id else self.providers.image()
        art = ArtChoice(ART_DEFAULT, None, PHOTOREALISTIC)
        request = picture_request(
            self.art_styles, LoungePeople(self.people, self.media, {}), prompt, [], art, provider.max_references,
            prompts.DEFAULT_ART_STYLE_SYSTEM_INSTRUCTION,
        )
        user_tag = hashlib.sha256(f"{self.settings.instance_secret}:lounge:{owner}".encode()).hexdigest()
        data = await paint(provider, request, user_tag=user_tag, who="the first picture")
        rel = await asyncio.to_thread(self.media.save_picture, data, MEDIA_FOLDER)
        picture_id, stamp = new_id(), now_iso()
        self.repo.insert(
            {
                "id": picture_id,
                "owner": owner,
                "prompt": prompt,
                "people_refs": [],
                "art_style_mode": art.mode,
                "art_style_id": None,
                "art_style_name": str.__str__(art.name),
                "status": READY,
                "image_path": rel,
                "created_at": stamp,
                "updated_at": stamp,
            }
        )
        self.hub.publish(PICTURES)
        return self.picture_view(self.get_picture(picture_id), owner)

    def _insert_picture(
        self, lounge: Lounge, prompt: str, names: list[str], art: ArtChoice, guest: Guest | None = None, request: str = ""
    ) -> dict[str, Any]:
        picture_id = new_id()
        stamp = now_iso()
        self.repo.insert(
            {
                "id": picture_id,
                "owner": lounge.owner,
                "prompt": prompt,
                "people_refs": names,
                "art_style_mode": art.mode,
                "art_style_id": art.style_id,
                "art_style_name": str.__str__(art.name),  # the English name, like a game's pictures
                "status": "writing" if guest is not None else "queued",
                "created_at": stamp,
                "updated_at": stamp,
                "lounge_id": lounge.id,
                "painter_name": guest.name if guest else "",
                "character_id": guest.id if guest else None,
                "request": request,
            }
        )
        if not lounge.here():
            lounge.reacted.add(picture_id)  # nobody to react to it
        return self.get_picture(picture_id)

    def _commission(
        self, lounge: Lounge, guest: Guest, request: str, picked: list[str], art: ArtChoice,
        pictured: dict[str, tuple[str, str]],
    ) -> None:
        """A character paints a picture for the person: it writes the description, then it's painted."""
        style_name = "" if art.mode == ART_AI_PREFERRED else ("Photorealistic" if art.mode == ART_DEFAULT else str.__str__(art.name))
        names = [*self.people.names(), *pictured][:PEOPLE_LISTED]
        job = Commission(
            guest=Guest.load(guest.saved()), host_name=lounge.host_name or "the host", language=lounge.language,
            request=request, picked=picked, style_name=style_name, people=names, pictured=pictured,
            styles=self._painting_styles(lounge),
        )
        row = self._insert_picture(lounge, "", picked, art, guest, request)
        self._add(lounge, guest.id, guest.name, "", PICTURE, picture_id=row["id"])
        self._start_painting(row["id"], pictured, job)

    def _start_painting(
        self, picture_id: str, pictured: dict[str, tuple[str, str]], job: Commission | None = None
    ) -> asyncio.Task:
        existing = self._jobs.get(picture_id)
        if existing is not None and not existing.done():
            return existing
        task = asyncio.create_task(self._paint(picture_id, pictured, job), name="lounge-paint")
        self._jobs[picture_id] = task
        task.add_done_callback(lambda done, pid=picture_id: self._jobs.pop(pid, None) if self._jobs.get(pid) is done else None)
        return task

    def _slot(self, owner: str) -> asyncio.Semaphore:
        if owner not in self._slots:
            self._slots[owner] = asyncio.Semaphore(MAX_PAINTING)
        return self._slots[owner]

    def _picture_changed(self, row: dict[str, Any] | None) -> None:
        """A picture changed: its browser's conversation (if it's there) and the Gallery hear about it."""
        self.hub.publish(PICTURES)
        if row is None:
            return
        lounge = self._lounges.get(row["owner"])
        if lounge is not None and lounge.id == row["lounge_id"]:
            self._changed(lounge)

    async def _paint(self, picture_id: str, pictured: dict[str, tuple[str, str]], job: Commission | None) -> None:
        row = self.repo.get(picture_id)
        if row is None:
            return
        provider = None
        try:
            if job is not None and not row["prompt"]:
                await self._write_scene(row, job)
                row = self.repo.get(picture_id)
                if row is None:
                    return
            async with self._slot(row["owner"]):
                if self.repo.get(picture_id) is None:
                    return
                self.repo.update(picture_id, status="painting", error="")
                self._picture_changed(row)
                art = self._stored_art(row)
                provider = self.providers.image()
                instruction = self._style_instruction(row, art, job)
                limit = provider.max_references

                def request_for(description: str) -> PictureRequest:
                    return picture_request(
                        self.art_styles, LoungePeople(self.people, self.media, pictured), description,
                        loads(row["people_refs"], []), art, limit, instruction,
                    )

                async def rewritten() -> PictureRequest:
                    """The request again, from AI's rewrite of a description the safety filter refused for its words."""
                    return request_for(
                        await asyncio.to_thread(agents.safer_description, self.providers.text(), row["prompt"])
                    )

                user_tag = hashlib.sha256(f"{self.settings.instance_secret}:lounge:{row['owner']}".encode()).hexdigest()
                data = await paint(
                    provider, request_for(row["prompt"]), user_tag=user_tag, who="a Lounge picture", rewrite=rewritten
                )
            self.providers.note(provider.id)  # the key works (again)
            rel = await asyncio.to_thread(self.media.save_picture, data, MEDIA_FOLDER)
            if self.repo.get(picture_id) is None:  # deleted while it was being painted
                self.media.delete(rel)
                return
            self.repo.update(picture_id, status=READY, image_path=rel, error="")
        except asyncio.CancelledError:
            raise
        except (LibraryError, ProviderNotConfigured) as exc:
            self._failed(picture_id, str(exc))
            return
        except ProviderError as exc:  # transient errors too, once the tries are used up
            log.error("Lounge picture %s failed: %s", picture_id, exc)
            if provider is not None:
                self.providers.note(provider.id, exc)
            self._failed(picture_id, failure_message(exc, provider.id if provider is not None else ""))
            return
        except Exception as exc:  # keep the Lounge going whatever happens
            log.exception("Unexpected error painting Lounge picture %s", picture_id)
            self._failed(picture_id, Msg("Unexpected error: {detail}", detail=str(exc)))
            return
        finally:
            self._picture_changed(self.repo.get(picture_id))
        self._painted(self.get_picture(picture_id))

    async def _write_scene(self, row: dict[str, Any], job: Commission) -> None:
        """The character writes the description of the picture it was asked for."""
        guest = job.guest
        persona = agents.Persona(
            name=guest.name, seed=agents.seed_description(guest.name, guest.description), background=guest.background,
            art_style=guest.art_style, language=guest.language(job.language),
        )
        scene = await asyncio.to_thread(
            agents.write_lounge_scene, self.providers.text(), persona, job.host_name, job.request, job.people,
            job.picked, job.style_name, list(job.pictured), list(job.styles),
        )
        people = self._people([*job.picked, *scene["people"]], job.pictured, strict=False)
        fields: dict[str, Any] = {"prompt": scene["prompt"], "why": scene["why"], "people_refs": dumps(people), "status": "queued"}
        if scene["style"] and row["art_style_mode"] == ART_AI_PREFERRED:
            created = self._named_style(job.styles, scene["style"])
            if created is not None:  # an art style created here, asked for by name: painted the way the library paints it
                fields.update(art_style_mode=ART_THEME, art_style_id=created.id, art_style_name=str.__str__(created.name))
            else:  # the person asked for a style in their own words: the description says how it looks
                fields.update(art_style_mode=ART_FREE, art_style_name=scene["style"], prompt=f"{scene['prompt']}\n\nArt style: {scene['style']}")
        self.repo.update(row["id"], **fields)

    def _stored_art(self, row: dict[str, Any]) -> ArtChoice:
        """The picture's style as it was picked. A library style must still exist (for Try again)."""
        if row["art_style_mode"] == ART_THEME:
            style = self.art_styles.get(row["art_style_id"])
            if style is None:
                raise LibraryError("That art style no longer exists.")
            return ArtChoice(ART_THEME, style.id, style.name, style.prompt)
        if row["art_style_mode"] == ART_AI_PREFERRED:
            return ArtChoice(ART_AI_PREFERRED, None, SIGNATURE_STYLE)
        if row["art_style_mode"] == ART_FREE:
            return ArtChoice(ART_FREE, None, row["art_style_name"] or FREESTYLE)
        return ArtChoice(ART_DEFAULT, None, PHOTOREALISTIC)

    def _style_instruction(self, row: dict[str, Any], art: ArtChoice, job: Commission | None) -> str:
        """The system instruction of a picture outside the style library (a library style goes in the prompt itself):
        Photorealistic, a character's own favorite style, or none ("Your own words")."""
        if art.mode == ART_DEFAULT:
            return prompts.DEFAULT_ART_STYLE_SYSTEM_INSTRUCTION
        if art.mode == ART_AI_PREFERRED:
            style = job.guest.art_style if job else ""
            if not style and row["character_id"]:
                character = self.characters.repo.get(row["character_id"])
                style = character["art_style"] if character else ""
            style = clean_text(style, 1200)
            return prompts.ai_preferred_art_style_instruction(style) if style else ""
        return ""

    def _failed(self, picture_id: str, message: str) -> None:
        row = self.repo.get(picture_id)
        if row is None:
            return
        self.repo.update(picture_id, status=ERROR, error=message)
        lounge = self._lounges.get(row["owner"])
        if lounge is not None and lounge.id == row["lounge_id"]:
            lounge.reacted.add(picture_id)

    def _painted(self, row: dict[str, Any]) -> None:
        """A picture is ready: the character that painted it shows it with its words, the others react to it, and with
        the Music option on it gets its music."""
        lounge = self._lounges.get(row["owner"])
        if lounge is None or lounge.id != row["lounge_id"] or lounge.ended:
            return
        line = next((line for line in lounge.lines if line.picture_id == row["id"]), None)
        if line is not None and row["character_id"] and row["why"] and not line.text:
            line.text = row["why"]
            self.repo.update_line(line.id, text=line.text)
        if lounge.music and self.providers.music_ready():
            self._start_music(row, lounge.language)
        if row["id"] not in lounge.reacted and lounge.here():
            self._queue(lounge, REACT)
        self._changed(lounge)

    async def retry(self, picture_id: str, viewer: str | None, admin: bool = False) -> dict[str, Any]:
        """Paint a picture that failed again. One a character was writing gets written again."""
        row = self.get_picture(picture_id)
        if row["status"] == ERROR:
            self._check_room(row["owner"])
            lounge = self._lounges.get(row["owner"])
            current = lounge if lounge is not None and lounge.id == row["lounge_id"] else None
            pictured = self._pictured(current)
            job = None
            if row["character_id"] and not row["prompt"]:
                job = self._recommission(row, current, pictured)
            self.repo.update(picture_id, status="writing" if job else "queued", error="")
            self._start_painting(picture_id, pictured or self._pictured_by_name(row), job)
            self._picture_changed(row)
        return self.picture_view(self.get_picture(picture_id), viewer, admin)

    def _recommission(self, row: dict[str, Any], lounge: Lounge | None, pictured: dict[str, tuple[str, str]]) -> Commission:
        """What a character needs to write a picture again: from the conversation it's in, else from the library."""
        guest = lounge.guest(row["character_id"]) if lounge else None
        if guest is None:
            character = self.characters.repo.get(row["character_id"])
            if character is None:
                raise LibraryError("The character who painted this picture is gone. Ask someone else to paint it.")
            guest = Guest(
                id=character["id"], name=character["name"], description=character["description"] or "",
                background=character["background"], art_style=character["art_style"] or "",
                avatar_rel=character["portrait_image"] or "", color=HOST_COLOR, since=row["created_at"],
                speaks=self.characters.speaks(character),
            )
        art = self._stored_art(row)
        style_name = "" if art.mode == ART_AI_PREFERRED else ("Photorealistic" if art.mode == ART_DEFAULT else str.__str__(art.name))
        return Commission(
            guest=Guest.load(guest.saved()), host_name=(lounge.host_name if lounge else "") or "the host",
            language=lounge.language if lounge else "", request=row["request"], picked=loads(row["people_refs"], []),
            style_name=style_name, people=[*self.people.names(), *pictured][:PEOPLE_LISTED], pictured=pictured,
            styles=self._painting_styles(lounge),
        )

    def _pictured_by_name(self, row: dict[str, Any]) -> dict[str, tuple[str, str]]:
        """For a picture tried again outside its conversation: the characters among its people, by their portraits now."""
        names = {name.lower() for name in loads(row["people_refs"], [])} - {name.lower() for name in self.people.names()}
        pictured: dict[str, tuple[str, str]] = {}
        for character in self.characters.repo.list():
            if character["name"].lower() in names and character["portrait_image"]:
                pictured[character["name"]] = (character["description"] or "", character["portrait_image"])
        return pictured

    async def delete_picture(self, picture_id: str) -> None:
        """Forget a picture, its files, its music and its movie. One still being painted is dropped when it arrives."""
        row = self.repo.get(picture_id)
        if row is None:
            return
        for job in (self._jobs.get(picture_id), self._music.get(picture_id), self._movies.get(picture_id)):
            if job is not None and not job.done():
                job.cancel()
        self.repo.delete(picture_id)
        self.media.delete(row["image_path"])
        for rel in (row["music_path"], row["video_path"]):
            if rel:
                self.media.delete(rel)
        lounge = self._lounges.get(row["owner"])
        if lounge is not None and lounge.id == row["lounge_id"]:
            lounge.lines = [line for line in lounge.lines if line.picture_id != picture_id]
        self.repo.delete_picture_lines(picture_id)
        self._picture_changed(row)

    # ------------------------------------------------------------- art styles
    async def create_style(
        self, owner: str, style_name: str, notes: str = "", name: str = "", language: str | None = None
    ) -> dict[str, Any]:
        """A new art style for the style library, created in the browser's conversation (started now when there's
        none): the same custom style the Art page makes (AI writes it and paints its example), with a line in the
        conversation. Once it's ready, the characters here react to it (``style_changed``)."""
        style = await self.art_styles.create(style_name, notes)  # checks the name first: nothing starts on a refusal
        lounge = self._ensure(owner, clean_line(name, config.MAX_NAME_LENGTH), language)
        self._add(lounge, HOST_ID, lounge.host_name, str.__str__(style["name"]), STYLE, style_id=style["id"])
        self._engaged(lounge)
        self._changed(lounge)
        return {"lounge": self.public(lounge), "style": style}

    def _style_view(self, style_id: str | None) -> dict[str, Any] | None:
        """An art style created here as the style library shows it now (being made, ready or failed), or None once
        it's deleted."""
        if not style_id:
            return None
        try:
            return self.art_styles.public_style(style_id)
        except LibraryError:
            return None

    def _style_rows(self, lounge: Lounge) -> list[dict[str, Any]]:
        """The art styles created in this conversation that the library still has, oldest first."""
        rows: list[dict[str, Any]] = []
        for style_id in dict.fromkeys(line.style_id for line in lounge.lines if line.kind == STYLE and line.style_id):
            row = self.art_styles.repo.get(style_id)
            if row is not None:
                rows.append(row)
        return rows

    def _painting_styles(self, lounge: Lounge | None) -> dict[str, str]:
        """The art styles created here that can paint now, for a character asked to paint in one: name -> id."""
        if lounge is None:
            return {}
        return {row["name"]: row["id"] for row in self._style_rows(lounge) if row["prompt"] and self.art_styles.get(row["id"])}

    def style_changed(self, style_id: str) -> None:
        """A custom style changed in the library (``ArtStyleService`` listener). The conversations it was created in
        show it as it is now. Once it's ready (its example painted, or not), the characters there react to it; nobody
        there then, it's old news for whoever comes later. One that was deleted leaves its conversations, as a deleted
        picture does."""
        row = self.art_styles.repo.get(style_id)
        if row is None:
            self.repo.delete_style_lines(style_id)
        for lounge in list(self._lounges.values()):
            if lounge.ended or not any(line.style_id == style_id for line in lounge.lines):
                continue
            if row is None:
                lounge.lines = [line for line in lounge.lines if line.style_id != style_id]
            elif row["status"] == READY and row["prompt"] and style_id not in lounge.reacted:
                if lounge.here():
                    self._queue(lounge, REACT_STYLE)
                else:
                    lounge.reacted.add(style_id)
            self._changed(lounge)

    def _fresh_styles(self, lounge: Lounge) -> list[dict[str, Any]]:
        """The art styles created here that are ready and nobody reacted to yet (``REACT_TO`` at most); they count as
        reacted to from now."""
        rows = [
            row for row in self._style_rows(lounge)
            if row["status"] == READY and row["prompt"] and row["id"] not in lounge.reacted
        ]
        lounge.reacted |= {row["id"] for row in rows}
        return rows[-REACT_TO:]

    def _describe_styles(self, lounge: Lounge, rows: list[dict[str, Any]], shown: list[bool]) -> str:
        """The new art styles a reaction looks at: each one's name, who created it and what they asked for, its
        description, and what its example picture shows (``shown``: whether it's attached, in this order)."""
        host = lounge.host_name or "the host"
        blocks = []
        for number, (row, attached) in enumerate(zip(rows, shown, strict=True), start=1):
            head = f"Name: {row['name']}" if len(rows) == 1 else f"Art style {number}: {row['name']}"
            notes = clean_text(row["notes"], 300)
            made = f"Created by {host}" + (f", who described it as: {notes}" if notes else "")
            example = (
                f"Example picture (attached): {clean_line(row['example_prompt'], 200)}"
                if attached
                else "Example picture: none, it couldn't be painted."
            )
            blocks.append(f"{head}\n{made}\nDescription:\n{clean_text(row['description'], 1500)}\n{example}")
        return "\n\n".join(blocks)

    @staticmethod
    def _style_line(row: dict[str, Any]) -> str:
        """An art style created here, as the characters are told about it: what it looks like, once it's written."""
        if not row["prompt"]:
            return f"{row['name']} ({'it could not be made' if row['status'] == ERROR else 'still being made'})"
        look = _look(row, 160)
        return f"{row['name']}: {look}" if look else row["name"]

    def _named_style(self, styles: dict[str, str], asked: str) -> ArtStyle | None:
        """The art style created here that a character was asked to paint in (``asked``: its name, as the character
        wrote it), if it's one of ``styles`` (name -> id): the exact name first, else the longest name in it."""
        wanted = " ".join(asked.casefold().split()).strip("\"'«»“”„ ")
        if not wanted:
            return None
        names = sorted(styles, key=lambda name: (name.casefold() != wanted, -len(name)))
        for name in names:
            if name.casefold() == wanted or name.casefold() in wanted:
                style = self.art_styles.get(styles[name])
                if style is not None:
                    return style
        return None

    # ----------------------------------------------------------------- music
    async def add_music(self, picture_id: str, language: str | None = None) -> dict[str, Any]:
        """Music for a picture (one that has none, or whose music failed)."""
        row = self.get_picture(picture_id)
        if row["status"] != READY:
            raise LibraryError("Music comes once the picture is painted.")
        if not self.providers.music_ready():
            if self.providers.custom_on():
                raise LibraryError(self.providers.custom.cant("music"))
            raise LibraryError(Msg("Music needs an ElevenLabs API key. Add it in Settings or switch music off."))
        if row["music_status"] in ("composing", READY):
            return self.picture_view(row, row["owner"])
        lounge = self._lounges.get(row["owner"])
        if language is None:
            language = lounge.language if lounge is not None and lounge.id == row["lounge_id"] else ""
        self._start_music(row, language)
        return self.picture_view(self.get_picture(picture_id), row["owner"])

    def _start_music(self, row: dict[str, Any], language: str) -> None:
        if row["music_status"] in ("composing", READY) or row["id"] in self._music:
            return
        self.repo.update(row["id"], music_status="composing", music_error="")
        task = asyncio.create_task(self._compose(row["id"], language), name="lounge-music")
        self._music[row["id"]] = task
        task.add_done_callback(lambda done, pid=row["id"]: self._music.pop(pid, None) if self._music.get(pid) is done else None)
        self._picture_changed(row)

    def _picture_style(self, row: dict[str, Any]) -> str:
        """The picture's art style as its music's plan sees it, as in a game (``GameRoom._picture_style``)."""
        mode = row["art_style_mode"]
        if mode == ART_DEFAULT:
            return "Photorealistic"
        if mode == ART_THEME:
            return row["art_style_name"] or ""
        if mode == ART_AI_PREFERRED and row["character_id"]:
            character = self.characters.repo.get(row["character_id"])
            return clean_line(character["art_style"], 200) if character else ""
        if mode == ART_FREE and row["art_style_name"] != str.__str__(FREESTYLE):
            return row["art_style_name"] or ""
        return ""

    def _picture_input(self, row: dict[str, Any]) -> ImageInput | None:
        return self._image_input(row["image_path"], row["prompt"] or "")

    def _image_input(self, path: str | None, alt: str = "") -> ImageInput | None:
        """A picture (its display copy when there is one) for the AI text to look at; None when it can't be read: the
        music's plan, or a reaction, goes without it then. ``alt``: what it shows, in words, for a custom AI that can't
        see pictures."""
        if not path:
            return None
        display = self.media.variant_rel(path, "display")
        rel = display if self.media.exists(display) else path
        try:
            return ImageInput.from_path(self.media.path(rel), alt)
        except (OSError, ValueError) as exc:
            log.warning("Can't read the picture %s: %s", rel, exc)
            return None

    async def _compose(self, picture_id: str, language: str) -> None:
        row = self.repo.get(picture_id)
        if row is None:
            return
        seconds = self.providers.music_seconds()
        picture = await asyncio.to_thread(self._picture_input, row)
        rel = ""
        try:
            for attempt in range(1, MUSIC_ATTEMPTS + 1):
                try:
                    idea = await asyncio.to_thread(
                        agents.write_music, self.providers.text(), "", row["prompt"], self._picture_style(row),
                        loads(row["people_refs"], []), language, seconds, picture,
                    )
                    provider = self.providers.music()
                    async with self.providers.audio.turn(MUSIC):  # one ElevenLabs account makes a few things at once
                        data = await asyncio.to_thread(provider.compose, idea, seconds)
                    rel = self.media.new_rel(f"{MEDIA_FOLDER}/music", audio_suffix(data, provider.audio_suffix))
                    await asyncio.to_thread(self.media.write_bytes, rel, data)
                    break
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if attempt < MUSIC_ATTEMPTS and not isinstance(exc, ProviderNotConfigured):
                        log.warning("Music for Lounge picture %s failed (try %s), trying again: %s", picture_id, attempt, exc)
                        wait = exc.retry_after if isinstance(exc, TransientProviderError) and exc.retry_after else None
                        await asyncio.sleep(min(wait or MUSIC_RETRY_DELAY_SECONDS, MAX_RETRY_DELAY_SECONDS))
                        continue
                    log.error("Music for Lounge picture %s failed: %s", picture_id, exc)
                    if self.repo.get(picture_id) is not None:
                        self.repo.update(picture_id, music_status="failed", music_error=str.__str__(music_failure(exc))[:500])
                    return
            if self.repo.get(picture_id) is None:  # deleted meanwhile
                self.media.delete(rel)
                return
            self.repo.update(picture_id, music_status=READY, music_path=rel, music_idea=dumps(idea.as_dict()), music_error="")
        finally:
            self._picture_changed(self.repo.get(picture_id))

    # ----------------------------------------------------------------- movies
    # A picture can get a short movie, the way a game's winning picture gets its highlight video (game/videos.py): AI
    # plans it from the picture and the photos of the people in it, and the video model makes it, in a few minutes. Its
    # maker asks for it with the picture's Create movie, told first what it takes (``movie_terms``): it costs more than
    # anything else here, so nothing makes one by itself.
    def movie_terms(self, people: int = 0) -> dict[str, Any]:
        """What a movie of a picture with ``people`` in it takes: its length in seconds, the AI that makes it, and about
        what it costs in US dollars, AI's plan included (``costs``; None for a video model of one's own, typed with
        Override, which has no price)."""
        video_id = str(self.settings.get("video_provider"))
        provider = self.providers.video()
        seconds = provider.seconds()
        price = None
        if self.providers.custom_on():  # at the prices its custom_ai.json gives: none, or free on this computer
            manifest = self.providers.custom.manifest()
            prices = dict(manifest.prices) if manifest is not None else {}
            if prices or (manifest is not None and manifest.local):
                price = prices.get("video_per_second", 0.0) * seconds + costs.custom_text_cost(prices, "video_prompt")
            return {"seconds": seconds, "provider": PROVIDER_LABELS["custom"],
                    "cost": round(price, 2) if price is not None else None}
        if not any(costs.is_custom(self.settings, key) for key in costs.VIDEO_SETTINGS.get(video_id, ())):
            photos = int(provider.photos_for(people))
            text_id = str(self.settings.get("text_provider"))
            price = costs.video_cost(video_id, seconds, photos) + costs.text_cost(text_id, "video_prompt", 1 + photos)
        return {
            "seconds": seconds,
            "provider": PROVIDER_LABELS.get(video_id, video_id),
            "cost": round(price, 2) if price is not None else None,
        }

    async def add_movie(self, picture_id: str) -> dict[str, Any]:
        """A movie of a picture (one that has none, or whose movie failed), made in the background."""
        row = self.get_picture(picture_id)
        if row["status"] != READY:
            raise LibraryError("A movie comes once the picture is painted.")
        if not self.providers.video_ready():
            if self.providers.custom_on():
                raise LibraryError(self.providers.custom.cant("videos"))
            video_id = str(self.settings.get("video_provider"))
            raise LibraryError(
                Msg("{provider} makes the movies, but its API key isn't saved in Settings.",
                    provider=PROVIDER_LABELS.get(video_id, video_id))
            )
        if row["video_status"] in (MAKING, READY) or picture_id in self._movies:
            return self.picture_view(row, row["owner"])
        self.repo.update(picture_id, video_status=MAKING, video_error="")
        task = asyncio.create_task(self._film(picture_id), name="lounge-movie")
        self._movies[picture_id] = task
        task.add_done_callback(
            lambda done, pid=picture_id: self._movies.pop(pid, None) if self._movies.get(pid) is done else None
        )
        row = self.get_picture(picture_id)
        self._picture_changed(row)
        return self.picture_view(row, row["owner"])

    async def delete_movie(self, picture_id: str) -> dict[str, Any]:
        """A picture's movie goes; the picture stays, and its maker may ask for another one."""
        row = self.get_picture(picture_id)
        if row["video_status"] != READY or not row["video_path"]:
            raise LibraryError("This picture has no movie to delete.")
        self.repo.update(
            picture_id, video_status=None, video_path=None, video_error="", video_idea=None, video_made_at=None
        )
        self.media.delete(row["video_path"])
        row = self.get_picture(picture_id)
        self._picture_changed(row)
        return self.picture_view(row, row["owner"])

    def _movie_pictured(self, row: dict[str, Any]) -> dict[str, tuple[str, str]]:
        """The characters a picture's movie can show by their portraits: the ones in the conversation it was made in,
        else the library's (read on the event loop: the conversation lives there)."""
        lounge = self._lounges.get(row["owner"])
        current = lounge if lounge is not None and lounge.id == row["lounge_id"] else None
        return {**self._pictured_by_name(row), **self._pictured(current)}

    def _movie_people(self, row: dict[str, Any], pictured: dict[str, tuple[str, str]]) -> list[VideoPerson]:
        """The people in the picture, with their photo, in the order they were picked: someone from People with their
        front photo, a character with its portrait (``pictured``). Reads the photos: run in a worker thread."""
        return [
            VideoPerson(name, description, photos, portrait=name in pictured)
            for name, description, photos in LoungePeople(self.people, self.media, pictured).references(
                loads(row["people_refs"], [])
            )
        ]

    def _plan_movie(
        self, row: dict[str, Any], provider: VideoProvider, picture: ImageInput, people: list[VideoPerson], ask: videos.Ask,
    ) -> tuple[VideoIdea | None, VideoRequest]:
        """AI's plan of the movie and the video model's request from it (in a worker thread), as a winner video's.
        When the plan fails, the movie is made the original way: the picture as its first frame, its description the
        prompt. ``ask``: how to ask for it, once a try failed (``videos.ask_again``)."""
        try:
            return videos.plan(
                self.providers.text(), provider, topic="", scene=row["prompt"], style=self._picture_style(row),
                people=people, picture=picture, ask=ask, lounge=True,
            )
        except Exception as exc:  # the plan only makes the movie better: it never stops it
            log.warning("AI's plan of the movie of Lounge picture %s failed, making it the original way: %s",
                        row["id"], exc)
            return None, videos.fallback(row["prompt"], picture, ask.safer)

    async def _film(self, picture_id: str) -> None:
        row = self.repo.get(picture_id)
        if row is None:
            return
        picture = await asyncio.to_thread(self._picture_input, row)
        people = await asyncio.to_thread(self._movie_people, row, self._movie_pictured(row))
        ask = videos.Ask()  # how it's asked for: another way after a failed try
        attempt = 1
        refusals: list[str] = []  # why the safety filter refused the tries before, kept with the movie's plan
        rel = ""
        try:
            while True:
                request: VideoRequest | None = None
                provider = self.providers.video()
                try:
                    if picture is None:
                        raise ProviderError("The picture's file is missing.")
                    idea, request = await asyncio.to_thread(
                        self._plan_movie, row, provider, picture, people, ask
                    )
                    data = await asyncio.to_thread(provider.generate_video, request)
                    rel = self.media.new_rel(f"{MEDIA_FOLDER}/movies", ".mp4")
                    await asyncio.to_thread(self.media.write_bytes, rel, data)
                    break
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    gone = self.repo.get(picture_id) is None
                    again = videos.ask_again(ask, exc, request) if not gone else None
                    if again is not None:
                        log.warning("The movie of Lounge picture %s failed (try %s), trying again: %s",
                                    picture_id, attempt, exc)
                        ask, attempt = again, attempt + 1
                        refusals += [str(exc)[:300]] if isinstance(exc, ContentBlocked) else []
                        await asyncio.sleep(VIDEO_RETRY_DELAY_SECONDS)
                        continue
                    log.error("The movie of Lounge picture %s failed: %s", picture_id, exc)
                    if isinstance(exc, ProviderError):
                        self.providers.note(provider.id, exc)
                    if not gone:
                        message = movie_failure(exc, provider.id)
                        self.repo.update(picture_id, video_status=FAILED, video_error=str.__str__(message)[:500])
                    return
            self.providers.note(provider.id)  # the key works (again)
            if self.repo.get(picture_id) is None:  # deleted meanwhile
                self.media.delete(rel)
                return
            plan = videos.record(idea, request, refusals)
            self.repo.update(
                picture_id, video_status=READY, video_path=rel, video_idea=plan, video_error="", video_made_at=now_iso()
            )
        finally:
            self._movies.pop(picture_id, None)  # before anyone hears it ended: "Try again" may come right away
            self._picture_changed(self.repo.get(picture_id))

    # ----------------------------------------------------------------- voices
    def _set_up_voice(self, lounge: Lounge, guest: Guest | None) -> None:
        """Make the guest's voice ready in the background: its next line waits for it (``VOICE_WAIT_SECONDS`` at most),
        so the line is written with the audio tags its voice needs, as the hellos of a game with voices are."""
        if guest is not None:
            lounge.voice_setup[guest.id] = self._spawn(self._ready_voice(lounge, guest), "voice-setup")

    async def _ready_voice(self, lounge: Lounge, guest: Guest | None) -> None:
        """The guest's voice, made now if it has none (as when a game with voices starts): none when the voice account
        has no room for it."""
        if guest is None:
            return
        guest.voice_state = "working"
        self._changed(lounge)
        voice_id = None
        try:
            voice_id = await self.characters.ensure_voice(guest.id, self._protected(), check=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # the character is gone, or the voice service failed: it talks without a voice
            log.warning("No voice for %s in the Lounge: %s", guest.name, exc)
        if lounge.ended:
            return
        profile = self.characters.profile_of(self.characters.repo.get(guest.id))
        guest.voice_id = voice_id
        guest.voice_profile = profile.details() if profile is not None else None
        guest.voice_state = "ready" if voice_id else "none"
        self._save_guests(lounge)
        self._changed(lounge)

    async def line_voice(self, owner: str | None, line_id: str, again: bool = False) -> str:
        """A character's line read aloud: its clip's media path, made now if the browser hasn't asked for it before.
        When it couldn't be made, the next request hears why too, unless ``again`` (play was pressed) tries again."""
        lounge = self._require(owner)
        line = next((item for item in lounge.lines if item.id == line_id), None)
        if line is None:
            raise LibraryError("That line isn't in this conversation.")
        if line.audio_rel:
            return line.audio_rel
        guest = lounge.guest(line.author_id)
        if guest is None or not lounge.voices or not guest.voice_id or not line.text or line.kind in NOTES:
            raise LibraryError("This line isn't read aloud.")
        failure = lounge.voice_failures.get(line_id)
        if failure and not again:
            raise LibraryError(failure)
        task = lounge.voice_tasks.get(line_id)
        if task is None or task.done():
            task = asyncio.create_task(self._read_aloud(lounge, line, guest), name="lounge-voice")
            lounge.voice_tasks[line_id] = task
        rel, failure = await asyncio.shield(task)
        if rel is None:
            raise LibraryError(failure)
        return rel

    async def _read_aloud(self, lounge: Lounge, line: LoungeLine, guest: Guest) -> tuple[str | None, str]:
        voice_id = guest.voice_id or ""
        voice = self.providers.voice()
        said = line.speech or line.text  # with its audio tags, which only the voice gets
        try:
            try:
                async with self.providers.audio.turn(SPEECH):
                    audio = await asyncio.to_thread(voice.speak, voice_id, said)
            except TransientProviderError as exc:
                log.warning("Reading %s's line aloud failed, trying again: %s", guest.name, exc)
                await asyncio.sleep(VOICE_RETRY_DELAY_SECONDS)
                async with self.providers.audio.turn(SPEECH):
                    audio = await asyncio.to_thread(voice.speak, voice_id, said)
            rel = self.media.new_rel(f"{MEDIA_FOLDER}/{lounge.id}", audio_suffix(audio, voice.audio_suffix))
            await asyncio.to_thread(self.media.write_bytes, rel, audio)
        except VoiceNotFound:
            log.warning("%s's voice %s isn't in the voice account any more", guest.name, voice_id)
            if self.providers.custom_on():
                failure = Msg(
                    "{name}'s voice isn't in your custom AI any more. A new one is made when you switch AI voices off "
                    "and on again.",
                    name=guest.name,
                )
            else:
                failure = Msg(
                    "{name}'s voice isn't in the ElevenLabs account any more. A new one is made when you switch AI "
                    "voices off and on again.",
                    name=guest.name,
                )
            lounge.voice_tasks.pop(line.id, None)
            lounge.voice_failures[line.id] = failure
            if guest.voice_id == voice_id:
                guest.voice_id = None
                guest.voice_state = "none"
                self._save_guests(lounge)
                self._changed(lounge)
            self.characters.forget_voice(guest.id, voice_id)
            return None, failure
        except Exception as exc:  # whatever went wrong, the line stays unspoken and the conversation goes on
            log.error("Reading %s's line aloud failed: %s", guest.name, exc)
            failure = voice_failure(exc)
            lounge.voice_tasks.pop(line.id, None)
            lounge.voice_failures[line.id] = failure
            return None, failure
        lounge.voice_tasks.pop(line.id, None)
        lounge.voice_failures.pop(line.id, None)
        line.audio_rel = rel
        if not lounge.ended:
            self.repo.update_line(line.id, audio=rel)
            self._changed(lounge)
        return rel, ""

    # ------------------------------------------------------------- talking
    # The chat's director (ai/chatter.py) plans the characters' lines, as in a game (``GameRoom``'s AI chat): the
    # characters the person names answer, all of them when it's said to everyone, or else one or two; a line naming
    # another character may get its answer. One or two react to a new picture or art style, and every newcomer says
    # hello. Only a line answering the person may start a picture or music (``Step.act``): a follow-up that rereads the
    # request doesn't paint it twice.
    def _speakers(self, lounge: Lounge, guests: Iterable[Guest] | None = None) -> list[chatter.Speaker]:
        now = time.time()
        return [
            chatter.Speaker(guest.id, guest.name, now - lounge.spoke_at.get(guest.id, -math.inf))
            for guest in (lounge.here() if guests is None else guests)
        ]

    def _new_exchange(self, lounge: Lounge) -> int:
        lounge.exchange += 1
        lounge.exchanges[lounge.exchange] = []
        for old in [number for number in lounge.exchanges if number <= lounge.exchange - 50]:
            del lounge.exchanges[old]
        return lounge.exchange

    def _queue(
        self, lounge: Lounge, moment: str, guest_ids: tuple[str, ...] = (), late: bool = False, trigger: str = ""
    ) -> None:
        """Plan the characters' lines for ``moment``: the hellos of the ones who just came in (``guest_ids``), the
        answers to the person's message (``trigger``), or reactions to the newest pictures or art styles. A waiting
        reaction takes in a picture that comes meanwhile."""
        if moment == HELLO:
            exchange = self._new_exchange(lounge)
            arrivals = [guest for guest in lounge.here() if guest.id in guest_ids]
            steps = [
                chatter.Step(HELLO, guest_id, priority=PRIORITIES[HELLO], exchange=exchange, data={"late": late})
                for guest_id in chatter.pick(self._speakers(lounge, arrivals), len(arrivals))
            ]
        elif moment == REPLY:
            steps = self._plan_replies(lounge, trigger)
        else:
            steps = self._plan_reactions(lounge, moment)
        self._plan(lounge, steps)

    def _plan_replies(self, lounge: Lounge, trigger: str) -> list[chatter.Step]:
        """Who answers the person's message: the ones it names, every one when it's to everyone, or else one or two.
        Answers still waiting for an earlier message make way, but a named character's, and so does a line a
        character was about to start on its own: the person's talk comes first."""
        line = next((item for item in reversed(lounge.lines) if item.id == trigger), None)
        speakers = self._speakers(lounge)
        if line is None or not speakers:
            return []
        lounge.queue = [
            step for step in lounge.queue if not ((step.moment == REPLY and not step.named) or step.moment == IDLE)
        ]
        waiting = {step.speaker for step in lounge.queue if step.moment == REPLY}
        named = set(chatter.mentions(line.text, speakers))
        everyone = chatter.addresses_everyone(line.text)
        drafted = chatter.draft_replies(
            line.text, speakers, last=lounge.last_speaker, lounge=True, level=lounge.chattiness
        )
        exchange = self._new_exchange(lounge)
        when = time.time() + chatter.reading(chatter.count_words(line.text))
        return [
            chatter.Step(
                REPLY, guest_id, priority=PRIORITIES[REPLY], not_before=when, trigger=line.id, exchange=exchange,
                aim="answer_named" if guest_id in named else "answer", named=guest_id in named,
                act=guest_id in named or everyone or position == 0,
            )
            for position, guest_id in enumerate(guest_id for guest_id in drafted if guest_id not in waiting)
        ]

    def _plan_reactions(self, lounge: Lounge, moment: str) -> list[chatter.Step]:
        """One or two characters react to the newest pictures (the painter not to its own, and a character in the
        picture likelier than the rest), or to the new art styles."""
        rows = self._fresh_pictures(lounge) if moment == REACT else self._fresh_styles(lounge)
        if not rows:
            return []
        waiting = next((step for step in lounge.queue if step.moment == moment), None)
        if waiting is not None:  # one reaction to them all, as they come
            waiting.data["rows"] = [*waiting.data["rows"], *rows][-REACT_TO:]
            return []
        if moment == REACT:
            candidates = [guest for guest in lounge.here() if any(row["character_id"] != guest.id for row in rows)]
            pictured = {name.casefold() for row in rows for name in loads(row["people_refs"], [])}
            boost = {guest.id: 2.0 for guest in candidates if guest.name.casefold() in pictured}
        else:
            candidates, boost = lounge.here(), {}
        speakers = self._speakers(lounge, candidates)
        if not speakers:
            return []
        count = 1 if len(speakers) == 1 or chatter.rng.random() < chatter.replies_one(True, lounge.chattiness) else 2
        exchange = self._new_exchange(lounge)
        return [
            chatter.Step(moment, guest_id, priority=PRIORITIES[moment], exchange=exchange, data={"rows": rows})
            for guest_id in chatter.pick(speakers, count, boost)
        ]

    def _plan(self, lounge: Lounge, steps: Iterable[chatter.Step]) -> None:
        """Queue planned lines and make sure the conversation's worker says them (nothing is awaited in between, so no
        line is left behind)."""
        planned = False
        for step in steps:
            lounge.seq += 1
            step.seq = lounge.seq
            lounge.queue.append(step)
            planned = True
        if not planned:
            return
        if lounge.task is None or lounge.task.done():
            lounge.task = asyncio.create_task(self._talk(lounge), name="lounge-talk")
            lounge.task.add_done_callback(_log_failure)
        elif lounge.wake is not None:
            lounge.wake.set()

    async def _talk(self, lounge: Lounge) -> None:
        """The conversation's worker: it says the planned lines one at a time, the most urgent due line first. Its
        only way out is finding the queue empty, with nothing awaited after that check, so no line is left behind; a
        line not due yet stays in the queue while it waits."""
        lounge.wake = asyncio.Event()
        try:
            while lounge.queue and not lounge.ended:
                now = time.time()
                due = [step for step in lounge.queue if step.not_before <= now]
                if not due:
                    await self._pause(lounge, min(step.not_before for step in lounge.queue) - now)
                    continue
                step = max(due, key=lambda step: (step.priority, -step.seq))
                lounge.queue.remove(step)
                guest = lounge.guest(step.speaker)
                if guest is None or not guest.present:
                    continue
                lounge.responder_id = guest.id
                self._changed(lounge)
                await self._line(lounge, guest, step)
                if lounge.ended:
                    return
                lounge.responder_id = None
                self._changed(lounge)
        finally:
            lounge.responder_id = None
            lounge.wake = None
            if not lounge.ended:
                self._changed(lounge)

    async def _pause(self, lounge: Lounge, seconds: float) -> None:
        """Wait until the next planned line is due, or until a new one is planned."""
        wake = lounge.wake
        if wake is None:
            return
        wake.clear()
        try:
            await asyncio.wait_for(wake.wait(), timeout=max(0.0, seconds))
        except asyncio.TimeoutError:
            pass

    def _fresh_pictures(self, lounge: Lounge) -> list[dict[str, Any]]:
        """The newest pictures nobody reacted to yet (``REACT_TO`` at most); they count as reacted to from now."""
        rows = [row for row in self.repo.pictures_of(lounge.id) if row["status"] == READY and row["id"] not in lounge.reacted]
        lounge.reacted |= {row["id"] for row in rows}
        return rows[-REACT_TO:]

    def _persona(self, lounge: Lounge, guest: Guest) -> agents.Persona:
        voice = guest.voice() if lounge.voices and guest.voice_id and self.providers.voice().audio_tags else None
        return agents.Persona(
            name=guest.name,
            seed=agents.seed_description(guest.name, guest.description),
            background=guest.background,
            art_style=guest.art_style,
            language=guest.language(lounge.language),
            voice=voice,
            memory=guest.memory or "",
        )

    def _brief(self, lounge: Lounge, guest: Guest, step: chatter.Step) -> chatter.Brief:
        """What a planned line is for, worked out as it's written: whom it answers and what they said, and at most how
        many words it has (drawn now, by its moment and the Lounge's Chattiness). A line a character starts on its
        own to someone (``_idle_step``) names them, quotes what they said last if it was lately, and now and then
        brings up an earlier game they played together, as in a game's chat."""
        lines = lounge.exchanges.get(step.exchange, [])
        before = next((item for item in reversed(lounge.lines) if lines and item.id == lines[-1][1]), None)
        trigger = next((item for item in reversed(lounge.lines) if step.trigger and item.id == step.trigger), None)
        aim, cap = step.aim or AIMS.get(step.moment, "answer"), CAPS.get(step.moment, "lounge_reply")
        if step.moment == REPLY and aim == "answer" and before is not None:
            # The second to answer the person: the line before it, half the time, or the person its own way.
            if chatter.rng.random() < 0.5:
                aim, trigger = "answer_ai", before
            else:
                aim = "add"
        if aim == "answer_ai":
            cap = "follow"
        target, quote = (trigger.author_name, trigger.text) if trigger is not None else ("", "")
        to = trigger.author_id if trigger is not None else step.data.get("to", "")
        step.data["to"] = to  # whom it was said to: _follow_up
        focus = ""
        if trigger is None and to:
            target = (lounge.host_name or "the host") if to == HOST_ID else getattr(lounge.guest(to), "name", "")
            said = self._last_line_of(lounge, to)
            quote = said.text if said is not None else ""
            if to in self._met(lounge, guest) and chatter.rng.random() < chatter.HISTORY_NUDGE:
                focus = "history"
        after_long = lounge.last_words >= chatter.LONG_LINE and time.time() - lounge.last_line_at < LONG_LINE_SECONDS
        asked = step.named and trigger is not None and trigger.text.rstrip().endswith("?")
        words = chatter.cap(cap, lounge.chattiness, longer=asked and not after_long, short=after_long)
        return chatter.Brief(words=words, aim=aim, target=target, quote=quote, focus=focus)

    @staticmethod
    def _last_line_of(lounge: Lounge, author_id: str) -> LoungeLine | None:
        """Someone's last words here, if they were said in the last ``QUOTE_RECENT_SECONDS``: what a line said to
        them picks up (an older one would make a late reply)."""
        since = time.time() - QUOTE_RECENT_SECONDS
        for line in reversed(lounge.lines):
            if line.author_id == author_id and line.kind in ("", HELLO, PICTURE) and line.text.strip():
                return line if _stamp(line.created_at) >= since else None
        return None

    @staticmethod
    def _met(lounge: Lounge, guest: Guest) -> set[str]:
        """Who here ``guest`` played earlier games with, by its memory (``memory.acquaintances``): the other guests'
        ids, and ``HOST_ID`` for the person."""
        _text, names = acquaintances(guest.memory or "")
        known = {name.casefold() for name in names}
        met = {other.id for other in lounge.here() if other is not guest and other.name.casefold() in known}
        if lounge.host_name and lounge.host_name.casefold() in known:
            met.add(HOST_ID)
        return met

    async def _line(self, lounge: Lounge, guest: Guest, step: chatter.Step) -> None:
        """One line from a character, and what it agreed to do (only a line answering the person: ``step.act``).
        Characters always answer; a failed call is logged and skipped. A reaction looks at ``step.data["rows"]``: the
        new pictures (not the guest's own), or the new art styles."""
        moment = step.moment
        rows = step.data.get("rows", [])
        pictures = [row for row in rows if row["character_id"] != guest.id] if moment == REACT else rows
        if moment in (REACT, REACT_STYLE) and not pictures:
            return
        if guest.memory is None:
            guest.memory = await self._memory(lounge, guest)
            if lounge.ended:
                return
        setup = lounge.voice_setup.get(guest.id)
        if lounge.voices and setup is not None and not setup.done():
            await asyncio.wait([setup], timeout=VOICE_WAIT_SECONDS)
            if lounge.ended:
                return
        persona = self._persona(lounge, guest)
        who = self._who(lounge, guest)
        transcript = self._transcript(lounge)
        brief = self._brief(lounge, guest, step)
        started = time.time()
        try:
            provider = self.providers.text()
            if moment == HELLO:
                late = bool(step.data.get("late"))
                said = await asyncio.to_thread(agents.lounge_hello, provider, persona, who, transcript, late, brief)
                reply = agents.LoungeReply(said)
            elif moment == REACT:
                found = await asyncio.gather(*(asyncio.to_thread(self._picture_input, row) for row in pictures))
                images = [image for image in found if image is not None]
                described = self._describe_pictures(lounge, pictures)
                said = await asyncio.to_thread(
                    agents.lounge_react, provider, persona, who, described, transcript, images, brief
                )
                reply = agents.LoungeReply(said)
            elif moment == REACT_STYLE:
                found = await asyncio.gather(*(
                    asyncio.to_thread(self._image_input, row["example_image"], row["example_prompt"] or "")
                    for row in pictures
                ))
                images = [image for image in found if image is not None]
                described = self._describe_styles(lounge, pictures, [image is not None for image in found])
                said = await asyncio.to_thread(
                    agents.lounge_style, provider, persona, who, described, transcript, images, len(pictures), brief
                )
                reply = agents.LoungeReply(said)
            elif moment == IDLE:
                said = await asyncio.to_thread(agents.lounge_idle, provider, persona, who, transcript, brief)
                reply = agents.LoungeReply(said)
            else:
                reply = await asyncio.to_thread(agents.lounge_reply, provider, persona, who, transcript, brief)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.error("Lounge line (%s) failed for %s: %s", moment, guest.name, exc)
            return
        # The pause after the line before (this one was written meanwhile), and as long as typing it takes.
        typed = started + chatter.typing(chatter.count_words(reply.line.text))
        wait = max(lounge.next_line_at, typed) - time.time()
        if wait > 0:
            await asyncio.sleep(wait)
        if lounge.ended or not guest.present:
            return
        line = self._add(lounge, guest.id, guest.name, reply.line.text, HELLO if moment == HELLO else "", reply.line.speech)
        now = time.time()
        lounge.spoke_at[guest.id] = now
        lounge.last_speaker = guest.id
        lounge.last_words, lounge.last_line_at = chatter.count_words(line.text), now
        lounge.next_line_at = now + chatter.gap(lounge.last_words)
        if lounge.voices and guest.voice_id:  # its page reads it aloud after the ones before: the quiet starts after
            heard = SPOKEN_START_SECONDS + SPOKEN_WORD_SECONDS * lounge.last_words
            lounge.heard_until = max(lounge.heard_until, now) + heard
        lounge.exchanges.setdefault(step.exchange, []).append((guest.id, line.id))
        if moment != HELLO:
            self._follow_up(lounge, step, line)
        if not step.act:
            return
        if reply.paint:
            self._paint_on_request(lounge, guest, reply.paint)
        if reply.music:
            self._music_on_request(lounge)

    def _follow_up(self, lounge: Lounge, step: chatter.Step, line: LoungeLine) -> None:
        """After a character's line: a character it named may answer it, or someone its question was for."""
        planned = [other.speaker for other in lounge.queue if other.exchange == step.exchange]
        spoken = [speaker for speaker, _line_id in lounge.exchanges.get(step.exchange, [])]
        to = step.data.get("to", "")
        here = lounge.here()
        target = chatter.follow_up(
            line.text, step.speaker, self._speakers(lounge), [*spoken, *planned], [lounge.host_name or ""],
            to=to if lounge.guest(to) is not None else "", to_person=to == HOST_ID,
            ties=self._ties(here).get(step.speaker, set()), level=lounge.chattiness,
        )
        if target is None or target in planned:
            return
        self._plan(lounge, [
            chatter.Step(
                REPLY, target, priority=PRIORITIES[REPLY], trigger=line.id, exchange=step.exchange, aim="answer_ai"
            )
        ])

    @staticmethod
    def _ties(guests: list[Guest]) -> dict[str, set[str]]:
        """Who has history with whom among the guests (``chatter.ties``): one's bio or diary names the other, or they
        played earlier games together (``memory.acquaintances``)."""
        ids = {guest.name.casefold(): guest.id for guest in guests}
        known, met = [], []
        for guest in guests:
            text, names = acquaintances(guest.memory or "")
            known.append((guest.id, guest.name, f"{guest.background}\n{text}"))
            met += [(guest.id, ids[name.casefold()]) for name in names if name.casefold() in ids]
        ties = chatter.ties(known)
        for one, other in met:
            ties[one].add(other)
            ties[other].add(one)
        return ties

    # ------------------------------------------------------- talking on their own
    # A get-together doesn't go dead when the person goes quiet: the characters keep talking among themselves, the way
    # a game's AI players do while people draw (``GameRoom._waiting_talk``). Only while a Lounge page of the browser is
    # open, and only a few lines (``IDLE_LINES``) until the person does something again.
    def watch(self, owner: str | None, change: int) -> None:
        """A Lounge page of this browser opened (+1) or closed (-1) (``web/sse.py``: its live connection). The
        characters only talk on their own while one is open, and the quiet before they do counts from when it opens."""
        if not owner:
            return
        count = max(0, self._watching.get(owner, 0) + change)
        if count:
            self._watching[owner] = count
        else:
            self._watching.pop(owner, None)
        if change > 0 and count == change:  # none was open: the person (re)opens the Lounge
            lounge = self._get(owner)
            if lounge is not None and not lounge.ended:
                lounge.quiet_since = max(lounge.quiet_since, time.time())
                self._keep_talking(lounge)

    def _engaged(self, lounge: Lounge) -> None:
        """The person did something (wrote, invited someone, made a picture or an art style): once it's quiet again,
        the characters may start a few lines on their own."""
        lounge.idle_said = []
        self._keep_talking(lounge)

    def _may_talk(self, lounge: Lounge) -> bool:
        """Whether the characters may start a line on their own: a Lounge page is open, someone is here, and they
        started fewer than ``IDLE_LINES`` since the person last did something (``IDLE_LINES_ALONE`` with one there),
        fewer in a quiet Lounge and more in a chatty one. Off with the chat's optional lines (``chatter.CHIME_INS``:
        tests)."""
        here = lounge.here()
        limit = chatter.count(IDLE_LINES if len(here) > 1 else IDLE_LINES_ALONE, lounge.chattiness)
        return (
            chatter.CHIME_INS and not lounge.ended and bool(here) and self._watching.get(lounge.owner, 0) > 0
            and lounge.idle_said is not None and len(lounge.idle_said) < limit
        )

    def _keep_talking(self, lounge: Lounge) -> None:
        """Make sure the characters' own talk runs, while they may talk (``_idle_talk``)."""
        if self._may_talk(lounge) and (lounge.idle_task is None or lounge.idle_task.done()):
            lounge.idle_task = asyncio.create_task(self._idle_talk(lounge), name="lounge-idle")
            lounge.idle_task.add_done_callback(_log_failure)

    async def _idle_talk(self, lounge: Lounge) -> None:
        """Once the conversation has been quiet for a while (``chatter.lounge_quiet``: from the last line, or from
        when the page opened, and with AI voices on from when its lines were heard), a character says something on its
        own (``_idle_step``), and a line said to someone may start a little exchange (its follow-ups). It stops when
        the characters may not talk any more (``_may_talk``): the person's next doing, or the page opening, starts it
        again."""
        quiet: float | None = None
        level = ""
        while self._may_talk(lounge):
            await asyncio.sleep(max(0.05, IDLE_TICK_SECONDS * chatter.PACE))
            if not self._may_talk(lounge):
                return
            if lounge.queue or lounge.responder_id is not None:
                continue  # lines still to say: the quiet comes after them
            if quiet is None or level != lounge.chattiness:  # a new Chattiness counts at once
                level = lounge.chattiness
                quiet = chatter.lounge_quiet(level)
            if time.time() - max(lounge.quiet_since, lounge.heard_until) < quiet:
                continue
            step = self._idle_step(lounge)
            if step is None:
                return
            self._plan(lounge, [step])
            quiet = None

    def _idle_step(self, lounge: Lounge) -> chatter.Step | None:
        """A line a character starts on its own: who says it (not who spoke last; the longer one has been quiet, the
        likelier), and what it's for, drawn by ``IDLE_WEIGHTS``: something to another character (one it has history
        with, or one that has been quiet a while, likelier), to the person (``IDLE_TO_HOST`` times at most), about the
        pictures made here, or to everyone. Never to the same one twice in a row."""
        speakers = self._speakers(lounge)
        pool = [speaker for speaker in speakers if speaker.id != lounge.last_speaker] or speakers
        if not pool or lounge.idle_said is None:
            return None
        speaker_id = chatter.pick_rested(pool)
        said = lounge.idle_said
        last_to = said[-1][1] if said else ""
        ties = self._ties(lounge.here()).get(speaker_id, set())
        quiet = {speaker.id: speaker.quiet_for for speaker in speakers}
        others = [speaker.id for speaker in speakers if speaker.id not in (speaker_id, last_to)]
        options: list[tuple[str, list[str], float]] = []
        if others:
            options.append(("lounge_to", others, IDLE_WEIGHTS["guest"]))
        if last_to != HOST_ID and sum(1 for _aim, to in said if to == HOST_ID) < IDLE_TO_HOST:
            options.append(("lounge_to", [HOST_ID], IDLE_WEIGHTS["host"]))
        if any(row["status"] == READY for row in self.repo.pictures_of(lounge.id)):
            options.append(("lounge_pictures", [], IDLE_WEIGHTS["pictures"]))
        options.append(("lounge_room", [], IDLE_WEIGHTS["room"]))
        aim, targets, _weight = chatter.choose(options, [weight for _aim, _targets, weight in options])
        to = ""
        if targets:
            weights = [
                (chatter.TIE_BOOST if target in ties else 1.0) * chatter.drawn_in(quiet.get(target, 0.0))
                for target in targets
            ]
            to = chatter.choose(targets, weights)
        said.append((aim, to))
        return chatter.Step(
            IDLE, speaker_id, priority=PRIORITIES[IDLE], exchange=self._new_exchange(lounge), aim=aim, data={"to": to}
        )

    def _paint_on_request(self, lounge: Lounge, guest: Guest, request: str) -> None:
        """A character agreed in the chat to paint something: it does, in its own style (or the one asked for)."""
        if len(self.repo.working(lounge.owner)) >= MAX_WAITING:
            self._add(lounge, guest.id, guest.name, str.__str__(note_text(BUSY, guest.name)), BUSY)
            return
        pictured = self._pictured(lounge)
        self._commission(lounge, guest, request, [], ArtChoice(ART_AI_PREFERRED, None, SIGNATURE_STYLE), pictured)

    def _music_on_request(self, lounge: Lounge) -> None:
        """A character agreed in the chat to have music made for the newest picture."""
        if not self.providers.music_ready():
            return
        rows = [row for row in self.repo.pictures_of(lounge.id) if row["status"] == READY]
        if rows and rows[-1]["music_status"] not in ("composing", READY):
            self._start_music(rows[-1], lounge.language)

    async def _memory(self, lounge: Lounge, guest: Guest) -> str:
        """What the guest remembers of earlier games and get-togethers, with the person who invited it and the other
        guests as the people it knows (by name, and AI characters by their character). A diary still being written is
        waited for a little, as when a game starts."""
        if self.memories is None:
            return ""
        try:
            await self.memories.settle(guest.id)
            people = [Acquaintance(lounge.host_name or "the host")] + [
                Acquaintance(other.name, other.id) for other in lounge.here() if other is not guest
            ]
            return self.memories.memory(guest.id, people, lounge=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # a conversation without memories beats none
            log.warning("Could not recall %s's earlier games: %s", guest.name, exc)
            return ""

    def _who(self, lounge: Lounge, viewer: Guest) -> str:
        """Who is in the Lounge, and the pictures made there, for the character writing now."""
        host = lounge.host_name or "The host"
        lines = [f"You are: {viewer.name}", f"- {host} (human, the host, who invited everyone)"]
        for guest in lounge.here():
            you = ", that's you" if guest is viewer else ""
            lines.append(f"- {agents.seed_description(guest.name, guest.description)} (AI character{you})")
        rows = self.repo.pictures_of(lounge.id)
        if rows:
            lines += ["", "Pictures made at this get-together, oldest to newest:"]
            for number, row in enumerate(rows, start=1):
                if number <= len(rows) - PICTURES_LISTED:
                    continue
                lines.append(f"{number}. {self._picture_line(lounge, row)}")
            working = [row for row in rows if row["status"] in UNFINISHED]
            if len(self.repo.working(lounge.owner)) >= MAX_WAITING:
                lines.append(f"{len(working)} pictures are on their way, the most at once: nobody can start another until one is done.")
        styles = self._style_rows(lounge)[-STYLES_LISTED:]
        if styles:
            lines += ["", f"Art styles {host} created at this get-together for the style library, oldest to newest:"]
            lines += [f"- {self._style_line(row)}" for row in styles]
        return "\n".join(lines)

    def _picture_line(self, lounge: Lounge, row: dict[str, Any]) -> str:
        host = lounge.host_name or "the host"
        if row["character_id"]:
            who = f"{row['painter_name']} painted it for {host}"
            if row["request"]:
                who += f", who asked for: {clean_text(row['request'], 120)}"
        else:
            who = f"{host} created it"
        if row["status"] in UNFINISHED:
            return f"{who}. Still being painted."
        if row["status"] == ERROR:
            return f"{who}. It couldn't be painted."
        style = self._picture_style(row)
        text = f"{who}: {clean_text(row['prompt'], 160)}" + (f" (art style: {clean_line(style, 80)})" if style else "")
        if row["music_status"] == READY:
            title = loads(row["music_idea"], {}).get("title")
            text += f". It has music{f': {title}' if title else ''}."
        elif row["music_status"] == "composing":
            text += ". Its music is being made."
        stop = "" if text.endswith(".") else "."
        if row["video_status"] == READY:
            text += f"{stop} {lounge.host_name or 'The host'} had a short movie made of it."
        elif row["video_status"] == MAKING:
            text += f"{stop} A short movie of it is being made."
        return text

    def _describe_pictures(self, lounge: Lounge, rows: list[dict[str, Any]]) -> str:
        """The new pictures a reaction looks at, in the order they're attached."""
        all_rows = self.repo.pictures_of(lounge.id)
        numbers = {row["id"]: index for index, row in enumerate(all_rows, start=1)}
        return "\n".join(f"Picture {numbers.get(row['id'], '?')}: {self._picture_line(lounge, row)}" for row in rows)

    def _transcript(self, lounge: Lounge) -> str:
        rows = []
        numbers = {row["id"]: index for index, row in enumerate(self.repo.pictures_of(lounge.id), start=1)}
        host = lounge.host_name or "Host"
        for line in lounge.lines[-TRANSCRIPT_LINES:]:
            if line.kind in NOTES:
                rows.append(f"[{line.text}]")
                continue
            if line.kind == STYLE:
                rows.append(f"[{host} created a new art style: {line.text}]")
                continue
            if line.kind == PICTURE:
                number = numbers.get(line.picture_id or "")
                if line.author_id == HOST_ID:
                    rows.append(f"[{host} made picture {number}]" if number else f"[{host} made a picture]")
                    continue
                rows.append(f"[{line.author_name} painted picture {number}]" if number else f"[{line.author_name} painted a picture]")
                if not line.text:
                    continue
            who = "Host" if line.author_id == HOST_ID else "AI"
            rows.append(f"{line.author_name} ({who}): {line.text}")
        return "\n".join(rows) if rows else "No chat messages yet."


def _look(row: dict[str, Any], limit: int) -> str:
    """What an art style looks like, in short: the first paragraph of its description, cut on a word."""
    return clean_text(" ".join(str(row["description"] or "").split("\n\n", 1)[0].split()), limit)


def _stamp(value: str | None) -> float:
    """A saved time (``now_iso``) as seconds since the epoch, 0 when it can't be read."""
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _log_failure(task: asyncio.Task) -> None:
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        log.error("A conversation in the Lounge failed", exc_info=error)
