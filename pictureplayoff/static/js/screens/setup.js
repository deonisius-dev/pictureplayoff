// The setup page (/setup, /setup/<company>, /setup/choose): connecting the AI the game paints with, as a checklist.
// One welcome card on Home leads here, and so do Settings and the lobby (voices, music and videos, with ?back= the
// game). Each step is one trip to the company's website (its page opens in a new tab); the page greets people when
// they come back, takes the key from a Paste button or Ctrl+V anywhere on it, checks it at once with a tiny real
// request, and ends with a test picture the game paints by itself: the proof that painting works.
//
// What's done is kept per company in localStorage (pp:setup), so a closed tab or a restart carries on, and what the
// server knows wins: a saved key, and what its last check found (providers.checks).
import { button, logoMark, notice, sameWifiOnly, spinner } from "../components.js";
import { api } from "../lib/api.js";
import { cls, html } from "../lib/html.js";
import { t, tm, tp } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { storage } from "../lib/util.js";
import { busy, isBusy, registerActions, state, toast, update, hooks } from "../state.js";
import { pageShell } from "./home.js";
import { COMPANIES, PLAY_COMPANIES, RECOMMENDED, companyName, companyTitle, problemFix, stepText } from "./setup-services.js";

const KEY_SHAPES = [["sk-ant-", ""], ["AQ.", "google"], ["AIza", "google"], ["xai-", "xai"], ["sk_", "elevenlabs"], ["sk-", "openai"]];
// The game paints a test picture by itself right after a key that works is pasted (not on every visit: it costs money).
let paintNext = false;

// Whose a key is, by its shape: the same rule as the server's (settings.key_owner).
export function keyOwner(text) {
  const key = String(text || "").trim();
  const found = KEY_SHAPES.find(([prefix]) => key.startsWith(prefix));
  return found ? found[1] : null;
}

function kept(company) {
  return (storage.get("setup", {}) || {})[company] || {};
}

function keep(setup) {
  const all = storage.get("setup", {}) || {};
  all[setup.company] = { done: setup.done, needsPay: setup.needsPay, picture: setup.picture || null };
  storage.set("setup", all);
}

// The company a plain /setup sets up: the one chosen for pictures, else Google.
function defaultCompany() {
  const chosen = state.boot?.providers?.image?.id;
  return PLAY_COMPANIES.includes(chosen) ? chosen : RECOMMENDED;
}

function steps(setup) {
  return COMPANIES[setup.company].steps;
}

// A payment step only counts once the company has asked for money, where it says so (COMPANIES[…].payWhenAsked):
// Google's free tier writes but never paints, and Grok's sign-up takes the first payment before it shows the key.
function counts(setup, step) {
  return !(COMPANIES[setup.company].payWhenAsked && step === "pay" && !setup.needsPay && !setup.done.includes("pay"));
}

function nextStep(setup) {
  return steps(setup).find((step) => counts(setup, step) && !setup.done.includes(step)) || "ready";
}

// Called when the page opens (main.js, onRoute): what's done, from this browser's memory and the server's.
export function enterSetup() {
  const params = new URLSearchParams(window.location.search);
  const back = (params.get("back") || "").startsWith("/") ? params.get("back") : "";
  let company = state.route.params.company || "";
  if (company === "choose") {
    update((s) => { s.ui.setup = { choose: true, back }; });
    return;
  }
  if (!COMPANIES[company]) company = defaultCompany();
  const memory = kept(company);
  const setup = {
    company, back, have: params.has("have"), done: [...(memory.done || [])], needsPay: Boolean(memory.needsPay),
    picture: memory.picture || null, result: null, returned: false, away: "", pending: "",
  };
  const providers = state.boot?.providers || {};
  const check = providers.checks?.[company];
  const order = COMPANIES[company].steps;
  if (providers.keys?.[company]) {
    // Everything before the key, and the key itself, is done once a key is saved.
    for (const step of order.slice(0, order.indexOf("key") + 1)) if (!setup.done.includes(step)) setup.done.push(step);
    if (check && !check.ok && check.standing) setup.result = { ok: false, problem: check.problem, message: check.message, provider: company };
    if (check && !check.ok && ["no_payment", "verify_phone", "no_balance", "spend_limit"].includes(check.problem) && order.includes("pay")) {
      setup.done = setup.done.filter((step) => step !== "pay" && step !== "picture");
      setup.needsPay = true;
    }
    if (check && !check.ok && ["wrong_key", "no_access"].includes(check.problem)) {
      setup.done = setup.done.filter((step) => step !== "key" && step !== "picture");
    }
  }
  // No key saved (or a new one coming): the key and every step after it start again. An account or money paid in
  // advance before the key stays done.
  if (!providers.keys?.[company] || setup.have) {
    const after = order.slice(order.indexOf("key"));
    setup.done = setup.done.filter((step) => !after.includes(step));
  }
  setup.step = nextStep(setup);
  update((s) => { s.ui.setup = setup; });
  if (paintNext && setup.step === "picture") {
    paintNext = false;
    paint();
  }
}

