// MP4 files, read and written by hand: only what sharing a video needs (lib/film.js). One H.264 picture track and one
// AAC sound track, written the plain way every phone, chat and social network takes: the index first, then the samples,
// half a second of each at a time. (A browser's recorder writes MP4s in fragments, which some apps show as 0 seconds
// long or refuse: read here and written again, they're plain.)
//
// A track, as read and as written: { kind: "video" or "audio", timescale (its clock's ticks a second), entry (its
// sample entry box, whole: how its samples are encoded), samples, skip }. A sample is { data, pts, duration, key }, in
// the order they're decoded; pts is when it shows, in ticks. `skip`: how many ticks of its start aren't meant to be seen
// or heard (an encoder's run-up). A read video track also has `width`, `height`, `codec` and `description`, what a
// decoder asks for.

const MOVIE_CLOCK = 1000; // the file's own clock: milliseconds
const CHUNK_SECONDS = 0.5;

// ----------------------------------------------------------------- writing
function concat(parts) {
  const out = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0));
  let at = 0;
  for (const part of parts) {
    out.set(part, at);
    at += part.length;
  }
  return out;
}

const u8 = (...values) => Uint8Array.from(values);
const u16 = (...values) => Uint8Array.from(values.flatMap((value) => [(value >>> 8) & 255, value & 255]));
const u32 = (...values) => Uint8Array.from(values.flatMap((value) => [(value >>> 24) & 255, (value >>> 16) & 255, (value >>> 8) & 255, value & 255]));
const ascii = (text) => Uint8Array.from([...text].map((char) => char.charCodeAt(0)));

export function box(type, ...parts) {
  const body = concat(parts);
  return concat([u32(body.length + 8), ascii(type), body]);
}

const full = (type, version, flags, ...parts) => box(type, u32(((version << 24) | flags) >>> 0), ...parts);
const MATRIX = u32(0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000);

// How H.264 pictures are encoded: `avcC` as the encoder gives it (its decoder description), and the colors it used
// (`colors`: a VideoColorSpace), so a player doesn't have to guess them. Colors in "full range" are left out: Safari says
// that of the canvas its pictures came from, not of its video, which is the usual kind (measured 2026-12-24), and a
// player that believed it would show everything washed out. The video's own description says it right.
export function videoEntry({ width, height, avcC, colors = null }) {
  const numbers = colors && !colors.fullRange ? [
    { bt709: 1, bt470bg: 5, smpte170m: 6, bt2020: 9, smpte432: 12 }[colors.primaries],
    { bt709: 1, smpte170m: 6, "iec61966-2-1": 13 }[colors.transfer],
    { bt709: 1, bt470bg: 5, smpte170m: 6, "bt2020-ncl": 9 }[colors.matrix],
  ] : [];
  const known = numbers.length === 3 && numbers.every(Boolean);
  return box("avc1", new Uint8Array(6), u16(1), new Uint8Array(16), u16(width, height), u32(0x480000, 0x480000, 0), u16(1), new Uint8Array(32), u16(24, 0xffff),
    box("avcC", avcC), ...(known ? [box("colr", ascii("nclx"), u16(...numbers), u8(0))] : []));
}

// How AAC sound is encoded: `config` is the encoder's description (an AudioSpecificConfig).
export function audioEntry({ rate, channels, config, bitrate = 0 }) {
  const descriptor = (tag, ...parts) => {
    const body = concat(parts);
    return concat([u8(tag, 0x80, 0x80, 0x80, body.length), body]);
  };
  const esds = descriptor(3, u16(0), u8(0),
    descriptor(4, u8(0x40, 0x15, 0, 0, 0), u32(bitrate, bitrate), descriptor(5, new Uint8Array(config))),
    descriptor(6, u8(2)));
  return box("mp4a", new Uint8Array(6), u16(1), new Uint8Array(8), u16(channels, 16, 0, 0), u32(rate * 65536), full("esds", 0, 0, esds));
}

