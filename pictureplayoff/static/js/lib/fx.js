// Show effects: ticker-tape confetti and synthesized broadcast sounds.
// Both stay silent/still when the viewer prefers reduced motion or muted sound.
import { prefersReducedMotion, storage } from "./util.js";

// ------------------------------------------------------------------ confetti
let particles = [];
let frame = null;
let canvas = null;
let ctx = null;

function ensureCanvas() {
  if (!canvas) {
    canvas = document.getElementById("confetti");
    ctx = canvas.getContext("2d");
  }
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = window.innerWidth * ratio;
  canvas.height = window.innerHeight * ratio;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
}

function tick() {
  const width = window.innerWidth;
  const height = window.innerHeight;
  ctx.clearRect(0, 0, width, height);
  const now = performance.now();
  particles = particles.filter((p) => now - p.born < p.life && p.y < height + 40);
  for (const p of particles) {
    p.vy += 0.045;
    p.vx *= 0.992;
    p.vy *= 0.992;
    p.x += p.vx + Math.sin((now + p.seed) / 380) * 0.6;
    p.y += p.vy;
    p.spin += p.spinSpeed;
    const flip = Math.cos(p.spin);
    const fade = Math.min(1, (p.life - (now - p.born)) / 600);
    ctx.save();
    ctx.globalAlpha = Math.max(0, fade);
    ctx.translate(p.x, p.y);
    ctx.rotate(p.angle + p.spin * 0.2);
    ctx.fillStyle = p.color;
    ctx.fillRect(-(p.w * flip) / 2, -p.h / 2, p.w * flip, p.h);
    ctx.restore();
  }
  if (particles.length) {
    frame = requestAnimationFrame(tick);
  } else {
    ctx.clearRect(0, 0, width, height);
    frame = null;
  }
}

export function confetti({ colors = ["#FFB81C", "#F3F6FF"], count = 140, mode = "rain" } = {}) {
  if (prefersReducedMotion()) return;
  ensureCanvas();
  const width = window.innerWidth;
  const height = window.innerHeight;
  const now = performance.now();
  for (let i = 0; i < count; i += 1) {
    const fromLeft = i % 2 === 0;
    const cannon = mode === "cannons";
    particles.push({
      x: cannon ? (fromLeft ? -10 : width + 10) : Math.random() * width,
      y: cannon ? height * (0.55 + Math.random() * 0.3) : -20 - Math.random() * height * 0.4,
      vx: cannon ? (fromLeft ? 1 : -1) * (5 + Math.random() * 7) : (Math.random() - 0.5) * 1.5,
      vy: cannon ? -(8 + Math.random() * 9) : 1.5 + Math.random() * 2.5,
      w: 6 + Math.random() * 5,
      h: 12 + Math.random() * 12,
      angle: Math.random() * Math.PI,
      spin: Math.random() * Math.PI,
      spinSpeed: 0.08 + Math.random() * 0.12,
      color: colors[Math.floor(Math.random() * colors.length)],
      born: now + Math.random() * (cannon ? 500 : 900),
      life: 4200 + Math.random() * 1800,
      seed: Math.random() * 1000,
    });
  }
  if (!frame) frame = requestAnimationFrame(tick);
}

export function clearConfetti() {
  particles = [];
}

// -------------------------------------------------------------------- sound
let audio = null;
let master = null;

export const sound = {
  get enabled() {
    return storage.get("sound", null);
  },
  set enabled(value) {
    storage.set("sound", Boolean(value));
  },
};

// What a page does about sound until someone presses a speaker button (that choice then holds on every page of
// this browser): the big screen plays it, and players' devices start muted, the host's too, except in a game with
// AI voices, which the host's device reads aloud. main.js sets it for the page on screen.
let pageDefault = false;

export function setSoundDefault(value) {
  pageDefault = Boolean(value);
}

export function soundOn(defaultValue = pageDefault) {
  const saved = sound.enabled;
  return saved === null ? defaultValue : saved;
}

// The pictures' music (music.js) plays wherever a picture is opened, until someone switches the sound off with a
// speaker button: then it's muted too, on every page of this browser.
export function musicOn() {
  return sound.enabled !== false;
}

// Whether this page makes any sound: the show's sounds, or (in a game with music, `music`) the pictures' music. A
// speaker button shows it: red while the page stays silent, and pressing it switches the other way.
export function audible(music = false) {
  return soundOn() || (music && musicOn());
}

// The chat's sound has its own switch (the bell in the chat), on by default: the chime for a new message, which is
// personal news, while the show's drumrolls and fanfares are for the big screen; and the AI voices that play by
// themselves (voices.js).
export function chatSoundOn() {
  return storage.get("chatSound", true) !== false;
}

export function setChatSound(value) {
  storage.set("chatSound", Boolean(value));
}

// Screens that show whether sound may play ("Turn on sound") redraw when that changes.
const audioListeners = new Set();

