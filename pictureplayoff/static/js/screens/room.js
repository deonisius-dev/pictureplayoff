// The game itself: join, lobby, warm-up, line-up, topic, create, vote, results, final.
import {
  aiLanguageInput, artStyleChip, avatar, basicStyles, button, changedMark, chattinessHint, chattinessOptions, choiceSeg, clock, deckLabel, empty, findStyle, fold, guide, highlightedText, iconButton, joinNames,
  keyTrouble, languageButtons, languageLabel, languagePicker, lightbox, listedCharacters, maxPeople, nameRanges, notice, ownGroup, personChips, picFoot, picture, pictureCaption, pickEntry, pickId, plate,
  playerTags, playersById, qrImage, richText, sameWifiOnly, scorebug, scoreStrip, settingIcon, setupLink, shareBase, sheetFrame, sortedDecks, sortedThemes, spinner, standings, starterGroup, stepper, styleCard, styleSheet,
  styleViewSheet, themeName, timerChip, timerEnd, TIMER_URGENT_MS, toggle, tooManyPeople, videoFailed, videoPlayer, votesLine, winnerFoot,
} from "../components.js";
import { api } from "../lib/api.js";
import { audible, sfx, soundOn, sound, unlockAudio, wantSound } from "../lib/fx.js";
import { cls, html, raw } from "../lib/html.js";
import { aiLanguageFor, formatList, lang, longDate, money, t, tc, tm, tp } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { copyText, matchByName, storage } from "../lib/util.js";
import { applyRoom, busy, closeSheet, draft, isBusy, openSheet, registerActions, setDraft, state, toast, update, hooks } from "../state.js";
import { chatButton, chatDrawer, chatPanel, railHidden } from "./chat.js";
import { movieToShare, roundSection } from "./gallery.js";
import { pastimeDock, pastimeModal, waitingForPictures } from "./pastime.js";
import { askForVoiceRoom, onVoiceRoom, voiceRoomSheet } from "./voice-room.js";
import { openShare, realPeople, shareButton } from "../share.js";
import { bigScreenHere, voicesFollowSound } from "../voices.js";

const roomUrl = (code, path = "") => `/api/rooms/${encodeURIComponent(code)}${path}`;

// The address other devices should open to join this game (shareBase: never "localhost").
export function joinUrl(room) {
  return `${shareBase()}/r/${room.code}`;
}

function setRoom(view) {
  applyRoom(view);
}

// =================================================================== screen
export function roomScreen() {
  const room = state.room;
  const code = state.route.params.code;
  if (!room || room.code !== code) {
    if (state.roomMissing === code) return missingRoom();
    return html`<div class="shell"><div class="center-stage">${spinner(t("Loading game"))}</div></div>`;
  }
  if (room.phase === "closed") return closedRoom(room);
  if (!room.me) return joinGate(room);
  if (room.me.left) return leftRoom(room);

  // Laptops have every tool in the top bar, named. On phones and tablets the chat, the gallery and the
  // menu move to the game bar at the bottom (gameBar), so the top bar keeps Home, the round and the phase.
  const tools = html`
    ${room.phase !== "lobby" ? galleryButton() : ""}
    ${chatButton(room)}
    ${speakerButton(audible(Boolean(room.options?.music)))}
    ${languagePicker({ compact: true })}
    ${menuButton()}`;
  const bottom = dock(room);
  return html`<div class="${cls("shell shell--game", `phase-${room.phase}`, railHidden(room) && "is-rail-hidden", bottom && "has-dock")}">
      ${scorebug(room, { tools })}
      <div class="game" data-key="game">
        <main class="stage" id="main">${!["lobby", "preparing", "ready", "final", "closed"].includes(room.phase) ? scoreStrip(room) : ""}${keyTroubleBanner(room)}${phaseView(room)}</main>
        <aside class="rail" aria-label="${t("Chat")}">
          <div class="rail__grip" data-rail-grip role="separator" aria-orientation="vertical" tabindex="0"
            aria-label="${t("Resize the chat: drag, or use the left and right arrow keys")}" title="${t("Drag to make the chat wider or narrower")}"></div>
          ${chatPanel(room)}
        </aside>
      </div>
      ${bottom}
      ${gameBar(room)}
      ${state.ui.chatOpen ? chatDrawer(room) : ""}
      ${state.ui.menuOpen ? gameMenu(room) : ""}
      ${roomSheet(room)}
      ${lightbox()}
      ${pastimeModal()}
    </div>`;
}

// The speaker in the top bar: red while this device stays silent (no sounds, no music).
export function speakerButton(on) {
  return iconButton(on ? "sound" : "mute", "toggle-sound", on ? t("Mute sounds") : t("Turn sounds on"), {}, on ? "" : "is-muted");
}

// The host's warning when a key this game needs has stopped working (a wrong or deleted key, no money left, a limit…):
// what stands in the way, in plain words, and the setup page that fixes it. Pictures that failed keep their words, so
// the round goes on once it's fixed.
function keyTroubleBanner(room) {
  if (!room.me?.isHost || room.phase === "closed") return "";
  const providers = state.boot?.providers || {};
  if (providers.source === "custom") {  // a custom AI's server that stopped answering, a key its service refused…
    const row = (providers.custom?.rows || []).find((entry) => entry.status === "attention");
    if (!row) return "";
    return html`<div class="key-banner" role="alert" data-key="key-banner">${icon("warn")}<span>${row.message}</span>
        <a class="btn btn--primary" href="/settings/ai" data-link>${icon("gear")}<span>${t("Open AI settings")}</span></a></div>`;
  }
  const used = [providers.text?.id, providers.image?.id];
  if (room.options.voices || room.options.music) used.push("elevenlabs");
  if (room.options.videos) used.push(providers.video?.id);
  const trouble = keyTrouble(used);
  if (!trouble) return "";
  return html`<div class="key-banner" role="alert" data-key="key-banner">${icon("warn")}<span>${trouble.message}</span>
      ${setupLink(trouble.company, { label: t("Fix it"), kind: "primary", back: `/r/${room.code}` })}</div>`;
}

function phaseView(room) {
  switch (room.phase) {
    case "lobby": return lobbyView(room);
    case "preparing": return preparingView(room);
    case "ready": return readyView(room);
    case "topic": return topicView(room);
    case "drawing": return drawingView(room);
    case "voting": return votingView(room);
    case "results": return resultsView(room);
    case "final": return finalView(room);
    default: return "";
  }
}

// ----------------------------------------------------------- outside the game
function missingRoom() {
  return html`<div class="shell"><div class="center-stage">
      ${empty("tv", t("This game isn't running anymore"), t("The host may have ended it, or the server restarted. Past games live in the Gallery."),
        html`<div class="row">${button({ label: t("Go home"), action: "go", data: { href: "/" } })}${button({ label: t("Open gallery"), action: "go", kind: "ghost", data: { href: "/gallery" } })}</div>`)}
    </div></div>`;
}

function closedRoom(room) {
  return html`<div class="shell"><div class="center-stage">
      ${empty("exit", t("Game over"), room.closedReason || t("The host ended this game."),
        html`<div class="row">${button({ label: t("Go home"), action: "go", data: { href: "/" } })}${button({ label: t("Open gallery"), action: "go", kind: "ghost", data: { href: `/gallery/${room.gameId}` } })}</div>`)}
    </div></div>`;
}

function leftRoom(room) {
  return html`<div class="shell"><div class="center-stage">
      ${empty("exit", t("You left this game"), t("You can still watch the rest of the show."),
        html`<div class="row">${button({ label: t("Watch"), action: "go", data: { href: `/watch/${room.code}` } })}${button({ label: t("Go home"), action: "go", kind: "ghost", data: { href: "/" } })}</div>`)}
    </div></div>`;
}

function joinGate(room) {
  const host = room.players.find((p) => p.isHost);
  if (room.phase !== "lobby") {
    const number = room.round?.number || 1;
    return html`<div class="shell"><div class="center-stage">
        ${empty("tv", t("This game already started"), host
          ? t("{name}'s game is in round {number}. New players can join the next game; you can watch this one.", { name: host.name, number })
          : t("The host's game is in round {number}. New players can join the next game; you can watch this one.", { number }),
          html`<div class="row">${button({ label: t("Watch on this screen"), action: "go", iconName: "tv", data: { href: `/watch/${room.code}` } })}${button({ label: t("Home"), action: "go", kind: "ghost", data: { href: "/" } })}</div>`)}
      </div></div>`;
  }
  const count = room.players.filter((p) => p.role === "contestant" && !p.left).length;
  return html`<div class="shell shell--narrow">
      <header class="topbar"><a class="topbar__back" href="/" data-link>${icon("back")}<span>${tc("button", "Home")}</span></a><span class="topbar__title">${t("Room {code}", { code: room.code })}</span>${languagePicker()}</header>
      <main class="join">
        <p class="join__kicker">${t("You're invited")}</p>
        <h1 class="join__title">${host ? t("Join {name}'s game", { name: host.name }) : t("Join this game")}</h1>
        <div class="join__roster">${room.players.filter((p) => !p.left).map((p) => html`<span class="join__face" style="--team:${p.color}" title="${p.name}" data-key="jf-${p.id}">${avatar(p, "sm")}</span>`)}
          <span class="join__count">${tp("{count} player so far", "{count} players so far", count)}</span></div>
        <form class="stack" data-submit="join-room">
          <label class="field"><span class="field__label">${t("Your name")}</span>
            <input class="input input--big" name="name" autocomplete="nickname" maxlength="30" required value="${draft("name")}" data-bind="name" placeholder="${t("What should we call you?")}" autofocus>
          </label>
          ${button({ label: t("Join the game"), type: "submit", big: true, block: true, busyKey: "join" })}
        </form>
        <p class="join__alt"><a href="/watch/${room.code}" data-link>${icon("tv")} ${t("Just watching? Open the big-screen view")}</a></p>
      </main>
    </div>`;
}

// ===================================================================== lobby
// One column. The host's lobby has two steps: the players (invite people, see who's in, add AI players), then the
// game settings: what the game will cost, then the game features (people in the pictures, AI voices, music, winner
// videos) on show as cards before Start the game, so every host sees what a game can have, then how the AI players paint
// and how much they talk, then the other settings.
// Next: game settings leads from one to the other, Back to Players returns, and the steps at the top go either way. A
// player who joined sees who's in, the features this game has, and the invite (to bring someone else along) folded
// into one line at the end. Everyone gets a team color when they join (GameRoom._next_color): nobody picks one.
function lobbyView(room) {
  const host = room.me.isHost;
  const contestants = room.players.filter((p) => p.role === "contestant" && !p.left);
  const missing = Math.max(0, room.limits.minContestants - contestants.length);
  if (!host) {
    return html`${lobbyGuide(room, missing)}
      <div class="lobby">
        ${playersSection(room, contestants, missing)}
        ${featuresOn(room)}
        ${fold({ key: "invite", label: t("Invite more people"), className: "fold--card", body: inviteSection(room, { folded: true }) })}
      </div>`;
  }
  const step = lobbyStep(room);
  return html`${lobbyTop(room, step, contestants.length)}
    ${lobbyGuide(room, missing, step)}
    <div class="lobby" data-key="lobby-${step}">
      ${step === "players" ? html`${inviteSection(room)}${playersSection(room, contestants, missing)}`
        : html`${room.cost ? costSetting(room.cost) : ""}${featureSettings(room)}${aiPlayersSettings(room)}${matchSettings(room)}`}
    </div>`;
}

// The top of the host's lobby: the two steps, and on the settings step, once any setting isn't at its default (a game
// feature switched on counts too), Restore defaults. It puts every setting back, so it sits above them all rather than
// in one section.
function lobbyTop(room, step, count) {
  const restore = step === "settings" && Object.values(changedSettings(room)).some(Boolean);
  return html`<div class="lobby-top" data-key="lobby-top">
      ${lobbySteps(step, count)}
      ${restore ? html`<button type="button" class="text-btn lobby-top__restore" data-action="restore-defaults" ${isBusy("options") ? raw("disabled") : ""}>${icon("refresh")}<span>${t("Restore defaults")}</span></button>` : ""}
    </div>`;
}

// The step of the host's lobby on screen: "players" (first) or "settings", kept for this game only (a rematch starts
// with the players again).
function lobbyStep(room) {
  const kept = state.ui.lobbyStep;
  return room.me?.isHost && kept?.game === room.gameId && kept.step === "settings" ? "settings" : "players";
}

function setLobbyStep(room, step) {
  update((s) => { s.ui.lobbyStep = { game: room.gameId, step: step === "settings" ? "settings" : "players" }; });
}

// The two steps at the top of the host's lobby, the one on screen lit: a tap on the other goes there.
function lobbySteps(step, count) {
  const item = (key, number, label, extra = "") => {
    const current = step === key;
    return html`<button type="button" class="${cls("lobby-steps__step", current && "is-current")}" data-action="lobby-step" data-step="${key}"
        ${current ? raw('aria-current="step"') : ""}><span class="lobby-steps__num">${number}</span><span class="lobby-steps__label">${label}</span>${extra}</button>`;
  };
  return html`<nav class="lobby-steps" data-key="lobby-steps" aria-label="${t("Steps before the game")}">
      ${item("players", 1, t("Players"), html`<span class="count">${count}</span>`)}
      <span class="lobby-steps__line" aria-hidden="true"></span>
      ${item("settings", 2, t("Game settings"))}
    </nav>`;
}

// The QR code and the room code side by side, the address under them. `folded`: inside "Invite more
// people", which names it already.
function inviteSection(room, { folded = false } = {}) {
  const url = joinUrl(room);
  return html`<section class="${cls("invite", folded && "invite--folded")}" aria-label="${t("Invite people")}">
      <div class="invite__qr">${qrImage(url, 200)}</div>
      <div class="invite__head">
        ${folded ? "" : html`<h2 class="section-title">${t("Invite people")}</h2>`}
        <p class="invite__code">${t("Room code")} <span class="led">${room.code}</span></p>
      </div>
      <div class="invite__how">
        <p class="invite__kicker">${t("Scan the QR code, or type this address into a browser on a phone, tablet or laptop:")}</p>
        <button type="button" class="invite__url" data-action="copy-link" data-url="${url}" title="${t("Copy the invite link")}">${icon("link")}<span>${url.replace(/^https?:\/\//, "")}</span>${icon("copy")}</button>
        ${sameWifiOnly() ? html`<p class="invite__wifi">${icon("wifi")}<span>${tm("<strong>For the people in the room:</strong> devices must be on the same Wi-Fi as this computer. The address won't open anywhere else.")}</span></p>
          ${fold({ key: "cant-join", label: t("A device can't open it?"), className: "invite__help", body: cantJoinTips() })}` : ""}
      </div>
    </section>`;
}

// What stops a device from reaching this computer, most likely first.
function cantJoinTips() {
  return html`<ul class="invite__tips">
      <li>${t("Check that the device is on the same Wi-Fi as this computer, not on mobile data.")}</li>
      <li>${t("Type the address exactly as shown, with its numbers and dots.")}</li>
      <li>${t("A guest Wi-Fi often keeps devices apart: use the home's main Wi-Fi.")}</li>
      <li>${t("If this computer asked whether to let PicturePlayoff or Python use the network, the answer must be Allow.")}</li>
    </ul>`;
}

// Everyone in the game, then the seats still open. The host's Add AI player button sits in the first one.
function playersSection(room, contestants, missing) {
  const host = room.me.isHost;
  const max = room.limits.maxContestants;
  const full = contestants.length >= max;
  return html`<section class="roster" id="players" aria-labelledby="players-title">
      <h2 class="section-title" id="players-title">${t("Players")} <span class="count">${contestants.length}/${max}</span></h2>
      <ul class="roster__list">
        ${contestants.map((p) => html`<li data-key="ro-${p.id}">${plate(p, {
          open: true,
          meta: html`${playerTags(p)}${p.kind === "human" && !p.online ? html`<span class="tag tag--muted">${t("Offline")}</span>` : ""}${aiGettingReady(p)}`,
          extra: host && !p.isHost ? iconButton("close", "remove-player", t("Remove {name}", { name: p.name }), { id: p.id }, "plate__remove") : "",
        })}</li>`)}
        ${Array.from({ length: missing }, (_, index) => openSeat(contestants.length + index + 1, host && index === 0))}
        ${!missing && !full ? spareSeat(room, contestants.length + 1) : ""}
      </ul>
    </section>`;
}

// What the lobby is waiting for: one line, and at most one short sentence. The host's players step leads on to the game
// settings; what stands in the way of starting (a key a feature needs, say) waits for the settings step, where the
// game starts.
function lobbyGuide(room, missing, step = "players") {
  const host = room.me.isHost;
  const creating = room.players.filter((p) => p.kind === "ai" && !p.left && p.activity);
  if (!host) {
    return guide(t("You're in! Wait for {name} to start the game", { name: hostName(room) }),
      t("More people can join until the game starts."), { tone: "done", actions: rulesButton() });
  }
  if (missing) {
    return guide(tp("Add {count} more player to start", "Add {count} more players to start", missing),
      step === "players" ? t("Invite people with the QR code, or add AI players below.") : t("Go back to Players to invite people or add AI players."),
      { tone: "turn", iconName: "people" });
  }
  if (creating.length) {
    return guide(tp("Almost ready: {names} is being created", "Almost ready: {names} are being created", creating.length, { names: creating.map((p) => p.name).join(", ") }),
      t("A new AI character takes about a minute."), { tone: "wait" });
  }
  if (step === "players") {
    return guide(t("Everyone in? Next, the game settings"), t("More people can join until you start."), { tone: "turn", iconName: "people" });
  }
  if (room.startBlocker) {
    const setup = room.startBlockerSetup;
    return guide(t("One thing before you start"), room.startBlocker, { tone: "turn", iconName: "warn",
      actions: setup ? setupLink(setup, { back: `/r/${room.code}`, kind: "primary" }) : "" });
  }
  return guide(t("Pick what's in this game, then press Start the game"), t("Switch on the features you want. The rest can stay as it is."),
    { tone: "turn", iconName: "play" });
}

// The host's first step ends with the way to the second: the game settings, where the game starts.
function nextButton() {
  return button({ label: t("Next: game settings"), action: "lobby-step", data: { step: "settings" }, big: true, block: true, iconName: "gear" });
}

