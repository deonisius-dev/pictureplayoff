// PicturePlayoff web app: routing, live updates, rendering and event wiring.
import { lightboxItems, setLightboxResolver, styleLightboxItems } from "./components.js";
import { afterMoments, observeRoom, skipMoment } from "./director.js";
import { api, openEvents } from "./lib/api.js";
import { chatSoundOn, onAudioChange, setSoundDefault, sfx, sound, unlockAudio, wantSound } from "./lib/fx.js";
import { html } from "./lib/html.js";
import { lang, savedLanguage, t, useLanguage } from "./lib/i18n.js";
import { morph } from "./lib/morph.js";
import { storage } from "./lib/util.js";
import { applyRoom, getAction, hooks, leaveSheet, registerActions, render, setDraft, setRenderer, setRoomListener, state, toast, update } from "./state.js";
import { artScreen } from "./screens/art.js";
import { chatInSight, chatLightboxItems, closeMention, followChat, followMention, markChatSeen, mentionKey, PEEK_MS } from "./screens/chat.js";
import { galleryDetailScreen, galleryLightboxItems, gameShareItems, galleryMoviesScreen, galleryScreen, loadMovies, movieLightboxItems } from "./screens/gallery.js";
import { homeScreen } from "./screens/home.js";
import { charactersScreen, peopleScreen } from "./screens/library.js";
import { applyLounge, loadLounge, loadLoungeGallery, loungeGalleryScreen, loungeLightboxItems, loungeScreen } from "./screens/lounge.js";
import { closePastime, pastimeFollowRoom, showLightboxItems, syncPastime } from "./screens/pastime.js";
import { followLanguage, followRound, roomLightboxItems, roomScreen } from "./screens/room.js";
import { currentSettingsTab, loadCustomAi, settingsScreen } from "./screens/settings.js";
import { enterSetup, setupScreen } from "./screens/setup.js";
import { stoppedScreen } from "./screens/stopped.js";
import { enterTour, tourFollowLanguage, tourLightboxItems, tourScreen } from "./screens/tour.js";
import { watchScreen } from "./screens/watch.js";
import { followMotion } from "./motion.js";
import { followMusic, followPlayback, musicKey, stepPlayback, stopPlayback } from "./music.js";
import { closeShare, followShare, openShare, openWanted, rememberShare, shareSheet } from "./share.js";
import { followVoices, speakingMessage, voicesFollowRoute } from "./voices.js";

const ROUTES = [
  [/^\/$/, "home", []],
  [/^\/r\/([A-Za-z]{4})\/?$/, "room", ["code"]],
  [/^\/watch\/([A-Za-z]{4})\/?$/, "watch", ["code"]],
  [/^\/gallery\/?$/, "gallery", []],
  [/^\/gallery\/lounge\/?$/, "loungeGallery", []],  // pictures made in the Lounge (game ids are hex, never "lounge")
  [/^\/gallery\/movies\/?$/, "movies", []],  // every game's winner videos
  [/^\/gallery\/([\w-]+)\/?$/, "game", ["id"]],
  [/^\/characters\/?$/, "characters", []],
  [/^\/people\/?$/, "people", []],
  [/^\/art(?:\/([\w-]+))?\/?$/, "art", ["id"]],  // /art/<style id> opens one style
  [/^\/lounge\/?$/, "lounge", []],  // hanging out with AI characters, outside the games
  [/^\/settings(?:\/([\w-]+))?\/?$/, "settings", ["tab"]],  // one address per section: /settings/ai
  [/^\/setup(?:\/([\w-]+))?\/?$/, "setup", ["company"]],  // connecting the AI: /setup/google, /setup/choose
  [/^\/tour\/?$/, "tour", []],  // a sample round to play through before anything is set up
];

// The Lounge took the place of the Studio and the chat with characters: their old addresses lead there.
const MOVED = { "/studio": "/lounge", "/characters/chat": "/lounge", "/gallery/studio": "/gallery/lounge" };

const SCREENS = {
  home: homeScreen,
  room: roomScreen,
  watch: watchScreen,
  gallery: galleryScreen,
  loungeGallery: loungeGalleryScreen,
  movies: galleryMoviesScreen,
  game: galleryDetailScreen,
  characters: charactersScreen,
  people: peopleScreen,
  art: artScreen,
  lounge: loungeScreen,
  settings: settingsScreen,
  setup: setupScreen,
  tour: tourScreen,
};

function parseRoute(path) {
  for (const [pattern, name, keys] of ROUTES) {
    const match = path.match(pattern);
    if (match) {
      const params = {};
      keys.forEach((key, index) => { params[key] = key === "code" ? match[index + 1].toUpperCase() : match[index + 1]; });
      return { name, params };
    }
  }
  return { name: "home", params: {} };
}

export function navigate(path, { replace = false } = {}) {
  if (replace) window.history.replaceState({}, "", path);
  else window.history.pushState({}, "", path);
  onRoute();
  window.scrollTo(0, 0);
}

// ------------------------------------------------------------------ loading
export async function refreshBoot() {
  try {
    const boot = await api.get("/api/bootstrap");
    update((s) => { s.boot = boot; s.rooms = boot.rooms || []; });
  } catch (error) {
    toast(error.message, "error");
  }
}

export async function loadCharacters() {
  try {
    const data = await api.get("/api/characters");
    update((s) => { s.characters = data.characters; });
  } catch (error) { toast(error.message, "error"); }
}

