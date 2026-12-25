// Settings: the AI (keys, which AI does what, models), topic decks, the admin PIN and About. Every game setting
// is the host's, in the lobby. Each section has its own address (/settings/ai, /settings/topics, …) and a tab on
// the left; on phones the tabs become a row that scrolls sideways.
import { button, deckLabel, deckLanguage, empty, keyTrouble, notice, setupLink, sheetFrame, sortedDecks, spinner, toggle } from "../components.js";
import { api } from "../lib/api.js";
import { cls, html, raw } from "../lib/html.js";
import { languageInfo, t, tc, tm, tp } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { copyText } from "../lib/util.js";
import { busy, closeSheet, draft, isBusy, openSheet, registerActions, setDraft, state, toast, update, hooks } from "../state.js";
import { COMPANIES, PLAY_COMPANIES } from "./setup-services.js";

const hasPlayKey = (providers) => PLAY_COMPANIES.some((id) => providers?.keys?.[id]);
import { pageShell } from "./home.js";

// `aliases`: older addresses of a section. The API keys had a tab of their own (/settings/keys) until they
// joined the AI settings, and links to it still open them.
export const SETTINGS_TABS = [
  { id: "ai", iconName: "sparkle", aliases: ["keys"] },
  { id: "topics", iconName: "dice" },
  { id: "pin", iconName: "lock", adminOnly: true },
  { id: "about", iconName: "info" },
];

function tabLabel(id) {
  return {
    ai: t("AI settings"),
    topics: t("Topic decks"),
    pin: t("Admin PIN"),
    about: t("About"),
  }[id] || id;
}

const providerName = (id) => ({ openai: "OpenAI", google: "Google", xai: "Grok", demo: t("Demo (offline)") }[id] || id);

function item(key) {
  return state.settings?.items.find((entry) => entry.key === key);
}

// ------------------------------------------------------------------ API keys
// Each company's key: whether it works (its last check, providers.checks), what stands in the way when it doesn't,
// and the setup page (/setup/<company>) to add, fix or replace it.
function keyStatus(id, entry) {
  if (!entry.isSet) return html`<span class="pill">${t("Not connected")}</span>`;
  const check = (state.settings.providers || {}).checks?.[id];
  if (check && !check.ok && check.standing) return html`<span class="pill pill--bad">${icon("warn")} ${t("Needs attention")}</span>`;
  if (check?.ok) return html`<span class="pill pill--ok">${icon("check")} ${t("Connected")} · ${entry.masked}</span>`;
  return html`<span class="pill pill--ok">${icon("check")} ${t("Saved {key}", { key: entry.masked })}</span>`;
}

function keyCard(id, canEdit) {
  const entry = item(`${id}_api_key`);
  if (!entry) return "";
  const check = (state.settings.providers || {}).checks?.[id];
  const trouble = entry.isSet && check && !check.ok ? check.message : "";
  return html`<article class="key-card" data-key="kc-${id}">
      <header class="key-card__head"><h3>${COMPANIES[id].name}</h3>${keyStatus(id, entry)}</header>
      <p class="key-card__powers">${COMPANIES[id].powers()}</p>
      ${trouble ? html`<p class="key-card__trouble">${icon("warn")}<span>${trouble}</span></p>` : ""}
      ${canEdit ? html`<div class="row row--wrap">
          ${entry.isSet ? html`${setupLink(id, { label: check && !check.ok && check.standing ? t("Fix it") : t("Replace key"), have: !(check && !check.ok && check.standing) })}
            ${button({ label: t("Check it"), action: "check-key", kind: "ghost", iconName: "refresh", busyKey: `check-${id}`, data: { provider: id } })}
            ${button({ label: t("Remove"), action: "remove-key", kind: "ghost", data: { key: entry.key } })}`
            : setupLink(id, { label: t("Set up {name}", { name: COMPANIES[id].name }) })}
        </div>` : ""}
    </article>`;
}

function setupCard(canEdit) {
  return html`<div class="setup-card">
      <h3 class="setup-card__title">${icon("key")} ${t("Connect the AI that paints the pictures")}</h3>
      <p>${t("It takes about 10 minutes, once, on this computer. Players never need a key.")}</p>
      ${canEdit ? html`<div>${setupLink("", { label: t("Set it up now"), kind: "primary", iconName: "sparkle" })}</div>`
        : html`<p>${t("Ask whoever runs PicturePlayoff to set it up on that computer.")}</p>`}
    </div>`;
}

function keysBlock(canEdit) {
  const providers = state.settings.providers || {};
  return html`<section class="settings-block" id="sb-keys" aria-labelledby="sb-keys-title">
      <h3 class="settings-block__title" id="sb-keys-title">${t("API keys")}</h3>
      <div class="key-grid">${Object.keys(COMPANIES).map((id) => keyCard(id, canEdit))}</div>
      ${!providers.googleSdk && providers.keys?.google ? notice("warn", t("Google features need the google-genai package: run pip install google-genai and restart.")) : ""}
      <p class="hint">${icon("lock")}<span>${t("Saved keys are kept on the computer running PicturePlayoff. Players only see a masked version.")}</span></p>
    </section>`;
}

// ------------------------------------------------------------ which AI, models
function providerChoice(key, label, hint, canEdit) {
  const entry = item(key);
  if (!entry) return "";
  return html`<div class="choice">
      <div class="choice__text"><span class="choice__label">${label}</span><span class="choice__hint">${hint}</span></div>
      <div class="seg" role="radiogroup" aria-label="${label}">
        ${entry.choices.map((choice) => html`<button type="button" role="radio" aria-checked="${entry.value === choice}" class="${cls("seg__opt", entry.value === choice && "is-on")}"
            data-action="set-provider" data-key="${key}" data-value="${choice}" ${canEdit ? "" : raw("disabled")}>${providerName(choice)}</button>`)}
      </div>
    </div>`;
}

const MODEL_GROUPS = [
  ["openai", "OpenAI"],
  ["google", "Google Gemini"],
  ["xai", "xAI Grok"],
  ["elevenlabs", "ElevenLabs"],
];

const isModelSetting = (entry) => MODEL_GROUPS.some(([group]) => group === entry.group);

// Model settings come with PicturePlayoff, so a new version can move everyone to newer models. Each
// one is read-only until its Override button is pressed: then it takes a value of your own (saved in
// this computer's database). Pressing Override again forgets that value and goes back to the default.
// `state.ui.overrides` holds the ones switched on here but not saved yet.
const overridden = (entry) => entry.source === "saved" || Boolean(state.ui.overrides?.[entry.key]);

