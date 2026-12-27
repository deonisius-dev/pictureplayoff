"""Sharing (static/js/share.js): the parts that go wrong where nobody sees it.

The browser writes the MP4 files people post by hand (lib/mp4.js), lays out the cards their pictures sit on
(lib/card.js), knows where each network starts a post (lib/networks.js) and hands a file to the game's site
(lib/handoff.js). None of them needs a page, so they run here in Node, where it's installed (GitHub's machines have it).
What the MP4 code wrote is read back by the few lines below, never by the code that wrote it.
"""

from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from pictureplayoff import config

LIB = Path(config.STATIC_DIR) / "js" / "lib"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node isn't installed")


def in_node(folder: Path, module: str, script: str) -> Any:
    """What ``script`` prints as JSON. It sees everything the module exports, as ``lib``."""
    (folder / "lib.mjs").write_text((LIB / module).read_text(encoding="utf-8"), encoding="utf-8")
    (folder / "script.mjs").write_text(f'import * as lib from "./lib.mjs";\nimport * as fs from "node:fs";\n{script}', encoding="utf-8")
    done = subprocess.run(["node", "script.mjs"], cwd=folder, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout) if done.stdout.strip() else None


# ---------------------------------------------------------------- an MP4 file
def boxes(data: bytes, start: int = 0, end: int | None = None) -> list[tuple[str, int, int]]:
    """``(type, start of what's in it, end)`` of each box."""
    found, at, end = [], start, len(data) if end is None else end
    while at < end:
        size, kind = struct.unpack_from(">I4s", data, at)
        assert size >= 8 and at + size <= end, f"a box of {size} bytes at {at}"
        found.append((kind.decode("ascii"), at + 8, at + size))
        at += size
    return found


def inside(data: bytes, where: tuple[int, int], *path: str) -> tuple[int, int] | None:
    for name in path:
        where = next(((start, end) for kind, start, end in boxes(data, *where) if kind == name), None)
        if where is None:
            return None
    return where


def table(data: bytes, where: tuple[int, int] | None, columns: int) -> list[tuple[int, ...]]:
    """The rows of a sample table (after its version and flags)."""
    if where is None:
        return []
    count = struct.unpack_from(">I", data, where[0] + 4)[0]
    return [struct.unpack_from(f">{columns}I", data, where[0] + 8 + 4 * columns * row) for row in range(count)]


def played(data: bytes, trak: tuple[int, int]) -> dict[str, Any]:
    """A track as a player sees it: each sample's bytes, when it shows (on the track's clock) and whether it's a key one."""
    stbl = inside(data, trak, "mdia", "minf", "stbl")
    durations = [value for count, value in table(data, inside(data, stbl, "stts"), 2) for _ in range(count)]
    shifts = [value for count, value in table(data, inside(data, stbl, "ctts"), 2) for _ in range(count)] or [0] * len(durations)
    keys = {row[0] - 1 for row in table(data, inside(data, stbl, "stss"), 1)}
    size_box = inside(data, stbl, "stsz")
    sizes = [struct.unpack_from(">I", data, size_box[0] + 12 + 4 * i)[0] for i in range(struct.unpack_from(">I", data, size_box[0] + 8)[0])]
    chunks = [row[0] for row in table(data, inside(data, stbl, "stco"), 1)]
    groups = table(data, inside(data, stbl, "stsc"), 3)
    skip_box = inside(data, trak, "edts", "elst")
    skip = struct.unpack_from(">i", data, skip_box[0] + 12)[0] if skip_box else 0
    samples, clock = [], 0
    for number, at in enumerate(chunks, 1):
        for _ in range([count for first, count, _ in groups if first <= number][-1]):
            index = len(samples)
            samples.append({"data": data[at : at + sizes[index]], "at": clock + shifts[index] - skip, "key": not keys or index in keys})
            at += sizes[index]
            clock += durations[index]
    assert len(samples) == len(sizes) == len(durations) == len(shifts)
    mdhd = inside(data, trak, "mdia", "mdhd")
    handler = inside(data, trak, "mdia", "hdlr")
    return {"kind": data[handler[0] + 8 : handler[0] + 12].decode(), "clock": struct.unpack_from(">I", data, mdhd[0] + 12)[0],
            "length": clock, "samples": samples, "skip": skip}


