// No room for another voice: the ElevenLabs account keeps only so many voices, and PicturePlayoff never deletes one
// by itself to make room. When a voice can't be made (Create voice, a recording to clone, a game with AI voices
// starting), the server answers 409 with `voiceRoom` (library.VoiceRoomNeeded), and this sheet asks which
// characters' voices may go: each one deleted makes room, and then whatever was waiting is tried again. It also
// says that a bigger ElevenLabs plan keeps more voices.
import { avatar, button, notice, sheetFrame, joinNames } from "../components.js";
import { api } from "../lib/api.js";
import { html } from "../lib/html.js";
import { longDate, t, tp } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { busy, openSheet, registerActions, state } from "../state.js";

// What to try again once there's room, by kind: each screen registers its own ("voice" on the AI characters page,
// "start" in the lobby, "lounge-invite" and "lounge-option" in the Lounge), and gets the sheet's `retry` back, plus
// `skip` for Start (or Go on) without these voices.
const retries = {};
export function onVoiceRoom(kind, retry) {
  retries[kind] = retry;
}

// An error from the server: when it's a full voice account, the sheet opens (over `back`, the sheet to return to)
// and this says true; anything else is the caller's to show.
export function askForVoiceRoom(error, retry, back = null) {
  const room = error?.data?.voiceRoom;
  if (!room) return false;
  openSheet({ type: "voice-room", room, message: error.message, retry, back });
  return true;
}

// "2026-11-27T18:00:00.000Z" as the day it was on this device.
function localDay(stamp) {
  const when = new Date(stamp);
  if (Number.isNaN(when.getTime())) return "";
  const pad = (number) => String(number).padStart(2, "0");
  return `${when.getFullYear()}-${pad(when.getMonth() + 1)}-${pad(when.getDate())}`;
}

function choiceRow(choice) {
  const day = choice.lastUsedAt ? localDay(choice.lastUsedAt) : "";
  const details = [day ? t("Last played {date}", { date: longDate(day) }) : t("Not played yet"), choice.cloned ? t("Cloned from a recording") : ""]
    .filter(Boolean).join(" · ");
  return html`<li class="voice-room__row" data-key="vr-${choice.id}">
      ${avatar({ name: choice.name, avatarUrl: choice.portraitUrl, color: "#7C9CFF" })}
      <span class="voice-room__who"><strong>${choice.name}</strong><small>${details}</small></span>
      ${button({ label: t("Delete voice"), action: "voice-room-delete", kind: "ghost", iconName: "trash", busyKey: `voice-room-${choice.id}`,
        data: { id: choice.id } })}
    </li>`;
}

export function voiceRoomSheet(sheet) {
  const room = sheet.room;
  const starting = sheet.retry?.kind === "start";
  const goingOn = starting || Boolean(sheet.retry?.skipLabel); // the Lounge: its characters can come without a voice
  const deleting = room.choices.some((choice) => state.ui.busy[`voice-room-${choice.id}`]);
  return sheetFrame({
    title: t("No room for another voice"),
    body: html`<p class="sheet__lead">${sheet.message}</p>
      ${room.waiting.length ? html`<p>${tp("Waiting for a voice: {names}", "Waiting for voices: {names}", room.waiting.length, { names: joinNames(room.waiting) })}</p>` : ""}
      ${room.limit ? html`<p class="hint">${tp("Your ElevenLabs plan keeps {count} voice, and the account has {used} now.", "Your ElevenLabs plan keeps {count} voices, and the account has {used} now.", room.limit, { used: room.used })}</p>` : ""}
      ${room.choices.length ? html`<ul class="voice-room">${room.choices.map(choiceRow)}</ul>
          <p class="hint">${t("A character whose voice goes gets a new one the next time they need it: designed again from the same description, or cloned again from their recording.")}</p>`
        : notice("warn", t("None of the voices in the account can go from here: they belong to characters in an open game, or PicturePlayoff didn't make them. Delete one in your ElevenLabs account, or upgrade your plan."))}
      <div class="voice-room__plan">
        <p>${icon("sparkle")} <span>${t("Want room for more voices? A bigger ElevenLabs plan keeps more of them: one voice for each AI character takes at least the Starter plan.")}</span></p>
        <a class="text-btn" href="${room.plansUrl}" target="_blank" rel="noopener noreferrer">${icon("link")} ${t("See ElevenLabs plans")}</a>
      </div>`,
    foot: goingOn
      ? html`${button({ label: starting ? t("Start without these voices") : t("Go on without these voices"), action: "voice-room-skip", kind: "ghost",
          busyKey: starting ? "start" : "lounge-option", disabled: deleting })}
        ${button({ label: t("Cancel"), action: "close-sheet", kind: "ghost" })}`
      : button({ label: t("Cancel"), action: "close-sheet", kind: "ghost" }),
  });
}

registerActions({
  // One voice goes; then whatever was waiting is tried again, which opens this sheet again if it still needs room.
  "voice-room-delete": async (el) => {
    const sheet = state.ui.sheet;
    if (sheet?.type !== "voice-room") return;
    await busy(`voice-room-${el.dataset.id}`, async () => {
      await api.del(`/api/characters/${el.dataset.id}/voice`);
      await retries[sheet.retry?.kind]?.(sheet.retry);
    });
  },
  // In the lobby: start the game anyway, and the AI players there's no room for play without a voice.
  "voice-room-skip": () => {
    const sheet = state.ui.sheet;
    if (sheet?.type !== "voice-room") return undefined;
    return retries[sheet.retry?.kind]?.({ ...sheet.retry, skip: true });
  },
});
