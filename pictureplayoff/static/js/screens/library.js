// AI characters and People: the reusable libraries.
import { avatar, button, empty, fold, iconButton, languageLabel, listedCharacters, notice, ownGroup, sheetFrame, spinner, starterGroup, tag } from "../components.js";
import { api } from "../lib/api.js";
import { cls, html, raw } from "../lib/html.js";
import { longDate, t, tp } from "../lib/i18n.js";
import { icon } from "../lib/icons.js";
import { matchByName, shrinkPhoto } from "../lib/util.js";
import { busy, closeSheet, draft, isBusy, openSheet, registerActions, setDraft, state, toast, update, hooks } from "../state.js";
import { pageShell } from "./home.js";
import { askForVoiceRoom, onVoiceRoom, voiceRoomSheet } from "./voice-room.js";
import { playSample, sampleButton, toggleSample } from "../voices.js";

// ============================================================== characters
// Voices need an ElevenLabs key (or the offline demo, whose characters murmur): without one, the AI characters page
// doesn't mention them.
const voicesOn = () => Boolean(state.boot?.providers?.voice?.ready);
// A custom AI may make voices without copying them from a recording (a model's own voices): then there's no recording.
const customVoices = () => state.boot?.providers?.source === "custom";
const canClone = () => state.boot?.providers?.voice?.clones !== false;
const findCharacter = (id) => (state.characters || []).find((c) => c.id === id) || null;
const isWorking = (c) => c.status === "queued" || c.status === "generating" || c.busy;

// Who a character is, in one sentence: AI's summary of their profile, else the description they were made with
// (a character from before summaries, until its summary is written). The other lists of characters (Add AI player,
// the Lounge's invite list) show the same.
function characterAbout(c) {
  return c.summary || c.description || "";
}

function characterCard(c) {
  const working = isWorking(c);
  return html`<li data-key="ch-${c.id}"><button type="button" class="${cls("lib-card", working && "is-working", c.status === "error" && "is-error")}" data-action="open-character" data-id="${c.id}">
      <span class="lib-card__media">
        ${c.portraitUrl ? html`<img src="${c.portraitUrl}" alt="" loading="lazy">` : html`<span class="lib-card__placeholder">${working ? spinner() : icon("robot")}</span>`}
      </span>
      <span class="lib-card__body">
        <span class="lib-card__name">${c.name}</span>
        <span class="lib-card__desc">${characterAbout(c)}</span>
        <span class="lib-card__status">
          ${working ? html`${spinner()} ${c.statusDetail || t("Getting ready")}…` : c.status === "error" ? html`${icon("warn")} ${t("Needs attention")}` : html`${c.voice.ready && voicesOn() ? tag(t("Voice")) : ""}${c.error ? tag(t("No portrait"), "muted") : ""}`}
        </span>
      </span>
    </button></li>`;
}

// The characters in two groups: the ones that come with the game (they can't be edited), then the ones people made.
function characterGroups(shown, query) {
  const starters = shown.filter((c) => c.starter);
  const own = shown.filter((c) => !c.starter);
  return html`${starters.length ? starterGroup({ count: starters.length, searching: Boolean(query),
      lead: t("They come with the game, ready to play. A new version of PicturePlayoff may update them, so they can't be edited."),
      body: html`<ul class="lib-grid">${starters.map(characterCard)}</ul>` }) : ""}
    ${own.length || !query ? ownGroup({ count: own.length, body: own.length ? html`<ul class="lib-grid">${own.map(characterCard)}</ul>`
      : html`<div class="char-group__empty"><p class="hint">${t("The characters you create show up here: a famous character, a historical figure, or someone you invent.")}</p>
          ${button({ label: t("Create the first one"), action: "new-character", kind: "ghost", iconName: "plus" })}</div>` }) : ""}`;
}

function charactersContent() {
  const list = listedCharacters(state.characters);
  const query = draft("charSearch").trim();
  const shown = list ? matchByName(list, query) : list;
  return html`<div class="page-head">
      <div><h1 class="page-title">${t("AI characters")}</h1>
      <p class="page-lead">${t("AI players and commentators you can add to any game. Each one gets a personality, a portrait and a favorite art style, created once and reused.")}</p></div>
      <div class="row row--wrap page-head__actions">
        ${button({ label: t("Open the Lounge"), action: "go", kind: "ghost", iconName: "chat", data: { href: "/lounge" } })}
        ${button({ label: t("New character"), action: "new-character", iconName: "plus" })}
      </div>
    </div>
    ${list?.length ? html`<div class="lib-search">
        <label class="sr-only" for="char-search">${t("Search characters by name")}</label>
        <span class="lib-search__icon">${icon("search")}</span>
        <input id="char-search" class="input input--search" type="search" placeholder="${t("Search by name")}" value="${draft("charSearch")}" data-bind="charSearch" autocomplete="off">
        ${query ? html`<span class="lib-search__count">${t("{shown} of {total}", { shown: shown.length, total: list.length })}</span>` : ""}
      </div>` : ""}
    ${list === null ? html`<div class="center-pad">${spinner()}</div>`
      : !list.length ? empty("robot", t("No AI characters yet"), t("Create an AI player: a famous character (Sherlock Holmes, Shrek), a historical figure, or someone you invent."),
          button({ label: t("Create the first one"), action: "new-character", iconName: "plus" }))
        : shown.length ? characterGroups(shown, query)
          : html`<p class="hint lib-search__none">${t("No characters match “{query}”.", { query })}</p>`}
    ${librarySheet()}`;
}

export function charactersScreen() {
  return pageShell("characters", charactersContent());
}

