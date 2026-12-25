// The AI players' voices (the lobby's AI voices). Every AI line in a game's chat can be read aloud, and only the
// host's device plays them by itself, one after another in the order of the chat, so a room full of devices
// never echoes: everyone else taps a message's Play button to hear it on their own device. The server holds each
// new line back while it waits for its voice: it shows in everyone's chat once the host's device starts reading it
// aloud, or says it won't (POST /api/rooms/{code}/chat/{id}/shown), and by itself when nobody is there to read it.
// A line paused on the host's device (with its Pause button, or outside the page: a media key, headphones taken off)
// keeps the voices quiet until it plays again or the game moves to its next step, and lines that come meanwhile show
// without their voice. Of the host's pages in one browser (their game page, and a big screen opened from its menu), one reads the
// voices: the big screen while it's on screen, else the game page. Each message's button plays it, again too,
// and pauses it. A line is read aloud the first time a device asks for it (POST /api/rooms/{code}/chat/{id}/voice),
// so lines nobody hears cost nothing. The AI characters page plays a character's sample here as well, and the Lounge
// reads its characters' lines aloud here too (see followLounge): one voice at a time, on one audio element, because an
// iPhone lets a page play sound by itself only through an element that has played during a tap.
import { avatar, playersById, spinner } from "./components.js";
import { api } from "./lib/api.js";
import { chatSoundOn, soundOn } from "./lib/fx.js";
import { cls, html } from "./lib/html.js";
import { t, tc } from "./lib/i18n.js";
import { icon } from "./lib/icons.js";
import { storage } from "./lib/util.js";
import { registerActions, state, toast, update } from "./state.js";

// A line the chat has left behind doesn't play by itself: when its turn comes, a message this much newer is in.
// (A line held back for its voice always plays: the room hasn't heard it yet.)
const STALE_MS = 2 * 60 * 1000;
// A tiny silent WAV, played during a tap so this page may play the voices by themselves afterwards.
const SILENCE = "data:audio/wav;base64,UklGRuwAAABXQVZFZm10IBAAAAABAAEAQB8AAEAfAAABAAgAZGF0YcgAAACAgICAgICAgICAgICA"
  + "gICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICA"
  + "gICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICA"
  + "gICAgICAgICAgICAgICAgICAgICAgICAgA==";

const player = typeof Audio === "function" ? new Audio() : null;
let primed = false; // the element has played during a tap
let blocked = false; // the browser wants a tap before this page may play by itself again
let current = null; // what plays or loads now: { key, id, auto, load, failed, src, paused }
let queue = []; // other new lines waiting to play by themselves, in chat order (the held ones are found in the chat)
let heard = new Set(); // this game's lines that are no news here: queued, played, let go, or there before
let gameId = null; // the game followed: null starts afresh with the next room view
let step = ""; // the step of the game followed (a line paused in it is put away when the game moves on)
let roomCode = "";
const clips = new Map(); // chat message id -> its clip's URL
const pending = new Map(); // chat message id -> the request reading it aloud
const shownHere = new Set(); // held lines this page started reading aloud, or let go: they show here at once
let reportedGame = null; // the game whose voice failure was already shown once
let blockedGame = null; // the game where this page already said it needs a tap

// ------------------------------------------------------------------ state
function setStatus(status = "") {
  update((s) => { s.ui.voice = current && status ? { key: current.key, status } : null; });
}

// What a voice button shows: "loading", "playing", "paused" or "" (nothing playing there).
export function voiceStatus(key) {
  return state.ui.voice?.key === key ? state.ui.voice.status : "";
}

const messageKey = (id) => `m:${id}`;
const sampleKey = (id) => `s:${id}`;

// The chat message being read aloud on this device, if any. A line held back for its voice counts once its voice
// starts (until then nothing shows its words: the chat, the peek by the Chat button, the big screen's caption).
export function speakingMessage(room = state.room) {
  const key = state.ui.voice?.key || "";
  if (!key.startsWith("m:") || !room) return null;
  const message = room.chat.messages.find((m) => m.id === key.slice(2));
  return message && lineShown(message) ? message : null;
}

