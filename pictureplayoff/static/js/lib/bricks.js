// Brick breaker over a mosaic, for the wait while a round's pictures are painted. screens/pastime.js opens
// it in its window and draws everything around the field (the score, the lives, what the game says).
//
// A finished picture is cut into bricks, each painted the average color of its patch: a blurry mosaic.
// Every brick the ball breaks shows the sharp picture underneath. Glowing bricks drop a capsule. Caught with
// the paddle it helps (more balls, a wider paddle, a slower or a fiery ball, a life) or, when it's red,
// hinders (a smaller paddle, a faster ball). Three lives, and a cleared picture brings the next one.
//
// The field is three layers, so a frame only repaints what moves: the picture (an <img>), the bricks (a
// canvas that changes when one breaks) and the action (a canvas for the balls, the paddle, the capsules and
// the sparks). Everything is measured in field units: the field is 1000 wide, whatever the screen.
//
// No text lives here (the power-ups' names come from outside), so the game needs no translating.
import { confetti, sfx, soundOn } from "./fx.js";
import { prefersReducedMotion } from "./util.js";

const W = 1000;                           // the field's width, in its own units
const TOP = 70;                           // above the picture: a ball that breaks through runs along the top
const OPEN = [540, 900];                  // between the picture and the paddle: at least, at most
const BALL = 15;                          // its radius
const PADDLE_H = 28;
const PADDLE_W = { touch: 215, fine: 185 };
const ZONE = { touch: 230, fine: 60 };    // under the paddle: on a phone, where the thumb drags without hiding it
const CAPSULE = { w: 96, h: 42, fall: 400 };
const STEP = 1 / 240;                     // seconds of play in one step of the physics
const SPEED = 1000;                       // units a second, to start with
const SPREAD = 1.08;                      // how far from straight up the paddle's end sends the ball (62°)
const MIN_RISE = 0.24;                    // every ball keeps this much of its speed going up or down
const MAX_LIVES = 5;
const MAX_BALLS = 8;
const MAX_FALLING = 3;
const MAX_SPARKS = 140;
const FLASH_MS = 130;
const LABEL_MS = 1000;
const KEEP_HOURS = 12;                    // a saved game older than this starts afresh

// What a glowing brick may drop. `weight`: how often; `seconds`: how long it lasts; `path`: its sign, an SVG
// outline in a 24-unit box.
const POWERS = {
  multi: { color: "#FFB81C", weight: 3, fill: true, path: "M4.2 8a2.8 2.8 0 1 0 5.6 0a2.8 2.8 0 1 0-5.6 0zM14.2 8a2.8 2.8 0 1 0 5.6 0a2.8 2.8 0 1 0-5.6 0zM9.2 16.5a2.8 2.8 0 1 0 5.6 0a2.8 2.8 0 1 0-5.6 0z" },
  wide: { color: "#3BE38B", weight: 3, seconds: 18, path: "M3 12h18M7.5 7.5L3 12l4.5 4.5M16.5 7.5L21 12l-4.5 4.5" },
  slow: { color: "#5CC8FF", weight: 2, seconds: 10, path: "M7 3.5h10M7 20.5h10M8 3.5c0 4.5 8 4.5 8 8.5s-8 4-8 8.5M16 3.5c0 4.5-8 4.5-8 8.5s8 4 8 8.5" },
  fire: { color: "#FF8A3D", weight: 2, seconds: 7, fill: true, path: "M12 2.5c.8 3.6 5.5 5.6 5.5 10.6a5.5 5.5 0 0 1-11 0c0-2.2 1-3.8 2.3-5 .1 1.9.9 3.1 2 3.4-.4-3 .2-6.2 1.2-9z" },
  life: { color: "#FF6B9D", weight: 1, fill: true, path: "M12 20.5s-7.5-4.7-7.5-10.2A4.2 4.2 0 0 1 12 7.8a4.2 4.2 0 0 1 7.5 2.5c0 5.5-7.5 10.2-7.5 10.2z" },
  small: { color: "#FF4757", weight: 2, seconds: 12, bad: true, path: "M2.5 12H9M21.5 12H15M5.5 8.5L9 12l-3.5 3.5M18.5 8.5L15 12l3.5 3.5" },
  fast: { color: "#FF4757", weight: 2, seconds: 9, bad: true, fill: true, path: "M13.5 2.5L5 13.5h5.5l-1 8 8.5-11h-5.5z" },
};
const KINDS = Object.keys(POWERS); // a brick is 0 (gone), 1 (plain) or 2 + the place of its power-up here

const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.decoding = "async";
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error("The picture didn't load."));
    image.src = url;
  });
}

// The average color of each brick's patch of the picture: the picture is drawn small (a few pixels a
// brick) and each brick's pixels are averaged.
function averageColors(image, cols, rows) {
  const each = 12;
  const canvas = document.createElement("canvas");
  canvas.width = cols * each;
  canvas.height = rows * each;
  const pen = canvas.getContext("2d", { willReadFrequently: true });
  pen.imageSmoothingQuality = "high";
  pen.drawImage(image, 0, 0, canvas.width, canvas.height);
  const data = pen.getImageData(0, 0, canvas.width, canvas.height).data;
  const colors = [];
  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      let red = 0;
      let green = 0;
      let blue = 0;
      for (let y = row * each; y < (row + 1) * each; y += 1) {
        for (let x = col * each; x < (col + 1) * each; x += 1) {
          const at = (y * canvas.width + x) * 4;
          red += data[at];
          green += data[at + 1];
          blue += data[at + 2];
        }
      }
      const count = each * each;
      colors.push(`rgb(${Math.round(red / count)}, ${Math.round(green / count)}, ${Math.round(blue / count)})`);
    }
  }
  canvas.width = 0; // iPhones keep a canvas's memory until it's emptied
  return colors;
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

