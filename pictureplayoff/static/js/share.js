// Sharing: a finished picture, a picture with its music (as a video) or a movie, laid out for a phone's screen, a feed
// post or a chat, with the text to post under it. The sheet lies over the page and the picture viewer (main.js draws it
// last, on every page), and opens from the viewer's Share button and the ones under a round's winner and its video.
//
// By default the card shows the round's topic and one small line that says which game it's from: people who like the
// picture can find it. Next to it, just as easy to pick, is the picture alone. Whoever shares sees exactly what they
// post, nothing hidden is ever added to it, and each time the sheet opens the first choice is picked again.
//
// Everything is made on this device (lib/card.js, lib/film.js) and handed over by the browser: the game sends nothing
// anywhere, and knows of no social network. How it's handed over depends on the page's address. Browsers have their
// share sheet (the phone's own apps) on secure pages only, which is this computer itself, or https. A phone on the
// Wi-Fi opened the game over http, so there the picture is saved first, with the taps that takes on that phone, and
// picked in the app. (What an iPhone does there was tried out, 2026-12-24: docs/design/sharing.md.)
//
// Only pictures whose round is over can be shared, and those of the Lounge: an item of the picture viewer with `share`
// ({ id, topic, won, people, page }) has the button, any other its plain download.
import { button, choiceSeg, logoMark, notice, qrImage, sameWifiOnly, shareBase, sheetFrame, spinner } from "./components.js";
import { cardLayout, drawCard, drawPicture, fontOf, SHAPES, SITE, sizeOf } from "./lib/card.js";
import { filmMovie, filmPicture, filmWay, loadSound } from "./lib/film.js";
import { cls, html, raw } from "./lib/html.js";
import { formatList, lang, t, tc, tm } from "./lib/i18n.js";
import { icon } from "./lib/icons.js";
import { findFocus, listen, planMoves } from "./lib/moves.js";
import { copyText, storage } from "./lib/util.js";
import { draft, registerActions, setDraft, state, toast, update } from "./state.js";

const STILL_SECONDS = 3; // a shared video holds the whole picture this long first (5 in the game): people scroll on
const TAIL_SECONDS = 0.8; // and ends this long after its music has rung out, not after the file's silence
const TYPING_MS = 350; // the card is drawn anew this long after the last letter
const LOUNGE = "/gallery/lounge"; // the page of the pictures nobody set a topic for

// What the open sheet works with that isn't for the page's state: the pictures loaded, the cards and videos made (by
// what they show), the video being made.
let work = null;

// -------------------------------------------------------------------- what
// What's shared: "picture", "film" (a picture with its music, as a video) or "movie" (a winner video).
const isVideo = (share) => share.as !== "picture";
// Whether the words go on it: when they're picked, unless it's a movie in a browser that can't make one with them.
const withWords = (share) => share.signed && !(share.as === "movie" && share.way === "");
// Nothing around it and in its own shape: the file as it is, however it was made.
const isOriginal = (share) => !withWords(share) && share.shape === "wide" && share.as !== "film";
const titleOf = () => draft("shareTitle").trim().replace(/\s+/g, " ");
// What a card shows, as the key it's remembered by.
const keyOf = (share) => JSON.stringify([share.as, share.shape, withWords(share), withWords(share) ? titleOf() : "", lang()]);
const made = (share) => work?.files.get(keyOf(share)) || null;

// The text to post, in the poster's own voice: until they change it, it follows the topic and the choice.
function postText(share) {
  const own = state.ui.drafts.shareText;
  if (own !== undefined) return own;
  const topic = titleOf();
  if (!share.signed) return topic ? t("“{topic}”", { topic }) : "";
  const { item } = share;
  const movie = share.as === "movie";
  const story = item.share.page === LOUNGE
    ? (movie ? t("We described a picture. AI painted it, then turned it into a movie.") : t("We described a picture, and AI painted it."))
    : movie ? t("We each described a picture and AI painted them. This one won the vote, so AI turned it into a movie.")
      : item.share.won ? t("We each described a picture, AI painted them, and this one won the vote.")
        : t("We each described a picture, and AI painted them. This is one of them.");
  return [topic ? t("Our topic: “{topic}”.", { topic }) : "", story, "", t("Made in PicturePlayoff, a free party game: {site}", { site: `https://${SITE.toLowerCase()}` }),
    t("#PicturePlayoff #gamenight #AIart")].filter((line, index) => line || index === 2).join("\n").trim();
}

