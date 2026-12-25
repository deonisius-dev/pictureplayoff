"""The art style library: the shipped theme files, the loader, translations and custom styles."""

from __future__ import annotations

import copy
import json
import pickle
import re
from pathlib import Path

import pytest
from PIL import Image

from pictureplayoff import config, i18n
from pictureplayoff.ai import agents
from pictureplayoff.content import prompts
from pictureplayoff.content.art_styles import IMAGE_SUFFIXES, MAX_REFERENCES, ArtStyleLibrary, fallback_id, group
from pictureplayoff.i18n import Localized, Msg, localize, translate
from pictureplayoff.library import LibraryError
from pictureplayoff.providers import ProviderError
from pictureplayoff.providers.demo_provider import DemoImageProvider

from .helpers import make_context, wait_for

LOCALES = sorted(path.stem for path in (config.STATIC_DIR / "locales").glob("*.json"))


def _two_paragraphs(text: str) -> bool:
    """A style description: the look, a blank line, then its history or story. Plain text, nothing else."""
    paragraphs = text.split("\n\n")
    return len(paragraphs) == 2 and all(part.strip() and "\n" not in part for part in paragraphs) and "**" not in text


def _house_prompt(prompt: str) -> bool:
    """A prompt that describes the look in sections, from what matters most to what never to add."""
    return (
        prompt.startswith("Most Important Aspects of This Art: ")
        and "Never Add: " in prompt
        and "; In summary, " in prompt
        and "You are an expert" not in prompt
    )


def _shipped() -> list[tuple[str, dict]]:
    entries = []
    for path in sorted(config.BUNDLED_THEMES_DIR.glob("*.json")):
        entries += [(path.name, entry) for entry in json.loads(path.read_text(encoding="utf-8"))]
    return entries


# Styles whose example picture isn't painted yet: their "exampleImage" stays empty until it is. Once a
# picture is in theme_images (2048x1536, named after the style's id), fill in "exampleImage" and take
# the style off this list.
NO_EXAMPLE_YET: set[str] = set()


# ------------------------------------------------------------------ shipped
def test_the_shipped_styles_are_complete():
    entries = _shipped()
    assert len(entries) == 85
    ids = [entry["id"] for _name, entry in entries]
    assert len(set(ids)) == len(ids), "style ids are unique"
    assert all(re.fullmatch(r"[a-z0-9][a-z0-9-]*", style_id) for style_id in ids), "ids are ASCII slugs"
    assert NO_EXAMPLE_YET <= set(ids), "only shipped styles wait for a picture"
    prompts = [entry["prompt"] for _name, entry in entries]
    assert len(set(prompts)) == len(prompts), "no style is listed twice"
    pictures = [entry["exampleImage"] for _name, entry in entries if entry["id"] not in NO_EXAMPLE_YET]
    assert len(set(pictures)) == len(pictures), "each style has its own picture"
    for file_name, entry in entries:
        where = f"{file_name}: {entry['id']}"
        assert entry["exampleImagePrompt"].strip(), f"{where} needs a sample scene"
        if entry["id"] in NO_EXAMPLE_YET:
            assert entry["exampleImage"] == "", f"{where} has its example picture now, so take it off NO_EXAMPLE_YET"
        else:
            example = config.BUNDLED_THEMES_DIR / "theme_images" / entry["exampleImage"]
            assert example.is_file(), f"{where} is missing its example picture"
            with Image.open(example) as image:
                assert image.size == (2048, 1536), where
                image.load()
        description = entry["artStyleDescription"]
        assert _two_paragraphs(description), f"{where}: the look, then its history or story, in two paragraphs"
        assert len(description) < 1100, f"{where}: keep the description short ({len(description)} characters)"
        required = {"id", "name", "artStyleDescription", "prompt", "exampleImage", "exampleImagePrompt", "translations"}
        assert required <= set(entry) <= required | {"framing", "references"}, where
        if "framing" in entry:
            assert entry["framing"].strip(), f"{where}: the opening line can't be empty"
            assert _house_prompt(entry["prompt"]), f"{where}: describe the look in sections, ending with what never to add"
        references = entry.get("references", [])
        assert len(references) <= MAX_REFERENCES, where
        for reference in references:
            assert set(reference) == {"file", "title"} and reference["title"].strip(), where
            path = config.BUNDLED_THEMES_DIR / "theme_references" / reference["file"]
            assert path.is_file(), f"{where} is missing its reference picture {reference['file']}"
            with Image.open(path) as image:
                assert max(image.size) <= 1100, f"{where}: reference pictures stay small ({image.size})"
                image.load()


