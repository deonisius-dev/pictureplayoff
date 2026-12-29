// Shared building blocks for every screen.
import { cls, html, raw } from "./lib/html.js";
import { LANGUAGES, lang, languageInfo, t, tc, tp } from "./lib/i18n.js";
import { icon } from "./lib/icons.js";
import { musicOn } from "./lib/fx.js";
import { initials, inkOn, storage } from "./lib/util.js";
import { frameLook, lookKey, movesWithMusic } from "./motion.js";
import { conducting, hostControls, musicButton, musicProgress, mutedButton, playbackGoing, playbackNote } from "./music.js";
import { isBusy, state } from "./state.js";

export function phaseLabel(phase) {
  const labels = {
    lobby: t("Lobby"),
    preparing: t("Warm-up"),
    ready: t("Line-up"),
    topic: t("Topic"),
    drawing: t("Create"),
    voting: t("Vote"),
    results: t("Results"),
    final: t("Final"),
    closed: t("Closed"),
  };
  return labels[phase] || phase;
}

// The style library's themes are named after their files ("Games", "Movies & Animation"). A theme with a
// translation (in the "Content" section of a language file) shows it; any other keeps its name.
export const themeName = (name) => t(name);

// Style descriptions use **bold** headings; show them as tidy paragraphs.
export function richText(text) {
  const safe = String(text || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const withBold = safe.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  const parts = withBold.split(/\n+|(?=<strong>)/).map((part) => part.trim()).filter(Boolean);
  return raw(parts.map((part) => `<p>${part}</p>`).join(""));
}

// Co-champions and round winners: "Mira & Iris", "Mira, Iris & Bob".
export function joinNames(names) {
  if (names.length < 3) return names.join(t(" & "));
  return names.slice(0, -1).join(", ") + t(" & ") + names[names.length - 1];
}

export function playersById(room) {
  const map = new Map();
  for (const player of room?.players || []) map.set(player.id, player);
  return map;
}

// The crowned picture from static/img/icon.svg, whose painting happens to smile. The navy outline behind the
// crown parts it from the frame. Keep the two drawings the same.
const LOGO_CROWN = `<g fill="#0B1A45">
        <circle cx="224" cy="132" r="20"/><circle cx="300" cy="112" r="20"/><circle cx="376" cy="132" r="20"/>
        <path d="M232 188 224 132 267.4 152 300 112 332.6 152 376 132 368 188Z" stroke="#0B1A45" stroke-width="28"/>
      </g>
      <g fill="#FFB81C">
        <path d="M232 188 224 132 267.4 152 300 112 332.6 152 376 132 368 188Z" stroke="#FFB81C" stroke-width="14"/>
        <circle cx="224" cy="132" r="13"/><circle cx="300" cy="112" r="13"/><circle cx="376" cy="132" r="13"/>
      </g>`;
const LOGO_PICTURE = `<g transform="rotate(-5 256 303)">
    <rect x="112" y="172" width="288" height="262" rx="62.9" fill="#FFB81C"/>
    <rect x="148" y="208" width="216" height="190" rx="32.3" fill="#FFFFFF"/>
    <circle cx="219.3" cy="278.3" r="36.1" fill="#FF5A5F"/>
    <circle cx="303.5" cy="274.5" r="22.8" fill="#FFB81C"/>
    <path d="M182.9 336.2Q259.7 379.5 333.9 323.9A5.7 5.7 0 0 0 333.6 312.5Q259.2 359.5 182.2 307.8A14.2 14.2 0 0 0 182.9 336.2Z" fill="#4FC3FF"/>
    <g fill="none" stroke="#E59A00" stroke-width="7" stroke-linecap="round">
      <rect x="148" y="208" width="216" height="190" rx="32.3"/>
      <path d="M133.4 193.4 155.5 215.5M378.6 193.4 356.5 215.5M133.4 412.6 155.5 390.5M378.6 412.6 356.5 390.5"/>
    </g>
    <g transform="rotate(11 300 188)" stroke-linejoin="round">
      ${LOGO_CROWN}
    </g>
  </g>`;

// The game's logo, `size` pixels tall. In the page it goes without the icon's navy tile, cropped to the crowned
// picture, so it reads at small sizes and lines up with the words beside it; `tile` draws the whole icon, where it
// stands for the browser tab's.
export function logoMark(size = 40, { tile = false } = {}) {
  const [box, width, back] = tile
    ? ["0 0 512 512", size, `<rect width="512" height="512" rx="112" fill="#0B1A45"/>`]
    : ["102 85 308 360", Math.round((size * 308) / 360), ""];
  return raw(`<svg class="logo-mark" width="${width}" height="${size}" viewBox="${box}" aria-hidden="true">${back}${LOGO_PICTURE}</svg>`);
}

// The logo's crown alone, standing straight: a shared video's ending puts it on the picture (lib/ending.js).
export const crownMark = (width) => raw(`<svg width="${width}" height="${Math.round((width * 110) / 192)}" viewBox="204 92 192 110" stroke-linejoin="round">${LOGO_CROWN}</svg>`);

// The game's name in its title colors: Picture in white, Playoff in yellow (the scoreboard amber). Each word is a
// span of its own, so Home's big title can stack them.
export const wordmarkWords = () => raw('<span class="wordmark__picture">Picture</span><span class="wordmark__playoff">Playoff</span>');

export function logo({ link = true } = {}) {
  const inner = html`${logoMark(34)}<span class="wordmark wordmark--small">${wordmarkWords()}</span>`;
  return link ? html`<a class="logo" href="/" data-link aria-label="${t("PicturePlayoff home")}">${inner}</a>` : html`<span class="logo">${inner}</span>`;
}

// ------------------------------------------------------------------ topic decks
// The Starter decks come with the game, one per language (`deck.language`, a code). They're all called
// "Starter deck", so each one also shows its language, named in that language ("Русский") as the language
// menu does.
export function deckLanguage(deck) {
  const known = LANGUAGES.find((item) => item.code === deck.language);
  return known ? known.name : String(deck.language || "").toUpperCase();
}

export function deckLabel(deck) {
  return deck.starter ? `${deck.name} · ${deckLanguage(deck)}` : deck.name;
}

// The decks as Settings and the lobby list them: the Starter deck in the screen's language first, then the
// other Starter decks, then people's own decks.
export function sortedDecks(decks = state.topicDecks || []) {
  const rank = (deck) => (!deck.starter ? 2 : deck.language === lang() ? 0 : 1);
  return [...decks].sort((a, b) => rank(a) - rank(b));
}

// The same choice as a row of buttons, for the game menu on phones (where the top bar has no room).
export function languageButtons() {
  const active = languageInfo();
  return html`<div class="lang-row" role="group" aria-label="${t("Language")}">
      ${LANGUAGES.map((item) => html`<button type="button" class="${cls("lang-row__btn", item.code === active.code && "is-on")}" lang="${item.code}"
          aria-pressed="${item.code === active.code}" data-action="set-language" data-lang="${item.code}">${item.name}</button>`)}
    </div>`;
}

// The language menu in the top bars: the name of the language in use, written in that language ("Русский"),
// and every language by its name when it opens. Where the bar has no room for the name, the language's
// code stands in ("RU"). Each device picks its own, so everyone at the party can play in theirs.
export function languagePicker({ compact = false } = {}) {
  const active = languageInfo();
  const open = Boolean(state.ui.langOpen);
  return html`<div class="${cls("lang", compact && "lang--compact", open && "is-open")}" data-key="lang">
      <button type="button" class="lang__btn" data-action="toggle-language" aria-haspopup="true" aria-expanded="${open}"
        aria-label="${t("Language: {language}", { language: active.name })}" title="${t("Language")}">
        <span class="lang__code" aria-hidden="true">${active.code.toUpperCase()}</span><span class="lang__name">${active.name}</span>${icon("chevron", "lang__chev")}
      </button>
      ${open ? html`<ul class="lang__menu" role="menu" aria-label="${t("Language")}">
          ${LANGUAGES.map((item) => html`<li role="none" data-key="lang-${item.code}"><button type="button" role="menuitemradio" lang="${item.code}"
              aria-checked="${item.code === active.code}" class="${cls("lang__opt", item.code === active.code && "is-on")}"
              data-action="set-language" data-lang="${item.code}"><span>${item.name}</span>${item.code === active.code ? icon("check") : ""}</button></li>`)}
        </ul>` : ""}
    </div>`;
}

// Suggestions for an AI language box (the lobby's AI language, the chat with characters); any language can
// be typed in. The value is the English name (the AI prompts are in English); the hint next to it is in the
// viewer's language.
export function aiLanguages() {
  return [
    ["English", t("English")], ["Spanish", t("Spanish")], ["French", t("French")], ["German", t("German")],
    ["Italian", t("Italian")], ["Portuguese", t("Portuguese")], ["Dutch", t("Dutch")], ["Polish", t("Polish")],
    ["Ukrainian", t("Ukrainian")], ["Russian", t("Russian")], ["Czech", t("Czech")], ["Slovak", t("Slovak")],
    ["Romanian", t("Romanian")], ["Hungarian", t("Hungarian")], ["Greek", t("Greek")], ["Turkish", t("Turkish")],
    ["Swedish", t("Swedish")], ["Norwegian", t("Norwegian")], ["Danish", t("Danish")], ["Finnish", t("Finnish")],
    ["Hebrew", t("Hebrew")], ["Arabic", t("Arabic")], ["Hindi", t("Hindi")], ["Japanese", t("Japanese")],
    ["Korean", t("Korean")], ["Chinese", t("Chinese")], ["Vietnamese", t("Vietnamese")], ["Thai", t("Thai")],
    ["Indonesian", t("Indonesian")], ["Belarusian", t("Belarusian")], ["Serbian", t("Serbian")], ["Kazakh", t("Kazakh")],
    ["Armenian", t("Armenian")], ["Georgian", t("Georgian")], ["Persian", t("Persian")],
  ];
}

// An AI language in the viewer's own words when it's one of the suggestions: "Russian" shows as "Русский".
export function languageLabel(value) {
  return aiLanguages().find(([name]) => name.toLowerCase() === String(value).toLowerCase())?.[1] || value;
}

// A box for an AI language, with the suggestions under it. `attrs`: what the page does with the text (its
// data-bind and the like). Empty means each AI speaks the language its name is written in.
export function aiLanguageInput({ id, value, label, placeholder, max = 40, attrs = "", className = "" }) {
  return html`<input id="${id}" class="${cls("input", className)}" list="${id}-list" maxlength="${max}" autocomplete="off" enterkeyhint="done"
      value="${value}" aria-label="${label}" placeholder="${placeholder}" ${raw(attrs)}>
    <datalist id="${id}-list">${aiLanguages().map(([name, text]) => html`<option value="${name}">${text === name ? "" : text}</option>`)}</datalist>`;
}

// The AI characters a list offers (the AI characters page, Add AI player, the Lounge's Invite): everyone people made,
// and the ones that came with the game in the screen's language, else in English (CharacterService.listed does the
// same on the server). The others stay in state.characters, so an AI player in a game is always found there.
export function listedCharacters(list) {
  if (!list) return list;
  const sets = state.boot?.starterLanguages || [];
  const shown = sets.includes(lang()) ? lang() : "en";
  return list.filter((character) => !character.starter || character.language === shown);
}

// The lists of characters (the AI characters page, Add AI player) in two groups: the ones that come with the game
// first, in their own group that folds away, then the ones people made. The starter group stays as the reader left it
// on this device (open at first); while a search finds some of them, it's open whatever it was.
const STARTERS_OPEN = "startersOpen";

export function starterGroup({ count, body, lead = "", searching = false, heading = "h2" }) {
  const open = searching || storage.get(STARTERS_OPEN, true) !== false;
  const tag = raw(heading);
  // Another key while searching: morph never opens a <details>, so a search shows a new one, open.
  return html`<details class="char-group char-group--starters" data-key="${searching ? "starters-found" : "starters"}" ${open ? raw("open") : ""}
      ${searching ? "" : raw(`data-remember="${STARTERS_OPEN}"`)}>
      <summary class="char-group__head"><${tag} class="section-title">${t("Starter characters")} <span class="count">${count}</span></${tag}>${icon("next", "char-group__chev")}</summary>
      ${lead ? html`<p class="hint char-group__lead">${lead}</p>` : ""}
      ${body}
    </details>`;
}

export function ownGroup({ count, body, heading = "h2" }) {
  const tag = raw(heading);
  return html`<section class="char-group" data-key="own-characters">
      <div class="char-group__head"><${tag} class="section-title">${t("Your characters")} <span class="count">${count}</span></${tag}></div>
      ${body}
    </section>`;
}

// A <details> marked data-remember keeps whether it's open on this device. Its toggle event doesn't bubble, so
// this listens on the way down.
document.addEventListener("toggle", (event) => {
  const key = event.target?.dataset?.remember;
  if (key) storage.set(key, event.target.open);
}, true);

export function avatar(player, size = "md") {
  const color = player?.color || "#7C9CFF";
  const style = `--team:${color};--team-ink:${inkOn(color)}`;
  const label = player?.name || "";
  if (player?.avatarUrl) {
    return html`<span class="avatar avatar--${size}" style="${style}"><img src="${player.avatarUrl}" alt="" loading="lazy" decoding="async"></span>`;
  }
  return html`<span class="avatar avatar--${size} avatar--initials" style="${style}" aria-label="${label}">${initials(label)}</span>`;
}

export function tag(text, kind = "") {
  return html`<span class="${cls("tag", kind && `tag--${kind}`)}">${text}</span>`;
}

export function playerTags(player, room) {
  return [
    player.isMe ? tag(t("You"), "you") : null,
    player.isHost ? tag(t("Host")) : null,
    player.kind === "ai" ? tag(t("AI"), "ai") : null,
    player.role === "observer" ? tag(t("Commentator"), "booth") : null,
    player.left ? tag(t("Left"), "muted") : null,
  ];
}

// A lower-third name plate. `open` makes the face and name open the player card (portrait and bio),
// while `extra` (say, a remove button) stays a separate control: buttons can't nest.
export function plate(player, { meta = "", extra = "", compact = false, action = "", open = false } = {}) {
  const tagName = action ? "button" : "div";
  const attrs = action ? raw(` type="button" data-action="${action}" data-id="${player.id}"`) : "";
  const about = t("About {name}", { name: player.name });
  const face = html`${avatar(player, compact ? "sm" : "md")}
      <span class="plate__text">
        <span class="plate__name">${player.name}</span>
        ${meta ? html`<span class="plate__meta">${meta}</span>` : ""}
      </span>`;
  return html`<${raw(tagName)} class="${cls("plate", compact && "plate--compact", open && "plate--open", player.left && "is-left")}" style="--team:${player.color}"${attrs}>
      <span class="plate__bar"></span>
      ${open ? html`<button type="button" class="plate__open" data-action="player-card" data-id="${player.id}" aria-label="${about}" title="${about}">${face}</button>` : face}
      ${extra}
    </${raw(tagName)}>`;
}

export function spinner(label = "") {
  return html`<span class="spinner" role="status" aria-label="${label || t("Working")}"></span>`;
}

// `note` is a short line under the label. `blocked`: the button can't do its job yet. It looks switched off
// and its note says why, but a tap still works: its action shows the reader what to do first (show-blocker).
export function button({ label, action, kind = "primary", iconName = "", busyKey = "", disabled = false, blocked = false, note = "", data = {}, big = false, block = false, type = "button", title = "" }) {
  const busyNow = busyKey && isBusy(busyKey);
  const dataAttrs = raw(Object.entries(data).map(([key, value]) => ` data-${key}="${String(value).replace(/"/g, "&quot;")}"`).join(""));
  const text = note ? html`<span class="btn__stack"><span>${label}</span><small class="btn__note">${note}</small></span>` : html`<span>${label}</span>`;
  return html`<button type="${type}" class="${cls("btn", `btn--${kind}`, big && "btn--big", block && "btn--block", busyNow && "is-busy", blocked && "btn--blocked", note && "btn--noted")}"
      ${action ? raw(`data-action="${action}"`) : ""}${dataAttrs} ${disabled || busyNow ? raw("disabled") : ""} ${blocked ? raw('aria-disabled="true"') : ""} ${title ? html`title="${title}"` : ""}>
      ${busyNow ? spinner() : iconName ? icon(iconName) : ""}${text}
    </button>`;
}

// A link to the setup page for a company (/setup/<company>; none: the one chosen for pictures), which leads back to
// `back` when it's done. `have`: it opens at "Paste your key". Only the computer running the game sets up keys:
// anywhere else the link points to Settings, which says so.
const SETUP_NAMES = { google: "Google", openai: "OpenAI", xai: "xAI", elevenlabs: "ElevenLabs" };
export function setupLink(company = "", { label = "", kind = "ghost", back = "", have = false, iconName = "key", big = false, block = false } = {}) {
  if (!state.boot?.isAdmin) return html`<a class="text-btn" href="/settings/ai" data-link>${icon("gear")} ${t("Open Settings")}</a>`;
  const query = [back ? `back=${encodeURIComponent(back)}` : "", have ? "have=1" : ""].filter(Boolean).join("&");
  const href = `/setup${company ? `/${company}` : ""}${query ? `?${query}` : ""}`;
  const name = SETUP_NAMES[company];
  return html`<a class="${cls("btn", `btn--${kind}`, big && "btn--big", block && "btn--block")}" href="${href}" data-link>${icon(iconName)}<span>${label || (name ? t("Set up {name}", { name }) : t("Set up AI"))}</span></a>`;
}

// A key the game needs that has stopped working: what the last request or check of it found (providers.checks), for
// the companies in `used`. Only problems the person has to fix at the company ("standing": a wrong or deleted key, no
// money left, a limit…), the companies for text and pictures first.
export function keyTrouble(used) {
  const checks = state.boot?.providers?.checks || {};
  for (const company of new Set(used.filter(Boolean))) {
    const check = checks[company];
    if (check && !check.ok && check.standing) return { company, ...check };
  }
  return null;
}

export function iconButton(name, action, label, data = {}, extraClass = "") {
  const dataAttrs = raw(Object.entries(data).map(([key, value]) => ` data-${key}="${String(value)}"`).join(""));
  return html`<button type="button" class="${cls("btn btn--icon", extraClass)}" data-action="${action}"${dataAttrs} aria-label="${label}" title="${label}">${icon(name)}</button>`;
}

// kind: info, ok, warn or error.
export function notice(kind, text, extra = "") {
  const iconName = kind === "error" || kind === "warn" ? "warn" : kind === "ok" ? "check" : "info";
  return html`<div class="notice notice--${kind}" role="${kind === "error" ? "alert" : "status"}">${icon(iconName)}<div class="notice__text">${text}${extra}</div></div>`;
}

export function empty(iconName, title, text, actionMarkup = "") {
  return html`<div class="empty">
      <span class="empty__icon">${icon(iconName)}</span>
      <h3 class="empty__title">${title}</h3>
      ${text ? html`<p class="empty__text">${text}</p>` : ""}
      ${actionMarkup}
    </div>`;
}

export function toggle({ name, checked, label, hint = "", disabled = false, action = "toggle-option", className = "" }) {
  return html`<label class="${cls("toggle", className, disabled && "is-disabled")}">
      <input type="checkbox" data-change="${action}" data-name="${name}" ${checked ? raw("checked") : ""} ${disabled ? raw("disabled") : ""}>
      <span class="toggle__ui" aria-hidden="true"></span>
      <span class="toggle__text"><span class="toggle__label">${label}</span>${hint ? html`<span class="toggle__hint">${hint}</span>` : ""}</span>
    </label>`;
}

// A section folded into one line: its name and current value, opened with a tap. The browser keeps it
// open or shut (morph never touches <details open>), so `open` only sets how it starts; `key` keeps
// each one matched to its own element across renders.
// `changed`: a setting that isn't at its default (the lobby marks those: a new game starts with the host's last
// settings). `iconName`: the setting's icon before its name (the lobby's game settings), which then carries that mark.
export function fold({ key, label, value = "", body, open = false, className = "", changed = false, iconName = "" }) {
  return html`<details class="${cls("fold", changed && "fold--changed", className)}" data-key="fold-${key}" ${open ? raw("open") : ""}>
      <summary class="fold__head">${iconName ? settingIcon(iconName, changed) : ""}<span class="fold__label">${changed && !iconName ? changedMark() : ""}${label}</span>${value ? html`<span class="fold__value">${value}</span>` : ""}${icon("next", "fold__chev")}</summary>
      <div class="fold__body">${body}</div>
    </details>`;
}

// The dot before a setting that isn't at its default.
export function changedMark() {
  return html`<span class="changed-dot" role="img" aria-label="${t("Not the default")}" title="${t("Not the default")}"></span>`;
}

// A game setting's icon, in a small tile before its name. A setting that isn't at its default has the dot on the tile.
export function settingIcon(iconName, changed = false) {
  return html`<span class="${cls("setting-icon", changed && "is-changed")}">${icon(iconName)}${changed ? changedMark() : ""}</span>`;
}

// A few options side by side, one of them picked: a tap runs `action` with the setting's name and the option's value.
// `options`: [value, label] each.
export function choiceSeg({ name, label, options, value, action }) {
  return html`<div class="seg seg--small seg--choice" role="radiogroup" aria-label="${label}">
      ${options.map(([id, text]) => html`<button type="button" role="radio" aria-checked="${String(value === id)}" data-key="${name}-${id}"
          class="${cls("seg__opt", value === id && "is-on")}" data-action="${action}" data-name="${name}" data-value="${id}">${text}</button>`)}
    </div>`;
}

// How much the AI characters talk in the chat: one setting for every AI player in a game (the lobby's AI players), and
// one for everyone in the Lounge. The server's director (ai/chatter.py) follows it.
export const chattinessOptions = () => [["quiet", t("Quiet")], ["normal", tc("chattiness", "Normal")], ["chatty", t("Chatty")]];

export function chattinessHint(value) {
  if (value === "quiet") return t("They answer when someone writes or names them, and rarely speak up on their own.");
  if (value === "chatty") return t("They talk a lot, among themselves too, and their messages run a little longer.");
  return t("They join in now and then, and keep the chat going when it's quiet.");
}

export function stepper({ value, min, max, action, label }) {
  return html`<div class="stepper" role="group" aria-label="${label}">
      <button type="button" class="stepper__btn" data-action="${action}" data-delta="-1" ${value <= min ? raw("disabled") : ""} aria-label="${t("Fewer")}">${icon("minus")}</button>
      <span class="stepper__value led">${value}</span>
      <button type="button" class="stepper__btn" data-action="${action}" data-delta="1" ${value >= max ? raw("disabled") : ""} aria-label="${t("More")}">${icon("plus")}</button>
    </div>`;
}

// Who voted for a picture: each voter's name with a dot in their team color. `names: false` keeps the
// dots alone, for the big screen's small pictures.
export function voteDots(voterIds, byId, { names = true } = {}) {
  if (!voterIds?.length) return html`<span class="dots dots--empty">${t("No votes")}</span>`;
  const label = tp("{count} vote", "{count} votes", voterIds.length);
  if (!names) {
    return html`<span class="dots" aria-label="${label}">${voterIds.map((id, index) => {
      const voter = byId.get(id);
      return html`<span class="dot" style="--team:${voter?.color || "#9FB2DE"};--i:${index}" title="${voter?.name || ""}"></span>`;
    })}</span>`;
  }
  return html`<span class="voters" role="list" aria-label="${label}">${icon("ballot", "voters__icon")}${voterIds.map((id, index) => {
    const voter = byId.get(id);
    return html`<span class="voters__chip" role="listitem" style="--team:${voter?.color || "#9FB2DE"};--i:${index}"><span class="dot"></span><span class="voters__name">${voter?.name || "?"}</span></span>`;
  })}</span>`;
}

// Under a finished picture: who made it, then who voted for it.
export function picFoot(sub, byId, { names = true } = {}) {
  const author = byId.get(sub.playerId);
  return html`<div class="${cls("pic-foot", names && "pic-foot--names")}">${author ? html`<span class="pic-foot__author" style="--team:${author.color}">${avatar(author, "xs")}${author.name}</span>` : ""}${voteDots(sub.voterIds, byId, { names })}</div>`;
}

// Under a round's winning picture: the winner, big, with their win and the votes, then who voted for it.
export function winnerFoot(sub, byId) {
  const author = byId.get(sub.playerId);
  return html`<div class="pic-foot pic-foot--names pic-foot--win">
      ${author ? html`<span class="pic-foot__winner" style="--team:${author.color}">${avatar(author, "md")}
        <span class="pic-foot__winner-text"><strong class="pic-foot__winner-name">${author.name}</strong>
          <span class="pic-foot__winner-meta"><strong>${t("+1 win")}</strong> · ${tp("{count} vote", "{count} votes", sub.votes || 0)}</span></span>
      </span>` : ""}
      ${voteDots(sub.voterIds, byId)}
    </div>`;
}

// A round's highlight video that couldn't be made: says so, with the reason underneath.
export function videoFailed(error) {
  return notice("warn", html`<strong class="video-failed__title">${t("The highlight video couldn't be made")}</strong>
    ${error ? html`<span class="video-failed__error">${error}</span>` : ""}`);
}

// The address other devices open this server at: "localhost" only works on this computer, so it's swapped for its
// network address (any other address in the bar already works), and a public address set for the server wins.
export function shareBase() {
  const { hostname, origin } = window.location;
  const loopback = hostname === "localhost" || hostname === "127.0.0.1" || hostname === "[::1]";
  return state.boot?.publicUrl || (loopback ? state.boot?.lanUrls?.[0] : "") || origin;
}

// Players join over this computer's network (no public address set): the invite says they must be on its Wi-Fi.
export function sameWifiOnly() {
  return !state.boot?.publicUrl;
}

export function qrImage(url, size = 220) {
  if (!url) return "";
  return html`<img class="qr" src="/api/qr.svg?text=${encodeURIComponent(url)}" width="${size}" height="${size}" alt="${t("QR code that opens {url}", { url })}">`;
}

// ------------------------------------------------------------------ scorebug
export function scorebug(room, { tools = "" } = {}) {
  const round = room.round;
  const phase = room.phase;
  const live = ["topic", "drawing", "voting"].includes(phase);
  const roundNumber = round ? round.number : 0;
  const rounds = tp("{count} round", "{count} rounds", room.totalRounds);
  return html`<header class="scorebug" data-key="scorebug" style="--rounds:${room.totalRounds}">
      <a class="scorebug__home" href="/" data-link title="${t("Go to the home page. You stay in this game.")}">${logoMark(26)}<span>${tc("button", "Home")}</span></a>
      ${roundNumber ? html`<div class="scorebug__round" aria-label="${t("Round {number} of {total}", { number: roundNumber, total: room.totalRounds })}">
        <span class="scorebug__r led">${roundNumber}</span>
        <span class="scorebug__of">${t("of {total}", { total: room.totalRounds })}</span>
      </div>` : html`<div class="scorebug__round scorebug__round--rounds" aria-label="${rounds}">
        <span class="scorebug__of">${rounds}</span>
      </div>`}
      <div class="scorebug__phase">
        ${live ? html`<span class="live-dot" aria-hidden="true"></span>` : ""}
        <span class="scorebug__label">${phaseLabel(phase)}</span>
      </div>
      <div class="scorebug__tools">${tools}</div>
      ${progressStrip(room)}
    </header>`;
}

const DONE_STATES = new Set(["submitted", "voted", "ready", "skipped"]);

export function progressStrip(room) {
  if (!["drawing", "voting", "preparing"].includes(room.phase)) return "";
  const relevant = room.phase === "preparing"
    ? room.players.filter((p) => p.kind === "ai" && !p.left)
    : room.players.filter((p) => p.role === "contestant" && !p.left && (room.phase !== "voting" || p.state !== "waiting"));
  if (!relevant.length) return "";
  return html`<div class="progress-strip" aria-hidden="true">${relevant.map((p) => html`<span
      class="${cls("progress-strip__seg", DONE_STATES.has(p.state) && "is-done", ["generating", "composing", "working"].includes(p.state) && "is-working")}"
      style="--team:${p.color}" data-key="seg-${p.id}"></span>`)}</div>`;
}

// ---------------------------------------------------------------- scoreboard
export function standings(room, { title = t("Scoreboard"), limit = 0, cards = false } = {}) {
  const byId = playersById(room);
  let rows = room.standings || [];
  if (limit) rows = rows.slice(0, limit);
  const leaderScore = rows[0]?.score || 0;
  return html`<section class="scoreboard" aria-label="${title}">
      <h3 class="scoreboard__title">${title}</h3>
      <ol class="scoreboard__rows">
        ${rows.map((row) => {
          const player = byId.get(row.playerId);
          if (!player) return "";
          const leader = leaderScore > 0 && row.score === leaderScore;
          return html`<li class="${cls("scoreboard__row", leader && "is-leader", player.left && "is-left")}" style="--team:${player.color}" data-key="sb-${player.id}">
              <span class="scoreboard__rank">${row.rank}</span>
              ${playerLink(player, html`${avatar(player, "sm")}<span class="scoreboard__name">${player.name}${player.isMe ? html` <span class="scoreboard__you">${t("(you)")}</span>` : ""}</span>`, cards, "scoreboard__who")}
              <span class="scoreboard__votes" title="${t("Votes received")}">${row.votesReceived}<small> ${tp("vote", "votes", row.votesReceived)}</small></span>
              <span class="scoreboard__wins led" title="${t("Round wins")}">${row.score}</span>
            </li>`;
        })}
      </ol>
    </section>`;
}

// The scoreboard as one row under the top bar, so the chat keeps the whole side rail.
export function scoreStrip(room) {
  const byId = playersById(room);
  const rows = room.standings || [];
  if (!rows.length) return "";
  const leaderScore = rows[0]?.score || 0;
  return html`<section class="scorestrip" data-key="scorestrip" aria-label="${t("Scoreboard")}">
      <h2 class="scorestrip__title">${icon("trophy")}<span>${t("Scores")}</span></h2>
      <ol class="scorestrip__list">${rows.map((row) => {
        const player = byId.get(row.playerId);
        if (!player) return "";
        const leader = leaderScore > 0 && row.score === leaderScore;
        const wins = tp("{count} round win", "{count} round wins", row.score);
        const votes = tp("{count} vote", "{count} votes", row.votesReceived);
        return html`<li class="${cls("scorestrip__item", leader && "is-leader", player.left && "is-left", player.isMe && "is-me")}" style="--team:${player.color}" data-key="ss-${player.id}">
            <button type="button" class="scorestrip__btn" data-action="player-card" data-id="${player.id}"
              title="${t("{name}: {wins}, {votes}", { name: player.name, wins, votes })}">
              <span class="scorestrip__rank">${row.rank}</span>
              ${avatar(player, "sm")}
              <span class="scorestrip__text"><span class="scorestrip__name">${player.name}</span><small>${votes}</small></span>
              <span class="scorestrip__wins led" aria-label="${wins}">${row.score}</span>
            </button>
          </li>`;
      })}</ol>
    </section>`;
}

// A player's face and name that open their player card when tapped.
export function playerLink(player, inner, clickable = true, className = "") {
  if (!clickable || !player) return html`<span class="${cls("player-link", className)}">${inner}</span>`;
  const about = t("About {name}", { name: player.name });
  return html`<button type="button" class="${cls("player-link player-link--btn", className)}" data-action="player-card" data-id="${player.id}"
      aria-label="${about}" title="${about}">${inner}</button>`;
}

// ------------------------------------------------------------------ pictures
// Every picture has a 560px thumbnail and a 1600px display copy. `srcset` lets the browser pick the
// sharpest one the space and the screen need, so big tiles on laptops and TVs never show a blurry thumb.
// `sizes` says how wide the picture is drawn; the default fits the game's grids.
export const GRID_SIZES = "(min-width: 1100px) 40vw, (min-width: 640px) 50vw, 100vw";

export function pictureAttrs(item, sizes = GRID_SIZES) {
  const thumb = item.thumbUrl || item.displayUrl || item.imageUrl || "";
  const display = item.displayUrl || item.imageUrl || thumb;
  if (!thumb || thumb === display || sizes === "full") return html`src="${display}"`;
  return html`src="${thumb}" srcset="${thumb} 560w, ${display} 1600w" sizes="${sizes}"`;
}

// A big picture (`size: "hero"`) gets an element of its own, never the one a grid showed it in: an <img>
// that loses its srcset keeps the size that srcset gave it, and a hero is sized by its picture.
export function picture(item, { index = 0, group = "", number = null, mine = false, winner = false, selected = false, footer = "", size = "", sizes = GRID_SIZES } = {}) {
  const hero = size === "hero";
  return html`<figure class="${cls("bezel", winner && "bezel--winner", mine && "bezel--mine", selected && "bezel--selected", size && `bezel--${size}`)}" data-key="${hero ? "hero" : "pic"}-${item.id}">
      <button type="button" class="bezel__open" data-action="lightbox" data-group="${group}" data-index="${index}" aria-label="${number ? t("Open picture {number} full screen", { number }) : t("Open picture full screen")}">
        <img ${pictureAttrs(item, hero ? "full" : sizes)} alt="${number ? t("Picture {number}", { number }) : t("Picture")}" loading="${hero ? "eager" : "lazy"}" decoding="async">
      </button>
      ${number ? html`<span class="bezel__number led">${number}</span>` : ""}
      ${mine ? html`<span class="bezel__flag">${t("Yours")}</span>` : ""}
      ${winner ? html`<span class="bezel__flag bezel__flag--win">${icon("crown")} ${t("Winner")}</span>` : ""}
      ${footer ? html`<figcaption class="bezel__foot">${footer}</figcaption>` : ""}
    </figure>`;
}

// --------------------------------------------------------------- descriptions
// Where each chosen person's name appears in a description, so it can be highlighted.
// A name matches as a whole word, ignoring case. A short ending may follow it ("Бориса"), and
// names ending in "а" or "я" may change that letter ("Анну", "Анной", "Катей"), but a longer word
// that merely starts with the name doesn't count ("Annabel" isn't "Anna"). Chinese, Japanese and Korean are
// written without spaces, so their letters never join a name's word ("小明在月球上", "我和Mira").
export function nameRanges(text, names) {
  const ranges = [];
  const letter = /[\p{L}\p{N}]/u;
  const unspaced = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/u;
  const wordChar = (char) => letter.test(char) && !unspaced.test(char);
  const escape = (value) => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const find = (stem, minEnding) => {
    for (const match of text.matchAll(new RegExp(escape(stem), "giu"))) {
      const start = match.index;
      const end = start + match[0].length;
      if (start > 0 && wordChar(text[start - 1])) continue;
      let ending = 0;
      while (end + ending < text.length && wordChar(text[end + ending])) ending += 1;
      if (ending >= minEnding && ending <= 2) ranges.push([start, end + ending]);
    }
  };
  for (const name of names.map((n) => n.trim()).filter(Boolean)) {
    find(name, 0);
    if (name.length > 2 && /[аяАЯ]$/.test(name)) find(name.slice(0, -1), 1);
  }
  ranges.sort((a, b) => a[0] - b[0] || b[1] - a[1]);
  const merged = [];
  for (const range of ranges) {
    const last = merged[merged.length - 1];
    if (last && range[0] < last[1]) last[1] = Math.max(last[1], range[1]);
    else merged.push([...range]);
  }
  return merged;
}

// The description text with the chosen people's names marked. It sits behind the (transparent)
// text box, letter for letter, so the marks show up under the names as you type.
export function highlightedText(text, ranges) {
  const parts = [];
  let at = 0;
  for (const [start, end] of ranges) {
    parts.push(text.slice(at, start), html`<mark>${text.slice(start, end)}</mark>`);
    at = end;
  }
  parts.push(text.slice(at), "\n");
  return parts;
}

// ------------------------------------------------------------- people chips
// How many people one picture can have: as many as the image model picked in Settings takes images (each
// person brings one photo: game/pictures.py leaves out a style's reference pictures first). The server
// sends it with the providers, so it follows Settings.
export function maxPeople() {
  return state.boot?.providers?.image?.maxPeople || 16;
}

// Why nobody else fits: the picture already has as many people as it can.
export function tooManyPeople() {
  return tp("One picture can have up to {count} person. Tap a face you picked to take that person out.",
    "One picture can have up to {count} people. Tap a face you picked to take that person out.", maxPeople());
}

// The faces to tap into a picture (the game's composer and the Lounge). In a game the AI players are among
// them (`person.ai`), with their portraits. Once a picture has as many people as it can, the other faces look
// switched off but stay tappable: the action then says why (tooManyPeople).
export function personChips(people, chosen, { action, key }) {
  const selected = new Set(chosen);
  const full = chosen.length >= maxPeople();
  return html`<div class="chip-row">${people.map((person) => {
      const on = selected.has(person.name);
      return html`<button type="button" class="${cls("chip chip--person", on && "is-on", full && !on && "is-full")}" data-action="${action}"
          data-name="${person.name}" aria-pressed="${on}" aria-disabled="${full && !on}" data-key="${key}-${person.id}">
          <img src="${person.frontUrl}" alt="">${person.name}${person.ai ? html`<span class="chip__ai">${t("AI")}</span>` : ""}</button>`;
    })}</div>`;
}

// ------------------------------------------------------------------- sheets
// `help`: the action of a Help button beside the close button (a sheet that explains this one). A sheet with
// `back` in its state (state.ui.sheet.back) goes back to that sheet when it's closed (main.js). `key` and `className`:
// for a sheet that opens over the others (share.js).
export function sheetFrame({ title, body, foot = "", wide = false, full = false, label = "", help = "", key = "sheet", className = "" }) {
  return html`<div class="${cls("sheet", full && "sheet--full", className)}" data-key="${key}" role="dialog" aria-modal="true" aria-label="${label || title}">
      <div class="sheet__backdrop" data-action="close-sheet"></div>
      <div class="${cls("sheet__panel", wide && "sheet__panel--wide", full && "sheet__panel--full")}">
        <div class="sheet__head">
          <h2 class="sheet__title">${title}</h2>
          ${help ? html`<button type="button" class="text-btn sheet__help" data-action="${help}" aria-haspopup="dialog">${icon("help")}<span>${t("Help")}</span></button>` : ""}
          ${iconButton("close", "close-sheet", t("Close"))}
        </div>
        <div class="sheet__body">${body}</div>
        ${foot ? html`<div class="sheet__foot">${foot}</div>` : ""}
      </div>
    </div>`;
}

// ------------------------------------------------------------------ lightbox
let lightboxResolver = () => [];

export function setLightboxResolver(fn) {
  lightboxResolver = fn;
}

export function lightboxItems() {
  const box = state.ui.lightbox;
  return box ? lightboxResolver(box.group) || [] : [];
}

// The picture viewer. Items with a story (who made it, what they said, the prompt) set
// `side: true`: on laptops that text sits in a column on the left so the picture gets the rest of the
// screen. On phones it sits under the picture. Large screens also get arrows beside the picture.
// The Full screen button (or a tap on the picture) shows the picture alone, edge to edge, at full
// resolution; a tap on it, the close button or Esc goes back.
// The "show" group is the slideshow players get while they wait (screens/pastime.js): the same viewer,
// playing by itself. It has Pause and Play instead of a count and a download, a line that fills until the
// next picture, and each picture fades in over the one before (`box.from`, kept on screen under it).
// A picture with music (music.js) plays it while it's open, except in the slideshow: its button pauses it. The
// "playback" group is the host's Play all with music during the vote: the ballot full screen on every player's
// screen, each picture with its music (which plays on the host's device).
// An item with a `videoUrl` (the Gallery's movies) is a video: it plays with its own controls (full screen among
// them), its picture as its poster, and the download is the video.
// A picture with music moves with it while it plays (motion.js), in a frame of its own shape (pictureFrame).
// An item with `share` ({ id, topic, won, people, page }) can be shared (share.js): every finished round's pictures and
// movies, and the Lounge's. The ballot's and your own picture before the vote have none.
export const SLIDE_MS = 5000; // how long the slideshow stays on a picture

// A picture that moves with its music sits in a frame of its own shape, drawn once the picture has loaded and its
// shape is known (until then, the picture alone, sized as ever): the camera moves inside the frame, so the picture
// never leaves its place. A second copy of it (`src`) lies on top, out of sight until a shot dissolves into the next.
// `img` is the picture's markup, with data-look (motion.js measures it by that: lookFor).
const lookFor = (item, group) => (movesWithMusic(item, group) ? lookKey(item) : "");

function pictureFrame(item, group, img, src) {
  if (!movesWithMusic(item, group)) return img;
  const look = frameLook(item, group);
  return html`<div class="${cls("lightbox__frame", look && "is-framed")}" data-key="lbf-${item.id}"
      style="${look ? `--ratio:${look.ratio.toFixed(5)};--natural:${look.width}px` : ""}">${img}${look
        ? html`<img class="lightbox__twin" src="${src}" alt="" data-key="lbt-${item.id}">` : ""}</div>`;
}

export function lightbox() {
  const box = state.ui.lightbox;
  const items = lightboxItems();
  if (!box || !items.length) return "";
  const index = Math.min(box.index, items.length - 1);
  const item = items[index];
  const count = items.length;
  if (box.group === "playback") return playback(item, index, count);
  const video = Boolean(item.videoUrl);
  const full = Boolean(box.full) && !video;
  const show = box.group === "show";
  const playing = show && Boolean(box.playing);
  const bar = !full && (item.caption || item.actions);
  // A slideshow keeps to the 1600px copy, full screen too: a new original every few seconds (several
  // megabytes each) is too much for a phone on Wi-Fi.
  const src = full && !show ? item.imageUrl || item.displayUrl : item.displayUrl || item.imageUrl;
  const before = show && Number.isInteger(box.from) && box.from !== index ? items[box.from] : null;
  const framed = !video && Boolean(frameLook(item, box.group)); // the picture fills its frame: a tap beside it counts
  return html`<div class="${cls("lightbox", show && "lightbox--show", video && "lightbox--video", bar && "has-bar", bar && item.side && "has-side", full && "is-full")}" data-key="lightbox" role="dialog" aria-modal="true"
      aria-label="${show ? t("Slideshow") : video ? t("Movie viewer") : t("Picture viewer")}" data-swipe="lightbox">
      ${full ? html`<div class="lightbox__exit" data-key="lb-exit">
          <button type="button" class="btn lightbox__exit-btn" data-action="lightbox-full" aria-label="${t("Exit full screen")}">${icon("shrink")}<span>${t("Exit full screen")}</span></button>
        </div>
        <p class="lightbox__hint" data-key="lb-hint">${t("Tap the picture or press Esc to go back")}</p>`
      : html`<div class="lightbox__top" data-key="lb-top">
        <div class="lightbox__nav">
          ${show ? html`<button type="button" class="btn btn--ghost lightbox__play" data-action="show-toggle" aria-pressed="${playing}"
              title="${playing ? t("Pause the slideshow") : t("Play the slideshow")}">${icon(playing ? "pause" : "play")}<span>${playing ? t("Pause") : tc("slideshow", "Play")}</span></button>` : ""}
          ${count > 1 ? html`${iconButton("back", "lightbox-step", t("Previous picture"), { delta: -1 }, "lightbox__step")}
            ${show ? "" : html`<span class="lightbox__count">${index + 1} / ${count}</span>`}
            ${iconButton("next", "lightbox-step", t("Next picture"), { delta: 1 }, "lightbox__step")}` : ""}
        </div>
        <div class="lightbox__tools">
          ${show ? "" : musicButton(item)}
          ${video ? "" : html`<button type="button" class="btn btn--ghost lightbox__full" data-action="lightbox-full" title="${t("See the picture full screen")}">${icon("zoom")}<span>${t("Full screen")}</span></button>`}
          ${show ? "" : html`${item.share ? html`<button type="button" class="btn btn--primary lightbox__share" data-action="share-open" title="${t("Share it with friends or post it")}">${icon("share")}<span>${t("Share")}</span></button>` : ""}
            <a class="${cls("btn btn--icon", item.share && "lightbox__download")}" href="${item.videoUrl || item.imageUrl || item.displayUrl}" download aria-label="${video ? t("Download video") : t("Download picture")}" title="${t("Download")}">${icon("download")}</a>`}
          ${iconButton("close", "close-lightbox", t("Close"))}
        </div>
        ${playing && count > 1 ? html`<span class="lightbox__progress" aria-hidden="true"><span class="lightbox__progress-fill" data-key="bar-${box.at}" style="animation-duration:${SLIDE_MS}ms"></span></span>` : ""}
      </div>`}
      <div class="lightbox__stage" data-key="lb-stage"${full && framed ? raw(' data-action="lightbox-full"') : ""}>
        ${count > 1 ? iconButton("back", "lightbox-step", t("Previous picture"), { delta: -1 }, "lightbox__arrow lightbox__arrow--prev") : ""}
        ${before ? html`<img class="lightbox__img lightbox__img--under" src="${before.displayUrl || before.imageUrl}" alt="" data-key="lb-${before.id}">` : ""}
        ${video ? html`<video class="lightbox__img lightbox__video" src="${item.videoUrl}" poster="${item.displayUrl || item.imageUrl || ""}" controls autoplay playsinline
            preload="auto" aria-label="${item.alt || t("Highlight video")}" data-key="lbv-${item.id}" data-morph-skip="${item.videoUrl}"></video>
            ${pipCover(item.videoUrl, item.displayUrl || item.imageUrl)}`
          : pictureFrame(item, box.group, html`<img class="lightbox__img" src="${src}" alt="${item.alt || t("Picture")}" data-key="lb-${item.id}" data-action="lightbox-full"
          title="${full ? t("Tap to go back") : t("Tap to see it full screen")}" data-look="${lookFor(item, box.group)}">`, src)}
        ${count > 1 ? iconButton("next", "lightbox-step", t("Next picture"), { delta: 1 }, "lightbox__arrow lightbox__arrow--next") : ""}
      </div>
      ${bar ? html`<div class="lightbox__bar" data-key="lb-bar">${item.caption || ""}${item.actions ? html`<div class="lightbox__actions">${item.actions}</div>` : ""}</div>` : ""}
    </div>`;
}

// ------------------------------------------------------------ highlight videos
// A round's highlight video, with the winning picture it was made from as its poster: the results' card and the
// Gallery's round. (The Gallery's Movies play in the picture viewer.)
export function videoPlayer(url, poster = "") {
  return html`<div class="video-player" data-key="vp-${url}">
      <video controls playsinline preload="metadata" src="${url}" poster="${poster}" aria-label="${t("Highlight video")}" data-morph-skip="${url}"></video>
      ${pipCover(url, poster)}
    </div>`;
}

// A video moved to picture-in-picture (with the browser's own button) leaves only a dark box where it played. Its
// place shows the winning picture instead, says where the video went, and brings it back with a tap (main.js follows
// the browser's events: state.ui.pip is the address of the video in picture-in-picture).
export function pipCover(url, poster = "") {
  if (!url || state.ui.pip !== url) return "";
  return html`<div class="pip-cover" data-key="pip-${url}">
      ${poster ? html`<img class="pip-cover__img" src="${poster}" alt="">` : ""}
      <div class="pip-cover__note" role="status">${icon("pip")}<p>${t("Playing in picture-in-picture")}</p>
        <button type="button" class="btn btn--ghost" data-action="pip-back">${t("Play it here")}</button></div>
    </div>`;
}

// The host's Play all with music: one ballot picture after another, edge to edge, on every player's screen at once,
// and nothing that says whose it is. The host runs it: a tap on the picture (or Space) pauses it, the arrows step
// through it, and the close button ends it, for everyone. Everyone else watches, and hears the music on the host's
// device. The line under the top bar fills until the next picture.
function playback(item, index, count) {
  const host = hostControls();
  const going = playbackGoing(item);
  const label = going ? t("Pause") : tc("audio", "Play");
  const muted = host && conducting() && item.musicUrl && !musicOn();
  const framed = Boolean(frameLook(item, "playback")); // a tap beside the picture counts as one on it
  return html`<div class="${cls("lightbox lightbox--playback", !host && "lightbox--watching")}" data-key="lightbox" role="dialog" aria-modal="true"
      aria-label="${t("The pictures with their music")}" data-swipe="lightbox">
      <div class="lightbox__top" data-key="lb-top">
        <div class="lightbox__nav">
          <span class="lightbox__pic-num led">#${item.number}</span>
          <span class="lightbox__count">${index + 1} / ${count}</span>
        </div>
        <div class="lightbox__tools">
          ${host ? html`${muted ? mutedButton() : ""}
            <button type="button" class="btn btn--ghost lightbox__play" data-action="music-toggle" aria-pressed="${String(going)}"
              title="${going ? t("Pause the music") : t("Play the music")}">${icon(going ? "pause" : "play")}<span>${label}</span></button>
            ${count > 1 ? iconButton("next", "lightbox-step", t("Next picture"), { delta: 1 }, "lightbox__step") : ""}
            ${iconButton("close", "playback-stop", t("Stop it for everyone"))}` : playbackNote()}
        </div>
        ${musicProgress(item)}
      </div>
      <div class="lightbox__stage" data-key="lb-stage"${host && framed ? raw(' data-action="music-toggle"') : ""}>
        ${host && count > 1 ? iconButton("back", "lightbox-step", t("Previous picture"), { delta: -1 }, "lightbox__arrow lightbox__arrow--prev") : ""}
        ${pictureFrame(item, "playback", host ? html`<img class="lightbox__img" src="${item.displayUrl || item.imageUrl}" alt="${t("Picture {number}", { number: item.number })}"
            data-key="lb-${item.id}" data-action="music-toggle" title="${going ? t("Tap to pause") : t("Tap to play")}" data-look="${lookFor(item, "playback")}">`
          : html`<img class="lightbox__img" src="${item.displayUrl || item.imageUrl}" alt="${t("Picture {number}", { number: item.number })}" data-key="lb-${item.id}" data-look="${lookFor(item, "playback")}">`,
          item.displayUrl || item.imageUrl)}
        ${host && count > 1 ? iconButton("next", "lightbox-step", t("Next picture"), { delta: 1 }, "lightbox__arrow lightbox__arrow--next") : ""}
      </div>
      ${item.musicUrl ? "" : html`<p class="lightbox__quiet" data-key="lb-quiet">${icon("music")} ${t("This picture has no music.")}</p>`}
    </div>`;
}

// ------------------------------------------------------------- time limit
// With a time limit, a round's view says how long is left to write. The deadline is counted on this
// device's clock from when the view arrived, so a phone whose clock is off still shows the right time.
export function timerEnd(room) {
  const timer = room?.phase === "drawing" ? room.round?.timer : null;
  return timer ? (room.receivedAt || Date.now()) + timer.endsInMs : 0;
}

// 185000 ms -> "3:05". Rounds up, so "0:00" only shows once time is really up.
export function clock(ms) {
  const total = Math.max(0, Math.ceil(ms / 1000));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

export const TIMER_URGENT_MS = 30000; // the last half minute turns red

// A countdown to `end` (this device's clock). Screens render it; room.js moves every one on screen along
// each quarter second, showing `upLabel` once it's over.
export function countdown(end, { big = false, up = false, title = "", upLabel = t("Time's up!") } = {}) {
  const left = end - Date.now();
  const over = up || left <= 0;
  return html`<span class="${cls("timer", big && "timer--big", !over && left <= TIMER_URGENT_MS && "is-urgent", over && "is-up")}"
      data-timer-end="${end}" data-timer-up="${upLabel}" role="timer" title="${title}">
      ${icon("clock")}<span class="timer__time" data-timer-text>${over ? upLabel : clock(left)}</span>
    </span>`;
}

// The time left to write.
export function timerChip(room, { big = false } = {}) {
  const end = timerEnd(room);
  if (!end) return "";
  return countdown(end, { big, up: room.round.timer.timeUp, title: t("Time left to write") });
}

// "What to do now": one short instruction at the top of every step of the game. `tone` is
// "turn" when the viewer has something to do, "wait" while someone else does, "done" when all is set.
export function guide(title, text = "", { iconName = "", tone = "wait", actions = "" } = {}) {
  const symbol = iconName ? icon(iconName) : tone === "wait" ? spinner() : icon(tone === "done" ? "check" : "next");
  return html`<section class="${cls("guide", `guide--${tone}`)}" aria-label="${t("What to do now")}" data-key="guide">
      <span class="guide__icon">${symbol}</span>
      <div class="guide__body">
        <p class="guide__title">${title}</p>
        ${text ? html`<p class="guide__text">${text}</p>` : ""}
        ${actions ? html`<div class="guide__actions">${actions}</div>` : ""}
      </div>
    </section>`;
}

// Votes a finished picture got, with the voters' colors.
export function votesLine(sub, byId) {
  return html`<div class="lb-cap__votes">${voteDots(sub.voterIds, byId)}<span>${tp("{count} vote", "{count} votes", sub.votes || 0)}</span></div>`;
}

// A picture's prompt in the picture viewer, folded away so the picture gets the room: "See the prompt"
// opens it. It stays open while the viewer steps through the pictures, and starts folded every time the
// viewer opens (state.ui.lightbox.prompt).
export function promptFold(text) {
  if (!text) return "";
  const open = Boolean(state.ui.lightbox?.prompt);
  return html`<div class="${cls("lb-cap__prompt-fold", open && "is-open")}" data-key="lb-prompt">
      <button type="button" class="text-btn lb-cap__prompt-toggle" data-action="lightbox-prompt" aria-expanded="${String(open)}">
        ${icon(open ? "chevron" : "next")} ${open ? t("Hide the prompt") : t("See the prompt")}</button>
      ${open ? html`<div class="lb-cap__prompt-box">
          <p class="lb-cap__label">${t("Prompt")}</p>
          <p class="lb-cap__prompt">${text}</p>
        </div>` : ""}
    </div>`;
}

// What the viewer says about a finished picture: who made it, then (for AI players) their reasoning,
// why they created this picture, then the prompt itself (folded). Both are labeled, so nobody mistakes one for the other.
export function pictureCaption(sub, author, { style = "", extra = "" } = {}) {
  return html`<div class="lb-cap">
      ${author ? html`<span class="lb-cap__author" style="--team:${author.color}">${avatar(author, "sm")}<strong>${author.name}</strong>${author.kind === "ai" ? tag(t("AI"), "ai") : ""}${sub.isWinner ? tag(t("Winner"), "win") : ""}</span>` : ""}
      ${sub.why ? html`<div class="lb-cap__why-box">
          <p class="lb-cap__label">${author ? t("Why {name} created this picture", { name: author.name }) : t("Why the AI created this picture")}</p>
          <blockquote class="lb-cap__why" style="--team:${author?.color || "#7C9CFF"}">${sub.why}</blockquote>
        </div>` : ""}
      ${promptFold(sub.prompt)}
      ${style ? html`<p class="lb-cap__style">${icon("palette")} ${style}</p>` : ""}
      ${sub.people?.length ? html`<p class="lb-cap__people">${icon("people")} ${sub.people.join(", ")}</p>` : ""}
      ${musicLine(sub)}
      ${extra}
    </div>`;
}

// A picture's music under it: the song's title, or why it has no music.
function musicLine(sub) {
  if (sub.musicTitle) return html`<p class="lb-cap__music">${icon("music")} <span>${sub.musicTitle}</span></p>`;
  if (sub.musicError) {
    return html`<p class="lb-cap__music lb-cap__music--none">${icon("music")} <span>${t("No music: {reason}", { reason: sub.musicError })}</span></p>`;
  }
  return "";
}

// --------------------------------------------------------------- art styles
// The themes in the order people see them: Custom first, then the rest A to Z in this language. Themes
// whose file names start with a number ("16th Century Europe & Americas") keep that order among
// themselves, since a translation may number them in Roman numerals, which don't sort A to Z.
export function sortedThemes() {
  const themes = state.artStyles || [];
  const custom = themes.filter((theme) => theme.id === "custom");
  const numbered = (theme) => /^\d/.test(theme.name);
  const rest = themes.filter((theme) => theme.id !== "custom").sort((a, b) => (numbered(a) && numbered(b)
    ? a.name.localeCompare(b.name, "en", { numeric: true })
    : themeName(a.name).localeCompare(themeName(b.name), lang())));
  return [...custom, ...rest];
}

// The style library comes from /api/art-styles: themes (the shipped files, then "Custom"), each with
// its styles. Shipped styles arrive translated, and `search` holds every name a style goes by, so
// "Monet" still finds Monet on a Russian screen. A custom style still being made has `usable: false`.
export function allStyles({ usableOnly = false } = {}) {
  return (state.artStyles || []).flatMap((theme) => theme.styles
    .filter((style) => !usableOnly || style.usable !== false)
    .map((style) => ({ ...style, themeId: theme.id, themeName: theme.name })));
}

export function findStyle(id) {
  return allStyles().find((style) => style.id === id) || null;
}

export const styleWorking = (style) => Boolean(style?.custom && (style.status === "queued" || style.status === "generating" || style.busy));

// The choices next to the library: for a whole round ("round") or for your own picture ("mine").
export function basicStyles(purpose) {
  const photo = { id: "mode:default", mode: "default", basic: true, iconName: "camera", name: t("Photorealistic"), description: t("The default look: photorealistic pictures.") };
  if (purpose === "round") {
    return [photo, {
      id: "mode:surprise", mode: "surprise", basic: true, iconName: "dice", name: t("Style surprise"),
      description: t("A random style from the library. Nobody sees which, not even you, until their own picture is painted, and there are no retakes."),
    }];
  }
  if (purpose === "mine") {
    return [photo, { id: "mode:free", mode: "free", basic: true, iconName: "edit", name: t("Your own words"), description: t("No set style: describe the look in your description.") }];
  }
  if (purpose === "guest") { // a picture an AI character paints in the Lounge
    return [{ id: "mode:own", mode: "own", basic: true, iconName: "robot", name: t("Their own style"),
      description: t("The style this character loves most, from their personality.") }, photo];
  }
  return [];
}

// A pick ({ mode, styleId }) as a library entry, or null while nothing is picked.
export function pickEntry(pick, purpose) {
  if (!pick?.mode) return null;
  if (pick.mode === "theme") return findStyle(pick.styleId);
  return basicStyles(purpose).find((entry) => entry.mode === pick.mode) || null;
}

export const pickId = (pick) => (!pick?.mode ? null : pick.mode === "theme" ? pick.styleId : `mode:${pick.mode}`);

// A round's style (from the room view) as a small chip; a tap shows its picture and description.
export function artStyleChip(style, { action = "show-style" } = {}) {
  if (!style) return "";
  return html`<button type="button" class="${cls("style-chip", style.hidden && "style-chip--mystery")}" data-action="${action}">
      ${icon(style.hidden ? "dice" : "palette")}<span class="style-chip__name">${style.name || t("Photorealistic")}</span>
    </button>`;
}

// The chosen style as a button: its picture (when it has one) and name.
export function styleCard(entry, { action, data = {}, label = "", hint = "", more = "", placeholder = t("Pick an art style"), mystery = false } = {}) {
  const dataAttrs = raw(Object.entries(data).map(([key, value]) => ` data-${key}="${String(value).replace(/"/g, "&quot;")}"`).join(""));
  const thumb = entry?.example?.thumbUrl;
  return html`<button type="button" class="${cls("style-card", !entry && "is-empty", mystery && "style-card--mystery")}" data-action="${action}"${dataAttrs}>
      <span class="style-card__thumb">${thumb ? html`<img src="${thumb}" alt="" loading="lazy">` : icon(mystery ? "dice" : entry?.iconName || "palette")}</span>
      <span class="style-card__text">
        ${label ? html`<span class="style-card__label">${label}</span>` : ""}
        <span class="style-card__name">${entry ? entry.name : placeholder}</span>
        ${hint ? html`<span class="style-card__hint">${hint}</span>` : ""}
      </span>
      <span class="style-card__more">${more || (entry ? t("Change") : t("Choose"))}</span>
    </button>`;
}