// --------------------------------------------------------------- the screens
export function setupScreen() {
  const setup = state.ui.setup;
  let content;
  if (!state.boot?.isAdmin) {
    content = html`<div class="setup setup--narrow">
        ${backLink("")}
        <h1 class="setup__title">${t("Get ready to play")}</h1>
        ${notice("info", t("Setting up the AI happens on the computer running PicturePlayoff. Open this page there."))}
      </div>`;
  } else if (state.boot?.providers?.source === "custom") {
    // The setup page connects an AI company; with Custom AI on, the companies aren't used.
    content = html`<div class="setup setup--narrow">
        ${backLink("")}
        <h1 class="setup__title">${t("Get ready to play")}</h1>
        ${notice("info", t("Your custom AI does the writing and painting, so there's no company to set up. Its card in AI settings shows what it still needs."))}
        <div class="row row--wrap"><a class="btn btn--primary" href="/settings/ai" data-link>${icon("gear")}<span>${t("Open AI settings")}</span></a></div>
      </div>`;
  } else if (!setup) {
    content = html`<div class="setup">${spinner()}</div>`;
  } else if (setup.choose) {
    content = chooseScreen(setup);
  } else if (setup.step === "ready") {
    content = readyScreen(setup);
  } else {
    content = stepsScreen(setup);
  }
  return pageShell("home", content);
}

function backLink(back) {
  return html`<a class="text-btn setup__back" href="${back || "/"}" data-link>${icon("back")} ${back ? t("Back to your game") : t("Home")}</a>`;
}

function stepsScreen(setup) {
  const company = setup.company;
  const shown = steps(setup);
  const playing = company !== "elevenlabs";
  return html`<div class="setup" data-key="setup-${company}">
      <header class="setup__head">
        ${backLink(setup.back)}
        <h1 class="setup__title">${playing ? t("Get ready to play") : t("Set up voices and music")}</h1>
        <p class="setup__lead">${tp("{count} step, about 10 minutes. We check each one for you.", "{count} steps, about 10 minutes. We check each one for you.", shown.length)}</p>
        ${playing ? companyPicker(setup) : ""}
      </header>
      <div class="setup__grid">
        <div class="setup__steps">${checklist(setup)}</div>
        <section class="setup-panel" aria-live="polite" data-key="panel-${setup.step}">${panel(setup)}</section>
        <div class="setup__help">${icon("help")}<span>${tm("<strong>Stuck?</strong> Nothing here is lost if you close this page: it opens at the same step.")}
          ${playing ? html` <a href="/tour" data-link>${t("Not sure yet? Play a sample round first.")}</a>` : ""}</span></div>
      </div>
    </div>`;
}

