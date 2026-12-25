"""Art style library: the styles a round can be painted in.

Styles come from JSON files: the bundled ones in ``content/themes`` plus any you drop into
``data/themes`` (same format). Each file is a theme (its file name is the theme's name, translated in
the language files' ``Content`` section) holding a list of styles::

    {"id": "lego", "name": "LEGO", "artStyleDescription": "...", "prompt": "...",
     "exampleImage": "", "exampleImagePrompt": "",
     "translations": {"ru": {"name": "LEGO", "artStyleDescription": "..."}}}

- ``id`` never changes once a style ships: games store it. A file without ids gets ids made from the
  theme and the style's name (never its position in the file).
- ``prompt`` tells the image model how the style looks: medium, palette, mark-making, light,
  composition, faces and figures, what never to add.
- ``framing`` (optional) is the first line of every picture's prompt: what the picture is, such as
  "An oil painting on canvas by Peter Paul Rubens ...". Without one, the prompt opens with the name.
- ``references`` (optional, at most ``MAX_REFERENCES``) are real artworks sent to the image model with
  every picture in the style, so it copies the technique (never the subject):
  ``[{"file": "rubens-wolf-and-fox-hunt.jpg", "title": "Wolf and Fox Hunt by Peter Paul Rubens"}]``.
  Files are looked up in a ``theme_references`` folder next to the JSON file.
- ``exampleImage`` is a file name looked up in a ``theme_images`` folder next to the JSON file. It is
  what players see; it is never sent to the image model.
- ``translations`` give the name and description in other languages (``i18n.Localized``).

Custom styles made on the Art page live in the database; ``library.ArtStyleService`` merges them in.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ..i18n import Localized

log = logging.getLogger(__name__)

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif")
CUSTOM_THEME_ID = "custom"
CUSTOM_THEME_NAME = "Custom"  # translated in the browser, like the theme file names
STYLE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
MAX_REFERENCES = 2  # more pictures mostly take the slots people's photos need, and invite copying


@dataclass(frozen=True)
class StyleReference:
    """A real artwork sent to the image model with every picture in its style, for the technique only."""

    path: Path
    title: str = ""


@dataclass(frozen=True)
class ArtStyle:
    id: str
    name: str
    theme: str
    description: str
    prompt: str
    example_prompt: str = ""
    example_path: Path | None = None  # a theme file's example picture, served by /api/art-styles/example/<id>
    example_urls: dict[str, str] | None = field(default=None, compare=False)  # imageUrl, displayUrl, thumbUrl
    custom: bool = False
    framing: str = ""  # the prompt's opening line: what the picture is
    references: tuple[StyleReference, ...] = ()  # sent with every picture; never shown to players

    @property
    def theme_id(self) -> str:
        return CUSTOM_THEME_ID if self.custom else f"theme:{self.theme}"

    @property
    def search(self) -> str:
        """Every name the style goes by, so a search finds it in any language."""
        names = [str.__str__(self.name)]
        if isinstance(self.name, Localized):
            names += self.name.translations.values()
        return " ".join(names).lower()

    def public(self) -> dict[str, Any]:
        urls = dict(self.example_urls or {})
        return {
            "id": self.id,
            "name": self.name,
            "theme": self.theme,
            "themeId": self.theme_id,
            "description": self.description,
            "exampleUrl": urls.get("displayUrl", ""),
            "example": urls or None,
            "search": self.search,
            "custom": self.custom,
            "usable": True,
        }


def slug(text: str) -> str:
    """ASCII words joined by hyphens: ``"Art Nouveau - Antoni Gaudí"`` -> ``"art-nouveau-antoni-gaudi"``."""
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    text = re.sub(r"['’]", "", text.lower())
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def fallback_id(theme: str, name: str) -> str:
    """The id of a style whose file gives none: made from its theme and name, so it stays put."""
    words = slug(name) or hashlib.sha1(str(name).encode("utf-8")).hexdigest()[:10]
    return f"file-{slug(theme) or 'theme'}-{words}"[:80].rstrip("-")


def group(styles: Iterable[ArtStyle]) -> list[dict[str, Any]]:
    """Styles in themes: theme files by name, then the custom styles; styles by name in each."""
    themes: dict[str, dict[str, Any]] = {}
    for style in styles:
        theme = themes.setdefault(style.theme_id, {"id": style.theme_id, "name": style.theme, "styles": []})
        theme["styles"].append(style)
    for theme in themes.values():
        theme["styles"].sort(key=lambda style: str.__str__(style.name).lower())
    return sorted(themes.values(), key=lambda theme: (theme["id"] == CUSTOM_THEME_ID, theme["name"].lower()))


class ArtStyleLibrary:
    """The styles in the theme files, read once at startup."""

    def __init__(self, folders: list[Path]):
        self.folders = folders
        self._by_id: dict[str, ArtStyle] = {}
        self.reload()

    def reload(self) -> None:
        by_id: dict[str, ArtStyle] = {}
        origin: dict[str, Path] = {}
        for folder in self.folders:
            if not folder.is_dir():
                continue
            for theme_file in sorted(folder.glob("*.json"), key=lambda path: path.stem.lower()):
                for style in _read_theme(theme_file):
                    if style.id in by_id:
                        log.warning(
                            "Skipping art style %r in %s: %s already has a style with the id %r.",
                            str.__str__(style.name), theme_file, origin[style.id], style.id,
                        )
                        continue
                    by_id[style.id] = style
                    origin[style.id] = theme_file
        self._by_id = by_id

    def get(self, style_id: str | None) -> ArtStyle | None:
        return self._by_id.get(style_id or "")

    def all(self) -> list[ArtStyle]:
        return list(self._by_id.values())

    def __len__(self) -> int:
        return len(self._by_id)


def _read_theme(theme_file: Path) -> list[ArtStyle]:
    try:
        entries = json.loads(theme_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.error("Skipping art style file %s: %s", theme_file, exc)
        return []
    if not isinstance(entries, list):
        log.warning("Art style file %s must contain a list.", theme_file)
        return []
    styles = []
    for index, entry in enumerate(entries):
        style = _style(entry, theme_file)
        if style is None:
            log.warning("Skipping art style %s in %s: it needs a name and a prompt.", index + 1, theme_file)
            continue
        styles.append(style)
    return styles


def _style(entry: Any, theme_file: Path) -> ArtStyle | None:
    if not isinstance(entry, dict):
        return None
    theme = theme_file.stem
    name = str(entry.get("name", "")).strip()
    prompt = str(entry.get("prompt", "")).strip()
    if not name or not prompt:
        return None
    style_id = str(entry.get("id", "")).strip()
    if not STYLE_ID.match(style_id) or style_id.startswith("custom-"):
        if style_id:
            log.warning("Art style %r in %s has an unusable id %r; using one made from its name.", name, theme_file, style_id)
        style_id = fallback_id(theme, name)
    description = str(entry.get("artStyleDescription", "")).strip()
    example = _find_example(theme_file.parent, str(entry.get("exampleImage", "")))
    url = f"/api/art-styles/example/{quote(style_id, safe='')}"
    return ArtStyle(
        id=style_id,
        name=_localized(name, entry, "name"),
        theme=theme,
        description=_localized(description, entry, "artStyleDescription"),
        prompt=prompt,
        example_prompt=str(entry.get("exampleImagePrompt", "")).strip(),
        example_path=example,
        example_urls={"imageUrl": url, "displayUrl": url, "thumbUrl": url} if example else None,
        framing=str(entry.get("framing", "")).strip(),
        references=_find_references(theme_file, name, entry.get("references")),
    )


def _localized(text: str, entry: dict[str, Any], key: str) -> str:
    translations = {}
    raw = entry.get("translations")
    if isinstance(raw, dict):
        for code, values in raw.items():
            if isinstance(values, dict) and str(values.get(key) or "").strip():
                translations[str(code).strip().lower()] = str(values[key]).strip()
    return Localized(text, translations) if translations and text else text


def _find_references(theme_file: Path, name: str, raw: Any) -> tuple[StyleReference, ...]:
    """The style's reference pictures that exist, from the ``theme_references`` folder next to its file.

    Each item is ``{"file": ..., "title": ...}`` or just a file name. A missing file is skipped with a
    warning, so a typo never stops the style from painting.
    """
    if not raw:
        return ()
    if not isinstance(raw, list):
        log.warning("Art style %r in %s: references must be a list.", name, theme_file)
        return ()
    folder = theme_file.parent / "theme_references"
    found: list[StyleReference] = []
    for item in raw:
        if isinstance(item, dict):
            filename, title = str(item.get("file") or ""), str(item.get("title") or "")
        else:
            filename, title = str(item or ""), ""
        clean = Path(filename.strip()).name
        path = folder / clean
        if not clean or path.suffix.lower() not in IMAGE_SUFFIXES or not path.is_file():
            log.warning("Art style %r in %s: no reference picture %r in %s.", name, theme_file, filename, folder)
            continue
        found.append(StyleReference(path, title.strip()))
    if len(found) > MAX_REFERENCES:
        log.warning("Art style %r in %s: only the first %s reference pictures are used.", name, theme_file, MAX_REFERENCES)
    return tuple(found[:MAX_REFERENCES])


def _find_example(folder: Path, filename: str) -> Path | None:
    clean = Path(filename.strip()).name
    if not clean:
        return None
    images = folder / "theme_images"
    candidates = [images / clean] + [images / f"{Path(clean).stem}{suffix}" for suffix in IMAGE_SUFFIXES]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None
