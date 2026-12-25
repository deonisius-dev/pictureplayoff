// Group chat with the AI characters: a rail panel on wide screens and a
// bottom drawer on phones.
import { avatar, iconButton, pictureAttrs, playerLink, playersById, spinner } from "../components.js";
import { api } from "../lib/api.js";
import { chatSoundOn, setChatSound, unlockAudio } from "../lib/fx.js";
import { cls, html, raw } from "../lib/html.js";
import { t, tp } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { storage } from "../lib/util.js";
import { realPeople } from "../share.js";
import { busy, draft, registerActions, setDraft, state, toast, update } from "../state.js";
import { lineShown, speakingMessage, voiceButton, voicesFollowSound } from "../voices.js";

// An AI vote or commentator pick: what they chose (with the picture) above what they said. The AI players'
// other lines (hello, the talk about the last round, the crowning) carry no label: the chat reads like a
// conversation.
function opinionHead(message) {
  return html`<div class="msg__head">
      ${message.picture ? html`<button type="button" class="msg__pic" data-action="lightbox" data-group="chat:${message.id}" data-index="0" aria-label="${t("Open the picture")}">
          <img ${pictureAttrs(message.picture, "96px")} alt="" loading="lazy" decoding="async"></button>` : ""}
      <p class="msg__headline">${icon(message.kind === "vote" ? "ballot" : "mic")}<span>${message.headline}</span></p>
    </div>`;
}

// The game itself says a round's winner video is ready, and the way to it: the round in this game's Gallery.
// When the video couldn't be made, it says so in a line, so nobody keeps waiting; the Gallery shows why.
function videoMessage(message) {
  const failed = message.kind === "video_failed";
  const action = failed ? t("See why in the Gallery") : t("Watch it in the Gallery");
  return html`<li class="${cls("msg msg--video", failed && "msg--video-failed")}" data-key="m-${message.id}">
      <div class="msg__body">
        <p class="msg__headline">${icon(failed ? "warn" : "video")}<span>${failed ? t("No highlight video this time") : t("Highlight video ready")}</span></p>
        <div class="msg__head">
          ${message.picture ? html`<button type="button" class="msg__pic" data-action="open-game-gallery" data-round="${message.round}" aria-label="${action}">
              <img ${pictureAttrs(message.picture, "96px")} alt="" loading="lazy" decoding="async"></button>` : ""}
          <p class="msg__text">${message.text}</p>
        </div>
        <button type="button" class="btn btn--ghost msg__action" data-action="open-game-gallery" data-round="${message.round}">${icon("gallery")}<span>${action}</span></button>
      </div>
    </li>`;
}

// The game's own messages about a round's video, which have no player behind them.
const VIDEO_KINDS = new Set(["video", "video_failed"]);

// The chat's lines on screen. With AI voices on, an AI player's line shows as its voice starts on the host's device
// (voices.js), so the host's devices hide the ones still waiting for it; nobody else gets those.
const shownMessages = (room) => room.chat.messages.filter(lineShown);

function messagesMarkup(room) {
  const byId = playersById(room);
  const chat = room.chat;
  const messages = shownMessages(room);
  const responder = chat.responderId ? byId.get(chat.responderId) : null;
  const speaking = speakingMessage(room);
  const items = messages.map((message) => {
    const author = byId.get(message.playerId);
    const color = author?.color || "#9FB2DE";
    if (VIDEO_KINDS.has(message.kind)) return videoMessage(message);
    if (message.noResponse) {
      return html`<li class="msg msg--quiet" data-key="m-${message.id}">${t("{name} stayed quiet", { name: message.authorName })}</li>`;
    }
    const opinion = message.kind === "vote" || message.kind === "comment";
    return html`<li class="${cls("msg", author?.isMe && "msg--me", author?.kind === "ai" && "msg--ai", message.kind && `msg--${message.kind}`, speaking?.id === message.id && "msg--speaking")}" style="--team:${color}" data-key="m-${message.id}">
        ${author ? playerLink(author, avatar(author, "xs"), true, "msg__face") : ""}
        <div class="msg__body">${playerLink(author, html`<span class="msg__name">${message.authorName}${author?.kind === "ai" ? html` <span class="msg__ai">${t("AI")}</span>` : ""}</span>`, Boolean(author), "msg__who")}
          ${opinion && message.headline ? opinionHead(message) : ""}
          <p class="msg__text">${withMentions(message.text, room.players)}</p>
          ${voiceButton(message)}</div>
      </li>`;
  });
  return html`<ol class="chat__log" data-chat-log data-count="${messages.length}">
      ${messages.length ? items : html`<li class="chat__empty">${chat.aiPresent ? t("Say something: the AI players read the chat and answer in character.") : t("Say hi to the other players.")}</li>`}
      ${responder ? html`<li class="msg msg--typing" style="--team:${responder.color}" data-key="typing">${avatar(responder, "xs")}<span>${t("{name} is typing…", { name: responder.name })} ${spinner()}</span></li>` : ""}
    </ol>`;
}