function modelField(entry, canEdit) {
  const custom = overridden(entry);
  const id = `set-${entry.key}`;
  const value = custom ? draft(`set:${entry.key}`, String(entry.value ?? "")) : String(entry.value ?? "");
  const shownDefault = String(entry.default ?? "") || t("(empty)");
  return html`<div class="${cls("model-field", custom && "is-custom")}" data-key="mf-${entry.key}">
      <div class="model-field__head">
        <label class="field__label" for="${id}">${entry.label}${entry.help ? html` <span class="field__hint">${entry.help}</span>` : ""}</label>
        ${canEdit ? html`<button type="button" class="${cls("override-btn", custom && "is-on")}" data-action="model-override" data-key="${entry.key}"
            aria-pressed="${String(custom)}" title="${custom ? t("Press again to go back to the default from this version") : t("Use your own value instead of the default")}">
            ${icon("edit")}<span>${t("Override")}</span></button>` : ""}
      </div>
      <input id="${id}" class="input input--mono" value="${value}" spellcheck="false" autocomplete="off"
        ${custom && canEdit ? raw(`data-bind="set:${entry.key}"`) : raw("readonly")} ${custom && !entry.optional ? html`placeholder="${String(entry.default ?? "")}"` : ""}>
      <p class="model-field__note">${custom ? t("Default: {value}", { value: shownDefault })
        : entry.source === "environment" ? t("Set by this computer's environment.") : t("Default from this version of PicturePlayoff.")}</p>
    </div>`;
}

function modelFields(canEdit) {
  return MODEL_GROUPS.map(([group, label]) => {
    const entries = state.settings.items.filter((entry) => entry.group === group);
    return html`<fieldset class="model-group"><legend>${label}</legend>${entries.map((entry) => modelField(entry, canEdit))}</fieldset>`;
  });
}

// Pressing Override asks first: the lobby's cost estimate knows the prices of the defaults only, so a value of
// one's own can make games cost more or less than it says.
function overrideSheet() {
  const sheet = state.ui.sheet;
  const entry = sheet?.type === "override" ? item(sheet.key) : null;
  if (!entry) return "";
  return sheetFrame({
    title: t("Your own value may change the price"),
    body: html`<div class="stack">
        <p>${t("The cost estimate in the lobby uses the prices of the models and settings that come with PicturePlayoff.")}</p>
        <p>${t("With your own value for “{setting}”, games may cost more or less than the estimate says, and the lobby says so.", { setting: entry.label })}</p>
      </div>`,
    foot: html`${button({ label: t("Keep the default"), action: "close-sheet", kind: "ghost" })}
      ${button({ label: t("Override"), action: "confirm-override", iconName: "edit", data: { key: entry.key } })}`,
  });
}

// Overrides typed (or switched on) but not saved yet. One switched on keeps the default's value until
// it's changed: saving it then keeps that model even after an update changes the default.
function modelChanges() {
  const values = {};
  for (const entry of state.settings?.items || []) {
    if (!isModelSetting(entry) || !overridden(entry)) continue;
    const value = draft(`set:${entry.key}`, String(entry.value ?? ""));
    if (state.ui.overrides?.[entry.key] || String(value) !== String(entry.value ?? "")) values[entry.key] = value;
  }
  return values;
}

// A first-time host can open the guide before choosing individual providers and models. With Custom AI on, the
// companies' blocks fold away: the custom AI does every job it can.
function aiPanel(canEdit) {
  const providers = state.settings.providers || {};
  const custom = providers.source === "custom";
  const unsaved = Object.keys(modelChanges()).length;
  const blocker = providers.blocker ? notice("warn", providers.blocker, providers.blockerMissingKey
    ? html` ${tm('Add its key below, or <a href="#sb-who" data-action="settings-section" data-target="sb-who">choose another AI</a>.')}` : "") : "";
  if (custom) {
    return html`
      ${sourceBlock(canEdit)}
      ${providers.blocker ? notice("warn", providers.blocker) : ""}
      ${customCard(canEdit)}
      <p class="hint settings-folded">${icon("info")}<span>${t("API keys, Which AI does what and the models are kept, but not used while Custom AI is on.")}</span></p>`;
  }
  return html`
    ${sourceBlock(canEdit)}
    ${!hasPlayKey(state.settings?.providers) ? setupCard(canEdit) : blocker}
    ${keysBlock(canEdit)}
    <section class="settings-block" id="sb-who" aria-labelledby="sb-who-title">
      <h3 class="settings-block__title" id="sb-who-title">${t("Which AI does what")}</h3>
      ${providerChoice("text_provider", t("AI text"), t("Bios, topics, picture ideas, votes, commentary and chat. Google writes it best."), canEdit)}
      ${providerChoice("image_provider", t("Pictures"), t("Every picture and AI portrait. OpenAI paints them best."), canEdit)}
      ${providerChoice("video_provider", t("Winner videos"), t("The short video of each round's winning picture."), canEdit)}
      <p class="hint">${t("Voices use ElevenLabs. With demo AI text, the game works offline: placeholder pictures, and AI players murmur instead of speaking.")}</p>
    </section>
    ${modelsBlock(canEdit, unsaved)}
    ${customCard(canEdit)}`;
}

// ---------------------------------------------------------------- custom AI
// A host's own AI, connected from a folder on this computer by their coding agent (custom_ai/ on the server). Its card
// says where the host is: no folder yet, a folder the coding agent hasn't started on, or each job's check, which turns
// green while the agent works (the server watches the folder). Where the folder is and each failure in full (for the
// coding agent) only reach admins: /api/custom-ai, in state.customAi.
const customInfo = () => state.settings?.providers?.custom || {};

function sourceBlock(canEdit) {
  const providers = state.settings.providers || {};
  const custom = customInfo();
  if (!custom.available) return "";
  const on = providers.source === "custom";
  const option = (value, label, selected, blocked = false) => html`<button type="button" role="radio" aria-checked="${selected}"
      class="${cls("seg__opt", selected && "is-on", blocked && "is-blocked")}" data-action="use-custom-ai" data-on="${value}"
      ${canEdit ? "" : raw("disabled")} ${blocked ? raw('aria-disabled="true"') : ""}>${label}</button>`;
  return html`<section class="settings-block" id="sb-source" aria-labelledby="sb-source-title">
      <div class="choice">
        <div class="choice__text">
          <span class="choice__label" id="sb-source-title">${t("Where the game's AI comes from")}</span>
          <span class="choice__hint">${on ? t("Your custom AI does the writing and painting, and the voices, music and winner videos it can do.")
            : t("AI companies, with your keys. Or a custom AI: your own models, connected by a coding agent.")}</span>
        </div>
        <div class="seg" role="radiogroup" aria-labelledby="sb-source-title">
          ${option("0", t("AI companies"), !on)}
          ${option("1", t("Custom AI"), on, !on && !custom.canPlay)}
        </div>
      </div>
    </section>`;
}

