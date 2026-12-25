// The tour (/tour): one sample round to play through, so a newcomer sees how a game goes in about two minutes, before
// any AI is connected. It sets up and changes nothing. Three AI characters that come with the game play with "you";
// their pictures and votes were made in advance by the game itself, with its own prompts (tools/tour.py writes
// static/tour/<language>.json; a language without one gets English's), and the newcomer picks one of three
// descriptions instead of typing one. The steps use the game's own pieces (the topic banner, the ballot, the winner's
// frame), so the real game looks familiar. Like the game, each step has one instruction and one main button at the
// bottom. The last one leads to the setup page, or, once the AI is connected, to hosting a game.
import { avatar, button, iconButton, lightbox, logo, picFoot, picture, pictureCaption, plate, qrImage, sameWifiOnly, shareBase, tag, winnerFoot } from "../components.js";
import { audible, confetti, sfx } from "../lib/fx.js";
import { cls, html } from "../lib/html.js";
import { lang, t, tm } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { prefersReducedMotion } from "../lib/util.js";
import { hooks, registerActions, state, update } from "../state.js";

const STEPS = ["join", "topic", "write", "paint", "vote", "results", "end"];
const NUMBERED = STEPS.length - 1; // the end isn't a step of the round
const YOU = "you";
const FOLDER = "/static/tour/";
const JOIN_GAP_MS = 700; // the AI players come in one after another
const PAINT_MS = 3800; // in a game it takes about half a minute
const DRUM_MS = 2000; // the drumroll before the winner

const rounds = {}; // screen language -> its round, as tools/tour.py wrote it
let timers = [];

const url = (path) => `${FOLDER}${path}`;

// Called when the tour opens (main.js, onRoute): a fresh round every time. `?back=` is where Close leads.
export function enterTour() {
  clearTimers();
  const back = new URLSearchParams(window.location.search).get("back") || "";
  update((s) => {
    s.ui.tour = { step: "join", pick: null, vote: null, joined: 0, painted: false, aiDone: 0, revealed: false, failed: false,
      back: back.startsWith("/") ? back : "" };
  });
  loadRound().then(() => play("join"));
}

// The screen's language changed: its own round (other characters may play), at the same step. A vote for a character
// who isn't in it goes, and its results with it.
export function tourFollowLanguage() {
  loadRound().then(() => set((tour) => {
    const round = current();
    if (!round || !tour.vote || round.ballot.includes(tour.vote)) return;
    tour.vote = null;
    if (tour.step === "results") tour.step = "vote";
  }));
}

async function loadRound() {
  const code = lang();
  if (rounds[code]) return;
  for (const name of code === "en" ? ["en"] : [code, "en"]) {
    try {
      const response = await fetch(url(`${name}.json`));
      if (!response.ok) continue;
      const round = await response.json();
      rounds[code] = round;
      preload(round);
      update();
      return;
    } catch { /* the next one */ }
  }
  update((s) => { if (s.ui.tour) s.ui.tour.failed = true; });
}

// Every picture comes in at once later on: the browser fetches them now.
function preload(round) {
  const paths = [...round.players.map((p) => p.portrait), ...Object.values(round.pictures).map((p) => p.picture), ...round.options.map((o) => o.picture)];
  paths.filter(Boolean).forEach((path) => { const image = new Image(); image.src = url(path); });
}

function current() {
  return rounds[lang()] || rounds.en || null;
}

// ------------------------------------------------------------- the round
function players(round) {
  const you = round.players.find((p) => p.id === YOU);
  return [
    { id: YOU, name: t("You"), color: you?.color || "#2FE0B8", kind: "human", isMe: true, isHost: true },
    ...round.players.filter((p) => p.id !== YOU).map((p) => ({ ...p, kind: "ai", avatarUrl: url(p.portrait) })),
  ];
}

function byId(round) {
  return new Map(players(round).map((p) => [p.id, p]));
}

function chosen(round, tour) {
  return round.options.find((option) => option.id === tour.pick) || null;
}