// A new character: its name and, if you like, a few words about it. Editing one also has AI change it the way you
// ask ("much more menacing and evil"), like the topic decks' AI: that's what the sheet opens with, and its button
// becomes Change with AI once there's something to change. Under the form, More changes holds the rest: a new portrait,
// the voice and the memory (characterMore), so the character's page itself only has Edit and Delete.
function characterForm(character) {
  const editing = Boolean(character);
  const change = editing && draft("charChange").trim();
  return sheetFrame({
    title: editing ? t("Edit {name}", { name: character.name }) : t("New AI character"),
    help: "character-help",
    body: html`<form class="stack" data-submit="save-character" data-id="${character?.id || ""}">
        ${editing ? characterChange(character) : ""}
        <label class="field"><span class="field__label">${t("Name")}</span>
          <input class="input" name="name" maxlength="30" required value="${draft("charName")}" data-bind="charName" placeholder="${t("e.g. Sherlock Holmes, Mira, Grandma Olga")}" ${editing ? "" : raw("autofocus")}></label>
        <label class="field"><span class="field__label">${t("Description")} <span class="field__hint">${t("Optional. Famous names work fine on their own.")}</span></span>
          <textarea class="textarea" name="description" rows="3" maxlength="600" data-bind="charDescription" placeholder="${t("e.g. a sarcastic fashion critic who loves surreal elegance")}">${draft("charDescription")}</textarea></label>
        <p class="hint">${editing ? t("Write the name in any language: the character will talk in that language.")
          : t("Write the name in any language: the character will talk in that language. AI then writes their personality and a one-sentence summary, and paints their portrait.")}</p>
        ${editing && !change ? html`<label class="check"><input type="checkbox" name="regenerate" data-bind-check="charRegenerate" ${draft("charRegenerate", false) ? raw("checked") : ""}> ${t("Recreate personality, portrait and voice from the new details")}</label>` : ""}
      </form>
      ${editing ? characterMore(character) : ""}`,
    foot: change
      ? button({ label: t("Change with AI"), action: "save-character", iconName: "sparkle", busyKey: "save-character", block: true, data: { id: character.id } })
      : button({ label: editing ? t("Save changes") : t("Create character"), action: "save-character", busyKey: "save-character", block: true, data: { id: character?.id || "" } }),
  });
}

// What AI should change about a character, and whether its portrait and its designed voice follow (a voice cloned
// from a recording always stays).
function characterChange(character) {
  const designed = voicesOn() && character.voice.ready && !character.voice.cloned;
  return html`<div class="deck-ai char-ai">
      <label class="field"><span class="field__label">${icon("sparkle")} ${t("What should AI change about {name}?", { name: character.name })}</span>
        <textarea id="char-change" class="textarea" rows="3" maxlength="600" data-bind="charChange" autofocus
          placeholder="${t("For example: much more menacing and evil")}">${draft("charChange")}</textarea></label>
      <div class="char-ai__options">
        <label class="check"><input type="checkbox" data-bind-check="charChangePortrait" ${draft("charChangePortrait", true) ? raw("checked") : ""}> ${t("Paint a new portrait too")}</label>
        ${designed ? html`<label class="check"><input type="checkbox" data-bind-check="charChangeVoice" ${draft("charChangeVoice", true) ? raw("checked") : ""}> ${t("Design a new voice too")}</label>` : ""}
      </div>
      <p class="hint">${t("AI rewrites the personality, the look and the favorite art style with your change. It takes about a minute.")}</p>
    </div>`;
}

// Under Edit: the rest of what can change about a character, each folded into one line, and done at once (no Save):
// another portrait, its voice (made, made anew or cloned from a recording) and its memory. The portrait and a designed
// voice each have a box for what you want in them, in your own words: the server keeps it, and every new portrait or
// voice follows it (the box shows it again next time, to change).
function characterMore(c) {
  const working = isWorking(c);
  const memory = c.memory || { games: 0, diary: [] };
  return html`<section class="char-more" aria-labelledby="char-more-title">
      <h3 class="section-title" id="char-more-title">${t("More changes")}</h3>
      <p class="hint">${t("These happen right away, without Save changes.")}</p>
      ${fold({ key: `char-portrait-${c.id}`, iconName: "image", label: t("Portrait"), value: working ? t("Getting ready") : "",
        body: html`<p class="hint">${t("Paints another portrait of {name}. Nothing else changes.", { name: c.name })}</p>
          ${notesField(`portraitNotes-${c.id}`, c.portraitNotes, t("What you want in the portrait"), t("Optional. Every new portrait follows it."),
            t("For example: older and smiling, in a top hat, painted in oil"))}
          ${button({ label: t("New portrait"), action: "regen-character", kind: "ghost", iconName: "image", busyKey: `regen-${c.id}`, disabled: working, data: { id: c.id, parts: "portrait", notes: "1" } })}` })}
      ${voicesOn() ? fold({ key: `char-voice-${c.id}`, iconName: "mic", label: t("Voice"), value: voiceValue(c), body: voiceManage(c) }) : ""}
      ${remembers(c) ? fold({ key: `char-memory-${c.id}`, iconName: "clock", label: t("Memory"), value: tp("{count} game remembered", "{count} games remembered", memory.games),
        body: html`<p class="hint">${t("Reset memory forgets every game {name} played and their time in the Lounge: the diary and the record start again.", { name: c.name })}</p>
          ${resetMemoryButton(c)}` }) : ""}
    </section>`;
}

// A box for what you want in a character's portrait or voice, in your own words (`key`: its draft). It starts with
// what was used last time (`saved`), and the button under it sends it.
function notesField(key, saved, label, hint, placeholder) {
  return html`<label class="field char-notes"><span class="field__label">${label} <span class="field__hint">${hint}</span></span>
      <textarea class="textarea" rows="2" maxlength="400" data-bind="${key}" data-autosize="200" placeholder="${placeholder}">${draft(key, saved || "")}</textarea></label>`;
}