export async function loadPeople() {
  try {
    const data = await api.get("/api/people");
    update((s) => { s.people = data.people; s.peopleTags = data.tags || []; });
  } catch (error) { toast(error.message, "error"); }
}

export async function loadTopicDecks() {
  try {
    const data = await api.get("/api/topics");
    update((s) => { s.topicDecks = data.decks; s.topicsCanEdit = data.canEdit; s.aiDeckTopics = data.aiTopics; });
  } catch (error) { toast(error.message, "error"); }
}

// The style library. Fetched once, and again (`force`) when it changes or the language does.
export async function loadArtStyles(force = false) {
  if (state.artStyles && !force) return;
  try {
    const data = await api.get("/api/art-styles");
    update((s) => {
      s.artStyles = data.themes;
      s.photoPrompt = data.photorealisticPrompt || "";
      s.stylePrompts = {}; // a custom style may have been written again
    });
  } catch (error) { toast(error.message, "error"); }
}

// The games open on this network, and the counts on the home page's cards. The live connection keeps the games
// current, but the one a game screen had closes as the page leaves it, so the home page asks again (a game may have
// just ended).
async function loadHome() {
  try {
    const { rooms, counts } = await api.get("/api/bootstrap");
    update((s) => { s.rooms = rooms || []; if (s.boot) s.boot.counts = counts; });
  } catch { /* what the page has stays */ }
}

async function loadGames(limit = 40) {
  try {
    const data = await api.get(`/api/games?limit=${limit}`);
    update((s) => { s.games = data.games; });
  } catch (error) { toast(error.message, "error"); }
}

export async function loadGame(id) {
  try {
    const data = await api.get(`/api/games/${encodeURIComponent(id)}`);
    update((s) => { s.gameDetail = data; s.gameMissing = null; });
    if (state.route.name === "game") openWanted(gameShareItems()); // from a laptop's QR code
  } catch (error) {
    update((s) => { s.gameMissing = id; });
  }
}

// `keepDrafts` keeps model names typed but not saved yet (when only the language changed).
export async function loadSettings({ keepDrafts = false } = {}) {
  try {
    const [settings, topics] = await Promise.all([api.get("/api/settings"), api.get("/api/topics")]);
    update((s) => {
      s.settings = settings;
      s.topicDecks = topics.decks;
      s.topicsCanEdit = topics.canEdit;
      s.aiDeckTopics = topics.aiTopics;
      for (const entry of settings.items) {
        if (keepDrafts && s.ui.drafts[`set:${entry.key}`] !== undefined) continue;
        if (entry.kind !== "secret" && entry.kind !== "choice") setDraft(`set:${entry.key}`, String(entry.value ?? ""));
      }
    });
    if (state.route.name === "settings") document.title = pageTitle(state.route);
    loadCustomAi();  // where the custom AI folder is, and each failure in full: admins only
  } catch (error) { toast(error.message, "error"); }
}

async function loadRoom(code) {
  try {
    const view = await api.get(`/api/rooms/${code}`);
    applyRoom(view);
  } catch (error) {
    update((s) => { s.roomMissing = code; });
  }
}

// ------------------------------------------------------------- live updates
let closeEvents = null;
let eventsKey = null;
let libraryTimer = null;
let picturesTimer = null;

function connectEvents() {
  const route = state.route;
  const code = route.name === "room" || route.name === "watch" ? route.params.code : "";
  const lounge = route.name === "lounge"; // the server lets the Lounge's characters talk on their own while it's open
  const key = lounge ? "lounge" : code;
  if (closeEvents && eventsKey === key) return;
  closeEvents?.();
  eventsKey = key;
  closeEvents = openEvents(code || null, {
    status: (status) => {
      if (state.stopped && status === "live") return window.location.reload(); // it runs again, maybe a newer version
      if (state.conn !== status) update((s) => { s.conn = status; });
    },
    stopped: () => {
      closePastime();
      voicesFollowRoute({ name: "stopped" });
      closeLightbox(); // and the music of the picture in it
      update((s) => { s.stopped = true; s.ui.sheet = null; s.ui.menuOpen = false; });
    },
    room: (data) => {
      if (data.missing) {
        update((s) => { s.roomMissing = data.code; if (s.room?.code === data.code) s.room = null; });
      } else {
        applyRoom(data);
      }
    },
    rooms: (data) => update((s) => { s.rooms = data.rooms || []; }),
    library: () => {
      clearTimeout(libraryTimer);
      libraryTimer = setTimeout(() => {
        const name = state.route.name;
        if (name === "characters" || ["ai", "player", "lounge-invite"].includes(state.ui.sheet?.type)) loadCharacters();
        if (name === "people" || name === "room" || name === "lounge") loadPeople();
        if (name === "room" || name === "settings") loadTopicDecks();
        if (["art", "room", "lounge"].includes(name) || state.ui.sheet?.type === "style-pick") loadArtStyles(true);
      }, 250);
    },
    // A picture from the Lounge was added, painted, got music or a movie, or was deleted: the Gallery's Lounge section
    // and its Movies ask again (the Lounge itself hears about its own pictures with its conversation).
    pictures: () => {
      clearTimeout(picturesTimer);
      picturesTimer = setTimeout(() => {
        if (state.route.name === "loungeGallery") loadLoungeGallery();
        if (state.route.name === "movies") loadMovies();
      }, 150);
    },
    settings: (data) => {
      // What the AI can do now, and each key's last check: Home, Settings, the setup page and the host's game follow it.
      if (state.boot) update((s) => { s.boot.providers = data.providers; if (s.settings) s.settings.providers = data.providers; });
      // The custom AI's checks (the check command writes them too) and its folder's changes: its card follows them.
      if (state.route.name === "settings") loadCustomAi();
      // A saved key can clear the lobby’s Start button while everyone stays in the room.
      if (state.route.name === "room" && state.room?.phase === "lobby") loadRoom(state.route.params.code);
    },
    // This browser's conversation in the Lounge changed (a character wrote a line, a picture was painted, it ended).
    lounge: (data) => applyLounge(data.lounge),
    // GitHub answered whether a newer version is out (only an admin's pages hear it): for Home's note, and About.
    update: (data) => update((s) => { if (s.boot) s.boot.update = data; }),
  }, { lounge });
}