def movie(data: bytes) -> list[dict[str, Any]]:
    """The tracks of a plain MP4: its index comes first, and nothing in it is in fragments."""
    assert [kind for kind, _, _ in boxes(data)] == ["ftyp", "moov", "mdat"]
    moov = inside(data, (0, len(data)), "moov")
    assert inside(data, moov, "mvex") is None
    return [played(data, (start, end)) for kind, start, end in boxes(data, *moov) if kind == "trak"]


@needs_node
def test_a_video_is_a_plain_mp4(tmp_path):
    """Two seconds of video whose pictures are encoded out of order, with sound that starts with an encoder's run-up:
    every sample is where the index says, and shows when it should."""
    order = [0, 3, 1, 2, 6, 4, 5]
    in_node(tmp_path, "mp4.js", f"""
      const pts = Array.from({{ length: 9 }}, (_, group) => {json.dumps(order)}.map((n) => (group * 7 + n) * 600)).flat();
      const video = {{ kind: "video", timescale: 18000, width: 1080, height: 1920, samples: pts.map((at, i) => (
        {{ data: Uint8Array.from({{ length: 40 + i }}, () => i), pts: at, duration: 600, key: i % 30 === 0 }})),
        entry: lib.videoEntry({{ width: 1080, height: 1920, avcC: Uint8Array.of(1, 100, 0, 40, 255, 225, 0, 0),
          colors: {{ primaries: "bt709", transfer: "bt709", matrix: "bt709", fullRange: false }} }}) }};
      const audio = {{ kind: "audio", timescale: 48000, skip: 1024, samples: Array.from({{ length: 98 }}, (_, i) => (
        {{ data: Uint8Array.from({{ length: 20 + i }}, () => 200 - i), pts: 0, duration: 1024, key: true }})),
        entry: lib.audioEntry({{ rate: 48000, channels: 2, config: Uint8Array.of(0x11, 0x90) }}) }};
      fs.writeFileSync("made.mp4", Buffer.concat(lib.writeMp4([video, audio]).map((part) => Buffer.from(part))));
    """)
    data = (tmp_path / "made.mp4").read_bytes()
    video, audio = movie(data)
    assert (video["kind"], video["clock"], video["length"]) == ("vide", 18000, 63 * 600)
    assert [sample["data"] for sample in video["samples"]] == [bytes([i]) * (40 + i) for i in range(63)]
    assert [sample["at"] for sample in video["samples"]] == [(group * 7 + n) * 600 for group in range(9) for n in order]
    assert [i for i, sample in enumerate(video["samples"]) if sample["key"]] == [0, 30, 60]
    assert (audio["kind"], audio["clock"], audio["skip"]) == ("soun", 48000, 1024)
    assert [sample["data"] for sample in audio["samples"]] == [bytes([200 - i]) * (20 + i) for i in range(98)]
    assert b"nclx" in data and struct.pack(">HHHB", 1, 1, 1, 0) in data, "its colors are named"


@needs_node
def test_an_encoder_that_misreads_its_colors_isnt_repeated(tmp_path):
    """Safari says "full range" of a video that isn't: a player told so would show it washed out."""
    entry = in_node(tmp_path, "mp4.js", """
      const colors = { primaries: "bt709", transfer: "iec61966-2-1", matrix: "bt709", fullRange: true };
      console.log(JSON.stringify([...lib.videoEntry({ width: 2, height: 2, avcC: Uint8Array.of(1, 66, 0, 40), colors })]));
    """)
    assert b"avcC" in bytes(entry) and b"nclx" not in bytes(entry)