// One character, all of it at a glance: who they are, their portrait, voice, memory and personality. Its buttons are
// Edit and Delete: everything else that can change (a new portrait, the voice, the memory) is under Edit. A character
// that came with the game has no Edit (a new version of the game may update it): its voice and memory have their
// buttons right on its page.
function characterDetail(c) {
  const working = isWorking(c);
  const paragraphs = (c.background || "").split(/\n+/).filter(Boolean);
  const about = characterAbout(c);
  return sheetFrame({
    title: c.name,
    wide: true,
    help: "character-help",
    body: html`<div class="char-detail">
        <div class="char-detail__portrait">
          ${c.portraitUrl ? html`<img src="${c.portraitUrl}" alt="${t("Portrait of {name}", { name: c.name })}">` : html`<div class="lib-card__placeholder">${working ? spinner() : icon("robot")}</div>`}
        </div>
        <div class="char-detail__text">
          ${about ? html`<p class="char-detail__desc">${about}</p>` : ""}
          ${c.starter ? html`<p class="hint char-detail__lock">${icon("lock")}<span>${t("{name} comes with the game and can't be edited: a new version of PicturePlayoff may update them.", { name: c.name })}</span></p>` : ""}
          ${working ? notice("info", html`${c.statusDetail || t("Getting ready")}… ${t("this takes about a minute.")}`) : ""}
          ${c.status === "error" && !c.starter ? notice("error", c.error || t("Something went wrong."), html` ${button({ label: t("Try again"), action: "regen-character", kind: "ghost", data: { id: c.id, parts: "profile,portrait" }, busyKey: `regen-${c.id}` })}`) : ""}
          ${c.status !== "error" && c.error ? notice("warn", c.error) : ""}
          ${voicesOn() ? voiceBox(c) : ""}
          <section class="voice-box memory-box">
            <div class="char-box__head"><h3 class="section-title">${icon("clock")} ${t("Memory")}</h3></div>
            ${memoryBox(c)}
            ${c.starter && remembers(c) ? resetMemoryButton(c) : ""}
          </section>
          ${paragraphs.length ? html`<h3 class="section-title">${t("Personality")}</h3><div class="prose">${paragraphs.map((p) => html`<p>${p}</p>`)}</div>` : ""}
          ${c.artStyle ? html`<h3 class="section-title">${icon("palette")} ${t("Favorite art style")}</h3><p class="prose">${c.artStyle}</p>` : ""}
          ${c.speaks ? html`<h3 class="section-title">${icon("globe")} ${t("Language")}</h3>
            <p class="prose">${t("{language}, from the alphabet of their name. They write and talk in it in games and in the Lounge, unless an AI language is set there.", { language: languageLabel(c.speaks) })}</p>` : ""}
        </div>
      </div>`,
    foot: html`<button type="button" class="btn btn--danger" data-action="delete-character" data-id="${c.id}">${icon("trash")}<span>${t("Delete")}</span></button>
      ${c.starter ? "" : button({ label: t("Edit"), action: "edit-character", iconName: "edit", disabled: working, data: { id: c.id } })}`,
  });
}

// Whether a character remembers anything yet (games, or its time in the Lounge): then Reset memory has a job.
function remembers(c) {
  const memory = c.memory || { games: 0, diary: [] };
  return Boolean(memory.games || memory.diary?.length);
}

function resetMemoryButton(c) {
  return button({ label: t("Reset memory"), action: "reset-memory", kind: "ghost", iconName: "trash", busyKey: `memory-${c.id}`, data: { id: c.id } });
}

// Whether a voice is being made for the character right now (designed or cloned).
function makingVoice(c) {
  return isBusy(`recording-${c.id}`) || isBusy(`voice-${c.id}`) || c.voice.status === "generating";
}

// A character's voice on its page: designed by itself when a game with AI voices starts (or under Edit, by hand), or
// cloned from a recording someone adds, which keeps that recording's accent. Its sample plays from the box's title.
// A character that came with the game has no Edit, so its voice's buttons are here.
function voiceBox(c) {
  const making = makingVoice(c);
  return html`<section class="voice-box">
      <div class="char-box__head"><h3 class="section-title">${icon("mic")} ${t("Voice")}</h3>${c.voice.ready && !making ? sampleButton(c.id) : ""}</div>
      ${voiceAbout(c)}
      ${c.voice.error ? notice("warn", c.voice.error) : ""}
      ${c.starter ? voiceActions(c) : ""}
    </section>`;
}

function voiceAbout(c) {
  const cloned = c.voice.cloned;
  if (makingVoice(c)) {
    return html`<p class="voice-box__line">${spinner()} ${isBusy(`recording-${c.id}`) || cloned ? t("Cloning the voice…") : t("Designing a voice…")}</p>`;
  }
  if (c.voice.ready) {
    return html`<p class="hint">${cloned ? t("{name} speaks in a voice cloned from your recording, in games with AI voices on.", { name: c.name })
        : t("{name} speaks in this voice in games with AI voices on.", { name: c.name })}</p>
      ${cloned ? "" : voiceProfile(c.voice.profile)}`;
  }
  return html`<p class="hint">${cloned ? t("A voice is cloned from your recording the first time {name} plays a game with AI voices on.", { name: c.name })
    : t("A voice is designed automatically the first time {name} plays a game with AI voices on.", { name: c.name })}</p>`;
}

// The Voice line under Edit, folded: what the character has.
function voiceValue(c) {
  if (makingVoice(c)) return t("Getting ready");
  if (c.voice.ready) return c.voice.cloned ? t("Cloned") : t("Designed");
  return t("None yet");
}

// Under Edit, the voice: what it is, then its buttons.
function voiceManage(c) {
  return html`<div class="char-box__head">${voiceAbout(c)}${c.voice.ready && !makingVoice(c) ? sampleButton(c.id) : ""}</div>
    ${c.voice.error ? notice("warn", c.voice.error) : ""}
    ${voiceActions(c)}`;
}

// The voice's buttons: Create voice or New voice, and a recording to clone it from (or another one, or none). A voice
// AI designs has a box above them for how it should sound: Create voice and New voice send it.
function voiceActions(c) {
  if (makingVoice(c)) return "";
  const cloned = c.voice.cloned;
  const pick = !canClone() && !cloned ? "" : html`<label class="btn btn--ghost">${icon("upload")}<span>${cloned ? t("Replace recording") : t("Clone from a recording")}</span>
      <input class="sr-only" type="file" accept="audio/*,.mp3,.wav,.m4a,.ogg,.oga,.opus,.flac,.webm" data-change="voice-recording" data-id="${c.id}"></label>`;
  return html`${cloned ? "" : notesField(`voiceNotes-${c.id}`, c.voiceNotes, t("How the voice should sound"), t("Optional. Every new voice follows it."),
      t("For example: deeper and slower, with a strong French accent"))}
    <div class="row row--wrap char-box__actions">
      ${!c.voice.ready ? button({ label: t("Create voice"), action: "create-voice", kind: "ghost", iconName: "mic", data: { id: c.id } }) : ""}
      ${c.voice.ready && !cloned ? button({ label: t("New voice"), action: "new-voice", kind: "ghost", iconName: "refresh", data: { id: c.id } }) : ""}
      ${pick}
      ${cloned ? button({ label: t("Remove recording"), action: "remove-recording", kind: "ghost", iconName: "trash", data: { id: c.id } }) : ""}
    </div>
    ${cloned || !canClone() ? "" : html`<p class="hint">${customVoices()
      ? t("Have a recording of the voice you want? Add about a minute of clear speech, and your custom AI copies it.")
      : t("Have a recording of the voice you want? Add about a minute of clear speech, and ElevenLabs clones it, accent and all.")}</p>`}`;
}

