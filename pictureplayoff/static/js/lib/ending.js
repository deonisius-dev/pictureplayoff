// The last seconds of a video shared with the border (lib/film.js), as TikTok ends the ones people save from it: what was
// on screen pulls back into the logo's golden frame, gets its crown, and the game's name and address come up under it.
// Whoever wonders where it's from finds out there, so the border itself can stay thin (lib/card.js).
//
// It's drawn on the video's own canvas and starts from its last picture, whatever that was.
import { AMBER, drawBackdrop, FLOOD, fontOf, HAZE, NIGHT, SITE } from "./card.js";

export const ENDING_SECONDS = 3;

// When each part comes, in seconds: [from, to].
const PULL = [0, 0.85];
const GOLD = [0, 0.45]; // the frame grows out of the picture's edges, so nothing jumps in
const CROWN = [0.76, 1.16];
const NAME = [1, 1.38];
const ADDRESS = [1.24, 1.44];
const TYPED = [1.4, 2];
const TILT = -5; // degrees, as the logo hangs
const CROWN_TILT = 11;
const GOLD_EDGE = "#E59A00"; // the fine lines on the logo's frame

const share = ([from, to], at) => Math.min(1, Math.max(0, (at - from) / (to - from)));
const smooth = (x) => x * x * (3 - 2 * x);
const slow = (x) => 1 - (1 - x) ** 3;
const drop = (x) => (x < 0.62 ? (x / 0.62) ** 2 : 1 - 0.09 * Math.sin(((x - 0.62) / 0.38) * Math.PI)); // it lands, and hops once

// Gives draw(seconds): the ending as it is that long after the video's own last picture, which is what's on `canvas` when
// it's first called. `words`: { made }; `crown`: the logo's crown, loaded; `still`: for someone who wants less motion, it
// only fades in.
export function endingOn(canvas, context, layout, { crown, words, stacks, still = false }) {
  let made = null;
  return (seconds) => {
    made ||= prepare(canvas, context, layout, { words, stacks });
    draw(context, made, still ? ENDING_SECONDS : Math.max(0, seconds), { crown, words, stacks });
    if (!still) return;
    const shown = smooth(share([0, 0.5], seconds));
    context.save();
    context.globalAlpha = 1 - shown;
    context.drawImage(made.card, 0, 0);
    context.restore();
  };
}

const copyOf = (source, x, y, width, height) => {
  const canvas = document.createElement("canvas");
  Object.assign(canvas, { width, height });
  canvas.getContext("2d").drawImage(source, x, y, width, height, 0, 0, width, height);
  return canvas;
};

// What stays the same while it plays: the last picture, the room behind it, and where everything ends up.
function prepare(canvas, context, layout, { words, stacks }) {
  const { width, height, frame } = layout;
  const card = copyOf(canvas, 0, 0, width, height);
  const last = copyOf(canvas, frame.x, frame.y, frame.width, frame.height);
  const room = document.createElement("canvas");
  Object.assign(room, { width, height });
  drawBackdrop(room.getContext("2d"), last, { width, height });
  // The apps draw over the top and the bottom of a video that fills the screen: nothing goes there (as on its card).
  const [top, bottom] = height > width * 1.5 ? [height * 0.13, height * 0.8] : [height * 0.075, height * 0.95];
  const measure = (text, size, font) => {
    context.font = fontOf(size, font, stacks);
    return context.measureText(text).width;
  };
  const tall = bottom - top;
  const name = Math.min((width * 0.78) / measure("PicturePlayoff", 1000, "display") * 1000, tall * 0.145);
  const note = Math.min(name * 0.34, ((width * 0.8) / measure(words.made, 1000, "text")) * 1000);
  const address = name * 0.42;
  const pill = { height: address * 1.9, width: measure(SITE.toLowerCase(), address, "display") + address * 1.7 };
  const gap = name * 0.4;
  const below = gap + note * 1.25 + name * 0.95 + gap * 0.75 + pill.height;
  // The golden frame: the logo's, in the picture's own shape. The crown stands over its top.
  const ratio = frame.width / frame.height;
  const inside = Math.min((tall - below) / 1.72, (width * 0.8) / (ratio + 0.38));
  const picture = { width: inside * ratio, height: inside, edge: inside * 0.19 };
  const used = inside * 1.72 + below;
  const start = top + (tall - used) / 2;
  picture.x = width / 2;
  picture.y = start + inside * (1.72 - 0.19 - 0.5);
  const noteY = start + inside * 1.72 + gap;
  const nameY = noteY + note * 1.25;
  return {
    width, height, frame, card, last, room, picture,
    note: { size: note, y: noteY + note * 0.8 }, name: { size: name, y: nameY + name * 0.76 },
    pill: { ...pill, size: address, x: (width - pill.width) / 2, y: nameY + name * 0.95 + gap * 0.75 },
  };
}

function rounded(context, x, y, width, height, radius) {
  context.beginPath();
  context.moveTo(x + radius, y);
  context.arcTo(x + width, y, x + width, y + height, radius);
  context.arcTo(x + width, y + height, x, y + height, radius);
  context.arcTo(x, y + height, x, y, radius);
  context.arcTo(x, y, x + width, y, radius);
  context.closePath();
}

