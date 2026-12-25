// The Lounge: hang out with AI characters outside the games. Invite characters over and chat with them, create pictures
// (on your own, or ask a character to paint one, from the picture form or just by asking in the chat), add music to
// them and make short movies of them, create art styles for the style library (the characters say what they think of
// each one), and hear the characters' voices. The conversation is this browser's own: the server keeps it until it's ended (lounge.py), and
// ending it has every character there write it in their diary, so they remember it next time. Every picture is saved
// in the Gallery's Lounge section, which lives here too.
//
// The page fills the screen like a chat app and never scrolls itself: the conversation, with the box to write in at
// its bottom, takes the room. On phones who's here sits along its top and the settings are a sheet; from 980px who's
// here, Invite and the settings are a column on the right that scrolls on its own.
import {
  aiLanguageInput, avatar, basicStyles, button, chattinessHint, chattinessOptions, choiceSeg, empty, findStyle, highlightedText, iconButton, lightbox, listedCharacters, maxPeople, nameRanges,
  notice, personChips, picture, pictureAttrs, pickEntry, promptFold, sheetFrame, spinner, styleCard, styleSheet, tag, toggle,
  tooManyPeople,
} from "../components.js";
import { api } from "../lib/api.js";
import { audible, chatSoundOn, sfx, unlockAudio } from "../lib/fx.js";
import { cls, html, raw } from "../lib/html.js";
import { aiLanguageFor, money, t, tm, tp } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { dateTime, matchByName, storage, timeAgo } from "../lib/util.js";
import { loungeShare, openWanted } from "../share.js";
import { busy, draft, getAction, hooks, openSheet, registerActions, setDraft, state, toast, update } from "../state.js";
import { followLounge, loungeLineShown, voiceButton } from "../voices.js";
import { styleFormSheet } from "./art.js";
import { jumpButton, mentionMenu, pinChat, withMentions } from "./chat.js";
import { deleteMovieButton, galleryTabs } from "./gallery.js";
import { pageShell } from "./home.js";
import { speakerButton } from "./room.js";
import { askForVoiceRoom, onVoiceRoom, voiceRoomSheet } from "./voice-room.js";

const GALLERY_PAGE = 48;
const SEARCH_FROM = 9; // characters before the invite list gets a search box
const FEED_SIZES = "(min-width: 980px) 46vw, 86vw";
const GALLERY_SIZES = "(min-width: 900px) 30vw, 50vw";
const maxGuests = () => state.boot?.limits?.maxGuests || 6;
const isReady = (item) => item.status === "ready";
const isWorking = (item) => ["queued", "writing", "painting"].includes(item.status);
// A character can come once its personality is written (and it isn't being created again right now).
const canCome = (c) => Boolean(c.background) && !["queued", "generating"].includes(c.status);
// An art style created here that AI is still writing or painting the example of.
const styleBusy = (style) => style.status === "queued" || style.status === "generating";

// ------------------------------------------------------------------ loading
export async function loadLounge() {
  try {
    const data = await api.get("/api/lounge");
    applyLounge(data.lounge);
  } catch (error) { toast(error.message, "error"); }
}

// Every view of the conversation comes through here (the live connection and each action's answer): a newer one
// replaces it, an older one is ignored. A new line from a character chimes while this page shows it (unless its voice
// is about to say it), and a movie that was being made says when it's done.
let lastChime = 0;
export function applyLounge(view) {
  const before = state.lounge;
  if (view && before && before.id === view.id && view.version < before.version) return;
  if (view && before?.id === view.id) noticeMovies(before, view);
  if (view && before?.id === view.id && state.route.name === "lounge" && chatSoundOn() && !view.options.voices) {
    const seen = new Set(before.messages.map((m) => m.id));
    const now = Date.now();
    if (view.messages.some((m) => !seen.has(m.id) && m.authorId !== view.me.id && m.kind !== "note") && now - lastChime > 700) {
      lastChime = now;
      sfx.chime();
    }
  }
  update((s) => { s.lounge = view || null; });
  followLounge(view || null);
}

// A movie takes minutes, so the person has usually moved on: a toast says when one is ready, or couldn't be made.
function noticeMovies(before, view) {
  const making = new Set((before.pictures || []).filter((item) => item.movieStatus === "generating").map((item) => item.id));
  for (const item of view.pictures || []) {
    if (!making.has(item.id) || item.movieStatus === "generating") continue;
    if (item.movieUrl) toast(t("Your movie is ready. Tap Watch the movie under the picture."), "info", 6000);
    else if (item.movieError) toast(t("The movie couldn't be made. The picture says why."), "error", 6000);
  }
}

// The Gallery's Lounge section. `more` adds the next page; a refresh keeps as many pictures as are shown.
let galleryAsk = 0;
export async function loadLoungeGallery({ more = false } = {}) {
  const mine = state.ui.loungeFilter === "mine";
  const shown = state.loungeGallery?.mine === mine ? state.loungeGallery.pictures.length : 0;
  const offset = more ? shown : 0;
  const limit = more ? GALLERY_PAGE : Math.min(100, Math.max(GALLERY_PAGE, shown));
  const ask = ++galleryAsk;
  try {
    const data = await api.get(`/api/lounge/pictures?limit=${limit}&offset=${offset}${mine ? "&mine=1" : ""}`);
    if (ask !== galleryAsk) return; // the filter changed meanwhile
    update((s) => {
      const before = more && s.loungeGallery ? s.loungeGallery.pictures : [];
      const seen = new Set(before.map((item) => item.id));
      s.loungeGallery = { ...data, pictures: [...before, ...data.pictures.filter((item) => !seen.has(item.id))], mine };
    });
    // What a laptop's QR code asked for (share.js).
    if (state.route.name === "loungeGallery") openWanted(loungeLightboxItems("lounge:gallery").flatMap((item) => [item, ...movieItems(item.id)]));
  } catch (error) { toast(error.message, "error"); }
}

// What the picture form holds stays on this device (state.js reads it back), so a reload loses nothing.
let remembered = "";
function rememberEasel() {
  const saved = JSON.stringify({ prompt: draft("loungePrompt"), art: state.ui.loungeArt, people: state.ui.loungePeople });
  if (saved === remembered) return;
  remembered = saved;
  storage.set("lounge", JSON.parse(saved));
}

// ----------------------------------------------------------------- helpers
const here = (view) => (view?.guests || []).filter((guest) => guest.here);
const guestById = (view, id) => (view?.guests || []).find((guest) => guest.id === id) || null;
const pictureById = (view, id) => (view?.pictures || []).find((item) => item.id === id) || null;

// The person and the characters, the way avatar() and the lines want them.
function faces(view) {
  const map = new Map((view?.guests || []).map((guest) => [guest.id, guest]));
  if (view) map.set(view.me.id, { ...view.me, name: view.me.name || t("You") });
  return map;
}

// The AI text paints nobody's words and the image model paints no pictures without their keys: say so first.
function keyNotice(kind) {
  const ready = kind === "text" ? state.boot?.providers?.text?.ready : state.boot?.providers?.image?.ready;
  if (ready !== false) return "";
  if (kind === "text") {
    return notice("warn", state.boot?.isAdmin
      ? tm('Chatting with characters needs an AI key. Add an OpenAI, Google AI or Grok key in <a href="/settings/ai" data-link>Settings</a>.')
      : t("Chatting with characters needs an AI key. Ask whoever runs PicturePlayoff to add one in Settings on the computer running it."));
  }
  return notice("warn", state.boot?.isAdmin
    ? tm('Creating pictures needs an AI key. Add an OpenAI, Google AI or Grok key in <a href="/settings/ai" data-link>Settings</a>.')
    : t("Creating pictures needs an AI key. Ask whoever runs PicturePlayoff to add one in Settings on the computer running it."));
}

const elevenReady = (kind) => Boolean(state.boot?.providers?.[kind]?.ready);
// Movies are made by the AI Settings picks for videos (Google or Grok), once its key is saved.
const videoReady = () => Boolean(state.boot?.providers?.video?.ready);