// The names in a picture that belong to real people, not to the AI players or characters in it: whose OK it takes.
export function realPeople(names, others) {
  const ai = new Set((others || []).filter((one) => one.kind !== "human").map((one) => one.name.toLowerCase()));
  return (names || []).filter((name) => !ai.has(name.toLowerCase()));
}

// What a picture made in the Lounge (or its movie) is shared with. Nobody set a topic for it, but a character may have
// been asked for something short enough to stand above the picture.
export function loungeShare(item) {
  const characters = [...(state.characters || []), ...(state.lounge?.guests || [])].map((one) => ({ kind: "ai", name: one.name }));
  const asked = item.painter && item.request && item.request.length <= 80 ? item.request : "";
  return { id: item.id, topic: asked, won: false, people: realPeople(item.people, characters), page: LOUNGE };
}

// ------------------------------------------------------------------ opening
export function openShare(item) {
  if (!item?.share) return;
  closeShare();
  for (const video of document.querySelectorAll("video")) video.pause();
  work = { files: new Map(), urls: [], turn: 0, making: null, art: null };
  const as = item.videoUrl ? "movie" : item.musicUrl ? "film" : "picture";
  setDraft("shareTitle", item.share.topic || "");
  delete state.ui.drafts.shareText;
  update((s) => {
    s.ui.share = { item, as, shape: shapeFor(as), signed: true, step: "make", way: undefined, preview: "", progress: null, problem: "" };
    s.ui.menuOpen = false;
  });
  if (as !== "picture") lookForWay();
  redraw();
}

export function closeShare() {
  work?.making?.abort();
  const urls = work?.urls || [];
  setTimeout(() => urls.forEach((url) => URL.revokeObjectURL(url)), 60000); // a file may still be being saved
  work = null;
  clearTimeout(typing);
  if (state.ui.share) update((s) => { s.ui.share = null; });
}

// The shape each kind was shared in last on this device; at first, a post for a picture and a phone's screen for a video.
const shapeFor = (as) => {
  const last = (storage.get("shareShapes", null) || {})[as === "picture" ? "picture" : "video"];
  return SHAPES.includes(last) ? last : as === "picture" ? "post" : "tall";
};

async function lookForWay() {
  const mine = work;
  const way = await filmWay();
  if (work !== mine) return;
  update((s) => {
    s.ui.share.way = way;
    // A browser that can't make videos: the picture instead, or the movie as it is.
    if (!way && s.ui.share.as === "film") Object.assign(s.ui.share, { as: "picture", shape: shapeFor("picture") });
    if (!way && s.ui.share.as === "movie") s.ui.share.shape = "wide";
  });
  if (!way) redraw();
}

function change(values) {
  if (state.ui.share?.progress !== null) return; // a video is being made of what's picked now
  update((s) => Object.assign(s.ui.share, values, { problem: "" }));
  redraw();
}

// ----------------------------------------------------------------- drawing
let typing = 0;
document.addEventListener("input", (event) => {
  if (event.target.dataset?.bind !== "shareTitle" || !state.ui.share) return;
  clearTimeout(typing);
  typing = setTimeout(redraw, TYPING_MS);
});

const urlOf = (blob) => {
  const url = URL.createObjectURL(blob);
  work.urls.push(url);
  return url;
};

async function load(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(t("The picture didn't load."));
  const blob = await response.blob();
  if (typeof createImageBitmap === "function") return { blob, image: await createImageBitmap(blob) };
  const image = new Image();
  image.src = URL.createObjectURL(blob);
  await image.decode();
  return { blob, image };
}

