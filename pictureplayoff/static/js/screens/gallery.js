// Gallery: every game played on this server, round by round. Pictures made in the Lounge have their own
// section (screens/lounge.js), so they never mix with the games, and so do the movies: every winner video from every
// game and every movie made in the Lounge, newest first.
import { avatar, button, empty, joinNames, lightbox, picFoot, picture, pictureAttrs, pictureCaption, promptFold, spinner, tag, videoFailed, videoPlayer, votesLine } from "../components.js";
import { api } from "../lib/api.js";
import { cls, html, raw } from "../lib/html.js";
import { t, tc, tm, tp } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { dateTime, timeAgo } from "../lib/util.js";
import { loungeShare, openShare, realPeople, shareButton } from "../share.js";
import { busy, registerActions, state, toast, update, hooks } from "../state.js";
import { pageShell } from "./home.js";

function statusLabel(status) {
  return { finished: t("Finished"), interrupted: t("Interrupted"), abandoned: t("Ended early"), playing: t("In progress") }[status] || status;
}

function gameCard(game) {
  const byId = new Map(game.players.map((p) => [p.id, p]));
  const champs = game.champions.map((id) => byId.get(id)).filter(Boolean);
  return html`<li data-key="g-${game.id}"><a class="gal-card" href="/gallery/${game.id}" data-link>
      <span class="${cls("gal-card__covers", `has-${Math.min(game.covers.length, 4)}`)}">
        ${game.covers.length ? game.covers.map((url) => html`<img src="${url}" alt="" loading="lazy">`) : html`<span class="gal-card__blank">${icon("gallery")}</span>`}
      </span>
      <span class="gal-card__body">
        <span class="gal-card__when">${timeAgo(game.finishedAt || game.updatedAt)}</span>
        ${champs.length ? html`<span class="gal-card__champ">${icon("crown")} ${joinNames(champs.map((c) => c.name))}</span>` : ""}
        <span class="gal-card__meta">${tp("{count} round", "{count} rounds", game.roundsPlayed)} · ${tp("{count} player", "{count} players", game.players.filter((p) => p.role === "contestant").length)}${game.status !== "finished" ? html` · ${statusLabel(game.status)}` : ""}</span>
        <span class="gal-card__faces">${game.players.slice(0, 8).map((p) => avatar(p, "xs"))}</span>
      </span>
    </a></li>`;
}

// The Gallery's three sections: the games, the pictures made in the Lounge (on their own or with AI characters), and
// the movies (every game's winner videos, and the movies made in the Lounge).
export function galleryTabs(active) {
  const tab = (name, href, iconName, label) => html`<a class="${cls("seg__opt", active === name && "is-on")}" href="${href}" data-link
      ${active === name ? raw('aria-current="page"') : ""}>${icon(iconName)}<span>${label}</span></a>`;
  return html`<nav class="seg gal-tabs" aria-label="${t("Gallery sections")}" data-key="gal-tabs">
      ${tab("games", "/gallery", "trophy", tc("gallery", "Games"))}${tab("lounge", "/gallery/lounge", "sparkle", t("Lounge"))}${tab("movies", "/gallery/movies", "video", t("Movies"))}
    </nav>`;
}

export function galleryScreen() {
  const games = state.games;
  const content = html`<div class="page-head"><div><h1 class="page-title">${t("Gallery")}</h1>
      <p class="page-lead">${t("Every game played on this computer: the pictures, the votes and what the AI players said.")}</p></div></div>
    ${galleryTabs("games")}
    ${games === null ? html`<div class="center-pad">${spinner()}</div>`
      : games.length ? html`<ul class="gal-list">${games.map(gameCard)}</ul>`
        : empty("gallery", t("No games yet"), t("Finished rounds show up here automatically."), button({ label: t("Host a game"), action: "go", data: { href: "/" }, iconName: "play" }))}`;
  return pageShell("gallery", content);
}

// ------------------------------------------------------------------- movies
// Every winner video from every game, newest first: each round's winning picture, turned into a short film. A card
// shows the picture it was made from, with a play button on it, its round's topic and whose picture it is; a tap
// plays it in the viewer, which steps from one movie to the next. The movies made of pictures in the Lounge are among
// them (`source` "lounge"): a card says so, with the picture's description and the character who painted it.
const MOVIES_PAGE = 48;
const MOVIE_SIZES = "(min-width: 1100px) 30vw, (min-width: 640px) 45vw, 100vw";
let moviesAsk = 0;

