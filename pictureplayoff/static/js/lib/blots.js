// Blot hunt: a picture hidden under tiles, for the wait while a round's pictures are painted. screens/pastime.js
// opens it in its window and draws everything around the board (the counters, the switch between uncovering
// and flagging, what the game says).
//
// A finished picture lies under a grid of frosted tiles, and paint blots hide under some of them. Uncover a
// tile and the picture shows through; a number on it says how many of the eight tiles around it hide a blot.
// Flag every blot (or uncover every other tile) and the grid washes away from the whole picture. Uncover a
// blot and it splats: the same picture again, with the blots somewhere else.
//
// The first tile uncovered is never a blot, nor is any tile around it, and no board needs a guess: the blots
// are laid again until a solver, starting from that first tile, uncovers the whole picture by reasoning alone.
//
// The board is two layers: the picture (an <img>) and a canvas over it with the tiles, the numbers and the
// flags. The canvas is drawn again when something changes, and runs frames only while something moves (tiles
// flying off, splats, the grid washing away). No text lives here, so the game needs no translating.
import { confetti, sfx, soundOn } from "./fx.js";
import { prefersReducedMotion } from "./util.js";

const DENSITY = 0.15;                     // the share of tiles hiding a blot
const SIDE = [8, 12];                     // tiles along the picture's longer side: at least, at most
const SHORT = 5;                          // ... and at least this many along the shorter one
const TILE = { touch: 38, fine: 44 };     // the smallest a tile may be on screen, in CSS pixels
const PAD = 10;                           // the board keeps this far from the edges of its window
const BLUR = 3;                           // the covered picture is drawn this many pixels a tile: a frosted blur
const DIM = 0.38;                         // the uncovered picture is darkened this much while playing, so numbers read
const HOLD_MS = 380;                      // a finger held on a tile this long flags it
const SLIP = 14;                          // CSS pixels a finger may move and still tap or hold its tile
const POP_MS = 230;                       // an uncovered tile flies off
const POP_STEP = 18;                      // ... ring after ring when an opening spreads
const POP_SPAN = 480;                     // ... the last ring at most this late
const FLAG_MS = 180;
const SPLAT_MS = 320;
const SPLAT_STEP = 40;                    // the other blots splat after the one uncovered, nearest first
const SPLAT_SPAN = 900;
const WASH_STEP = 42;                     // the grid washes away from the last tile: ms per tile of distance
const WASH_MS = 420;                      // ... each tile taking this long
const SOLVE_TRIES = 500;
const SOLVE_MS = 150;                     // time to find a board that needs no guess (then the last one will do)
const KEEP_HOURS = 12;                    // a saved game older than this starts afresh
const MAX_SPARKS = 160;

const DIGITS = ["", "1", "2", "3", "4", "5", "6", "7", "8"];
const NUMBER_COLORS = ["", "#5CC8FF", "#3BE38B", "#FF5E6C", "#B48CFF", "#FFB81C", "#2EE6D6", "#FF6B9D", "#F3F6FF"];
const PAINTS = ["#FF4757", "#FF6B9D", "#FFB81C", "#5CC8FF", "#3BE38B", "#B48CFF", "#2EE6D6"];

const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const easeOut = (p) => 1 - (1 - p) ** 3;
const easeBack = (p) => 1 + 2.7 * (p - 1) ** 3 + 1.7 * (p - 1) ** 2;

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.decoding = "async";
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error("The picture didn't load."));
    image.src = url;
  });
}

function roundRect(pen, x, y, w, h, radius) {
  const r = Math.min(radius, w / 2, h / 2);
  pen.beginPath();
  pen.moveTo(x + r, y);
  pen.arcTo(x + w, y, x + w, y + h, r);
  pen.arcTo(x + w, y + h, x, y + h, r);
  pen.arcTo(x, y + h, x, y, r);
  pen.arcTo(x, y, x + w, y, r);
  pen.closePath();
}

// The same numbers for the same seed: a blot's splat keeps its shape however often it's drawn.
function seeded(seed) {
  let value = seed >>> 0;
  return () => {
    value = (value + 0x6D2B79F5) >>> 0;
    let mix = Math.imul(value ^ (value >>> 15), value | 1);
    mix ^= mix + Math.imul(mix ^ (mix >>> 7), mix | 61);
    return ((mix ^ (mix >>> 14)) >>> 0) / 4294967296;
  };
}

// ------------------------------------------------------------------ the board
// Each tile's neighbours, sideways and corner to corner, on a board `cols` wide and `rows` high.
export function neighbours(cols, rows) {
  const around = [];
  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      const list = [];
      for (let dy = -1; dy <= 1; dy += 1) {
        for (let dx = -1; dx <= 1; dx += 1) {
          const x = col + dx;
          const y = row + dy;
          if ((dx || dy) && x >= 0 && y >= 0 && x < cols && y < rows) list.push(y * cols + x);
        }
      }
      around.push(list);
    }
  }
  return around;
}

// How many blots each tile touches.
export function countNear(blots, around) {
  const near = new Uint8Array(blots.length);
  for (let index = 0; index < blots.length; index += 1) {
    for (const next of around[index]) near[index] += blots[next];
  }
  return near;
}

// Does the board come out by reasoning alone, starting from `first`? The solver plays like a careful player:
// what a number says about the tiles around it, then what two numbers that share tiles say together, then
// how many blots are left. True when every tile without a blot gets uncovered.
export function solvable(blots, near, around, first, count) {
  const size = blots.length;
  const known = new Int8Array(size); // 0: not known yet, 1: uncovered, 2: a blot
  let safe = size - count;           // tiles without a blot still covered
  let found = 0;                     // blots known
  const reveal = (start) => {
    const stack = [start];
    while (stack.length) {
      const index = stack.pop();
      if (known[index]) continue;
      if (blots[index]) return false; // (only a wrong deduction gets here)
      known[index] = 1;
      safe -= 1;
      if (!near[index]) for (const next of around[index]) if (!known[next]) stack.push(next);
    }
    return true;
  };
  const mark = (index) => {
    if (known[index]) return;
    known[index] = 2;
    found += 1;
  };
  if (!reveal(first)) return false;
  while (safe > 0) {
    let progress = false;
    const rules = [];
    for (let index = 0; index < size; index += 1) {
      if (known[index] !== 1 || !near[index]) continue;
      const open = [];
      let need = near[index];
      for (const next of around[index]) {
        if (!known[next]) open.push(next);
        else if (known[next] === 2) need -= 1;
      }
      if (!open.length) continue;
      if (need === 0) {
        for (const next of open) if (!reveal(next)) return false;
        progress = true;
      } else if (need === open.length) {
        open.forEach(mark);
        progress = true;
      } else {
        rules.push({ open, need });
      }
    }
    if (progress) continue;
    // Two numbers that share tiles: how many blots the shared ones can hold, by the first number, can settle
    // the second number's other tiles.
    pairs: for (const a of rules) {
      const inA = new Set(a.open);
      for (const b of rules) {
        if (a === b) continue;
        let shared = 0;
        const own = [];
        for (const index of b.open) {
          if (inA.has(index)) shared += 1;
          else own.push(index);
        }
        if (!shared || !own.length) continue;
        const most = Math.min(shared, a.need);
        const least = Math.max(0, a.need - (a.open.length - shared));
        if (b.need - most >= own.length) {
          own.forEach(mark);
          progress = true;
          break pairs;
        }
        if (b.need - least <= 0) {
          for (const index of own) if (!reveal(index)) return false;
          progress = true;
          break pairs;
        }
      }
    }
    if (progress) continue;
    // The blots left over: none, or one under every tile still unknown.
    const unknown = [];
    for (let index = 0; index < size; index += 1) if (!known[index]) unknown.push(index);
    const left = count - found;
    if (left === 0) {
      for (const index of unknown) if (!reveal(index)) return false;
    } else if (left === unknown.length) {
      unknown.forEach(mark);
    } else {
      return false; // a guess would be needed
    }
  }
  return true;
}

