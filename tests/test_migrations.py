"""Schema upgrades keep existing data."""

from __future__ import annotations

import sqlite3

import pytest

from pictureplayoff.db.database import Database
from pictureplayoff.db.migrations import _STARTER_TOPICS_10, MIGRATIONS


def test_old_topics_move_into_a_starter_deck_without_blanks(tmp_path):
    db = Database(tmp_path / "old.db")
    db.migrate(MIGRATIONS[:1])  # a database from before topic decks
    old = ["? on the moon", "Awkward first date", "? and ? pirate crew", "My own ? topic"]
    db.executemany(
        "INSERT INTO topics (text, position, created_at) VALUES (?, ?, '2026-01-01T00:00:00.000Z')",
        [(text, index) for index, text in enumerate(old)],
    )
    db.execute(
        "INSERT INTO people (id, name, front_image, created_at, updated_at) VALUES ('p1', 'Pat', 'x.jpg', 'now', 'now')"
    )

    db.migrate(MIGRATIONS[:9])  # up to the version before the Starter decks came with the game

    assert db.fetchall("SELECT id, name FROM topic_decks") == [{"id": "starter", "name": "Starter deck"}]
    topics = [row["text"] for row in db.fetchall("SELECT text FROM topics WHERE deck_id = 'starter' ORDER BY position")]
    assert topics[:4] == ["A picnic on the moon", "Awkward first date", "The world's worst pirate crew", "My own ? topic"]
    assert len(topics) == 4 + 100, "followed by the topics migration 9 adds"
    assert db.scalar("SELECT tags FROM people WHERE id = 'p1'") == "[]"

    db.migrate(MIGRATIONS)
    assert db.fetchall("SELECT id, name FROM topic_decks") == [{"id": "starter", "name": "My Starter deck"}], (
        "it isn't the Starter deck the game had (its own topic, and some missing), so it's kept as theirs"
    )
    assert db.scalar("SELECT COUNT(*) FROM topics WHERE deck_id = 'starter'") == 4 + 100


def test_a_fresh_database_gets_no_empty_deck(tmp_path):
    db = Database(tmp_path / "new.db")
    db.migrate(MIGRATIONS)
    assert db.scalar("SELECT COUNT(*) FROM topic_decks") == 0, "the Starter decks are files (content/decks)"


def test_the_starter_deck_gets_the_new_topics(tmp_path):
    db = Database(tmp_path / "decks.db")
    db.migrate(MIGRATIONS[:8])  # a database from before the Starter deck had 100 more topics
    db.executemany(
        "INSERT INTO topic_decks (id, name, position, created_at, updated_at) VALUES (?, ?, ?, 'now', 'now')",
        [("starter", "Starter deck", 0), ("renamed", "Family night", 1)],
    )
    db.executemany(
        "INSERT INTO topics (deck_id, text, position, created_at) VALUES (?, ?, ?, 'now')",
        [("starter", "Awkward first date", 0), ("starter", "karaoke night", 7), ("renamed", "Grandma's recipe", 0)],
    )

    db.migrate(MIGRATIONS[:9])

    starter = [row["text"] for row in db.fetchall("SELECT text FROM topics WHERE deck_id = 'starter' ORDER BY position, id")]
    assert starter[:3] == ["Awkward first date", "karaoke night", "Assembling flat-pack furniture"], "after its own"
    assert len(starter) == 2 + 99, "Karaoke night was there already (in another case), so it isn't added again"
    assert starter[-1] == "High school reunion"
    renamed = db.fetchall("SELECT text FROM topics WHERE deck_id = 'renamed'")
    assert renamed == [{"text": "Grandma's recipe"}], "a renamed deck stays as it is"


def _deck(db: Database, deck_id: str, name: str, topics: list[str]) -> None:
    db.execute(
        "INSERT INTO topic_decks (id, name, position, created_at, updated_at) VALUES (?, ?, 0, 'now', 'now')", (deck_id, name)
    )
    db.executemany(
        "INSERT INTO topics (deck_id, text, position, created_at) VALUES (?, ?, ?, 'now')",
        [(deck_id, text, index) for index, text in enumerate(topics)],
    )


