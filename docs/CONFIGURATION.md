# Running PicturePlayoff

Options, Docker, where your data lives, the network, and fixes for when something goes wrong. To install and start playing, see the [README](../README.md).

## Options and environment variables

Everything players and hosts need is in the app: the AI keys on the setup page, the rest under **Settings** and in the lobby. The options below are for running the server itself. They work as command line options or environment variables, set in your shell or in a `.env` file next to `start.sh` (an installed PicturePlayoff reads the `.env` in its [data folder](#your-data)). Copy [`.env.example`](../.env.example) to `.env` to start. A value saved on the Settings page wins over the environment.

| Option | Environment variable | Default | What it does |
| --- | --- | --- | --- |
| `--port` | `PICTUREPLAYOFF_PORT` | `8000` | Port to listen on. If it's busy, the next free one is used. |
| `--host` | `PICTUREPLAYOFF_HOST` | `0.0.0.0` | `127.0.0.1` keeps the game on this computer only. |
| `--data-dir` | `PICTUREPLAYOFF_DATA_DIR` | [your data folder](#your-data) | Where games, pictures, photos and settings are stored. |
| `--no-browser` | | | Don't open a browser on start. |
| `--log-level` | `PICTUREPLAYOFF_LOG_LEVEL` | `info` | `debug` shows every AI request. |
| `--reload` | | | Restart when the code changes (for development). |
| `--stop` | | | Stop the PicturePlayoff that's running with this data folder, and exit. |
| | `PICTUREPLAYOFF_TEXT_PROVIDER` | `google` | Who writes the text: `google`, `openai`, `xai` or `demo` (offline). |
| | `PICTUREPLAYOFF_IMAGE_PROVIDER` | `google` | Who paints the pictures: `google`, `openai`, `xai` or `demo` (offline). |
| | `PICTUREPLAYOFF_VIDEO_PROVIDER` | `google` | Who makes the winner videos: `google` or `xai`. |
| | `PICTUREPLAYOFF_AI_SOURCE` | `companies` | Where the AI comes from: `companies` (the ones above), or `custom`, [your own AI](#custom-ai). |
| | `PICTUREPLAYOFF_CUSTOM_AI_DIR` | `custom-ai` in your data folder | Where the [custom AI](#custom-ai) folder is. |
| | `PICTUREPLAYOFF_PUBLIC_URL` | | The address in the join QR code, for Docker or a reverse proxy. |
| | `PICTUREPLAYOFF_SHARE_PAGE` | the one on PicturePlayoff.com | The https page through which phones on your Wi-Fi share a picture ([why](design/sharing.md#the-share-page)). `0` turns it off: they save the picture first. |
| | `PICTUREPLAYOFF_ADMIN_PIN` | | A 4 to 12 digit PIN that unlocks Settings from any device. |
| | `PICTUREPLAYOFF_TRUST_NETWORK` | | `1` gives everyone admin rights. Only on a private network. |
| | `PICTUREPLAYOFF_ALLOWED_HOSTS` | | Extra host names that count as this computer (comma separated). |
| | `PICTUREPLAYOFF_DEMO_DELAY` | `2.5` | Seconds the offline demo pretends to think. |
| | `PICTUREPLAYOFF_UPDATE_CHECK` | `1` | `0` turns off the daily check for a new version. |

Pass options to the start scripts like this: `./start.sh --port 9000`. An installed copy takes them too: `open -a PicturePlayoff --args --port 9000` on a Mac, or at the end of the shortcut's **Target** on Windows. To keep an option, put it in the `.env` file.

## Starting and stopping

- **An installed copy** opens a small window with the address and QR code for players, and shows the game in your browser. Closing the window (or **Stop PicturePlayoff** in it, or **Quit** on a Mac) stops the game. If a game is being played, it asks first. Starting it again while it runs brings the running game back.
- **From the source code**, the game runs in the terminal: press Ctrl+C or close the terminal window.
- **From the browser**, **Settings → About → Stop now** stops it too, on the computer that runs it.
- **From a script**, use `--stop` (`./start.sh --stop`).

However it's stopped, everything is saved, and open pages on other devices say that the game has stopped. They come back by themselves once it runs again.

## Installing without questions

The Windows installer can run silently, for example to set up several computers: `PicturePlayoff-Windows-Setup.exe /S`. Add `/AllUsers` (as an administrator) to install for everyone who uses the computer, and `/D=D:\Games\PicturePlayoff` for another folder; `/D=` comes last, without quotes. (If that folder has other files in it, the game gets a PicturePlayoff folder inside.) The installer's exit code is 0 when it worked, and 740 when it needs an administrator. The uninstaller takes `/S` too, and then keeps the games. On a Mac, use `sudo installer -pkg PicturePlayoff-…-macOS.pkg -target /`.

API keys are only entered on PicturePlayoff's setup page (Home's **Set it up now**, or **Set up** under **Settings → AI settings**). The game ignores `OPENAI_API_KEY`, `GEMINI_API_KEY` and other key variables in the environment.

**More art styles:** create them on the **Art** page, or drop a JSON file into the `themes` folder of your data folder, in the same format as the files in [`pictureplayoff/content/themes`](../pictureplayoff/content/themes) (`id` and `translations` are optional there). Each file becomes a theme in the style library, or adds to the theme with the same file name. Restart to load it.

## Custom AI

Your own AI can do the writing and painting instead of an AI company's, and the voices, music and winner videos if it can: a model on this computer (Ollama, LM Studio, ComfyUI…) or a service you pay for. A coding agent such as Claude Code or Codex connects it: **Settings → AI settings → Custom AI → Create the folder** makes a folder for it, with an `AGENTS.md` that tells the agent what to write and how to check it. It's the `custom-ai` folder in your data folder, or `PICTUREPLAYOFF_CUSTOM_AI_DIR`. Once its text and pictures pass their checks, choose **Custom AI** under **Where the game's AI comes from**. Voices, music and winner videos are optional: one your AI doesn't do is off in the lobby.

The checks also run from a terminal, which is how the agent tests what it writes, and the Settings page shows the results as they come:

```bash
.venv/bin/python -m pictureplayoff custom-ai check            # every job it does; --tasks adds every AI request
.venv/bin/python -m pictureplayoff custom-ai check --job voices
.venv/bin/python -m pictureplayoff custom-ai rehearse         # a short game of three AI players on it: how long each part took
.venv/bin/python -m pictureplayoff custom-ai new              # makes the folder, like the Settings button
```

An installed copy has its own Python: the folder's `AGENTS.md` gives the exact command for this computer. The code in the folder runs inside PicturePlayoff with its access to your files and network, so only use code you or your agent wrote, or code you trust. Only this computer can create the folder or switch to it, never another device, even with the admin PIN. With Docker, nobody is "this computer": run `custom-ai new` with `docker compose exec`, and set `PICTUREPLAYOFF_AI_SOURCE=custom` in `.env` once its checks pass.

## Docker

```bash
cp .env.example .env          # set PICTUREPLAYOFF_ADMIN_PIN
docker compose up -d
```

Open `http://<your computer's address>:8000`. Inside Docker no browser counts as "this computer", so unlock **Settings** with the PIN from `.env`, then set up the AI. If the QR code in the lobby shows the wrong address, set `PICTUREPLAYOFF_PUBLIC_URL` in `.env` (for example `http://192.168.1.20:8000`). Your data lives in the `pictureplayoff-data` Docker volume.

## Your data

Everything stays in one folder on the computer running the game. **Settings → About** shows where:

| Installed with | Data folder |
| --- | --- |
| The Windows installer | `%APPDATA%\PicturePlayoff` |
| The Mac installer | `~/Library/Application Support/PicturePlayoff` |
| Run from the source code | the `data` folder next to the code |

It holds `pictureplayoff.db` (an SQLite database with the settings, characters, people and every game), `media/` (pictures, portraits, photos, voices, music and videos), `themes/` (your own art style files) and, in an installed copy, `logs/`.

- **Back up** by copying the folder. **Start fresh** by stopping the game and deleting it. Updates never touch it.
- **From the source code to an installer:** stop the game, start the installed PicturePlayoff once, close it, and copy everything from your old `data` folder into the new data folder.
- **Updating the source code:** download the new version and copy your `data` folder into it, or run `git pull`.
- **Put it on another drive** (pictures and videos add up): stop the game, move the folder, and write its new place into a `.env` file left in the old one, such as `PICTUREPLAYOFF_DATA_DIR=D:\PicturePlayoff data`. (From the source code, that's the `.env` next to `start.sh`.)
- **Keep it private.** The API keys you save stay in `pictureplayoff.db`, and anyone with the file can read them.
- **Uninstalling on Windows** (**Settings → Apps**) keeps your data, unless you tick the box that deletes it too. On a Mac, delete the data folder yourself after dragging PicturePlayoff to the Trash.

## The network

When PicturePlayoff starts, its window shows the network address and a QR code; the lobby shows them too.

- **Everyone must be on the same network** as the computer running the game. Guest Wi-Fi networks often keep devices from seeing each other, so use the main one.
- **Firewall:** allow PicturePlayoff (or Python) when the computer asks (on Windows, on **Private networks**). Installed for everyone on a Windows computer, it's allowed already. On Linux with ufw: `sudo ufw allow 8000/tcp`.
- **Settings are protected.** Only the computer running the game can change settings, the topic decks or the Gallery. To manage them from another device, set an **Admin PIN** under Settings and unlock with it there.
- **Keep it on your own network.** PicturePlayoff has no player accounts or passwords. It's built for a trusted home or office network: don't expose it to the internet.
- **Voices** live in your ElevenLabs account, and a plan keeps only so many (the free plan 3, Starter 10). When the account is full, PicturePlayoff asks which character's voice may go; it never deletes one by itself.

## Troubleshooting

**Other devices can't open the address.** Check that they're on the same Wi-Fi (not a guest network) and that the computer's firewall allows PicturePlayoff (or Python). On Windows, also check that the Wi-Fi is set as a **Private network** (**Settings → Network & internet → Wi-Fi**): Windows keeps other devices out on public ones. Try the address on the computer itself first. If the address starts with `172.` or `10.`, it may belong to a virtual network adapter: pick another one under **Settings → About**, or set `PICTUREPLAYOFF_PUBLIC_URL`.

**"Port 8000 is busy".** PicturePlayoff uses the next free port and shows it. Use that address, or start with `--port 9000`.

**Pictures fail with a safety message.** The AI service refused the description, or painted the picture and then threw it away. The message says which, and why when the service says. A thrown-away picture may pass if you tap **Create picture** again; a refused description needs other words. PicturePlayoff already asks each service for its least strict filter; **Settings → AI settings** can make it stricter.

**"Rate limit" or "quota" errors.** The AI service is busy, or your account has no credit left. PicturePlayoff retries short rate limits by itself; billing problems have to be fixed on the company's website. A key that stops working shows as **Needs attention** on the home page, with **Fix it**.

**Google features don't work.** Install the latest PicturePlayoff. Running from the source code, update the Google package instead: `.venv/bin/python -m pip install --upgrade google-genai` (on Windows, `.venv\Scripts\python -m pip install --upgrade google-genai`).

**PicturePlayoff doesn't start.** Its window says why, and **Show the log** opens the details: they're in `logs/pictureplayoff.log` in your data folder. If no window opens, start it as below and read what it says. Running the installer again repairs a damaged copy, and your games stay.

**Something else is wrong.** Close PicturePlayoff, start it with `--log-level debug` and read what the terminal shows:

- Installed on a Mac: run `/Applications/PicturePlayoff.app/Contents/Resources/start-server --log-level debug` in Terminal.
- Installed on Windows: run `"%LOCALAPPDATA%\Programs\PicturePlayoff\python\python.exe" -I -m pictureplayoff --log-level debug` in a Command Prompt (if you chose another folder, start with that one).
- From the source code: `./start.sh --log-level debug`. Deleting the `.venv` folder and starting again reinstalls everything without touching your games.

When you report a bug, include that output, with your API keys removed.