function pageTitle(route) {
  const brand = "PicturePlayoff";
  if (route.name === "room" || route.name === "watch") return `${t("Room {code}", { code: route.params.code })} · ${brand}`;
  if (route.name === "settings" && state.settings) return `${currentSettingsTab().label} · ${t("Settings")} · ${brand}`;
  // The setup page sends people to a company's site in another tab: its own tab starts with the name they look for.
  if (route.name === "setup") return `${brand} · ${t("Get ready to play")}`;
  const names = {
    gallery: t("Gallery"), loungeGallery: `${t("Lounge")} · ${t("Gallery")}`, movies: `${t("Movies")} · ${t("Gallery")}`,
    game: t("Game recap"), characters: t("AI characters"),
    people: t("People"), art: t("Art styles"), lounge: t("Lounge"), settings: t("Settings"),
    tour: t("How a game goes"),
  };
  return names[route.name] ? `${names[route.name]} · ${brand}` : brand;
}

function onRoute() {
  const moved = MOVED[window.location.pathname.replace(/\/+$/, "")];
  if (moved) window.history.replaceState({}, "", moved);
  const route = parseRoute(window.location.pathname);
  // Another game than the one this page showed last starts fresh. Going to another page and back to the
  // same game keeps everything (what the player is writing too: see followRound).
  const otherRoom = Boolean(route.params.code) && route.params.code !== state.ui.roomCode;
  // Moving between Settings sections keeps what's loaded (and model names typed but not saved yet).
  const sameSettings = route.name === "settings" && state.route.name === "settings" && state.settings;
  if (state.ui.camera) hooks.closeCamera();
  closeShare();
  rememberShare(); // a laptop's QR code opens a picture's page to share it there
  closePastime(); // a slideshow or a game doesn't follow its player to another page (it's kept, paused)
  voicesFollowRoute(route); // and voices stop
  leaveFullscreen();
  update((s) => {
    s.route = route;
    s.ui.sheet = null;
    s.ui.lightbox = null;
    s.ui.menuOpen = false;
    s.ui.langOpen = false;
    s.ui.chatOpen = false;
    s.ui.chatPeek = null;
    if (otherRoom) {
      s.ui.roomCode = route.params.code;
      s.ui.retaking = false;
      s.ui.hostPicksTopic = false;
    }
  });
  document.title = pageTitle(route);
  document.body.classList.toggle("is-watch", route.name === "watch");
  document.documentElement.classList.toggle("is-watch", route.name === "watch");
  followSoundDefault();
  // In a game, "gal-<round>" pictures come from this game's gallery sheet and "chat:<id>" from the chat.
  setLightboxResolver((group) => {
    const name = String(group);
    if (name === "show") return showLightboxItems(); // the slideshow while players wait
    if (name === "playback") return roomLightboxItems("ballot"); // the vote's Play all with music
    if (name.startsWith("style:")) return styleLightboxItems(group); // a style's example picture, on any page
    if (name === "lounge" || name.startsWith("lounge:")) return loungeLightboxItems(group); // the Lounge's pictures
    if (name === "movies") return movieLightboxItems(); // the Gallery's movies
    if (name === "tour") return tourLightboxItems(); // the tour's sample round
    if (route.name === "game" || name.startsWith("gal-")) return galleryLightboxItems(group);
    if (name.startsWith("chat:")) return chatLightboxItems(group);
    return roomLightboxItems(group);
  });
  connectEvents();
  switch (route.name) {
    case "home": loadGames(6); loadHome(); break;
    case "room": loadRoom(route.params.code); loadPeople(); loadTopicDecks(); loadArtStyles(); break;
    case "watch": loadRoom(route.params.code); break;
    case "gallery": loadGames(); break;
    case "game": loadGame(route.params.id); break;
    case "characters": loadCharacters(); break;
    case "people": loadPeople(); break;
    case "art": loadArtStyles(true); break;
    case "lounge": loadLounge(); loadPeople(); loadArtStyles(); break;
    case "loungeGallery": loadLoungeGallery(); loadArtStyles(); break;
    case "movies": loadMovies(); break;
    case "settings": if (!sameSettings) loadSettings(); break;
    case "setup": enterSetup(); break;
    case "tour": enterTour(); break;
    default: break;
  }
}

// ---------------------------------------------------------------- rendering
const app = document.getElementById("app");
let lastSheet = null;
const OVERLAYS = ".sheet, .lightbox, .drawer, .arcade"; // what holds the page still while it's open over it

// Grow a textarea with its text (morph drops inline styles, so this runs after every render too).
function autosize(el) {
  el.style.height = "auto";
  const border = el.offsetHeight - el.clientHeight;
  const max = Number(el.dataset.autosize) || 160;
  el.style.height = `${Math.min(el.scrollHeight + border, max)}px`;
  el.style.overflowY = el.scrollHeight + border > max ? "auto" : "hidden";
}