// Which company paints: Google unless the person already uses ChatGPT or Grok (their account is there already). Each
// one keeps its own progress, so switching back and forth loses nothing. Google writes the best text and OpenAI paints
// the best pictures, so the picker says so, and how to have both: the second one later, then Settings' Which AI does
// what.
function companyPicker(setup) {
  const query = setup.back ? `?back=${encodeURIComponent(setup.back)}` : "";
  return html`<section class="pick-company" aria-labelledby="pick-company-title">
      <p class="pick-company__title" id="pick-company-title">${t("Which AI company should paint?")}</p>
      <div class="pick-company__list" role="radiogroup" aria-labelledby="pick-company-title">
        ${PLAY_COMPANIES.map((id) => html`<a class="${cls("pick-company__item", id === setup.company && "is-on")}" role="radio" aria-checked="${String(id === setup.company)}"
            href="/setup/${id}${query}" data-link data-key="pc-${id}">
            <span class="pick-company__mark">${id === setup.company ? icon("check") : ""}</span>
            <span class="pick-company__text"><strong>${companyTitle(id, { short: true })}</strong><small>${COMPANIES[id].pick()}</small></span>
          </a>`)}
      </div>
      <p class="pick-company__why">${icon(COMPANIES[setup.company].icon)}<span>${COMPANIES[setup.company].why()}</span></p>
      <p class="pick-company__why">${icon("crown")}<span>${tm("<strong>Best of both:</strong> Google for the text and OpenAI for the pictures. Connect one now and the other later in Settings, where you choose which AI does what.")}</span></p>
    </section>`;
}

function checklist(setup) {
  const order = steps(setup);
  const items = order.map((step, index) => {
    const text = stepText(setup.company, step);
    const done = setup.done.includes(step);
    const now = step === setup.step;
    const optional = !counts(setup, step);
    let note = text.time;
    if (done) note = step === "key" ? t("Your key works") : step === "pay" && COMPANIES[setup.company].payWhenAsked && !setup.needsPay ? t("Already on") : t("Done");
    if (now) note = step === "key" && isBusy("setup-key") ? t("Checking your key…") : step === "picture" && isBusy("setup-picture") ? t("Painting…") : t("Now");
    const mark = done ? icon("check") : String(index + 1);
    return html`<li class="${cls(done ? "is-done" : now ? "is-now" : "is-next", optional && "is-optional")}">
        <span class="setup-dot">${mark}</span><span><strong>${text.label}</strong><small>${note}</small></span></li>`;
  });
  return html`<ol class="setup-steps">
      <li class="is-done is-zero"><span class="setup-dot">${icon("check")}</span><span><strong>${t("PicturePlayoff is running")}</strong><small>${t("On this computer")}</small></span></li>
      ${items}
    </ol>`;
}

function stepNumber(setup) {
  const order = steps(setup);
  return t("Step {number} of {total}", { number: order.indexOf(setup.step) + 1, total: order.length });
}

function panel(setup) {
  if (setup.step === "picture") return picturePanel(setup);
  const text = stepText(setup.company, setup.step);
  const keyStep = setup.step === "key";
  const title = keyStep && setup.have ? t("Paste your key")
    : setup.returned ? (keyStep ? t("Welcome back! Paste your key") : t("Welcome back!")) : text.title;
  const instructions = html`<p class="setup-panel__lead">${text.lead}</p>
    <ol class="mini-steps">${text.lines.map((line) => html`<li><span>${line}</span></li>`)}</ol>
    ${text.more ? html`<details class="setup-more" data-key="more-${setup.company}-${setup.step}"><summary>${icon("help")}<span>${text.more.label}</span></summary>
        <ul class="setup-more__list">${text.more.lines.map((line) => html`<li>${line}</li>`)}</ul></details>` : ""}
    <div class="row row--wrap"><a class="${cls("btn btn--big", setup.returned ? "btn--ghost" : "btn--primary")}" href="${text.page}" target="_blank" rel="noopener noreferrer" data-setup-away="${setup.step}">${icon("link")}<span>${text.button}</span></a></div>
    ${setup.returned ? "" : tabsHint(setup.company)}
    ${text.tips ? html`<ul class="setup-tips">${text.tips.map((tip) => html`<li>${icon("info")}<span>${tip}</span></li>`)}</ul>` : ""}`;
  return html`${resultNotice(setup)}
    <p class="setup-panel__count">${stepNumber(setup)}</p>
    <h2 tabindex="-1" data-setup-title>${title}</h2>
    ${instructions}
    ${keyStep ? pasteForm(setup) : stepButtons(setup)}
    ${keyStep ? html`<p class="hint">${icon("lock")}<span>${t("Your key stays on this computer. Players never need it, and PicturePlayoff never sees your password or your card.")}</span></p>` : ""}`;
}