// What the character remembers of earlier games and of its time in the Lounge (memory.py): how many games it played and
// won, and its diary of the last ones, which goes into its chat in every game and in the Lounge. Reset memory, under
// Edit, forgets it all.
function memoryBox(c) {
  const memory = c.memory || { games: 0, champion: 0, diary: [], writing: false };
  const writing = memory.writing ? html`<p class="voice-box__line">${spinner()} ${t("Writing a diary entry…")}</p>` : "";
  if (!memory.games && !memory.diary.length) {
    return html`<p class="hint">${t("{name} remembers the games they play and their time in the Lounge: who won, who was there, and a diary of each.", { name: c.name })}</p>${writing}`;
  }
  const record = [
    memory.games ? tp("{count} game remembered", "{count} games remembered", memory.games) : "",
    memory.champion ? tp("champion {count} time", "champion {count} times", memory.champion) : "",
  ].filter(Boolean).join(" · ");
  const diary = memory.diary.length ? fold({
    key: `diary-${c.id}`,
    label: t("Diary"),
    value: tp("{count} entry", "{count} entries", memory.diary.length),
    body: html`<ul class="memory-diary">${memory.diary.map((entry) => html`<li>
        <span class="memory-diary__date">${longDate(entry.date)}${entry.lounge ? html` ${tag(t("Lounge"))}` : ""}</span>
        <span>${entry.text}</span>
      </li>`)}</ul>`,
  }) : "";
  return html`<p class="hint">${t("{name} brings up earlier games and get-togethers in the chat now and then.", { name: c.name })}</p>
    ${record ? html`<p class="voice-box__profile">${record}</p>` : ""}
    ${writing}
    ${diary}`;
}

// What AI worked out about the voice, which its lines' audio tags use: who it sounds like, its native language and
// its accents. The details are in English, as the tags are.
function voiceProfile(profile) {
  if (!profile) return "";
  const who = [profile.gender, profile.age].filter(Boolean).join(", ");
  const parts = [
    who ? who[0].toUpperCase() + who.slice(1) : "",
    profile.language ? t("Native {language}", { language: profile.language }) : "",
    profile.accent,
    profile.foreignAccent && profile.foreignAccent !== profile.accent
      ? t("{accent} in other languages", { accent: profile.foreignAccent })
      : "",
  ].filter(Boolean);
  return parts.length ? html`<p class="voice-box__profile">${parts.join(" · ")}</p>` : "";
}

// What a character is made of and what each part of its page does, in the page's order: the Help button on a
// character's page (and on its form) opens it, and closing it goes back there (its `back`). The voice is only
// explained while voices are set up, as the page only shows it then.
function characterHelpSheet() {
  const items = [
    ["robot", t("Name and description"), t("Who the character is. A famous name (Sherlock Holmes, Shrek) works on its own; for someone you invent, add a few words about them. They talk in the language their name is written in, unless the game sets an AI language. AI sums them up in one sentence, which shows under their name wherever characters are listed.")],
    ["edit", t("Personality"), t("AI writes it once from the name and description: who they are, how they talk and what they like. It shapes everything they do in a game: the topics they pick, the pictures they make, their votes and their chat.")],
    ["image", t("Portrait"), t("Painted by AI to match the personality. It's their picture in the game, and with People in pictures on, it shows how to paint them when someone puts them into a picture. Under Edit, write what you want in it (older, in a top hat, painted in oil) and paint a new one: every new portrait follows what you wrote.")],
    voicesOn() && customVoices() ? ["mic", t("Voice"), t("In games with AI voices on, the character reads their chat messages aloud, in a voice your custom AI makes for them the first time they play such a game. Under Edit, write how it should sound (deeper, slower, with a French accent), then Create voice makes one now and New voice makes another: every new voice follows what you wrote.")]
      : voicesOn() ? ["mic", t("Voice"), t("In games with AI voices on, the character reads their chat messages aloud. A voice is designed for them the first time they play such a game. Under Edit, write how it should sound (deeper, slower, with a French accent), then Create voice makes one now and New voice designs another: every new voice follows what you wrote. With about a minute of clear speech in a recording, ElevenLabs clones that voice instead. Each voice takes one of the voices your ElevenLabs plan keeps: several characters need at least the Starter plan.")] : null,
    ["clock", t("Memory"), t("They remember the games they play to the end and their time in the Lounge: their record, who they played with, and a diary of the last ones. They bring it up now and then in the chat, in games and in the Lounge. Reset memory, under Edit, forgets it all.")],
    ["palette", t("Favorite art style"), t("How they paint their own pictures when the host picks AI preferred for the AI players' art style before a round.")],
    ["globe", t("Language"), t("Set from the alphabet of their name when they're made: Latin letters make English, Cyrillic Russian, and so on. Their personality is written in it, and they write and talk in it in games and in the Lounge, unless an AI language is set there.")],
    ["sparkle", t("Edit"), t("Change the name and description yourself, or tell AI what to change, like “much more menacing”. AI then rewrites the personality, the look and the favorite art style, and can paint a new portrait and design a new voice too. Under More changes: a new portrait on its own, the voice, and Reset memory.")],
    ["lock", t("Starter characters"), t("They come with the game, so they can't be edited: a new version of PicturePlayoff may update them. Their voice and memory still can change, with the buttons right on their page.")],
    ["trash", t("Delete"), t("Removes the character from the library. Past games in the Gallery keep their pictures. A starter character you delete doesn't come back.")],
  ].filter(Boolean);
  return sheetFrame({
    title: t("AI characters"),
    body: html`<p class="sheet__lead">${t("An AI character plays in your games as an AI player or the commentator. Everything about them is made once and reused in every game.")}</p>
      <dl class="help-list">${items.map(([iconName, label, text], index) => html`<div class="help-list__item" data-key="char-help-${index}">
          <dt>${icon(iconName)}<span>${label}</span></dt><dd>${text}</dd></div>`)}</dl>`,
    foot: button({ label: t("Got it"), action: "close-sheet", block: true }),
  });
}

