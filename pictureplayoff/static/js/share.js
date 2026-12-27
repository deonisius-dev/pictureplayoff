// Sharing: a finished picture, a picture with its music (as a video) or a movie, posted in as few taps as the device
// allows. The sheet lies over the page and the picture viewer (main.js draws it last, on every page), and opens from the
// viewer's Share button and the ones under a round's winner and its video.
//
// What's shared is ready when the sheet opens. By default it has a border: the round's topic, and one small line that
// says which game it's from, so people who like the picture can find it. Next to it, just as easy to pick, is the file
// as it was made. Whoever shares sees exactly what they post, nothing hidden is ever added to it, and each time the
// sheet opens the border is picked again. A video starts being made at once.
//
// Then it's one button. Everything is made on this device (lib/card.js, lib/film.js) and handed over by the browser: the
// game sends nothing anywhere. How depends on the device, and on the page's address (docs/design/sharing.md):
// - A phone or a tablet opens its own share sheet, with every app on it. Browsers allow that on secure pages only, and a
//   phone on the Wi-Fi opened the game over http: there, a small page on the game's site opens it (lib/handoff.js).
//   Without internet the file is saved first, with the taps that takes on that phone, and picked in the app.
// - A computer has a button for each network (lib/networks.js). A site takes a picture there only as a file, so the file is
//   saved, and the sheet leads on from there one step at a time: where the file is and what it's called, a button that opens
//   the site, and what to click on it. People who had never done this got lost where a browser just saves a file, without a
//   word about it.
//
// Only pictures whose round is over can be shared, and those of the Lounge: an item of the picture viewer with `share`
// ({ id, topic, won, people, page }) has the button, any other its plain download.
import { button, choiceSeg, fold, logoMark, notice, qrImage, sameWifiOnly, shareBase, sheetFrame, spinner } from "./components.js";
import { api } from "./lib/api.js";
import { cardLayout, drawCard, drawPicture, fontOf, SHAPES, SITE, sizeOf } from "./lib/card.js";
import { filmMovie, filmPicture, filmWay, loadSound } from "./lib/film.js";
import { handOff } from "./lib/handoff.js";
import { cls, html, raw } from "./lib/html.js";
import { formatList, lang, t, tc, tm } from "./lib/i18n.js";
import { icon } from "./lib/icons.js";
import { findFocus, listen, planMoves } from "./lib/moves.js";
import { networkOf, NETWORKS, weigh } from "./lib/networks.js";
import { copyText, storage } from "./lib/util.js";
import { draft, registerActions, setDraft, state, toast, update } from "./state.js";

const STILL_SECONDS = 3; // a shared video holds the whole picture this long first (5 in the game): people scroll on
const TAIL_SECONDS = 0.8; // and ends this long after its music has rung out, not after the file's silence
const TYPING_MS = 350; // the card is drawn anew this long after the last letter,
const TYPING_VIDEO_MS = 1200; // and a video is made anew this long after it
const LOUNGE = "/gallery/lounge"; // the page of the pictures nobody set a topic for
const ADDRESS = `https://${SITE.toLowerCase()}`; // the game's site, as the text under a post names it

const agent = navigator.userAgent;
const APPLE = /iP(hone|ad|od)/.test(agent) || (/Macintosh/.test(agent) && navigator.maxTouchPoints > 1); // an iPad says it's a Mac
const ANDROID = /Android/.test(agent);
const HANDHELD = APPLE || ANDROID;
const SAFARI = /Safari/.test(agent) && !/Chrom|Edg|OPR|Android/.test(agent);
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
const shapeOf = (share) => (bordered(share) ? share.shape : "wide");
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
  work = { files: new Map(), failed: new Set(), urls: [], turn: 0, making: null, art: null, letGo: null };
  const as = item.videoUrl ? "movie" : "picture"; // a picture is ready at once, a video with its music a tap away
  setDraft("shareTitle", item.share.topic || "");
  delete state.ui.drafts.shareText;
  update((s) => {
    s.ui.share = { item, as, shape: shapeFor(as), signed: true, step: "share", way: undefined, preview: "", progress: null, problem: "", next: null, site: "", opened: "" };
    s.ui.menuOpen = false;
  });
  if (item.videoUrl || item.musicUrl) lookForWay();
  redraw();
}