// The ballot: everyone's picture under its number, in the order the round was made with, with no names.
function ballot(round, tour) {
  const option = chosen(round, tour);
  return round.ballot.map((owner, index) => {
    const mine = owner === YOU;
    const path = mine ? option?.picture : round.pictures[owner]?.picture;
    return { id: `tour-${owner}`, owner, number: index + 1, isMine: mine, displayUrl: url(path || ""), thumbUrl: url(path || ""),
      prompt: mine ? option?.prompt || "" : round.pictures[owner]?.prompt || "", why: mine ? "" : round.pictures[owner]?.why || "" };
  });
}

// The votes: the AI characters' (made for the description picked) and yours. Every picture with the most votes wins.
function results(round, tour) {
  const said = round.votes[tour.pick] || {};
  const items = ballot(round, tour).map((item) => ({ ...item, playerId: item.owner, voterIds: [] }));
  const find = (owner) => items.find((item) => item.owner === owner);
  for (const [voter, vote] of Object.entries(said)) find(vote.for)?.voterIds.push(voter);
  if (tour.vote) find(tour.vote)?.voterIds.push(YOU);
  items.forEach((item) => { item.votes = item.voterIds.length; });
  const top = Math.max(0, ...items.map((item) => item.votes));
  items.forEach((item) => { item.isWinner = top > 0 && item.votes === top; });
  return { items, winners: items.filter((item) => item.isWinner), said };
}

// What the picture viewer shows: the ballot with no names while voting, then everyone's picture with its maker.
export function tourLightboxItems() {
  const round = current();
  const tour = state.ui.tour;
  if (!round || !tour?.pick) return [];
  if (tour.step === "results" && tour.revealed) {
    const people = byId(round);
    return results(round, tour).items.map((item) => ({ ...item, alt: t("Picture {number}", { number: item.number }), side: true,
      caption: pictureCaption(item, people.get(item.owner)) }));
  }
  return ballot(round, tour).map((item) => ({ ...item, alt: t("Picture {number}", { number: item.number }) }));
}

// --------------------------------------------------------------- moments
function later(ms, fn) {
  timers.push(setTimeout(() => {
    if (state.route.name === "tour") fn();
  }, prefersReducedMotion() ? Math.min(ms, 400) : ms));
}

function clearTimers() {
  timers.forEach(clearTimeout);
  timers = [];
}

function set(fn) {
  update((s) => { if (s.ui.tour) fn(s.ui.tour); });
}

// What happens by itself on a step: the AI players coming in, the painting, the drumroll and the winner.
function play(step) {
  const round = current();
  if (!round) return;
  if (step === "join") {
    const count = round.players.length - 1;
    for (let index = 1; index <= count; index += 1) {
      later(JOIN_GAP_MS * index, () => { set((tour) => { tour.joined = index; }); if (audible()) sfx.pop(); });
    }
  } else if (step === "topic") {
    if (audible()) { sfx.tick(); later(120, () => sfx.whoosh()); }
  } else if (step === "paint") {
    [0.3, 0.55, 0.8].forEach((share, index) => later(PAINT_MS * share, () => set((tour) => { tour.aiDone = Math.max(tour.aiDone, index + 1); })));
    later(PAINT_MS, () => { set((tour) => { tour.painted = true; }); if (audible()) sfx.chime(); });
  } else if (step === "results") {
    if (audible()) sfx.drumroll(DRUM_MS / 1000);
    later(DRUM_MS, () => {
      set((tour) => { tour.revealed = true; });
      const tour = state.ui.tour;
      const won = results(round, tour).winners.some((item) => item.owner === YOU);
      if (audible()) { sfx.hit(); later(160, () => sfx.fanfare()); }
      confetti({ colors: ["#FFB81C", "#F3F6FF", won ? "#2FE0B8" : "#FF5A5F"], count: won ? 180 : 90 });
    });
  }
}

function go(step) {
  clearTimers();
  set((tour) => {
    tour.step = step;
    if (step === "join") tour.joined = 0;
    if (step === "paint") { tour.painted = false; tour.aiDone = 0; }
    if (step === "results") tour.revealed = false;
  });
  play(step);
  window.scrollTo({ top: 0 });
  requestAnimationFrame(() => document.querySelector("[data-tour-title]")?.focus({ preventScroll: true }));
}

