// Share cards: a picture (or a movie) laid out for a social network, drawn on a canvas. share.js shows them, lib/film.js
// makes videos of them and lib/ending.js ends those. Nothing here touches the page or the server.
//
// The picture is the point: nothing is ever drawn over it, and nobody should have to choose between a large picture and
// one that says where it's from. So the border is as thin as it gets. Two shapes:
// - "own" keeps the picture's own shape, so a feed shows it as large as it would without a border: a hair of a frame all
//   around, and on its lower edge the round's topic (the joke's setup) and the game's address.
// - "tall" fills a phone's screen (TikTok, Reels, Stories). The apps leave room above and below a wide picture there, so
//   the picture has the whole width all the same, and the words get that room. Around them is the picture itself, out of
//   focus and dark, so each card has its own picture's light.

export const SITE = "PicturePlayoff.com"; // the address on the card. A fork with a site of its own puts it here.
export const SHAPES = ["own", "tall"];

export const NIGHT = "#0B1A45";
export const FLOOD = "#F3F6FF";
export const HAZE = "#B9C6EA";
export const AMBER = "#FFB81C";

// The apps draw their own buttons and captions over a tall video: nothing that has to be read goes under them. The top
// 13% is Stories' and TikTok's bars, the bottom 20% the caption and the reply box (Instagram asks for 14% and 20%).
const TALL = { width: 1080, height: 1920, top: 250, bottom: 384, side: 64, title: 104, lines: 4, gap: 44 };
// The thin frame, in hundredths of the card's width: its edge, and the least its lower edge takes with the words on it.
const EDGE = 0.8;
const STRIP = 5.2;
const LARGEST = 2048; // a picture's card is this wide at most: Facebook's largest, so it isn't made smaller there
const LARGEST_VIDEO = 1440; // what every phone plays, and no more dots than a phone's screen has (a video encoder's limit):
const DOTS = 1080 * 1920;
const LEADING = 1.02; // a title's lines are set tight, as the game sets its topics

const even = (value) => 2 * Math.round(value / 2); // a video's sides must be even

// ------------------------------------------------------------------- words
// What a line can break between: words, and in Chinese and Japanese, written without spaces, every character (with the
// punctuation after it, which never starts a line).
const PIECE = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}][，。！？、；：）》」』”’…]*|[^\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]+/gu;

function pieces(text) {
  const words = String(text).split(/\s+/).filter(Boolean);
  return words.flatMap((word, index) => word.match(PIECE).map((piece, at) => ({ text: piece, space: index > 0 && at === 0 })));
}

function wrap(parts, width, measure) {
  const lines = [];
  let line = "";
  for (const part of parts) {
    const longer = line ? `${line}${part.space ? " " : ""}${part.text}` : part.text;
    if (line && measure(longer) > width) {
      lines.push(line);
      line = part.text;
    } else {
      line = longer;
    }
  }
  if (line) lines.push(line);
  return lines;
}

// The words in as few lines as they fit, all about as long (never one word left alone on the last line), at the
// largest size that fits `width` and `height`, from `size` down to `least`: { size, lines, cut } (cut: too long even
// so, and the end left out). `most`: lines at most; `measure(text, size)`: a text's width.
export function fitTitle(text, { width, height, size, least = 44, most, measure }) {
  const parts = pieces(text);
  if (!parts.length) return null;
  for (let now = size; now >= least; now -= size / 24) {
    const at = (value) => measure(value, now);
    const lines = wrap(parts, width, at);
    if (lines.length <= most && lines.length * now * LEADING <= height && lines.every((line) => at(line) <= width)) {
      return { size: now, lines: evenLines(parts, lines.length, width, at), cut: false };
    }
  }
  const at = (value) => measure(value, least);
  const room = Math.max(1, Math.min(most, Math.floor(height / (least * LEADING))));
  const lines = wrap(parts, width, at);
  const cut = lines.length > room;
  const shorten = (line, ending) => {
    let kept = line;
    while (kept.length > 1 && at(kept + ending) > width) kept = [...kept].slice(0, -1).join("").trimEnd();
    return kept + (ending || (kept !== line ? "…" : ""));
  };
  return { size: least, cut, lines: lines.slice(0, room).map((line, index) => shorten(line, cut && index === room - 1 ? "…" : "")) };
}

