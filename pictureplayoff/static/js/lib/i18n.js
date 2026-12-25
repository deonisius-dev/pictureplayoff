// Translations. PicturePlayoff's own text is written in English, right in the code, wrapped in t():
// t("Invite people"). Every other language is one file, /static/locales/<code>.json, that maps each
// English text to its translation (the server's messages are in the same file). Text without a
// translation shows in English.
//
//   t(text, params)               plain text, escaped like any value: t("Round {number}", { number: 2 })
//   tm(text, params)              text with its own markup (<strong>, <a href>): the values are escaped
//   tp(one, other, count, params) a count: tp("{count} player", "{count} players", n)
//   tc(context, text, params)     a word that needs another translation in one place: the how-to step
//                                 tc("how to play", "Host") is keyed "how to play|Host"
//
// Placeholders look like {name}. In a language file, a plural is an object with one text per plural
// form of that language ("one", "few", "many", "other": see Intl.PluralRules), keyed by the English
// plural (the `other` text). The texts given to t(), tm(), tp() and tc() must be literal strings, so
// tests/test_i18n.py can check that every text has a translation.
import { escapeHtml, Markup, raw } from "./html.js";

// The languages in the language menu, each named in its own language (`name`) and in English
// (`english`, what the AI prompts call it). To add one, add its file to static/locales (see CONTRIBUTING.md).
export const LANGUAGES = [
  { code: "en", name: "English", english: "English" },
  { code: "de", name: "Deutsch", english: "German" },
  { code: "es", name: "Español", english: "Spanish" },
  { code: "fr", name: "Français", english: "French" },
  { code: "ru", name: "Русский", english: "Russian" },
  { code: "zh", name: "中文", english: "Chinese" },
];

const DEFAULT = "en";
const COOKIE = "pp_lang"; // the server reads it too, to translate its own messages
const PLACEHOLDER = /\{(\w+)\}/g;

let current = DEFAULT;
let table = new Map(); // English text -> translation (a string, or plural forms)
let rules = new Intl.PluralRules(DEFAULT);
let numbers = new Intl.NumberFormat(DEFAULT);

export const lang = () => current;

// The locale for dates and numbers: the browser's own when it is in the chosen language ("en-GB").
export function locale() {
  const own = typeof navigator === "undefined" ? "" : navigator.language || "";
  return own.toLowerCase().split("-")[0] === current ? own : current;
}

export const languageInfo = (code = current) => LANGUAGES.find((item) => item.code === code) || LANGUAGES[0];

// The AI language a new game starts with: the host's screen language. English, the default, leaves it
// empty, so each AI player keeps the language its name is written in (as in the original game).
export const aiLanguageFor = (code = current) => (code === DEFAULT ? "" : languageInfo(code).english);

// The language this browser picked last time (English until someone picks another one).
export function savedLanguage() {
  const match = document.cookie.match(/(?:^|;\s*)pp_lang=([\w-]+)/);
  const code = match ? match[1] : DEFAULT;
  return LANGUAGES.some((item) => item.code === code) ? code : DEFAULT;
}

function flatten(data) {
  // A language file is grouped into sections (by screen) that only help people find a text.
  const entries = new Map();
  for (const section of Object.values(data || {})) {
    if (!section || typeof section !== "object") continue;
    for (const [english, translation] of Object.entries(section)) entries.set(english, translation);
  }
  return entries;
}

// Switch to a language: load its file, then every render uses it. `remember` saves the choice for
// this browser (and tells the server, which translates its own messages).
export async function useLanguage(code, { remember = false } = {}) {
  const wanted = LANGUAGES.some((item) => item.code === code) ? code : DEFAULT;
  let entries = new Map();
  if (wanted !== DEFAULT) {
    const response = await fetch(`/static/locales/${wanted}.json`, { credentials: "same-origin" });
    if (!response.ok) throw new Error(`Could not load the ${wanted} translation (${response.status}).`);
    entries = flatten(await response.json());
  }
  table = entries;
  current = wanted;
  rules = new Intl.PluralRules(wanted);
  numbers = new Intl.NumberFormat(locale());
  document.documentElement.lang = wanted;
  if (remember) document.cookie = `${COOKIE}=${wanted}; path=/; max-age=${60 * 60 * 24 * 400}; samesite=lax`;
}

export const num = (value) => (typeof value === "number" && Number.isFinite(value) ? numbers.format(value) : String(value ?? ""));

// An amount of US dollars (the AI services bill in dollars), written the way the screen's language writes
// money: "$1.70", "1,70 $". An amount under a cent shows as "<$0.01".
export function money(value) {
  const format = (amount) => new Intl.NumberFormat(locale(), { style: "currency", currency: "USD" }).format(amount);
  return value > 0 && value < 0.005 ? `<${format(0.01)}` : format(value || 0);
}

// A day given as "2026-11-27", in the screen's language: "November 27, 2026".
export function longDate(day) {
  const [year, month, date] = String(day).split("-").map(Number);
  return new Intl.DateTimeFormat(locale(), { dateStyle: "long" }).format(new Date(year, month - 1, date));
}

function fill(template, params, escape) {
  if (!params) return template;
  return template.replace(PLACEHOLDER, (whole, name) => {
    if (!Object.prototype.hasOwnProperty.call(params, name)) return whole;
    const value = params[name];
    if (value instanceof Markup) return escape ? value.value : value.value.replace(/<[^>]*>/g, "");
    const text = typeof value === "number" ? num(value) : String(value ?? "");
    return escape ? escapeHtml(text) : text;
  });
}

function lookup(text) {
  const entry = table.get(text);
  return typeof entry === "string" ? entry : text;
}

// Plain text. html`` escapes it like any other value.
export function t(text, params) {
  return fill(lookup(text), params, false);
}

// The same English word with another meaning somewhere: keyed "context|text", shown as `text`.
export function tc(context, text, params) {
  const entry = table.get(`${context}|${text}`);
  return fill(typeof entry === "string" ? entry : text, params, false);
}

// Text that carries its own markup. The template comes from the code or a language file (trusted);
// the values are escaped unless they are markup themselves.
export function tm(text, params) {
  return raw(fill(lookup(text), params, true));
}

// A text about a count. `count` is also a placeholder: tp("{count} vote", "{count} votes", 3).
export function tp(one, other, count, params) {
  const entry = table.get(other);
  let template = typeof entry === "string" ? entry : null;
  if (entry && typeof entry === "object") template = entry[rules.select(count)] ?? entry.other ?? null;
  if (typeof template !== "string") template = count === 1 ? one : other;
  return fill(template, { count, ...params }, false);
}

// "Mira, Iris and Bob" in the current language.
export function formatList(items) {
  const names = items.map((item) => String(item));
  if (typeof Intl.ListFormat !== "function") return names.join(", ");
  return new Intl.ListFormat(current, { style: "long", type: "conjunction" }).format(names);
}