// ---------------------------------------------------------------- screen
export function tourScreen() {
  const tour = state.ui.tour;
  const round = tour ? current() : null;
  const step = tour?.step || "join";
  const number = STEPS.indexOf(step) + 1;
  let body;
  if (!round) {
    body = tour?.failed
      ? html`<section class="tour__step"><h1 class="tour__title">${t("The tour couldn't be loaded")}</h1>
          <p class="tour__lead">${t("Reload the page to try again.")}</p></section>`
      : html`<div class="tour__loading"><span class="spinner" role="status" aria-label="${t("Loading")}"></span></div>`;
  } else {
    body = STEP_VIEWS[step](round, tour);
  }
  return html`<div class="${cls("shell shell--tour", `tour-step-${step}`)}" data-key="tour">
      <header class="tour-bar" data-key="tour-bar">
        ${logo()}
        ${step === "end" ? html`<span class="tour-bar__label">${t("How a game goes")}</span>`
          : html`<ol class="tour-bar__dots" aria-label="${t("Step {number} of {total}", { number, total: NUMBERED })}">
            ${STEPS.slice(0, NUMBERED).map((key, index) => html`<li class="${cls(index < number - 1 && "is-done", index === number - 1 && "is-now")}"></li>`)}
          </ol>`}
        <div class="tour-bar__end">
          ${iconButton(audible() ? "sound" : "mute", "toggle-sound", audible() ? t("Mute sounds") : t("Turn sounds on"), {}, audible() ? "" : "is-muted")}
          <button type="button" class="btn btn--ghost tour-bar__close" data-action="tour-close" aria-label="${t("Close the tour")}">${icon("close")}<span>${t("Close the tour")}</span></button>
        </div>
      </header>
      <main class="tour" id="main" data-key="tour-main">${body}</main>
      ${round ? dock(round, tour) : ""}
      ${lightbox()}
    </div>`;
}

function head(step, title, lead) {
  const number = STEPS.indexOf(step) + 1;
  return html`<header class="tour__head">
      <p class="tour__count">${step === "end" ? t("That's a round!") : t("How a game goes · step {number} of {total}", { number, total: NUMBERED })}</p>
      <h1 class="tour__title" tabindex="-1" data-tour-title>${title}</h1>
      ${lead ? html`<p class="tour__lead">${lead}</p>` : ""}
    </header>`;
}

