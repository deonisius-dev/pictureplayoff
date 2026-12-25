// While you wait: three things to do in the "create" step once a player has pressed Create picture, while AI
// paints their picture and the others finish theirs. A slideshow of finished pictures (the picture viewer,
// playing by itself), a brick breaker that uncovers one (lib/bricks.js) and Blot hunt, which hides one under
// tiles and paint blots (lib/blots.js). All three belong to this device: the server only hands out pictures
// of finished rounds.
//
// The game always comes first. When the player's picture is ready, or the wait is over (voting starts), what
// is open closes by itself, kept as it was; opening it again carries on from there.
import { allStyles, avatar, button, iconButton, SLIDE_MS, spinner, tag } from "../components.js";
import { api } from "../lib/api.js";
import { soundOn } from "../lib/fx.js";
import { cls, html } from "../lib/html.js";
import { num, t, tp } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { morph } from "../lib/morph.js";
import { storage } from "../lib/util.js";
import { busy, hooks, registerActions, state, toast, update } from "../state.js";

// Is this player waiting for the round's pictures: their own being painted, or the others'? (Someone who
// is rewriting their description for a retake isn't.)
export function waitingForPictures(room = state.room) {
  const mine = room?.phase === "drawing" && room.me?.role === "contestant" && !room.me.left ? room.round?.mine : null;
  if (!mine) return false;
  return Boolean(mine.generating || mine.skipped || (mine.submission && !(state.ui.retaking && mine.canRetake)));
}

// Whether this player's own picture is still being made: painted, and with music on, its music composed too.
const ownPictureWorking = (room) => Boolean(room?.round?.mine?.generating || room?.round?.mine?.submission?.musicStatus === "composing");

// What this player is waiting for right now. It changes when their picture is done and with every round:
// an activity that was still loading by then doesn't open over the picture they're waiting to see.
function waitMark() {
  return waitingForPictures() ? `${state.room.round.id}:${ownPictureWorking(state.room)}` : "";
}

// The buttons take the place of Create picture the moment it's pressed, so the second tap of a double tap
// lands on one of them: for a moment after they appear, they don't react.
const SETTLE_MS = 700;
let dockSince = 0;
const dockSettled = () => Date.now() - dockSince >= SETTLE_MS;

// ----------------------------------------------------------------- pictures
const BATCH = 60;     // pictures asked for at a time
const FEW = 12;       // with fewer finished game pictures than this, the style library's examples join in,
const EXAMPLES = 24;  // this many at most (so the first round of the first game has something to show)

function shuffled(list) {
  const out = [...list];
  for (let i = out.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [out[i], out[j]] = [out[j], out[i]];
  }
  return out;
}

// What every activity shows: a finished picture from a game (its title is the round's topic), or an art
// style's example (its title is the style). Plain data, since the games keep one on the device.
function gamePicture(picture) {
  return {
    id: picture.id, kind: "game", title: picture.topic || "", author: picture.author, isWinner: Boolean(picture.isWinner),
    imageUrl: picture.imageUrl, displayUrl: picture.displayUrl,
  };
}

function stylePicture(style) {
  const { imageUrl, displayUrl } = style.example;
  return { id: `style-${style.id}`, kind: "style", title: style.name, author: null, isWinner: false, imageUrl, displayUrl };
}

// Which pictures there are to show: more once a round has finished, others in another game.
const poolKey = () => `${state.room?.gameId}:${state.room?.roundsPlayed}`;

// Finished pictures from this game and earlier ones, shuffled. Rounds still being played never come (the
// server leaves them out), so nothing here can give a ballot away.
async function loadPictures() {
  let pictures = [];
  try {
    pictures = (await api.get(`/api/gallery/pictures?limit=${BATCH}`)).pictures || [];
  } catch { /* the examples will do */ }
  const items = pictures.map(gamePicture);
  if (items.length < FEW) {
    if (!state.artStyles) await hooks.loadArtStyles();
    const examples = allStyles().filter((style) => style.example?.imageUrl).map(stylePicture);
    items.push(...shuffled(examples).slice(0, EXAMPLES));
  }
  return shuffled(items);
}