// ------------------------------------------------------------------- page
export function loungeScreen() {
  rememberEasel();
  const view = state.lounge;
  const content = view === undefined ? html`<div class="center-pad">${spinner()}</div>` : html`<div class="lounge" data-key="lounge">
      <section class="lounge__main" aria-label="${t("Conversation")}">${whoBar(view)}${feed(view)}${composer(view)}</section>
      <aside class="lounge__side" aria-label="${t("Who's here")}">${sidePanel(view)}</aside>
    </div>`;
  return pageShell("lounge", html`${content}${sheet()}${lightbox()}`, { wide: true, fill: true });
}

// On phones, along the top of the conversation: the characters here (a tap shows what you can do with them), Invite,
// the settings and the sound. From 980px the column on the right has all of it (sidePanel).
function whoBar(view) {
  const guests = here(view);
  const full = guests.length >= maxGuests();
  const talking = speaking(view);
  return html`<div class="lounge-bar" data-key="lounge-bar">
      <h1 class="sr-only">${t("Lounge")}</h1>
      <ul class="lounge-bar__faces" aria-label="${t("Who's here")}">
        ${guests.map((guest) => html`<li data-key="lf-${guest.id}"><button type="button" class="lounge-face" data-action="lounge-guest" data-id="${guest.id}"
            style="--team:${guest.color}" aria-label="${t("{name}: what you can do", { name: guest.name })}">
            ${avatar(guest, "md")}<span class="lounge-face__name">${guest.name}</span>
            ${view.responderId === guest.id ? html`<span class="lounge-face__busy">${spinner()}</span>` : ""}
            ${talking?.authorId === guest.id ? html`<span class="lounge-face__voice" aria-hidden="true"><i></i><i></i><i></i></span>` : ""}
          </button></li>`)}
        <li data-key="lf-invite"><button type="button" class="${cls("lounge-face lounge-face--invite", full && "is-full")}" data-action="${full ? "lounge-full" : "lounge-invite"}"
            title="${t("Invite AI characters")}" aria-label="${t("Invite AI characters")}">
            <span class="lounge-face__plus">${icon("plus")}</span><span class="lounge-face__name">${t("Invite")}</span>
          </button></li>
      </ul>
      <div class="lounge-bar__tools">
        ${iconButton("gear", "lounge-settings", t("Lounge settings"), {}, "lounge-bar__settings")}
        ${speakerButton(audible(true))}
      </div>
    </div>`;
}

// From 980px, beside the conversation, scrolling on its own: ending the conversation at the top, where it's easy to
// find, then who's here and Invite, then the settings.
function sidePanel(view) {
  return html`<div class="lounge-side" data-key="lounge-side">
      <div class="lounge-side__head">
        <h1 class="lounge-side__title">${t("Lounge")}</h1>
        ${speakerButton(audible(true))}
      </div>
      ${endConversation(view)}
      ${guestList(view)}
      ${settingsPanel(view)}
    </div>`;
}

// End the conversation: each character writes it in their diary. At the top of the column beside the conversation,
// and of the settings sheet on phones. Nothing to end before there's a conversation.
function endConversation(view) {
  if (!view) return "";
  return html`<div class="lounge-end" data-key="lounge-end">
      ${button({ label: t("End the conversation"), action: "lounge-end", kind: "ghost", iconName: "exit", busyKey: "lounge-end", block: true })}
      <p class="hint">${t("When you end the conversation, each character writes it in their diary and remembers it next time. Your pictures stay in the Gallery.")}</p>
    </div>`;
}

function guestList(view) {
  const guests = here(view);
  const full = guests.length >= maxGuests();
  const talking = speaking(view);
  return html`<section class="lounge-guests" data-key="lounge-guests">
      <h2 class="section-title">${icon("people")} ${t("Who's here")} <span class="count">${guests.length}/${maxGuests()}</span></h2>
      ${guests.length ? html`<ul class="lounge-guests__list">${guests.map((guest) => html`<li data-key="lg-${guest.id}">
          <button type="button" class="lounge-guest-row" data-action="lounge-guest" data-id="${guest.id}" style="--team:${guest.color}"
            aria-label="${t("{name}: what you can do", { name: guest.name })}">
            ${avatar(guest, "md")}
            <span class="lounge-guest-row__text"><strong>${guest.name}</strong>${guest.description ? html`<small>${guest.description}</small>` : ""}</span>
            ${view.responderId === guest.id ? html`<span class="lounge-guest-row__state">${spinner()}</span>`
              : talking?.authorId === guest.id ? html`<span class="lounge-face__voice lounge-guest-row__state" aria-hidden="true"><i></i><i></i><i></i></span>` : ""}
          </button></li>`)}</ul>`
        : html`<p class="hint">${icon("robot")}<span>${t("Nobody's here yet. Invite AI characters to chat and create pictures with you.")}</span></p>`}
      ${button({ label: t("Invite AI characters"), action: full ? "lounge-full" : "lounge-invite", kind: guests.length ? "ghost" : "primary",
        iconName: "plus", block: true, blocked: full, note: full ? t("The Lounge is full") : "" })}
    </section>`;
}

// The line being read aloud here, if any.
function speaking(view) {
  const key = state.ui.voice?.key || "";
  return key.startsWith("m:") ? (view?.messages || []).find((m) => m.id === key.slice(2)) || null : null;
}

// ------------------------------------------------------------------- feed
function feed(view) {
  const messages = (view?.messages || []).filter(loungeLineShown);
  const map = faces(view);
  // A line waiting for its voice shows once it starts; meanwhile, who is about to speak.
  const waiting = (view?.messages || []).find((message) => !loungeLineShown(message));
  const speaker = waiting ? map.get(waiting.authorId) : null;
  const responder = view?.responderId ? map.get(view.responderId) : null;
  if (!messages.length && !responder && !speaker) return welcome(view);
  const ready = (view.pictures || []).filter(isReady);
  return html`<div class="chat lounge__chat">
      <ol class="chat__log" data-chat-log data-count="${messages.length}">
        ${messages.map((message) => line(view, message, map, ready))}
        ${speaker ? html`<li class="msg msg--typing" style="--team:${speaker.color}" data-key="about-to-speak">${avatar(speaker, "xs")}<span>${t("{name} is about to speak", { name: speaker.name })} ${spinner()}</span></li>`
          : responder ? html`<li class="msg msg--typing" style="--team:${responder.color}" data-key="typing">${avatar(responder, "xs")}<span>${t("{name} is typing…", { name: responder.name })} ${spinner()}</span></li>` : ""}
      </ol>
      ${jumpButton()}
    </div>`;
}

// Nothing here yet: what the Lounge is for, and the two ways in.
function welcome(view) {
  const guests = here(view);
  return html`<div class="lounge-welcome" data-key="lounge-welcome">
      <span class="lounge-welcome__icon">${icon("sparkle")}</span>
      <h2 class="lounge-welcome__title">${guests.length ? t("Say hello") : t("Welcome to the Lounge")}</h2>
      <p class="lounge-welcome__text">${guests.length
        ? t("Your guests are here. Say something below, or ask one of them to paint you a picture.")
        : t("Invite AI characters over to chat and create pictures together, or create pictures on your own. Each character remembers your time here.")}</p>
      ${guests.length ? "" : html`<div class="lounge-welcome__actions">
          ${button({ label: t("Invite AI characters"), action: "lounge-invite", iconName: "robot", big: true })}
          ${button({ label: t("Create a picture"), action: "lounge-picture", iconName: "image", kind: "ghost", big: true })}
          ${button({ label: t("Create an art style"), action: "lounge-style", iconName: "palette", kind: "ghost", big: true })}
        </div>`}
    </div>`;
}