function customStatus(row) {
  const required = row.required ? t("Required to play.") : "";
  return {
    ok: { pill: html`<span class="pill pill--ok">${icon("check")} ${tc("custom AI check", "Working")}</span>`, text: row.detail },
    attention: { pill: html`<span class="pill pill--bad">${icon("warn")} ${t("Needs attention")}</span>`, text: row.message },
    failed: { pill: html`<span class="pill pill--bad">${icon("warn")} ${t("Not working")}</span>`, text: row.message },
    changed: { pill: html`<span class="pill pill--wait">${icon("refresh")} ${t("Changed since its check")}</span>`, text: t("Check it again to play.") },
    updated: { pill: html`<span class="pill pill--wait">${icon("refresh")} ${t("Game updated since its check")}</span>`, text: t("Check it again to play.") },
    checking: { pill: html`<span class="pill">${spinner()} ${t("Checking…")}</span>`, text: "" },
    unchecked: { pill: html`<span class="pill">${t("Not checked yet")}</span>`, text: required },
    missing: row.required
      ? { pill: html`<span class="pill pill--bad">${t("Not in your custom AI")}</span>`, text: t("Required to play: add it to custom_ai.json.") }
      : { pill: html`<span class="pill">${t("Not set up")}</span>`, text: {
        voices: t("Optional. Without it, AI players don't speak."),
        music: t("Optional. Without it, pictures have no music."),
        videos: t("Optional. Without it, there are no winner videos or Lounge movies."),
      }[row.job] || "" },
  }[row.status] || { pill: "", text: "" };
}

function customRow(row, canEdit) {
  const name = { text: t("Text"), pictures: t("Pictures"), voices: t("Voices"), music: t("Music"), videos: t("Videos") }[row.job] || row.job;
  const what = {
    text: t("Characters, topics, picture ideas, votes and chat."),
    pictures: t("Every picture and AI portrait."),
    voices: t("AI players' lines read aloud, each in a voice of its own."),
    music: t("Every picture's own soundtrack."),
    videos: t("Winner videos and Lounge movies."),
  }[row.job] || "";
  const status = customStatus(row);
  const report = state.customAi?.reports?.[row.job];
  const extra = row.status === "ok" ? [
    row.job === "text" && !row.seesPictures ? t("Votes read each picture's description, since it can't see pictures.") : "",
    row.job === "pictures" && !row.peoplePhotos ? t("People in pictures is off: it takes no photos.") : "",
    row.job === "voices" && !row.clones ? t("Characters can't get a voice from a recording: it doesn't copy voices.") : "",
    ...(row.warnings || []),
  ].filter(Boolean) : [];
  const tasks = customInfo().tasks;
  // An optional job the custom AI doesn't do is simply off: no warning color.
  const look = row.status === "missing" && !row.required ? "off" : row.status;
  return html`<li class="${cls("custom-row", `custom-row--${look}`)}" data-key="cr-${row.job}">
      <div class="custom-row__head"><span class="custom-row__name">${name}</span>${status.pill}</div>
      <p class="custom-row__what">${what}</p>
      ${status.text ? html`<p class="custom-row__text">${status.text}</p>` : ""}
      ${extra.map((line) => html`<p class="custom-row__note">${line}</p>`)}
      ${row.job === "text" && tasks?.current ? html`<p class="custom-row__note">${tasks.failed.length
        ? t("Every request: {passed} of {total} answered the way the game needs. Not yet: {failed}.", { passed: tasks.passed, total: tasks.total, failed: tasks.failed.join(", ") })
        : t("Every request: all {total} answered the way the game needs.", { total: tasks.total })}</p>` : ""}
      ${canEdit && report ? html`<div>${button({ label: t("Copy for your coding agent"), action: "copy-custom-report", kind: "ghost", iconName: "copy", data: { job: row.job } })}</div>` : ""}
    </li>`;
}

function customSecrets(custom, canEdit) {
  if (!custom.secrets?.length) return "";
  return html`<div class="custom-secrets">
      <h4 class="custom-card__subtitle">${t("Keys your custom AI asks for")}</h4>
      ${custom.secrets.map((secret) => html`<div class="custom-secret" data-key="cs-${secret.name}">
          <label class="field__label" for="cs-${secret.name}">${secret.label}
            ${secret.link ? html` <a class="text-btn" href="${secret.link}" target="_blank" rel="noopener">${t("Get it")}</a>` : ""}</label>
          ${secret.isSet ? html`<span class="pill pill--ok">${icon("check")} ${t("Saved {key}", { key: secret.masked })}</span>` : ""}
          ${canEdit ? html`<div class="row row--wrap">
              <input id="cs-${secret.name}" class="input input--mono" type="password" autocomplete="off" spellcheck="false"
                placeholder="${secret.isSet ? t("Paste a new key to replace it") : t("Paste the key")}" data-bind="custom-secret:${secret.name}">
              ${button({ label: t("Save"), action: "save-custom-secret", kind: "ghost", busyKey: `cs-${secret.name}`, data: { name: secret.name } })}
              ${secret.isSet ? button({ label: t("Remove"), action: "remove-custom-secret", kind: "ghost", data: { name: secret.name } }) : ""}
            </div>` : ""}
        </div>`)}
      <p class="hint">${icon("lock")}<span>${t("Kept on this computer with the other keys, never in the custom AI folder. Only your custom AI gets them.")}</span></p>
    </div>`;
}