// The chat's sound on this device, which this bell turns off and on: a gentle chime when a message arrives, and the AI
// voices that play by themselves (only the host's device plays them: voices.js). Muted, the line being read aloud here
// stops, and the next ones show without their voice. A message's Play button still plays it. (The Lounge's chime
// follows it too.)
export function soundToggle() {
  const on = chatSoundOn();
  return html`<button type="button" class="${cls("btn btn--icon chat__bell", !on && "is-off")}" data-action="toggle-chat-sound"
      aria-pressed="${on}" aria-label="${on ? t("Mute the chat") : t("Turn the chat's sound on")}" title="${on ? t("Chat sound on") : t("Chat sound off")}">${icon(on ? "bell" : "bell-off")}</button>`;
}

// Pause chat, at the top of the chat: any player stops the AI players' chat for everyone (to think in peace), and anyone
// resumes it. Meanwhile the AI players say nothing (their votes still show with the results), and a bar above the
// message box says who paused it (pausedBar).
function pauseToggle(room) {
  const chat = room.chat;
  if (!chat.canPause) return "";
  const label = chat.paused ? t("Resume the AI players' chat") : t("Pause the AI players' chat");
  return html`<button type="button" class="${cls("btn btn--icon chat__pause", chat.paused && "is-on")}" data-action="pause-ai-chat"
      aria-label="${label}" title="${label}">${icon(chat.paused ? "play" : "pause")}</button>`;
}

function pausedBar(room) {
  const chat = room.chat;
  if (!chat.paused) return "";
  const by = playersById(room).get(chat.pausedBy);
  const text = by?.isMe ? t("You paused the AI players' chat.")
    : by ? t("{name} paused the AI players' chat.", { name: by.name }) : t("The AI players' chat is paused.");
  return html`<div class="chat__paused" data-key="chat-paused" role="status">${icon("pause")}<span>${text}</span>
      ${chat.canPause ? html`<button type="button" class="btn btn--ghost" data-action="pause-ai-chat" ${state.ui.busy.chatPause ? raw("disabled") : ""}>${icon("play")}<span>${t("Resume")}</span></button>` : ""}
    </div>`;
}

// The picture an AI vote or pick in the chat is about, for the picture viewer.
export function chatLightboxItems(group) {
  const id = String(group).slice("chat:".length);
  const message = (state.room?.chat.messages || []).find((m) => m.id === id);
  if (!message?.picture) return [];
  const author = playersById(state.room).get(message.playerId);
  const round = state.room.history.find((item) => item.number === message.round); // only finished rounds are in it
  return [{
    ...message.picture,
    share: round ? { id: message.picture.id, topic: round.topic, won: round.images.some((image) => image.id === message.picture.id),
      people: realPeople(message.picture.people, state.room.players), page: `/gallery/${state.room.gameId}` } : null,
    side: true,
    caption: html`<div class="lb-cap">
        ${author ? html`<span class="lb-cap__author" style="--team:${author.color}">${avatar(author, "sm")}<strong>${author.name}</strong></span>` : ""}
        <p class="lb-cap__label">${message.headline}</p>
        <blockquote class="lb-cap__why" style="--team:${author?.color || "#7C9CFF"}">${message.text}</blockquote>
      </div>`,
  }];
}

// People can always send: the AI players' director (ai/chatter.py on the server) plans their answers anew when a
// new message comes in while one of them is typing.
function formMarkup(room, where) {
  if (!room.chat.canSend) return html`<p class="chat__readonly">${t("Only players can chat.")}</p>`;
  const label = t("Send");
  return html`<form class="chat__form" data-submit="chat-send">
      <label class="sr-only" for="chat-input-${where}">${t("Message")}</label>
      <textarea id="chat-input-${where}" class="textarea chat__input" rows="1" maxlength="${state.boot?.limits?.maxChat || 600}" placeholder="${t("Message everyone")}" data-bind="chat" data-enter-submit data-mention data-autosize="160">${draft("chat")}</textarea>
      <button type="submit" class="btn btn--primary btn--icon" aria-label="${label}" title="${label}" ${state.ui.busy.chat ? raw("disabled") : ""}>${icon("next")}</button>
      ${mentionMenu(`chat-input-${where}`)}
    </form>`;
}

