// Pictures move with their music. While a picture's music plays in the picture viewer, a camera moves over the
// picture inside its frame: still for the music's first HOLD seconds, so everyone takes the whole picture in, then
// shots of it, close on its subjects and wide on the whole scene, each moving and dissolving into the next, and back
// on the whole picture by the time the music has ended.
//
// How it's shot comes from the music (lib/moves.js plans it): its mood as AI planned it (`musicFeel`: calm music
// glides, dreamy music floats, playful music hops from face to face, energetic music sweeps, epic music pulls back to
// reveal, tense music pushes in, spooky music drifts in long, lingering dissolves), and the track itself, heard here:
// shots change where the music changes and on its beat, the camera goes further in where it swells, and the last shot
// settles on the whole picture once the last chord has rung out. Close shots aim for the picture's subjects (skin,
// striking color and detail, near the middle), measured once the picture has loaded. The picture sits in a frame of
// its own shape (components.js), with a second copy of it on top for the dissolves, and never leaves it.
//
// It keeps to the music's own clock (music.js: musicClock): with the music paused or loading, the picture holds still
// where it is. On a screen that only shows the host's Play all with music (players' devices, the big screen), the
// show's clock, so every screen moves alike. Each one plans the same moves from the same picture and music. Nobody
// whose device asks for less motion gets any, and a browser without what it takes (container units, animations) shows
// the picture as before.
import { HOLD, findFocus, listen, moveFrames, planMoves } from "./lib/moves.js";
import { musicClock } from "./music.js";
import { render } from "./state.js";

const LISTEN_RATE = 22050; // samples a second the music is heard at: plenty for its loudness and beat
const DRIFT_MS = { own: 120, shared: 300 }; // how far the picture may drift from the music before it's put back
const KEEP = 24; // pictures and pieces of music remembered

const calm = typeof matchMedia === "function" ? matchMedia("(prefers-reduced-motion: reduce)") : null;
const able = typeof Element === "function" && typeof Element.prototype.animate === "function"
  && typeof CSS !== "undefined" && Boolean(CSS.supports?.("width: 1cqw"));

const looks = new Map(); // picture -> { ratio, width, focus }, once it has loaded
const sounds = new Map(); // music -> { done, sound, bpm }: what was heard in it (null when it couldn't be heard)
let shown = null; // { item, group }: the picture the viewer shows now
let live = null; // { img, twin, url, anims, duration, heard }: its moves playing, on the picture and its copy
let hearing = false; // a piece of music is being heard (one at a time: the one on screen)

function remember(map, key, value) {
  map.delete(key);
  map.set(key, value);
  while (map.size > KEEP) map.delete(map.keys().next().value);
}

// The address that names a picture, whichever copy of it is on screen (full screen shows the original).
export const lookKey = (item) => item?.displayUrl || item?.imageUrl || "";

// Whether a picture in the viewer moves with its music (`group`: the viewer's group; the slideshow plays no music).
export function movesWithMusic(item, group) {
  return able && !calm?.matches && Boolean(item?.musicUrl) && !item.videoUrl && group !== "show";
}

// The picture's shape and size once it has loaded, for its frame: { ratio, width }. Null until then.
export function frameLook(item, group) {
  return movesWithMusic(item, group) ? looks.get(lookKey(item)) || null : null;
}

// ------------------------------------------------------------- the picture
// A picture that may move has loaded: its shape and where its subjects are. Its frame is drawn to its shape then.
function measure(img) {
  const key = img.dataset.look;
  if (!key || looks.has(key) || !img.naturalWidth || !img.naturalHeight) return false;
  remember(looks, key, { ratio: img.naturalWidth / img.naturalHeight, width: img.naturalWidth, focus: focusOf(img) });
  return true;
}

function focusOf(img) {
  try {
    const width = 64;
    const height = Math.max(8, Math.min(160, Math.round((width * img.naturalHeight) / img.naturalWidth)));
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext("2d", { willReadFrequently: true });
    context.drawImage(img, 0, 0, width, height);
    return findFocus(context.getImageData(0, 0, width, height).data, width, height);
  } catch {
    return []; // the middle, then
  }
}

if (able) {
  document.addEventListener("load", (event) => {
    if (event.target instanceof HTMLImageElement && measure(event.target)) render();
  }, true);
  calm?.addEventListener?.("change", () => render());
}

// ---------------------------------------------------------------- the music
// What the picture's music does, heard once (lib/moves.js: listen), from the moment its picture is open. Every screen
// fetches it, the ones that only show the host's show too: the moves start once the picture has been still HOLD
// seconds, and it takes a moment to hear. One piece at a time, the one on screen: someone flipping through the Gallery
// doesn't leave a queue of music behind.
function hear(url, bpm) {
  let entry = sounds.get(url);
  if (!entry) {
    entry = { done: false, sound: null, bpm };
    remember(sounds, url, entry);
  }
  if (!entry.done && !hearing) hearNext();
  return entry;
}