function customCard(canEdit) {
  const custom = customInfo();
  if (!custom.available) return "";
  const details = state.customAi || {};
  const here = details.thisComputer ?? state.settings.isLocal;
  const elsewhere = t("Do this on the computer running PicturePlayoff.");
  const folder = details.folder ? html`<p class="custom-card__folder">${icon("folder")}<code>${details.folder}</code></p>` : "";
  const folderButtons = canEdit ? html`
    ${button({ label: t("Copy the message for your coding agent"), action: "copy-custom-message", kind: custom.state === "template" ? "primary" : "ghost", iconName: "copy" })}
    ${button({ label: t("Show folder"), action: "show-custom-folder", kind: "ghost", iconName: "folder", blocked: !here, note: here ? "" : elsewhere })}` : "";
  let body;
  if (custom.state === "none") {
    body = html`<p>${t("Use your own AI instead of the companies': a model on this computer, or a service you pay for. A coding agent such as Claude Code or Codex connects it, in a folder of its own.")}</p>
      ${canEdit ? html`<div class="row row--wrap">${button({ label: t("Create the folder"), action: "create-custom-folder", iconName: "folder", busyKey: "custom-folder", blocked: !here, note: here ? "" : elsewhere })}</div>` : ""}`;
  } else if (custom.state === "template") {
    body = html`<ol class="custom-steps">
        <li>${t("Open this folder in your coding agent, and paste the message. Say what AI you have.")}</li>
        <li>${t("The agent writes the connection and checks it. The rows below turn green as it works.")}</li>
        <li>${t("Paste any keys it asks for here, then choose Custom AI above.")}</li>
      </ol>
      ${folder}
      <div class="row row--wrap">${folderButtons}</div>`;
  } else {
    const checking = (custom.checking || []).length > 0;
    body = html`${custom.error ? notice("warn", custom.error) : ""}
      <ul class="custom-rows">${(custom.rows || []).map((row) => customRow(row, canEdit))}</ul>
      <p class="hint">${t("Text and pictures must work to play. Checks send real requests: on a paid service they cost a little.")}</p>
      ${(custom.rows || []).some((row) => row.job === "videos" && row.status !== "missing")
        ? html`<p class="hint">${t("The videos check makes one short video: it can take minutes, and on a paid service it costs more than the rest.")}</p>` : ""}
      ${customSecrets(custom, canEdit)}
      ${folder}
      ${canEdit ? html`<div class="row row--wrap">
          ${button({ label: t("Check again"), action: "check-custom-ai", iconName: "refresh", busyKey: "custom-check", disabled: checking })}
          ${button({ label: t("Check every request"), action: "check-custom-ai", kind: "ghost", busyKey: "custom-check-tasks", disabled: checking, data: { tasks: "1" } })}
          ${folderButtons}
        </div>` : ""}`;
  }
  return html`<section class="settings-block custom-card" id="sb-custom" aria-labelledby="sb-custom-title" data-key="sb-custom">
      <div class="custom-card__head">
        <h3 class="settings-block__title" id="sb-custom-title">${icon("sparkle")} ${t("Custom AI")}${custom.name ? html` · <span class="custom-card__name">${custom.name}</span>` : ""}</h3>
        ${custom.canPlay ? html`<span class="pill pill--ok">${icon("check")} ${t("Ready to play")}</span>` : ""}
      </div>
      ${body}
      <p class="hint">${icon("warn")}<span>${t("Custom AI runs the code in its folder on this computer. Only use code you or your coding agent wrote, or code you trust.")}</span></p>
    </section>`;
}

// The first message for the host's coding agent, in their language: it reads AGENTS.md in the folder.
function customMessage(folder) {
  return [
    t("Read AGENTS.md in this folder and follow it: {folder}", { folder }),
    t("I want PicturePlayoff to use my own AI: (say what you have, for example “Ollama on this computer for text and ComfyUI for pictures”, or “my Venice.ai account”)."),
    t("Get the check passing for text and pictures first, then tell me which keys to paste into PicturePlayoff's Settings."),
  ].join("\n");
}

export async function loadCustomAi() {
  if (!state.settings?.canEdit || !customInfo().available) return;
  try {
    const data = await api.get("/api/custom-ai");
    update((s) => { s.customAi = data; });
  } catch { /* the card still shows what every screen may see */ }
}

// Asks once, the first time Custom AI is switched on: it runs the folder's code.
function customSheet() {
  if (state.ui.sheet?.type !== "custom-on") return "";
  return sheetFrame({
    title: t("Switch to your custom AI?"),
    body: html`<div class="stack">
        <p>${t("Custom AI runs the code in its folder on this computer, with the game's access to your files and network.")}</p>
        <p>${t("Only use code you or your coding agent wrote, or code you trust.")}</p>
      </div>`,
    foot: html`${button({ label: t("Keep the AI companies"), action: "close-sheet", kind: "ghost" })}
      ${button({ label: t("Use Custom AI"), action: "confirm-custom-ai", iconName: "sparkle", busyKey: "custom-use" })}`,
  });
}

// The models come with PicturePlayoff, so they start folded into one line, which says whether any has a value of
// its own. The browser keeps it open or shut (morph never touches a <details>).
function modelsBlock(canEdit, unsaved) {
  const own = state.settings.items.filter((entry) => isModelSetting(entry) && entry.source === "saved").length;
  return html`<details class="settings-block settings-block--fold" data-key="sb-models">
      <summary class="settings-block__summary">
        <h3 class="settings-block__title" id="sb-models">${t("Models and picture settings")}</h3>
        <span class="settings-block__value">${unsaved ? tp("{count} unsaved change", "{count} unsaved changes", unsaved)
          : own ? tp("{count} value of your own", "{count} values of your own", own) : t("The defaults")}</span>
        ${icon("next", "fold__chev")}
      </summary>
      <div class="settings-block__body">
        <p class="hint"><span>${tm("These come with PicturePlayoff, and new versions update them. To use your own value, press <strong>Override</strong> next to it and save. Press <strong>Override</strong> again to go back to the default.")}</span></p>
        <div class="model-grid">${modelFields(canEdit)}</div>
        ${canEdit ? html`<div class="${cls("save-bar", unsaved && "is-dirty")}">
            <span class="save-bar__text">${unsaved ? tp("{count} unsaved change", "{count} unsaved changes", unsaved) : t("No unsaved changes")}</span>
            ${unsaved ? button({ label: t("Discard changes"), action: "undo-models", kind: "ghost" }) : ""}
            ${button({ label: t("Save models"), action: "save-models", busyKey: "save-models", disabled: !unsaved })}
          </div>` : ""}
      </div>
    </details>`;
}

// --------------------------------------------------------------- topic decks
// The Starter decks come with the game, one per language, and can't be changed: anyone can look at one, and an
// admin can copy it into a new deck to change its topics. People's own decks are edited here, and AI can write
// topics for them.
function deckCard(deck, canEdit) {
  const editable = canEdit && !deck.starter;
  return html`<li data-key="dk-${deck.id}">
      <button type="button" class="deck-card" data-action="open-deck" data-id="${deck.id}">
        <span class="deck-card__name">${deck.name}</span>
        <span class="deck-card__count">${tp("{count} topic", "{count} topics", deck.count)}</span>
        ${deck.starter ? html`<span class="deck-card__lang">${deckLanguage(deck)}</span>` : ""}
        <span class="deck-card__sample">${(deck.topics || []).slice(0, 3).join(" · ")}</span>
        <span class="deck-card__edit">${icon(editable ? "edit" : "eye")}${editable ? t("Edit") : t("View")}</span>
      </button></li>`;
}

function deckList(canEdit) {
  const decks = state.topicDecks;
  if (decks === null) return spinner();
  return html`${decks.length ? html`<ul class="deck-list">${sortedDecks(decks).map((deck) => deckCard(deck, canEdit))}</ul>`
      : empty("dice", t("No topic decks"), t("Random topic needs at least one deck."))}
    ${canEdit ? html`<div>${button({ label: t("New deck"), action: "new-deck", kind: "ghost", iconName: "plus" })}</div>` : ""}`;
}

function deckSheet(canEdit) {
  const sheet = state.ui.sheet;
  if (sheet?.type !== "deck") return "";
  const deck = sheet.id ? (state.topicDecks || []).find((d) => d.id === sheet.id) : null;
  if (sheet.id && !deck) return "";
  return deck?.starter ? starterDeckSheet(deck, canEdit) : ownDeckSheet(deck, canEdit);
}

