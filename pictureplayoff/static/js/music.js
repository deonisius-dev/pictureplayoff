// Music for the pictures (the lobby's Music). In a game with music, every picture gets a soundtrack of its own
// (ElevenLabs), and it plays by itself while its picture is open in the picture viewer, from the vote on: the
// ballot's once the whole round's music is in, the results, the final reel, a picture in the chat, and any picture
// in the Gallery that has music, whatever its game is like now. Your own picture's music waits for the vote too (the
// server gives no picture's music before it), and the slideshow while players wait stays quiet. The viewer's music
// button pauses it, and it stays paused from picture to picture until it's played again or the viewer closes. The
// speaker button mutes it, as it mutes every sound (lib/fx.js: musicOn).
//
// During the vote, the host's Play all with music shows the ballot full screen on every player's screen at once, and
// on the big screen (the viewer's "playback" group): one picture after another, each with its music, and back to the
// ballot after the last one, to vote. The server keeps where the show is (the round's `playback`), and every screen
// follows it. Only one of the host's pages plays the music, so the room hears it once: the one that pressed a control
// last (the show's `conductor`). That page says when a picture's music ends (the next picture comes up everywhere; a
// picture without music stays QUIET_MS), and when the host pauses it, plays it again, steps to another picture or
// ends it. Nobody else can step through it or close it: the host runs the show.
//
// One audio element plays the music. Where it can, it starts during the tap that opened the picture (main.js calls
// followMusic right after each tap, key and swipe): an iPhone lets a page play sound by itself only through an element
// that played during a tap. While an AI voice is read aloud on this device (voices.js), the music gets quieter under
// it, or, where the browser can't make a sound quieter (an iPhone), waits until the line is over.
import { api } from "./lib/api.js";
import { musicOn } from "./lib/fx.js";
import { cls, html } from "./lib/html.js";
import { t } from "./lib/i18n.js";
import { icon } from "./lib/icons.js";
import { applyRoom, hooks, registerActions, render, state, toast, update } from "./state.js";

export const QUIET_MS = 8000; // the playback stays this long on a picture without music
const DUCKED = 0.22; // the music's volume under a voice

const player = typeof Audio === "function" ? new Audio() : null;
// Whether this browser lets a page make a sound quieter (an iPhone's volume belongs to its buttons alone).
const canDuck = (() => {
  if (!player) return false;
  const probe = new Audio();
  probe.volume = 0.5;
  return Math.abs(probe.volume - 0.5) < 0.01;
})();

let url = ""; // the music loaded now
let viewer = null; // the viewer it plays in (state.ui.lightbox): one opened anew plays by itself again
let count = 0; // how many pictures the viewer has
let paused = false; // paused with its button (or the system's media controls): it stays quiet until played again
let held = false; // waiting for a voice line here to end (no quieter music on this device)
let shownId = null; // the picture on screen
let shownAt = 0; // when the playback came to it (a picture without music stays QUIET_MS)
let quietSpent = 0; // how long a picture without music had been shown when the playback was paused
let quietFrom = 0; // and how long it had been shown when its line was last drawn anew
let seq = 0; // each time the music starts or goes on: the playback's line is drawn anew from where it is

// ------------------------------------------------------------------ state
// What the viewer shows: { url, status, duration, seq, at } (status: "loading", "playing", "paused", "blocked" when
// the browser wants a tap first, or "ended"; `at`: where the music was when it last started or went on).
function setStatus(status, { going = false } = {}) {
  if (going) seq += 1;
  update((s) => {
    const before = s.ui.music;
    s.ui.music = status && url ? {
      url, status, duration: Number.isFinite(player.duration) ? player.duration : 0, seq,
      at: going || !before || before.url !== url ? player.currentTime || 0 : before.at,
    } : null;
  });
}

const statusOf = (item) => (item?.musicUrl && state.ui.music?.url === item.musicUrl ? state.ui.music.status : "");
const voiceBusy = () => ["loading", "playing"].includes(state.ui.voice?.status);
const inPlayback = () => state.ui.lightbox?.group === "playback";

// ------------------------------------------------------- the host's show
// This page, as the one of the host's pages that plays the show's music.
const PAGE = Math.random().toString(36).slice(2, 12);
let sending = 0; // this page's controls of the show the server hasn't answered yet: until then, this page leads
let requests = Promise.resolve(); // they go one after another, in the order they were pressed