// The highlighted names sit behind the description box: keep them scrolled with its text.
function syncHighlight(input) {
  const mirror = input.parentElement?.querySelector("[data-hl-mirror]");
  if (mirror && mirror.scrollTop !== input.scrollTop) mirror.scrollTop = input.scrollTop;
}

document.addEventListener("scroll", (event) => {
  if (event.target.matches?.(".hl-field__input")) syncHighlight(event.target);
}, true);

// Sticky things under the game's top bar (the score strip, the chat rail) need its height. The page keeps
// its end clear of the dock at the bottom (the step's main button), and a chat peek on a phone sits above
// it, so they need the dock's height.
let topBarHeight = 0;
let dockHeight = -1;
function measureTopBar() {
  const bar = app.querySelector(".scorebug");
  const height = bar ? Math.round(bar.getBoundingClientRect().height) : 0;
  if (height && height !== topBarHeight) {
    topBarHeight = height;
    document.documentElement.style.setProperty("--bug-h", `${height}px`);
  }
  const dock = app.querySelector(".dock, .tour-dock");
  const dockNow = dock ? Math.round(dock.getBoundingClientRect().height) : 0;
  if (dockNow !== dockHeight) {
    dockHeight = dockNow;
    document.documentElement.style.setProperty("--dock-h", `${dockNow}px`);
  }
}

// The pages' top bar (logo, page links, language, Back to game) steps down as little as it needs when its parts
// don't fit, instead of squeezing the logo or running off the screen. How much room they take depends on the
// language and on Back to game, not only on the screen's width, so it's measured: nothing in the bar shrinks, so
// anything that doesn't fit shows as overflow. The steps are styled in app.css (data-topnav). Measured again when
// the width or the bar's words change, and when a font finishes loading (it changes the words' widths).
const TOPNAV_STEPS = ["", "wordless", "short", "icons", "tight"];
let topnavFor = "";
function fitTopnav() {
  const bar = app.querySelector(".topnav");
  const root = document.documentElement;
  if (!bar) {
    topnavFor = "";
    delete root.dataset.topnav;
    return;
  }
  const key = `${window.innerWidth}|${bar.textContent}`;
  if (key === topnavFor) return;
  topnavFor = key;
  for (const step of TOPNAV_STEPS) {
    if (step) root.dataset.topnav = step;
    else delete root.dataset.topnav;
    if (bar.scrollWidth <= bar.clientWidth) return;
  }
}
document.fonts?.addEventListener?.("loadingdone", () => {
  topnavFor = "";
  fitTopnav();
});

// On phones the Settings sections are a row that scrolls sideways: center the open one when it changes
// (only then, so a row the reader scrolled stays put).
let shownSettingsTab = null;
function revealSettingsTab() {
  const active = app.querySelector(".settings-nav__item.is-active");
  const key = active?.dataset.key || null;
  if (key === shownSettingsTab) return;
  shownSettingsTab = key;
  const nav = active?.parentElement;
  if (!nav || nav.scrollWidth <= nav.clientWidth) return;
  const box = active.getBoundingClientRect();
  const row = nav.getBoundingClientRect();
  nav.scrollLeft += box.left + box.width / 2 - (row.left + row.width / 2);
}

function renderApp() {
  if (!state.boot) return;
  const screen = state.stopped ? stoppedScreen : SCREENS[state.route.name] || homeScreen;
  morph(app, html`${screen()}${shareSheet()}`);
  revealSettingsTab();
  fitTopnav();
  measureTopBar();
  app.querySelectorAll("textarea[data-autosize]").forEach(autosize);
  app.querySelectorAll(".hl-field__input").forEach(syncHighlight);
  followChat();
  if (chatInSight()) markChatSeen();
  syncPastime();
  // A picture viewer whose pictures are gone (the ballot once the votes are in, your own picture once voting
  // starts) closes, out of browser full screen too: drawn as nothing, it would keep the page still.
  if (state.ui.lightbox && !lightboxItems().length) closeLightbox();
  followViewerMusic();
  followShare();
  // The page holds still behind whatever is open over it. That's read from the page, not the state, so nothing the
  // state still says is open but isn't drawn any more can keep the page from scrolling.
  document.body.classList.toggle("has-overlay", Boolean(app.querySelector(OVERLAYS)));
  const sheetKey = state.ui.sheet ? `${state.ui.sheet.type}:${state.ui.sheet.id || ""}` : null;
  if (sheetKey && sheetKey !== lastSheet) {
    requestAnimationFrame(() => app.querySelector(".sheet [autofocus]")?.focus());
  }
  lastSheet = sheetKey;
}

setRenderer(renderApp);

// The picture open in the viewer plays its music (music.js): after every render, and right after each tap, key and
// swipe, so the music a tap opens starts during that tap (an iPhone plays sound by itself only after one). And it
// moves with its music (motion.js).
function followViewerMusic() {
  const box = state.ui.share ? null : state.ui.lightbox; // quiet under the share sheet
  const items = box ? lightboxItems() : [];
  const item = items.length ? items[Math.min(box.index, items.length - 1)] : null;
  followMusic(item, items.length ? box : null, items.length);
  followMotion(item, items.length ? box : null);
}