function line(view, message, map, ready) {
  if (message.kind === "note") return html`<li class="msg msg--quiet" data-key="lm-${message.id}">${message.text}</li>`;
  const mine = message.authorId === view.me.id;
  const author = map.get(message.authorId);
  const color = author?.color || "#9FB2DE";
  const isSpeaking = speaking(view)?.id === message.id;
  const body = message.kind === "picture" ? pictureBody(view, message, author, ready)
    : message.kind === "style" ? styleBody(message) : html`<p class="msg__text">${withMentions(message.text, view.guests)}</p>`;
  const card = message.kind === "picture" || message.kind === "style";
  return html`<li class="${cls("msg", mine ? "msg--me" : "msg--ai", card && "msg--picture", isSpeaking && "msg--speaking")}"
      style="--team:${color}" data-key="lm-${message.id}">
      <span class="msg__face">${author ? avatar(author, "sm") : ""}</span>
      <div class="msg__body">
        <span class="msg__name">${mine ? author?.name || t("You") : message.authorName}${mine ? "" : html` <span class="msg__ai">${t("AI")}</span>`}</span>
        ${body}
        ${voiceButton(message)}
      </div>
    </li>`;
}

// A picture in the conversation: what the character said about it, what it was asked for, and the picture itself
// (waiting, being painted, painted, or why it couldn't be), with its music.
function pictureBody(view, message, author, ready) {
  const item = pictureById(view, message.pictureId);
  if (!item) return "";
  const asked = item.painter && item.request ? html`<p class="lounge-pic__asked">${icon("chat")}<span>${t("You asked for: {request}", { request: item.request })}</span></p>` : "";
  return html`${message.text ? html`<p class="msg__text">${message.text}</p>` : ""}
    ${asked}
    <div class="lounge-pic" data-key="lp-${item.id}">${pictureBox(item, author, ready.findIndex((other) => other.id === item.id))}</div>`;
}

function pictureBox(item, author, index) {
  if (isReady(item)) {
    return picture(item, { group: "lounge", index: Math.max(0, index), sizes: FEED_SIZES, footer: pictureFoot(item) });
  }
  if (isWorking(item)) {
    const what = item.status === "writing" ? t("{name} is thinking up the picture…", { name: item.painter?.name || author?.name || "" })
      : item.status === "queued" ? t("Waiting for its turn…") : t("Painting…");
    return html`<figure class="bezel bezel--lounge-wait" data-key="pic-${item.id}">
        <div class="lounge-wait" role="status">${spinner()}<strong>${what}</strong><span>${t("About a minute")}</span></div>
        ${!item.painter ? html`<figcaption class="bezel__foot"><p class="lounge-foot__prompt">${item.prompt}</p></figcaption>` : ""}
      </figure>`;
  }
  return html`<figure class="bezel bezel--lounge-fail" data-key="pic-${item.id}">
      <div class="lounge-fail" role="alert">
        ${icon("warn")}<p>${item.error || t("Something went wrong.")}</p>
        <div class="row row--wrap row--center">
          ${button({ label: t("Try again"), action: "lounge-retry", kind: "ghost", iconName: "refresh", busyKey: `lounge-retry-${item.id}`, data: { id: item.id } })}
          ${button({ label: t("Edit"), action: "lounge-again", kind: "ghost", iconName: "edit", data: { id: item.id },
            title: t("Open the picture form with this picture's description, style and people") })}
          ${button({ label: t("Remove"), action: "lounge-delete", kind: "ghost", iconName: "trash", busyKey: `lounge-del-${item.id}`, data: { id: item.id, quiet: "1" } })}
        </div>
      </div>
    </figure>`;
}

// An art style created here: while AI writes it and paints its example, how far along it is; then its example (a tap
// shows it big), name and what it looks like, with a way to paint in it; or why it couldn't be made. It's in the style
// library like any other (the Art page has the rest of it).
function styleBody(message) {
  const style = message.style;
  const label = html`<p class="lounge-style__label">${icon("palette")}<span>${t("New art style")}</span></p>`;
  if (!style) return html`${label}<p class="msg__text">${t("{name} is no longer in the style library.", { name: message.text })}</p>`;
  const look = String(style.description || "").split(/\n\s*\n/)[0].trim();
  let media = "";
  if (style.status === "error") {
    return html`${label}<div class="lounge-style" data-key="ls-${style.id}">
        <div class="lounge-fail lounge-fail--style" role="alert">
          ${icon("warn")}<p>${t("{name} couldn't be created: {reason}", { name: style.name, reason: style.error || t("Something went wrong.") })}</p>
          <div class="row row--wrap row--center">
            ${button({ label: t("Try again"), action: "style-retry", kind: "ghost", iconName: "refresh", busyKey: `style-${style.id}`, data: { id: style.id } })}
            ${button({ label: t("Remove"), action: "lounge-style-delete", kind: "ghost", iconName: "trash", busyKey: `lounge-style-del-${style.id}`, data: { id: style.id } })}
          </div>
        </div>
      </div>`;
  }
  if (style.example?.imageUrl) {
    media = html`<button type="button" class="bezel__open lounge-style__media" data-action="lightbox" data-group="style:${style.id}" data-index="0"
        aria-label="${t("See the example of {name} full screen", { name: style.name })}">
        <img ${pictureAttrs(style.example, FEED_SIZES)} alt="${t("Example of {name}", { name: style.name })}" loading="lazy" decoding="async">
        <span class="style-detail__ai">${icon("sparkle")}${t("AI-generated example")}</span>
      </button>`;
  } else if (styleBusy(style)) {
    media = html`<div class="lounge-wait lounge-style__media" role="status">${spinner()}<strong>${style.statusDetail || t("Getting ready")}…</strong><span>${t("About a minute")}</span></div>`;
  }
  const ready = style.usable && !styleBusy(style);
  return html`${label}<div class="lounge-style" data-key="ls-${style.id}">
      ${media}
      <div class="lounge-style__text">
        <h3 class="lounge-style__name">${style.name}</h3>
        ${look ? html`<p class="lounge-style__look">${look}</p>` : style.usable ? "" : html`<p class="lounge-style__look">${t("AI is writing this style…")}</p>`}
        ${ready && style.error ? html`<p class="lounge-style__note">${icon("warn")}<span>${style.error}</span></p>` : ""}
      </div>
      ${ready ? html`<div class="row row--wrap lounge-style__actions">
          ${button({ label: t("Create a picture in this style"), action: "lounge-open-style", kind: "ghost", iconName: "sparkle", data: { id: style.id } })}
          ${style.example?.imageUrl ? "" : button({ label: t("New example picture"), action: "style-repaint", kind: "ghost", iconName: "refresh",
            busyKey: `style-${style.id}`, data: { id: style.id } })}
          <a class="text-btn lounge-style__more" href="/art/${encodeURIComponent(style.id)}" data-link>${icon("palette")} ${t("See it on the Art page")}</a>
        </div>` : ""}
    </div>`;
}

// Under a painted picture: its style and people, its music (being composed, ready to play, or a button to add it) and
// its movie (being made, ready to watch, or a button to make one).
function pictureFoot(item, { prompt = false, when = false } = {}) {
  const music = musicLine(item);
  const movie = movieLine(item);
  return html`<div class="lounge-foot">
      ${prompt ? html`<p class="lounge-foot__prompt">${item.prompt}</p>` : ""}
      <div class="lounge-meta">${styleLine(item)}${when ? html`<span class="lounge-meta__when">${timeAgo(item.createdAt)}</span>` : ""}</div>
      ${item.painter ? html`<p class="lounge-meta__people">${icon("robot")}<span>${t("Painted by {name}", { name: item.painter.name })}</span></p>` : ""}
      ${item.people?.length ? html`<p class="lounge-meta__people">${icon("people")}<span>${item.people.join(", ")}</span></p>` : ""}
      ${music || movie ? html`<div class="lounge-extras">${music}${movie}</div>` : ""}
    </div>`;
}

function musicLine(item) {
  if (item.musicStatus === "composing") return html`<p class="lounge-music is-working">${spinner()}<span>${t("Composing its music…")}</span></p>`;
  if (item.musicUrl) {
    return html`<p class="lounge-music">${icon("music")}<span>${item.musicTitle || t("Music")}</span><span class="lounge-music__hint">${t("Open the picture to hear it")}</span></p>`;
  }
  const add = item.canMusic && elevenReady("music")
    ? button({ label: item.musicError ? t("Try the music again") : t("Add music"), action: "lounge-music", kind: "ghost", iconName: "music",
      busyKey: `lounge-music-${item.id}`, data: { id: item.id } }) : "";
  if (item.musicError) return html`<p class="lounge-music lounge-music--none">${icon("music")}<span>${t("No music: {reason}", { reason: item.musicError })}</span></p>${add}`;
  return add;
}