// The second step's way back to the first, beside Start the game (under it on a phone) and lighter than it.
function backButton() {
  return button({ label: t("Back to Players"), action: "lobby-step", data: { step: "players" }, kind: "ghost", iconName: "back" });
}

// The host's Start the game, at the bottom of the screen. While something stands in the way it says what
// (the guide at the top says more), and a tap shows it.
function startButton(room) {
  const contestants = room.players.filter((p) => p.role === "contestant" && !p.left);
  const missing = Math.max(0, room.limits.minContestants - contestants.length);
  const creating = room.players.filter((p) => p.kind === "ai" && !p.left && p.activity).map((p) => p.name);
  const start = { label: t("Start the game"), big: true, block: true, iconName: "play" };
  if (missing) {
    return button({ ...start, blocked: true, action: "show-blocker", data: { target: "players" },
      note: tp("Needs {count} more player", "Needs {count} more players", missing) });
  }
  if (creating.length) {
    return button({ ...start, blocked: true, action: "show-blocker", data: { target: "players" },
      note: tp("{names} is still being created", "{names} are still being created", creating.length, { names: joinNames(creating) }) });
  }
  if (room.startBlocker) {
    return button({ ...start, blocked: true, action: "show-blocker", data: { target: "guide" },
      note: room.startBlockerSetup ? t("Needs a key first") : t("See the note at the top") });
  }
  return button({ ...start, action: "start-game", busyKey: "start" });
}

// An empty place in the line-up: how many players the game still needs.
function openSeat(number, withButton) {
  return html`<li data-key="seat-${number}" class="seat">
      <span class="seat__num">${number}</span>
      <span class="seat__text"><strong>${t("Player {number} needed", { number })}</strong><small>${t("Waiting for someone to join, or add an AI player.")}</small></span>
      ${withButton ? button({ label: t("Add AI player"), action: "open-ai-sheet", kind: "ghost", iconName: "robot", data: { role: "contestant" } }) : ""}
    </li>`;
}

// Once the game has enough players: a light outline after the last one, so everyone sees there's room
// for more, with the host's Add AI player button.
function spareSeat(room, number) {
  const max = room.limits.maxContestants;
  return html`<li data-key="seat-spare" class="seat seat--spare">
      <span class="seat__num">${number}</span>
      <span class="seat__text"><strong>${t("Player {number} (optional)", { number })}</strong><small>${t("Room for up to {max} players.", { max })}</small></span>
      ${room.me.isHost ? button({ label: t("Add AI player"), action: "open-ai-sheet", kind: "ghost", iconName: "robot", data: { role: "contestant" } }) : ""}
    </li>`;
}

// Follow the host's screen language for AI speech and the default Starter deck. Keep their custom decks,
// an explicitly chosen AI language and any mix of Starter languages they picked.
export async function followLanguage(previous) {
  const room = state.room;
  if (state.route.name !== "room" || room?.phase !== "lobby" || !room.me?.isHost) return;
  const changes = {};
  const before = aiLanguageFor(previous);
  const after = aiLanguageFor();
  if (before !== after && (room.options.aiLanguage || "") === before && draft("aiLanguage", null) === null) changes.aiLanguage = after;
  const decks = room.options.topicDecks || [];
  const oldDeck = starterDeck(previous)?.id;
  const newDeck = starterDeck(lang())?.id;
  if (oldDeck && newDeck && oldDeck !== newDeck && decks.includes(oldDeck)) {
    const otherStarter = state.topicDecks.some((deck) => deck.starter && deck.id !== oldDeck && decks.includes(deck.id));
    if (!otherStarter) changes.topicDecks = decks.map((id) => id === oldDeck ? newDeck : id);
  }
  if (Object.keys(changes).length) await roomCall("options", "/options", changes, "patch");
}

// The Starter deck in a language, else the English one (the deck the server gives a new game).
function starterDeck(code) {
  const starters = (state.topicDecks || []).filter((deck) => deck.starter);
  return starters.find((deck) => deck.language === code) || starters.find((deck) => deck.language === "en") || null;
}

// Which language AI players write and talk in. Empty: each speaks the language its name is written in.
function languageSetting(room) {
  return html`${aiLanguageInput({ id: "ai-language", value: draft("aiLanguage", room.options.aiLanguage || ""), label: t("AI language"),
      placeholder: t("Each AI's own language"), max: room.limits.maxLanguage || 40,
      attrs: 'data-bind="aiLanguage" data-change="ai-language" data-enter-action="ai-language"' })}
    <p class="hint">${t("The language AI players use for topics, pictures, votes and chat. Type any language, or pick one from the list. Left empty, each AI speaks its own language, set from the alphabet of its name when it was made.")}</p>`;
}

// An optional time limit for writing descriptions. When it runs out, whatever each player has written
// is sent, and an empty box sends the round's topic (GameRoom._time_up).
function timerSetting(room) {
  const options = room.options;
  const { minTimer: min, maxTimer: max } = room.limits;
  return html`${toggle({ name: "timer", checked: options.timer, label: t("Limit the time to write"),
      hint: t("When the time runs out, whatever each player has written is sent as their description. An empty box sends the round's topic.") })}
    ${options.timer ? html`<label class="field field--inline"><span class="field__label">${t("Minutes to write")}</span>
        <input class="input input--minutes" type="text" inputmode="numeric" pattern="[0-9]*" maxlength="3" autocomplete="off"
          value="${draft("timerMinutes", String(options.timerMinutes))}" data-bind="timerMinutes" data-change="timer-minutes"
          data-enter-action="timer-minutes" enterkeyhint="done" aria-describedby="timer-hint"></label>
      <p class="hint" id="timer-hint">${t("A whole number of minutes, from {min} to {max}.", { min, max })}</p>` : ""}`;
}

// ----------------------------------------------------------- game features
// The settings that change the game the most: who is in the pictures, the AI players' voices, every picture's music
// and the winner videos. Each is a card with a switch on the host's settings step, before Start the game, so a host
// sees them every game instead of finding them folded in a list ("I thought this game had AI voices?"). Switched on,
// a card lights up and says what comes with it; one that needs a key the game doesn't have says so, with the way to set
// it up. They start as the host's last game had them (RoomManager.create), like every setting.
function featureSettings(room) {
  const status = state.boot?.providers || {};
  const options = room.options;
  const back = `/r/${room.code}`;
  const needs = (text, company) => html`<p class="feature__need">${icon("key")}<span>${text}</span></p>${setupLink(company, { back })}`;
  const video = status.video || {};
  // With a custom AI, a feature it doesn't do, or hasn't passed its check, says so (no company's key is the fix).
  const custom = status.source === "custom";
  const notYet = (text) => html`<p class="feature__need">${icon("sparkle")}<span>${text}</span></p>`;
  const customNeed = (job, missing, unchecked) => {
    const row = (status.custom?.rows || []).find((item) => item.job === job);
    return html`${notYet(row && row.status !== "missing" ? unchecked : missing)}${state.boot?.isAdmin
      ? html`<a class="text-btn" href="/settings/ai" data-link>${t("Open AI settings")}</a>` : ""}`;
  };
  const noPhotos = custom && !status.image?.maxPeople;
  const cards = [
    featureCard({ name: "usePeople", iconName: "people", label: t("People in pictures"), on: options.usePeople, ready: !noPhotos,
      pitch: t("Put friends and family into the pictures, from their photos, and the AI players too."),
      more: noPhotos ? notYet(t("Your custom AI takes no photos of people, so they can't be in its pictures."))
        : options.usePeople ? peopleDetails(room) : "" }),
    featureCard({ name: "voices", iconName: "sound", label: t("AI voices"), on: options.voices, ready: status.voice?.ready,
      pitch: t("AI players read their chat messages aloud, each in their own voice."),
      more: custom && !status.voice?.ready ? customNeed("voices", t("Your custom AI doesn't do voices."),
        t("Your custom AI's voices haven't passed a check. Check them in Settings."))
        : !status.voice?.ready ? needs(t("Needs an ElevenLabs key in Settings."), "elevenlabs")
        : !options.voices ? ""
          : status.voice.id === "demo" ? html`<p>${t("In demo mode, AI players murmur their chat messages instead of speaking. They play on your device, and others tap Play to hear them.")}</p>`
            : html`<p>${t("They play on your device as each message shows in the chat. Others tap Play to hear one on theirs.")}</p>` }),
    featureCard({ name: "music", iconName: "music", label: t("Music"), on: options.music, ready: status.music?.ready,
      pitch: t("Every picture gets its own soundtrack, composed by AI to fit what it shows."),
      more: custom && !status.music?.ready ? customNeed("music", t("Your custom AI doesn't make music."),
        t("Your custom AI's music hasn't passed a check. Check it in Settings."))
        : !status.music?.ready ? needs(t("Needs an ElevenLabs key in Settings."), "elevenlabs")
        : !options.music ? ""
          : status.music.id === "demo" ? html`<p>${t("In demo mode, every picture gets a little tune made on this computer. It plays when someone opens the picture, from the vote on.")}</p>`
            : custom ? html`<p>${t("It plays when someone opens a picture, from the vote on.")}</p>`
              : html`<p>${t("It plays when someone opens a picture, from the vote on. It needs a paid ElevenLabs plan.")}</p>` }),
    featureCard({ name: "videos", iconName: "video", label: t("Winner videos"), on: options.videos, ready: video.ready,
      pitch: t("Each round's winning picture becomes a short movie, made while the game goes on."),
      more: custom && !video.ready ? customNeed("videos", t("Your custom AI doesn't make videos."),
        t("Your custom AI's videos haven't passed a check. Check them in Settings."))
        : custom ? (options.videos ? html`<p>${t("Made by your custom AI. The crowning waits five minutes at most for a video: a slower one still comes to the chat and the Gallery.")}</p>` : "")
        : video.ready ? (options.videos ? html`<p>${t("Made by {provider}. The champion is crowned once the videos are done.", { provider: video.label })}</p>` : "")
        : status.keys?.[video.id] ? needs(t("Open AI settings to finish setting up {provider}.", { provider: video.label }), video.id)
          : needs(t("Needs an API key for {provider} in Settings.", { provider: video.label || "Google Gemini" }), video.id) }),
  ];
  return html`<section class="features" id="game-features" aria-labelledby="features-title">
      <div class="match-settings__head">
        <h2 class="section-title" id="features-title">${t("Game features")}</h2>
        <button type="button" class="text-btn" data-action="open-settings-help" aria-haspopup="dialog">${icon("help")}<span>${t("Help")}</span></button>
      </div>
      <div class="features__grid">${cards}</div>
    </section>`;
}

// One game feature: its icon, name and what it does, with its switch (the room option `name`). Its switch is off and
// can't be turned on while the key it needs is missing.
function featureCard({ name, iconName, label, pitch, on, ready = true, more = "" }) {
  const unavailable = !ready && !on;
  return html`<div class="${cls("feature", on && "is-on", unavailable && "is-unavailable")}" data-key="feature-${name}">
      <label class="feature__main">
        <span class="feature__icon">${icon(iconName)}</span>
        <span class="feature__text"><span class="feature__name">${label}</span><span class="feature__pitch">${pitch}</span></span>
        <input type="checkbox" data-change="toggle-option" data-name="${name}" ${on ? raw("checked") : ""} ${unavailable ? raw("disabled") : ""}>
        <span class="toggle__ui" aria-hidden="true"></span>
      </label>
      ${more ? html`<div class="feature__more">${more}</div>` : ""}
    </div>`;
}

// ------------------------------------------------------------- AI players
// How every AI player in the game paints (options.aiPictures) and how much they all talk in the chat
// (options.chattiness): one choice each for all of them, right under the game features. They show once the game has an
// AI player (how they paint, once one of them creates pictures: the commentator doesn't). A new game starts with them
// as the host's last game had them.
function aiPlayersSettings(room) {
  if (!hasAi(room)) return "";
  const { aiPictures, chattiness } = room.options;
  const changed = changedSettings(room);
  const row = (name, iconName, label, options, value, hint) => html`<div class="${cls("ai-players__setting", changed[name] && "is-changed")}" data-key="ai-${name}">
      <div class="setting-row"><span class="setting-row__label">${settingIcon(iconName, changed[name])}<span>${label}</span></span>
        ${choiceSeg({ name, label, options, value, action: "set-option" })}</div>
      <p class="hint">${hint}</p>
    </div>`;
  return html`<section class="match-settings ai-players" id="ai-players" aria-labelledby="ai-players-title">
      <h2 class="section-title" id="ai-players-title">${t("AI players")}</h2>
      ${hasAiContestants(room) ? row("aiPictures", "laugh", t("How they paint"), [["humorous", t("Humorous")], ["artistic", t("Artistic")]], aiPictures, paintingHint(room)) : ""}
      ${row("chattiness", "chat", t("Chattiness"), chattinessOptions(), chattiness, chattinessHint(chattiness))}
    </section>`;
}

// What the way the AI players paint means for this game: with people in the pictures, the jokes are about them.
function paintingHint(room) {
  if (room.options.aiPictures === "artistic") {
    return t("AI players look for a striking, beautiful or strange picture in the topic, each in their own way.");
  }
  return room.options.usePeople
    ? html`${t("AI players make fun of the people in their pictures, the situation and themselves, each in their own way.")} ${t("Adult humor, nothing explicit. A habit or two in someone's description on the People page gives the AI players more to joke about.")}`
    : html`${t("AI players paint funny pictures for the topic, each in their own way.")} ${t("Adult humor, nothing explicit. With People in pictures on, they can put the players themselves in the jokes.")}`;
}

// What a player who joined sees of the game features: the ones this game has, so nobody wonders where the voices are.
function featuresOn(room) {
  const options = room.options;
  const on = [
    options.usePeople && ["people", t("People in pictures")],
    options.voices && ["sound", t("AI voices")],
    options.music && ["music", t("Music")],
    options.videos && ["video", t("Winner videos")],
    hasAiContestants(room) && (options.aiPictures === "artistic" ? ["palette", t("Artistic AI pictures")] : ["laugh", t("Humorous AI pictures")]),
  ].filter(Boolean);
  if (!on.length) return "";
  return html`<section class="features-on" aria-labelledby="features-on-title">
      <h2 class="section-title" id="features-on-title">${t("This game has")}</h2>
      <ul class="features-on__list">${on.map(([iconName, label]) => html`<li class="features-on__item" data-key="fo-${iconName}">${icon(iconName)}<span>${label}</span></li>`)}</ul>
    </section>`;
}

// ----------------------------------------------------------- more settings
// The rest of the host's settings, under what the game will cost and the game features: one after another, each
// folded into one line that shows its icon and its current value. A game plays fine with them as they are. A new game
// starts with the settings of its host's last one (RoomManager.create), so the ones that aren't at their default are
// marked (Restore defaults, at the top of the step, puts them all back). The Help sheet (settingsHelpSheet) explains
// the cost, the features and these in this same order.
const MORE_SETTINGS = ["rounds", "language", "commentator", "decks", "gameplay", "timer"];

function matchSettings(room) {
  const options = room.options;
  const commentator = lobbyCommentator(room);
  const changed = changedSettings(room);
  return html`<section class="match-settings" id="game-settings" aria-labelledby="settings-title">
      <div class="match-settings__head">
        <h2 class="section-title" id="settings-title">${t("More settings")}</h2>
      </div>
      ${MORE_SETTINGS.some((key) => changed[key]) ? html`<p class="match-settings__note">${changedMark()}<span>${t("Not the default. A new game starts with the settings of your last one.")}</span></p>` : ""}
      ${aiChoice(room)}
      <div class="${cls("setting-row", changed.rounds && "setting-row--changed")}" data-key="rounds-row">
        <span class="setting-row__label">${settingIcon("trophy", changed.rounds)}<span>${t("Rounds")}</span></span>
        ${stepper({ value: options.rounds, min: room.limits.minRounds, max: room.limits.maxRounds, action: "rounds-step", label: t("Rounds") })}
      </div>
      ${hasAi(room) ? fold({ key: "language", iconName: "globe", label: t("AI language"), changed: changed.language, value: options.aiLanguage ? languageLabel(options.aiLanguage) : t("Each AI's own"), body: languageSetting(room) }) : ""}
      ${fold({ key: "commentator", iconName: "mic", label: t("Commentator"), changed: changed.commentator, value: commentator ? commentator.name : t("Off"), body: commentatorSetting(commentator) })}
      ${fold({ key: "decks", iconName: "dice", label: t("Random topics"), changed: changed.decks, value: deckSummary(room), body: deckSetting(room) })}
      ${fold({ key: "gameplay", iconName: "palette", label: t("Art style"), changed: changed.gameplay, value: gameplayLabel(room), body: gameplaySetting(room) })}
      ${fold({ key: "timer", iconName: "clock", label: t("Time limit"), changed: changed.timer, value: options.timer ? tp("{count} minute", "{count} minutes", options.timerMinutes) : t("Off"), body: timerSetting(room) })}
    </section>`;
}

// Which AI writes (AI text) and which paints (Pictures): Settings' Which AI does what, right here above Rounds, each a row
// of choices a tap switches. A crown marks the one that does the job best: Google writes the best text, OpenAI paints
// the best pictures. It belongs to the computer running PicturePlayoff, not to the game: Restore defaults leaves it as
// it is, nothing marks it as changed, and only an admin changes it (on that computer, or with the admin PIN). A company
// whose key isn't saved leads to its setup page.
const AI_COMPANIES = [["google", "Google"], ["openai", "OpenAI"], ["xai", "Grok"]];

function aiChoice(room) {
  const admin = Boolean(state.boot?.isAdmin);
  const providers = state.boot?.providers || {};
  if (providers.source === "custom") {  // a custom AI does both jobs: there's nothing to choose here
    const name = providers.custom?.name;
    return html`<div class="ai-choice" data-key="ai-choice">
        <div class="setting-row setting-row--ai" data-key="ai-custom-row">
          <span class="setting-row__label">${settingIcon("sparkle")}<span>${t("AI text and pictures")}</span></span>
          <span class="ai-choice__custom">${name ? t("Custom AI: {name}", { name }) : t("Custom AI")}</span>
        </div>
      </div>`;
  }
  return html`<div class="ai-choice" data-key="ai-choice">
      ${aiChoiceRow(room, "text", "edit", t("AI text"), "google", t("Writes the best text"))}
      ${aiChoiceRow(room, "image", "image", t("Pictures"), "openai", t("Paints the best pictures"))}
      ${admin ? "" : html`<p class="hint">${icon("lock")} ${t("Only the computer running PicturePlayoff can change which AI does what.")}</p>`}
    </div>`;
}