// The show on everyone's screen, while the vote is on.
export function sharedPlayback(room = state.room) {
  return room?.phase === "voting" ? room.round?.playback || null : null;
}

// The host's game page runs the show (the big screen only shows it).
const hostControls = (room = state.room) => state.route.name === "room" && Boolean(room?.me?.isHost);

// Whether this page plays the show's music: the host's page that pressed a control last.
export function conducting(room = state.room) {
  return hostControls(room) && (sending > 0 || sharedPlayback(room)?.conductor === PAGE);
}

function send(op, extra = {}) {
  const code = state.room?.code;
  if (!code) return;
  sending += 1;
  requests = requests.then(async () => {
    try {
      const body = { op, page: PAGE, playbackId: sharedPlayback()?.id || "", ...extra };
      const view = await api.post(`/api/rooms/${encodeURIComponent(code)}/playback`, body);
      sending -= 1; // first, so the answer's view is followed
      applyRoom(view);
    } catch (error) {
      sending -= 1;
      toast(error.message || t("Something went wrong."), "error");
      if (state.room) followPlayback(null, state.room); // back to where the server says the show is
      hooks.followMusic();
      render();
    }
  });
}

// Every room view: every player's screen (and the big screen) shows the show the host runs, on the same picture, and
// goes back to the ballot when it's over. The host's page leads while its own controls are on their way.
export function followPlayback(previous, room) {
  if (!["room", "watch"].includes(state.route.name) || state.route.params.code !== room.code || sending) return;
  const show = sharedPlayback(room);
  const box = state.ui.lightbox;
  if (show) {
    if (box?.group === "playback" && (!box.show || box.show === show.id)) {
      box.show = show.id;
      box.index = show.index;
      return;
    }
    Object.assign(state.ui, { sheet: null, menuOpen: false, chatOpen: false, langOpen: false });
    state.ui.lightbox = { group: "playback", index: show.index, full: false, show: show.id };
    return;
  }
  if (box?.group !== "playback") return;
  hooks.closeLightbox(); // out of browser full screen too
  const before = previous?.round?.playback;
  if (before) votingReminder(before.index >= before.count - 1);
}

// Back on the ballot after the show: what to do now.
function votingReminder(sawEvery) {
  const room = state.room;
  const round = room?.round;
  if (room?.phase !== "voting" || !round?.voterIds?.includes(room.me?.id) || round.myVote) return;
  toast(sawEvery ? t("That was every picture. Now vote for your favorite!") : t("Now vote for your favorite!"));
}

// The host's arrows and swipes (main.js): another picture, for everyone. Past the last one, the show is over.
export function stepPlayback(delta) {
  if (!hostControls() || !inPlayback()) return;
  const target = (state.ui.lightbox.index || 0) + delta;
  if (target < 0) return;
  if (target >= count) {
    stopPlayback();
    return;
  }
  paused = false;
  send("go", { index: target }); // this page plays the music from now
  update((s) => { s.ui.lightbox.index = target; });
}

// The host's close button and Esc: the show ends for everyone, back to the ballot.
export function stopPlayback() {
  if (!hostControls() || !inPlayback()) return;
  send("stop");
  hooks.closeLightbox();
}

// --------------------------------------------------------------- playing
// After every render and room view, and right after every tap, key and swipe: the picture open in the viewer (or
// none), the viewer itself and how many pictures it has. The picture's music plays, and any other stops; in the
// host's show, only on the page that plays it.
export function followMusic(item, box, total = 0) {
  if (!player) return;
  player.muted = !musicOn(); // the speaker button mutes the music too (the show goes on, quietly)
  if (box !== viewer) {
    viewer = box;
    paused = false; // a viewer opened anew plays by itself
  }
  count = total;
  const id = box ? item?.id || null : null;
  if (id !== shownId) {
    shownId = id;
    shownAt = Date.now();
    quietSpent = 0;
    quietFrom = 0;
    // The other screens draw the line of a picture without music too.
    if (box?.group === "playback" && conducting() && !item?.musicUrl) {
      send("play", { index: box.index || 0, elapsed: 0, duration: QUIET_MS / 1000 });
    }
  }
  const quiet = box?.group === "show" || (box?.group === "playback" && !conducting());
  const wanted = box && !quiet && item?.musicUrl ? item.musicUrl : "";
  if (wanted !== url) {
    if (wanted) start(wanted);
    else stop();
    return;
  }
  duck();
}

