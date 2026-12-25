// App state, the render scheduler and the action registry.
import { t } from "./lib/i18n.js";
import { storage } from "./lib/util.js";

// The Lounge's picture form (its description, art style and people) stays on this device between visits (lounge.js).
// It started as the Studio's, which the Lounge replaced.
const easel = storage.get("lounge", null) || storage.get("studio", null) || {};
// Laptops: whether the player opened or closed the chat rail in their latest game (see railHidden in chat.js).
const rail = storage.get("chatRail", null);
const railChoice = typeof rail?.game === "string" && typeof rail.hidden === "boolean" ? { game: rail.game, hidden: rail.hidden } : null;
const easelArt = ["default", "free", "theme"].includes(easel.art?.mode)
  ? { mode: easel.art.mode, styleId: easel.art.mode === "theme" ? String(easel.art.styleId || "") || null : null }
  : { mode: "default", styleId: null };

export const state = {
  boot: null,            // /api/bootstrap
  route: { name: "home", params: {} },
  room: null,            // live room view from the server
  rooms: [],             // open games on this server
  characters: null,
  people: null,
  peopleTags: [],        // every tag used on the People page
  topicDecks: null,      // [{ id, name, count, topics, starter, language }]: the Starter decks (one per language) first
  aiDeckTopics: 50,      // how many topics AI writes for a deck at a time (config.AI_DECK_TOPICS)
  artStyles: null,
  stylePrompts: {},      // style id -> its prompt, fetched when someone asks to see it
  photoPrompt: "",       // what a photorealistic picture is told
  games: null,
  gameDetail: null,
  lounge: undefined,     // this browser's conversation in the Lounge: undefined until asked, null when there's none
  loungeGallery: null,   // Gallery, Lounge: finished pictures ({ pictures, total, mine })
  movies: null,          // Gallery, Movies: every game's winner videos ({ movies, total }), newest first
  settings: null,
  topics: null,
  conn: "connecting",
  stopped: false,        // the server said it was stopping: every page shows screens/stopped.js until it runs again
  ui: {
    drafts: { name: storage.get("name", ""), loungePrompt: String(easel.prompt || "") },
    sheet: null,          // { type, ...data }
    lightbox: null,       // { group, index, full, prompt }: the picture viewer (prompt: its prompt is unfolded).
                          // The slideshow is its "show" group, with { playing, at, from } too (screens/pastime.js),
                          // and the host's Play all with music its "playback" group, with the show's id (music.js)
    share: null,          // the share sheet, over the page and the viewer: what's shared and how (share.js)
    pip: null,            // the address of the video playing in picture-in-picture (pipCover in components.js)
    pastime: null,        // "bricks" or "blots" while that game is open (the wait for a round's pictures)
    playedShow: null,     // the round whose Play all with music the host played here (its button stops pulsing)
    chatOpen: false,      // the chat drawer (phones and tablets)
    chatSeen: 0,
    chatBelow: false,     // new chat messages arrived while scrolled up
    chatPeek: null,       // { id, at }: a new message, shown by the Chat button for a moment
    voice: null,          // { key, status }: the voice playing or loading here ("m:<message>" or "s:<character>"; voices.js)
    railChoice,           // laptops: { game, hidden }, the chat rail opened or closed by hand in that game
    roomCode: null,       // the last game this page showed (a new one starts fresh)
    composeRound: undefined, // the round whose description, people and style the composer holds
    camera: null,         // People page: { slot, ready, error } while taking a photo
    menuOpen: false,
    langOpen: false,      // the language menu in the top bar
    busy: {},
    people: [],           // selected people chips while creating
    // Art styles, as { mode, styleId } (mode null: nothing picked yet).
    artPick: { mode: null, styleId: null },       // Style each round: the style I pick with my topic
    hostArt: { mode: null, styleId: null },       // Style each round: the host's style for an AI player's round (that round only)
    myArt: { mode: "default", styleId: null },    // Default gameplay: my own picture's style
    aiArt: null,          // Default gameplay: how AI players paint, { game, mode, styleId } (null: as last round)
    // The Lounge's picture form: the style of your own next picture (Photorealistic, "Your own words" or a library style),
    // the style a character paints in ({ mode: "own" }: its own favorite), the people in it, and who paints it ("": you).
    loungeArt: easelArt,
    loungeGuestArt: { mode: "own", styleId: null },
    loungePeople: Array.isArray(easel.people) ? easel.people.map(String).slice(0, 20) : [],
    loungePainter: "",
    loungeFilter: "all",  // Gallery, Lounge: everyone's pictures ("all") or this browser's ("mine")
    invite: [],           // the Lounge: the characters picked to invite (ids)
    styleFilter: { theme: "all", query: "" },     // the style library's search and theme (Art page and pickers)
    promptOpen: null,     // the style whose prompt is showing
    peopleFilter: "",     // People page: show one tag
    personTags: [],       // tags on the person being edited
    expanded: {},
  },
};