def test_an_unchanged_starter_deck_gives_way_to_the_shipped_ones(tmp_path):
    db = Database(tmp_path / "starter.db")
    db.migrate(MIGRATIONS[:9])  # the Starter deck was in the database, and could be changed
    shipped = list(_STARTER_TOPICS_10)  # the Starter deck as version 1.1.0 had it
    assert len(shipped) == 202
    _deck(db, "starter", "Starter deck", list(reversed(shipped)))  # the order doesn't matter
    _deck(db, "edited", "Starter deck ", [])  # not quite the name: someone's own
    _deck(db, "family", "Family night", ["Grandma's recipe"])

    db.migrate(MIGRATIONS)

    assert [row["id"] for row in db.fetchall("SELECT id FROM topic_decks ORDER BY id")] == ["edited", "family"]
    assert db.scalar("SELECT COUNT(*) FROM topics WHERE deck_id = 'starter'") == 0, "its topics go with it"
    assert db.scalar("SELECT COUNT(*) FROM topics WHERE deck_id = 'family'") == 1


def test_a_changed_starter_deck_is_kept_as_my_starter_deck(tmp_path):
    db = Database(tmp_path / "changed.db")
    db.migrate(MIGRATIONS[:9])
    _deck(db, "added", "Starter deck", [*_STARTER_TOPICS_10, "Our cat's birthday"])  # one topic added

    db.migrate(MIGRATIONS)

    assert db.fetchall("SELECT id, name FROM topic_decks") == [{"id": "added", "name": "My Starter deck"}]
    assert db.scalar("SELECT COUNT(*) FROM topics WHERE deck_id = 'added'") == 203, "with every topic it had"


def test_a_changed_starter_deck_keeps_its_name_when_my_starter_deck_is_taken(tmp_path):
    db = Database(tmp_path / "taken.db")
    db.migrate(MIGRATIONS[:9])
    _deck(db, "mine", "My Starter deck", ["Karaoke night"])
    _deck(db, "starter", "Starter deck", ["Awkward first date"])  # some taken out

    db.migrate(MIGRATIONS)

    names = {row["id"]: row["name"] for row in db.fetchall("SELECT id, name FROM topic_decks")}
    assert names == {"mine": "My Starter deck", "starter": "Starter deck"}, "both stay, with their topics"
    assert db.scalar("SELECT COUNT(*) FROM topics") == 2


def test_the_retired_portrait_settings_are_forgotten(tmp_path):
    db = Database(tmp_path / "settings.db")
    db.migrate(MIGRATIONS[:3])  # a database from when portraits had their own model and size
    saved = {"openai_portrait_model": "old-model", "google_portrait_size": "512", "openai_image_model": "kept"}
    db.executemany(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, 'now')", [(key, value) for key, value in saved.items()]
    )
    db.migrate(MIGRATIONS)
    assert db.fetchall("SELECT key, value FROM settings") == [{"key": "openai_image_model", "value": "kept"}]


def test_the_rounds_default_is_forgotten_and_hosts_keep_their_settings(tmp_path):
    db = Database(tmp_path / "hosts.db")
    db.migrate(MIGRATIONS[:13])  # a database from when Settings had a Game tab with the rounds a game starts with
    db.executemany(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, 'now')", [("default_rounds", "4"), ("text_provider", "demo")]
    )
    db.migrate(MIGRATIONS)
    assert db.fetchall("SELECT key, value FROM settings") == [{"key": "text_provider", "value": "demo"}]
    assert db.scalar("SELECT COUNT(*) FROM host_settings") == 0, "each host's settings are kept from their next game"
    assert "voice_recording" in {row["name"] for row in db.fetchall("PRAGMA table_info(characters)")}