// Whether a chat line is on screen yet. One held back for its voice (only the host's devices get those) shows
// once this page starts reading it aloud, or lets it go; for everyone else, once the server shows it.
export function lineShown(message) {
  return !message.held || shownHere.has(message.id);
}

function findMessage(id) {
  return (state.room?.chat.messages || []).find((m) => m.id === id) || null;
}

const inLounge = () => state.route.name === "lounge";
const loungeLine = (id) => (state.lounge?.messages || []).find((m) => m.id === id) || null;

// The newest message in the chat came this long after `message`.
function behind(message) {
  const messages = state.room?.chat.messages || [];
  const newest = messages.length ? Date.parse(messages[messages.length - 1].createdAt) : NaN;
  return newest - Date.parse(message.createdAt);
}

// ------------------------------------------------------------- whose turn
// The host's device reads the voices. Of the host's pages of the game in this browser, one does: the big screen
// while it's on screen with its sound on, else the game page. The page reading them says so in this browser's
// storage, again and again; another page takes over once it stops (it closed, went to the background, muted, or
// its line is paused). A page going to the background finishes the line it's reading first, and the big screen
// waits for that too. None reads them while the chat's bell is off (it's this browser's, so it holds on every page
// of it) or while someone has paused the AI chat (the view's chat.paused).
const TURN_KEY = "voiceTurn"; // { tab, code, watch, playing, at }
const TURN_MS = 4000; // a turn not renewed for this long is over
const GRACE_MS = 1500; // with no page reading, held lines are let go after this (another page may take over first)
const TAB = Math.random().toString(36).slice(2);
let reading = false; // this page reads the voices now
let quietSince = 0; // since when no page of this browser reads them

const followed = (room = state.room) => Boolean(room && ["room", "watch"].includes(state.route.name) && state.route.params.code === room.code);

function wantsTurn() {
  const room = state.room;
  return Boolean(player && followed(room) && room.code === roomCode && room.me?.isHost && room.options?.voices
    && room.phase !== "closed" && soundOn() && chatSoundOn() && !room.chat?.paused && !blocked && !current?.paused
    && (!document.hidden || (reading && current?.auto)));
}

function turnNow() {
  const turn = storage.get(TURN_KEY, null);
  return turn && turn.code === roomCode && Date.now() - turn.at < TURN_MS ? turn : null;
}

// Take the turn, keep it or give it back, and say whether this page reads the voices now. A page that loses it
// stops the line it was playing by itself: the other page goes on from the next one. (A paused line stays, so its
// Play button goes on from where it was.)
function syncTurn() {
  const turn = turnNow();
  let now = false;
  if (wantsTurn()) {
    const watch = state.route.name === "watch";
    now = !turn || turn.tab === TAB || (watch && !turn.watch && !turn.playing);
    if (now) storage.set(TURN_KEY, { tab: TAB, code: roomCode, watch, playing: Boolean(current?.auto), at: Date.now() });
  } else if (turn?.tab === TAB) {
    storage.set(TURN_KEY, null);
  }
  if (reading && !now) {
    queue = [];
    if (current?.auto && !current.paused) {
      halt();
      setStatus();
    }
  }
  reading = now;
  return now;
}

// The host's big screen, open in this browser, reads the voices: this game page leaves the show's sounds to it.
export function bigScreenHere() {
  if (state.route.name !== "room") return false;
  const turn = turnNow();
  return Boolean(turn?.watch && turn.tab !== TAB);
}

// A held line shows in everyone's chat: this page started reading it aloud, or won't.
function reveal(id) {
  heard.add(id);
  if (shownHere.has(id)) return;
  shownHere.add(id);
  update(); // it shows here at once
  api.post(`/api/rooms/${roomCode}/chat/${id}/shown`, {}).catch(() => {}); // the server shows it by itself anyway
}

// Held lines no page of this browser is going to read (the sound or the chat's bell is off, the page is in the
// background, its line is paused, or the browser wants a tap first) show at once, for everyone. Only the host's pages
// get held lines.
function letGo(room) {
  if (!room?.me?.isHost) return;
  if (turnNow()) {
    quietSince = 0;
    return;
  }
  quietSince ||= Date.now();
  if (Date.now() - quietSince < GRACE_MS) return;
  for (const message of room.chat.messages) {
    if (message.held) reveal(message.id);
  }
}