// Who made a picture: their face and name, as under a finished picture anywhere else.
function madeBy(picture) {
  const author = picture.author;
  if (!author) return "";
  return html`<span class="madeby" style="--team:${author.color}">${avatar(author, "sm")}<strong>${author.name}</strong>${
    author.kind === "ai" ? tag(t("AI"), "ai") : ""}${picture.isWinner ? tag(t("Winner"), "win") : ""}</span>`;
}

// What a game says once its picture is uncovered: the topic, and who made it (or which style it shows).
function pictureCredit(picture) {
  return html`<p class="arcade__msg-title">${picture?.title || t("No topic")}</p>
    ${picture?.kind === "style" ? html`<p class="arcade__msg-text">${icon("palette")} ${t("Art style")}</p>` : picture ? madeBy(picture) : ""}`;
}

// ---------------------------------------------------------------- slideshow
// The picture viewer's "show" group (lightbox() in components.js): state.ui.lightbox holds the picture on
// screen, whether it plays and since when (`at`). Its pictures and its place are kept here, so opening it
// again in the same wait carries on with the same picture.
const show = { slides: [], index: 0, key: "" };
let reshuffling = false;

const showOpen = () => state.ui.lightbox?.group === "show";

export const showLightboxItems = () => show.slides;

// Under each picture: its topic and who made it, so it's seen in context. An example says which style it is.
function slideCaption(picture) {
  if (picture.kind === "style") {
    return html`<div class="show-cap">
        <p class="show-cap__kicker">${icon("palette")} ${t("Art style")}</p>
        <p class="show-cap__title">${picture.title}</p>
        <p class="show-cap__note">${icon("sparkle")} ${t("AI-generated example")}</p>
      </div>`;
  }
  return html`<div class="show-cap">
      <p class="show-cap__kicker">${t("Topic")}</p>
      <p class="show-cap__title">${picture.title || t("No topic")}</p>
      ${madeBy(picture)}
    </div>`;
}

// The caption is written when it's shown, so it follows the screen's language.
const asSlide = (picture) => ({
  ...picture,
  get alt() { return picture.kind === "style" ? t("Example of {name}", { name: picture.title }) : picture.title || t("Picture"); },
  get caption() { return slideCaption(picture); },
});

function preload(slide) {
  if (slide?.displayUrl) new Image().src = slide.displayUrl;
}

async function openShow() {
  const mark = waitMark();
  if (!mark || !dockSettled()) return;
  await busy("pastime-show", async () => {
    if (!show.slides.length || show.key !== poolKey()) {
      show.slides = (await loadPictures()).map(asSlide);
      show.index = 0;
      show.key = poolKey();
    }
    if (!show.slides.length) {
      toast(t("There are no pictures to show yet."));
      return;
    }
    if (waitMark() !== mark) return; // their picture came, or the wait ended, while the pictures loaded
    closeGame();
    const index = Math.min(show.index, show.slides.length - 1);
    update((s) => {
      s.ui.sheet = null;
      s.ui.menuOpen = false;
      s.ui.chatOpen = false;
      s.ui.lightbox = { group: "show", index, full: false, playing: true, at: Date.now(), from: null };
    });
    preload(show.slides[(index + 1) % show.slides.length]);
  });
}

// The last picture of a lap: the next lap is a new shuffle, with whatever the gallery has by now.
async function reshuffle() {
  if (reshuffling) return;
  reshuffling = true;
  try {
    const fresh = (await loadPictures()).map(asSlide);
    if (!showOpen()) return;
    if (fresh.length < 2) {
      hooks.stepLightbox(1);
      return;
    }
    if (fresh[0].id === show.slides[state.ui.lightbox.index]?.id) fresh.push(fresh.shift()); // not the same one twice
    show.slides = fresh;
    show.key = poolKey();
    update((s) => Object.assign(s.ui.lightbox, { index: 0, from: null, at: Date.now() }));
    preload(fresh[1]);
  } finally {
    reshuffling = false;
  }
}

