// Videos for sharing, made by the browser itself: a card (lib/card.js) whose picture moves with its music, or a winner
// video on its card. An MP4 with H.264 pictures and AAC sound, which every social network takes. Nothing leaves the
// device, and the game needs no video tools of its own.
//
// Two ways, whichever this browser has (filmWay):
// - "fast": the browser's encoders (WebCodecs), frame by frame, usually several times faster than it plays. Safari has
//   them on any page (iPhones and iPads from iOS 26), Chrome and Edge only on this computer itself or over https.
// - "live": the browser records the card while it plays, so it takes as long as the video, and the page has to stay
//   open and on screen. Chrome and Edge on another device on the Wi-Fi, and older iPhones.
// Firefox has neither with sound that the networks take.
import { audioEntry, lengthenSound, readMp4, soundDescription, videoEntry, writeMp4 } from "./mp4.js";

const RATE = 48000; // the sound's samples a second
const SOUND_BITS = 192000;
const PICTURE_CODECS = ["avc1.640028", "avc1.4d0028", "avc1.42e028"]; // H.264 High, Main, Baseline, all at level 4
const RECORDERS = ["avc1.640028", "avc1.4d0028", "avc1.42E01E", "avc1"].map((codec) => `video/mp4;codecs=${codec},mp4a.40.2`);
const TRY_MS = 1200; // how long an encoder has to answer when it's tried out,
const STALL_MS = 8000; // and in the middle of a video, before it's taken to be stuck
const QUEUE = 6; // frames waiting for the encoder at most: more would fill a phone's memory

// About a tenth of a bit for every dot of every frame: clean on a phone, and a 30-second video stays around 25 MB.
const bitrateOf = (width, height, fps) => Math.round(Math.max(2.5e6, width * height * fps * 0.11));

// A short rest now and then, so the page can draw and answer taps. (Not while its tab is hidden: there's nothing to
// draw, and a browser makes a hidden page's timers wait a second each.)
let rested = 0;
async function breathe() {
  if (document.hidden || performance.now() - rested < 20) return;
  await new Promise((resolve) => { setTimeout(resolve, 0); });
  rested = performance.now();
}

// Until an encoder or a decoder has worked off enough of its queue (`ready`). It says so itself, hidden page or not;
// the timer is for a browser whose codecs don't, and to notice one that has gone silent.
function until(codec, ready) {
  if (ready()) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const since = performance.now();
    let timer = 0;
    const look = () => {
      const stalled = performance.now() - since > STALL_MS;
      if (!ready() && !stalled) return;
      clearInterval(timer);
      codec.removeEventListener("dequeue", look);
      if (ready()) resolve();
      else reject(new Stalled());
    };
    codec.addEventListener("dequeue", look);
    timer = setInterval(look, 15);
  });
}

// The last of what an encoder or a decoder has: flush() of one that has gone silent would never end.
const finish = (codec) => Promise.race([codec.flush(), new Promise((_, reject) => { setTimeout(() => reject(new Stalled()), STALL_MS); })]);

class Stalled extends Error {
  constructor() { super("The video encoder stopped answering."); }
}

const cancelled = () => new DOMException("Cancelled", "AbortError");
const check = (signal) => { if (signal?.aborted) throw cancelled(); };

const settingsFor = (codec, width, height, fps) => (
  { codec, width, height, framerate: fps, bitrate: bitrateOf(width, height, fps), latencyMode: "quality", avc: { format: "avc" } });

// Whether an encoder really encodes. A browser may say it does and then never answer: the iPhone simulator's Safari
// takes four frames at a time, and its H.264 High and Main want more than that before the first one comes out
// (2026-12-24). So each kind is given eight frames first, and has to answer. Remembered for this visit.
const tried = new Map();
function works(codec) {
  if (!tried.has(codec)) tried.set(codec, tryOut(settingsFor(codec, 1080, 1920, 30)));
  return tried.get(codec);
}