function aiChoiceRow(room, job, iconName, label, best, bestText) {
  const providers = state.boot?.providers || {};
  const current = providers[job]?.id;
  const admin = Boolean(state.boot?.isAdmin);
  const choices = current === "demo" ? [...AI_COMPANIES, ["demo", t("Demo")]] : AI_COMPANIES;
  const busyNow = isBusy(`ai-${job}`);
  return html`<div class="setting-row setting-row--ai" data-key="ai-${job}-row">
      <span class="setting-row__label">${settingIcon(iconName)}<span>${label}</span></span>
      <div class="seg seg--small seg--crowned" role="radiogroup" aria-label="${label}">
        ${choices.map(([id, name]) => {
          const on = current === id;
          const keyless = id !== "demo" && !providers.keys?.[id];
          const crowned = id === best;
          return html`<button type="button" role="radio" aria-checked="${on}" data-key="ai-${job}-${id}"
              class="${cls("seg__opt", on && "is-on", keyless && "is-keyless", crowned && "has-crown")}" data-action="lobby-ai" data-job="${job}" data-id="${id}"
              ${!admin || busyNow ? raw("disabled") : ""} title="${crowned ? bestText : keyless ? t("Set up {name} first", { name }) : name}">
              ${crowned ? html`<span class="seg__crown" aria-hidden="true">${icon("crown")}</span>` : ""}${keyless ? icon("key", "seg__key") : ""}<span>${name}</span>${crowned ? html`<span class="sr-only">${bestText}</span>` : ""}</button>`;
        })}
      </div>
    </div>`;
}

// Which settings aren't at their default, to mark them (and to offer Restore defaults): a new game starts with its
// host's last settings, so some may be on that nobody switched on in this lobby. Every game feature is off by default.
// The AI language's default is the screen's (aiLanguageFor, shown once an AI is in the game), and the decks' is a new
// game's: the Starter deck in the screen's language and every custom deck (TopicService.default_decks).
function changedSettings(room) {
  const options = room.options;
  const decks = state.topicDecks;
  const usual = decks ? [starterDeck(lang())?.id, ...decks.filter((deck) => !deck.starter).map((deck) => deck.id)].filter(Boolean) : null;
  const chosen = options.topicDecks || [];
  const language = (options.aiLanguage || "").trim().toLowerCase();
  return {
    people: Boolean(options.usePeople),
    videos: Boolean(options.videos),
    music: Boolean(options.music),
    gameplay: options.gameplay === "style_each_round",
    rounds: options.rounds !== room.limits.defaultRounds,
    timer: Boolean(options.timer),
    commentator: Boolean(lobbyCommentator(room)),
    language: hasAi(room) && language !== aiLanguageFor().toLowerCase(),
    voices: Boolean(options.voices),
    decks: Boolean(usual) && (chosen.length !== usual.length || usual.some((id) => !chosen.includes(id))),
    aiPictures: hasAiContestants(room) && options.aiPictures !== "humorous",
    chattiness: hasAi(room) && options.chattiness !== "normal",
  };
}

// ------------------------------------------------------------- what it costs
// What the game will cost on the AI services, roughly. The server works it out for the host from the players and
// settings (costs.py), so it follows every change. One line with the cost of a round; opened, what a round is made
// of, what happens once a game, the whole game and what can add to it. ElevenLabs (AI voices, music) is paid for
// with the credits of its plan, so its parts say how many credits they take, and the dollar amounts leave them out.
const SERVICE_NAMES = { openai: "OpenAI", google: "Google", xai: "Grok", elevenlabs: "ElevenLabs" };
const serviceName = (id) => (id === "custom" ? t("Custom AI") : SERVICE_NAMES[id] || id);
const credits = (count) => tp("{count} credit", "{count} credits", Math.round(count));

function costSetting(cost) {
  // A custom AI: free when it runs on this computer, else at the prices its custom_ai.json gives, or not counted.
  if (cost.customAi && cost.perGame <= 0 && !cost.creditsPerGame) {
    const local = cost.customAi.local;
    return fold({ key: "cost", iconName: "coin", label: t("Estimated cost"), value: local ? t("Free on this computer") : t("Not counted"),
      className: "fold--cost", body: html`<p class="hint">${local ? t("Your custom AI runs on this computer, so the game costs no money.")
        : t("Your custom AI's prices aren't known here. Its coding agent can add them to custom_ai.json (prices).")}</p>` });
  }
  if (cost.perGame <= 0 && !cost.creditsPerGame) {
    return fold({ key: "cost", iconName: "coin", label: t("Estimated cost"), value: t("Free"), className: "fold--cost",
      body: html`<p class="hint">${t("The offline demo doesn't use any AI service, so this game costs nothing.")}</p>` });
  }
  const perRound = cost.perRound > 0 ? t("{amount} a round", { amount: money(cost.perRound) })
    : tp("{count} credit a round", "{count} credits a round", cost.creditsPerRound);
  const value = html`${cost.custom.length ? icon("warn", "fold__warn") : ""}${perRound}`;
  return fold({ key: "cost", iconName: "coin", label: t("Estimated cost"), value, className: "fold--cost", body: costBreakdown(cost) });
}

function costBreakdown(cost) {
  const custom = cost.custom.map((entry) => t("{setting} ({service})", { setting: entry.setting, service: serviceName(entry.provider) }));
  const row = (part) => html`<li class="cost__row" data-key="cost-${part.key}">
      <span class="cost__what">${costLabel(part)}<small>${costDetail(part)}</small></span>
      <span class="${cls("cost__amount", part.credits !== undefined && "cost__amount--credits")}">${part.credits !== undefined ? credits(part.credits) : money(part.cost)}</span>
    </li>`;
  const whole = tp("Whole game, {count} round", "Whole game, {count} rounds", cost.rounds);
  return html`<div class="cost">
      ${custom.length ? notice("warn", t("Your own values have no price here: {settings}. The estimate uses the default prices instead, so the real cost may differ.", { settings: formatList(custom) })) : ""}
      <p class="cost__group">${t("Each round")}</p>
      <ul class="cost__list">${cost.round.map(row)}</ul>
      ${cost.once.length ? html`<p class="cost__group">${t("Once a game")}</p><ul class="cost__list">${cost.once.map(row)}</ul>` : ""}
      ${cost.perGame > 0 ? html`<p class="cost__total"><span>${whole}</span>
        <strong>${t("about {amount}", { amount: money(cost.perGame) })}</strong></p>` : ""}
      ${cost.creditsPerGame ? html`<p class="cost__total cost__total--credits"><span>${cost.perGame > 0 ? t("ElevenLabs credits, whole game") : whole}</span>
        <strong>${t("about {amount}", { amount: credits(cost.creditsPerGame) })}</strong></p>` : ""}
      <ul class="cost__notes">${costNotes(cost).map((note) => html`<li>${note}</li>`)}</ul>
    </div>`;
}

function costLabel(part) {
  const service = serviceName(part.provider);
  if (part.key === "pictures") return tp("{count} picture ({service})", "{count} pictures ({service})", part.count, { service });
  if (part.key === "writing") return t("What AI players write ({service})", { service });
  if (part.key === "musicPlans") return t("AI plans the music ({service})", { service });
  if (part.key === "videoPlan") return t("AI plans the winner video ({service})", { service });
  if (part.key === "video") return t("Winner video ({service})", { service });
  if (part.key === "voices") return t("AI voices ({service})", { service });
  if (part.key === "music") return t("Music ({service})", { service });
  if (part.key === "hello") return t("AI hellos and goodbyes ({service})", { service });
  if (part.key === "helloVoices") return t("Hellos and goodbyes read aloud ({service})", { service });
  if (part.key === "memory") return t("AI players' diaries ({service})", { service });
  if (part.key === "voiceProfiles") return tp("AI works out {count} new voice ({service})", "AI works out {count} new voices ({service})", part.count, { service });
  if (part.key === "newVoices") return tp("A voice for {count} new character ({service})", "Voices for {count} new characters ({service})", part.count, { service });
  return part.key;
}

function costDetail(part) {
  if (part.key === "pictures") {
    // With people references on, a picture is taken to show about half of the people the game can put in it.
    const people = Math.max(1, Math.round(part.people || 0));
    return part.people ? tp("About {amount} each, with photos of about {count} person in each", "About {amount} each, with photos of about {count} people in each", people, { amount: money(part.each) })
      : t("About {amount} each", { amount: money(part.each) });
  }
  if (part.key === "writing") return t("Topics, picture ideas, votes and chat");
  if (part.key === "musicPlans") return tp("For {count} picture, from what it shows", "For {count} pictures, from what they show", part.count);
  if (part.key === "videoPlan") return t("What happens before or after the picture, with the people in it");
  if (part.key === "video") return tp("{count} second long", "{count} seconds long", part.seconds);
  if (part.key === "voices" || part.key === "helloVoices") return tp("About {count} character read aloud", "About {count} characters read aloud", part.characters);
  if (part.key === "music") return tp("{count} soundtrack, {seconds} seconds each", "{count} soundtracks, {seconds} seconds each", part.count, { seconds: part.seconds });
  if (part.key === "hello") return t("When the game starts and when the champion is crowned");
  if (part.key === "memory") return t("Written after the game, so they remember it in later games");
  if (part.key === "voiceProfiles") return part.provider === "custom" ? t("What each new voice sounds like, before your custom AI makes it")
    : t("What each new voice sounds like, before ElevenLabs makes it");
  if (part.key === "newVoices") return t("A character keeps its voice for later games");
  return "";
}

// What can make the real cost differ, in a few short lines. A retake or a chat message adds dollars, ElevenLabs
// credits, or both.
function costNotes(cost) {
  const adds = (amount, count) => (amount > 0 && count > 0 ? t("{amount} and {credits}", { amount: money(amount), credits: credits(count) })
    : amount > 0 ? money(amount) : count > 0 ? credits(count) : "");
  const retake = adds(cost.retake, cost.retakeCredits);
  const message = adds(cost.chatMessage, cost.chatMessageCredits);
  return [
    retake ? t("Each retake adds about {amount}.", { amount: retake }) : "",
    message ? t("AI players answer every chat message: one a round is counted, and each one more adds about {amount}.", { amount: message }) : "",
    cost.creditsPerGame ? t("ElevenLabs is paid with your plan's credits, not in dollars, so the dollar amounts leave it out.") : "",
    t("The real cost depends on what everyone writes and how the AI answers."),
    cost.customAi ? t("The prices are the ones in your custom AI's custom_ai.json.")
      : t("Prices checked: {date}", { date: longDate(cost.checked) }), // no full stop: some languages end a date with one
  ].filter(Boolean);
}

// The game's one AI commentator, if the host added one.
function lobbyCommentator(room) {
  return room.players.find((p) => p.role === "observer" && !p.left) || null;
}

// Switching the commentator on opens the list of AI characters to pick one from; it shows as on while
// that list is open, and off again if it's closed without a pick. Switching it off removes them.
function commentatorSetting(commentator) {
  const picking = state.ui.sheet?.type === "ai" && state.ui.sheet.role === "observer";
  return html`${toggle({ name: "commentator", checked: Boolean(commentator) || picking, action: "commentator-toggle", label: t("Add an AI commentator"),
      hint: t("An AI character who watches every round and says in the chat which picture they'd have picked. They don't create pictures or vote, so they don't count as players.") })}
    ${commentator ? html`${plate(commentator, { open: true, meta: html`${playerTags(commentator)}${aiGettingReady(commentator)}` })}
      <button type="button" class="text-btn" data-action="open-ai-sheet" data-role="observer">${icon("mic")} ${t("Choose another commentator")}</button>` : ""}`;
}

// How the game picks art styles (the lobby's Art style setting, room option `gameplay`): everyone their own
// (`default`), or one per round from whoever picks the topic (`style_each_round`).
function gameplayName(gameplay) {
  return gameplay === "style_each_round" ? t("One style per round") : t("Everyone picks their own");
}

// Style each round: the themes of the style library the host picked for this game (none: every theme).
function gameThemes(room) {
  const chosen = room.options.styleThemes || [];
  return sortedThemes().filter((theme) => chosen.includes(theme.id));
}

// The gameplay, with the themes its styles come from when the host picked some.
function gameplayLabel(room) {
  const name = gameplayName(room.options.gameplay);
  const themes = styleEachRound(room) ? gameThemes(room) : [];
  return themes.length ? `${name} · ${themes.map((theme) => themeName(theme.name)).join(", ")}` : name;
}

function gameplaySetting(room) {
  const value = room.options.gameplay || "default";
  return html`<div class="seg seg--stack" role="radiogroup" aria-label="${t("Art style")}">
      ${["default", "style_each_round"].map((key) => html`<button type="button" role="radio"
          aria-checked="${value === key}" class="${cls("seg__opt", value === key && "is-on")}" data-action="set-gameplay" data-value="${key}">${gameplayName(key)}</button>`)}
    </div>
    <p class="hint">${value === "style_each_round"
      ? t("Whoever picks the topic also picks one art style for everyone in that round, or a Style surprise: a random style nobody sees until their own picture is painted.")
      : t("Everyone picks a style for their own picture when they write it. Before each round the host picks how AI players paint: Default (photorealistic), AI preferred (each in their own favorite style) or Custom (one style from the library).")}</p>
    ${value === "style_each_round" ? styleThemesSetting(room) : ""}`;
}

// Style each round: which themes of the style library the rounds' styles come from, every theme or the
// ones the host picks (like topic decks). A Style surprise is drawn from them too; Photorealistic stays.
function styleThemesSetting(room) {
  const usable = (style) => style.usable !== false;
  const themes = sortedThemes().filter((theme) => theme.styles.some(usable));
  const chosen = room.options.styleThemes || [];
  const count = themes.filter((theme) => !chosen.length || chosen.includes(theme.id))
    .reduce((sum, theme) => sum + theme.styles.filter(usable).length, 0);
  return html`<p class="sub-setting__label">${t("Which styles")} ${state.artStyles ? html`<span class="field__hint">${tp("{count} style in this game", "{count} styles in this game", count)}</span>` : ""}</p>
    ${state.artStyles === null ? spinner() : html`<div class="chip-row">
        <button type="button" class="${cls("chip", !chosen.length && "is-on")}" data-action="game-style-theme" data-id="" aria-pressed="${!chosen.length}">${t("All styles")}</button>
        ${themes.map((theme) => {
          const on = chosen.includes(theme.id);
          return html`<button type="button" class="${cls("chip", on && "is-on")}" data-action="game-style-theme" data-id="${theme.id}" aria-pressed="${on}">${themeName(theme.name)}<span class="chip__count">${theme.styles.filter(usable).length}</span></button>`;
        })}
      </div>`}
    <p class="hint">${chosen.length && state.artStyles && !count ? t("These themes have no styles left, so the game uses every style.")
      : t("Each round's style comes from these themes, and so does a Style surprise. Photorealistic is always there too.")}</p>
    <a class="text-btn" href="/art" data-link>${icon("palette")} ${t("See every style on the Art page")}</a>`;
}

// A brand-new AI player is still getting its personality and portrait.
function aiGettingReady(p) {
  return p.kind === "ai" && p.activity ? html`<span class="plate__busy">${spinner()} ${p.activity}…</span>` : "";
}

// Who this game's pictures can show: everyone in People, or only the tags the host picked, then the AI players
// in the game with their portraits (the commentator too). An AI player called like someone in People stays out,
// since the name is that person's, as on the server (GameRoom.pictured_ai).
function roomPeople(room) {
  const all = state.people || [];
  const tags = (room.options.peopleTags || []).map((name) => name.toLowerCase());
  const people = tags.length ? all.filter((person) => (person.tags || []).some((name) => tags.includes(name.toLowerCase()))) : all;
  const taken = new Set(people.map((person) => person.name.toLowerCase()));
  const ai = [];
  for (const player of room.players) {
    const name = player.name.toLowerCase();
    if (player.kind !== "ai" || player.left || !player.avatarUrl || taken.has(name)) continue;
    taken.add(name);
    ai.push({ id: `ai-${player.id}`, name: player.name, frontUrl: player.avatarUrl, ai: true });
  }
  return [...people, ...ai];
}

// People in the pictures, once its card is switched on: who can be in them (real people from their photos in People,
// added on the People page, and the AI players from their portraits), and which tags of People this game keeps to.
function peopleDetails(room) {
  const tags = state.peopleTags || [];
  const chosen = (room.options.peopleTags || []).map((name) => name.toLowerCase());
  const everyone = roomPeople(room);
  const count = everyone.length;
  const ai = everyone.some((person) => person.ai);
  return html`<p>${count ? html`${tp("Players and AI can put {count} person into pictures.", "Players and AI can put {count} people into pictures.", count)}${ai ? html` ${t("The AI players are among them, with their portraits.")}` : ""}`
      : t("Nobody is in this game's People yet. Add people and their photos on the People page.")}</p>
    ${tags.length ? html`<p class="sub-setting__label">${t("Which people")} <span class="field__hint">${tp("{count} person in this game", "{count} people in this game", count)}</span></p>
      <div class="chip-row">
        <button type="button" class="${cls("chip", !chosen.length && "is-on")}" data-action="people-tag" data-tag="" aria-pressed="${!chosen.length}">${t("Everyone")}</button>
        ${tags.map((name) => {
          const pressed = chosen.includes(name.toLowerCase());
          return html`<button type="button" class="${cls("chip", pressed && "is-on")}" data-action="people-tag" data-tag="${name}" aria-pressed="${pressed}">${name}</button>`;
        })}
      </div>` : html`<p class="hint">${t("Tag people on the People page (like “Smith family”) to play with one group at a time.")}</p>`}
    <a class="text-btn" href="/people" data-link>${icon("people")} ${t("Manage people and tags")}</a>`;
}

// Random topic starts with the host's Starter deck and every custom deck. At least one stays on.
function deckSummary(room) {
  const chosen = room.options.topicDecks || [];
  return sortedDecks().filter((deck) => chosen.includes(deck.id)).map(deckLabel).join(", ");
}

