"""Media storage for pictures, portraits, people photos, voice clips and videos.

Everything lives under ``data/media`` and is served read-only at ``/media``.
Generated pictures are kept as the original PNG (for downloads) plus two
light JPEG copies so phones on Wi-Fi are not pulling 6 MB files while voting.
"""

from __future__ import annotations

import io
import logging
import shutil
from pathlib import Path

from PIL import Image, ImageOps

from . import config
from .util import new_id

log = logging.getLogger(__name__)

ALLOWED_UPLOAD_FORMATS = {"JPEG", "PNG", "WEBP", "GIF", "MPO", "HEIF", "AVIF", "BMP"}


class MediaError(ValueError):
    """A file could not be stored (bad upload, unreadable image...)."""


def picture_suffix(data: bytes) -> str:
    """The file extension for a generated picture's bytes (PNG unless they say otherwise)."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return ".png"


def audio_kind(data: bytes) -> str:
    """The file extension for audio by its first bytes: .mp3, .wav, .m4a, .aac, .ogg, .flac or .webm ("" when it
    isn't audio it knows)."""
    if data[:3] == b"ID3":
        return ".mp3"
    if len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0:
        return ".aac" if data[1] & 0x06 == 0 else ".mp3"  # the same sync bits: AAC's "layer" is always 0
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return ".wav"
    if data[4:8] == b"ftyp":
        return ".m4a"
    if data[:4] == b"OggS":
        return ".ogg"
    if data[:4] == b"fLaC":
        return ".flac"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return ".webm"
    return ""


def audio_suffix(data: bytes, default: str) -> str:
    """The file extension a voice line or a piece of music is saved under: what its bytes are, so the browser gets the
    right type even when a service's audio isn't the kind it usually sends (``default``)."""
    return audio_kind(data) or default


class MediaStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    # ----------------------------------------------------------------- paths
    def path(self, rel: str) -> Path:
        candidate = (self.root / rel).resolve()
        if self.root.resolve() not in candidate.parents and candidate != self.root.resolve():
            raise MediaError("Invalid media path.")
        return candidate

    def exists(self, rel: str | None) -> bool:
        return bool(rel) and self.path(rel).is_file()

    @staticmethod
    def url(rel: str | None) -> str:
        return f"/media/{rel}" if rel else ""

    def new_rel(self, folder: str, suffix: str, prefix: str = "") -> str:
        folder = folder.strip("/")
        (self.root / folder).mkdir(parents=True, exist_ok=True)
        return f"{folder}/{prefix}{new_id()}{suffix}"

    @staticmethod
    def variant_rel(rel: str, variant: str) -> str:
        """``games/x/abc.png`` -> ``games/x/abc.display.jpg``."""
        stem, _, _ = rel.rpartition(".")
        return f"{stem or rel}.{variant}.jpg"

    def variant_url(self, rel: str | None, variant: str) -> str:
        if not rel:
            return ""
        derived = self.variant_rel(rel, variant)
        return self.url(derived if self.exists(derived) else rel)

    def image_urls(self, rel: str | None) -> dict[str, str]:
        return {
            "imageUrl": self.url(rel),
            "displayUrl": self.variant_url(rel, "display"),
            "thumbUrl": self.variant_url(rel, "thumb"),
        }

    # ---------------------------------------------------------------- writing
    def write_bytes(self, rel: str, data: bytes) -> None:
        target = self.path(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(target)

    def save_photo_upload(self, data: bytes, folder: str) -> str:
        """Store a user photo (people references) as an upright JPEG."""
        if not data:
            raise MediaError("The photo is empty.")
        if len(data) > config.MAX_UPLOAD_BYTES:
            raise MediaError("Photos must be smaller than 20 MB.")
        try:
            with Image.open(io.BytesIO(data)) as source:
                if source.format and source.format.upper() not in ALLOWED_UPLOAD_FORMATS:
                    raise MediaError("Use a JPEG, PNG, WebP or HEIC photo.")
                image = ImageOps.exif_transpose(source)
                image = _flatten(image)
                image.thumbnail((config.PERSON_IMAGE_MAX, config.PERSON_IMAGE_MAX), Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                image.save(buffer, format="JPEG", quality=90, optimize=True)
        except MediaError:
            raise
        except Exception as exc:  # Pillow raises many exception types for bad files
            raise MediaError("That file is not a photo PicturePlayoff can read.") from exc
        rel = self.new_rel(folder, ".jpg")
        self.write_bytes(rel, buffer.getvalue())
        return rel

    def save_png(self, rel: str, data: bytes) -> None:
        self.write_bytes(rel, data)

    def save_picture(self, data: bytes, folder: str, prefix: str = "") -> str:
        """Store a generated picture as it came (PNG, JPEG or WebP) plus its display and thumbnail copies."""
        rel = self.new_rel(folder, picture_suffix(data), prefix=prefix)
        self.write_bytes(rel, data)
        self.make_variants(rel)
        return rel

    def make_variants(self, rel: str) -> None:
        """Create ``display`` and ``thumb`` JPEGs next to a generated picture."""
        source_path = self.path(rel)
        try:
            with Image.open(source_path) as source:
                image = _flatten(source)
                for variant, limit, quality in (
                    ("display", config.DISPLAY_IMAGE_MAX, 86),
                    ("thumb", config.THUMB_IMAGE_MAX, 80),
                ):
                    copy = image.copy()
                    copy.thumbnail((limit, limit), Image.Resampling.LANCZOS)
                    buffer = io.BytesIO()
                    copy.save(buffer, format="JPEG", quality=quality, optimize=True, progressive=True)
                    self.write_bytes(self.variant_rel(rel, variant), buffer.getvalue())
        except Exception as exc:
            log.warning("Could not create web copies of %s: %s", rel, exc)

    def save_square_portrait(self, data: bytes, folder: str) -> str:
        """Resize a generated portrait to the saved 512px square (like the original game)."""
        try:
            with Image.open(io.BytesIO(data)) as source:
                image = _flatten(source)
                image = ImageOps.fit(image, config.PORTRAIT_SIZE, Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                image.save(buffer, format="PNG", optimize=True)
        except Exception as exc:
            raise MediaError("The portrait image could not be read.") from exc
        rel = self.new_rel(folder, ".png")
        self.write_bytes(rel, buffer.getvalue())
        return rel

    def read_bytes(self, rel: str) -> bytes:
        return self.path(rel).read_bytes()

    # --------------------------------------------------------------- deleting
    def delete(self, rel: str | None) -> None:
        if not rel:
            return
        try:
            for candidate in (rel, self.variant_rel(rel, "display"), self.variant_rel(rel, "thumb")):
                path = self.path(candidate)
                if path.is_file():
                    path.unlink()
        except (OSError, MediaError) as exc:
            log.warning("Could not delete %s: %s", rel, exc)

    def delete_folder(self, folder: str) -> None:
        try:
            path = self.path(folder)
            if path.is_dir():
                shutil.rmtree(path)
        except (OSError, MediaError) as exc:
            log.warning("Could not delete folder %s: %s", folder, exc)


def _flatten(image: Image.Image) -> Image.Image:
    """Convert any mode (RGBA, P, CMYK...) to RGB on a white background."""
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[-1])
        return background
    if image.mode != "RGB":
        return image.convert("RGB")
    return image.copy()