// A movie in the viewer (the Gallery's Movies) starts during the tap, key or swipe that opened it or stepped to it: a
// browser plays a video with its sound by itself only then. So it's drawn right away, not at the next frame. (Called
// after those, never from a render: it renders.)
function followViewerVideo() {
  const box = state.ui.lightbox;
  const items = box ? lightboxItems() : [];
  if (!items[Math.min(box?.index ?? 0, items.length - 1)]?.videoUrl) return;
  renderApp();
  const video = app.querySelector(".lightbox__video");
  if (video?.paused && !video.ended) video.play().catch(() => {}); // still not allowed: its own play button is there
}
onAudioChange(render); // "Turn on sound" goes once the browser lets the page play sound

// New chat messages from someone else (players in a game only, not the big screen): a gentle chime, and
// while the chat is out of sight, a peek at the newest one by the Chat button.
let lastChime = 0;
let peekTimer = 0;
function noticeNewMessages(previous, room) {
  if (state.route.name !== "room" || !previous || previous.gameId !== room.gameId || !room.me) return;
  // A line held back for its voice (the host's devices get those) is news once it's shown.
  const seen = new Set(previous.chat.messages.filter((m) => !m.held).map((m) => m.id));
  const fresh = room.chat.messages.filter((m) => !m.held && !seen.has(m.id) && !m.noResponse && m.playerId !== room.me.id);
  if (!fresh.length) return;
  const now = Date.now();
  const speaking = speakingMessage(room); // its voice is the news: no chime over it
  if (chatSoundOn() && now - lastChime > 700 && !fresh.some((m) => m.id === speaking?.id)) {
    lastChime = now;
    sfx.chime();
  }
  if (!chatInSight()) {
    state.ui.chatPeek = { id: fresh[fresh.length - 1].id, at: now };
    clearTimeout(peekTimer);
    peekTimer = setTimeout(render, PEEK_MS + 50); // and then it goes
  }
}

// Until someone presses a speaker button, the big screen plays sound and players' devices start muted. So does the
// host's, except in a game with AI voices: the host's device reads them aloud (voices.js). The Lounge is this browser's
// own: its characters' voices play here.
function followSoundDefault() {
  const route = state.route;
  const room = state.room;
  const hostsVoices = route.name === "room" && room?.code === route.params.code && Boolean(room.me?.isHost && room.options?.voices);
  setSoundDefault(route.name === "watch" || route.name === "lounge" || route.name === "tour" || hostsVoices);
}

setRoomListener((previous, room) => {
  followSoundDefault(); // before anything else here plays a sound
  // A slideshow or a game closes when its player's picture is ready, and when the wait is over.
  pastimeFollowRoom(previous, room);
  // After the crowning, the host's Back to Home ends the party: every player's game screen goes back to the
  // home page (once a ceremony still playing here is over), and the others hear why. Opening the game's
  // address later shows that it's over.
  if (previous && previous.phase !== "closed" && room.phase === "closed" && room.sentHome && room.me
      && state.route.name === "room" && state.route.params.code === room.code) {
    afterMoments(() => {
      if (state.route.name !== "room" || state.route.params.code !== room.code) return; // they've moved on already
      state.rooms = (state.rooms || []).filter((open) => open.code !== room.code); // it's over: no "Back to game"
      navigate("/", { replace: true });
      if (!room.me.isHost) toast(t("The host ended the game. Thanks for playing!"), "info", 6500);
    });
    return;
  }
  observeRoom(previous, room);
  // A new step of the game starts at the top of the page, where it says what to do now. A picture opened in the step
  // before closes (out of browser full screen too); the slideshow follows the wait (pastimeFollowRoom), and pictures
  // opened from a sheet (this game's gallery, a style's example) stay with it.
  if (previous && previous.gameId === room.gameId && previous.phase !== room.phase && state.route.name === "room") {
    if (state.ui.lightbox && !/^(show$|gal-|style:)/.test(String(state.ui.lightbox.group))) closeLightbox();
    window.scrollTo(0, 0);
  }
  // The host's Play all with music: every screen shows the picture the show is on, and its music plays on the
  // host's page that runs it, right away (a page in the background isn't drawn).
  followPlayback(previous, room);
  followViewerMusic();
  if (previous && previous.gameId !== room.gameId) state.ui.chatSeen = 0; // a rematch starts a new chat
  followVoices(room); // new AI lines read aloud, one after another
  noticeNewMessages(previous, room);
  followRound(room); // a new round empties the composer
  // Keep the game gallery sheet current as rounds finish.
  if (state.ui.sheet?.type === "gallery" && previous && previous.roundsPlayed !== room.roundsPlayed) loadGame(room.gameId);
});