// A picture's movie: being made, ready to watch (it plays in the picture viewer), why it couldn't be made, or, for its
// maker once the AI that makes movies is set up, a button to make one.
function movieLine(item) {
  if (item.movieStatus === "generating") {
    return html`<p class="lounge-music is-working">${spinner()}<span>${t("Making its movie… It takes a few minutes.")}</span></p>`;
  }
  if (item.movieUrl) return watchButton(item);
  const make = item.canMovie && videoReady() ? movieButton(item) : "";
  if (item.movieError) return html`<p class="lounge-music lounge-music--none">${icon("video")}<span>${t("No movie: {reason}", { reason: item.movieError })}</span></p>${make}`;
  return make;
}

function movieButton(item) {
  return button({ label: item.movieError ? t("Try the movie again") : t("Create movie"), action: "lounge-movie", kind: "ghost", iconName: "video",
    busyKey: `lounge-movie-${item.id}`, data: { id: item.id } });
}

function watchButton(item) {
  return button({ label: t("Watch the movie"), action: "lounge-watch", kind: "ghost", iconName: "play", data: { id: item.id } });
}

// What a movie takes, asked before it's made: it costs more than anything else in the Lounge.
function movieQuestion(terms) {
  const values = { seconds: terms.seconds, provider: terms.provider, cost: money(terms.cost) };
  return terms.cost == null
    ? t("Make a {seconds}-second movie of this picture? {provider} makes it in a few minutes.", values)
    : t("Make a {seconds}-second movie of this picture? {provider} makes it in a few minutes, for about {cost}.", values);
}

// The style a picture was made in: a link to it on the Art page while the library still has it.
function styleLine(item) {
  const style = item.art?.mode === "theme" && item.art.styleId ? findStyle(item.art.styleId) : null;
  return html`<span class="lounge-meta__style">${icon("palette")}${style
    ? html`<a href="/art/${encodeURIComponent(style.id)}" data-link>${item.art.name}</a>` : html`<span>${item.art?.name || ""}</span>`}</span>`;
}

// --------------------------------------------------------------- composer
// With characters here: a message to everyone, and the picture form. Alone: the picture form and Invite.
function composer(view) {
  const guests = here(view);
  if (!guests.length) {
    if (!view?.messages?.length) return "";
    return html`<div class="lounge-compose lounge-compose--alone" data-key="lounge-compose">
        ${button({ label: t("Create a picture"), action: "lounge-picture", iconName: "image", big: true })}
        ${button({ label: t("Create an art style"), action: "lounge-style", kind: "ghost", iconName: "palette", big: true })}
        ${button({ label: t("Invite AI characters"), action: "lounge-invite", kind: "ghost", iconName: "robot", big: true })}
      </div>`;
  }
  // The person can always send: the characters' answers are planned anew when a message comes in meanwhile.
  const waiting = Boolean(state.ui.busy["lounge-send"]);
  const label = t("Send");
  return html`${keyNotice("text")}<form class="chat__form lounge-compose" data-submit="lounge-send" data-key="lounge-compose">
      ${iconButton("image", "lounge-picture", t("Create a picture"), {}, "lounge-compose__picture")}
      ${iconButton("palette", "lounge-style", t("Create an art style"), {}, "lounge-compose__picture lounge-compose__style")}
      <label class="sr-only" for="lounge-input">${t("Message")}</label>
      <textarea id="lounge-input" class="textarea chat__input" rows="1" maxlength="${state.boot?.limits?.maxChat || 600}"
        placeholder="${t("Message everyone")}"
        data-bind="loungeText" data-enter-submit data-mention data-autosize="160">${draft("loungeText")}</textarea>
      <button type="submit" class="btn btn--primary btn--icon" aria-label="${label}" title="${label}" ${waiting ? raw("disabled") : ""}>${icon("next")}</button>
      ${mentionMenu("lounge-input")}
    </form>`;
}

// --------------------------------------------------------------- settings
// Your name, the language the characters speak, how much they talk, AI voices and music for every picture. A column
// beside the conversation on laptops, a sheet on phones (with ending the conversation at its top: endConversation).
function settingsPanel(view) {
  const voicesReady = elevenReady("voice");
  const musicReady = elevenReady("music");
  const options = view?.options || {};
  const chattiness = options.chattiness || "normal";
  const custom = state.boot?.providers?.source === "custom";
  const key = custom ? t("Your custom AI doesn't do this yet, or hasn't passed its check: Settings says which.")
    : state.boot?.isAdmin ? t("Needs an ElevenLabs API key: add it in Settings.") : t("Needs an ElevenLabs API key on the computer running PicturePlayoff.");
  return html`<div class="lounge-settings" data-key="lounge-settings">
      <h2 class="section-title">${icon("gear")} ${t("Lounge settings")}</h2>
      <label class="field"><span class="field__label">${t("Your name")}</span>
        <input class="input" name="name" autocomplete="nickname" maxlength="${state.boot?.limits?.maxName || 30}" value="${draft("name")}"
          data-bind="name" data-change="lounge-name" placeholder="${t("So the characters know who you are")}"></label>
      <div class="field">
        <label class="field__label" for="lounge-language">${t("Language they speak")}</label>
        ${aiLanguageInput({ id: "lounge-language", value: draft("loungeLanguage", view ? view.language : aiLanguageFor()), label: t("Language they speak"),
          placeholder: t("Each character's own language"), max: state.boot?.limits?.maxLanguage || 40, attrs: 'data-bind="loungeLanguage" data-change="lounge-language"' })}
      </div>
      <div class="field">
        <span class="field__label">${t("Chattiness")}</span>
        ${choiceSeg({ name: "chattiness", label: t("Chattiness"), options: chattinessOptions(), value: chattiness, action: "lounge-chattiness" })}
        <span class="field__help">${chattinessHint(chattiness)}</span>
      </div>
      ${toggle({ name: "voices", checked: Boolean(options.voices), action: "lounge-option", label: t("Read their lines aloud"),
        hint: !voicesReady ? key : custom ? t("Each character speaks in their own voice (your custom AI).")
          : t("Each character speaks in their own voice (ElevenLabs)."), disabled: !voicesReady && !options.voices })}
      ${toggle({ name: "music", checked: Boolean(options.music), action: "lounge-option", label: t("Music for every picture"),
        hint: !musicReady ? key : custom ? t("Every new picture gets a piece of music of its own (your custom AI).")
          : t("Every new picture gets a piece of music of its own (ElevenLabs)."), disabled: !musicReady && !options.music })}
      <p class="lounge-settings__gallery"><a href="/gallery/lounge" data-link>${icon("gallery")} ${t("All pictures made in the Lounge")}</a></p>
    </div>`;
}

// ------------------------------------------------------------------ sheets
function sheet() {
  const current = state.ui.sheet;
  if (!current) return "";
  if (current.type === "lounge-picture") return pictureSheet(current);
  if (current.type === "lounge-invite") return inviteSheet();
  if (current.type === "lounge-guest") return guestSheet(current);
  if (current.type === "lounge-settings") {
    return sheetFrame({ title: t("Lounge settings"), body: html`${endConversation(state.lounge)}${settingsPanel(state.lounge)}` });
  }
  if (current.type === "lounge-style") return styleSheetForm();
  if (current.type === "style-pick") return styleSheet(current);
  if (current.type === "voice-room") return voiceRoomSheet(current);
  return "";
}

// A new art style, as on the Art page: once it's ready, everyone here sees it and says what they think.
function styleSheetForm() {
  const guests = here(state.lounge);
  return styleFormSheet({
    submit: "lounge-style-create", title: t("Create an art style"), name: "loungeStyleName", notes: "loungeStyleNotes",
    extra: guests.length ? html`<p class="hint">${icon("chat")}<span>${t("Once it's ready, everyone here sees it and says what they think.")}</span></p>` : "",
  });
}