async function tryOut(config) {
  try {
    if (!(await VideoEncoder.isConfigSupported(config)).supported) return false;
  } catch {
    return false; // a browser that doesn't know one of these settings
  }
  let encoder = null;
  const answered = new Promise((resolve) => {
    setTimeout(() => resolve(false), TRY_MS);
    try {
      encoder = new VideoEncoder({ output: () => resolve(true), error: () => resolve(false) });
      encoder.configure(config);
      const canvas = document.createElement("canvas");
      Object.assign(canvas, { width: config.width, height: config.height });
      canvas.getContext("2d").fillRect(0, 0, config.width, config.height);
      for (let i = 0; i < 8; i += 1) {
        const frame = new VideoFrame(canvas, { timestamp: Math.round((i * 1e6) / 30) });
        encoder.encode(frame, { keyFrame: i === 0 });
        frame.close();
      }
    } catch {
      resolve(false);
    }
  });
  const ok = await answered;
  if (encoder && encoder.state !== "closed") encoder.close();
  return ok;
}

async function pictureConfig(width, height, fps) {
  if (typeof VideoEncoder !== "function" || typeof VideoFrame !== "function") return null;
  for (const codec of PICTURE_CODECS) if (await works(codec)) return settingsFor(codec, width, height, fps);
  return null;
}

async function soundConfig() {
  if (typeof AudioEncoder !== "function" || typeof AudioData !== "function") return null;
  const config = { codec: "mp4a.40.2", sampleRate: RATE, numberOfChannels: 2, bitrate: SOUND_BITS };
  try {
    return (await AudioEncoder.isConfigSupported(config)).supported ? config : null;
  } catch {
    return null;
  }
}

function recorderType() {
  if (typeof MediaRecorder !== "function" || typeof HTMLCanvasElement.prototype.captureStream !== "function") return "";
  return RECORDERS.find((type) => MediaRecorder.isTypeSupported(type)) || "";
}

// How this browser can make a video this large: "fast", "live", or "" when it can't.
export async function filmWay({ width = 1080, height = 1920, fps = 30 } = {}) {
  if (await pictureConfig(width, height, fps) && await soundConfig()) return "fast";
  return recorderType() ? "live" : "";
}

// ------------------------------------------------------------------- sound
// A piece of music at the rate the encoder takes, `seconds` of it, its last moment faded so it never ends in a click.
export async function loadSound(url, signal) {
  const response = await fetch(url, { signal });
  if (!response.ok) throw new Error(`The music didn't load (${response.status}).`);
  const Offline = window.OfflineAudioContext || window.webkitOfflineAudioContext;
  const context = new Offline(2, 1, RATE);
  const data = await response.arrayBuffer();
  return new Promise((resolve, reject) => { context.decodeAudioData(data, resolve, reject)?.catch?.(() => {}); });
}

function samplesOf(sound, seconds) {
  const whole = Math.round(seconds * RATE);
  const length = Math.min(sound.length, whole);
  const fade = Math.min(length, Math.round(0.25 * RATE));
  return [0, 1].map((channel) => {
    const samples = new Float32Array(whole); // silent from where the music is over
    samples.set(sound.getChannelData(Math.min(channel, sound.numberOfChannels - 1)).subarray(0, length));
    for (let i = 0; i < fade; i += 1) samples[length - 1 - i] *= i / fade;
    return samples;
  });
}

async function encodeSound(sound, seconds, signal) {
  const [left, right] = samplesOf(sound, seconds);
  const samples = [];
  let config = null;
  let problem = null;
  const encoder = new AudioEncoder({
    output: (chunk, about) => {
      if (about?.decoderConfig?.description) config = soundDescription(bytesOf(about.decoderConfig.description));
      const data = new Uint8Array(chunk.byteLength);
      chunk.copyTo(data);
      samples.push({ data, pts: 0, duration: 1024, key: true });
    },
    error: (error) => { problem = error; },
  });
  encoder.configure(await soundConfig());
  const step = RATE / 10;
  for (let at = 0; at < left.length; at += step) {
    check(signal);
    if (problem) throw problem;
    const count = Math.min(step, left.length - at);
    const planes = new Float32Array(count * 2);
    planes.set(left.subarray(at, at + count), 0);
    planes.set(right.subarray(at, at + count), count);
    const data = new AudioData({ format: "f32-planar", sampleRate: RATE, numberOfFrames: count, numberOfChannels: 2, timestamp: Math.round((at / RATE) * 1e6), data: planes });
    encoder.encode(data);
    data.close();
    await until(encoder, () => encoder.encodeQueueSize < 40 || problem);
  }
  await finish(encoder);
  encoder.close();
  if (problem) throw problem;
  // AAC-LC, 48 kHz, stereo, for an encoder that doesn't describe itself.
  return { kind: "audio", timescale: RATE, entry: audioEntry({ rate: RATE, channels: 2, config: config || Uint8Array.of(0x11, 0x90), bitrate: SOUND_BITS }), samples };
}