// ---------------------------------------------------------------- playing
function clipFor(id, { again = false } = {}) {
  const known = clips.get(id) || (inLounge() ? loungeLine(id) : findMessage(id))?.audioUrl;
  if (known) return Promise.resolve(known);
  if (pending.has(id)) return pending.get(id);
  const address = inLounge() ? `/api/lounge/lines/${id}/voice` : `/api/rooms/${roomCode}/chat/${id}/voice`;
  const request = api.post(address, again ? { again: true } : {})
    .then((data) => {
      clips.set(id, data.url);
      return data.url;
    })
    .finally(() => { if (pending.get(id) === request) pending.delete(id); });
  pending.set(id, request);
  return request;
}

function halt() {
  current = null;
  if (player && !player.paused) player.pause();
}

async function start(item) {
  halt();
  current = item;
  setStatus("loading");
  let url;
  try {
    url = await item.load();
  } catch (error) {
    if (current !== item) return;
    current = null;
    setStatus();
    item.failed(error);
    pump();
    return;
  }
  if (current !== item || !player) return;
  player.src = url;
  item.src = player.src;
  try {
    await player.play();
  } catch (error) {
    if (current !== item) return;
    current = null;
    setStatus();
    if (error?.name === "NotAllowedError") {
      // The browser wants a tap first. A line held back for its voice waits for it (meanwhile another page may
      // read it, or it's let go); another new line waits at the front.
      if (item.auto) {
        blocked = true;
        if (inLounge()) loungeLetGo(); // the Lounge's lines show without their voices until a tap
        else if (!findMessage(item.id)?.held) queue.unshift(item.id);
        syncTurn();
        if (blockedGame !== gameId) {
          blockedGame = gameId;
          toast(t("Your browser needs a tap before it plays the AI voices. Tap anywhere on the page."));
        }
      } else {
        toast(t("Your browser blocked the sound. Tap play again."), "error");
      }
      return;
    }
    item.failed(error);
    pump();
    return;
  }
  if (current !== item) return;
  primed = true;
  blocked = false;
  setStatus("playing");
  item.started?.();
  if (!inLounge() && findMessage(item.id)?.held) reveal(item.id); // the line shows for everyone as its voice starts
  prefetch();
}

// The next line that plays by itself, on the page reading the voices: the first one held back for its voice, then
// any other new line the chat hasn't left behind. `take` takes it off the queue.
function nextLine({ take = false } = {}) {
  for (const message of state.room?.chat.messages || []) {
    if (!message.held || shownHere.has(message.id) || message.id === current?.id) continue;
    if (message.voice) return message;
    if (take) reveal(message.id); // its voice is gone: it shows without one
  }
  for (let index = 0; index < queue.length; index += 1) {
    const message = findMessage(queue[index]);
    if (!message?.voice || message.held || behind(message) > STALE_MS) {
      if (take) queue.splice(index--, 1);
      continue;
    }
    if (take) queue.splice(index, 1);
    return message;
  }
  return null;
}

function pump() {
  if (current || !player || document.hidden) return;
  if (inLounge()) return loungePump();
  if (!reading) return;
  const message = nextLine({ take: true });
  if (!message) return;
  const id = message.id;
  start({ key: messageKey(id), id, auto: true, load: () => clipFor(id), failed: (error) => autoFailed(error, id) });
}

// While one line plays, the next one is read aloud already, so it follows without a pause.
function prefetch() {
  const next = inLounge() ? loungeLine(loungeQueue[0]) : reading ? nextLine() : null;
  if (next) clipFor(next.id).catch(() => {});
}

function finished() {
  if (!current || player.src !== current.src) return;
  current = null;
  setStatus();
  syncTurn(); // a page in the background gives the turn back once its line is over
  pump();
}

// A line paused here, or played again: while it's paused, this page doesn't read the voices (it gives the turn
// back, and lines waiting are let go), and once it plays again, what comes after it plays by itself again.
function setPaused(item, value) {
  item.paused = value;
  setStatus(value ? "paused" : "playing");
  syncTurn();
}

