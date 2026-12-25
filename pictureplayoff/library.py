"""The reusable libraries: AI characters, people references, the topic decks and the art styles."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import re
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import config, i18n
from .ai import agents, chatter
from .alphabets import language_of_name, screen_language
from .content import prompts
from .content.art_styles import CUSTOM_THEME_ID, CUSTOM_THEME_NAME, ArtStyle, ArtStyleLibrary, group
from .custom_ai.contract import VOICES
from .db.repos import ArtStyleRepo, CharacterRepo, PeopleRepo, TopicRepo
from .events import LIBRARY, EventHub
from .i18n import DEFAULT as DEFAULT_LANGUAGE
from .i18n import Msg, catalogs, stored, translate
from .media import MediaError, MediaStore, audio_suffix
from .providers import ImageInput, ProviderError, ProviderRegistry, VoiceLimitReached, VoiceNotFound, person_alt
from .providers.base import sample_line
from .providers.elevenlabs_provider import DEMO_VOICE_PREFIX
from .providers.problems import explain
from .providers.queue import SPEECH, VOICE
from .util import clean_line, dumps, loads, new_id, now_iso

if TYPE_CHECKING:
    from .memory import MemoryService

log = logging.getLogger(__name__)

# A voice cloned from a recording has the recording's own accent: its profile is empty, so its lines get no accent tag.
CLONED_PROFILE = "{}"
RECORDING_SUFFIXES = (".mp3", ".wav", ".m4a", ".mp4", ".aac", ".ogg", ".oga", ".opus", ".flac", ".webm")


class LibraryError(ValueError):
    """A user-facing validation problem."""


ELEVENLABS_PLANS_URL = "https://elevenlabs.io/app/subscription"  # where a plan that keeps more voices is picked
# Saved as a character's voice error when a game started without room for its voice (the host chose so, or the
# account couldn't say how full it was): its page then says why it has none.
NO_VOICE_ROOM = Msg("Your ElevenLabs account had no room for another voice.")


class VoiceRoomNeeded(LibraryError):
    """The voice account has no room for the voices asked for. Someone picks which characters' voices go to make room
    (``choices``, least recently played first), or goes without: PicturePlayoff never deletes a voice by itself to
    make room for another. The API answers with ``view()`` as ``voiceRoom`` (status 409)."""

    def __init__(
        self,
        message: str,
        waiting: list[str],
        needed: int,
        slots: tuple[int, int] | None,
        choices: list[dict[str, Any]],
    ):
        super().__init__(message)
        self.waiting = waiting  # the characters waiting for a voice
        self.needed = needed  # how many voices have to go to make room for them
        self.slots = slots  # (used, limit), when the voice account says
        self.choices = choices

    def view(self) -> dict[str, Any]:
        return {
            "waiting": self.waiting,
            "needed": self.needed,
            "used": self.slots[0] if self.slots else None,
            "limit": self.slots[1] if self.slots else None,
            "choices": self.choices,
            "plansUrl": ELEVENLABS_PLANS_URL,
        }


def stored_error(text: str | None) -> str:
    """A character's saved error message, ready to translate (see ``i18n.stored``)."""
    return stored(
        text,
        "The portrait could not be painted: {detail}",
        "Unexpected error: {detail}",
        "The change couldn't be made: {detail}",
        "The voice couldn't be cloned: {detail}",
        "The voice couldn't be deleted: {detail}",
    )


# ============================================================ starter characters
STARTER_KEY = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")  # a character's own key in its set: "dracula"
STARTER_PORTRAIT_SUFFIX = ".jpg"


@dataclass(frozen=True)
class StarterCharacter:
    """An AI character that comes with the game, in one screen language's set: an entry of
    ``content/characters/<language>.json``, with its portrait in ``content/characters/<language>/<key>.jpg``.

    Its profile and summary were written, and its portrait painted, by the game's own prompts, the way any character
    is made from its name and description (an entry's ``profileHint`` holds words that were added to its description
    for the profile only, such as whom it knows). It has no voice: one is made when it first plays a game with AI
    voices on, as for any character.
    """

    language: str  # a screen language's code, like "ru"
    key: str
    name: str
    description: str
    summary: str
    background: str
    portrait_description: str
    art_style: str
    portrait: Path

    @property
    def id(self) -> str:
        """How the library knows it (``characters.starter``): its language and its own key, "en:dracula"."""
        return f"{self.language}:{self.key}"

    def fields(self) -> tuple[str, ...]:
        return (self.name, self.description, self.summary, self.background, self.portrait_description,
                self.art_style, *FINGERPRINT_TAIL)

    def fingerprint(self) -> str:
        return starter_fingerprint(self.fields(), self.portrait.read_bytes())

    @property
    def speaks(self) -> str:
        """The language it speaks: its name's alphabet's, as for any character (its set's for a name with no letters)."""
        return language_of_name(self.name, screen_language(self.language))


# A character had a Chattiness of its own until 2026-12-18 (it's the game's now), and its fingerprint had that too: every
# one that comes with the game was "normal". It stays in, so the fingerprints libraries hold still match, and a newer
# version still updates the characters nobody changed.
FINGERPRINT_TAIL = (chatter.NORMAL,)


def starter_fingerprint(fields: Iterable[str], portrait: bytes) -> str:
    """A character that came with the game in one hash: its words and its portrait. A newer version of it updates the
    one in the library only while that one is still exactly what was put there."""
    digest = hashlib.sha256()
    for text in fields:
        digest.update(str(text or "").encode("utf-8"))
        digest.update(b"\0")
    digest.update(hashlib.sha256(portrait).digest())
    return digest.hexdigest()


def starter_language(key: str | None) -> str | None:
    """The screen language a character that came with the game belongs to ("en:dracula": "en"), else None."""
    return key.split(":", 1)[0] if key and ":" in key else None


def _starter(language: str, entry: Any, portraits: Path) -> StarterCharacter | None:
    """One entry of a set, or None when it's missing something (its key, name, profile or portrait)."""
    if not isinstance(entry, dict):
        return None
    key = str(entry.get("key") or "").strip()
    starter = StarterCharacter(
        language=language,
        key=key,
        name=clean_line(entry.get("name"), config.MAX_NAME_LENGTH),
        description=" ".join(str(entry.get("description") or "").split())[: config.MAX_DESCRIPTION_LENGTH],
        summary=" ".join(str(entry.get("summary") or "").split()),
        background=str(entry.get("background") or "").strip(),
        portrait_description=str(entry.get("portraitDescription") or "").strip(),
        art_style=str(entry.get("artStyle") or "").strip(),
        portrait=portraits / f"{key}{STARTER_PORTRAIT_SUFFIX}",
    )
    complete = all((starter.name, starter.background, starter.portrait_description, starter.art_style))
    return starter if STARTER_KEY.match(key) and complete and starter.portrait.is_file() else None


def load_starter_characters(folder: Path) -> list[StarterCharacter]:
    """The characters that come with the game, from every ``<language>.json`` in ``folder``: English's set first (a
    screen language without a set of its own shows it), then by language code, each set in its file's order."""
    found = folder.glob("*.json") if folder.is_dir() else []
    paths = sorted(found, key=lambda path: (path.stem.lower() != DEFAULT_LANGUAGE, path.stem.lower()))
    starters: list[StarterCharacter] = []
    for path in paths:
        language = path.stem.lower()
        try:
            entries = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.error("Could not read the AI characters in %s: %s", path, exc)
            continue
        keys: set[str] = set()
        for entry in entries if isinstance(entries, list) else []:
            starter = _starter(language, entry, path.parent / language)
            if starter is None or starter.key in keys:
                log.error("Skipping an AI character in %s that is incomplete or repeated: %s", path.name,
                          entry.get("key") if isinstance(entry, dict) else entry)
                continue
            keys.add(starter.key)
            starters.append(starter)
    return starters


def listed_starters(folder: Path) -> set[str]:
    """Every character the sets in ``folder`` list ("en:dracula"), whether or not its entry can be read: one a set still
    lists never leaves the library, and nothing of a set whose file can't be read does (``install_starters``)."""
    listed: set[str] = set()
    for path in folder.glob("*.json") if folder.is_dir() else []:
        try:
            entries = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for entry in entries if isinstance(entries, list) else []:
            key = str(entry.get("key") or "").strip() if isinstance(entry, dict) else ""
            if key:
                listed.add(f"{path.stem.lower()}:{key}")
    return listed


def _stamp(moment: datetime) -> str:
    """A time as the database keeps them (``util.now_iso``)."""
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


