# Changelog

Notable changes for players and hosts, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow `__version__` in `pictureplayoff/__init__.py`.

## 1.6.1 - 2026-12-28

### Added

- **Videos end with the game's name.** A movie, or a picture with its music, shared with the PicturePlayoff border ends by pulling back into the crowned golden frame, with the game's name and address. **Just the movie** ends as it was made.
- **A button that opens the app.** On a phone or tablet, sharing starts with the app you want: Facebook, Instagram, TikTok, X, WhatsApp, Telegram, Threads or Reddit. The steps save your picture, open that app, and show where to tap in it. Without the app, its website opens.
- **Pictures of what to tap.** Every step that sends you somewhere has a small drawing of it: the button in the app or on the site, the phone's own menu, the Downloads folder.

### Changed

- **The PicturePlayoff border is thin now**, so your picture is practically as large with it as without it. It keeps the picture's own shape, with the topic and PicturePlayoff.com on its lower edge. **Story**, which fills a phone's screen, is still there under **Shape and text**.
- **Sharing a video from an iPhone or iPad** has new steps. They show where Safari puts it, how to hand it to your app from there, and how to get back.
- The text to post names the game's site as pictureplayoff.com, without the https://. Some mail programs turned that into a long address nobody recognizes.
- In Russian, the choice is called «В рамке PicturePlayoff».

### Fixed

- The steps for Instagram and Telegram on a computer left out a click.

## 1.6.0 - 2026-12-26

The number skips ahead because test versions before the first public release went up to 1.5.8.

### Changed

- **On a phone or tablet, sharing is one button and a few short steps.** The button saves the picture or the video, and the steps say how to post it from Facebook, WhatsApp or any other app, with the words your own phone uses.
- **On a computer, sharing goes step by step.** Click Facebook, Instagram, TikTok, X, WhatsApp, Telegram, Threads or Reddit, and you see where your picture was saved and what it's called, a button that opens the site beside the steps, and what to click there. On the computer running the game, **Show me** opens the folder with your picture marked in it.
- **Email or message** opens the computer's own share menu, where it has one.
- Nobody has to press **Make the video** any more: a picture with its music, or a movie, gets ready by itself.
- Choose between the **PicturePlayoff border** and **Just the picture** with one tap. The shape and the text are under **Shape and text**.
- The text to post no longer has hashtags.

## 1.0.0 - 2026-12-25

The first public release. The changes below are since the last private version.

### Added

- **Share** a picture or a movie on TikTok, Instagram, Facebook or in a chat, once a round's results are in: shaped for a story, a post or a chat, with the topic and a text to post. A picture with music becomes a video that moves with it, made on your own device. **Help others find the game** adds a small PicturePlayoff.com line; **Just the picture** leaves everything off. On a computer, a QR code opens the picture on your phone.
- An installed PicturePlayoff has a window of its own instead of a console or Terminal window: the address and QR code for players, a button that opens the game, and one that stops it. On a Mac it's an app like any other, with **Quit** in its menu.
- The Windows installer asks who PicturePlayoff is for: just you, with no administrator, or everyone who uses the computer. Then the firewall lets phones on your private network in without asking.
- **Settings → About → Stop now** stops PicturePlayoff from the browser, on the computer running it. `--stop` does it from a script.
- When PicturePlayoff stops, open pages say so, and come back by themselves once it runs again.
- Both installers speak Spanish, French, German and Chinese too.
- **AI players** in the game settings has two settings for every AI player in the game. **How they paint**: **Humorous** (the default) makes the room laugh, at the people in the pictures when **People in pictures** is on, and **Artistic** goes for a striking picture of the topic. **Chattiness**: **Quiet**, **Normal** or **Chatty**, how much they talk in the chat. The Lounge has a Chattiness of its own.
- Movies can be deleted, like pictures: a game's winner videos (on the computer running PicturePlayoff) and the movies you made in the Lounge. The picture a movie was made from stays.
- Carl and Princess Donut come with the game, among the English starter characters.
- The game speaks Spanish, French, German and Chinese (simplified), each with its own Starter topic deck and the art styles' names and descriptions.
- Each of those languages has seven AI characters of its own that come with the game. Some examples: Claude Monet and Arsène Lupin in French, Kaiserin Sisi and Mephisto in German, Don Quijote and La Catrina in Spanish, 林黛玉 and 猪八戒 in Chinese.
- **See how it's played first** plays a sample round in each of those languages, with three of that language's own characters.
- Until the AI is set up, Home lists every language the game speaks under **Play in your language**. Pick yours, or keep English. You can change it any time at the top of the page.
- A picture moves with its music while it plays. After 5 seconds of the whole picture, it's shown in shots, like a film: close on the people and things in it and wide on the whole scene, each moving and dissolving into the next, in a different way for each kind of music. Calm music lingers in long, slow shots, playful music jumps from face to face on the beat, epic music pulls back to reveal the scene, tense music pushes in. It's back on the whole picture when the music ends, and on every screen at once during **Play all with music**.

### Changed

- The installers close a running PicturePlayoff before they update it (a Mac asks to). If a Windows update fails, the old version comes back.
- The Windows installer checks the folder you pick: it makes a PicturePlayoff folder in one that has other files, and says when Windows won't let it write there. Picking another folder in an update moves the program.
- Windows calls the program PicturePlayoff, not Python, when it asks about the network and in Task Manager. It asks once more after this update.
- Closing the game while someone plays asks first.
- Chattiness is set for a whole game or for the Lounge, no longer for each AI character.
- The Lounge is called «Салон» in Russian.
- The game's title is now two colors: Picture in white, Playoff in yellow.
- The documentation is reorganized: a short README for installing and setting up, a [player's guide](docs/GUIDE.md), a page on [running the server](docs/CONFIGURATION.md), the [game rules](docs/GAME_RULES.md), [design notes](docs/design/README.md), and a short [AGENTS.md](AGENTS.md) for AI coding agents.

### Fixed

- The home page says by itself when a newer version is out. Before, a page that was open already, like the one that opens with the game, only said so after a reload.
- The home page's counts, such as games played, are right when you come back to it.
- Stopping takes a fraction of a second. It took 3 seconds with a page open, and Ctrl+C could hang for minutes while the AI was painting.
- Closing the Terminal window stops the game properly instead of cutting it off.
- When another program uses its port, the game takes the next one. On Windows it could fail to start instead, and on a Mac your browser could open the other program.
- With **People in pictures** on, AI characters no longer put themselves in pictures the game didn't pick them for, where they came out looking like someone else. With it off, they stay out of their own **Humorous** pictures too.
- A winner video or Lounge movie the AI refuses keeps the photos of the people in it for its next try, unless they were the problem, so people still look like themselves. That try also says that anyone who looks famous only looks like them.
- AI players write their picture's description in the game's language. Before, they often came back in English when the game was in another language.
- When AI writes a topic deck's topics about just a name, such as Star Wars or Halloween, they're in your screen's language. Before, they all came back in English.
- Art styles you create are written in your screen's language, on the Art page and in the Lounge. Before, a style named after an artist, studio or game, such as Van Gogh or Ghibli, got its description in English.
