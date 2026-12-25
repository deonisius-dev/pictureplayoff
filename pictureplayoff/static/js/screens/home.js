// Home: host or join a game, plus the way into every other page.
import {
  avatar, button, keyTrouble, languagePicker, logo, logoMark, notice, phaseLabel, setupLink, wordmarkWords,
} from "../components.js";
import { api } from "../lib/api.js";
import { unlockAudio } from "../lib/fx.js";
import { cls, html } from "../lib/html.js";
import { LANGUAGES, aiLanguageFor, lang, t, tc, tm, tp } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { storage } from "../lib/util.js";
import { applyRoom, busy, draft, registerActions, state, toast, update, hooks } from "../state.js";

// [page, address, icon, label, short label for the tab bar on phones]
function nav() {
  return [
    ["home", "/", "home", t("Play"), t("Play")],
    ["gallery", "/gallery", "gallery", t("Gallery"), t("Gallery")],
    ["characters", "/characters", "robot", t("AI characters"), t("AI")],
    ["people", "/people", "people", t("People"), t("People")],
    ["art", "/art", "palette", t("Art"), t("Art")],
    ["lounge", "/lounge", "chat", t("Lounge"), t("Lounge")],
    ["settings", "/settings", "gear", t("Settings"), t("Settings")],
  ];
}

// The game this browser is playing in, if any (the newest one).
function myGame() {
  return (state.rooms || []).find((room) => room.mine) || null;
}

// `fill`: the page is exactly as tall as the screen and never scrolls itself, its parts scroll inside it (the Lounge).
export function pageShell(active, content, { narrow = false, wide = false, fill = false } = {}) {
  const game = myGame();
  const links = nav();
  return html`<div class="${cls("shell shell--page", narrow && "shell--narrow", wide && "shell--wide", fill && "shell--fill")}">
      <header class="topnav" data-key="topnav">
        ${logo()}
        <nav class="topnav__links" aria-label="${t("Main")}">
          ${links.map(([name, href, iconName, label, short]) => html`<a href="${href}" data-link class="${cls("navlink", active === name && "is-active", short !== label && "has-short")}" ${active === name ? "aria-current=page" : ""} ${short !== label ? html`aria-label="${label}"` : ""}>${icon(iconName)}<span class="navlink__label">${label}</span>${short !== label ? html`<span class="navlink__short">${short}</span>` : ""}</a>`)}
        </nav>
        <div class="topnav__end">
          ${languagePicker()}
          ${game ? html`<a class="btn btn--primary topnav__game" href="/r/${game.code}" data-link title="${t("Back to room {code}", { code: game.code })}">${icon("play")}<span>${t("Back to game")}</span></a>` : ""}
        </div>
      </header>
      <main class="page" id="main" data-key="page">${content}</main>
      <nav class="tabbar" data-key="tabbar" aria-label="${t("Main")}">
        ${links.map(([name, href, iconName, , short]) => html`<a href="${href}" data-link class="${cls("tab", active === name && "is-active")}">${icon(iconName)}<span>${short}</span></a>`)}
      </nav>
    </div>`;
}

const PLAY_KEYS = ["google", "openai", "xai"];
const hasPlayKey = (providers) => PLAY_KEYS.some((id) => providers?.keys?.[id]);

// A first run: no AI connected yet, and the practice game isn't on. A custom AI is connected on purpose: never one.
function firstRun() {
  const providers = state.boot?.providers;
  return Boolean(providers) && providers.source !== "custom" && !hasPlayKey(providers) && !providers.demo;
}

const aiSettingsLink = (label) => html`<a class="btn btn--primary" href="/settings/ai" data-link>${icon("gear")}<span>${label}</span></a>`;

// With Custom AI on, what it still needs, or what a request found only the host can fix: its card in Settings says
// more, and has the details for the coding agent.
function customNotice(providers) {
  if (providers.blocker) {
    return html`<div class="setup-card">
        <h2 class="setup-card__title">${icon("sparkle")} ${t("One more step before you play")}</h2>
        <p>${providers.blocker}</p>
        ${state.boot?.isAdmin ? html`<div class="row row--wrap">${aiSettingsLink(t("Open AI settings"))}</div>` : ""}
      </div>`;
  }
  const trouble = (providers.custom?.rows || []).find((row) => row.status === "attention");
  if (!trouble) return "";
  return notice("error", html`<strong>${t("Needs attention")}</strong> ${trouble.message}`,
    state.boot?.isAdmin ? html`<div class="row row--wrap">${aiSettingsLink(t("Open AI settings"))}</div>` : "");
}