function draw(context, made, at, { crown, words, stacks }) {
  const { width, height } = made;
  context.save();
  context.textBaseline = "alphabetic";
  context.textAlign = "center";
  context.globalAlpha = 1;
  context.drawImage(made.card, 0, 0);
  context.globalAlpha = smooth(share([0, 0.35], at));
  context.drawImage(made.room, 0, 0, width, height);
  context.globalAlpha = 1;
  drawFrame(context, made, at, crown);
  drawWords(context, made, at, { words, stacks });
  context.restore();
}

// The last picture, from its place on the card to the golden frame, which hangs a little askew. Then the crown.
function drawFrame(context, { frame, last, picture }, at, crown) {
  const pull = smooth(share(PULL, at));
  const scale = Math.exp(Math.log(frame.height / picture.height) * (1 - pull)); // evenly, as a camera pulls back
  const near = (scale - 1) / (frame.height / picture.height - 1 || 1); // 1: as large as on the card
  const x = picture.x + (frame.x + frame.width / 2 - picture.x) * near;
  const y = picture.y + (frame.y + frame.height / 2 - picture.y) * near;
  const landed = share([CROWN[0] + 0.25, CROWN[1] + 0.1], at); // the crown's weight, for a moment
  const { width: w, height: h } = picture;
  const edge = picture.edge * smooth(share(GOLD, at));
  context.save();
  context.translate(x, y + Math.sin(landed * Math.PI) * h * 0.03);
  context.rotate((TILT * pull * Math.PI) / 180);
  context.scale(scale, scale);
  context.save();
  context.shadowColor = `rgba(0, 0, 0, ${0.5 * pull})`;
  context.shadowBlur = h * 0.2 * scale;
  context.shadowOffsetY = h * 0.05 * scale;
  context.fillStyle = AMBER;
  rounded(context, -w / 2 - edge, -h / 2 - edge, w + 2 * edge, h + 2 * edge, edge * 1.5 * pull + 0.01);
  context.fill();
  context.restore();
  context.save();
  rounded(context, -w / 2, -h / 2, w, h, edge * 0.7 * pull + 0.01);
  context.clip();
  context.imageSmoothingQuality = "high";
  context.drawImage(last, -w / 2, -h / 2, w, h);
  context.restore();
  if (pull > 0) {
    context.globalAlpha = pull;
    context.strokeStyle = GOLD_EDGE;
    context.lineWidth = edge * 0.14;
    context.lineCap = "round";
    rounded(context, -w / 2, -h / 2, w, h, edge * 0.7 * pull + 0.01);
    context.stroke();
    context.beginPath();
    for (const [right, low] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) {
      context.moveTo(right * (w / 2 + edge * 0.5), low * (h / 2 + edge * 0.5));
      context.lineTo(right * (w / 2 - edge * 0.02), low * (h / 2 - edge * 0.02));
    }
    context.stroke();
    context.globalAlpha = 1;
  }
  const falling = share(CROWN, at);
  if (falling > 0 && crown) {
    const crownWidth = h * 0.98;
    const crownHeight = (crownWidth * crown.naturalHeight) / crown.naturalWidth;
    context.globalAlpha = Math.min(1, falling * 4);
    context.translate(h * 0.2, -h / 2 - edge + crownHeight * 0.2 - (1 - drop(falling)) * h * 1.1);
    context.rotate((CROWN_TILT * Math.PI) / 180);
    context.drawImage(crown, -crownWidth / 2, -crownHeight, crownWidth, crownHeight);
  }
  context.restore();
}

function drawWords(context, { width, note, name, pill }, at, { words, stacks }) {
  const shown = share(NAME, at);
  if (shown > 0) {
    const rise = (1 - slow(shown)) * name.size * 0.5;
    context.globalAlpha = shown;
    context.fillStyle = HAZE;
    context.font = fontOf(note.size, "text", stacks);
    context.fillText(words.made, width / 2, note.y + rise);
    context.font = fontOf(name.size, "display", stacks);
    const parts = [["Picture", FLOOD], ["Playoff", AMBER]];
    const widths = parts.map(([text]) => context.measureText(text).width);
    let x = (width - widths[0] - widths[1]) / 2;
    context.textAlign = "left";
    parts.forEach(([text, color], index) => {
      context.fillStyle = color;
      context.fillText(text, x, name.y + rise);
      x += widths[index];
    });
  }
  // The address, typed where addresses go.
  const opening = share(ADDRESS, at);
  if (!opening) return;
  const wide = pill.width * (0.86 + 0.14 * slow(opening));
  context.globalAlpha = opening;
  context.fillStyle = FLOOD;
  rounded(context, (width - wide) / 2, pill.y, wide, pill.height, pill.height / 2);
  context.fill();
  const site = SITE.toLowerCase();
  const typing = share(TYPED, at);
  const typed = site.slice(0, Math.round(typing * site.length));
  context.font = fontOf(pill.size, "display", stacks);
  context.fillStyle = NIGHT;
  context.textAlign = "left";
  const left = (width - context.measureText(site).width) / 2;
  context.fillText(typed, left, pill.y + pill.height / 2 + pill.size * 0.36);
  if (typing < 1) context.fillRect(left + context.measureText(typed).width + pill.size * 0.06, pill.y + pill.height * 0.24, pill.size * 0.07, pill.height * 0.52);
}
