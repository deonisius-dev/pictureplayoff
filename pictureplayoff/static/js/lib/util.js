// Small helpers shared by the screens.
import { locale, t, tp } from "./i18n.js";

export const $ = (selector, root = document) => root.querySelector(selector);

export function initials(name) {
  const parts = String(name || "?").trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] || "?") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

export function timeAgo(iso) {
  if (!iso) return "";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";
  const seconds = Math.max(0, (Date.now() - then) / 1000);
  if (seconds < 60) return t("just now");
  if (seconds < 3600) return tp("{count} min ago", "{count} min ago", Math.floor(seconds / 60));
  if (seconds < 86400) return tp("{count} h ago", "{count} h ago", Math.floor(seconds / 3600));
  return new Date(iso).toLocaleDateString(locale(), { month: "short", day: "numeric", year: "numeric" });
}

export function dateTime(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString(locale(), { dateStyle: "medium", timeStyle: "short" });
}

export const storage = {
  get(key, fallback = null) {
    try {
      const value = localStorage.getItem(`pp:${key}`);
      return value === null ? fallback : JSON.parse(value);
    } catch { return fallback; }
  },
  set(key, value) {
    try { localStorage.setItem(`pp:${key}`, JSON.stringify(value)); } catch { /* private mode */ }
  },
};

export const session = {
  has(key) { try { return sessionStorage.getItem(`pp:${key}`) === "1"; } catch { return false; } },
  mark(key) { try { sessionStorage.setItem(`pp:${key}`, "1"); } catch { /* ignore */ } },
};

// Downscale a photo in the browser before upload: faster on phones and
// fixes iPhone orientation. Falls back to the original file.
export async function shrinkPhoto(file, maxSide = 1600) {
  if (!file || !file.type?.startsWith("image/")) return file;
  try {
    const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close?.();
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.9));
    return blob ? new File([blob], "photo.jpg", { type: "image/jpeg" }) : file;
  } catch {
    return file;
  }
}

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    return ok;
  }
}

// Items whose name contains the search text, ignoring case and accents ("Amelie" finds "Amélie").
export function matchByName(list, query) {
  const fold = (text) => String(text || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const wanted = fold(String(query || "").trim());
  return wanted ? list.filter((item) => fold(item.name).includes(wanted)) : list;
}

export const prefersReducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// Readable text color on top of a team color.
export function inkOn(hex) {
  const value = String(hex || "#888").replace("#", "");
  const r = parseInt(value.slice(0, 2), 16);
  const g = parseInt(value.slice(2, 4), 16);
  const b = parseInt(value.slice(4, 6), 16);
  return (r * 299 + g * 587 + b * 114) / 1000 > 150 ? "#0B1A45" : "#F3F6FF";
}
