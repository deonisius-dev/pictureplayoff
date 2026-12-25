"""Make or remake an AI character that comes with the game (``pictureplayoff/content/characters``), the way the game
makes any character: its profile, summary and portrait from the game's own prompts, on the AI your Settings use
(Google writes and paints by default). A maintainer's tool: the game itself only reads the files.

    .venv/bin/python tools/starter_characters.py ru woland                   # its profile and portrait, made again
    .venv/bin/python tools/starter_characters.py ru woland --keep-portrait   # a new profile, the same portrait
    .venv/bin/python tools/starter_characters.py ru woland --portrait-only   # a new portrait, the same profile
    .venv/bin/python tools/starter_characters.py en ada-lovelace --name "Ada Lovelace" \\
        --description "The Victorian mathematician who wrote the first program." --hint "She adores Salvador Dali."

A character is made from its name, its description and its ``profileHint`` (``--hint``: words added to the description
for the profile only, such as whom it knows, so the bios name each other and the chat's director pairs them up). The
library keeps the description alone. Each run works in a temporary data folder with the AI keys and settings of your
own (``--data-dir``, else where PicturePlayoff keeps its data), so your library isn't touched, and writes the character
into ``<language>.json`` and its portrait into ``<language>/<key>.jpg``. It's made as if on a screen in the set's
language, so it speaks the language a starter of that set speaks (``StarterCharacter.speaks``: "Claude Monet" in the
French set speaks French), and its profile and summary are written in it. Read both before you commit them: a newer
version of a character replaces the copy in people's libraries only while they haven't changed it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from pictureplayoff import config, i18n  # noqa: E402
from pictureplayoff.alphabets import language_of_name, screen_language  # noqa: E402
from pictureplayoff.context import AppContext  # noqa: E402
from pictureplayoff.db import MIGRATIONS, Database  # noqa: E402
from pictureplayoff.library import STARTER_KEY, STARTER_PORTRAIT_SUFFIX  # noqa: E402

ORDER = ("key", "name", "description", "profileHint", "summary", "background", "portraitDescription",
         "artStyle")


def scratch_context(settings_db: Path, folder: Path) -> AppContext:
    """An empty library in ``folder`` with the settings (AI keys, which AI does what, models) of ``settings_db``."""
    paths = config.Paths.from_data_dir(folder)
    database = Database(paths.db)
    database.migrate(MIGRATIONS)
    database.close()
    if settings_db.is_file():
        source = sqlite3.connect(settings_db)
        rows = source.execute("SELECT key, value, updated_at FROM settings").fetchall()
        source.close()
        target = sqlite3.connect(paths.db)
        target.executemany("INSERT OR REPLACE INTO settings (key, value, updated_at) VALUES (?, ?, ?)", rows)
        target.commit()
        target.close()
    config.STARTER_CHARACTERS_DIR = folder / "none"  # the scratch library starts without the ones that come with the game
    return AppContext.build(paths, environ={})


async def make(entry: dict[str, Any], language: str, portrait: Path, parts: set[str], settings_db: Path) -> dict[str, Any]:
    """``language``: the code of the set it's in, like ru: it's made as if on a screen in that language."""
    i18n.current.set(language)  # a new character speaks its name's language, else the screen's (CharacterService.create)
    with tempfile.TemporaryDirectory() as folder:
        ctx = scratch_context(settings_db, Path(folder))
        ctx.hub.bind_loop(asyncio.get_running_loop())
        print(f"Writing with {ctx.providers.text().id}, painting with {ctx.providers.image().id}…", flush=True)
        made_from = " ".join(part for part in (entry.get("description", ""), entry.get("profileHint", "")) if part)
        if parts == {"profile", "portrait"}:
            character_id = (await ctx.characters.create(entry["name"], made_from))["id"]
        else:  # the part that stays comes from the file
            rel = ctx.media.new_rel("characters", portrait.suffix)
            ctx.media.write_bytes(rel, portrait.read_bytes())
            character_id = "remake"
            ctx.characters.repo.insert({
                "id": character_id, "name": entry["name"], "description": made_from, "status": "ready",
                "speaks": language_of_name(entry["name"], screen_language(language)),
                "summary": entry.get("summary", ""), "background": entry.get("background", ""),
                "portrait_description": entry.get("portraitDescription", ""), "art_style": entry.get("artStyle", ""),
                "portrait_image": rel, "created_at": "2026-01-01T00:00:00.000Z", "updated_at": "2026-01-01T00:00:00.000Z",
            })
            ctx.characters.start_job(character_id, parts)
        job = ctx.characters._jobs.get(character_id)
        if job is not None:
            await job
        row = ctx.characters.get_row(character_id)
        if row["status"] != "ready" or row["error"] or not row["summary"]:
            sys.exit(f"{entry['name']} couldn't be made: {row['error'] or row['status'] or 'no summary'}")
        if "portrait" in parts:  # a kept portrait stays byte for byte
            with Image.open(ctx.media.path(row["portrait_image"])) as image:
                image.convert("RGB").save(portrait, "JPEG", quality=90, optimize=True, progressive=True)
        made = {
            **entry,
            "summary": row["summary"],
            "background": row["background"],
            "portraitDescription": row["portrait_description"],
            "artStyle": row["art_style"],
        }
        ctx.db.close()
        return {field: made[field] for field in ORDER if made.get(field)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("language", help="the screen language's set, like en or ru")
    parser.add_argument("key", help="the character's key in its set, like dracula")
    parser.add_argument("--name", help="its name (a new character needs one)")
    parser.add_argument("--description", help="its description (what the library keeps)")
    parser.add_argument("--hint", help="words added to the description for its profile only")
    kept = parser.add_mutually_exclusive_group()
    kept.add_argument("--keep-portrait", action="store_true", help="make its profile again, keep its portrait")
    kept.add_argument("--portrait-only", action="store_true", help="paint its portrait again, keep its profile")
    parser.add_argument("--data-dir", type=Path, default=config.default_data_dir(),
                        help="the data folder whose AI keys and settings to use")
    parser.add_argument("--content", type=Path, default=config.CONTENT_DIR / "characters", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if not STARTER_KEY.match(args.key):
        sys.exit("A key is lowercase letters, digits and hyphens, like dracula.")
    file = args.content / f"{args.language}.json"
    entries: list[dict[str, Any]] = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else []
    index = next((i for i, entry in enumerate(entries) if entry.get("key") == args.key), None)
    entry = dict(entries[index]) if index is not None else {"key": args.key}
    for field, value in (("name", args.name), ("description", args.description), ("profileHint", args.hint)):
        if value is not None:
            entry[field] = value.strip()
    portrait = args.content / args.language / f"{args.key}{STARTER_PORTRAIT_SUFFIX}"
    parts = {"profile"} if args.keep_portrait else {"portrait"} if args.portrait_only else {"profile", "portrait"}
    if not entry.get("name"):
        sys.exit(f"{args.key} isn't in {file.name} yet: give it a --name (and a --description).")
    if parts != {"profile", "portrait"} and (index is None or not portrait.is_file()):
        sys.exit(f"{args.key} has nothing to keep yet: make it whole first.")

    portrait.parent.mkdir(parents=True, exist_ok=True)
    made = asyncio.run(make(entry, args.language, portrait, parts, args.data_dir / "pictureplayoff.db"))
    if index is None:
        entries.append(made)
    else:
        entries[index] = made
    file.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{made['name']}: {made['summary']}\nWrote {file} and {portrait}.")


if __name__ == "__main__":
    main()