function deckSetting(room) {
  const chosen = room.options.topicDecks || [];
  return html`<p class="hint">${t("Where Random topic picks from, when it's someone's turn to choose the topic.")}</p>
    ${state.topicDecks === null ? spinner() : html`<div class="chip-row">
        ${sortedDecks().map((deck) => {
          const on = chosen.includes(deck.id);
          return html`<button type="button" class="${cls("chip", "chip--deck", on && "is-on")}" data-action="topic-deck" data-id="${deck.id}" aria-pressed="${on}"><span>${deckLabel(deck)}</span><span class="chip__count">${deck.count}</span></button>`;
        })}
      </div>`}
    <a class="text-btn" href="/settings/topics" data-link>${icon("dice")} ${t("Manage topic decks")}</a>`;
}

// ------------------------------------------------------------ AI player sheet
// The characters to pick from, then the form that creates a new one. With characters to scroll past (a long list on a
// phone), a button at the top leads down to the form, and a search that finds nobody offers to create them.
function aiSheet(room, role) {
  const characters = listedCharacters(state.characters);
  const inGame = new Set(room.players.filter((p) => !p.left).map((p) => p.characterId).filter(Boolean));
  const observer = role === "observer";
  const query = draft("aiSearch").trim();
  const shown = matchByName(characters || [], query);
  const search = characters?.length > 6 || query ? html`<input class="input input--search" type="search" placeholder="${t("Search by name")}" value="${draft("aiSearch")}"
      data-bind="aiSearch" aria-label="${t("Search AI characters by name")}" autocomplete="off">` : "";
  const create = shown.length ? button({ label: observer ? t("Create a new commentator") : t("Create a new AI player"), action: "ai-new", kind: "ghost", iconName: "plus" }) : "";
  const card = (c) => {
    const added = inGame.has(c.id);
    return html`<li data-key="pk-${c.id}"><button type="button" class="${cls("pick-card", added && "is-added")}" data-action="ai-pick" data-id="${c.id}" data-role="${role}" ${added ? raw("disabled") : ""}>
        ${avatar({ name: c.name, avatarUrl: c.portraitUrl, color: "#7C9CFF" }, "lg")}
        <span class="pick-card__name">${c.name}</span>
        <span class="pick-card__meta">${added ? t("In this game") : c.status === "ready" ? (c.summary || c.description || t("Ready")) : c.status === "error" ? t("Needs attention") : t("Getting ready…")}</span>
      </button></li>`;
  };
  // The ones that come with the game in their own group (it folds away), then the ones people made.
  const starters = shown.filter((c) => c.starter);
  const own = shown.filter((c) => !c.starter);
  const list = characters === null ? html`<div class="center-pad">${spinner()}</div>`
    : characters.length && !shown.length ? html`<div class="ai-none"><p class="hint">${t("No characters match “{query}”.", { query })}</p>
        ${button({ label: t("Create “{name}”", { name: query.slice(0, 30) }), action: "ai-new", kind: "ghost", iconName: "sparkle", data: { name: query.slice(0, 30) } })}</div>`
    : characters.length ? html`<div class="pick-groups">
        ${starters.length ? starterGroup({ count: starters.length, searching: Boolean(query), heading: "h3", body: html`<ul class="pick-grid">${starters.map(card)}</ul>` }) : ""}
        ${own.length ? ownGroup({ count: own.length, heading: "h3", body: html`<ul class="pick-grid">${own.map(card)}</ul>` }) : ""}
      </div>`
      : html`<p class="hint">${t("No AI characters yet. Create the first one below.")}</p>`;
  const current = observer ? lobbyCommentator(room) : null;
  const body = html`
    <p class="sheet__lead">${observer
      ? tm("Commentators are <strong>not players</strong>: they don't create pictures or vote. They watch every round and say in the chat which picture they would have picked.")
      : t("AI players play just like people: they choose topics, create their own pictures, vote and chat. Pick one below or create a new one.")}
      ${current ? t("A game has one commentator, so whoever you pick takes over from {name}.", { name: current.name }) : ""}</p>
    ${search || create ? html`<div class="ai-tools">${search}${create}</div>` : ""}
    ${list}
    <form class="new-ai" id="new-ai" data-submit="ai-create" data-role="${role}">
      <h3 class="new-ai__title">${icon("sparkle")} ${observer ? t("Create a new commentator") : t("Create a new AI player")}</h3>
      <label class="field"><span class="field__label">${t("Name")}</span>
        <input class="input" name="name" maxlength="30" required placeholder="${observer ? t("e.g. Iris, Bob Ross, Grandma Olga") : t("e.g. Sherlock Holmes, Mira, Shrek")}" value="${draft("aiName")}" data-bind="aiName"></label>
      <label class="field"><span class="field__label">${t("Description")} <span class="field__hint">${t("Optional")}</span></span>
        <textarea class="textarea" name="description" rows="2" maxlength="600" placeholder="${t("e.g. a sarcastic fashion critic who loves surreal elegance")}" data-bind="aiDescription">${draft("aiDescription")}</textarea></label>
      <p class="hint">${t("Their personality, portrait and favorite art style are created by AI and saved for future games.")}</p>
      ${button({ label: observer ? t("Create and add to the booth") : t("Create and add to the game"), type: "submit", busyKey: "ai-create", block: true })}
    </form>`;
  return sheetFrame({ title: current ? t("Choose another commentator") : observer ? t("Add a commentator") : t("Add an AI player"), body, wide: true });
}

// ================================================================ warm-up
function preparingView(room) {
  const ai = room.players.filter((p) => p.kind === "ai" && !p.left);
  return html`<section class="warmup">
      ${guide(t("Getting the AI players ready"), t("It takes a few seconds. The game moves on by itself."))}
      <ul class="warmup__list">${ai.map((p) => html`<li data-key="wu-${p.id}">${plate(p, {
        meta: p.state === "ready" ? (p.prepNote || t("Ready")) : (p.activity || t("Waiting")),
        extra: p.state === "ready" ? html`<span class="state-pill state-pill--done">${icon("check")}</span>` : spinner(),
      })}</li>`)}</ul>
    </section>`;
}

// ================================================================== line-up
// Before round 1: who's playing. In One style per round, the host's style for the round (when an AI player
// picks the topic) comes first, right under the instruction; the players' cards follow (a tap opens the
// whole bio). How AI players paint, in Everyone picks their own, is a switch above Start round.
function readyView(room) {
  const contestants = room.players.filter((p) => p.role === "contestant" && !p.left);
  const observers = room.players.filter((p) => p.role === "observer" && !p.left);
  const host = room.me.isHost;
  const rules = t("Each round everyone gets the same topic and describes a picture. AI paints it, then everyone votes.");
  const mine = nextChooser(room)?.isMe ? ` ${styleEachRound(room) ? t("You pick the first topic and its art style.") : t("You pick the first topic.")}` : "";
  return html`<section class="lineup">
      ${host ? guide(t("Start round {number} when everyone is ready", { number: 1 }), startRoundText(room), { tone: "turn", iconName: "play" })
        : guide(t("Waiting for {name} to start round {number}", { name: hostName(room), number: 1 }), `${rules}${mine}`, { actions: rulesButton() })}
      ${host ? nextRoundPanel(room, 1) : ""}
      <div class="lineup__head">
        <h2 class="section-title">${t("Tonight's line-up")}</h2>
        <p class="screen-lead">${tp("{count} player", "{count} players", contestants.length)} · ${tp("{count} round", "{count} rounds", room.totalRounds)}${room.options.timer
          ? html` · ${tp("{count} minute to write", "{count} minutes to write", room.options.timerMinutes)}` : ""}. ${t("Most round wins takes the crown.")}</p>
      </div>
      <ul class="lineup__grid">${contestants.map((p, i) => html`<li class="lineup__card" style="--team:${p.color};--i:${i}" data-key="lu-${p.id}">
          <button type="button" class="lineup__open" data-action="player-card" data-id="${p.id}" aria-label="${t("About {name}", { name: p.name })}">
            ${avatar(p, "lg")}
            <span class="lineup__body">
              <span class="lineup__name">${p.name}</span>
              <span class="lineup__tags">${playerTags(p)}</span>
              ${p.bio ? html`<span class="lineup__bio">${p.bio}</span>` : ""}
            </span>
          </button>
        </li>`)}</ul>
      ${observers.length ? html`<h2 class="section-title">${t("In the commentary booth")} <span class="count">${t("not playing")}</span></h2>
        <ul class="roster__list">${observers.map((p) => html`<li data-key="lu-${p.id}">${plate(p, { meta: p.bio, open: true })}</li>`)}</ul>` : ""}
    </section>`;
}

function hostName(room) {
  return room.players.find((p) => p.isHost)?.name || t("the host");
}

// Who picks the next round's topic (the server's turn order).
function nextChooser(room) {
  return playersById(room).get(room.nextChooserId) || null;
}

// The lobby's Gameplay setting. In Style each round a person who picks the topic picks everyone's art
// style with it; when an AI player picks the topic, the host picks the style (GameRoom.start_round).
const styleEachRound = (room) => room?.options?.gameplay === "style_each_round";
const picksOwnStyle = (room, chooser) => styleEachRound(room) && chooser?.kind === "human";
const hasAi = (room) => room.players.some((p) => p.kind === "ai" && !p.left); // an AI player or the commentator
const hasAiContestants = (room) => room.players.some((p) => p.kind === "ai" && p.role === "contestant" && !p.left);

// Default gameplay: how AI players paint in the next round, the host's choice before each round: "default"
// (photorealistic pictures), "ai_preferred" (each in their own favorite style) or "ai_theme" (Custom: all in one library
// style the host picks, `styleId`). Until the host changes it, it stays as it was last round, so a reload keeps it.
function aiArt(room) {
  const kept = state.ui.aiArt;
  if (kept?.game === room.gameId) return kept;
  const style = room.round?.artStyle;
  if (style?.mode === "ai_preferred") return { mode: "ai_preferred" };
  if (style?.mode === "ai_theme" && style.aiStyle?.id) return { mode: "ai_theme", styleId: style.aiStyle.id };
  return { mode: "default" };
}

// The library style picked for the AI players (Custom): its name, also while the library is still loading (the last
// round's), or null when it's gone from the library.
function aiArtStyle(room, choice) {
  if (choice.mode !== "ai_theme" || !choice.styleId) return null;
  const style = findStyle(choice.styleId);
  if (style) return style;
  const last = room.round?.artStyle?.aiStyle;
  return state.artStyles === null && last?.id === choice.styleId ? last : null;
}

// Custom: the style picker, with the library's styles (no Photorealistic or Style surprise: those are the other choices).
function openAiArtPicker(room) {
  const current = aiArt(room);
  const selected = current.mode === "ai_theme" && findStyle(current.styleId) ? current.styleId : null;
  openSheet({ type: "style-pick", target: "aiArt", purpose: "ai", title: t("Art style for the AI players"), selected, detail: false, themes: [] });
  hooks.loadArtStyles();
}

const AI_ART_MODES = [["default", () => t("Default")], ["ai_preferred", () => t("AI preferred")], ["ai_theme", () => tc("AI players' art style", "Custom")]];

// That choice, right above the host's Start round at the bottom of the screen, so it's in sight whenever a round
// starts (before round 1 and after each round's results) without taking room on the page. Custom opens the style
// picker; under the choices, one line says what it means.
function aiArtChoice(room) {
  if (styleEachRound(room) || !hasAiContestants(room)) return "";
  const choice = aiArt(room);
  const style = aiArtStyle(room, choice);
  const note = choice.mode === "ai_preferred" ? t("Each AI player paints in their own favorite style.")
    : choice.mode === "ai_theme" ? (style ? t("AI players paint in {style}.", { style: style.name }) : t("Pick the art style AI players paint in."))
      : t("AI players paint photorealistic pictures.");
  return html`<div class="ai-art" data-key="ai-art">
      <div class="ai-art__row">
        <span class="ai-art__label" id="ai-art-label">${icon("robot")}<span>${t("AI players' art style")}</span></span>
        <div class="seg seg--small" role="radiogroup" aria-labelledby="ai-art-label">
          ${AI_ART_MODES.map(([mode, label]) => html`<button type="button" role="radio" aria-checked="${choice.mode === mode}"
              class="${cls("seg__opt", choice.mode === mode && "is-on")}" data-action="ai-art" data-mode="${mode}">${label()}</button>`)}
        </div>
      </div>
      <p class="ai-art__note">${note}${choice.mode === "ai_theme" ? html` <button type="button" class="text-btn" data-action="ai-art" data-mode="ai_theme">${style ? t("Change") : t("Choose")}</button>` : ""}</p>
    </div>`;
}

// The style the topic chooser picked for this round (a pick from an earlier round doesn't count).
function topicArtPick(room) {
  const pick = state.ui.artPick;
  return pick.roundId && pick.roundId === room.round?.id ? pick : null;
}

// The round the host's Start round button opens next, in this game.
const nextRoundKey = (room) => `${room.gameId}:${(room.roundsPlayed || 0) + 1}`;

// The style the host picked for the next round when an AI player picks its topic. Like the topic
// chooser's, a pick only counts for the round it was made for: every round needs a new one.
function hostArtPick(room) {
  const pick = state.ui.hostArt;
  return pick.forRound && pick.forRound === nextRoundKey(room) ? pick : null;
}

const pickReady = (pick) => Boolean(pick?.mode) && (pick.mode !== "theme" || Boolean(findStyle(pick.styleId)));

// The host's instruction before round 1, after its title: who picks the first topic (and, when an AI player
// does in One style per round, that the host picks the style).
function startRoundText(room) {
  const chooser = nextChooser(room);
  if (!chooser) return "";
  if (styleEachRound(room) && !picksOwnStyle(room, chooser)) return t("{name} (AI) picks the topic, so you pick the art style.", { name: chooser.name });
  if (chooser.isMe) return styleEachRound(room) ? t("You pick the first topic and its art style.") : t("You pick the first topic.");
  return picksOwnStyle(room, chooser) ? t("{name} picks the first topic and its art style.", { name: chooser.name })
    : t("{name} picks the first topic.", { name: chooser.name });
}

// One style per round: the host's choice before a round, when an AI player picks the topic (the style
// everyone uses). After a round it also says whose choice the next round's style is (before round 1 the
// guide says so). Everyone picks their own has its one choice right above Start round (aiArtChoice).
function nextRoundPanel(room, number) {
  if (!styleEachRound(room)) return "";
  const chooser = nextChooser(room);
  const label = html`<span class="next-round__label">${t("Round {number} art style", { number })}</span>`;
  if (picksOwnStyle(room, chooser)) {
    if (number === 1) return "";
    return html`<div class="next-round" style="--team:${chooser.color}">
        ${avatar(chooser, "md")}
        <div class="next-round__style">${label}
          <span class="next-round__name">${chooser.isMe ? t("Your choice") : t("{name}'s choice", { name: chooser.name })}</span>
        </div>
      </div>`;
  }
  return html`<div class="next-round">
      <div class="next-round__style">${label}
        ${styleCard(pickEntry(hostArtPick(room), "round"), { action: "open-style-picker",
          data: { target: "hostArt", purpose: "round", title: t("Art style for round {number}", { number }) } })}
        ${chooser && number > 1 ? html`<span class="next-round__hint">${t("{name} (AI) picks the topic, so you pick the art style.", { name: chooser.name })}</span>` : ""}
      </div>
    </div>`;
}

// The host's Start round (or Crown the champion) at the bottom of the screen. In One style per round, when
// an AI player picks the next topic, it waits for the host's style (a tap opens the styles). The crowning
// waits for the highlight videos still being made (a tap shows the one on screen).
function startRoundButton(room) {
  const last = room.phase === "results" && room.roundsPlayed >= room.totalRounds;
  const number = (room.roundsPlayed || 0) + 1;
  const go = last ? { label: t("Crown the champion"), action: "finish-game", busyKey: "finish", iconName: "trophy" }
    : { label: t("Start round {number}", { number }), action: "start-round", busyKey: "round", iconName: "play" };
  const base = { ...go, big: true, block: true };
  if (last && videosPending(room)) {
    return button({ ...base, blocked: true, action: "show-blocker", data: { target: "video" }, note: t("Waiting for the highlight video") });
  }
  if (!last && !styleEachRound(room) && hasAiContestants(room) && aiArt(room).mode === "ai_theme" && state.artStyles
      && !aiArtStyle(room, aiArt(room))) {
    return button({ ...base, blocked: true, action: "ai-art", data: { mode: "ai_theme" }, note: t("Pick the AI players' art style first") });
  }
  if (!last && styleEachRound(room) && !picksOwnStyle(room, nextChooser(room)) && !pickReady(hostArtPick(room))) {
    return button({ ...base, blocked: true, action: "open-style-picker", note: t("Pick the art style first"),
      data: { target: "hostArt", purpose: "round", title: t("Art style for round {number}", { number }) } });
  }
  return button(base);
}

// ==================================================================== topic
function topicView(room) {
  const round = room.round;
  const byId = playersById(room);
  const chooser = byId.get(round.chooserId);
  const hostOverride = room.me.isHost && chooser && chooser.kind === "human" && !chooser.isMe && state.ui.hostPicksTopic;
  if (room.me.isChooser || hostOverride) return topicChooser(room, hostOverride ? chooser : null);
  const person = chooser?.kind === "human";
  const withStyle = picksOwnStyle(room, chooser);
  const hostCanPick = room.me.isHost && person && !chooser.isMe;
  const title = !chooser ? t("Choosing the topic") : withStyle ? t("{name} is choosing the topic and art style", { name: chooser.name })
    : t("{name} is choosing the topic", { name: chooser.name });
  return html`${guide(title, t("Everyone gets the same topic. Then you'll describe a picture for it."))}
    <section class="topic-wait">
      ${chooser ? html`<div class="spot" style="--team:${chooser.color}">${avatar(chooser, "xl")}</div>
        <p class="topic-wait__name">${chooser.name}${person ? "" : html` <span class="topic-wait__doing">${chooser.activity || t("Thinking")}…</span>`}</p>` : ""}
      ${!withStyle && sharedStyle(room) ? artStyleChip(round.artStyle) : ""}
      ${hostCanPick ? button({ label: withStyle ? t("Choose the topic and art style for {name}", { name: chooser.name }) : t("Choose the topic for {name}", { name: chooser.name }),
        action: "host-pick-topic", kind: "ghost", iconName: "edit" }) : ""}
    </section>`;
}