setInterval(() => {
  const box = state.ui.lightbox;
  if (box?.group !== "show") return;
  show.index = box.index;
  const count = show.slides.length;
  if (!box.playing || count < 2 || document.hidden || Date.now() - box.at < SLIDE_MS) return;
  if (box.index >= count - 1) {
    reshuffle();
    return;
  }
  hooks.stepLightbox(1);
  preload(show.slides[(box.index + 1) % count]);
}, 250);

// A picture that's gone (its game was deleted) leaves the slideshow.
document.addEventListener("error", (event) => {
  const image = event.target;
  if (!showOpen() || !(image instanceof HTMLImageElement) || !image.matches(".lightbox--show .lightbox__img:not(.lightbox__img--under)")) return;
  const box = state.ui.lightbox;
  const gone = show.slides[Math.min(box.index, show.slides.length - 1)];
  show.slides = show.slides.filter((slide) => slide !== gone);
  if (!show.slides.length) {
    hooks.closeLightbox();
    return;
  }
  update(() => Object.assign(box, { index: box.index % show.slides.length, from: null, at: Date.now() }));
}, true);

// ---------------------------------------------------------------- the games
// The brick breaker and Blot hunt, each loaded the first time it's opened (GAMES, below). A game lives as long
// as this page, so closing its window only pauses it. What's left of it is also kept on the device
// (pp:bricks, pp:blots), so a reload doesn't lose it.
const games = {};                                                         // name -> the game, once loaded
const kept = { bricks: storage.get("bricks", null), blots: storage.get("blots", null) }; // as last saved
let host = null;     // the window the open game is drawn in (its .arcade element), while that's open
let hostName = "";   // ... and which game that is
let queue = [];      // the pictures the games' next rounds will use
let queueKey = "";

async function nextPicture() {
  if (!queue.length || queueKey !== poolKey()) {
    queue = await loadPictures();
    queueKey = poolKey();
  }
  return queue.shift() || null;
}

function keepGame(name) {
  const game = games[name];
  if (!game) return;
  kept[name] = game.snapshot();
  storage.set(name, kept[name]);
  GAMES[name].keepBest(game.view());
}

// A game left in the middle: its button says so.
const paused = (name) => (games[name] ? games[name].inProgress() : GAMES[name].resumable(kept[name]));

async function openGame(name) {
  const mark = waitMark();
  if (!mark || !dockSettled()) return;
  await busy(`pastime-${name}`, async () => {
    if (!games[name]) {
      games[name] = await GAMES[name].create({
        saved: kept[name],
        nextPicture,
        onChange: (view) => {
          if (hostName === name) GAMES[name].draw(view);
          if (view.status !== "playing") keepGame(name);
        },
      });
    }
    if (waitMark() !== mark) return; // their picture came, or the wait ended, meanwhile
    if (showOpen()) hooks.closeLightbox();
    update((s) => {
      s.ui.sheet = null;
      s.ui.menuOpen = false;
      s.ui.chatOpen = false;
      s.ui.pastime = name;
    });
  });
}

function closeGame() {
  const name = state.ui.pastime;
  if (!name) return;
  games[name]?.detach(); // which pauses it
  keepGame(name);
  host = null;
  hostName = "";
  update((s) => { s.ui.pastime = null; });
}

// A game's window: an empty element the rest of the app never looks into (data-morph-skip), so the game's
// canvas survives every re-render of the page behind it. syncPastime() fills it.
export function pastimeModal() {
  const name = state.ui.pastime;
  if (!GAMES[name]) return "";
  return html`<div class="${cls("arcade", `arcade--${name}`)}" data-key="arcade-${name}" data-morph-skip="${name}" data-pastime="${name}"
      role="dialog" aria-modal="true" aria-label="${GAMES[name].title()}"></div>`;
}