def box(kind: bytes, *parts: bytes) -> bytes:
    body = b"".join(parts)
    return struct.pack(">I4s", len(body) + 8, kind) + body


def recording() -> bytes:
    """An MP4 as a browser records it: an index without samples, then two fragments, each with its own."""
    def u32(*values: int) -> bytes:
        return struct.pack(f">{len(values)}I", *values)

    def trak(number: int, handler: bytes, clock: int, entry: bytes) -> bytes:
        empty = [box(name, u32(0, 0)) for name in (b"stts", b"stsc", b"stco")] + [box(b"stsz", u32(0, 0, 0))]
        return box(b"trak", box(b"tkhd", u32(3, 0, 0, number, 0, 0), bytes(60)), box(b"mdia", box(b"mdhd", u32(0, 0, 0, clock, 0, 0)),
            box(b"hdlr", u32(0, 0), handler, bytes(13)), box(b"minf", box(b"stbl", box(b"stsd", u32(0, 1), entry), *empty))))

    avc1 = box(b"avc1", bytes(24), struct.pack(">HH", 1080, 1350), bytes(50), box(b"avcC", bytes([1, 77, 0, 40, 255, 224, 0])))
    mp4a = box(b"mp4a", bytes(28), box(b"esds", bytes(8)))
    moov = box(b"moov", box(b"mvhd", bytes(100)), trak(1, b"vide", 30000, avc1), trak(2, b"soun", 48000, mp4a),
        box(b"mvex", box(b"trex", u32(0, 1, 1, 1000, 0, 0x10000)), box(b"trex", u32(0, 2, 1, 1024, 5, 0))))
    out = box(b"ftyp", b"isom", u32(0)) + moov
    for part in range(2):
        video = [bytes([part * 3 + i]) * (10 + i) for i in range(3)]
        audio = [bytes([100 + part * 4 + i]) * 5 for i in range(4)]
        # The pictures: sizes in the run, the first one's flags (a key picture) apart. The sound: everything as usual.
        def moof(at: int, video=video, audio=audio, part=part) -> bytes:
            first = u32(0x205, 3, at, 0x2000000) + u32(*(len(v) for v in video))
            second = u32(0x1, 4, at + sum(len(v) for v in video))
            return box(b"moof", box(b"mfhd", u32(0, part + 1)),
                box(b"traf", box(b"tfhd", u32(0x20000, 1)), box(b"tfdt", u32(0, part * 3000)), box(b"trun", first)),
                box(b"traf", box(b"tfhd", u32(0x20000, 2)), box(b"tfdt", u32(0, part * 4096)), box(b"trun", second)))
        out += moof(len(moof(0)) + 8) + box(b"mdat", *video, *audio)
    return out


@needs_node
def test_a_browsers_recording_becomes_a_plain_mp4(tmp_path):
    """Chrome records in fragments, which some apps refuse or show as 0 seconds long: the same samples, written plainly."""
    (tmp_path / "recorded.mp4").write_bytes(recording())
    read = in_node(tmp_path, "mp4.js", """
      const { video, audio } = lib.readMp4(fs.readFileSync("recorded.mp4"));
      fs.writeFileSync("plain.mp4", Buffer.concat(lib.writeMp4([video, audio]).map((part) => Buffer.from(part))));
      console.log(JSON.stringify([video.codec, video.width, video.height, lib.readMp4(fs.readFileSync("plain.mp4")).video.samples.length]));
    """)
    assert read == ["avc1.4d0028", 1080, 1350, 6]
    video, audio = movie((tmp_path / "plain.mp4").read_bytes())
    assert [sample["data"] for sample in video["samples"]] == [bytes([p * 3 + i]) * (10 + i) for p in range(2) for i in range(3)]
    assert [sample["at"] for sample in video["samples"]] == [0, 1000, 2000, 3000, 4000, 5000]
    assert [sample["key"] for sample in video["samples"]] == [True, False, False] * 2
    assert [sample["data"] for sample in audio["samples"]] == [bytes([100 + p * 4 + i]) * 5 for p in range(2) for i in range(4)]


