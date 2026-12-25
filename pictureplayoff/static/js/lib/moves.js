// Camera moves over a still picture, planned from its music (motion.js plays them in the picture viewer). Nothing here
// touches the page: what the music does (listen), where the picture's subjects are (findFocus), and the moves
// themselves (planMoves): shots, close and wide, that dissolve into each other, a pose for every moment of the music.
// Every screen that shows the same picture with the same music plans the same moves, so the host's Play all with music
// moves alike on every screen.
//
// A pose is { x, y, zoom, tilt }: the middle of the view (0 to 1 across and down the picture), how far in (1 shows
// the whole picture) and the tilt in degrees. The picture never leaves its frame: a pose is always kept to one whose
// view lies inside the picture (covered).

export const HOLD = 5; // seconds of music the picture stays still, so everyone takes it in first
const RATE = 10; // the sound's loudness and change: values a second
const FPS = 30; // poses a second in the picture's animation
// How much a beat must stand out (its best phase against the average) to move on it. On 40 Eleven Music tracks
// (2026-12-12) every beat that stood out 4 times or more was the planned tempo (or half or double it); the 7 that stood
// out 2.4 to 3.9 times were all off it: rubato, or no clear beat.
const SURE = 4;
export const STILL = Object.freeze({ x: 0.5, y: 0.5, zoom: 1, tilt: 0 });

const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const lerp = (a, b, u) => a + (b - a) * u;
const smoothstep = (a, b, t) => {
  const u = clamp((t - a) / (b - a || 1), 0, 1);
  return u * u * (3 - 2 * u);
};
const easeOutBack = (u, swing = 1.5) => 1 + (swing + 1) * (u - 1) ** 3 + swing * (u - 1) ** 2;
const mix = (a, b, u) => ({ x: lerp(a.x, b.x, u), y: lerp(a.y, b.y, u), zoom: lerp(a.zoom, b.zoom, u), tilt: lerp(a.tilt, b.tilt, u) });

// Linear in the middle, easing in over the first `edge` of the way and out over the last.
function soft(u, edge = 0.15) {
  const v = clamp(u, 0, 1);
  const top = 1 / (1 - edge);
  if (v < edge) return (top * v * v) / (2 * edge);
  if (v > 1 - edge) return 1 - (top * (1 - v) * (1 - v)) / (2 * edge);
  return top * (v - edge / 2);
}

// The same numbers on every screen for the same picture: a small seeded generator.
function seeded(text) {
  let hash = 2166136261;
  for (const char of String(text)) hash = Math.imul(hash ^ char.codePointAt(0), 16777619);
  let state = hash >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let x = state;
    x = Math.imul(x ^ (x >>> 15), x | 1);
    x ^= x + Math.imul(x ^ (x >>> 7), x | 61);
    return ((x ^ (x >>> 14)) >>> 0) / 4294967296;
  };
}

// ------------------------------------------------------------------ listening
// Frequency bands (Hz) whose balance tells one part of the music from the next.
const BANDS = [0, 150, 400, 1000, 2500, 6000];

const fftTables = new Map();
function fftTable(size) {
  if (fftTables.has(size)) return fftTables.get(size);
  const bits = Math.log2(size);
  const reversed = new Uint16Array(size);
  for (let i = 0; i < size; i += 1) {
    let r = 0;
    for (let b = 0; b < bits; b += 1) r |= ((i >> b) & 1) << (bits - 1 - b);
    reversed[i] = r;
  }
  const cos = new Float32Array(size / 2);
  const sin = new Float32Array(size / 2);
  for (let i = 0; i < size / 2; i += 1) {
    cos[i] = Math.cos((-2 * Math.PI * i) / size);
    sin[i] = Math.sin((-2 * Math.PI * i) / size);
  }
  const window = new Float32Array(size);
  for (let i = 0; i < size; i += 1) window[i] = 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / (size - 1));
  const table = { reversed, cos, sin, window };
  fftTables.set(size, table);
  return table;
}

function fft(re, im, table) {
  const size = re.length;
  for (let i = 0; i < size; i += 1) {
    const j = table.reversed[i];
    if (j > i) {
      const r = re[i]; re[i] = re[j]; re[j] = r;
      const m = im[i]; im[i] = im[j]; im[j] = m;
    }
  }
  for (let length = 2; length <= size; length *= 2) {
    const half = length / 2;
    const step = size / length;
    for (let start = 0; start < size; start += length) {
      for (let k = 0; k < half; k += 1) {
        const wr = table.cos[k * step];
        const wi = table.sin[k * step];
        const a = start + k;
        const b = a + half;
        const xr = re[b] * wr - im[b] * wi;
        const xi = re[b] * wi + im[b] * wr;
        re[b] = re[a] - xr;
        im[b] = im[a] - xi;
        re[a] += xr;
        im[a] += xi;
      }
    }
  }
}

function percentile(values, share) {
  if (!values.length) return 0;
  const sorted = Float32Array.from(values).sort();
  return sorted[Math.min(sorted.length - 1, Math.max(0, Math.round(share * (sorted.length - 1))))];
}

// A moving average over `radius` values each side.
function smoothed(values, radius) {
  const out = new Float32Array(values.length);
  const sums = new Float64Array(values.length + 1);
  for (let i = 0; i < values.length; i += 1) sums[i + 1] = sums[i] + values[i];
  for (let i = 0; i < values.length; i += 1) {
    const a = Math.max(0, i - radius);
    const b = Math.min(values.length, i + radius + 1);
    out[i] = (sums[b] - sums[a]) / (b - a);
  }
  return out;
}

