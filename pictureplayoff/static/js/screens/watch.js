// Big-screen view for a TV or laptop everyone can see. No buttons needed:
// players act on their own devices, this screen shows the show.
import {
  avatar, joinNames, languagePicker, lightbox, logoMark, phaseLabel, picFoot, picture, playersById, plate,
  playerTags, qrImage, spinner, standings, timerChip, wordmarkWords,
} from "../components.js";
import { audioLocked, soundOn } from "../lib/fx.js";
import { cls, html } from "../lib/html.js";
import { t, tp } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { state } from "../state.js";
import { voiceCaption } from "../voices.js";
import { joinUrl, speakerButton } from "./room.js";

export function watchScreen() {
  const room = state.room;
  const code = state.route.params.code;
  if (!room || room.code !== code) {
    if (state.roomMissing === code) {
      return html`<div class="watch watch--empty"><div class="center-stage"><h1 class="watch__big">${t("Room {code} isn't running", { code })}</h1><p><a href="/" data-link>${t("Back home")}</a></p></div></div>`;
    }
    return html`<div class="watch"><div class="center-stage">${spinner()}</div></div>`;
  }
  const round = room.round;
  return html`<div class="${cls("watch", `phase-${room.phase}`)}">
      <header class="watch__head" data-key="watch-head">
        <a href="/r/${room.code}" data-link class="watch__brand">${logoMark(40)}<span class="wordmark wordmark--small">${wordmarkWords()}</span></a>
        <div class="watch__round">${round ? html`<span class="led">${round.number}</span><span>${t("of {total}", { total: room.totalRounds })}</span>` : ""}</div>
        <div class="watch__phase">${["topic", "drawing", "voting"].includes(room.phase) ? html`<span class="live-dot"></span>` : ""}${phaseLabel(room.phase)}</div>
        <div class="watch__join">${room.phase === "lobby" ? "" : html`<span>${t("Room")}</span> <strong class="led">${room.code}</strong>`}</div>
        <div class="watch__tools">
          ${soundOn() && audioLocked()
            ? html`<button type="button" class="pill pill--sound" data-action="unlock-sound" title="${t("Browsers only play sound after a tap or click")}">${icon("sound")} ${t("Turn on sound")}</button>`
            : speakerButton(soundOn())}
          ${languagePicker({ compact: true })}
        </div>
      </header>
      <main class="watch__stage" data-key="watch-stage">${stage(room)}</main>
      ${voiceCaption(room)}
      ${lightbox()}
    </div>`;
}

function stage(room) {
  switch (room.phase) {
    case "lobby": return lobby(room);
    case "preparing": return html`<div class="watch__center"><h1 class="watch__big">${t("Warming up the AI players")}</h1>
        <ul class="watch__tiles">${room.players.filter((p) => p.kind === "ai" && !p.left).map((p) => tile(p, p.state === "ready" ? t("Ready") : p.activity || t("Waiting"), p.state === "ready"))}</ul></div>`;
    case "ready": return lineup(room);
    case "topic": return topic(room);
    case "drawing": return drawing(room);
    case "voting": return voting(room);
    case "results": return results(room);
    case "final": return final(room);
    case "closed": return html`<div class="watch__center"><h1 class="watch__big">${t("Thanks for playing!")}</h1><p class="watch__lead">${room.closedReason}</p></div>`;
    default: return "";
  }
}

function tile(p, label, done) {
  return html`<li class="${cls("w-tile", done && "is-done")}" style="--team:${p.color}" data-key="wt-${p.id}">
      ${avatar(p, "lg")}<span class="w-tile__name">${p.name}</span>
      <span class="w-tile__state">${done ? icon("check") : spinner()} ${label}</span></li>`;
}

function lobby(room) {
  const url = joinUrl(room);
  const contestants = room.players.filter((p) => p.role === "contestant" && !p.left);
  const observers = room.players.filter((p) => p.role === "observer" && !p.left);
  return html`<div class="watch-lobby">
      <div class="watch-lobby__join">
        ${qrImage(url, 320)}
        <p class="watch-lobby__url">${url.replace(/^https?:\/\//, "")}</p>
        <p class="watch-lobby__code">${t("Room")} <span class="led">${room.code}</span></p>
      </div>
      <div class="watch-lobby__roster">
        <h1 class="watch__big">${t("Scan to join the game")}</h1>
        <p class="watch__lead">${tp("{count} contestant ready", "{count} contestants ready", contestants.length)}${observers.length ? ` · ${tp("{count} commentator", "{count} commentators", observers.length)}` : ""}. ${t("The host starts the game from their device.")}</p>
        <ul class="watch__faces">${contestants.map((p) => html`<li style="--team:${p.color}" data-key="wf-${p.id}">${avatar(p, "xl")}<span>${p.name}</span></li>`)}</ul>
      </div>
    </div>`;
}

