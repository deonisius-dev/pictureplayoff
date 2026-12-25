"""Keeps track of the rooms that are open right now."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import TYPE_CHECKING, Any

from .. import config
from ..ai.chatter import chattiness
from ..events import ROOMS
from ..i18n import Msg, language_of
from ..util import clean_line
from .models import AI_PICTURES, CLOSED, FINAL, GAMEPLAYS, LOBBY, OBSERVER, Player, RoomOptions
from .room import GameError, GameRoom

if TYPE_CHECKING:
    from ..context import AppContext

log = logging.getLogger(__name__)

CODE_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"  # no I or O, they look like 1 and 0
IDLE_LOBBY_SECONDS = 3 * 3600
IDLE_FINISHED_SECONDS = 2 * 3600
CLOSED_GRACE_SECONDS = 90
# A new game's rounds before December 2026: a host's saved settings from then (no "defaultRounds" in them) that still
# have it never changed the rounds (see RoomManager.remembered).
EARLIER_DEFAULT_ROUNDS = 6


class RoomManager:
    def __init__(self, ctx: AppContext):
        self.ctx = ctx
        self.rooms: dict[str, GameRoom] = {}
        self._janitor: asyncio.Task | None = None
        # Rooms that are gone (cleaned up, or replaced by their rematch) but still composing music: it goes on to the
        # Gallery, and the server's shutdown stops it.
        self._retired: set[GameRoom] = set()

    # ---------------------------------------------------------------- lookups
    def get(self, code: str | None) -> GameRoom | None:
        return self.rooms.get((code or "").strip().upper())

    def require(self, code: str) -> GameRoom:
        room = self.get(code)
        if room is None:
            raise GameError("That game is not running anymore.")
        return room

    def _new_code(self) -> str:
        for _ in range(500):
            code = "".join(random.choice(CODE_LETTERS) for _ in range(4))
            if code not in self.rooms:
                return code
        raise GameError("Could not create a room code. Try again.")

    def active_room_for(self, session_hash: str | None) -> GameRoom | None:
        """The game this browser is playing in right now (lobby to results), if any.

        A finished game (champion crowned) doesn't count, so its players can host the next one.
        """
        if not session_hash:
            return None
        for room in self.rooms.values():
            if room.phase in (FINAL, CLOSED):
                continue
            player = room.player_for_session(session_hash)
            if player is not None and not player.left:
                return room
        return None

    def summaries(self, session_hash: str | None = None) -> list[dict[str, Any]]:
        result = []
        for room in sorted(self.rooms.values(), key=lambda r: r.created_at, reverse=True):
            if room.phase == CLOSED:
                continue
            host = room.host
            me = room.player_for_session(session_hash)
            result.append(
                {
                    "code": room.code,
                    "phase": room.phase,
                    "hostName": host.name if host else "",
                    "players": [
                        {"name": p.name, "color": p.color, "kind": p.kind,
                         "avatarUrl": self.ctx.media.url(p.avatar_rel) if p.avatar_rel else ""}
                        for p in room.ordered() if not p.left
                    ],
                    "round": len(room.rounds),
                    "totalRounds": room.options.rounds,
                    "joinable": room.phase == LOBBY,
                    "mine": bool(me and not me.left),
                    "active": room.phase != FINAL,  # a game in play blocks hosting another one
                }
            )
        return result

    def in_play(self) -> int:
        """How many games are being played right now (from the first round to the last results). Stopping the server ends
        them, so whoever is about to stop it is asked first."""
        return sum(room.phase not in (LOBBY, FINAL, CLOSED) for room in list(self.rooms.values()))

    def character_changed(self, character_id: str) -> None:
        """Library hook: a character changed, so lobbies showing it refresh their copy, and games it plays in
        follow its voice (a new one, or none)."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return
        for room in list(self.rooms.values()):
            if not any(p.character_id == character_id and not p.left for p in room.players.values()):
                continue
            if room.phase == LOBBY:
                room._spawn(room.refresh_character(character_id), "refresh-character")
            elif room.phase != CLOSED and room.options.voices:
                room._spawn(room.refresh_voice(character_id), "refresh-voice")

    def characters_in_use(self, lounge: bool = True) -> set[str]:
        """The AI characters in an open game, a lobby too, and (``lounge``) in a conversation going on in the Lounge:
        their voices stay when a voice slot is needed."""
        in_games = {
            player.character_id
            for room in self.rooms.values()
            if room.phase != CLOSED
            for player in room.players.values()
            if player.character_id and not player.left
        }
        return in_games | self.ctx.lounge.characters_in_use() if lounge else in_games

    # --------------------------------------------------------------- creation
    async def create(
        self, host_name: str, session_hash: str, ai_language: str = "", language: str = ""
    ) -> tuple[GameRoom, Player]:
        """A new game in the lobby, with the settings its host had in their last game (``remembered``). Without any,
        ``ai_language`` starts as the language the host's screen is in (the browser sends it; empty for English, so
        each AI keeps the language of its name), and every custom deck starts selected along with the Starter deck
        for that screen's language (``language``, a code; English if there's none)."""
        playing = self.active_room_for(session_hash)
        if playing is not None:
            raise GameError(Msg(
                "You're already in a game (room {code}). Finish it or leave it before hosting a new one.", code=playing.code
            ))
        code = self._new_code()
        options = RoomOptions(
            ai_language=clean_line(ai_language, config.MAX_LANGUAGE_LENGTH),
            topic_decks=self.ctx.topics.default_decks(language),
        )
        saved = self.ctx.games.host_settings(session_hash) if session_hash else None
        commentator = None
        if saved:
            options = self.remembered(options, saved, language)
            commentator = saved.get("commentator")
        room = GameRoom(self.ctx, code, options=options)
        self.rooms[code] = room
        try:
            player = await room.add_human(host_name, session_hash, host=True)
        except Exception:
            self.rooms.pop(code, None)
            self.ctx.games.delete_game(room.game_id)
            raise
        if isinstance(commentator, str) and commentator:
            try:
                await room.add_ai(player.id, commentator, OBSERVER)
            except GameError as exc:  # the character was deleted since, say
                log.info("The remembered commentator can't join the new game: %s", exc)
        self.ctx.hub.publish(ROOMS)
        return room, player

    def remembered(self, fresh: RoomOptions, saved: dict[str, Any], language: str = "") -> RoomOptions:
        """A new game's options from the ones its host had last time (``saved``, see GameRoom._remember_settings),
        on top of a new game's (``fresh``). Whatever doesn't hold any more is left as in a new game: a tag, deck or
        theme deleted since, a number out of range, voices or videos whose AI service isn't set up now. In another
        screen language the AI language is the new screen's, and a Starter deck that was the only one follows it,
        as in the lobby; a deck made since the last game starts selected, as in a new game. Rounds left at the default
        they were saved under follow a new game's, so a new version can change it. (Music needs its AI service set up,
        like voices and videos.)"""
        old = saved.get("options") if isinstance(saved.get("options"), dict) else {}
        options = fresh.copy()

        def number(key: str, low: int, high: int, default: int) -> int:
            value = old.get(key)
            return value if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high else default

        # Rounds left at the default follow this version's: only a number the host picked is kept.
        if old.get("rounds") == saved.get("defaultRounds", EARLIER_DEFAULT_ROUNDS):
            options.rounds = fresh.rounds
        else:
            options.rounds = number("rounds", config.MIN_ROUNDS, config.MAX_ROUNDS, fresh.rounds)
        options.timer = old.get("timer") is True
        options.timer_minutes = number("timerMinutes", config.MIN_TIMER_MINUTES, config.MAX_TIMER_MINUTES, fresh.timer_minutes)
        options.use_people = old.get("usePeople") is True
        known_tags = {tag.lower() for tag in self.ctx.people.tags()}
        tags = old.get("peopleTags") if isinstance(old.get("peopleTags"), list) else []
        options.people_tags = [tag for tag in self.ctx.people.clean_tags(tags) if tag.lower() in known_tags]
        options.voices = old.get("voices") is True and self.ctx.providers.voice_ready()
        options.videos = old.get("videos") is True and self.ctx.providers.video_ready()
        options.music = old.get("music") is True and self.ctx.providers.music_ready()
        options.gameplay = old.get("gameplay") if old.get("gameplay") in GAMEPLAYS else fresh.gameplay
        options.ai_pictures = old.get("aiPictures") if old.get("aiPictures") in AI_PICTURES else fresh.ai_pictures
        options.chattiness = chattiness(old.get("chattiness"))
        themes = old.get("styleThemes") if isinstance(old.get("styleThemes"), list) else []
        options.style_themes = self.ctx.art_styles.valid_theme_ids(themes)
        same_language = language_of(str(saved.get("language") or "")) == language_of(language)
        if same_language and isinstance(old.get("aiLanguage"), str):
            options.ai_language = clean_line(old["aiLanguage"], config.MAX_LANGUAGE_LENGTH)
        topics = self.ctx.topics
        decks = topics.valid_deck_ids(old.get("topicDecks") if isinstance(old.get("topicDecks"), list) else [])
        if not same_language:
            before, after = topics.starter_id(str(saved.get("language") or "")), topics.starter_id(language)
            if [deck for deck in decks if topics.is_starter(deck)] == [before] and after:
                decks = topics.valid_deck_ids([after if deck == before else deck for deck in decks])
        if not decks:  # every deck it had is gone
            options.topic_decks = list(fresh.topic_decks)
            return options
        known = saved.get("decks")
        made_since = [
            deck for deck in fresh.topic_decks if isinstance(known, list) and not topics.is_starter(deck) and deck not in known
        ]
        options.topic_decks = topics.valid_deck_ids([*decks, *made_since])
        return options

    async def rematch(self, room: GameRoom, by: str) -> GameRoom:
        """Start a fresh game in the same room with the same people and AI players."""
        async with room.lock:
            room._require_host(by)
            if room.phase != FINAL:
                raise GameError("You can start a rematch once the champion is crowned.")
        options = room.options.copy()
        options.topic_decks = self.ctx.topics.game_decks(options.topic_decks)  # a deck deleted since is gone
        fresh = GameRoom(self.ctx, room.code, options=options)
        returning = [p for p in room.ordered() if not p.left]
        # The host goes first so they can re-add the AI players.
        returning.sort(key=lambda p: (p.id != room.host_id, not p.is_human, p.seat))
        for old in returning:
            try:
                if old.is_human:
                    player = await fresh.add_human(old.name, old.session_hash or "", host=old.id == room.host_id)
                elif old.character_id:
                    player = await fresh.add_ai(fresh.host_id or "", old.character_id, old.role)
                else:
                    continue
            except GameError as exc:
                log.warning("Could not bring %s into the rematch: %s", old.name, exc)
                continue
            player.color = old.color
            fresh.ctx.games.update_player(player.id, color=old.color)
        await self._retire(room)  # the last game's music still being composed comes to its Gallery
        self.ctx.memories.game_over(room.game_id)  # the AI players' diaries of the game just played
        self.rooms[room.code] = fresh
        fresh._touch(rooms=True)
        return fresh

    async def forget_memory(self, character_id: str) -> None:
        """A character's memory was reset: the games it's in forget it too."""
        for room in list(self.rooms.values()):
            await room.forget_memory(character_id)

    # ---------------------------------------------------------------- cleanup
    def start(self) -> None:
        if self._janitor is None:
            self._janitor = asyncio.create_task(self._sweep_forever())

    async def _sweep_forever(self) -> None:
        while True:
            await asyncio.sleep(30)
            try:
                await self.sweep()
            except Exception:  # pragma: no cover - defensive
                log.exception("Room cleanup failed")

    async def sweep(self) -> None:
        now = time.time()
        for code, room in list(self.rooms.items()):
            idle = now - room.last_activity
            connected = any(p.connections for p in room.players.values())
            if room.phase == CLOSED and idle > CLOSED_GRACE_SECONDS:
                self.rooms.pop(code, None)
                await self._retire(room)
            elif room.phase == FINAL and idle > IDLE_FINISHED_SECONDS and not connected:
                await room.close(None, Msg("The game ended."))
            elif room.phase == LOBBY and idle > IDLE_LOBBY_SECONDS and not connected:
                await room.close(None, Msg("The lobby closed after a long time without players."))
        self._retired = {room for room in self._retired if room.lasting_work()}
        self.ctx.hub.publish(ROOMS)

    async def _retire(self, room: GameRoom) -> None:
        """A room that's gone stops, except the music it's still composing: that goes on to the Gallery."""
        await room.shutdown(keep_lasting=True)
        if room.lasting_work():
            self._retired.add(room)

    async def shutdown(self) -> None:
        if self._janitor:
            self._janitor.cancel()
        for room in [*self.rooms.values(), *self._retired]:
            await room.shutdown()