@pytest.mark.parametrize("lang", [code for code in LOCALES if code != "en"])
def test_every_shipped_style_is_translated(lang):
    content = json.loads((config.STATIC_DIR / "locales" / f"{lang}.json").read_text(encoding="utf-8"))["Content"]
    themes = {path.stem for path in config.BUNDLED_THEMES_DIR.glob("*.json")}
    assert sorted(themes - set(content)) == [], f"{lang}.json names every theme in its Content section"
    for file_name, entry in _shipped():
        where = f"{file_name}: {entry['id']} ({lang})"
        translation = (entry.get("translations") or {}).get(lang) or {}
        assert translation.get("name", "").strip(), f"{where} has no translated name"
        text = translation.get("artStyleDescription", "")
        assert text.strip(), f"{where} has no translated description"
        assert _two_paragraphs(text), f"{where}: two paragraphs, like the English"
        assert len(text) < 1400, f"{where}: keep the description short ({len(text)} characters)"


def test_every_reference_picture_is_used_and_credited():
    folder = config.BUNDLED_THEMES_DIR / "theme_references"
    credits = (folder / "CREDITS.md").read_text(encoding="utf-8")
    used = {reference["file"] for _name, entry in _shipped() for reference in entry.get("references", [])}
    files = {path.name for path in folder.iterdir() if path.suffix.lower() in IMAGE_SUFFIXES}
    assert files == used, "every reference picture belongs to a style"
    assert all(f"`{name}`" in credits for name in files), "and CREDITS.md says where it comes from"


CENTURIES = {  # the years a style in each theme may date from (a little slack where styles straddle two)
    "16th Century Europe & Americas.json": (1490, 1615), "17th Century Europe & Americas.json": (1600, 1710),
    "18th Century Europe & Americas.json": (1700, 1815), "19th Century Europe & Americas.json": (1800, 1915),
    "20th Century Europe & Americas.json": (1890, 2000),
}
HISTORICAL_THEMES = {*CENTURIES, "Asia.json"}
HISTORICAL_IN_OTHER_ART = {  # the rest of the world's historical styles
    "soviet-1920s-posters",
    "traditional-african-art",
    "maya-art",
    "tiki-art-polynesia",
}
NO_FREE_ARTWORK = {  # still under copyright, so there is no free artwork to send
    "surrealism-painting-salvador-dali",
    "cubism-painting-pablo-picasso",
    "pop-art-painting-roy-lichtenstein",
    "ink-and-color-painting-qi-baishi-china",  # Qi Baishi died in 1957: free in life+70 countries from 2028
}
# Historical styles whose free reference artworks aren't chosen yet. Once a style's pictures are in
# theme_references (and credited in CREDITS.md), list them in its "references" and take it off here.
NO_REFERENCES_YET: set[str] = set()


def test_historical_styles_open_with_what_the_picture_is_and_bring_real_artworks():
    shipped = _shipped()
    historical = [
        (file_name, entry) for file_name, entry in shipped
        if file_name in HISTORICAL_THEMES or entry["id"] in HISTORICAL_IN_OTHER_ART
    ]
    assert len(historical) == 54
    assert HISTORICAL_IN_OTHER_ART <= {entry["id"] for file_name, entry in shipped if file_name == "Other Art.json"}
    assert NO_REFERENCES_YET <= {entry["id"] for _name, entry in historical}, "only historical styles wait for artworks"
    for file_name, entry in historical:
        where = f"{file_name}: {entry['id']}"
        assert entry.get("framing", "").strip(), f"{where} needs an opening line"
        assert _house_prompt(entry["prompt"]), f"{where}: describe the look in sections, not a role"
        if entry["id"] in NO_FREE_ARTWORK:
            assert "references" not in entry, where
        elif entry["id"] in NO_REFERENCES_YET:
            assert "references" not in entry, f"{where} has its reference pictures now, so take it off NO_REFERENCES_YET"
        else:
            assert entry.get("references"), f"{where} needs at least one free reference picture"
    for file_name, entry in historical:
        if file_name in CENTURIES:
            low, high = CENTURIES[file_name]
            years = [int(year) for year in re.findall(r"\b1\d{3}", entry["framing"])]
            assert any(low <= year <= high for year in years), f"{file_name}: {entry['id']} dates from another century"


