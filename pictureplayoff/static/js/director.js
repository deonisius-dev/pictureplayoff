// The show director: full-screen broadcast moments played when the game
// changes phase (round intro, topic reveal, winner reveal, champion).
import { avatar, joinNames, playersById } from "./components.js";
import { confetti, sfx, soundOn } from "./lib/fx.js";
import { html } from "./lib/html.js";
import { t, tm, tp } from "./lib/i18n.js";
import { icon } from "./lib/icons.js";
import { prefersReducedMotion, session, sleep } from "./lib/util.js";
import { bigScreenHere } from "./voices.js";

const queue = [];
let running = false;
let skip = null;
let afterwards = []; // what waits for the moments on screen to end (see afterMoments)

// The show's sounds play where the page's sound is on (lib/fx.js), but not on a game page while the host's big
// screen, open in the same browser, reads the AI voices: it plays the show for that computer.
const audible = () => soundOn() && !bigScreenHere();

function overlay() {
  return document.getElementById("stage-overlay");
}

function wait(ms) {
  // Resolves early if the viewer taps to skip.
  return Promise.race([sleep(prefersReducedMotion() ? Math.min(ms, 900) : ms), new Promise((resolve) => { skip = resolve; })]);
}

async function present(markup, steps) {
  const host = overlay();
  host.innerHTML = String(markup);
  host.classList.add("is-on");
  host.setAttribute("aria-hidden", "false");
  await sleep(30);
  host.querySelector(".ov")?.classList.add("is-in");
  try {
    await steps(host);
  } finally {
    host.querySelector(".ov")?.classList.add("is-out");
    await sleep(prefersReducedMotion() ? 0 : 380);
    host.classList.remove("is-on");
    host.setAttribute("aria-hidden", "true");
    host.innerHTML = "";
  }
}

async function runQueue() {
  if (running) return;
  running = true;
  while (queue.length) {
    const moment = queue.shift();
    // When several moments pile up (a slow phone woke up), only play the latest of each kind.
    if (queue.some((next) => next.kind === moment.kind)) continue;
    try {
      await moment.play();
    } catch (error) {
      console.error("Moment failed", error);
    }
  }
  running = false;
  const waiting = afterwards;
  afterwards = [];
  waiting.forEach((fn) => fn());
}

// Run `fn` once no moment is playing or waiting to play: right away when the stage is clear. (A game that
// ends while its champion is crowned on this screen lets the ceremony finish first.)
export function afterMoments(fn) {
  if (running || queue.length) afterwards.push(fn);
  else fn();
}

function enqueue(kind, key, play) {
  if (session.has(key)) return;
  session.mark(key);
  queue.push({ kind, play });
  runQueue();
}

export function skipMoment() {
  if (skip) {
    const resolve = skip;
    skip = null;
    resolve();
  }
}

// ------------------------------------------------------------------ moments
// The last round of a game of several is announced as the final round, not by its number.
const finalRound = (room) => room.totalRounds > 1 && room.round?.number >= room.totalRounds;

function intro(room) {
  const byId = playersById(room);
  const chooser = byId.get(room.round.chooserId);
  const final = finalRound(room);
  return present(
    html`<div class="${final ? "ov ov--intro ov--final" : "ov ov--intro"}" data-action="skip-moment">
        <div class="ov__beams" aria-hidden="true"><span></span><span></span></div>
        ${final ? html`<div class="ov__final led led--dots">${t("Final round!")}</div>` : html`
          <p class="ov__kicker">${t("Round")}</p>
          <div class="ov__number led led--dots">${room.round.number}</div>
          <p class="ov__of">${t("of {total}", { total: room.totalRounds })}</p>`}
        ${chooser ? html`<div class="ov__plate" style="--team:${chooser.color}">${avatar(chooser, "md")}<span>${chooser.kind === "human" && room.options?.gameplay === "style_each_round"
          ? tm("<strong>{name}</strong> picks the topic and art style", { name: chooser.name })
          : tm("<strong>{name}</strong> picks the topic", { name: chooser.name })}</span></div>` : ""}
      </div>`,
    async () => {
      if (audible()) {
        sfx.whoosh();
        if (final) setTimeout(() => sfx.hit(), 260); // a drum hit: it's the last one
      }
      await wait(final ? 3000 : 2600);
    },
  );
}

