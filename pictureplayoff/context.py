"""The service container shared by the web layer and the game engine."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from . import config
from .content.art_styles import ArtStyleLibrary
from .db import MIGRATIONS, Database
from .db.repos import ArtStyleRepo, CharacterRepo, GameRepo, LoungeRepo, MemoryRepo, PeopleRepo, SettingsRepo, TopicRepo
from .events import EventHub
from .library import (
    ArtStyleService,
    CharacterService,
    PeopleService,
    TopicService,
    listed_starters,
    load_starter_characters,
)
from .lounge import LoungeService
from .media import MediaStore
from .memory import MemoryService
from .providers import ProviderRegistry
from .settings import SettingsService
from .updates import UpdateChecker

if TYPE_CHECKING:
    from .game.manager import RoomManager

log = logging.getLogger(__name__)


@dataclass
class AppContext:
    paths: config.Paths
    db: Database
    settings: SettingsService
    providers: ProviderRegistry
    media: MediaStore
    hub: EventHub
    characters: CharacterService
    memories: MemoryService
    people: PeopleService
    topics: TopicService
    art_styles: ArtStyleService
    lounge: LoungeService
    games: GameRepo
    updates: UpdateChecker
    rooms: RoomManager = field(init=False)
    port: int = 8000
    started_at: float = field(default_factory=time.time)
    # Stops the game server (serving.GameServer sets it). None when something else runs the app: --reload, the tests.
    stop: Callable[[], None] | None = None

    @classmethod
    def build(cls, paths: config.Paths, environ: dict[str, str] | None = None) -> AppContext:
        from .game.manager import RoomManager

        db = Database(paths.db)
        db.migrate(MIGRATIONS)
        hub = EventHub()
        settings = SettingsService(SettingsRepo(db), environ)
        providers = ProviderRegistry(settings, paths.data)
        media = MediaStore(paths.media)
        people = PeopleService(PeopleRepo(db), media, hub)
        games = GameRepo(db)
        character_repo = CharacterRepo(db)
        memories = MemoryService(MemoryRepo(db), games, character_repo, providers, hub)
        characters = CharacterService(character_repo, media, providers, hub, memories)
        # The characters that come with the game go into the library before anyone can see it, and every character
        # made before characters had a language of their own gets one.
        characters.install_starters(
            load_starter_characters(config.STARTER_CHARACTERS_DIR), listed_starters(config.STARTER_CHARACTERS_DIR)
        )
        characters.fill_languages()
        art_styles = ArtStyleService(
            ArtStyleLibrary([config.BUNDLED_THEMES_DIR, paths.themes]), ArtStyleRepo(db), media, providers, hub
        )
        context = cls(
            paths=paths,
            db=db,
            settings=settings,
            providers=providers,
            media=media,
            hub=hub,
            characters=characters,
            memories=memories,
            people=people,
            topics=TopicService(TopicRepo(db), providers, hub),
            art_styles=art_styles,
            lounge=LoungeService(LoungeRepo(db), characters, people, art_styles, media, providers, settings, hub, memories),
            games=games,
            updates=UpdateChecker(settings, config.install_kind(), hub=hub),
        )
        context.games.close_unfinished_games()
        context.rooms = RoomManager(context)
        context.lounge.rooms = context.rooms  # the characters in open games keep their voices
        # A new AI player's portrait arrives after it joined the lobby: keep lobbies up to date.
        context.characters.add_listener(context.rooms.character_changed)
        # An art style created in the Lounge is made in the background: its conversation shows it, and reacts once ready.
        context.art_styles.add_listener(context.lounge.style_changed)
        return context