// ================================================================== people
const sameTag = (a, b) => a.toLowerCase() === b.toLowerCase();
const hasTag = (tags, wanted) => (tags || []).some((name) => sameTag(name, wanted));

function personCard(p) {
  return html`<li data-key="pe-${p.id}"><button type="button" class="lib-card lib-card--person" data-action="edit-person" data-id="${p.id}">
      <span class="lib-card__media"><img src="${p.frontUrl}" alt="" loading="lazy"></span>
      <span class="lib-card__body"><span class="lib-card__name">${p.name}</span><span class="lib-card__desc">${p.description || t("No description")}</span>
        ${p.tags?.length ? html`<span class="lib-card__tags">${p.tags.map((name) => tag(name, "people"))}</span>` : ""}</span>
    </button></li>`;
}

// Show everyone or one tag. Each tag also has an × that deletes the tag itself (the people stay).
function peopleFilterBar(list, tags, active) {
  if (!tags.length || !list?.length) return "";
  return html`<div class="chip-row tag-filter" role="group" aria-label="${t("Show people with a tag")}">
      <button type="button" class="${cls("chip", !active && "is-on")}" data-action="people-filter" data-tag="" aria-pressed="${!active}">${t("Everyone")}<span class="chip__count">${list.length}</span></button>
      ${tags.map((name) => {
        const on = Boolean(active) && sameTag(name, active);
        return html`<span class="${cls("chip-pair", on && "is-on")}" data-key="tag-${name.toLowerCase()}">
            <button type="button" class="${cls("chip", on && "is-on")}" data-action="people-filter" data-tag="${name}" aria-pressed="${on}">${name}<span class="chip__count">${list.filter((p) => hasTag(p.tags, name)).length}</span></button>
            <button type="button" class="chip-pair__x" data-action="delete-tag" data-tag="${name}" aria-label="${t("Delete the tag {tag}", { tag: name })}" title="${t("Delete the tag “{tag}”", { tag: name })}">${icon("close")}</button>
          </span>`;
      })}
    </div>`;
}

function peopleContent() {
  const list = state.people;
  const tags = state.peopleTags || [];
  const active = tags.find((name) => state.ui.peopleFilter && sameTag(name, state.ui.peopleFilter)) || "";
  const shown = list && active ? list.filter((p) => hasTag(p.tags, active)) : list;
  return html`<div class="page-head">
      <div><h1 class="page-title">${t("People")}</h1>
      <p class="page-lead">${t("Faces the AI can put into pictures. Tag people (like “Smith family”) to pick which group appears in a game. Turn on “People in pictures” in the lobby, then anyone can drop these people into a scene.")}</p></div>
      ${button({ label: t("Add a person"), action: "new-person", iconName: "plus" })}
    </div>
    ${peopleFilterBar(list, tags, active)}
    ${list === null ? html`<div class="center-pad">${spinner()}</div>`
      : shown.length ? html`<ul class="lib-grid lib-grid--people">${shown.map(personCard)}</ul>`
        : empty("people", t("No people yet"), t("Add yourself and your friends: a clear front photo is all it takes. Photos stay on this computer."),
          button({ label: t("Add a person"), action: "new-person", iconName: "camera" }))}
    ${librarySheet()}
    ${cameraView()}`;
}

export function peopleScreen() {
  return pageShell("people", peopleContent());
}

// Phones and tablets open their own camera app for "Take photo"; laptops show the webcam here.
const touchDevice = () => window.matchMedia("(pointer: coarse)").matches;

function takePhotoButton(slot) {
  if (touchDevice()) {
    return html`<label class="btn btn--ghost photo-field__btn">${icon("camera")}<span>${t("Take photo")}</span>
        <input class="sr-only" type="file" accept="image/*" capture="user" data-change="pick-photo" data-slot="${slot}"></label>`;
  }
  return html`<button type="button" class="btn btn--ghost photo-field__btn" data-action="open-camera" data-slot="${slot}">${icon("camera")}<span>${t("Take photo")}</span></button>`;
}

// A person's photo (the front-facing one) with Add photo / Take photo. People asked for a side photo too until
// December 2026; none goes to the AI any more (PeopleService.references), so the page no longer asks for one.
function photoField(slot, label, hint, currentUrl) {
  const file = state.ui.files?.[slot];
  const preview = file ? file.previewUrl : currentUrl;
  return html`<div class="photo-field">
      <span class="field__label">${label}</span>
      <div class="photo-field__box">
        ${preview ? html`<img src="${preview}" alt="">` : html`<span class="photo-field__empty">${icon("camera")}</span>`}
      </div>
      <div class="photo-field__actions">
        <label class="btn btn--ghost photo-field__btn">${icon("upload")}<span>${preview ? t("Replace photo") : t("Add photo")}</span>
          <input class="sr-only" type="file" accept="image/*" data-change="pick-photo" data-slot="${slot}"></label>
        ${takePhotoButton(slot)}
      </div>
      <p class="hint">${hint}</p>
    </div>`;
}

// ------------------------------------------------------------------ camera
// "Take photo" on a laptop: the webcam, live, with a shutter button. Browsers allow the camera only
// on the computer running PicturePlayoff (localhost) or over https, so other laptops are told so.
let cameraStream = null;