const STEP_VIEWS = {
  join(round, tour) {
    const everyone = players(round);
    const shown = everyone.slice(0, 1 + tour.joined);
    return html`<section class="tour__step" data-key="step-join">
        ${head("join", t("Everyone joins on their own device"),
          t("The host starts a game on the computer that runs PicturePlayoff. Everyone else scans the QR code with their device's camera: no app to install, no account."))}
        <div class="tour-lobby">
          <div class="tour-lobby__invite">
            ${qrImage(`${shareBase()}/`, 180)}
            <p class="tour-lobby__code">${t("Room code")} <span class="led">PLAY</span></p>
          </div>
          <div class="tour-lobby__players">
            <h2 class="section-title">${t("Players")} <span class="count">${shown.length}/10</span></h2>
            <ul class="tour-lobby__list">${shown.map((p) => html`<li class="tour-lobby__player" data-key="tp-${p.id}">${plate(p, {
              meta: html`${p.isHost ? tag(t("Host")) : ""}${p.kind === "ai" ? tag(t("AI"), "ai") : ""}`,
            })}</li>`)}</ul>
          </div>
        </div>
        ${sameWifiOnly() ? html`<p class="tour-note">${icon("wifi")}<span>${tm("<strong>Everyone plays in the same place.</strong> Devices join over this home's Wi-Fi, so the game is for the people in the room.")}</span></p>` : ""}
        <p class="tour-note">${icon("robot")}<span>${tm("<strong>Short of players?</strong> AI characters can play too. Here, three of them play with you.")}</span></p>
      </section>`;
  },

  topic(round) {
    const chooser = byId(round).get(round.chooser);
    return html`<section class="tour__step" data-key="step-topic">
        ${head("topic", t("Everyone gets the same topic"), t("Each round, one player picks a topic, or lets the game pick one. Everyone makes a picture of it."))}
        <div class="tour-topic">
          <p class="tour-topic__kicker">${t("Round {number} topic", { number: 1 })}</p>
          <p class="tour-topic__text">${round.topic}</p>
          ${chooser ? html`<p class="tour-topic__by" style="--team:${chooser.color}">${avatar(chooser, "sm")}<span>${tm("<strong>{name}</strong> picked it", { name: chooser.name })}</span></p>` : ""}
        </div>
      </section>`;
  },

  write(round, tour) {
    return html`<section class="tour__step" data-key="step-write">
        ${head("write", t("Describe a picture"), t("In a game, you type whatever you'd like AI to paint. For this tour, pick one of these:"))}
        ${topicLine(round)}
        <div class="tour-options" id="tour-options" role="radiogroup" aria-label="${t("Descriptions to pick from")}">
          ${round.options.map((item) => html`<button type="button" class="${cls("tour-option", item.id === tour.pick && "is-on")}" role="radio"
              aria-checked="${String(item.id === tour.pick)}" data-action="tour-pick" data-id="${item.id}" data-key="opt-${item.id}">
              <span class="tour-option__mark">${item.id === tour.pick ? icon("check") : ""}</span><span>${item.prompt}</span></button>`)}
        </div>
      </section>`;
  },

  paint(round, tour) {
    const option = chosen(round, tour);
    const others = players(round).filter((p) => p.id !== YOU);
    return html`<section class="tour__step" data-key="step-paint">
        ${head("paint", tour.painted ? t("Here's your picture!") : t("AI is painting your picture…"),
          t("In a game it takes about half a minute. Everyone's picture is painted at the same time."))}
        <div class="tour-paint">
          <figure class="${cls("tour-paint__frame", tour.painted && "is-done")}" data-key="paint-${option?.id}">
            ${tour.painted ? html`<img src="${url(option.picture)}" alt="${option.prompt}">`
              : html`<span class="tour-paint__wait"><span class="spinner"></span><span>${t("Painting…")}</span></span>`}
          </figure>
          <p class="tour-paint__words">${icon("edit")}<span>${t("Your words: “{text}”", { text: option?.prompt || "" })}</span></p>
          <ul class="tour-paint__who" aria-label="${t("Who's done")}">${others.map((p, index) => {
            const done = index < tour.aiDone;
            return html`<li class="${cls("tour-paint__chip", done && "is-done")}" style="--team:${p.color}">${avatar(p, "xs")}<span>${p.name}</span>
              ${done ? html`<span class="tour-paint__state">${icon("check")} ${t("Done")}</span>` : html`<span class="tour-paint__state">${t("Painting…")}</span>`}</li>`;
          })}</ul>
        </div>
      </section>`;
  },

  vote(round, tour) {
    return html`<section class="tour__step" data-key="step-vote">
        ${head("vote", t("Vote for your favorite"), t("Nobody sees who made which picture until the vote is over. You can't vote for your own."))}
        ${topicLine(round)}
        <section class="ballot" id="tour-ballot" aria-label="${t("The pictures")}">
          <div class="grid-pics grid-pics--ballot">${ballot(round, tour).map((item, index) => picture(item, {
            index, group: "tour", number: item.number, mine: item.isMine, selected: tour.vote === item.owner,
            footer: item.isMine ? html`<span class="pic-note">${t("You can't vote for your own picture")}</span>`
              : tour.vote === item.owner ? html`<span class="your-vote">${icon("ballot")} ${t("Your vote")}</span>`
              : button({ label: t("Vote #{number}", { number: item.number }), action: "tour-vote", data: { id: item.owner }, block: true, kind: tour.vote ? "ghost" : "primary" }),
          }))}</div>
        </section>
      </section>`;
  },

  results(round, tour) {
    if (!tour.revealed) {
      return html`<section class="tour__step" data-key="step-results">
          ${head("results", t("The votes are in…"), t("Everyone's screen counts them at the same time."))}
          <div class="tour-drum" aria-hidden="true"><span class="tour-drum__text">${t("And the winner is…")}</span></div>
        </section>`;
    }
    const people = byId(round);
    const { items, winners, said } = results(round, tour);
    const mine = winners.some((item) => item.owner === YOU);
    const winner = people.get(winners[0]?.owner);
    const title = winners.length > 1 ? t("It's a tie!") : mine ? t("Your picture won the round!") : t("{name}'s picture won the round!", { name: winner?.name || "" });
    const rest = items.filter((item) => !item.isWinner);
    const lead = winners.length > 1 ? t("These pictures got the most votes, so each of them wins the round. Now everyone sees who made which.")
      : t("Now everyone sees who made each picture. The picture with the most votes wins the round.");
    return html`<section class="tour__step" data-key="step-results">
        ${head("results", title, lead)}
        <section class="winner-block" aria-label="${t("Round winner")}">
          <div class="${cls("winner-block__pics", `count-${Math.min(winners.length, 4)}`)}">
            ${winners.map((item) => picture(item, { group: "tour", index: items.indexOf(item), winner: true, size: winners.length === 1 ? "hero" : "", footer: winnerFoot(item, people) }))}
          </div>
        </section>
        ${Object.keys(said).length ? html`<section class="tour-said" aria-label="${t("What the AI players said")}">
            <h2 class="section-title">${t("What the AI players said")}</h2>
            <ul class="tour-said__list">${Object.entries(said).map(([voter, vote]) => {
              const who = people.get(voter);
              const owner = people.get(vote.for);
              if (!who) return "";
              return html`<li class="tour-said__msg" style="--team:${who.color}" data-key="said-${voter}">${avatar(who, "sm")}
                <div class="tour-said__body"><p class="tour-said__head"><strong>${who.name}</strong>
                  <span>${vote.for === YOU ? t("Voted for your picture") : t("Voted for {name}'s picture", { name: owner?.name || "" })}</span></p>
                  <p class="tour-said__text">${vote.text}</p></div></li>`;
            })}</ul>
          </section>` : ""}
        ${rest.length ? html`<section class="all-pics" aria-label="${t("The other pictures")}">
            <h2 class="section-title">${t("The other pictures")}</h2>
            <div class="grid-pics grid-pics--field">${rest.map((item) => picture(item, { group: "tour", index: items.indexOf(item), footer: picFoot(item, people) }))}</div>
          </section>` : ""}
      </section>`;
  },

  end() {
    const extras = [
      ["people", t("Your family in the pictures"), t("Add everyone's photo once, and AI paints them into the scenes.")],
      ["sound", t("AI voices"), t("The AI characters read their chat messages aloud.")],
      ["music", t("Music"), t("Every picture gets a little soundtrack of its own.")],
      ["video", t("Winner videos"), t("Each round's winning picture becomes a short movie.")],
    ];
    return html`<section class="tour__step tour__step--end" data-key="step-end">
        ${head("end", t("That's how it's played"), t("A game has 4 rounds. Whoever wins the most rounds is crowned the champion."))}
        <div class="tour-crown" aria-hidden="true">${icon("crown")}</div>
        <section class="tour-extras" aria-labelledby="tour-extras-title">
          <h2 class="section-title" id="tour-extras-title">${t("Extras to turn on whenever you like")}</h2>
          <ul class="tour-extras__list">${extras.map(([name, label, text]) => html`<li>${icon(name)}<span><strong>${label}</strong><small>${text}</small></span></li>`)}</ul>
        </section>
      </section>`;
  },
};

