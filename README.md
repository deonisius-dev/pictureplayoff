# PicturePlayoff

A picture tournament for the whole room. Everyone gets the same topic, describes the picture they imagine, and AI paints it. Then everybody votes, anonymously, for their favorite. After four rounds, the player with the most round wins is crowned champion.

Play with friends and family on phones, tablets and laptops, add AI players with personalities of their own, and put the whole show on a TV. See a whole game night in two minutes at **[pictureplayoff.com](https://www.pictureplayoff.com)**.

![The round winner revealed on the big screen](docs/screenshots/tv-reveal.jpg)

- **One computer runs the game.** Everyone else joins from a browser on the same Wi-Fi: scan the QR code and type a name. No app, no accounts.
- **AI players and a commentator** with personalities of their own: they pick topics, paint, vote, chat, and remember earlier games. With an ElevenLabs key, they speak too.
- **Your friends in the pictures.** Add their photos, and their faces can appear in everyone's pictures.
- **Over 80 art styles**, from Rococo to anime, or create your own.
- **Music for every picture**, and a **winner video** of each round's best picture.
- **Made for a TV.** The big-screen view announces every round, counts down the votes and celebrates the winners.
- **The Lounge.** Between games, hang out with the AI characters: chat, create pictures together, and make them into short movies.
- **Everything is kept** in the Gallery. The game speaks English, Spanish, French, German, Russian and Chinese, each device in its own.

| Create on your phone | Vote anonymously | Crown the champion |
| --- | --- | --- |
| ![Writing a picture description on a phone](docs/screenshots/phone-create.jpg) | ![Voting on a phone](docs/screenshots/phone-vote.jpg) | ![Co-champions on the big screen](docs/screenshots/tv-champion.jpg) |

**Not set up yet?** Press **See how it's played first** on the home page: a two-minute sample round with AI characters that come with the game. Nothing to set up, nothing to pay.

## Quick start

The person running PicturePlayoff connects the AI once for everyone, in about 10 minutes. A Google account is the easiest; OpenAI or xAI Grok work too. A game costs about $2 with Google ([what it costs](docs/API_KEYS.md#what-it-costs)).

1. **Install PicturePlayoff.** The installer brings everything the game needs.

   | Computer | Download | Then |
   | --- | --- | --- |
   | Windows 10 or 11 | [PicturePlayoff-Windows-Setup.exe](../../releases/latest/download/PicturePlayoff-Windows-Setup.exe) | Run it, and choose who it's for and which folder or drive it goes to. If SmartScreen says "Windows protected your PC", click **More info**, then **Run anyway**. |
   | Mac with macOS 11 or newer | [PicturePlayoff-macOS.pkg](../../releases/latest/download/PicturePlayoff-macOS.pkg) | Open it and follow the installer. It's signed, and Apple has checked it. |
   | Linux | | [Run from the source code](#run-from-the-source-code). |

   Windows warns because its installer isn't signed with a paid developer certificate yet. What's new and the files' checksums are with the [latest release](../../releases/latest).

2. **Start it** from the Start menu (Windows) or the Applications folder (Mac). A small window shows how players join; closing it stops the game. Your browser opens PicturePlayoff in English; to use another language, pick it on the home page.
3. **Connect the AI.** On the home page, press **Set it up now**. The setup page takes you through it one step at a time: get a key from Google, turn on payments if Google asks, and watch the game paint a test picture. ([Step-by-step guide](docs/API_KEYS.md))
4. **Host a game.** Type your name and click **Host a game**. Everyone else scans the QR code, on the same Wi-Fi. With at least three players in, click **Start the game**.

> When your computer asks whether PicturePlayoff (or Python) may use the network, click **Allow** (on Windows, on **Private networks**). Without it, other devices can't join.

## How a game goes

1. The host invites people, adds AI players if they like, and picks the game's features.
2. Each round, one player picks a topic.
3. Everyone describes the picture they imagine, and AI paints it.
4. Everyone votes for their favorite, without knowing whose picture is whose.
5. The most votes wins the round. After the last round, the most round wins takes the crown.

The [player's guide](docs/GUIDE.md) explains the lobby, art styles, AI characters, the Lounge and every page.

## AI services

| Service | What it does in the game | Setup |
| --- | --- | --- |
| **Google Gemini** | text, pictures and winner videos; the default, and the easiest to set up | [Set up Google](docs/API_KEYS.md#google-recommended) |
| **OpenAI** | text and pictures (it paints the best pictures) | [Set up OpenAI](docs/API_KEYS.md#openai) |
| **xAI Grok** | text, pictures and winner videos | [Set up Grok](docs/API_KEYS.md#grok-xai) |
| **ElevenLabs** | optional voices for the AI characters, and music for every picture (paid plans) | [Set up ElevenLabs](docs/API_KEYS.md#elevenlabs-voices-and-music) |

You pay the AI company directly for what you use. Before every game, the lobby's **Estimated cost** says what it will cost with its players and settings. Voices, music and winner videos cost the most, so they stay off until the host switches them on.

## Your data and privacy

- Everything stays in one folder on the computer running the game: games, pictures, photos and settings ([where it is](docs/CONFIGURATION.md#your-data)).
- Your API keys stay there too. Players only ever see a masked version.
- Descriptions, pictures and the photos of the people in them go to the AI company you chose, so only add people who agreed.
- PicturePlayoff has no player accounts or passwords. Keep it on your own network, and don't expose it to the internet.
- Once a day, it asks GitHub whether a newer version is out. Nothing about your games or players is sent. **Settings → About** turns it off.

## Help

- **Other devices can't open the address.** Check that they're on the same Wi-Fi (not a guest network), and that the computer's firewall allows PicturePlayoff (or Python).
- **A picture fails with a safety message.** The AI company refused the description or threw the finished picture away; the message says which. Try other words, or just try again.
- **"Rate limit" or "quota" errors.** The AI company is busy, or your account has run out of credit.
- **More fixes**, and how to see what went wrong: [troubleshooting](docs/CONFIGURATION.md#troubleshooting).

## Updating and uninstalling

When a new version is out, the home page says so on the computer running the game, and **Settings → About** has the download. Run the new installer: it closes PicturePlayoff first (on a Mac, it asks to), and your games, people and settings stay. To uninstall, use **Settings → Apps** on Windows, or drag PicturePlayoff from Applications to the Trash on a Mac. Your games stay until you delete them: the Windows uninstaller offers to, and on a Mac you delete [their folder](docs/CONFIGURATION.md#your-data).

## Run from the source code

On Linux, or to run the code directly, you need [Python](https://www.python.org/downloads/) 3.10 or newer (on Windows, tick **Add python.exe to PATH** while installing it).

1. Download PicturePlayoff: **Code → Download ZIP** on GitHub, or `git clone`.
2. Double-click `start.command` (Mac) or `start.bat` (Windows), or run `./start.sh`. If macOS blocks `start.command`, run `./start.sh` in Terminal instead, or let it through: on macOS 15 or newer, click **Done**, open **System Settings → Privacy & Security**, scroll down and click **Open Anyway**; on older versions, right-click the file, choose **Open**, and **Open** again.

The first start takes a minute to install what the game needs into a `.venv` folder. Then connect the AI and host a game as above. Options, Docker and where the data lives: [docs/CONFIGURATION.md](docs/CONFIGURATION.md).

## Contributing

Bug reports, ideas, translations, art styles and code are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) explains how the code fits together, and [AGENTS.md](AGENTS.md) has the instructions for AI coding agents. Security problems: see [SECURITY.md](SECURITY.md).

## License

PicturePlayoff is released under the [MIT License](LICENSE). It bundles the [Big Shoulders](https://github.com/xotypeco/big_shoulders), [Instrument Sans](https://github.com/Instrument/instrument-sans) and [Inter](https://github.com/rsms/inter) fonts under the SIL Open Font License (`pictureplayoff/static/fonts`). The AI prompts and the art style library come from an earlier, private version of the game.
