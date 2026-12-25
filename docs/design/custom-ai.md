# Custom AI

A host's own AI instead of the AI companies': a model on their computer (Ollama, LM Studio, ComfyUI…) or a service they pay for (Venice, MiniMax…). Their coding agent connects it from a folder of its own; the game checks it and shows one row per job in Settings. Built 2026-12-08: text and pictures first, then voices, music, videos and the rehearsal the same day. The code is `pictureplayoff/custom_ai/`, and the code wins over this page.

## What was decided, and why

- **A Python file in the folder, run inside the game** (`adapter.py`), not a separate web service the host starts before every game. It reaches any model over HTTP with `requests`, and works in the installers, which carry their own Python. Open WebUI archived its sidecar server ("Pipelines") for in-process Functions, the same trade-off.
- **One switch for every job** (the `ai_source` setting): either the AI companies do the jobs or the custom AI does. The host chose this over choosing per job on 2026-12-08. The jobs a custom AI doesn't do are off, and the adapter can still send each job to another model or server.
- **Text and pictures are needed to play**; voices, music and winner videos are optional. One the custom AI doesn't do, or that hasn't passed its check, is off in the lobby, which says which and why (`CustomAI.missing_for`).
- **The folder is in the data folder** (`custom-ai`), where updates never reach, or wherever `PICTUREPLAYOFF_CUSTOM_AI_DIR` says. No request can move it.
- **Only this computer** can create the folder, open it, or switch the game to it: the admin PIN and a trusted network aren't enough, since switching runs the folder's code. Checking it, typing its keys and switching back are an admin's, like the companies' keys.
- **Its keys are typed in Settings** (custom_ai.json lists them under `secrets`), kept with the other keys, and given to the adapter through `ctx.secret`. They are never written into the folder, where a coding agent would read them or a git repository would keep them.
- **Checks run only when asked.** A picture on a paid service costs a few cents, so nothing checks by itself.
- **A game starts only on a custom AI that passed its checks as it is now**: a check is good for the folder's signature it ran with (its code, custom_ai.json, prompt files, the saved keys and the game's version).
- **After an update the rows say "Game updated since its check"**, not "Changed": each check keeps the game's version it ran on (2026-12-08). The host changed nothing, so blaming their AI would send them looking for an edit that never happened.

- **Checks from Settings run in the background** (a video can take half an hour on one GPU), and each job's result is kept as soon as it's in, so its row turns green while the next job is tried.
- **A custom AI's voices, music and videos are priced in dollars**, from its custom_ai.json (`voice_per_thousand_characters`, `music_per_minute`, `video_per_second`), not in ElevenLabs credits; making a voice has no price.
- **No `ctx.companies`** (an adapter handing a job to a built-in company), which the plan left open: it would make the game's provider classes part of the contract, which only ever grows. An adapter can call a company's API with its own key instead.

## Voices, music and videos

