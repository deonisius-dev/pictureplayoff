// Sharing: a finished picture, a picture with its music (as a video) or a movie, posted in as few taps as the device
// allows. The sheet lies over the page and the picture viewer (main.js draws it last, on every page), and opens from the
// viewer's Share button and the ones under a round's winner and its video.
//
// What's shared is ready when the sheet opens. By default it has a border, so thin that the picture is as large as without
// it: the round's topic, and the game's address, so people who like the picture can find it. A video also ends with the
// game's name (lib/ending.js). Next to it, just as easy to pick, is the file as it was made. Whoever shares sees exactly
// what they post, nothing hidden is ever added to it, and each time the sheet opens the border is picked again. A video
// starts being made at once.
//
// Everything is made on this device (lib/card.js, lib/film.js), and the game sends nothing anywhere: it's a local app, and
// what people share is between them and the app they pick. There's a button for each network (lib/networks.js), and how it
// gets there depends on the device (docs/design/sharing.md):
// - On a phone or a tablet the picture has to be among its photos before an app can take it. The steps save it there, open
//   the app, and show where to tap in it (phoneSteps). Browsers open a device's own share sheet on secure pages only, and
//   phones on the Wi-Fi play over http. Where the game is on https, it's one tap: the share sheet, with every app on it.
// - A site on a computer takes a picture only as a file, so the file is saved, and the steps lead on from there: where it is
//   and what it's called, a button that opens the site, and what to click on it (siteSteps).
// The steps are for someone who has never done this: one thing at a time, in the words on the buttons there, and with a
// small drawing of each place to tap (lib/howto.js), because the page is covered by the time they need it.
//
// Only pictures whose round is over can be shared, and those of the Lounge: an item of the picture viewer with `share`
// ({ id, topic, won, people, page }) has the button, any other its plain download.
import { button, choiceSeg, crownMark, fold, iconButton, logoMark, notice, qrImage, sameWifiOnly, shareBase, sheetFrame, spinner } from "./components.js";
import { api } from "./lib/api.js";
import { cardLayout, drawCard, drawPicture, fontOf, SHAPES, SITE, sizeOf } from "./lib/card.js";
import { ENDING_SECONDS, endingOn } from "./lib/ending.js";
import { filmMovie, filmPicture, filmWay, loadSound } from "./lib/film.js";
import { addressBar, appRow, downloadMark, downloadQuestion, fileWindow, fullScreenVideo, holdMenu, PHONE_WORDS, spot, symbol } from "./lib/howto.js";
import { cls, html, raw } from "./lib/html.js";
import { formatList, lang, t, tc, tm } from "./lib/i18n.js";
import { icon } from "./lib/icons.js";
import { findFocus, listen, planMoves } from "./lib/moves.js";
import { networkOf, NETWORKS, weigh } from "./lib/networks.js";
import { copyText, prefersReducedMotion } from "./lib/util.js";
import { draft, registerActions, setDraft, state, toast, update } from "./state.js";

const STILL_SECONDS = 3; // a shared video holds the whole picture this long first (5 in the game): people scroll on
const TAIL_SECONDS = 0.8; // and ends this long after its music has rung out, not after the file's silence.
const TAIL_BEFORE_ENDING = 0.2; // Its ending comes sooner after it
const TYPING_MS = 350; // the card is drawn anew this long after the last letter,
const TYPING_VIDEO_MS = 1200; // and a video is made anew this long after it
const LOUNGE = "/gallery/lounge"; // the page of the pictures nobody set a topic for
// The game's site, as the text under a post names it. Just the name: mail programs rewrite a whole address into a long one of
// their own ("safelinks.protection…") that nobody recognizes.
const ADDRESS = SITE.toLowerCase();

const agent = navigator.userAgent;
const APPLE = /iP(hone|ad|od)/.test(agent) || (/Macintosh/.test(agent) && navigator.maxTouchPoints > 1); // an iPad says it's a Mac
const ANDROID = /Android/.test(agent);
const HANDHELD = APPLE || ANDROID;
const IPAD = APPLE && !/iP(hone|od)/.test(agent); // Safari and its videos have their buttons at the top there
const SAFARI = /Safari/.test(agent) && !/Chrom|CriOS|Edg|FxiOS|OPR|OPT|DuckDuckGo|GSA|Android/.test(agent);
const PASTE = /Mac/.test(agent) ? "⌘\u00a0+\u00a0V" : "Ctrl\u00a0+\u00a0V"; // the same in every language, and never split over two lines

// What the open sheet works with that isn't for the page's state: the pictures loaded, the cards and videos made (by
// what they show), the video being made, and the site's page a file was handed to.
let work = null;

// -------------------------------------------------------------------- what
// What's shared: "picture", "film" (a picture with its music, as a video) or "movie" (a winner video).
const isVideo = (share) => share.as !== "picture";
// Whether it has the border: when that's picked, unless it's a movie in a browser that can't make one with it.
const bordered = (share) => share.signed && !(share.as === "movie" && share.way === "");
// Without the border it's the picture or the movie in its own shape: the very file, however it was made.
const shapeOf = (share) => (bordered(share) ? share.shape : "own");
const isOriginal = (share) => !bordered(share) && share.as !== "film";
const titleOf = () => draft("shareTitle").trim().replace(/\s+/g, " ");
// What a card shows, as the key it's remembered by.
const keyOf = (share) => JSON.stringify([share.as, shapeOf(share), bordered(share), bordered(share) ? titleOf() : "", lang()]);
const made = (share) => work?.files.get(keyOf(share)) || null;
const failed = (share) => Boolean(work?.failed.has(keyOf(share)));
const underway = (share) => isVideo(share) && !made(share) && !failed(share) && !share.needsTap; // a video on its way, or about to be