// The company's page opens in a new tab, which hides this one: how to come back, with a little picture of the tabs.
function tabsHint(company) {
  return html`<div class="tabs-hint">
      <span class="tabs-hint__bar" aria-hidden="true">
        <span class="tabs-hint__tab is-ours">${logoMark(14, { tile: true })}<span>PicturePlayoff</span></span>
        <span class="tabs-hint__tab">${COMPANIES[company].site}</span>
      </span>
      <span class="tabs-hint__text">${tm("It opens in a <strong>new tab</strong>. To come back here, click the <strong>PicturePlayoff</strong> tab at the top of your browser.")}</span>
    </div>`;
}

function stepButtons(setup) {
  const step = setup.step;
  // Until the person comes back from the company's page, its link is the main button; then this one is.
  const kind = setup.returned ? "btn--primary" : "btn--ghost";
  if (COMPANIES[setup.company].payWhenAsked && step === "pay") {
    return html`<div class="row row--wrap"><button type="button" class="${cls("btn btn--big", kind)}" data-action="setup-paint" data-setup-focus ${isBusy("setup-picture") ? "disabled" : ""}>${icon("refresh")}<span>${t("Check again")}</span></button></div>
      ${isBusy("setup-picture") ? painting() : ""}`;
  }
  return html`<div class="row row--wrap">
      <button type="button" class="${cls("btn btn--big", kind)}" data-action="setup-done" data-setup-focus>${icon("check")}<span>${t("Done")}</span></button>
      ${step === "plan" ? html`<button type="button" class="text-btn" data-action="setup-done" data-skip="1">${t("Skip: keep the free plan for now")}</button>` : ""}
    </div>`;
}

function pasteForm(setup) {
  if (isBusy("setup-key")) {
    return html`<div class="checking">${spinner()}<span><strong>${t("Checking your key with {name}…", { name: companyName(setup.company) })}</strong><small>${t("This takes a few seconds.")}</small></span></div>`;
  }
  // One main button at a time: the company's page until the person comes back with a key, then this.
  const kind = setup.returned || setup.have ? "btn--primary" : "btn--ghost";
  return html`<form class="setup-paste" data-submit="setup-key" autocomplete="off">
      <button type="button" class="${cls("btn btn--big btn--block", kind)}" data-action="setup-paste" data-setup-focus>${icon("copy")}<span>${t("Paste my key")}</span></button>
      <p class="hint hint--center">${icon("info")}<span>${tm("Your browser may ask to allow this: press <b>Allow</b>.")}</span></p>
      <label class="field" for="setup-key"><span class="field__label">${t("Or paste it into this box yourself")}</span>
        <span class="setup-paste__box">
          <input id="setup-key" name="key" class="input input--big" type="password" autocomplete="off" autocapitalize="none" spellcheck="false" data-morph-skip="setup-key" placeholder="${t("Paste your key")}">
          <span class="setup-paste__badge" data-key-badge></span>
        </span></label>
      <p class="hint">${icon("info")}<span>${tm("Click in the box and press <b>Ctrl + V</b> (on a Mac, <b>⌘ + V</b>).")}</span></p>
      ${button({ label: t("Check my key"), type: "submit", kind: "ghost", iconName: "key" })}
    </form>`;
}

function painting() {
  return html`<div class="checking">${spinner()}<span><strong>${t("Painting your first picture…")}</strong><small>${t("About 30 seconds.")}</small></span></div>`;
}