// A person's turn: the topic, and in One style per round everyone's art style with it.
function topicChooser(room, forPlayer) {
  const value = draft("topic");
  const withStyle = styleEachRound(room);
  const entry = pickEntry(topicArtPick(room), "round");
  const title = forPlayer
    ? withStyle ? t("Choose the topic and art style for {name}", { name: forPlayer.name }) : t("Choose the topic for {name}", { name: forPlayer.name })
    : withStyle ? t("Your turn: choose the topic and art style") : t("Your turn: choose the topic");
  return html`${guide(title, withStyle
      ? tm("Type an idea or tap <strong>Random topic</strong>, pick the art style, then press <strong>Lock in topic</strong>.")
      : tm("Type an idea or tap <strong>Random topic</strong>, then press <strong>Lock in topic</strong>."),
      { tone: "turn", iconName: "edit" })}
    <section class="topic-pick">
      <form data-submit="topic-submit" class="stack">
        <label class="field"><span class="field__label field__label--big">${forPlayer ? t("Topic for {name}", { name: forPlayer.name }) : t("Your topic")}</span>
          <textarea class="textarea textarea--topic" rows="2" maxlength="${room.limits.maxTopic}" data-bind="topic"
            placeholder="${t("Any idea, like “a day at the beach”")}" autofocus>${value}</textarea>
        </label>
        <div class="row row--wrap">
          ${button({ label: t("Random topic"), action: "topic-random", kind: "ghost", iconName: "dice", busyKey: "topic-random" })}
        </div>
        ${withStyle ? html`<div class="field">
          <span class="field__label field__label--big">${t("Art style")} <span class="field__hint">${t("Everyone paints in it this round.")}</span></span>
          ${styleCard(entry, { action: "open-style-picker", data: { target: "artPick", purpose: "round", title: t("Art style for round {number}", { number: room.round.number }) },
            hint: entry?.themeName ? t("From the style library: {theme}.", { theme: themeName(entry.themeName) }) : "" })}
        </div>` : ""}
      </form>
    </section>`;
}

// ================================================================== drawing
// Does everyone paint this round in one style (One style per round, a Style surprise)? Then it's worth
// showing with the topic. When each person picks their own, their composer shows it instead.
function sharedStyle(room) {
  const mode = room.round?.artStyle?.mode;
  return Boolean(mode) && !["choice", "ai_preferred", "ai_theme"].includes(mode);
}

// The round's topic, and while people write, the round's style (when everyone shares one) and the clock.
// `compact`: smaller, once the pictures are in (voting, results).
function topicBanner(room, { compact = false } = {}) {
  const round = room.round;
  const style = sharedStyle(room) ? artStyleChip(round.artStyle) : "";
  const timer = room.phase === "drawing" ? timerChip(room) : "";
  return html`<section class="${cls("topic-banner", compact && "topic-banner--compact")}">
      <p class="topic-banner__kicker">${t("Topic")}</p>
      <h1 class="topic-banner__text">${round.topic}</h1>
      ${style || timer ? html`<div class="topic-banner__meta">${style}${timer}</div>` : ""}
    </section>`;
}

function drawingView(room) {
  const me = room.me;
  const mine = room.round.mine;
  let body = "";
  if (me.role === "contestant" && mine) body = composerArea(room, mine);
  // Once the picture is in, it gets the whole width (and its words go under it), so it can be enjoyed
  // without opening it while the others finish.
  const done = Boolean(mine?.submission && !(state.ui.retaking && mine.canRetake) && !mine.generating);
  return html`${drawingGuide(room, mine)}
    ${topicBanner(room)}
    ${body ? html`<div class="${cls("create", done && "create--done")}">${body}</div>` : ""}
    ${progressBoard(room)}`;
}

// With a time limit: has it run out? On this screen it can be up a moment before the server sends
// everyone's descriptions (phones send what their player wrote at zero).
function timeIsUp(room) {
  const timer = room.round?.timer;
  return Boolean(timer && (timer.timeUp || timerEnd(room) <= Date.now()));
}

// The description in the box: what was typed here, else what is being painted or was painted, else
// what the server kept from this phone (with a time limit, so a reload doesn't lose it).
function promptText(mine) {
  return draft("prompt", mine?.pendingPrompt || mine?.submission?.prompt || mine?.draft || "");
}

function drawingGuide(room, mine) {
  const timer = room.round.timer;
  if (room.me.role !== "contestant" || !mine) {
    return guide(t("The players are creating their pictures"), timer && !timer.timeUp
      ? t("Voting starts when everyone is done, or once the time runs out and the last pictures are painted.")
      : t("Voting starts when everyone is done."));
  }
  if (mine.skipped) {
    return guide(t("Time's up"), t("Your picture couldn't be made in time, so you sit this round out. You can still vote."), { tone: "done", iconName: "clock" });
  }
  if (mine.generating) {
    return mine.autoSent ? guide(t("Time's up! What you wrote was sent"), t("AI is painting your picture now. You can chat while you wait."), { iconName: "clock" })
      : guide(t("AI is painting your picture"), t("It usually takes under a minute. You can chat while you wait."));
  }
  if (mine.submission && !(state.ui.retaking && mine.canRetake)) {
    const composing = mine.submission.musicStatus === "composing"; // it's done once its music is in too
    return guide(mine.autoSent ? t("Time's up! Your picture is in") : t("Your picture is in"), isSurprise(room)
      ? t("Keep the art style a secret: others may still be writing.")
      : composing ? t("Now its music is being composed. Voting starts when everyone's pictures and music are done.")
        : t("Voting starts automatically when everyone is done."), { tone: composing ? "wait" : "done" });
  }
  if (timeIsUp(room)) {
    return guide(t("Time's up!"), promptText(mine).trim() ? t("Sending what you wrote…")
      : t("Your box is empty, so the round's topic is sent instead."), { iconName: "clock" });
  }
  return guide(t("Describe your picture"), timer ? t("When time runs out, whatever you've written is sent.")
    : tm("Write what it should show, then press <strong>Create picture</strong>."), { tone: "turn", iconName: "edit" });
}

function composerArea(room, mine) {
  const retaking = state.ui.retaking && mine.canRetake;
  if (mine.skipped) return mine.error ? notice("error", mine.error) : "";
  if (mine.generating) {
    return html`<div class="developing" role="status">
        <div class="developing__frame"><div class="developing__scan"></div><span class="developing__label">${spinner()} ${t("Creating your picture")}</span></div>
        <p class="developing__prompt">“${mine.pendingPrompt}”</p>
      </div>`;
  }
  if (mine.submission && !retaking) {
    const sub = mine.submission;
    return html`<div class="submitted">
        ${picture(sub, { group: "mine", index: 0, mine: false, size: "hero" })}
        <div class="submitted__info">
          <p class="submitted__prompt">“${sub.prompt}”</p>
          ${isSurprise(room) && sub.art?.name ? html`<div class="secret-note" role="status">${icon("eye")}<div>
              <p class="secret-note__title">${t("Your surprise style: {name}", { name: sub.art.name })}</p>
              <p>${t("Keep it secret! Others may still be writing, so don't tell anyone the style yet.")}</p>
            </div></div>`
            : choosingStyles(room) && sub.art?.name ? html`<p class="submitted__style">${icon("palette")} ${sub.art.name}</p>` : ""}
          ${submittedMusic(sub)}
          ${mine.canRetake ? html`<div class="retake">
              <p>${tm("<strong>Not happy?</strong> You get one retake, but only until everyone has created their first picture.")}</p>
              ${button({ label: t("Edit prompt and retake"), action: "retake", kind: "ghost", iconName: "refresh" })}
            </div>`
            : mine.retakeUsed ? html`<p class="hint">${t("Retake used. This is your picture for the round.")}</p>` : ""}
        </div>
      </div>`;
  }
  return composer(room, mine, retaking);
}

// With music on, under your own picture: its music being composed, then its title, or why it has none.
function submittedMusic(sub) {
  if (sub.musicStatus === "composing") return html`<p class="submitted__style">${spinner()} ${t("Composing its music")}</p>`;
  if (sub.musicTitle) return html`<p class="submitted__style">${icon("music")} ${sub.musicTitle}</p>`;
  if (sub.musicError) return html`<p class="submitted__style">${icon("music")} ${t("No music: {reason}", { reason: sub.musicError })}</p>`;
  return "";
}

// What this player is writing this round (the description, the people they tapped, their art style) is
// kept on this device too, so going to another page, or a reload, and coming back keeps all of it.
const COMPOSE_KEY = "compose";

function saveCompose() {
  const room = state.room;
  if (state.route.name !== "room" || room?.phase !== "drawing" || !room.round?.id) return;
  storage.set(COMPOSE_KEY, { round: room.round.id, prompt: promptText(room.round.mine), people: state.ui.people, art: state.ui.myArt });
}

// Every room view comes through here (main.js). A new round starts with an empty composer and a
// photorealistic picture (a style picked last round doesn't carry over), unless this device kept what its
// player wrote for that round.
export function followRound(room) {
  const round = room?.round?.id || null;
  if (!round || state.ui.composeRound === round) return;
  state.ui.composeRound = round;
  state.ui.retaking = false;
  state.ui.myArt = { mode: "default", styleId: null };
  const saved = storage.get(COMPOSE_KEY, null);
  if (saved?.round === round) {
    if (typeof saved.prompt === "string") setDraft("prompt", saved.prompt);
    state.ui.people = Array.isArray(saved.people) ? saved.people.map(String) : [];
    if (["default", "free", "theme"].includes(saved.art?.mode)) {
      state.ui.myArt = { mode: saved.art.mode, styleId: saved.art.mode === "theme" ? String(saved.art.styleId || "") || null : null };
    }
  } else {
    delete state.ui.drafts.prompt; // then the box shows what the server kept, if anything (with a time limit)
    state.ui.people = [];
  }
}

// In "Players' choice" and "AI/player choice" rounds (Default gameplay) every person picks the style of
// their own picture.
function choosingStyles(room) {
  return ["choice", "ai_preferred", "ai_theme"].includes(room.round?.artStyle?.mode);
}

// Style each round's Style surprise: nobody sees the style until their own picture is painted.
const isSurprise = (room) => room.round?.artStyle?.mode === "surprise";

// The style a person picked for their own picture, as the server wants it (only in those rounds).
function myArtChoice(room) {
  if (!choosingStyles(room)) return {};
  const art = state.ui.myArt;
  return { artMode: art.mode, artStyleId: art.mode === "theme" ? art.styleId : null };
}

function myArtField() {
  const entry = pickEntry(state.ui.myArt, "mine") || basicStyles("mine")[0];
  return html`<div class="field">
      <span class="field__label field__label--big">${t("Your art style")}</span>
      ${styleCard(entry, { action: "open-style-picker", data: { target: "myArt", purpose: "mine", title: t("Your art style") } })}
    </div>`;
}

// Style each round: the style everyone paints in, to look at (a Style surprise stays a mystery).
function roundStyleField(room) {
  const style = room.round.artStyle;
  if (!style) return "";
  if (style.hidden) {
    return html`<div class="field"><span class="field__label field__label--big">${t("Art style")}</span>
        ${styleCard({ name: style.name }, { action: "show-style", mystery: true, more: t("About it"),
          hint: t("You'll see the style when your picture is ready. No retakes this round.") })}</div>`;
  }
  const entry = { ...(style.id ? findStyle(style.id) || {} : { iconName: "camera" }), ...style };
  return html`<div class="field"><span class="field__label field__label--big">${t("Art style")} <span class="field__hint">${t("Set for everyone this round.")}</span></span>
      ${styleCard(entry, { action: "show-style", more: t("See it") })}</div>`;
}

// The people this player put into their picture so far (the chips they tapped that this game has).
function chosenPeople(room) {
  const selected = new Set(state.ui.people);
  return roomPeople(room).filter((person) => selected.has(person.name)).map((person) => person.name);
}

// With people references on, every picture has at least one person in it (GameRoom.submit_prompt): until
// this player taps a face, Create picture waits, and the line above it links up to the faces.
function needsPerson(room) {
  return Boolean(room.options.usePeople) && roomPeople(room).length > 0 && !chosenPeople(room).length;
}

function composer(room, mine, retaking) {
  const prompt = promptText(mine);
  const people = room.options.usePeople ? roomPeople(room) : [];
  const choosing = choosingStyles(room);
  const chosen = chosenPeople(room);
  const ranges = nameRanges(prompt, chosen);
  const max = room.limits.maxPrompt;
  // The people come first: who is in the picture shapes what gets written about it. The AI matches the names
  // in the description to the faces tapped here, in whatever language they're written, so nothing checks for them.
  return html`<form class="composer" data-submit="draw-submit">
      ${mine.error ? notice("error", mine.error) : ""}
      ${retaking ? notice("info", t("Retake: edit your description and create again. Your current picture stays in if this one fails.")) : ""}
      ${people.length ? html`<div class="field" id="people-pick">
          <span class="field__label field__label--big">${t("Who's in your picture?")}</span>
          <span class="field__help">${t("Tap at least one face, then write their name in your description.")}</span>
          ${personChips(people, chosen, { action: "people-toggle", key: "pick" })}
        </div>` : ""}
      <label class="field">
        <span class="field__label field__label--big">${t("Your description")}</span>
        <span class="hl-field">
          <span class="textarea textarea--prompt hl-field__mirror" aria-hidden="true" data-hl-mirror>${highlightedText(prompt, ranges)}</span>
          <textarea class="textarea textarea--prompt hl-field__input" rows="4" maxlength="${max}" data-bind="prompt" data-autosize="560"
            placeholder="${t("Who is in the scene, what are they doing, and where?")}">${prompt}</textarea>
        </span>
        ${prompt.length > max * 0.75 ? html`<span class="counter">${prompt.length}/${max}</span>` : ""}
      </label>
      ${choosing ? myArtField() : roundStyleField(room)}
      ${retaking ? html`<button type="button" class="text-btn" data-action="cancel-retake">${t("Keep my current picture")}</button>` : ""}
    </form>`;
}

function stateText(value) {
  const labels = {
    writing: t("Writing…"),
    generating: t("Creating…"),
    composing: t("Composing music…"), // the picture is in, its music isn't yet (music.js)
    submitted: t("Done"),
    error: t("Hit a snag"),
    skipped: t("Skipped"),
    voting: t("Voting…"),
    voted: t("Voted"),
    waiting: t("Waiting"),
    choosing: t("Picking"),
  };
  return labels[value] || "";
}

// One player's progress, small: their face, name and what they're doing, with a tick once they're done.
function whoChip(p, { label, done = false, working = false }) {
  return html`<li class="${cls("who", done && "is-done", p.isMe && "is-me")}" style="--team:${p.color}" data-key="who-${p.id}">
      ${avatar(p, "sm")}
      <span class="who__text"><span class="who__name">${p.name}</span><small class="who__state">${label}</small></span>
      <span class="who__mark">${done ? icon("check") : working ? spinner() : ""}</span>
    </li>`;
}

// With music on, a picture is done once its music is in too (the state "composing" until then).
function progressBoard(room) {
  const contestants = room.players.filter((p) => p.role === "contestant" && !p.left);
  const done = contestants.filter((p) => p.state === "submitted").length;
  return html`<section class="board" aria-label="${t("Who's done")}">
      <h2 class="section-title">${t("Who's done")} <span class="count">${done}/${contestants.length}</span></h2>
      <ul class="who-row">${contestants.map((p) => {
        const finished = p.state === "submitted";
        const label = p.kind === "ai" && p.activity && !finished ? p.activity : stateText(p.state);
        const working = ["generating", "composing"].includes(p.state) || (p.kind === "ai" && Boolean(p.activity) && !finished);
        return whoChip(p, { label, done: finished, working });
      })}</ul>
    </section>`;
}

// =================================================================== voting
function votingView(room) {
  const round = room.round;
  const ballot = round.ballot || [];
  const canVote = room.me.role === "contestant" && round.voterIds?.includes(room.me.id);
  const voted = round.myVote;
  const votedNumber = voted ? ballot.find((b) => b.id === voted)?.number : null;
  const waitingOn = (round.voterIds || []).filter((id) => !round.votedIds.includes(id)).length;
  const votingGuide = canVote && !voted
    ? guide(t("Vote for your favorite picture"), tm("Press <strong>Vote</strong> under the one you like best. Nobody sees who made which until the results."),
      { tone: "turn", iconName: "ballot" })
    : voted ? guide(t("Your vote is in for picture #{number}", { number: votedNumber }), waitingOn
      ? tp("Waiting for {count} more vote. The results appear when everyone has voted.", "Waiting for {count} more votes. The results appear when everyone has voted.", waitingOn)
      : t("Counting the votes…"), { tone: "done" })
      : guide(t("The players are voting"), t("The results appear when everyone has voted."));
  return html`${votingGuide}
    ${topicBanner(room, { compact: true })}
    ${playAllButton(room)}
    <section class="ballot" aria-label="${t("The pictures")}">
      <div class="${cls("grid-pics grid-pics--ballot", ballot.length > 4 && "grid-pics--many")}">${ballot.map((item, index) => picture(item, {
        index, group: "ballot", number: item.number, mine: item.isMine, selected: voted === item.id,
        footer: canVote && !voted && !item.isMine ? button({ label: t("Vote #{number}", { number: item.number }), action: "vote", data: { id: item.id }, block: true, busyKey: `vote-${item.id}` })
          : voted === item.id ? html`<span class="your-vote">${icon("ballot")} ${t("Your vote")}</span>`
          : canVote && !voted && item.isMine ? html`<span class="pic-note">${t("You can't vote for your own picture")}</span>` : "",
      }))}</div>
    </section>
    ${voterBoard(room)}`;
}

// With music on, the host's Play all with music shows the ballot full screen on every player's screen at once, each
// picture with its music, which plays on the host's device (music.js). Only the host has it. It waits until the whole
// round's music is in (the view gives the ballot all of it at once), and isn't there when none of it could be made.
// Until the host has played it this round it's big, amber and pulsing: as a quiet button, hosts didn't notice it.
// Afterwards it calms down, for playing it again.
function playAllButton(room) {
  const round = room.round;
  if (!room.options.music || !room.me?.isHost) return "";
  const pending = Boolean(round.musicPending);
  if (!pending && !(round.ballot || []).some((item) => item.musicUrl)) return "";
  const fresh = !pending && state.ui.playedShow !== round.id;
  return html`<div class="${cls("play-all", fresh && "play-all--fresh")}" data-key="play-all">${button({
    label: t("Play all with music"), kind: fresh ? "primary" : "ghost", big: true, iconName: "music", blocked: pending,
    action: pending ? "music-pending" : "play-all-music",
    note: pending ? t("The music is still being composed") : t("Every picture on everyone's screen, with the music playing here"),
  })}</div>`;
}