export async function loadMovies({ more = false } = {}) {
  const shown = state.movies?.movies.length || 0;
  const offset = more ? shown : 0;
  const limit = more ? MOVIES_PAGE : Math.min(100, Math.max(MOVIES_PAGE, shown));
  const ask = ++moviesAsk;
  try {
    const data = await api.get(`/api/gallery/movies?limit=${limit}&offset=${offset}`);
    if (ask !== moviesAsk) return;
    update((s) => {
      const before = more && s.movies ? s.movies.movies : [];
      const seen = new Set(before.map((movie) => movie.id));
      s.movies = { total: data.total, movies: [...before, ...data.movies.filter((movie) => !seen.has(movie.id))] };
    });
  } catch (error) { toast(error.message, "error"); }
}

function movieCard(movie, index) {
  const lounge = movie.source === "lounge";
  const author = movie.author;
  const topic = lounge ? t("Made in the Lounge") : movie.topic || t("No topic");
  const about = lounge ? movie.request || movie.prompt : "";
  return html`<li data-key="mv-${movie.id}"><button type="button" class="movie-card" data-action="lightbox" data-group="movies" data-index="${index}"
      aria-label="${t("Play the movie: {topic}", { topic: about || topic })}">
      <span class="movie-card__poster">
        ${movie.thumbUrl || movie.displayUrl ? html`<img ${pictureAttrs(movie, MOVIE_SIZES)} alt="" loading="lazy" decoding="async">` : html`<span class="gal-card__blank">${icon("video")}</span>`}
        <span class="movie-card__play" aria-hidden="true">${icon("play")}</span>
      </span>
      <span class="movie-card__body">
        <span class="movie-card__topic">${topic}</span>
        ${about ? html`<span class="movie-card__about">${about}</span>` : ""}
        ${author ? html`<span class="movie-card__who">${avatar(author, "xs")}<span>${t("{name}'s winning picture", { name: author.name })}</span></span>` : ""}
        ${movie.painter ? html`<span class="movie-card__who">${icon("robot")}<span>${t("Painted by {name}", { name: movie.painter.name })}</span></span>` : ""}
        <span class="movie-card__when">${lounge ? timeAgo(movie.madeAt) : html`${t("Round {number}", { number: movie.round })} · ${timeAgo(movie.madeAt)}`}</span>
      </span>
    </button></li>`;
}

export function galleryMoviesScreen() {
  const data = state.movies;
  const more = data && data.movies.length < data.total;
  const content = html`<div class="page-head"><div><h1 class="page-title">${t("Gallery")}</h1>
      <p class="page-lead">${t("Every winner video from every game, and every movie made in the Lounge: pictures turned into short movies. Tap one to watch it.")}</p></div></div>
    ${galleryTabs("movies")}
    ${data === null ? html`<div class="center-pad">${spinner()}</div>`
      : data.movies.length ? html`<ul class="movie-grid">${data.movies.map(movieCard)}</ul>
        ${more ? html`<div class="row row--center lounge-more">${button({ label: t("Show more"), action: "movies-more", kind: "ghost", busyKey: "movies-more" })}</div>` : ""}`
        : empty("video", t("No movies yet"), t("Switch on Winner videos in a game's settings, or make a movie of a picture in the Lounge: every movie shows up here."),
          button({ label: t("Host a game"), action: "go", data: { href: "/" }, iconName: "play" }))}
    ${lightbox()}`;
  return pageShell("gallery", content, { wide: true });
}

// The movies in the viewer, one after another: each plays with its sound, and says which round and game it's from,
// whose picture it was made from and what that picture's description was.
export function movieLightboxItems() {
  return (state.movies?.movies || []).map((movie) => (movie.source === "lounge" ? {
    ...movie,
    alt: movie.prompt || t("Movie"),
    share: loungeShare(movie),
    side: true,
    caption: loungeMovieCaption(movie),
    actions: html`${button({ label: t("Lounge pictures"), action: "go", kind: "ghost", iconName: "sparkle", data: { href: "/gallery/lounge" } })}
      ${movie.canDelete ? deleteMovieButton({ picture: movie.id }) : ""}`,
  } : {
    ...movie,
    alt: movie.topic || t("Highlight video"),
    share: { id: movie.pictureId || movie.id, topic: movie.topic, won: true, people: movie.people, page: `/gallery/${movie.gameId}` },
    side: true,
    caption: movieCaption(movie),
    actions: html`${button({ label: t("Open the game"), action: "go", kind: "ghost", iconName: "gallery", data: { href: `/gallery/${movie.gameId}` } })}
      ${movie.canDelete ? deleteMovieButton({ game: movie.gameId, round: movie.round }) : ""}`,
  }));
}