// What a piece of music does over time, from its samples (one channel, `rate` a second):
// - duration, and `end`: where it has ended, its last chord rung out (the file may run on in silence);
// - loud: how loud it is, RATE values a second, 0 (its quietest) to 1 (its loudest), smoothed;
// - change: how much the music changes there (0 to 1), RATE a second: a new part, an instrument coming in;
// - beat: { period, phase, sure } in seconds (beats at phase + n * period), or null; `sure` is how much it stands out.
// `bpm` is its tempo as AI planned it (0: not known): the beat is looked for near it, or near half or double it.
// `pause` (optional) lets the page breathe now and then: a 30-second piece takes a tenth of a second or so to hear.
export async function listen(samples, rate, bpm = 0, pause = null) {
  const duration = samples.length / rate;
  const size = rate > 30000 ? 1024 : 512;
  const hop = size / 2;
  const frames = Math.max(0, Math.floor((samples.length - size) / hop) + 1);
  const table = fftTable(size);
  const bins = size / 2;
  const bandOf = new Uint8Array(bins);
  for (let k = 0; k < bins; k += 1) {
    const hz = (k * rate) / size;
    let band = 0;
    while (band < BANDS.length - 1 && hz >= BANDS[band + 1]) band += 1;
    bandOf[k] = band;
  }
  const power = new Float32Array(frames);
  const flux = new Float32Array(frames);
  const bandPower = new Float32Array(frames * BANDS.length);
  const before = new Float32Array(bins);
  const re = new Float32Array(size);
  const im = new Float32Array(size);
  const sums = new Float64Array(BANDS.length);
  for (let f = 0; f < frames; f += 1) {
    if (pause && f % 512 === 511) await pause();
    const start = f * hop;
    let energy = 0;
    for (let i = 0; i < hop; i += 1) energy += samples[start + i] * samples[start + i];
    power[f] = energy / hop;
    for (let i = 0; i < size; i += 1) {
      re[i] = samples[start + i] * table.window[i];
      im[i] = 0;
    }
    fft(re, im, table);
    sums.fill(0);
    let rise = 0;
    for (let k = 1; k < bins; k += 1) {
      const squared = re[k] * re[k] + im[k] * im[k];
      const level = Math.log1p(40 * Math.sqrt(squared));
      if (level > before[k]) rise += level - before[k];
      before[k] = level;
      sums[bandOf[k]] += squared;
    }
    flux[f] = rise;
    for (let b = 0; b < BANDS.length; b += 1) bandPower[f * BANDS.length + b] = sums[b];
  }

  // RATE values a second: loudness in decibels, and each band's share.
  const slots = Math.max(1, Math.ceil(duration * RATE));
  const level = new Float32Array(slots);
  const counts = new Float32Array(slots);
  const bandLevel = new Float32Array(slots * BANDS.length);
  for (let f = 0; f < frames; f += 1) {
    const slot = Math.min(slots - 1, Math.floor(((f * hop + hop / 2) / rate) * RATE));
    level[slot] += power[f];
    counts[slot] += 1;
    for (let b = 0; b < BANDS.length; b += 1) bandLevel[slot * BANDS.length + b] += bandPower[f * BANDS.length + b];
  }
  for (let i = 0; i < slots; i += 1) {
    const n = counts[i] || 1;
    level[i] = 10 * Math.log10(level[i] / n + 1e-10);
    for (let b = 0; b < BANDS.length; b += 1) {
      bandLevel[i * BANDS.length + b] = Math.log10(bandLevel[i * BANDS.length + b] / n + 1e-9);
    }
  }
  const heard = Array.from(level).filter((value) => value > -70);
  const top = percentile(heard, 0.95);
  const low = percentile(heard, 0.1);
  let last = -1;
  for (let i = 0; i < slots; i += 1) if (level[i] > top - 24) last = i;
  const end = last >= 0 ? Math.min(duration, (last + 1) / RATE) : duration;
  const span = Math.max(8, top - low);
  const loud = smoothed(level.map((value) => clamp((value - low) / span, 0, 1)), 8);

  // Where it changes: the bands' balance (and loudness) over the 2 seconds before each moment against the 2 after.
  const until = Math.max(1, Math.min(slots, Math.round(end * RATE)));
  const z = new Float32Array(slots * BANDS.length);
  for (let b = 0; b < BANDS.length; b += 1) {
    let mean = 0;
    for (let i = 0; i < until; i += 1) mean += bandLevel[i * BANDS.length + b];
    mean /= until;
    let spread = 0;
    for (let i = 0; i < until; i += 1) spread += (bandLevel[i * BANDS.length + b] - mean) ** 2;
    spread = Math.sqrt(spread / until) || 1;
    for (let i = 0; i < slots; i += 1) z[i * BANDS.length + b] = (bandLevel[i * BANDS.length + b] - mean) / spread;
  }
  const side = 2 * RATE;
  const change = new Float32Array(slots);
  for (let i = side; i <= until - side; i += 1) {
    let distance = 0;
    for (let b = 0; b < BANDS.length; b += 1) {
      let left = 0;
      let right = 0;
      for (let j = 1; j <= side; j += 1) {
        left += z[(i - j) * BANDS.length + b];
        right += z[(i + j - 1) * BANDS.length + b];
      }
      distance += ((left - right) / side) ** 2;
    }
    let loudLeft = 0;
    let loudRight = 0;
    for (let j = 1; j <= side; j += 1) {
      loudLeft += loud[i - j];
      loudRight += loud[i + j - 1];
    }
    change[i] = Math.sqrt(distance) + (2 * Math.abs(loudLeft - loudRight)) / side;
  }
  // Measured against the biggest change between the still start and the ending: the music starting (in its first
  // seconds) and its last chord stand out on every track and would make every other change look small.
  let most = 0;
  for (let i = Math.round(HOLD * RATE); i < Math.round((end - 3) * RATE); i += 1) most = Math.max(most, change[i] || 0);
  const changes = smoothed(change.map((value) => Math.min(1, value / (most || 1))), 1);

  return { duration, end, loud, change: changes, beat: findBeat(flux, rate / hop, (size / 2) / rate, frames, end, bpm) };
}