// Late-bound app services (set by main.js) so screens never import main.js.
export const hooks = {
  navigate: () => {},
  refreshBoot: async () => {},
  loadCharacters: async () => {},
  loadPeople: async () => {},
  loadArtStyles: async () => {},
  loadSettings: async () => {},
  loadCustomAi: async () => {},  // the Settings page's Custom AI card (screens/settings.js)
  loadTopicDecks: async () => {},
  loadGame: async () => {},
  loadLounge: async () => {},
  loadLoungeGallery: async () => {},
  closeCamera: () => {},
  stepLightbox: () => {},   // the picture viewer: to the next (1) or the previous (-1) picture
  closeLightbox: () => {},
  followMusic: () => {},    // the open picture's music plays now (music.js), without waiting for a render
};

let renderer = () => {};
let scheduled = false;
let roomListener = () => {};

export function setRoomListener(fn) {
  roomListener = fn;
}

// Every room update (SSE push or an action's response) goes through here so
// stale responses never overwrite newer state and the director sees each change.
export function applyRoom(view) {
  if (!view || !view.code) return;
  const previous = state.room && state.room.code === view.code ? state.room : null;
  if (previous && previous.gameId === view.gameId && view.version < previous.version) return;
  view.receivedAt = Date.now(); // countdowns run from the time left when the view arrived (see timerEnd)
  state.room = view;
  state.roomMissing = null;
  roomListener(previous, view);
  render();
}

export function setRenderer(fn) {
  renderer = fn;
}

export function render() {
  if (scheduled) return;
  scheduled = true;
  requestAnimationFrame(() => {
    scheduled = false;
    renderer();
  });
}

export function update(mutator) {
  if (mutator) mutator(state);
  render();
}

// ---------------------------------------------------------------- actions
const actions = {};

export function registerActions(map) {
  Object.assign(actions, map);
}

export function getAction(name) {
  return actions[name];
}

// Mark a button busy while an async action runs; errors become toasts.
export async function busy(key, fn) {
  if (state.ui.busy[key]) return undefined;
  update((s) => { s.ui.busy[key] = true; });
  try {
    return await fn();
  } catch (error) {
    toast(error.message || t("Something went wrong."), "error");
    return undefined;
  } finally {
    update((s) => { delete s.ui.busy[key]; });
  }
}

export const isBusy = (key) => Boolean(state.ui.busy[key]);

// ----------------------------------------------------------------- toasts
export function toast(message, kind = "info", timeout = 4200) {
  const host = document.getElementById("toasts");
  if (!host) return;
  const item = document.createElement("div");
  item.className = `toast toast--${kind}`;
  item.textContent = message;
  host.appendChild(item);
  requestAnimationFrame(() => item.classList.add("is-in"));
  setTimeout(() => {
    item.classList.remove("is-in");
    setTimeout(() => item.remove(), 300);
  }, timeout);
}

// ----------------------------------------------------------------- sheets
export function openSheet(sheet) {
  update((s) => { s.ui.sheet = sheet; s.ui.menuOpen = false; });
}

export function closeSheet() {
  update((s) => { s.ui.sheet = null; });
}

// The sheet's × (and Esc, and a tap beside it): a sheet opened from another one (its `back`, like a Help sheet)
// goes back to that one; any other sheet closes.
export function leaveSheet() {
  const back = state.ui.sheet?.back;
  if (back) openSheet(back);
  else closeSheet();
}

export function draft(key, fallback = "") {
  const value = state.ui.drafts[key];
  return value === undefined ? fallback : value;
}

export function setDraft(key, value) {
  state.ui.drafts[key] = value;
}