// Who has voted, like the drawing round's "Who's done".
function voterBoard(room) {
  const byId = playersById(room);
  const round = room.round;
  return html`<section class="board" aria-label="${t("Votes")}">
      <h2 class="section-title">${t("Who's voted")} <span class="count">${round.votedIds.length}/${round.voterIds.length}</span></h2>
      <ul class="who-row">${round.voterIds.map((id) => {
        const p = byId.get(id);
        if (!p) return "";
        const done = round.votedIds.includes(id);
        return whoChip(p, { label: done ? t("Voted") : t("Voting…"), done, working: !done && p.kind === "ai" });
      })}</ul>
    </section>`;
}

// ================================================================== results
function resultsView(room) {
  const round = room.round;
  const results = round.results;
  const byId = playersById(room);
  const winners = results.winners.map((id) => byId.get(id)).filter(Boolean);
  const winningSubs = results.submissions.filter((s) => s.isWinner);
  const rest = results.submissions.filter((s) => !s.isWinner);
  const last = room.roundsPlayed >= room.totalRounds;
  const next = round.number + 1;
  const title = t("Round {number} results", { number: round.number });
  const resultsGuide = room.me.isHost && last && videosPending(room)
    ? guide(title, tm("That was the last round. Once the highlight video is done, press <strong>Crown the champion</strong>."))
    : room.me.isHost
    ? guide(title, last ? tm("That was the last round. Press <strong>Crown the champion</strong> to finish the game.")
      : tm("When everyone is ready, press <strong>Start round {number}</strong>.", { number: next }),
    { tone: "turn", iconName: last ? "trophy" : "play" })
    : guide(title, [
      last ? t("{name} crowns the champion next.", { name: hostName(room) }) : t("{name} starts round {number} when everyone is ready.", { name: hostName(room), number: next }),
      !last && nextChooser(room)?.isMe ? (styleEachRound(room) ? t("You pick its topic and art style.") : t("You pick its topic.")) : "",
    ].filter(Boolean).join(" "), { tone: "done", iconName: "trophy" });
  // The winning picture gets the stage's whole width, with the winner and their votes right under it.
  return html`${resultsGuide}
    ${topicBanner(room, { compact: true })}
    <section class="winner-block" aria-label="${t("Round winner")}">
      ${winners.length ? html`
        ${winners.length > 1 ? html`<p class="winner-block__tie">${t("Tie! Everyone below gets a win.")}</p>` : ""}
        <div class="${cls("winner-block__pics", `count-${Math.min(winningSubs.length, 4)}`)}">
          ${winningSubs.map((sub) => picture(sub, {
            group: "results", index: results.submissions.indexOf(sub), winner: true, size: winningSubs.length === 1 ? "hero" : "",
            footer: html`${winnerFoot(sub, byId)}${shareButton({ label: t("Share picture"), action: "share-result", data: { id: sub.id } })}`,
          }))}
        </div>`
        : notice("info", t("Nobody voted this round, so there's no winner."))}
    </section>
    ${videoCard(room, results.video, byId)}
    ${rest.length ? html`<section class="all-pics" aria-label="${t("The other pictures")}">
      <h2 class="section-title">${t("The other pictures")}</h2>
      <div class="${cls("grid-pics grid-pics--field", rest.length > 4 && "grid-pics--many")}">${rest.map((sub) => picture(sub, { index: results.submissions.indexOf(sub), group: "results", footer: picFoot(sub, byId) }))}</div>
    </section>` : ""}
    <div class="results-standings">${standings(room)}</div>
    ${room.me.isHost && !last ? nextRoundPanel(room, next) : ""}`;
}

// ------------------------------------------------------------ winner video
// With winner videos on, a winning picture of each round becomes a short video. It takes minutes, so the game
// goes on meanwhile; only the crowning waits for the videos still being made (the view's videosPending).
function videosPending(room) {
  return room.phase === "results" && (room.videosPending || []).length > 0;
}

function videoCard(room, video, byId) {
  if (!video) return "";
  const winner = byId.get(video.playerId);
  if (video.status === "ready") {
    return html`<section class="video-card"><h2 class="section-title">${icon("video")} ${t("Highlight video")}</h2>
        ${videoPlayer(video.url, room.round?.results?.submissions.find((sub) => sub.id === video.submissionId)?.displayUrl)}
        <div class="video-card__actions">${shareButton({ label: t("Share video"), action: "share-round-movie" })}</div></section>`;
  }
  if (video.status === "failed") return html`<section class="video-card">${videoFailed(video.error)}</section>`;
  // It takes minutes, so the card pulses while it's made: the game can go on, and the chat says when it's ready.
  // One that takes very long (the view's late) no longer holds up the crowning: it comes to the Gallery.
  const more = video.late
    ? t("It's taking a long time. The game can go on: it'll be in the chat and the Gallery when it's ready.")
    : room.me.isHost && room.roundsPlayed < room.totalRounds
      ? t("It takes a few minutes: you can start the next round meanwhile. The chat says when it's ready.")
      : t("It takes a few minutes. The chat says when it's ready.");
  const again = video.attempt > 1 ? t("The first try didn't work out, so AI is trying once more.") : "";
  return html`<section class="video-card video-card--pending" role="status">
      <span class="video-card__icon">${icon("video")}</span>
      <div class="video-card__text"><strong>${winner ? t("Making a highlight video of {name}'s picture", { name: winner.name }) : t("Making a highlight video")}</strong>
        <p class="hint">${[again, more].filter(Boolean).join(" ")}</p></div>
      ${spinner()}
    </section>`;
}

// ==================================================================== final
function finalView(room) {
  const byId = playersById(room);
  const champs = (room.final?.champions || []).map((id) => byId.get(id)).filter(Boolean);
  const top = champs[0] ? room.standings.find((row) => row.playerId === champs[0].id) : null;
  return html`${room.me.isHost
      ? guide(t("Game over!"), tm("Press <strong>Back to Home</strong> to end the game for everyone, or <strong>Back to lobby</strong> to play again with the same players."), { tone: "done", iconName: "trophy" })
      : guide(t("Game over!"), tm("When {name} heads back to the lobby, you'll come along for the next game. Done playing? Press <strong>Back to Home</strong>.", { name: hostName(room) }), { tone: "done", iconName: "trophy" })}
    <section class="champion" aria-label="${t("Champion")}">
      ${champs.length ? html`
        <div class="champion__avatars">${champs.map((c) => html`<span class="champion__ring" style="--team:${c.color}">${avatar(c, "xl")}</span>`)}</div>
        <p class="champion__label led">${champs.length > 1 ? t("Co-champions") : t("Champion")}</p>
        <h1 class="champion__name">${joinNames(champs.map((c) => c.name))}</h1>
        ${top ? html`<p class="champion__stats">${tp("{count} round win", "{count} round wins", top.score)} · ${tp("{count} vote", "{count} votes", top.votesReceived)}</p>` : ""}`
        : html`<h1 class="champion__name">${t("No champion this time")}</h1>`}
    </section>
    ${standings(room, { title: t("Final standings") })}
    <section class="reel" aria-label="${t("Winning pictures")}">
      <h2 class="section-title">${t("Winning pictures")}</h2>
      <ol class="reel__list">${room.history.map((item, index) => {
        const winners = item.winners.map((id) => byId.get(id)).filter(Boolean);
        const image = item.images[0];
        return html`<li class="reel__item" data-key="rl-${item.number}">
            ${image ? picture({ ...image, id: `reel-${item.number}` }, { group: "reel", index }) : html`<div class="reel__none">${t("No winner")}</div>`}
            <div class="reel__meta"><span class="reel__round">${t("Round {number}", { number: item.number })}</span><span class="reel__topic">${item.topic}</span>
              <span class="reel__winners">${winners.map((w) => html`<span style="color:${w.color}">${w.name}</span>`)}</span></div>
          </li>`;
      })}</ol>
    </section>`;
}

// ============================================================ game tools
function galleryButton({ tab = false } = {}) {
  return html`<button type="button" class="${cls(tab ? "gamebar__tab" : "btn btn--tool", "tool-gallery")}" data-action="open-game-gallery"
      aria-label="${t("This game's gallery")}" title="${t("Every picture from this game's finished rounds")}">${icon("gallery")}<span class="btn__text">${t("Gallery")}</span></button>`;
}

// The game menu (big-screen view, invite link, leaving, the host's extras) says what it is: "Menu".
function menuButton({ tab = false } = {}) {
  const open = Boolean(state.ui.menuOpen);
  return html`<button type="button" class="${cls(tab ? "gamebar__tab" : "btn btn--tool", "menu-btn", open && "is-open")}" data-action="toggle-menu"
      aria-haspopup="menu" aria-expanded="${open}" title="${t("Game menu")}">${icon(open ? "close" : "menu")}<span class="btn__text">${t("Menu")}</span></button>`;
}

// Phones and tablets: the chat, this game's gallery and the game menu, each with its name, in a bar at
// the bottom of the screen, where thumbs reach them. Laptops have them in the top bar instead.
function gameBar(room) {
  return html`<nav class="gamebar" data-key="gamebar" aria-label="${t("Game tools")}">
      ${chatButton(room, { tab: true })}
      ${room.phase !== "lobby" ? galleryButton({ tab: true }) : ""}
      ${menuButton({ tab: true })}
    </nav>`;
}

// ===================================================================== dock
// The one main button of each step, always at the bottom of the screen. While it can't do its job yet, it
// looks switched off and its note says why; a tap shows what to do first (show-blocker).
function dock(room) {
  const me = room.me;
  const round = room.round;
  let content = "";
  if (room.phase === "lobby") {
    content = !me.isHost ? html`<p class="dock__wait">${spinner()} ${t("Waiting for {name} to start", { name: hostName(room) })}</p>`
      : lobbyStep(room) === "players" ? nextButton() : html`<div class="dock__steps">${startButton(room)}${backButton()}</div>`;
  } else if (room.phase === "ready" && me.isHost) {
    content = html`${aiArtChoice(room)}${startRoundButton(room)}`;
  } else if (room.phase === "topic" && (me.isChooser || state.ui.hostPicksTopic)) {
    // It waits for the topic, then (One style per round) for the style: a tap opens the styles.
    const lock = { label: t("Lock in topic"), big: true, block: true, busyKey: "topic" };
    if (!draft("topic").trim()) {
      content = button({ ...lock, blocked: true, action: "show-blocker", data: { target: "topic" }, note: t("Type a topic first") });
    } else if (styleEachRound(room) && !pickReady(topicArtPick(room))) {
      content = button({ ...lock, blocked: true, action: "open-style-picker", note: t("Pick the art style first"),
        data: { target: "artPick", purpose: "round", title: t("Art style for round {number}", { number: round.number }) } });
    } else {
      content = button({ ...lock, action: "topic-submit" });
    }
  } else if (room.phase === "drawing" && me.role === "contestant" && round?.mine && !round.mine.generating && !round.mine.skipped
      && !round.timer?.timeUp && (!round.mine.submission || (state.ui.retaking && round.mine.canRetake))) {
    // With people references on, the button waits for a face to be tapped first, then for the description.
    const person = needsPerson(room) && !timeIsUp(room);
    const empty = !promptText(round.mine).trim();
    const target = person ? "people" : empty ? "prompt" : "";
    const create = button({ label: state.ui.retaking ? t("Retake picture") : t("Create picture"), big: true, block: true, busyKey: "draw", iconName: "sparkle",
      action: target ? "show-blocker" : "draw-submit", data: target ? { target } : {}, blocked: Boolean(target),
      note: person ? t("Pick at least one person first") : empty ? t("Write your description first") : "" });
    // At zero the phone is already sending what was written, so the dock just says time's up.
    content = !round.timer ? create : html`<div class="dock__row">${timerChip(room)}${timeIsUp(room) ? "" : create}</div>`;
  } else if (waitingForPictures(room)) {
    // Nothing left to do but wait, for their own picture or the others': a slideshow and two games.
    content = pastimeDock();
  } else if (room.phase === "results" && me.isHost) {
    const last = room.roundsPlayed >= room.totalRounds; // then it's Crown the champion: no next round
    content = html`${last ? "" : aiArtChoice(room)}${startRoundButton(room)}`;
  } else if (room.phase === "final") {
    // The game is over: go back to the home page, see every picture, or (the host) play again. The host's Back to
    // Home is the main button, since the game is over: it ends the party (after asking), and everyone's screen goes
    // back to the home page too. Back to lobby, a rematch with the same players, comes second.
    const gallery = button({ label: t("Open gallery"), action: "go", kind: "ghost", iconName: "gallery", data: { href: `/gallery/${room.gameId}` } });
    content = me.isHost
      ? html`${button({ label: t("Back to Home"), action: "send-everyone-home", big: true, block: true, busyKey: "home", iconName: "home", title: t("Everyone goes back to the home page") })}
        <div class="row row--stretch">${gallery}${button({ label: t("Back to lobby"), action: "rematch", kind: "ghost", busyKey: "rematch", iconName: "refresh", title: t("Start a new game with the same players") })}</div>`
      : html`<div class="row row--stretch">${gallery}${button({ label: t("Back to Home"), action: "go", iconName: "home", data: { href: "/" } })}</div>`;
  }
  if (!content) return "";
  return html`<div class="dock" data-key="dock"><div class="dock__inner">${content}</div></div>`;
}

// Where a switched-off main button sends the reader: the part of the screen that needs them first. The glow helps the
// eye find it. The players are on the first step of the host's lobby, so from the settings step it goes back there.
const BLOCKERS = {
  players: { section: "#players", glow: "#players .seat", focus: "#players .seat .btn", step: "players" },
  guide: { section: "[data-key='guide']", glow: "[data-key='guide']" },
  people: { section: "#people-pick", glow: "#people-pick .chip--person", focus: "#people-pick .chip--person" },
  prompt: { section: ".composer .hl-field", focus: ".composer textarea[data-bind='prompt']" },
  topic: { section: ".topic-pick", focus: ".topic-pick textarea[data-bind='topic']" },
  video: { section: ".video-card--pending", glow: ".video-card--pending" },
};

function showBlocker(name) {
  const target = BLOCKERS[name];
  const room = state.room;
  if (target?.step && room?.phase === "lobby" && room.me?.isHost && lobbyStep(room) !== target.step) {
    setLobbyStep(room, target.step);
    requestAnimationFrame(() => showBlocker(name)); // queued after the render update() asked for: once that step is drawn
    return;
  }
  const section = target && document.querySelector(target.section);
  if (!section) return;
  const glow = revealSection(section, target.focus ? document.querySelector(target.focus) : null);
  if (!glow || !target.glow) return;
  document.querySelectorAll(target.glow).forEach((el) => el.animate?.([{ boxShadow: "0 0 0 4px #FFB81C" }, { boxShadow: "0 0 0 4px rgba(255, 184, 28, 0)" }], glow));
}

// ============================================================== how to play
// The rules in a few lines, from the game menu (and a button while players wait). The "good to know" part
// follows this game's settings.
function rulesButton() {
  return button({ label: t("How to play"), action: "open-rules", kind: "ghost", iconName: "help" });
}

function rulesSheet(room) {
  const options = room.options || {};
  const steps = [
    t("Each round, one player picks a topic."),
    t("Everyone describes a picture for it, and AI paints it."),
    t("Everyone votes for their favorite picture, but not their own. Nobody sees who made which until the results."),
    t("The picture with the most votes wins the round. After the last round, whoever won the most rounds is the champion."),
  ];
  const extras = [
    styleEachRound(room) ? t("Art style: whoever picks the topic also picks one art style for everyone that round.")
      : t("Art style: pick one for your own picture, under your description."),
    options.usePeople ? t("People in pictures: tap a face above your description to put that person in your picture, and write their name in it.") : "",
    options.timer ? tp("Time limit: {count} minute to write. When it runs out, whatever you've written is sent.",
      "Time limit: {count} minutes to write. When it runs out, whatever you've written is sent.", options.timerMinutes) : "",
    t("Not happy with your picture? You can retake it once, until everyone has made their first one."),
    t("Chat with everyone from the Chat button. AI players answer in character."),
    room.chat?.aiPresent ? t("Need quiet to think? Pause the AI players' chat with the button at the top of the chat. Everyone sees who paused it, and anyone can resume it.") : "",
    options.voices ? t("AI voices: the AI players' messages play on the host's device as they show in the chat. Tap Play on one to hear it on yours.") : "",
    options.music ? t("Music: every picture gets its own soundtrack, which plays when you open the picture once voting starts. During the vote, the host's Play all with music shows every picture on everyone's screen, with the music playing on the host's device.") : "",
  ].filter(Boolean);
  return sheetFrame({
    title: t("How to play"),
    body: html`<ol class="rules">${steps.map((text, index) => html`<li class="rules__step" data-key="rule-${index}">
          <span class="rules__num led">${index + 1}</span><span>${text}</span></li>`)}</ol>
      <h3 class="section-title rules__more">${t("Good to know")}</h3>
      <ul class="rules__extras">${extras.map((text, index) => html`<li data-key="extra-${index}">${text}</li>`)}</ul>`,
    foot: button({ label: t("Got it"), action: "close-sheet", block: true }),
  });
}