// The picture form: who paints it, its style, the description (or what a character should paint) and the people in it.
function painterOf() {
  const id = state.ui.loungePainter;
  const guest = id ? guestById(state.lounge, id) : null;
  return guest?.here ? guest : null;
}

// The people a picture can show: everyone in People, and the characters here (by their portraits). A character called
// like someone in People stays out, as on the server.
function picturePeople() {
  const people = (state.people || []).map((person) => ({ ...person }));
  const taken = new Set(people.map((person) => person.name.toLowerCase()));
  for (const guest of here(state.lounge)) {
    if (!guest.avatarUrl || taken.has(guest.name.toLowerCase())) continue;
    taken.add(guest.name.toLowerCase());
    people.push({ id: `g-${guest.id}`, name: guest.name, frontUrl: guest.avatarUrl, ai: true });
  }
  return people;
}

const chosenPeople = () => {
  const known = new Set(picturePeople().map((person) => person.name));
  return state.ui.loungePeople.filter((name) => known.has(name));
};

function pictureStyle(painter) {
  if (painter) {
    const art = state.ui.loungeGuestArt;
    if (art?.mode === "theme") return findStyle(art.styleId);
    const entry = pickEntry(art?.mode ? art : { mode: "own" }, "guest") || basicStyles("guest")[0];
    return entry.mode === "own" ? { ...entry, name: t("{name}'s own style", { name: painter.name }) } : entry;
  }
  const art = state.ui.loungeArt;
  if (art?.mode === "theme") return findStyle(art.styleId);
  return pickEntry(art, "mine") || basicStyles("mine")[0];
}

// The longest description your box takes.
function promptMax() {
  return state.boot?.limits?.maxPrompt || 800;
}

// A character's description can be twice as long as your box takes (config.MAX_AI_PROMPT_LENGTH). Back in your
// box (Make another, once the character has gone home), it keeps the whole sentences that fit, else the whole
// words, so the box holds what will be painted.
function fitPrompt(text) {
  const max = promptMax();
  if (!text || text.length <= max) return text;
  const cut = text.slice(0, max);
  const sentence = Math.max(...[".", "!", "?", "…", "。"].map((mark) => cut.lastIndexOf(mark)));
  if (sentence >= max / 2) return cut.slice(0, sentence + 1).trim();
  const space = cut.lastIndexOf(" ");
  return (space > 0 ? cut.slice(0, space) : cut).trim();
}

function pictureSheet() {
  const painter = painterOf();
  const guests = here(state.lounge);
  const prompt = draft("loungePrompt");
  const people = picturePeople();
  const chosen = chosenPeople();
  const max = promptMax();
  const entry = pictureStyle(painter);
  const free = !painter && state.ui.loungeArt?.mode === "free";
  const placeholder = painter ? t("For example: a dragon having tea with us in a garden")
    : `${t("Who is in the scene, what are they doing, and where?")}${free ? ` ${t("Describe the look too: this picture has no set style.")}` : ""}`;
  const who = guests.length ? html`<div class="field">
      <span class="field__label">${t("Who paints it?")}</span>
      <div class="chip-row lounge-painters" role="group" aria-label="${t("Who paints it?")}">
        <button type="button" class="${cls("chip chip--person", !painter && "is-on")}" data-action="lounge-painter" data-id="" aria-pressed="${!painter}">
          ${avatar({ ...state.lounge.me, name: state.lounge.me.name || t("You") }, "xs")}${t("You")}</button>
        ${guests.map((guest) => html`<button type="button" class="${cls("chip chip--person", painter?.id === guest.id && "is-on")}" data-action="lounge-painter"
            data-id="${guest.id}" aria-pressed="${painter?.id === guest.id}" data-key="pp-${guest.id}">${avatar(guest, "xs")}${guest.name}</button>`)}
      </div>
      <span class="field__help">${painter ? t("{name} imagines the picture from your idea, in their own way.", { name: painter.name })
        : t("Pick a character to have them paint it from your idea.")}</span>
    </div>` : "";
  return sheetFrame({
    title: painter ? t("Ask {name} to paint", { name: painter.name }) : t("Create a picture"),
    wide: true,
    body: html`<form class="stack lounge-easel composer" data-submit="lounge-create">
        ${keyNotice("image")}
        ${who}
        <div class="field">
          <span class="field__label">${t("Art style")}</span>
          ${styleCard(entry, { action: "open-style-picker", data: { target: painter ? "loungeGuestArt" : "loungeArt", purpose: painter ? "guest" : "mine",
            title: t("Art style"), back: "1" } })}
        </div>
        <label class="field">
          <span class="field__label field__label--big">${painter ? t("What should {name} paint?", { name: painter.name }) : t("Your description")}</span>
          <span class="hl-field">
            <span class="textarea textarea--prompt hl-field__mirror" aria-hidden="true" data-hl-mirror>${highlightedText(prompt, nameRanges(prompt, chosen))}</span>
            <textarea class="textarea textarea--prompt hl-field__input" id="lounge-prompt" rows="4" maxlength="${max}" data-bind="loungePrompt" data-autosize="420"
              placeholder="${placeholder}">${prompt}</textarea>
          </span>
          <span class="counter">${prompt.length}/${max}</span>
        </label>
        ${people.length ? html`<div class="field">
            <span class="field__label">${t("Put real people in it")} <span class="field__hint">${painter
              ? t("Tap a face to put that person in the picture.") : t("Tap a face to add that person, then write their name in your description. Names of people you added are highlighted.")}</span></span>
            ${personChips(people, chosen, { action: "lounge-person", key: "lpp" })}
          </div>` : html`<p class="hint">${icon("people")}<span>${tm('To put real faces in your pictures, add people on the <a href="/people" data-link>People</a> page.')}</span></p>`}
        <p class="hint">${icon("clock")}<span>${t("It takes about a minute. Every picture is saved in the Gallery.")}</span></p>
      </form>`,
    foot: button({ label: painter ? t("Ask {name} to paint it", { name: painter.name }) : t("Create picture"), action: "lounge-create",
      big: true, block: true, busyKey: "lounge-create", iconName: "sparkle" }),
  });
}

// Inviting characters: your name (once), then whoever you pick.
function inviteSheet() {
  const view = state.lounge;
  const characters = listedCharacters(state.characters);
  const inRoom = new Set(here(view).map((guest) => guest.id));
  const picked = state.ui.invite.filter((id) => (characters || []).some((c) => c.id === id && canCome(c) && !inRoom.has(id)));
  const room = maxGuests() - inRoom.size;
  const query = draft("guestSearch").trim();
  const shown = characters ? matchByName(characters, query) : [];
  const card = (c) => {
    const isHere = inRoom.has(c.id);
    const on = picked.includes(c.id);
    const ready = canCome(c) && !isHere;
    const meta = isHere ? t("Already here") : !canCome(c) ? (c.status === "error" ? t("Needs attention") : t("Getting ready…")) : c.summary || c.description || "";
    return html`<li data-key="gc-${c.id}"><button type="button" class="${cls("pick-card guest-card", on && "is-on")}" data-action="lounge-pick" data-id="${c.id}"
        aria-pressed="${String(on)}" ${ready ? "" : raw("disabled")}>
        ${avatar({ name: c.name, avatarUrl: c.portraitUrl, color: "#7C9CFF" }, "lg")}
        <span class="pick-card__name">${c.name}</span>
        ${meta ? html`<span class="pick-card__meta">${meta}</span>` : ""}
        ${on ? html`<span class="guest-card__check" aria-hidden="true">${icon("check")}</span>` : ""}
      </button></li>`;
  };
  const list = characters === null ? html`<div class="center-pad">${spinner()}</div>`
    : !characters.length ? empty("robot", t("No AI characters yet"), t("Create a character first. Then invite them here."),
      button({ label: t("New character"), action: "lounge-new-character", iconName: "plus" }))
      : html`${characters.length >= SEARCH_FROM || query ? html`<input class="input input--search" type="search" placeholder="${t("Search by name")}"
            value="${draft("guestSearch")}" data-bind="guestSearch" aria-label="${t("Search AI characters by name")}" autocomplete="off">` : ""}
        ${shown.length ? html`<ul class="pick-grid guest-grid">${shown.map(card)}</ul>` : html`<p class="hint">${t("No characters match “{query}”.", { query })}</p>`}`;
  const ready = picked.length > 0;
  return sheetFrame({
    title: t("Invite AI characters"),
    wide: true,
    body: html`<form class="stack lounge-invite" data-submit="lounge-invite-go">
        ${keyNotice("text")}
        ${view?.me?.name ? "" : html`<label class="field"><span class="field__label field__label--big">${t("Your name")}</span>
          <input class="input input--big" name="name" autocomplete="nickname" maxlength="${state.boot?.limits?.maxName || 30}" value="${draft("name")}" data-bind="name"></label>`}
        <section class="lounge-invite__list" id="lounge-invite-list">
          <h3 class="section-title">${t("Who's coming?")} <span class="count">${tp("{count} seat left", "{count} seats left", room)}</span></h3>
          ${list}
        </section>
      </form>`,
    foot: characters?.length ? button({ label: ready ? tp("Invite {count} character", "Invite {count} characters", picked.length) : t("Invite"),
      action: ready ? "lounge-invite-go" : "lounge-pick-first", big: true, block: true, iconName: "plus", busyKey: "lounge-invite",
      blocked: !ready, note: ready ? "" : t("Pick at least one character") }) : "",
  });
}