if (player) {
  player.preload = "auto";
  player.addEventListener("ended", finished);
  player.addEventListener("error", () => {
    if (!current?.src || player.src !== current.src) return;
    const item = current;
    finished();
    item.failed(new Error(t("This voice couldn't be played.")));
  });
  // Paused outside the page (a media key, headphones taken off, the system's media controls): the line counts as
  // paused, as if its Pause button were pressed, so nothing waits for it to end. Not the pause that comes right
  // before a line's end, nor this page's own (its Pause button, or a line stopped for another).
  player.addEventListener("pause", () => {
    if (!current?.src || current.paused || player.src !== current.src || !player.paused || player.ended) return;
    setPaused(current, true);
  });
  // Played again outside the page.
  player.addEventListener("playing", () => {
    if (current?.paused && player.src === current.src) setPaused(current, false);
  });
}

// A line that played by itself and failed shows without its voice; the failure is said once a game (with voices
// off for good, every line would fail).
function autoFailed(error, id) {
  if (findMessage(id)?.held) reveal(id);
  if (reportedGame === gameId) return;
  reportedGame = gameId;
  toast(error.message || t("Something went wrong."), "error");
}

function manualFailed(error) {
  toast(error.message || t("Something went wrong."), "error");
}

// Nothing else plays by itself until the line plays again (or the game moves on), and lines that come meanwhile show
// without their voice: the room's chat doesn't wait for this page.
function pause() {
  if (!current || !player) return;
  const item = current;
  item.paused = true; // before the element says so: this pause is the page's own
  player.pause();
  setPaused(item, true);
}

async function resume() {
  if (!current || !player) return;
  const item = current;
  item.paused = false;
  try {
    await player.play();
    if (current === item) setPaused(item, false);
  } catch {
    if (current === item) item.paused = true;
    toast(t("Your browser blocked the sound. Tap play again."), "error");
  }
}

function toggleCurrent() {
  const status = state.ui.voice?.status;
  if (status === "playing") pause();
  else if (status === "paused") resume();
  else {
    halt(); // still loading: a second tap means "never mind"
    setStatus();
  }
}

// A message's play button: plays it from the start (pausing what played). On the page reading the voices, what
// waits after it goes on by itself afterwards, and what waited before it is skipped; anywhere else, it's that line.
function toggleMessage(id) {
  if (current?.key === messageKey(id)) return toggleCurrent();
  if (inLounge()) {
    const order = (state.lounge?.messages || []).map((m) => m.id);
    const at = order.indexOf(id);
    for (const skipped of loungeQueue.filter((next) => order.indexOf(next) <= at)) loungeReveal(skipped);
    loungeQueue = loungeQueue.filter((next) => order.indexOf(next) > at);
    return start({ key: messageKey(id), id, auto: false, load: () => clipFor(id, { again: true }), failed: manualFailed,
      started: () => loungeReveal(id) });
  }
  const order = (state.room?.chat.messages || []).map((m) => m.id);
  const at = order.indexOf(id);
  queue = queue.filter((next) => order.indexOf(next) > at);
  return start({ key: messageKey(id), id, auto: false, load: () => clipFor(id, { again: true }), failed: manualFailed });
}

// The AI characters page: a character's sample. `load` gives its URL.
export function toggleSample(characterId, load) {
  if (current?.key === sampleKey(characterId)) return toggleCurrent();
  queue = [];
  return start({ key: sampleKey(characterId), id: characterId, auto: false, load, failed: manualFailed });
}

export function playSample(characterId, url) {
  queue = [];
  return start({ key: sampleKey(characterId), id: characterId, auto: false, load: async () => url, failed: manualFailed });
}

// Nothing plays any more, and nothing waits (the speaker switched off, another page).
export function stopVoices() {
  queue = [];
  if (!current) return;
  halt();
  setStatus();
}