// A Starter deck, to read. It comes with the game (a new version may update it), so someone who wants other
// topics copies it into a deck of their own.
function starterDeckSheet(deck, canEdit) {
  return sheetFrame({
    title: deckLabel(deck),
    wide: true,
    body: html`<div class="stack">
        <p class="hint">${icon("lock")}<span>${canEdit ? t("This deck comes with the game, so it can't be changed. To change its topics, copy it into a new deck.")
          : t("This deck comes with the game, so it can't be changed.")}</span></p>
        <ul class="deck-topics" lang="${deck.language}">${deck.topics.map((topic) => html`<li>${topic}</li>`)}</ul>
      </div>`,
    foot: canEdit ? button({ label: t("Copy to a new deck"), action: "copy-deck", iconName: "copy", data: { id: deck.id } }) : "",
  });
}

// A deck of someone's own: its name and topics, and for an admin, AI that writes more topics into it.
function ownDeckSheet(deck, canEdit) {
  const lines = draft("deckTopics").split("\n").filter((line) => line.trim()).length;
  const title = deck ? (canEdit ? t("Edit {name}", { name: deck.name }) : deck.name) : t("New topic deck");
  const writing = isBusy("deck-ideas");
  return sheetFrame({
    title,
    wide: true,
    body: html`<form class="stack" data-submit="save-deck">
        <label class="field"><span class="field__label">${t("Deck name")}</span>
          <input class="input" maxlength="40" required data-bind="deckName" value="${draft("deckName")}" placeholder="${t("e.g. Family night, Office party")}" ${canEdit ? raw("autofocus") : raw("readonly")}></label>
        ${canEdit ? deckIdeas(lines) : ""}
        <label class="field"><span class="field__label">${t("Topics")} <span class="field__hint">${t("One per line")} · ${tp("{count} topic", "{count} topics", lines)}</span></span>
          <textarea id="deck-topics" class="textarea textarea--deck" rows="14" data-bind="deckTopics" placeholder="${t("One topic per line, for example:\nDinosaurs running a coffee shop\nA picnic on the moon")}" ${canEdit ? "" : raw("readonly")}>${draft("deckTopics")}</textarea></label>
        <p class="hint">${t("Topics are plain text. Keep them broad so everyone can take them somewhere different.")}</p>
      </form>`,
    foot: canEdit ? html`${deck ? html`<button type="button" class="btn btn--danger" data-action="delete-deck" data-id="${deck.id}">${icon("trash")}<span>${t("Delete deck")}</span></button>` : ""}
      ${button({ label: deck ? t("Save deck") : t("Create deck"), action: "save-deck", busyKey: "save-deck", blocked: writing,
        note: writing ? t("AI is still writing topics") : "", data: { id: deck?.id || "" } })}` : "",
  });
}

// AI writes topics about whatever the box says (the deck's name when it's empty) and adds them to the list,
// for people to check before they save. Nothing is saved until they do.
function deckIdeas(lines) {
  const count = state.aiDeckTopics || 50;
  return html`<div class="deck-ai">
      <label class="field"><span class="field__label">${t("What should AI write topics about?")} <span class="field__hint">${t("Optional")}</span></span>
        <input id="deck-about" class="input" maxlength="300" data-bind="deckAbout" value="${draft("deckAbout")}" data-enter-action="deck-ideas" enterkeyhint="go"
          placeholder="${t("For example: sci-fi adventures")}"></label>
      <div class="deck-ai__row">
        ${button({ label: lines ? tp("Write {count} more topic", "Write {count} more topics", count) : tp("Write {count} topic", "Write {count} topics", count),
          action: "deck-ideas", kind: "ghost", iconName: "sparkle", busyKey: "deck-ideas" })}
        <p class="hint">${t("AI adds them to the list below, so you can check them before you save.")}</p>
      </div>
    </div>`;
}

// AI's topics for the deck being edited, added after the ones in the list (none twice). Resolves to true once
// they're in; false when there was nothing to ask for, it failed (a toast says why), or the sheet was closed.
async function writeDeckTopics({ quiet = false } = {}) {
  const about = draft("deckAbout").trim();
  const name = draft("deckName").trim();
  if (!about && !name) {
    toast(t("Say what the topics should be about."), "error");
    document.getElementById("deck-about")?.focus();
    return false;
  }
  const sheet = state.ui.sheet;
  const listed = () => draft("deckTopics").split("\n").map((line) => line.trim()).filter(Boolean);
  const data = await busy("deck-ideas", () => api.post("/api/topic-ideas", { about, name, topics: listed(), language: languageInfo().english }));
  if (!data || state.ui.sheet !== sheet) return false;
  const have = listed(); // what's in the list now: it may have changed while AI wrote
  const seen = new Set(have.map((topic) => topic.toLowerCase()));
  const added = data.topics.filter((topic) => !seen.has(topic.toLowerCase()));
  const text = [...have, ...added].join("\n");
  setDraft("deckTopics", text);
  const box = document.getElementById("deck-topics");
  if (box) box.value = text; // a focused box isn't redrawn
  update();
  if (!quiet) toast(tp("AI wrote {count} topic. Check the list, then save the deck.", "AI wrote {count} topics. Check the list, then save the deck.", added.length));
  return true;
}

// ------------------------------------------------------------ admin and about
function pinPanel() {
  const settings = state.settings;
  return html`<p class="hint">${settings.hasAdminPin ? t("A PIN is set. Other devices can unlock Settings with it.") : t("Optional. Lets you change settings from another device.")}</p>
    <form class="row row--wrap" data-submit="save-pin">
      <label class="sr-only" for="new-pin">${t("New admin PIN")}</label>
      <input id="new-pin" class="input input--pin" inputmode="numeric" autocomplete="off" type="password" placeholder="${t("4–12 digits")}" maxlength="12" data-bind="newPin" value="${draft("newPin")}">
      ${button({ label: settings.hasAdminPin ? t("Change PIN") : t("Set PIN"), type: "submit", busyKey: "save-pin" })}
      ${settings.hasAdminPin ? button({ label: t("Remove PIN"), action: "remove-pin", kind: "ghost" }) : ""}
    </form>`;
}

function installLabel(kind) {
  return {
    windows: t("Installed with the Windows installer"),
    macos: t("Installed with the Mac installer"),
    docker: t("Running in Docker"),
    source: t("Running from the downloaded code"),
  }[kind] || "";
}

// What to do once a newer version is out depends on how this copy was installed.
function howToUpdate(kind) {
  return {
    windows: t("Download the new installer and run it: it closes PicturePlayoff first. Your games, people and settings stay."),
    macos: t("Download the new installer and open it: it asks to close PicturePlayoff first. Your games, people and settings stay."),
    docker: t("Rebuild the container with the new code: docker compose build --pull, then docker compose up -d. Your data stays in its volume."),
    source: t("Download the new version (or run git pull), then copy your data folder into it if you downloaded a new copy."),
  }[kind] || "";
}