def test_the_studio_arrives_empty_and_leaves_games_alone(tmp_path):
    db = Database(tmp_path / "studio.db")
    db.migrate(MIGRATIONS[:7])  # a database from before the Studio
    db.execute(
        "INSERT INTO games (id, room_code, status, total_rounds, created_at, updated_at) "
        "VALUES ('g1', 'ABCD', 'finished', 1, 'now', 'now')"
    )
    db.migrate(MIGRATIONS)
    assert db.scalar("SELECT COUNT(*) FROM studio_pictures") == 0
    assert db.scalar("SELECT COUNT(*) FROM games") == 1
    db.execute(
        "INSERT INTO studio_pictures (id, owner, prompt, created_at, updated_at) VALUES ('s1', 'x', 'A cat', 'now', 'now')"
    )
    row = db.fetchone("SELECT people_refs, art_style_mode, status FROM studio_pictures WHERE id = 's1'")
    assert row == {"people_refs": "[]", "art_style_mode": "default", "status": "queued"}


def test_chat_messages_can_carry_ai_votes(tmp_path):
    db = Database(tmp_path / "chat.db")
    db.migrate(MIGRATIONS[:2])  # a database from before AI votes reached the chat
    db.execute(
        "INSERT INTO games (id, room_code, status, total_rounds, created_at, updated_at) "
        "VALUES ('g1', 'ABCD', 'finished', 1, 'now', 'now')"
    )
    db.execute(
        "INSERT INTO chat_messages (id, game_id, author_name, text, created_at) VALUES ('m1', 'g1', 'Mira', 'Hi', 'now')"
    )
    db.migrate(MIGRATIONS)
    row = db.fetchone("SELECT kind, headline, submission_id FROM chat_messages WHERE id = 'm1'")
    assert row == {"kind": "", "headline": "", "submission_id": None}, "old messages are plain chat"


def test_saved_models_that_match_the_defaults_follow_new_versions(tmp_path):
    db = Database(tmp_path / "models.db")
    db.migrate(MIGRATIONS[:4])  # from before model settings followed each version's defaults
    saved = {
        "google_text_model": '"gemini-3.8-flash"',  # the same as the default: it overrode nothing
        "google_video_duration_seconds": "15",
        "openai_text_model": '"my-own-model"',  # a real override stays
        "text_provider": '"google"',  # not a model setting
    }
    db.executemany("INSERT INTO settings (key, value, updated_at) VALUES (?, ?, 'now')", list(saved.items()))
    db.migrate(MIGRATIONS)
    kept = {row["key"]: row["value"] for row in db.fetchall("SELECT key, value FROM settings")}
    assert kept == {"openai_text_model": '"my-own-model"', "text_provider": '"google"'}


def test_ai_characters_remember_the_topics_they_already_picked(tmp_path):
    db = Database(tmp_path / "topics.db")
    db.migrate(MIGRATIONS[:6])  # from before AI characters kept their topics
    db.execute("INSERT INTO characters (id, name, created_at, updated_at) VALUES ('c1', 'Mira', 'now', 'now')")
    db.execute(
        "INSERT INTO games (id, room_code, status, total_rounds, created_at, updated_at) "
        "VALUES ('g1', 'ABCD', 'finished', 3, 'now', 'now')"
    )
    players = [("p1", "Derek", "human", None), ("p2", "Mira", "ai", "c1"), ("p3", "Gone", "ai", "deleted-character")]
    db.executemany(
        "INSERT INTO game_players (id, game_id, seat, name, kind, role, color, character_id, joined_at) "
        "VALUES (?, 'g1', 0, ?, ?, 'contestant', '#FFFFFF', ?, 'now')",
        players,
    )
    rounds = [("r1", 1, "p1", "Robots at a tea party"), ("r2", 2, "p2", " Underwater cities "), ("r3", 3, "p3", "Lost")]
    db.executemany(
        "INSERT INTO rounds (id, game_id, number, chooser_player_id, topic, status, started_at) "
        "VALUES (?, 'g1', ?, ?, ?, 'results', 'now')",
        rounds,
    )
    db.executemany(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, 'now')",
        [("openai_base_url", '"https://gateway.example/v1"'), ("openai_text_model", '"my-own-model"')],
    )

    db.migrate(MIGRATIONS)

    topics = db.fetchall("SELECT character_id, topic, game_id FROM character_topics")
    assert topics == [{"character_id": "c1", "topic": "Underwater cities", "game_id": "g1"}], (
        "the topics AI characters picked in earlier games, and no one else's"
    )
    assert [row["key"] for row in db.fetchall("SELECT key FROM settings")] == ["openai_text_model"], (
        "the OpenAI address is no longer a setting"
    )
    db.execute("DELETE FROM games WHERE id = 'g1'")
    assert db.scalar("SELECT COUNT(*) FROM character_topics") == 1, "deleting a game keeps them"
    db.execute("DELETE FROM characters WHERE id = 'c1'")
    assert db.scalar("SELECT COUNT(*) FROM character_topics") == 0, "deleting the character forgets them"