// ------------------------------------------------------------- following
// Every room view (and every second): on the page reading the voices, the lines held back for their voice play by
// themselves, and so do other lines that came in while it reads them (what came before isn't news). Held lines
// nobody here will read are let go.
export function followVoices(room) {
  if (!followed(room)) return;
  roomCode = room.code;
  for (const message of room.chat.messages) {
    if (message.audioUrl) clips.set(message.id, message.audioUrl);
  }
  if (room.gameId !== gameId) {
    if (gameId) stopVoices(); // a rematch: the last game's lines stop
    gameId = room.gameId;
    queue = [];
    shownHere.clear();
    heard = new Set(room.chat.messages.filter((m) => !m.held).map((m) => m.id));
  }
  // A paused line keeps the voices quiet for the step of the game it was paused in: once the game moves on (a new
  // round, the vote, the results), it's put away, and the new step's lines play by themselves.
  const next = `${room.phase}:${room.round?.number || 0}`;
  if (next !== step) {
    step = next;
    if (current?.paused) {
      halt();
      setStatus();
    }
  }
  const now = syncTurn();
  for (const message of room.chat.messages) {
    if (message.held || heard.has(message.id)) continue;
    heard.add(message.id);
    if (now && message.voice) queue.push(message.id);
  }
  letGo(room);
  pump();
}

// Another page: its voices stop, and coming back to the game (or the Lounge) starts afresh.
export function voicesFollowRoute(route) {
  if (route.name !== "lounge") forgetLounge();
  if (["room", "watch"].includes(route.name) && route.params.code === roomCode && gameId) return;
  stopVoices();
  gameId = null;
  queueMicrotask(syncTurn); // once the new route is in place: it gives the turn back
}

// The speaker button (and the chat's bell): switched off, the voices stop too (and held lines are let go); on, they
// play here again.
export function voicesFollowSound(on) {
  if (!on) stopVoices();
  if (state.room) followVoices(state.room);
  if (inLounge() && state.lounge) followLounge(state.lounge);
}

// ---------------------------------------------------------------- the Lounge
// The Lounge (screens/lounge.js) is this browser's own conversation. With AI voices on, its page reads each new line of
// the characters aloud by itself, one after another, and a line shows as its voice starts: at once when it won't be
// read aloud here (the sound is off, the page is in the background, a line is paused, or the browser wants a tap
// first). Lines that were there when the page started following the conversation are no news. Every line's Play
// button plays it, as in a game.
let loungeId = null; // the conversation followed
let loungeQueue = []; // new lines that play by themselves, in order
let loungeSeen = new Set(); // its lines that are no news here
const loungeHeld = new Set(); // new lines hidden until their voice starts
let loungeReported = null; // the conversation whose voice failure was already shown once

function loungeAuto(view = state.lounge) {
  return Boolean(player && inLounge() && view?.options?.voices && soundOn() && !blocked && !document.hidden && !current?.paused);
}

function loungeReveal(id) {
  if (loungeHeld.delete(id)) update();
}

// Lines waiting for their voice show now, without it.
function loungeLetGo() {
  loungeQueue = [];
  if (!loungeHeld.size) return;
  loungeHeld.clear();
  update();
}

function forgetLounge() {
  if (!loungeId) return;
  loungeId = null;
  loungeQueue = [];
  loungeHeld.clear();
}

function loungePump() {
  while (loungeQueue.length) {
    const id = loungeQueue.shift();
    const message = loungeLine(id);
    if (!message?.voice) {
      loungeReveal(id);
      continue;
    }
    start({
      key: messageKey(id), id, auto: true, load: () => clipFor(id), started: () => loungeReveal(id),
      failed: (error) => {
        loungeReveal(id);
        if (loungeReported === loungeId) return;
        loungeReported = loungeId;
        toast(error.message || t("Something went wrong."), "error");
      },
    });
    return;
  }
}

// Whether a line of the Lounge is on screen yet (one waiting for its voice isn't).
export function loungeLineShown(message) {
  return !loungeHeld.has(message.id);
}