// A movie's first frame and its shape. Its picture stands in, in the shape winner videos usually have, where the browser
// shows no frame of a video nobody has played.
async function firstFrame(url, picture = null) {
  const video = document.createElement("video");
  Object.assign(video, { muted: true, playsInline: true, preload: "auto", src: url });
  const shown = new Promise((resolve) => {
    video.addEventListener("loadeddata", () => resolve(true), { once: true });
    video.addEventListener("error", () => resolve(false), { once: true });
    setTimeout(() => resolve(video.readyState >= 2), 4000);
  });
  video.play().then(() => video.pause(), () => {});
  const ok = await shown;
  const size = video.videoWidth ? { ratio: video.videoWidth / video.videoHeight, width: video.videoWidth } : { ratio: 16 / 9, width: 1280 };
  if (!ok || !video.videoWidth) {
    if (!picture) throw new Error(t("The movie didn't load."));
    return { image: picture, ...size };
  }
  const canvas = document.createElement("canvas"); // the frame itself: the video goes
  Object.assign(canvas, { width: video.videoWidth, height: video.videoHeight });
  canvas.getContext("2d").drawImage(video, 0, 0);
  video.removeAttribute("src");
  video.load();
  return { image: canvas, ...size };
}

// The picture (or the movie's first frame), once for the open sheet.
function art(item) {
  work.art ||= (async () => {
    const picture = item.imageUrl || item.displayUrl;
    if (item.videoUrl) return firstFrame(item.videoUrl, picture ? (await load(picture).catch(() => null))?.image : null);
    const { blob, image } = await load(picture);
    const [width, height] = sizeOf(image);
    return { blob, image, ratio: width / height, width };
  })();
  return work.art;
}

let mark = null;
async function logo() {
  if (!mark) {
    mark = new Image();
    mark.src = `data:image/svg+xml,${encodeURIComponent(String(logoMark(360)).replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"'))}`;
  }
  await mark.decode();
  return mark;
}

// The page's own fonts, with the letters these words need (each alphabet is a file of its own).
async function fonts(words) {
  const css = getComputedStyle(document.documentElement);
  const stacks = { display: css.getPropertyValue("--font-display"), text: css.getPropertyValue("--font-text") };
  await Promise.all(["display", "text"].map((font) => document.fonts.load(fontOf(40, font, stacks), words))).catch(() => {});
  return stacks;
}

// The card for what's picked: { canvas, context, layout, image }, with the picture on it.
async function drawShare(share) {
  const [{ image, ratio, width }, crowned] = await Promise.all([art(share.item), logo()]);
  const words = { topic: t("Topic").toLocaleUpperCase(lang()), made: t("Made in the party game") };
  const signed = withWords(share);
  const title = signed ? titleOf().toLocaleUpperCase(lang()) : "";
  const stacks = await fonts(`${title} ${words.topic} ${words.made} ${SITE}`);
  const probe = document.createElement("canvas").getContext("2d");
  const layout = cardLayout({
    shape: share.shape, ratio, source: width, title, signed, made: words.made, video: isVideo(share),
    measure: (text, size, font) => {
      probe.font = fontOf(size, font, stacks);
      return probe.measureText(text).width;
    },
  });
  const canvas = document.createElement("canvas");
  Object.assign(canvas, { width: layout.width, height: layout.height });
  const context = canvas.getContext("2d");
  drawCard(context, layout, { picture: image, logo: crowned, words, stacks });
  drawPicture(context, layout.frame, image);
  return { canvas, context, layout, image };
}

