# AGENTS.md

Instructions for AI coding agents working in this repository. People contributing by hand: see [CONTRIBUTING.md](CONTRIBUTING.md).

PicturePlayoff is an open-source (MIT) party game for one local network. One computer runs a Python server (Starlette and SQLite, in one process), and players join from phone, tablet or laptop browsers. Each round, everyone describes a picture for a topic, an AI paints it, and everyone votes anonymously. AI characters can play, chat, speak and paint. The browser app is plain JavaScript modules with no build step.

Priorities, in order: easy to run (unzip, double-click, play: no build step, no extra services), fun and polished, works on every screen (iPhone, iPad, laptop, TV), safe on a home network.

## Commands

```bash
./start.sh                                                     # first run creates .venv with the game's requirements
.venv/bin/python -m pip install -r requirements-dev.txt        # adds pytest and ruff
.venv/bin/python -m pytest                                     # all tests, offline on the demo AI
.venv/bin/python -m pytest tests/test_game_flow.py -k retake   # one file, or the tests matching a word
.venv/bin/ruff check pictureplayoff tests
PICTUREPLAYOFF_TEXT_PROVIDER=demo PICTUREPLAYOFF_IMAGE_PROVIDER=demo PICTUREPLAYOFF_DEMO_DELAY=0 \
  .venv/bin/python -m pictureplayoff --reload --log-level debug --data-dir data-demo   # dev server, no API keys
.venv/bin/python installers/build.py                           # Windows and Mac installers into dist/
```

- Develop and test with the demo AI. Never use real API keys in tests.
- To play as two people on one computer, use a normal browser window and a private one.
- Python 3.10 is the minimum: no 3.11+ APIs, and no f-strings that reuse their quotes (`f"{d["k"]}"`).

## Done means

- `pytest` and `ruff` pass.
- A new game rule or endpoint has a test: game scenarios in `tests/test_game_flow.py`, HTTP in `tests/test_api.py`, provider request shapes in `tests/test_providers.py` (fake sessions, never the network).
- Screens you changed work 375 px wide in English and in Russian (which runs longer), on a tablet, and on the big screen (`/watch/CODE`).
- Text players see that you added or changed is in every `pictureplayoff/static/locales/*.json` (`tests/test_i18n.py` checks).
- The docs that describe what you changed still match it (see the end of this file).

## How the code works

- **Changing a room** (`GameRoom` in `game/room.py`): take `async with self.lock`, check the phase and the caller's rights (raise `GameError` with a friendly sentence), change the state, write it through to `self.ctx.games`, then call `self._touch()`.
- **Slow work** (AI text, pictures, voices, music, videos) runs in `self._spawn(...)`, with blocking calls in `asyncio.to_thread`. When it comes back, take the lock again and check its round is still the current one.
- **What a player may see** is decided only in `game/view.py`.
- **A new AI request** gets a new `task` name, a `_task_<task>` handler in `providers/demo_provider.py`, and its task and sample in `custom_ai/tasks.py` and `custom_ai/samples.py`, or the demo AI, the custom AI and the tests break.
- **A new setting** is a `SettingSpec` in `settings.py`, and shows on the Settings page by itself. API keys (`kind="secret"`) are never read from the environment.
- **A new default model or picture setting** needs its price in `costs.py`: `tests/test_costs.py` fails until it has one.
- **A schema change** is a new numbered migration at the end of `db/migrations.py`.
- **Text players see** is plain, friendly and sentence case, and errors say what happened and what to do next. In the browser, wrap it: `t("…")`, `tp()` for counts, `tm()` with markup, `tc()` for a word that needs two translations, literal strings only. On the server, send `Msg("… {name} …", name=…)`, never an f-string; read stored messages back with `i18n.stored`. Never wrap names, topics or chat in `Msg`, and never branch on displayed text (send a flag). In Russian, keep it gender-neutral when a player's name is the subject.
- **Every screen says what to do now, once**: one `guide()` line, one main button in the dock. A button that can't act yet looks switched off but stays tappable, and says why.
- **Python:** type hints, `from __future__ import annotations`, dataclasses, small functions, ruff at 120 columns. **JavaScript:** ES modules, two-space indent, no dependencies.

## Boundaries

**Always**
- Test with the demo AI. In tests, wait with `tests/helpers.wait_for` (never fixed sleeps), and end a game-engine test with `await ctx.rooms.shutdown()`.

**Ask first**
- Changing `content/prompts.py`: the prompts are the game's soul. Describe how the AI's behavior changes, and keep the people-reference format (`"Name = (input image 1, input image 2),(description)"`).
- Adding a dependency, a build step or a service.
- Committing or pushing.

**Never**
- Reveal who made a picture before the results (ids, descriptions, style names, file names), or show a draft to anyone but its writer. `test_voting_rules` guards this.
- Send an API key to a browser unmasked.
- Loosen the admin checks: `host_is_trusted`, `OriginCheckMiddleware` (refuses foreign and `null` origins) or `parse_body`'s `application/json` requirement.
- Edit a migration that already exists.
- Rename or remove anything in `custom_ai/contract.py`: people's adapters import it. Add fields with defaults instead.
- Run several Uvicorn workers: room state is in memory.
- Write into an installed copy's program folder, or change `BUNDLE_ID`, `PKG_ID` or the installer's registry keys.
- Commit `data/`, `data-*/` or `.env`.

## Gotchas

- **Morph** (`lib/morph.js`) patches the page in place. Give top-level containers a `data-key`, and keep element ids unique (the chat input exists twice). It never rewrites a focused input: set `el.value` yourself. It removes attributes and inline styles the template didn't render, so keep UI state in JS, not in `data-*` set by hand. It never opens or closes a `<details>`. A canvas must live inside a `data-morph-skip` element.
- **Never `import("../main.js")`** from a screen: it loads a second copy of the module and actions fire twice. Use the `hooks` registry in `state.js`. Keep `index.html`'s module script tag without a `?v=`.
- **Don't name a variable `t`** in a screen module: it hides the translation function.
- **CSS:** the `.grid-pics` media-query rules beat single-class modifiers (use two classes), and a button placed with `transform` needs its own `:active` transform.
- **The big screen** (`watch.js`) must fit one screen without scrolling: size containers need a definite height.

## When the docs and the code disagree

Follow the code, and say in your reply which doc is out of date.

## Read before you change

| Changing | Read first |
| --- | --- |
| how the modules fit together, events, storage, security | `docs/ARCHITECTURE.md` |
| a game rule (`game/room.py`, `game/view.py`) | `docs/GAME_RULES.md` |
| how a feature behaves, or its prompts | its note in `docs/design/` (listed in `docs/design/README.md`) |
| translations, art style packs, releasing | `CONTRIBUTING.md` |
| the installers | `installers/README.md` |
| the setup page's steps for an AI company | `docs/API_KEYS.md` |
| the custom AI, or what its folder's AGENTS.md tells coding agents | `docs/design/custom-ai.md` |

## Keeping the docs current

- Changed a rule? Update `docs/GAME_RULES.md` and the How to play sheet (`rulesSheet` in `screens/room.js`).
- Changed something players see? Update `docs/GUIDE.md`, and add a line under **Unreleased** in `CHANGELOG.md`; touch `README.md` only for installing and setting up.
- Decided something by a test or a trade-off? Add it to the area's note in `docs/design/`, with the date and the numbers.
- This file only takes rules that apply to most tasks, or that stop a mistake agents made twice. No feature descriptions and no changelog here: `tests/test_docs.py` keeps it under 16 KiB.