function lineup(room) {
  const contestants = room.players.filter((p) => p.role === "contestant" && !p.left);
  return html`<div class="watch__center">
      <h1 class="watch__big">${t("Tonight's line-up")}</h1>
      <ul class="lineup__grid lineup__grid--watch">${contestants.map((p, i) => html`<li class="lineup__card" style="--team:${p.color};--i:${i}" data-key="wl-${p.id}">
          ${avatar(p, "xl")}<div class="lineup__body"><h3 class="lineup__name">${p.name}</h3><div class="lineup__tags">${playerTags(p)}</div>${p.bio ? html`<p class="lineup__bio">${p.bio}</p>` : ""}</div></li>`)}</ul>
    </div>`;
}

// In Style each round a person picks the art style with the topic, so it isn't known yet; an AI player's
// round has the host's. In Default gameplay everyone picks their own.
function topic(room) {
  const chooser = playersById(room).get(room.round.chooserId);
  const person = chooser?.kind === "human" && room.options?.gameplay === "style_each_round";
  return html`<div class="watch__center">
      ${chooser ? html`<div class="spot spot--big" style="--team:${chooser.color}">${avatar(chooser, "xl")}</div>
        <h1 class="watch__big">${t("{name} is picking the topic", { name: chooser.name })}</h1>` : ""}
      <p class="watch__lead">${icon("palette")} ${person ? t("And the art style") : room.round.artStyle?.name || t("Photorealistic")}</p>
    </div>`;
}

function topicLine(room) {
  return html`<div class="watch-topic"><span class="watch-topic__kicker">${t("Topic")}</span><h1 class="watch-topic__text">${room.round.topic}</h1>
      <span class="watch-topic__style">${icon(room.round.artStyle?.hidden ? "dice" : "palette")} ${room.round.artStyle?.name || t("Photorealistic")}</span>
      ${room.phase === "drawing" ? timerChip(room, { big: true }) : ""}</div>`;
}

function drawing(room) {
  const contestants = room.players.filter((p) => p.role === "contestant" && !p.left);
  return html`${topicLine(room)}
    <ul class="watch__tiles">${contestants.map((p) => tile(p,
      p.state === "submitted" ? t("Done") : p.kind === "ai" && p.activity ? p.activity : p.state === "generating" ? t("Creating…")
        : p.state === "composing" ? t("Composing music…") : p.state === "error" ? t("Retrying") : t("Writing…"),
      p.state === "submitted" || p.state === "skipped"))}</ul>
    <p class="watch__lead watch__lead--center">${t("{done} of {total} pictures ready", { done: contestants.filter((p) => p.state === "submitted").length, total: contestants.length })}</p>`;
}

// Pick the rows x columns that make `count` 4:3 pictures as large as possible inside a box.
// CSS (container units) then sizes them exactly, so they always fit the screen.
function fit(count, boxWidth, boxHeight, extra = 16, gap = 20) {
  let best = { rows: 1, cols: Math.max(1, count), size: 0 };
  for (let rows = 1; rows <= Math.max(1, count); rows++) {
    const cols = Math.ceil(count / rows);
    const size = Math.min((boxWidth - (cols - 1) * gap) / cols, ((boxHeight - (rows - 1) * gap) / rows - extra) * (4 / 3));
    if (size > best.size) best = { rows, cols, size };
  }
  return `--cols:${best.cols};--rows:${best.rows};--extra:${extra}px;--gap:${gap}px`;
}

// Rough size of the TV stage below the header and topic line.
function stageBox() {
  const width = window.innerWidth || 1600;
  const height = window.innerHeight || 900;
  return { width: width * 0.94, height: height - 270 };
}