# ==================================================================== characters
class CharacterService:
    def __init__(
        self,
        repo: CharacterRepo,
        media: MediaStore,
        providers: ProviderRegistry,
        hub: EventHub,
        memories: MemoryService | None = None,
    ):
        self.repo = repo
        self.media = media
        self.providers = providers
        self.hub = hub
        self.memories = memories  # what each character remembers of earlier games, shown on its page
        self._jobs: dict[str, asyncio.Task] = {}
        self._voice_locks: dict[str, asyncio.Lock] = {}
        self._voice_service: str | None = None  # whose voices the characters' voice columns hold (sync_voices)
        self._listeners: list[Callable[[str], None]] = []
        self._summaries: asyncio.Task | None = None  # summing up the characters that have no summary yet
        self.starters: list[StarterCharacter] = []  # the characters that come with the game (install_starters)

    def add_listener(self, listener: Callable[[str], None]) -> None:
        """Call ``listener(character_id)`` whenever a character's details change (used by lobbies)."""
        self._listeners.append(listener)

    def start(self) -> None:
        """Once the server runs: characters made before they had a one-sentence summary get theirs."""
        if self._summaries is None:
            self._summaries = asyncio.create_task(self.write_missing_summaries())

    async def shutdown(self) -> None:
        if self._summaries is not None and not self._summaries.done():
            self._summaries.cancel()

    # ---------------------------------------------------------------- views
    def public(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            # Who the character is, in one sentence AI wrote from its profile: the lists of characters show it.
            "summary": row["summary"],
            "status": row["status"],
            "statusDetail": stored(row["status_detail"]),
            "error": stored_error(row["error"]),
            "busy": row["id"] in self._jobs,
            "portraitUrl": self.media.url(row["portrait_image"]) if row["portrait_image"] else "",
            # What its maker wants in its portrait and its voice, in their own words: every new one follows them.
            "portraitNotes": row.get("portrait_notes") or "",
            "voiceNotes": row.get("voice_notes") or "",
            "background": row["background"],
            "artStyle": row["art_style"],
            "voice": {
                "status": row["voice_status"],
                "error": stored_error(row["voice_error"]),
                "ready": bool(row["voice_id"]),
                "sampleUrl": self.media.url(row["voice_sample"]) if row["voice_sample"] else "",
                "profile": self._public_profile(row),
                "cloned": bool(row["voice_recording"]),  # its voice is cloned from a recording someone added
            },
            "memory": self.memories.view(row["id"]) if self.memories else None,
            # A character that came with the game, and the screen language whose set it's in: the lists show the
            # set in the screen's language (``listed``). None: one people made.
            "starter": bool(row.get("starter")),
            "language": starter_language(row.get("starter")),
            # The language it speaks wherever the AI language is left to each AI (in English: "Russian"), set from the
            # alphabet of its name when it was made.
            "speaks": self.speaks(row),
            "createdAt": row["created_at"],
            "lastUsedAt": row["last_used_at"],
        }

    def _public_profile(self, row: dict[str, Any]) -> dict[str, str] | None:
        """What AI worked out about the character's voice, for the AI characters page (in English, as the audio
        tags use it), or None before it's worked out."""
        profile = self.profile_of(row)
        if profile is None:
            return None
        return {
            "gender": profile.gender,
            "age": profile.age,
            "language": profile.language,
            "accent": profile.accent,
            "foreignAccent": profile.foreign_accent,
        }

    def list(self) -> list[dict[str, Any]]:
        self.sync_voices()
        return [self.public(row) for row in self.repo.list()]

    def starter_languages(self) -> list[str]:
        """The screen languages that have a set of characters coming with the game, English first."""
        return list(dict.fromkeys(starter.language for starter in self.starters))

    def starter_set(self, language: str | None) -> str:
        """Whose set of characters a screen language shows: its own, else English's."""
        code = (language or "").strip().lower()
        return code if code in self.starter_languages() else DEFAULT_LANGUAGE

    def listed(self, language: str | None) -> list[dict[str, Any]]:
        """The characters a screen language lists (``components.listedCharacters`` in the browser does the same):
        everyone people made, and the ones that came with the game in its set."""
        shown = self.starter_set(language)
        return [view for view in self.list() if not view["starter"] or view["language"] == shown]

    def get_row(self, character_id: str) -> dict[str, Any]:
        self.sync_voices()
        row = self.repo.get(character_id)
        if row is None:
            raise LibraryError("That AI character no longer exists.")
        return row

    # --------------------------------------------------------- voice services
    def sync_voices(self) -> None:
        """Put each character's voice for the voice service in use (``providers.voice()``: ElevenLabs, the offline
        demo or a custom AI) in its voice columns, and keep its voices for the others (``character_voices``), so a
        service switched off and on again finds its voices as it left them, and nothing is left in an account unused.
        Cheap when the service hasn't changed: every voice job calls it."""
        active = self.providers.voice().id
        if self._voice_service == active:
            return
        changed: list[str] = []
        with self.repo.db.transaction():
            waiting = {(item["character_id"], item["service"]): item for item in self.repo.parked_voices()}
            for row in self.repo.list():
                service = row.get("voice_service") or ""
                if service == active:
                    continue
                if row.get("voice_id") and service:
                    self.repo.park_voice(row["id"], service, row["voice_id"], row.get("voice_sample"))
                kept = waiting.get((row["id"], active))
                if kept is not None:
                    self.repo.unpark_voice(row["id"], active)
                    self.repo.update(row["id"], voice_id=kept["voice_id"], voice_sample=kept["voice_sample"],
                                     voice_status="ready", voice_error="", voice_service=active)
                else:
                    self.repo.update(row["id"], voice_id=None, voice_sample=None, voice_error="", voice_service=active,
                                     voice_status="none")
                if row.get("voice_id") or kept is not None:
                    changed.append(row["id"])
        self._voice_service = active
        if changed:
            log.info("The voice service is now %s: %d characters' voices changed with it", active, len(changed))
        for character_id in changed:
            self._changed(character_id)

    def _keep_voice(self, character_id: str, service: str, voice_id: str, **fields: Any) -> bool:
        """A voice just made by ``service``: the character's voice when that service is still the one in use; else it
        waits for that service (the host switched services while it was being made). Returns which it was."""
        if service == self.providers.voice().id:
            self.repo.update(character_id, voice_id=voice_id, voice_service=service, voice_status="ready", voice_error="",
                             **fields)
            return True
        self.repo.park_voice(character_id, service, voice_id, None)
        self.repo.update(character_id, voice_status="none", voice_error="", **fields)
        return False

    def no_voices(self) -> str:
        """Why characters can't get voices now, and what to do."""
        if self.providers.custom_on():
            return self.providers.custom.cant(VOICES)
        return Msg("Add an ElevenLabs API key in Settings to give characters voices.")

    def voice_gone(self, name: str) -> str:
        """A character's voice that the voice service doesn't know any more."""
        if self.providers.custom_on():
            return Msg("{name}'s voice isn't in your custom AI any more. Create a new one.", name=name)
        return Msg("{name}'s voice isn't in the ElevenLabs account any more. Create a new one.", name=name)

    @staticmethod
    def speaks(row: dict[str, Any] | None) -> str:
        """The language a character speaks (in English, "Russian"): the one it got when it was made, from the alphabet
        of its name (``alphabets.language_of_name``). The prompts use it where the AI language is left to each AI."""
        if not row:
            return ""
        return str(row.get("speaks") or "") or language_of_name(row.get("name") or "")

    def fill_languages(self) -> None:
        """Characters made before characters had a language of their own get one, from the alphabet of their name: a
        starter's in its set's language when its name has no letters. Run as the server starts."""
        for row in self.repo.list():
            if not row.get("speaks"):
                fallback = screen_language(starter_language(row.get("starter")))
                self.repo.update(row["id"], speaks=language_of_name(row["name"], fallback))

    def _changed(self, character_id: str | None = None) -> None:
        self.hub.publish(LIBRARY)
        if character_id is None:
            return
        for listener in self._listeners:
            try:
                listener(character_id)
            except Exception:  # a lobby refresh must never break the library
                log.exception("Character listener failed for %s", character_id)

    # ---------------------------------------------------- starter characters
    def install_starters(self, starters: Iterable[StarterCharacter], listed: Iterable[str] | None = None) -> None:
        """Put the characters that come with the game (``content/characters``) in the library, each one once, as a
        character like any other: ready, with its profile and portrait, and no voice yet. One people deleted stays
        deleted, and one called like a character already there stays out (that one is theirs). A newer version of
        one replaces it while it's still exactly what was put there (nobody changed its words or portrait). One the
        game no longer comes with leaves the library (``_retire_starter``): one a set doesn't list
        any more (``listed``: every one the files list, ``listed_starters``; else the ones in ``starters``), in a set
        that was read. Run as the server starts, before anyone can see the library."""
        self.starters = list(starters)
        records = self.repo.starter_records()
        kept = set(listed) if listed is not None else {starter.id for starter in self.starters}
        sets = {starter_language(key) for key in kept}
        for key, recorded in records.items():
            row = self.repo.by_starter(key) if key not in kept and starter_language(key) in sets else None
            if row is not None:
                try:
                    self._retire_starter(row, recorded)
                except (OSError, MediaError, sqlite3.Error) as exc:  # the library works with it still there
                    log.error("Could not take %s out of the library: %s", row["name"], exc)
        taken = {row["name"].casefold() for row in self.repo.list()}
        now = datetime.now(timezone.utc)
        for index, starter in enumerate(self.starters):
            try:
                fingerprint = starter.fingerprint()
                if starter.id not in records:
                    if starter.name.casefold() in taken:
                        log.info("%s is in the library already: the one that comes with the game stays out.", starter.name)
                    else:
                        # A millisecond apart, so the lists (newest first) keep each set in its file's order.
                        self._install_starter(starter, now - timedelta(milliseconds=index))
                        taken.add(starter.name.casefold())
                    self.repo.record_starter(starter.id, fingerprint)
                elif records[starter.id] != fingerprint:
                    row = self.repo.by_starter(starter.id)
                    if row is not None and self._row_fingerprint(row) == records[starter.id]:
                        self._update_starter(row, starter)
                        log.info("%s, who comes with the game, was updated.", starter.name)
                    self.repo.record_starter(starter.id, fingerprint)
            except (OSError, MediaError, sqlite3.Error) as exc:  # the library works without it
                log.error("Could not put %s in the library: %s", starter.name, exc)

    def _retire_starter(self, row: dict[str, Any], recorded: str) -> None:
        """A character the game no longer comes with (a newer version's set left it out). Still exactly what was put
        there, it leaves the library, as if people had deleted it: its games in the Gallery keep their pictures. One with
        a voice (which took a voice of the ElevenLabs plan, and maybe a recording) or that people changed stays, as
        their own: it can be edited from then on, and the lists show it with the characters people made."""
        if row["voice_id"] or row["voice_recording"] or self._row_fingerprint(row) != recorded:
            self.repo.update(row["id"], starter=None)
            log.info("%s no longer comes with the game: it stays in the library as one of yours.", row["name"])
            return
        self.media.delete(row["portrait_image"])
        self.repo.delete(row["id"])
        self.repo.forget_starter(row["starter"])
        log.info("%s no longer comes with the game and left the library.", row["name"])

    def _copy_portrait(self, starter: StarterCharacter) -> str:
        rel = self.media.new_rel("characters", starter.portrait.suffix.lower())
        self.media.write_bytes(rel, starter.portrait.read_bytes())
        return rel

    def _install_starter(self, starter: StarterCharacter, created: datetime) -> None:
        rel = self._copy_portrait(starter)
        stamp = _stamp(created)
        self.repo.insert(
            {
                "id": new_id(),
                "name": starter.name,
                "description": starter.description,
                "summary": starter.summary,
                "status": "ready",
                "background": starter.background,
                "portrait_description": starter.portrait_description,
                "art_style": starter.art_style,
                "portrait_image": rel,
                "starter": starter.id,
                "speaks": starter.speaks,
                "created_at": stamp,
                "updated_at": stamp,
            }
        )

    def _update_starter(self, row: dict[str, Any], starter: StarterCharacter) -> None:
        rel = self._copy_portrait(starter)
        self.repo.update(
            row["id"],
            name=starter.name,
            description=starter.description,
            summary=starter.summary,
            background=starter.background,
            portrait_description=starter.portrait_description,
            art_style=starter.art_style,
            portrait_image=rel,
            speaks=starter.speaks,
        )
        if row["portrait_image"] and row["portrait_image"] != rel:
            self.media.delete(row["portrait_image"])

    def _row_fingerprint(self, row: dict[str, Any]) -> str:
        """A character in the library as ``starter_fingerprint`` sums it up, to tell whether people changed it."""
        try:
            portrait = self.media.read_bytes(row["portrait_image"]) if row["portrait_image"] else b""
        except (OSError, MediaError):
            portrait = b""
        fields = (row["name"], row["description"], row["summary"], row["background"], row["portrait_description"],
                  row["art_style"], *FINGERPRINT_TAIL)
        return starter_fingerprint(fields, portrait)

    # ---------------------------------------------------------------- edits
    @staticmethod
    def _validate(name: str, description: str) -> tuple[str, str]:
        name = clean_line(name, config.MAX_NAME_LENGTH)
        description = " ".join(str(description or "").split())[: config.MAX_DESCRIPTION_LENGTH]
        if not name:
            raise LibraryError("Give the AI character a name.")
        return name, description

    @staticmethod
    def _editable(row: dict[str, Any]) -> None:
        """A character that came with the game can't be changed (its words or portrait): a newer version of the
        game may update it (``install_starters``), and that only works while it's what was put there. Its voice can
        still be made, made anew or cloned, its memory reset, and it can be deleted."""
        if row.get("starter"):
            raise LibraryError(
                Msg("{name} comes with the game and can't be edited: a new version of PicturePlayoff may update them.",
                    name=row["name"])
            )

    async def create(self, name: str, description: str = "", role: str = "contestant") -> dict[str, Any]:
        """A new character, made in the background. It speaks the language of the alphabet its name is written in (a
        name without letters: the screen's language), from now on: its profile is written in it, and so is everything
        it says wherever the AI language is left to each AI."""
        name, description = self._validate(name, description)
        stamp = now_iso()
        character_id = new_id()
        self.repo.insert(
            {
                "id": character_id,
                "name": name,
                "description": description,
                "speaks": language_of_name(name, screen_language(i18n.current.get())),
                "status": "queued",
                "status_detail": Msg("Waiting to start"),
                "created_at": stamp,
                "updated_at": stamp,
            }
        )
        self.start_job(character_id, {"profile", "portrait"}, role)
        return self.public(self.get_row(character_id))

    async def update(self, character_id: str, name: str, description: str, regenerate: bool) -> dict[str, Any]:
        row = self.get_row(character_id)
        self._editable(row)
        name, description = self._validate(name, description)
        fields: dict[str, Any] = {"name": name, "description": description}
        if name != row["name"]:  # renamed: its language follows the alphabet of its new name
            fields["speaks"] = language_of_name(name, self.speaks(row))
        self.repo.update(character_id, **fields)
        if regenerate or row["status"] == "error":
            if not row["voice_recording"]:  # a voice cloned from a recording stays: it's the recording's
                await self._drop_voice(self.get_row(character_id))
            self.start_job(character_id, {"profile", "portrait"})
        self._changed(character_id)
        return self.public(self.get_row(character_id))

    async def edit(self, character_id: str, change: str, portrait: bool = True, voice: bool = True) -> dict[str, Any]:
        """AI rewrites the character's profile with a change its maker asks for ("much more menacing and evil"), then
        paints a new portrait from it (``portrait``). ``voice``: a voice designed from the old profile goes once the
        new one is in, so the next one is designed from it; a voice cloned from a recording stays."""
        row = self.get_row(character_id)
        self._editable(row)
        change = clean_line(change, agents.CHANGE_MAX)
        if not change:
            raise LibraryError("Say what should change.")
        if character_id in self._jobs or row["status"] in ("queued", "generating"):
            raise LibraryError(Msg("{name} is still being created. Try again in a minute.", name=row["name"]))
        if not row["background"]:
            raise LibraryError(Msg("{name} has no personality yet. Recreate it first.", name=row["name"]))
        parts = {"edit"} | ({"portrait"} if portrait else set()) | ({"voice"} if voice else set())
        self.start_job(character_id, parts, change=change)
        return self.public(self.get_row(character_id))

    async def regenerate(
        self, character_id: str, parts: Iterable[str], portrait_notes: str | None = None
    ) -> dict[str, Any]:
        """The profile, the portrait or both made anew. ``portrait_notes``: what its maker wants in the portrait, in
        their own words ("older, in a top hat"), kept for every portrait from now on (None: as they were)."""
        self._editable(self.get_row(character_id))
        if portrait_notes is not None:
            self.repo.update(character_id, portrait_notes=clean_line(portrait_notes, agents.NOTES_MAX))
        wanted = {part for part in parts if part in ("profile", "portrait")} or {"profile", "portrait"}
        if "profile" in wanted and not self.get_row(character_id)["voice_recording"]:
            await self._drop_voice(self.get_row(character_id))
        self.start_job(character_id, wanted)
        return self.public(self.get_row(character_id))

    async def delete(self, character_id: str) -> None:
        row = self.get_row(character_id)
        job = self._jobs.pop(character_id, None)
        if job is not None:
            job.cancel()
        await self._drop_voice(row)
        self.media.delete(row["portrait_image"])
        self.media.delete(row["voice_recording"])
        self.repo.delete(character_id)
        self._changed(character_id)

    # ----------------------------------------------------------- generation
    def start_job(self, character_id: str, parts: set[str], role: str = "contestant", change: str = "") -> asyncio.Task:
        """``parts``: "profile" (written anew), "edit" (rewritten with ``change``; "voice" then lets a designed voice
        go), "portrait" (painted anew)."""
        existing = self._jobs.get(character_id)
        if existing is not None and not existing.done():
            return existing
        self.repo.update(character_id, status="queued", status_detail=Msg("Waiting to start"), error="")
        task = asyncio.create_task(self._run_job(character_id, parts, role, change))
        self._jobs[character_id] = task
        task.add_done_callback(lambda _done, cid=character_id: self._jobs.pop(cid, None))
        self._changed(character_id)
        return task

    async def _run_job(self, character_id: str, parts: set[str], role: str, change: str = "") -> None:
        summary: asyncio.Task | None = None
        try:
            row = self.get_row(character_id)
            seed = agents.seed_description(row["name"], row["description"])
            rewritten = False  # the profile is new or changed: so is its summary
            if "edit" in parts and row["background"]:
                self.repo.update(character_id, status="generating", status_detail=Msg("Rewriting the personality"))
                self._changed(character_id)
                current = {
                    "description": row["description"],
                    "background": row["background"],
                    "portrait": row["portrait_description"],
                    "art_style": row["art_style"],
                }
                try:
                    edited = await asyncio.to_thread(agents.edit_profile, self.providers.text(), seed, current, change, role)
                except ProviderError as exc:  # the character stays as it was, and says why
                    log.error("Editing %s failed: %s", row["name"], exc)
                    self.providers.note(self.providers.text().id, exc)
                    detail = Msg("The change couldn't be made: {detail}", detail=explain(exc, self.providers.text().id))
                    self.repo.update(character_id, status="ready", status_detail="", error=detail)
                    return
                self.repo.update(
                    character_id,
                    description=edited["description"],
                    background=edited["background"],
                    portrait_description=edited["portrait"],
                    art_style=edited["art_style"],
                    summary="",
                )
                rewritten = True
                row = self.get_row(character_id)
                seed = agents.seed_description(row["name"], row["description"])
                if "voice" in parts and row["voice_id"] and not row["voice_recording"]:
                    await self._drop_voice(row)
                    row = self.get_row(character_id)
            if "profile" in parts or not row["background"]:
                self.repo.update(character_id, status="generating", status_detail=Msg("Writing backstory"))
                self._changed(character_id)
                profile = await asyncio.to_thread(
                    agents.build_profile, self.providers.text(), seed, role, self.speaks(row)
                )
                self.repo.update(
                    character_id,
                    background=profile["background"],
                    portrait_description=profile["portrait"],
                    art_style=profile["art_style"],
                    summary="",
                )
                rewritten = True
                row = self.get_row(character_id)
            # The one-sentence summary is written while the portrait is painted. One missing (a character from before
            # summaries) is written too, unless the AI text is the offline demo's, which can't sum up a real profile.
            if rewritten or (row["background"] and not row["summary"] and self.providers.text().id != "demo"):
                summary = asyncio.create_task(self._write_summary(character_id, seed, row["background"]))
            portrait_error = ""
            if "portrait" in parts or not row["portrait_image"]:
                self.repo.update(character_id, status="generating", status_detail=Msg("Painting portrait"))
                self._changed(character_id)
                try:
                    notes = row.get("portrait_notes") or ""  # what its maker wants in it
                    data = await asyncio.to_thread(
                        self.providers.image().generate_portrait,
                        agents.portrait_prompt(seed, row["portrait_description"], role, notes),
                    )
                    rel = await asyncio.to_thread(self.media.save_square_portrait, data, "characters")
                    old = row["portrait_image"]
                    self.repo.update(character_id, portrait_image=rel)
                    if old and old != rel:
                        self.media.delete(old)
                except (ProviderError, MediaError) as exc:
                    log.error("Portrait failed for %s: %s", row["name"], exc)
                    painter = self.providers.image().id
                    if isinstance(exc, ProviderError):
                        self.providers.note(painter, exc)
                    portrait_error = Msg("The portrait could not be painted: {detail}", detail=explain(exc, painter))
            if summary is not None:
                await summary
            self.repo.update(character_id, status="ready", status_detail="", error=portrait_error)
        except asyncio.CancelledError:
            raise
        except ProviderError as exc:
            log.error("Character generation failed for %s: %s", character_id, exc)
            self.providers.note(self.providers.text().id, exc)
            if self.repo.get(character_id):
                self.repo.update(character_id, status="error", status_detail="", error=explain(exc, self.providers.text().id))
        except LibraryError:
            return
        except Exception as exc:  # keep the library usable whatever happens
            log.exception("Unexpected error generating character %s", character_id)
            if self.repo.get(character_id):
                self.repo.update(
                    character_id, status="error", status_detail="", error=Msg("Unexpected error: {detail}", detail=str(exc))
                )
        finally:
            if summary is not None and not summary.done():
                summary.cancel()
            self._changed(character_id)

    async def _write_summary(self, character_id: str, seed: str, background: str) -> None:
        """The character summed up in one sentence (``agents.write_summary``), for the lists of characters. When that
        fails the character has none, and the lists show its description instead."""
        try:
            summary = await asyncio.to_thread(agents.write_summary, self.providers.text(), seed, background)
        except Exception as exc:  # it never stands in the character's way
            log.warning("Summing up character %s failed: %s", character_id, exc)
            return
        row = self.repo.get(character_id)
        if row is not None and row["background"] == background:  # not a profile rewritten meanwhile
            self.repo.update(character_id, summary=summary)

    async def write_missing_summaries(self) -> None:
        """Characters made before they had a summary get one, one after another (a short request each). Not with the
        offline demo's AI text: it can't sum up a real character, and its sentence would stay."""
        try:
            if self.providers.text().id == "demo" or not self.providers.text_ready():
                return
            for row in self.repo.list():
                if row["summary"] or not row["background"] or row["status"] != "ready" or row["id"] in self._jobs:
                    continue
                await self._write_summary(row["id"], agents.seed_description(row["name"], row["description"]),
                                          row["background"])
                self._changed()
        except asyncio.CancelledError:
            raise
        except Exception:  # the library works without them: the lists show the descriptions
            log.exception("Writing the characters' summaries stopped")

    async def ensure_ready(self, character_id: str, role: str = "contestant") -> dict[str, Any]:
        """Make sure a character has a profile (used before a game). Returns the row."""
        row = self.get_row(character_id)
        if row["status"] == "ready" and row["background"]:
            return row
        job = self._jobs.get(character_id)
        if job is None or job.done():
            job = self.start_job(character_id, {"profile", "portrait"}, role)
        try:
            await asyncio.shield(job)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        return self.get_row(character_id)

    # --------------------------------------------------------------- voices
    def _voice_lock(self, character_id: str) -> asyncio.Lock:
        return self._voice_locks.setdefault(character_id, asyncio.Lock())

    @staticmethod
    def profile_of(row: dict[str, Any] | None) -> agents.VoiceProfile | None:
        """What AI worked out about a character's voice (its description, native language and accents), or None
        before that: a voice made before voices had profiles, or no voice yet."""
        if not row or row.get("voice_profile") is None:
            return None
        details = loads(row["voice_profile"], {})
        return agents.VoiceProfile.from_details(details if isinstance(details, dict) else {}, row["voice_prompt"])

    async def _write_voice_profile(self, row: dict[str, Any]) -> agents.VoiceProfile:
        """Work out the character's voice from its profile and portrait (and what its maker wants it to sound like, its
        ``voice_notes``), and keep it: the description its next voice is designed from, and the language and accents
        its lines' audio tags use."""
        profile = await asyncio.to_thread(
            agents.write_voice, self.providers.text(), row["name"], row["background"], row["portrait_description"],
            row.get("voice_notes") or "",
        )
        if self.repo.get(row["id"]) is not None:
            self.repo.update(row["id"], voice_prompt=profile.description, voice_profile=dumps(profile.details()))
        return profile

    async def ensure_voice(
        self, character_id: str, protect_ids: Iterable[str] = (), check: bool = False, ask: bool = False
    ) -> str | None:
        """The character's voice, designed now if it has none. ``check`` (a game is starting) first asks the voice
        account whether a voice made earlier is still there, and designs a new one if it's gone.

        When the account has no room for another voice, nothing is deleted to make some. ``ask`` (someone pressed
        Create voice) raises ``VoiceRoomNeeded``, listing the voices that may go (never those of ``protect_ids``, the
        characters in open games); otherwise (a game starting) the character goes without one.

        A voice made before voices had profiles stays as it is: only its profile is worked out, for the audio
        tags (its description is the new one, for when the voice is made again)."""
        async with self._voice_lock(character_id):
            row = self.get_row(character_id)
            if row["voice_id"]:
                exists = await asyncio.to_thread(self.providers.voice().voice_exists, row["voice_id"]) if check else None
                if exists is not False:
                    if row["voice_profile"] is None and not row["voice_recording"]:
                        try:
                            await self._write_voice_profile(row)
                        except ProviderError as exc:  # its lines get tags without an accent, and it's asked again
                            log.warning("Couldn't work out %s's voice profile: %s", row["name"], exc)
                        self._changed(character_id)
                    return row["voice_id"]
                log.warning("%s's voice isn't in the voice account any more: designing a new one.", row["name"])
                self._clear_voice(character_id)  # its description stays, for the new voice
                row = self.get_row(character_id)
            if not self.providers.voice_ready():
                return None
            self.repo.update(character_id, voice_status="generating", voice_error="")
            self._changed(character_id)
            try:
                voice = self.providers.voice()
                label = f"PicturePlayoff {row['name']}"
                recording = self._recording(row)
                protected = {character_id, *protect_ids}
                if recording is not None:  # cloned again from its recording (the account lost the clone, say)
                    voice_id = await self._make_voice(
                        lambda: voice.clone_voice(recording, row["voice_recording"], label), row["name"], protected
                    )
                    kept = self._keep_voice(character_id, voice.id, voice_id, voice_profile=CLONED_PROFILE)
                    return voice_id if kept else None
                voice_prompt = row["voice_prompt"]
                if not voice_prompt or row["voice_profile"] is None:
                    try:
                        voice_prompt = (await self._write_voice_profile(row)).description
                    except ProviderError as exc:
                        if not voice_prompt:
                            raise
                        log.warning(
                            "Couldn't work out %s's voice profile, so its old description is used: %s", row["name"], exc
                        )
                voice_id = await self._make_voice(lambda: voice.create_voice(voice_prompt, label), row["name"], protected)
                kept = self._keep_voice(character_id, voice.id, voice_id, voice_prompt=voice_prompt)
                return voice_id if kept else None
            except VoiceRoomNeeded:
                self.repo.update(character_id, voice_status="none", voice_error="" if ask else NO_VOICE_ROOM)
                if ask:
                    raise
                log.warning("No room in the voice account for %s's voice: none this time.", row["name"])
                return None
            except ProviderError as exc:
                log.error("Voice creation failed for %s: %s", row["name"], exc)
                self.repo.update(character_id, voice_status="error", voice_error=str(exc))
                return None
            finally:
                self._changed(character_id)

    async def _make_voice(
        self, make: Callable[[], str], name: str, protect_ids: set[str], choices_from: set[str] | None = None
    ) -> str:
        """Make a voice for the character called ``name`` (``make`` runs in a worker thread). With the account full,
        ``VoiceRoomNeeded`` (nothing is deleted): when the account says it's full, before anything is made (designing a
        voice costs credits), else when ElevenLabs refuses the new voice. The voices that may go are everyone's but
        ``choices_from`` (``protect_ids`` by default)."""
        voice = self.providers.voice()
        slots = await asyncio.to_thread(voice.voice_slots)
        refusal = Msg("Your ElevenLabs account is full: it has no room for {name}'s voice. Pick a voice to delete.", name=name)
        excluded = protect_ids if choices_from is None else choices_from
        if slots is not None and slots[0] >= slots[1]:
            raise VoiceRoomNeeded(refusal, [name], 1, slots, self.voice_choices(excluded))
        try:
            async with self.providers.audio.turn(VOICE):  # the voice service makes only so many things at once
                return await asyncio.to_thread(make)
        except VoiceLimitReached as exc:
            raise VoiceRoomNeeded(refusal, [name], 1, slots, self.voice_choices(excluded)) from exc

    def voice_choices(self, protect_ids: Iterable[str] = ()) -> list[dict[str, Any]]:
        """The voices that may go to make room for another: every character's voice but those of ``protect_ids`` (the
        characters in open games), least recently played first. PicturePlayoff made them all; a voice the account
        has of its own isn't a character's, so it's never among them."""
        demo = self.providers.voice().id == "demo"
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "portraitUrl": self.media.url(row["portrait_image"]) if row["portrait_image"] else "",
                "lastUsedAt": row["last_used_at"] or "",
                "cloned": bool(row["voice_recording"]),
            }
            for row in self.repo.voices_least_recently_used(exclude_ids=protect_ids)
            if demo or not row["voice_id"].startswith(DEMO_VOICE_PREFIX)  # the demo's voices aren't in ElevenLabs
        ]

    async def check_voice_room(self, character_ids: Iterable[str], protect_ids: Iterable[str] = ()) -> None:
        """Before a game with AI voices starts: ``VoiceRoomNeeded`` when the voice account can't keep a voice for each
        of these characters (those without one, or whose voice the account lost), with the voices that may go to make
        room. Nothing is refused when the account can't say how full it is: each voice there's no room for is then
        left out of the game (``ensure_voice``)."""
        if not self.providers.voice_ready():
            return
        voice = self.providers.voice()
        waiting: list[str] = []
        for character_id in dict.fromkeys(character_ids):
            row = self.repo.get(character_id)
            if row is None:
                continue
            if row["voice_id"] and await asyncio.to_thread(voice.voice_exists, row["voice_id"]) is not False:
                continue
            waiting.append(row["name"])
        if not waiting:
            return
        slots = await asyncio.to_thread(voice.voice_slots)
        if slots is None:
            return
        needed = len(waiting) - max(0, slots[1] - slots[0])
        if needed > 0:
            raise VoiceRoomNeeded(
                Msg.plural(
                    needed,
                    "Your ElevenLabs account doesn't have room for every voice this game needs. Pick {count} voice "
                    "to delete.",
                    "Your ElevenLabs account doesn't have room for every voice this game needs. Pick {count} voices "
                    "to delete.",
                ),
                waiting, needed, slots, self.voice_choices(protect_ids),
            )

    async def remove_voice(self, character_id: str, protect_ids: Iterable[str] = ()) -> bool:
        """Delete the character's voice from the voice account, to make room for another one: someone picked it when
        the account was full. Its description (or recording) stays, so it gets a voice like it the next time it needs
        one. Returns whether that freed room in the account (False: the account had lost it already)."""
        row = self.get_row(character_id)
        if character_id in set(protect_ids):
            raise LibraryError(
                Msg("{name} is in a game right now, so their voice stays until the game is over.", name=row["name"])
            )
        async with self._voice_lock(character_id):
            row = self.get_row(character_id)
            if not row["voice_id"]:
                return False
            try:
                freed = await asyncio.to_thread(self.providers.voice().delete_voice, row["voice_id"])
            except ProviderError as exc:
                raise LibraryError(Msg("The voice couldn't be deleted: {detail}", detail=str(exc))) from exc
            self._clear_voice(character_id)
        self._changed(character_id)
        log.info("Deleted %s's voice to make room for another one (%s).", row["name"], "freed" if freed else "already gone")
        return freed

    def _recording(self, row: dict[str, Any]) -> bytes | None:
        """The recording the character's voice is cloned from, or None (its voice is designed)."""
        rel = row.get("voice_recording")
        if not rel or not self.media.exists(rel):
            return None
        try:
            return self.media.read_bytes(rel)
        except (OSError, MediaError) as exc:
            log.warning("Could not read %s's voice recording: %s", row["name"], exc)
            return None

    async def set_recording(
        self, character_id: str, audio: bytes | None, filename: str, protect_ids: Iterable[str] = ()
    ) -> str:
        """A recording of someone speaking becomes the character's voice (a clone of it, made now), in place of the
        voice it had. Its lines then get no accent tags: the clone has the recording's own accent. Nothing changes when
        the voice can't be cloned. Returns the URL of a sample in the new voice."""
        row = self.get_row(character_id)
        suffix = Path(filename or "").suffix.lower()
        if suffix not in RECORDING_SUFFIXES:
            raise LibraryError("Use a recording in MP3, WAV, M4A, OGG, FLAC or WebM.")
        if not audio:
            raise LibraryError("The recording is empty. Choose another file.")
        if len(audio) > config.MAX_UPLOAD_BYTES:
            raise LibraryError("Recordings must be smaller than 20 MB.")
        if not self.providers.voice_ready():
            raise LibraryError(self.no_voices())
        if not self.providers.voice().can_clone():
            raise LibraryError(Msg("Your custom AI can't copy a voice from a recording."))
        async with self._voice_lock(character_id):
            self.repo.update(character_id, voice_status="generating", voice_error="")
            self._changed(character_id)
            voice = self.providers.voice()
            in_games = set(protect_ids)
            try:
                # With the account full, the character's own voice may go too (unless it's in an open game): the clone
                # takes its place anyway.
                voice_id = await self._make_voice(
                    lambda: voice.clone_voice(audio, f"recording{suffix}", f"PicturePlayoff {row['name']}"),
                    row["name"], in_games | {character_id}, choices_from=in_games,
                )
            except (ProviderError, VoiceRoomNeeded) as exc:
                if self.repo.get(character_id):
                    self.repo.update(character_id, voice_status="ready" if row["voice_id"] else "none", voice_error="")
                self._changed(character_id)
                if isinstance(exc, VoiceRoomNeeded):
                    raise
                log.error("Cloning a voice for %s failed: %s", row["name"], exc)
                raise LibraryError(Msg("The voice couldn't be cloned: {detail}", detail=str(exc))) from exc
            rel = self.media.new_rel("characters/recordings", suffix)
            self.media.write_bytes(rel, audio)
            await self._drop_voice(self.get_row(character_id))  # the voice it had leaves the account
            if row["voice_recording"]:
                self.media.delete(row["voice_recording"])
            self._keep_voice(character_id, voice.id, voice_id, voice_recording=rel, voice_prompt="",
                             voice_profile=CLONED_PROFILE)
        self._changed(character_id)  # a game it plays in follows the new voice
        return await self.voice_sample(character_id, protect_ids)

    async def remove_recording(self, character_id: str) -> dict[str, Any]:
        """The character's voice is designed again (when a game with voices starts, or by hand): its clone leaves the
        account, and its recording goes."""
        row = self.get_row(character_id)
        if row["voice_recording"]:
            async with self._voice_lock(character_id):
                await self._drop_voice(row)
                self.media.delete(row["voice_recording"])
                self.repo.update(character_id, voice_recording=None)
            self._changed(character_id)
        return self.public(self.get_row(character_id))

    def _clear_voice(self, character_id: str) -> None:
        row = self.repo.get(character_id)
        if row and row["voice_sample"]:
            self.media.delete(row["voice_sample"])
        self.repo.update(character_id, voice_id=None, voice_status="none", voice_error="", voice_sample=None)

    def forget_voice(self, character_id: str, voice_id: str) -> None:
        """The voice account doesn't have this voice any more: the character gets a new one when it's next needed
        (with the same description)."""
        row = self.repo.get(character_id)
        if row and row["voice_id"] == voice_id:
            self._clear_voice(character_id)
            self._changed(character_id)

    async def _drop_voice(self, row: dict[str, Any]) -> None:
        """The character's voice leaves its account, with the ones it kept for the other voice services (made from
        the description or recording it had)."""
        self.sync_voices()
        row = self.repo.get(row["id"]) or row
        if row.get("voice_id") and self.providers.voice_ready():
            try:
                await asyncio.to_thread(self.providers.voice().delete_voice, row["voice_id"])
            except ProviderError as exc:
                log.warning("Could not delete voice for %s: %s", row["name"], exc)
        for kept in self.repo.parked_voices(row["id"]):
            service = self.providers.voice_service(kept["service"])
            if service is not None:
                try:
                    await asyncio.to_thread(service.delete_voice, kept["voice_id"])
                except ProviderError as exc:
                    log.warning("Could not delete %s's %s voice: %s", row["name"], kept["service"], exc)
            self.media.delete(kept["voice_sample"])
            self.repo.unpark_voice(row["id"], kept["service"])
        if self.repo.get(row["id"]):
            self._clear_voice(row["id"])
            self.repo.update(row["id"], voice_prompt="", voice_profile=None)  # the next voice is worked out anew

    def set_voice_notes(self, character_id: str, notes: str) -> None:
        """What the character's maker wants its voice to sound like, in their own words ("deeper and slower, with a
        French accent"), kept for every voice designed for it from now on. Changed while it has no voice, the
        description its next voice is designed from is worked out anew with them (one kept from a voice deleted to make
        room was written without them). A voice cloned from a recording keeps the recording's sound."""
        row = self.get_row(character_id)
        notes = clean_line(notes, agents.NOTES_MAX)
        if notes == (row.get("voice_notes") or ""):
            return
        fields: dict[str, Any] = {"voice_notes": notes}
        if not row["voice_id"] and not row["voice_recording"]:
            fields.update(voice_prompt="", voice_profile=None)
        self.repo.update(character_id, **fields)
        self._changed()

    async def voice_sample(
        self, character_id: str, protect_ids: Iterable[str] = (), notes: str | None = None
    ) -> str:
        """A short line in the character's voice (its URL), for the AI characters page. A character without a
        voice gets one first: the button to make one is the only way, outside a game starting. ``notes``: what its
        maker wants the voice to sound like (Create voice sends them; None: as they were)."""
        if notes is not None:
            self.set_voice_notes(character_id, notes)
        voice_id = await self.ensure_voice(character_id, protect_ids, ask=True)
        row = self.get_row(character_id)
        if not voice_id:
            raise LibraryError(stored_error(row["voice_error"]) or self.no_voices())
        if row["voice_sample"] and self.media.exists(row["voice_sample"]):
            return self.media.url(row["voice_sample"])
        voice = self.providers.voice()
        language, words = sample_line(self.speaks(row), row["name"])
        text = f"{self._sample_tags(row, language)}{words}" if voice.audio_tags else words
        try:
            async with self.providers.audio.turn(SPEECH):
                audio = await asyncio.to_thread(voice.speak, voice_id, text)
        except VoiceNotFound as exc:
            self.forget_voice(character_id, voice_id)
            raise LibraryError(self.voice_gone(row["name"])) from exc
        except ProviderError as exc:
            raise LibraryError(str(exc)) from exc
        rel = self.media.new_rel("characters/voices", audio_suffix(audio, voice.audio_suffix))
        self.media.write_bytes(rel, audio)
        self.repo.update(character_id, voice_sample=rel)
        self._changed(character_id)
        return self.media.url(rel)

    def _sample_tags(self, row: dict[str, Any], language: str) -> str:
        """The audio tags a voice sample in ``language`` opens with: the character's accent, as its lines in a game
        would have it, and a playful mood."""
        profile = self.profile_of(row)
        accent = ""
        if profile is not None:
            native = bool(profile.language) and language.casefold() in profile.language.casefold()
            accent = profile.accent if native else (profile.foreign_accent or profile.accent)
        return f"[{accent}] [playful] " if accent else "[playful] "

    async def new_voice(self, character_id: str, protect_ids: Iterable[str] = (), notes: str | None = None) -> str:
        """Another voice for the character, from a new description (written with ``notes``, what its maker wants it to
        sound like, when given): its old voice leaves the voice account. Returns the new voice's sample."""
        row = self.get_row(character_id)
        if not self.providers.voice_ready():
            raise LibraryError(self.no_voices())
        if notes is not None:
            self.set_voice_notes(character_id, notes)
            row = self.get_row(character_id)
        await self._drop_voice(row)
        self._changed(character_id)  # a game it plays in stops using the old voice
        return await self.voice_sample(character_id, protect_ids)

    def touch(self, character_id: str) -> None:
        self.repo.touch(character_id)

    # A character's own topics, across games: its next topic prompt lists them, so it picks a new one.
    def remember_topic(self, character_id: str, topic: str, game_id: str | None = None) -> None:
        if topic.strip() and self.repo.get(character_id) is not None:
            self.repo.add_topic(character_id, topic.strip(), game_id)

    def past_topics(self, character_id: str) -> list[str]:
        """Every topic the character picked so far, oldest first."""
        return self.repo.topics(character_id)