function start(next) {
  url = next;
  held = false;
  player.src = next;
  player.volume = 1;
  if (paused) return setStatus("paused");
  if (!canDuck && voiceBusy()) {
    held = true; // it starts once the voice line is over
    return setStatus("loading");
  }
  play();
}

function play() {
  const playing = url;
  setStatus("loading");
  player.play()?.catch((error) => {
    if (url !== playing) return; // another picture's music by now
    if (error?.name === "NotAllowedError") setStatus("blocked"); // its button plays it
    else if (error?.name !== "AbortError") setStatus("");
  });
}

function stop() {
  url = "";
  held = false;
  if (!player.paused) player.pause();
  if (player.getAttribute("src")) {
    player.removeAttribute("src");
    player.load(); // and stop loading it
  }
  setStatus("");
}

// Under an AI voice the music gets quieter, or waits (an iPhone).
function duck() {
  if (!url) return;
  const voice = voiceBusy();
  if (canDuck) {
    player.volume = voice ? DUCKED : 1;
    return;
  }
  if (voice && !player.paused && !held) {
    held = true;
    player.pause();
  } else if (!voice && held && !paused) {
    held = false;
    play();
  }
}

// The music button, a tap on the picture in the host's show, and Space: pause, or play (from the start once it's
// over).
function toggle() {
  if (!player) return;
  if (inPlayback()) {
    togglePlayback();
    return;
  }
  if (!url) return;
  const status = state.ui.music?.status;
  if (status === "playing" || status === "loading" || held) {
    paused = true;
    held = false;
    player.pause();
    setStatus("paused");
    return;
  }
  paused = false;
  if (player.ended) player.currentTime = 0;
  play();
}

// The host's show: pause it, or play it again, for everyone. Another of the host's pages (or this one after a reload)
// takes the music over, from the start of the picture on screen. A picture without music stops or goes on too.
function togglePlayback() {
  if (!hostControls()) return;
  const index = state.ui.lightbox.index || 0;
  if (!conducting()) {
    paused = false;
    shownAt = Date.now(); // a picture without music stays its whole time from here
    quietSpent = 0;
    quietFrom = 0;
    send("play", { index, elapsed: 0 }); // the music plays here now (main.js starts it during this tap)
    if (url && player.ended) player.currentTime = 0;
    return;
  }
  if (!url) {
    if (paused) {
      shownAt = Date.now() - quietSpent;
      quietFrom = quietSpent;
    } else {
      quietSpent = Date.now() - shownAt;
    }
    paused = !paused;
    send(paused ? "pause" : "play", { index, elapsed: (Date.now() - shownAt) / 1000, duration: QUIET_MS / 1000 });
    update();
    return;
  }
  const status = state.ui.music?.status;
  if (status === "playing" || status === "loading" || held) {
    paused = true;
    held = false;
    player.pause(); // its pause event tells the others
    setStatus("paused");
    return;
  }
  paused = false;
  if (player.ended) player.currentTime = 0;
  play(); // its playing event tells the others
}

// Where the music of the picture open in the viewer is, for the camera moves over it (motion.js): { time, going,
// duration, shared } in seconds. On this page's own player, or, on a screen that only shows the host's Play all with
// music, where the host's device says it is (counted on, on this device's clock, since the view came; going only once
// that device has said its music plays). Null where this picture's music plays nowhere this page follows.
export function musicClock(item) {
  if (!player || !item?.musicUrl) return null;
  const box = state.ui.lightbox;
  const show = sharedPlayback();
  if (box?.group === "playback" && show && !conducting()) {
    if (show.index !== (box.index || 0)) return null;
    const going = !show.paused && show.durationMs > 0;
    const since = going ? Date.now() - (state.room.receivedAt || Date.now()) : 0;
    return { time: (show.elapsedMs + since) / 1000, going, duration: show.durationMs / 1000, shared: true };
  }
  if (url !== item.musicUrl) return null;
  const going = !player.paused && !player.ended && player.readyState >= 3 && state.ui.music?.status === "playing";
  return {
    time: player.currentTime || 0, going, duration: Number.isFinite(player.duration) ? player.duration : 0, shared: false,
  };
}