function cameraView() {
  const camera = state.ui.camera;
  if (!camera) return "";
  return html`<div class="camera" data-key="camera" role="dialog" aria-modal="true" aria-label="${t("Take a photo")}">
      <div class="camera__backdrop" data-action="close-camera"></div>
      <div class="camera__panel">
        <div class="sheet__head"><h2 class="sheet__title">${t("Take a front photo")}</h2>${iconButton("close", "close-camera", t("Close the camera"))}</div>
        <div class="camera__view is-mirrored">
          ${camera.error ? html`<p class="camera__error">${icon("warn")}<span>${camera.error}</span></p>`
            : html`<video class="camera__video" autoplay playsinline muted data-camera-video data-morph-skip="camera"></video>
              ${camera.ready ? "" : html`<span class="camera__wait">${spinner()} ${t("Starting the camera…")}</span>`}`}
        </div>
        <p class="hint">${t("Look straight into the camera, in good light, without sunglasses.")}</p>
        <div class="camera__actions">
          ${button({ label: t("Cancel"), action: "close-camera", kind: "ghost" })}
          ${camera.error ? "" : button({ label: t("Take photo"), action: "camera-shoot", iconName: "camera", big: true, disabled: !camera.ready })}
        </div>
      </div>
    </div>`;
}

function cameraError(error) {
  const name = error?.name || "";
  if (name === "NotAllowedError" || name === "SecurityError") {
    return t("The browser blocked the camera. Allow camera access (look for the camera icon in the address bar), then try again.");
  }
  if (name === "NotFoundError" || name === "OverconstrainedError") return t("No camera was found on this device. Use Add photo instead.");
  if (name === "NotReadableError") return t("The camera is busy in another app. Close that app and try again.");
  return t("The camera couldn't start. Use Add photo instead.");
}

function attachCamera() {
  const video = document.querySelector("[data-camera-video]");
  if (video && cameraStream && video.srcObject !== cameraStream) {
    video.srcObject = cameraStream;
    video.play?.().catch(() => {});
  }
}

async function openCamera(slot) {
  if (!navigator.mediaDevices?.getUserMedia) {
    toast(t("The camera only works on the computer running PicturePlayoff, or on phones and tablets. Use Add photo instead."), "error", 6500);
    return;
  }
  closeCamera();
  update((s) => { s.ui.camera = { slot, ready: false, error: "" }; });
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: { facingMode: "user", width: { ideal: 1600 }, height: { ideal: 1200 } },
    });
    if (state.ui.camera?.slot !== slot) {
      stream.getTracks().forEach((track) => track.stop()); // closed while the browser was asking
      return;
    }
    cameraStream = stream;
    update((s) => { s.ui.camera.ready = true; });
    requestAnimationFrame(attachCamera); // runs right after that render
  } catch (error) {
    update((s) => { if (s.ui.camera) s.ui.camera.error = cameraError(error); });
  }
}

function closeCamera() {
  cameraStream?.getTracks().forEach((track) => track.stop());
  cameraStream = null;
  if (state.ui.camera) update((s) => { s.ui.camera = null; });
}

hooks.closeCamera = closeCamera;

// A new photo for the slot (the front photo), from a file or the camera.
async function usePhoto(slot, file) {
  const shrunk = await shrinkPhoto(file);
  shrunk.previewUrl = URL.createObjectURL(shrunk);
  update((s) => {
    s.ui.files = s.ui.files || {};
    if (s.ui.files[slot]?.previewUrl) URL.revokeObjectURL(s.ui.files[slot].previewUrl);
    s.ui.files[slot] = shrunk;
  });
}

function tagField() {
  const chosen = state.ui.personTags || [];
  const all = [...(state.peopleTags || [])];
  for (const name of chosen) if (!hasTag(all, name)) all.push(name);
  const typed = draft("newTag").trim();
  return html`<div class="field">
      <span class="field__label">${t("Tags")} <span class="field__hint">${t("Optional. Group people (“Smith family”, “Office”) to pick who appears in a game.")}</span></span>
      ${all.length ? html`<div class="chip-row">${all.map((name) => {
        const on = hasTag(chosen, name);
        return html`<button type="button" class="${cls("chip chip--tag", on && "is-on")}" data-action="person-tag" data-tag="${name}" aria-pressed="${on}">${on ? icon("check") : icon("plus")}${name}</button>`;
      })}</div>` : ""}
      <div class="tag-add">
        <label class="sr-only" for="new-tag">${t("New tag")}</label>
        <input id="new-tag" class="input" maxlength="30" placeholder="${t("New tag")}" data-bind="newTag" value="${draft("newTag")}" data-enter-action="person-tag-add" autocomplete="off">
        ${button({ label: t("Add tag"), action: "person-tag-add", kind: "ghost", iconName: "plus", disabled: !typed })}
      </div>
    </div>`;
}

function personForm(person) {
  return sheetFrame({
    title: person ? t("Edit {name}", { name: person.name }) : t("Add a person"),
    wide: true,
    body: html`<form class="stack" data-submit="save-person">
        <div class="form-2col">
          <div class="stack">
            <label class="field"><span class="field__label">${t("Name")}</span>
              <input class="input" maxlength="30" required data-bind="personName" value="${draft("personName")}" placeholder="${t("e.g. Derek")}" autofocus></label>
            <label class="field"><span class="field__label">${t("Brief description")}</span>
              <textarea class="textarea" rows="3" maxlength="600" data-bind="personDescription" placeholder="${t("e.g. a tall man in his 60s with a sturdy build")}">${draft("personDescription")}</textarea></label>
            <p class="hint">${t("Age range and build help the AI draw them consistently. The name is how players mention them in prompts.")}</p>
            ${tagField()}
          </div>
          ${photoField("front", t("Front-facing photo"), t("Face the camera, good light, no sunglasses."), person?.frontUrl)}
        </div>
      </form>`,
    foot: html`${person ? html`<button type="button" class="btn btn--danger" data-action="delete-person" data-id="${person.id}">${icon("trash")}<span>${t("Delete")}</span></button>` : ""}
      ${button({ label: person ? t("Save changes") : t("Add person"), action: "save-person", busyKey: "save-person", data: { id: person?.id || "" } })}`,
  });
}

// =================================================================== sheets
function librarySheet() {
  const sheet = state.ui.sheet;
  if (!sheet) return "";
  if (sheet.type === "character-form") return characterForm((state.characters || []).find((c) => c.id === sheet.id));
  if (sheet.type === "character") {
    const character = (state.characters || []).find((c) => c.id === sheet.id);
    return character ? characterDetail(character) : "";
  }
  if (sheet.type === "person-form") return personForm((state.people || []).find((p) => p.id === sheet.id));
  if (sheet.type === "character-help") return characterHelpSheet();
  if (sheet.type === "voice-room") return voiceRoomSheet(sheet);
  return "";
}