const bytesOf = (source) => (ArrayBuffer.isView(source) ? new Uint8Array(source.buffer, source.byteOffset, source.byteLength).slice() : new Uint8Array(source).slice());

// ---------------------------------------------------------------- pictures
// The card's frames, encoded one after another: add(seconds) takes the canvas as it is now, done() gives the track.
async function frameEncoder(canvas, fps, signal) {
  const config = await pictureConfig(canvas.width, canvas.height, fps);
  if (!config) throw new Error("This browser can't encode video.");
  const chunks = [];
  let about = null;
  let problem = null;
  let count = 0;
  const encoder = new VideoEncoder({
    output: (chunk, meta) => {
      if (meta?.decoderConfig?.description) about = { avcC: bytesOf(meta.decoderConfig.description), colors: meta.decoderConfig.colorSpace || null };
      const data = new Uint8Array(chunk.byteLength);
      chunk.copyTo(data);
      chunks.push({ data, at: chunk.timestamp, key: chunk.type === "key" });
    },
    error: (error) => { problem = error; },
  });
  encoder.configure(config);
  return {
    async add(seconds) {
      check(signal);
      if (problem) throw problem;
      const frame = new VideoFrame(canvas, { timestamp: Math.round(seconds * 1e6), duration: Math.round(1e6 / fps) });
      encoder.encode(frame, { keyFrame: count % Math.round(fps * 2) === 0 });
      frame.close();
      count += 1;
      await breathe();
      await until(encoder, () => encoder.encodeQueueSize < QUEUE || problem || signal?.aborted);
    },
    async done() {
      await finish(encoder);
      encoder.close();
      if (problem) throw problem;
      if (!about) throw new Error("The encoder didn't describe its video.");
      // On a clock of 600 ticks a second per frame, and each one as long as until the next one shows.
      const timescale = Math.round(fps * 600);
      const samples = chunks.map((chunk) => ({ data: chunk.data, pts: Math.round((chunk.at / 1e6) * timescale), duration: 600, key: chunk.key }));
      const times = samples.map((sample) => sample.pts).sort((a, b) => a - b);
      samples.forEach((sample, index) => { if (index + 1 < times.length) sample.duration = times[index + 1] - times[index]; });
      return { kind: "video", timescale, width: canvas.width, height: canvas.height, entry: videoEntry({ width: canvas.width, height: canvas.height, ...about }), samples };
    },
    stop() { if (encoder.state !== "closed") encoder.close(); },
  };
}

const mp4Blob = (tracks) => new Blob(writeMp4(tracks), { type: "video/mp4" });

// -------------------------------------------------- a picture with its music
// `canvas`: the card, drawn; `draw(seconds)`: draws the picture as it is at that moment of the music; `sound`: the
// music (loadSound); `seconds`: how long the video is; `way`: filmWay's; `onProgress(share)`: how far it is, 0 to 1;
// `onStream(stream)`: what's being recorded, for a <video> on the page (a phone keeps its screen on while one plays).
// `ending`: what comes after it (lib/ending.js), { seconds, begin }: begin() gives its draw(seconds), a new one for each try.
// An encoder that goes silent halfway is given up on, and the video recorded instead.
export async function filmPicture(options) {
  return withFallback(options, encodePicture, recordPicture);
}

// ------------------------------------------------------- a movie on its card
// `url`: the movie; `paint(image)`: draws a frame of it on the card. Its sound is kept as it is.
export async function filmMovie(options) {
  return withFallback(options, encodeMovie, recordMovie);
}