// The same number of lines, as even as they get: the narrowest width that takes no more of them.
function evenLines(parts, count, width, at) {
  let low = 0;
  let high = width;
  for (let i = 0; i < 12; i += 1) {
    const middle = (low + high) / 2;
    const lines = wrap(parts, middle, at);
    if (lines.length <= count && lines.every((line) => at(line) <= middle)) high = middle;
    else low = middle;
  }
  return wrap(parts, high, at);
}

// ------------------------------------------------------------------ layout
// Where everything goes on a card: { width, height, frame (the picture), title, sign }. `ratio`: the picture's width
// over its height; `source`: its width in pixels; `title`: the topic ("" for none); `signed`: with the border, and on it
// where the picture is from; `measure(text, size, font)`: a text's width ("display" or "text").
export function cardLayout({ shape, ratio, source = 2048, title = "", signed = true, video = false, measure }) {
  return shape === "tall" ? tallLayout(TALL, { ratio, title, signed, measure })
    : ownLayout({ ratio, source, title, signed, video, measure });
}

const KICKER = { size: 38, height: 50 }; // the topic's label
const TOPIC_ROOM = 150; // what the topic gets at least, when a portrait picture could take it all

function tallLayout(box, { ratio, title, signed, measure }) {
  const { width, height, gap } = box;
  const room = height - box.top - box.bottom;
  const sign = signed ? { size: 56, note: 32, height: 108 } : null;
  const below = sign ? gap + sign.height : 0;
  // As wide as the card. A portrait picture is only as tall as the words leave it (without words, as tall as the card).
  const most = title || sign ? room - below - (title ? KICKER.height + TOPIC_ROOM + gap : 0) : height;
  const tall = width / ratio > most;
  const frame = { x: 0, y: 0, width: even(tall ? most * ratio : width), height: even(tall ? most : width / ratio) };
  frame.x = Math.round((width - frame.width) / 2);
  const words = fitTitle(title, {
    width: width - 2 * box.side, height: room - frame.height - below - gap - KICKER.height, size: box.title, most: box.lines,
    measure: (text, size) => measure(text, size, "display"),
  });
  const titleHeight = words ? words.lines.length * words.size * LEADING : 0;
  const above = words ? KICKER.height + titleHeight + gap : 0;
  // The words and the picture sit together in the middle of what the apps leave free. Without words, the picture alone
  // is in the middle of the card.
  frame.y = Math.round(words || sign ? box.top + (room - above - frame.height - below) / 2 + above : (height - frame.height) / 2);
  const y = frame.y - gap - titleHeight;
  return {
    width, height, backdrop: true, frame,
    title: words ? { ...words, x: width / 2, y, kicker: { size: KICKER.size, y: y - KICKER.height } } : null,
    sign: sign ? { ...sign, x: width / 2, y: frame.y + frame.height + gap, align: "center" } : null,
  };
}