// The page playing the show's music says where it is: playing (how far, and how long the music is) or paused.
function report(op) {
  if (!inPlayback() || !conducting()) return;
  const duration = Number.isFinite(player.duration) && player.duration > 0 ? player.duration : undefined;
  send(op, { index: state.ui.lightbox.index || 0, elapsed: player.currentTime || 0, duration });
}

// The show goes on to the next picture, for everyone, and after the last one, back to the ballot.
function advance() {
  if (!inPlayback() || !conducting()) return;
  const index = state.ui.lightbox.index || 0;
  paused = false;
  send("next", { index });
  if (index >= count - 1) {
    hooks.closeLightbox();
    votingReminder(true);
    return;
  }
  update((s) => { s.ui.lightbox.index = index + 1; });
  hooks.followMusic(); // its music starts now, even on a page in the background (it isn't drawn there)
}

if (player) {
  player.preload = "auto";
  player.addEventListener("playing", () => {
    if (!url) return;
    held = false;
    paused = false;
    setStatus("playing", { going: true });
    report("play");
  });
  player.addEventListener("loadedmetadata", () => {
    if (url && state.ui.music) setStatus(state.ui.music.status); // the playback's line knows how long it is now
  });
  player.addEventListener("ended", () => {
    if (!url) return;
    setStatus("ended");
    advance();
  });
  player.addEventListener("error", () => {
    if (!url || !player.getAttribute("src")) return;
    setStatus("");
    advance(); // in the show, nothing to wait for
  });
  // Paused outside the page (a media key, headphones taken off), or by the system for a voice line: like its button,
  // or as if it waited for the line. (The page's own pauses say so first.) In the show, everyone's screen pauses.
  player.addEventListener("pause", () => {
    if (!url || player.ended) return;
    if (!paused && !held && voiceBusy()) {
      held = true;
      return;
    }
    if (!held && !paused) {
      paused = true;
      setStatus("paused");
    }
    if (paused) report("pause");
  });
}

// A picture without music in the show stays QUIET_MS (paused: until it's played again), on the page playing it.
setInterval(() => {
  if (!inPlayback() || url || paused || !conducting()) return;
  if (Date.now() - shownAt >= QUIET_MS) advance();
}, 250);

// ---------------------------------------------------------------- markup
// The picture viewer's music button (a picture with music), or a note while its music is being composed, or until
// the vote, when it plays. With the sound off, it says so, and turns it on.
export function musicButton(item) {
  if (!item?.musicUrl) {
    if (item?.musicStatus === "composing") {
      return html`<span class="lightbox__composing" data-key="lb-composing"><span class="spinner" aria-hidden="true"></span>${t("Composing its music")}</span>`;
    }
    return item?.musicStatus === "ready"
      ? html`<span class="lightbox__composing" data-key="lb-later">${icon("music")}${t("Its music plays once voting starts")}</span>` : "";
  }
  if (!musicOn()) return mutedButton();
  const status = statusOf(item);
  const on = status === "playing" || status === "loading";
  const label = on ? t("Pause the music") : t("Play the music");
  return html`<button type="button" class="${cls("btn btn--ghost lightbox__music", on && "is-on")}" data-action="music-toggle"
      aria-pressed="${String(on)}" title="${label}" data-key="lb-music">
      ${status === "loading" ? html`<span class="spinner" aria-hidden="true"></span>` : icon(on ? "pause" : "music")}<span>${on ? t("Pause") : t("Music")}</span>
    </button>`;
}

// The sound is off on this device (the speaker button): the music plays muted. A tap turns the sound back on.
export function mutedButton() {
  return html`<button type="button" class="btn btn--ghost lightbox__music is-muted" data-action="toggle-sound"
      title="${t("Turn sounds on")}" data-key="lb-muted">${icon("mute")}<span>${t("Muted")}</span></button>`;
}