// An encoder describes its AAC in an AudioSpecificConfig, two bytes or a few more. In an MP4 (and from Safari's encoder) it
// comes in the descriptors around it: it's the one tagged 5 in there.
export function soundDescription(bytes) {
  if (bytes[0] !== 3) return bytes;
  for (let at = 1; at < bytes.length - 2; at += 1) {
    if (bytes[at] !== 5) continue;
    let from = at + 1;
    while (bytes[from] === 0x80) from += 1;
    if (from + 1 + bytes[from] <= bytes.length && bytes[from] >= 2) return bytes.slice(from + 1, from + 1 + bytes[from]);
  }
  return null;
}

// A read sound track that plays for `seconds`, with silence after its own end. Its own samples stay as they are: a silent
// one of AAC is only its channels with nothing in them, the same at every rate. Another kind of sound, or of AAC, stays as
// long as it was.
const SILENT = { 1: [0x01, 0x18, 0x20, 0x07], 2: [0x21, 0x10, 0x04, 0x60, 0x8c, 0x1c] };

export function lengthenSound(track, seconds) {
  if (!track) return track;
  const { entry, samples, timescale, skip = 0 } = track;
  const esds = entry.findIndex((_, at) => entry[at] === 0x65 && entry[at + 1] === 0x73 && entry[at + 2] === 0x64 && entry[at + 3] === 0x73);
  const config = esds > 0 ? soundDescription(entry.slice(esds + 8)) : null;
  const silent = config?.length >= 2 && config[0] >> 3 === 2 ? SILENT[(config[1] >> 3) & 15] : null; // plain AAC, mono or stereo
  const { duration } = samples[0];
  const missing = seconds * timescale - (samples.reduce((sum, sample) => sum + sample.duration, 0) - skip);
  if (!silent || !duration || missing <= 0) return track;
  const more = Array.from({ length: Math.ceil(missing / duration) }, () => ({ data: Uint8Array.from(silent), pts: 0, duration, key: true }));
  return { ...track, samples: [...samples, ...more] };
}

// [value, value, ...] as runs: [[count, value], ...]
function runs(values) {
  const out = [];
  for (const value of values) {
    const last = out[out.length - 1];
    if (last && last[1] === value) last[0] += 1;
    else out.push([1, value]);
  }
  return out;
}

const table = (rows) => concat([u32(rows.length), ...rows.map((row) => u32(...row))]);

// When each sample is decoded: one after another. A picture that shows before one decoded earlier would have to show
// before it's decoded, so every picture shows `delay` ticks later than its pts, and the track starts there (`skip`).
function timing(track) {
  const length = track.samples.reduce((sum, sample) => sum + sample.duration, 0);
  if (track.kind === "audio") return { length, offsets: [], skip: track.skip || 0 };
  const first = Math.min(...track.samples.map((sample) => sample.pts));
  let clock = 0;
  const offsets = track.samples.map((sample) => {
    const offset = sample.pts - first - clock;
    clock += sample.duration;
    return offset;
  });
  const delay = Math.max(0, -Math.min(...offsets));
  return { length, offsets: offsets.map((offset) => offset + delay), skip: delay };
}

// How long a track plays, on the file's own clock.
const milliseconds = (track) => Math.round(((timing(track).length - (track.kind === "audio" ? track.skip || 0 : 0)) / track.timescale) * MOVIE_CLOCK);