def test_rubens_paints_from_his_own_paintings():
    library = ArtStyleLibrary([config.BUNDLED_THEMES_DIR])
    rubens = library.get("baroque-early-18th-painting-peter-paul-rubens")  # the id never changes: games store it
    assert rubens is not None and rubens.theme == "17th Century Europe & Americas"
    assert str.__str__(rubens.name) == "Baroque (17th century) - Painting - Peter Paul Rubens"
    assert translate(rubens.name, "ru") == "Барокко (XVII век) — живопись — Питер Пауль Рубенс"
    assert rubens.framing.startswith("An oil painting on canvas by Peter Paul Rubens")
    assert [reference.path.name for reference in rubens.references] == [
        "rubens-helena-fourment-and-son-frans.jpg",
        "rubens-wolf-and-fox-hunt.jpg",
    ]
    assert all(reference.title for reference in rubens.references)
    assert "Never Add: Cherubs" in rubens.prompt and "early 18th" not in rubens.prompt
    public = json.dumps(rubens.public(), ensure_ascii=False)
    assert "theme_references" not in public and rubens.framing not in public, "players never get them"


def test_the_library_serves_translations():
    library = ArtStyleLibrary([config.BUNDLED_THEMES_DIR])
    maya = library.get("maya-art")
    assert maya is not None and maya.theme == "Other Art" and maya.theme_id == "theme:Other Art"
    assert translate(maya.name, "ru") == "Искусство майя"
    assert translate(maya.name, "en") == "Maya Art"
    public = localize(maya.public(), "ru")
    assert public["name"] == "Искусство майя" and public["description"] != str.__str__(maya.description)
    assert "maya art" in public["search"] and "искусство майя" in public["search"], "searchable in every language"
    assert public["example"]["displayUrl"] == public["exampleUrl"] == "/api/art-styles/example/maya-art"


# ------------------------------------------------------------------- loader
def test_files_without_ids_get_ids_from_their_names(tmp_path: Path):
    themes = tmp_path / "themes"
    themes.mkdir()
    (themes / "Games.json").write_text(
        json.dumps(
            [
                {"name": "My Portal", "prompt": "Clean white panels"},
                {"name": "Хохлома", "prompt": "Red and gold on black"},
                {"id": "Not An Id!", "name": "Neon", "prompt": "Glowing tubes"},
                {"id": "custom-1", "name": "Sneaky", "prompt": "Pretends to be custom"},
                {"name": "No prompt"},
            ]
        ),
        encoding="utf-8",
    )
    library = ArtStyleLibrary([config.BUNDLED_THEMES_DIR, themes])
    assert library.get("file-games-my-portal").public()["example"] is None
    shipped_games = {entry["id"] for file_name, entry in _shipped() if file_name == "Games.json"}
    ids = {style.id for style in library.all() if style.theme == "Games" and style.id not in shipped_games}
    assert ids == {
        "file-games-my-portal",
        fallback_id("Games", "Хохлома"),
        "file-games-neon",
        "file-games-sneaky",
    }, "ids never depend on a style's place in its file"
    assert fallback_id("Games", "Хохлома") == fallback_id("Games", "Хохлома"), "and stay the same"
    assert re.fullmatch(r"file-games-[0-9a-f]{10}", fallback_id("Games", "Хохлома"))
    assert library.get("portal") is not None, "a user file with a shipped theme's name adds to that theme"
    games = next(theme for theme in group(library.all()) if theme["name"] == "Games")
    assert len(games["styles"]) == len(shipped_games) + 4


def test_reference_pictures_come_from_the_theme_references_folder(tmp_path: Path, caplog: pytest.LogCaptureFixture):
    themes = tmp_path / "themes"
    pictures = themes / "theme_references"
    pictures.mkdir(parents=True)
    for name in ("one.jpg", "two.png", "three.jpg"):
        Image.new("RGB", (8, 8), (200, 120, 40)).save(pictures / name)
    (themes / "Mine.json").write_text(
        json.dumps(
            [
                {
                    "id": "mine",
                    "name": "Mine",
                    "prompt": "Bold strokes",
                    "framing": " A gouache poster. ",
                    "references": [{"file": "one.jpg", "title": "One"}, "missing.jpg", "two.png", {"file": "three.jpg"}],
                },
                {"id": "plain", "name": "Plain", "prompt": "Soft", "references": "one.jpg"},
            ]
        ),
        encoding="utf-8",
    )
    library = ArtStyleLibrary([themes])
    mine = library.get("mine")
    assert mine.framing == "A gouache poster."
    assert [(reference.path.name, reference.title) for reference in mine.references] == [("one.jpg", "One"), ("two.png", "")]
    assert "no reference picture 'missing.jpg'" in caplog.text, "a typo is skipped, never fatal"
    assert f"only the first {MAX_REFERENCES} reference pictures" in caplog.text
    plain = library.get("plain")
    assert plain.references == () and plain.framing == "", "references must be a list"