// The beat, from how sharply the sound rises frame by frame (`flux`, `fps` frames a second; a frame's moment is `lead`
// seconds after its start): the tempo whose beats line up best with the rises, near the planned one, and where they
// fall. Null when there's too little music.
function findBeat(flux, fps, lead, frames, end, bpm) {
  const usable = Math.min(frames, Math.floor(end * fps));
  if (usable < fps * 6) return null;
  const onset = new Float32Array(usable);
  const reach = Math.round(fps * 0.25);
  const sums = new Float64Array(usable + 1);
  for (let i = 0; i < usable; i += 1) sums[i + 1] = sums[i] + flux[i];
  for (let i = 0; i < usable; i += 1) {
    const a = Math.max(0, i - reach);
    const b = Math.min(usable, i + reach + 1);
    onset[i] = Math.max(0, flux[i] - (sums[b] - sums[a]) / (b - a));
  }
  const ranges = bpm >= 40
    ? [[bpm, 1], [bpm * 2, 0.92], [bpm / 2, 0.92]].filter(([tempo]) => tempo >= 50 && tempo <= 210)
      .map(([tempo, weight]) => [tempo * 0.94, tempo * 1.06, weight])
    : [[60, 180, 1]];
  let lag = 0;
  let best = -Infinity;
  for (const [slow, fast, weight] of ranges) {
    for (let candidate = Math.floor((fps * 60) / fast); candidate <= Math.ceil((fps * 60) / slow); candidate += 1) {
      let score = 0;
      for (let i = 0; i + candidate < usable; i += 1) score += onset[i] * onset[i + candidate];
      score = (score / (usable - candidate)) * weight;
      if (score > best) {
        best = score;
        lag = candidate;
      }
    }
  }
  if (!lag) return null;
  // The period to a hundredth of a frame, with the phase whose beats land on the most rises.
  let found = { period: lag, phase: 0, score: -1, mean: 1 };
  for (let period = lag * 0.985; period <= lag * 1.015; period += lag * 0.001) {
    let total = 0;
    let top = -1;
    let at = 0;
    const steps = Math.ceil(period);
    for (let phase = 0; phase < steps; phase += 1) {
      let score = 0;
      let count = 0;
      for (let position = phase; position < usable; position += period) {
        score += onset[Math.round(position)] || 0;
        count += 1;
      }
      score /= count || 1;
      total += score;
      if (score > top) {
        top = score;
        at = phase;
      }
    }
    if (top > found.score) found = { period, phase: at, score: top, mean: total / steps };
  }
  return {
    period: found.period / fps,
    phase: found.phase / fps + lead,
    sure: found.mean > 0 ? found.score / found.mean : 0,
  };
}