function picturePanel(setup) {
  const text = stepText(setup.company, "picture");
  return html`${resultNotice(setup)}
    <p class="setup-panel__count">${stepNumber(setup)}</p>
    <h2 tabindex="-1" data-setup-title>${text.title}</h2>
    <p class="setup-panel__lead">${text.lead}</p>
    ${isBusy("setup-picture") ? painting()
      : html`<div class="row row--wrap">${button({ label: setup.result ? t("Try again") : t("Paint the test picture"), action: "setup-paint", big: true, iconName: "sparkle", busyKey: "setup-picture" })}</div>`}`;
}

// What the last check or picture found, in plain words, with the button that fixes it.
function resultNotice(setup) {
  const result = setup.result;
  if (!result || result.ok) return "";
  const company = result.provider || setup.company;
  const fix = problemFix(company, result.problem);
  const actions = [];
  if (fix) {
    actions.push(html`<a class="btn btn--ghost" href="${fix.page}" target="_blank" rel="noopener noreferrer" data-setup-away="${setup.step}">${icon("link")}<span>${fix.label}</span></a>`);
  }
  if (result.problem === "unknown_shape") {
    actions.push(...["google", "openai", "xai", "elevenlabs"].map((id) => button({ label: companyName(id), action: "setup-key-owner", kind: "ghost", data: { provider: id } })));
  }
  if (result.problem === "verify_identity" || result.problem === "not_in_country") {
    actions.push(html`<a class="btn btn--ghost" href="${result.problem === "verify_identity" ? "/setup/google" : "/setup/choose"}" data-link>${result.problem === "verify_identity" ? t("Use Google instead") : t("Use another company")}</a>`);
  }
  const kind = ["busy", "unreachable"].includes(result.problem) ? "warn" : "error";
  return notice(kind, result.message, actions.length ? html`<div class="row row--wrap setup-fix">${actions}</div>` : "");
}

function readyScreen(setup) {
  const company = setup.company;
  if (company === "elevenlabs") {
    return html`<div class="setup setup--narrow">
        ${backLink(setup.back)}
        <p class="setup__kicker setup__kicker--ok">${icon("check")} ${t("All set")}</p>
        <h1 class="setup__title">${t("Voices and music are ready!")}</h1>
        <p class="setup__lead">${t("Turn them on in the lobby's game settings: AI voices, and Music.")}</p>
        <div class="row row--wrap"><a class="btn btn--primary btn--big" href="${setup.back || "/"}" data-link>${icon("play")}<span>${setup.back ? t("Back to your game") : t("Done")}</span></a></div>
      </div>`;
  }
  const picture = setup.picture;
  return html`<div class="setup setup--ready">
      <div class="ready">
        ${picture?.displayUrl ? html`<figure class="ready__pic"><img src="${picture.displayUrl}" alt="${picture.prompt || ""}">
          <figcaption>${icon("sparkle")} ${t("Your first AI picture: “{prompt}”", { prompt: picture.prompt || "" })}</figcaption></figure>` : ""}
        <div class="ready__text">
          <p class="setup__kicker setup__kicker--ok">${icon("check")} ${t("All set")}</p>
          <h1 class="setup__title">${t("You're ready to play!")}</h1>
          ${picture?.displayUrl ? html`<p class="setup__lead">${t("{name} painted this picture to check that everything works. It cost about 5 cents.", { name: companyName(company) })}</p>` : ""}
          <ul class="facts">
            <li>${icon("people")}<span>${tm("<strong>Players need nothing.</strong> They scan the QR code with their device's camera, or type the address shown under it.")}</span></li>
            ${sameWifiOnly() ? html`<li>${icon("wifi")}<span>${tm("<strong>For the people in the room.</strong> Devices must be on the same Wi-Fi as this computer. The address won't open for anyone farther away.")}</span></li>` : ""}
            <li>${icon("robot")}<span>${tm("<strong>Short of players?</strong> Add AI players in the lobby.")}</span></li>
            <li>${icon("mic")}<span>${tm("<strong>Voices and music</strong> are optional. Turn them on in the lobby when you want them.")}</span></li>
          </ul>
          <form class="ready__host" data-submit="host-game">
            <label class="field"><span class="field__label field__label--big">${t("Your name")}</span>
              <input class="input input--big" name="name" autocomplete="nickname" maxlength="30" value="${storage.get("name", "") || ""}" required></label>
            ${button({ label: t("Host your first game"), type: "submit", big: true, block: true, busyKey: "host", iconName: "play" })}
          </form>
        </div>
      </div>
    </div>`;
}