function topicLine(round) {
  return html`<section class="topic-banner topic-banner--compact">
      <p class="topic-banner__kicker">${t("Topic")}</p>
      <h2 class="topic-banner__text">${round.topic}</h2>
    </section>`;
}

// The step's main button at the bottom, as in the game, with Back beside it.
function dock(round, tour) {
  const step = tour.step;
  const index = STEPS.indexOf(step);
  const back = index > 0 && step !== "end" ? html`<button type="button" class="btn btn--ghost tour-dock__back" data-action="tour-back">${icon("back")}<span>${t("Back")}</span></button>` : "";
  let main;
  if (step === "write") {
    main = tour.pick ? button({ label: t("Create picture"), action: "tour-create", big: true, block: true, iconName: "sparkle" })
      : button({ label: t("Create picture"), action: "tour-show", data: { target: "tour-options" }, big: true, block: true, iconName: "sparkle", blocked: true, note: t("Pick a description first") });
  } else if (step === "paint") {
    main = tour.painted ? button({ label: t("Next: the vote"), action: "tour-next", big: true, block: true, iconName: "next" })
      : button({ label: t("Next: the vote"), action: "tour-wait", big: true, block: true, iconName: "next", blocked: true, note: t("AI is still painting") });
  } else if (step === "vote") {
    main = tour.vote ? button({ label: t("See the results"), action: "tour-next", big: true, block: true, iconName: "trophy" })
      : button({ label: t("See the results"), action: "tour-show", data: { target: "tour-ballot" }, big: true, block: true, iconName: "trophy", blocked: true, note: t("Vote for a picture first") });
  } else if (step === "results") {
    main = button({ label: t("Next"), action: tour.revealed ? "tour-next" : "tour-wait", big: true, block: true, iconName: "next", blocked: !tour.revealed });
  } else if (step === "end") {
    return endDock();
  } else {
    main = button({ label: t("Next"), action: "tour-next", big: true, block: true, iconName: "next" });
  }
  return html`<div class="tour-dock" data-key="tour-dock"><div class="tour-dock__in">${back}<div class="tour-dock__main">${main}</div></div></div>`;
}