function updateLine(update) {
  if (!update.enabled) return t("Update checks are off.");
  if (update.available) return html`<strong>${t("PicturePlayoff {version} is out.", { version: update.latest })}</strong> ${howToUpdate(update.install)}`;
  if (update.error) return update.error;
  if (update.checkedAt) return t("You have the latest version.");
  return t("Not checked yet.");
}

// Shown to admins only: they are the ones who can install an update.
function updatesBlock(update, canEdit) {
  const entry = item("update_check");
  return html`<section class="settings-block" aria-labelledby="sb-updates">
      <h3 class="settings-block__title" id="sb-updates">${t("Updates")}</h3>
      <p>${updateLine(update)}</p>
      ${update.available || (canEdit && update.enabled) ? html`<div class="row row--wrap">
          ${update.available ? html`<a class="btn btn--primary" href="${update.downloadUrl || update.url}" target="_blank" rel="noopener">${icon("download")}<span>${update.downloadUrl ? t("Download the update") : t("Open the download page")}</span></a>` : ""}
          ${update.available && update.downloadUrl ? html`<a class="text-btn" href="${update.url}" target="_blank" rel="noopener">${icon("link")} ${t("What's new")}</a>` : ""}
          ${canEdit && update.enabled ? button({ label: t("Check now"), action: "check-updates", kind: "ghost", iconName: "refresh", busyKey: "check-updates" }) : ""}
        </div>` : ""}
      ${canEdit && entry ? toggle({ name: "update_check", checked: Boolean(entry.value), label: t("Check for updates"),
        hint: t("Once a day, PicturePlayoff asks GitHub whether a newer version is out. Nothing about your games is sent."), action: "toggle-update-check" }) : ""}
    </section>`;
}

// On the computer that runs it only: whoever stops it has to start it again there.
function stopBlock() {
  return html`<section class="settings-block" aria-labelledby="sb-stop">
      <h3 class="settings-block__title" id="sb-stop">${t("Stop PicturePlayoff")}</h3>
      <p>${t("It stops on every device. Your games, people and settings stay, and you can start it again any time.")}</p>
      <div class="row row--wrap">${button({ label: t("Stop now"), action: "stop-server", kind: "danger", iconName: "exit", busyKey: "stop-server" })}</div>
    </section>`;
}

function aboutPanel(canEdit) {
  const settings = state.settings;
  const update = state.boot?.update;
  const installed = installLabel(state.boot?.install);
  return html`<dl class="about__list">
      <dt>${t("Version")}</dt><dd>${state.boot?.version}${installed ? html` <span class="muted">· ${installed}</span>` : ""}</dd>
      ${(state.boot?.lanUrls || []).length ? html`<dt>${t("Network address")}</dt><dd>${state.boot.lanUrls.join(", ")}</dd>` : ""}
      ${settings.dataDir ? html`<dt>${t("Data folder")}</dt><dd class="mono">${settings.dataDir}</dd>` : ""}
    </dl>
    ${update?.configured ? updatesBlock(update, canEdit) : ""}
    ${state.boot?.canStop ? stopBlock() : ""}
    <p class="hint">${t("PicturePlayoff is open source under the MIT license.")}</p>`;
}

function adminGate() {
  const hasPin = state.boot?.hasAdminPin;
  return html`<section class="settings-gate" aria-label="${t("Read only")}">
      ${notice("info", t("Settings can be changed on the computer running PicturePlayoff. Everyone else sees them read-only."))}
      ${hasPin ? html`<form class="row row--wrap" data-submit="unlock-admin">
          <label class="sr-only" for="admin-pin">${t("Admin PIN")}</label>
          <input id="admin-pin" class="input input--pin" inputmode="numeric" autocomplete="off" type="password" placeholder="${t("Admin PIN")}" data-bind="adminPin" value="${draft("adminPin")}">
          ${button({ label: t("Unlock"), type: "submit", busyKey: "unlock" })}
        </form>` : html`<p class="hint">${t("To edit from this device, set an admin PIN on the host computer (Settings → Admin PIN).")}</p>`}
    </section>`;
}

// ---------------------------------------------------------------------- tabs
const PANELS = {
  ai: {
    body: aiPanel,
    lead: () => (state.settings?.providers?.source === "custom" ? t("Your custom AI does the writing and painting. Check it and type its keys here.")
      : t("Add your AI keys, then choose which AI writes, which paints, and the models they use.")),
  },
  topics: {
    body: (canEdit) => deckList(canEdit),
    lead: () => t("“Random topic” picks from these decks. The host chooses which decks a game uses in the lobby."),
  },
  pin: { body: pinPanel, lead: () => t("Unlock Settings on other devices with a PIN.") },
  about: { body: aboutPanel, lead: () => "" },
};

function visibleTabs(canEdit) {
  return SETTINGS_TABS.filter((tab) => canEdit || !tab.adminOnly).map((tab) => ({ ...tab, label: tabLabel(tab.id) }));
}

export function currentSettingsTab(canEdit = Boolean(state.settings?.canEdit)) {
  const tabs = visibleTabs(canEdit);
  const wanted = state.route.params.tab;
  return tabs.find((tab) => tab.id === wanted || tab.aliases?.includes(wanted)) || tabs[0];
}

function tabExtra(tab) {
  const providers = state.settings?.providers;
  const custom = providers?.source === "custom";
  const missing = custom ? Boolean(providers.blocker || providers.custom?.attention)
    : !hasPlayKey(providers) || keyTrouble([providers?.text?.id, providers?.image?.id]);
  if (tab.id === "ai" && missing) {
    return html`<span class="settings-nav__dot" title="${t("Add a key to play")}"></span>`;
  }
  if (tab.id === "topics" && state.topicDecks?.length) return html`<span class="settings-nav__count">${state.topicDecks.length}</span>`;
  return "";
}

function tabNav(tabs, active) {
  return html`<nav class="settings-nav" aria-label="${t("Settings sections")}" data-key="settings-nav">
      ${tabs.map((tab) => {
        const on = tab.id === active.id;
        return html`<a href="/settings/${tab.id}" data-link data-key="st-${tab.id}" class="${cls("settings-nav__item", on && "is-active")}" ${on ? raw('aria-current="page"') : ""}>
            ${icon(tab.iconName)}<span class="settings-nav__label">${tab.label}</span>${tabExtra(tab)}</a>`;
      })}
    </nav>`;
}