// ------------------------------------------------------------- @ mentions
// Typing @ in a chat's message box lists the AI players (in the Lounge, the characters there), like in Slack: more
// letters narrow the list (any word of a name, from its start), the arrows or a tap pick one, and Enter or Tab puts
// "@Name " in the message, in place of what was typed after the @. The chat's director (ai/chatter.py) reads the name
// either way, so the one named answers. The menu sits above the box; it closes with Esc, a space after a word that
// names nobody, or when the box loses the keyboard. `state.ui.mention`: the box it's for, where its @ is, what's typed
// after it, and the one lit.
const MENTION_QUERY_MAX = 30; // no name is longer (config.MAX_NAME_LENGTH)
const MENTIONS_SHOWN = 8;

function mentionPeople(inputId) {
  if (inputId === "lounge-input") return (state.lounge?.guests || []).filter((guest) => guest.here);
  return (state.room?.players || []).filter((player) => player.kind === "ai" && !player.left);
}

const folded = (text) => String(text || "").toLocaleLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");

// The names that fit what's typed after the @: the whole name from its start ("salvador d"), or one of its words ("dal").
// A space after a whole name ends it: "@Cleopatra " names her, and the menu has nothing more to offer.
function mentionMatches(inputId, query) {
  const typed = folded(query);
  const people = mentionPeople(inputId);
  if (!typed) return people.slice(0, MENTIONS_SHOWN);
  const fits = (person) => {
    const name = folded(person.name);
    return name.startsWith(typed) || (!typed.includes(" ") && name.split(/[\s\-]+/).some((word) => word.startsWith(typed)));
  };
  return people.filter(fits).slice(0, MENTIONS_SHOWN);
}

// The @ the caret is in: where it is, and what's typed after it. Only an @ at the start of the message or after a space
// or punctuation counts (not in an email address), with no line break after it.
function mentionAt(text, caret) {
  const before = text.slice(0, caret);
  const at = before.lastIndexOf("@");
  if (at < 0 || caret - at - 1 > MENTION_QUERY_MAX) return null;
  if (at > 0 && /[\p{L}\p{N}_]/u.test(before[at - 1])) return null;
  const query = before.slice(at + 1);
  if (/[\n@]/.test(query) || query.startsWith(" ")) return null;
  return { start: at, query };
}

// After every change to a message box with @ mentions (typing, a click that moves the caret): open, narrow or close
// its menu.
export function followMention(el) {
  const found = el.selectionStart === el.selectionEnd ? mentionAt(el.value, el.selectionStart) : null;
  const matches = found ? mentionMatches(el.id, found.query) : [];
  const before = state.ui.mention;
  if (!found || !matches.length) {
    if (before) update((s) => { s.ui.mention = null; });
    return;
  }
  const same = before?.input === el.id && before.start === found.start;
  update((s) => {
    s.ui.mention = { input: el.id, start: found.start, query: found.query, index: same ? Math.min(before.index, matches.length - 1) : 0 };
  });
}

export function closeMention() {
  if (state.ui.mention) update((s) => { s.ui.mention = null; });
}

// "@Name " in place of the @ and what was typed after it, the caret after the space.
function pickMention(inputId, index) {
  const el = document.getElementById(inputId);
  const open = state.ui.mention;
  const person = open ? mentionMatches(inputId, open.query)[index] : null;
  if (!el || !open || !person) return;
  const caret = open.start + 1 + open.query.length;
  const after = el.value.slice(caret);
  const insert = `@${person.name}${after.startsWith(" ") ? "" : " "}`;
  el.value = el.value.slice(0, open.start) + insert + after;
  const at = open.start + insert.length + (after.startsWith(" ") ? 1 : 0);
  el.focus();
  el.setSelectionRange(at, at);
  el.dispatchEvent(new Event("input", { bubbles: true })); // its draft and its height follow
  update((s) => { s.ui.mention = null; });
}