function topicReveal(room) {
  const style = room.round.artStyle || {};
  return present(
    html`<div class="ov ov--topic" data-action="skip-moment">
        <div class="ov__beams" aria-hidden="true"><span></span><span></span></div>
        <p class="ov__kicker">${finalRound(room) ? t("Final round topic") : t("Round {number} topic", { number: room.round.number })}</p>
        <h2 class="ov__topic">${room.round.topic}</h2>
        <p class="ov__style">${icon(style.hidden ? "dice" : "palette")} ${style.name || t("Photorealistic")}</p>
        <p class="ov__cta">${room.me && room.me.role === "contestant" ? t("Describe your picture!") : t("Contestants are creating…")}</p>
      </div>`,
    async () => {
      if (audible()) { sfx.tick(); setTimeout(() => sfx.whoosh(), 120); }
      await wait(3200);
    },
  );
}

function pollsOpen(room) {
  // A Style surprise is revealed to everyone once the pictures are in.
  const style = room.round.artStyle || {};
  return present(
    html`<div class="ov ov--banner" data-action="skip-moment">
        <p class="ov__banner">${icon("ballot")} ${t("Voting is open")}</p>
        <p class="ov__sub">${t("Pick your favorite picture. Names stay hidden until the results.")}</p>
        ${style.mode === "surprise" && style.revealed ? html`<p class="ov__style">${icon("dice")} ${t("Surprise style: {name}", { name: style.name })}</p>` : ""}
      </div>`,
    async () => {
      if (audible()) sfx.pop();
      await wait(1700);
    },
  );
}

function reveal(room) {
  const byId = playersById(room);
  const results = room.round.results || { winners: [], submissions: [] };
  const winners = results.winners.map((id) => byId.get(id)).filter(Boolean);
  const winningSubs = results.submissions.filter((s) => s.isWinner);
  const tie = winners.length > 1;
  const votes = winningSubs[0]?.votes || 0;
  const colors = [...winners.map((w) => w.color), "#FFB81C", "#F3F6FF"];
  return present(
    html`<div class="ov ov--reveal" data-action="skip-moment">
        <div class="ov__beams ov__beams--sweep" aria-hidden="true"><span></span><span></span></div>
        <p class="ov__drum">${t("And the round goes to…")}</p>
        <div class="${tie ? "jumbo jumbo--tie" : "jumbo"}" style="--n:${Math.max(1, Math.min(winningSubs.length, 4))}">
          ${winningSubs.length ? winningSubs.slice(0, 4).map((sub) => html`<div class="jumbo__frame"><img src="${sub.displayUrl || sub.imageUrl}" alt="${t("Winning picture")}"></div>`)
            : html`<div class="jumbo__none">${t("No votes were cast this round.")}</div>`}
        </div>
        ${winners.length ? html`<div class="ov__winners">
            ${tie ? html`<p class="ov__tie">${t("It's a tie!")}</p>` : ""}
            <div class="${winners.length > 2 ? "ov__plates ov__plates--many" : "ov__plates"}">${winners.map((w) => html`<div class="ov__plate ov__plate--win" style="--team:${w.color}">${avatar(w, winners.length > 2 ? "md" : "lg")}<span class="ov__plate-text"><strong>${w.name}</strong><em>${t("+1 win")}</em></span></div>`)}</div>
            <p class="ov__votes"><span class="led">${votes}</span> ${tp("vote", "votes", votes)}</p>
          </div>` : ""}
      </div>`,
    async (host) => {
      const ov = host.querySelector(".ov");
      if (audible()) sfx.drumroll(1.7);
      await wait(1800);
      ov.classList.add("is-revealed");
      if (winners.length) {
        if (audible()) { sfx.hit(); setTimeout(() => sfx.fanfare(), 200); }
        confetti({ colors, count: 170 });
      }
      await wait(6200);
    },
  );
}

