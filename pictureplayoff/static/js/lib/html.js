// Tiny templating: html`...` escapes every interpolated value unless it is
// already markup (another html`` result or raw()). Arrays are joined.

export class Markup {
  constructor(value) { this.value = value; }
  toString() { return this.value; }
}

export const raw = (value) => new Markup(String(value ?? ""));

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ESCAPES[char]);

function renderValue(value) {
  if (value === null || value === undefined || value === false) return "";
  if (value instanceof Markup) return value.value;
  if (Array.isArray(value)) return value.map(renderValue).join("");
  return escapeHtml(value);
}

export function html(strings, ...values) {
  let out = strings[0];
  for (let i = 0; i < values.length; i += 1) out += renderValue(values[i]) + strings[i + 1];
  return new Markup(out);
}

// Conditional class names: cls("btn", busy && "is-busy")
export const cls = (...names) => names.filter(Boolean).join(" ");