// The preview for what's picked now. For a picture, it's the very file that's saved; a video's stands for it until it's
// made.
async function redraw() {
  const share = state.ui.share;
  if (!share || !work) return;
  const mine = work;
  mine.turn += 1;
  const { turn } = mine;
  const stale = () => work !== mine || mine.turn !== turn; // closed, or something else was picked meanwhile
  const key = keyOf(share);
  try {
    let still = mine.files.get(`still ${key}`);
    if (!still) {
      if (isOriginal(share) && share.as === "picture") {
        still = { url: share.item.imageUrl || share.item.displayUrl, blob: (await art(share.item)).blob };
      } else {
        const { canvas } = await drawShare(share);
        if (stale()) return;
        still = await jpeg(canvas);
      }
      if (stale()) return;
      still.url ||= urlOf(still.blob);
      mine.files.set(`still ${key}`, still);
    }
    if (share.as === "picture") {
      // WebP is what some networks don't take (a custom AI may paint in it).
      if (still.blob.type === "image/webp") Object.assign(still, await jpeg(await onCanvas((await art(share.item)).image)));
      mine.files.set(key, still);
    } else if (isOriginal(share) && !mine.files.has(key)) {
      // The movie as it is: a link saves it, and only a share sheet needs the file itself.
      const blob = navigator.canShare ? await (await fetch(share.item.videoUrl)).blob() : null;
      mine.files.set(key, { url: share.item.videoUrl, blob });
    }
    if (!stale()) update((s) => { s.ui.share.preview = still.url; });
  } catch (error) {
    if (!stale()) update((s) => { s.ui.share.problem = error.message || t("Something went wrong."); });
  }
}

async function jpeg(canvas) {
  const blob = await new Promise((resolve) => { canvas.toBlob(resolve, "image/jpeg", 0.92); });
  if (!blob) throw new Error(t("The picture couldn't be made on this device."));
  return { blob };
}

async function onCanvas(image) {
  const canvas = document.createElement("canvas");
  const [width, height] = sizeOf(image);
  Object.assign(canvas, { width, height });
  canvas.getContext("2d").drawImage(image, 0, 0);
  return canvas;
}

// ------------------------------------------------------------------- video
async function makeVideo() {
  const share = state.ui.share;
  if (!share || share.progress !== null || !share.way) return;
  const mine = work;
  const key = keyOf(share);
  const controller = new AbortController();
  mine.making = controller;
  const { signal } = controller;
  update((s) => { s.ui.share.progress = 0; s.ui.share.problem = ""; });
  let screen = null;
  navigator.wakeLock?.request("screen").then((lock) => { screen = lock; }, () => {}); // only on secure pages
  const onProgress = (done) => {
    const percent = Math.min(99, Math.floor(done * 100));
    if (work === mine && state.ui.share && state.ui.share.progress !== percent) update((s) => { s.ui.share.progress = percent; });
  };
  const onStream = (stream) => { if (work === mine) mine.stage = { stream }; };
  try {
    const { canvas, context, layout, image } = await drawShare(share);
    mine.stage = { canvas };
    update();
    const options = { canvas, way: share.way, onProgress, onStream, signal };
    const blob = share.as === "movie"
      ? await filmMovie({ ...options, url: share.item.videoUrl, paint: (frame) => drawPicture(context, layout.frame, frame) })
      : await filmPicture({ ...options, ...await moves(share.item, image, signal, (view) => drawPicture(context, layout.frame, image, view)) });
    if (work !== mine) return;
    mine.files.set(key, { blob, url: urlOf(blob) });
  } catch (error) {
    if (work !== mine || error?.name === "AbortError") return;
    console.warn("The video couldn't be made:", error);
    const hidden = error?.name === "NotReadableError";
    update((s) => { s.ui.share.problem = hidden ? t("The video stopped because this page wasn't on screen. Keep it open until the video is done.") : t("The video couldn't be made on this device. Try again, or share the picture."); });
  } finally {
    screen?.release().catch(() => {});
    if (work === mine) {
      mine.making = null;
      mine.stage = null;
      update((s) => { if (s.ui.share) s.ui.share.progress = null; });
    }
  }
}

