"""Repositories: every SQL statement PicturePlayoff runs lives here.

Rows come back as plain dicts. JSON columns are decoded by the callers that
need them, which keeps this layer boring and easy to port to another
database later.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..i18n import Msg
from ..util import dumps, loads, now_iso
from .database import Database

# Why a picture's music, still being composed when the server stopped, never came (the Gallery says so).
MUSIC_STOPPED = Msg("The music wasn't finished: PicturePlayoff stopped while it was being composed.")
# Why a round's highlight video, still being made when the server stopped, never came.
VIDEO_STOPPED = Msg("The highlight video wasn't finished: PicturePlayoff stopped while it was being made.")
# Why a Lounge picture's movie, still being made when the server stopped, never came.
MOVIE_STOPPED = Msg("The movie wasn't finished: PicturePlayoff stopped while it was being made. Try again.")


def _assignments(fields: dict[str, Any]) -> tuple[str, list[Any]]:
    columns = ", ".join(f"{name} = ?" for name in fields)
    return columns, list(fields.values())


class SettingsRepo:
    def __init__(self, db: Database):
        self.db = db

    def all(self) -> dict[str, Any]:
        rows = self.db.fetchall("SELECT key, value FROM settings")
        return {row["key"]: loads(row["value"]) for row in rows}

    def set_many(self, values: dict[str, Any]) -> None:
        stamp = now_iso()
        with self.db.transaction():
            for key, value in values.items():
                self.db.execute(
                    "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                    (key, dumps(value), stamp),
                )

    def delete(self, key: str) -> None:
        self.db.execute("DELETE FROM settings WHERE key = ?", (key,))


class TopicRepo:
    """People's own topic decks and the topics in them (the Starter decks are files, see library.TopicService).
    The same topic may sit in several decks."""

    def __init__(self, db: Database):
        self.db = db

    # ------------------------------------------------------------------ decks
    def decks(self) -> list[dict[str, Any]]:
        return self.db.fetchall(
            "SELECT d.*, (SELECT COUNT(*) FROM topics t WHERE t.deck_id = d.id) AS topic_count "
            "FROM topic_decks d ORDER BY d.position, d.name COLLATE NOCASE"
        )

    def get_deck(self, deck_id: str) -> dict[str, Any] | None:
        return self.db.fetchone("SELECT * FROM topic_decks WHERE id = ?", (deck_id,))

    def get_deck_by_name(self, name: str) -> dict[str, Any] | None:
        return self.db.fetchone("SELECT * FROM topic_decks WHERE name = ? COLLATE NOCASE", (name,))

    def create_deck(self, deck_id: str, name: str) -> None:
        stamp = now_iso()
        position = int(self.db.scalar("SELECT COALESCE(MAX(position) + 1, 0) FROM topic_decks") or 0)
        self.db.execute(
            "INSERT INTO topic_decks (id, name, position, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (deck_id, name, position, stamp, stamp),
        )

    def rename_deck(self, deck_id: str, name: str) -> None:
        self.db.execute("UPDATE topic_decks SET name = ?, updated_at = ? WHERE id = ?", (name, now_iso(), deck_id))

    def delete_deck(self, deck_id: str) -> None:
        self.db.execute("DELETE FROM topic_decks WHERE id = ?", (deck_id,))

    # ----------------------------------------------------------------- topics
    def topics(self, deck_id: str) -> list[str]:
        return [
            row["text"]
            for row in self.db.fetchall("SELECT text FROM topics WHERE deck_id = ? ORDER BY position, id", (deck_id,))
        ]

    def replace_topics(self, deck_id: str, topics: Iterable[str]) -> int:
        cleaned: list[str] = []
        seen: set[str] = set()
        for topic in topics:
            text = " ".join(str(topic).split())
            if text and text.lower() not in seen:
                seen.add(text.lower())
                cleaned.append(text)
        stamp = now_iso()
        with self.db.transaction():
            self.db.execute("DELETE FROM topics WHERE deck_id = ?", (deck_id,))
            self.db.executemany(
                "INSERT INTO topics (deck_id, text, position, created_at) VALUES (?, ?, ?, ?)",
                [(deck_id, text, index, stamp) for index, text in enumerate(cleaned)],
            )
            self.db.execute("UPDATE topic_decks SET updated_at = ? WHERE id = ?", (stamp, deck_id))
        return len(cleaned)


class PeopleRepo:
    def __init__(self, db: Database):
        self.db = db

    def list(self) -> list[dict[str, Any]]:
        return self.db.fetchall("SELECT * FROM people ORDER BY name COLLATE NOCASE")

    def get(self, person_id: str) -> dict[str, Any] | None:
        return self.db.fetchone("SELECT * FROM people WHERE id = ?", (person_id,))

    def get_by_name(self, name: str) -> dict[str, Any] | None:
        return self.db.fetchone("SELECT * FROM people WHERE name = ? COLLATE NOCASE", (name,))

    def insert(self, row: dict[str, Any]) -> None:
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self.db.execute(f"INSERT INTO people ({columns}) VALUES ({marks})", list(row.values()))

    def update(self, person_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = now_iso()
        columns, values = _assignments(fields)
        self.db.execute(f"UPDATE people SET {columns} WHERE id = ?", [*values, person_id])

    def delete(self, person_id: str) -> None:
        self.db.execute("DELETE FROM people WHERE id = ?", (person_id,))


class CharacterRepo:
    def __init__(self, db: Database):
        self.db = db

    def list(self) -> list[dict[str, Any]]:
        return self.db.fetchall(
            "SELECT * FROM characters ORDER BY COALESCE(last_used_at, created_at) DESC, name COLLATE NOCASE"
        )

    def get(self, character_id: str) -> dict[str, Any] | None:
        return self.db.fetchone("SELECT * FROM characters WHERE id = ?", (character_id,))

    def insert(self, row: dict[str, Any]) -> None:
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self.db.execute(f"INSERT INTO characters ({columns}) VALUES ({marks})", list(row.values()))

    def update(self, character_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = now_iso()
        columns, values = _assignments(fields)
        self.db.execute(f"UPDATE characters SET {columns} WHERE id = ?", [*values, character_id])

    def touch(self, character_id: str) -> None:
        self.db.execute("UPDATE characters SET last_used_at = ? WHERE id = ?", (now_iso(), character_id))

    def delete(self, character_id: str) -> None:
        self.db.execute("DELETE FROM characters WHERE id = ?", (character_id,))

    def add_topic(self, character_id: str, topic: str, game_id: str | None) -> None:
        self.db.execute(
            "INSERT INTO character_topics (character_id, topic, game_id, created_at) VALUES (?, ?, ?, ?)",
            (character_id, topic, game_id, now_iso()),
        )

    def topics(self, character_id: str) -> list[str]:
        """The topics a character picked in every game so far, oldest first."""
        rows = self.db.fetchall(
            "SELECT topic FROM character_topics WHERE character_id = ? ORDER BY id", (character_id,)
        )
        return [row["topic"] for row in rows]

    def by_starter(self, key: str) -> dict[str, Any] | None:
        """The character that came with the game as ``key`` ("en:dracula"), unless it was deleted."""
        return self.db.fetchone("SELECT * FROM characters WHERE starter = ?", (key,))

    def starter_records(self) -> dict[str, str]:
        """Every character that came with the game and was ever put in the library, by key: the fingerprint of what
        was put there."""
        rows = self.db.fetchall("SELECT key, fingerprint FROM starter_characters")
        return {row["key"]: row["fingerprint"] for row in rows}

    def record_starter(self, key: str, fingerprint: str) -> None:
        self.db.execute(
            "INSERT INTO starter_characters (key, fingerprint, installed_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET fingerprint = excluded.fingerprint",
            (key, fingerprint, now_iso()),
        )

    def forget_starter(self, key: str) -> None:
        """The game took a character it no longer comes with out of the library: a later version may bring it back."""
        self.db.execute("DELETE FROM starter_characters WHERE key = ?", (key,))

    def parked_voices(self, character_id: str | None = None) -> list[dict[str, Any]]:
        """The voices characters keep for the voice services not in use (one character's, or everyone's)."""
        if character_id is None:
            return self.db.fetchall("SELECT * FROM character_voices")
        return self.db.fetchall("SELECT * FROM character_voices WHERE character_id = ?", (character_id,))

    def park_voice(self, character_id: str, service: str, voice_id: str, voice_sample: str | None) -> None:
        self.db.execute(
            "INSERT INTO character_voices (character_id, service, voice_id, voice_sample, saved_at) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(character_id, service) DO UPDATE SET voice_id = excluded.voice_id, "
            "voice_sample = excluded.voice_sample, saved_at = excluded.saved_at",
            (character_id, service, voice_id, voice_sample, now_iso()),
        )

    def unpark_voice(self, character_id: str, service: str) -> None:
        self.db.execute("DELETE FROM character_voices WHERE character_id = ? AND service = ?", (character_id, service))

    def voices_least_recently_used(self, exclude_ids: Iterable[str] = ()) -> list[dict[str, Any]]:
        """The characters that have a voice, least recently played first, but ``exclude_ids``."""
        excluded = set(exclude_ids)
        rows = self.db.fetchall(
            "SELECT id, name, voice_id, voice_recording, portrait_image, last_used_at FROM characters "
            "WHERE voice_id IS NOT NULL AND voice_id != '' ORDER BY COALESCE(last_used_at, created_at) ASC"
        )
        return [row for row in rows if row["id"] not in excluded]


class MemoryRepo:
    """What AI characters remember of earlier games: the diary each one wrote of a game, and the saved games their
    record is worked out from. Only games that reached the crowning count (status 'finished'), and only those
    finished after the character's memory was last reset (``characters.memory_since``). They remember their
    conversations in the Lounge too: a diary of each (``character_visits``), which a reset forgets as well."""

    def __init__(self, db: Database):
        self.db = db

    def since(self, character_id: str) -> str | None:
        return self.db.scalar("SELECT memory_since FROM characters WHERE id = ?", (character_id,))

    def games(self, character_id: str) -> list[dict[str, Any]]:
        """The finished games the character played to the end since its memory was reset, newest first: each
        with the character's player in it."""
        return self.db.fetchall(
            "SELECT p.game_id, p.id AS player_id, p.role, p.score, p.votes_received, g.finished_at "
            "FROM game_players p JOIN games g ON g.id = p.game_id JOIN characters c ON c.id = p.character_id "
            "WHERE p.character_id = ? AND p.kind = 'ai' AND p.left_at IS NULL AND g.status = 'finished' "
            "AND g.finished_at IS NOT NULL AND (c.memory_since IS NULL OR g.finished_at > c.memory_since) "
            "ORDER BY g.finished_at DESC",
            (character_id,),
        )

    def players(self, game_ids: list[str]) -> list[dict[str, Any]]:
        if not game_ids:
            return []
        marks = ", ".join("?" for _ in game_ids)
        return self.db.fetchall(f"SELECT * FROM game_players WHERE game_id IN ({marks}) ORDER BY seat", game_ids)

    def votes(self, game_ids: list[str]) -> list[dict[str, Any]]:
        """Who voted for whose picture in those games."""
        if not game_ids:
            return []
        marks = ", ".join("?" for _ in game_ids)
        return self.db.fetchall(
            "SELECT r.game_id, v.voter_player_id, s.player_id AS author_player_id FROM votes v "
            "JOIN submissions s ON s.id = v.submission_id JOIN rounds r ON r.id = v.round_id "
            f"WHERE r.game_id IN ({marks})",
            game_ids,
        )

    def game(self, game_id: str) -> dict[str, Any] | None:
        return self.db.fetchone("SELECT id, status, finished_at, options FROM games WHERE id = ?", (game_id,))

    def game_characters(self, game_id: str) -> list[str]:
        """The AI characters that played a game to the end and still exist."""
        rows = self.db.fetchall(
            "SELECT DISTINCT p.character_id FROM game_players p JOIN characters c ON c.id = p.character_id "
            "WHERE p.game_id = ? AND p.kind = 'ai' AND p.left_at IS NULL",
            (game_id,),
        )
        return [row["character_id"] for row in rows]

    def diaries(self, character_id: str, limit: int) -> list[dict[str, Any]]:
        """The character's diary of its newest games, newest first."""
        return self.db.fetchall(
            "SELECT m.game_id, m.text, g.finished_at FROM character_memories m JOIN games g ON g.id = m.game_id "
            "WHERE m.character_id = ? ORDER BY g.finished_at DESC LIMIT ?",
            (character_id, limit),
        )

    def has_diary(self, character_id: str, game_id: str) -> bool:
        return self.db.scalar(
            "SELECT 1 FROM character_memories WHERE character_id = ? AND game_id = ?", (character_id, game_id)
        ) is not None

    def add_diary(self, character_id: str, game_id: str, text: str, keep: int) -> None:
        """Save the character's diary of a game, keeping only its newest ``keep`` games' diaries."""
        with self.db.transaction():
            self.db.execute(
                "INSERT OR REPLACE INTO character_memories (character_id, game_id, text, created_at) VALUES (?, ?, ?, ?)",
                (character_id, game_id, text, now_iso()),
            )
            self.db.execute(
                "DELETE FROM character_memories WHERE character_id = ? AND game_id NOT IN ("
                "SELECT m.game_id FROM character_memories m JOIN games g ON g.id = m.game_id "
                "WHERE m.character_id = ? ORDER BY g.finished_at DESC LIMIT ?)",
                (character_id, character_id, keep),
            )

    # The Lounge: each character's diary of a conversation there, once it's over (lounge.py).
    def visits(self, character_id: str, limit: int) -> list[dict[str, Any]]:
        """The character's diary of its newest conversations in the Lounge, newest first."""
        return self.db.fetchall(
            "SELECT lounge_id, text, happened_at FROM character_visits WHERE character_id = ? "
            "ORDER BY happened_at DESC LIMIT ?",
            (character_id, limit),
        )

    def add_visit(self, character_id: str, lounge_id: str, text: str, happened_at: str, keep: int) -> None:
        """Save the character's diary of a conversation in the Lounge, keeping only its newest ``keep`` of them."""
        with self.db.transaction():
            self.db.execute(
                "INSERT OR REPLACE INTO character_visits (character_id, lounge_id, text, happened_at, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (character_id, lounge_id, text, happened_at, now_iso()),
            )
            self.db.execute(
                "DELETE FROM character_visits WHERE character_id = ? AND lounge_id NOT IN ("
                "SELECT lounge_id FROM character_visits WHERE character_id = ? ORDER BY happened_at DESC LIMIT ?)",
                (character_id, character_id, keep),
            )

    def reset(self, character_id: str) -> None:
        """Forget every game and conversation so far: the diaries go, and the record starts again from now."""
        with self.db.transaction():
            self.db.execute("DELETE FROM character_memories WHERE character_id = ?", (character_id,))
            self.db.execute("DELETE FROM character_visits WHERE character_id = ?", (character_id,))
            self.db.execute("UPDATE characters SET memory_since = ? WHERE id = ?", (now_iso(), character_id))


