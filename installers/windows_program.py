"""PicturePlayoff.exe for Windows: the bundled Python's own program, under the game's name and icon.

Windows names a program where it asks about it or lists it: the firewall's question on the first start, Task Manager,
the taskbar. Run by ``pythonw.exe``, the game would be called Python in all of them. So the build makes a copy of
``pythonw.exe`` that differs only in its resources, the icon and the version information. They're replaced inside the
space they already take: the code, the manifest and the layout of the file stay byte for byte the same, so it runs
exactly like ``pythonw.exe``. (It can't be done with Windows' own functions, because the installer builds on any computer.)
"""

from __future__ import annotations

import io
import struct
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RT_ICON, RT_GROUP_ICON, RT_VERSION = 3, 14, 16
ICON_SIZES = (256, 64, 48, 32, 24, 16)  # the first as PNG, which keeps it small


@dataclass
class Resource:
    """One leaf of the resource tree: where its entry is in the file, and the data it points at."""

    kind: int
    name: int
    entry: int  # file offset of its RVA and size
    rva: int
    size: int


class Program:
    """A 64-bit Windows program's bytes, with its resources found."""

    def __init__(self, data: bytes):
        self.data = bytearray(data)
        pe = self._read("<I", 0x3C)[0]
        if self.data[:2] != b"MZ" or self.data[pe:pe + 4] != b"PE\0\0":
            raise ValueError("this isn't a Windows program")
        sections, optional_size = self._read("<H", pe + 6)[0], self._read("<H", pe + 20)[0]
        optional = pe + 24
        if self._read("<H", optional)[0] != 0x20B:
            raise ValueError("this isn't a 64-bit program")
        if self._read("<II", optional + 112 + 4 * 8)[1]:
            raise ValueError("this program is signed: changing it would break its signature")
        self.root_rva = self._read("<II", optional + 112 + 2 * 8)[0]
        for index in range(sections):
            header = optional + optional_size + 40 * index
            virtual_size, rva, raw_size, raw = self._read("<IIII", header + 8)
            if rva <= self.root_rva < rva + max(virtual_size, raw_size):
                self.rva, self.raw, self.length = rva, raw, min(virtual_size, raw_size)
                break
        else:
            raise ValueError("this program has no resources")
        self.resources: list[Resource] = []
        self._walk(0, [])

    def _read(self, layout: str, offset: int) -> tuple[Any, ...]:
        return struct.unpack_from(layout, self.data, offset)

    def _walk(self, folder: int, path: list[int]) -> None:
        base = self.offset(self.root_rva)
        named, numbered = self._read("<HH", base + folder + 12)
        for index in range(named + numbered):
            name, target = self._read("<II", base + folder + 16 + 8 * index)
            if target & 0x80000000:
                self._walk(target & 0x7FFFFFFF, [*path, name])
            else:
                rva, size = self._read("<II", base + target)
                self.resources.append(Resource(path[0], path[1], base + target, rva, size))

    def offset(self, rva: int) -> int:
        """Where an address inside the resources is in the file."""
        if not self.rva <= rva <= self.rva + self.length:
            raise ValueError("a resource lies outside its section")
        return self.raw + rva - self.rva

    def of(self, kind: int) -> list[Resource]:
        return [resource for resource in self.resources if resource.kind == kind]

    def content(self, resource: Resource) -> bytes:
        start = self.offset(resource.rva)
        return bytes(self.data[start:start + resource.size])

    def put(self, resource: Resource, rva: int, content: bytes) -> None:
        """Write a resource's new content at ``rva`` and point its entry there."""
        start = self.offset(rva)
        self.offset(rva + len(content))  # it must end inside the section too
        self.data[start:start + len(content)] = content
        struct.pack_into("<II", self.data, resource.entry, rva, len(content))
        resource.rva, resource.size = rva, len(content)