// The keys while the menu is open: the arrows move through it, Enter or Tab picks, Esc closes it. Returns whether the
// key was the menu's (main.js then leaves it alone: Enter doesn't send the message).
export function mentionKey(event) {
  const open = state.ui.mention;
  const el = event.target;
  if (!open || !el?.id || el.id !== open.input) return false;
  const count = mentionMatches(open.input, open.query).length;
  if (!count) return false;
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    const step = event.key === "ArrowDown" ? 1 : -1;
    update((s) => { s.ui.mention.index = (open.index + step + count) % count; });
    return true;
  }
  if ((event.key === "Enter" && !event.shiftKey) || event.key === "Tab") {
    event.preventDefault();
    pickMention(open.input, open.index);
    return true;
  }
  if (event.key === "Escape") {
    event.preventDefault();
    closeMention();
    return true;
  }
  return false;
}

// The menu above a message box, while it's open for that box. It comes last in the box's form (it's placed above the
// box by its style), so it can come and go without the page rebuilding the box, which would take its keyboard away.
export function mentionMenu(inputId) {
  const open = state.ui.mention;
  if (!open || open.input !== inputId) return "";
  const matches = mentionMatches(inputId, open.query);
  if (!matches.length) return "";
  return html`<ul class="mention-menu" role="listbox" id="${inputId}-mentions" aria-label="${t("Mention an AI player")}" data-mention-menu data-key="mentions-${inputId}">
      ${matches.map((person, index) => html`<li data-key="mn-${person.id}"><button type="button" role="option" aria-selected="${index === open.index}"
          class="${cls("mention-menu__item", index === open.index && "is-on")}" data-action="mention-pick" data-input="${inputId}" data-index="${index}"
          style="--team:${person.color || "#7C9CFF"}">${avatar(person, "xs")}<span class="mention-menu__name">${person.name}</span><span class="msg__ai">${t("AI")}</span></button></li>`)}
    </ul>`;
}

// A message's text with each "@Name" of someone in the game (or the Lounge) in their color.
export function withMentions(text, people) {
  const value = String(text || "");
  const names = (people || []).map((person) => [person.name, person.color]).filter(([name]) => name && value.includes(`@${name}`))
    .sort((a, b) => b[0].length - a[0].length); // "@Mira Bell" before "@Mira"
  if (!names.length) return value;
  const parts = [];
  let rest = value;
  while (rest) {
    const next = names.map(([name, color]) => [rest.indexOf(`@${name}`), name, color]).filter(([at]) => at >= 0)
      .sort((a, b) => a[0] - b[0] || b[1].length - a[1].length)[0];
    if (!next) break;
    const [at, name, color] = next;
    parts.push(rest.slice(0, at), html`<span class="msg__mention" style="--team:${color || "#7C9CFF"}">@${name}</span>`);
    rest = rest.slice(at + name.length + 1);
  }
  parts.push(rest);
  return parts;
}

// Shown when new messages arrive while the reader has scrolled up to read older ones.
export function jumpButton() {
  return state.ui.chatBelow ? html`<button type="button" class="chat__jump" data-action="chat-jump">${icon("down")}<span>${t("New messages")}</span></button>` : "";
}

// On laptops the chat sits in a rail beside the game. The Chat button in the top bar shows and hides it,
// and its collapse button (a panel folding away to the right) hides it too (see railHidden).
export function chatPanel(room) {
  return html`<section class="chat chat--rail" id="chat-rail" aria-label="${t("Chat")}">
      <div class="chat__head chat__head--rail"><h3 class="chat__title">${icon("chat")} ${t("Chat")}</h3>
        <span class="chat__tools">${pauseToggle(room)}${soundToggle()}${iconButton("collapse", "hide-chat-rail", t("Hide the chat"), {}, "chat__hide")}</span></div>
      ${messagesMarkup(room)}
      ${jumpButton()}
      ${pausedBar(room)}
      ${formMarkup(room, "rail")}
    </section>`;
}

// On phones and tablets the chat comes up over the game from the bottom, and its chevron folds it back down.
export function chatDrawer(room) {
  return html`<div class="drawer" data-key="drawer" role="dialog" aria-modal="true" aria-label="${t("Chat")}">
      <div class="drawer__backdrop" data-action="toggle-chat"></div>
      <section class="chat chat--drawer">
        <div class="chat__head"><h3 class="chat__title">${icon("chat")} ${t("Chat")}</h3><span class="chat__tools">${pauseToggle(room)}${soundToggle()}${iconButton("chevron", "toggle-chat", t("Hide the chat"), {}, "chat__hide")}</span></div>
        ${messagesMarkup(room)}
        ${jumpButton()}
        ${pausedBar(room)}
        ${formMarkup(room, "drawer")}
      </section>
    </div>`;
}