class ArtStyleRepo:
    """Custom art styles. Never ordered by use: drawing a Style surprise must not move anything."""

    def __init__(self, db: Database):
        self.db = db

    def list(self) -> list[dict[str, Any]]:
        return self.db.fetchall("SELECT * FROM art_styles ORDER BY name COLLATE NOCASE, created_at")

    def get(self, style_id: str) -> dict[str, Any] | None:
        return self.db.fetchone("SELECT * FROM art_styles WHERE id = ?", (style_id,))

    def get_by_name(self, name: str) -> dict[str, Any] | None:
        return self.db.fetchone("SELECT * FROM art_styles WHERE name = ? COLLATE NOCASE", (name,))

    def insert(self, row: dict[str, Any]) -> None:
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self.db.execute(f"INSERT INTO art_styles ({columns}) VALUES ({marks})", list(row.values()))

    def update(self, style_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = now_iso()
        columns, values = _assignments(fields)
        self.db.execute(f"UPDATE art_styles SET {columns} WHERE id = ?", [*values, style_id])

    def delete(self, style_id: str) -> None:
        self.db.execute("DELETE FROM art_styles WHERE id = ?", (style_id,))


class LoungeRepo:
    """The Lounge (``lounge.py``): each browser's conversation and its lines, and the pictures made outside the games.
    The pictures' table keeps the Studio's name (``studio_pictures``): its pictures are the Lounge's now. A picture is
    finished once its status is ``ready``."""

    WORKING = ("queued", "writing", "painting")

    def __init__(self, db: Database):
        self.db = db

    # ---------------------------------------------------------- conversations
    def lounge_of(self, owner: str) -> dict[str, Any] | None:
        """The browser's conversation going on now, if any."""
        return self.db.fetchone("SELECT * FROM lounges WHERE owner = ? AND ended_at IS NULL", (owner,))

    def lounges(self) -> list[dict[str, Any]]:
        """Every conversation still going on, the quietest first."""
        return self.db.fetchall("SELECT * FROM lounges WHERE ended_at IS NULL ORDER BY updated_at")

    def ended(self) -> list[dict[str, Any]]:
        """Conversations that are over, whose characters' diaries weren't all written yet."""
        return self.db.fetchall("SELECT * FROM lounges WHERE ended_at IS NOT NULL ORDER BY ended_at")

    def insert_lounge(self, row: dict[str, Any]) -> None:
        row = {key: dumps(value) if isinstance(value, (dict, list)) else value for key, value in row.items()}
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self.db.execute(f"INSERT INTO lounges ({columns}) VALUES ({marks})", list(row.values()))

    def update_lounge(self, lounge_id: str, **fields: Any) -> None:
        fields = {key: dumps(value) if isinstance(value, (dict, list)) else value for key, value in fields.items()}
        fields["updated_at"] = now_iso()
        columns, values = _assignments(fields)
        self.db.execute(f"UPDATE lounges SET {columns} WHERE id = ?", [*values, lounge_id])

    def delete_lounge(self, lounge_id: str) -> None:
        """The conversation and its lines (its pictures stay in the Gallery)."""
        self.db.execute("DELETE FROM lounges WHERE id = ?", (lounge_id,))

    def lines(self, lounge_id: str) -> list[dict[str, Any]]:
        return self.db.fetchall("SELECT * FROM lounge_lines WHERE lounge_id = ? ORDER BY seq", (lounge_id,))

    def add_line(self, row: dict[str, Any]) -> None:
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self.db.execute(f"INSERT INTO lounge_lines ({columns}) VALUES ({marks})", list(row.values()))

    def update_line(self, line_id: str, **fields: Any) -> None:
        if not fields:
            return
        columns, values = _assignments(fields)
        self.db.execute(f"UPDATE lounge_lines SET {columns} WHERE id = ?", [*values, line_id])

    def delete_picture_lines(self, picture_id: str) -> None:
        """A picture that was deleted leaves the conversation it was made in."""
        self.db.execute("DELETE FROM lounge_lines WHERE picture_id = ?", (picture_id,))

    def delete_style_lines(self, style_id: str) -> None:
        """An art style that was deleted from the library leaves the conversation it was created in."""
        self.db.execute("DELETE FROM lounge_lines WHERE style_id = ?", (style_id,))

    def trim_lines(self, lounge_id: str, keep: int) -> None:
        """Only the newest ``keep`` lines of a conversation stay."""
        self.db.execute(
            "DELETE FROM lounge_lines WHERE lounge_id = ? AND seq NOT IN "
            "(SELECT seq FROM lounge_lines WHERE lounge_id = ? ORDER BY seq DESC LIMIT ?)",
            (lounge_id, lounge_id, keep),
        )

    # ---------------------------------------------------------------- pictures
    @staticmethod
    def _where(owner: str | None, finished_only: bool) -> tuple[str, list[Any]]:
        clauses, params = [], []
        if owner is not None:
            clauses.append("owner = ?")
            params.append(owner)
        if finished_only:
            clauses.append("status = 'ready'")
        return (" WHERE " + " AND ".join(clauses)) if clauses else "", params

    def list(self, owner: str | None = None, finished_only: bool = True, limit: int = 48, offset: int = 0) -> list[dict[str, Any]]:
        """``owner``'s pictures (everyone's when None); with ``finished_only``, only the painted ones."""
        where, params = self._where(owner, finished_only)
        return self.db.fetchall(
            f"SELECT * FROM studio_pictures{where} ORDER BY created_at DESC, id LIMIT ? OFFSET ?", [*params, limit, offset]
        )

    def count(self, owner: str | None = None, finished_only: bool = True) -> int:
        where, params = self._where(owner, finished_only)
        return int(self.db.scalar(f"SELECT COUNT(*) FROM studio_pictures{where}", params) or 0)

    def working(self, owner: str | None = None) -> list[dict[str, Any]]:
        """Pictures waiting, being written or being painted (``owner``'s, or everyone's)."""
        marks = ", ".join("?" for _ in self.WORKING)
        sql = f"SELECT * FROM studio_pictures WHERE status IN ({marks})"
        params: list[Any] = list(self.WORKING)
        if owner is not None:
            sql += " AND owner = ?"
            params.append(owner)
        return self.db.fetchall(sql, params)

    def composing(self) -> list[dict[str, Any]]:
        """Pictures whose music was still being composed."""
        return self.db.fetchall("SELECT * FROM studio_pictures WHERE music_status = 'composing'")

    def filming(self) -> list[dict[str, Any]]:
        """Pictures whose movie was still being made."""
        return self.db.fetchall("SELECT * FROM studio_pictures WHERE video_status = 'generating'")

    def pictures_of(self, lounge_id: str) -> list[dict[str, Any]]:
        """The pictures made in one conversation, oldest first."""
        return self.db.fetchall(
            "SELECT * FROM studio_pictures WHERE lounge_id = ? ORDER BY created_at, id", (lounge_id,)
        )

    def get(self, picture_id: str) -> dict[str, Any] | None:
        return self.db.fetchone("SELECT * FROM studio_pictures WHERE id = ?", (picture_id,))

    def insert(self, row: dict[str, Any]) -> None:
        row = dict(row)
        if not isinstance(row.get("people_refs"), str):
            row["people_refs"] = dumps(row.get("people_refs") or [])
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self.db.execute(f"INSERT INTO studio_pictures ({columns}) VALUES ({marks})", list(row.values()))

    def update(self, picture_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = now_iso()
        columns, values = _assignments(fields)
        self.db.execute(f"UPDATE studio_pictures SET {columns} WHERE id = ?", [*values, picture_id])

    def delete(self, picture_id: str) -> None:
        self.db.execute("DELETE FROM studio_pictures WHERE id = ?", (picture_id,))


class GameRepo:
    """Games, players, rounds, submissions, votes, commentary and chat."""

    def __init__(self, db: Database):
        self.db = db

    # ------------------------------------------------------------------ games
    def create_game(self, game_id: str, room_code: str, total_rounds: int, options: dict[str, Any]) -> None:
        stamp = now_iso()
        self.db.execute(
            "INSERT INTO games (id, room_code, status, total_rounds, options, created_at, updated_at) "
            "VALUES (?, ?, 'lobby', ?, ?, ?, ?)",
            (game_id, room_code, total_rounds, dumps(options), stamp, stamp),
        )

    def update_game(self, game_id: str, **fields: Any) -> None:
        if "options" in fields and not isinstance(fields["options"], str):
            fields["options"] = dumps(fields["options"])
        fields["updated_at"] = now_iso()
        columns, values = _assignments(fields)
        self.db.execute(f"UPDATE games SET {columns} WHERE id = ?", [*values, game_id])

    def delete_game(self, game_id: str) -> None:
        self.db.execute("DELETE FROM games WHERE id = ?", (game_id,))

    def close_unfinished_games(self) -> None:
        """Called on startup: games that were running when the server stopped, and the music and highlight videos
        still being made then (``MUSIC_STOPPED``, ``VIDEO_STOPPED``)."""
        with self.db.transaction():
            self.db.execute(
                "UPDATE submissions SET music_status = 'failed', music_error = ? WHERE music_status = 'composing'",
                (str.__str__(MUSIC_STOPPED),),
            )
            self.db.execute(
                "UPDATE rounds SET video_status = 'failed', video_error = ? WHERE video_status = 'generating'",
                (str.__str__(VIDEO_STOPPED),),
            )
            self.db.execute(
                "DELETE FROM games WHERE status = 'lobby' OR (status != 'finished' AND id NOT IN "
                "(SELECT DISTINCT game_id FROM rounds))"
            )
            self.db.execute(
                "UPDATE games SET status = 'interrupted', updated_at = ? WHERE status NOT IN ('finished', 'interrupted')",
                (now_iso(),),
            )

    # ---------------------------------------------------------------- players
    def add_player(self, row: dict[str, Any]) -> None:
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self.db.execute(f"INSERT INTO game_players ({columns}) VALUES ({marks})", list(row.values()))

    def update_player(self, player_id: str, **fields: Any) -> None:
        if not fields:
            return
        columns, values = _assignments(fields)
        self.db.execute(f"UPDATE game_players SET {columns} WHERE id = ?", [*values, player_id])

    def delete_player(self, player_id: str) -> None:
        self.db.execute("DELETE FROM game_players WHERE id = ?", (player_id,))

    # ----------------------------------------------------------------- rounds
    def create_round(self, row: dict[str, Any]) -> None:
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self.db.execute(f"INSERT INTO rounds ({columns}) VALUES ({marks})", list(row.values()))

    def update_round(self, round_id: str, **fields: Any) -> None:
        if "winner_player_ids" in fields and not isinstance(fields["winner_player_ids"], str):
            fields["winner_player_ids"] = dumps(fields["winner_player_ids"])
        columns, values = _assignments(fields)
        self.db.execute(f"UPDATE rounds SET {columns} WHERE id = ?", [*values, round_id])

    def upsert_submission(self, row: dict[str, Any]) -> None:
        row = dict(row)
        if not isinstance(row.get("people_refs"), str):
            row["people_refs"] = dumps(row.get("people_refs") or [])
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        updates = ", ".join(f"{name} = excluded.{name}" for name in row if name not in ("round_id", "player_id"))
        self.db.execute(
            f"INSERT INTO submissions ({columns}) VALUES ({marks}) "
            f"ON CONFLICT(round_id, player_id) DO UPDATE SET {updates}",
            list(row.values()),
        )

    def update_submission(self, submission_id: str, **fields: Any) -> None:
        columns, values = _assignments(fields)
        self.db.execute(f"UPDATE submissions SET {columns} WHERE id = ?", [*values, submission_id])

    def add_vote(self, row: dict[str, Any]) -> None:
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self.db.execute(f"INSERT OR REPLACE INTO votes ({columns}) VALUES ({marks})", list(row.values()))

    def update_vote(self, vote_id: str, **fields: Any) -> None:
        columns, values = _assignments(fields)
        self.db.execute(f"UPDATE votes SET {columns} WHERE id = ?", [*values, vote_id])

    def upsert_observer_comment(self, row: dict[str, Any]) -> None:
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self.db.execute(
            f"INSERT OR REPLACE INTO observer_comments ({columns}) VALUES ({marks})", list(row.values())
        )

    # ------------------------------------------------------------------- chat
    def add_chat(self, row: dict[str, Any]) -> None:
        columns = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        self.db.execute(f"INSERT INTO chat_messages ({columns}) VALUES ({marks})", list(row.values()))

    def update_chat(self, message_id: str, **fields: Any) -> None:
        columns, values = _assignments(fields)
        self.db.execute(f"UPDATE chat_messages SET {columns} WHERE id = ?", [*values, message_id])

    # ---------------------------------------------------------------- gallery
    def list_games(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        games = self.db.fetchall(
            "SELECT g.*, (SELECT COUNT(*) FROM rounds r WHERE r.game_id = g.id AND r.status = 'results') "
            "AS rounds_played FROM games g WHERE g.status != 'lobby' "
            "ORDER BY g.updated_at DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        if not games:
            return []
        ids = [game["id"] for game in games]
        marks = ", ".join("?" for _ in ids)
        players = self.db.fetchall(
            f"SELECT * FROM game_players WHERE game_id IN ({marks}) ORDER BY seat", ids
        )
        covers = self.db.fetchall(
            f"SELECT r.game_id, r.number, r.topic, r.winner_player_ids, s.image_path, s.player_id "
            f"FROM rounds r JOIN submissions s ON s.round_id = r.id "
            f"WHERE r.game_id IN ({marks}) AND r.status = 'results' ORDER BY r.number",
            ids,
        )
        by_game: dict[str, dict[str, Any]] = {game["id"]: {**game, "players": [], "covers": []} for game in games}
        for player in players:
            by_game[player["game_id"]]["players"].append(player)
        for cover in covers:
            winners = loads(cover["winner_player_ids"], [])
            if cover["player_id"] in winners:
                by_game[cover["game_id"]]["covers"].append(cover)
        return [by_game[game_id] for game_id in ids]

    def count_games(self) -> int:
        return int(self.db.scalar("SELECT COUNT(*) FROM games WHERE status != 'lobby'") or 0)

    # ---------------------------------------------------------- host settings
    def host_settings(self, session_hash: str) -> dict[str, Any] | None:
        """The lobby settings a host had in their last game (see RoomManager.create), or None."""
        row = self.db.fetchone("SELECT settings FROM host_settings WHERE session_hash = ?", (session_hash,))
        settings = loads(row["settings"], None) if row else None
        return settings if isinstance(settings, dict) else None

    def save_host_settings(self, session_hash: str, settings: dict[str, Any]) -> None:
        self.db.execute(
            "INSERT INTO host_settings (session_hash, settings, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(session_hash) DO UPDATE SET settings = excluded.settings, updated_at = excluded.updated_at",
            (session_hash, dumps(settings), now_iso()),
        )

    def game_picture(self, game_id: str, submission_id: str) -> dict[str, Any] | None:
        """One picture of a game, with its music and its round's highlight video (deleting the picture deletes those
        too)."""
        return self.db.fetchone(
            "SELECT s.id, s.image_path, s.music_path, r.video_submission_id, r.video_path "
            "FROM submissions s JOIN rounds r ON r.id = s.round_id WHERE s.id = ? AND r.game_id = ?",
            (submission_id, game_id),
        )

    def delete_picture(self, submission_id: str) -> None:
        """A picture leaves the gallery, with its round's highlight video when that was made from it. The votes it
        got stay with the round: the scores were counted when the round ended."""
        with self.db.transaction():
            self.db.execute(
                "UPDATE rounds SET video_status = NULL, video_path = NULL, video_error = NULL, "
                "video_submission_id = NULL WHERE video_submission_id = ?",
                (submission_id,),
            )
            self.db.execute("DELETE FROM submissions WHERE id = ?", (submission_id,))

    def delete_movie(self, game_id: str, number: int) -> str | None:
        """A round's highlight video leaves the gallery; the winning picture it was made from stays. Returns the video's
        file, for whoever deletes it, or None when the round has no finished video."""
        with self.db.transaction():
            row = self.db.fetchone(
                "SELECT id, video_path FROM rounds WHERE game_id = ? AND number = ? AND video_status = 'ready' "
                "AND COALESCE(video_path, '') != ''",
                (game_id, number),
            )
            if row is None:
                return None
            self.db.execute(
                "UPDATE rounds SET video_status = NULL, video_path = NULL, video_error = NULL, video_idea = NULL, "
                "video_submission_id = NULL WHERE id = ?",
                (row["id"],),
            )
            return str(row["video_path"])

    # Every winner video that was made, newest first, with its round, its game and the winning picture it was made from
    # (and who made that). Only rounds whose results are in, as the gallery shows them; a video is made only then.
    _MOVIES = (
        "FROM rounds r JOIN games g ON g.id = r.game_id "
        "LEFT JOIN submissions s ON s.id = r.video_submission_id LEFT JOIN game_players p ON p.id = s.player_id "
        "WHERE r.video_status = 'ready' AND r.video_path IS NOT NULL AND r.video_path != '' AND r.status = 'results'"
    )
    # And every movie of a picture made in the Lounge (the Lounge's table: lounge.py), with who painted it when it was a
    # character. Whose browser made it is never in it.
    _LOUNGE_MOVIES = (
        "FROM studio_pictures sp "
        "WHERE sp.video_status = 'ready' AND sp.video_path IS NOT NULL AND sp.video_path != '' AND sp.status = 'ready'"
    )

    def movies(self, limit: int = 48, offset: int = 0) -> list[dict[str, Any]]:
        """The Gallery's Movies, newest first: the games' winner videos (``source`` "game") and the movies made in the
        Lounge (``source`` "lounge", with the browser that made its picture as ``owner``: it may delete it, and it's
        never sent to anyone). ``people_refs`` are the names in the picture, and ``ai_names`` (one a line) the AI
        players or characters who may be among them."""
        return self.db.fetchall(
            "SELECT 'game' AS source, r.id, r.game_id, r.number, r.topic, r.video_path, r.video_submission_id, "
            "COALESCE(r.finished_at, r.started_at) AS made_at, g.created_at AS game_created_at, "
            "s.image_path, s.prompt, p.id AS player_id, p.name, p.kind, p.color, p.avatar_image, "
            "NULL AS request, NULL AS painter_name, NULL AS owner, s.people_refs, "
            "(SELECT GROUP_CONCAT(a.name, char(10)) FROM game_players a WHERE a.game_id = g.id AND a.kind = 'ai') AS ai_names "
            f"{self._MOVIES} "
            "UNION ALL "
            "SELECT 'lounge', sp.id, NULL, NULL, NULL, sp.video_path, sp.id, "
            "COALESCE(sp.video_made_at, sp.updated_at), NULL, sp.image_path, sp.prompt, "
            "NULL, NULL, NULL, NULL, NULL, sp.request, sp.painter_name, sp.owner, sp.people_refs, "
            "(SELECT GROUP_CONCAT(c.name, char(10)) FROM characters c) "
            f"{self._LOUNGE_MOVIES} "
            "ORDER BY made_at DESC, number DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )

    def count_movies(self) -> int:
        games = int(self.db.scalar(f"SELECT COUNT(*) {self._MOVIES}") or 0)
        return games + int(self.db.scalar(f"SELECT COUNT(*) {self._LOUNGE_MOVIES}") or 0)

    def random_pictures(self, limit: int = 60) -> list[dict[str, Any]]:
        """Pictures from every game, in random order, each with its round and whoever made it.

        Only from rounds whose results are in: a round that is still being written or voted on stays
        anonymous, whichever game it belongs to."""
        return self.db.fetchall(
            "SELECT s.id, s.image_path, r.game_id, r.number, r.topic, r.winner_player_ids, "
            "p.id AS player_id, p.name, p.kind, p.color, p.avatar_image "
            "FROM submissions s JOIN rounds r ON r.id = s.round_id JOIN game_players p ON p.id = s.player_id "
            "WHERE r.status = 'results' ORDER BY RANDOM() LIMIT ?",
            (limit,),
        )

    def get_archive(self, game_id: str) -> dict[str, Any] | None:
        game = self.db.fetchone("SELECT * FROM games WHERE id = ?", (game_id,))
        if game is None:
            return None
        players = self.db.fetchall("SELECT * FROM game_players WHERE game_id = ? ORDER BY seat", (game_id,))
        rounds = self.db.fetchall("SELECT * FROM rounds WHERE game_id = ? ORDER BY number", (game_id,))
        round_ids = [row["id"] for row in rounds]
        submissions: list[dict[str, Any]] = []
        votes: list[dict[str, Any]] = []
        comments: list[dict[str, Any]] = []
        if round_ids:
            marks = ", ".join("?" for _ in round_ids)
            submissions = self.db.fetchall(
                f"SELECT * FROM submissions WHERE round_id IN ({marks}) ORDER BY sort_key", round_ids
            )
            votes = self.db.fetchall(
                f"SELECT * FROM votes WHERE round_id IN ({marks}) ORDER BY created_at", round_ids
            )
            comments = self.db.fetchall(
                f"SELECT * FROM observer_comments WHERE round_id IN ({marks}) ORDER BY created_at", round_ids
            )
        chat = self.db.fetchall(
            "SELECT * FROM chat_messages WHERE game_id = ? ORDER BY created_at", (game_id,)
        )
        return {
            "game": game,
            "players": players,
            "rounds": rounds,
            "submissions": submissions,
            "votes": votes,
            "comments": comments,
            "chat": chat,
        }