// ------------------------------------------------------------------- looking
// Where a picture's subjects are, from a small copy of it (`data`: RGBA, `width` x `height`): up to three spots, the
// most striking first, as { x, y, weight } (0 to 1 across and down; weight 1 for the first). Skin (the game's pictures
// are mostly of people), color that stands out from the rest, fine detail and the middle count most; the edges least,
// where a bright lamp or a strip of sky would otherwise win (tried on the game's pictures, 2026-12-12).
export function findFocus(data, width, height) {
  const n = width * height;
  if (!n) return [];
  const lab = new Float32Array(n * 3);
  const linear = (value) => {
    const c = value / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  const f = (t) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116);
  const skin = new Float32Array(n);
  for (let i = 0; i < n; i += 1) {
    // Skin tones, as the classic YCbCr range has them (light and dark skin alike, in ordinary light).
    const [red, green, blue] = [data[i * 4], data[i * 4 + 1], data[i * 4 + 2]];
    const luma = 0.299 * red + 0.587 * green + 0.114 * blue;
    const cb = 128 - 0.168736 * red - 0.331264 * green + 0.5 * blue;
    const cr = 128 + 0.5 * red - 0.418688 * green - 0.081312 * blue;
    skin[i] = luma > 45 && cb >= 77 && cb <= 127 && cr >= 135 && cr <= 173 ? 1 : 0;
    const r = linear(red);
    const g = linear(green);
    const b = linear(blue);
    const x = f((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.9505);
    const y = f(0.2126 * r + 0.7152 * g + 0.0722 * b);
    const zz = f((0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.089);
    lab[i * 3] = 116 * y - 16;
    lab[i * 3 + 1] = 500 * (x - y);
    lab[i * 3 + 2] = 200 * (y - zz);
  }
  const blur = (values, radius) => {
    let out = Float32Array.from(values);
    if (radius < 1) return out;
    const pass = (source, horizontal) => {
      const target = new Float32Array(n);
      for (let row = 0; row < height; row += 1) {
        for (let col = 0; col < width; col += 1) {
          let sum = 0;
          let count = 0;
          for (let d = -radius; d <= radius; d += 1) {
            const c = horizontal ? col + d : col;
            const r = horizontal ? row : row + d;
            if (c < 0 || r < 0 || c >= width || r >= height) continue;
            sum += source[r * width + c];
            count += 1;
          }
          target[row * width + col] = sum / count;
        }
      }
      return target;
    };
    out = pass(pass(out, true), false);
    return out;
  };
  const channels = [0, 1, 2].map((c) => blur(Array.from({ length: n }, (_, i) => lab[i * 3 + c]), 1));
  const means = channels.map((channel) => channel.reduce((sum, value) => sum + value, 0) / n);
  const color = new Float32Array(n);
  for (let i = 0; i < n; i += 1) {
    color[i] = Math.hypot(channels[0][i] - means[0], channels[1][i] - means[1], channels[2][i] - means[2]);
  }
  const detail = new Float32Array(n);
  const light = channels[0];
  for (let row = 1; row < height - 1; row += 1) {
    for (let col = 1; col < width - 1; col += 1) {
      const at = (r, c) => light[r * width + c];
      const gx = at(row - 1, col + 1) + 2 * at(row, col + 1) + at(row + 1, col + 1)
        - at(row - 1, col - 1) - 2 * at(row, col - 1) - at(row + 1, col - 1);
      const gy = at(row + 1, col - 1) + 2 * at(row + 1, col) + at(row + 1, col + 1)
        - at(row - 1, col - 1) - 2 * at(row - 1, col) - at(row - 1, col + 1);
      detail[row * width + col] = Math.hypot(gx, gy);
    }
  }
  const normal = (values) => {
    const most = Math.max(...values) || 1;
    return values.map((value) => value / most);
  };
  const colorful = normal(color);
  const detailed = normal(blur(detail, 2));
  const skinned = normal(blur(skin, 1));
  const ratio = width / height;
  const striking = new Float32Array(n);
  for (let row = 0; row < height; row += 1) {
    for (let col = 0; col < width; col += 1) {
      const x = (col + 0.5) / width;
      const y = (row + 0.5) / height;
      const dx = (x - 0.5) * ratio;
      const dy = y - 0.5;
      const middle = 0.4 + 0.6 * Math.exp(-(dx * dx + dy * dy) / (2 * 0.32 * 0.32));
      const inside = smoothstep(0, 0.12, Math.min(x, 1 - x)) * smoothstep(0, 0.12, Math.min(y, 1 - y));
      const i = row * width + col;
      striking[i] = (0.3 * colorful[i] + 0.35 * detailed[i] + 0.35 * skinned[i]) * middle * inside;
    }
  }
  const regions = blur(striking, Math.max(2, Math.round(width / 12)));
  const spots = [];
  const left = Float32Array.from(regions);
  const first = Math.max(...regions) || 1;
  for (let k = 0; k < 3; k += 1) {
    let at = 0;
    for (let i = 1; i < n; i += 1) if (left[i] > left[at]) at = i;
    const weight = left[at] / first;
    if (k > 0 && weight < 0.4) break;
    const x = ((at % width) + 0.5) / width;
    const y = (Math.floor(at / width) + 0.5) / height;
    spots.push({ x: Math.round(x * 48) / 48, y: Math.round(y * 48) / 48, weight: Math.round(weight * 100) / 100 });
    for (let i = 0; i < n; i += 1) {
      const dx = (((i % width) + 0.5) / width - x) * ratio;
      const dy = (Math.floor(i / width) + 0.5) / height - y;
      left[i] *= 1 - Math.exp(-(dx * dx + dy * dy) / (2 * 0.22 * 0.22));
    }
  }
  return spots;
}

// ----------------------------------------------------------------- the moves
// The moves are shots, the way a film shows a still picture: the camera close on one of its subjects or wide on the
// whole of it, moving all the while, and each shot dissolving into the next. A dissolve takes two copies of the
// picture (motion.js shows both): the one below, and the one above it, fading in or out. After the still start the
// first shot dissolves in, close on the picture's main subject for most music, and the last one settles back on the
// whole picture as the music ends.
//
// How each kind of music shoots the picture. shots: how long a shot lasts, at least and at most, in seconds (bars: in
// bars of its beat, of 1.4 seconds at least); fade: how long a dissolve takes, and the last one; back: how long the
// last shot lasts, from how far in (settle) back to the whole picture; close, wide: how far in its close shots and
// its wide ones go (quieter music toward the first, louder toward the second); pan: how far a shot travels, a share of
// its view's width; tilt: degrees; swell: how much further in the camera goes where the music swells; order: its
// shots, over and over (c: close, w: wide); linger: its dissolves rest halfway for a while.
const STYLES = {
  // Calm music: long, unhurried shots, close on a subject and then wide, each one panning slowly, with long, soft
  // dissolves.
  glide: {
    shots: [5, 8], fade: [2.4, 2.6], back: 4.5, settle: 1.14, close: [1.65, 1.9], wide: [1.06, 1.2], pan: 0.3,
    swell: 0.03, order: "cw",
  },
  // Magical and dreamy music: close shots that float on a curve and sway, each dissolve drifting on into the next.
  float: {
    shots: [4, 6.5], fade: [2, 2.2], back: 4, settle: 1.16, close: [1.55, 1.85], wide: [1.12, 1.25], pan: 0.28,
    tilt: 1.2, swell: 0.03, order: "ccw",
  },
  // Playful music: one subject close after another on the beat, each popping in with a bounce and a tilt, and now and
  // then the whole scene.
  hop: {
    bars: [1, 2], fade: [0.3, 0.4], back: 1.6, settle: 1.1, close: [1.8, 2.2], wide: [1.06, 1.12], pan: 0.06,
    tilt: 2.5, swell: 0.02, order: "ccw",
  },
  // Energetic music: brisk pans across the picture, one way and then back, banking as they go, a quick dissolve and a
  // push in on the beat.
  sweep: {
    bars: [1, 2], fade: [0.45, 0.6], back: 2.2, settle: 1.12, close: [1.65, 1.95], wide: [1.32, 1.5], pan: 0.55,
    tilt: 1.5, swell: 0.04, order: "cw",
  },
  // Epic music: each shot starts close on a subject and pulls back, rising, each one wider than the last (close: how
  // far in they start, wide: how far in they end), up to the grand pull back from the main subject to the whole
  // picture over the music's last part.
  rise: {
    shots: [4, 7], fade: [1.6, 1.8], back: 6, settle: 1.6, close: [1.75, 2.35], wide: [1.15, 1.6], pan: 0.12,
    swell: 0.03, order: "c",
  },
  // Tense music: a slow, steady push in from the whole picture (to wide), then tighter ones on each subject (close),
  // the horizon tilted one way and then the other.
  creep: {
    shots: [4.5, 7], fade: [1.3, 2], back: 3.5, settle: 1.12, close: [1.35, 2.1], wide: [1.45, 1.6], pan: 0.1,
    tilt: 3, swell: 0.02, order: "c",
  },
  // Spooky music: close shots that drift and turn, and long dissolves that linger halfway, like a double exposure.
  haunt: {
    shots: [5, 8], fade: [3.2, 3], back: 4.5, settle: 1.18, close: [1.5, 1.85], wide: [1.15, 1.25], pan: 0.2,
    tilt: 2, swell: 0.025, order: "cw", linger: true,
  },
};

// Each mood AI can give a soundtrack (prompts.MUSIC_TONES), and how its camera moves.
export const TONE_STYLES = {
  serene: "glide", cozy: "glide", everyday: "glide", nostalgic: "glide", heartwarming: "glide", melancholic: "glide",
  chill: "glide",
  magical: "float", whimsical: "float", dreamy: "float", romantic: "float",
  playful: "hop", comical: "hop", absurd: "hop",
  energetic: "sweep", adventurous: "sweep",
  epic: "rise", triumphant: "rise",
  tense: "creep", dramatic: "creep", serious: "creep",
  spooky: "haunt", mysterious: "haunt",
};
// A mood of AI's own (up to two words): the first of these it sounds like.
const TONE_WORDS = [
  ["haunt", /spook|eerie|creep|haunt|horror|ghost|myster|uncanny|ominous/],
  ["creep", /tens|suspens|danger|drama|dark|intens|grim|menac|noir|serious/],
  ["rise", /epic|hero|grand|majest|triumph|glor|anthem|soar/],
  ["sweep", /energ|action|chase|fast|upbeat|excit|adventur|wild|frantic|driving/],
  ["hop", /play|comic|silly|quirk|bounc|fun|absurd|cheek|goofy|mischie/],
  ["float", /dream|magic|fairy|wonder|whims|romant|ethereal|enchant|tender/],
];
// The tempo each kind of move assumes when the music's isn't known.
const TEMPOS = { glide: 76, float: 80, hop: 120, sweep: 132, rise: 100, creep: 90, haunt: 72 };

export function styleFor(tone = "", bpm = 0) {
  const mood = String(tone || "").trim().toLowerCase();
  if (TONE_STYLES[mood]) return TONE_STYLES[mood];
  const match = TONE_WORDS.find(([, words]) => words.test(mood));
  if (match) return match[0];
  if (bpm >= 125) return "sweep";
  if (bpm >= 105) return "hop";
  return "glide";
}

// Where the view is allowed to be: zoomed in at least as far as its tilt needs, and its middle where the whole view
// stays inside the picture (`ratio`: its width over its height).
export function covered(pose, ratio) {
  const angle = (pose.tilt * Math.PI) / 180;
  const cos = Math.cos(angle);
  const sin = Math.abs(Math.sin(angle));
  // (A little more for a tilted view, as the animation draws straight lines between its poses: no more for a level
  // one, so a move starts from the whole picture without a jolt.)
  const zoom = Math.max(pose.zoom, cos + 1.25 * sin * Math.max(ratio, 1 / ratio));
  const halfWidth = ((ratio / 2) * cos + 0.5 * sin) / zoom;
  const halfHeight = ((ratio / 2) * sin + 0.5 * cos) / zoom;
  const roomX = Math.max(0, ratio / 2 - halfWidth - 0.0015);
  const roomY = Math.max(0, 0.5 - halfHeight - 0.0015);
  return {
    x: 0.5 + clamp((pose.x - 0.5) * ratio, -roomX, roomX) / ratio,
    y: 0.5 + clamp(pose.y - 0.5, -roomY, roomY),
    zoom,
    tilt: pose.tilt,
  };
}

// A pose as the CSS transform of a picture that fills its frame (the transform's origin in its middle).
export function cameraTransform(pose, ratio) {
  const angle = (pose.tilt * Math.PI) / 180;
  const px = (pose.x - 0.5) * ratio;
  const py = pose.y - 0.5;
  const tx = -(Math.cos(angle) * px - Math.sin(angle) * py) * pose.zoom;
  const ty = -(Math.sin(angle) * px + Math.cos(angle) * py) * pose.zoom;
  const number = (value, digits) => Number(value.toFixed(digits)) || 0;
  return `translate(${number((tx / ratio) * 100, 3)}%, ${number(ty * 100, 3)}%) rotate(${number(pose.tilt, 3)}deg) scale(${number(pose.zoom, 4)})`;
}

// Nothing moving: the whole picture below, the copy above it out of sight.
const RESTING = Object.freeze({ under: STILL, over: STILL, mix: 0 });

// A dissolve that rests halfway for a while, both shots showing at once like a double exposure.
const linger = (u) => 0.5 * smoothstep(0, 0.35, u) + 0.5 * smoothstep(0.65, 1, u);

// The moves for one picture with its music. `duration`: the music's length (seconds); `sound`: what listen heard (or
// null: the moves then follow the plan alone); `feel`: the music as AI planned it ({ tone, bpm, beats, parts }: its mood,
// its tempo, the beats in its bars and how long its parts are); `focus`: the picture's spots (findFocus); `ratio`: its
// width over its height; `seed`: the same for the same music on every screen; `hold`: how long the picture stays still
// first. Returns { style, start, end, shots, at(t) }: at second `t` of the music, { under, over, mix }: the poses of the
// copy below and the one above, and how much the one above shows (0 to 1). Still on the whole picture until `start`
// (`hold`), and back on it by `end`, where the music has ended.
export function planMoves({ duration, sound = null, feel = {}, focus = [], ratio = 4 / 3, seed = "", hold = HOLD }) {
  const style = styleFor(feel?.tone, feel?.bpm);
  const kind = STYLES[style];
  const random = seeded(`${seed}|${style}`);
  const total = Number(duration) || 0;
  const heardEnd = sound && sound.end > hold + 3 ? sound.end : total;
  const end = Math.min(total, heardEnd);
  if (!(end - hold >= 3) || !(ratio > 0)) return { style, start: hold, end: hold, shots: [], at: () => RESTING };

  // The beat. Its tempo as planned (Eleven Music keeps to it), or as heard when it wasn't planned; shots keep to its
  // bars. Shots change on a heard beat when it stands out (it may be half or double the planned one: still on the beat).
  const sure = sound?.beat && sound.beat.sure >= SURE ? sound.beat : null;
  let beat = Number(feel?.bpm) > 0 ? 60 / Number(feel.bpm) : sure ? sure.period : 60 / TEMPOS[style];
  while (beat < 0.33) beat *= 2;
  while (beat > 1.2) beat /= 2;
  const bar = (Number(feel?.beats) === 3 ? 3 : 4) * beat;
  const onBeat = (t) => (sure ? sure.phase + Math.round((t - sure.phase) / sure.period) * sure.period : t);
  const beatFrom = (t) => (sure ? sure.phase + Math.ceil((t - sure.phase) / sure.period - 1e-6) * sure.period : t);

  // Loudness over time (0.5 throughout when the music wasn't heard), and the music's pace as the shots take it: the
  // camera moves faster where the music is louder.
  const loudness = sound?.loud?.length ? sound.loud : null;
  const loudAt = (t) => {
    if (!loudness) return 0.5;
    const position = clamp(t * RATE - 0.5, 0, loudness.length - 1);
    const i = Math.floor(position);
    return lerp(loudness[i], loudness[Math.min(i + 1, loudness.length - 1)], position - i);
  };
  const meanLoud = (a, b) => {
    let sum = 0;
    let values = 0;
    for (let t = a; t <= b; t += 1 / RATE) {
      sum += loudAt(t);
      values += 1;
    }
    return values ? sum / values : 0.5;
  };
  const pace = [0];
  for (let i = 1; i <= Math.ceil(end * RATE); i += 1) pace.push(pace[i - 1] + (0.6 + 0.8 * loudAt((i - 0.5) / RATE)) / RATE);
  const paceAt = (t) => {
    const position = clamp(t * RATE, 0, pace.length - 1);
    const i = Math.min(pace.length - 2, Math.floor(position));
    return lerp(pace[i], pace[i + 1], position - i);
  };
  const paced = (a, b, t) => {
    const span = paceAt(b) - paceAt(a);
    return span > 0 ? clamp((paceAt(t) - paceAt(a)) / span, 0, 1) : clamp((t - a) / (b - a), 0, 1);
  };
  const parts = (Array.isArray(feel?.parts) ? feel.parts : []).map(Number).filter((value) => value > 0);
  const planned = parts.reduce((sum, value) => sum + value, 0);

  // Where the music changes most: its parts as AI planned them, each moved to where the sound really changes nearby
  // (the music model often changes a little later or earlier), and any other big change. Times from `from` to `to`,
  // `shortest` apart at least, and none more than `longest` apart.
  const cuts = (from, to, shortest, longest) => {
    const found = [];
    const change = sound?.change;
    if (change?.length) {
      for (let i = 1; i < change.length - 1; i += 1) {
        const value = change[i];
        if (value < 0.25 || value < change[i - 1] || value < change[i + 1]) continue;
        const t = i / RATE;
        const near = found.findIndex((other) => Math.abs(other.t - t) < 1.5);
        if (near < 0) found.push({ t, strength: value });
        else if (found[near].strength < value) found[near] = { t, strength: value };
      }
    }
    const candidates = [];
    if (planned > 0) {
      let at = 0;
      for (const part of parts.slice(0, -1)) {
        at += (part / planned) * total;
        const near = found.filter((peak) => Math.abs(peak.t - at) <= 2.5).sort((a, b) => b.strength - a.strength)[0];
        if (near) {
          candidates.push({ t: near.t, strength: near.strength + 0.3 });
          found.splice(found.indexOf(near), 1);
        } else {
          candidates.push({ t: at, strength: 0.35 });
        }
      }
    }
    candidates.push(...found);
    const kept = [];
    for (const candidate of candidates.sort((a, b) => b.strength - a.strength)) {
      const t = onBeat(candidate.t);
      if (t < from + shortest || t > to - shortest) continue;
      if (kept.some((other) => Math.abs(other - t) < shortest)) continue;
      kept.push(t);
    }
    kept.sort((a, b) => a - b);
    const times = [];
    let previous = from;
    for (const t of [...kept, to]) {
      const pieces = Math.ceil((t - previous) / longest - 0.05);
      for (let k = 1; k < pieces; k += 1) times.push(onBeat(previous + ((t - previous) * k) / pieces));
      if (t !== to) times.push(t);
      previous = t;
    }
    return times.filter((t, i) => t > from && t < to && (i === 0 || t - times[i - 1] > 0.5));
  };

  // When the shots change. The first dissolves in once the picture has been still `hold` seconds (on the beat, for
  // music that moves on it), the music's changes bring in the next ones, and the last one starts `back` seconds before
  // the music ends (epic music's: its last part).
  const first = kind.bars ? beatFrom(hold) : hold;
  const measure = bar * Math.ceil(1.4 / bar - 1e-6); // a bar, or two when bars are short
  const [shortest, longest] = kind.bars ? kind.bars.map((bars) => bars * measure) : kind.shots;
  let back = kind.back;
  if (style === "rise" && planned > 0) back = clamp((parts[parts.length - 1] / planned) * total - (total - end), 4, 8);
  back = Math.min(back, (end - first) * 0.35);
  const turn = end - back;
  const marks = [first, ...cuts(first, turn, shortest, longest), turn];
  const count = marks.length - 1; // shots between the still start and the last one
  const lengths = marks.slice(1).map((t, k) => t - marks[k]);
  // How long each dissolve takes: into the first shot (from `first`), between two shots (around the change), and into
  // the last one (from `turn`). Never more than a little under half a shot.
  const fades = lengths.map((length, k) => Math.min(kind.fade[0], 0.45 * (k ? Math.min(lengths[k - 1], length) : length)));
  fades.push(Math.min(kind.fade[1], 0.6 * back));

  // The shots: when each one shows (from its dissolve in to the end of its dissolve out: it moves all that time), and
  // on which copy (0 below, 1 above: a dissolve brings the next shot in on the other copy). Tense music starts without
  // one: its first shot pushes in from the whole picture.
  const pushes = style === "creep";
  const shots = [];
  if (!pushes) shots.push({ start: 0, end: first + fades[0], fade: null });
  for (let k = 0; k < count; k += 1) {
    const fade = k ? { start: marks[k] - fades[k] / 2, end: marks[k] + fades[k] / 2 }
      : pushes ? null : { start: first, end: first + fades[0] };
    const stop = k < count - 1 ? marks[k + 1] + fades[k + 1] / 2 : turn + fades[count];
    shots.push({ start: fade ? fade.start : 0, end: stop, fade, k });
  }
  shots.push({ start: turn, end, fade: { start: turn, end: turn + fades[count] }, last: true });
  shots.forEach((shot, i) => {
    const before = shots[i - 1];
    shot.layer = !before ? 0 : shot.fade ? 1 - before.layer : before.layer;
    shot.out = shots[i + 1]?.fade || null;
  });

  // Where shots look. Close ones: the picture's subjects, the most striking first, in turn (with only one, its sides
  // too). Wide ones: between the subjects before and after them, a little off the middle.
  const spots = (focus.length ? focus : [{ x: 0.5, y: 0.45, weight: 1 }]).slice(0, 3);
  if (spots.length === 1) {
    const [only] = spots;
    spots.push({ x: clamp(only.x + 0.15, 0.15, 0.85), y: only.y }, { x: clamp(only.x - 0.15, 0.15, 0.85), y: only.y });
  }
  // (The shot before the last is a close one: the last dissolves from it out to the whole picture.)
  const types = Array.from({ length: count }, (_, k) => (k === count - 1 ? "c" : kind.order[k % kind.order.length]));
  let closes = 0;
  const aims = types.map((type) => (type === "c" ? spots[closes++ % spots.length] : null));
  const subjectOf = (k) => {
    if (aims[k]) return aims[k];
    const near = [aims[k - 1], aims[k + 1]].filter(Boolean);
    if (!near.length) return { x: 0.5, y: 0.5 };
    const x = near.reduce((sum, spot) => sum + spot.x, 0) / near.length;
    const y = near.reduce((sum, spot) => sum + spot.y, 0) / near.length;
    return { x: lerp(0.5, x, 0.35), y: lerp(0.5, y, 0.35) };
  };
  const side = random() < 0.5 ? -1 : 1;
  const sign = (k) => (k % 2 ? -side : side);
  // Which way a shot travels: toward the next subject, so the eye is led on to it (one way and then the other when
  // it's the same one).
  const towards = (k) => {
    const here = subjectOf(k);
    const next = aims.slice(k + 1).find(Boolean) || spots[0];
    const dx = (next.x - here.x) * ratio;
    const dy = next.y - here.y;
    return Math.hypot(dx, dy) > 0.06 ? Math.atan2(dy, dx) : sign(k) > 0 ? 0 : Math.PI;
  };
  // How far in: louder shots further.
  const zoomIn = (range, k) => lerp(range[0], range[1], clamp((meanLoud(marks[k], marks[k + 1]) - 0.15) / 0.7, 0, 1));
  const aim = (spot, zoom, tilt = 0) => covered({ x: spot.x, y: spot.y, zoom, tilt }, ratio);
  // A shot's first and last pose: across `spot`, `travel` apart (a share of the view's width), the way that has room
  // for it nearest `angle` (radians: 0 to the right, a half pi down), at `zooms` and `tilts` (first and last).
  const across = (spot, zooms, tilts, travel, angle) => {
    const length = (travel * ratio) / Math.max(zooms[0], zooms[1]);
    let best = null;
    for (let j = 0; j < 8; j += 1) {
      const way = angle + (j * Math.PI) / 4;
      const dx = (Math.cos(way) * length) / ratio / 2;
      const dy = (Math.sin(way) * length) / 2;
      const a = covered({ x: spot.x - dx, y: spot.y - dy, zoom: zooms[0], tilt: tilts[0] }, ratio);
      const b = covered({ x: spot.x + dx, y: spot.y + dy, zoom: zooms[1], tilt: tilts[1] }, ratio);
      const score = Math.hypot((b.x - a.x) * ratio, b.y - a.y) * (1 - 0.3 * (Math.min(j, 8 - j) / 4));
      if (!best || score > best.score + 1e-9) best = { score, a, b };
    }
    return [best.a, best.b];
  };
  const run = (shot, t) => paced(shot.start, shot.end, t); // how far along a shot is: further where it's loud
  const travel = (a, b, ease) => (t) => covered(mix(a, b, ease(t)), ratio);
  const phases = [random(), random(), random(), random()].map((value) => value * 2 * Math.PI);

  // Calm music: a close shot pans slowly across its subject, pushing in a little (or, every other one, easing out); a
  // wide one eases out over the scene.
  function glideShot(k, shot) {
    if (types[k] === "c") {
      const z = zoomIn(kind.close, k);
      const zooms = aims.slice(0, k).filter(Boolean).length % 2 ? [z * 1.07, z] : [z, z * 1.07];
      const [a, b] = across(subjectOf(k), zooms, [0, 0], kind.pan, towards(k));
      return travel(a, b, (t) => run(shot, t));
    }
    const [a, b] = across(subjectOf(k), [kind.wide[1], kind.wide[0]], [0, 0], 0.08, towards(k));
    return travel(a, b, (t) => run(shot, t));
  }

  // Dreamy music: a close shot floats across its subject on a curve, swaying, and each dissolve drifts on through:
  // the shot going out keeps pushing in, and the one coming in settles from closer.
  function floatShot(k, shot) {
    const close = types[k] === "c";
    const z = zoomIn(kind.close, k);
    const zooms = close ? [z, z * 1.06] : [kind.wide[1], kind.wide[0]];
    const [a, b] = across(subjectOf(k), zooms, [0, 0], close ? kind.pan : 0.1, towards(k));
    const bend = 0.25 * sign(k);
    const sway = (close ? kind.tilt : kind.tilt / 2) * sign(k);
    return (t) => {
      const u = run(shot, t);
      const pose = mix(a, b, u);
      const arc = bend * Math.sin(Math.PI * u);
      pose.x -= (arc * (b.y - a.y)) / ratio;
      pose.y += arc * (b.x - a.x) * ratio;
      pose.tilt = sway * Math.sin((2 * Math.PI * (t - shot.start)) / (shot.end - shot.start));
      if (shot.fade) pose.zoom *= 1 + 0.07 * (1 - smoothstep(shot.fade.start, shot.fade.end, t));
      if (shot.out) pose.zoom *= 1 + 0.05 * smoothstep(shot.out.start, shot.out.end, t);
      return covered(pose, ratio);
    };
  }

  // Playful music: each shot pops in as its dissolve starts, from further out to a little past its subject and back,
  // tilted one way and then the other, then drifts in a touch until the next.
  function hopShot(k, shot) {
    const close = types[k] === "c";
    const z = zoomIn(close ? kind.close : kind.wide, k);
    const tilt = close ? sign(k) * kind.tilt * (0.6 + 0.4 * random()) : 0;
    const [land, drift] = across(subjectOf(k), [z, z * 1.025], [tilt, tilt], kind.pan, towards(k));
    const from = covered({ ...land, zoom: land.zoom * (close ? 0.84 : 0.93) }, ratio);
    const length = clamp(beat, 0.4, 0.6);
    const landed = shot.start + length;
    return (t) => covered(t < landed
      ? mix(from, land, easeOutBack(smoothstep(shot.start, landed, t)))
      : mix(land, drift, smoothstep(landed, shot.end, t)), ratio);
  }

  // Energetic music: a brisk pan across the picture, one way and then back the other, banking as it goes, and a push
  // in on the beat where the shot comes in.
  function sweepShot(k, shot) {
    const z = zoomIn(types[k] === "c" ? kind.close : kind.wide, k);
    const [a0, b0] = across(subjectOf(k), [z, z * 1.04], [0, 0], kind.pan, sign(k) > 0 ? 0 : Math.PI);
    const bank = (b0.x >= a0.x ? 1 : -1) * kind.tilt;
    const a = covered({ ...a0, tilt: bank }, ratio);
    const b = covered({ ...b0, tilt: bank }, ratio);
    const hit = marks[k];
    return (t) => {
      const pose = mix(a, b, soft(run(shot, t), 0.25));
      const since = t - hit;
      if (since > 0) pose.zoom *= 1 + 0.05 * (1 - Math.exp(-since / 0.08)) * Math.exp(-since / 0.6);
      return covered(pose, ratio);
    };
  }

  // Epic music: each shot starts close on its subject and pulls back, rising, the first ones closest.
  function riseShot(k, shot) {
    const p = count > 1 ? k / (count - 1) : 0;
    const zooms = [lerp(kind.close[1], kind.close[0], p), lerp(kind.wide[1], kind.wide[0], p)];
    const [a, b] = across(subjectOf(k), zooms, [0, 0], kind.pan, -Math.PI / 2);
    return travel(a, b, (t) => soft(run(shot, t), 0.3));
  }

  // Tense music: a slow, steady push in on each subject, the horizon tilted one way and then the other; the first
  // push comes straight in from the whole picture.
  function creepShot(k, shot) {
    if (k === 0) {
      const target = aim(subjectOf(0), zoomIn(kind.wide, 0), side * kind.tilt * 0.6);
      return (t) => (t <= first ? STILL : covered(mix(STILL, target, soft(paced(first, shot.end, t), 0.35)), ratio));
    }
    const tilt = sign(k) * kind.tilt;
    const zooms = [zoomIn([kind.close[0], kind.close[0] + 0.15], k), zoomIn([kind.close[1] - 0.25, kind.close[1]], k)];
    const [a, b] = across(subjectOf(k), zooms, [tilt * 0.8, tilt * 1.07], kind.pan, towards(k));
    return travel(a, b, (t) => run(shot, t));
  }

  // Spooky music: a close shot drifts across its subject, slowly turning and wandering, and in or out a little.
  function hauntShot(k, shot) {
    const close = types[k] === "c";
    const z = zoomIn(kind.close, k);
    const spin = (random() < 0.5 ? -1 : 1) * kind.tilt * (close ? 0.6 + 0.4 * random() : 0.4);
    const zooms = close ? [z, z * (random() < 0.5 ? 0.93 : 1.07)] : [kind.wide[1], kind.wide[0]];
    const [a, b] = across(subjectOf(k), zooms, [-spin, spin], close ? kind.pan : 0.08, random() * 2 * Math.PI);
    return (t) => {
      const pose = mix(a, b, run(shot, t));
      pose.x += 0.012 * (Math.sin((2 * Math.PI * t) / 7.3 + phases[2]) + 0.6 * Math.sin((2 * Math.PI * t) / 4.1 + phases[1]));
      pose.y += 0.012 * (Math.sin((2 * Math.PI * t) / 8.9 + phases[3]) + 0.6 * Math.sin((2 * Math.PI * t) / 5.3 + phases[0]));
      return covered(pose, ratio);
    };
  }

  // The last shot: from a little in back to the whole picture, coming to rest as the music ends. Epic music's starts
  // close on the main subject: the grand pull back, gathering pace with the music.
  function settleShot(shot) {
    const grand = style === "rise";
    const near = grand ? spots[0] : subjectOf(count - 1);
    const pull = grand ? 1 : 0.3;
    const from = covered({ x: lerp(0.5, near.x, pull), y: lerp(0.5, near.y, pull), zoom: kind.settle, tilt: 0 }, ratio);
    const ease = grand ? (t) => soft(paced(shot.start, end, t), 0.3)
      : (t) => 1 - (1 - clamp((t - shot.start) / (end - shot.start), 0, 1)) ** 2;
    return travel(from, STILL, ease);
  }

  const shoot = { glide: glideShot, float: floatShot, hop: hopShot, sweep: sweepShot, rise: riseShot, creep: creepShot,
    haunt: hauntShot }[style];
  for (const shot of shots) {
    if (shot.last) shot.pose = settleShot(shot);
    else if (shot.k === undefined) shot.pose = () => STILL;
    else shot.pose = shoot(shot.k, shot);
  }

  // A copy's pose: its shot's while that shows. Out of sight, the pose it last showed and then, halfway to its next
  // shot, that one's first (after its last shot, the whole picture): it's in place before it shows again.
  const layers = [0, 1].map((layer) => shots.filter((shot) => shot.layer === layer));
  const poseOn = (layer, t) => {
    let before = null;
    for (const shot of layers[layer]) {
      if (t < shot.start) {
        if (!before) return shot.pose(shot.start);
        return t < (before.end + shot.start) / 2 ? before.pose(before.end) : shot.pose(shot.start);
      }
      if (t <= shot.end) return shot.pose(t);
      before = shot;
    }
    if (!before) return STILL;
    return t < (before.end + end) / 2 ? before.pose(before.end) : STILL;
  };
  // On top of every shot, from the first dissolve until the last shot: the camera goes further in as the music grows
  // louder.
  const overall = meanLoud(first, end);
  const swellAt = (t) => 1 + kind.swell * 2 * (loudAt(t) - overall) * smoothstep(first, first + 2, t) * (1 - smoothstep(turn, end, t));
  const at = (t) => {
    if (!(t < end)) return RESTING;
    let current = shots[0];
    for (const shot of shots) if (shot.start <= t) current = shot;
    let shown = current.layer;
    if (current.fade && t < current.fade.end) {
      const u = (t - current.fade.start) / (current.fade.end - current.fade.start);
      const coming = kind.linger ? linger(u) : smoothstep(0, 1, u);
      shown = current.layer ? coming : 1 - coming;
    }
    const grow = swellAt(t);
    const view = (pose) => (grow === 1 ? pose : covered({ ...pose, zoom: pose.zoom * grow }, ratio));
    return { under: view(poseOn(0, t)), over: view(poseOn(1, t)), mix: shown };
  };
  return { style, start: hold, end, shots, at };
}

// The moves as the keyframes of the two copies' animations (Element.animate), over the whole music: their poses every
// 1/FPS second while they move, and how much the copy above shows. Before and after, the whole picture alone.
export function moveFrames(plan, duration, ratio) {
  const under = [];
  const over = [];
  const add = (t, view) => {
    const offset = clamp(t / duration, 0, 1);
    under.push({ offset, transform: cameraTransform(view.under, ratio) });
    over.push({ offset, transform: cameraTransform(view.over, ratio), opacity: Number(view.mix.toFixed(4)) });
  };
  const moving = plan.end > plan.start;
  add(0, moving ? plan.at(0) : RESTING);
  if (moving) {
    add(plan.start, plan.at(plan.start));
    for (let t = plan.start + 1 / FPS; t < plan.end; t += 1 / FPS) add(t, plan.at(t));
    add(plan.end, RESTING);
  }
  if (under[under.length - 1].offset < 1) add(duration, RESTING);
  return { under, over };
}