// Forget photos picked but not saved (before a person form opens, and after it saves).
function resetFiles() {
  for (const value of Object.values(state.ui.files || {})) {
    if (value && value.previewUrl) URL.revokeObjectURL(value.previewUrl);
  }
  state.ui.files = {};
}

// Makes a voice (a first one through voice-sample, another through new-voice), then plays its sample. With the
// ElevenLabs account full, the voice-room sheet asks which voice may go, then makes it again (a first one: New
// voice has deleted the old one by then).
async function makeVoice(id, endpoint) {
  const notes = draft(`voiceNotes-${id}`, findCharacter(id)?.voiceNotes || "");
  await busy(`voice-${id}`, async () => {
    try {
      const data = await api.post(`/api/characters/${id}/${endpoint}`, findCharacter(id)?.voice.cloned ? {} : { notes });
      await reloadCharacters();
      if (state.ui.sheet?.type === "voice-room") openSheet(voiceSheet(id));
      playSample(id, data.url);
    } catch (error) {
      await reloadCharacters().catch(() => {}); // its voice isn't being made any more
      if (!askForVoiceRoom(error, { kind: "voice", id }, voiceSheet(id))) throw error;
    }
  });
}

// The boxes for what you want in the portrait and the voice start with what the server keeps each time a character's
// page or Edit opens (an earlier visit's typing that wasn't sent goes).
function forgetNotes(character) {
  if (!character) return;
  setDraft(`portraitNotes-${character.id}`, character.portraitNotes || "");
  setDraft(`voiceNotes-${character.id}`, character.voiceNotes || "");
}

// Where a character's voice is made: under Edit (the voice-room sheet goes back there once it made room), or on the
// page of one that came with the game, which has no Edit.
const voiceSheet = (id) => (findCharacter(id)?.starter ? { type: "character", id } : { type: "character-form", id });

// A recording to clone a character's voice from, kept while the voice-room sheet makes room for the clone.
const recordings = new Map();

async function cloneVoice(id, file) {
  const form = new FormData();
  form.append("recording", file, file.name);
  await busy(`recording-${id}`, async () => {
    try {
      const data = await api.form(`/api/characters/${id}/recording`, form);
      recordings.delete(id);
      await reloadCharacters();
      if (state.ui.sheet?.type === "voice-room") openSheet(voiceSheet(id));
      playSample(id, data.url);
      toast(t("Voice cloned. This is how it sounds."));
    } catch (error) {
      await reloadCharacters().catch(() => {});
      recordings.set(id, file);
      if (!askForVoiceRoom(error, { kind: "clone", id }, voiceSheet(id))) throw error;
    }
  });
}

onVoiceRoom("voice", ({ id }) => makeVoice(id, "voice-sample"));
onVoiceRoom("clone", ({ id }) => (recordings.has(id) ? cloneVoice(id, recordings.get(id)) : makeVoice(id, "voice-sample")));

async function reloadCharacters() {
  const data = await api.get("/api/characters");
  update((s) => { s.characters = data.characters; });
}

async function reloadPeople() {
  const data = await api.get("/api/people");
  update((s) => { s.people = data.people; s.peopleTags = data.tags || []; });
}

function addTypedTag() {
  const value = draft("newTag").replace(/\s+/g, " ").trim().slice(0, 30);
  if (!value) return;
  update((s) => {
    if (!hasTag(s.ui.personTags, value)) s.ui.personTags = [...s.ui.personTags, value];
    setDraft("newTag", "");
  });
  // A focused input keeps its text through re-renders, so clear it by hand.
  const input = document.getElementById("new-tag");
  if (input) input.value = "";
}