function chooseScreen(setup) {
  return html`<div class="setup setup--choose">
      <header class="setup__head">${backLink(setup.back)}
        <h1 class="setup__title">${t("Which company should paint?")}</h1>
        <p class="setup__lead">${t("Pick the one you already use. If you use none, pick Google.")}</p></header>
      <div class="company-list">${PLAY_COMPANIES.map((id) => html`<a class="${cls("company", id === RECOMMENDED && "is-best")}" href="/setup/${id}" data-link>
          <span class="company__icon">${icon(COMPANIES[id].icon)}</span>
          <span class="company__text"><strong>${companyTitle(id)}${id === RECOMMENDED ? html` <em class="tag">${t("Recommended")}</em>` : ""}</strong>
            <small>${COMPANIES[id].choice()}</small></span>${icon("next")}</a>`)}</div>
      <p class="hint">${icon("info")}<span>${t("You can add another company later in Settings. Voices and music come from ElevenLabs, set up in the lobby when you turn them on.")}</span></p>
    </div>`;
}

// ------------------------------------------------------------------ actions
async function submitKey(raw, provider = "") {
  const setup = state.ui.setup;
  if (!setup || setup.choose) return;
  const key = String(raw || "").trim();
  if (!key) {
    update((s) => { s.ui.setup.result = { ok: false, problem: "", message: t("Paste the whole key into the box first.") }; });
    return;
  }
  if (isBusy("setup-key")) return;
  update((s) => { s.ui.setup.result = null; });
  await busy("setup-key", async () => {
    try {
      const data = await api.post("/api/setup/key", provider ? { key, provider } : { key });
      afterKey(data, key);
    } catch (error) {
      update((s) => { s.ui.setup.result = { ok: false, problem: "", message: error.message }; });
    }
  });
}

function afterKey(data, key) {
  const setup = state.ui.setup;
  if (data.providers) update((s) => { s.boot.providers = data.providers; });
  if (data.saved && data.provider && data.provider !== setup.company) {
    // Another company's key: it's saved for that one, and its own steps go on from there.
    toast(t("That's a {name} key: it's saved for {name}.", { name: companyName(data.provider) }));
    paintNext = data.ok && COMPANIES[data.provider].steps.includes("picture");
    hooks.navigate(`/setup/${data.provider}${setup.back ? `?back=${encodeURIComponent(setup.back)}` : ""}`);
    return;
  }
  update((s) => {
    const current = s.ui.setup;
    current.result = data.ok ? null : { ok: false, problem: data.problem, message: data.message, provider: data.provider || current.company };
    current.pending = data.problem === "unknown_shape" ? key : "";
    current.returned = false;
    current.have = false;
    if (!data.saved) return;
    const order = COMPANIES[current.company].steps;
    for (const step of order.slice(0, order.indexOf("key") + 1)) if (!current.done.includes(step)) current.done.push(step);
    if (data.ok) {
      current.step = nextStep(current);
    } else if (["no_payment", "verify_phone", "no_balance", "spend_limit"].includes(data.problem) && order.includes("pay")) {
      current.done = current.done.filter((step) => step !== "pay");
      current.needsPay = true;
      current.step = "pay";
    } else {
      current.done = current.done.filter((step) => step !== "key");
      current.step = "key";
    }
    keep(current);
  });
  if (data.ok && state.ui.setup.step === "picture") paint();
}