def test_a_duplicate_id_is_skipped(tmp_path: Path, caplog: pytest.LogCaptureFixture):
    themes = tmp_path / "themes"
    themes.mkdir()
    (themes / "Mine.json").write_text(
        json.dumps([{"id": "lego", "name": "My LEGO", "prompt": "Bricks"}, {"id": "mine", "name": "Mine", "prompt": "x"}]),
        encoding="utf-8",
    )
    library = ArtStyleLibrary([config.BUNDLED_THEMES_DIR, themes])
    assert str(library.get("lego").name) == "LEGO", "the shipped style keeps its id"
    assert library.get("mine") is not None
    assert "already has a style with the id 'lego'" in caplog.text


# ---------------------------------------------------------------- Localized
def test_localized_text():
    name = Localized("Games", {"ru": "Мои игры"})
    assert name == "Games" and isinstance(name, str)
    assert translate(name, "ru") == "Мои игры", "its own translation wins over the language files' 'Games'"
    assert translate(name, "de") == "Games", "a language it lacks shows the English text"
    assert translate(Localized("Plain"), "ru") == "Plain"
    for twin in (copy.copy(name), copy.deepcopy(name), pickle.loads(pickle.dumps(name))):
        assert twin == "Games" and translate(twin, "ru") == "Мои игры"
    message = Msg("Painted in {style}.", style=name)
    assert translate(message, "ru") == "Painted in Мои игры.", "a translated value inside a message"
    assert json.dumps({"name": name}) == '{"name": "Games"}'
    assert f"Style: {name}" == "Style: Games", "AI prompts get the English text"


