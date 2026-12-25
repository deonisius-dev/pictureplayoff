// The Art page: every art style a round can be painted in, and custom styles made with AI.
import { allStyles, button, findStyle, lightbox, notice, sheetFrame, spinner, styleBrowser, styleWorking } from "../components.js";
import { api } from "../lib/api.js";
import { html } from "../lib/html.js";
import { lang, t, tc } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { busy, draft, hooks, openSheet, registerActions, setDraft, state, toast, update } from "../state.js";
import { pageShell } from "./home.js";

const wideScreen = () => window.matchMedia("(min-width: 900px)").matches;

// On a laptop the right side always shows a style: the one in the address, else the first in the list.
function selectedId() {
  const id = state.route.params.id;
  if (id) return id;
  if (!wideScreen()) return null;
  const theme = (state.artStyles || []).find((item) => item.styles.length);
  const first = theme?.styles.slice().sort((a, b) => String(a.name).localeCompare(String(b.name), lang()))[0];
  return first?.id || null;
}

// What a style offers on the Art page: create a picture in it (in the Lounge), once it can paint.
function styleOptions(style) {
  const create = style.usable === false ? "" : button({ label: t("Create a picture in this style"), action: "lounge-open-style", iconName: "sparkle", data: { id: style.id } });
  return { ...customDetail(style), primary: create };
}

// A custom style: what the person asked for, how it's coming along, and what they can do with it.
function customDetail(style) {
  if (!style.custom) return {};
  const working = styleWorking(style);
  const busyKey = `style-${style.id}`;
  const notes = html`${style.notes ? html`<p class="style-detail__notes"><strong>${t("Your description")}</strong> ${style.notes}</p>` : ""}
    ${working ? notice("info", html`${style.statusDetail || t("Getting ready")}… ${t("this takes about a minute.")}`) : ""}
    ${style.status === "error" ? notice("error", style.error || t("Something went wrong."),
      html` ${button({ label: t("Try again"), action: "style-retry", kind: "ghost", busyKey, data: { id: style.id } })}`) : ""}
    ${style.status !== "error" && style.error && !working ? notice("warn", style.error) : ""}`;
  const actions = html`${style.usable ? button({ label: t("New example picture"), action: "style-repaint", kind: "ghost", iconName: "refresh",
      busyKey, disabled: working, data: { id: style.id } }) : ""}
    <button type="button" class="btn btn--danger" data-action="style-delete" data-id="${style.id}">${icon("trash")}<span>${t("Delete")}</span></button>`;
  return { notes, actions };
}

function artContent() {
  return html`<div class="page-head">
      <div><h1 class="page-title">${t("Art styles")}</h1>
      <p class="page-lead">${t("Every style a round can be painted in. Pick one to see what it looks like, or create your own with AI.")}</p></div>
      <div class="row row--wrap page-head__actions">
        ${button({ label: t("Open the Lounge"), action: "go", kind: "ghost", iconName: "sparkle", data: { href: "/lounge" } })}
        ${button({ label: t("Create a style"), action: "new-style", iconName: "plus" })}
      </div>
    </div>
    ${state.artStyles === null ? html`<div class="center-pad">${spinner()}</div>` : styleBrowser({
      purpose: "browse",
      selected: selectedId(),
      detail: Boolean(state.route.params.id),
      rowAction: "art-open",
      back: html`<a class="text-btn style-browser__back" href="/art" data-link>${icon("back")} ${t("All styles")}</a>`,
      detailOptions: styleOptions,
    })}
    ${styleForm()}
    ${lightbox()}`;
}

export function artScreen() {
  return pageShell("art", artContent(), { wide: true });
}

function styleForm() {
  if (state.ui.sheet?.type !== "style-form") return "";
  return styleFormSheet();
}