// ============================================================ settings help
// What each game setting does, in the order the host's settings step lists them (with the same icons): what the game
// costs, the game features, the AI players, then the other settings. The Help button next to Game features opens it.
function settingsHelpSheet() {
  const cost = [
    ["coin", t("Estimated cost"), t("Roughly what the AI services will charge for this game: US dollars, plus ElevenLabs credits for AI voices and music. It follows every setting: tap it to see what a round is made of. The offline demo is free.")],
  ];
  const features = [
    ["people", t("People in pictures"), t("Put people into the pictures: real people from their photos on the People page, and the AI players in this game from their portraits. Each player taps the faces for their own picture, and the game picks one to three of them for each AI player's picture. Tags keep the game to one group of people, like a family.")],
    ["sound", t("AI voices"), t("AI players read their chat messages aloud, each in their own voice (ElevenLabs). They play by themselves on the host's device only, and each message shows in the chat as it's read. Everyone else can tap Play on a message to hear it on their own device. Each AI character keeps a voice of their own in your ElevenLabs account: for several, that takes at least the Starter plan.")],
    ["music", t("Music"), t("Every picture gets its own soundtrack, written for what it shows: magic for a fairy tale, warm and unhurried for everyday life, and so on. It has no words, at most a soft “ooh” in the background. AI plans it from the picture and its description, and ElevenLabs composes it. It plays when someone opens the picture, in the game from the vote on and in the Gallery, and during the vote the host's Play all with music shows every picture on everyone's screen, with the music playing on the host's device. It needs a paid ElevenLabs plan.")],
    ["video", t("Winner videos"), t("AI turns each round's winning picture into a short video while the game goes on: a little story that builds up to the picture or carries on from it, with the people in it looking like themselves. It needs a key for the video service in Settings. The champion is crowned once the videos are done, or after five minutes: a slower video still comes to the chat and the Gallery.")],
  ];
  const players = [
    ["laugh", t("How they paint"), t("How every AI player comes up with pictures. Humorous: pictures that make the room laugh, each joke seen through the character's own world (Napoleon makes it a battle, Cthulhu a horror). With People in pictures on, the jokes are about the people in them, so a habit or two in someone's description on the People page helps. Adult humor, nothing explicit. Artistic: they look for a striking picture in the topic instead. It shows once an AI player is in the game.")],
    ["chat", t("Chattiness"), t("How much the AI players and the commentator talk in the chat. Quiet: they answer when someone writes or names them, and rarely speak up on their own. Normal: they join in now and then. Chatty: they talk a lot, among themselves too, so the game costs a little more. Whoever you name in a message always answers.")],
  ];
  const more = [
    ["sparkle", t("AI text and Pictures"), t("Which AI writes (the AI players' topics, picture ideas, votes and chat) and which paints the pictures, as in Settings. The crown marks the best at each job: Google for text, OpenAI for pictures. It's a setting of the computer running PicturePlayoff, so Restore defaults leaves it as it is.")],
    ["trophy", t("Rounds"), t("How many rounds the game has. The picture with the most votes wins its round, and whoever wins the most rounds is the champion.")],
    ["globe", t("AI language"), t("The language AI players write and talk in. Left empty, each AI speaks its own language, set from the alphabet of its name when it was made (its page shows it). It shows once an AI is in the game.")],
    ["mic", t("Commentator"), t("An AI character who watches every round and says in the chat which picture they'd have picked. They don't create pictures or vote.")],
    ["dice", t("Random topics"), t("The topic decks Random topic picks from when it's someone's turn to choose the topic. Keep at least one.")],
    ["palette", t("Art style"), t("Everyone picks their own: each player picks a style for their own picture, and before each round the host picks how AI players paint (Default, AI preferred or Custom). One style per round: whoever picks the topic also picks one style for everyone, or a Style surprise nobody sees until their own picture is painted.")],
    ["clock", t("Time limit"), t("Off unless you switch it on. Then everyone has that many minutes to write their description, and when time runs out, whatever each player has written is sent.")],
  ];
  const list = (items, group) => html`<dl class="help-list">${items.map(([iconName, label, text], index) => html`<div class="help-list__item" data-key="help-${group}-${index}">
      <dt>${icon(iconName)}<span>${label}</span></dt><dd>${text}</dd></div>`)}</dl>`;
  return sheetFrame({
    title: t("Game settings"),
    body: html`<p class="sheet__lead">${t("The game features change how the game plays: switch on the ones you want. The other settings can stay as they are; each folds into one line that shows what it's set to, and a tap changes it. You can change them all until you start the game.")}</p>
      <p class="sheet__lead">${changedMark()} ${t("A new game starts with the settings of your last one, and a dot marks each setting that isn't at its default. Restore defaults puts them all back.")}</p>
      ${list(cost, "cost")}
      <h3 class="section-title rules__more">${t("Game features")}</h3>
      ${list(features, "features")}
      <h3 class="section-title rules__more">${t("AI players")}</h3>
      ${list(players, "players")}
      <h3 class="section-title rules__more">${t("More settings")}</h3>
      ${list(more, "more")}`,
    foot: button({ label: t("Got it"), action: "close-sheet", block: true }),
  });
}

// ===================================================================== menu
function gameMenu(room) {
  const me = room.me;
  const items = [];
  if (me.isHost && room.phase === "drawing" && room.round?.submittedCount) items.push(["force-voting", "ballot", t("Start voting now"), t("Skips anyone who isn't done")]);
  if (me.isHost && room.phase === "voting") items.push(["close-voting", "ballot", t("Close voting now"), t("Counts the votes so far")]);
  if (me.isHost && room.phase === "results" && room.roundsPlayed < room.totalRounds) {
    items.push(["finish-game", "trophy", t("End early and crown the champion"), videosPending(room) ? t("Once the highlight video is done") : ""]);
  }
  if (!me.isHost && room.hostOffline) items.push(["claim-host", "crown", t("Take over as host"), t("The host seems to be offline")]);
  items.push(["open-rules", "help", t("How to play"), t("The rules in a few lines")]);
  if (room.phase !== "lobby") items.push(["open-game-gallery", "gallery", t("This game's gallery"), t("Every picture from the finished rounds")]);
  items.push(["go", "tv", t("Open big-screen view"), t("Show the game on a TV or laptop"), `/watch/${room.code}`]);
  items.push(["copy-link", "link", t("Copy invite link"), "", "", joinUrl(room)]);
  if (me.isHost) items.push(["close-room", "exit", t("End the game for everyone"), ""]);
  else items.push(["leave-room", "exit", t("Leave the game"), ""]);
  return html`<div class="menu" data-key="menu" role="menu">
      <div class="menu__backdrop" data-action="toggle-menu"></div>
      <div class="menu__panel">
        ${items.map(([action, iconName, label, hint, href, url]) => html`<button type="button" role="menuitem" class="menu__item" data-action="${action}" ${href ? raw(`data-href="${href}"`) : ""} ${url ? raw(`data-url="${url}"`) : ""}>
            ${icon(iconName)}<span><strong>${label}</strong>${hint ? html`<small>${hint}</small>` : ""}</span></button>`)}
        ${languageButtons()}
      </div>
    </div>`;
}

function roomSheet(room) {
  const sheet = state.ui.sheet;
  if (!sheet) return "";
  if (sheet.type === "ai") return aiSheet(room, sheet.role);
  if (sheet.type === "style-pick") return styleSheet(sheet);
  if (sheet.type === "style-view") return styleViewSheet(sheet.style);
  if (sheet.type === "player") return playerCardSheet(room, sheet.id);
  if (sheet.type === "gallery") return gallerySheet(room);
  if (sheet.type === "rules") return rulesSheet(room);
  if (sheet.type === "settings-help") return settingsHelpSheet();
  if (sheet.type === "voice-room") return voiceRoomSheet(sheet);
  return "";
}

// ------------------------------------------------------------- player card
function playerCardSheet(room, id) {
  const player = playersById(room).get(id);
  if (!player) return "";
  const lobby = room.phase === "lobby";
  const row = (room.standings || []).find((r) => r.playerId === id);
  const stats = !lobby && player.role === "contestant" && row ? html`<ul class="pcard__stats">
      <li><span class="led">${row.score}</span><small>${tp("round win", "round wins", row.score)}</small></li>
      <li><span class="led">${row.votesReceived}</span><small>${tp("vote", "votes", row.votesReceived)}</small></li>
      <li><span class="led">${row.rank}</span><small>${t("place")}</small></li>
    </ul>` : "";
  const tags = html`<div class="lineup__tags">${playerTags(player)}</div>`;
  const about = t("About {name}", { name: player.name });
  if (player.kind === "ai") {
    const loading = state.characters === null;
    const character = (state.characters || []).find((c) => c.id === player.characterId);
    const portrait = character?.portraitUrl || player.avatarUrl;
    const paragraphs = (character?.background || player.bio || "").split(/\n+/).filter(Boolean);
    const creating = lobby && player.activity;
    return sheetFrame({
      title: player.name,
      wide: true,
      label: about,
      body: html`<div class="char-detail pcard" style="--team:${player.color}">
          <div class="char-detail__portrait">
            ${portrait ? html`<img src="${portrait}" alt="${t("Portrait of {name}", { name: player.name })}">` : html`<div class="lib-card__placeholder">${creating ? spinner() : icon("robot")}</div>`}
          </div>
          <div class="char-detail__text">
            ${tags}
            ${character?.description ? html`<p class="char-detail__desc">${character.description}</p>` : ""}
            ${creating ? notice("info", `${player.activity}… ${t("{name}'s portrait and personality are being created. This takes about a minute.", { name: player.name })}`) : ""}
            ${stats}
            ${loading ? html`<div class="center-pad">${spinner(t("Loading"))}</div>` : ""}
            ${paragraphs.length ? html`<h3 class="section-title">${t("Personality")}</h3><div class="prose">${paragraphs.map((p) => html`<p>${p}</p>`)}</div>` : ""}
            ${character?.artStyle ? html`<h3 class="section-title">${icon("palette")} ${t("Favorite art style")}</h3><div class="prose">${richText(character.artStyle)}</div>` : ""}
          </div>
        </div>`,
    });
  }
  return sheetFrame({
    title: player.name,
    label: about,
    body: html`<div class="pcard pcard--human" style="--team:${player.color}">
        <div class="pcard__face">${avatar(player, "xl")}</div>
        ${tags}
        ${stats}
        ${player.kind === "human" && !player.online && !player.left ? html`<p class="hint">${icon("info")} ${t("Offline right now.")}</p>` : ""}
      </div>`,
  });
}

// ------------------------------------------------------------- game gallery
function gallerySheet(room) {
  const game = state.gameDetail;
  let body;
  if (!game || game.id !== room.gameId) {
    body = html`<div class="center-pad">${spinner(t("Loading pictures"))}</div>`;
  } else {
    const byId = new Map(game.players.map((p) => [p.id, p]));
    const rounds = game.rounds.filter((r) => r.submissions.length).reverse();
    body = rounds.length ? html`<div class="game-gallery">${rounds.map((round) => roundSection(game, round, byId))}</div>`
      : empty("gallery", t("No pictures yet"), t("Every picture shows up here as soon as its round's results are in."));
  }
  return sheetFrame({ title: t("This game's gallery"), body, full: true });
}

// ============================================================ lightbox data
export function roomLightboxItems(group) {
  const room = state.room;
  if (!room?.round) return [];
  const byId = playersById(room);
  const round = room.round;
  if (group === "mine") {
    const sub = round.mine?.submission;
    return sub ? [{ ...sub, side: true, caption: pictureCaption(sub, null, { style: choosingStyles(room) ? sub.art?.name : "" }) }] : [];
  }
  if (group === "ballot") {
    const canVote = room.me?.role === "contestant" && round.voterIds?.includes(room.me.id) && !round.myVote;
    return (round.ballot || []).map((item) => ({
      ...item,
      alt: t("Picture {number}", { number: item.number }),
      caption: html`<span class="lb-cap__num led">#${item.number}</span>${item.isMine ? html`<span class="lb-cap__mine">${t("Your picture")}</span>` : ""}`,
      actions: canVote && !item.isMine ? button({ label: t("Vote for #{number}", { number: item.number }), action: "vote", data: { id: item.id }, busyKey: `vote-${item.id}` }) : "",
    }));
  }
  if (group === "results") {
    return (round.results?.submissions || []).map((sub) => ({
      ...sub,
      share: { id: sub.id, topic: round.topic, won: sub.isWinner, people: realPeople(sub.people, room.players), page: `/gallery/${room.gameId}` },
      side: true,
      caption: pictureCaption(sub, byId.get(sub.playerId), {
        style: choosingStyles(room) ? sub.artStyleName : "",
        extra: votesLine(sub, byId),
      }),
    }));
  }
  if (group === "reel") {
    return room.history.map((item) => {
      const image = item.images[0] || {};
      return { ...image, id: `reel-${item.number}`, share: { id: image.id, topic: item.topic, won: true, people: realPeople(image.people, room.players), page: `/gallery/${room.gameId}` }, caption: html`<p class="lb-cap__prompt">${t("Round {number}: {topic}", { number: item.number, topic: item.topic })}</p>` };
    }).filter((item) => item.imageUrl);
  }
  return [];
}

// =============================================================== time limit
// With a time limit, this phone keeps the server up to date with what its player has written (nobody
// else ever sees it), so it is sent for them when time runs out, even if the phone is asleep by then.
let draftTimer = 0;
let draftSent = "";

function writingAgainstTheClock(room) {
  const mine = room?.round?.mine;
  return Boolean(room?.phase === "drawing" && room.round.timer && !room.round.timer.timeUp && mine
    && !mine.generating && !mine.submission && !mine.skipped);
}

function syncDraft({ now = false } = {}) {
  clearTimeout(draftTimer);
  if (!writingAgainstTheClock(state.room)) return;
  const send = () => {
    const room = state.room;
    if (!writingAgainstTheClock(room)) return;
    const body = { prompt: promptText(room.round.mine), people: state.ui.people, ...myArtChoice(room) };
    const key = `${room.round.id}:${JSON.stringify(body)}`;
    if (key === draftSent) return;
    draftSent = key;
    api.put(roomUrl(room.code, "/draft"), body).catch(() => { draftSent = ""; });
  };
  if (now) send();
  else draftTimer = setTimeout(send, 600);
}

document.addEventListener("input", (event) => {
  if (event.target.dataset?.bind === "prompt") {
    setDraft("prompt", event.target.value); // main.js does it too, but this listener runs first
    syncDraft();
    saveCompose();
  }
});

// Every countdown on screen moves along by itself, a few times a second, without a re-render. When it
// reaches zero this phone sends what its player wrote, and (with sound on: the big screen) a buzzer
// sounds after a tick for each of the last five seconds.
let lastSecond = 0;
let endedRound = "";

function tickTimers() {
  const room = state.room;
  for (const el of document.querySelectorAll("[data-timer-end]")) {
    const left = Number(el.dataset.timerEnd) - Date.now();
    const up = left <= 0 || Boolean(room?.round?.timer?.timeUp);
    const label = up ? el.dataset.timerUp || t("Time's up!") : clock(left);
    const text = el.querySelector("[data-timer-text]");
    if (text && text.textContent !== label) text.textContent = label;
    el.classList.toggle("is-urgent", !up && left <= TIMER_URGENT_MS);
    el.classList.toggle("is-up", up);
  }
  const end = timerEnd(room);
  if (!end || !["room", "watch"].includes(state.route.name)) return;
  const left = end - Date.now();
  const ticking = soundOn() && !bigScreenHere(); // the host's big screen, open in this browser, ticks for both
  if (left > 0) {
    const second = Math.ceil(left / 1000);
    if (second <= 5 && second !== lastSecond && ticking) sfx.tick();
    lastSecond = second;
  } else if (endedRound !== room.round.id) {
    endedRound = room.round.id;
    if (room.round.timer.timeUp) return; // it ran out before this page opened
    syncDraft({ now: true });
    if (ticking) sfx.buzzer();
    update(); // show "Time's up" everywhere on this screen
  }
}

setInterval(tickTimers, 250);

// ================================================================== actions
// Scroll part of the page into view just below the sticky bars (the top bar, and on laptops in a round the
// score strip), and focus `target` there. Returns the timing of a short glow that helps the eye find it,
// or null when the reader asked for less motion.
function revealSection(section, target = null) {
  const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const bar = document.querySelector(".scorebug")?.getBoundingClientRect().height || 0;
  const strip = document.querySelector(".scorestrip")?.getBoundingClientRect().height || 0;
  window.scrollTo({ top: Math.max(0, section.getBoundingClientRect().top + window.scrollY - bar - strip - 12), behavior: still ? "auto" : "smooth" });
  target?.focus({ preventScroll: true });
  return still ? null : { duration: 1600, easing: "ease-out" };
}

// The host's Start the game. With AI voices on and the ElevenLabs account full, the server says which voices may
// go (voice-room.js), and the game starts once there's room, or without those voices when the host says so.
async function startGame(voiceCheck = true) {
  const room = state.room;
  if (!room) return null;
  return busy("start", async () => {
    try {
      const view = await api.post(roomUrl(room.code, "/start"), voiceCheck ? {} : { voiceCheck: false });
      if (state.ui.sheet?.type === "voice-room") closeSheet();
      if (view && view.code) setRoom(view);
      return view;
    } catch (error) {
      if (!askForVoiceRoom(error, { kind: "start" })) throw error;
      return null;
    }
  });
}

onVoiceRoom("start", ({ skip }) => startGame(!skip));

async function roomCall(key, path, body, method = "post") {
  const room = state.room;
  if (!room) return null;
  return busy(key, async () => {
    const view = await api[method](roomUrl(room.code, path), body);
    if (view && view.code) setRoom(view);
    return view;
  });
}