// Where the blots go, once the first tile is known: never on it or around it, and on a board the solver can
// finish from there. When no such board turns up in time, the last one tried will do (it may need a guess).
export function layBlots(size, around, count, first) {
  const banned = new Set([first, ...around[first]]);
  const spots = [];
  for (let index = 0; index < size; index += 1) if (!banned.has(index)) spots.push(index);
  const total = Math.min(count, spots.length);
  const until = performance.now() + SOLVE_MS;
  let blots = null;
  let near = null;
  for (let tries = 0; tries < SOLVE_TRIES; tries += 1) {
    for (let index = 0; index < total; index += 1) { // the first `total` spots, shuffled
      const pick = index + Math.floor(Math.random() * (spots.length - index));
      [spots[index], spots[pick]] = [spots[pick], spots[index]];
    }
    blots = new Uint8Array(size);
    for (let index = 0; index < total; index += 1) blots[spots[index]] = 1;
    near = countNear(blots, around);
    if (solvable(blots, near, around, first, total) || performance.now() > until) break;
  }
  return { blots, near, count: total };
}

// ------------------------------------------------------------------- the game
// `saved`: a game kept from an earlier visit (snapshot()). `best`: the best times so far, by board size.
// `nextPicture()` resolves to the next picture to uncover ({ id, displayUrl, ... }) or null. `onChange(view)`
// is called whenever what's around the board should be drawn again.
export function createBlots({ saved = null, best = {}, nextPicture, onChange = () => {} }) {
  const coarse = Boolean(window.matchMedia?.("(pointer: coarse)").matches);

  const g = {
    status: "idle",     // idle (nothing loaded yet), loading, ready (no tile uncovered yet), playing, won, lost,
                        // empty (no picture could be loaded)
    picture: null, image: null, shape: 4 / 3,
    blur: null,         // the picture, a few pixels a tile (a small canvas)
    colors: [],         // a few of its colors, for the confetti
    cols: 0, rows: 0, size: 0,
    planned: 0,         // blots a fresh board gets
    count: 0,           // blots on this board
    around: [],         // each tile's neighbours
    blots: null,        // 1 where a blot hides: laid when the first tile is uncovered
    near: null,         // how many blots each tile touches
    open: null,         // 1 where the tile is uncovered
    flags: null,        // 1 where the tile is flagged
    opened: 0, flagged: 0,
    elapsed: 0,         // ms played on this board (the clock runs only while it's on screen)
    best: best && typeof best === "object" ? { ...best } : {},
    record: false,
    mode: "uncover",    // what a tap does: uncover, or flag
    hit: -1,            // the blot that splatted
    settled: true,      // the end of a board has finished playing out (the grid washing away, the splats)
  };

  let dom = null;       // { stage, card, board, picture, canvas } while the game is in its window
  let pen = null;
  let cover = null;     // every tile as it looks covered, drawn once for the board's size
  let rects = [];       // where each tile is on the canvas (device pixels)
  let unit = 1;         // device pixels in a CSS pixel
  let numberSize = 20;
  let numberFont = "";
  let place = null;     // where the board is on the page
  let frame = 0;
  let last = 0;
  let loads = 0;        // counts picture loads, so a late one is dropped
  let pending = null;   // a saved game to pick up the first time the window opens
  let loading = null;   // ... and while its picture loads, so closing then keeps it
  let input = coarse ? "touch" : "mouse";
  let cursor = 0;       // the tile the keys act on
  let hover = -1;       // the tile under the mouse
  let press = null;     // a pointer pressed on a tile: { id, index, x, y, at, held, timer, chord, mouse }
  let since = 0;        // when the clock last started (0 while it stands)
  let ticker = 0;
  let shownSecond = -1;
  let animUntil = 0;    // something moves until then
  let popAt = new Float64Array(0);   // when each uncovered tile starts flying off
  let flagAt = new Float64Array(0);  // when each flag was planted
  let splatAt = new Float64Array(0); // when each blot splats
  let washAt = 0;
  let washSpan = 0;
  let washDelay = new Float64Array(0);
  let washSparked = new Uint8Array(0);
  let lostAt = 0;
  let lostSpan = 0;
  let sparks = [];
  const splats = new Map();          // tile -> the shape of its splat
  const listeners = [];

  if (saved?.v === 1 && saved.picture && Date.now() - (Number(saved.at) || 0) < KEEP_HOURS * 3600000) pending = saved;

  const audible = () => soundOn();
  const still = () => prefersReducedMotion();
  const playable = () => g.status === "ready" || g.status === "playing";
  const sizeKey = () => `${g.cols}x${g.rows}:${g.count}`;

  // A short buzz on phones that have one (browsers only allow it once the page has been touched).
  function buzz(pattern) {
    if (input !== "touch" || navigator.userActivation?.hasBeenActive === false) return;
    try { navigator.vibrate?.(pattern); } catch { /* not allowed here */ }
  }

  // ------------------------------------------------------------- the clock
  // It runs while a board is being played on screen, and stops while the window is closed or the page hidden.
  const elapsedNow = () => g.elapsed + (since ? performance.now() - since : 0);

  function syncClock() {
    const run = g.status === "playing" && Boolean(dom) && !document.hidden;
    if (run && !since) since = performance.now();
    if (!run && since) {
      g.elapsed += performance.now() - since;
      since = 0;
    }
    if (run && !ticker) ticker = setInterval(() => { if (Math.floor(elapsedNow() / 1000) !== shownSecond) emit(); }, 250);
    if (!run && ticker) {
      clearInterval(ticker);
      ticker = 0;
    }
  }

  // ------------------------------------------------------------ what's around
  function view() {
    return {
      status: g.status === "idle" ? "loading" : g.status,
      left: g.count - g.flagged,
      time: elapsedNow(),
      best: g.best[sizeKey()] || 0,
      bests: g.best,
      record: g.record,
      mode: g.mode,
      touch: input === "touch",
      settled: g.settled,
      picture: g.picture,
    };
  }

  function emit() {
    syncClock();
    shownSecond = Math.floor(elapsedNow() / 1000);
    if (dom) {
      dom.board.classList.toggle("is-loading", !["ready", "playing", "won", "lost"].includes(g.status));
      dom.board.classList.toggle("is-live", playable());
      dom.board.classList.toggle("is-cleared", g.status === "won" && g.settled);
    }
    onChange(view());
  }

  const inProgress = () => g.status === "playing";

  // What's left of the game, to carry on with after a reload. A board that was lost, or not started yet,
  // keeps only its picture; an uncovered picture keeps nothing (the next one comes).
  function snapshot() {
    if (g.status === "loading") return loading;
    if (!g.picture || !["ready", "playing", "lost"].includes(g.status)) return null;
    const base = { v: 1, at: Date.now(), picture: g.picture };
    if (g.status !== "playing") return base;
    const marked = (list) => Array.from(list.keys()).filter((index) => list[index]);
    return {
      ...base, cols: g.cols, rows: g.rows, blots: marked(g.blots), open: marked(g.open), flags: marked(g.flags),
      time: Math.round(elapsedNow()),
    };
  }

  // ----------------------------------------------------------------- a board
  // How many tiles: as many as fit at a comfortable size along the picture's longer side, between 8 and 12.
  function gridFor(shape) {
    const box = dom?.stage.getBoundingClientRect();
    const width = (box?.width || window.innerWidth) - 2 * PAD;
    const height = (box?.height || window.innerHeight * 0.6) - 2 * PAD;
    const across = Math.max(1, Math.min(width, height * shape));
    const tiles = clamp(Math.floor(Math.max(across, across / shape) / (coarse ? TILE.touch : TILE.fine)), SIDE[0], SIDE[1]);
    if (shape >= 1) return { cols: tiles, rows: clamp(Math.round(tiles / shape), SHORT, tiles) };
    return { cols: clamp(Math.round(tiles * shape), SHORT, tiles), rows: tiles };
  }

  // A saved board that still makes sense: its tiles on the board, and no blot uncovered.
  function usableBoard(kept) {
    const { cols, rows } = kept || {};
    if (!Number.isInteger(cols) || !Number.isInteger(rows) || cols < 2 || rows < 2 || cols * rows > 900) return false;
    const size = cols * rows;
    const valid = (list) => Array.isArray(list) && list.every((index) => Number.isInteger(index) && index >= 0 && index < size);
    if (!valid(kept.blots) || !valid(kept.open) || !valid(kept.flags) || !kept.blots.length) return false;
    const blots = new Set(kept.blots);
    return blots.size === kept.blots.length && blots.size < size && !kept.open.some((index) => blots.has(index));
  }

  // The picture a few pixels a tile, drawn small in two steps (one big step skips most of the picture).
  function prepareBlur(image) {
    const step = document.createElement("canvas");
    step.width = 192;
    step.height = Math.max(1, Math.round(192 / g.shape));
    const half = step.getContext("2d");
    half.imageSmoothingQuality = "high";
    half.drawImage(image, 0, 0, step.width, step.height);
    const small = document.createElement("canvas");
    small.width = g.cols * BLUR;
    small.height = g.rows * BLUR;
    const art = small.getContext("2d", { willReadFrequently: true });
    art.imageSmoothingQuality = "high";
    art.drawImage(step, 0, 0, small.width, small.height);
    step.width = 0; // iPhones keep a canvas's memory until it's emptied
    g.colors = [];
    try {
      const data = art.getImageData(0, 0, small.width, small.height).data;
      for (let k = 0; k < 6; k += 1) {
        const at = Math.floor(((k + 0.5) / 6) * (data.length / 4)) * 4;
        g.colors.push(`rgb(${data[at]}, ${data[at + 1]}, ${data[at + 2]})`);
      }
    } catch { /* the confetti keeps its own colors */ }
    if (g.blur) g.blur.width = 0;
    g.blur = small;
  }

  function setGrid(cols, rows) {
    Object.assign(g, { cols, rows, size: cols * rows, around: neighbours(cols, rows) });
    g.planned = Math.max(1, Math.round(g.size * DENSITY));
    cursor = Math.floor(rows / 2) * cols + Math.floor(cols / 2);
    splats.clear();
  }

  // Every tile covered, no blot laid yet (they're laid around the first tile uncovered).
  function fresh() {
    Object.assign(g, {
      status: "ready", blots: null, near: null, open: new Uint8Array(g.size), flags: new Uint8Array(g.size),
      opened: 0, flagged: 0, count: g.planned, elapsed: 0, record: false, mode: "uncover", hit: -1, settled: true,
    });
    since = 0;
    popAt = new Float64Array(g.size);
    flagAt = new Float64Array(g.size);
    splatAt = new Float64Array(g.size);
    washDelay = new Float64Array(g.size);
    washSparked = new Uint8Array(g.size);
    sparks = [];
    animUntil = 0;
  }

  function restore(kept) {
    g.blots = new Uint8Array(g.size);
    for (const index of kept.blots) g.blots[index] = 1;
    g.count = kept.blots.length;
    g.near = countNear(g.blots, g.around);
    for (const index of kept.open) {
      if (g.open[index]) continue;
      g.open[index] = 1;
      g.opened += 1;
    }
    for (const index of kept.flags) {
      if (g.open[index] || g.flags[index]) continue;
      g.flags[index] = 1;
      g.flagged += 1;
    }
    g.elapsed = Math.max(0, Number(kept.time) || 0);
    g.status = "playing";
  }

  function startLevel(picture, image, kept) {
    g.picture = picture;
    g.image = image;
    g.shape = clamp(image.naturalWidth / image.naturalHeight || 4 / 3, 0.4, 3);
    const board = kept && usableBoard(kept) ? kept : null;
    const grid = board || gridFor(g.shape);
    setGrid(grid.cols, grid.rows);
    prepareBlur(image);
    fresh();
    if (board) restore(board);
    if (dom) {
      dom.picture.src = image.src;
      fit();
    }
    emit();
    wake();
  }

  // The next picture: the one a saved game was on, else a new one. A picture that's gone (its game was
  // deleted) is passed over.
  async function loadLevel(kept = null) {
    loads += 1;
    const mine = loads;
    loading = kept;
    g.status = "loading";
    g.settled = true;
    emit();
    draw();
    for (let attempt = 0; attempt < 4; attempt += 1) {
      const again = attempt === 0 && kept?.picture ? kept : null;
      let picture = again?.picture || null;
      if (!picture) {
        try { picture = await nextPicture(); } catch { picture = null; }
      }
      if (mine !== loads) return;
      if (!picture) break;
      try {
        const image = await loadImage(picture.displayUrl || picture.imageUrl);
        if (mine !== loads) return;
        loading = null;
        startLevel(picture, image, again);
        return;
      } catch { /* on to another picture */ }
    }
    if (mine !== loads) return;
    loading = null;
    g.status = "empty";
    emit();
  }

  // ------------------------------------------------------------------ playing
  const distance = (a, b) => Math.hypot((a % g.cols) - (b % g.cols), Math.floor(a / g.cols) - Math.floor(b / g.cols));

  // Uncover tiles; around a tile that touches no blot, every tile around it goes too. An opening spreads ring
  // by ring, each ring flying off a moment after the one before.
  function spread(starts) {
    const now = performance.now();
    const queue = starts.map((index) => [index, 0]);
    let count = 0;
    for (let at = 0; at < queue.length; at += 1) {
      const [index, ring] = queue[at];
      if (g.open[index] || g.flags[index] || g.blots[index]) continue;
      g.open[index] = 1;
      g.opened += 1;
      count += 1;
      if (!still()) {
        popAt[index] = now + Math.min(ring * POP_STEP, POP_SPAN);
        animUntil = Math.max(animUntil, popAt[index] + POP_MS);
      }
      if (!g.near[index]) for (const next of g.around[index]) if (!g.open[next] && !g.flags[next]) queue.push([next, ring + 1]);
    }
    return count;
  }

  const allUncovered = () => g.opened >= g.size - g.count;
  const flaggedRight = () => g.flagged === g.count && g.flags.every((flag, index) => !flag || g.blots[index]);

  function uncover(index) {
    if (!playable() || g.open[index] || g.flags[index]) return;
    if (!g.blots) {
      Object.assign(g, layBlots(g.size, g.around, g.planned, index));
      g.status = "playing";
    }
    if (g.blots[index]) {
      lose(index);
      return;
    }
    const count = spread([index]);
    if (audible()) sfx.uncover(count);
    if (allUncovered()) win(index);
    else emit();
    wake();
  }

  // A number whose blots are all flagged: every other tile around it is uncovered at once.
  function chord(index) {
    if (!playable() || !g.blots || !g.open[index] || !g.near[index]) return;
    let flags = 0;
    const covered = [];
    for (const next of g.around[index]) {
      if (g.flags[next]) flags += 1;
      else if (!g.open[next]) covered.push(next);
    }
    if (!covered.length || flags !== g.near[index]) return;
    const blot = covered.find((next) => g.blots[next]);
    if (blot !== undefined) {
      lose(blot);
      return;
    }
    const count = spread(covered);
    if (audible()) sfx.uncover(count);
    if (allUncovered()) win(index);
    else emit();
    wake();
  }

  function flag(index) {
    if (!playable() || g.open[index]) return;
    const on = !g.flags[index];
    g.flags[index] = on ? 1 : 0;
    g.flagged += on ? 1 : -1;
    if (on && !still()) {
      flagAt[index] = performance.now();
      animUntil = Math.max(animUntil, flagAt[index] + FLAG_MS);
    }
    buzz(on ? 14 : 8);
    if (audible()) sfx.flag(on);
    // Every blot flagged, and nothing else: that's a win too (taking a wrong flag down can be the last step).
    if (g.blots && flaggedRight()) win(index);
    else emit();
    wake();
  }

  // What a tap or a click does: what the switch says. On an uncovered number it clears around it.
  function tap(index) {
    if (g.open[index]) {
      if (g.mode === "uncover") chord(index);
      return;
    }
    if (g.mode === "flag") flag(index);
    else uncover(index);
  }

  function burst(index, colors, count) {
    if (still() || !rects[index]) return;
    const rect = rects[index];
    for (let k = 0; k < count && sparks.length < MAX_SPARKS; k += 1) {
      const angle = Math.random() * Math.PI * 2;
      const push = (70 + Math.random() * 230) * unit;
      const life = 420 + Math.random() * 420;
      sparks.push({
        x: rect.x + rect.w / 2, y: rect.y + rect.h / 2, vx: Math.cos(angle) * push, vy: Math.sin(angle) * push - 110 * unit,
        size: (3 + Math.random() * 4) * unit, color: colors[k % colors.length], life, max: life,
      });
    }
  }

  function shake() {
    if (still() || !dom) return;
    dom.board.animate?.(
      [{ transform: "translate(0, 0)" }, { transform: "translate(8px, -3px)" }, { transform: "translate(-7px, 4px)" },
        { transform: "translate(4px, -2px)" }, { transform: "translate(0, 0)" }],
      { duration: 320, easing: "ease-out" },
    );
  }

  // A blot uncovered: it splats, then every other blot does too, nearest first. Flags in the wrong place
  // are crossed out.
  function lose(index) {
    const now = performance.now();
    Object.assign(g, { status: "lost", hit: index, settled: still() });
    lostAt = now;
    let latest = 0;
    for (let at = 0; at < g.size; at += 1) {
      if (!g.blots[at] || (g.flags[at] && at !== index)) continue;
      const delay = at === index ? 0 : Math.min(120 + distance(index, at) * SPLAT_STEP, SPLAT_SPAN);
      splatAt[at] = now + delay;
      latest = Math.max(latest, delay);
    }
    lostSpan = latest + SPLAT_MS + 200;
    animUntil = Math.max(animUntil, now + lostSpan);
    shake();
    buzz([30, 50, 70]);
    if (audible()) sfx.splat();
    emit();
    wake();
  }

  // Every blot found: the grid washes away from the last tile, and the whole picture is left.
  function win(origin) {
    const now = performance.now();
    g.status = "won";
    syncClock();
    for (let at = 0; at < g.size; at += 1) {
      if (!g.blots[at] || g.flags[at]) continue;
      g.flags[at] = 1;
      g.flagged += 1;
    }
    // A best time is news when the clock shows less than before (not a few milliseconds less).
    const time = Math.round(g.elapsed);
    const key = sizeKey();
    const before = g.best[key] > 0 ? g.best[key] : 0;
    g.record = !before || Math.floor(time / 1000) < Math.floor(before / 1000);
    if (!before || time < before) g.best[key] = time;
    washAt = now;
    let far = 0;
    for (let at = 0; at < g.size; at += 1) {
      washDelay[at] = distance(origin, at) * WASH_STEP;
      far = Math.max(far, washDelay[at]);
    }
    washSpan = far + WASH_MS;
    washSparked.fill(0);
    g.settled = false;
    if (still()) {
      settleWin();
      return;
    }
    animUntil = Math.max(animUntil, now + washSpan);
    if (audible()) sfx.wash(washSpan / 1000);
    emit();
    wake();
  }

  function settleWin() {
    if (g.settled) return;
    g.settled = true;
    if (audible()) sfx.fanfare();
    buzz([20, 40, 20]);
    confetti({ colors: [...g.colors, "#FFB81C", "#F3F6FF"], count: 110 });
    emit();
  }

  // After an uncovered picture: the next one. After a splat: another picture, if the player would rather.
  function next() {
    if (!["won", "lost", "empty"].includes(g.status)) return;
    loadLevel();
  }

  // After a splat: the same picture, every tile covered again, the blots laid anew.
  function again() {
    if (g.status !== "lost") return;
    fresh();
    emit();
    wake();
  }

  function setMode(mode) {
    if ((mode !== "uncover" && mode !== "flag") || g.mode === mode) return;
    g.mode = mode;
    emit();
  }

  // --------------------------------------------------------------- the layers
  function resize(canvas, width, height) {
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
  }

  // Where each tile is on the canvas, and how big its number is.
  function measure() {
    rects = [];
    if (!dom || !g.cols) return;
    const { width, height } = dom.canvas;
    for (let index = 0; index < g.size; index += 1) {
      const col = index % g.cols;
      const row = (index - col) / g.cols;
      const x = Math.round((col * width) / g.cols);
      const y = Math.round((row * height) / g.rows);
      rects.push({ x, y, w: Math.round(((col + 1) * width) / g.cols) - x, h: Math.round(((row + 1) * height) / g.rows) - y });
    }
    numberSize = Math.round(Math.min(width / g.cols, height / g.rows) * 0.66);
    numberFont = `700 ${numberSize}px 'PP Display', 'Arial Narrow', sans-serif`;
  }

  // Every tile as it looks covered: the picture blurred and tinted night blue, each tile lit along its top
  // and left edges and shaded along the others, like glass. Drawn once for the board's size; the board
  // copies a tile from it wherever one is still covered.
  function paintCover() {
    if (!cover || !g.blur || !rects.length) return;
    const { width, height } = dom.canvas;
    resize(cover, width, height);
    const art = cover.getContext("2d");
    art.setTransform(1, 0, 0, 1, 0, 0);
    art.fillStyle = "#0B1A45";
    art.fillRect(0, 0, width, height);
    art.imageSmoothingEnabled = true;
    art.imageSmoothingQuality = "high";
    art.drawImage(g.blur, 0, 0, width, height);
    art.fillStyle = "rgba(11, 26, 69, 0.6)";
    art.fillRect(0, 0, width, height);
    const gap = Math.max(1, Math.round(unit * 1.2));
    for (const { x, y, w, h } of rects) {
      const edge = Math.max(1, Math.round(Math.min(w, h) * 0.065));
      const sheen = art.createLinearGradient(0, y, 0, y + h);
      sheen.addColorStop(0, "rgba(255, 255, 255, 0.2)");
      sheen.addColorStop(0.45, "rgba(255, 255, 255, 0.04)");
      sheen.addColorStop(1, "rgba(0, 0, 0, 0.16)");
      art.fillStyle = sheen;
      art.fillRect(x, y, w, h);
      art.fillStyle = "rgba(255, 255, 255, 0.26)";
      art.fillRect(x, y, w, edge);
      art.fillRect(x, y, edge, h);
      art.fillStyle = "rgba(0, 0, 0, 0.34)";
      art.fillRect(x, y + h - edge, w, edge);
      art.fillRect(x + w - edge, y, edge, h);
      art.fillStyle = "#040A1E";
      art.fillRect(x + w - gap, y, gap, h);
      art.fillRect(x, y + h - gap, w, gap);
    }
  }

  // Fit the board into its window: as big as it goes, the picture's own shape.
  function fit() {
    if (!dom) return;
    const box = dom.stage.getBoundingClientRect();
    if (!box.width || !box.height) return;
    const width = Math.max(1, Math.floor(Math.min(box.width - 2 * PAD, (box.height - 2 * PAD) * g.shape)));
    const height = Math.max(1, Math.floor(width / g.shape));
    dom.board.style.width = `${width}px`;
    dom.board.style.height = `${height}px`;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    resize(dom.canvas, Math.round(width * ratio), Math.round(height * ratio));
    unit = dom.canvas.width / width;
    place = dom.board.getBoundingClientRect();
    measure();
    paintCover();
    draw();
  }

  function drawTile(rect, look = "") {
    pen.drawImage(cover, rect.x, rect.y, rect.w, rect.h, rect.x, rect.y, rect.w, rect.h);
    if (!look) return;
    pen.fillStyle = look === "pushed" ? "rgba(3, 8, 24, 0.42)" : "rgba(255, 255, 255, 0.13)";
    pen.fillRect(rect.x, rect.y, rect.w, rect.h);
  }

  // An uncovered tile flies off: smaller, fainter, a little up and turned.
  function flyOff(index, rect, p) {
    const eased = easeOut(p);
    const scale = 1 - 0.45 * eased;
    pen.save();
    pen.globalAlpha = 1 - p;
    pen.translate(rect.x + rect.w / 2, rect.y + rect.h / 2 - rect.h * 0.2 * eased);
    pen.rotate((index % 2 ? 1 : -1) * 0.35 * eased);
    pen.scale(scale, scale);
    pen.drawImage(cover, rect.x, rect.y, rect.w, rect.h, -rect.w / 2, -rect.h / 2, rect.w, rect.h);
    pen.restore();
  }

  // The grid washing away: a covered tile (with its flag) lifts, flashes and fades.
  function lift(index, rect, p) {
    const scale = 1 + 0.16 * easeOut(p);
    const box = { x: -rect.w / 2, y: -rect.h / 2, w: rect.w, h: rect.h };
    pen.save();
    pen.globalAlpha = 1 - p;
    pen.translate(rect.x + rect.w / 2, rect.y + rect.h / 2);
    pen.scale(scale, scale);
    pen.drawImage(cover, rect.x, rect.y, rect.w, rect.h, box.x, box.y, box.w, box.h);
    pen.fillStyle = `rgba(255, 226, 160, ${0.55 * Math.sin(Math.PI * p)})`;
    pen.fillRect(box.x, box.y, box.w, box.h);
    if (g.flags[index]) drawFlag(box, 1);
    pen.restore();
  }

  // A flag: a white pole, an amber banner, a dark foot (drawn in a 24-unit box around the tile's middle).
  function drawFlag(rect, grow) {
    const size = Math.min(rect.w, rect.h) * 0.8 * grow;
    pen.save();
    pen.translate(rect.x + rect.w / 2, rect.y + rect.h / 2);
    pen.scale(size / 24, size / 24);
    pen.lineCap = "round";
    pen.lineJoin = "round";
    pen.fillStyle = "rgba(3, 8, 24, 0.9)";
    roundRect(pen, -7.5, 6.2, 11, 3.2, 1.6);
    pen.fill();
    pen.beginPath();
    pen.moveTo(-3, -8.5);
    pen.lineTo(-3, 7);
    pen.strokeStyle = "rgba(3, 8, 24, 0.9)";
    pen.lineWidth = 3.6;
    pen.stroke();
    pen.strokeStyle = "#F3F6FF";
    pen.lineWidth = 1.8;
    pen.stroke();
    pen.beginPath();
    pen.moveTo(-2.2, -9);
    pen.lineTo(8.5, -4.6);
    pen.lineTo(-2.2, -0.2);
    pen.closePath();
    pen.strokeStyle = "rgba(3, 8, 24, 0.9)";
    pen.lineWidth = 2.4;
    pen.stroke();
    pen.fillStyle = "#FFB81C";
    pen.fill();
    pen.restore();
  }

  function flagGrow(index, now) {
    if (!flagAt[index]) return 1;
    const p = (now - flagAt[index]) / FLAG_MS;
    if (p >= 1) {
      flagAt[index] = 0;
      return 1;
    }
    return 1 + 0.35 * (1 - easeOut(clamp(p, 0, 1)));
  }

  // A flag where no blot was: crossed out.
  function drawCross(rect) {
    const size = Math.min(rect.w, rect.h);
    const m = size * 0.2;
    pen.lineCap = "round";
    pen.beginPath();
    pen.moveTo(rect.x + m, rect.y + m);
    pen.lineTo(rect.x + rect.w - m, rect.y + rect.h - m);
    pen.moveTo(rect.x + rect.w - m, rect.y + m);
    pen.lineTo(rect.x + m, rect.y + rect.h - m);
    pen.strokeStyle = "rgba(3, 8, 24, 0.9)";
    pen.lineWidth = Math.max(3, size * 0.16);
    pen.stroke();
    pen.strokeStyle = "#FF4757";
    pen.lineWidth = Math.max(2, size * 0.09);
    pen.stroke();
  }

  // A blot's splat: a lumpy blob of paint with a few drops around it, in one of the game's colors.
  function splatShape(index) {
    const random = seeded(index * 7919 + 17);
    const lumps = 9 + Math.floor(random() * 4);
    const points = [];
    for (let k = 0; k < lumps; k += 1) {
      const angle = (k / lumps) * Math.PI * 2 + random() * 0.35;
      const reach = random() < 0.3 ? 1.05 + random() * 0.3 : 0.62 + random() * 0.3;
      points.push([Math.cos(angle) * reach, Math.sin(angle) * reach]);
    }
    const mid = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    const path = new Path2D();
    const start = mid(points[lumps - 1], points[0]);
    path.moveTo(start[0], start[1]);
    for (let k = 0; k < lumps; k += 1) {
      const to = mid(points[k], points[(k + 1) % lumps]);
      path.quadraticCurveTo(points[k][0], points[k][1], to[0], to[1]);
    }
    path.closePath();
    const drops = [];
    for (let k = 0, count = 3 + Math.floor(random() * 3); k < count; k += 1) {
      const angle = random() * Math.PI * 2;
      const reach = 1.2 + random() * 0.45;
      drops.push({ x: Math.cos(angle) * reach, y: Math.sin(angle) * reach, r: 0.08 + random() * 0.1 });
    }
    return { path, drops, turn: random() * Math.PI * 2, color: PAINTS[Math.floor(random() * PAINTS.length)] };
  }

  function fillSplat(shape) {
    pen.fill(shape.path);
    for (const drop of shape.drops) {
      pen.beginPath();
      pen.arc(drop.x, drop.y, drop.r, 0, Math.PI * 2);
      pen.fill();
    }
  }

  function drawSplat(index, factor) {
    if (factor <= 0) return;
    let shape = splats.get(index);
    if (!shape) {
      shape = splatShape(index);
      splats.set(index, shape);
    }
    const rect = rects[index];
    const radius = Math.min(rect.w, rect.h) * factor;
    pen.save();
    pen.translate(rect.x + rect.w / 2, rect.y + rect.h / 2);
    pen.scale(radius, radius);
    pen.save();
    pen.rotate(shape.turn);
    pen.translate(0.06, 0.1);
    pen.fillStyle = "rgba(3, 8, 24, 0.5)";
    fillSplat(shape);
    pen.translate(-0.06, -0.1);
    pen.fillStyle = shape.color;
    fillSplat(shape);
    pen.restore();
    pen.fillStyle = "rgba(255, 255, 255, 0.34)";
    pen.beginPath();
    pen.ellipse(-0.3, -0.3, 0.24, 0.12, -0.65, 0, Math.PI * 2);
    pen.fill();
    pen.restore();
  }

  function splatGrow(index, now) {
    if (still() || g.settled) return 1;
    const p = (now - splatAt[index]) / SPLAT_MS;
    return p <= 0 ? 0 : easeBack(Math.min(1, p));
  }

  function drawNumber(count, rect) {
    const x = rect.x + rect.w / 2;
    const y = rect.y + rect.h / 2 + numberSize * 0.04;
    pen.lineWidth = numberSize * 0.2;
    pen.strokeStyle = "rgba(4, 10, 30, 0.9)";
    pen.strokeText(DIGITS[count], x, y);
    pen.fillStyle = NUMBER_COLORS[count];
    pen.fillText(DIGITS[count], x, y);
  }

  // The covered tiles a press pushes in: the one under it or, on a number, the covered ones around it.
  function pushedTiles() {
    if (!press || press.held || press.index < 0 || !playable()) return null;
    const index = press.index;
    if (!g.open[index]) return g.flags[index] ? null : [index];
    if ((g.mode !== "uncover" && !press.chord) || !g.near?.[index]) return null;
    return g.around[index].filter((next) => !g.open[next] && !g.flags[next]);
  }

  // A finger held on a tile: a ring fills around it until the flag goes up.
  function drawHold(now) {
    if (!press?.timer || press.index < 0) return;
    const p = clamp((now - press.at - 90) / (HOLD_MS - 90), 0, 1);
    if (p <= 0) return;
    const rect = rects[press.index];
    const x = rect.x + rect.w / 2;
    const y = rect.y + rect.h / 2;
    const radius = Math.max(Math.min(rect.w, rect.h) * 0.75, 30 * unit); // around the fingertip
    pen.lineCap = "round";
    pen.lineWidth = 5 * unit;
    pen.strokeStyle = "rgba(3, 8, 24, 0.7)";
    pen.beginPath();
    pen.arc(x, y, radius, 0, Math.PI * 2);
    pen.stroke();
    pen.strokeStyle = "#FFB81C";
    pen.beginPath();
    pen.arc(x, y, radius, -Math.PI / 2, -Math.PI / 2 + p * Math.PI * 2);
    pen.stroke();
  }

  function drawCursor() {
    if (input !== "keys" || !playable() || !rects[cursor]) return;
    const rect = rects[cursor];
    const line = Math.max(2, Math.round(3 * unit));
    pen.strokeStyle = "#FFB81C";
    pen.lineWidth = line;
    roundRect(pen, rect.x + line / 2, rect.y + line / 2, rect.w - line, rect.h - line, 6 * unit);
    pen.stroke();
  }

  function drawSparks() {
    for (const spark of sparks) {
      pen.globalAlpha = Math.min(1, (spark.life / spark.max) * 1.5);
      pen.fillStyle = spark.color;
      pen.fillRect(spark.x - spark.size / 2, spark.y - spark.size / 2, spark.size, spark.size);
    }
    pen.globalAlpha = 1;
  }

  const washed = (index, now) => clamp((now - washAt - washDelay[index]) / WASH_MS, 0, 1);

  // The canvas over the picture: the uncovered part darkened a little (washing away at the end), lines between
  // the uncovered tiles and their numbers, then every tile still covered with its flag (or, after a splat, its
  // blot), then whatever moves.
  function draw(now = performance.now()) {
    if (!pen) return;
    const { width, height } = dom.canvas;
    pen.setTransform(1, 0, 0, 1, 0, 0);
    pen.globalAlpha = 1;
    pen.clearRect(0, 0, width, height);
    if (!rects.length || !g.open || !["ready", "playing", "won", "lost"].includes(g.status)) return;
    const washing = g.status === "won";
    if (washing && g.settled) {
      drawSparks();
      return;
    }
    const line = Math.max(1, Math.round(unit));
    if (!washing) {
      pen.fillStyle = `rgba(5, 12, 34, ${DIM})`;
      pen.fillRect(0, 0, width, height);
    }
    pen.font = numberFont;
    pen.textAlign = "center";
    pen.textBaseline = "middle";
    pen.lineJoin = "round";
    for (let index = 0; index < g.size; index += 1) {
      if (!g.open[index]) continue;
      const rect = rects[index];
      const fade = washing ? 1 - washed(index, now) : 1;
      if (fade <= 0) continue;
      if (washing) {
        pen.globalAlpha = 1;
        pen.fillStyle = `rgba(5, 12, 34, ${DIM * fade})`;
        pen.fillRect(rect.x, rect.y, rect.w, rect.h);
      }
      pen.globalAlpha = fade;
      pen.fillStyle = "rgba(3, 8, 24, 0.55)";
      pen.fillRect(rect.x + rect.w - line, rect.y, line, rect.h);
      pen.fillRect(rect.x, rect.y + rect.h - line, rect.w, line);
      const count = g.near[index];
      if (!count) continue;
      const shown = popAt[index] ? clamp((now - popAt[index]) / POP_MS, 0, 1) : 1;
      if (shown <= 0) continue;
      pen.globalAlpha = fade * shown;
      drawNumber(count, rect);
    }
    pen.globalAlpha = 1;
    const pushed = pushedTiles();
    for (let index = 0; index < g.size; index += 1) {
      const rect = rects[index];
      if (g.open[index]) {
        const start = popAt[index];
        if (!start) continue;
        const p = (now - start) / POP_MS;
        if (p >= 1) popAt[index] = 0;
        else if (p <= 0) drawTile(rect);
        else flyOff(index, rect, p);
        continue;
      }
      if (index === g.hit) {
        pen.fillStyle = "rgba(255, 71, 87, 0.62)";
        pen.fillRect(rect.x, rect.y, rect.w, rect.h);
        continue;
      }
      if (washing) {
        const p = washed(index, now);
        if (p >= 1) continue;
        if (p > 0) {
          lift(index, rect, p);
          continue;
        }
      }
      drawTile(rect, pushed?.includes(index) ? "pushed" : index === hover && !press && playable() ? "lit" : "");
      if (g.flags[index]) {
        drawFlag(rect, flagGrow(index, now));
        if (g.status === "lost" && !g.blots[index]) drawCross(rect);
      } else if (g.status === "lost" && g.blots[index]) {
        drawSplat(index, 0.4 * splatGrow(index, now));
      }
    }
    if (g.status === "lost" && g.hit >= 0) drawSplat(g.hit, 0.62 * splatGrow(g.hit, now));
    drawCursor();
    drawHold(now);
    drawSparks();
  }

  // ----------------------------------------------------------------- the loop
  function moveSparks(dt) {
    for (const spark of sparks) {
      spark.vy += 900 * unit * dt;
      spark.x += spark.vx * dt;
      spark.y += spark.vy * dt;
      spark.life -= dt * 1000;
    }
    sparks = sparks.filter((spark) => spark.life > 0);
  }

  const animating = (now) => now < animUntil || sparks.length > 0 || Boolean(press?.timer)
    || ((g.status === "won" || g.status === "lost") && !g.settled);

  function tick(now) {
    frame = 0;
    if (!dom) return;
    const dt = last ? Math.min((now - last) / 1000, 0.05) : 0;
    last = now;
    moveSparks(dt);
    if (g.status === "won" && !g.settled) {
      // Each blot gives off a few sparks as the wave reaches it.
      for (let index = 0; index < g.size; index += 1) {
        if (!g.blots[index] || washSparked[index] || washed(index, now) <= 0) continue;
        washSparked[index] = 1;
        burst(index, ["#FFB81C", "#F3F6FF", splats.get(index)?.color || "#FFE2A0"], 9);
      }
      if (now >= washAt + washSpan) settleWin();
    }
    if (g.status === "lost" && !g.settled && now >= lostAt + lostSpan) {
      g.settled = true;
      emit();
    }
    draw(now);
    if (animating(now)) frame = requestAnimationFrame(tick);
    else last = 0;
  }

  function wake() {
    if (!dom || frame) return;
    frame = requestAnimationFrame(tick);
  }

  // -------------------------------------------------------------------- input
  function noteInput(kind) {
    if (input === kind) return;
    input = kind;
    emit();
  }

  function tileAt(event) {
    if (!place || !g.cols) return -1;
    const x = (event.clientX - place.left) / place.width;
    const y = (event.clientY - place.top) / place.height;
    if (x < 0 || y < 0 || x >= 1 || y >= 1) return -1;
    return Math.floor(y * g.rows) * g.cols + Math.floor(x * g.cols);
  }

  function setHover(index) {
    if (hover === index) return;
    hover = index;
    wake();
  }

  function cancelPress() {
    if (!press) return;
    clearTimeout(press.timer);
    press = null;
    wake();
  }

  // Held long enough: the flag goes up (or comes down), and letting go does nothing more.
  function hold() {
    if (!press || press.held) return;
    press.timer = 0;
    press.held = true;
    flag(press.index);
  }

  // A tap or a click acts when it's let go, on the tile it started on. A finger held still flags; a right
  // click (or Ctrl and click) flags at once, a middle click clears around a number.
  function onPointerDown(event) {
    if (event.target.closest?.("button, a")) return;
    const mouse = event.pointerType === "mouse";
    if (dom) place = dom.board.getBoundingClientRect();
    const index = tileAt(event);
    if (index < 0 || !playable() || (mouse && event.button > 2)) return;
    event.preventDefault();
    noteInput(mouse ? "mouse" : "touch");
    if (press) return; // a second finger changes nothing
    if (mouse && (event.button === 2 || (event.button === 0 && event.ctrlKey))) {
      flag(index);
      return;
    }
    press = { id: event.pointerId, index, x: event.clientX, y: event.clientY, at: performance.now(), held: false, timer: 0, chord: event.button === 1, mouse };
    try { dom.stage.setPointerCapture(event.pointerId); } catch { /* it's gone already */ }
    if (!mouse && !g.open[index]) press.timer = setTimeout(hold, HOLD_MS);
    wake();
  }

  function onPointerMove(event) {
    if (event.pointerType === "mouse" && !press) {
      setHover(tileAt(event));
      return;
    }
    if (!press || event.pointerId !== press.id || press.held) return;
    if (press.mouse) {
      // Like a button: the press follows the mouse, and acts on the tile it's let go over.
      const index = tileAt(event);
      if (index !== press.index) {
        press.index = index;
        wake();
      }
    } else if (Math.hypot(event.clientX - press.x, event.clientY - press.y) > SLIP) {
      // The finger slid away: no tap, no hold.
      clearTimeout(press.timer);
      press.timer = 0;
      press.index = -1;
      wake();
    }
  }

  function onPointerUp(event) {
    if (!press || event.pointerId !== press.id) return;
    const { index, held, chord: clearing } = press;
    clearTimeout(press.timer);
    press = null;
    if (held || index < 0 || !playable()) {
      wake();
      return;
    }
    if (clearing) chord(index);
    else tap(index);
    wake();
  }

  function onPointerCancel(event) {
    if (press && event.pointerId === press.id) cancelPress();
  }

  const MOVES = {
    ArrowLeft: [-1, 0], KeyA: [-1, 0], ArrowRight: [1, 0], KeyD: [1, 0],
    ArrowUp: [0, -1], KeyW: [0, -1], ArrowDown: [0, 1], KeyS: [0, 1],
  };

  // The keys: arrows (or WASD) move a frame over the tiles, Space or Enter uncovers (or clears around a
  // number), F flags. The first key only shows the frame. After a board, Enter goes on.
  function onKeyDown(event) {
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    const onControl = Boolean(event.target.closest?.("button, a, input, textarea, select"));
    const move = MOVES[event.code];
    const act = event.code === "Space" || event.code === "Enter" || event.code === "NumpadEnter";
    if (act && onControl) return; // a button that has the keyboard keeps these for itself
    if (move || act || event.code === "KeyF") {
      if (playable()) {
        if (input === "keys") {
          if (move) {
            const col = clamp((cursor % g.cols) + move[0], 0, g.cols - 1);
            const row = clamp(Math.floor(cursor / g.cols) + move[1], 0, g.rows - 1);
            cursor = row * g.cols + col;
          } else if (act) {
            tap(cursor);
          } else {
            flag(cursor);
          }
        }
        noteInput("keys");
      } else if (act && g.settled && g.status === "won") {
        next();
      } else if (act && g.settled && g.status === "lost") {
        again();
      } else {
        return;
      }
    } else {
      return;
    }
    event.preventDefault();
    wake();
  }

  function listen(target, type, handler, options) {
    target.addEventListener(type, handler, options);
    listeners.push(() => target.removeEventListener(type, handler, options));
  }

  // ------------------------------------------------------- in and out of view
  // Into its window: `stage` is where the board goes, `card` what's said over it. The first time, the game
  // starts loading its picture.
  function attach(stage, card) {
    detach();
    const board = document.createElement("div");
    board.className = "blots__board is-loading";
    board.innerHTML = '<img class="blots__picture" alt="" draggable="false"><canvas class="blots__canvas"></canvas>';
    stage.insertBefore(board, card);
    dom = { stage, card, board, picture: board.querySelector(".blots__picture"), canvas: board.querySelector(".blots__canvas") };
    pen = dom.canvas.getContext("2d");
    cover = document.createElement("canvas");
    if (g.image) dom.picture.src = g.image.src;
    listen(stage, "pointerdown", onPointerDown);
    listen(stage, "pointermove", onPointerMove);
    listen(stage, "pointerup", onPointerUp);
    listen(stage, "pointercancel", onPointerCancel);
    listen(stage, "pointerleave", () => setHover(-1));
    listen(stage, "contextmenu", (event) => event.preventDefault());
    listen(window, "keydown", onKeyDown);
    listen(window, "blur", cancelPress);
    listen(document, "visibilitychange", () => {
      if (document.hidden) cancelPress();
      emit(); // the clock stops while the page is hidden
    });
    if (window.ResizeObserver) {
      const watcher = new ResizeObserver(() => fit());
      watcher.observe(stage);
      listeners.push(() => watcher.disconnect());
    } else {
      listen(window, "resize", fit);
    }
    last = 0;
    fit();
    if (g.status === "idle") {
      const kept = pending;
      pending = null;
      loadLevel(kept);
    } else {
      emit();
    }
    wake();
  }

  // Out of its window (the clock stops). The canvases give their memory back.
  function detach() {
    if (!dom) return;
    cancelPress();
    hover = -1;
    cancelAnimationFrame(frame);
    frame = 0;
    listeners.splice(0).forEach((off) => off());
    for (const canvas of [dom.canvas, cover]) {
      canvas.width = 0;
      canvas.height = 0;
    }
    dom.board.remove();
    dom = null;
    pen = null;
    cover = null;
    rects = [];
    place = null;
    syncClock();
  }

  return { attach, detach, setMode, next, again, snapshot, view, inProgress };
}