# ------------------------------------------------------------ custom styles
def test_a_custom_style_is_written_and_painted(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        before = len(ctx.art_styles)
        style = await ctx.art_styles.create("  Neon   noir ", "rainy city nights")
        assert style["id"].startswith("custom-") and style["name"] == "Neon noir"
        assert style["status"] in ("queued", "generating") and style["usable"] is False
        assert ctx.art_styles.get(style["id"]) is None, "a style without its prompt can't be played yet"
        await wait_for(lambda: ctx.art_styles.public_style(style["id"])["status"] == "ready", label="style")

        ready = ctx.art_styles.public_style(style["id"])
        assert ready["usable"] and ready["error"] == "" and ready["notes"] == "rainy city nights"
        assert "Neon noir" in ready["description"]
        assert "\n\n" in ready["description"], "two paragraphs: the look, then its story"
        played = ctx.art_styles.get(style["id"])
        assert played.custom and played.prompt.startswith("Most Important Aspects of This Art")
        assert "You are an expert" not in played.prompt
        assert len(ctx.art_styles) == before + 1
        example = ready["example"]
        assert example["imageUrl"].startswith("/media/styles/") and example["thumbUrl"].endswith(".thumb.jpg")
        rel = example["imageUrl"].removeprefix("/media/")
        assert ctx.media.exists(rel) and ctx.media.exists(ctx.media.variant_rel(rel, "display"))
        custom = ctx.art_styles.public()[-1]
        assert custom["id"] == "custom" and [s["id"] for s in custom["styles"]] == [style["id"]]

        with pytest.raises(LibraryError, match="already a style called"):
            await ctx.art_styles.create("NEON NOIR")
        with pytest.raises(LibraryError, match="already a style called"):
            await ctx.art_styles.create("lego")  # shipped names are taken too
        with pytest.raises(LibraryError, match="name"):
            await ctx.art_styles.create("   ")
        with pytest.raises(LibraryError, match="come with the game"):
            await ctx.art_styles.delete("lego")

        await ctx.art_styles.repaint(style["id"])
        await wait_for(lambda: ctx.art_styles.public_style(style["id"])["status"] == "ready", label="new example")
        assert ctx.art_styles.public_style(style["id"])["example"]["imageUrl"] != example["imageUrl"]
        assert not ctx.media.exists(rel), "the old example is deleted"
        assert ctx.art_styles.get(style["id"]).prompt == played.prompt, "a new example keeps the style's text"

        await ctx.art_styles.delete(style["id"])
        assert ctx.art_styles.get(style["id"]) is None and len(ctx.art_styles) == before
        with pytest.raises(LibraryError, match="no longer exists"):
            ctx.art_styles.public_style(style["id"])
        await ctx.art_styles.shutdown()

    run(scenario())


def test_failures_and_restarts(data_dir, run, monkeypatch: pytest.MonkeyPatch):
    async def scenario():
        ctx = await make_context(data_dir)

        def broken_text(*_args, **_kwargs):
            raise ProviderError("The AI answer was not valid JSON.")

        monkeypatch.setattr(agents, "build_art_style", broken_text)
        style = await ctx.art_styles.create("Glitch")
        await wait_for(lambda: ctx.art_styles.public_style(style["id"])["status"] == "error", label="error")
        assert ctx.art_styles.public_style(style["id"])["error"] == "The AI answer was not valid JSON."
        assert ctx.art_styles.get(style["id"]) is None
        monkeypatch.undo()

        def broken_picture(*_args, **_kwargs):
            raise ProviderError("No pictures today.")

        monkeypatch.setattr(DemoImageProvider, "generate_scene", broken_picture)
        await ctx.art_styles.retry(style["id"])
        await wait_for(lambda: ctx.art_styles.public_style(style["id"])["status"] == "ready", label="text only")
        failed = ctx.art_styles.public_style(style["id"])
        assert failed["usable"] and failed["example"] is None
        assert failed["error"] == "The example picture could not be painted: No pictures today."
        assert ctx.art_styles.get(style["id"]) is not None, "a style without an example can still be played"
        monkeypatch.undo()

        # A restart in the middle of making a style: nothing is finished behind anyone's back.
        ctx.art_styles.repo.update(style["id"], status="generating")
        half = await ctx.art_styles.create("Half done")
        await ctx.art_styles.shutdown()
        ctx.art_styles.repo.update(half["id"], status="generating", prompt="")
        ctx.db.close()
        again = await make_context(data_dir)
        assert again.art_styles.public_style(style["id"])["status"] == "ready"
        assert "wasn't finished" in again.art_styles.public_style(style["id"])["error"]
        unfinished = again.art_styles.public_style(half["id"])
        assert unfinished["status"] == "error" and "Try again" in unfinished["error"]
        await again.art_styles.shutdown()

    run(scenario())


def test_a_custom_style_is_written_in_the_screens_language(data_dir, run, monkeypatch: pytest.MonkeyPatch):
    # The prompt had only the name's language, English when unclear: a style named after an artist, studio or game (Van
    # Gogh, Ghibli) got English texts on every screen. Now it has the screen's, said first and again at the answer.
    prompt = prompts.custom_art_style_prompt("Van Gogh", "", "French")
    assert "Write all natural-language JSON string values in French, unless the art style name above" in prompt
    assert "isn't written in any language: write in French." in prompt
    assert "RETURN JSON ONLY, with every text value in French unless" in prompt
    without = prompts.custom_art_style_prompt("Van Gogh")
    assert "in the same language used for the art style name above" in without and "RETURN JSON ONLY:\n" in without

    async def scenario():
        ctx = await make_context(data_dir)
        asked: list[str] = []
        build = agents.build_art_style

        def written(text, name, notes="", language=""):
            asked.append(language)
            return build(text, name, notes, language)

        monkeypatch.setattr(agents, "build_art_style", written)
        screen = i18n.current.set("fr")  # the screen of the browser asking (its pp_lang cookie)
        try:
            style = await ctx.art_styles.create("Van Gogh")
        finally:
            i18n.current.reset(screen)
        await wait_for(lambda: ctx.art_styles.public_style(style["id"])["status"] == "ready", label="style")
        screen = i18n.current.set("ru")
        try:
            await ctx.art_styles.retry(style["id"])
        finally:
            i18n.current.reset(screen)
        await wait_for(
            lambda: len(asked) == 2 and ctx.art_styles.public_style(style["id"])["status"] == "ready", label="again"
        )
        assert asked == ["French", "Russian"], "written in the language of the screen asking, each time"
        await ctx.art_styles.shutdown()

    run(scenario())


def test_a_surprise_draws_unused_styles_from_the_whole_library(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        style = await ctx.art_styles.create("Zebra neon")
        await wait_for(lambda: ctx.art_styles.get(style["id"]) is not None, label="style")
        everything = {s.id for s in ctx.art_styles.all()}
        assert style["id"] in everything
        drawn = {ctx.art_styles.random(exclude=everything - {style["id"]}).id for _ in range(5)}
        assert drawn == {style["id"]}, "custom styles are in the draw, and used ones are skipped"
        assert ctx.art_styles.random(exclude=everything) is not None, "when every style was used, any will do"
        await ctx.art_styles.shutdown()

    run(scenario())