registerActions({
  "join-room": async (el, event, form) => {
    const name = (form?.querySelector("[name=name]")?.value || draft("name")).trim();
    if (!name) return toast(t("Enter your name first."), "error");
    storage.set("name", name);
    unlockAudio();
    await busy("join", async () => {
      const view = await api.post(roomUrl(state.route.params.code, "/join"), { name });
      setRoom(view);
    });
  },
  "open-ai-sheet": (el) => {
    setDraft("aiSearch", "");
    openSheet({ type: "ai", role: el.dataset.role || "contestant" });
    hooks.loadCharacters();
  },
  "ai-pick": async (el) => {
    const result = await roomCall(`pick-${el.dataset.id}`, "/ai", { characterId: el.dataset.id, role: el.dataset.role });
    if (result) closeSheet();
  },
  // Down to the form that creates a new character, under the list: its name field ready to type in, or with the name
  // from a search that found nobody (then the description's).
  "ai-new": (el) => {
    const form = document.getElementById("new-ai");
    const scroller = form?.closest(".sheet__body");
    if (!form || !scroller) return;
    const name = el.dataset.name || "";
    if (name) {
      setDraft("aiName", name);
      form.querySelector("[name=name]").value = name;
    }
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const top = form.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop - 8;
    scroller.scrollTo({ top: Math.max(0, top), behavior: still ? "auto" : "smooth" });
    form.querySelector(name ? "[name=description]" : "[name=name]")?.focus({ preventScroll: true });
    if (!still) form.animate?.([{ boxShadow: "0 0 0 4px #FFB81C" }, { boxShadow: "0 0 0 4px rgba(255, 184, 28, 0)" }], { duration: 1600, easing: "ease-out" });
  },
  "ai-create": async (el, event, form) => {
    const name = draft("aiName").trim();
    if (!name) return toast(t("Give the AI a name."), "error");
    const result = await roomCall("ai-create", "/ai/new", { name, description: draft("aiDescription"), role: form?.dataset.role || "contestant" });
    if (result) {
      update(() => { setDraft("aiName", ""); setDraft("aiDescription", ""); });
      closeSheet();
      toast(t("{name} is getting ready. Their portrait and personality are being created.", { name }));
    }
  },
  "remove-player": (el) => roomCall(`remove-${el.dataset.id}`, `/players/${el.dataset.id}`, undefined, "del"),
  // The Commentator setting: on opens the list of AI characters, off removes the commentator.
  "commentator-toggle": (el) => {
    if (el.checked) {
      setDraft("aiSearch", "");
      openSheet({ type: "ai", role: "observer" });
      hooks.loadCharacters();
      return;
    }
    const commentator = state.room && lobbyCommentator(state.room);
    if (commentator) roomCall("commentator", `/players/${commentator.id}`, undefined, "del");
  },
  // Restore defaults: every game setting as in a new game, in this screen's language (the AI language and the Starter
  // deck follow it), and the commentator leaves. The host's next game starts this way too.
  "restore-defaults": async () => {
    const room = state.room;
    if (!room) return;
    const commentator = lobbyCommentator(room);
    const question = commentator
      ? t("Put every game setting back to its default? {name} won't be the commentator any more.", { name: commentator.name })
      : t("Put every game setting back to its default?");
    if (!window.confirm(question)) return;
    const view = await roomCall("options", "/options/defaults", { aiLanguage: aiLanguageFor() });
    if (!view) return;
    delete state.ui.drafts.aiLanguage;
    delete state.ui.drafts.timerMinutes;
    toast(t("Every game setting is back to its default."));
  },
  "toggle-option": (el) => roomCall("options", "/options", { [el.dataset.name]: el.checked }, "patch"),
  // One of a few values, tapped (how the AI players paint, how much they talk): the room option `name`.
  "set-option": (el) => {
    const { name, value } = el.dataset;
    if (!state.room || state.room.options[name] === value) return;
    roomCall("options", "/options", { [name]: value }, "patch");
  },
  "rounds-step": (el) => roomCall("options", "/options", { rounds: state.room.options.rounds + Number(el.dataset.delta) }, "patch"),
  "people-tag": (el) => {
    const pick = el.dataset.tag || "";
    const current = state.room?.options.peopleTags || [];
    const has = current.some((name) => name.toLowerCase() === pick.toLowerCase());
    const next = !pick ? [] : has ? current.filter((name) => name.toLowerCase() !== pick.toLowerCase()) : [...current, pick];
    return roomCall("options", "/options", { peopleTags: next }, "patch");
  },
  // A deck on or off for Random topic. The last one stays on (the server says why).
  "topic-deck": (el) => {
    const id = el.dataset.id || "";
    const current = state.room?.options.topicDecks || [];
    const next = current.includes(id) ? current.filter((d) => d !== id) : [...current, id];
    return roomCall("options", "/options", { topicDecks: next }, "patch");
  },
  // Style each round: the themes the rounds' styles come from ("All styles" clears the list).
  "game-style-theme": (el) => {
    const id = el.dataset.id || "";
    const current = state.room?.options.styleThemes || [];
    const next = !id ? [] : current.includes(id) ? current.filter((theme) => theme !== id) : [...current, id];
    return roomCall("options", "/options", { styleThemes: next }, "patch");
  },
  // A switched-off main button (Start the game, Create picture…): show what needs doing first.
  "show-blocker": (el) => showBlocker(el.dataset.target),
  // The host's lobby: the players, or the game settings (Next: game settings, and the steps at the top). A step starts
  // at the top of the page, where it says what to do.
  "lobby-step": (el) => {
    const room = state.room;
    if (!room || room.phase !== "lobby") return;
    setLobbyStep(room, el.dataset.step);
    window.scrollTo(0, 0);
  },
  "open-rules": () => openSheet({ type: "rules" }),
  "open-settings-help": () => openSheet({ type: "settings-help" }),
  // Saved when the box loses focus or on Enter, not on every letter.
  "ai-language": async (el) => {
    const value = el.value.replace(/\s+/g, " ").trim();
    if (value === (state.room?.options.aiLanguage || "")) {
      delete state.ui.drafts.aiLanguage;
      return;
    }
    const view = await roomCall("options", "/options", { aiLanguage: value }, "patch");
    if (view) {
      delete state.ui.drafts.aiLanguage;
      toast(value ? t("AI players will speak {language}.", { language: languageLabel(view.options.aiLanguage) }) : t("Each AI player speaks the language of its name."));
    }
  },
  // Like the AI language: saved when the box loses focus or on Enter.
  "timer-minutes": async (el) => {
    const room = state.room;
    if (!room) return;
    const { minTimer: min, maxTimer: max } = room.limits;
    const text = el.value.trim();
    const minutes = /^\d{1,3}$/.test(text) ? Number(text) : NaN;
    if (!(minutes >= min && minutes <= max)) {
      delete state.ui.drafts.timerMinutes;
      el.value = String(room.options.timerMinutes); // a focused box keeps its text through re-renders
      update();
      return toast(t("Type a whole number of minutes, from {min} to {max}.", { min, max }), "error");
    }
    if (minutes !== room.options.timerMinutes && !(await roomCall("options", "/options", { timerMinutes: minutes }, "patch"))) return;
    delete state.ui.drafts.timerMinutes;
    el.value = String(minutes);
  },
  "start-game": () => { unlockAudio(); return startGame(); },
  // The style picker for the round's style (artPick, or the host's hostArt) or my own picture's (myArt).
  // A round's style (Style each round) comes from the themes the host picked for this game.
  "open-style-picker": (el) => {
    const target = el.dataset.target || "artPick";
    const purpose = el.dataset.purpose || "round";
    const pick = target === "artPick" ? topicArtPick(state.room) : target === "hostArt" ? hostArtPick(state.room) : state.ui[target];
    const themes = purpose === "round" ? state.room?.options.styleThemes || [] : [];
    const style = pick?.mode === "theme" ? findStyle(pick.styleId) : null;
    const allowed = !style || !themes.length || themes.includes(style.themeId);
    const back = state.ui.sheet && state.ui.sheet.type !== "style-pick" && el.dataset.back ? state.ui.sheet : null;
    openSheet({ type: "style-pick", target, purpose, title: el.dataset.title || "", selected: allowed ? pickId(pick) : null, detail: false, themes, back });
    hooks.loadArtStyles();
  },
  // A style picked in the list opens at its top: its picture, name and description. On a phone it takes the
  // list's place in the sheet, which had scrolled down the list, so the sheet starts at the top again (and
  // All styles goes back to where the list was). On a laptop it has a column of its own, which starts at the top.
  "style-select": (el) => {
    if (state.ui.sheet?.type !== "style-pick") return;
    const listTop = el.closest(".sheet__body")?.scrollTop || 0;
    update((s) => {
      s.ui.sheet.selected = el.dataset.id;
      s.ui.sheet.detail = true; // a phone shows the chosen style in place of the list
      s.ui.sheet.listTop = listTop;
    });
    requestAnimationFrame(() => { // queued after the render update() asked for, so it runs once that's drawn
      for (const box of document.querySelectorAll(".sheet .sheet__body, .sheet .style-browser__detail")) box.scrollTop = 0;
    });
  },
  "style-back": () => {
    const listTop = state.ui.sheet?.listTop || 0;
    update((s) => { if (s.ui.sheet) s.ui.sheet.detail = false; });
    requestAnimationFrame(() => {
      const body = document.querySelector(".sheet .sheet__body");
      if (body) body.scrollTop = listTop;
    });
  },
  "style-use": () => {
    const sheet = state.ui.sheet;
    if (sheet?.type !== "style-pick" || !sheet.selected) return;
    const id = sheet.selected;
    const pick = id.startsWith("mode:") ? { mode: id.slice(5), styleId: null } : { mode: "theme", styleId: id };
    update((s) => {
      s.ui[sheet.target] = sheet.target === "artPick" ? { ...pick, roundId: s.room?.round?.id || null }
        : sheet.target === "hostArt" ? { ...pick, forRound: s.room ? nextRoundKey(s.room) : null }
          : sheet.target === "aiArt" ? { game: s.room?.gameId, mode: "ai_theme", styleId: pick.styleId } : pick;
      s.ui.sheet = sheet.back || null; // a picker opened from another sheet (the Lounge's picture) goes back to it
    });
    syncDraft();
    if (sheet.target === "myArt") saveCompose();
  },
  // Which AI writes or paints (aiChoice): saved for this computer, as in Settings. A company without its key leads to its
  // setup page, which comes back to the lobby.
  "lobby-ai": async (el) => {
    const room = state.room;
    const { job, id } = el.dataset;
    const providers = state.boot?.providers || {};
    if (!room || !state.boot?.isAdmin || providers[job]?.id === id) return;
    if (id !== "demo" && !providers.keys?.[id]) return hooks.navigate(`/setup/${id}?back=${encodeURIComponent(`/r/${room.code}`)}`);
    const saved = await busy(`ai-${job}`, () => api.put("/api/settings", { values: { [job === "text" ? "text_provider" : "image_provider"]: id } }));
    if (saved === undefined) return;
    await hooks.refreshBoot();
    const name = AI_COMPANIES.find(([company]) => company === id)?.[1] || t("Demo");
    toast(job === "text" ? t("{name} now writes the AI text.", { name }) : t("{name} now paints the pictures.", { name }));
  },
  // How AI players paint in the next round (aiArtChoice). Custom opens the style picker: the library's styles, which
  // AI players paint in once one is picked (Use this style); closing it keeps the choice as it was.
  "ai-art": (el) => {
    const room = state.room;
    if (!room) return;
    if (el.dataset.mode !== "ai_theme") return update((s) => { s.ui.aiArt = { game: room.gameId, mode: el.dataset.mode }; });
    return openAiArtPicker(room);
  },
  "set-gameplay": (el) => roomCall("options", "/options", { gameplay: el.dataset.value }, "patch"),
  "player-card": (el) => {
    const player = state.route.name === "room" ? state.room?.players.find((p) => p.id === el.dataset.id) : null;
    if (!player) return;
    openSheet({ type: "player", id: player.id });
    if (player.kind === "ai") hooks.loadCharacters(); // the list may predate this character
  },
  // From the chat's "video is ready" message (data-round), it scrolls to that round's video.
  "open-game-gallery": async (el) => {
    if (!state.room) return;
    update((s) => { s.ui.chatOpen = false; });
    openSheet({ type: "gallery" });
    await hooks.loadGame(state.room.gameId);
    const round = el?.dataset.round;
    if (round) {
      requestAnimationFrame(() => document.querySelector(`.sheet [data-key="gr-${round}"] .video-card`)
        ?.scrollIntoView({ block: "center", behavior: "smooth" }));
    }
  },
  "show-style": () => {
    const style = state.room?.round?.artStyle;
    if (style) openSheet({ type: "style-view", style });
  },
  "start-round": () => {
    const room = state.room;
    const chooser = nextChooser(room);
    let body = {};
    if (!styleEachRound(room)) {
      // Default gameplay: people pick their own style; the host decides how AI players paint.
      const choice = hasAiContestants(room) ? aiArt(room) : { mode: "default" };
      if (choice.mode === "ai_theme" && !aiArtStyle(room, choice)) return openAiArtPicker(room);
      body = choice.mode === "ai_theme" ? { artMode: "ai_theme", artStyleId: choice.styleId }
        : { artMode: choice.mode === "ai_preferred" ? "ai_preferred" : "choice" };
    } else if (!picksOwnStyle(room, chooser)) {
      // An AI player picks the topic, so the host picks everyone's style, anew for every round.
      const pick = hostArtPick(room);
      if (!pickReady(pick)) return toast(t("Pick the art style for this round first."), "error");
      body = { artMode: pick.mode, artStyleId: pick.mode === "theme" ? pick.styleId : null };
    }
    unlockAudio();
    update((s) => { s.ui.hostPicksTopic = false; s.ui.retaking = false; s.ui.people = []; setDraft("prompt", ""); setDraft("topic", ""); });
    return roomCall("round", "/round", body);
  },
  "host-pick-topic": () => update((s) => { s.ui.hostPicksTopic = true; }),
  "topic-random": async () => {
    await busy("topic-random", async () => {
      const data = await api.get(roomUrl(state.room.code, "/topic-suggestion"));
      update(() => setDraft("topic", data.topic));
    });
  },
  "topic-submit": async () => {
    const room = state.room;
    const topic = draft("topic").trim();
    if (!topic) return toast(t("Type a topic or tap Random topic."), "error");
    let art = {};
    if (styleEachRound(room)) {
      const pick = topicArtPick(room);
      if (!pickReady(pick)) return toast(t("Pick the art style for this round first."), "error");
      art = { artMode: pick.mode, artStyleId: pick.mode === "theme" ? pick.styleId : null };
    }
    const view = await roomCall("topic", "/topic", { topic, ...art });
    if (view) update((s) => { setDraft("topic", ""); s.ui.hostPicksTopic = false; s.ui.artPick = { mode: null, styleId: null }; });
  },
  // Adds the person's face only; the description stays exactly as the player wrote it. A picture has room
  // for as many people as the image model takes images (maxPeople).
  "people-toggle": (el) => {
    const name = el.dataset.name;
    const adding = !state.ui.people.includes(name);
    if (adding && chosenPeople(state.room).length >= maxPeople()) return toast(tooManyPeople(), "error");
    update((s) => {
      s.ui.people = adding ? [...s.ui.people, name] : s.ui.people.filter((n) => n !== name);
    });
    syncDraft();
    saveCompose();
  },
  "draw-submit": async () => {
    const room = state.room;
    const prompt = promptText(room?.round?.mine).trim();
    if (!prompt) return toast(t("Describe your picture first."), "error");
    if (needsPerson(room)) return toast(t("Pick at least one person to put in your picture."), "error");
    if (chosenPeople(room).length > maxPeople()) return toast(tooManyPeople(), "error"); // Settings changed the AI meanwhile
    if (choosingStyles(room) && state.ui.myArt.mode === "theme" && !state.ui.myArt.styleId) {
      return toast(t("Pick a style from the style library first."), "error");
    }
    const view = await roomCall("draw", "/draw", { prompt, people: state.ui.people, ...myArtChoice(room) });
    if (view) update((s) => { s.ui.retaking = false; });
  },
  retake: () => update((s) => {
    const sub = s.room?.round?.mine?.submission;
    s.ui.retaking = true;
    setDraft("prompt", sub?.prompt || "");
    s.ui.people = [...(sub?.people || [])];
    if (sub?.art && ["default", "theme", "free"].includes(sub.art.mode)) {
      Object.assign(s.ui.myArt, { mode: sub.art.mode, styleId: sub.art.styleId || null });
    }
  }),
  "cancel-retake": () => update((s) => { s.ui.retaking = false; }),
  vote: async (el) => {
    const view = await roomCall(`vote-${el.dataset.id}`, "/vote", { submissionId: el.dataset.id });
    if (view) update((s) => { s.ui.lightbox = null; });
  },
  "force-voting": () => { update((s) => { s.ui.menuOpen = false; }); return roomCall("force", "/force-voting"); },
  "close-voting": () => { update((s) => { s.ui.menuOpen = false; }); return roomCall("close-voting", "/close-voting"); },
  "finish-game": () => { update((s) => { s.ui.menuOpen = false; }); return roomCall("finish", "/finish"); },
  rematch: () => roomCall("rematch", "/rematch"),
  // The host's Back to Home after the crowning ends the party: the room closes, and every player's screen
  // goes back to the home page too (main.js follows the view's sentHome). It asks first: there's no way back.
  "send-everyone-home": async () => {
    const room = state.room;
    if (!room) return;
    if (!window.confirm(t("End this game for everyone? Every player goes back to the home page, and the pictures stay in the Gallery. To play again with the same people, press Back to lobby instead."))) return;
    const done = await busy("home", () => api.post(roomUrl(room.code, "/close")));
    if (done === undefined || state.route.name !== "room") return;
    state.rooms = (state.rooms || []).filter((open) => open.code !== room.code); // it's over: no "Back to game"
    hooks.navigate("/", { replace: true });
  },
  "claim-host": () => { update((s) => { s.ui.menuOpen = false; }); return roomCall("claim", "/claim-host"); },
  "close-room": async () => {
    update((s) => { s.ui.menuOpen = false; });
    if (!window.confirm(t("End this game for everyone? Rounds played so far stay in the Gallery."))) return;
    await roomCall("close", "/close");
  },
  "leave-room": async () => {
    update((s) => { s.ui.menuOpen = false; });
    if (!window.confirm(t("Leave this game? You can't rejoin until the next game."))) return;
    await busy("leave", () => api.post(roomUrl(state.room.code, "/leave")));
    hooks.navigate("/");
  },
  "toggle-menu": () => update((s) => { s.ui.menuOpen = !s.ui.menuOpen; s.ui.langOpen = false; }),
  // The speaker button (and a muted picture's music button). Switching sound on plays a short "pop", so it's clear it
  // worked. It mutes the pictures' music too.
  "toggle-sound": async () => {
    const next = !audible(state.route.name === "lounge" || (state.route.name === "room" && Boolean(state.room?.options?.music)));
    sound.enabled = next;
    voicesFollowSound(next); // muted: the AI voices stop too
    update();
    if (!next) return;
    if (await wantSound()) sfx.pop();
    else toast(t("Your browser is still blocking sound. Tap the speaker again."), "error");
  },
  "share-result": (el) => openShare(roomLightboxItems("results").find((item) => item.id === el.dataset.id)),
  "share-round-movie": () => {
    const room = state.room;
    const results = room?.round?.results;
    if (results) openShare(movieToShare({ id: room.gameId, players: room.players }, { topic: room.round.topic, video: results.video, submissions: results.submissions }));
  },
  "copy-link": async (el) => {
    update((s) => { s.ui.menuOpen = false; });
    const ok = await copyText(el.dataset.url);
    toast(!ok ? el.dataset.url : sameWifiOnly() ? t("Invite link copied. It only opens on this Wi-Fi.") : t("Invite link copied."));
  },
});

export { setRoom };