// A style's prompt, the instructions the image model gets, laid out one section per line.
function promptText(text) {
  // No lookbehind in the pattern: older iPhones and iPads can't parse one.
  const parts = String(text || "").split(/;\s+/);
  const lines = parts.map((line, index) => `${line.trim()}${index < parts.length - 1 ? ";" : ""}`).filter((line) => line.length > 1);
  return lines.map((line) => {
    const heading = line.match(/^([^:;.]{2,60}):\s*(.*)$/s);
    return heading ? html`<p><strong>${heading[1]}:</strong> ${heading[2]}</p>` : html`<p>${line}</p>`;
  });
}

// "See the prompt": the library styles and Photorealistic have one (a Style surprise is a secret,
// "Your own words" has none). It's fetched when first asked for.
function promptBox(entry) {
  const id = entry.basic ? entry.id : entry.usable === false || entry.hidden ? "" : entry.id;
  if (!id || (entry.basic && entry.mode !== "default")) return "";
  const open = state.ui.promptOpen === id;
  const text = entry.basic ? state.photoPrompt : state.stylePrompts[id];
  return html`<div class="style-prompt" data-key="sp-${id}">
      <button type="button" class="text-btn" data-action="style-prompt" data-id="${id}" aria-expanded="${open}">
        ${icon(open ? "chevron" : "eye")} ${open ? t("Hide the prompt") : t("See the prompt")}</button>
      ${open ? html`<div class="style-prompt__box">
          <p class="style-prompt__lead">${t("The image model gets these instructions with every picture painted in this style.")}</p>
          ${text === undefined ? spinner() : html`<div class="style-prompt__text">${promptText(text)}</div>`}
        </div>` : ""}
    </div>`;
}