# ------------------------------------------------------------------- the card
LONG = "Finally a vacation and Boris left his passport at home and only remembered it at an altitude of ten thousand meters"


@needs_node
def test_the_picture_is_the_point_of_every_card(tmp_path):
    """Whatever the shape, the picture has the card's whole width and nothing lies over it; the words keep out of where
    the apps put their own; and the picture alone is the picture alone."""
    cards = in_node(tmp_path, "card.js", f"""
      const measure = (text, size, font) => text.length * size * (font === "display" ? 0.45 : 0.55);
      const cards = [];
      for (const shape of lib.SHAPES) for (const ratio of [4 / 3, 16 / 9, 3 / 4]) for (const title of ["", "Mike turns 40", {json.dumps(LONG)}])
        for (const signed of [true, false]) for (const video of [true, false]) {{
          const words = signed ? title : "";
          cards.push({{ shape, ratio, words, signed, video, layout: lib.cardLayout({{ shape, ratio, title: words, signed, video, made: "Made in the party game", measure }}) }});
        }}
      console.log(JSON.stringify(cards));
    """)
    assert len(cards) == 108
    for card in cards:
        layout, frame = card["layout"], card["layout"]["frame"]
        what = {key: value for key, value in card.items() if key != "layout"}
        assert layout["width"] % 2 == 0 and layout["height"] % 2 == 0, f"a video's sides are even: {what}"
        assert abs(frame["width"] / frame["height"] - card["ratio"]) < 0.01, f"the picture keeps its shape: {what}"
        if card["ratio"] > 1:
            assert (frame["x"], frame["width"]) == (0, layout["width"]), f"as wide as the card: {what}"
        title, sign = layout["title"], layout["sign"]
        assert bool(title) == bool(card["words"]) and bool(sign) == card["signed"], what
        if card["shape"] == "wide":
            assert layout["height"] - frame["height"] <= layout["width"] * 0.081, f"a slim strip: {what}"
            assert (layout["height"] == frame["height"]) == (not card["signed"]), f"nothing added: {what}"
            assert card["video"] is False or layout["width"] <= 1440
            continue
        safe = (250, 1920 - 384) if card["shape"] == "tall" else (0, 1350)
        if title:
            size, bottom = title["size"], title["y"] + len(title["lines"]) * title["size"] * 1.02
            assert title["kicker"]["y"] >= safe[0] - 1 and bottom <= frame["y"], f"the topic is above it: {what}"
            assert size >= 44 and all(len(line) * size * 0.45 <= layout["width"] - 128 + 1 for line in title["lines"]), what
            assert not title["cut"], f"even a long topic is there whole: {what}"
        if sign:
            assert sign["y"] >= frame["y"] + frame["height"] and sign["y"] + sign["height"] <= safe[1] + 1, f"and the line below: {what}"


@needs_node
def test_a_topic_never_leaves_one_word_alone(tmp_path):
    fitted = in_node(tmp_path, "card.js", """
      const measure = (text, size) => text.length * size * 0.45;
      const fit = (text, most = 3) => lib.fitTitle(text, { width: 950, height: 300, size: 96, most, measure });
      console.log(JSON.stringify([fit("Assembling the wardrobe"), fit("周末终于来了却下起了大雨，我们只好待在家里画画"), fit("word ".repeat(80)), fit("   ")]));
    """)
    two, chinese, endless, nothing = fitted
    assert two["lines"] == ["Assembling", "the wardrobe"]
    assert len(chinese["lines"]) == 2 and abs(len(chinese["lines"][0]) - len(chinese["lines"][1])) <= 2
    assert "".join(chinese["lines"]) == "周末终于来了却下起了大雨，我们只好待在家里画画" and chinese["lines"][1][0] != "，"
    assert endless["cut"] and endless["lines"][-1].endswith("…") and len(endless["lines"]) == 3
    assert nothing is None