// On a first run, one card in the host card's place: what the AI does, what it takes and what it costs, then one way
// on (the setup page), the tour (a sample round to play through first: it sets up and changes nothing), and a way in
// for someone who already has a key.
function welcomeCard() {
  const admin = state.boot?.isAdmin;
  return html`<div class="welcome-card" data-key="welcome">
      <p class="welcome-card__kicker">${t("Welcome!")}</p>
      <h2 class="welcome-card__title">${t("Let's get ready to play")}</h2>
      <p class="welcome-card__lead">${t("PicturePlayoff uses AI to paint everyone's pictures. You connect it once, on this computer.")}</p>
      ${admin ? html`<ul class="facts">
          <li>${icon("clock")}<span>${tm("<strong>About 10 minutes</strong>, and only once")}</span></li>
          <li>${icon("coin")}<span>${tm("<strong>About $2 a game</strong>, paid to Google. You can set a limit.")}</span></li>
          <li>${icon("wifi")}<span>${tm("<strong>Players need nothing.</strong> They join with their devices, on this home's Wi-Fi.")}</span></li>
        </ul>
        ${setupLink("", { label: t("Set it up now"), kind: "primary", iconName: "sparkle", big: true, block: true })}
        <a class="btn btn--ghost btn--block btn--two" href="/tour" data-link>
          <span>${icon("play")} ${t("See how it's played first")}</span><small>${t("A 2-minute sample round. Free, and nothing to set up.")}</small></a>
        <p class="welcome-card__key"><a class="text-btn" href="/setup?have=1" data-link>${icon("key")} ${t("I already have a key")}</a></p>`
        : html`<p class="muted">${t("Whoever runs PicturePlayoff sets this up on the computer running it. Players never need to.")}</p>`}
      <p class="host-card__join">${tm('Got a room code from someone else? <a href="#" data-action="join-code">Enter it here</a>')}</p>
    </div>`;
}

// On a first run, under the game's description (seen before the welcome card, on a phone too): the languages the
// game speaks, each named in its own language, so a newcomer finds theirs without reading English. English stays
// unless they pick another; the language menu in the top bar changes it any time. It goes with the welcome card.
function languageIntro() {
  const active = lang();
  return html`<div class="lang-intro" data-key="lang-intro">
      <p class="lang-intro__title" id="lang-intro-title">${icon("globe")}<span>${t("Play in your language")}</span></p>
      <div class="lang-intro__list" role="group" aria-labelledby="lang-intro-title">
        ${LANGUAGES.map((item) => html`<button type="button" class="${cls("lang-chip", item.code === active && "is-on")}" lang="${item.code}"
            aria-pressed="${String(item.code === active)}" data-action="set-language" data-lang="${item.code}">${item.code === active ? icon("check") : ""}<span>${item.name}</span></button>`)}
      </div>
      <p class="lang-intro__note">${t("English is the default. You can change the language any time at the top of the page, and each device can have its own.")}</p>
    </div>`;
}

function setupNotice() {
  const providers = state.boot?.providers;
  if (!providers) return "";
  if (providers.source === "custom") return customNotice(providers);
  if (providers.demo) {
    return notice("info", hasPlayKey(providers)
      ? tm('<strong>Demo mode is on:</strong> pictures are placeholders and AI players use ready-made lines. Choose a real AI in <a href="/settings/ai" data-link>Settings</a> to play for real.')
      : html`${tm("<strong>This is the practice game:</strong> its pictures are stand-ins, not real AI art.")}
        ${setupLink("", { label: t("Set up the real AI"), kind: "primary", iconName: "sparkle" })}`);
  }
  if (providers.blocker) {
    return html`<div class="setup-card">
        <h2 class="setup-card__title">${icon("key")} ${t("One more step before you play")}</h2>
        <p>${providers.blocker}</p>
        ${providers.blockerProvider ? html`<div class="row row--wrap">${setupLink(providers.blockerProvider, { label: t("Finish setting up"), kind: "primary" })}</div>` : ""}
      </div>`;
  }
  const trouble = keyTrouble([providers.text?.id, providers.image?.id]);
  if (trouble) {
    return notice("error", html`<strong>${t("Needs attention")}</strong> ${trouble.message}`,
      html`<div class="row row--wrap">${setupLink(trouble.company, { label: t("Fix it"), kind: "primary", iconName: "key" })}</div>`);
  }
  return "";
}