// Whether the show is going on (its button says Pause), or paused. On a screen that only shows it, as the host's
// device says; on the host's page that doesn't play its music, it's for that page to play.
export function playbackGoing(item) {
  const show = sharedPlayback();
  if (show && !conducting()) return hostControls() ? false : !show.paused;
  if (!item?.musicUrl) return !paused;
  const status = statusOf(item);
  return status === "playing" || status === "loading";
}

// The playback's line under its top bar: it fills while the music plays, or while a picture without music stays.
// It's drawn anew each time the music starts or goes on, from where it is, and only then: a line whose start moved
// while it runs would jump ahead. A screen that only shows the show draws it from what the host's device says.
export function musicProgress(item) {
  const show = sharedPlayback();
  if (show && !conducting()) return sharedProgress(show);
  const music = state.ui.music;
  if (item?.musicUrl) {
    if (!music || music.url !== item.musicUrl || !music.duration) return "";
    const at = Math.min(music.at || 0, music.duration);
    return html`<span class="lightbox__progress" aria-hidden="true"><span class="${cls("lightbox__progress-fill", music.status !== "playing" && "is-paused")}"
        data-key="pb-bar-${music.seq}" style="animation-duration:${music.duration.toFixed(2)}s;animation-delay:-${at.toFixed(2)}s"></span></span>`;
  }
  return html`<span class="lightbox__progress" aria-hidden="true"><span class="${cls("lightbox__progress-fill", paused && "is-paused")}"
      data-key="pb-quiet-${shownId}-${shownAt}" style="animation-duration:${QUIET_MS}ms;animation-delay:-${quietFrom}ms"></span></span>`;
}

// The show's line on a screen that doesn't play it: counted on this device's clock from when the view came (a device
// whose clock is off still draws it right), and drawn anew only when its start moves.
function sharedProgress(show) {
  if (!show.durationMs) return "";
  const elapsed = Math.min(show.elapsedMs + (show.paused ? 0 : Date.now() - (state.room.receivedAt || Date.now())), show.durationMs);
  const start = Math.round((Date.now() - elapsed) / 500);
  return html`<span class="lightbox__progress" aria-hidden="true"><span class="${cls("lightbox__progress-fill", show.paused && "is-paused")}"
      data-key="pb-show-${show.id}-${show.index}-${show.paused ? `p${show.elapsedMs}` : start}"
      style="animation-duration:${show.durationMs}ms;animation-delay:-${Math.round(elapsed)}ms"></span></span>`;
}

// The top of the show for everyone but the host: where it is, and where its music plays.
export function playbackNote(room = state.room) {
  const show = sharedPlayback(room);
  const host = room?.players?.find((p) => p.isHost);
  return html`${show?.paused ? html`<span class="lightbox__paused" data-key="pb-paused">${icon("pause")} ${t("Paused")}</span>` : ""}
    ${host ? html`<span class="lightbox__where" data-key="pb-where">${icon("music")} ${t("The music plays on {name}'s device", { name: host.name })}</span>` : ""}`;
}

export { hostControls };

// ---------------------------------------------------------------- actions
registerActions({
  "music-toggle": () => toggle(),
  // The host's Play all with music: the ballot full screen on every player's screen, from its first picture. Its
  // music plays here, from this tap (see followMusic).
  "play-all-music": () => {
    if (!hostControls()) return;
    paused = false;
    send("start");
    update((s) => {
      s.ui.playedShow = s.room?.round?.id || null; // its button stops pulsing for the rest of the round
      s.ui.sheet = null;
      s.ui.menuOpen = false;
      s.ui.chatOpen = false;
      s.ui.lightbox = { group: "playback", index: 0, full: false };
    });
    const root = document.documentElement;
    if (!document.fullscreenElement && root.requestFullscreen) root.requestFullscreen().catch(() => {});
  },
  "playback-stop": () => stopPlayback(),
  "music-pending": () => toast(t("The music is still being composed. Play all with music works once it's in.")),
});

// Space pauses and plays the music in the viewer, and the host's show (a button that has the keyboard keeps Space).
export function musicKey(event) {
  if (event.key !== " " || !state.ui.lightbox || (!url && !inPlayback())) return false;
  if (event.target.closest?.("button, a, input, textarea, select")) return false;
  event.preventDefault();
  toggle();
  return true;
}