def test_the_site_is_named_in_one_place():
    """A fork with a site of its own changes SITE: no text on the card or under a post has the address in it, nor has the
    page that opens a phone's share sheet."""
    source = (LIB / "card.js").read_text(encoding="utf-8")
    assert re.search(r'export const SITE = "PicturePlayoff\.com";', source)
    for file in (Path(config.STATIC_DIR) / "js" / "share.js", LIB / "networks.js", LIB / "handoff.js"):
        code = re.sub(r"^\s*//.*$", "", file.read_text(encoding="utf-8"), flags=re.M)
        assert "pictureplayoff.com" not in code.lower(), file.name


def test_the_text_under_a_post_has_no_hashtags():
    """It's in the poster's own voice, in every language: whoever wants hashtags types them."""
    share = (Path(config.STATIC_DIR) / "js" / "share.js").read_text(encoding="utf-8")
    texts = re.findall(r'(?<![\w.$])t\("((?:[^"\\]|\\.)*)"', share)
    assert any("free party game" in text for text in texts), "the texts are found"
    for path in sorted((Path(config.STATIC_DIR) / "locales").glob("*.json")):
        texts += json.loads(path.read_text(encoding="utf-8"))["Sharing"].values()
    assert not [text for text in texts if re.search(r"#\w", text)]


def test_nobody_is_asked_to_make_a_video_they_already_have():
    """A picture with music plays in the game, so to people it's a video already. "Make the video" (1.0.0) made them wonder
    what they had missed: it gets ready by itself."""
    share = (Path(config.STATIC_DIR) / "js" / "share.js").read_text(encoding="utf-8")
    texts = re.findall(r'(?<![\w.$])tm?\("((?:[^"\\]|\\.)*)"', share)
    assert len(texts) > 60 and not [text for text in texts if re.search(r"\b(make|making|create)\b", text, re.I) and "Make sure" not in text]


# --------------------------------------------------------------- the networks
HOSTS = {"facebook": "www.facebook.com", "instagram": "www.instagram.com", "tiktok": "www.tiktok.com", "x": "x.com",
         "whatsapp": "wa.me", "telegram": "t.me", "threads": "www.threads.com", "reddit": "www.reddit.com"}
POST = "Our topic: “Cats & dogs, 50% off?”.\nThis one won the vote.\n\nMade in a free party game: https://example.com"


@needs_node
def test_each_network_opens_its_own_page_for_a_new_post(tmp_path):
    """A button opens the network's own site over https, never another page that passes people on. The text arrives
    there as it was typed, or the steps offer it to copy."""
    networks = in_node(tmp_path, "networks.js", f"""
      const post = {{ text: {json.dumps(POST)}, link: "https://example.com", topic: "Cats & dogs" }};
      console.log(JSON.stringify(lib.NETWORKS.map((network) => (
        {{ ...network, full: network.start(post), empty: network.start({{ text: "", link: "", topic: "" }}) }}))));
    """)
    assert {network["id"]: urlsplit(network["full"]["url"]).hostname for network in networks} == HOSTS
    for network in networks:
        for start in (network["full"], network["empty"]):
            assert urlsplit(start["url"]).scheme == "https" and "undefined" not in start["url"], network["id"]
        assert network["empty"]["text"] is False, f"{network['id']}: there's no text in it"
        query = parse_qs(urlsplit(network["full"]["url"]).query)
        if network["id"] == "telegram":  # its address goes above the text, which doesn't say it a second time
            assert query["url"] == ["https://example.com"] and query["text"] == ["\n".join(POST.split("\n")[:2])]
        elif network["full"]["text"]:
            assert query["text"] == [POST], network["id"]
        else:
            assert "text" not in query, network["id"]
        assert re.fullmatch(r"[Mm][\w\s.,-]+", network["mark"]) and network["name"], "a logo is a plain shape"


