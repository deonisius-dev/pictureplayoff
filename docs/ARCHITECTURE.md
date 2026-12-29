# Architecture

A map of the code for people (and agents) who want to change it: what runs where, which module does what, and the rules that hold everything together. It describes what changes rarely. How a feature behaves, and why, is in [design/](design/README.md); the rules of the game are in [GAME_RULES.md](GAME_RULES.md). Names are given rather than linked: search for them. When this page and the code disagree, the code wins.

## Bird's-eye view

PicturePlayoff is a party game for one local network. One computer runs one Python process; everyone else plays in a browser.

```
 phones, laptops, TV                         one computer
┌───────────────────┐   HTTP (JSON)    ┌──────────────────────────────────────────────┐
│ browser app       │ ───────────────▶ │ Starlette app (pictureplayoff/web)           │
│ static/js, no     │                  │   api.py: REST endpoints                     │
│ build step        │ ◀─────────────── │   sse.py: live updates (Server-Sent Events)  │
└───────────────────┘   SSE stream     │                                              │
                                       │ Game engine (pictureplayoff/game)            │
                                       │   RoomManager → GameRoom (one per room code) │
                                       │   in memory, asyncio, one lock per room      │
                                       │        │ write-through          │ AI calls   │
                                       │        ▼                        ▼ (threads)  │
                                       │ SQLite + data/media      providers/          │
                                       │ (pictureplayoff/db)      OpenAI, Google,     │
                                       │                          xAI, ElevenLabs,    │
                                       │                          Demo                │
                                       └──────────────────────────────────────────────┘
```

A running game lives in memory as a `GameRoom`, and every change is written to SQLite right away, so finished games appear in the Gallery and nothing is lost if the server stops. Browsers never poll: they fetch a view, then an SSE stream tells them when there's a newer one. Slow work (AI text, pictures, voices, music, videos) runs in background tasks, with blocking provider calls in threads.

## Code map

```
pictureplayoff/
  __main__.py      command line: options, the join address and QR code in the terminal, --stop
  serving.py       GameServer: Uvicorn with the game's way of stopping
  instances.py     a free port, and the copies that run already: opening or stopping them
  desktop.py       an installed copy's run without a terminal: the Windows window, and the Mac app's other half
  app.py           create_app(): routes, static files, media, middleware
  context.py       AppContext: the one object holding the database, settings, services and rooms
  config.py        paths, game limits, where the data folder is, whether this copy was installed
  settings.py      SettingSpec list and SettingsService: database > environment/.env > default; secrets masked
  events.py        EventHub: in-process publish/subscribe behind the SSE endpoint
  i18n.py          Msg (English text that translates per viewer), the language files, localize()
  library.py       CharacterService, PeopleService, TopicService, ArtStyleService
  memory.py        MemoryService: what AI characters remember of earlier games and Lounge visits
  lounge.py        LoungeService: the Lounge, one conversation per browser
  costs.py         the providers' prices and the host's estimate in the lobby
  updates.py       the daily check for a newer release on GitHub
  media.py         files under data/media, with display and thumbnail variants of pictures
  alphabets.py     the language a character speaks, from its name's alphabet
  qr.py, netinfo.py  QR codes (SVG and terminal), this computer's network addresses
  folders.py       showing a folder on this computer, or a saved picture in it
  ai/              agents.py (every AI request: profiles, topics, scenes, votes, chat, diaries, music and video plans),
                   chatter.py (the chat's director), audio_tags.py (lines with and without their voice tags)
  content/         prompts.py (every prompt), art_styles.py (loads themes/), themes/, decks/, characters/
  db/              database.py (one SQLite connection), migrations.py (append-only), repos.py (plain SQL)
  game/            models.py (dataclasses and phases), room.py (GameRoom: the rules), view.py (what each viewer sees),
                   manager.py (RoomManager: codes, rematches, idle rooms), pictures.py (painting a picture),
                   videos.py (planning a winner video)
  providers/       base.py (interfaces and errors), __init__.py (ProviderRegistry), one module per company,
                   demo_provider.py (offline), queue.py (the voice service's line), problems.py (key problems in words)
  web/             api.py (REST endpoints; the ROUTES list at the bottom is the full map), sse.py, common.py
                   (sessions, admin checks, JSON parsing, the cross-site guard)
  static/          index.html, css/app.css, js/, locales/<code>.json, fonts/, img/, tour/
tests/             pytest, offline on the demo providers
tools/             starter_characters.py and tour.py: make shipped content with the game's own prompts
installers/        the Windows and Mac installers (installers/README.md)
docs/              these docs
```