// ------------------------------------------------------------------ actions
registerActions({
  go: (el) => navigate(el.dataset.href),
  "close-sheet": () => (state.ui.share ? closeShare() : leaveSheet()), // the share sheet lies over any other
  "share-open": () => {
    const items = lightboxItems();
    openShare(items[Math.min(state.ui.lightbox?.index ?? 0, items.length - 1)]);
  },
  lightbox: (el) => update((s) => { s.ui.lightbox = { group: el.dataset.group, index: Number(el.dataset.index) || 0, full: false }; }),
  "lightbox-step": (el) => stepLightbox(Number(el.dataset.delta)),
  "lightbox-full": () => setLightboxFull(!state.ui.lightbox?.full),
  // "See the prompt" under a picture in the viewer (folded each time the viewer opens).
  "lightbox-prompt": () => update((s) => { if (s.ui.lightbox) s.ui.lightbox.prompt = !s.ui.lightbox.prompt; }),
  "close-lightbox": () => closeLightbox(),
  // The video in picture-in-picture plays on the page again. The cover goes in any case: a video no longer on the page
  // (its viewer closed) leaves picture-in-picture without an event the page hears.
  "pip-back": () => {
    if (document.pictureInPictureElement) document.exitPictureInPicture().catch(() => {});
    const video = [...document.querySelectorAll("video")].find((el) => el.webkitPresentationMode === "picture-in-picture");
    if (video) video.webkitSetPresentationMode("inline");
    update((s) => { s.ui.pip = null; });
  },
  "skip-moment": () => skipMoment(),
  // The big screen's "Turn on sound". A short "pop" says it worked; if the browser still says no, so do we.
  "unlock-sound": async () => {
    sound.enabled = true;
    const ok = await wantSound();
    render();
    if (ok) {
      sfx.pop();
      toast(t("Sound is on. Can't hear it? Turn the volume up, and check the device isn't on silent."));
    } else {
      toast(t("Your browser is still blocking sound. Tap Turn on sound again."), "error");
    }
  },
  "toggle-language": () => update((s) => { s.ui.langOpen = !s.ui.langOpen; s.ui.menuOpen = false; }),
  "set-language": (el) => setLanguage(el.dataset.lang),
});

// ---------------------------------------------------------------- language
// What the page says outside the app itself.
function applyLanguage() {
  document.title = pageTitle(state.route);
  const skip = document.querySelector('a.sr-only[href="#main"]');
  if (skip) skip.textContent = t("Skip to content");
}

async function setLanguage(code) {
  const before = lang();
  if (code === before) {
    update((s) => { s.ui.langOpen = false; s.ui.menuOpen = false; });
    return;
  }
  try {
    await useLanguage(code, { remember: true });
  } catch (error) {
    toast(error.message, "error");
    return;
  }
  update((s) => { s.ui.langOpen = false; s.ui.menuOpen = false; });
  applyLanguage();
  // The server translates its own messages (what an AI player is doing, why something was refused,
  // the art style names) for each request, so ask again in the new language. The new live connection
  // opens before the old one closes, so nobody looks offline for a moment.
  const previous = closeEvents;
  closeEvents = null;
  connectEvents();
  previous?.();
  refreshBoot();
  const route = state.route;
  if (route.name === "game") loadGame(route.params.id);
  if (route.name === "lounge") loadLounge(); // style names and error messages come translated
  if (route.name === "loungeGallery") loadLoungeGallery();
  if (route.name === "tour") tourFollowLanguage(); // its round in the new language (other characters may play)
  if (route.name === "settings") loadSettings({ keepDrafts: true });
  if (state.characters) loadCharacters();
  if (state.artStyles) loadArtStyles(true);
  if (state.topicDecks && route.name !== "settings") loadTopicDecks();
  if (state.ui.sheet?.type === "gallery" && state.room) loadGame(state.room.gameId);
  followLanguage(before); // a lobby's AI language follows its host's screen language
}

function stepLightbox(delta) {
  if (state.ui.lightbox?.group === "playback") return stepPlayback(delta); // the host's show, for everyone
  const count = lightboxItems().length;
  if (!count || !state.ui.lightbox) return;
  update((s) => {
    const box = s.ui.lightbox;
    box.from = box.index; // the slideshow fades from the picture before,
    box.index = (box.index + delta + count) % count;
    box.at = Date.now(); // and counts its seconds on each picture from here
  });
}

// The picture alone, edge to edge. Where the browser allows it (laptops, tablets) the whole
// screen goes full screen too, so nothing but the picture is visible.
function setLightboxFull(full) {
  if (!state.ui.lightbox) return;
  update((s) => { s.ui.lightbox.full = full; });
  if (full) {
    const root = document.documentElement;
    if (!document.fullscreenElement && root.requestFullscreen) root.requestFullscreen().catch(() => {});
  } else {
    leaveFullscreen();
  }
}

function leaveFullscreen() {
  if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(() => {});
}

function closeLightbox() {
  leaveFullscreen();
  update((s) => { s.ui.lightbox = null; });
}

// A video in picture-in-picture (the browser's own button on a highlight video): its place on the page shows the winning
// picture instead of a dark box, and brings the video back with a tap (pipCover in components.js). These events don't
// bubble, so they're caught on their way down. Safari has its own event.
function followPip(video, on) {
  if (!(video instanceof HTMLVideoElement)) return;
  const url = video.getAttribute("src") || "";
  if (on ? state.ui.pip === url : state.ui.pip !== url) return;
  update((s) => { s.ui.pip = on ? url : null; });
}
document.addEventListener("enterpictureinpicture", (event) => followPip(event.target, true), true);
document.addEventListener("leavepictureinpicture", (event) => followPip(event.target, false), true);
document.addEventListener("webkitpresentationmodechanged", (event) => {
  followPip(event.target, event.target?.webkitPresentationMode === "picture-in-picture");
}, true);

// Esc in browser full screen leaves it without a key event: drop back to the normal viewer. The host's Play all with
// music goes on (on everyone's screen): a second Esc ends it.
document.addEventListener("fullscreenchange", () => {
  if (document.fullscreenElement) return;
  if (state.ui.lightbox?.full && state.ui.lightbox.group !== "playback") update((s) => { s.ui.lightbox.full = false; });
});

