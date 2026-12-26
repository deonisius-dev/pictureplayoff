// Getting a file to a phone's apps from a page that isn't secure. A phone that joined over the Wi-Fi opened the game over
// http, and browsers open the phone's share sheet on secure pages only. So a small page on the game's own site, which is
// secure, opens it: this page opens that one in a new tab, and hands it the file from tab to tab (postMessage). Nothing is
// uploaded, and the site's page has no way to send it anywhere (docs/design/sharing.md).
//
// They say little to each other, always as { pictureplayoff: word }:
//   the site's page: "ready" (it's open, and after a reload once more), "shared", or "refused" (it can't share it)
//   this page:       "share", with { file, text, lang }
const PATIENCE_MS = 8000; // how long the site's page may take to open before this one says that it didn't

// `address`: the site's page; `heard(word)`: called with each word from it, and with "silent" when it doesn't open (no
// internet, most likely). Call it during the tap: a browser opens a tab only then. Gives a function that stops
// listening, or null when the browser blocked the tab.
export function handOff(address, { file, text = "", lang = "en" }, heard) {
  const page = window.open(address, "_blank");
  if (!page) return null;
  const { origin } = new URL(address);
  let open = false;
  const listen = (event) => {
    if (event.source !== page || event.origin !== origin) return;
    const word = event.data?.pictureplayoff;
    if (word === "ready") {
      open = true;
      page.postMessage({ pictureplayoff: "share", file, text, lang }, origin); // for that site's eyes only
    }
    if (typeof word === "string") heard(word);
  };
  window.addEventListener("message", listen);
  const timer = setTimeout(() => { if (!open) heard("silent"); }, PATIENCE_MS);
  return () => {
    clearTimeout(timer);
    window.removeEventListener("message", listen);
  };
}
