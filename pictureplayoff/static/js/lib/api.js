// Thin fetch wrappers. Errors carry the server's friendly "detail" message (in the language this
// browser picked: the server translates its own messages).
import { t } from "./i18n.js";

// `data`: the whole answer, for a refusal that carries more than its message (a full voice account's `voiceRoom`).
export class ApiError extends Error {
  constructor(message, status, data = null) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

async function request(method, url, body, isForm = false) {
  const options = { method, credentials: "same-origin", headers: {} };
  if (body !== undefined) {
    if (isForm) {
      options.body = body;
    } else {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
  }
  let response;
  try {
    response = await fetch(url, options);
  } catch {
    throw new ApiError(t("Can't reach the game server. Check that it is still running and you're on the same Wi-Fi."), 0);
  }
  let data = null;
  const text = await response.text();
  if (text) {
    try { data = JSON.parse(text); } catch { data = null; }
  }
  if (!response.ok) {
    throw new ApiError((data && data.detail) || t("Request failed ({status}).", { status: response.status }), response.status, data);
  }
  return data;
}

export const api = {
  get: (url) => request("GET", url),
  post: (url, body = {}) => request("POST", url, body),
  put: (url, body = {}) => request("PUT", url, body),
  patch: (url, body = {}) => request("PATCH", url, body),
  del: (url) => request("DELETE", url),
  form: (url, formData) => request("POST", url, formData, true),
};

// Live updates with automatic reconnection (EventSource retries by itself;
// we also restart it when the page comes back from the background on phones).
export function openEvents(roomCode, handlers, { lounge = false } = {}) {
  let source = null;
  let closed = false;
  const params = new URLSearchParams();
  if (roomCode) params.set("room", roomCode);
  if (lounge) params.set("lounge", "1"); // the Lounge page: its characters talk on their own only while one is open
  const query = params.toString();
  const url = query ? `/api/events?${query}` : "/api/events";

  const connect = () => {
    if (closed) return;
    source = new EventSource(url);
    source.onopen = () => handlers.status?.("live");
    source.onerror = () => {
      handlers.status?.("offline");
      if (source && source.readyState === EventSource.CLOSED) setTimeout(connect, 2500);
    };
    for (const name of ["room", "rooms", "library", "settings", "pictures", "lounge", "update", "stopped"]) {
      source.addEventListener(name, (event) => {
        let data = {};
        try { data = JSON.parse(event.data); } catch { /* ignore */ }
        handlers[name]?.(data);
      });
    }
  };

  const onVisible = () => {
    if (document.visibilityState === "visible" && source && source.readyState !== EventSource.OPEN) {
      source.close();
      connect();
    }
  };
  document.addEventListener("visibilitychange", onVisible);
  connect();

  return () => {
    closed = true;
    document.removeEventListener("visibilitychange", onVisible);
    source?.close();
  };
}