async function withFallback({ way, onProgress = () => {}, onStream = () => {}, ...options }, encode, live) {
  const rest = { ...options, onProgress, onStream };
  if (way === "live") return live(rest);
  try {
    return await encode(rest);
  } catch (error) {
    if (error?.name === "AbortError" || !recorderType()) throw error;
    console.warn("Recording the video instead:", error);
    return live(rest);
  }
}

// The whole of it: the video itself, and then its ending.
function withEnding({ draw, seconds, ending = null }) {
  if (!ending) return { draw, seconds };
  const last = ending.begin();
  return { draw: (at) => (at < seconds ? draw(at) : last(at - seconds)), seconds: seconds + ending.seconds };
}

function recordPicture({ canvas, sound, fps = 30, onProgress, onStream, signal, ...film }) {
  const { draw, seconds } = withEnding(film);
  draw(0);
  const connect = (context, out) => {
    const [left, right] = samplesOf(sound, seconds);
    const buffer = context.createBuffer(2, left.length, RATE);
    buffer.copyToChannel(left, 0);
    buffer.copyToChannel(right, 1);
    const node = context.createBufferSource();
    node.buffer = buffer;
    node.connect(out);
    let from = Infinity;
    return {
      start: async () => {
        from = context.currentTime + 0.1;
        node.start(from);
      },
      clock: () => Math.max(0, context.currentTime - from),
      stop: () => { if (from < Infinity) node.stop(); },
    };
  };
  return record({ canvas, fps, seconds, draw, connect, signal, onProgress, onStream });
}

async function encodePicture({ canvas, sound, fps = 30, onProgress, signal, ...film }) {
  const { draw, seconds } = withEnding(film);
  draw(0);
  const pictures = await frameEncoder(canvas, fps, signal);
  try {
    const audio = await encodeSound(sound, seconds, signal);
    const frames = Math.round(seconds * fps);
    for (let i = 0; i < frames; i += 1) {
      draw(i / fps);
      await pictures.add(i / fps);
      onProgress((i + 1) / frames);
    }
    return mp4Blob([await pictures.done(), audio]);
  } finally {
    pictures.stop();
  }
}

async function encodeMovie({ canvas, paint, url, ending = null, onProgress, signal }) {
  const response = await fetch(url, { signal });
  if (!response.ok) throw new Error(`The movie didn't load (${response.status}).`);
  const source = readMp4(await response.arrayBuffer()); // another kind of file than the usual (a custom AI's) is recorded
  if (!source.video) throw new Error("No H.264 pictures in this movie.");
  const { codec, description } = source.video;
  if (!(await VideoDecoder.isConfigSupported({ codec, description })).supported) throw new Error("This browser can't decode the movie.");
  const { video, audio } = source;
  const length = video.samples.reduce((sum, sample) => sum + sample.duration, 0) / video.timescale;
  const fps = Math.min(60, Math.max(10, Math.round(video.samples.length / length)));
  const pictures = await frameEncoder(canvas, fps, signal);
  const more = ending ? Math.round(ending.seconds * fps) : 0;
  const ready = [];
  let problem = null;
  const decoder = new VideoDecoder({ output: (frame) => ready.push(frame), error: (error) => { problem = error; } });
  let done = 0;
  let over = 0; // when the pictures shown so far end
  const drain = async () => {
    while (ready.length) {
      const frame = ready.shift();
      const at = frame.timestamp / 1e6;
      if (at > -0.5 / fps) {
        paint(frame);
        frame.close();
        await pictures.add(Math.max(0, at));
        over = Math.max(0, at) + 1 / fps;
      } else {
        frame.close(); // before the movie's first picture
      }
      done += 1;
      onProgress(done / (video.samples.length + more));
    }
  };
  try {
    decoder.configure({ codec: video.codec, description: video.description, codedWidth: video.width, codedHeight: video.height });
    for (const sample of video.samples) {
      check(signal);
      if (problem) throw problem;
      decoder.decode(new EncodedVideoChunk({
        type: sample.key ? "key" : "delta", data: sample.data,
        timestamp: Math.round(((sample.pts - video.skip) / video.timescale) * 1e6), duration: Math.round((sample.duration / video.timescale) * 1e6),
      }));
      await until(decoder, () => decoder.decodeQueueSize < QUEUE || ready.length || problem);
      await drain();
    }
    await finish(decoder);
    if (problem) throw problem;
    await drain();
    const draw = ending?.begin();
    for (let i = 0; i < more; i += 1) {
      draw(i / fps);
      await pictures.add(over + i / fps);
      onProgress((done + i + 1) / (done + more));
    }
    return mp4Blob([await pictures.done(), more ? lengthenSound(audio, over + more / fps) : audio]);
  } finally {
    for (const frame of ready) frame.close();
    if (decoder.state !== "closed") decoder.close();
    pictures.stop();
  }
}