// ------------------------------------------------------------ event wiring
document.addEventListener("click", (event) => {
  unlockAudio();
  if (state.ui.langOpen && !event.target.closest?.(".lang")) update((s) => { s.ui.langOpen = false; });
  const link = event.target.closest("a[data-link]");
  if (link && !event.metaKey && !event.ctrlKey && !event.shiftKey && link.origin === window.location.origin) {
    event.preventDefault();
    navigate(link.pathname + link.search);
    return;
  }
  const el = event.target.closest("[data-action]");
  if (!el || el.disabled) return;
  const action = getAction(el.dataset.action);
  if (action) {
    if (!el.matches("a[target]")) event.preventDefault(); // a link to somewhere else opens as well (the share sheet's apps)
    action(el, event, el.closest("form"));
    followViewerMusic(); // a picture opened, or the next one: its music starts during the tap
    followViewerVideo(); // and a movie plays
  }
});

document.addEventListener("submit", (event) => {
  const form = event.target.closest("form[data-submit]");
  if (!form) return;
  event.preventDefault();
  getAction(form.dataset.submit)?.(form, event, form);
});

document.addEventListener("input", (event) => {
  const el = event.target;
  if (el.dataset.bind !== undefined) {
    setDraft(el.dataset.bind, el.value);
    render();
  } else if (el.dataset.bindStyle) {
    state.ui.styleFilter[el.dataset.bindStyle] = el.value;
    render();
  }
  if (el.matches?.("textarea[data-autosize]")) autosize(el);
  if (el.matches?.("[data-mention]")) followMention(el); // "@" lists the AI players (screens/chat.js)
});

document.addEventListener("change", (event) => {
  const el = event.target;
  if (el.dataset.bindCheck) {
    setDraft(el.dataset.bindCheck, el.checked);
    render();
  }
  if (el.dataset.change) getAction(el.dataset.change)?.(el, event, el.closest("form"));
});

document.addEventListener("keydown", (event) => {
  if (mentionKey(event)) return; // the @ menu over a chat's message box has the arrows, Enter, Tab and Esc
  if (event.key === "Escape") {
    if (document.getElementById("stage-overlay").classList.contains("is-on")) return skipMoment();
    if (state.ui.langOpen) return update((s) => { s.ui.langOpen = false; });
    if (state.ui.camera) return hooks.closeCamera();
    if (state.ui.share) return closeShare();
    if (state.ui.pastime) return closePastime();
    if (state.ui.lightbox?.group === "playback") return stopPlayback(); // the host's Esc ends the show (for everyone)
    if (state.ui.lightbox?.full) return setLightboxFull(false);
    if (state.ui.lightbox) return closeLightbox();
    if (state.ui.sheet) return leaveSheet();
    if (state.ui.menuOpen || state.ui.chatOpen) return update((s) => { s.ui.menuOpen = false; s.ui.chatOpen = false; });
  }
  if (state.ui.share) return; // the keys are the share sheet's own, not the viewer's under it
  // The arrows step through the viewer's pictures (a video that has the keyboard keeps them, to seek).
  if (state.ui.lightbox && (event.key === "ArrowRight" || event.key === "ArrowLeft") && !event.target.closest?.("video")) {
    stepLightbox(event.key === "ArrowRight" ? 1 : -1);
    followViewerMusic();
    followViewerVideo();
  }
  if (musicKey(event)) return; // Space pauses and plays a picture's music
  // Space pauses and plays the slideshow (a button that has the keyboard keeps Space for itself).
  if (event.key === " " && state.ui.lightbox?.group === "show" && !event.target.closest?.("button, a, input, textarea, select")) {
    event.preventDefault();
    getAction("show-toggle")?.();
  }
  const target = event.target;
  if (event.key === "Enter" && !event.shiftKey && target.matches?.("[data-enter-submit]")) {
    event.preventDefault();
    target.closest("form")?.requestSubmit();
  }
  // Enter in a small helper input (like "add a tag") runs its own action instead of submitting the form.
  if (event.key === "Enter" && target.dataset?.enterAction) {
    event.preventDefault();
    getAction(target.dataset.enterAction)?.(target, event, target.closest("form"));
  }
});

// The @ menu over a chat's message box follows the caret (a click or an arrow moves it into or out of an @name), and
// closes once the box loses the keyboard. A tap on a name keeps the keyboard up: picked on touchend, with no click of
// the browser's own (it would come after the box let go of the keyboard), and a mouse press doesn't take the focus.
const CARET_KEYS = new Set(["ArrowLeft", "ArrowRight", "Home", "End"]);
document.addEventListener("keyup", (event) => {
  if (CARET_KEYS.has(event.key) && event.target.matches?.("[data-mention]")) followMention(event.target);
});
document.addEventListener("click", (event) => {
  if (event.target.matches?.("[data-mention]")) followMention(event.target);
});
document.addEventListener("focusout", (event) => {
  if (event.target.matches?.("[data-mention]") && state.ui.mention?.input === event.target.id) closeMention();
});
document.addEventListener("mousedown", (event) => {
  if (event.target.closest?.("[data-mention-menu]")) event.preventDefault();
});
let mentionTap = null;
document.addEventListener("touchstart", (event) => {
  const item = event.touches.length === 1 ? event.target.closest?.("[data-mention-menu] [data-action]") : null;
  mentionTap = item ? { item, x: event.touches[0].clientX, y: event.touches[0].clientY } : null;
}, { passive: true });
document.addEventListener("touchend", (event) => {
  const tap = mentionTap;
  mentionTap = null;
  if (!tap || !event.cancelable) return;
  const touch = event.changedTouches[0];
  if (Math.abs(touch.clientX - tap.x) > 12 || Math.abs(touch.clientY - tap.y) > 12) return; // a scroll, not a tap
  event.preventDefault();
  getAction(tap.item.dataset.action)?.(tap.item, event, tap.item.closest("form"));
});