// Deletes a movie and keeps the picture it was made from: a game's winner video by its game and round (an admin, once the
// game is over), or the movie of a picture made in the Lounge (whoever made the picture, or an admin).
export function deleteMovieButton({ game = "", round = "", picture: lounge = "" }) {
  return button({ label: t("Delete movie"), action: "delete-movie", kind: "danger", iconName: "trash", busyKey: `delete-movie-${lounge || `${game}-${round}`}`,
    data: { game, round, picture: lounge } });
}

// A movie of a picture made in the Lounge: when, who painted it if a character did, what was asked and its description.
function loungeMovieCaption(movie) {
  return html`<div class="lb-cap">
      <p class="lb-cap__label">${icon("video")} ${t("Made in the Lounge")} · ${dateTime(movie.madeAt)}</p>
      ${movie.painter ? html`<p class="lb-cap__lounge">${icon("robot")}<span>${t("Painted by {name}", { name: movie.painter.name })}</span></p>` : ""}
      ${movie.painter && movie.request ? html`<p class="lb-cap__label">${t("Asked for")}</p><p class="lb-cap__asked">${movie.request}</p>` : ""}
      ${promptFold(movie.prompt)}
    </div>`;
}

function movieCaption(movie) {
  const author = movie.author;
  return html`<div class="lb-cap">
      <p class="lb-cap__label">${icon("video")} ${t("Round {number}", { number: movie.round })} · ${dateTime(movie.madeAt)}</p>
      <h2 class="lb-cap__topic">${movie.topic || t("No topic")}</h2>
      ${author ? html`<span class="lb-cap__author" style="--team:${author.color}">${avatar(author, "sm")}<strong>${author.name}</strong>${author.kind === "ai" ? tag(t("AI"), "ai") : ""}${tag(t("Winner"), "win")}</span>` : ""}
      <p class="hint">${t("Made from the winning picture of the round.")}</p>
      ${promptFold(movie.prompt)}
    </div>`;
}

// One round of a game: also used by the in-game "This game's gallery" sheet.
export function roundSection(game, round, byId) {
  const winners = round.winners.map((id) => byId.get(id)).filter(Boolean);
  const comments = [...round.votes.filter((v) => v.feedback), ...round.comments];
  return html`<section class="gal-round" data-key="gr-${round.number}">
      <header class="gal-round__head">
        <span class="gal-round__num led">${round.number}</span>
        <div><h2 class="gal-round__topic">${round.topic || t("No topic")}</h2>
          <p class="gal-round__meta">${icon(round.artStyleMode === "surprise" ? "dice" : "palette")} ${round.artStyleMode === "surprise"
            ? t("Style surprise: {name}", { name: round.artStyleName }) : round.artStyleName}${winners.length ? html` · ${icon("crown")} ${joinNames(winners.map((w) => w.name))}` : ""}</p></div>
      </header>
      <div class="grid-pics grid-pics--gallery">${round.submissions.map((sub, index) => picture(sub, {
        index, group: `gal-${round.number}`, winner: sub.isWinner, footer: picFoot(sub, byId),
      }))}</div>
      ${roundVideo(game, round, byId)}
      ${comments.length ? html`<details class="gal-round__talk"><summary>${icon("chat")} ${t("What they said ({count})", { count: comments.length })}</summary>
          <ul class="feed__list">${comments.map((item) => {
            const speaker = byId.get(item.voterId || item.observerId);
            const author = byId.get(item.authorId);
            if (!speaker) return "";
            return html`<li class="feed__item" style="--team:${speaker.color}">${avatar(speaker, "sm")}<div class="feed__body">
                <p class="feed__who">${feedWho(item, speaker, author)}</p>
                <p class="feed__text">${item.feedback}</p></div></li>`;
          })}</ul></details>` : ""}
    </section>`;
}

// A round's highlight video: to watch, still being made, or why it couldn't be made.
function roundVideo(game, round, byId) {
  const video = round.video;
  if (!video) return "";
  if (video.status === "ready") {
    const poster = round.submissions.find((sub) => sub.id === video.submissionId)?.displayUrl;
    return html`<div class="video-card"><h3 class="section-title">${icon("video")} ${t("Highlight video")}</h3>${videoPlayer(video.url, poster)}
        <div class="video-card__actions">${shareButton({ label: t("Share video"), action: "share-movie", data: { round: round.number } })}
          ${game.canDelete && !game.live ? deleteMovieButton({ game: game.id, round: round.number }) : ""}</div></div>`;
  }
  if (video.status === "failed") return html`<div class="video-card">${videoFailed(video.error)}</div>`;
  const author = byId.get(video.playerId);
  return html`<div class="video-card video-card--pending" role="status">
      <span class="video-card__icon">${icon("video")}</span>
      <div class="video-card__text"><strong>${author ? t("Making a highlight video of {name}'s picture", { name: author.name }) : t("Making a highlight video")}</strong>
        <p class="hint">${t("It takes a few minutes. It shows up here when it's ready.")}</p></div>
      ${spinner()}
    </div>`;
}