// A newer version is out: the host computer (or an unlocked admin) hears about it here.
function updateNotice() {
  const update = state.boot?.update;
  if (!update?.available) return "";
  return notice("info", html`<strong>${t("PicturePlayoff {version} is out.", { version: update.latest })}</strong>
    <a href="/settings/about" data-link>${t("How to update")}</a>`);
}

function liveGames() {
  const rooms = state.rooms || [];
  if (!rooms.length) return "";
  return html`<section class="live" aria-label="${t("Games on this network")}">
      <h2 class="section-title"><span class="live-dot"></span> ${t("Games on this network")}</h2>
      <ul class="live__list">${rooms.map((room) => html`<li class="live-card" data-key="lv-${room.code}">
          <div class="live-card__faces">${room.players.slice(0, 6).map((p) => avatar(p, "sm"))}</div>
          <div class="live-card__text">
            <strong>${room.hostName ? t("{name}'s game", { name: room.hostName }) : t("Room {code}", { code: room.code })}</strong>
            <span>${phaseLabel(room.phase)}${room.round ? ` · ${t("round {number} of {total}", { number: room.round, total: room.totalRounds })}` : ""} · ${tp("{count} player", "{count} players", room.players.length)}</span>
          </div>
          ${room.mine ? button({ label: t("Back to game"), action: "go", data: { href: `/r/${room.code}` } })
            : room.joinable ? button({ label: t("Join"), action: "go", data: { href: `/r/${room.code}` } })
              : button({ label: t("Watch"), action: "go", kind: "ghost", iconName: "tv", data: { href: `/watch/${room.code}` } })}
        </li>`)}</ul>
    </section>`;
}

// The pictures of the last games, or before the first one, examples from the style library (what the game makes).
function covers() {
  const games = state.games || [];
  const images = games.flatMap((game) => game.covers || []).slice(0, 4);
  const examples = images.length ? [] : (state.boot?.examples || []).slice(0, 4);
  if (!images.length && !examples.length) return "";
  return html`<div class="hero__wall" aria-hidden="true">${(images.length ? images : examples).map((url, i) => html`<img src="${url}" alt="" style="--i:${i}" loading="lazy">`)}</div>
    ${examples.length ? html`<p class="hero__caption">${icon("sparkle")} ${t("Pictures like these, painted by AI from what players write")}</p>` : ""}`;
}

// A game this browser is playing right now (lobby to results): one at a time, so hosting waits.
function busyGame() {
  return (state.rooms || []).find((room) => room.mine && room.active) || null;
}

// How a game goes, from the host's first tap to the crown, with the tour (a sample round to play through, free) right
// under the title, where it's seen first.
function howToPlay() {
  return html`<section class="how" aria-labelledby="how-title">
      <h2 class="section-title" id="how-title">${t("How to play")}</h2>
      <a class="btn btn--ghost how__tour" href="/tour" data-link>${icon("play")}<span>${t("Play a sample free round")}</span></a>
      <ol class="steps">
        <li><span class="steps__n led">1</span><strong>${tc("how to play", "Host")}</strong><span>${tm("Type your name and press <b>Host a game</b>. This opens a lobby with a QR code. Nothing starts yet.")}</span></li>
        <li><span class="steps__n led">2</span><strong>${tc("how to play", "Invite")}</strong><span>${t("Everyone in the room scans the QR code with their device's camera, or types the address shown under it. Their devices must be on the same Wi-Fi as this computer. A game needs at least 3 players: add AI players if you're short.")}</span></li>
        <li><span class="steps__n led">3</span><strong>${tc("how to play", "Start")}</strong><span>${tm("When everyone is in, the host presses <b>Start the game</b>.")}</span></li>
        <li><span class="steps__n led">4</span><strong>${tc("how to play", "Play")}</strong><span>${t("Each round everyone gets the same topic and describes a picture. AI paints it, then everyone votes for a favorite. Most round wins takes the crown.")}</span></li>
      </ol>
    </section>`;
}