function trackBox(track, id, chunks) {
  const { samples, timescale } = track;
  const { length, offsets, skip } = timing(track);
  const video = track.kind === "video";
  const shown = milliseconds(track);
  const stbl = [
    full("stsd", 0, 0, u32(1), track.entry),
    full("stts", 0, 0, table(runs(samples.map((sample) => sample.duration)))),
    ...(offsets.some((offset) => offset) ? [full("ctts", 0, 0, table(runs(offsets)))] : []),
    ...(video && samples.some((sample) => !sample.key)
      ? [full("stss", 0, 0, table(samples.flatMap((sample, index) => (sample.key ? [[index + 1]] : []))))] : []),
    full("stsc", 0, 0, table(chunks.map((chunk, index) => [index + 1, chunk.count, 1]).filter((row, index, rows) => !index || rows[index - 1][1] !== row[1]))),
    full("stsz", 0, 0, u32(0), table(samples.map((sample) => [sample.data.length]))),
    full("stco", 0, 0, table(chunks.map((chunk) => [chunk.offset]))),
  ];
  return box("trak",
    full("tkhd", 0, 3, u32(0, 0, id, 0, shown, 0, 0), u16(0, 0, video ? 0 : 0x100, 0), MATRIX, u32((track.width || 0) * 65536, (track.height || 0) * 65536)),
    ...(skip ? [box("edts", full("elst", 0, 0, u32(1, shown, skip, 0x10000)))] : []),
    box("mdia",
      full("mdhd", 0, 0, u32(0, 0, timescale, length), u16(0x55c4, 0)),
      full("hdlr", 0, 0, u32(0), ascii(video ? "vide" : "soun"), new Uint8Array(12), ascii(video ? "Video" : "Sound"), u8(0)),
      box("minf", video ? full("vmhd", 0, 1, new Uint8Array(8)) : full("smhd", 0, 0, new Uint8Array(4)),
        box("dinf", full("dref", 0, 0, u32(1), full("url ", 0, 1))),
        box("stbl", ...stbl))));
}

// An MP4 of these tracks (the pictures first), as the parts of a Blob.
export function writeMp4(tracks) {
  const plans = tracks.filter((track) => track?.samples.length).map((track) => {
    const chunks = [];
    let clock = 0;
    track.samples.forEach((sample, index) => {
      const slot = Math.floor(clock / track.timescale / CHUNK_SECONDS);
      if (!chunks.length || chunks[chunks.length - 1].slot !== slot) chunks.push({ slot, first: index, count: 0, offset: 0 });
      chunks[chunks.length - 1].count += 1;
      clock += sample.duration;
    });
    return { track, chunks };
  });
  const order = plans.flatMap((plan) => plan.chunks.map((chunk) => ({ plan, chunk }))).sort((a, b) => a.chunk.slot - b.chunk.slot);
  const head = box("ftyp", ascii("isom"), u32(512), ascii("isomiso2avc1mp41"));
  const index = () => box("moov",
    full("mvhd", 0, 0, u32(0, 0, MOVIE_CLOCK, Math.max(...plans.map(({ track }) => milliseconds(track))), 0x10000),
      u16(0x100, 0), u32(0, 0), MATRIX, new Uint8Array(24), u32(plans.length + 1)),
    ...plans.map((plan, i) => trackBox(plan.track, i + 1, plan.chunks)));
  // The index says where each chunk is, and it comes first: its length doesn't depend on where they are.
  let at = head.length + index().length + 8;
  const data = [];
  for (const { plan, chunk } of order) {
    chunk.offset = at;
    for (const sample of plan.track.samples.slice(chunk.first, chunk.first + chunk.count)) {
      data.push(sample.data);
      at += sample.data.length;
    }
  }
  const moov = index();
  return [head, moov, concat([u32(at - head.length - moov.length), ascii("mdat")]), ...data];
}

// ----------------------------------------------------------------- reading
// The boxes in bytes[from, to): { type, from, to } (what's in each one, without its header).
function boxesIn(view, from, to) {
  const found = [];
  let at = from;
  while (at + 8 <= to) {
    let size = view.getUint32(at);
    let header = 8;
    if (size === 1 && at + 16 <= to) {
      size = view.getUint32(at + 8) * 4294967296 + view.getUint32(at + 12);
      header = 16;
    } else if (size === 0) {
      size = to - at;
    }
    if (size < header || at + size > to) break;
    const type = String.fromCharCode(view.getUint8(at + 4), view.getUint8(at + 5), view.getUint8(at + 6), view.getUint8(at + 7));
    found.push({ type, start: at, from: at + header, to: at + size });
    at += size;
  }
  return found;
}

const hex = (value) => value.toString(16).padStart(2, "0");