function ownLayout({ ratio, source, title, signed, video, measure }) {
  const edged = signed || Boolean(title);
  const most = video ? Math.min(LARGEST_VIDEO, Math.sqrt(DOTS * ratio) * (edged ? 0.95 : 1)) : LARGEST;
  // A picture keeps (up to) all its dots, and a small one is drawn larger so that the words on its edge are sharp.
  const width = 2 * Math.floor(Math.min(Math.max(source, 1080) * (edged ? 1 + EDGE / 50 : 1), most) / 2);
  const side = edged ? even((width * EDGE) / 100) : 0;
  const frame = { x: side, y: side, width: width - 2 * side };
  frame.height = even(frame.width / ratio);
  if (!edged) return { width, height: frame.height, backdrop: false, frame, edge: null, title: null, sign: null };
  const unit = width / 100;
  const sign = signed ? { size: unit * 2.7, x: width - side - unit * 1.1, align: "right" } : null;
  const room = width - 2 * side - unit * 2.2 - (sign ? signWidth(sign, measure) + unit * 3 : 0);
  // One line, or more and smaller ones for a long topic, whose edge is a little wider then.
  const words = [[3.1, 2.5, 1], [2.4, 2, 2], [2, 1.7, 3]].reduce((found, [size, least, lines]) => (found && !found.cut ? found
    : fitTitle(title, { width: room, height: Infinity, size: unit * size, least: unit * least, most: lines, measure: (text, at) => measure(text, at, "display") })), null);
  const tall = words ? words.lines.length * words.size * LEADING : 0;
  const strip = even(Math.max(unit * STRIP, tall + unit * 1.8));
  const top = frame.y + frame.height;
  if (sign) Object.assign(sign, { y: top, height: strip });
  return {
    width, height: top + strip, backdrop: false, frame, edge: { y: top, height: strip },
    title: words ? { ...words, x: side + unit * 1.1, y: top + (strip - tall) / 2, align: "left", kicker: null } : null,
    sign,
  };
}

const LOGO_RATIO = 308 / 360; // the crowned picture (components.js: logoMark)

const signWidth = (sign, measure) => sign.size * (1.5 * LOGO_RATIO + 0.36) + measure(SITE, sign.size, "display");

// ----------------------------------------------------------------- drawing
export const fontOf = (size, font, stacks) => `${font === "display" ? 700 : 600} ${size}px ${stacks[font]}`;

// The room around the picture: the picture itself, filling the card, far out of focus and dark, so the light in it
// matches. Blurred by hand (Safari's canvas has no blur), small, then drawn large, with a grain too fine to see that
// keeps its soft gradients from turning into stripes once a network has compressed it. However bright the picture,
// the room stays dark enough to read the words on (BRIGHTEST, of 255).
const BRIGHTEST = 78;

export function drawBackdrop(context, picture, { width, height }) {
  const small = document.createElement("canvas");
  small.width = 72;
  small.height = Math.round((72 * height) / width);
  const paint = small.getContext("2d", { willReadFrequently: true });
  const [w, h] = sizeOf(picture);
  const zoom = Math.max(small.width / w, small.height / h) * 1.1;
  paint.drawImage(picture, (small.width - w * zoom) / 2, (small.height - h * zoom) / 2, w * zoom, h * zoom);
  const image = paint.getImageData(0, 0, small.width, small.height);
  for (let pass = 0; pass < 3; pass += 1) blur(image, 6);
  const { data } = image;
  const light = new Float32Array(small.width * small.height * 3);
  let most = 1;
  for (let i = 0; i < small.width * small.height; i += 1) {
    const luma = 0.299 * data[i * 4] + 0.587 * data[i * 4 + 1] + 0.114 * data[i * 4 + 2];
    most = Math.max(most, luma);
    for (let c = 0; c < 3; c += 1) light[i * 3 + c] = Math.max(0, luma + (data[i * 4 + c] - luma) * 1.5); // blurring grays colors
  }
  const level = Math.min(0.62, BRIGHTEST / most);
  const night = [5, 11, 30];
  const half = document.createElement("canvas"); // half the card's size is plenty for something this soft
  half.width = Math.round(width / 2);
  half.height = Math.round(height / 2);
  const large = half.getContext("2d");
  const out = large.createImageData(half.width, half.height);
  let noise = 1234567;
  for (let y = 0; y < half.height; y += 1) {
    const v = Math.max(0, ((y + 0.5) / half.height) * small.height - 0.5);
    const y0 = Math.floor(v);
    const y1 = Math.min(small.height - 1, y0 + 1);
    const fy = v - y0;
    const shade = level * (1 - 0.4 * Math.abs((y / half.height) * 2 - 1) ** 1.5); // darker toward the top and the bottom
    for (let x = 0; x < half.width; x += 1) {
      const u = Math.max(0, ((x + 0.5) / half.width) * small.width - 0.5);
      const x0 = Math.floor(u);
      const x1 = Math.min(small.width - 1, x0 + 1);
      const fx = u - x0;
      noise = (Math.imul(noise, 1664525) + 1013904223) | 0;
      const grain = (((noise >>> 16) & 255) / 255 - 0.5) * 3;
      const at = (y * half.width + x) * 4;
      for (let c = 0; c < 3; c += 1) {
        const top = light[(y0 * small.width + x0) * 3 + c] * (1 - fx) + light[(y0 * small.width + x1) * 3 + c] * fx;
        const low = light[(y1 * small.width + x0) * 3 + c] * (1 - fx) + light[(y1 * small.width + x1) * 3 + c] * fx;
        out.data[at + c] = (top * (1 - fy) + low * fy) * shade + night[c] + grain;
      }
      out.data[at + 3] = 255;
    }
  }
  large.putImageData(out, 0, 0);
  context.drawImage(half, 0, 0, width, height);
}