function soundButton() {
  const sound = soundOn();
  return iconButton(sound ? "sound" : "mute", "toggle-sound", sound ? t("Mute sounds") : t("Turn sounds on"));
}

// ------------------------------------------------------------- brick breaker
// The power-ups' names: the game says one for a moment when its capsule is caught.
const POWER_NAMES = {
  multi: () => t("Multi-ball"),
  wide: () => t("Wide paddle"),
  slow: () => t("Slow ball"),
  fire: () => t("Fireball"),
  life: () => t("Extra life"),
  small: () => t("Small paddle"),
  fast: () => t("Fast ball"),
};
const powerName = (kind) => POWER_NAMES[kind]?.() || "";

function bricksBar(view) {
  const hearts = Array.from({ length: Math.max(view.lives, 3) }, (_, index) => html`<span
      class="${cls("arcade__life", index >= view.lives && "is-lost")}" data-key="life-${index}">${icon("heart")}</span>`);
  const pausable = view.status === "playing" || view.status === "paused";
  return html`<div class="arcade__lives" role="img" aria-label="${tp("{count} life left", "{count} lives left", view.lives)}">${hearts}</div>
    <div class="arcade__score"><span class="arcade__label">${t("Score")}</span><span class="arcade__points led">${num(view.score)}</span></div>
    <div class="arcade__score arcade__score--best"><span class="arcade__label">${t("Best")}</span><span class="arcade__points">${num(view.best)}</span></div>
    <div class="arcade__tools">
      ${soundButton()}
      ${pausable ? iconButton(view.status === "paused" ? "play" : "pause", "bricks-pause", view.status === "paused" ? t("Continue") : t("Pause")) : ""}
      ${iconButton("close", "pastime-close", t("Close"))}
    </div>`;
}

// What the game says over the open part of its field: how to start, that it's paused, the picture it
// uncovered, the score at the end.
function bricksCard(view) {
  switch (view.status) {
    case "loading":
      return html`<div class="arcade__msg arcade__msg--hint" data-key="loading" role="status"><p class="arcade__msg-text">${spinner()} ${t("Getting a picture ready…")}</p></div>`;
    case "ready":
      return html`<div class="arcade__msg arcade__msg--hint" data-key="ready">
          <p class="arcade__msg-title">${view.touch ? t("Tap to launch the ball") : t("Click or press Space to launch the ball")}</p>
          <p class="arcade__msg-text">${view.touch ? t("Drag anywhere to move the paddle.") : t("Move the mouse or use the arrow keys.")} ${t("Catch what the glowing bricks drop, but not the red ones.")}</p>
        </div>`;
    case "paused":
      return html`<div class="arcade__msg" data-key="paused">
          <p class="arcade__msg-title">${t("Paused")}</p>
          ${button({ label: t("Continue"), action: "bricks-pause", iconName: "play" })}
        </div>`;
    case "cleared":
      return html`<div class="arcade__msg" data-key="cleared">
          <p class="arcade__msg-kicker">${icon("sparkle")} ${t("Picture uncovered!")}</p>
          ${pictureCredit(view.picture)}
          ${button({ label: t("Next picture"), action: "bricks-next", iconName: "next" })}
        </div>`;
    case "over":
      return html`<div class="arcade__msg" data-key="over">
          <p class="arcade__msg-title">${t("Game over")}</p>
          <p class="arcade__msg-score"><span class="led">${num(view.score)}</span>${view.record ? tag(t("New best!"), "win")
            : html`<span class="arcade__msg-text">${t("Best: {score}", { score: view.best })}</span>`}</p>
          ${button({ label: t("Play again"), action: "bricks-again", iconName: "refresh" })}
        </div>`;
    case "empty":
      return html`<div class="arcade__msg" data-key="empty">
          <p class="arcade__msg-text">${t("The pictures couldn't be loaded. Check that the game server is still running.")}</p>
          ${button({ label: t("Try again"), action: "bricks-again", iconName: "refresh" })}
        </div>`;
    default:
      return "";
  }
}

