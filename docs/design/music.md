# Music for every picture

With **Music** on (an ElevenLabs key), every picture gets a soundtrack of its own as soon as it's painted, a person's and an AI player's alike. AI plans it (`agents.write_music`, `prompts.music_prompt`) and Eleven Music composes it (`ElevenLabsMusicProvider`), or a custom AI does, from the same plan, at the length its custom_ai.json gives ([custom AI](custom-ai.md)). The code wins over this page.

## The plan

- **AI looks at the picture** (attached like an AI judge's), its description, the round's topic, its art style and who's in it, and scores it like a film scene: from its world and atmosphere rather than its joke. Magical music for magic, warm and unhurried for everyday life, a place, an era or a season as they sound. No cartoon clichés, and a funny picture is scored in earnest, never deadpan.
- **Styles in English.** Genre, era, tempo, key, instruments and recording are short English styles, because Eleven Music reads styles in English only. The title is in the game's AI language.
- **Four parts that develop.** Each part changes something you can hear, and at least one moves the music on (a new theme, a breakdown, a new rhythm, a key change). Left alone, the music model played every instrument all the time and the piece looped, so:
  - each part is named by its role (Intro, Theme, Breakdown…), which Eleven Music reads as its label, and says what plays in it, with "just" for a sparse one;
  - a repeating figure (an ostinato, a ticking beat) stays in one part, since the whole piece's styles sound in every part;
  - the first part lasts about 7 seconds, so the music changes early;
  - the last plays on to the very end and closes on a final chord, with no fade-out or silence;
  - the parts after the first are composed at medium context adherence: at the default, high, many pieces looped one figure for 30 seconds.
- **The key** sits on one of three home notes drawn at random: left to choose, AI put nearly every piece in D minor.
- **No words.** The music is instrumental; at most one part (two past 40 seconds) has soft wordless voices in the background ("ooh", "aah", a hum). Lyrics the AI writes anyway are left out. It never names a real artist, band or song, which Eleven Music refuses.
- A plan Eleven Music refuses with a suggestion is tried as suggested; one it still won't take becomes one sentence it composes on its own. A key, permission or plan problem fails with a plain sentence and isn't retried; anything else is tried again with a new plan, three times in all.

## The game waits for it

- **A picture is done once its music is in**, or couldn't be made. Until then its maker shows as "Composing music…", and the vote waits, for 4 minutes at most, since ElevenLabs could hang. So the vote starts with every picture's music.
- The host's **Start voting now** keeps pictures whose music is still being composed. The crowning never waits for music. A retake drops the earlier picture's music.
- Music still being composed when the room closes goes on, so the Gallery gets it; only stopping the server stops it.

## It can't give a picture away

- It has no words, and the plan never learns who made the picture.
- When the vote starts before all of it is in, the ballot gets the round's music all at once, when the last piece is in: the first one ready would point at whoever finished first.
- Your own picture's music can't be played before the vote either.

## Playing it

- It plays while its picture is open in the picture viewer, from the vote on, and in the Gallery. Never in the slideshow while players wait. It starts during the tap that opened the picture, as an iPhone requires, and gets quieter under an AI voice (or waits for the line to end, where the browser can't lower a sound).
- **Play all with music** is the host's alone, and plays on every screen at once: the ballot full screen, the same picture everywhere, the next one when its music ends, then back to the ballot. The server keeps where the show is. **Only the host's device plays the music**: of the host's pages, the one that pressed a control last, which also says when each piece ends. Everyone else watches without sound. A show nobody runs any more ends by itself.

## The picture moves with it

While a picture's music plays in the picture viewer, the picture is shown in shots, like a film of a still (`static/js/motion.js`, planned by `static/js/lib/moves.js`): the camera close on one of its subjects or wide on the whole scene, moving all the while, each shot dissolving into the next. Built 2026-12-12 on the host's request, a still picture that feels alive while its music plays. The first version that day moved one continuous camera over the picture, never further in than 1.3 times; the host found it too subtle and asked for close views that move and dissolve into the bigger picture and back, differently for each kind of music. Shots and dissolves replaced it the same day.

- **Still first.** For the music's first 5 seconds the whole picture shows, so everyone takes it in. Then the first shot dissolves in, close on the main subject for every kind of music but tense, and the last shot settles on the whole picture by the time the music has ended (its last chord rung out, as heard in the track: Eleven Music's pieces mostly end 1 to 3 seconds before the file does). It keeps to the music's own clock: paused or loading, the picture holds still where it is.
- **How it's shot comes from the music's mood**, as AI planned it (the views' `musicFeel`: mood, tempo, beats in a bar, the parts' planned lengths). Seven ways, with their numbers for a 30-second piece:

  | Music (moods) | Shots | Dissolves | Moves |
  | --- | --- | --- | --- |
  | calm, **glide** (serene, cozy, everyday, nostalgic, heartwarming, melancholic, chill) | 5 to 8 s, close then wide | 2.4 s, soft | close: a slow pan across the subject at 1.65 to 2 times; wide: easing out from 1.2 |
  | dreamy, **float** (magical, whimsical, dreamy, romantic) | 4 to 6.5 s, two close, one wide | 2 s, drifting through: the outgoing shot keeps pushing in, the incoming one settles from closer | on a curve with a sway of up to 1.2 degrees |
  | playful, **hop** (playful, comical, absurd) | 1 or 2 bars, one subject after another, now and then the whole scene | 0.3 s, on the beat | pops in with a bounce to 1.8 to 2.2 times, tilted 1.5 to 2.5 degrees one way and then the other |
  | energetic, **sweep** (energetic, adventurous) | 1 or 2 bars | 0.45 s, on the beat | a brisk pan across half the view, one way and then back, banking 1.5 degrees, a push in on the beat |
  | epic, **rise** (epic, triumphant) | 4 to 7 s | 1.6 s | each shot starts close and pulls back, rising, each wider than the last (from 2.35 to 1.6 times first, 1.75 to 1.15 last); the last pulls back from the main subject to the whole picture over the music's last part |
  | tense, **creep** (tense, dramatic, serious) | 4.5 to 7 s | 1.3 s | no dissolve at first: a slow push in from the whole picture; then tighter pushes on each subject (1.35 to 2.1 times), the horizon tilted about 3 degrees one way and then the other |
  | spooky, **haunt** (spooky, mysterious) | 5 to 8 s, close then wide | 3.2 s, resting halfway for about a second like a double exposure | drifting, slowly turning up to 2 degrees and wandering |

  A mood AI made up is matched by its words, or else by its tempo. The shot before the last is always a close one, so the last dissolve opens out to the whole picture.
- **It follows the track itself**, heard in the browser (decoded, about a tenth of a second for 30 seconds of music): shots change where the sound changes most near each planned part (the music model often changes a little off the plan) and on the beat, the camera moves faster and goes further in where the music is louder. On 40 of the game's Eleven Music tracks (2026-12-12) the beat was the planned tempo, or half or double it, whenever it stood out at least 4 times above average (33 tracks); the 7 that stood out 2.4 to 3.9 times were all off it (rubato, or no clear beat), so below 4 the shots keep the planned tempo and don't snap to a beat.
- **Close shots aim for the picture's subjects**, in turn: skin, color that stands out, fine detail and the middle count most, the edges least (a bright lamp or a strip of sky won at the edges before skin and the edge fade were added). Up to three subjects; with one, its sides too. A shot travels toward the next subject, so the eye is led on to it.
- **A dissolve takes two copies of the picture**: the one below, and one on top that fades in or out over it. A copy that's out of sight moves to its next shot's first pose halfway between its shots, never while it shows.
- **The picture never leaves its frame.** The frame has the picture's shape and size, and every pose keeps the view inside the picture, tilt included. Close shots go up to 2.35 times: the viewer shows the 1600-pixel copy and full screen the original (2048 pixels or more on the game's pictures), so they stay reasonably sharp. Checked on the 40 tracks, every way of shooting, five picture shapes (4:3 to 9:16) and four layouts of subjects, with and without hearing the track (7,000 plans): still before 5 seconds and on the whole picture after the end, both copies inside the picture whenever they show, no jumps on a copy that shows, dissolves that never overlap. The view is on average 1.5 to 1.8 times in (the first version: about 1.1).
- **Every screen moves alike.** In Play all with music, the players' devices and the big screen follow the show's clock and plan the same shots from the same picture and music (checked: the same keyframes, and the same moment within 10 ms in one browser; with the dissolves, the host's screen and the big screen were in the same dissolve at the same moment).
- Nobody whose device asks for less motion gets any; a browser without container units or animations shows the picture as before. The slideshow while players wait has no music and doesn't move.
- `musicFeel` goes out with the ballot's music: only what anyone hears in the music anyway (no title, no scene).

## Cost

About $0.15 a minute of music (paid in ElevenLabs credits, about 900 a minute) plus AI's plan, for every picture and every retake ([costs](costs.md)).