def test_chat_messages_keep_their_voice_and_the_audio_format_setting_goes(tmp_path):
    db = Database(tmp_path / "voices.db")
    db.migrate(MIGRATIONS[:10])  # a database from before chat messages were read aloud
    db.executemany(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, 'now')",
        [("elevenlabs_output_format", '"mp3_22050_32"'), ("elevenlabs_tts_model", '"eleven_flash_v2_5"')],
    )

    db.migrate(MIGRATIONS)

    assert "audio" in {row["name"] for row in db.fetchall("PRAGMA table_info(chat_messages)")}
    assert db.scalar("SELECT COUNT(*) FROM settings WHERE key = 'elevenlabs_output_format'") == 0, "the game picks it now"
    assert db.scalar("SELECT value FROM settings WHERE key = 'elevenlabs_tts_model'") == '"eleven_flash_v2_5"', (
        "a model someone picked with Override stays theirs"
    )


def test_voices_made_before_profiles_keep_their_description_and_get_an_empty_profile(tmp_path):
    db = Database(tmp_path / "profiles.db")
    db.migrate(MIGRATIONS[:11])  # a database from before voices had profiles
    db.execute(
        "INSERT INTO characters (id, name, voice_id, voice_prompt, created_at, updated_at) "
        "VALUES ('c1', 'Mira', 'voice-1', 'A warm, sly voice.', 'now', 'now')"
    )

    db.migrate(MIGRATIONS)

    row = db.fetchone("SELECT voice_id, voice_prompt, voice_profile FROM characters WHERE id = 'c1'")
    assert row == {"voice_id": "voice-1", "voice_prompt": "A warm, sly voice.", "voice_profile": None}, (
        "the voice stays, and its profile is worked out when it next plays"
    )


def test_ai_characters_remember_every_earlier_game_until_one_is_deleted(tmp_path):
    db = Database(tmp_path / "memory.db")
    db.migrate(MIGRATIONS[:12])  # from before AI characters remembered earlier games
    db.execute("INSERT INTO characters (id, name, created_at, updated_at) VALUES ('c1', 'Mira', 'now', 'now')")
    db.executemany(
        "INSERT INTO games (id, room_code, status, total_rounds, created_at, updated_at) "
        "VALUES (?, 'ABCD', 'finished', 3, 'now', 'now')",
        [("g1",), ("g2",)],
    )

    db.migrate(MIGRATIONS)

    assert db.scalar("SELECT memory_since FROM characters WHERE id = 'c1'") is None, "every earlier game counts"
    assert db.scalar("SELECT COUNT(*) FROM character_memories") == 0, "their diaries are written later, by AI"
    db.executemany(
        "INSERT INTO character_memories (character_id, game_id, text, created_at) VALUES ('c1', ?, 'A fine game.', 'now')",
        [("g1",), ("g2",)],
    )
    db.execute("DELETE FROM games WHERE id = 'g1'")
    assert db.scalar("SELECT COUNT(*) FROM character_memories") == 1, "deleting a game forgets its diary"
    db.execute("DELETE FROM characters WHERE id = 'c1'")
    assert db.scalar("SELECT COUNT(*) FROM character_memories") == 0, "deleting the character forgets them all"