- **A character keeps one voice per voice service** (migration 25, 2026-12-08): `characters.voice_id` is the voice of `voice_service`, and the other services' voices wait in `character_voices`. `CharacterService.sync_voices` swaps them whenever `providers.voice()` changes (ElevenLabs, the offline demo, a custom AI), so the rest of the game reads `voice_id` as before, and switching services and back finds each voice again. Before, the id was simply overwritten, and the old voice stayed in the ElevenLabs account, using up a slot. A new description, a recording or deleting the character drops every service's voice, at each service that can be reached.
- **A model with fixed voices** (Kokoro, Piper, Venice's Kokoro) designs nothing: `design_voice` returns the name of one of its voices, and the recipe has the custom AI's own text job pick the closest to the character's description. `speak` raising `UnknownVoice` (a model switched, a MiniMax copy deleted after 7 days unused) makes the game design a new voice.
- **Audio is MP3, WAV or M4A, and videos MP4**: what every screen plays, iPhones included. The game doesn't convert (that would need ffmpeg): an adapter returning OGG hears why. Every service's audio is now saved under the type its bytes are (`media.audio_suffix`), not the one the service usually sends.
- **The voices check** designs a voice, has it say a line (with tags when `audio_tags`), copies it from a longer line it said when `clone_voice` exists (MiniMax wants 10 seconds of speech or more), and deletes the voices it made. **The music check** composes one piece as long as a game's. **The video check** makes one video of the pictures check's scene, and warns about H.265, AV1 and VP9, which some browsers can't play.
- **Videos**: the crowning waits five minutes at most for one, and making it outlives the room ([videos](videos.md)).

## The rehearsal

`python -m pictureplayoff custom-ai rehearse` plays a short game on the custom AI, the way the game plays one, and says how long each kind of request took and which failed (the game then went on without them). Three of the game's own characters play (or three it has the custom AI make, when there are none), with every job that passed its check, and the command plays the person's part: the topic on its turn, a picture, a vote. It reads up to six AI lines aloud, as a player's screen asks for each one. It runs in a data folder of its own that's thrown away, so the host's games, characters and Gallery stay as they are; only the custom AI's keys come from the game's settings. A demo-backed adapter plays a round with voices, music and a video in about 2 seconds.

## The contract

- `custom_ai/contract.py` is public: adapters import it as `pictureplayoff.custom_ai`. Its fields only ever grow, with defaults, at the end: `tests/test_custom_ai.py` freezes them. A change an old adapter couldn't take is a new `CONTRACT` number, and the old one keeps loading.
- Every function takes `(request, ctx)`, so new information arrives as new fields that old adapters ignore.
- **Errors** are `Busy`, `Refused` and `Failed`. The game also reads `requests`' timeouts, refused connections and HTTP errors by itself, so a simple adapter gets plain messages without trying.
- **Every text request carries its task** (`custom_ai/tasks.py`): what it's for, the JSON Schema of the answer the game reads (24 of the 26 tasks answer in JSON; `topic` and `safe_rewrite` in plain text), and the named inputs its prompt was built from: the prompt builders' parameters, by name, which `ai/agents.py` passes to every request. The schemas are strict (every key required, no others), as Venice and OpenAI-style `json_schema` want; the game still reads answers leniently.

## Around the adapter

- **Loading** runs `adapter.py` as a package named after the signature, so it can import its own modules and nothing clashes with the game's. A changed folder loads fresh: `importlib.reload` keeps old globals.
- **Each call runs in a daemon thread of its own**, at most `at_once` per job, and the game waits `timeout` seconds. Python can't stop a thread, so the game gives up on a call that hangs, and a daemon thread never holds up quitting. The server's pool for blocking calls has 64 threads: a request waiting its turn for a one-GPU server holds one, and Python's default (cores + 4) would leave the chat waiting while ten players' pictures queue.
- **Answers are cleaned**: `<think>…</think>` and code fences come off, and an answer the game reads as JSON that isn't gets one more try with a one-sentence reminder.
- **Pictures are checked** before the game keeps them: Pillow must open them, kinds other than PNG, JPEG and WebP become PNG, and a wrong answer says what came back. Audio and videos are checked by their first bytes, the same way.
- **Text models that can't see pictures** (`"sees_pictures": false`) get each attached picture in words: its label and its description (`ImageInput.alt`, filled in wherever a picture goes to a text request). That changes what an AI judge reads, not what players see: AI votes reach the chat only with the results.

## Prompts

The game's prompts are tuned on large hosted models. A file per task in the folder's prompts folder either wraps the game's prompt (it has `${prompt}`) or replaces it, filled from the task's inputs. Placeholders are `string.Template`'s (`$name`), so JSON examples keep their braces. The `_all` files and the picture files always wrap. A replaced prompt misses the game's later improvements to it, which is why the generated AGENTS.md says to wrap first.

The game tries every prompt file each time it loads the folder (`prompt_files.review`), without sending anything. A file that would fail its requests, such as one using a placeholder its task doesn't have, stops its job at once (the picture files stop pictures, the rest text), and Settings and the check name the file. Until 2026-12-08 only a request that used the file found out: the normal check sends just a few requests, so an update that renamed an input would have broken a replacing file mid-game, where the game's usual fallback hid it. A file no request reads (a typo, or a task an update renamed) is only a warning.

## The folder and the coding agent

- Its `AGENTS.md`, a `CLAUDE.md` that imports it (Claude Code reads AGENTS.md by itself only when no CLAUDE.md is in the folder or above it, and a source checkout has the game's own above the data folder), `README.md`, and its reference and examples folders are the game's: they're written again whenever the game's version, or this install's check command, changes. That keeps the agent on the contract of the version it talks to, the way Next.js points its users' agents at the docs of their installed version.
- `adapter.py`, `custom_ai.json`, `NOTES.md` and the prompts folder are the host's: written once to start from, then never again.
- An adapter mustn't import from the reference or examples folders, since updates replace them: its behavior would change without anyone editing it. The generated AGENTS.md says so, and the check notes an adapter that does it anyway.
- Its reference folder holds a real request of every task, made by the game's own code (`custom_ai/samples.py`) and answered by the demo AI. The thorough check sends the same samples to the custom AI and reads each answer the way a game does.
- The generated AGENTS.md stays under 16 KiB (the test checks): Codex reads 32 KiB in all.
- **The check command** (`python -m pictureplayoff custom-ai check`) prints one line per job, then each failure in full, and exits 1 on failure: agents improve fastest against a pass or fail. It writes the results into the folder (.status/checks.json), as the Settings page's checks do; the server looks at the folder every two seconds, so the page shows new results within seconds while the agent works.

## Tested so far (2026-12-08)

Only with test adapters (the demo AI behind the contract) and fake HTTP sessions for the examples: a demo-backed adapter passed every check and all 26 tasks, from the command line and the Settings page, played a round with two AI players, and rehearsed a game with voices, music and a video. Switching voice services back and forth kept each voice. No real local model or hosted service has been connected yet: Ollama's JSON, a small model's votes, ComfyUI's speed and every service's voices, music and videos are untested. The Venice and MiniMax recipes were written from their documentation (read 2026-12-08), not run: OpenAI's `/v1/audio/speech` models shut down on 2027-01-06, and MiniMax's music API takes no new users since 2026-08-20.

## Rules for changes

- **A new AI request** gets its task in `custom_ai/tasks.py` and a sample in `custom_ai/samples.py`, besides its demo handler: `tests/test_custom_ai.py` checks all three match.
- **The contract only grows**: add fields with defaults at the end; never rename or remove one.
- **Renaming a task or a prompt builder's parameter** breaks the hosts' prompt files that use the old name. The game flags them as soon as it loads, but avoid renames when you can.
- **A new job** gets its function in the contract, its check, its row and its line in the generated AGENTS.md (`contract.LATER_JOBS` lists jobs a folder may name that this version ignores: none now).
- **A character's voice columns** hold the voice of the service in use: read them after `sync_voices` (`get_row` and `list` call it), and write a new voice with `_keep_voice`.