export function closeShare() {
  work?.making?.abort();
  work?.letGo?.();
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
  const lost = !way && state.ui.share.as === "film"; // a browser that can't make videos: the picture instead
  update((s) => {
    s.ui.share.way = way;
    if (lost) Object.assign(s.ui.share, { as: "picture", shape: shapeFor("picture"), problem: t("This browser can't add the music. You can share the picture, or open this page in Chrome, Edge or Safari.") });
  });
  if (lost || isVideo(state.ui.share)) redraw({ keepProblem: true });
}

function change(values) {
  if (!state.ui.share) return;
  stopMaking(); // what's picked now is something else
  update((s) => Object.assign(s.ui.share, values, { problem: "", kept: false, needsTap: false, next: null }));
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
  const signed = bordered(share);
  const title = signed ? titleOf().toLocaleUpperCase(lang()) : "";
  const stacks = await fonts(`${title} ${words.topic} ${words.made} ${SITE}`);
  const probe = document.createElement("canvas").getContext("2d");
  const layout = cardLayout({
    shape: shapeOf(share), ratio, source: width, title, signed, made: words.made, video: isVideo(share),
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
    update((s) => { s.ui.share.preview = still.url; if (!keepProblem) s.ui.share.problem = ""; });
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
    const { canvas, context, layout, image } = await drawShare(share);
    if (!current()) return;
    mine.stage = { canvas };
    update();
    const options = { canvas, way: share.way, onProgress, onStream, signal };
    const blob = share.as === "movie"
      ? await filmMovie({ ...options, url: share.item.videoUrl, paint: (frame) => drawPicture(context, layout.frame, frame) })
      : await filmPicture({ ...options, ...await moves(share.item, image, signal, (view) => drawPicture(context, layout.frame, image, view)) });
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
  else postOn(next);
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
// The page on the game's site that opens a phone's share sheet. PICTUREPLAYOFF_SHARE_PAGE names another one, for a fork
// with a site of its own, or none.
function sharePage() {
  const page = state.boot?.sharePage ?? `https://www.${SITE.toLowerCase()}/share/`;
  return /^(https:\/\/|http:\/\/localhost[:/])/.test(page) ? page : "";
}

// How a file gets to the apps here: from this page ("sheet"), from the site's ("page"), or saved by hand ("save").
function handing(share) {
  if (share.refused) return "save"; // the site's page said this browser shares no files
  if (navigator.canShare) {
    const file = fileOf(share);
    return !file || navigator.canShare({ files: [file] }) ? "sheet" : "save";
  }
  return sharePage() && !window.isSecureContext && !/Firefox/.test(agent) ? "page" : "save"; // Android's Firefox shares no files
}

// Nothing here may wait before the share sheet or the site's page opens: a browser allows either only in the tap itself.
async function send() {
  const share = state.ui.share;
  const file = share && fileOf(share);
  if (!file) return;
  const way = handing(share);
  if (way === "save") return save();
  const text = postText(share);
  if (text) copyText(text); // most apps leave it out: it's there to paste
  if (way === "page") return sendByPage(file, text);
  // On an iPhone it's the picture alone. With a text beside it, the apps that only take pictures aren't offered, and
  // others post the text instead of the picture; the empty title is what gets Instagram to offer Stories.
  const data = { files: [file], title: "", ...(text && !APPLE ? { text } : {}) };
  try {
    await navigator.share(navigator.canShare(data) ? data : { files: [file] });
    shared(text);
  } catch (error) {
    if (error?.name !== "AbortError") save(); // the apps can't take it: saved, it can still be picked there
  }
}

function shared(text) {
  closeShare();
  toast(text ? t("If the app left your text out, paste it: it's copied.") : t("Shared."));
}

function sendByPage(file, text) {
  const mine = work;
  mine.letGo?.();
  mine.letGo = handOff(sharePage(), { file, text, lang: lang() }, (word) => {
    if (work !== mine) return;
    if (word === "shared") shared("");
    else if (word === "silent") update((s) => { s.ui.share.problem = t("{site} didn't open. Check that this device is online and try again, or save it instead.", { site: SITE }); });
    else if (word === "refused") update((s) => Object.assign(s.ui.share, { refused: true, problem: t("This browser can't share it from here. Save it, and pick it in the app.") }));
  });
  if (mine.letGo) update((s) => { s.ui.share.problem = ""; });
  else save();
}

// An iPhone keeps a picture from an http page only by its press-and-hold menu; anything else is a download.
const heldToSave = (share) => APPLE && share.as === "picture";

function save() {
  const share = state.ui.share;
  if (!share || !made(share)) return;
  if (!HANDHELD) {
    keep();
    update((s) => { s.ui.share.kept = true; });
    requestAnimationFrame(() => document.querySelector(".share__kept")?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
    return;
  }
  const text = postText(share);
  if (text) copyText(text);
  if (!heldToSave(share)) download(share);
  update((s) => { s.ui.share.step = "saved"; });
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

// One network, step by step (siteSteps). The first step is done before anybody reads it.
function postOn(id) {
  keep();
  update((s) => Object.assign(s.ui.share, { step: "post", site: id, opened: "" }));
  arrive("[data-action=share-site]");
}

// Another step of the sheet starts at its top, with the keyboard on the button that comes next.
const arrive = (next) => requestAnimationFrame(() => {
  document.querySelector(".share .sheet__body")?.scrollTo(0, 0);
  document.querySelector(`.share ${next}`)?.focus({ preventScroll: true });
});

const startOf = (share) => {
  const text = postText(share, networkOf(share.site).room);
  return networkOf(share.site).start({ text, link: text.includes(ADDRESS) ? ADDRESS : "", topic: titleOf(), video: isVideo(share) });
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
  const title = {
    share: () => (share.as === "movie" ? t("Share this movie") : t("Share this picture")),
    post: () => t("Share on {site}", { site: networkOf(share.site).name }),
    saved: () => t("Save it, then share it"),
  }[share.step]();
  const back = (label, kind = "primary") => html`${button({ label, action: "share-back", kind: "ghost", iconName: "back" })}${button({ label: t("Done"), action: "share-close", kind })}`;
  return sheetFrame({
    key: "share", className: "share", wide: true, title,
    body: { share: shareStep, post: siteSteps, saved: savedStep }[share.step](share),
    foot: { share: () => (HANDHELD ? phoneFoot(share) : ""), post: () => back(t("Share it somewhere else"), share.opened ? "primary" : "ghost"), // until then, the site's button is the main one
      saved: () => back(t("Change something")) }[share.step](),
  });
}

function preview(share, { hold = false } = {}) {
  const making = share.progress !== null;
  const file = isVideo(share) && !making ? made(share) : null;
  const what = making ? html`<div class="share__stage" data-share-stage data-morph-skip="${keyOf(share)}"></div>`
    : file ? html`<video class="share__media" src="${file.url}" poster="${share.preview}" controls playsinline preload="metadata" data-morph-skip="${file.url}" data-key="sv-${file.url}"></video>`
      : share.preview ? html`<img class="share__media" src="${share.preview}" alt="${t("How it will look")}" data-key="sp">` : spinner(t("Loading pictures"));
  return html`<div class="${cls("share__preview", `is-${shapeOf(share)}`, hold && "is-held")}" data-key="share-preview">${what}</div>`;
}

function shareStep(share) {
  const { item } = share;
  const plainOnly = item.videoUrl && share.way === ""; // a movie, in a browser that can't put a border on one
  return html`<div class="share__grid">
      <div class="share__side">${preview(share)}${phonePanel(item)}</div>
      <div class="share__options">
        ${share.problem ? notice("warn", share.problem, failed(share) ? button({ label: t("Try again"), action: "share-make", kind: "ghost", iconName: "refresh" }) : "") : ""}
        ${plainOnly ? notice("info", t("This browser can't add the border to a movie. You can share it as it is, or open this page in Chrome, Edge or Safari.")) : ""}
        ${item.musicUrl && !item.videoUrl && share.way !== "" ? choiceSeg({ name: "as", label: t("What to share"), value: share.as, action: "share-set",
          options: [["picture", t("Picture")], ["film", t("Video with music")]] }) : ""}
        ${plainOnly ? "" : border(share)}
        ${HANDHELD ? "" : networks(share)}
        ${notes(share)}
        ${details(share)}
      </div>
    </div>`;
}

// A phone has the apps, and hands them the picture by itself: the easiest way, for whoever has one at hand.
function phonePanel(item) {
  const address = HANDHELD ? "" : phoneAddress(item);
  if (!address) return "";
  return html`<div class="share__phone">${qrImage(address, 116)}<p><strong>${t("Easier on your phone?")}</strong>
      ${t("Point its camera at this square, and tap what comes up. All your apps are there.")}
      ${sameWifiOnly() ? t("The phone has to be on the same Wi-Fi.") : ""}</p></div>`;
}

// With the border or without: the one choice everybody sees.
function border(share) {
  const plain = { picture: t("Just the picture"), film: t("Just the video"), movie: t("Just the movie") }[share.as];
  return html`<div class="share__border">
      ${choiceSeg({ name: "signed", label: t("What goes around it"), value: share.signed ? "yes" : "no", action: "share-set", options: [["yes", t("PicturePlayoff border")], ["no", plain]] })}
      <p class="share__hint">${!share.signed ? (share.as === "film" ? t("The picture and its music, with nothing added.") : t("Exactly as it was made, with nothing added."))
        : titleOf() ? t("Adds the topic and a small {site} line, so people can find this free game. Thank you!", { site: SITE })
          : t("Adds a small {site} line, so people can find this free game. Thank you!", { site: SITE })}</p>
    </div>`;
}

const progress = (share) => html`<div class="share__progress" role="status"><span>${t("Getting your video ready… {percent}%", { percent: share.progress || 0 })}</span>
    <span class="share__bar" aria-hidden="true"><span style="width:${share.progress || 0}%"></span></span>
    ${networkOf(share.next) ? html`<small>${t("Then it goes on to {site} by itself.", { site: networkOf(share.next).name })}</small>` : ""}
    ${share.way === "live" ? html`<small>${t("It plays once while it's saved. Keep this page open.")}</small>` : ""}</div>`;

// A phone: one button for every app it has, and words to keep the file instead.
function phoneFoot(share) {
  if (underway(share)) return progress(share);
  const ready = Boolean(made(share)) || Boolean(share.needsTap); // a tap gets it ready, and the next one shares it
  const saving = isVideo(share) ? t("Save the video") : t("Save the picture");
  if (handing(share) === "save") return button({ label: saving, action: "share-save", iconName: "download", big: true, block: true, disabled: !ready });
  return html`<div class="share__phone-foot">
      <button type="button" class="btn btn--primary btn--big btn--block btn--noted" data-action="share-send" ${ready ? "" : raw("disabled")}>
        <span class="btn__stack"><span class="share__go">${icon("share")} ${t("Share")}</span><small class="btn__note">${share.next === "send" && made(share) ? t("Your video is ready. Tap once more.") : t("Facebook, WhatsApp, Instagram…")}</small></span></button>
      <button type="button" class="text-btn" data-action="share-save" ${ready ? "" : raw("disabled")}>${icon("download")} ${t("Save it on this phone instead")}</button></div>`;
}

// A computer: a button for each network, and what else it can do with the file.
function networks(share) {
  const ready = Boolean(made(share));
  const lost = failed(share);
  const mail = navigator.canShare && handing(share) === "sheet"; // the computer's own share menu: its email, its messages…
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
        ${button({ label: t("Save"), action: "share-save", kind: "ghost", iconName: "download", disabled: lost })}
        ${canCopyPictures() && !isVideo(share) ? button({ label: t("Copy"), action: "share-copy-picture", kind: "ghost", iconName: "copy", disabled: !ready, title: t("Copy the picture") }) : ""}
      </div>
      ${share.kept && ready ? html`<div class="share__kept" role="status">${icon("check")}<div>${whereItIs(share)}</div></div>` : ""}
    </section>`;
}

// Where the file is on this computer, and what it's called. Only the computer running the game can open its folder from here.
function whereItIs(share) {
  return html`<p class="share__step-title">${isVideo(share) ? t("Your video is saved on this computer.") : t("Your picture is saved on this computer.")}</p>
    <p>${tm("It's in the <strong>Downloads</strong> folder. Its name is <strong>{name}</strong>.", { name: keptName(share) })}</p>
    ${state.boot?.isLocal ? "" : html`<p class="share__hint">${t("You can also find it at the top right of this window, under the small arrow.")}</p>`}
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
          <li><p>${network.there(tm, { video: isVideo(share), symbol: icon("image") })}</p></li>
          <li><p>${tm("A window with your files opens. Click <strong>Downloads</strong> on its left side, then double-click <strong>{name}</strong>.", { name: keptName(share) })}</p>
            ${network.after ? html`<p class="share__hint">${network.after(tm)}</p>` : ""}</li>
        </ol>
        <p class="share__finish">${icon("check")}<span>${network.chat ? t("That's it! Look it over, then send it there.") : t("That's it! Look it over, then post it there.")}</span></p>
        ${text && !hasText ? fold({ key: "share-words", className: "share__details", label: t("Text for your post"), value: text.split("\n")[0],
          body: html`<blockquote class="share__text">${text}</blockquote>${button({ label: t("Copy the text"), action: "share-copy", kind: "ghost", iconName: "copy" })}` }) : ""}
      </div>
    </div>`;
}

// What few people change, folded away at the end: the shape, and the words.
function details(share) {
  const shape = bordered(share);
  const names = { tall: tc("share", "Story"), post: tc("share", "Post"), wide: tc("share", "Chat") };
  return fold({
    key: "share-details", className: "share__details", label: shape ? t("Shape and text") : t("Text for your post"), value: shape ? names[share.shape] : "",
    body: html`${shape ? shapes(share, names) : ""}
      ${shape ? html`<label class="field"><span class="field__label">${t("Words above the picture")}</span>
        <input class="input" maxlength="${state.boot?.limits?.maxTopic || 120}" value="${draft("shareTitle")}" data-bind="shareTitle" placeholder="${t("None")}" autocomplete="off" enterkeyhint="done"></label>` : ""}
      <label class="field"><span class="field__label">${t("Text under your post")}</span>
        <textarea class="textarea" rows="4" data-bind="shareText" data-autosize="260">${postText(share)}</textarea></label>`,
  });
}

function shapes(share, names) {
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

// What to think of before it goes online: the real people in it, and the networks' label for AI pictures.
function notes(share) {
  const people = share.item.share.people || [];
  return html`<ul class="share__notes">
      ${people.length ? html`<li>${icon("people")}<span>${t("In this picture: {names}. Make sure they're happy to be posted.", { names: formatList(people) })}</span></li>` : ""}
      <li>${icon("sparkle")}<span>${t("It was made with AI. If the site asks about that, say yes.")}</span></li>
    </ul>`;
}

// Saved on a phone that can't hand it to its apps: where it is now, and what's left to do.
function savedStep(share) {
  const text = postText(share);
  const held = heldToSave(share);
  const video = isVideo(share);
  const where = held ? tm("Press and hold the picture, then tap <strong>Save to Photos</strong>. (Not Share: that only sends this page's address.)")
    : APPLE ? tm("Tap <strong>Download</strong>. Then tap the blue arrow by the address, <strong>Downloads</strong>, and the video. Its share button has your apps, and <strong>Save Video</strong>.")
      : tm("It's saved on this phone, in <strong>Downloads</strong>. Your apps show it among your photos.");
  return html`<div class="share__grid">
      <div class="share__side">${preview(share, { hold: held })}</div>
      <div class="share__options">
        <ol class="share__steps">
          <li><p>${where}</p>${held ? "" : html`<button type="button" class="text-btn" data-action="share-save">${icon("download")} ${video ? t("Save the video again") : t("Save the picture again")}</button>`}</li>
          <li><p>${APPLE && video ? t("Pick the app you want to post in: Instagram, TikTok, Facebook or any other.") : t("Open the app you want to post in and pick it there: Instagram, TikTok, Facebook or any other.")}</p></li>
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
      change({ signed: value === "yes" });
    } else if (name === "as") {
      change({ as: value, shape: shapeFor(value) });
    }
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
  "share-post": (el) => onceReady(el.dataset.id, () => postOn(el.dataset.id)),
  "share-site": () => openSite(),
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
    arrive(site && !HANDHELD ? `[data-action=share-post][data-id=${site}]` : ".btn--primary");
  },
  "share-copy": async () => {
    if (await copyText(postText(state.ui.share))) toast(HANDHELD ? t("Text copied.") : t("Copied. Click where you write on the site, and press {keys}.", { keys: PASTE }));
  },
});