// A picture's own size, whatever holds it: an image, a bitmap, a video or one of its frames.
export function sizeOf(source) {
  return [source.naturalWidth || source.videoWidth || source.displayWidth || source.width,
    source.naturalHeight || source.videoHeight || source.displayHeight || source.height];
}

function blur(image, radius) {
  const { data, width, height } = image;
  const line = new Float32Array(Math.max(width, height) * 3);
  const pass = (count, length, index) => {
    for (let i = 0; i < count; i += 1) {
      for (let j = 0; j < length; j += 1) for (let c = 0; c < 3; c += 1) line[j * 3 + c] = data[index(i, j) + c];
      for (let j = 0; j < length; j += 1) {
        for (let c = 0; c < 3; c += 1) {
          let sum = 0;
          for (let d = -radius; d <= radius; d += 1) sum += line[Math.min(length - 1, Math.max(0, j + d)) * 3 + c];
          data[index(i, j) + c] = sum / (2 * radius + 1);
        }
      }
    }
  };
  pass(height, width, (row, col) => (row * width + col) * 4);
  pass(width, height, (col, row) => (row * width + col) * 4);
}

// Everything on the card but the picture itself. `words`: { topic, made } ("Topic", "Made in the party game"), in the
// screen's language; `logo`: the crowned picture, loaded; `stacks`: the page's font stacks ({ display, text }).
export function drawCard(context, layout, { picture, logo, words, stacks }) {
  const { width, height, frame, title, sign } = layout;
  if (layout.backdrop) {
    drawBackdrop(context, picture, layout);
    // A soft shadow lifts the picture off the room behind it.
    context.save();
    context.shadowColor = "rgba(0, 0, 0, 0.55)";
    context.shadowBlur = 60;
    context.fillStyle = "#000";
    context.fillRect(frame.x, frame.y, frame.width, frame.height);
    context.restore();
  } else if (layout.edge) {
    context.fillStyle = NIGHT;
    context.fillRect(0, 0, width, height);
  }
  context.textBaseline = "alphabetic";
  if (title) {
    context.textAlign = title.align || "center";
    if (title.kicker) {
      spaced(context, words.topic, title.x, title.kicker.y + title.kicker.size * 0.86, title.kicker.size, stacks);
    }
    context.fillStyle = FLOOD;
    context.font = fontOf(title.size, "display", stacks);
    title.lines.forEach((line, index) => context.fillText(line, title.x, title.y + title.size * (0.86 + index * LEADING)));
  }
  if (sign) drawSign(context, sign, { logo, words, stacks });
}