function voting(room) {
  const round = room.round;
  const ballot = round.ballot || [];
  const box = stageBox();
  return html`${topicLine(room)}
    <div class="fit-box"><div class="grid-pics grid-pics--fit" style="${fit(ballot.length, box.width, box.height - 80)}">${ballot.map((item, index) => picture(item, { index, group: "ballot", number: item.number }))}</div></div>
    <p class="watch__lead watch__lead--center">${icon("ballot")} ${t("Vote on your device · {done} of {total} votes in", { done: round.votedIds.length, total: round.voterIds.length })}</p>`;
}

function results(room) {
  const byId = playersById(room);
  const res = room.round.results;
  const winners = res.winners.map((id) => byId.get(id)).filter(Boolean);
  const winning = res.submissions.filter((s) => s.isWinner);
  const rest = res.submissions.filter((s) => !s.isWinner);
  const box = stageBox();
  const mainWidth = (box.width - 32) * (2.2 / 3.2);
  const stripHeight = rest.length ? Math.round((window.innerHeight || 900) * 0.17) + 52 : 0;
  const footer = (sub) => picFoot(sub, byId, { names: false }); // small pictures: the voters' dots only
  // One winner: the picture with the name plate beside it. A tie: the pictures get the whole width
  // and the plates line up underneath, so no winning picture shrinks to a thumbnail.
  const tie = winning.length > 1;
  const heroFit = tie ? fit(winning.length, mainWidth, box.height - stripHeight - 120) : fit(winning.length, mainWidth - 324, box.height - stripHeight - 20);
  return html`${topicLine(room)}
    <div class="watch-results">
      <div class="watch-results__main" style="--strip:${stripHeight}px">
        ${winning.length ? html`<div class="${cls("watch-results__hero", tie && "watch-results__hero--tie")}">
            <div class="${cls("grid-pics grid-pics--fit grid-pics--hero", tie && "grid-pics--hero-tie")}" style="${heroFit}">${winning.map((sub) => picture(sub, { group: "results", index: res.submissions.indexOf(sub), winner: true, sizes: "60vw" }))}</div>
            <div class="${cls("watch-results__plates", tie && "watch-results__plates--row")}">
              ${tie ? html`<p class="watch-results__tie">${t("It's a tie!")}</p>` : ""}
              ${winners.map((w) => plate(w, { meta: html`<strong class="amber">${t("+1 win")}</strong> · ${tp("{count} vote", "{count} votes", winning[0].votes)}` }))}
            </div>
          </div>` : html`<p class="watch__lead">${t("No votes this round.")}</p>`}
        ${rest.length ? html`<div class="grid-pics grid-pics--fit grid-pics--strip" style="${fit(rest.length, mainWidth, stripHeight, 52, 14)}">${rest.map((sub) => picture(sub, { group: "results", index: res.submissions.indexOf(sub), footer: footer(sub) }))}</div>` : ""}
      </div>
      <aside class="watch-results__side">
        ${standings(room)}
        ${res.votes.filter((v) => v.feedback).slice(0, 3).map((v) => {
          const voter = byId.get(v.voterId);
          return voter ? html`<blockquote class="watch-quote" style="--team:${voter.color}">${avatar(voter, "sm")}<p>${v.feedback}</p></blockquote>` : "";
        })}
      </aside>
    </div>`;
}

function final(room) {
  const byId = playersById(room);
  const champs = (room.final?.champions || []).map((id) => byId.get(id)).filter(Boolean);
  return html`<div class="watch-final">
      <div class="champion">
        ${champs.length ? html`<div class="champion__avatars">${champs.map((c) => html`<span class="champion__ring" style="--team:${c.color}">${avatar(c, "xl")}</span>`)}</div>
          <p class="champion__label led">${champs.length > 1 ? t("Co-champions") : t("Champion")}</p>
          <h1 class="champion__name">${joinNames(champs.map((c) => c.name))}</h1>` : html`<h1 class="champion__name">${t("What a game!")}</h1>`}
      </div>
      <div class="watch-final__row">
        ${standings(room, { title: t("Final standings") })}
        <ol class="reel__list reel__list--watch">${room.history.map((item, index) => html`<li class="reel__item" data-key="wr-${item.number}">
            ${item.images[0] ? picture({ ...item.images[0], id: `reel-${item.number}` }, { group: "reel", index }) : ""}
            <div class="reel__meta"><span class="reel__round">${t("Round {number}", { number: item.number })}</span><span class="reel__topic">${item.topic}</span></div></li>`)}</ol>
      </div>
    </div>`;
}