// How the picture moves with its music, as it does in the picture viewer (motion.js), only sooner.
async function moves(item, image, signal, draw) {
  const sound = await loadSound(item.musicUrl, signal);
  const mono = new Float32Array(sound.length);
  for (let channel = 0; channel < sound.numberOfChannels; channel += 1) {
    const samples = sound.getChannelData(channel);
    for (let i = 0; i < mono.length; i += 1) mono[i] += samples[i] / sound.numberOfChannels;
  }
  const feel = item.musicFeel || {};
  const heard = await listen(mono, sound.sampleRate, Number(feel.bpm) || 0, () => new Promise((resolve) => { setTimeout(resolve, 0); }));
  const [width, height] = sizeOf(image);
  const small = document.createElement("canvas");
  Object.assign(small, { width: 64, height: Math.max(8, Math.min(160, Math.round((64 * height) / width))) });
  const context = small.getContext("2d", { willReadFrequently: true });
  context.drawImage(image, 0, 0, small.width, small.height);
  const focus = findFocus(context.getImageData(0, 0, small.width, small.height).data, small.width, small.height);
  const plan = planMoves({ duration: sound.duration, sound: heard, feel, focus, ratio: width / height, seed: item.musicUrl, hold: STILL_SECONDS });
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches; // someone who wants less motion posts less of it
  return { sound, seconds: Math.min(sound.duration, heard.end + TAIL_SECONDS), draw: (seconds) => draw(still ? null : plan.at(seconds)) };
}

// After every render (main.js): the card being filmed shows in its place, as it goes.
export function followShare() {
  const place = document.querySelector("[data-share-stage]");
  if (!place || !work?.stage) return;
  const { canvas, stream } = work.stage;
  if (stream && place.firstChild?.srcObject !== stream) {
    const video = document.createElement("video");
    Object.assign(video, { muted: true, playsInline: true, autoplay: true, srcObject: stream });
    place.replaceChildren(video);
    video.play().catch(() => {});
  } else if (!stream && place.firstChild !== canvas) {
    place.replaceChildren(canvas);
  }
}

// ------------------------------------------------------------- handing over
const agent = navigator.userAgent;
const APPLE = /iP(hone|ad|od)/.test(agent) || (/Macintosh/.test(agent) && navigator.maxTouchPoints > 1); // an iPad says it's a Mac
const ANDROID = /Android/.test(agent);
const HANDHELD = APPLE || ANDROID;