// A character here: what you can do with them.
function guestSheet(current) {
  const guest = guestById(state.lounge, current.id);
  if (!guest?.here) return "";
  const voices = state.lounge.options.voices;
  const voice = !voices ? "" : guest.voice === "ready" ? t("Speaks in their own voice.")
    : guest.voice === "working" ? t("Getting their voice ready…") : guest.voice === "none"
      ? (state.boot?.providers?.source === "custom" ? t("No voice this time: your custom AI couldn't make it.")
        : t("No voice this time: the ElevenLabs account had no room for it, or it couldn't be made.")) : "";
  return sheetFrame({
    title: guest.name,
    body: html`<div class="lounge-guest">
        ${avatar(guest, "xl")}
        ${guest.description ? html`<p>${guest.description}</p>` : ""}
        ${voice ? html`<p class="hint">${icon("sound")}<span>${voice}</span></p>` : ""}
        <p class="hint">${icon("clock")}<span>${t("When {name} goes home, they write this conversation in their diary.", { name: guest.name })}</span></p>
      </div>`,
    foot: html`${button({ label: t("Ask to paint"), action: "lounge-ask-paint", iconName: "image", data: { id: guest.id } })}
      ${button({ label: t("Send {name} home", { name: guest.name }), action: "lounge-home", kind: "ghost", iconName: "exit", busyKey: `lounge-home-${guest.id}`, data: { id: guest.id } })}`,
  });
}

// ------------------------------------------------------- the picture viewer
function loungeCaption(item, { gallery = false } = {}) {
  return html`<div class="lb-cap">
      <p class="lb-cap__lounge">${icon("sparkle")}<span>${item.painter ? t("Painted by {name} in the Lounge, {when}", { name: item.painter.name, when: dateTime(item.createdAt) })
        : t("Made in the Lounge, {when}", { when: dateTime(item.createdAt) })}${gallery && item.mine ? html` ${tag(t("Yours"), "you")}` : ""}</span></p>
      ${item.why ? html`<blockquote class="lb-cap__why" style="--team:#7C9CFF">${item.why}</blockquote>` : ""}
      ${item.painter && item.request ? html`<p class="lb-cap__label">${t("Asked for")}</p><p class="lb-cap__asked">${item.request}</p>` : ""}
      ${promptFold(item.prompt)}
      <p class="lb-cap__style">${styleLine(item)}</p>
      ${item.people?.length ? html`<p class="lb-cap__people">${icon("people")} ${item.people.join(", ")}</p>` : ""}
      ${item.musicTitle ? html`<p class="lb-cap__music">${icon("music")} <span>${item.musicTitle}</span></p>` : ""}
      ${item.musicError ? html`<p class="lb-cap__music lb-cap__music--none">${icon("music")} <span>${t("No music: {reason}", { reason: item.musicError })}</span></p>` : ""}
      ${item.movieStatus === "generating" ? html`<p class="lb-cap__music">${spinner()} <span>${t("Making its movie… It takes a few minutes.")}</span></p>` : ""}
      ${item.movieError ? html`<p class="lb-cap__music lb-cap__music--none">${icon("video")} <span>${t("No movie: {reason}", { reason: item.movieError })}</span></p>` : ""}
    </div>`;
}

function loungeActions(item) {
  return html`${item.movieUrl ? watchButton(item) : ""}
    ${item.canMusic && elevenReady("music") ? button({ label: t("Add music"), action: "lounge-music", kind: "ghost", iconName: "music",
      busyKey: `lounge-music-${item.id}`, data: { id: item.id } }) : ""}
    ${item.canMovie && videoReady() ? movieButton(item) : ""}
    ${button({ label: t("Make another"), action: "lounge-again", iconName: "refresh", data: { id: item.id },
      title: t("Open the picture form with this picture's description, style and people") })}
    ${item.canDelete ? button({ label: t("Delete"), action: "lounge-delete", kind: "danger", iconName: "trash", busyKey: `lounge-del-${item.id}`, data: { id: item.id } }) : ""}`;
}

// "lounge" (this conversation's pictures), "lounge:gallery" (the Gallery's Lounge section) or "lounge:movie:<id>" (a
// picture's movie, which plays with its own controls and the picture as its poster).
export function loungeLightboxItems(group) {
  if (String(group).startsWith(MOVIE_GROUP)) return movieItems(String(group).slice(MOVIE_GROUP.length));
  const gallery = group === "lounge:gallery";
  const list = gallery ? state.loungeGallery?.pictures : state.lounge?.pictures;
  return (list || []).filter(isReady).map((item) => ({
    ...item,
    share: loungeShare(item),
    side: true,
    alt: item.prompt,
    caption: loungeCaption(item, { gallery }),
    actions: loungeActions(item),
  }));
}

// A picture's movie in the viewer. Opened from the picture in the viewer, it has a way back to it.
const MOVIE_GROUP = "lounge:movie:";

function movieItems(id) {
  const item = findPicture(id);
  if (!item?.movieUrl) return [];
  const back = state.ui.lightbox?.back;
  return [{
    id: `movie-${item.id}`, videoUrl: item.movieUrl, imageUrl: item.imageUrl, displayUrl: item.displayUrl, thumbUrl: item.thumbUrl,
    share: loungeShare(item), alt: item.prompt, side: true,
    caption: html`<div class="lb-cap"><p class="lb-cap__label">${icon("video")} ${t("Movie")}</p>${loungeCaption(item)}</div>`,
    actions: back || item.canDeleteMovie ? html`${back ? button({ label: t("Back to the picture"), action: "lounge-unwatch", kind: "ghost", iconName: "image" }) : ""}
      ${item.canDeleteMovie ? deleteMovieButton({ picture: item.id }) : ""}` : "",
  }];
}

// ------------------------------------------------------- Gallery: Lounge
function filterChips() {
  const mine = state.ui.loungeFilter === "mine";
  return html`<div class="chip-row lounge-filter" role="group" aria-label="${t("Show pictures")}">
      <button type="button" class="${cls("chip", !mine && "is-on")}" data-action="lounge-filter" data-filter="all" aria-pressed="${!mine}">${t("Everyone's")}</button>
      <button type="button" class="${cls("chip", mine && "is-on")}" data-action="lounge-filter" data-filter="mine" aria-pressed="${mine}">${t("Made on this device")}</button>
    </div>`;
}