function champion(room) {
  const byId = playersById(room);
  const table = room.standings || [];
  const champs = (room.final?.champions || []).map((id) => byId.get(id)).filter(Boolean);
  const podium = table.slice(0, 3).map((row) => ({ row, player: byId.get(row.playerId) })).filter((x) => x.player);
  const order = [podium[1], podium[0], podium[2]].filter(Boolean);
  const colors = [...champs.map((c) => c.color), "#FFB81C", "#F3F6FF"];
  const champStats = champs[0] ? table.find((row) => row.playerId === champs[0].id) : null;
  return present(
    html`<div class="ov ov--champion" data-action="skip-moment">
        <div class="ov__beams ov__beams--sweep" aria-hidden="true"><span></span><span></span></div>
        <p class="ov__kicker">${t("Final standings")}</p>
        <div class="podium">
          ${order.map(({ row, player }) => html`<div class="podium__spot podium__spot--${row.rank}" style="--team:${player.color}">
              ${avatar(player, "lg")}
              <span class="podium__name">${player.name}</span>
              <div class="podium__block"><span class="led">${row.rank}</span><small>${tp("{count} win", "{count} wins", row.score)}</small></div>
            </div>`)}
        </div>
        <div class="ov__champ">
          ${champs.length ? html`
            <div class="ov__champ-avatars">${champs.map((c) => avatar(c, "xl"))}</div>
            <p class="ov__champ-label led led--dots">${champs.length > 1 ? t("Co-champions") : t("Champion")}</p>
            <h2 class="ov__champ-name">${joinNames(champs.map((c) => c.name))}</h2>
            ${champStats ? html`<p class="ov__champ-stats">${tp("{count} round win", "{count} round wins", champStats.score)} · ${tp("{count} vote", "{count} votes", champStats.votesReceived)}</p>` : ""}`
            : html`<h2 class="ov__champ-name">${t("No champion this time")}</h2>`}
        </div>
      </div>`,
    async (host) => {
      const ov = host.querySelector(".ov");
      if (audible()) sfx.drumroll(2.4);
      await wait(2600);
      ov.classList.add("is-revealed");
      if (audible()) { sfx.hit(); setTimeout(() => sfx.fanfare(), 250); }
      confetti({ colors, count: 220, mode: "cannons" });
      setTimeout(() => confetti({ colors, count: 120 }), 900);
      await wait(7500);
    },
  );
}

// ---------------------------------------------------------------- observer
export function observeRoom(previous, room) {
  if (!previous || !room || previous.gameId !== room.gameId || !room.round && room.phase !== "final") return;
  const round = room.round;
  const base = `${room.gameId}:${round ? round.number : 0}`;
  const changedPhase = previous.phase !== room.phase;
  const changedRound = (previous.round?.number || 0) !== (round?.number || 0);
  if (!changedPhase && !changedRound) return;
  if (room.phase === "topic" && round) enqueue("intro", `${base}:intro`, () => intro(room));
  if (room.phase === "drawing" && round?.topic) {
    if (changedRound) enqueue("intro", `${base}:intro`, () => intro(room));
    enqueue("topic", `${base}:topic`, () => topicReveal(room));
  }
  if (room.phase === "voting") enqueue("voting", `${base}:voting`, () => pollsOpen(room));
  if (room.phase === "results" && round?.results) enqueue("reveal", `${base}:reveal`, () => reveal(room));
  if (room.phase === "final") enqueue("champion", `${room.gameId}:final`, () => champion(room));
}