const WIDE = "(min-width: 1100px)"; // where the chat has its own rail beside the game (see app.css)
export const PEEK_MS = 6000;
const RAIL_KEY = "chatRail"; // this device's choice for the rail in one game: { game, hidden }

const wideGame = () => state.route.name === "room" && window.matchMedia(WIDE).matches;

// Is the chat rail closed? Nobody chats in the lobby, so it stays closed there, even as AI players are added. Once the
// host starts the game, a game with AI players or a commentator opens it, since they chat all along; a game of people
// only keeps it closed. Once the player opens or closes it, it stays that way for the rest of that game, on this
// device (a reload too).
export function railHidden(room = state.room) {
  const choice = state.ui.railChoice;
  if (room && choice?.game === room.gameId) return choice.hidden;
  return room?.phase === "lobby" || !room?.chat?.aiPresent;
}

function setRailHidden(s, hidden) {
  if (!s.room?.gameId) return;
  s.ui.railChoice = { game: s.room.gameId, hidden };
  storage.set(RAIL_KEY, s.ui.railChoice);
}

// Is the chat rail on screen? Laptops show it beside the game while it's open.
export function railShowing() {
  return wideGame() && !railHidden();
}

// Is the chat in sight right now (the rail, or the drawer on phones)?
export const chatInSight = () => Boolean(state.ui.chatOpen) || railShowing();

// The Chat button, with the number of new messages: in the game bar at the bottom of phones and tablets
// (`tab`), and in the top bar on laptops, where it shows and hides the chat rail (lit while it's open).
export function chatButton(room, { tab = false } = {}) {
  const open = tab ? Boolean(state.ui.chatOpen) : chatInSight();
  // New: what arrived since the chat was last in sight, from everyone but me.
  const shown = shownMessages(room).filter((m) => !m.noResponse);
  const unread = chatInSight() ? 0 : shown.slice(state.ui.chatSeen || 0).filter((m) => m.playerId !== room.me?.id).length;
  const label = open ? t("Hide the chat") : unread ? tp("Open chat, {count} new", "Open chat, {count} new", unread) : t("Open chat");
  return html`<span class="${cls("chat-btn-wrap", tab && "chat-btn-wrap--tab")}">
      <button type="button" class="${cls(tab ? "gamebar__tab" : "btn btn--tool", "chat-btn", unread && "has-unread", open && "is-on")}" data-action="chat-button"
        aria-label="${label}" title="${label}" aria-expanded="${String(open)}" ${tab ? "" : raw('aria-controls="chat-rail"')}>
        <span class="chat-btn__icon">${icon("chat")}${unread ? html`<span class="chat-btn__badge">${unread > 9 ? "9+" : unread}</span>` : ""}</span>
        <span class="btn__text">${t("Chat")}</span>
      </button>
      ${chatPeek(room)}
    </span>`;
}

// A new message from someone else while the chat is out of sight: its first words pop up by the Chat
// button for a few seconds, so nobody misses that the chat is there (main.js sets state.ui.chatPeek). An AI
// line read aloud here stays there while it plays, so it's clear who speaks.
function chatPeek(room) {
  if (chatInSight()) return "";
  const speaking = speakingMessage(room);
  const peek = state.ui.chatPeek;
  const message = speaking || (peek && Date.now() - peek.at <= PEEK_MS ? room.chat.messages.find((m) => m.id === peek.id) : null);
  if (!message) return "";
  const author = playersById(room).get(message.playerId);
  return html`<button type="button" class="${cls("chat-peek", speaking && "chat-peek--voice")}" data-action="open-chat" data-key="peek-${message.id}" style="--team:${author?.color || "#FFB81C"}"
      aria-label="${t("New message from {name}. Open the chat", { name: message.authorName })}">
      ${author ? avatar(author, "xs") : html`<span class="chat-peek__icon">${icon(message.kind === "video_failed" ? "warn" : message.kind === "video" ? "video" : "chat")}</span>`}
      <span class="chat-peek__text"><strong>${message.authorName}</strong> ${message.text}</span>
    </button>`;
}

export function markChatSeen() {
  const room = state.room;
  if (room) state.ui.chatSeen = shownMessages(room).filter((m) => !m.noResponse).length;
}