# -------------------------------------------------------------- icon, version
def icon_image(image: Any, size: int) -> bytes:
    """One picture of a Windows icon: PNG at 256 pixels, a plain bitmap below (every part of Windows reads those)."""
    if size >= 256:
        out = io.BytesIO()
        image.save(out, "PNG", optimize=True)
        return out.getvalue()
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    pixels = image.tobytes("raw", "BGRA", 0, -1)  # from the bottom row up
    alpha = image.getchannel("A")
    mask = bytearray()
    for y in range(size - 1, -1, -1):
        row = 0
        for x in range(size):
            row = (row << 1) | (alpha.getpixel((x, y)) == 0)
        width = (size + 31) // 32 * 32
        mask += (row << (width - size)).to_bytes(width // 8, "big")
    return header + pixels + bytes(mask)


def _aligned(data: bytes, to: int = 4) -> bytes:
    return data + b"\0" * (-len(data) % to)


def _node(key: str, value: bytes = b"", length: int = 0, text: bool = True, inside: tuple[bytes, ...] = ()) -> bytes:
    """A node of the version information: its size, its value's length, its key, its value and the nodes in it."""
    out = _aligned(struct.pack("<HHH", 0, length, int(text)) + (key + "\0").encode("utf-16-le")) + value
    for child in inside:
        out = _aligned(out) + child
    return struct.pack("<H", len(out)) + out[2:]


def version_info(version: str, words: dict[str, str]) -> bytes:
    major, minor, patch = (int(part) for part in version.split("."))
    numbers = (major << 16 | minor, patch << 16)
    fixed = struct.pack("<13I", 0xFEEF04BD, 0x10000, *numbers, *numbers, 0x3F, 0, 0x40004, 1, 0, 0, 0)
    strings = tuple(
        _node(key, (value + "\0").encode("utf-16-le"), len(value) + 1) for key, value in words.items()
    )
    return _node("VS_VERSION_INFO", fixed, len(fixed), text=False, inside=(
        _node("StringFileInfo", inside=(_node("000004b0", inside=strings),)),  # no language in particular, Unicode
        _node("VarFileInfo", inside=(_node("Translation", struct.pack("<HH", 0, 1200), 4, text=False),)),
    ))


# ------------------------------------------------------------------- the copy
def make_program(source: Path, destination: Path, picture: Callable[[int], Any], version: str, words: dict[str, str]) -> None:
    """Copy the program ``source`` with the icon ``picture(size)`` draws and the given version information."""
    original = source.read_bytes()
    program = Program(original)
    icons, groups, versions = program.of(RT_ICON), program.of(RT_GROUP_ICON), program.of(RT_VERSION)
    if len(icons) < len(ICON_SIZES) or len(groups) != 1 or len(versions) != 1:
        raise ValueError("the program's icon or version information isn't as expected")
    start, end = min(icon.rva for icon in icons), max(icon.rva + icon.size for icon in icons)
    if any(start <= other.rva < end for other in program.resources if other.kind != RT_ICON):
        raise ValueError("the program's icon pictures aren't in one piece")

    # The new pictures take the place of the old ones, one after another.
    where = program.offset(start)
    program.data[where:where + end - start] = bytes(end - start)
    directory = struct.pack("<HHH", 0, 1, len(ICON_SIZES))
    at = start
    for icon, size in zip(icons, ICON_SIZES, strict=False):
        content = icon_image(picture(size), size)
        if at + len(content) > end:
            raise ValueError("the icon is too big for the program")
        program.put(icon, at, content)
        directory += struct.pack("<BBBBHHIH", size % 256, size % 256, 0, 0, 1, 32, len(content), icon.name)
        at += len(_aligned(content, 8))
    for spare in icons[len(ICON_SIZES):]:  # nothing uses them any more; they show the smallest picture
        struct.pack_into("<II", program.data, spare.entry, icons[len(ICON_SIZES) - 1].rva, icons[len(ICON_SIZES) - 1].size)

    if len(directory) > groups[0].size:
        raise ValueError("the icon has too many pictures for the program")
    program.put(groups[0], groups[0].rva, directory)
    info = version_info(version, words)
    if len(info) <= versions[0].size:
        program.put(versions[0], versions[0].rva, info)
    elif at + len(info) <= end:  # next to the pictures
        program.put(versions[0], at, info)
    else:
        raise ValueError("the version information is too long for the program")

    changed = bytes(program.data)
    if len(changed) != len(original) or changed[:program.raw] != original[:program.raw]:
        raise ValueError("something other than the resources changed")
    destination.write_bytes(changed)
