// Small drawings of what people are about to see on their own screen, beside the step that sends them there (share.js):
// Safari's download mark, the video it opens, the window for picking a file, the place of a button in an app. Someone who
// has never done it recognizes a place sooner than a sentence about it, and most of these screens cover the game's page, so
// this is the last they see of the steps.
//
// They show only what matters there: the place to tap has a ring around it, and what surrounds it is hinted at in gray. A
// ring's words are the ones on that button, in the language people play in. A screen reader gets the sentence instead.
import { cls, html, raw } from "./html.js";
import { tc } from "./i18n.js";
import { icon } from "./icons.js";

// The names of a phone's own buttons, as Apple translates them: the sentences beside the drawings use them too.
export const PHONE_WORDS = {
  download: () => tc("iphone", "Download"), downloads: () => tc("iphone", "Downloads"),
  savePicture: () => tc("iphone", "Save to Photos"), saveVideo: () => tc("iphone", "Save Video"),
};

const line = (width = 100, kind = "") => html`<i class="${cls("howto__line", kind)}" style="width:${width}%"></i>`;
const ring = (content, extra = "") => html`<span class="${cls("howto__ring", extra)}">${content}</span>`;
const drawing = (kind, content, tail = "") => html`<div class="howto-row" aria-hidden="true"><div class="howto howto--${kind}">${content}</div>${tail}</div>`;

// Safari's mark once something is downloaded. On an iPhone it's a small blue disc over the lines beside the address, on an
// iPad a button of its own.
const mark = () => html`<span class="howto__mark"><svg viewBox="0 0 24 24"><path d="M12 6v11M7.4 12.6L12 17l4.6-4.4"/></svg></span>`;
export const downloadMark = ({ ipad = false } = {}) => (ipad ? html`<span class="howto-inline" role="img" aria-label="↓">${icon("disc-down")}</span>` : html`<span class="howto-inline" role="img" aria-label="↓">${mark()}</span>`);

// A button's symbol inside a sentence, on a small tile as it looks there. `look`: its colors ({ tile, ink }) and whether
// it's round. `label`: what a screen reader says, where the sentence doesn't name it.
export const symbol = (name, { tile = "", ink = "", round = false } = {}, label = "") => html`<span class="${cls("howto-symbol", round && "is-round")}" ${tile ? html`style="--tile:${tile};--ink:${ink}"` : ""} ${label ? html`role="img" aria-label="${label}"` : raw('aria-hidden="true"')}>${icon(name)}</span>`;

// Safari's question before it downloads something.
export const downloadQuestion = () => drawing("question", html`${line(94)}${line(62)}<span class="howto__answers">${line(16, "is-blue")}${ring(html`<b class="howto__blue">${PHONE_WORDS.download()}</b>`)}</span>`);

// Where the download is then: the mark beside the address, and on an iPhone the menu it opens.
export function addressBar({ ipad = false } = {}) {
  if (ipad) return drawing("tools", html`${ring(icon("disc-down"), "is-round")}${icon("iphone-share")}${icon("plus")}${icon("copy")}`);
  const pill = html`<span class="howto__pill">${ring(html`${mark()}<i></i><i></i>`, "howto__lines")}<span class="howto__host">${window.location.hostname}</span></span>`;
  return drawing("bar", pill, html`<div class="howto howto--item">${ring(html`${mark()} ${PHONE_WORDS.downloads()}`)}</div>`);
}

// The video as the phone opens it, over the whole screen, once a tap has brought its buttons: the one to share it is at
// the bottom right on an iPhone and at the top right on an iPad.
export const fullScreenVideo = ({ preview, ipad = false }) => drawing(ipad ? "tablet" : "phone", html`<span class="howto__close">${icon("close")}</span><img src="${preview}" alt="">${ring(icon("iphone-share"), "is-round howto__corner")}`);

// The apps the phone offers for it, one of them the one people picked. Without one (`network` null), any of them.
export const appRow = (network) => drawing("apps", html`<i class="howto__app"></i>${network ? ring(tileOf(network), "is-app") : html`<i class="howto__app"></i>`}<i class="howto__app"></i><i class="howto__app is-last"></i>`);

const tileOf = ({ tile, ink, mark: path }) => html`<span class="howto__app" style="--tile:${tile};--ink:${ink}"><svg viewBox="0 0 24 24"><path fill="currentColor" d="${path}"/></svg></span>`;

// The menu that press and hold brings up on a picture, on an iPhone and an iPad.
export const holdMenu = () => drawing("menu", html`<span class="howto__option">${icon("iphone-share")}${line(38)}</span>${ring(html`${icon("iphone-save")} ${PHONE_WORDS.savePicture()}`, "howto__option")}<span class="howto__option">${icon("copy")}${line(26)}</span>`);

// Where a button is in an app or on a site: its symbol, at its place on a small screen. `at`: across and down, 0 to 100.
export function spot({ device = "phone", at: [across, down], name, look = {} }) {
  return html`<span class="howto-spot howto-spot--${device}" aria-hidden="true"><i class="howto-spot__screen"></i>
      <span class="howto-spot__at" style="left:${across}%;top:${down}%">${ring(symbol(name, look), look.round ? "is-round" : "")}</span></span>`;
}

// The window that opens for picking a file on a computer: its folders are on the left.
export const fileWindow = ({ preview, name }) => drawing("files", html`<span class="howto__folders">${line(70)}${ring(html`${icon("disc-down")} ${tc("folder", "Downloads")}`)}${line(54)}${line(64)}</span><span class="howto__found"><img src="${preview}" alt=""><b>${name}</b></span>`);