// The example picture full size, from the style library (the "style:<id>" picture group).
export function styleLightboxItems(group) {
  const style = findStyle(String(group).slice("style:".length));
  if (!style?.example?.imageUrl) return [];
  return [{ ...style.example, id: `style-${style.id}`, alt: t("Example of {name}", { name: style.name }),
    caption: html`<p class="lb-cap__prompt">${style.name}</p><p class="lb-cap__style">${icon("sparkle")} ${t("AI-generated example: it may not match real artworks in this style exactly.")}</p>` }];
}

// One style: its example picture (when it has one; a tap shows it big), name, theme, description and prompt.
// `primary` is the main thing to do with it (the Art page: create a picture in it), right under its name.
export function styleDetail(entry, { notes = "", actions = "", primary = "" } = {}) {
  if (!entry) return html`<div class="style-detail style-detail--empty"><p>${t("Pick a style to see what it looks like.")}</p></div>`;
  const working = styleWorking(entry);
  const media = entry.example?.imageUrl
    ? html`<button type="button" class="style-detail__media style-detail__zoom" data-action="lightbox" data-group="style:${entry.id}" data-index="0"
        aria-label="${t("See the example of {name} full screen", { name: entry.name })}" title="${t("Tap to see it full screen")}">
        <img ${pictureAttrs(entry.example, "(min-width: 900px) 60vw, 100vw")} alt="${t("Example of {name}", { name: entry.name })}">
        <span class="style-detail__ai">${icon("sparkle")}${t("AI-generated example")}</span>
        <span class="style-detail__zoom-icon" aria-hidden="true">${icon("zoom")}</span>
      </button>`
    : working ? html`<div class="style-detail__media style-detail__media--painting">${spinner()}<span>${entry.statusDetail || t("Getting ready")}…</span></div>` : "";
  return html`<article class="style-detail" data-key="sd-${entry.id}">
      ${media}
      <header class="style-detail__head">
        ${entry.basic || entry.hidden ? html`<span class="style-detail__icon">${icon(entry.hidden ? "dice" : entry.iconName)}</span>` : ""}
        <div>
          <h2 class="style-detail__name">${entry.name}</h2>
          ${entry.themeName || entry.theme ? html`<p class="style-detail__theme">${themeName(entry.themeName || entry.theme)}</p>` : ""}
        </div>
      </header>
      ${primary ? html`<div class="style-detail__primary">${primary}</div>` : ""}
      ${notes}
      <div class="prose style-detail__text">${entry.description ? richText(entry.description)
        : html`<p>${working ? t("AI is writing this style…") : t("No description for this style yet.")}</p>`}</div>
      ${promptBox(entry)}
      ${actions ? html`<div class="row row--wrap style-detail__actions">${actions}</div>` : ""}
    </article>`;
}