function fileName(share, type) {
  const plain = titleOf().replace(/[\\/:*?"<>|\u0000-\u001f]+/g, " ").replace(/\s+/g, " ").trim(); // what no system takes
  const title = [...plain].slice(0, 60).join("").replace(/[. ]+$/, "");
  const ending = { "image/png": "png", "image/jpeg": "jpg", "video/mp4": "mp4" }[type] || (isVideo(share) ? "mp4" : "jpg");
  const name = withWords(share) ? [title, "PicturePlayoff"].filter(Boolean).join(" - ") : title || (isVideo(share) ? t("Movie") : t("Picture"));
  return `${name}.${ending}`;
}

function fileOf(share) {
  const file = made(share);
  if (!file?.blob) return null;
  const type = file.blob.type || (isVideo(share) ? "video/mp4" : "image/jpeg");
  return new File([file.blob], fileName(share, type), { type });
}

// Whether this browser can hand the file to the device's apps: only on a secure page.
function canHandOver(share) {
  const file = navigator.canShare ? fileOf(share) : null;
  return Boolean(file && navigator.canShare({ files: [file] }));
}

async function handOver() {
  const share = state.ui.share;
  const file = fileOf(share);
  if (!file) return;
  const text = postText(share);
  if (text) copyText(text); // Instagram and TikTok leave the text out: it's there to paste
  const data = { files: [file], ...(text ? { text } : {}) };
  try {
    await navigator.share(navigator.canShare(data) ? data : { files: [file] });
    if (text) toast(t("If the app left your text out, paste it: it's copied."));
  } catch (error) {
    if (error?.name !== "AbortError") save(); // the apps can't take it: saved, it can still be picked there
  }
}

// An iPhone keeps a picture from an http page only by its press-and-hold menu; anything else is a download.
const heldToSave = (share) => APPLE && share.as === "picture";

function save() {
  const share = state.ui.share;
  const file = made(share);
  if (!file) return;
  const text = postText(share);
  if (text) copyText(text);
  if (!heldToSave(share)) {
    const link = document.createElement("a");
    link.href = file.url;
    link.download = fileName(share, file.blob?.type || (isVideo(share) ? "video/mp4" : "image/jpeg"));
    document.body.append(link);
    link.click();
    link.remove();
  }
  update((s) => { s.ui.share.step = "post"; });
}

// ------------------------------------------------------------- another device
// A laptop's QR code opens the same picture on a phone, where the apps are: its page in the Gallery, with the picture
// to share after the "#". This page, opened there, shows the sheet once its pictures have come.
const HASH = "#share-";
const phoneAddress = (item) => (item.share.page ? `${shareBase()}${item.share.page}${HASH}${item.videoUrl ? "movie-" : ""}${item.share.id}` : "");

let wanted = "";
export function rememberShare() {
  const { hash, pathname, search } = window.location;
  wanted = hash.startsWith(HASH) ? hash.slice(HASH.length) : "";
  if (wanted) window.history.replaceState({}, "", pathname + search);
}

// `items`: the page's pictures and movies, as the picture viewer has them.
export function openWanted(items) {
  if (!wanted) return;
  const movie = wanted.startsWith("movie-");
  const id = movie ? wanted.slice("movie-".length) : wanted;
  const item = items.find((entry) => entry.share && String(entry.share.id) === id && Boolean(entry.videoUrl) === movie);
  wanted = "";
  if (item) openShare(item);
}

// ------------------------------------------------------------------ markup
export const shareButton = ({ label, action, data = {} }) => button({ label, action, kind: "ghost", iconName: "share", data });

export function shareSheet() {
  const share = state.ui.share;
  if (!share) return "";
  const movie = share.as === "movie";
  const posting = share.step === "post";
  return sheetFrame({
    key: "share", className: "share", wide: true,
    title: posting ? t("Now post it") : movie ? t("Share this movie") : t("Share this picture"),
    body: posting ? postStep(share) : makeStep(share),
    foot: posting ? html`${button({ label: t("Change something"), action: "share-back", kind: "ghost", iconName: "back" })}${button({ label: t("Done"), action: "share-close" })}`
      : makeFoot(share),
  });
}

const videoReady = (share) => isVideo(share) && Boolean(made(share));

function preview(share, { hold = false } = {}) {
  const making = share.progress !== null;
  const file = videoReady(share) ? made(share) : null;
  const what = making ? html`<div class="share__stage" data-share-stage data-morph-skip="${keyOf(share)}"></div>`
    : file ? html`<video class="share__media" src="${file.url}" poster="${share.preview}" controls playsinline preload="metadata" data-morph-skip="${file.url}" data-key="sv-${file.url}"></video>`
      : share.preview ? html`<img class="share__media" src="${share.preview}" alt="${t("How it will look")}" data-key="sp">` : spinner(t("Loading pictures"));
  return html`<div class="${cls("share__preview", `is-${share.shape}`, hold && "is-held")}" data-key="share-preview">
      ${what}
      ${isVideo(share) && !file && !making && share.preview ? html`<span class="share__play" aria-hidden="true">${icon("play")}</span>` : ""}
    </div>`;
}

function makeStep(share) {
  const { item } = share;
  const locked = share.progress !== null;
  const noVideos = share.way === "" && (item.videoUrl || item.musicUrl);
  return html`<div class="${cls("share__grid", locked && "is-making")}">
      <div class="share__side">${preview(share)}</div>
      <div class="share__options" ${locked ? raw("inert") : ""}>
        ${share.problem ? notice("warn", share.problem) : ""}
        ${noVideos ? notice("info", item.videoUrl ? t("This browser can't put a movie on a card. You can share it as it is, or open this page in Chrome, Edge or Safari.")
          : t("This browser can't make a video with the music. You can share the picture, or open this page in Chrome, Edge or Safari.")) : ""}
        ${item.musicUrl && !item.videoUrl && !noVideos ? choiceSeg({ name: "as", label: t("What to share"), value: share.as, action: "share-set",
          options: [["film", t("Video with music")], ["picture", t("Picture")]] }) : ""}
        ${noVideos && item.videoUrl ? "" : html`${shapes(share)}${looks(share)}`}
        ${words(share)}
        ${notes(share)}
      </div>
    </div>`;
}

function shapes(share) {
  const names = { tall: tc("share", "Story"), post: tc("share", "Post"), wide: tc("share", "Chat") };
  const hints = {
    tall: t("Fills a phone's screen: TikTok, Reels and Stories."),
    post: t("Made for the feed: Instagram and Facebook posts."),
    wide: t("Its own shape: WhatsApp, Telegram and other chats."),
  };
  return html`<div class="share__shapes">
      <div class="share__shape-row" role="radiogroup" aria-label="${t("Where it's going")}">
        ${SHAPES.map((shape) => html`<button type="button" role="radio" aria-checked="${String(share.shape === shape)}" data-key="shape-${shape}"
            class="${cls("share__shape", share.shape === shape && "is-on")}" data-action="share-set" data-name="shape" data-value="${shape}">
            <span class="share__glyph share__glyph--${shape}" aria-hidden="true"></span><span>${names[shape]}</span></button>`)}
      </div>
      <p class="share__hint">${hints[share.shape]}</p>
    </div>`;
}

// The two ways to share it, side by side: with the topic and where it's from, or nothing but the picture.
function looks(share) {
  const movie = share.as === "movie";
  const option = (signed, title, text) => html`<button type="button" role="radio" aria-checked="${String(share.signed === signed)}" data-key="look-${signed}"
      class="${cls("share__look", share.signed === signed && "is-on")}" data-action="share-set" data-name="signed" data-value="${signed ? "1" : ""}">
      <span class="share__radio" aria-hidden="true"></span><span class="share__look-text"><strong>${title}</strong><small>${text}</small></span></button>`;
  return html`<div class="share__looks" role="radiogroup" aria-label="${t("What goes around it")}">
      ${option(true, t("Help others find the game"), titleOf() ? t("Adds the topic and a small {site} line. The game is free, so this is how people hear about it. Thank you!", { site: SITE })
        : t("Adds a small {site} line. The game is free, so this is how people hear about it. Thank you!", { site: SITE }))}
      ${option(false, movie ? t("Just the movie") : t("Just the picture"), share.shape === "wide" ? t("Exactly as it was made, with nothing added.")
        : t("No words, only its own colors around it."))}
    </div>`;
}

function words(share) {
  const text = postText(share);
  return html`<details class="fold share__words" data-key="share-words">
      <summary class="fold__head"><span class="fold__label">${t("Text for your post")}</span><span class="fold__value">${text.split("\n")[0] || t("None")}</span>${icon("next", "fold__chev")}</summary>
      <div class="fold__body">
        ${withWords(share) ? html`<label class="field"><span class="field__label">${t("Words above the picture")}</span>
          <input class="input" maxlength="${state.boot?.limits?.maxTopic || 120}" value="${draft("shareTitle")}" data-bind="shareTitle" placeholder="${t("None")}" autocomplete="off" enterkeyhint="done"></label>` : ""}
        <label class="field"><span class="field__label">${t("Text under your post")}</span>
          <textarea class="textarea" rows="4" data-bind="shareText" data-autosize="260">${text}</textarea></label>
      </div>
    </details>`;
}

// What to think of before it goes online: the real people in it, and the networks' label for AI pictures.
function notes(share) {
  const people = share.item.share.people || [];
  return html`<ul class="share__notes">
      ${people.length ? html`<li>${icon("people")}<span>${t("In this picture: {names}. Make sure they're happy to be posted.", { names: formatList(people) })}</span></li>` : ""}
      <li>${icon("sparkle")}<span>${t("It's made by AI. If the app has a label for that, switch it on.")}</span></li>
    </ul>`;
}

function makeFoot(share) {
  if (share.progress !== null) {
    return html`${button({ label: t("Cancel"), action: "share-cancel", kind: "ghost" })}
      <div class="share__progress" role="status"><span>${t("Making the video… {percent}%", { percent: share.progress })}</span>
        <span class="share__bar" aria-hidden="true"><span style="width:${share.progress}%"></span></span></div>`;
  }
  const file = made(share);
  if (isVideo(share) && !file) {
    const live = share.way === "live";
    return button({ label: t("Make the video"), action: "share-make", iconName: "video", big: true, block: true, disabled: !share.way || !share.preview,
      note: live ? t("It's recorded as it plays, so keep this page open") : t("It's made on this device, in a moment") });
  }
  const saving = isVideo(share) ? t("Save the video") : t("Save the picture");
  if (!canHandOver(share)) return button({ label: saving, action: "share-save", iconName: "download", big: true, block: true, disabled: !file });
  const main = HANDHELD ? "share" : "save"; // on a computer the networks take a saved file, on a phone their apps do
  return html`${button({ label: saving, action: "share-save", iconName: "download", kind: main === "save" ? "primary" : "ghost" })}
    ${button({ label: t("Share…"), action: "share-send", iconName: "share", kind: main === "share" ? "primary" : "ghost" })}`;
}

// ---------------------------------------------------------------- posting it
// Where a computer uploads to each network. On a phone people open the app itself.
const UPLOADS = [["Instagram", "https://www.instagram.com/"], ["TikTok", "https://www.tiktok.com/tiktokstudio/upload"], ["Facebook", "https://www.facebook.com/"]];

function postStep(share) {
  const text = postText(share);
  const held = heldToSave(share);
  const video = isVideo(share);
  const saved = held ? tm("Press and hold the picture, then tap <strong>Save to Photos</strong>. (Not Share: that only sends this page's address.)")
    : APPLE ? tm("Tap <strong>Download</strong>. Then tap the blue arrow by the address, <strong>Downloads</strong>, and the video. Its share button has your apps, and <strong>Save Video</strong>.")
      : ANDROID ? t("It's saved. Look in your photos or your downloads.") : t("It's saved. You'll find it in your downloads.");
  const phone = HANDHELD ? "" : phoneAddress(share.item);
  return html`<div class="share__grid">
      <div class="share__side">${preview(share, { hold: held })}
        ${phone ? html`<div class="share__phone">${qrImage(phone, 104)}<p><strong>${t("Rather post from your phone?")}</strong> ${sameWifiOnly() ? t("Scan this with a phone on the same Wi-Fi: it opens there, ready to share.") : t("Scan this with your phone: it opens there, ready to share.")}</p></div>` : ""}
      </div>
      <div class="share__options">
        <ol class="share__steps">
          <li><p>${saved}</p>${held ? "" : html`<button type="button" class="text-btn" data-action="share-save">${icon("download")} ${video ? t("Save the video again") : t("Save the picture again")}</button>`}</li>
          <li>${!HANDHELD ? html`<p>${t("Open the site you want to post on, and upload it there.")}</p>
              <p class="share__links">${UPLOADS.map(([name, url]) => html`<a class="btn btn--ghost" href="${url}" target="_blank" rel="noopener noreferrer">${name}</a>`)}</p>`
            : html`<p>${APPLE && video ? t("Pick the app you want to post in: Instagram, TikTok, Facebook or any other.") : t("Open the app you want to post in and pick it there: Instagram, TikTok, Facebook or any other.")}</p>`}</li>
          ${text ? html`<li><p>${t("Paste your text under it: it's copied.")}</p><blockquote class="share__text">${text}</blockquote>
            <button type="button" class="text-btn" data-action="share-copy">${icon("copy")} ${t("Copy the text again")}</button></li>` : ""}
        </ol>
      </div>
    </div>`;
}

// ----------------------------------------------------------------- actions
registerActions({
  "share-close": () => closeShare(),
  "share-set": (el) => {
    const { name, value } = el.dataset;
    const share = state.ui.share;
    if (!share) return;
    if (name === "shape") {
      storage.set("shareShapes", { ...(storage.get("shareShapes", null) || {}), [isVideo(share) ? "video" : "picture"]: value });
      change({ shape: value });
    } else if (name === "signed") {
      change({ signed: Boolean(value) });
    } else if (name === "as") {
      change({ as: value, shape: shapeFor(value) });
    }
  },
  "share-make": () => makeVideo(),
  "share-cancel": () => work?.making?.abort(),
  "share-save": () => save(),
  "share-send": () => handOver(),
  "share-back": () => update((s) => { if (s.ui.share) s.ui.share.step = "make"; }),
  "share-copy": async () => { if (await copyText(postText(state.ui.share))) toast(t("Text copied.")); },
});