function galleryPictures() {
  const data = state.loungeGallery;
  const mine = state.ui.loungeFilter === "mine";
  if (!data || data.mine !== mine) return html`<div class="center-pad">${spinner()}</div>`;
  if (!data.pictures.length) {
    const open = button({ label: t("Open the Lounge"), action: "go", data: { href: "/lounge" }, iconName: "sparkle" });
    return mine ? empty("sparkle", t("Nothing made on this device yet"), t("Pictures you create in the Lounge on this device show up here."), open)
      : empty("sparkle", t("No pictures from the Lounge yet"), t("Create pictures in the Lounge, on your own or with AI characters."), open);
  }
  const more = data.pictures.length < data.total;
  return html`<div class="grid-pics grid-pics--gallery">${data.pictures.map((item, index) => picture(item, {
      group: "lounge:gallery", index, mine: !mine && item.mine, sizes: GALLERY_SIZES, footer: pictureFoot(item, { prompt: true, when: true }),
    }))}</div>
    ${more ? html`<div class="row row--center lounge-more">${button({ label: t("Show more"), action: "lounge-more", kind: "ghost", busyKey: "lounge-more" })}</div>` : ""}`;
}

export function loungeGalleryScreen() {
  const content = html`<div class="page-head"><div><h1 class="page-title">${t("Gallery")}</h1>
      <p class="page-lead">${t("Pictures made in the Lounge, outside the games. Open one to see its description, art style and music.")}</p></div>
      ${button({ label: t("Open the Lounge"), action: "go", data: { href: "/lounge" }, iconName: "sparkle" })}
    </div>
    ${galleryTabs("lounge")}
    ${filterChips()}
    ${galleryPictures()}
    ${lightbox()}`;
  return pageShell("gallery", content, { wide: true });
}

// ------------------------------------------------------------------ actions
const findPicture = (id) => [...(state.lounge?.pictures || []), ...(state.loungeGallery?.pictures || [])].find((item) => item.id === id) || null;
const myName = () => (draft("name") || "").trim();

// Things that start a conversation send what it needs: your name and the language the characters speak.
function starting() {
  const language = draft("loungeLanguage", aiLanguageFor()).replace(/\s+/g, " ").trim();
  return state.lounge ? {} : { name: myName(), aiLanguage: language };
}

function openPicture({ painter = null } = {}) {
  hooks.loadPeople();
  hooks.loadArtStyles();
  update((s) => { s.ui.loungePainter = painter || ""; });
  openSheet({ type: "lounge-picture" });
}

// Invite: the characters' list (and your name, the first time).
async function invite(retry = {}) {
  const name = myName();
  if (!name) {
    document.querySelector(".lounge-invite input[name=name]")?.focus();
    return toast(t("Enter your name first."), "error");
  }
  const ids = retry.ids || state.ui.invite;
  if (!ids.length) return toast(t("Pick at least one character"), "error");
  storage.set("name", name);
  unlockAudio();
  const body = { name, characterIds: ids, aiLanguage: starting().aiLanguage, skipVoiceRoom: Boolean(retry.skip) };
  await busy("lounge-invite", async () => {
    try {
      const data = await api.post("/api/lounge/guests", body);
      applyLounge(data.lounge);
      update((s) => { s.ui.invite = []; s.ui.sheet = null; });
      pinChat();
    } catch (error) {
      if (askForVoiceRoom(error, { kind: "lounge-invite", ids, skipLabel: true })) return;
      throw error;
    }
  });
}

async function setOption(values, retry = {}) {
  await busy("lounge-option", async () => {
    try {
      const data = await api.patch("/api/lounge", { ...starting(), ...values, skipVoiceRoom: Boolean(retry.skip) });
      applyLounge(data.lounge);
      if (state.ui.sheet?.type === "voice-room") update((s) => { s.ui.sheet = null; });
    } catch (error) {
      if (askForVoiceRoom(error, { kind: "lounge-option", values, skipLabel: true })) return;
      throw error;
    }
  });
}

onVoiceRoom("lounge-invite", (retry) => invite(retry));
onVoiceRoom("lounge-option", (retry) => setOption(retry.values, retry));