registerActions({
  "new-character": () => {
    setDraft("charName", "");
    setDraft("charDescription", "");
    openSheet({ type: "character-form" });
  },
  "open-character": (el) => {
    forgetNotes(findCharacter(el.dataset.id));
    openSheet({ type: "character", id: el.dataset.id });
  },
  "character-help": () => openSheet({ type: "character-help", back: state.ui.sheet }),
  "edit-character": (el) => {
    const character = findCharacter(el.dataset.id);
    if (!character || character.starter) return; // one that came with the game can't be edited
    setDraft("charName", character.name);
    setDraft("charDescription", character.description);
    setDraft("charRegenerate", false);
    setDraft("charChange", "");
    setDraft("charChangePortrait", true);
    setDraft("charChangeVoice", true);
    forgetNotes(character);
    openSheet({ type: "character-form", id: character.id });
  },
  // Saves the name and description; with something in the AI box, AI then changes the character that way.
  "save-character": async (el) => {
    const id = el.dataset.id || state.ui.sheet?.id;
    const name = draft("charName").trim();
    if (!name) return toast(t("Give the character a name."), "error");
    const change = id ? draft("charChange").trim() : "";
    const body = { name, description: draft("charDescription"), regenerate: !change && Boolean(draft("charRegenerate", false)) };
    await busy("save-character", async () => {
      let saved = id ? await api.put(`/api/characters/${id}`, body) : await api.post("/api/characters", body);
      if (change) {
        saved = await api.post(`/api/characters/${id}/edit`, {
          change, portrait: Boolean(draft("charChangePortrait", true)), voice: Boolean(draft("charChangeVoice", true)),
        });
        setDraft("charChange", "");
      }
      await reloadCharacters();
      openSheet({ type: "character", id: saved.id });
    });
  },
  // A new portrait (under Edit), or a character made again after it failed. From Edit, the character's page shows it
  // being painted.
  "regen-character": async (el) => {
    const id = el.dataset.id;
    const body = { parts: el.dataset.parts.split(",") };
    if (el.dataset.notes) body.portraitNotes = draft(`portraitNotes-${id}`, findCharacter(id)?.portraitNotes || "");
    await busy(`regen-${id}`, async () => {
      await api.post(`/api/characters/${id}/regenerate`, body);
      await reloadCharacters();
      if (state.ui.sheet?.type === "character-form" && state.ui.sheet.id === id) openSheet({ type: "character", id });
    });
  },
  // A character's sample: play and pause (the first play makes it).
  "voice-sample": (el) => {
    const id = el.dataset.id;
    toggleSample(id, () => api.post(`/api/characters/${id}/voice-sample`).then((data) => data.url));
  },
  // A voice for a character that has none, by hand, and its sample.
  "create-voice": (el) => makeVoice(el.dataset.id, "voice-sample"),
  // A recording to clone the character's voice from: the clone is made at once, and its sample plays.
  "voice-recording": async (el) => {
    const file = el.files?.[0];
    const id = el.dataset.id;
    el.value = "";
    if (!file) return;
    if (file.size > 20 * 1024 * 1024) return toast(t("Recordings must be smaller than 20 MB."), "error");
    await cloneVoice(id, file);
  },
  // Back to a designed voice: the clone is deleted from the ElevenLabs account.
  "remove-recording": async (el) => {
    const character = findCharacter(el.dataset.id);
    if (!window.confirm(t("Remove the recording? The voice cloned from it is deleted, and {name} gets a designed voice instead.", { name: character?.name || "" }))) return;
    await busy(`recording-${el.dataset.id}`, async () => {
      await api.del(`/api/characters/${el.dataset.id}/recording`);
      await reloadCharacters();
    });
  },
  // Another voice: the old one is deleted from the ElevenLabs account.
  "new-voice": (el) => {
    const character = (state.characters || []).find((c) => c.id === el.dataset.id);
    if (!window.confirm(t("Give {name} a new voice? The current one is deleted.", { name: character?.name || "" }))) return undefined;
    return makeVoice(el.dataset.id, "new-voice");
  },
  // The character forgets every game so far: its diary and its record.
  "reset-memory": async (el) => {
    const character = (state.characters || []).find((c) => c.id === el.dataset.id);
    if (!window.confirm(t("Reset {name}'s memory? They forget every game played so far.", { name: character?.name || "" }))) return;
    await busy(`memory-${el.dataset.id}`, async () => {
      await api.del(`/api/characters/${el.dataset.id}/memory`);
      await reloadCharacters();
      toast(t("Memory reset"));
    });
  },
  "delete-character": async (el) => {
    const character = (state.characters || []).find((c) => c.id === el.dataset.id);
    const question = character ? t("Delete {name}? Past games in the Gallery keep their pictures.", { name: character.name })
      : t("Delete this character? Past games in the Gallery keep their pictures.");
    if (!window.confirm(question)) return;
    await busy("delete-character", async () => {
      await api.del(`/api/characters/${el.dataset.id}`);
      closeSheet();
      await reloadCharacters();
    });
  },
  "new-person": () => {
    resetFiles();
    setDraft("personName", "");
    setDraft("personDescription", "");
    setDraft("newTag", "");
    // Adding someone while one tag is shown? They probably belong to it.
    state.ui.personTags = state.ui.peopleFilter ? [state.ui.peopleFilter] : [];
    openSheet({ type: "person-form" });
  },
  "edit-person": (el) => {
    const person = (state.people || []).find((p) => p.id === el.dataset.id);
    if (!person) return;
    resetFiles();
    setDraft("personName", person.name);
    setDraft("personDescription", person.description);
    setDraft("newTag", "");
    state.ui.personTags = [...(person.tags || [])];
    openSheet({ type: "person-form", id: person.id });
  },
  "people-filter": (el) => update((s) => { s.ui.peopleFilter = el.dataset.tag || ""; }),
  "delete-tag": async (el) => {
    const tag = el.dataset.tag;
    const count = (state.people || []).filter((p) => hasTag(p.tags, tag)).length;
    if (!window.confirm(tp("Delete the tag “{tag}”? It comes off {count} person; the people stay.", "Delete the tag “{tag}”? It comes off {count} people; the people stay.", count, { tag }))) return;
    await busy("delete-tag", async () => {
      await api.post("/api/people/tags/remove", { tag });
      if (state.ui.peopleFilter && sameTag(state.ui.peopleFilter, tag)) state.ui.peopleFilter = "";
      state.ui.personTags = (state.ui.personTags || []).filter((name) => !sameTag(name, tag));
      await reloadPeople();
      toast(t("Tag “{tag}” deleted.", { tag }));
    });
  },
  "person-tag": (el) => update((s) => {
    const value = el.dataset.tag;
    s.ui.personTags = hasTag(s.ui.personTags, value) ? s.ui.personTags.filter((name) => !sameTag(name, value)) : [...s.ui.personTags, value];
  }),
  "person-tag-add": () => addTypedTag(),
  "pick-photo": async (el) => {
    const file = el.files?.[0];
    if (!file) return;
    await usePhoto(el.dataset.slot, file);
    el.value = "";
  },
  "open-camera": (el) => openCamera(el.dataset.slot),
  "close-camera": () => closeCamera(),
  "camera-shoot": async () => {
    const video = document.querySelector("[data-camera-video]");
    const slot = state.ui.camera?.slot;
    if (!video?.videoWidth || !slot) return;
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0);
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.92));
    closeCamera();
    if (blob) await usePhoto(slot, new File([blob], "camera.jpg", { type: "image/jpeg" }));
  },
  "save-person": async (el) => {
    const id = el.dataset.id || state.ui.sheet?.id;
    const name = draft("personName").trim();
    if (!name) return toast(t("Give the person a name."), "error");
    const files = state.ui.files || {};
    if (!id && !files.front) return toast(t("Add a front-facing photo."), "error");
    addTypedTag(); // a tag typed but not added yet still counts
    const form = new FormData();
    form.append("name", name);
    form.append("description", draft("personDescription"));
    form.append("tags", JSON.stringify(state.ui.personTags || []));
    if (files.front) form.append("front", files.front, "front.jpg");
    await busy("save-person", async () => {
      await api.form(id ? `/api/people/${id}` : "/api/people", form);
      resetFiles();
      closeSheet();
      await reloadPeople();
      toast(id ? t("Saved.") : t("{name} added.", { name }));
    });
  },
  "delete-person": async (el) => {
    const person = (state.people || []).find((p) => p.id === el.dataset.id);
    if (!window.confirm(person ? t("Delete {name} and their photos?", { name: person.name }) : t("Delete this person and their photos?"))) return;
    await busy("delete-person", async () => {
      await api.del(`/api/people/${el.dataset.id}`);
      closeSheet();
      await reloadPeople();
    });
  },
});

export { reloadCharacters, reloadPeople };