// The form for a new art style: here, and in the Lounge (where the characters say what they think of it). `submit` is
// the action that creates it, `name` and `notes` the drafts its two fields keep, and `extra` goes under the hint.
export function styleFormSheet({ submit = "save-style", title = t("New art style"), name = "styleName", notes = "styleDescription", extra = "" } = {}) {
  return sheetFrame({
    title,
    body: html`<form class="stack" data-submit="${submit}">
        <label class="field"><span class="field__label">${tc("art style", "Name")}</span>
          <input class="input" name="name" maxlength="60" required value="${draft(name)}" data-bind="${name}" placeholder="${t("e.g. Neon noir, Claymation, Moomin comics")}" autofocus></label>
        <label class="field"><span class="field__label">${t("Description")} <span class="field__hint">${t("Optional. Famous styles work fine on their own.")}</span></span>
          <textarea class="textarea" name="description" rows="3" maxlength="600" data-bind="${notes}" placeholder="${t("e.g. rainy city nights in glowing pinks and teals")}">${draft(notes)}</textarea></label>
        <p class="hint">${t("AI writes the style and paints an example picture. It takes about a minute. Write the name in the language the description should be in.")}</p>
        ${extra}
      </form>`,
    foot: button({ label: t("Create style"), action: submit, busyKey: submit, block: true }),
  });
}

async function styleCall(id, path, method = "post") {
  await busy(`style-${id}`, async () => {
    await (method === "del" ? api.del(`/api/art-styles/${id}${path}`) : api.post(`/api/art-styles/${id}${path}`, {}));
    await hooks.loadArtStyles(true);
  });
}

registerActions({
  // On a laptop the list stays where it is (the address changes, the page doesn't); on a phone the style
  // opens on its own screen, so Back returns to the list.
  "art-open": (el) => {
    const path = `/art/${encodeURIComponent(el.dataset.id)}`;
    if (!wideScreen()) return hooks.navigate(path);
    window.history.replaceState({}, "", path);
    update((s) => { s.route = { name: "art", params: { id: el.dataset.id } }; });
  },
  // The theme dropdown (Art page and pickers).
  "style-theme": (el) => update((s) => { s.ui.styleFilter.theme = el.value || "all"; }),
  // "See the prompt" under a style: the instructions the image model gets, fetched the first time.
  "style-prompt": async (el) => {
    const id = el.dataset.id;
    if (state.ui.promptOpen === id) return update((s) => { s.ui.promptOpen = null; });
    update((s) => { s.ui.promptOpen = id; });
    if (id.startsWith("mode:") || state.stylePrompts[id] !== undefined) return;
    try {
      const data = await api.get(`/api/art-styles/${encodeURIComponent(id)}/prompt`);
      update((s) => { s.stylePrompts[id] = data.prompt; });
    } catch (error) {
      update((s) => { s.ui.promptOpen = null; });
      toast(error.message, "error");
    }
  },
  "new-style": () => {
    update(() => { setDraft("styleName", ""); setDraft("styleDescription", ""); });
    openSheet({ type: "style-form" });
  },
  "save-style": async () => {
    const name = draft("styleName").trim();
    if (!name) return toast(t("Give the art style a name."), "error");
    await busy("save-style", async () => {
      const style = await api.post("/api/art-styles", { name, description: draft("styleDescription") });
      update((s) => {
        s.ui.sheet = null;
        s.ui.styleFilter = { theme: "custom", query: "" };
      });
      await hooks.loadArtStyles(true);
      hooks.navigate(`/art/${encodeURIComponent(style.id)}`);
      toast(t("{name} is being created. Its description and example picture arrive in about a minute.", { name: style.name }));
    });
  },
  "style-retry": (el) => styleCall(el.dataset.id, "/retry"),
  "style-repaint": (el) => styleCall(el.dataset.id, "/example"),
  "style-delete": async (el) => {
    const style = findStyle(el.dataset.id);
    if (!style || !window.confirm(t("Delete {name}? Games that used it keep their pictures.", { name: style.name }))) return;
    await styleCall(style.id, "", "del");
    if (!allStyles().some((item) => item.id === style.id)) hooks.navigate("/art", { replace: true });
  },
});