function disc(pen, x, y, radius) {
  pen.beginPath();
  pen.arc(x, y, radius, 0, Math.PI * 2);
  pen.fill();
}

// `saved`: a game kept from an earlier visit (snapshot()). `nextPicture()` resolves to the next picture to
// uncover ({ id, displayUrl, ... }) or null. `onChange(view)` is called whenever what's around the field
// should be drawn again. `powerName(kind)`: a power-up's name, shown for a moment when it's caught.
export function createBricks({ saved = null, best = 0, nextPicture, onChange = () => {}, powerName = () => "" }) {
  const coarse = Boolean(window.matchMedia?.("(pointer: coarse)").matches);
  const paddleWidth = coarse ? PADDLE_W.touch : PADDLE_W.fine;
  const zone = coarse ? ZONE.touch : ZONE.fine;
  const signs = Object.fromEntries(KINDS.map((kind) => [kind, new Path2D(POWERS[kind].path)]));

  const g = {
    status: "idle",       // idle (nothing loaded yet), loading, ready (the ball waits on the paddle), playing,
                          // paused, cleared (the picture is uncovered), over, empty (no picture could be loaded)
    lives: 3, score: 0, level: 1, best, record: false,
    started: false,       // the ball has been launched at least once: there's a game to come back to
    picture: null, image: null,
    cols: 0, rows: 0, bw: 0, bh: 0,
    ph: W * 0.75,         // the picture's height
    h: TOP + W * 0.75 + 700 + PADDLE_H + zone, // the field's height
    bricks: null, specials: [], colors: [], left: 0,
    paddle: { x: W / 2, w: paddleWidth, goal: paddleWidth, y: 0 },
    balls: [], capsules: [], sparks: [], flashes: [], labels: [],
    effects: {},          // what's running, one of each sort (size, speed, fire): { type, until, total }
    clock: 0,             // the game's own time (ms): it stands still while the game does
    run: 0,               // bricks broken since the ball last left the paddle (each is worth more)
    pace: 0,              // paddle hits in this life: the ball slowly speeds up
    quiet: 0,             // seconds since a brick last broke
    hold: 0,              // seconds the balls still wait after a pause, so the player finds the paddle first
  };
  g.paddle.y = g.h - zone - PADDLE_H;

  let dom = null;         // { stage, card, field, frame, picture, bricks, action } while the game is in its window
  let pen = null;         // the action layer
  let wall = null;        // the bricks layer
  let scale = 1;          // device pixels in one field unit
  let place = null;       // where the field is on the page
  let frame = 0;
  let last = 0;
  let spare = 0;
  let stale = false;      // something around the field changed in this frame
  let loads = 0;          // counts picture loads, so a late one is dropped
  let pending = null;     // a saved game to pick up the first time the window opens
  let input = coarse ? "touch" : "mouse";
  let finger = null;      // the pointer that moves the paddle
  const keys = { left: false, right: false };
  const listeners = [];

  if (saved?.v === 1 && Date.now() - (Number(saved.at) || 0) < KEEP_HOURS * 3600000) {
    g.lives = clamp(Math.round(saved.lives) || 3, 1, MAX_LIVES);
    g.score = Math.max(0, Math.round(saved.score) || 0);
    g.level = Math.max(1, Math.round(saved.level) || 1);
    g.started = true;
    pending = saved;
  }

  const audible = () => soundOn();
  const still = () => prefersReducedMotion();

  // A short buzz on phones that have one (browsers only allow it once the page has been touched).
  function buzz(pattern) {
    if (input !== "touch" || navigator.userActivation?.hasBeenActive === false) return;
    try { navigator.vibrate?.(pattern); } catch { /* not allowed here */ }
  }

  // ------------------------------------------------------------ what's around
  function view() {
    return {
      status: g.status === "idle" ? "loading" : g.status,
      lives: g.lives,
      score: g.score,
      best: Math.max(g.best, g.score),
      record: g.record,
      level: g.level,
      touch: input === "touch",
      picture: g.picture,
    };
  }

  function emit() {
    stale = false;
    if (dom) {
      dom.stage.classList.toggle("is-playing", g.status === "playing");
      dom.field.classList.toggle("is-over", g.status === "over");
      dom.field.classList.toggle("is-cleared", g.status === "cleared");
    }
    onChange(view());
  }

  const inProgress = () => g.started && ["loading", "ready", "playing", "paused", "cleared"].includes(g.status);

  // What's left of the game, to carry on with after a reload: the ball goes back on the paddle. Between two
  // pictures only the lives, the score and the level are kept.
  function snapshot() {
    if (!inProgress()) return null;
    const base = { v: 1, at: Date.now(), lives: g.lives, score: g.score, level: g.level };
    if (g.status === "cleared") return { ...base, level: g.level + 1 };
    if (g.status === "loading" || !g.bricks || !g.picture) return base;
    return { ...base, picture: g.picture, cols: g.cols, rows: g.rows, bricks: Array.from(g.bricks) };
  }

  // ------------------------------------------------------------------ a level
  function fieldHeight() {
    const box = dom?.stage.getBoundingClientRect();
    const tall = box?.width ? (W * box.height) / box.width : W * (coarse ? 1.9 : 1.4);
    const fixed = TOP + g.ph + PADDLE_H + zone;
    return fixed + clamp(tall - fixed, OPEN[0], OPEN[1]);
  }

  function weightedKind() {
    let roll = Math.random() * KINDS.reduce((sum, kind) => sum + POWERS[kind].weight, 0);
    for (const kind of KINDS) {
      roll -= POWERS[kind].weight;
      if (roll <= 0) return kind;
    }
    return KINDS[0];
  }

  // Every brick in place, about one in seven of them glowing. A level has one extra life at most.
  function freshBricks() {
    const total = g.cols * g.rows;
    const bricks = new Uint8Array(total).fill(1);
    const order = Array.from({ length: total }, (_, index) => index).sort(() => Math.random() - 0.5);
    let life = g.lives >= MAX_LIVES;
    for (const index of order.slice(0, Math.round(total * 0.15))) {
      let kind = weightedKind();
      if (kind === "life") {
        if (life) kind = "multi";
        life = true;
      }
      bricks[index] = 2 + KINDS.indexOf(kind);
    }
    return bricks;
  }

  function serve() {
    g.balls = [{ x: g.paddle.x, y: g.paddle.y - BALL, dx: 0, dy: -1, stuck: true, trail: [] }];
  }

  function startLevel(picture, image, kept) {
    const shape = clamp(image.naturalWidth / image.naturalHeight || 4 / 3, 0.5, 3);
    const usable = kept && Array.isArray(kept.bricks) && kept.cols > 0 && kept.rows > 0
      && kept.bricks.length === kept.cols * kept.rows && kept.bricks.some(Boolean);
    g.picture = picture;
    g.image = image;
    g.ph = W / shape;
    g.cols = usable ? kept.cols : coarse ? 8 : 10;
    // Bricks shaped like the picture itself (4:3), whatever the picture's own shape.
    g.rows = usable ? kept.rows : clamp(Math.round(((4 / 3) * g.cols) / shape), 4, 14);
    g.bw = W / g.cols;
    g.bh = g.ph / g.rows;
    g.bricks = usable ? Uint8Array.from(kept.bricks, (kind) => (kind >= 0 && kind < KINDS.length + 2 ? kind : 1)) : freshBricks();
    g.specials = Array.from(g.bricks.keys()).filter((index) => g.bricks[index] > 1);
    g.left = g.bricks.reduce((count, kind) => count + (kind ? 1 : 0), 0);
    g.colors = averageColors(image, g.cols, g.rows);
    g.h = fieldHeight();
    g.paddle = { x: W / 2, w: paddleWidth, goal: paddleWidth, y: g.h - zone - PADDLE_H };
    Object.assign(g, { capsules: [], sparks: [], flashes: [], labels: [], effects: {}, run: 0, pace: 0, quiet: 0, hold: 0 });
    serve();
    g.status = "ready";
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
    g.status = "loading";
    emit();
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
        startLevel(picture, image, again);
        return;
      } catch { /* on to another picture */ }
    }
    if (mine !== loads) return;
    g.status = "empty";
    emit();
  }

  // --------------------------------------------------------------- the layers
  function resize(canvas, width, height) {
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
  }

  // Fit the field into its window: as big as it goes, the picture across its top. The message card sits
  // over the open space between the picture and the paddle.
  function fit() {
    if (!dom) return;
    const box = dom.stage.getBoundingClientRect();
    if (!box.width || !box.height) return;
    const size = Math.min(box.width / W, box.height / g.h); // screen pixels in a field unit
    const width = Math.floor(W * size);
    const height = Math.floor(g.h * size);
    const top = Math.round(TOP * size);
    const tall = Math.round(g.ph * size);
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    dom.field.style.width = `${width}px`;
    dom.field.style.height = `${height}px`;
    dom.frame.style.top = `${top}px`;
    dom.frame.style.height = `${tall}px`;
    resize(dom.action, Math.round(width * ratio), Math.round(height * ratio));
    resize(dom.bricks, Math.round(width * ratio), Math.round(tall * ratio));
    scale = dom.action.width / W;
    place = dom.field.getBoundingClientRect();
    dom.card.style.left = `${place.left - box.left}px`;
    dom.card.style.width = `${place.width}px`;
    dom.card.style.top = `${place.top - box.top + top + tall}px`;
    dom.card.style.height = `${Math.max(0, Math.round((g.paddle.y - TOP - g.ph) * size))}px`;
    paintBricks();
    draw();
  }

  function cell(index) {
    const col = index % g.cols;
    const row = (index - col) / g.cols;
    const x = Math.round((col * dom.bricks.width) / g.cols);
    const y = Math.round((row * dom.bricks.height) / g.rows);
    return { x, y, w: Math.round(((col + 1) * dom.bricks.width) / g.cols) - x, h: Math.round(((row + 1) * dom.bricks.height) / g.rows) - y };
  }

  function drawSign(target, kind, x, y, size, color) {
    target.save();
    target.translate(x - size / 2, y - size / 2);
    target.scale(size / 24, size / 24);
    if (POWERS[kind].fill) {
      target.fillStyle = color;
      target.fill(signs[kind]);
    } else {
      target.strokeStyle = color;
      target.lineWidth = 2.8;
      target.lineCap = "round";
      target.lineJoin = "round";
      target.stroke(signs[kind]);
    }
    target.restore();
  }

  // One brick: its patch's color with a lit top edge and a shaded bottom one, so neighbours of the same
  // color still read as bricks. A glowing one has a frame in its power-up's color and its sign. A broken
  // brick is a hole, and the picture shows through.
  function paintBrick(index) {
    if (!wall || !g.bricks) return;
    const { x, y, w, h } = cell(index);
    wall.clearRect(x, y, w, h);
    const kind = g.bricks[index];
    if (!kind) return;
    const gap = Math.max(1, Math.round(scale * 1.4));
    const edge = Math.max(1, Math.round(scale * 2.2));
    wall.fillStyle = "#050C22";
    wall.fillRect(x, y, w, h);
    wall.fillStyle = g.colors[index];
    wall.fillRect(x + gap, y + gap, w - 2 * gap, h - 2 * gap);
    wall.fillStyle = "rgba(255, 255, 255, 0.2)";
    wall.fillRect(x + gap, y + gap, w - 2 * gap, edge);
    wall.fillStyle = "rgba(0, 0, 0, 0.26)";
    wall.fillRect(x + gap, y + h - gap - edge, w - 2 * gap, edge);
    if (kind < 2) return;
    const name = KINDS[kind - 2];
    const line = Math.max(2, Math.round(scale * 5));
    wall.strokeStyle = POWERS[name].color;
    wall.lineWidth = line;
    wall.strokeRect(x + gap + line / 2, y + gap + line / 2, w - 2 * gap - line, h - 2 * gap - line);
    const radius = Math.min(w, h) * 0.3;
    wall.fillStyle = "rgba(5, 12, 34, 0.74)";
    disc(wall, x + w / 2, y + h / 2, radius);
    drawSign(wall, name, x + w / 2, y + h / 2, radius * 1.3, POWERS[name].color);
  }

  function paintBricks() {
    if (!wall || !g.bricks) return;
    wall.clearRect(0, 0, dom.bricks.width, dom.bricks.height);
    for (let index = 0; index < g.bricks.length; index += 1) paintBrick(index);
  }

  function drawBall(ball, fiery) {
    const rim = fiery ? "#FF8A3D" : "#FFB81C";
    ball.trail.forEach((spot, index) => {
      pen.globalAlpha = 0.07 * (index + 1);
      pen.fillStyle = rim;
      disc(pen, spot.x, spot.y, BALL * (0.5 + 0.1 * index));
    });
    pen.globalAlpha = 0.24;
    pen.fillStyle = rim;
    disc(pen, ball.x, ball.y, BALL * 1.9);
    pen.globalAlpha = 1;
    pen.fillStyle = "#071230"; // a dark rim: the ball also flies over the uncovered picture
    disc(pen, ball.x, ball.y, BALL + 3);
    const shade = pen.createRadialGradient(ball.x - 4, ball.y - 5, 2, ball.x, ball.y, BALL);
    shade.addColorStop(0, fiery ? "#FFE9C4" : "#FFFFFF");
    shade.addColorStop(1, rim);
    pen.fillStyle = shade;
    disc(pen, ball.x, ball.y, BALL);
  }

  function drawPaddle() {
    const paddle = g.paddle;
    const x = paddle.x - paddle.w / 2;
    const size = g.effects.size?.type;
    const tint = size ? POWERS[size].color : "#FFB81C";
    const cap = Math.min(36, paddle.w / 3);
    pen.globalAlpha = 0.22;
    pen.fillStyle = tint;
    roundRect(pen, x - 8, paddle.y - 8, paddle.w + 16, PADDLE_H + 16, (PADDLE_H + 16) / 2);
    pen.fill();
    pen.globalAlpha = 1;
    const body = pen.createLinearGradient(0, paddle.y, 0, paddle.y + PADDLE_H);
    body.addColorStop(0, "#FFFFFF");
    body.addColorStop(1, "#A8B8E0");
    pen.fillStyle = body;
    roundRect(pen, x, paddle.y, paddle.w, PADDLE_H, PADDLE_H / 2);
    pen.fill();
    pen.fillStyle = tint;
    roundRect(pen, x, paddle.y, cap, PADDLE_H, PADDLE_H / 2);
    pen.fill();
    roundRect(pen, x + paddle.w - cap, paddle.y, cap, PADDLE_H, PADDLE_H / 2);
    pen.fill();
    if (!coarse) return;
    // Phones: a grip under the paddle, where the thumb goes.
    pen.globalAlpha = 0.5;
    pen.fillStyle = "#26468F";
    for (const offset of [-34, 0, 34]) disc(pen, paddle.x + offset, paddle.y + PADDLE_H + 66, 8);
    pen.globalAlpha = 1;
  }

  // What's running, above the picture: each power-up's sign, with a bar that empties as its time runs out.
  function drawEffects() {
    let x = 14;
    for (const effect of Object.values(g.effects)) {
      const color = POWERS[effect.type].color;
      pen.globalAlpha = 0.92;
      pen.fillStyle = "#071230";
      roundRect(pen, x, 10, 172, 50, 25);
      pen.fill();
      pen.globalAlpha = 1;
      pen.strokeStyle = color;
      pen.lineWidth = 3;
      pen.stroke();
      drawSign(pen, effect.type, x + 30, 35, 34, color);
      pen.fillStyle = "rgba(255, 255, 255, 0.16)";
      roundRect(pen, x + 58, 30, 98, 10, 5);
      pen.fill();
      const left = clamp((effect.until - g.clock) / effect.total, 0, 1);
      if (left > 0.02) {
        pen.fillStyle = color;
        roundRect(pen, x + 58, 30, 98 * left, 10, 5);
        pen.fill();
      }
      x += 186;
    }
  }

  function drawCapsule(capsule) {
    const power = POWERS[capsule.kind];
    const x = capsule.x - CAPSULE.w / 2;
    const y = capsule.y - CAPSULE.h / 2;
    pen.globalAlpha = 0.25;
    pen.fillStyle = power.color;
    roundRect(pen, x - 8, y - 8, CAPSULE.w + 16, CAPSULE.h + 16, (CAPSULE.h + 16) / 2);
    pen.fill();
    pen.globalAlpha = 1;
    pen.fillStyle = "#071230";
    roundRect(pen, x - 3, y - 3, CAPSULE.w + 6, CAPSULE.h + 6, (CAPSULE.h + 6) / 2);
    pen.fill();
    pen.fillStyle = power.color;
    roundRect(pen, x, y, CAPSULE.w, CAPSULE.h, CAPSULE.h / 2);
    pen.fill();
    drawSign(pen, capsule.kind, capsule.x, capsule.y, CAPSULE.h * 0.8, "#071230");
  }

  // The action layer: everything that moves, drawn over the picture and the bricks.
  function draw() {
    if (!pen) return;
    pen.setTransform(1, 0, 0, 1, 0, 0);
    pen.clearRect(0, 0, dom.action.width, dom.action.height);
    if (!g.bricks) return;
    pen.setTransform(scale, 0, 0, scale, 0, 0);
    // Glowing bricks breathe.
    const glow = still() ? 0.5 : 0.4 + 0.3 * Math.sin(performance.now() / 260);
    pen.lineWidth = 6;
    for (const index of g.specials) {
      const kind = g.bricks[index];
      if (kind < 2) continue;
      const col = index % g.cols;
      pen.globalAlpha = glow;
      pen.strokeStyle = POWERS[KINDS[kind - 2]].color;
      pen.strokeRect(col * g.bw + 6, TOP + ((index - col) / g.cols) * g.bh + 6, g.bw - 12, g.bh - 12);
    }
    pen.fillStyle = "#FFFFFF";
    for (const flash of g.flashes) {
      pen.globalAlpha = 0.7 * (flash.life / FLASH_MS);
      pen.fillRect(flash.x, flash.y, g.bw, g.bh);
    }
    pen.globalAlpha = 1;
    for (const capsule of g.capsules) drawCapsule(capsule);
    for (const spark of g.sparks) {
      pen.globalAlpha = Math.min(1, (spark.life / spark.max) * 1.4);
      pen.fillStyle = spark.color;
      pen.fillRect(spark.x - spark.size / 2, spark.y - spark.size / 2, spark.size, spark.size);
    }
    pen.globalAlpha = 1;
    const fiery = Boolean(g.effects.fire);
    for (const ball of g.balls) drawBall(ball, fiery);
    drawPaddle();
    drawEffects();
    // A caught power-up's name, rising from the paddle.
    pen.font = "700 50px 'PP Display', 'Arial Narrow', sans-serif";
    pen.textAlign = "center";
    pen.lineJoin = "round";
    pen.lineWidth = 9;
    pen.strokeStyle = "rgba(5, 12, 34, 0.86)";
    for (const label of g.labels) {
      const half = pen.measureText(label.text).width / 2 + 12;
      const x = clamp(label.x, half, W - half);
      const y = label.y - (1 - label.life / LABEL_MS) * 80;
      pen.globalAlpha = Math.min(1, label.life / 300);
      pen.strokeText(label.text, x, y);
      pen.fillStyle = label.color;
      pen.fillText(label.text, x, y);
    }
    pen.globalAlpha = 1;
  }

  // ------------------------------------------------------------------ effects
  function sparks(x, y, color, ball) {
    if (still()) return;
    for (let count = 0; count < 7 && g.sparks.length < MAX_SPARKS; count += 1) {
      const angle = Math.random() * Math.PI * 2;
      const push = 120 + Math.random() * 380;
      const max = 380 + Math.random() * 320;
      g.sparks.push({
        x: x + (Math.random() - 0.5) * g.bw * 0.6, y: y + (Math.random() - 0.5) * g.bh * 0.6,
        vx: Math.cos(angle) * push + (ball ? ball.dx * 160 : 0), vy: Math.sin(angle) * push + (ball ? ball.dy * 160 : 0),
        size: 9 + Math.random() * 11, color, life: max, max,
      });
    }
  }

  function shake() {
    if (still() || !dom) return;
    dom.field.animate?.(
      [{ transform: "translate(0, 0)" }, { transform: "translate(7px, -4px)" }, { transform: "translate(-6px, 3px)" },
        { transform: "translate(3px, -2px)" }, { transform: "translate(0, 0)" }],
      { duration: 260, easing: "ease-out" },
    );
  }

  // Sparks fly and fade, names rise, flashes go out: these play on whatever the game is doing.
  function settle(dt) {
    const ms = dt * 1000;
    for (const spark of g.sparks) {
      spark.vy += 1500 * dt;
      spark.x += spark.vx * dt;
      spark.y += spark.vy * dt;
      spark.life -= ms;
    }
    g.sparks = g.sparks.filter((spark) => spark.life > 0);
    for (const flash of g.flashes) flash.life -= ms;
    g.flashes = g.flashes.filter((flash) => flash.life > 0);
    for (const label of g.labels) label.life -= ms;
    g.labels = g.labels.filter((label) => label.life > 0);
    for (const ball of g.balls) {
      if (ball.stuck || still()) {
        ball.trail.length = 0;
      } else {
        ball.trail.push({ x: ball.x, y: ball.y });
        if (ball.trail.length > 5) ball.trail.shift();
      }
    }
  }

  // --------------------------------------------------------------- the rules
  function speed() {
    const level = Math.min(1 + 0.05 * (g.level - 1), 1.4);
    const pace = 1 + Math.min(g.pace, 24) * 0.0125; // up to 30% faster over a long rally
    const power = g.effects.speed ? (g.effects.speed.type === "slow" ? 0.72 : 1.3) : 1;
    return SPEED * level * pace * power;
  }

  // No ball may fly (almost) level for long: it would take forever to come back down.
  function steady(ball) {
    if (Math.abs(ball.dy) >= MIN_RISE) return ball;
    ball.dy = (ball.dy < 0 ? -1 : 1) * MIN_RISE;
    ball.dx = (ball.dx < 0 ? -1 : 1) * Math.sqrt(1 - MIN_RISE * MIN_RISE);
    return ball;
  }

  function setEffect(slot, type) {
    const total = POWERS[type].seconds * 1000;
    g.effects[slot] = { type, until: g.clock + total, total };
  }

  // Every ball in flight becomes three.
  function split() {
    for (const ball of g.balls.filter((one) => !one.stuck)) {
      for (const turn of [-0.42, 0.42]) {
        if (g.balls.length >= MAX_BALLS) return;
        const angle = Math.atan2(ball.dy, ball.dx) + turn;
        g.balls.push(steady({ x: ball.x, y: ball.y, dx: Math.cos(angle), dy: Math.sin(angle), stuck: false, trail: [] }));
      }
    }
  }

  function grant(kind) {
    const power = POWERS[kind];
    g.labels.push({ text: powerName(kind), x: g.paddle.x, y: g.paddle.y - 40, color: power.color, life: LABEL_MS });
    g.score += 25;
    buzz(12);
    if (audible()) (power.bad ? sfx.powerDown : sfx.powerUp)();
    if (kind === "multi") split();
    else if (kind === "life") g.lives = Math.min(MAX_LIVES, g.lives + 1);
    else if (kind === "fire") setEffect("fire", kind);
    else if (kind === "slow" || kind === "fast") setEffect("speed", kind);
    else {
      setEffect("size", kind);
      g.paddle.goal = paddleWidth * (kind === "wide" ? 1.5 : 0.62);
    }
    stale = true;
  }

  function cleared() {
    Object.assign(g, { status: "cleared", balls: [], capsules: [], effects: {} });
    g.paddle.goal = paddleWidth;
    g.score += 250 + 50 * g.lives;
    g.best = Math.max(g.best, g.score);
    if (audible()) sfx.fanfare();
    buzz([20, 40, 20]);
    const colors = g.colors.filter((_, index) => index % 7 === 0).slice(0, 6);
    confetti({ colors: [...colors, "#FFB81C", "#F3F6FF"], count: 110 });
    emit();
  }

  function breakBrick(index, ball) {
    const kind = g.bricks[index];
    if (!kind) return;
    g.bricks[index] = 0;
    g.left -= 1;
    g.quiet = 0;
    paintBrick(index);
    const col = index % g.cols;
    const x = col * g.bw;
    const y = TOP + ((index - col) / g.cols) * g.bh;
    g.score += ball ? 10 + 5 * Math.min(g.run, 10) : 10;
    if (ball) {
      if (audible()) sfx.brick(g.run);
      g.run += 1;
    }
    if (!still()) g.flashes.push({ x, y, life: FLASH_MS });
    sparks(x + g.bw / 2, y + g.bh / 2, g.colors[index], ball);
    if (kind > 1 && g.left > 0) {
      const drop = KINDS[kind - 2];
      if (g.capsules.length < MAX_FALLING || drop === "life") g.capsules.push({ kind: drop, x: x + g.bw / 2, y: y + g.bh / 2 });
    }
    stale = true;
    if (g.left <= 0) cleared();
  }

  // The ball against the bricks around it. It bounces off the nearest one only: two at once would turn it
  // twice. A fiery ball breaks every brick it touches and flies on.
  function hitBricks(ball) {
    const depth = ball.y - TOP;
    if (depth + BALL < 0 || depth - BALL > g.ph) return;
    const fiery = Boolean(g.effects.fire);
    const fromCol = clamp(Math.floor((ball.x - BALL) / g.bw), 0, g.cols - 1);
    const toCol = clamp(Math.floor((ball.x + BALL) / g.bw), 0, g.cols - 1);
    const fromRow = clamp(Math.floor((depth - BALL) / g.bh), 0, g.rows - 1);
    const toRow = clamp(Math.floor((depth + BALL) / g.bh), 0, g.rows - 1);
    let near = null;
    for (let row = fromRow; row <= toRow; row += 1) {
      for (let col = fromCol; col <= toCol; col += 1) {
        const index = row * g.cols + col;
        if (!g.bricks[index]) continue;
        const px = clamp(ball.x, col * g.bw, (col + 1) * g.bw);
        const py = clamp(ball.y, TOP + row * g.bh, TOP + (row + 1) * g.bh);
        const dx = ball.x - px;
        const dy = ball.y - py;
        const far = dx * dx + dy * dy;
        if (far > BALL * BALL) continue;
        if (fiery) breakBrick(index, ball);
        else if (!near || far < near.far) near = { index, px, py, dx, dy, far };
        if (g.status !== "playing") return;
      }
    }
    if (!near) return;
    if (Math.abs(near.dx) > Math.abs(near.dy)) {
      ball.dx = (near.dx > 0 ? 1 : -1) * Math.abs(ball.dx);
      ball.x = near.px + (near.dx > 0 ? BALL : -BALL);
    } else {
      // (A ball whose middle is inside a brick has no side to bounce off: it goes back the way it came.)
      const down = near.far ? near.dy > 0 : ball.dy < 0;
      ball.dy = (down ? 1 : -1) * Math.abs(ball.dy);
      if (near.far) ball.y = near.py + (down ? BALL : -BALL);
    }
    steady(ball);
    breakBrick(near.index, ball);
  }

  function movePaddle(dt) {
    const paddle = g.paddle;
    paddle.w += (paddle.goal - paddle.w) * Math.min(1, dt * 12);
    const turn = (keys.right ? 1 : 0) - (keys.left ? 1 : 0);
    if (turn) paddle.x += turn * 1500 * dt;
    paddle.x = clamp(paddle.x, paddle.w / 2, W - paddle.w / 2);
    for (const ball of g.balls) {
      if (!ball.stuck) continue;
      ball.x = paddle.x;
      ball.y = paddle.y - BALL;
    }
  }

  function gameOver() {
    g.record = g.score > g.best && g.score > 0;
    g.best = Math.max(g.best, g.score);
    g.status = "over";
    emit();
  }

  function loseLife() {
    Object.assign(g, { lives: g.lives - 1, capsules: [], effects: {}, run: 0, pace: 0, quiet: 0 });
    g.paddle.goal = paddleWidth;
    shake();
    buzz(40);
    if (audible()) sfx.lostBall();
    if (g.lives <= 0) {
      gameOver();
      return;
    }
    serve();
    g.status = "ready";
    emit();
  }

  // One step of play: the paddle, what has run out, each ball (the walls, the paddle, the bricks) and what's
  // falling.
  function step(dt) {
    movePaddle(dt);
    if (g.hold > 0) {
      g.hold -= dt;
      return;
    }
    g.clock += dt * 1000;
    for (const slot of Object.keys(g.effects)) {
      if (g.clock < g.effects[slot].until) continue;
      delete g.effects[slot];
      if (slot === "size") g.paddle.goal = paddleWidth;
    }
    // The last few bricks can take forever to hit: left alone long enough, they crumble by themselves.
    g.quiet += dt;
    if (g.left <= 3 && g.quiet > 12) {
      breakBrick(g.bricks.findIndex(Boolean), null);
      g.quiet = 10.5;
      if (g.status !== "playing") return;
    }
    const paddle = g.paddle;
    const pace = speed();
    for (let index = g.balls.length - 1; index >= 0; index -= 1) {
      const ball = g.balls[index];
      ball.x += ball.dx * pace * dt;
      ball.y += ball.dy * pace * dt;
      let wallHit = false;
      if (ball.x < BALL) { ball.x = BALL; ball.dx = Math.abs(ball.dx); wallHit = true; }
      if (ball.x > W - BALL) { ball.x = W - BALL; ball.dx = -Math.abs(ball.dx); wallHit = true; }
      if (ball.y < BALL) { ball.y = BALL; ball.dy = Math.abs(ball.dy); wallHit = true; }
      if (wallHit && audible()) sfx.wall();
      // The paddle: where the ball lands on it decides where it goes, so it can be aimed.
      const reach = ball.y + BALL;
      if (ball.dy > 0 && reach >= paddle.y && reach <= paddle.y + PADDLE_H + 12 && Math.abs(ball.x - paddle.x) <= paddle.w / 2 + BALL * 0.7) {
        const angle = clamp((ball.x - paddle.x) / (paddle.w / 2), -1, 1) * SPREAD;
        ball.dx = Math.sin(angle);
        ball.dy = -Math.cos(angle);
        ball.y = paddle.y - BALL;
        g.run = 0;
        g.pace += 1;
        if (audible()) sfx.paddle();
      }
      hitBricks(ball);
      if (g.status !== "playing") return;
      if (ball.y - BALL > g.h) g.balls.splice(index, 1);
    }
    for (let index = g.capsules.length - 1; index >= 0; index -= 1) {
      const capsule = g.capsules[index];
      capsule.y += CAPSULE.fall * dt;
      const caught = Math.abs(capsule.x - paddle.x) < paddle.w / 2 + CAPSULE.w / 2 - 8
        && capsule.y + CAPSULE.h / 2 >= paddle.y && capsule.y - CAPSULE.h / 2 <= paddle.y + PADDLE_H;
      if (caught) {
        g.capsules.splice(index, 1);
        grant(capsule.kind);
      } else if (capsule.y - CAPSULE.h > g.h) {
        g.capsules.splice(index, 1);
      }
    }
    if (!g.balls.length) loseLife();
  }

  // ----------------------------------------------------------------- the loop
  const moving = () => g.status === "playing" || g.status === "ready" || g.sparks.length > 0 || g.flashes.length > 0 || g.labels.length > 0;

  function tick(now) {
    frame = 0;
    if (!dom) return;
    const dt = last ? Math.min((now - last) / 1000, 0.05) : 0;
    last = now;
    if (g.status === "playing") {
      spare += dt;
      while (spare >= STEP && g.status === "playing") {
        step(STEP);
        spare -= STEP;
      }
      if (g.status !== "playing") spare = 0;
    } else if (g.status === "ready") {
      movePaddle(dt);
    }
    settle(dt);
    if (stale) emit();
    draw();
    if (moving()) frame = requestAnimationFrame(tick);
    else last = 0;
  }

  function wake() {
    if (!dom || frame) return;
    frame = requestAnimationFrame(tick);
  }

  // ------------------------------------------------------------------ playing
  function launch() {
    if (g.status !== "ready") return;
    if (!g.balls.length) serve();
    const angle = (Math.random() < 0.5 ? -1 : 1) * (0.15 + Math.random() * 0.25);
    for (const ball of g.balls) {
      if (!ball.stuck) continue;
      ball.stuck = false;
      ball.dx = Math.sin(angle);
      ball.dy = -Math.cos(angle);
    }
    Object.assign(g, { status: "playing", started: true, quiet: 0, hold: 0 });
    spare = 0;
    emit();
    wake();
  }

  function togglePause() {
    if (g.status === "playing") {
      g.status = "paused";
    } else if (g.status === "paused") {
      g.status = "playing";
      g.hold = 0.6;
      spare = 0;
      last = 0;
    } else {
      return;
    }
    emit();
    wake();
  }

  // The game stops by itself whenever its player can't be looking: the window closes, the page is hidden.
  function suspend() {
    keys.left = false;
    keys.right = false;
    finger = null;
    if (g.status === "playing") togglePause();
  }

  // After a cleared picture: the next one, the ball a little faster.
  function next() {
    if (g.status !== "cleared") return;
    g.level += 1;
    loadLevel();
  }

  // After the last life: a new game with a new picture. (When no picture could be loaded, this only asks for
  // one again: the game goes on as it was.)
  function restart() {
    if (g.status !== "over" && g.status !== "empty") return;
    if (g.status === "over") Object.assign(g, { lives: 3, score: 0, level: 1, record: false, started: false });
    loadLevel();
  }

  // -------------------------------------------------------------------- input
  function noteInput(kind) {
    if (input === kind) return;
    input = kind;
    stale = true;
  }

  // The paddle goes where the pointer is. A finger is read across the field with a margin at both ends, so
  // the paddle reaches the walls without the thumb reaching the edge of the phone.
  function aim(event) {
    if (!place || (g.status !== "playing" && g.status !== "ready")) return;
    const paddle = g.paddle;
    let x;
    if (event.pointerType === "mouse") {
      x = ((event.clientX - place.left) / place.width) * W;
    } else {
      const margin = Math.min(40, place.width * 0.1);
      const part = clamp((event.clientX - place.left - margin) / (place.width - 2 * margin), 0, 1);
      x = paddle.w / 2 + part * (W - paddle.w);
    }
    paddle.x = clamp(x, paddle.w / 2, W - paddle.w / 2);
    wake();
  }

  function onPointerDown(event) {
    if (event.target.closest?.("button, a")) return;
    event.preventDefault();
    noteInput(event.pointerType === "mouse" ? "mouse" : "touch");
    if (event.pointerType !== "mouse") {
      if (finger !== null && finger !== event.pointerId) return; // a second finger changes nothing
      finger = event.pointerId;
      try { dom.stage.setPointerCapture(event.pointerId); } catch { /* it's gone already */ }
    }
    aim(event);
    if (g.status === "ready") launch();
    else if (g.status === "paused") togglePause();
    if (stale) emit();
  }

  function onPointerMove(event) {
    if (event.pointerType !== "mouse" && event.pointerId !== finger) return;
    noteInput(event.pointerType === "mouse" ? "mouse" : "touch");
    aim(event);
  }

  function onPointerUp(event) {
    if (event.pointerId === finger) finger = null;
  }

  function onKeyDown(event) {
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    const onButton = Boolean(event.target.closest?.("button, a"));
    switch (event.code) {
      case "ArrowLeft": case "KeyA": keys.left = true; break;
      case "ArrowRight": case "KeyD": keys.right = true; break;
      case "Space":
        if (onButton) return; // a button that has the keyboard keeps Space for itself
        if (g.status === "ready") launch();
        else togglePause();
        break;
      case "ArrowUp": case "Enter":
        if (onButton) return;
        if (g.status === "ready") launch();
        else if (g.status === "paused") togglePause();
        else if (g.status === "cleared") next();
        else if (g.status === "over" || g.status === "empty") restart();
        else return;
        break;
      case "KeyP": togglePause(); break;
      default: return;
    }
    event.preventDefault();
    noteInput("keys");
    if (stale) emit();
    wake();
  }

  function onKeyUp(event) {
    if (event.code === "ArrowLeft" || event.code === "KeyA") keys.left = false;
    if (event.code === "ArrowRight" || event.code === "KeyD") keys.right = false;
  }

  function listen(target, type, handler, options) {
    target.addEventListener(type, handler, options);
    listeners.push(() => target.removeEventListener(type, handler, options));
  }

  // ------------------------------------------------------- in and out of view
  // Into its window: `stage` is where the field goes, `card` the message drawn over it (the field keeps it
  // over its open part). The first time, the game starts loading its picture.
  function attach(stage, card) {
    detach();
    const field = document.createElement("div");
    field.className = "arcade__field";
    field.innerHTML = '<div class="arcade__frame"><img class="arcade__picture" alt="" draggable="false"><canvas class="arcade__bricks"></canvas></div><canvas class="arcade__action"></canvas>';
    stage.insertBefore(field, card);
    dom = {
      stage, card, field, frame: field.querySelector(".arcade__frame"), picture: field.querySelector(".arcade__picture"),
      bricks: field.querySelector(".arcade__bricks"), action: field.querySelector(".arcade__action"),
    };
    pen = dom.action.getContext("2d");
    wall = dom.bricks.getContext("2d");
    if (g.image) dom.picture.src = g.image.src;
    listen(stage, "pointerdown", onPointerDown);
    listen(stage, "pointermove", onPointerMove);
    listen(stage, "pointerup", onPointerUp);
    listen(stage, "pointercancel", onPointerUp);
    listen(stage, "contextmenu", (event) => event.preventDefault());
    listen(window, "keydown", onKeyDown);
    listen(window, "keyup", onKeyUp);
    listen(window, "blur", suspend);
    listen(document, "visibilitychange", () => { if (document.hidden) suspend(); });
    listen(document, "freeze", suspend);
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

  // Out of its window (which pauses it). The canvases give their memory back.
  function detach() {
    if (!dom) return;
    suspend();
    cancelAnimationFrame(frame);
    frame = 0;
    listeners.splice(0).forEach((off) => off());
    for (const canvas of [dom.action, dom.bricks]) {
      canvas.width = 0;
      canvas.height = 0;
    }
    dom.field.remove();
    dom = null;
    pen = null;
    wall = null;
    place = null;
  }

  return { attach, detach, togglePause, next, restart, snapshot, view, inProgress };
}