// The tracks of an MP4, written plainly or in fragments: { video, audio } (null where it has none that can be read).
export function readMp4(buffer) {
  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const inside = (parent, ...path) => path.reduce((here, type) => here && boxesIn(view, here.from, here.to).find((item) => item.type === type), parent);
  const file = { from: 0, to: bytes.length };
  const moov = inside(file, "moov");
  if (!moov) throw new Error("Not an MP4 file.");
  const defaults = new Map(); // a track's samples in fragments: how long, how large, which flags, unless one says otherwise
  for (const trex of inside(moov, "mvex") ? boxesIn(view, inside(moov, "mvex").from, inside(moov, "mvex").to).filter((item) => item.type === "trex") : []) {
    defaults.set(view.getUint32(trex.from + 4), { duration: view.getUint32(trex.from + 12), size: view.getUint32(trex.from + 16), flags: view.getUint32(trex.from + 20) });
  }
  const tracks = [];
  for (const trak of boxesIn(view, moov.from, moov.to).filter((item) => item.type === "trak")) {
    const track = readTrack(bytes, view, inside, trak);
    if (track) tracks.push(track);
  }
  for (const moof of boxesIn(view, 0, bytes.length).filter((item) => item.type === "moof")) {
    for (const traf of boxesIn(view, moof.from, moof.to).filter((item) => item.type === "traf")) {
      readFragment(bytes, view, moof, traf, tracks, defaults);
    }
  }
  const pick = (kind) => tracks.find((track) => track.kind === kind && track.samples.length) || null;
  return { video: pick("video"), audio: pick("audio") };
}

function readTrack(bytes, view, inside, trak) {
  const mdia = inside(trak, "mdia");
  const stbl = inside(mdia, "minf", "stbl");
  const stsd = inside(stbl, "stsd");
  if (!stsd) return null;
  const handler = inside(mdia, "hdlr");
  const kind = { vide: "video", soun: "audio" }[String.fromCharCode(...bytes.subarray(handler.from + 8, handler.from + 12))];
  const [entry] = boxesIn(view, stsd.from + 8, stsd.to);
  if (!kind || !entry) return null;
  const long = (item) => view.getUint8(item.from) === 1; // version 1 boxes have 64-bit times
  const mdhd = inside(mdia, "mdhd");
  const tkhd = inside(trak, "tkhd");
  const track = {
    kind, id: view.getUint32(tkhd.from + (long(tkhd) ? 20 : 12)), timescale: view.getUint32(mdhd.from + (long(mdhd) ? 20 : 12)),
    entry: bytes.slice(entry.start, entry.to), samples: [], skip: 0, end: 0,
  };
  if (kind === "video") {
    const avcC = ["avc1", "avc3"].includes(entry.type) ? boxesIn(view, entry.from + 78, entry.to).find((item) => item.type === "avcC") : null;
    if (!avcC) return null; // another way to encode pictures: not for here
    track.description = bytes.slice(avcC.from, avcC.to);
    track.codec = `${entry.type}.${hex(track.description[1])}${hex(track.description[2])}${hex(track.description[3])}`;
    track.width = view.getUint16(entry.from + 24);
    track.height = view.getUint16(entry.from + 26);
  } else if (entry.type !== "mp4a") {
    return null;
  }
  const elst = inside(trak, "edts", "elst");
  if (elst) {
    const wide = long(elst);
    for (let i = 0; i < view.getUint32(elst.from + 4); i += 1) {
      const at = elst.from + 8 + i * (wide ? 20 : 12);
      const start = wide ? view.getInt32(at + 8) * 4294967296 + view.getUint32(at + 12) : view.getInt32(at + 4);
      if (start >= 0) {
        track.skip = start;
        break;
      }
    }
  }
  const list = (type) => {
    const item = inside(stbl, type);
    return item ? { at: item.from + 8, count: view.getUint32(item.from + 4) } : { at: 0, count: 0 };
  };
  const sizes = inside(stbl, "stsz");
  const count = sizes ? view.getUint32(sizes.from + 8) : 0;
  const same = sizes ? view.getUint32(sizes.from + 4) : 0;
  const [durations, shifts, keys, groups] = ["stts", "ctts", "stss", "stsc"].map(list);
  const wide = inside(stbl, "co64");
  const offsets = wide ? list("co64") : list("stco");
  const spread = (runs_) => {
    const out = [];
    for (let i = 0; i < runs_.count; i += 1) for (let n = view.getUint32(runs_.at + i * 8); n > 0; n -= 1) out.push(view.getInt32(runs_.at + i * 8 + 4));
    return out;
  };
  const durationOf = spread(durations);
  const shiftOf = spread(shifts);
  const keyframes = new Set(Array.from({ length: keys.count }, (_, i) => view.getUint32(keys.at + i * 4) - 1));
  let index = 0;
  let clock = 0;
  for (let chunk = 0, group = 0; chunk < offsets.count && index < count; chunk += 1) {
    while (group + 1 < groups.count && view.getUint32(groups.at + (group + 1) * 12) <= chunk + 1) group += 1;
    let at = wide ? view.getUint32(offsets.at + chunk * 8) * 4294967296 + view.getUint32(offsets.at + chunk * 8 + 4) : view.getUint32(offsets.at + chunk * 4);
    for (let n = view.getUint32(groups.at + group * 12 + 4); n > 0 && index < count; n -= 1) {
      const size = same || view.getUint32(sizes.from + 12 + index * 4);
      const duration = durationOf[index] || 0;
      track.samples.push({ data: bytes.subarray(at, at + size), pts: clock + (shiftOf[index] || 0), duration, key: !keys.count || keyframes.has(index) });
      at += size;
      clock += duration;
      index += 1;
    }
  }
  track.end = clock;
  return track;
}