async function hearNext() {
  const url = shown?.item?.musicUrl;
  const entry = url ? sounds.get(url) : null;
  if (!entry || entry.done) return;
  hearing = true;
  try {
    entry.sound = await heard(url, entry.bpm);
  } catch {
    entry.sound = null; // the moves follow AI's plan alone
  }
  entry.done = true;
  hearing = false;
  follow(); // its moves, or the next picture's music if the viewer moved on meanwhile
}

async function heard(url, bpm) {
  const Offline = window.OfflineAudioContext || window.webkitOfflineAudioContext;
  if (!Offline) return null;
  const response = await fetch(url);
  if (!response.ok) return null;
  const data = await response.arrayBuffer();
  let context;
  try {
    context = new Offline(1, 1, LISTEN_RATE);
  } catch {
    context = new Offline(1, 1, 44100); // an older Safari hears at its own rate only
  }
  const audio = await new Promise((resolve, reject) => {
    context.decodeAudioData(data, resolve, reject)?.catch?.(() => {});
  });
  const samples = new Float32Array(audio.length);
  for (let channel = 0; channel < audio.numberOfChannels; channel += 1) {
    const values = audio.getChannelData(channel);
    for (let i = 0; i < samples.length; i += 1) samples[i] += values[i] / audio.numberOfChannels;
  }
  return listen(samples, audio.sampleRate, bpm, () => new Promise((resolve) => { setTimeout(resolve, 0); }));
}

// ---------------------------------------------------------------- the moves
// After every render (main.js), and right after each tap, key and swipe: the picture open in the viewer, or none.
export function followMotion(item, box) {
  shown = item && box ? { item, group: box.group } : null;
  follow();
}

function follow() {
  const item = shown?.item;
  const moving = Boolean(item) && movesWithMusic(item, shown.group);
  const entry = moving ? hear(item.musicUrl, Number(item.musicFeel?.bpm) || 0) : null;
  const copies = moving ? framedPicture(item) : null;
  const clock = copies ? musicClock(item) : null;
  if (!clock) {
    stop();
    return;
  }
  const duration = clock.duration > 0 ? clock.duration : entry.sound?.duration || 0;
  if (live && (live.img !== copies.img || live.twin !== copies.twin || live.url !== item.musicUrl)) stop();
  // Still on the whole picture: the moves may be planned anew, once the music has been heard or its length is known.
  const early = clock.time < HOLD - 0.4;
  const stale = live && early && ((entry.done && !live.heard) || Math.abs(live.duration - duration) > 0.3);
  if ((!live || stale) && duration > HOLD + 3 && (entry.done || !early)) {
    stop();
    live = start(copies, item, duration, entry);
  }
  if (live) keepTo(live, clock);
}

// The picture in its frame, on screen, once its frame has its shape: { img, twin }, its copy on top of it for the
// dissolves.
function framedPicture(item) {
  const img = document.querySelector(".lightbox .lightbox__frame > .lightbox__img");
  if (!img || img.dataset.look !== lookKey(item)) return null;
  if (!looks.has(lookKey(item))) {
    if (img.complete && measure(img)) render(); // it had loaded before this page listened
    return null;
  }
  const twin = img.parentElement.querySelector(":scope > .lightbox__twin");
  return img.parentElement.classList.contains("is-framed") && twin ? { img, twin } : null;
}

function start({ img, twin }, item, duration, entry) {
  const look = looks.get(lookKey(item));
  const plan = planMoves({
    duration, sound: entry.sound, feel: item.musicFeel || {}, focus: look.focus, ratio: look.ratio, seed: item.musicUrl,
  });
  const frames = moveFrames(plan, duration, look.ratio);
  const timing = { duration: duration * 1000, fill: "none" };
  const anims = [img.animate(frames.under, timing), twin.animate(frames.over, timing)];
  for (const anim of anims) anim.pause();
  return { img, twin, url: item.musicUrl, anims, duration, heard: entry.done };
}

// The moves keep to the music: they go on while it plays, hold while it's paused or loading, and are put back where it
// is when they drift (a stall, the host's device saying where its music is).
function keepTo(motion, clock) {
  const { anims } = motion;
  const end = motion.duration * 1000;
  const at = Math.max(0, Math.min(end, clock.time * 1000));
  const drift = Math.max(...anims.map((anim) => Math.abs((anim.currentTime ?? 0) - at)));
  const put = () => { for (const anim of anims) anim.currentTime = at; }; // both copies at once: a dissolve keeps together
  if (clock.going && at < end - 50) {
    if (anims.some((anim) => anim.playState !== "running")) {
      put();
      for (const anim of anims) anim.play();
    } else if (drift > (clock.shared ? DRIFT_MS.shared : DRIFT_MS.own)) {
      put();
    }
    return;
  }
  for (const anim of anims) if (anim.playState === "running") anim.pause();
  if (drift > 30) put();
}

function stop() {
  if (!live) return;
  for (const anim of live.anims) anim.cancel();
  live = null;
}

// The music's clock moves on between renders: the moves are kept to it four times a second while a picture is open.
if (able) setInterval(() => { if (shown) follow(); }, 250);