export function settingsScreen() {
  const settings = state.settings;
  if (!settings) return pageShell("settings", html`<div class="center-pad">${spinner()}</div>`);
  const canEdit = settings.canEdit;
  const tab = currentSettingsTab(canEdit);
  const panel = PANELS[tab.id];
  const lead = panel.lead();
  const content = html`<div class="page-head"><div><h1 class="page-title">${t("Settings")}</h1></div></div>
    ${!canEdit ? adminGate() : ""}
    <div class="settings">
      ${tabNav(visibleTabs(canEdit), tab)}
      <section class="settings-panel" aria-labelledby="settings-panel-title" data-key="sp-${tab.id}">
        <header class="settings-panel__head">
          <h2 class="settings-panel__title" id="settings-panel-title">${icon(tab.iconName)}<span>${tab.label}</span></h2>
          ${lead ? html`<p class="settings-panel__lead">${lead}</p>` : ""}
        </header>
        ${panel.body(canEdit)}
      </section>
    </div>
    ${deckSheet(canEdit)}
    ${overrideSheet()}
    ${customSheet()}`;
  return pageShell("settings", content);
}

// ------------------------------------------------------------------ actions
// Resolves to true once saved; a failure shows a toast and resolves to undefined.
function saveValues(key, values, message = t("Saved.")) {
  return busy(key, async () => {
    const data = await api.put("/api/settings", { values });
    update((s) => { s.settings = { ...s.settings, ...data }; });
    hooks.refreshBoot();
    const switched = Object.values(data.switched || {});
    toast(switched.length ? `${message} ${t("{provider} now does the jobs that had no key.", { provider: providerName(switched[0]) })}` : message);
    return true;
  });
}

// Switch a setting's Override on or off before anything is saved. On: the field takes a value of one's own (saved
// with Save models), ready to type over the default's.
function switchOverride(key, on) {
  const entry = item(key);
  if (!entry) return;
  update((s) => {
    const overrides = { ...(s.ui.overrides || {}) };
    if (on) overrides[key] = true;
    else delete overrides[key];
    s.ui.overrides = overrides;
    setDraft(`set:${key}`, String(entry.value ?? ""));
  });
  if (on) {
    requestAnimationFrame(() => {
      const input = document.getElementById(`set-${key}`);
      input?.focus();
      input?.select();
    });
  }
}

// Show the saved model names in the boxes again (a focused box keeps its text through re-renders).
function resetModelFields(keys) {
  for (const entry of state.settings.items) {
    if (!keys.includes(entry.key)) continue;
    setDraft(`set:${entry.key}`, String(entry.value ?? ""));
    const input = document.querySelector(`[data-bind="set:${entry.key}"]`);
    if (input) input.value = String(entry.value ?? "");
  }
  update();
}

async function switchCustom(on) {
  await busy("custom-use", async () => {
    const data = await api.post("/api/custom-ai/use", { on });
    update((s) => { s.settings = { ...s.settings, ...data }; });
    closeSheet();
    await hooks.refreshBoot();
    toast(on ? t("Custom AI does the writing and painting now.") : t("The AI companies do the jobs again."));
  });
}

const onThisComputer = () => state.customAi?.thisComputer ?? Boolean(state.settings?.isLocal);
const notHere = () => toast(t("Do this on the computer running PicturePlayoff."), "error");