## How a game runs

The phases are in [GAME_RULES.md](GAME_RULES.md). `GameRoom` in `game/room.py` holds one room's state and enforces the rules.

- **Changing a room.** Every public method of `GameRoom` takes the room's lock (`async with self.lock`), checks the phase and the caller's rights (raising `GameError` with a sentence the player sees), changes the in-memory state, writes it through to the database (`ctx.games`), and calls `_touch()`, which bumps the room's version and publishes its event.
- **Background work.** AI calls run in tasks started with `_spawn`, using `asyncio.to_thread` for blocking provider calls. When a task finishes, it takes the lock again and checks that its round is still current, so a late answer from an earlier round is ignored. Most tasks die with the room; *lasting* ones (a picture's music) only stop with the server.
- **Live updates.** `web/sse.py` subscribes each browser tab to its room's topic. After an event it waits 50 ms to gather bursts, then sends that viewer a fresh view from `build_view`. The browser ignores views older than the one it has. Pages also hear when the library, the settings or the Lounge's pictures change, and an admin's pages hear whether a newer version is out.
- **Stopping.** Ctrl+C, a closed window, **Stop now** in Settings and `--stop` all end in `GameServer.stop`: the live connections say `stopped` to their pages and end, everything is saved, and the process leaves without waiting for AI calls under way ([why](design/installing.md#stopping)). A page that heard it waits for the next start and loads afresh.
- **Restarts.** Timers and AI tasks live in memory, so running games can't continue. Games that never started a round are deleted; the rest are marked interrupted and stay in the Gallery.
- **The Lounge** works the same way per browser instead of per room: `LoungeService` keeps each conversation in memory and the database, and publishes to a topic only that browser's connections follow.

## What each player sees

`game/view.py` builds a separate view for each viewer and is the only place that decides what may be shown:

- While voting, the ballot has picture ids, numbers and image addresses, but no authors or descriptions. Picture files have random names (`r1-<random>.png`), so even the address gives nothing away.
- Results add authors, votes, voters, commentary and the AI players' reasons.
- Your own description, drafts and retake status are only in your own view.
- A Style surprise stays hidden from each viewer until their own picture is painted.
- Only the host's view has the lobby's cost estimate, and AI lines held back for their voice.
- Voice tags (`[laughs]`) never reach any view.

## The browser app

No framework and no build step: the files in `static/js` are plain ES modules, so you edit a file and reload.

- `lib/html.js`: a tagged template (`html`) that escapes every value unless it's wrapped in `raw()`.
- `lib/morph.js`: updates the page in place from new markup, matching elements by `data-key` and leaving focused inputs alone.
- `state.js`: one state object; `update(fn)` changes it and schedules a render; `registerActions` maps names to handlers; `hooks` lets modules call each other without importing `main.js`.
- `main.js`: routes, data loading, the SSE connection, and one delegated listener per kind of event. Interaction goes through data attributes: `data-action`, `data-submit`, `data-bind`, `data-change`.
- `screens/*.js`: one module per page. `room.js` is a player's game screen, `watch.js` the big screen.
- `components.js`: the shared pieces (buttons, pictures, the picture viewer, guides).
- `director.js`: the broadcast moments (round intro, topic reveal, the winner, the champion), played by comparing the previous and next views.
- `music.js` and `voices.js`: the pictures' music and the AI voices, each on one audio element.
- `motion.js`: a picture moves with its music in the picture viewer, on the music's clock, in shots that dissolve into each other (two copies of the picture in its frame); `lib/moves.js` hears the music, finds the picture's subjects and plans the shots.
- `share.js`: the share sheet, drawn over any page (`main.js`). It lays pictures and movies out as cards (`lib/card.js`), makes videos with the browser's own encoders (`lib/film.js`, `lib/ending.js` for how they end, and `lib/mp4.js` for the files), and hands them to the device's own share sheet where the browser has one, or saves them and leads through what comes next in a network's app or on its site (`lib/networks.js`), with small drawings of where to tap (`lib/howto.js`). Nothing goes through the server; it only shows a saved file in its folder, on its own computer (`folders.py`).
- `lib/fx.js`: confetti and sound effects made with WebAudio (there are no audio files). `lib/i18n.js`: translations.
- `css/app.css`: the single stylesheet, built on custom properties, with breakpoints at 640, 900 and 1100 px.

## Cross-cutting concerns

### Settings and keys

Each setting is a `SettingSpec` in `settings.py`, and appears on the Settings page by itself. A value saved in the database wins over the environment (or `.env`), which wins over the default in the code. A saved value is an override, so unsaved settings follow their default and a new version can move everyone to newer models. API keys are only ever entered on the setup page and kept in the database; they're never read from the environment, and they reach browsers only masked (`sk-…1234`).

### AI providers

`providers/base.py` defines the interfaces and `ProviderRegistry` picks the active ones from Settings:

| Interface | Does | Implementations |
| --- | --- | --- |
| `TextProvider` | `generate(prompt, images, system, json_mode, temperature, task)` | OpenAI, Google, xAI, demo |
| `ImageProvider` | scenes (with reference photos) and portraits | OpenAI, Google, xAI, demo |
| `VideoProvider` | a winner video from AI's plan and the people's photos | Google, xAI |
| `VoiceProvider` | design or clone a voice, check it, speak, delete | ElevenLabs, demo |
| `MusicProvider` | compose a picture's music from AI's plan | ElevenLabs, demo |

- **Errors.** `TransientProviderError` means try again (with backoff for pictures). `ProviderError` is shown to the player in plain words, with a `problem` naming what stands in the way of a key when the company says (`providers/problems.py`). `ContentBlocked` is a safety refusal, saying whether the request or the finished result was refused.
- **The demo provider** answers by task name and works offline, which is what the tests run on. Every AI request has a `task`, and every task needs a demo handler.
- **ElevenLabs** requests wait their turn in one queue, two at a time, because an account refuses more (`providers/queue.py`).
- **Custom AI** (`custom_ai/`): with the `ai_source` setting on `custom`, the registry hands out a host's own AI instead of the companies', for every job: text and pictures, which a game needs, and voices, music and videos when it does them (one it doesn't do reports not ready, and the lobby says why). A character keeps one voice per voice service (`characters.voice_service`, the rest in `character_voices`): `CharacterService.sync_voices` swaps them when the service changes, so the rest of the game reads `voice_id` as before. Its folder (`custom-ai` in the data folder) holds `adapter.py`, written by the host's coding agent against the public contract in `custom_ai/contract.py`, and `custom_ai.json`. `CustomAI` (`custom_ai/service.py`) loads it fresh whenever its files' signature changes, runs its calls in daemon threads with each job's `at_once` and `timeout`, and turns its errors into the providers' errors. A game starts only on a custom AI whose checks (`custom_ai/checks.py`, also `python -m pictureplayoff custom-ai check`) passed for the folder as it is now; the server watches the folder so Settings shows new results at once. Every text request carries its task's answer schema and the named inputs its prompt was built from (`custom_ai/tasks.py`), which the folder's prompt files can use, and a picture attached to a text request carries its description (`ImageInput.alt`) for a model that can't see pictures.
- **Adding a provider:** implement the interfaces (`xai_provider.py` does text, pictures and videos), register it in `ProviderRegistry` and in the provider lists in `settings.py`, add its key and models as `SettingSpec`s, give it a key check (one tiny real request), price its default models in `costs.py`, and add fake-session tests like those in `tests/test_providers.py`.

### Languages

PicturePlayoff's own text is written in English in the code, and each other language is one file, `static/locales/<code>.json`, mapping English text to its translation, which the browser and the server both read. Each device picks its language (the `pp_lang` cookie). The browser wraps text in `t()` (and `tm`, `tp`, `tc`); the server sends a `Msg`, an English `str` that `localize` translates per viewer, so logs, the database and the AI prompts stay English. Names, topics, chat and everything the AI writes keep their own language. `tests/test_i18n.py` checks every language file against the code.

### Storage

SQLite in WAL mode, one connection guarded by a lock, plain SQL in `db/repos.py`. Migrations are numbered scripts in `db/migrations.py`, tracked with `PRAGMA user_version`: append a new one, never edit an old one. Files live under `data/media/` (games, characters, styles, the Lounge, people), each picture with a 1600 px display copy and a 560 px thumbnail.

### Security model

PicturePlayoff is built for a trusted local network and has no player accounts.

- **Players** are recognized by a random cookie (`pp_session`); only its hash is kept.
- **Admin actions** (settings, topic decks, deleting from the Gallery) are allowed for requests from the computer running the game whose Host header is an IP address, `localhost` or the computer's own name; that second check blocks DNS rebinding. Other devices unlock admin rights with the admin PIN (a PBKDF2 hash, with a lockout after wrong guesses), or the network is trusted with `PICTUREPLAYOFF_TRUST_NETWORK=1`.
- **Cross-site requests are refused.** State-changing requests with a foreign or `null` Origin get a 403, and JSON endpoints only accept `Content-Type: application/json`, which a form on another site can't send.
- **API keys never leave the server** unmasked, and a key of an unknown shape is never sent to a company to find out whose it is.
- **A shared picture goes nowhere by itself.** The page saves it on the device or gives it to the device's own share sheet, and people post it from there. No server and no website is in between, not even the game's own ([why](design/sharing.md#everything-stays-at-home)).
- **A custom AI's code runs inside the game**, with its rights. It only ever comes from the folder on this computer's disk: no request uploads or edits it, and no request can move the folder (only the environment, `PICTUREPLAYOFF_CUSTOM_AI_DIR`). Creating the folder, opening it and switching the game to it need this computer itself, not just admin rights. Its keys are kept with the others, masked in browsers, and scrubbed from its errors.

### Installers and updates

The Windows and Mac installers (`installers/build.py`, explained in `installers/README.md`) carry their own Python and run the same code as the source does, in a window instead of a terminal: `python -m pictureplayoff --window` on Windows (Tk, in the same process), and on a Mac `PicturePlayoff.app` (`installers/macos/PicturePlayoff.m`), which runs `python -m pictureplayoff --app` as its child and hears from it in lines of JSON. An installed copy finds `build-info.json` in its package and keeps its data in the user's own folder, since an update replaces the program folder. Updating means running the newer installer, which closes the running game first; the game only tells admins that one is out (`updates.py`). A second start finds the copy already running (`/api/health`) and opens it instead.

## Architecture invariants

- **No view says who made a picture before the results.** Everything a player sees goes through `game/view.py`.
- **No secret reaches a browser** unmasked.
- **No admin action without** this computer, the PIN or a trusted network.
- **No edits to an old migration.**
- **No build step and no extra services**: unzip, start, play.
- **No second process.** Room state is in memory, so never run several Uvicorn workers.
- **No writes into an installed copy's program folder**, and no changes to `BUNDLE_ID`, `PKG_ID` or the installer's registry keys, which is how an installer finds the copy it updates.

## Scaling

One process comfortably runs many rooms: AI calls are I/O bound and run in threads, so the event loop stays free. For a party game on one network that is the right trade-off, because it means nothing else to install. Running games across many servers would mean moving `RoomManager`'s state into a shared store and fanning out events through it.