// -------------------------------------------------------- recorded as it plays
// The card recorded while it plays, `seconds` long. `connect(context, out)`: puts the sound on `out` and gives
// { start, clock, stop }: the clock the pictures follow. `draw(seconds)`: draws the card's picture.
async function record({ canvas, fps, seconds, draw, connect, signal, onProgress, onStream }) {
  const type = recorderType();
  if (!type) throw new Error("This browser can't record video.");
  const context = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: RATE });
  const out = context.createMediaStreamDestination();
  const stream = canvas.captureStream(fps);
  for (const track of out.stream.getAudioTracks()) stream.addTrack(track);
  const parts = [];
  const recorder = new MediaRecorder(stream, { mimeType: type, videoBitsPerSecond: bitrateOf(canvas.width, canvas.height, fps), audioBitsPerSecond: SOUND_BITS });
  recorder.ondataavailable = (event) => { if (event.data?.size) parts.push(event.data); };
  const stopped = new Promise((resolve, reject) => {
    recorder.onstop = resolve;
    recorder.onerror = (event) => reject(event.error || new Error("The recording stopped."));
  });
  const playing = connect(context, out);
  try {
    onStream(stream);
    await Promise.race([context.resume(), new Promise((_, reject) => { setTimeout(() => reject(new Error("The sound didn't start.")), STALL_MS); })]);
    recorder.start(1000);
    await playing.start();
    await new Promise((resolve, reject) => {
      let going = true;
      const over = (end, value) => {
        going = false;
        document.removeEventListener("visibilitychange", tick);
        end(value);
      };
      function tick() {
        if (!going) return;
        if (signal?.aborted) return over(reject, cancelled());
        // A hidden page isn't drawn, so there would be nothing to record.
        if (document.hidden) return over(reject, new DOMException("The page was hidden.", "NotReadableError"));
        const now = Math.min(seconds, playing.clock());
        draw(now);
        onProgress(now / seconds);
        if (now >= seconds) return over(resolve);
        requestAnimationFrame(tick);
      }
      document.addEventListener("visibilitychange", tick);
      tick();
    });
    recorder.stop();
    await stopped;
  } finally {
    if (recorder.state !== "inactive") recorder.stop();
    playing.stop();
    for (const track of stream.getTracks()) track.stop();
    context.close().catch(() => {});
  }
  const recording = new Blob(parts, { type: "video/mp4" });
  try {
    const { video, audio } = readMp4(await recording.arrayBuffer());
    return video ? mp4Blob([video, audio]) : recording;
  } catch {
    return recording; // as the browser wrote it
  }
}

async function recordMovie({ canvas, paint, url, ending = null, onProgress, onStream, signal }) {
  const video = document.createElement("video");
  Object.assign(video, { src: url, playsInline: true, preload: "auto" });
  await new Promise((resolve, reject) => {
    video.onloadeddata = resolve;
    video.onerror = () => reject(new Error("The movie didn't load."));
  });
  const length = Math.max(0.5, video.duration - 0.05);
  let since = 0; // the movie's own clock stops with it: from there on it's the page's
  const clock = () => {
    if (!video.ended && video.currentTime < length) return video.currentTime;
    since ||= performance.now();
    return length + (performance.now() - since) / 1000;
  };
  try {
    return await record({ canvas, fps: 30, ...withEnding({ draw: () => paint(video), seconds: length, ending }), signal, onProgress, onStream,
      connect: (context, out) => {
        context.createMediaElementSource(video).connect(out);
        return { start: () => video.play(), clock, stop: () => video.pause() };
      } });
  } finally {
    video.removeAttribute("src");
    video.load();
  }
}