# ======================================================================== people
class PeopleService:
    def __init__(self, repo: PeopleRepo, media: MediaStore, hub: EventHub):
        self.repo = repo
        self.media = media
        self.hub = hub

    def public(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "tags": self._row_tags(row),
            "frontUrl": self.media.url(row["front_image"]),
            "sideUrl": self.media.url(row["side_image"]) if row["side_image"] else "",
            "updatedAt": row["updated_at"],
        }

    @staticmethod
    def _row_tags(row: dict[str, Any]) -> list[str]:
        tags = loads(row.get("tags"), [])
        return [str(tag) for tag in tags] if isinstance(tags, list) else []

    @staticmethod
    def clean_tags(tags: Iterable[Any] | None) -> list[str]:
        """Tidy tag names: single spaces, a length limit, no repeats (ignoring case)."""
        cleaned: list[str] = []
        for tag in tags or []:
            text = clean_line(tag, config.MAX_TAG_LENGTH)
            if text and text.lower() not in {existing.lower() for existing in cleaned}:
                cleaned.append(text)
        return cleaned[: config.MAX_TAGS_PER_PERSON]

    def list(self) -> list[dict[str, Any]]:
        return [self.public(row) for row in self.repo.list()]

    def _rows(self, tags: Iterable[str] | None = None) -> list[dict[str, Any]]:
        rows = self.repo.list()
        wanted = {tag.lower() for tag in tags or []}
        if not wanted:
            return rows
        return [row for row in rows if wanted & {tag.lower() for tag in self._row_tags(row)}]

    def names(self, tags: Iterable[str] | None = None) -> list[str]:
        """Everyone's names, or only the people with at least one of ``tags``."""
        return [row["name"] for row in self._rows(tags)]

    def tags(self, exclude_id: str | None = None) -> list[str]:
        """Every tag in use, sorted."""
        found: dict[str, str] = {}
        for row in self.repo.list():
            if row["id"] == exclude_id:
                continue
            for tag in self._row_tags(row):
                found.setdefault(tag.lower(), tag)
        return sorted(found.values(), key=str.lower)

    def _canonical_tags(self, tags: Iterable[Any] | None, exclude_id: str | None = None) -> list[str]:
        """Clean tags, spelled like the same tag on other people ("smith family" joins "Smith family")."""
        known = {tag.lower(): tag for tag in self.tags(exclude_id)}
        return [known.get(tag.lower(), tag) for tag in self.clean_tags(tags)]

    def get(self, person_id: str) -> dict[str, Any] | None:
        return self.repo.get(person_id)

    def _validate(self, name: str, description: str, exclude_id: str | None = None) -> tuple[str, str]:
        name = clean_line(name, config.MAX_NAME_LENGTH)
        description = " ".join(str(description or "").split())[: config.MAX_DESCRIPTION_LENGTH]
        if not name:
            raise LibraryError("Give the person a name.")
        existing = self.repo.get_by_name(name)
        if existing and existing["id"] != exclude_id:
            raise LibraryError(Msg("There is already a person called {name}.", name=existing["name"]))
        return name, description

    def create(
        self,
        name: str,
        description: str,
        front: bytes | None,
        side: bytes | None,
        tags: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        name, description = self._validate(name, description)
        if not front:
            raise LibraryError("A front-facing photo is required.")
        try:
            front_rel = self.media.save_photo_upload(front, "people")
            side_rel = self.media.save_photo_upload(side, "people") if side else None
        except MediaError as exc:
            raise LibraryError(str(exc)) from exc
        stamp = now_iso()
        person_id = new_id()
        self.repo.insert(
            {
                "id": person_id,
                "name": name,
                "description": description,
                "tags": dumps(self._canonical_tags(tags)),
                "front_image": front_rel,
                "side_image": side_rel,
                "created_at": stamp,
                "updated_at": stamp,
            }
        )
        self.hub.publish(LIBRARY)
        return self.public(self.repo.get(person_id))  # type: ignore[arg-type]

    def update(
        self,
        person_id: str,
        name: str,
        description: str,
        front: bytes | None,
        side: bytes | None,
        remove_side: bool,
        tags: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        """Save changes. ``tags=None`` keeps the person's tags as they are."""
        row = self.repo.get(person_id)
        if row is None:
            raise LibraryError("That person no longer exists.")
        name, description = self._validate(name, description, exclude_id=person_id)
        fields: dict[str, Any] = {"name": name, "description": description}
        if tags is not None:
            fields["tags"] = dumps(self._canonical_tags(tags, exclude_id=person_id))
        try:
            if front:
                fields["front_image"] = self.media.save_photo_upload(front, "people")
            if side:
                fields["side_image"] = self.media.save_photo_upload(side, "people")
            elif remove_side:
                fields["side_image"] = None
        except MediaError as exc:
            raise LibraryError(str(exc)) from exc
        self.repo.update(person_id, **fields)
        if "front_image" in fields:
            self.media.delete(row["front_image"])
        if "side_image" in fields and row["side_image"]:
            self.media.delete(row["side_image"])
        self.hub.publish(LIBRARY)
        return self.public(self.repo.get(person_id))  # type: ignore[arg-type]

    def delete(self, person_id: str) -> None:
        row = self.repo.get(person_id)
        if row is None:
            return
        self.repo.delete(person_id)
        self.media.delete(row["front_image"])
        self.media.delete(row["side_image"])
        self.hub.publish(LIBRARY)

    def add_tags(self, person_id: str, tags: Iterable[str]) -> None:
        """Give a person these tags as well (they joined a game that only uses people with them)."""
        extra = list(tags)
        row = self.repo.get(person_id) if extra else None
        if row is None:
            return
        current = self._row_tags(row)
        merged = self._canonical_tags([*current, *extra], exclude_id=person_id)
        if [tag.lower() for tag in merged] != [tag.lower() for tag in current]:
            self.repo.update(person_id, tags=dumps(merged))
            self.hub.publish(LIBRARY)

    def remove_tag(self, tag: str) -> int:
        """Delete a tag (matched ignoring case) from everyone who has it. Returns how many people changed."""
        wanted = clean_line(tag, config.MAX_TAG_LENGTH).lower()
        if not wanted:
            raise LibraryError("Pick a tag to remove.")
        changed = 0
        with self.repo.db.transaction():
            for row in self.repo.list():
                tags = self._row_tags(row)
                kept = [existing for existing in tags if existing.lower() != wanted]
                if len(kept) != len(tags):
                    self.repo.update(row["id"], tags=dumps(kept))
                    changed += 1
        if changed:
            self.hub.publish(LIBRARY)
        return changed

    def references(self, names: Iterable[str]) -> list[tuple[str, str, list[ImageInput]]]:
        """The named people's photos for the AI, in order: ``(name, description, [front photo])``.

        Only the front photo, for pictures and winner videos alike: a side photo (People no longer asks for one, and
        earlier ones stay stored) goes to no AI. One photo a person keeps the images sent with a picture, and their
        price, down, and every person in a picture is shown the same way, like an AI player with its one portrait.
        ``costs`` prices one photo a person."""
        result = []
        for name in names:
            row = self.repo.get_by_name(name)
            if row is None:
                continue
            front = row["front_image"]
            if front and self.media.exists(front):
                alt = person_alt(row["name"], row["description"])  # for a custom AI that can't see pictures
                result.append((row["name"], row["description"], [ImageInput.from_path(self.media.path(front), alt)]))
        return result


# ======================================================================== topics
STARTER_DECK_NAME = Msg("Starter deck")
# Migration 10 kept a Starter deck someone had changed as a deck of their own, under this name.
MY_STARTER_DECK_NAME = Msg("My Starter deck")
STARTER_PREFIX = "starter:"  # a Starter deck's id is this and its language code: "starter:en"


@dataclass(frozen=True)
class StarterDeck:
    """A deck that comes with the game, in one language: ``content/decks/<language>.txt``, one topic per line.

    It can't be changed in the game (a new version may update it). To change its topics, people copy it into a
    deck of their own.
    """

    language: str  # a language code, like "ru"
    topics: tuple[str, ...]

    @property
    def id(self) -> str:
        return f"{STARTER_PREFIX}{self.language}"


def unique_topics(topics: Iterable[Any]) -> list[str]:
    """Topics as a deck keeps them: one line each, cut to the longest a topic may be, no blanks or repeats
    (ignoring case), in the order given."""
    result: list[str] = []
    seen: set[str] = set()
    for topic in topics or []:
        text = clean_line(topic, config.MAX_TOPIC_LENGTH)
        if text and text.lower() not in seen:
            seen.add(text.lower())
            result.append(text)
    return result


def load_starter_decks(folder: Path) -> dict[str, StarterDeck]:
    """The Starter decks in ``folder`` by id: English first (the default), then by language code."""
    found = folder.glob("*.txt") if folder.is_dir() else []
    paths = sorted(found, key=lambda path: (path.stem.lower() != DEFAULT_LANGUAGE, path.stem.lower()))
    decks: dict[str, StarterDeck] = {}
    for path in paths:
        try:
            topics = unique_topics(path.read_text(encoding="utf-8").splitlines())
        except OSError as exc:
            log.error("Could not read the Starter deck %s: %s", path, exc)
            continue
        if topics:
            deck = StarterDeck(path.stem.lower(), tuple(topics))
            decks[deck.id] = deck
    return decks


def deck_name(name: str) -> str:
    """A deck's name as players see it. The names the game gave decks are translated until someone renames them;
    every other name stays as it was typed."""
    for known in (STARTER_DECK_NAME, MY_STARTER_DECK_NAME):
        if name == known:
            return known
    return name


class TopicService:
    """Named decks of plain-text topics. "Random topic" draws from the decks a game uses.

    The Starter decks come with the game, one per language (``content/decks``), and can't be changed. A new game
    starts with the one in its host's language and all the custom decks kept in the database.
    """

    def __init__(
        self,
        repo: TopicRepo,
        providers: ProviderRegistry,
        hub: EventHub | None = None,
        folder: Path = config.STARTER_DECKS_DIR,
    ):
        self.repo = repo
        self.providers = providers
        self.hub = hub
        self.starters = load_starter_decks(folder)
        if not self.starters:
            log.warning("No Starter decks in %s: Random topic only has the decks people make.", folder)

    def _changed(self) -> None:
        if self.hub is not None:
            self.hub.publish(LIBRARY)

    # ------------------------------------------------------------ starter decks
    def starter_id(self, language: str | None = None) -> str | None:
        """The Starter deck in a language (a code, like "ru"), else the English one."""
        for code in ((language or "").strip().lower(), DEFAULT_LANGUAGE):
            if f"{STARTER_PREFIX}{code}" in self.starters:
                return f"{STARTER_PREFIX}{code}"
        return next(iter(self.starters), None)

    def _starter_selection(self, language: str | None = None) -> list[str]:
        deck_id = self.starter_id(language)
        return [deck_id] if deck_id else []

    def default_decks(self, language: str | None = None) -> list[str]:
        """The host's Starter deck and every custom deck available when the lobby opens."""
        decks = self._starter_selection(language)
        decks.extend(row["id"] for row in self.repo.decks())
        return decks

    def is_starter(self, deck_id: str) -> bool:
        return deck_id in self.starters

    # ---------------------------------------------------------------- views
    @staticmethod
    def _view(deck_id: str, name: str, count: int, language: str | None = None) -> dict[str, Any]:
        """A deck for the browser. ``starter`` and ``language`` (a code) are set for a Starter deck only."""
        return {"id": deck_id, "name": name, "count": count, "starter": language is not None, "language": language}

    def _starter_view(self, deck: StarterDeck, with_topics: bool = True) -> dict[str, Any]:
        view = self._view(deck.id, STARTER_DECK_NAME, len(deck.topics), deck.language)
        if with_topics:
            view["topics"] = list(deck.topics)
        return view

    def decks(self, with_topics: bool = True) -> list[dict[str, Any]]:
        """Every deck: the Starter decks first, then people's own."""
        result = [self._starter_view(deck, with_topics) for deck in self.starters.values()]
        for row in self.repo.decks():
            deck = self._view(row["id"], deck_name(row["name"]), row["topic_count"])
            if with_topics:
                deck["topics"] = self.repo.topics(row["id"])
            result.append(deck)
        return result

    def _public(self, deck_id: str) -> dict[str, Any]:
        if deck_id in self.starters:
            return self._starter_view(self.starters[deck_id])
        row = self.repo.get_deck(deck_id)
        if row is None:
            raise LibraryError("That topic deck no longer exists.")
        topics = self.repo.topics(deck_id)
        return {**self._view(row["id"], deck_name(row["name"]), len(topics)), "topics": topics}

    def valid_deck_ids(self, deck_ids: Iterable[str]) -> list[str]:
        """The given deck ids that still exist, in deck order."""
        wanted = {str(deck_id) for deck_id in deck_ids or []}
        ordered = [*self.starters, *(row["id"] for row in self.repo.decks())]
        return [deck_id for deck_id in ordered if deck_id in wanted]

    def game_decks(self, deck_ids: Iterable[str]) -> list[str]:
        """The decks a game draws from: the ones it picked that still exist, else the English Starter deck."""
        return self.valid_deck_ids(deck_ids) or self._starter_selection()

    # ---------------------------------------------------------------- edits
    def _require_own(self, deck_id: str) -> None:
        if deck_id in self.starters:
            raise LibraryError(
                "Starter decks come with the game, so they can't be changed. Copy one into a new deck instead."
            )
        if self.repo.get_deck(deck_id) is None:
            raise LibraryError("That topic deck no longer exists.")

    @staticmethod
    def _starter_names() -> set[str]:
        """The Starter decks' name in every language the game speaks: no deck of someone's own may take it."""
        return {str(translate(STARTER_DECK_NAME, code)).casefold() for code in catalogs.languages()}

    def _validate_name(self, name: str, exclude_id: str | None = None) -> str:
        name = clean_line(name, config.MAX_DECK_NAME_LENGTH)
        if not name:
            raise LibraryError("Give the deck a name.")
        if name.casefold() in self._starter_names():
            raise LibraryError(Msg("There is already a deck called {name}.", name=name))
        existing = self.repo.get_deck_by_name(name)
        if existing and existing["id"] != exclude_id:
            raise LibraryError(Msg("There is already a deck called {name}.", name=existing["name"]))
        return name

    def create_deck(self, name: str, topics: Iterable[str] = ()) -> dict[str, Any]:
        name = self._validate_name(name)
        deck_id = new_id()
        with self.repo.db.transaction():
            self.repo.create_deck(deck_id, name)
            self.repo.replace_topics(deck_id, unique_topics(topics))
        self._changed()
        return self._public(deck_id)

    def update_deck(self, deck_id: str, name: str, topics: Iterable[str]) -> dict[str, Any]:
        self._require_own(deck_id)
        name = self._validate_name(name, exclude_id=deck_id)
        with self.repo.db.transaction():
            self.repo.rename_deck(deck_id, name)
            self.repo.replace_topics(deck_id, unique_topics(topics))
        self._changed()
        return self._public(deck_id)

    def delete_deck(self, deck_id: str) -> None:
        self._require_own(deck_id)
        self.repo.delete_deck(deck_id)
        self._changed()

    async def write_topics(
        self, about: str, name: str = "", existing: Iterable[str] = (), language: str = ""
    ) -> list[str]:
        """Topics AI writes for a deck (``config.AI_DECK_TOPICS`` at most), about ``about`` (else the deck's name)
        and none of them already in ``existing``. They aren't saved: they go into the deck's editor for people to
        check first. ``language`` is the language of the screen asking, for a request that is only a name or whose
        own is unclear."""
        name = clean_line(name, config.MAX_DECK_NAME_LENGTH)
        about = clean_line(about, config.MAX_DECK_REQUEST_LENGTH) or name
        if not about:
            raise LibraryError("Say what the topics should be about.")
        try:
            return await asyncio.to_thread(
                agents.write_deck_topics,
                self.providers.text(),
                about,
                name,
                unique_topics(existing),
                config.AI_DECK_TOPICS,
                clean_line(language, config.MAX_LANGUAGE_LENGTH),
            )
        except ProviderError as exc:
            log.error("AI could not write topics about %r: %s", about, exc)
            raise LibraryError(Msg("AI couldn't write the topics: {detail}", detail=str(exc))) from exc

    # ---------------------------------------------------------------- picks
    def topics_of(self, deck_ids: Iterable[str]) -> list[str]:
        """Every topic in these decks, in deck order, without repeats (ignoring case)."""
        decks: list[Iterable[str]] = []
        for deck_id in deck_ids:
            starter = self.starters.get(deck_id)
            decks.append(starter.topics if starter else self.repo.topics(deck_id))
        return unique_topics(topic for topics in decks for topic in topics)

    def random(self, deck_ids: Iterable[str] | None = None, exclude: Iterable[str] = ()) -> str:
        """A topic from a game's decks (see ``game_decks``), preferring ones this game hasn't used yet."""
        topics = self.topics_of(self.game_decks(deck_ids or [])) or self.topics_of(self._starter_selection())
        used = {text.lower() for text in exclude}
        pool = [text for text in topics if text.lower() not in used] or topics
        return random.choice(pool) if pool else "Creative freestyle"


# ==================================================================== art styles
STYLE_WORKING = ("queued", "generating")


def stored_style_error(text: str | None) -> str:
    """A custom style's saved error message, ready to translate (see ``i18n.stored``)."""
    return stored(text, "The example picture could not be painted: {detail}", "Unexpected error: {detail}")


class ArtStyleService:
    """The style library: the theme files (read at startup) plus custom styles made on the Art page or in the Lounge.

    Game code only sees usable styles (``get``, ``all``, ``random``): a custom style counts once AI has
    written its prompt. The Art page also sees the ones still being made, or that failed.
    """

    def __init__(
        self,
        files: ArtStyleLibrary,
        repo: ArtStyleRepo,
        media: MediaStore,
        providers: ProviderRegistry,
        hub: EventHub | None = None,
    ):
        self.files = files
        self.repo = repo
        self.media = media
        self.providers = providers
        self.hub = hub
        self._jobs: dict[str, asyncio.Task] = {}
        self._rows: dict[str, dict[str, Any]] = {}
        self._custom: dict[str, ArtStyle] = {}
        self._listeners: list[Callable[[str], None]] = []
        self._recover()
        self._load()

    def add_listener(self, listener: Callable[[str], None]) -> None:
        """Call ``listener(style_id)`` whenever a custom style changes: it's being made, it's ready or it failed, or it
        was deleted (used by the Lounge, whose characters react to a style created there once it's ready)."""
        self._listeners.append(listener)

    # ---------------------------------------------------------------- reading
    def _load(self) -> None:
        rows = self.repo.list()
        self._rows = {row["id"]: row for row in rows}
        self._custom = {row["id"]: self._style(row) for row in rows if row["prompt"]}

    def _style(self, row: dict[str, Any]) -> ArtStyle:
        return ArtStyle(
            id=row["id"],
            name=row["name"],
            theme=CUSTOM_THEME_NAME,
            description=row["description"],
            prompt=row["prompt"],
            example_prompt=row["example_prompt"],
            example_urls=self.media.image_urls(row["example_image"]) if row["example_image"] else None,
            custom=True,
        )

    def get(self, style_id: str | None) -> ArtStyle | None:
        return self.files.get(style_id) or self._custom.get(style_id or "")

    def all(self) -> list[ArtStyle]:
        return self.files.all() + list(self._custom.values())

    def __len__(self) -> int:
        return len(self.files) + len(self._custom)

    @property
    def themes(self) -> list[dict[str, Any]]:
        return group(self.all())

    def theme_ids(self) -> list[str]:
        """Every theme's id: the theme files' (``theme:<file name>``), then the custom styles' (``custom``)."""
        return [*(theme["id"] for theme in group(self.files.all())), CUSTOM_THEME_ID]

    def valid_theme_ids(self, ids: Iterable[Any]) -> list[str]:
        """The themes in ``ids`` that exist, once each and in the order given (a game's chosen themes)."""
        known = set(self.theme_ids())
        kept: list[str] = []
        for theme_id in map(str, ids):
            if theme_id in known and theme_id not in kept:
                kept.append(theme_id)
        return kept

    def in_themes(self, themes: Iterable[str] = ()) -> list[ArtStyle]:
        """The usable styles in these themes; every style when ``themes`` is empty."""
        wanted = set(themes)
        return [style for style in self.all() if not wanted or style.theme_id in wanted]

    def random(self, exclude: Iterable[str] = (), themes: Iterable[str] = ()) -> ArtStyle | None:
        """A style for a Style surprise: from ``themes`` (a game's chosen themes; the whole library when they
        are empty or hold no style), and one not in ``exclude`` (this game's styles so far) when possible."""
        styles = self.in_themes(themes) or self.all()
        excluded = set(exclude)
        pool = [style for style in styles if style.id not in excluded] or styles
        return random.choice(pool) if pool else None

    def public(self) -> list[dict[str, Any]]:
        """Every theme for the Art page and the pickers, ending with the custom styles and their progress."""
        themes = [
            {"id": theme["id"], "name": theme["name"], "styles": [style.public() for style in theme["styles"]]}
            for theme in group(self.files.all())
        ]
        rows = sorted(self._rows.values(), key=lambda row: row["name"].lower())
        themes.append({"id": CUSTOM_THEME_ID, "name": CUSTOM_THEME_NAME, "styles": [self._public_row(row) for row in rows]})
        return themes

    def _public_row(self, row: dict[str, Any]) -> dict[str, Any]:
        info = (self._custom.get(row["id"]) or self._style(row)).public()
        info.update(
            {
                "usable": bool(row["prompt"]),
                "status": row["status"],
                "statusDetail": stored(row["status_detail"]),
                "error": stored_style_error(row["error"]),
                "busy": row["id"] in self._jobs,
                "notes": row["notes"],
            }
        )
        return info

    def public_style(self, style_id: str) -> dict[str, Any]:
        return self._public_row(self.get_row(style_id))

    def get_row(self, style_id: str) -> dict[str, Any]:
        row = self.repo.get(style_id)
        if row is None:
            if self.files.get(style_id):
                raise LibraryError("Styles that come with the game can't be changed here.")
            raise LibraryError("That art style no longer exists.")
        return row

    def _changed(self, style_id: str | None = None) -> None:
        self._load()
        if self.hub is not None:
            self.hub.publish(LIBRARY)
        if style_id is None:
            return
        for listener in self._listeners:
            try:
                listener(style_id)
            except Exception:  # a listener's trouble must never break the library
                log.exception("Art style listener failed for %s", style_id)

    def _recover(self) -> None:
        """Styles a restart interrupted: finish nothing behind anyone's back, just say what happened."""
        for row in self.repo.list():
            if row["status"] not in STYLE_WORKING:
                continue
            if row["prompt"]:
                message = Msg("The example picture wasn't finished because PicturePlayoff was closed.")
                self.repo.update(row["id"], status="ready", status_detail="", error=message)
            else:
                message = Msg("This style wasn't finished because PicturePlayoff was closed. Press Try again.")
                self.repo.update(row["id"], status="error", status_detail="", error=message)

    # ------------------------------------------------------------------ edits
    def _validate(self, name: str, notes: str) -> tuple[str, str]:
        name = clean_line(name, config.MAX_STYLE_NAME_LENGTH)
        notes = " ".join(str(notes or "").split())[: config.MAX_DESCRIPTION_LENGTH]
        if not name:
            raise LibraryError("Give the art style a name.")
        lowered = name.lower()
        if self.repo.get_by_name(name) or any(str.__str__(s.name).lower() == lowered for s in self.files.all()):
            raise LibraryError(Msg("There is already a style called {name}.", name=name))
        return name, notes

    async def create(self, name: str, notes: str = "") -> dict[str, Any]:
        name, notes = self._validate(name, notes)
        stamp = now_iso()
        style_id = f"custom-{new_id()[:12]}"
        try:
            self.repo.insert(
                {
                    "id": style_id,
                    "name": name,
                    "notes": notes,
                    "status": "queued",
                    "status_detail": Msg("Waiting to start"),
                    "created_at": stamp,
                    "updated_at": stamp,
                }
            )
        except sqlite3.IntegrityError as exc:  # the same name, created a moment ago
            raise LibraryError(Msg("There is already a style called {name}.", name=name)) from exc
        self.start_job(style_id, {"text", "example"})
        return self.public_style(style_id)

    async def retry(self, style_id: str) -> dict[str, Any]:
        """Write the style and paint its example again (after an error)."""
        self.get_row(style_id)
        self.start_job(style_id, {"text", "example"})
        return self.public_style(style_id)

    async def repaint(self, style_id: str) -> dict[str, Any]:
        """Paint a new example picture (and write the style first if it never got that far)."""
        row = self.get_row(style_id)
        self.start_job(style_id, {"example"} if row["prompt"] else {"text", "example"})
        return self.public_style(style_id)

    async def delete(self, style_id: str) -> None:
        row = self.get_row(style_id)
        job = self._jobs.pop(style_id, None)
        if job is not None:
            job.cancel()
        self.media.delete(row["example_image"])
        self.repo.delete(style_id)
        self._changed(style_id)

    async def shutdown(self) -> None:
        jobs = list(self._jobs.values())
        for job in jobs:
            job.cancel()
        if jobs:
            await asyncio.gather(*jobs, return_exceptions=True)

    # ------------------------------------------------------------- generation
    def start_job(self, style_id: str, parts: set[str]) -> asyncio.Task:
        """Write the style (``parts`` has "text") and paint its example ("example") in the background. Its texts are
        in the language of the screen asking, unless its name is written in words of another language."""
        existing = self._jobs.get(style_id)
        if existing is not None and not existing.done():
            return existing
        self.repo.update(style_id, status="queued", status_detail=Msg("Waiting to start"), error="")
        task = asyncio.create_task(self._run_job(style_id, parts, screen_language(i18n.current.get())))
        self._jobs[style_id] = task

        def forget(done: asyncio.Task, sid: str = style_id) -> None:
            if self._jobs.get(sid) is done:
                self._jobs.pop(sid, None)

        task.add_done_callback(forget)
        self._changed(style_id)
        return task

    async def _run_job(self, style_id: str, parts: set[str], language: str = "") -> None:
        try:
            row = self.get_row(style_id)
            if "text" in parts or not row["prompt"]:
                self.repo.update(style_id, status="generating", status_detail=Msg("Writing the style"))
                self._changed(style_id)
                style = await asyncio.to_thread(
                    agents.build_art_style, self.providers.text(), row["name"], row["notes"], language
                )
                self.repo.update(
                    style_id,
                    prompt=style["prompt"],
                    description=style["description"],
                    example_prompt=style["example_prompt"],
                )
                row = self.get_row(style_id)
            example_error = ""
            if "example" in parts or not row["example_image"]:
                self.repo.update(style_id, status="generating", status_detail=Msg("Painting an example"))
                self._changed(style_id)
                try:
                    data = await asyncio.to_thread(  # the same request a picture in this style gets in a game
                        self.providers.image().generate_scene,
                        prompts.art_style_image_prompt(
                            row["example_prompt"] or row["name"], row["prompt"], style_name=row["name"]
                        ),
                    )
                    rel = await asyncio.to_thread(self.media.save_picture, data, "styles")
                    old = row["example_image"]
                    self.repo.update(style_id, example_image=rel)
                    if old and old != rel:
                        self.media.delete(old)
                except (ProviderError, MediaError) as exc:
                    log.error("Example picture failed for style %s: %s", row["name"], exc)
                    example_error = Msg("The example picture could not be painted: {detail}", detail=str(exc))
            self.repo.update(style_id, status="ready", status_detail="", error=example_error)
        except asyncio.CancelledError:
            raise
        except ProviderError as exc:
            log.error("Art style generation failed for %s: %s", style_id, exc)
            if self.repo.get(style_id):
                self.repo.update(style_id, status="error", status_detail="", error=str(exc))
        except LibraryError:
            return
        except Exception as exc:  # keep the library usable whatever happens
            log.exception("Unexpected error generating art style %s", style_id)
            if self.repo.get(style_id):
                self.repo.update(
                    style_id, status="error", status_detail="", error=Msg("Unexpected error: {detail}", detail=str(exc))
                )
        finally:
            self._changed(style_id)
