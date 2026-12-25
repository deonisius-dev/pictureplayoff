// The game server has stopped (Settings → About, the game's window, Ctrl+C, an update): every open page says so
// instead of looking stuck. It keeps asking for the server in the background, and loads afresh once it runs again
// (main.js), with the new version's files after an update.
import { logoMark } from "../components.js";
import { html } from "../lib/html.js";
import { t } from "../lib/i18n.js";
import { state } from "../state.js";

export function stoppedScreen() {
  return html`<main class="stopped" id="main" data-key="stopped" role="status">
      ${logoMark(88)}
      <h1 class="stopped__title">${t("PicturePlayoff has stopped")}</h1>
      <p class="stopped__text">${state.boot?.isLocal
        ? t("Start it again to keep playing. This page comes back by itself.")
        : t("It was stopped on the computer that runs it. This page comes back by itself once it runs again.")}</p>
    </main>`;
}
