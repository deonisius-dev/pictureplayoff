"""The installers' own parts that can be checked without building one: the texts in every language, and the Windows
program the build makes from Python's. CI builds both installers, installs them and plays a round (installers.yml)."""

from __future__ import annotations

import importlib.util
import plistlib
import re
import struct
import sys
from pathlib import Path
from types import ModuleType

import pytest
from PIL import Image

from pictureplayoff import config, i18n

INSTALLERS = Path(config.__file__).resolve().parent.parent / "installers"
MAC, WINDOWS = INSTALLERS / "macos", INSTALLERS / "windows"
MAC_LANGUAGE = {"zh": "zh-Hans"}  # what macOS calls the game's languages, where it differs


@pytest.fixture(scope="module")
def build() -> ModuleType:
    """installers/build.py, which is a script rather than part of the package."""
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(INSTALLERS))
        spec = importlib.util.spec_from_file_location("installer_build", INSTALLERS / "build.py")
        module = importlib.util.module_from_spec(spec)
        patch.setitem(sys.modules, "installer_build", module)
        spec.loader.exec_module(module)
        yield module


# ------------------------------------------------------------------- the texts
def windows_texts() -> dict[str, list[str]]:
    source = (WINDOWS / "strings.nsh").read_text(encoding="utf-8")
    source = source[source.index("!macroend"):]
    texts = {}
    for name, block in re.findall(r"!insertmacro TEXT (\w+) \\\n((?:  \".*\"(?: \\)?\n)+)", source):
        texts[name] = [line.strip().removesuffix("\\").strip()[1:-1] for line in block.splitlines()]
    assert len(texts) == source.count("!insertmacro TEXT"), "each text is one macro with a line per language"
    return texts


def test_the_windows_installer_says_everything_in_every_language():
    languages = re.findall(r'!insertmacro MUI_LANGUAGE "(\w+)"', (WINDOWS / "installer.nsi").read_text(encoding="utf-8"))
    assert languages[0] == "English", "the first is for everyone whose language the game doesn't speak"
    assert len(languages) == len(i18n.catalogs.languages())
    for name, words in windows_texts().items():
        assert len(words) == len(languages) and all(words), name
        values = [sorted(re.findall(r"\$\{?\w+\}?", text.replace("$\\r$\\n", " "))) for text in words]
        assert all(value == values[0] for value in values), f"{name} uses other values in some language: {values}"
        assert all(len(text) < 1000 for text in words), f"{name} is longer than NSIS can hold (1,024)"


def test_the_windows_installer_uses_the_texts_it_has():
    script = (WINDOWS / "installer.nsi").read_text(encoding="utf-8")
    used = set(re.findall(r"\$\(([A-Z]\w+)\)", script))
    assert used == set(windows_texts())


def test_the_mac_installer_has_its_pages_in_every_language():
    for code in i18n.catalogs.languages():
        folder = MAC / "resources" / f"{MAC_LANGUAGE.get(code, code)}.lproj"
        for page in ("welcome.html", "conclusion.html"):
            text = (folder / page).read_text(encoding="utf-8")
            assert f'<html lang="{MAC_LANGUAGE.get(code, code)}">' in text and text.count("<p>") == 4


def test_the_mac_app_speaks_every_language(build, tmp_path):
    build.translate_app(tmp_path)
    for code in i18n.catalogs.languages():
        folder = tmp_path / f"{MAC_LANGUAGE.get(code, code)}.lproj"
        lines = (folder / "Localizable.strings").read_text(encoding="utf-8").splitlines()
        texts = dict(re.fullmatch(r'"(.+)" = "(.+)";', line).groups() for line in lines)
        assert set(texts) == set(build.mac_texts()) and len(texts) > 20
        assert texts["menu|Edit"] == {"en": "Edit", "fr": "Édition"}.get(code, texts["menu|Edit"])
        assert not any("|" in text for text in texts.values())
        assert "NSLocalNetworkUsageDescription" in (folder / "InfoPlist.strings").read_text(encoding="utf-8")


# ------------------------------------------------------- what an update relies on
def test_an_update_finds_and_closes_the_copy_it_replaces(build):
    assert (build.BUNDLE_ID, build.PKG_ID) == ("org.pictureplayoff.PicturePlayoff", "org.pictureplayoff.PicturePlayoff.pkg")
    distribution = (MAC / "distribution.xml").read_text(encoding="utf-8")
    assert re.search(r'<must-close>\s*<app id="\$\{BUNDLE_ID\}"/>\s*</must-close>', distribution)
    info = plistlib.loads((MAC / "Info.plist").read_bytes())
    assert "LSUIElement" not in info, "it's an app like any other: in the Dock, with Quit in its menu"
    script = (WINDOWS / "installer.nsi").read_text(encoding="utf-8")
    assert '!define APP_KEY "Software\\${APP}"' in script and '!define APP "PicturePlayoff"' in script
    assert "-m pictureplayoff --stop" in script


def test_the_installers_link_to_the_games_page(build):
    assert build.homepage() == f"https://github.com/{config.RELEASES_REPOSITORY}"


