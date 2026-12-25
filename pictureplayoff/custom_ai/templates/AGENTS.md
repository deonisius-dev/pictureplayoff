# AGENTS.md: connect an AI to PicturePlayoff

You're in PicturePlayoff's **custom AI folder**. Your job: make PicturePlayoff use the person's own AI (a model on this computer, or a service they pay for) by writing `adapter.py` and `custom_ai.json` here. These rules win over any AGENTS.md or CLAUDE.md in the folders above this one: you're connecting an AI, not changing PicturePlayoff.

PicturePlayoff {{VERSION}} · custom AI contract {{CONTRACT}} · this folder: `{{FOLDER}}`

PicturePlayoff is a party game: everyone describes a picture for a topic, an AI paints it, everyone votes. AI characters play too: they pick topics, imagine pictures, vote and chat. Your adapter does their writing and all the painting, and can give them voices, compose each picture's music and make the winner videos.

PicturePlayoff rewrites AGENTS.md, CLAUDE.md, README.md, `reference/` and `examples/` when it updates. Keep your own notes in NOTES.md.

## Commands

```bash
{{COMMAND}} check                  # every job custom_ai.json lists: one line each, then each failure in full; exits 1 on failure
{{COMMAND}} check --job voices     # one job: text, pictures, voices, music or videos
{{COMMAND}} check --tasks          # also every one of the game's 26 text requests, read the way a game reads them
{{COMMAND}} requests --task scene  # one real request: its prompt, inputs and answer schema (reference/requests/)
{{COMMAND}} rehearse               # a short game of three AI players: how long each request took, and what failed
```

The checks send real requests: on a paid service each one costs a little (a picture is a few cents, a video more). What they make is kept in `.status/` (`check-scene.png`, `check-portrait.png`, `check-voice.*`, `check-music.*`, `check-video.mp4`): look and listen. PicturePlayoff's Settings page shows the same results, and updates while you work.

## Done means

- `check` passes for text and pictures, and for every other job custom_ai.json lists.
- `check --tasks` passes for every task, or you've told the person which ones fail and why.
- `rehearse` plays its game through, and you've told the person how long a round takes.
- NOTES.md says which models and servers this uses, how to start each one, and what you tried that didn't work.
- You've told the person which keys to paste in PicturePlayoff's Settings (AI settings, Custom AI), and that once both checks are green they choose **Custom AI** under "Where the game's AI comes from".

## What PicturePlayoff needs

Text and pictures are needed to play. Voices, music and videos are optional: a job custom_ai.json doesn't list is off in games, and says so.

| Job | Function | Gets | Returns |
| --- | --- | --- | --- |
| Text | `write(request, ctx)` | `TextRequest` | the answer, as text |
| Pictures | `paint(request, ctx)` | `PictureRequest` | the picture's bytes: PNG, JPEG or WebP |
| Voices | `design_voice(request, ctx)` | `VoiceDesign` | a voice id, as text |
| | `speak(request, ctx)` | `Speech` | audio: MP3, WAV or M4A |
| | `clone_voice(request, ctx)` (optional) | `VoiceSample` | a voice id |
| | `delete_voice(request, ctx)` (optional) | `Voice` | whether it was deleted |
| Music | `compose(request, ctx)` | `MusicRequest` | audio: MP3, WAV or M4A |
| Videos | `film(request, ctx)` | `VideoRequest` | an MP4 (H.264 plays on every screen) |
| (optional) | `ready(ctx)` | | `""` when your servers answer, else a sentence saying what isn't running |

Import what you need from `pictureplayoff.custom_ai`. `reference/contract.py` has every field; in short:

- **`TextRequest`**: `task` (what it's for, see below), `prompt`, `system` (send it as the system message when it isn't empty), `images` (each an `Image` with `data`, `mime_type`, `label` and `alt`; put each image right after its label), `json` (the game reads the answer as one JSON object), `schema` (that object's JSON Schema), `inputs`, `temperature` (a suggestion, or None).
- **`PictureRequest`**: `kind` (`"scene"`, 4:3, or `"portrait"`, square), `prompt`, `style` (the art style to paint in; `""` when the prompt has it), `references` (people's photos, then a style's example pictures, labeled "input image 1", "input image 2"…), `shape` (`"4:3"` or `"1:1"`).
- **`VoiceDesign`**: `name`, `description` (the voice in words: age, accent, pace), `sample_text`, `language` (in English: `"Russian"`). Return an id `speak` understands. A model with fixed voices: pick the closest (`ctx.write` can choose from your list) and return its name.
- **`Speech`**: `voice_id`, `text`, `language`. Raise `UnknownVoice` when you don't know the id any more: the game makes a new voice.
- **`VoiceSample`**: `name`, `audio` (about a minute of speech), `filename` (says its kind). Without `clone_voice`, characters can't get a voice from a recording.
- **`MusicRequest`**: `prompt` (the piece in one sentence), `seconds`, `title`, `tone`, `styles`, `avoid`, `parts` (each `name`, `seconds`, `styles`, `voices`: soft wordless "ooh", "aah" or "mm", or none). Instrumental; fit the parts to `seconds`.
- **`VideoRequest`**: `prompt` (English; the winning picture is "image 1", the people's photos "image 2", "image 3"…), `picture`, `frame` (`"start"`: open on the picture; `"end"`: land on it; `"reference"`: tell its moment anew), `people` (each `name`, `description`, `photos`), `seconds`.
- **`ctx`**: `ctx.secret(name)`, `ctx.option(name, default)`, `ctx.timeout` (how many seconds the game waits for this call), `ctx.log`, `ctx.folder`, and `ctx.write(prompt, system=..., json=...)`, which asks your own text job (from `paint`, for example to shorten a long prompt).
- **Errors**: raise `Busy(message, retry_after)` to try again later, `Refused(message, stage)` when a safety filter said no (`stage`: `"input"` or `"output"`), and `Failed(message, problem)` for anything else (`problem`: `"wrong_key"`, `"no_balance"`, `"no_access"` or `"unreachable"` when the person must fix something). The person reads the message: say what happened and what to do. Timeouts, refused connections and HTTP errors from `requests` (`raise_for_status()`) are turned into these for you.

## custom_ai.json

```json
{
  "contract": 1,
  "name": "Ollama and ComfyUI on this Mac",
  "local": true,
  "jobs": {
    "text": {"sees_pictures": true, "at_once": 1, "timeout": 120},
    "pictures": {"people_photos": 0, "at_once": 1, "timeout": 300},
    "voices": {"audio_tags": false, "at_once": 2, "timeout": 60},
    "music": {"seconds": 30, "timeout": 300},
    "videos": {"seconds": 5, "people_photos": 0, "timeout": 2400}
  },
  "secrets": [],
  "options": {"text_url": "http://127.0.0.1:11434/v1", "text_model": "gemma3:27b", "comfyui_url": "http://127.0.0.1:8188"}
}
```

| Field | Means |
| --- | --- |
| `jobs` | The jobs it does: `text`, `pictures`, `voices`, `music`, `videos`. A job that isn't listed is off. |
| `at_once`, `timeout` | Per job: how many requests may run at the same time (1 for a single-GPU server; more for a hosted service), and how many seconds to wait for one (5 to 3600; by default text 120, pictures 300, voices 60, music 300, videos 1800). |
| `sees_pictures` | Text: whether the model can look at images. The check tests it. |
| `people_photos` | Pictures and videos: how many people's photos one request can take (0: none are sent; for pictures, People in pictures is off). |
| `audio_tags` | Voices: whether `speak` acts out tags such as `[laughs]` or `[whispers]`. Then AI players write their lines with them; else plain. |
| `seconds` | Music: how long each piece is (5 to 180, default 30). Videos: how long each video is (2 to 60, default 8). |
| `secrets` | The keys it needs, each `{"name": "venice_key", "label": "Venice API key", "link": "https://…"}`. The person types them in Settings; read them with `ctx.secret("venice_key")`. |
| `options` | Anything else: addresses, model names. Read them with `ctx.option(name)`. |
| `prices` | Optional, for the lobby's cost estimate, in US dollars: `text_per_million_tokens`, `picture`, `voice_per_thousand_characters`, `music_per_minute`, `video_per_second`. |
| `local` | `true` when everything runs on this computer: the lobby says "free on this computer". |

## How the game asks

- **A round**: every AI player writes its picture idea at the same time (`scene`), then every picture is painted at the same time (people's and AI players'), then every AI player votes with all the pictures attached (`vote`). Set `at_once` to what your servers take.
- **Chat lines** (`chat`, `greeting`, `recap`, `final`, `chime_in`, and the Lounge's `lounge_*`) are short and frequent: aim for a few seconds each.
- **JSON**: 24 of the 26 tasks are read as one JSON object (`request.json`). Pass `request.schema` to your server's structured output when it has one: Ollama's `format`, or `"response_format": {"type": "json_schema", ...}` on LM Studio, llama.cpp, vLLM and Venice. PicturePlayoff removes `<think>…</think>` and code fences, and asks once more when an answer isn't JSON. `topic` and `safe_rewrite` are plain text.
- **Pictures** come with an art style (`style`) and, with people in them, a list naming each photo: `Name = (input image 1),(description)`. A model that takes no photos: set `people_photos` to 0 and none are sent.
- **A text model that can't see pictures**: set `sees_pictures` to false. Requests that attach pictures (`vote`, `observe`, `music_prompt`, `video_prompt`, `lounge_picture`, `lounge_style`) then get each picture's description in words instead.
- **Voices**: a character's voice is made once (`design_voice`), the first time it plays with voices on, and kept. Its lines are spoken as they show in the chat: short, a few at a time.
- **Music**: every picture gets a piece as soon as it's painted; the vote waits up to four minutes for it.
- **Videos**: one a round, of the winning picture, while the game goes on. The crowning waits five minutes for it at most; a slower one still comes to the chat and the Gallery. Give videos a long `timeout`.
- `reference/tasks.md` lists every task: what it's for, its answer and its inputs. `reference/requests/` has a real request of each, and of `design_voice`, `speak`, `compose` and `film`.

## Prompts

The game's prompts are tuned on large hosted models: a big model needs no changes. A small local model may need help. Put a file in `prompts/`:

| File | Applies to |
| --- | --- |
| `prompts/<task>.md` | that task's request (`prompts/scene.md`) |
| `prompts/<task>.system.md` | its system part (chat lines and the Lounge have one) |
| `prompts/_all.md`, `prompts/_all.system.md` | every text request, after the task's own file |
| `prompts/picture.md`, `prompts/portrait.md` | pictures and portraits (`${prompt}`, and `${style}` in picture.md) |

- A file with `${prompt}` (`${system}` in a system file) **wraps** the game's text: add a line before or after it.
- A file without it **replaces** the game's text, filled in from the task's inputs by name (`reference/tasks.md` lists them). A replaced prompt misses the game's later improvements to it, so wrap first.
- Placeholders are `$name` or `${name}`; write `$$` for a dollar sign. The braces of a JSON example stay as they are.
- A file that uses an input its task doesn't have stops its job, text or pictures, until it's fixed: Settings and `check` name the file. A PicturePlayoff update can rename a task or its inputs, so this is tried each time the game loads the folder. `check` also notes files no request reads.

```
prompts/scene.md
${prompt}

Answer with one JSON object and nothing else.
```

## Model advice

- **Thinking models**: turn thinking off for chat when you can (Ollama `"think": false`; Venice `venice_parameters.disable_thinking`). Lines should come in seconds.
- **Ollama**: its default context is 4,096 tokens, and the game's chat requests run longer: set `options.num_ctx` to 16384 or more. It answers one request per model at a time unless `OLLAMA_NUM_PARALLEL` says more.
- **Small models** (under about 7B) often break the JSON answers. `check --tasks` shows how often.
- **Stable Diffusion 1.5 and SDXL** read only the first 77 tokens of a prompt; the game's picture prompts run to 160 words plus an art style. Shorten them with `ctx.write(...)`, or use a model that reads more (FLUX reads 512 tokens).
- **Venice**: its OpenAI-style `/images/generations` takes prompts up to 1,500 characters; its own `/image/generate` takes 7,500.
- **Pictures** at least 1024 pixels wide look good on a TV; portraits should be square.
- **Voices on this computer**: Kokoro and Piper have fixed voices (pick one per description); Chatterbox, F5-TTS and XTTS copy a voice from a sample. A line should come in a few seconds.
- **Music and videos on this computer** take a GPU and minutes per piece: ACE-Step, MusicGen or Stable Audio Open for music; Wan, LTX-Video or HunyuanVideo for videos (ComfyUI runs them all). Check each model's license.
- **Audio**: return MP3, WAV or M4A. iPhones can't play OGG or Opus.
- **OpenAI's `/v1/audio/speech`** models shut down on January 6, 2027; Venice and Kokoro-FastAPI keep the same API.
- **MiniMax**: cloned voices unused for 7 days are deleted (raise `UnknownVoice`, and the game makes a new one); its music API takes no new users since August 20, 2026 (Venice sells MiniMax music).

## Boundaries

**Always**
- A timeout on every network call (`ctx.timeout`).
- Keys only through `ctx.secret`.
- Functions that can run in several threads at once: a new `requests.Session` per call, or none.
- Work only in this folder.

**Ask the person first**
- Installing software or Python packages, or downloading models (they're gigabytes).
- Anything that spends their money besides the checks.
- Making a server listen beyond this computer.

**Never**
- Write a key into any file here: list it in `"secrets"`, and the person types it in Settings.
- Edit PicturePlayoff's own files.
- Import from `examples/` or `reference/`: PicturePlayoff replaces both when it updates. Copy what you need into your own files.
- Print or log a key.
- Call the network when `adapter.py` is imported: only inside the functions.

You can use Python's standard library, `requests` and Pillow (`PIL`): PicturePlayoff's own Python has them. For anything else, run it as a separate server and call it over HTTP, or ask the person. The folder loads as a package, so `adapter.py` can import its own modules here: `from . import comfy`.

## Examples

`examples/` has recipes to copy from:

- `openai_compatible.py`: text from any OpenAI-style chat API: Ollama, LM Studio, llama.cpp, vLLM, LocalAI, Venice, MiniMax, OpenRouter.
- `openai_images.py`: pictures from an OpenAI-style `/v1/images/generations` (LocalAI, vLLM-Omni).
- `comfyui.py` with `comfyui_workflow.json`: pictures from a local ComfyUI workflow (FLUX, Qwen-Image, SDXL), shortening prompts for models that read 77 tokens.
- `openai_speech.py`: voices from an OpenAI-style `/audio/speech` (Venice, Kokoro-FastAPI, LocalAI): a model's own voices, picked to fit each description.
- `venice.py`: Venice's own pictures API (long prompts), and its music and video queues.
- `minimax.py`: MiniMax voices (designed from a description, copied from a recording), H3 videos and image-01 pictures.

They were written from each service's documentation, not run against it: the check is what tells.

## Changes by contract version

- **Contract 1**: text (`write`), pictures (`paint`), voices (`design_voice`, `speak`, `clone_voice`, `delete_voice`, `UnknownVoice`), music (`compose`) and videos (`film`).