// The style library: a list (search, themes) beside the chosen style's picture and description, side
// by side from 900px. On a phone it shows the list, then (`detail`) the chosen style with `back`.
// purpose: "browse" (the Art page: every style, custom ones still being made too), or "round" / "mine"
// (a picker: usable styles, after its basic choices). `rowAction` is what a tap on a style does.
// `themes` (theme ids) limits a picker to those themes: a game's choice for Style each round.
export function styleBrowser({ purpose = "browse", selected = null, detail = false, rowAction = "style-select", back = "", detailOptions = () => ({}), themes: only = [] } = {}) {
  const filter = state.ui.styleFilter;
  const query = (filter.query || "").trim().toLowerCase();
  const browsing = purpose === "browse";
  const usable = (style) => browsing || style.usable !== false;
  const themes = sortedThemes().filter((theme) => (!only?.length || only.includes(theme.id))
    && (theme.styles.some(usable) || (browsing && theme.id === "custom")));
  const active = themes.some((theme) => theme.id === filter.theme) ? filter.theme : "all";
  const matches = (entry) => !query || (entry.search || entry.name.toLowerCase()).includes(query)
    || themeName(entry.themeName || "").toLowerCase().includes(query);
  const basics = active === "all" ? basicStyles(purpose).filter(matches) : [];
  const groups = themes.filter((theme) => active === "all" || theme.id === active).map((theme) => ({
    theme,
    styles: theme.styles.filter(usable).map((style) => ({ ...style, themeId: theme.id, themeName: theme.name })).filter(matches)
      .sort((a, b) => String(a.name).localeCompare(String(b.name), lang(), { numeric: true })), // 8-Bit before 16-Bit
  })).filter((group) => group.styles.length);
  const chosen = basicStyles(purpose).find((entry) => entry.id === selected) || allStyles().find((style) => style.id === selected) || null;
  const row = (entry) => html`<li data-key="st-${entry.id}"><button type="button" role="option" aria-selected="${entry.id === selected}"
      class="${cls("style-row", entry.id === selected && "is-on")}" data-action="${rowAction}" data-id="${entry.id}">
      <span class="style-row__thumb">${entry.example?.thumbUrl ? html`<img src="${entry.example.thumbUrl}" alt="" loading="lazy">` : icon(entry.iconName || "palette")}</span>
      <span class="style-row__name">${entry.name}</span>
      ${styleWorking(entry) ? spinner() : entry.custom && entry.status === "error" ? icon("warn", "style-row__warn") : ""}
    </button></li>`;
  const loading = state.artStyles === null;
  return html`<div class="${cls("style-browser", detail && chosen && "is-detail")}" data-key="style-browser">
      <div class="style-browser__list">
        <input class="input input--search" type="search" placeholder="${t("Search styles (Monet, LEGO, Ukiyo-e…)")}" value="${filter.query || ""}"
          data-bind-style="query" aria-label="${t("Search styles")}" autocomplete="off">
        <label class="style-browser__filter">
          <span class="sr-only">${t("Themes")}</span>
          <select class="input select" data-change="style-theme" aria-label="${t("Themes")}">
            ${[{ id: "all", name: t("All") }, ...themes].map((theme) => html`<option value="${theme.id}" ${active === theme.id ? raw("selected") : ""}>${
              theme.id === "all" ? theme.name : themeName(theme.name)}</option>`)}
          </select>
        </label>
        <ul class="style-list" role="listbox" aria-label="${t("Styles")}">
          ${basics.map(row)}
          ${groups.map((group) => html`<li class="style-list__group" data-key="sg-${group.theme.id}">${themeName(group.theme.name)}</li>${group.styles.map(row)}`)}
          ${loading ? html`<li class="style-list__empty">${spinner()}</li>`
            : !basics.length && !groups.length ? html`<li class="style-list__empty">${query ? t("No styles match “{query}”.", { query: filter.query }) : t("No styles here yet.")}</li>` : ""}
        </ul>
      </div>
      <div class="style-browser__detail">
        ${back}
        ${styleDetail(chosen, chosen ? detailOptions(chosen) : {})}
      </div>
    </div>`;
}

// The in-game style picker: the library, large, with the picked style's picture and description.
export function styleSheet(sheet) {
  const selected = sheet.selected || null;
  return sheetFrame({
    title: sheet.title || t("Pick an art style"),
    full: true,
    body: styleBrowser({
      purpose: sheet.purpose || "round",
      selected,
      detail: Boolean(sheet.detail),
      themes: sheet.themes || [],
      back: html`<button type="button" class="text-btn style-browser__back" data-action="style-back">${icon("back")} ${t("All styles")}</button>`,
    }),
    foot: button({ label: t("Use this style"), action: "style-use", disabled: !selected, block: true }),
  });
}

// A round's style, to look at: its picture and description.
export function styleViewSheet(style) {
  const entry = style.id ? { ...style, ...(findStyle(style.id) || {}) } : { ...style, iconName: style.mode === "surprise" ? "dice" : "camera", basic: !style.hidden };
  return sheetFrame({ title: t("Art style"), wide: true, body: styleDetail(entry) });
}
