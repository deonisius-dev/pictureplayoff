# While you wait

From the moment a player presses **Create picture** until voting starts, three optional things to do sit where that button was: a slideshow, Brick breaker and Blot hunt (`static/js/screens/pastime.js`, `lib/bricks.js`, `lib/blots.js`). All three belong to the device; the server only hands out pictures. The code wins over this page.

## The game comes first

- When the player's own picture is done (painted, and with music on, its music in too), whatever is open closes by itself, kept as it was, and a toast says the picture is ready. It closes the same way when voting starts.
- The buttons ignore taps for a moment after they appear, so the second tap of a double tap on **Create picture** opens nothing.

## The pictures

- Finished pictures from every game, at random, each with its topic and maker (`GET /api/gallery/pictures`). Only rounds whose results are in, so no ballot is given away. The Lounge's pictures aren't there: they have no topic or player.
- With fewer than 12, example pictures from the style library fill in, so the first round of the first game has something too.

## Slideshow

The picture viewer with a new picture every 5 seconds, **Pause** and **Play**, a crossfade, and the topic and maker under each picture. After the last one, a new shuffle. Opening it again in the same wait carries on where it was.

## Brick breaker

- A picture cut into bricks, each the average color of its patch; every broken brick shows the sharp picture underneath. 8 × 8 bricks on touch screens, 10 × 10 otherwise. Three lives.
- About one brick in seven glows and drops a capsule: more balls, a wide paddle, a slow ball, a fireball that goes through bricks, an extra life, and the red ones (a small paddle, a fast ball).
- A cleared picture shows its topic and maker; the next one is 5% faster. Left alone for 12 seconds, the last three bricks crumble by themselves.
- On a phone a finger anywhere moves the paddle, read with a margin at both edges so the thumb never reaches the bezel.
- The field is 1000 units wide with a fixed physics step, so it plays the same on every screen. The module has no text, so it needs no translating.

## Blot hunt

- A picture under frosted tiles, with paint blots under 15% of them: minesweeper rules with its own name and look. Tiles are 38 px on phones and 44 px elsewhere.
- **No board needs a guess.** The blots are laid when the first tile is uncovered, never on it or around it, and `layBlots` tries boards until a solver (using each number, then pairs of numbers sharing tiles, then the count left) can uncover the rest from that tile.
- On a phone, an **Uncover** / **Flag** switch says what a tap does, and holding a tile flags it. On a laptop, right-click flags, and the arrow keys move a frame over the tiles.
- The best time is kept per board size, and the clock only runs while a board is on screen.

## Kept

Each game lives as long as the page, so closing its window only pauses it. What's left of it is saved on the device for 12 hours (`localStorage`), so a reload carries on. The screen stays on while any of them is open, where the browser allows it (only on secure pages, so not on phones that joined over plain `http://`). A game's canvas lives in an element the page's renderer skips (`data-morph-skip`), and is emptied when it's let go, because iPhones keep a canvas's memory otherwise.