registerActions({
  "use-custom-ai": async (el) => {
    const on = el.dataset.on === "1";
    if (on === (state.settings.providers?.source === "custom")) return;
    if (!on) return switchCustom(false);
    if (!onThisComputer()) return notHere();
    if (!customInfo().canPlay) {
      toast(t("Set up your custom AI below first: its text and pictures must pass their checks."), "error");
      return document.getElementById("sb-custom")?.scrollIntoView({ block: "start" });
    }
    return openSheet({ type: "custom-on" });
  },
  "confirm-custom-ai": () => switchCustom(true),
  "create-custom-folder": async () => {
    if (!onThisComputer()) return notHere();
    await busy("custom-folder", async () => {
      const data = await api.post("/api/custom-ai/folder");
      update((s) => { s.customAi = data; });
      await hooks.refreshBoot();
      await hooks.loadSettings();
      toast(t("The folder is ready. Next, copy the message for your coding agent."));
    });
    return undefined;
  },
  "show-custom-folder": async () => {
    if (!onThisComputer()) return notHere();
    try {
      await api.post("/api/custom-ai/show");
    } catch (error) {
      toast(error.message, "error");
    }
    return undefined;
  },
  "copy-custom-message": async () => {
    if (!state.customAi?.folder) await loadCustomAi();
    const folder = state.customAi?.folder;
    if (!folder) return toast(t("The folder's place isn't known yet. Try again in a moment."), "error");
    const copied = await copyText(customMessage(folder));
    return toast(copied ? t("Copied. Paste it into your coding agent, and add what AI you have.") : t("Copying didn't work here."), copied ? "ok" : "error");
  },
  "copy-custom-report": async (el) => {
    const report = state.customAi?.reports?.[el.dataset.job];
    if (!report) return undefined;
    const copied = await copyText(report);
    return toast(copied ? t("Copied. Paste it into your coding agent.") : t("Copying didn't work here."), copied ? "ok" : "error");
  },
  "check-custom-ai": async (el) => {
    const tasks = el.dataset.tasks === "1";
    await busy(tasks ? "custom-check-tasks" : "custom-check", async () => {
      const data = await api.post("/api/custom-ai/check", { tasks });
      update((s) => { s.customAi = data; });
      const failed = (data.rows || []).filter((row) => row.status === "failed").length;
      toast(data.canPlay ? t("Text and pictures work.") : failed ? t("Not everything works yet: the rows say why.") : t("Checked."),
        data.canPlay ? "ok" : "info");
    });
  },
  "save-custom-secret": async (el) => {
    const name = el.dataset.name;
    const value = draft(`custom-secret:${name}`).trim();
    if (!value) return toast(t("Paste the key first."), "error");
    await busy(`cs-${name}`, async () => {
      const data = await api.put("/api/custom-ai/secrets", { values: { [name]: value } });
      update((s) => { s.customAi = data; setDraft(`custom-secret:${name}`, ""); });
      const input = document.getElementById(`cs-${name}`);
      if (input) input.value = "";
      toast(t("Key saved. Check again to try it."));
    });
    return undefined;
  },
  "remove-custom-secret": async (el) => {
    if (!window.confirm(t("Remove this saved key? Your custom AI can't use it until you add it again."))) return;
    const name = el.dataset.name;
    await busy(`cs-${name}`, async () => {
      const data = await api.put("/api/custom-ai/secrets", { values: { [name]: null } });
      update((s) => { s.customAi = data; });
      toast(t("Key removed."));
    });
  },
  // A link from a note at the top of a section to a part further down it ("choose another AI").
  "settings-section": (el) => {
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    document.getElementById(el.dataset.target)?.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "start" });
  },
  "check-key": async (el) => {
    const provider = el.dataset.provider;
    await busy(`check-${provider}`, async () => {
      try {
        const result = await api.post(`/api/settings/test/${provider}`);
        toast(result.message, result.ok ? "ok" : "error", 7000);
      } catch (error) {
        toast(error.message, "error");
      }
    });
  },
  "remove-key": async (el) => {
    if (!window.confirm(t("Remove this saved key? PicturePlayoff can't use this service until you add a key again."))) return;
    await saveValues(`remove-${el.dataset.key}`, { [el.dataset.key]: "" }, t("Key removed."));
  },
  "set-provider": (el) => saveValues("provider", { [el.dataset.key]: el.dataset.value }, t("{provider} selected.", { provider: providerName(el.dataset.value) })),
  "save-models": async () => {
    const values = modelChanges();
    const keys = Object.keys(values);
    if (!keys.length) return toast(t("Nothing changed."));
    if (!(await saveValues("save-models", values, t("Models saved.")))) return;
    update((s) => { for (const key of keys) delete s.ui.overrides?.[key]; });
    resetModelFields(keys);
  },
  "undo-models": () => {
    const keys = Object.keys(modelChanges());
    update((s) => { s.ui.overrides = {}; });
    resetModelFields(keys);
  },
  // On: first a word on what it may do to the price (overrideSheet), then the field takes your own value (saved
  // with Save models). Off: back to this version's default right away (a saved value is forgotten).
  "model-override": async (el) => {
    const key = el.dataset.key;
    const entry = item(key);
    if (!entry) return;
    if (entry.source !== "saved") {
      if (state.ui.overrides?.[key]) switchOverride(key, false);
      else openSheet({ type: "override", key });
      return;
    }
    await busy(`override-${key}`, async () => {
      const data = await api.post(`/api/settings/reset/${encodeURIComponent(key)}`);
      update((s) => {
        s.settings = { ...s.settings, ...data };
        setDraft(`set:${key}`, String(item(key)?.value ?? ""));
      });
      hooks.refreshBoot();
      toast(t("Back to the default: {value}", { value: String(item(key)?.value ?? "") || t("(empty)") }));
    });
  },
  "confirm-override": (el) => {
    closeSheet();
    switchOverride(el.dataset.key, true);
  },
  "new-deck": () => {
    setDraft("deckName", "");
    setDraft("deckTopics", "");
    setDraft("deckAbout", "");
    openSheet({ type: "deck" });
  },
  "open-deck": (el) => {
    const deck = (state.topicDecks || []).find((d) => d.id === el.dataset.id);
    if (!deck) return;
    setDraft("deckName", deck.name);
    setDraft("deckTopics", (deck.topics || []).join("\n"));
    setDraft("deckAbout", "");
    openSheet({ type: "deck", id: deck.id });
  },
  // A Starter deck can't be changed: its topics start a new deck, under a name of its own.
  "copy-deck": (el) => {
    const deck = (state.topicDecks || []).find((d) => d.id === el.dataset.id);
    if (!deck) return;
    setDraft("deckName", "");
    setDraft("deckTopics", (deck.topics || []).join("\n"));
    setDraft("deckAbout", "");
    openSheet({ type: "deck" });
  },
  "deck-ideas": () => writeDeckTopics(),
  "save-deck": async (el) => {
    const id = el.dataset.id || state.ui.sheet?.id || "";
    const name = draft("deckName").trim();
    if (!name) return toast(t("Give the deck a name."), "error");
    if (isBusy("deck-ideas")) return toast(t("AI is still writing topics. Save the deck once they're in the list."));
    // A new deck with no topics yet, but a request for AI: write them first, then save.
    if (!draft("deckTopics").trim() && draft("deckAbout").trim() && !(await writeDeckTopics({ quiet: true }))) return undefined;
    const topics = draft("deckTopics").split("\n");
    await busy("save-deck", async () => {
      const deck = id ? await api.put(`/api/topic-decks/${encodeURIComponent(id)}`, { name, topics })
        : await api.post("/api/topic-decks", { name, topics });
      await hooks.loadTopicDecks();
      closeSheet();
      toast(t("{deck}: {topics} saved.", { deck: deck.name, topics: tp("{count} topic", "{count} topics", deck.count) }));
    });
    return undefined;
  },
  "delete-deck": async (el) => {
    const deck = (state.topicDecks || []).find((d) => d.id === el.dataset.id);
    if (!window.confirm(t("Delete the deck {name}? Its topics are removed too.", { name: deck?.name || "" }))) return;
    await busy("delete-deck", async () => {
      await api.del(`/api/topic-decks/${encodeURIComponent(el.dataset.id)}`);
      closeSheet();
      await hooks.loadTopicDecks();
      toast(t("Deck deleted."));
    });
  },
  "unlock-admin": async () => {
    await busy("unlock", async () => {
      await api.post("/api/admin/unlock", { pin: draft("adminPin") });
      update(() => setDraft("adminPin", ""));
      await hooks.refreshBoot();
      await hooks.loadSettings();
      toast(t("Unlocked for 12 hours on this device."));
    });
  },
  "save-pin": async () => {
    const pin = draft("newPin").trim();
    if (!/^\d{4,12}$/.test(pin)) return toast(t("Use 4 to 12 digits."), "error");
    await busy("save-pin", async () => {
      const data = await api.put("/api/admin/pin", { pin });
      update((s) => { s.settings.hasAdminPin = data.hasAdminPin; setDraft("newPin", ""); });
      toast(t("Admin PIN saved."));
    });
  },
  "check-updates": async () => {
    await busy("check-updates", async () => {
      const status = await api.post("/api/updates/check");
      update((s) => { if (s.boot) s.boot.update = status; });
      toast(status.error || (status.available ? t("PicturePlayoff {version} is out.", { version: status.latest }) : t("You have the latest version.")),
        status.error ? "error" : "info");
    });
  },
  "stop-server": async () => {
    const open = (state.rooms || []).filter((room) => room.active);
    const question = open.some((room) => room.phase !== "lobby")
      ? `${t("Stop PicturePlayoff?")}\n\n${t("A game is being played, and stopping ends it for everyone. Its finished rounds stay in the Gallery.")}`
      : t("Stop PicturePlayoff?");
    if (open.length && !window.confirm(question)) return;
    await busy("stop-server", () => api.post("/api/stop")); // this page hears that it has, like every other one
  },
  "toggle-update-check": async (el) => {
    const on = el.checked;
    if (!(await saveValues("update-check", { update_check: on }, on ? t("Update checks are on.") : t("Update checks are off.")))) return;
    if (on) {
      await api.post("/api/updates/check").catch(() => null);
      await hooks.refreshBoot();
    }
  },
  "remove-pin": async () => {
    await busy("save-pin", async () => {
      const data = await api.put("/api/admin/pin", { pin: "" });
      update((s) => { s.settings.hasAdminPin = data.hasAdminPin; });
      toast(t("Admin PIN removed."));
    });
  },
});