// Every view of the conversation (and every second): new lines of the characters wait for their voice and play.
export function followLounge(view) {
  if (!view || !inLounge()) {
    if (loungeId && !view) {
      stopVoices();
      forgetLounge();
    }
    return;
  }
  for (const message of view.messages) {
    if (message.audioUrl) clips.set(message.id, message.audioUrl);
  }
  if (view.id !== loungeId) {
    if (loungeId) stopVoices();
    loungeId = view.id;
    loungeQueue = [];
    loungeHeld.clear();
    loungeSeen = new Set(view.messages.map((m) => m.id));
    return;
  }
  const auto = loungeAuto(view);
  for (const message of view.messages) {
    if (loungeSeen.has(message.id)) continue;
    loungeSeen.add(message.id);
    if (auto && message.voice) {
      loungeQueue.push(message.id);
      loungeHeld.add(message.id);
    }
  }
  if (!auto) loungeLetGo();
  pump();
}

// A page in the background doesn't read the voices (it finishes the line it's reading), so it saves up no lines:
// back on screen, only the ones still waiting for their voice and new ones play.
document.addEventListener("visibilitychange", () => {
  syncTurn();
  if (!document.hidden && state.room) followVoices(state.room);
  if (inLounge() && state.lounge) followLounge(state.lounge); // in the background, the Lounge's lines show at once
});

setInterval(() => {
  if (state.room && followed()) followVoices(state.room);
  else if (reading) syncTurn();
  if (inLounge() && state.lounge) followLounge(state.lounge);
}, 1000);

// A page that closes gives its turn back at once, so another page of the host's goes on without a pause.
window.addEventListener("pagehide", () => {
  if (turnNow()?.tab === TAB) storage.set(TURN_KEY, null);
});

// The first tap on a page that plays voices by itself lets it do so later (iPhones): the host's pages, and the AI
// characters page for samples. Elsewhere only a tap on a Play button does: on an iPhone, playing even silence
// pauses music from other apps.
function prime(event) {
  if (!player) return;
  const route = state.route.name;
  const room = state.room;
  const game = ["room", "watch"].includes(route) && room?.options?.voices;
  const play = event?.target?.closest?.("[data-action='voice']");
  if (!(game && (room.me?.isHost || play)) && route !== "characters" && route !== "lounge") return;
  if (blocked) {
    blocked = false; // a tap: playing by itself may work now
    queueMicrotask(() => { if (state.room) followVoices(state.room); });
  }
  if (primed || current) return;
  player.src = SILENCE;
  const attempt = player.play();
  attempt?.then(() => {
    primed = true;
    if (!current) player.pause();
    pump();
  }).catch(() => {});
}
for (const type of ["click", "touchend", "keydown"]) document.addEventListener(type, prime, true);

// --------------------------------------------------------------- markup
function playButton(key, action, id) {
  const status = voiceStatus(key);
  const playing = status === "playing";
  const label = playing ? t("Pause") : status === "loading" ? t("Loading the voice") : tc("audio", "Play");
  return html`<button type="button" class="${cls("audio-btn", status && `is-${status}`)}" data-action="${action}" data-id="${id}"
      aria-label="${label}" title="${label}">
      ${status === "loading" ? spinner(label) : icon(playing ? "pause" : "play")}<span>${playing ? t("Pause") : tc("audio", "Play")}</span>
    </button>`;
}

// Under an AI player's line in the chat.
export function voiceButton(message) {
  return message.voice ? playButton(messageKey(message.id), "voice", message.id) : "";
}

// A character's sample on the AI characters page.
export function sampleButton(characterId) {
  return playButton(sampleKey(characterId), "voice-sample", characterId);
}

// The big screen shows who speaks, and what they say, while their line is read aloud there.
export function voiceCaption(room) {
  const message = speakingMessage(room);
  if (!message) return "";
  const author = playersById(room).get(message.playerId);
  return html`<aside class="${cls("voice-caption", voiceStatus(messageKey(message.id)) === "loading" && "is-loading")}" data-key="voice-caption"
      style="--team:${author?.color || "#FFB81C"}">
      ${author ? avatar(author, "lg") : ""}
      <div class="voice-caption__body">
        <p class="voice-caption__who"><strong>${message.authorName}</strong>${message.headline ? html`<span>${message.headline}</span>` : ""}</p>
        <p class="voice-caption__text">${message.text}</p>
      </div>
      <span class="voice-caption__bars" aria-hidden="true"><i></i><i></i><i></i></span>
    </aside>`;
}

registerActions({
  voice: (el) => toggleMessage(el.dataset.id),
});