registerActions({
  "lounge-invite": () => {
    hooks.loadCharacters();
    if (state.lounge?.me?.name) setDraft("name", state.lounge.me.name);
    update((s) => { s.ui.invite = []; });
    openSheet({ type: "lounge-invite" });
  },
  "lounge-full": () => toast(tp("Up to {count} character can be in the Lounge at a time.", "Up to {count} characters can be in the Lounge at a time.", maxGuests()), "error"),
  "lounge-pick": (el) => {
    const id = el.dataset.id;
    const room = maxGuests() - here(state.lounge).length;
    const picked = state.ui.invite;
    if (!picked.includes(id) && picked.length >= room) {
      return toast(tp("Up to {count} character can be in the Lounge at a time.", "Up to {count} characters can be in the Lounge at a time.", maxGuests()), "error");
    }
    update((s) => { s.ui.invite = picked.includes(id) ? picked.filter((other) => other !== id) : [...picked, id]; });
  },
  // Invite looks switched off until someone is picked: a tap shows the characters.
  "lounge-pick-first": () => {
    const list = document.getElementById("lounge-invite-list");
    list?.querySelectorAll(".guest-card:not([disabled])").forEach((card) => card.animate?.(
      [{ boxShadow: "0 0 0 4px #FFB81C" }, { boxShadow: "0 0 0 4px rgba(255, 184, 28, 0)" }], { duration: 1600, easing: "ease-out" }));
    toast(t("Pick at least one character"));
  },
  "lounge-invite-go": () => invite(),
  "lounge-new-character": () => {
    hooks.navigate("/characters");
    getAction("new-character")?.();
  },
  "lounge-guest": (el) => openSheet({ type: "lounge-guest", id: el.dataset.id }),
  "lounge-ask-paint": (el) => openPicture({ painter: el.dataset.id }),
  "lounge-home": async (el) => {
    const guest = guestById(state.lounge, el.dataset.id);
    if (!guest) return;
    await busy(`lounge-home-${guest.id}`, async () => {
      const data = await api.del(`/api/lounge/guests/${encodeURIComponent(guest.id)}`);
      applyLounge(data.lounge);
      update((s) => { s.ui.sheet = null; });
      toast(t("{name} went home and is writing about today in their diary.", { name: guest.name }));
    });
  },
  "lounge-settings": () => openSheet({ type: "lounge-settings" }),
  "lounge-option": (el) => {
    const name = el.dataset.name;
    if (name !== "voices" && name !== "music") return;
    if (el.checked) unlockAudio();
    setOption({ [name]: el.checked });
  },
  "lounge-chattiness": (el) => {
    const value = el.dataset.value;
    if (value !== (state.lounge?.options?.chattiness || "normal")) setOption({ chattiness: value });
  },
  "lounge-name": () => {
    const name = myName();
    if (!name || !state.lounge || name === state.lounge.me.name) return;
    storage.set("name", name);
    setOption({ name });
  },
  "lounge-language": () => {
    const language = draft("loungeLanguage", "").replace(/\s+/g, " ").trim();
    if (!state.lounge || language === state.lounge.language) return;
    setOption({ aiLanguage: language });
  },
  "lounge-picture": () => openPicture(),
  // A new art style for the style library: the characters here say what they think once it's ready.
  "lounge-style": () => openSheet({ type: "lounge-style" }),
  "lounge-style-create": async () => {
    const name = draft("loungeStyleName").trim();
    if (!name) {
      document.querySelector(".sheet input[name=name]")?.focus();
      return toast(t("Give the art style a name."), "error");
    }
    const start = starting();
    await busy("lounge-style-create", async () => {
      const data = await api.post("/api/lounge/styles", {
        name, description: draft("loungeStyleNotes"), myName: start.name || "", aiLanguage: start.aiLanguage,
      });
      applyLounge(data.lounge);
      update((s) => {
        s.ui.sheet = null;
        setDraft("loungeStyleName", "");
        setDraft("loungeStyleNotes", "");
      });
      pinChat();
      hooks.loadArtStyles(true);
    });
  },
  // A style that couldn't be made goes from the library (and the conversation) without asking, like a failed picture.
  "lounge-style-delete": async (el) => {
    await busy(`lounge-style-del-${el.dataset.id}`, async () => {
      await api.del(`/api/art-styles/${encodeURIComponent(el.dataset.id)}`);
      hooks.loadArtStyles(true);
    });
  },
  "lounge-painter": (el) => update((s) => { s.ui.loungePainter = el.dataset.id || ""; }),
  "lounge-person": (el) => {
    const name = el.dataset.name;
    const adding = !state.ui.loungePeople.includes(name);
    if (adding && chosenPeople().length >= maxPeople()) return toast(tooManyPeople(), "error");
    update((s) => {
      s.ui.loungePeople = adding ? [...chosenPeople(), name] : s.ui.loungePeople.filter((n) => n !== name);
    });
  },
  "lounge-create": async () => {
    const painter = painterOf();
    const prompt = draft("loungePrompt").trim();
    if (!prompt) {
      document.getElementById("lounge-prompt")?.focus();
      return toast(painter ? t("Tell {name} what to paint first.", { name: painter.name }) : t("Describe your picture first."), "error");
    }
    const art = painter ? state.ui.loungeGuestArt : state.ui.loungeArt;
    if (art?.mode === "theme" && !findStyle(art.styleId)) return toast(t("Pick a style from the style library first."), "error");
    if (chosenPeople().length > maxPeople()) return toast(tooManyPeople(), "error"); // Settings changed the AI meanwhile
    await busy("lounge-create", async () => {
      const data = await api.post("/api/lounge/pictures", {
        ...starting(), prompt, people: chosenPeople(), painter: painter?.id || null,
        artMode: art?.mode || (painter ? "own" : "default"), artStyleId: art?.mode === "theme" ? art.styleId : null,
      });
      applyLounge(data.lounge);
      update((s) => {
        s.ui.sheet = null;
        setDraft("loungePrompt", "");
      });
      pinChat();
    });
  },
  "lounge-send": async (_el, _event, form) => {
    const view = state.lounge;
    const text = draft("loungeText").trim();
    if (!text || !view || state.ui.busy["lounge-send"]) return;
    pinChat(); // you want to see your own message and the answers to it
    // The focused box isn't touched by re-renders, so clear it by hand.
    const input = form?.querySelector("textarea");
    update(() => setDraft("loungeText", ""));
    if (input) {
      input.value = "";
      input.style.height = "";
    }
    const data = await busy("lounge-send", () => api.post("/api/lounge/chat", { text }));
    if (data === undefined) {
      update(() => setDraft("loungeText", text));
      if (input && !input.value) input.value = text;
      return loadLounge(); // it may have ended meanwhile (in another tab)
    }
    applyLounge(data.lounge);
  },
  "lounge-music": async (el) => {
    const id = el.dataset.id;
    unlockAudio();
    await busy(`lounge-music-${id}`, async () => {
      const picture = await api.post(`/api/lounge/pictures/${encodeURIComponent(id)}/music`, {});
      update((s) => {
        if (s.loungeGallery) s.loungeGallery = { ...s.loungeGallery, pictures: s.loungeGallery.pictures.map((item) => (item.id === id ? { ...item, ...picture, mine: item.mine } : item)) };
      });
      toast(t("The music is being composed. It takes a minute or two."));
    });
  },
  // A short movie of the picture: what it takes is asked first, then it's made in the background (a few minutes).
  "lounge-movie": async (el) => {
    const id = el.dataset.id;
    const terms = findPicture(id)?.movie;
    if (terms && !window.confirm(movieQuestion(terms))) return;
    await busy(`lounge-movie-${id}`, async () => {
      const picture = await api.post(`/api/lounge/pictures/${encodeURIComponent(id)}/movie`, {});
      update((s) => {
        if (s.loungeGallery) s.loungeGallery = { ...s.loungeGallery, pictures: s.loungeGallery.pictures.map((item) => (item.id === id ? { ...item, ...picture, mine: item.mine } : item)) };
      });
      toast(t("The movie is being made. It takes a few minutes."));
    });
  },
  // A picture's movie in the viewer (it starts during the tap: main.js), and back to the picture it was opened from.
  "lounge-watch": (el) => update((s) => {
    const box = s.ui.lightbox;
    const back = box && !String(box.group).startsWith(MOVIE_GROUP) ? { group: box.group, index: box.index } : null;
    s.ui.lightbox = { group: `${MOVIE_GROUP}${el.dataset.id}`, index: 0, full: false, back };
  }),
  "lounge-unwatch": () => update((s) => {
    const back = s.ui.lightbox?.back;
    s.ui.lightbox = back ? { ...back, full: false } : null;
  }),
  "lounge-retry": async (el) => {
    await busy(`lounge-retry-${el.dataset.id}`, () => api.post(`/api/lounge/pictures/${encodeURIComponent(el.dataset.id)}/retry`));
  },
  "lounge-delete": async (el) => {
    const id = el.dataset.id;
    // A failed picture goes without asking; a painted one asks first.
    if (!el.dataset.quiet && !window.confirm(t("Delete this picture? This can't be undone."))) return;
    await busy(`lounge-del-${id}`, async () => {
      await api.del(`/api/lounge/pictures/${encodeURIComponent(id)}`);
      update((s) => {
        s.ui.lightbox = null;
        if (s.loungeGallery?.pictures.some((item) => item.id === id)) {
          s.loungeGallery = { ...s.loungeGallery, pictures: s.loungeGallery.pictures.filter((item) => item.id !== id),
            total: Math.max(0, s.loungeGallery.total - 1) };
        }
      });
    });
  },
  // A picture's description, style and people back in the picture form, to change and create again. A character's
  // picture goes back to that character while they're here, with what it was asked for.
  "lounge-again": (el) => {
    const item = findPicture(el.dataset.id);
    if (!item) return;
    const painter = item.painter && guestById(state.lounge, item.painter.characterId)?.here ? item.painter.characterId : "";
    const art = item.art.mode === "theme" ? { mode: "theme", styleId: item.art.styleId }
      : item.art.mode === "ai_preferred" ? { mode: "own", styleId: null }
        : { mode: item.art.mode === "free" ? "free" : "default", styleId: null };
    update((s) => {
      setDraft("loungePrompt", fitPrompt(painter ? item.request || item.prompt : item.prompt));
      s.ui.loungePeople = [...(item.people || [])];
      if (painter) s.ui.loungeGuestArt = art;
      else s.ui.loungeArt = art.mode === "own" ? { mode: "default", styleId: null } : art;
      s.ui.lightbox = null;
    });
    if (state.route.name !== "lounge") hooks.navigate("/lounge");
    openPicture({ painter });
    const gone = item.art.mode === "theme" && state.artStyles && !findStyle(item.art.styleId);
    if (gone) toast(t("Its art style is no longer in the library: pick another one, then press Create picture."));
  },
  // The conversation is over: each character writes it in their diary. Its pictures stay in the Gallery.
  "lounge-end": async () => {
    const view = state.lounge;
    if (!view) return;
    const names = here(view).map((guest) => guest.name);
    const question = names.length
      ? t("End this conversation? Each character writes it in their diary. Your pictures stay in the Gallery.")
      : t("End this conversation? Your pictures stay in the Gallery.");
    if (!window.confirm(question)) return;
    const done = await busy("lounge-end", () => api.del("/api/lounge"));
    if (done === undefined) return;
    update((s) => {
      s.lounge = null;
      s.ui.sheet = null;
    });
    followLounge(null);
    if (names.length) toast(t("See you next time! Your guests are writing today in their diaries."));
  },
  "lounge-filter": (el) => {
    if (state.ui.loungeFilter === el.dataset.filter) return;
    update((s) => { s.ui.loungeFilter = el.dataset.filter === "mine" ? "mine" : "all"; });
    loadLoungeGallery();
  },
  "lounge-more": () => busy("lounge-more", () => loadLoungeGallery({ more: true })),
});

// Create a picture in this style (the Art page, and a style created here): the Lounge's picture form with that style,
// painted by you.
registerActions({
  "lounge-open-style": (el) => {
    update((s) => { // a character picked in the form paints in it too
      s.ui.loungeArt = { mode: "theme", styleId: el.dataset.id };
      s.ui.loungeGuestArt = { mode: "theme", styleId: el.dataset.id };
    });
    if (state.route.name !== "lounge") hooks.navigate("/lounge");
    openPicture();
  },
});