export function homeScreen() {
  const providers = state.boot?.providers;
  const needsKey = Boolean(providers?.blocker);
  const playing = busyGame();
  const hostBlocked = playing ? t("You're already in a game (room {code}). Finish it or leave it before hosting a new one.", { code: playing.code })
    : needsKey ? providers.blocker : "";
  const welcome = firstRun() && !playing;
  const counts = state.boot?.counts || {};
  const content = html`<div class="home">
      <section class="hero">
        <div class="hero__mark">${logoMark(64)}</div>
        <h1 class="wordmark wordmark--lockup">${wordmarkWords()}</h1>
        <p class="hero__lead">${t("A picture party game for friends, family and AI players. Everyone gets the same topic and describes a picture, AI paints it, and an anonymous vote decides each round.")}</p>
        ${welcome ? languageIntro() : ""}
        ${covers()}
      </section>
      <section class="home__play">
        ${updateNotice()}
        ${welcome ? "" : setupNotice()}
        ${liveGames()}
        ${welcome ? welcomeCard() : html`<form class="host-card" data-submit="host-game">
          <h2 class="host-card__title">${t("Host a new game")}</h2>
          <p class="host-card__lead">${tm("Hosting opens a <strong>lobby</strong>: you invite people and add AI players there. The game only starts when you press <strong>Start the game</strong>.")}</p>
          <label class="field"><span class="field__label field__label--big">${t("Your name")}</span>
            <input class="input input--big" name="name" autocomplete="nickname" maxlength="30" value="${draft("name")}" data-bind="name" required>
          </label>
          ${hostBlocked ? html`<p class="host-card__busy">${icon(needsKey && !playing ? "key" : "info")}<span>${hostBlocked}</span></p>` : ""}
          ${button({ label: t("Host a game"), type: "submit", big: true, block: true, busyKey: "host", iconName: "play", disabled: Boolean(hostBlocked), title: hostBlocked })}
          ${playing ? button({ label: t("Back to room {code}", { code: playing.code }), action: "go", kind: "ghost", block: true, iconName: "play", data: { href: `/r/${playing.code}` } }) : ""}
          <p class="host-card__join">${tm('Got a room code from someone else? <a href="#" data-action="join-code">Enter it here</a>')}</p>
        </form>`}
        <div class="home__links">
          <a class="home-link home-link--lounge" href="/lounge" data-link>${icon("chat")}<span><strong>${t("Lounge")}</strong><small>${t("Chat and create pictures with AI characters")}</small></span></a>
          <a class="home-link" href="/gallery" data-link>${icon("gallery")}<span><strong>${t("Gallery")}</strong><small>${tp("{count} game played", "{count} games played", counts.games || 0)}</small></span></a>
          <a class="home-link" href="/characters" data-link>${icon("robot")}<span><strong>${t("AI characters")}</strong><small>${tp("{count} character", "{count} characters", counts.characters || 0)}</small></span></a>
          <a class="home-link" href="/people" data-link>${icon("people")}<span><strong>${t("People")}</strong><small>${tp("{count} face saved", "{count} faces saved", counts.people || 0)}</small></span></a>
        </div>
      </section>
      ${howToPlay()}
    </div>`;
  return pageShell("home", content);
}

registerActions({
  "host-game": async (el, event, form) => {
    const name = (form?.querySelector("[name=name]")?.value || draft("name")).trim();
    if (!name) return toast(t("Enter your name first."), "error");
    if (busyGame()) return toast(t("You're already in a game. Finish it or leave it before hosting a new one."), "error");
    if (state.boot?.providers?.blocker) return toast(t("Set up the AI first: Home shows what's missing."), "error");
    storage.set("name", name);
    unlockAudio();
    await busy("host", async () => {
      const view = await api.post("/api/rooms", { name, aiLanguage: aiLanguageFor() });
      update((s) => {
        s.ui.artPick = { mode: null, styleId: null };
        s.ui.hostArt = { mode: null, styleId: null };
        s.ui.aiArt = null;
      });
      applyRoom(view);
      hooks.navigate(`/r/${view.code}`);
    });
  },
  "join-code": () => {
    const code = (window.prompt(t("Room code (4 letters)")) || "").trim().toUpperCase();
    if (code) hooks.navigate(`/r/${code}`);
  },
});