function readFragment(bytes, view, moof, traf, tracks, defaults) {
  const items = boxesIn(view, traf.from, traf.to);
  const tfhd = items.find((item) => item.type === "tfhd");
  const track = tracks.find((item) => item.id === view.getUint32(tfhd.from + 4));
  if (!track) return;
  const flags = view.getUint32(tfhd.from) & 0xffffff;
  const usual = { ...(defaults.get(track.id) || { duration: 0, size: 0, flags: 0 }) };
  let at = tfhd.from + 8;
  let base = moof.start;
  if (flags & 1) {
    base = view.getUint32(at) * 4294967296 + view.getUint32(at + 4);
    at += 8;
  }
  if (flags & 2) at += 4;
  for (const [flag, name] of [[8, "duration"], [16, "size"], [32, "flags"]]) {
    if (!(flags & flag)) continue;
    usual[name] = view.getUint32(at);
    at += 4;
  }
  const tfdt = items.find((item) => item.type === "tfdt");
  let clock = !tfdt ? track.end : view.getUint8(tfdt.from) ? view.getUint32(tfdt.from + 4) * 4294967296 + view.getUint32(tfdt.from + 8) : view.getUint32(tfdt.from + 4);
  let next = base;
  for (const trun of items.filter((item) => item.type === "trun")) {
    const has = view.getUint32(trun.from) & 0xffffff;
    const count = view.getUint32(trun.from + 4);
    let read = trun.from + 8;
    const take = () => { read += 4; return view.getUint32(read - 4); };
    let place = has & 1 ? base + (take() | 0) : next;
    const first = has & 4 ? take() : null;
    for (let i = 0; i < count; i += 1) {
      const duration = has & 0x100 ? take() : usual.duration;
      const size = has & 0x200 ? take() : usual.size;
      const own = has & 0x400 ? take() : i === 0 && first !== null ? first : usual.flags;
      const shift = has & 0x800 ? take() | 0 : 0;
      track.samples.push({ data: bytes.subarray(place, place + size), pts: clock + shift, duration, key: track.kind === "audio" || !(own & 0x10000) });
      place += size;
      clock += duration;
    }
    next = place;
  }
  track.end = clock;
}