@needs_node
def test_each_network_says_what_to_click_there(tmp_path):
    """Its page isn't ours, and someone may never have posted a picture from a computer: they're told what to click, by
    the network's name and in the language they play in."""
    said = in_node(tmp_path, "networks.js", """
      const tm = (text) => text;
      console.log(JSON.stringify(lib.NETWORKS.map((network) => [network.name, ...[false, true].map((video) => network.there(tm, { video, symbol: "" })), network.after?.(tm) || ""])));
    """)
    assert len(said) == len(HOSTS)
    for name, picture, video, after in said:
        assert name in picture and name in video and re.search(r"\bclick\b", picture), name
        for path in sorted((Path(config.STATIC_DIR) / "locales").glob("*.json")):
            words = json.loads(path.read_text(encoding="utf-8"))["Sharing"]
            assert all(name in words[text] for text in (picture, video)), f"{name} in {path.stem}"
            assert not after or words[after] != after, f"{name} in {path.stem}"


@needs_node
def test_tiktok_opens_where_the_file_fits(tmp_path):
    """Its page for videos takes no pictures, and the one for pictures no videos."""
    pages = in_node(tmp_path, "networks.js", """
      const { start } = lib.networkOf("tiktok");
      console.log(JSON.stringify([false, true].map((video) => start({ text: "", link: "", topic: "", video }).url)));
    """)
    assert [parse_qs(urlsplit(page).query) for page in pages] == [{"tab": ["photo"]}, {}]


@needs_node
def test_a_text_is_weighed_as_x_counts_it(tmp_path):
    assert in_node(tmp_path, "networks.js", """
      console.log(JSON.stringify(["Mike turns 40", "“Так вышло”…", "周末下雨", "🎂", "see https://example.com/a/very/long/address?with=more now"].map(lib.weigh)));
    """) == [13, 13, 8, 2, 4 + 23 + 4]


# ---------------------------------------------------------- the site's page
@needs_node
def test_a_file_only_goes_to_the_page_it_was_meant_for(tmp_path):
    """The page on the game's site gets the file once it says it's there, addressed to that site alone; another window, or
    that tab once it shows another site, gets nothing. And a page that never opens is noticed."""
    said = in_node(tmp_path, "handoff.js", """
      const page = { got: [], postMessage(data, origin) { this.got.push([data.pictureplayoff, data.file, data.lang, origin]); } };
      const listeners = new Set();
      let blocked = false;
      globalThis.window = { open: (url, target) => (blocked ? null : Object.assign(page, { url, target })),
        addEventListener: (_, listen) => listeners.add(listen), removeEventListener: (_, listen) => listeners.delete(listen) };
      const timers = [];
      globalThis.setTimeout = (run) => timers.push(run);
      globalThis.clearTimeout = () => {};
      const tell = (source, origin, data) => { for (const listen of [...listeners]) listen({ source, origin, data }); };
      const heard = [];
      const stop = lib.handOff("https://www.example.com/share/", { file: "the file", text: "", lang: "ru" }, (word) => heard.push(word));
      tell({}, "https://www.example.com", { pictureplayoff: "ready" });
      tell(page, "https://elsewhere.example", { pictureplayoff: "ready" });
      tell(page, "https://www.example.com", "ready");
      tell(page, "https://www.example.com", null);
      const early = page.got.length;
      timers[0]();
      tell(page, "https://www.example.com", { pictureplayoff: "ready" });
      tell(page, "https://www.example.com", { pictureplayoff: "shared" });
      stop();
      tell(page, "https://www.example.com", { pictureplayoff: "ready" });
      blocked = true;
      console.log(JSON.stringify({ url: page.url, target: page.target, early, got: page.got, heard, left: listeners.size,
        blocked: lib.handOff("https://www.example.com/share/", { file: "the file" }, () => {}) }));
    """)
    assert (said["url"], said["target"]) == ("https://www.example.com/share/", "_blank")
    assert said["early"] == 0 and said["got"] == [["share", "the file", "ru", "https://www.example.com"]]
    assert said["heard"] == ["silent", "ready", "shared"], "slow to open is still open"
    assert said["left"] == 0 and said["blocked"] is None