# ---------------------------------------------------------- PicturePlayoff.exe
def tiny_program(icons: int = 12, icon_bytes: int = 6000, signed: bool = False) -> bytes:
    """A 64-bit Windows program with nothing but resources, laid out like Python's: a manifest, icon pictures, their
    list, and version information."""
    leaves = [(3, n + 1, bytes([n + 1]) * icon_bytes) for n in range(icons)]
    leaves += [(14, 1, b"L" * (6 + 14 * icons)), (16, 1, b"V" * 900), (24, 1, b"<assembly/>")]
    kinds = sorted({kind for kind, _, _ in leaves})
    rva, raw = 0x2000, 0x400

    def folder(count: int) -> bytes:
        return struct.pack("<IIHHHH", 0, 0, 0, 0, 0, count)

    # kinds -> names -> languages -> leaves, each level after the one before
    names_at = 16 + 8 * len(kinds)
    languages_at = names_at + sum(16 + 8 * sum(kind == k for k, _, _ in leaves) for kind in kinds)
    entries_at = languages_at + 24 * len(leaves)
    data_at = entries_at + 16 * len(leaves)
    top, names, languages, entries, data = folder(len(kinds)), b"", b"", b"", b""
    number = 0
    for kind in kinds:
        top += struct.pack("<II", kind, 0x80000000 | (names_at + len(names)))
        mine = [leaf for leaf in leaves if leaf[0] == kind]
        names += folder(len(mine))
        for _, name, content in mine:
            names += struct.pack("<II", name, 0x80000000 | (languages_at + 24 * number))
            languages += folder(1) + struct.pack("<II", 1033, entries_at + 16 * number)
            entries += struct.pack("<IIII", rva + data_at + len(data), len(content), 0, 0)
            data += content + b"\0" * (-len(content) % 8)
            number += 1
    section = top + names + languages + entries + data

    header = bytearray(raw)
    header[:2], header[0x3C:0x40] = b"MZ", struct.pack("<I", 0x80)
    header[0x80:0x98] = b"PE\0\0" + struct.pack("<HHIIIHH", 0x8664, 1, 0, 0, 0, 240, 0x22)
    header[0x98:0x9A] = struct.pack("<H", 0x20B)
    struct.pack_into("<II", header, 0x98 + 112 + 16, rva, len(section))
    if signed:
        struct.pack_into("<II", header, 0x98 + 112 + 32, 0x9000, 512)
    struct.pack_into("<8sIIII", header, 0x98 + 240, b".rsrc", len(section), rva, len(section), raw)
    return bytes(header) + section + b"what comes after the resources"


def make(build: ModuleType, tmp_path: Path, original: bytes) -> bytes:
    source, destination = tmp_path / "pythonw.exe", tmp_path / "PicturePlayoff.exe"
    source.write_bytes(original)
    build.windows_program.make_program(
        source, destination, lambda size: Image.new("RGBA", (size, size), (255, 184, 28, 255)), "1.6.0",
        {"FileDescription": "PicturePlayoff", "ProductName": "PicturePlayoff"},
    )
    return destination.read_bytes()


def test_the_windows_program_is_pythons_with_the_games_name_and_icon(build, tmp_path):
    programs = build.windows_program
    original = tiny_program()
    changed = make(build, tmp_path, original)
    before, after = programs.Program(original), programs.Program(changed)
    end = before.raw + before.length
    assert len(changed) == len(original) and changed[:before.raw] == original[:before.raw] and changed[end:] == original[end:]
    assert after.content(after.of(24)[0]) == b"<assembly/>", "what Windows reads before it runs a program is untouched"

    pictures = {icon.name: after.content(icon) for icon in after.of(programs.RT_ICON)}
    listed = after.content(after.of(programs.RT_GROUP_ICON)[0])
    count = struct.unpack_from("<HHH", listed)[2]
    sizes = []
    for index in range(count):
        width, _, _, _, _, bits, size, name = struct.unpack_from("<BBBBHHIH", listed, 6 + 14 * index)
        assert len(pictures[name]) == size and bits == 32
        assert pictures[name].startswith(b"\x89PNG" if width == 0 else struct.pack("<Iii", 40, width, 2 * width))
        sizes.append(width or 256)
    assert sizes == [256, 64, 48, 32, 24, 16]

    words = after.content(after.of(programs.RT_VERSION)[0])
    assert struct.unpack_from("<H", words)[0] == len(words)
    assert re.search("FileDescription\0+PicturePlayoff\0", words.decode("utf-16-le", "replace")), "what Windows calls it"
    assert struct.pack("<II", 1 << 16 | 6, 0) in words, "1.6.0 as numbers, too"


@pytest.mark.parametrize("original, problem", [
    (tiny_program(icon_bytes=900), "too big"),
    (tiny_program(icons=3), "as expected"),
    (tiny_program(signed=True), "signed"),
    (b"#!/bin/sh\n" + bytes(200), "Windows program"),
])
def test_a_program_that_does_not_fit_stops_the_build(build, tmp_path, original, problem):
    with pytest.raises(ValueError, match=problem):
        make(build, tmp_path, original)
    assert not (tmp_path / "PicturePlayoff.exe").exists()


def test_the_real_python_program_fits(build, tmp_path):
    """With the Python the installer ships, when it has been downloaded for a build on this computer."""
    import tarfile

    archive = build.CACHE / (f"cpython-{build.PYTHON_VERSION}+{build.PYTHON_RELEASE}-{build.WINDOWS.triple}"
                             "-install_only_stripped.tar.gz")
    if not archive.is_file():
        pytest.skip("no Windows Python in build/cache")
    with tarfile.open(archive) as tar:
        original = tar.extractfile("python/pythonw.exe").read()
    source = tmp_path / "pythonw.exe"
    source.write_bytes(original)
    build.make_windows_program(source, tmp_path / "PicturePlayoff.exe", "1.6.0")
    assert (tmp_path / "PicturePlayoff.exe").stat().st_size == len(original) and not source.exists()