export function onAudioChange(listener) {
  audioListeners.add(listener);
}

function context() {
  if (!audio) {
    const AudioContext = window.AudioContext || window.webkitAudioContext;
    if (!AudioContext) return null;
    audio = new AudioContext();
    master = audio.createGain();
    master.gain.value = 0.28;
    master.connect(audio.destination);
    audio.addEventListener?.("statechange", () => audioListeners.forEach((listener) => listener()));
  }
  if (audio.state === "suspended" || audio.state === "interrupted") audio.resume().catch(() => {});
  return audio;
}

// Browsers only allow audio after a tap; call this from any user gesture. Older iPhones also need a
// sound started during the tap, so a silent one plays. Resolves true once sound can play.
export function unlockAudio() {
  const ac = context();
  if (!ac) return Promise.resolve(false);
  if (ac.state === "running") return Promise.resolve(true);
  try {
    const source = ac.createBufferSource();
    source.buffer = ac.createBuffer(1, 1, 22050);
    source.connect(ac.destination);
    source.start(0);
  } catch { /* nothing to unlock with */ }
  const settled = ac.resume().then(() => ac.state === "running", () => false);
  // Some browsers never settle while the page is in the background: don't wait forever.
  return Promise.race([settled, new Promise((resolve) => { setTimeout(() => resolve(ac.state === "running"), 1500); })]);
}

// Someone asked for sound (Turn on sound, or the speaker button): on iPhones and iPads it then plays even
// with the silent switch on, like a video would.
export function wantSound() {
  try {
    if (navigator.audioSession) navigator.audioSession.type = "playback";
  } catch { /* not supported */ }
  return unlockAudio();
}

// True until the browser lets this page play sound (it needs one click or tap first).
export function audioLocked() {
  return !audio || audio.state !== "running";
}

function noiseBuffer(ac, seconds) {
  const buffer = ac.createBuffer(1, Math.floor(ac.sampleRate * seconds), ac.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < data.length; i += 1) data[i] = Math.random() * 2 - 1;
  return buffer;
}

function burst(ac, at, duration, frequency, gainValue, type = "bandpass") {
  const source = ac.createBufferSource();
  source.buffer = noiseBuffer(ac, duration);
  const filter = ac.createBiquadFilter();
  filter.type = type;
  filter.frequency.value = frequency;
  const gain = ac.createGain();
  gain.gain.setValueAtTime(gainValue, at);
  gain.gain.exponentialRampToValueAtTime(0.001, at + duration);
  source.connect(filter).connect(gain).connect(master);
  source.start(at);
}

function tone(ac, at, frequency, duration, gainValue, wave = "sawtooth") {
  const osc = ac.createOscillator();
  osc.type = wave;
  osc.frequency.value = frequency;
  const filter = ac.createBiquadFilter();
  filter.type = "lowpass";
  filter.frequency.value = 2200;
  const gain = ac.createGain();
  gain.gain.setValueAtTime(0.0001, at);
  gain.gain.exponentialRampToValueAtTime(gainValue, at + 0.03);
  gain.gain.exponentialRampToValueAtTime(0.0001, at + duration);
  osc.connect(filter).connect(gain).connect(master);
  osc.start(at);
  osc.stop(at + duration + 0.05);
}

