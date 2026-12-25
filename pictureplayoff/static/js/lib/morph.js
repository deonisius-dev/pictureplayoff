// Morph the live DOM into new markup, touching only what changed. This keeps
// focus, caret position, scroll offsets, playing media and running CSS
// animations intact while the whole UI is re-rendered from state.
//
// Hints you can put in templates:
//   data-key="..."      match list items by identity instead of position
//   data-morph-skip     keep this element exactly as it is once rendered

const keyOf = (node) => (node.nodeType === 1 ? node.getAttribute("data-key") : null);

function sameKind(a, b) {
  if (a.nodeType !== b.nodeType) return false;
  if (a.nodeType !== 1) return true;
  return a.tagName === b.tagName && (a.id || "") === (b.id || "");
}

function syncAttributes(from, to) {
  // <details open> is user state: never let a re-render fold it shut.
  const keepOpen = from.tagName === "DETAILS";
  for (const { name } of Array.from(from.attributes)) {
    if (keepOpen && name === "open") continue;
    if (!to.hasAttribute(name)) from.removeAttribute(name);
  }
  for (const { name, value } of Array.from(to.attributes)) {
    if (keepOpen && name === "open") continue;
    if (from.getAttribute(name) !== value) from.setAttribute(name, value);
  }
}

function syncFormState(from, to) {
  const focused = document.activeElement === from;
  if (from.tagName === "INPUT") {
    const type = (from.getAttribute("type") || "text").toLowerCase();
    if (type === "checkbox" || type === "radio") {
      from.checked = to.hasAttribute("checked");
    } else if (type !== "file" && !focused) {
      const value = to.getAttribute("value") ?? "";
      if (from.value !== value) from.value = value;
    }
  } else if (from.tagName === "TEXTAREA") {
    if (!focused) {
      const value = to.textContent;
      if (from.value !== value) from.value = value;
    }
  }
}

function updateNode(from, to) {
  if (from.nodeType !== 1) {
    if (from.nodeValue !== to.nodeValue) from.nodeValue = to.nodeValue;
    return;
  }
  if (from.hasAttribute("data-morph-skip") && to.hasAttribute("data-morph-skip")
      && from.getAttribute("data-morph-skip") === to.getAttribute("data-morph-skip")) {
    return;
  }
  syncAttributes(from, to);
  syncFormState(from, to);
  if (from.tagName === "TEXTAREA") return;
  morphChildren(from, to);
  if (from.tagName === "SELECT") {
    const selected = to.querySelector("option[selected]");
    if (selected && document.activeElement !== from) from.value = selected.getAttribute("value") ?? selected.textContent;
  }
}

function morphChildren(from, to) {
  const incoming = Array.from(to.childNodes);
  const keyed = new Map();
  for (const child of Array.from(from.childNodes)) {
    const key = keyOf(child);
    if (key) keyed.set(key, child);
  }
  let cursor = from.firstChild;
  for (const next of incoming) {
    const key = keyOf(next);
    let match = null;
    if (key) {
      match = keyed.get(key) || null;
      if (match) keyed.delete(key);
      if (match && !sameKind(match, next)) match = null;
    } else if (cursor && !keyOf(cursor) && sameKind(cursor, next)) {
      match = cursor;
    }
    if (match) {
      if (match === cursor) cursor = cursor.nextSibling;
      else from.insertBefore(match, cursor);
      updateNode(match, next);
    } else {
      from.insertBefore(next, cursor);
    }
  }
  while (cursor) {
    const following = cursor.nextSibling;
    from.removeChild(cursor);
    cursor = following;
  }
}

export function morph(target, markup) {
  const template = document.createElement("template");
  template.innerHTML = String(markup);
  morphChildren(target, template.content);
}