// Swipe between pictures in the viewer (not on a video: its controls are dragged to seek).
let touchStart = null;
document.addEventListener("touchstart", (event) => {
  if (!event.target.closest('[data-swipe="lightbox"]') || event.target.closest("video")) return;
  touchStart = { x: event.touches[0].clientX, y: event.touches[0].clientY };
}, { passive: true });
document.addEventListener("touchend", (event) => {
  if (!touchStart) return;
  const dx = event.changedTouches[0].clientX - touchStart.x;
  const dy = event.changedTouches[0].clientY - touchStart.y;
  touchStart = null;
  if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy) * 1.5) {
    stepLightbox(dx < 0 ? 1 : -1);
    followViewerMusic();
    followViewerVideo();
  }
}, { passive: true });

// On a phone, a tap on the bars at the bottom of the screen (the step's main button, like Create picture, and the
// game's Chat, Gallery and Menu) works the first time while the keyboard is up. Left to the browser, the tap first takes
// the focus from the text box: the keyboard goes down, the bar drops with it before the tap ends, and the button needed
// a second tap. So the tap is handled here: the text box lets go of the keyboard, and the button does its job.
const BOTTOM_BARS = ".dock, .gamebar";
const TYPING = "input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=file]), textarea, select, [contenteditable]";
let barTap = null;
document.addEventListener("touchstart", (event) => {
  barTap = null;
  const field = document.activeElement;
  if (event.touches.length !== 1 || !field?.matches?.(TYPING)) return;
  const el = event.target.closest?.(`:is(${BOTTOM_BARS}) :is(button, a[href], label)`);
  if (!el || el.contains(field)) return;
  barTap = { el, x: event.touches[0].clientX, y: event.touches[0].clientY };
}, { passive: true });
document.addEventListener("touchend", (event) => {
  const tap = barTap;
  barTap = null;
  if (!tap || !event.cancelable) return;
  const touch = event.changedTouches[0];
  if (Math.abs(touch.clientX - tap.x) > 12 || Math.abs(touch.clientY - tap.y) > 12) return; // a scroll, not a tap
  event.preventDefault(); // no click of the browser's own, which would come after the bar moved away
  document.activeElement?.blur?.();
  tap.el.click();
});
document.addEventListener("touchcancel", () => { barTap = null; });

// ------------------------------------------------------- resizable chat rail
// On laptops the chat sits in a rail on the right. Drag its left edge (or focus it and use the
// arrow keys) to make it wider or narrower; double-click resets it. The width is remembered.
const RAIL_DEFAULT = 360;
const RAIL_MIN = 300;

function railMax() {
  return Math.max(RAIL_MIN, Math.min(760, Math.round(window.innerWidth * 0.5)));
}

function setRailWidth(width, save = true) {
  const clamped = Math.round(Math.min(railMax(), Math.max(RAIL_MIN, width)));
  document.documentElement.style.setProperty("--rail-w", `${clamped}px`);
  if (save) storage.set("railWidth", clamped);
  return clamped;
}

function railWidth() {
  return document.querySelector(".rail")?.getBoundingClientRect().width || RAIL_DEFAULT;
}

const savedRail = Number(storage.get("railWidth", 0));
if (savedRail) setRailWidth(savedRail, false);

document.addEventListener("pointerdown", (event) => {
  const grip = event.target.closest?.("[data-rail-grip]");
  if (!grip || event.button !== 0) return;
  event.preventDefault();
  const right = grip.closest(".rail").getBoundingClientRect().right;
  const offset = right - event.clientX - railWidth();
  document.body.classList.add("is-resizing");
  const move = (e) => setRailWidth(right - e.clientX - offset, false);
  const stop = (e) => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", stop);
    window.removeEventListener("pointercancel", stop);
    document.body.classList.remove("is-resizing");
    setRailWidth(right - e.clientX - offset);
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", stop);
  window.addEventListener("pointercancel", stop);
});

document.addEventListener("dblclick", (event) => {
  if (!event.target.closest?.("[data-rail-grip]")) return;
  document.documentElement.style.removeProperty("--rail-w");
  storage.set("railWidth", 0);
});

document.addEventListener("keydown", (event) => {
  if (!event.target.matches?.("[data-rail-grip]") || !["ArrowLeft", "ArrowRight"].includes(event.key)) return;
  event.preventDefault();
  setRailWidth(railWidth() + (event.key === "ArrowLeft" ? 32 : -32));
});

window.addEventListener("popstate", onRoute);
let resizeTimer = 0;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(render, 150);
});

// ------------------------------------------------------------------- start
Object.assign(hooks, {
  navigate, refreshBoot, loadCharacters, loadPeople, loadArtStyles, loadSettings, loadTopicDecks, loadGame,
  loadLounge, loadLoungeGallery, stepLightbox, closeLightbox, followMusic: followViewerMusic, loadCustomAi,
});

(async function start() {
  state.route = parseRoute(window.location.pathname);
  const language = useLanguage(savedLanguage()).catch((error) => {
    console.warn("Showing English:", error);
    return useLanguage("en");
  });
  await Promise.all([refreshBoot(), language]);
  applyLanguage();
  onRoute();
})();