// Who said it and which picture they chose: an AI player's vote, or a commentator's pick.
function feedWho(item, speaker, author) {
  const values = { speaker: speaker.name, author: author?.name };
  if (item.observerId) {
    return author ? tm("<strong>{speaker}</strong> would have picked {author}", values) : tm("<strong>{speaker}</strong> would have picked a picture", values);
  }
  return author ? tm("<strong>{speaker}</strong> voted for {author}", values) : tm("<strong>{speaker}</strong> voted for a picture", values);
}

export function galleryDetailScreen() {
  const game = state.gameDetail;
  const id = state.route.params.id;
  if (!game || game.id !== id) {
    const content = state.gameMissing === id
      ? empty("gallery", t("Game not found"), t("It may have been deleted."), button({ label: t("Back to gallery"), action: "go", data: { href: "/gallery" } }))
      : html`<div class="center-pad">${spinner()}</div>`;
    return pageShell("gallery", content);
  }
  const byId = new Map(game.players.map((p) => [p.id, p]));
  const champs = game.champions.map((cid) => byId.get(cid)).filter(Boolean);
  const contestants = game.players.filter((p) => p.role === "contestant").sort((a, b) => b.score - a.score || b.votesReceived - a.votesReceived);
  const content = html`
    <a class="back-link" href="/gallery" data-link>${icon("back")} ${t("Gallery")}</a>
    <header class="gal-head">
      <p class="kicker">${dateTime(game.createdAt)} · ${statusLabel(game.status)}</p>
      <h1 class="page-title">${champs.length ? html`${icon("crown")} ${champs.length > 1 ? t("{names} share the crown", { names: joinNames(champs.map((c) => c.name)) })
        : t("{names} takes the crown", { names: champs[0].name })}` : t("Game recap")}</h1>
      <ul class="gal-head__players">${contestants.map((p) => html`<li style="--team:${p.color}">${avatar(p, "sm")}<span>${p.name}</span><strong>${tp("{count} win", "{count} wins", p.score)}</strong></li>`)}</ul>
    </header>
    ${game.rounds.filter((r) => r.submissions.length).map((round) => roundSection(game, round, byId))}
    ${game.chat.length ? html`<details class="gal-chat"><summary>${icon("chat")} ${tp("Chat transcript ({count} message)", "Chat transcript ({count} messages)", game.chat.filter((m) => !m.noResponse).length)}</summary>
        <ol class="gal-chat__log">${game.chat.filter((m) => !m.noResponse).map((m) => {
          const author = byId.get(m.playerId);
          return html`<li style="--team:${author?.color || "#9FB2DE"}"><strong>${m.authorName}</strong>${m.headline ? html`<em class="gal-chat__headline">${m.headline}</em>` : ""} ${m.text}</li>`;
        })}</ol></details>` : ""}
    ${game.canDelete ? html`<div class="danger-zone">${button({ label: t("Delete this game"), action: "delete-game", kind: "danger", iconName: "trash", busyKey: "delete-game", data: { id: game.id } })}</div>` : ""}
    ${lightbox()}`;
  return pageShell("gallery", content, { wide: true });
}

export function galleryLightboxItems(group) {
  const game = state.gameDetail;
  if (!game) return [];
  const number = Number(group.replace("gal-", ""));
  const round = game.rounds.find((r) => r.number === number);
  if (!round) return [];
  const byId = new Map(game.players.map((p) => [p.id, p]));
  return round.submissions.map((sub) => ({
    ...sub,
    share: { id: sub.id, topic: round.topic, won: sub.isWinner, people: realPeople(sub.people, game.players), page: `/gallery/${game.id}` },
    side: true,
    caption: pictureCaption(sub, byId.get(sub.playerId), {
      style: ["ai_preferred", "ai_theme", "choice"].includes(round.artStyleMode) ? sub.artStyleName : "",
      extra: votesLine(sub, byId),
    }),
    actions: pictureActions(game, round, sub),
  }));
}