// Into the chat: the rail opens on laptops, the chat opens over the game on phones and tablets.
function openChat() {
  const wide = wideGame();
  update((s) => {
    s.ui.chatPeek = null;
    if (wide) setRailHidden(s, false);
    else s.ui.chatOpen = true;
    markChatSeen();
  });
  if (wide) pinChat();
}

registerActions({
  // The Chat button: on laptops it shows and hides the rail; elsewhere it opens the chat.
  "chat-button": () => {
    if (!wideGame() || railHidden()) return openChat();
    update((s) => { setRailHidden(s, true); });
  },
  // A new message's peek by the Chat button.
  "open-chat": () => openChat(),
  // The rail's collapse button. The Chat button at the top opens it again, so that's where the keyboard goes.
  "hide-chat-rail": () => {
    update((s) => { setRailHidden(s, true); });
    requestAnimationFrame(() => document.querySelector(".scorebug .chat-btn")?.focus({ preventScroll: true }));
  },
  "toggle-chat-sound": () => {
    const next = !chatSoundOn();
    setChatSound(next);
    voicesFollowSound(next); // muted: the AI voice playing here stops too
    if (next) unlockAudio();
    update();
  },
  // Pause chat: the AI players' chat stops for everyone, or goes on (the server says so in every view).
  "pause-ai-chat": async () => {
    const room = state.room;
    if (!room?.chat.canPause) return;
    await busy("chatPause", () => api.post(`/api/rooms/${room.code}/chat/pause`, { paused: !room.chat.paused }));
  },
  "toggle-chat": () => update((s) => {
    s.ui.chatOpen = !s.ui.chatOpen;
    markChatSeen();
  }),
  "mention-pick": (el) => pickMention(el.dataset.input, Number(el.dataset.index) || 0),
  "chat-jump": () => {
    pinChat();
    update();
  },
  "chat-send": async (_el, _event, form) => {
    const text = draft("chat").trim();
    if (!text || !state.room || state.ui.busy.chat) return;
    pinChat(); // you want to see your own message and the answers to it
    // The focused box isn't touched by re-renders, so clear it by hand.
    const input = form?.querySelector("textarea");
    update(() => setDraft("chat", ""));
    if (input) {
      input.value = "";
      input.style.height = "";
    }
    const sent = await busy("chat", () => api.post(`/api/rooms/${state.room.code}/chat`, { text }));
    if (sent === undefined) {
      update(() => setDraft("chat", text));
      if (input && !input.value) input.value = text;
    }
  },
});

// The chat follows the newest message only while the reader is at the bottom. Scrolled up to
// read older messages, it stays put through every refresh, and new messages show a
// "New messages" button instead. (This state lives here, not in DOM attributes: every
// re-render resets those.) Every chat log on screen says how many messages it has (data-count): the
// game's chat and the chat with characters alike.
const pinned = new WeakMap(); // chat log element -> sticks to the newest message
const seenCounts = new WeakMap(); // chat log element -> how many messages it showed last time

const atEnd = (log) => log.scrollHeight - log.scrollTop - log.clientHeight < 32;

document.addEventListener("scroll", (event) => {
  const log = event.target;
  if (!(log instanceof Element) || !log.matches("[data-chat-log]")) return;
  const end = atEnd(log);
  pinned.set(log, end);
  if (end && state.ui.chatBelow) update((s) => { s.ui.chatBelow = false; });
}, true);

export function followChat() {
  let missed = false;
  let reading = false; // someone is scrolled up in a chat on screen
  document.querySelectorAll("[data-chat-log]").forEach((log) => {
    if (!log.clientHeight) return; // not on screen (the side rail on a phone)
    const count = Number(log.dataset.count) || 0;
    const before = seenCounts.get(log);
    seenCounts.set(log, count);
    if (pinned.get(log) !== false) {
      log.scrollTop = log.scrollHeight;
      pinned.set(log, true);
    } else {
      reading = true;
      if (before !== undefined && count > before) missed = true;
    }
  });
  if (missed && !state.ui.chatBelow) update((s) => { s.ui.chatBelow = true; });
  else if (!reading && state.ui.chatBelow) update((s) => { s.ui.chatBelow = false; });
}

export function pinChat() {
  document.querySelectorAll("[data-chat-log]").forEach((log) => {
    pinned.set(log, true);
    log.scrollTop = log.scrollHeight;
  });
  state.ui.chatBelow = false;
}

export { toast };