// The way on: connecting the AI, or with it connected, a real game.
function endDock() {
  const providers = state.boot?.providers || {};
  const ready = !providers.blocker && !providers.demo;
  const admin = state.boot?.isAdmin;
  const main = ready ? button({ label: t("Host a game"), action: "tour-host", big: true, block: true, iconName: "play" })
    : admin ? button({ label: t("Set it up now"), action: "tour-setup", big: true, block: true, iconName: "sparkle", note: t("About 10 minutes, only once") })
      : button({ label: t("Back to Home"), action: "tour-close", big: true, block: true, iconName: "home" });
  return html`<div class="tour-dock tour-dock--end" data-key="tour-dock"><div class="tour-dock__in">
      <button type="button" class="btn btn--ghost tour-dock__back" data-action="tour-again">${icon("refresh")}<span>${t("See it again")}</span></button>
      <div class="tour-dock__main">${main}</div></div></div>`;
}

// ---------------------------------------------------------------- actions
registerActions({
  "tour-next": () => {
    const index = STEPS.indexOf(state.ui.tour?.step);
    if (index >= 0 && index < STEPS.length - 1) go(STEPS[index + 1]);
  },
  "tour-back": () => {
    const step = state.ui.tour?.step;
    // Back from the vote goes to the description: a picture "being painted" again would only be a wait.
    const to = step === "vote" ? "write" : STEPS[Math.max(0, STEPS.indexOf(step) - 1)];
    go(to);
  },
  "tour-pick": (el) => {
    set((tour) => {
      if (tour.pick !== el.dataset.id) tour.vote = null; // another picture: another ballot
      tour.pick = el.dataset.id;
    });
    if (audible()) sfx.pop();
  },
  "tour-create": () => { if (state.ui.tour?.pick) go("paint"); },
  "tour-vote": (el) => {
    set((tour) => { tour.vote = el.dataset.id; });
    if (audible()) sfx.pop();
  },
  // A main button that can't do its job yet shows what to do first.
  "tour-show": (el) => {
    const target = document.getElementById(el.dataset.target);
    if (!target) return;
    target.scrollIntoView({ behavior: prefersReducedMotion() ? "auto" : "smooth", block: "center" });
    const glowing = target.querySelectorAll(".tour-option, .bezel .btn");
    (glowing.length ? glowing : [target]).forEach((item) => item.animate?.(
      [{ boxShadow: "0 0 0 4px #FFB81C" }, { boxShadow: "0 0 0 4px rgba(255, 184, 28, 0)" }], { duration: 900, iterations: 2 }));
  },
  "tour-wait": () => {},
  "tour-again": () => {
    set((tour) => { tour.pick = null; tour.vote = null; });
    go("join");
  },
  "tour-close": () => {
    clearTimers();
    hooks.navigate(state.ui.tour?.back || "/");
  },
  "tour-setup": () => { clearTimers(); hooks.navigate("/setup"); },
  "tour-host": () => {
    clearTimers();
    hooks.navigate("/");
    requestAnimationFrame(() => document.querySelector(".host-card [name=name]")?.focus());
  },
});