// The topic's label, in amber with room between its letters, as the game sets its small headings.
function spaced(context, text, x, y, size, stacks) {
  context.fillStyle = AMBER;
  context.font = fontOf(size, "display", stacks);
  if ("letterSpacing" in context) context.letterSpacing = `${size * 0.08}px`;
  context.fillText(text, x, y);
  if ("letterSpacing" in context) context.letterSpacing = "0px";
}

// The picture in its place on the card, whole; or, for a video, as the camera sees it at that moment (`view`: { under,
// over, mix }, two poses and how much the one above shows: lib/moves.js, which the picture viewer moves by too).
const WHOLE = { x: 0.5, y: 0.5, zoom: 1, tilt: 0 };

export function drawPicture(context, frame, picture, view = null) {
  context.save();
  context.beginPath();
  context.rect(frame.x, frame.y, frame.width, frame.height);
  context.clip();
  context.imageSmoothingEnabled = true;
  context.imageSmoothingQuality = "high";
  if (!view || view.mix < 0.999) drawPose(context, frame, picture, view?.under || WHOLE);
  if (view && view.mix > 0.001) {
    context.globalAlpha = Math.min(1, view.mix);
    drawPose(context, frame, picture, view.over);
  }
  context.restore();
}

// The same place on screen as cameraTransform gives a picture that fills its frame. (One of another shape is cropped
// to it: a movie's picture stands in for it until its first frame has loaded.)
function drawPose(context, { x, y, width, height }, picture, pose) {
  const [w, h] = sizeOf(picture);
  const fill = Math.max(width / w, height / h);
  const angle = (pose.tilt * Math.PI) / 180;
  const across = (pose.x - 0.5) * width;
  const down = (pose.y - 0.5) * height;
  context.save();
  context.translate(x + width / 2 - (Math.cos(angle) * across - Math.sin(angle) * down) * pose.zoom,
    y + height / 2 - (Math.sin(angle) * across + Math.cos(angle) * down) * pose.zoom);
  context.rotate(angle);
  context.scale(pose.zoom, pose.zoom);
  context.drawImage(picture, (-w * fill) / 2, (-h * fill) / 2, w * fill, h * fill);
  context.restore();
}

// Where the picture is from: the logo and the name, which is the address. Where there's room (`sign.note`), a quiet "Made
// in the party game" goes over it.
function drawSign(context, sign, { logo, words, stacks }) {
  const logoHeight = sign.size * 1.5;
  const logoWidth = logoHeight * LOGO_RATIO;
  const gap = sign.size * 0.36;
  context.font = fontOf(sign.note || sign.size, "text", stacks);
  const noteWidth = sign.note ? context.measureText(words.made).width : 0;
  context.font = fontOf(sign.size, "display", stacks);
  const total = logoWidth + gap + Math.max(nameWidth(context), noteWidth);
  const left = sign.align === "right" ? sign.x - total : sign.x - total / 2;
  const middle = sign.y + sign.height / 2;
  if (logo) context.drawImage(logo, left, middle - logoHeight / 2, logoWidth, logoHeight);
  const x = left + logoWidth + gap;
  drawName(context, x, middle + sign.size * (sign.note ? 0.58 : 0.36));
  if (!sign.note) return;
  context.fillStyle = HAZE;
  context.font = fontOf(sign.note, "text", stacks);
  context.fillText(words.made, x, middle - sign.size * 0.36);
}

// The address in the title's two colors, Picture in white and Playoff in amber, in the font that's set.
const NAME = [["Picture", FLOOD], ["Playoff", AMBER], [SITE.slice("PicturePlayoff".length), HAZE]];
const nameWidth = (context) => NAME.reduce((sum, [text]) => sum + context.measureText(text).width, 0);

function drawName(context, x, y) {
  context.textAlign = "left";
  for (const [text, color] of NAME) {
    context.fillStyle = color;
    context.fillText(text, x, y);
    x += context.measureText(text).width;
  }
}