export const sfx = {
  whoosh() {
    const ac = context();
    if (!ac) return;
    const t = ac.currentTime;
    const source = ac.createBufferSource();
    source.buffer = noiseBuffer(ac, 0.7);
    const filter = ac.createBiquadFilter();
    filter.type = "bandpass";
    filter.Q.value = 1.2;
    filter.frequency.setValueAtTime(300, t);
    filter.frequency.exponentialRampToValueAtTime(3200, t + 0.45);
    const gain = ac.createGain();
    gain.gain.setValueAtTime(0.001, t);
    gain.gain.exponentialRampToValueAtTime(0.9, t + 0.2);
    gain.gain.exponentialRampToValueAtTime(0.001, t + 0.65);
    source.connect(filter).connect(gain).connect(master);
    source.start(t);
  },
  drumroll(seconds = 1.6) {
    const ac = context();
    if (!ac) return;
    const t = ac.currentTime;
    const hits = Math.floor(seconds * 22);
    for (let i = 0; i < hits; i += 1) {
      burst(ac, t + i / 22, 0.07, 1800, 0.12 + (i / hits) * 0.45);
    }
  },
  hit() {
    const ac = context();
    if (!ac) return;
    const t = ac.currentTime;
    tone(ac, t, 70, 0.6, 0.9, "sine");
    burst(ac, t, 1.4, 6000, 0.5, "highpass");
  },
  fanfare() {
    const ac = context();
    if (!ac) return;
    const t = ac.currentTime;
    [523.25, 659.25, 783.99, 1046.5].forEach((frequency, i) => tone(ac, t + i * 0.14, frequency, 0.55, 0.32));
    [523.25, 659.25, 783.99].forEach((frequency) => tone(ac, t + 0.6, frequency, 1.2, 0.22));
  },
  pop() {
    const ac = context();
    if (!ac) return;
    tone(ac, ac.currentTime, 880, 0.12, 0.35, "sine");
  },
  tick() {
    const ac = context();
    if (!ac) return;
    burst(ac, ac.currentTime, 0.03, 4000, 0.25);
  },
  // Time's up: a short game-show buzzer.
  buzzer() {
    const ac = context();
    if (!ac) return;
    const t = ac.currentTime;
    tone(ac, t, 155, 0.8, 0.45, "square");
    tone(ac, t, 164, 0.8, 0.35, "sawtooth");
  },
  // A soft two-note "ding" for a new chat message. Silent until the page may play sound, so
  // chimes never pile up and burst out on the first tap.
  chime() {
    if (audioLocked()) return;
    const ac = context();
    const t = ac.currentTime;
    tone(ac, t, 880, 0.32, 0.12, "sine");
    tone(ac, t + 0.1, 1318.5, 0.5, 0.09, "sine");
  },
  // The brick breaker (lib/bricks.js). Like the chime, these stay silent until the page may play sound.
  // A broken brick: each one in a row (`run`, since the ball last left the paddle) rings a step higher.
  brick(run = 0) {
    if (audioLocked()) return;
    const ac = context();
    const steps = [0, 2, 4, 7, 9, 12, 14, 16, 19, 21, 24];
    tone(ac, ac.currentTime, 523.25 * 2 ** (steps[Math.min(run, steps.length - 1)] / 12), 0.1, 0.16, "triangle");
  },
  paddle() {
    if (audioLocked()) return;
    const ac = context();
    tone(ac, ac.currentTime, 196, 0.09, 0.3, "sine");
  },
  wall() {
    if (audioLocked()) return;
    const ac = context();
    burst(ac, ac.currentTime, 0.02, 2600, 0.07);
  },
  // A capsule caught: three notes up for a good one, three down for a bad one.
  powerUp() {
    if (audioLocked()) return;
    const ac = context();
    const t = ac.currentTime;
    [659.25, 880, 1174.66].forEach((frequency, i) => tone(ac, t + i * 0.07, frequency, 0.16, 0.18, "triangle"));
  },
  powerDown() {
    if (audioLocked()) return;
    const ac = context();
    const t = ac.currentTime;
    [392, 311.13, 233.08].forEach((frequency, i) => tone(ac, t + i * 0.08, frequency, 0.18, 0.16, "square"));
  },
  // The last ball fell past the paddle.
  lostBall() {
    if (audioLocked()) return;
    const ac = context();
    const t = ac.currentTime;
    tone(ac, t, 330, 0.22, 0.26, "sawtooth");
    tone(ac, t + 0.16, 220, 0.42, 0.26, "sawtooth");
  },
  // Blot hunt (lib/blots.js), silent until the page may play sound too. A tile uncovered: a soft tap. A
  // bigger opening adds a quick run of notes up, longer the more tiles it uncovered.
  uncover(tiles = 1) {
    if (audioLocked()) return;
    const ac = context();
    const t = ac.currentTime;
    tone(ac, t, 740, 0.07, 0.14, "triangle");
    if (tiles < 4) return;
    const notes = Math.min(5, Math.floor(Math.log2(tiles)));
    [880, 1046.5, 1318.5, 1568, 1760].slice(0, notes).forEach((frequency, i) => tone(ac, t + 0.04 + i * 0.045, frequency, 0.12, 0.08, "triangle"));
  },
  // A flag planted (a knock), or pulled up (a lower one).
  flag(on = true) {
    if (audioLocked()) return;
    const ac = context();
    const t = ac.currentTime;
    tone(ac, t, on ? 587.33 : 392, 0.08, 0.18, "square");
    burst(ac, t, 0.03, on ? 3200 : 1800, 0.08);
  },
  // A blot uncovered: a wet splat.
  splat() {
    if (audioLocked()) return;
    const ac = context();
    const t = ac.currentTime;
    burst(ac, t, 0.38, 900, 0.75, "lowpass");
    tone(ac, t, 120, 0.28, 0.5, "sine");
    tone(ac, t + 0.03, 72, 0.42, 0.42, "sine");
  },
  // The grid washing away from an uncovered picture: a glittering run up, as long as the wash.
  wash(seconds = 0.9) {
    if (audioLocked()) return;
    const ac = context();
    const t = ac.currentTime;
    const notes = [523.25, 659.25, 783.99, 1046.5, 1318.5, 1568, 2093];
    notes.forEach((frequency, i) => tone(ac, t + (i * seconds) / notes.length, frequency, 0.3, 0.1, "triangle"));
  },
};