async function paint() {
  if (isBusy("setup-picture")) return;
  update((s) => { s.ui.setup.result = null; if (s.ui.setup.step !== "pay") s.ui.setup.step = "picture"; });
  await busy("setup-picture", async () => {
    try {
      const data = await api.post("/api/setup/first-picture", { provider: state.ui.setup.company });
      update((s) => {
        const setup = s.ui.setup;
        if (!setup) return;
        if (data.ok) {
          setup.picture = { ...data.picture, prompt: data.prompt };
          for (const step of steps(setup)) if (!setup.done.includes(step) && counts(setup, step)) setup.done.push(step);
          if (!setup.done.includes("picture")) setup.done.push("picture");
          setup.step = "ready";
          keep(setup);
          return;
        }
        setup.result = { ok: false, problem: data.problem, message: data.message, provider: data.provider || setup.company };
        if (["no_payment", "verify_phone", "no_balance", "spend_limit"].includes(data.problem) && steps(setup).includes("pay")) {
          setup.needsPay = true;
          setup.done = setup.done.filter((step) => step !== "pay");
          setup.step = "pay";
        } else if (["wrong_key", "no_access"].includes(data.problem)) {
          setup.done = setup.done.filter((step) => step !== "key" && step !== "picture");
          setup.step = "key";
        } else {
          setup.step = "picture";
        }
        keep(setup);
      });
    } catch (error) {
      update((s) => { if (s.ui.setup) s.ui.setup.result = { ok: false, problem: "", message: error.message }; });
    }
  });
}

registerActions({
  "setup-key": (form) => submitKey(form.elements.key?.value || ""),
  "setup-paste": async () => {
    const input = document.getElementById("setup-key");
    try {
      const text = await navigator.clipboard.readText();
      if (text.trim()) {
        if (input) input.value = text.trim();
        submitKey(text);
        return;
      }
      toast(t("Nothing is copied yet. Press Copy next to your key on the company's page, then try again."), "error");
    } catch {
      // The browser said no (or can't): the box works everywhere.
      input?.focus();
      toast(t("Click in the box and press Ctrl + V (on a Mac, ⌘ + V)."));
    }
  },
  "setup-key-owner": (el) => {
    const pending = state.ui.setup?.pending;
    if (pending) submitKey(pending, el.dataset.provider);
  },
  "setup-paint": () => paint(),
  "setup-done": (el) => update((s) => {
    const setup = s.ui.setup;
    if (!setup.done.includes(setup.step)) setup.done.push(setup.step);
    setup.result = null;
    setup.returned = false;
    setup.step = nextStep(setup);
    keep(setup);
    if (el.dataset.skip) toast(t("You can choose a plan later. The free plan keeps 3 voices and makes no music for the game."));
  }),
});

// A link to a company's page opens in a new tab (the click isn't an action: the browser must follow it); the page
// remembers it, to greet the person when they come back.
document.addEventListener("click", (event) => {
  const link = event.target.closest?.("a[data-setup-away]");
  if (link && state.ui.setup && state.route.name === "setup") state.ui.setup.away = link.dataset.setupAway;
});

document.addEventListener("visibilitychange", () => {
  const setup = state.ui.setup;
  if (document.visibilityState !== "visible" || state.route.name !== "setup" || !setup?.away) return;
  update((s) => { s.ui.setup.returned = true; s.ui.setup.away = ""; });
  requestAnimationFrame(() => document.querySelector("[data-setup-focus]")?.focus());
});

// A key pasted anywhere on the page counts, the box included: no need to find the box or press a button.
document.addEventListener("paste", (event) => {
  const setup = state.ui.setup;
  if (state.route.name !== "setup" || !setup || setup.choose || setup.step === "ready" || !state.boot?.isAdmin) return;
  const target = event.target;
  if (target?.closest?.("input, textarea, [contenteditable]") && target.id !== "setup-key") return;
  const text = (event.clipboardData?.getData("text") || "").trim();
  if (!text) return;
  event.preventDefault();
  const input = document.getElementById("setup-key");
  if (input) input.value = text;
  submitKey(text);
});

// While someone types or pastes into the box, it says whose key that looks like.
document.addEventListener("input", (event) => {
  if (event.target?.id !== "setup-key") return;
  const badge = document.querySelector("[data-key-badge]");
  if (!badge) return;
  const owner = keyOwner(event.target.value);
  badge.textContent = owner ? t("{name} key", { name: companyName(owner) }) : "";
  badge.classList.toggle("is-on", Boolean(owner));
});