// The text to post, in the poster's own voice: until they change it, it follows the topic and the choice. Where only so
// much fits (`room`, as lib/networks.js weighs it), it leaves out how the game goes, and then the topic.
function postText(share, room = Infinity) {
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
  const ours = topic ? t("Our topic: “{topic}”.", { topic }) : "";
  const from = t("Made in PicturePlayoff, a free party game: {site}", { site: ADDRESS });
  const text = (...lines) => [lines.filter(Boolean).join("\n"), from].filter(Boolean).join("\n\n");
  return [text(ours, story), text(ours), from].find((one) => weigh(one) <= room) || from;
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
  work = { files: new Map(), failed: new Set(), urls: [], turn: 0, making: null, art: null };
  const as = item.videoUrl ? "movie" : "picture"; // a picture is ready at once, a video with its music a tap away
  setDraft("shareTitle", item.share.topic || "");
  delete state.ui.drafts.shareText;
  update((s) => {
    s.ui.share = { item, as, shape: "own", signed: true, step: "share", way: undefined, preview: "", progress: null, problem: "", next: null, site: "", opened: "", asked: false };
    s.ui.menuOpen = false;
  });
  if (item.videoUrl || item.musicUrl) lookForWay();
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

async function lookForWay() {
  const mine = work;
  const way = await filmWay();
  if (work !== mine) return;
  const lost = !way && state.ui.share.as === "film"; // a browser that can't make videos: the picture instead
  update((s) => {
    s.ui.share.way = way;
    if (lost) Object.assign(s.ui.share, { as: "picture", problem: t("This browser can't add the music. You can share the picture, or open this page in Chrome, Edge or Safari.") });
  });
  if (lost || isVideo(state.ui.share)) redraw({ keepProblem: true });
}

function change(values) {
  if (!state.ui.share) return;
  stopMaking(); // what's picked now is something else
  update((s) => Object.assign(s.ui.share, values, { problem: "", kept: false, needsTap: false, next: null, asked: false }));
  redraw();
}

// ----------------------------------------------------------------- drawing
let typing = 0;
document.addEventListener("input", (event) => {
  if (event.target.dataset?.bind !== "shareTitle" || !state.ui.share) return;
  clearTimeout(typing);
  typing = setTimeout(() => change({}), isVideo(state.ui.share) ? TYPING_VIDEO_MS : TYPING_MS);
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

// The logo, and its crown alone, as pictures a canvas can draw.
const drawn = new Map();
async function asPicture(name, mark) {
  if (!drawn.has(name)) {
    const image = new Image();
    image.src = `data:image/svg+xml,${encodeURIComponent(String(mark()).replace("<svg", '<svg xmlns="http://www.w3.org/2000/svg"'))}`;
    drawn.set(name, image);
  }
  await drawn.get(name).decode();
  return drawn.get(name);
}

// The page's own fonts, with the letters these words need (each alphabet is a file of its own).
async function fonts(words) {
  const css = getComputedStyle(document.documentElement);
  const stacks = { display: css.getPropertyValue("--font-display"), text: css.getPropertyValue("--font-text") };
  await Promise.all(["display", "text"].map((font) => document.fonts.load(fontOf(40, font, stacks), words))).catch(() => {});
  return stacks;
}

// The card for what's picked: { canvas, context, layout, image, ending }, with the picture on it. `ending`: what a video with
// the border ends with.
async function drawShare(share) {
  const [{ image, ratio, width }, logo, crown] = await Promise.all([art(share.item), asPicture("logo", () => logoMark(360)), asPicture("crown", () => crownMark(640))]);
  const words = { topic: t("Topic").toLocaleUpperCase(lang()), made: t("Made in the party game") };
  const signed = bordered(share);
  const title = signed ? titleOf().toLocaleUpperCase(lang()) : "";
  const stacks = await fonts(`${title} ${words.topic} ${words.made} ${SITE} ${ADDRESS}`);
  const probe = document.createElement("canvas").getContext("2d");
  const layout = cardLayout({
    shape: shapeOf(share), ratio, source: width, title, signed, video: isVideo(share),
    measure: (text, size, font) => {
      probe.font = fontOf(size, font, stacks);
      return probe.measureText(text).width;
    },
  });
  const canvas = document.createElement("canvas");
  Object.assign(canvas, { width: layout.width, height: layout.height });
  const context = canvas.getContext("2d");
  drawCard(context, layout, { picture: image, logo, words, stacks });
  drawPicture(context, layout.frame, image);
  const ending = signed && isVideo(share)
    ? { seconds: ENDING_SECONDS, begin: () => endingOn(canvas, context, layout, { crown, words, stacks, still: prefersReducedMotion() }) } : null;
  return { canvas, context, layout, image, ending };
}

// The preview for what's picked now, and the file behind it. For a picture, the preview is the very file that's shared; a
// video's stands for it until it's made, which starts here.
async function redraw({ keepProblem = false } = {}) {
  if (!state.ui.share || !work) return;
  const share = { ...state.ui.share }; // as it is now: it may change while this waits
  const mine = work;
  mine.turn += 1;
  const { turn } = mine;
  const stale = () => work !== mine || mine.turn !== turn; // closed, or something else was picked meanwhile
  const key = keyOf(share);
  try {
    let still = mine.files.get(`still ${key}`);
    if (!still) {
      if (isOriginal(share) && share.as === "picture") {
        const { blob, ratio } = await art(share.item);
        still = { url: share.item.imageUrl || share.item.displayUrl, blob, ratio };
      } else {
        const { canvas } = await drawShare(share);
        if (stale()) return;
        still = { ...await jpeg(canvas), ratio: canvas.width / canvas.height };
      }
      if (stale()) return;
      still.url ||= urlOf(still.blob);
      mine.files.set(`still ${key}`, still);
    }
    if (share.as === "picture") {
      // WebP is what some networks don't take (a custom AI may paint in it).
      if (still.blob.type === "image/webp") Object.assign(still, await jpeg(await onCanvas((await art(share.item)).image)));
      if (canCopyPictures() && !still.png) {
        still.png = asPng(still.blob); // made ahead, so that one click copies it
        still.png.catch(() => {}); // copying says so then
      }
      mine.files.set(key, still);
    } else if (isOriginal(share) && !mine.files.has(key)) {
      const response = await fetch(share.item.videoUrl);
      if (!response.ok) throw new Error(t("The movie didn't load."));
      mine.files.set(key, { url: share.item.videoUrl, blob: await response.blob() });
    }
    if (stale()) return;
    update((s) => { Object.assign(s.ui.share, { preview: still.url, ratio: still.ratio }); if (!keepProblem) s.ui.share.problem = ""; });
    if (isVideo(share) && !mine.files.has(key) && !mine.failed.has(key)) makeVideo();
    else goOn();
  } catch (error) {
    if (stale()) return;
    mine.failed.add(key);
    update((s) => { s.ui.share.problem = error.message || t("Something went wrong."); });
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
function stopMaking() {
  if (!work?.making) return;
  work.making.abort();
  work.making = null;
  work.stage = null;
  update((s) => { if (s.ui.share) s.ui.share.progress = null; });
}

// A video that's recorded as it plays has sound, which a browser starts only after a tap: a page that a QR code has just
// opened has had none, and an iPhone wants it right before. It waits for whichever button is tapped first (onceReady).
const wantsTap = (way) => way === "live" && (APPLE || SAFARI || navigator.userActivation?.hasBeenActive === false);

async function makeVideo({ tapped = false } = {}) {
  const share = { ...state.ui.share };
  if (!work || !share.way || !isVideo(share) || made(share)) return;
  const needsTap = !tapped && wantsTap(share.way);
  update((s) => { s.ui.share.needsTap = needsTap; });
  if (needsTap) return;
  stopMaking();
  const mine = work;
  const key = keyOf(share);
  const controller = new AbortController();
  mine.making = controller;
  mine.failed.delete(key);
  const { signal } = controller;
  const current = () => work === mine && mine.making === controller;
  update((s) => { Object.assign(s.ui.share, { progress: 0, problem: "" }); });
  let screen = null;
  navigator.wakeLock?.request("screen").then((lock) => { screen = lock; }, () => {}); // only on secure pages
  const onProgress = (done) => {
    const percent = Math.min(99, Math.floor(done * 100));
    if (current() && state.ui.share.progress !== percent) update((s) => { s.ui.share.progress = percent; });
  };
  const onStream = (stream) => { if (current()) mine.stage = { stream }; };
  let problem = "";
  try {
    const { canvas, context, layout, image, ending } = await drawShare(share);
    if (!current()) return;
    mine.stage = { canvas };
    update();
    const options = { canvas, way: share.way, ending, onProgress, onStream, signal };
    const blob = share.as === "movie"
      ? await filmMovie({ ...options, url: share.item.videoUrl, paint: (frame) => drawPicture(context, layout.frame, frame) })
      : await filmPicture({ ...options, ...await moves(share.item, image, signal, ending ? TAIL_BEFORE_ENDING : TAIL_SECONDS, (view) => drawPicture(context, layout.frame, image, view)) });
    if (current()) mine.files.set(key, { blob, url: urlOf(blob) });
  } catch (error) {
    if (!current() || error?.name === "AbortError") return;
    console.warn("The video couldn't be made:", error);
    mine.failed.add(key);
    problem = error?.name === "NotReadableError" ? t("The video stopped because this page wasn't on screen. Keep it open until the video is done.")
      : t("Your video didn't work on this device. Try again, or share the picture.");
  } finally {
    screen?.release().catch(() => {});
    if (current()) {
      mine.making = null;
      mine.stage = null;
      update((s) => Object.assign(s.ui.share, { progress: null, problem }));
      goOn();
    }
  }
}

// What someone asked for while the file was still getting ready goes on by itself once it is. The apps on this device are
// the exception: a browser opens its share sheet only right after a tap.
function onceReady(next, act) {
  const { share } = state.ui;
  if (!share || failed(share)) return undefined; // the notice above says why
  if (made(share)) return act();
  update((s) => { s.ui.share.next = next; });
  return share.needsTap ? makeVideo({ tapped: true }) : undefined;
}

function goOn() {
  const { next } = state.ui.share;
  if (!next || next === "send" || !made(state.ui.share)) return; // its button says that one more tap does it
  update((s) => { s.ui.share.next = null; });
  if (next === "save") save();
  else postOn(next === "other" ? "" : next);
}

// How the picture moves with its music, as it does in the picture viewer (motion.js), only sooner. `tail`: how long it stays
// once the music has rung out.
async function moves(item, image, signal, tail, draw) {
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
  const still = prefersReducedMotion(); // someone who wants less motion posts less of it
  return { sound, seconds: Math.min(sound.duration, heard.end + tail), draw: (seconds) => draw(still ? null : plan.at(seconds)) };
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

// ----------------------------------------------------------------- the file
function fileName(share, type) {
  const plain = titleOf().replace(/[\\/:*?"<>|\u0000-\u001f]+/g, " ").replace(/\s+/g, " ").trim(); // what no system takes
  const title = [...plain].slice(0, 60).join("").replace(/[. ]+$/, "");
  const ending = { "image/png": "png", "image/jpeg": "jpg", "video/mp4": "mp4" }[type] || (isVideo(share) ? "mp4" : "jpg");
  const name = bordered(share) ? [title, "PicturePlayoff"].filter(Boolean).join(" - ") : title || (isVideo(share) ? t("Movie") : t("Picture"));
  return `${name}.${ending}`;
}

const typeOf = (share, blob) => blob?.type || (isVideo(share) ? "video/mp4" : "image/jpeg");

function fileOf(share) {
  const { blob } = made(share) || {};
  return blob ? new File([blob], fileName(share, typeOf(share, blob)), { type: typeOf(share, blob) }) : null;
}

function download(share, name = "") {
  const file = made(share);
  const link = document.createElement("a");
  link.href = file.url;
  link.download = name || fileName(share, typeOf(share, file.blob));
  document.body.append(link);
  link.click();
  link.remove();
}

// ------------------------------------------------------- a phone or a tablet
// Whether the browser hands the file to the apps on this device: its share sheet, or a computer's own share menu.
const canHandOver = (share) => {
  if (!navigator.canShare) return false;
  const file = fileOf(share);
  return !file || navigator.canShare({ files: [file] });
};

// Nothing here may wait before the share sheet opens: a browser allows it only in the tap itself.
async function send() {
  const share = state.ui.share;
  const file = share && fileOf(share);
  if (!file) return;
  if (!canHandOver(share)) return save();
  const text = postText(share);
  if (text) copyText(text); // most apps leave it out: it's there to paste
  // On an iPhone it's the picture alone. With a text beside it, the apps that only take pictures aren't offered, and
  // others post the text instead of the picture; the empty title is what gets Instagram to offer Stories.
  const data = { files: [file], title: "", ...(text && !APPLE ? { text } : {}) };
  try {
    await navigator.share(navigator.canShare(data) ? data : { files: [file] });
    closeShare();
    toast(text ? t("If the app left your text out, paste it: it's copied.") : t("Shared."));
  } catch (error) {
    if (error?.name !== "AbortError") save(); // the apps can't take it: saved, it can still be picked there
  }
}

// An iPhone or an iPad keeps a picture from an http page only by its press-and-hold menu.
const heldToSave = (share) => APPLE && share.as === "picture";
// A video there is a download, and Safari asks first. So it waits for a tap on its own step: people have read what's coming.
const asksFirst = (share) => APPLE && isVideo(share);

function save() {
  const share = state.ui.share;
  if (!share || !made(share)) return;
  if (HANDHELD) return postOn("");
  keep();
  update((s) => { s.ui.share.kept = true; });
  requestAnimationFrame(() => document.querySelector(".share__kept")?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
}

// The step of its own (downloadSteps): what follows it is checked off from here.
function saveVideo() {
  const { share } = state.ui;
  if (!made(share)) return;
  download(share);
  update((s) => { s.ui.share.asked = true; });
  requestAnimationFrame(() => document.querySelector(".share .sheet__body")?.scrollTo(0, 0));
}

// --------------------------------------------------------------- a computer
// The files saved while this page is open, by what they show: { name, real }, the name each was given here and, once the
// folder has been looked into, the one it has there (a browser adds a number to a name that's taken). One that's there
// already isn't saved again for the next network, and two different ones never have the same name.
const kept = new Map();
const keptKey = (share) => `${share.item.share.id} ${keyOf(share)}`;
const stemOf = (name) => name.replace(/\.\w+$/, "");

function keptName(share) {
  const { name = "", real = "" } = kept.get(keptKey(share)) || {};
  return stemOf(real || name);
}

function keep({ again = false } = {}) {
  const { share } = state.ui;
  const before = kept.get(keptKey(share));
  if (before && !again) return;
  let name = before?.name;
  if (!name) {
    name = fileName(share, typeOf(share, made(share).blob));
    const stem = stemOf(name);
    const taken = new Set([...kept.values()].map((one) => stemOf(one.name)));
    for (let number = 2; taken.has(stemOf(name)); number += 1) name = name.replace(/^.*(?=\.\w+$)/, () => `${stem} ${number}`);
  }
  update(() => { kept.set(keptKey(share), { name, real: "" }); });
  download(share, name);
}

// On the computer running the game, which can open its own folder: with the file marked in it.
async function showSaved() {
  const one = kept.get(keptKey(state.ui.share));
  try {
    const { name } = await api.post("/api/share/show", { name: one.name });
    update(() => { one.real = name; });
    toast(name ? t("The folder is open, with your file marked in it.") : t("Your Downloads folder is open. Look for the newest file."));
  } catch (error) {
    toast(error.message, "error");
  }
}

// One network, step by step (siteSteps, phoneSteps); "" is any other app on a phone. Where it can be, the file is saved
// before anybody reads the first step.
function postOn(id) {
  const { share } = state.ui;
  if (!heldToSave(share) && !asksFirst(share)) keep();
  update((s) => Object.assign(s.ui.share, { step: "post", site: id, opened: "" }));
  arrive(HANDHELD ? ".btn--primary" : "[data-action=share-site]");
}

// Another step of the sheet starts at its top, with the keyboard on the button that comes next.
const arrive = (next) => requestAnimationFrame(() => {
  document.querySelector(".share .sheet__body")?.scrollTo(0, 0);
  document.querySelector(`.share ${next}`)?.focus({ preventScroll: true });
});

const appOf = (share) => networkOf(share.site).app({ ios: APPLE, ipad: IPAD, video: isVideo(share) }); // on this phone or tablet
const startOf = (share) => {
  const network = networkOf(share.site);
  const text = postText(share, network.room);
  const post = { text, site: text.includes(ADDRESS) ? ADDRESS : "", topic: titleOf(), video: isVideo(share) };
  return ((HANDHELD && appOf(share).start) || network.start)(post);
};

function openSite() {
  const { share } = state.ui;
  const beside = roomBeside();
  const page = window.open(startOf(share).url, "_blank", beside); // with its address: Safari gave one set afterwards to the game's own tab
  if (page) page.opener = null; // the site can't reach back into the game
  update((s) => { s.ui.share.opened = !page ? "blocked" : beside ? "beside" : "tab"; });
}

// Where a network's site goes: a window that ends where the steps begin, where the screen has room for both, so that they
// stay in sight; otherwise "", a new tab.
const SITE_WIDTH = [500, 900]; // at least, and at most
function roomBeside() {
  const { availLeft = 0, availTop = 0, availHeight } = window.screen;
  const options = document.querySelector(".share__options")?.getBoundingClientRect().left || 0;
  const edge = Math.round(window.screenX + (window.outerWidth - window.innerWidth) / 2 + options - 14);
  const width = Math.min(SITE_WIDTH[1], edge - availLeft);
  return width >= SITE_WIDTH[0] ? `popup,width=${width},height=${availHeight - 60},left=${edge - width},top=${availTop + 10}` : "";
}

// A browser copies pictures as PNG only, and on secure pages only: this computer itself, or https.
const canCopyPictures = () => !HANDHELD && typeof ClipboardItem === "function" && Boolean(navigator.clipboard?.write);

async function asPng(blob) {
  if (blob.type === "image/png") return blob;
  const canvas = await onCanvas(await createImageBitmap(blob));
  return new Promise((resolve, reject) => { canvas.toBlob((png) => (png ? resolve(png) : reject(new Error("No PNG."))), "image/png"); });
}

async function copyPicture(file) {
  try {
    await navigator.clipboard.write([new ClipboardItem({ "image/png": file.png })]);
    return true;
  } catch (error) {
    console.warn("The picture couldn't be copied:", error);
    return false;
  }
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
  const steps = share.step === "post";
  const title = !steps ? (share.as === "movie" ? t("Share this movie") : t("Share this picture"))
    : share.site ? t("Share on {site}", { site: networkOf(share.site).name }) : t("Save it, then share it");
  // A phone's steps need its whole screen: the way back is beside the title there, as in its apps, and the last buttons
  // come after the last step.
  return sheetFrame({
    key: "share", className: "share", wide: true, label: title,
    title: steps && HANDHELD ? html`<span class="share__title">${iconButton("back", "share-back", t("Back"))}<span>${title}</span></span>` : title,
    body: !steps ? shareStep(share) : HANDHELD ? phoneSteps(share) : siteSteps(share),
    foot: steps ? (HANDHELD ? "" : lastButtons(share)) : HANDHELD && canHandOver(share) ? phoneFoot(share) : "",
  });
}

// Keys of their own: made over from the big yellow button that was there, they'd fade from yellow. Until the site or the app
// is open, its button is the main one.
const lastButtons = (share) => html`${button({ label: t("Share it somewhere else"), action: "share-back", kind: "ghost", iconName: "back", data: { key: "share-back" } })}
    ${button({ label: t("Done"), action: "share-close", kind: share.opened ? "primary" : "ghost", data: { key: "share-done" } })}`;

function preview(share, { hold = false } = {}) {
  const making = share.progress !== null;
  const file = isVideo(share) && !making ? made(share) : null;
  const what = making ? html`<div class="share__stage" data-share-stage data-morph-skip="${keyOf(share)}"></div>`
    : file ? html`<video class="share__media" src="${file.url}" poster="${share.preview}" controls playsinline preload="metadata" data-morph-skip="${file.url}" data-key="sv-${file.url}"></video>`
      : share.preview ? html`<img class="share__media" src="${share.preview}" alt="${t("How it will look")}" data-key="sp">` : spinner(t("Loading pictures"));
  return html`<div class="${cls("share__preview", `is-${shapeOf(share)}`, hold && "is-held")}" style="--card:${share.ratio || 1.25}" data-key="share-preview">${what}</div>`;
}

function shareStep(share) {
  const { item } = share;
  const plainOnly = item.videoUrl && share.way === ""; // a movie, in a browser that can't put a border on one
  const around = plainOnly ? "" : border(share); // on a phone, after the apps: they're what people came for
  return html`<div class="share__grid">
      <div class="share__side">${preview(share)}${phonePanel(item)}</div>
      <div class="share__options">
        ${share.problem ? notice("warn", share.problem, failed(share) ? button({ label: t("Try again"), action: "share-make", kind: "ghost", iconName: "refresh" }) : "") : ""}
        ${plainOnly ? notice("info", t("This browser can't add the border to a movie. You can share it as it is, or open this page in Chrome, Edge or Safari.")) : ""}
        ${item.musicUrl && !item.videoUrl && share.way !== "" ? choiceSeg({ name: "as", label: t("What to share"), value: share.as, action: "share-set",
          options: [["picture", t("Picture")], ["film", t("Video with music")]] }) : ""}
        ${HANDHELD ? "" : around}
        ${HANDHELD && canHandOver(share) ? "" : networks(share)}
        ${HANDHELD ? around : ""}
        ${notes(share)}
        ${details(share)}
      </div>
    </div>`;
}

// A phone has the apps, and hands them the picture by itself: the easiest way, for whoever has one at hand.
function phonePanel(item) {
  const address = HANDHELD ? "" : phoneAddress(item);
  if (!address) return "";
  return html`<div class="share__phone">${qrImage(address, 116)}<p><strong>${t("Rather use your phone?")}</strong>
      ${t("Point its camera at this square, and tap what comes up. Your picture opens there, for any of your apps.")}
      ${sameWifiOnly() ? t("The phone has to be on the same Wi-Fi.") : ""}</p></div>`;
}

// With the border or without: the one choice everybody sees.
function border(share) {
  const plain = { picture: t("Just the picture"), film: t("Just the video"), movie: t("Just the movie") }[share.as];
  return html`<div class="share__border">
      ${choiceSeg({ name: "signed", label: t("What goes around it"), value: share.signed ? "yes" : "no", action: "share-set", options: [["yes", t("PicturePlayoff border")], ["no", plain]] })}
      <p class="share__hint">${!share.signed ? (share.as === "film" ? t("The picture and its music, with nothing added.") : t("Exactly as it was made, with nothing added."))
        : html`${titleOf() ? t("A thin border with the topic and {site}, so people can find this free game.", { site: SITE })
          : t("A thin border with {site}, so people can find this free game.", { site: SITE })} ${isVideo(share) ? t("The video also ends with the game's name.") : ""} ${t("Thank you!")}`}</p>
    </div>`;
}

const progress = (share) => html`<div class="share__progress" role="status"><span>${t("Getting your video ready… {percent}%", { percent: share.progress || 0 })}</span>
    <span class="share__bar" aria-hidden="true"><span style="width:${share.progress || 0}%"></span></span>
    ${networkOf(share.next) ? html`<small>${t("Then it goes on to {site} by itself.", { site: networkOf(share.next).name })}</small>` : ""}
    ${share.way === "live" ? html`<small>${t("It plays once while it's saved. Keep this page open.")}</small>` : ""}</div>`;

// A phone whose browser can open its share sheet: one button for every app it has, and words to keep the file instead.
function phoneFoot(share) {
  if (underway(share)) return progress(share);
  const ready = Boolean(made(share)) || Boolean(share.needsTap); // a tap gets it ready, and the next one shares it
  return html`<div class="share__phone-foot">
      <button type="button" class="btn btn--primary btn--big btn--block btn--noted" data-action="share-send" ${ready ? "" : raw("disabled")}>
        <span class="btn__stack"><span class="share__go">${icon("share")} ${t("Share")}</span><small class="btn__note">${share.next === "send" && made(share) ? t("Your video is ready. Tap once more.") : t("Facebook, WhatsApp, Instagram…")}</small></span></button>
      <button type="button" class="text-btn" data-action="share-save" ${ready ? "" : raw("disabled")}>${icon("download")} ${t("Save it on this phone instead")}</button></div>`;
}

// A button for each network, as a phone's share sheet shows its apps, and what else this device can do with the file.
function networks(share) {
  const ready = Boolean(made(share));
  const lost = failed(share);
  const mail = !HANDHELD && canHandOver(share); // the computer's own share menu: its email, its messages…
  return html`<section class="share__post">
      <h3 class="share__label">${t("Where do you want to share it?")}</h3>
      <div class="share__nets">${NETWORKS.map(({ id, name, tile, ink, mark }) => html`<button type="button" class="${cls("share__net", lost && "is-off", share.next === id && "is-on")}"
          data-key="net-${id}" data-action="share-post" data-id="${id}" ${lost ? raw('aria-disabled="true"') : ""} title="${t("Share on {site}", { site: name })}">
          <span class="share__tile" style="--tile:${tile};--ink:${ink}" aria-hidden="true"><svg viewBox="0 0 24 24"><path fill="currentColor" d="${mark}"/></svg></span><span>${name}</span></button>`)}
      </div>
      ${underway(share) ? progress(share)
        : html`<p class="share__hint">${t("Pick one, and you'll see what to do, step by step.")}</p>`}
      <div class="share__more">
        ${mail ? button({ label: t("Email or message"), action: "share-send", kind: "ghost", iconName: "mail", disabled: !ready }) : ""}
        ${HANDHELD ? button({ label: t("Another app, or just save it"), action: "share-post", kind: "ghost", iconName: "download", disabled: lost, data: { id: "other" } })
          : button({ label: t("Save"), action: "share-save", kind: "ghost", iconName: "download", disabled: lost })}
        ${canCopyPictures() && !isVideo(share) ? button({ label: t("Copy"), action: "share-copy-picture", kind: "ghost", iconName: "copy", disabled: !ready, title: t("Copy the picture") }) : ""}
      </div>
      ${share.kept && ready ? html`<div class="share__kept" role="status">${icon("check")}<div>${whereItIs(share)}</div></div>` : ""}
    </section>`;
}

// Where the file is on this computer, and what it's called. Only the computer running the game can open its folder from here.
function whereItIs(share) {
  return html`<p class="share__step-title">${isVideo(share) ? t("Your video is saved on this computer.") : t("Your picture is saved on this computer.")}</p>
    <p>${tm("It's in the <strong>Downloads</strong> folder. Its name is <strong>{name}</strong>.", { name: keptName(share) })}</p>
    ${state.boot?.isLocal ? "" : html`<p class="share__hint">${tm("You can also find it at the top right of this window, behind the arrow {symbol}.", { symbol: symbol("download") })}</p>`}
    ${SAFARI ? html`<p class="share__hint">${t("If Safari asks about downloads, choose Allow.")}</p>` : ""}
    <div class="share__where">${state.boot?.isLocal ? button({ label: t("Show me"), action: "share-show", kind: "ghost", iconName: "folder" }) : ""}
      <button type="button" class="text-btn" data-action="share-save-again">${t("Not there? Save it again")}</button></div>`;
}

// One network on a computer, one step at a time. The site opens beside the steps, where there's room, so they stay in sight.
function siteSteps(share) {
  const network = networkOf(share.site);
  const { name: site } = network;
  const { url, text: hasText } = startOf(share);
  const text = postText(share);
  const { opened } = share;
  const open = opened === "beside" || opened === "tab";
  return html`<div class="share__grid share__grid--steps">
      <div class="share__side">${preview(share)}${phonePanel(share.item)}</div>
      <div class="share__options">
        <ol class="share__steps share__steps--big">
          <li class="is-done">${whereItIs(share)}</li>
          <li class="${open ? "is-done" : ""}">
            ${button({ label: open ? t("Open {site} again", { site }) : t("Open {site}", { site }), action: "share-site", kind: open ? "ghost" : "primary", big: !open })}
            ${opened === "blocked" ? html`<p>${t("Your browser kept {site} from opening.", { site })} <a class="text-btn" href="${url}" target="_blank" rel="noopener noreferrer">${icon("link")} ${t("Open {site}", { site })}</a></p>`
              : html`<p class="share__hint">${open ? (opened === "beside" ? t("It's open beside these steps.") : t("It's open in another tab. Come back to this one for the next steps."))
                : roomBeside() ? t("It opens beside these steps.") : t("It opens in another tab. Come back to this one for the next steps.")}</p>`}
          </li>
          <li class="has-spot">${spot({ device: "window", ...network.page })}<p>${network.there(tm, { video: isVideo(share), symbol: symbol(network.page.name, network.page.look) })}</p></li>
          <li><p>${tm("A window with your files opens. Click <strong>Downloads</strong> on its left side, then double-click <strong>{name}</strong>.", { name: keptName(share) })}</p>
            ${fileWindow({ preview: share.preview, name: keptName(share) })}
            ${network.after ? html`<p class="share__hint">${network.after(tm)}</p>` : ""}</li>
        </ol>
        ${finish(network)}
        ${text && !hasText ? textFold(text) : ""}
      </div>
    </div>`;
}

// What few people change, folded away at the end: the shape, and the words.
function details(share) {
  const shape = bordered(share);
  const names = { own: tc("share", "Normal"), tall: tc("share", "Story") };
  return fold({
    key: "share-details", className: "share__details", label: shape ? t("Shape and text") : t("Text for your post"), value: shape ? names[share.shape] : "",
    body: html`${shape ? shapes(share, names) : ""}
      ${shape ? html`<label class="field"><span class="field__label">${t("Words on the border")}</span>
        <input class="input" maxlength="${state.boot?.limits?.maxTopic || 120}" value="${draft("shareTitle")}" data-bind="shareTitle" placeholder="${t("None")}" autocomplete="off" enterkeyhint="done"></label>` : ""}
      <label class="field"><span class="field__label">${t("Text under your post")}</span>
        <textarea class="textarea" rows="4" data-bind="shareText" data-autosize="260">${postText(share)}</textarea></label>`,
  });
}

function shapes(share, names) {
  const hints = {
    own: t("Its own shape, so it's large everywhere you post it."),
    tall: t("Fills a phone's screen: TikTok, Reels and Stories."),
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

// What to think of before it goes online: the real people in it, and the networks' label for AI pictures.
function notes(share) {
  const people = share.item.share.people || [];
  return html`<ul class="share__notes">
      ${people.length ? html`<li>${icon("people")}<span>${isVideo(share)
        ? t("In this video: {names}. Make sure they're happy to be posted.", { names: formatList(people) })
        : t("In this picture: {names}. Make sure they're happy to be posted.", { names: formatList(people) })}</span></li>` : ""}
      <li>${icon("sparkle")}<span>${t("It was made with AI. If the site asks about that, say yes.")}</span></li>
    </ul>`;
}

// A phone or a tablet, one step at a time: the file among its photos, the app open, and where to tap in it. How it gets among
// the photos is different for each kind of file on an iPhone or an iPad (for a video, no app can reach Safari's downloads);
// on Android it's there already.
function phoneSteps(share) {
  const network = networkOf(share.site); // none: any other app
  const text = postText(share);
  const chain = asksFirst(share) ? downloadSteps(share, network) : [heldToSave(share) ? holdStep() : savedAlready(share), ...appSteps(share, network)];
  const typed = network && !asksFirst(share) && startOf(share).text; // the text is in the app already
  return html`<div class="${cls("share__grid share__grid--saved", asksFirst(share) && share.asked && "is-under-way")}">
      <div class="share__side">${preview(share, { hold: heldToSave(share) })}</div>
      <div class="share__options">
        <ol class="share__steps share__steps--big">${chain}</ol>
        ${asksFirst(share) && SAFARI ? html`<p class="share__hint">${t("Got lost? The button at the top left always brings you back here.")}</p>` : ""}
        ${network ? finish(network, asksFirst(share) ? null : appOf(share).end) : ""}
        ${text && !typed ? textFold(text) : ""}
        <div class="share__last">${lastButtons(share)}</div>
      </div>
    </div>`;
}

const finish = (network, end = null) => html`<p class="share__finish">${icon("check")}<span>${end ? end(tm)
  : network.chat ? t("That's it! Look it over, then send it there.") : t("That's it! Look it over, then post it there.")}</span></p>`;
const named = (words) => html`<strong>${words}</strong>`;

const holdStep = () => html`<li><p>${tm("Press and hold the picture you see here until a menu comes up. Then tap {button}.", { button: named(PHONE_WORDS.savePicture()) })}</p>
    ${holdMenu()}
    <p class="share__hint">${tm("Not <strong>Share</strong>: that only sends the address of this page.")}</p></li>`;

const savedAlready = (share) => html`<li class="is-done"><p class="share__step-title">${isVideo(share) ? t("Your video is saved.") : t("Your picture is saved.")}</p>
    <p>${t("It's among your photos, or in Downloads.")}</p>
    <button type="button" class="text-btn" data-action="share-save-again">${t("Not there? Save it again")}</button></li>`;

// From Safari's downloads the phone hands a video to an app by itself. That's shorter than saving it first, which is for
// an app that isn't on offer there. All of it covers this page, so the steps are kept short enough to be read at one go.
function downloadSteps(share, network) {
  const look = { preview: share.preview, ipad: IPAD };
  const arrowMark = downloadMark(look);
  const sharing = symbol("iphone-share", {}, t("Share"));
  const ask = share.asked ? html`<li class="is-done"><p class="share__step-title">${t("Your video is saved.")}</p>
      <button type="button" class="text-btn" data-action="share-download">${t("Not there? Save it again")}</button>
      <p class="share__hint">${t("Read the next steps first: they cover this page.")}</p></li>`
    : html`<li>${button({ label: t("Save the video"), action: "share-download", big: true, iconName: "download" })}
      <p>${tm("You're asked if you want to download it. Tap {button}.", { button: named(PHONE_WORDS.download()) })}</p>${downloadQuestion()}</li>`;
  const pick = html`<li><p>${network ? tm("Now your apps come up. Tap {site}.", { site: named(network.name) }) : t("Now your apps come up. Tap the one you want.")}</p>${appRow(network)}
      ${fold({ key: "share-not-there", className: "share__details", label: network ? t("{site} isn't there?", { site: network.name }) : t("Your app isn't there?"),
        body: html`<ol class="share__steps share__steps--big"><li><p>${tm("Tap {button} instead. Now it's with your photos, where every app finds it.", { button: named(PHONE_WORDS.saveVideo()) })}</p></li>${appSteps(share, network)}</ol>` })}</li>`;
  if (!SAFARI) return [ask, html`<li><p>${t("Once it's downloaded, your browser offers to open it in another app. Tap that.")}</p></li>`, pick];
  return [ask,
    html`<li><p>${IPAD ? tm("Your video is behind this new button at the top right: {symbol}. Tap it, then your video.", { symbol: arrowMark })
      : tm("Your video is behind the small blue dot {symbol} beside the address. Tap it, then {button}, then your video.", { symbol: arrowMark, button: named(PHONE_WORDS.downloads()) })}</p>
      ${addressBar(look)}</li>`,
    html`<li class="has-spot">${fullScreenVideo(look)}<p>${IPAD ? tm("It fills the screen. Tap it once, and buttons appear. Tap {symbol} at the top right.", { symbol: sharing })
      : tm("It fills the screen. Tap it once, and buttons appear. Tap {symbol} at the bottom right.", { symbol: sharing })}</p></li>`,
    pick];
}

// The app: a button that opens it, where to tap in it, and what to pick. The networks' own addresses open their apps, and
// their sites on a phone that doesn't have them.
function appSteps(share, network) {
  if (!network) return [html`<li><p>${t("Open the app you want, and add it there like any photo of yours. It's the newest one.")}</p></li>`];
  const { name: site } = network;
  const app = appOf(share);
  const opened = Boolean(share.opened);
  return [html`<li class="${opened ? "is-done" : ""}"><a class="${cls("btn", opened ? "btn--ghost" : "btn--primary btn--big")}" href="${startOf(share).url}" target="_blank" rel="noopener noreferrer" data-action="share-app">
        <span>${opened ? t("Open {site} again", { site }) : t("Open {site}", { site })}</span></a>
      <p class="share__hint">${t("Read the next steps first: the app covers this page.")}
        ${SAFARI ? tm("<strong>◂\u00a0Safari</strong> at the top left brings you back.") : ""}</p></li>`,
    html`<li class="has-spot">${spot({ device: IPAD ? "tablet" : "phone", ...app })}<p>${app.tap(tm, { symbol: symbol(app.name, app.look) })}</p></li>`,
    html`<li><p>${isVideo(share) ? t("Pick your video. It's the newest one, so it's usually the first.") : t("Pick your picture. It's the newest one, so it's usually the first.")}</p></li>`];
}

// The words for a post, for whoever wants some.
const textFold = (text) => fold({ key: "share-words", className: "share__details", label: t("Text for your post"),
  body: html`<blockquote class="share__text">${text}</blockquote>${button({ label: t("Copy the text"), action: "share-copy", kind: "ghost", iconName: "copy" })}` });

// ----------------------------------------------------------------- actions
registerActions({
  "share-close": () => closeShare(),
  "share-set": (el) => {
    const { name, value } = el.dataset;
    const share = state.ui.share;
    if (!share) return;
    if (name === "signed") change({ signed: value === "yes" });
    else if (name === "shape" || name === "as") change({ [name]: value });
  },
  // Makes the video, or tries again what didn't work: to make it, or to load the picture or the movie.
  "share-make": () => {
    const share = state.ui.share;
    if (!share || !work) return;
    work.failed.delete(keyOf(share));
    if (share.preview && isVideo(share) && !isOriginal(share)) return makeVideo({ tapped: true });
    work.art = null;
    change({});
  },
  "share-save": () => onceReady("save", save),
  "share-send": () => onceReady("send", send),
  "share-post": (el) => onceReady(el.dataset.id, () => postOn(el.dataset.id === "other" ? "" : el.dataset.id)),
  "share-site": () => openSite(),
  "share-app": () => update((s) => { s.ui.share.opened = "app"; }), // the link itself opens it
  "share-download": () => saveVideo(),
  "share-show": () => showSaved(),
  "share-save-again": () => keep({ again: true }),
  "share-copy-picture": async () => {
    const file = state.ui.share && made(state.ui.share);
    if (!file?.png) return;
    if (await copyPicture(file)) toast(t("Copied. Click where you write, in an email or a chat, and press {keys}.", { keys: PASTE }));
    else save();
  },
  "share-back": () => {
    const { site } = state.ui.share;
    update((s) => { s.ui.share.step = "share"; });
    arrive(`[data-action=share-post][data-id=${site || "other"}]`);
  },
  "share-copy": async () => {
    if (await copyText(postText(state.ui.share))) toast(HANDHELD ? t("Copied. Press and hold where you write, then tap Paste.") : t("Copied. Click where you write on the site, and press {keys}.", { keys: PASTE }));
  },
});
