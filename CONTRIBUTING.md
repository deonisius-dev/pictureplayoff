# Contributing to PicturePlayoff

Thanks for helping! Bug reports, ideas, new art style packs, translations and code are all welcome.

## Set up

```bash
git clone https://github.com/<you>/<your fork>.git
cd <your fork>
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt     # the game plus pytest and ruff
```

No API key is needed for development. Start the game with the offline demo AI and separate demo data:

```bash
PICTUREPLAYOFF_TEXT_PROVIDER=demo PICTUREPLAYOFF_IMAGE_PROVIDER=demo PICTUREPLAYOFF_DEMO_DELAY=1 \
  .venv/bin/python -m pictureplayoff --reload --data-dir data-demo
```

The demo AI creates placeholder pictures and canned lines, quickly and for free. (In an existing setup, choose **Demo (offline)** for text and pictures under **Settings → AI settings**.) On Windows, use `.venv\Scripts\python` instead of `.venv/bin/python`.

To test on a phone, open the address the game prints on a phone on the same Wi-Fi. To play as several people from one computer, use a normal browser window and a private one: each gets its own player cookie.

Using an AI coding agent? It reads [AGENTS.md](AGENTS.md), which has the same rules in short form. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) explains how the code fits together.

## Before you open a pull request

- `.venv/bin/python -m pytest` passes. The tests run offline on the demo AI, so they're fast and free.
- `.venv/bin/ruff check pictureplayoff tests` is clean. GitHub runs both on every pull request (`.github/workflows/tests.yml`), on Python 3.10 and 3.13.
- New rules or endpoints come with a test. `tests/test_game_flow.py` shows how to drive a game in a few lines.
- For screen changes, check phone width (about 375 px) in English and Russian, tablet width and the big-screen view (`/watch/CODE`), and add before-and-after screenshots to the pull request.
- The docs that describe what you changed still match it, and `CHANGELOG.md` has a line for what players notice (see below).

## Guidelines

- **Keep it easy to run.** Anyone should be able to unzip it and double-click a start script. Think twice before adding a dependency, a build step or a service.
- **Player-facing text is plain and friendly.** Errors say what happened and what to do next.
- **Anonymity is sacred.** Nothing in a voting-phase view may reveal who made a picture. If you change `game/view.py`, extend `test_voting_rules`.
- **Never send secrets to the browser.** API keys are masked in every response.
- **Database changes go in a new migration** in `db/migrations.py`; never edit an old one.
- **Prompts live in `content/prompts.py`.** If you change one, describe in the pull request how the AI players' behavior changes.

## Which doc to update

| You changed | Update |
| --- | --- |
| how to install, start or set up the game | `README.md` (and `docs/API_KEYS.md` for the AI setup steps) |
| something players see or do | `docs/GUIDE.md` |
| a rule of the game | `docs/GAME_RULES.md`, and the in-game How to play sheet |
| options, Docker, the data folder, troubleshooting | `docs/CONFIGURATION.md` |
| how the modules fit together | `docs/ARCHITECTURE.md` (it only covers what rarely changes) |
| a behavior decided by a test or a trade-off | the area's note in `docs/design/`, with the date and the numbers |
| a rule every coding agent must follow on most tasks | `AGENTS.md` (kept short; `tests/test_docs.py` checks its size and its links) |

When a doc and the code disagree, the code wins: fix the doc. A change that players or hosts notice also gets a line under **Unreleased** at the top of `CHANGELOG.md`, in the same pull request.

## Translations

All of PicturePlayoff's own text is written in English, in the code: `t("Invite people")` in the browser app and `Msg("...")` (or an error message) on the server. Each other language is one file in `pictureplayoff/static/locales/`, mapping each English text to its translation, used by the browser and the server alike.

- **To fix a translation**, search the language file for the English text (or the translated text you saw) and edit its value. Reload the page to see it; the server picks up the change within a couple of seconds.
- **Each language keeps one voice and one word per thing.** French says *vous*, German *du* (the host is *die Spielleitung*), Spanish *tú* in neutral Spanish for Spain and Latin America, Chinese is simplified and says 你, Russian says *вы*. When you change a text, use the words the file already uses for the same thing (the host, a round, a topic deck, an AI character).
- **To add a language**, copy `ru.json` to `<code>.json` (`it.json`, say) and translate every value. Keep the `{placeholders}` and any markup (`<strong>`, `<a href=...>`) as they are. A count (`"{count} votes"`) needs one text per plural form of your language: see the "Plural rules" table for it at unicode.org, and add the language's rule to `plural_category()` in `i18n.py` (and its thousands separator to `THOUSANDS`) if it isn't there yet. Then add the language to `LANGUAGES` in `static/js/lib/i18n.js` with its own name for itself and its name in English (a new game hosted in that language starts with it as the AI language). `pytest tests/test_i18n.py` tells you what is still missing.
- **A new language also needs** a Starter topic deck (`pictureplayoff/content/decks/<code>.txt`) and the shipped art styles' names and descriptions: add it to the `translations` of every entry in `pictureplayoff/content/themes/*.json`. A set of AI characters of its own is optional (`pictureplayoff/content/characters/<code>.json`, made with `tools/starter_characters.py`: see [the characters note](docs/design/characters.md)). Without one, its screens list the English set.
- **When you add or change text in the code**, add or rename its entry in every language file. The tests list the texts that have no translation and the translations nobody uses anymore.

## Adding art styles

Art style packs are JSON files, one per theme (the file name is the theme's name): a list of objects with

- `id`: a short ASCII slug (`"lego"`), unique across the library. Games store it, so never change or reuse one once it ships.
- `name`, `artStyleDescription` and `prompt` (the instructions the image model follows). The description is shown on the Art page: two short paragraphs separated by a blank line, first what the style looks like, then its history or story, in plain text under 1,100 characters.
- `exampleImage`: a file in a `theme_images` folder next to the JSON, or `""`; `exampleImagePrompt`: a one-sentence sample scene, or `""`.
- `translations`: the name and description in every other language the game speaks, `{"ru": {"name": "...", "artStyleDescription": "..."}}`.

Put new packs in `pictureplayoff/content/themes/` to ship them with the game (`tests/test_art_styles.py` checks them), or in the `themes` folder of your data folder to keep them to yourself (there `id` and `translations` are optional). You can also make styles in the app, on the **Art** page. [docs/design/pictures.md](docs/design/pictures.md) explains reference artworks and what may ship.

## Releasing

1. Check `README.md`, `docs/GUIDE.md` and `docs/ARCHITECTURE.md` against the app, and the setup steps in `docs/API_KEYS.md` against the companies' sites (they change).
2. In `CHANGELOG.md`, read through what's under **Unreleased** and give it the version and the date.
3. Raise `__version__` in `pictureplayoff/__init__.py`, commit, and push a matching tag (`v1.2.0`).

GitHub Actions then tests the game, builds the Windows and Mac installers, tries both, and attaches them to a draft release. The signed Mac installer goes in before it's published ([how](installers/README.md#release-a-new-version)), and then the game's update check finds it. To build the installers on your own computer, run `.venv/bin/python installers/build.py`. [installers/README.md](installers/README.md) explains how they work.

## Reporting bugs

Please include your operating system, browser and device, what you did, what you expected and what happened. Add the output of a run with `--log-level debug` if you can ([how](docs/CONFIGURATION.md#troubleshooting)), and remove your API keys from it first. Security problems go privately: see [SECURITY.md](SECURITY.md).

## License

By contributing, you agree that your contributions are released under the [MIT License](LICENSE).