// Everything in the window but the field itself: the bar on top, the message over the field and, with a
// keyboard, the keys underneath. Drawn again whenever the game says something changed.
function drawBricks(view) {
  if (!host) return;
  morph(host.querySelector('[data-arcade="bar"]'), bricksBar(view));
  morph(host.querySelector('[data-arcade="card"]'), bricksCard(view));
  morph(host.querySelector('[data-arcade="hint"]'), view.touch ? "" : html`${t("Mouse or arrow keys: move. Space: launch and pause. Esc: close.")}`);
}

function mountBricks(element, game) {
  element.innerHTML = String(html`<div class="arcade__bar" data-arcade="bar"></div>
      <div class="arcade__stage" data-arcade="stage" tabindex="-1"><div class="arcade__card" data-arcade="card"></div></div>
      <p class="arcade__hint" data-arcade="hint"></p>`);
  const stage = element.querySelector('[data-arcade="stage"]');
  game.attach(stage, element.querySelector('[data-arcade="card"]'));
  drawBricks(game.view());
  stage.focus({ preventScroll: true });
}

// ----------------------------------------------------------------- Blot hunt
// Minutes and seconds, as a clock shows them.
function clock(ms) {
  const seconds = Math.floor(Math.max(0, ms) / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function blotsBar(view) {
  return html`<div class="arcade__score arcade__score--blots" role="img" aria-label="${tp("{count} blot left to flag", "{count} blots left to flag", Math.max(0, view.left))}">
      <span class="arcade__label">${t("Blots")}</span><span class="arcade__points led">${icon("blot")}${num(view.left)}</span>
    </div>
    <div class="arcade__score"><span class="arcade__label">${t("Time")}</span><span class="arcade__points">${clock(view.time)}</span></div>
    ${view.best ? html`<div class="arcade__score arcade__score--best"><span class="arcade__label">${t("Best")}</span><span class="arcade__points">${clock(view.best)}</span></div>` : ""}
    <div class="arcade__tools">
      ${soundButton()}
      ${iconButton("close", "pastime-close", t("Close"))}
    </div>`;
}

// What the game says over the board: while its picture loads, how to start, and when no picture came.
function blotsCard(view) {
  switch (view.status) {
    case "loading":
      return html`<div class="arcade__msg arcade__msg--hint" data-key="loading" role="status"><p class="arcade__msg-text">${spinner()} ${t("Getting a picture ready…")}</p></div>`;
    case "ready":
      return html`<div class="blots__hint" data-key="ready">
          <p class="arcade__msg-title">${view.touch ? t("Tap any tile to start") : t("Click any tile to start")}</p>
          <p class="arcade__msg-text">${t("A number says how many blots touch its tile. Flag every blot to see the whole picture.")}</p>
        </div>`;
    case "empty":
      return html`<div class="arcade__msg" data-key="empty">
          <p class="arcade__msg-text">${t("The pictures couldn't be loaded. Check that the game server is still running.")}</p>
          ${button({ label: t("Try again"), action: "blots-next", iconName: "refresh" })}
        </div>`;
    default:
      return "";
  }
}

function modeButton(view, mode, iconName, label) {
  const on = view.mode === mode;
  return html`<button type="button" class="${cls("blots-mode__btn", on && "is-on")}" data-action="blots-mode" data-mode="${mode}"
      aria-pressed="${on ? "true" : "false"}">${icon(iconName)}<span>${label}</span></button>`;
}

// Under the board: the switch for what a tap does while playing, then what came of the board.
function blotsPanel(view) {
  if (view.status === "ready" || view.status === "playing") {
    return html`<div class="blots-mode" role="group" aria-label="${t("What a tap does")}" data-key="mode">
        ${modeButton(view, "uncover", "shovel", t("Uncover"))}${modeButton(view, "flag", "flag", t("Flag"))}
      </div>
      <p class="blots__tip" data-key="tip">${view.touch ? t("Or hold a tile to flag it.") : t("Or right-click a tile to flag it.")}</p>`;
  }
  if (view.status === "won" && view.settled) {
    return html`<div class="arcade__msg blots__result" data-key="won">
        <div class="blots__result-text">
          <p class="arcade__msg-kicker">${icon("sparkle")} ${t("Picture uncovered!")}</p>
          ${pictureCredit(view.picture)}
        </div>
        <div class="blots__result-actions blots__result-actions--stack">
          <p class="blots__time">${t("Time: {time}", { time: clock(view.time) })}${view.record ? tag(t("New best!"), "win") : ""}</p>
          ${button({ label: t("Next picture"), action: "blots-next", iconName: "next" })}
        </div>
      </div>`;
  }
  if (view.status === "lost" && view.settled) {
    return html`<div class="arcade__msg blots__result" data-key="lost">
        <div class="blots__result-text">
          <p class="arcade__msg-title">${t("Splat!")}</p>
          <p class="arcade__msg-text">${t("That tile hid a blot.")}</p>
        </div>
        <div class="blots__result-actions">
          ${button({ label: t("Try again"), action: "blots-again", iconName: "refresh" })}
          ${button({ label: t("New picture"), action: "blots-next", kind: "ghost", iconName: "next" })}
        </div>
      </div>`;
  }
  return "";
}

function drawBlots(view) {
  if (!host) return;
  morph(host.querySelector('[data-arcade="bar"]'), blotsBar(view));
  morph(host.querySelector('[data-arcade="card"]'), blotsCard(view));
  morph(host.querySelector('[data-arcade="panel"]'), blotsPanel(view));
  morph(host.querySelector('[data-arcade="hint"]'), view.touch ? "" : html`${t("Arrow keys: move. Space: uncover. F: flag. Esc: close.")}`);
}

function mountBlots(element, game) {
  element.innerHTML = String(html`<div class="arcade__bar" data-arcade="bar"></div>
      <div class="arcade__stage blots__stage" data-arcade="stage" tabindex="-1"><div class="blots__card" data-arcade="card"></div></div>
      <div class="blots__panel" data-arcade="panel"></div>
      <p class="arcade__hint" data-arcade="hint"></p>`);
  const stage = element.querySelector('[data-arcade="stage"]');
  game.attach(stage, element.querySelector('[data-arcade="card"]'));
  drawBlots(game.view());
  stage.focus({ preventScroll: true });
}

// --------------------------------------------------------------------------
// What differs between the two games: how each is made, drawn and kept.
const GAMES = {
  bricks: {
    title: () => t("Brick breaker"),
    create: async (options) => (await import("../lib/bricks.js")).createBricks({
      ...options, best: Number(storage.get("bricksBest", 0)) || 0, powerName,
    }),
    keepBest: (view) => storage.set("bricksBest", view.best),
    resumable: (saved) => Boolean(saved),
    mount: mountBricks,
    draw: drawBricks,
  },
  blots: {
    title: () => t("Blot hunt"),
    create: async (options) => (await import("../lib/blots.js")).createBlots({ ...options, best: storage.get("blotsBest", {}) }),
    keepBest: (view) => storage.set("blotsBest", view.bests),
    resumable: (saved) => Boolean(saved?.blots),
    mount: mountBlots,
    draw: drawBlots,
  },
};

// ------------------------------------------------------------------- shell
// The buttons, in the dock where Create picture just was. A game left in the middle says so.
export function pastimeDock() {
  if (!dockSince) dockSince = Date.now();
  return html`<div class="pastimes">
      <p class="pastimes__label">${t("While you wait")}</p>
      <div class="pastimes__row">
        ${button({ label: t("Slideshow"), action: "pastime-show", kind: "ghost", iconName: "slides", busyKey: "pastime-show" })}
        ${button({ label: t("Brick breaker"), action: "pastime-bricks", kind: "ghost", iconName: "bricks", busyKey: "pastime-bricks", note: paused("bricks") ? t("Paused") : "" })}
        ${button({ label: t("Blot hunt"), action: "pastime-blots", kind: "ghost", iconName: "blot", busyKey: "pastime-blots", note: paused("blots") ? t("Paused") : "" })}
      </div>
    </div>`;
}

export function closePastime() {
  if (showOpen()) hooks.closeLightbox();
  closeGame();
}

// Every room update comes through here (main.js). The game interrupts whatever is open: when this player's
// picture is done (painted, with its music when the game has music, or it couldn't be), so they see it, and when
// they're no longer waiting (voting starts).
export function pastimeFollowRoom(previous, room) {
  if (!showOpen() && !state.ui.pastime) return;
  const sameRound = Boolean(previous) && previous.gameId === room.gameId && previous.round?.id === room.round?.id;
  const mine = room.round?.mine;
  const painted = sameRound && ownPictureWorking(previous) && !ownPictureWorking(room);
  if (!painted && waitingForPictures(room)) return;
  closePastime();
  if (!painted) return;
  window.scrollTo(0, 0); // to their picture (or to why it couldn't be painted)
  if (mine?.submission && !mine.error) toast(t("Your picture is ready!"));
}

// Phones dim and lock after a while without a touch, and a slideshow gets none: keep the screen on while
// any activity is open (where the browser can).
let wakeLock = null;
let wakeWanted = false;
let wakeAsking = false;

async function keepAwake(on) {
  wakeWanted = on;
  if (!on) {
    wakeLock?.release().catch(() => {});
    wakeLock = null;
    return;
  }
  if (wakeLock || wakeAsking || document.hidden || !navigator.wakeLock) return;
  wakeAsking = true;
  try {
    const lock = await navigator.wakeLock.request("screen");
    lock.addEventListener("release", () => { if (wakeLock === lock) wakeLock = null; });
    if (wakeWanted) wakeLock = lock;
    else lock.release().catch(() => {});
  } catch { /* the browser said no (a low battery, say) */ }
  wakeAsking = false;
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  if (wakeWanted) keepAwake(true); // the lock is dropped whenever the page is hidden
  // A slideshow that was out of sight gives the picture on screen its full time.
  if (showOpen() && state.ui.lightbox.playing) update((s) => { s.ui.lightbox.at = Date.now(); });
});

window.addEventListener("pagehide", () => Object.keys(GAMES).forEach(keepGame));

// After every render (main.js): the open game moves into its window when that opens and out when it's gone,
// its bar follows the page (the speaker button), and the screen stays on while something is open.
export function syncPastime() {
  const waiting = waitingForPictures();
  if (!waiting) dockSince = 0;
  // Whatever took the game away without a word (it stopped running, say): nothing stays open over that.
  if (!waiting && (showOpen() || state.ui.pastime)) closePastime();
  if (showOpen()) show.index = state.ui.lightbox.index;
  const name = state.ui.pastime;
  const element = games[name] ? document.querySelector(`[data-pastime="${name}"]`) : null;
  if (element && host === element) {
    GAMES[name].draw(games[name].view());
  } else {
    if (host) games[hostName]?.detach();
    host = element;
    hostName = element ? name : "";
    if (element) GAMES[name].mount(element, games[name]);
  }
  keepAwake(Boolean(element) || showOpen());
}

registerActions({
  "pastime-show": () => openShow(),
  "pastime-bricks": () => openGame("bricks"),
  "pastime-blots": () => openGame("blots"),
  "pastime-close": () => closePastime(),
  "show-toggle": () => update((s) => {
    const box = s.ui.lightbox;
    if (box?.group !== "show") return;
    box.playing = !box.playing;
    box.at = Date.now();
  }),
  "bricks-pause": () => games.bricks?.togglePause(),
  "bricks-next": () => games.bricks?.next(),
  "bricks-again": () => games.bricks?.restart(),
  "blots-mode": (el) => games.blots?.setMode(el.dataset.mode),
  "blots-next": () => games.blots?.next(),
  "blots-again": () => games.blots?.again(),
});