def test_winner_videos_keep_ais_plan(tmp_path):
    db = Database(tmp_path / "videos.db")
    db.migrate(MIGRATIONS[:15])  # from before AI planned the winner videos
    db.execute(
        "INSERT INTO games (id, room_code, status, total_rounds, created_at, updated_at) "
        "VALUES ('g1', 'ABCD', 'finished', 1, 'now', 'now')"
    )
    db.execute(
        "INSERT INTO rounds (id, game_id, number, status, video_status, video_path, started_at) "
        "VALUES ('r1', 'g1', 1, 'results', 'ready', 'games/g1/r1-video-a.mp4', 'now')"
    )

    db.migrate(MIGRATIONS)

    row = db.fetchone("SELECT video_status, video_path, video_idea FROM rounds WHERE id = 'r1'")
    assert row == {"video_status": "ready", "video_path": "games/g1/r1-video-a.mp4", "video_idea": None}, (
        "an earlier video stays, made without a plan"
    )


def test_the_studios_pictures_become_the_lounges(tmp_path):
    """The Lounge took the place of the Studio: its pictures stay, painted by the person and without music, and each
    browser gets one conversation at a time (an ended one waits for its diaries beside the next)."""
    db = Database(tmp_path / "lounge.db")
    db.migrate(MIGRATIONS[:16])  # a database from before the Lounge
    db.execute(
        "INSERT INTO studio_pictures (id, owner, prompt, status, image_path, created_at, updated_at) "
        "VALUES ('s1', 'browser', 'A cat', 'ready', 'studio/s1.png', 'now', 'now')"
    )
    db.migrate(MIGRATIONS)
    row = db.fetchone("SELECT * FROM studio_pictures WHERE id = 's1'")
    assert row["prompt"] == "A cat" and row["status"] == "ready" and row["image_path"] == "studio/s1.png"
    assert row["painter_name"] == "" and row["character_id"] is None and row["lounge_id"] is None
    assert row["request"] == "" and row["music_status"] is None
    columns = "id, owner, created_at, updated_at"
    db.execute(f"INSERT INTO lounges ({columns}) VALUES ('l1', 'browser', 'now', 'now')")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(f"INSERT INTO lounges ({columns}) VALUES ('l2', 'browser', 'now', 'now')")
    db.execute("UPDATE lounges SET ended_at = 'now' WHERE id = 'l1'")
    db.execute(f"INSERT INTO lounges ({columns}) VALUES ('l2', 'browser', 'now', 'now')")
    db.execute(
        "INSERT INTO lounge_lines (id, lounge_id, seq, author_id, created_at) VALUES ('m1', 'l1', 1, 'host', 'now')"
    )
    db.execute("DELETE FROM lounges WHERE id = 'l1'")
    assert db.scalar("SELECT COUNT(*) FROM lounge_lines") == 0, "a conversation's lines go with it"


def test_each_voice_belongs_to_the_service_that_made_it(tmp_path):
    db = Database(tmp_path / "services.db")
    db.migrate(MIGRATIONS[:24])  # a database from before characters kept a voice for each voice service
    db.executemany(
        "INSERT INTO characters (id, name, voice_id, created_at, updated_at) VALUES (?, ?, ?, 'now', 'now')",
        [("c1", "Mira", "Xb7hH8MSUJpSbSDYk0k2"), ("c2", "Holmes", "demo-0a1b2c3d4e5f"), ("c3", "Iris", None)],
    )

    db.migrate(MIGRATIONS)

    services = {row["id"]: row["voice_service"] for row in db.fetchall("SELECT id, voice_service FROM characters")}
    assert services == {"c1": "elevenlabs", "c2": "demo", "c3": None}, "the demo's voices were the only others"
    assert db.fetchall("SELECT * FROM character_voices") == [], "no voice is waiting for another service yet"