// A round's highlight video, to share: with its winning picture as its poster. (The game's own screen has it too:
// `game` and `round` as the room's view gives them.)
export function movieToShare({ id, players }, { topic, video, submissions }) {
  if (video?.status !== "ready" || !video.url) return null;
  const picture = submissions.find((sub) => sub.id === video.submissionId) || {};
  return { id: `movie-${video.submissionId}`, videoUrl: video.url, imageUrl: picture.imageUrl, displayUrl: picture.displayUrl,
    share: { id: video.submissionId, topic, won: true, people: realPeople(picture.people, players), page: `/gallery/${id}` } };
}

// Everything on the game's page that can be shared: what a laptop's QR code opens on a phone (share.js).
export function gameShareItems() {
  const game = state.gameDetail;
  return (game?.rounds || []).flatMap((round) => [...galleryLightboxItems(`gal-${round.number}`), movieToShare(game, round)]).filter(Boolean);
}

// An admin can delete one picture of a game that's over (and in the picture viewer only, where it's seen first).
function pictureActions(game, round, sub) {
  if (!game.canDelete || game.live) return "";
  return button({ label: t("Delete picture"), action: "delete-picture", kind: "danger", iconName: "trash", busyKey: `delete-picture-${sub.id}`,
    data: { game: game.id, id: sub.id, video: round.video?.submissionId === sub.id ? "1" : "" } });
}

registerActions({
  "movies-more": () => busy("movies-more", () => loadMovies({ more: true })),
  "share-movie": (el) => {
    const game = state.gameDetail;
    const round = game?.rounds.find((item) => String(item.number) === el.dataset.round);
    if (round) openShare(movieToShare(game, round));
  },
  // The viewer stays open on the next picture of the round, so several can go one after another.
  "delete-picture": async (el) => {
    const question = el.dataset.video ? t("Delete this picture and its highlight video? This can't be undone.")
      : t("Delete this picture? This can't be undone.");
    if (!window.confirm(question)) return;
    const { game, id } = el.dataset;
    await busy(`delete-picture-${id}`, async () => {
      await api.del(`/api/games/${encodeURIComponent(game)}/pictures/${encodeURIComponent(id)}`);
      update((s) => {
        const round = s.gameDetail?.id === game ? s.gameDetail.rounds.find((r) => r.submissions.some((sub) => sub.id === id)) : null;
        if (round) {
          round.submissions = round.submissions.filter((sub) => sub.id !== id);
          if (round.video?.submissionId === id) round.video = null;
        }
        if (s.ui.lightbox && !round?.submissions.length) s.ui.lightbox = null;
      });
      toast(t("Picture deleted."));
    });
  },
  // The movie goes, its picture stays. The viewer closes: the next movie would start playing by itself. One opened from
  // its picture goes back to that.
  "delete-movie": async (el) => {
    if (!window.confirm(t("Delete this movie? The picture it was made from stays. This can't be undone."))) return;
    const { game, round, picture: id } = el.dataset;
    await busy(`delete-movie-${id || `${game}-${round}`}`, async () => {
      const left = await api.del(id ? `/api/lounge/pictures/${encodeURIComponent(id)}/movie`
        : `/api/games/${encodeURIComponent(game)}/rounds/${encodeURIComponent(round)}/movie`);
      const gone = (movie) => (id ? movie.source === "lounge" && movie.id === id : movie.gameId === game && String(movie.round) === round);
      update((s) => {
        if (s.movies?.movies.some(gone)) s.movies = { total: Math.max(0, s.movies.total - 1), movies: s.movies.movies.filter((movie) => !gone(movie)) };
        const shown = !id && s.gameDetail?.id === game ? s.gameDetail.rounds.find((item) => String(item.number) === round) : null;
        if (shown) shown.video = null;
        for (const list of id ? [s.loungeGallery?.pictures, s.lounge?.pictures] : []) {
          const at = list?.findIndex((item) => item.id === id) ?? -1;
          if (at >= 0) list[at] = { ...list[at], ...left, mine: list[at].mine };
        }
        s.ui.lightbox = s.ui.lightbox?.back ? { ...s.ui.lightbox.back, full: false } : null;
      });
      toast(t("Movie deleted."));
    });
  },
  "delete-game": async (el) => {
    if (!window.confirm(t("Delete this game and all its pictures? This can't be undone."))) return;
    await busy("delete-game", async () => {
      await api.del(`/api/games/${el.dataset.id}`);
      update((s) => { s.games = null; });
      hooks.navigate("/gallery");
    });
  },
});
