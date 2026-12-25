# AI voices

With **AI voices** on (an ElevenLabs key), the AI players' chat lines are read aloud, each in its character's voice. Nothing else is read aloud. The code wins over this page: see `CharacterService` (`library.py`), `ai/audio_tags.py`, `providers/elevenlabs_provider.py` and `static/js/voices.js`.

## Making a voice

- **A voice is made as a game starts**, never when a character is created, so characters nobody plays with cost nothing. A voice made for an earlier game is checked first and made again if the account lost it. By hand, a character's page has **Create voice** and **New voice**.
- **AI works out the voice first** (`write_voice`), from the bio and the portrait description: the description ElevenLabs designs it from, opening with the native language, gender and age as ElevenLabs' voice design guide recommends, since the design API has no age or accent setting; and a profile (gender, age, native language, regional accent, the accent it has in other languages) used for audio tags.
- **Cloning from a recording** (ElevenLabs Instant Voice Cloning) takes the place of the designed voice. The recording is kept, so a clone the account lost is made again from it. A cloned voice has no profile, since it has the recording's own accent, so its lines get no accent tag.
- **Voice slots.** An ElevenLabs plan keeps only so many voices (free 3, Starter 10, Creator 30), and the game never deletes one by itself to make room. When the account is full, the host is asked which characters' voices may go, least recently played first, never one of a character in an open game, or can start without the voices there's no room for. A voice the game didn't make is never touched.

## Audio tags

- With a voice model that acts out tags (Eleven v3 and newer), every line opens with the character's accent tag (`[strong German accent]`; none in its own language unless the accent is regional) and gets one to three tags for emotions, sounds and ways of speaking (`[excited]`, `[sighs]`, `[whispers]`), in English, with no sound effects.
- **Laughs and sighs.** The model never sees the tags it used before (the chat it reads has the words alone), so characters fell into opening every line the same way. Replaying saved games on 2026-12-03, 44% of lines opened with a laugh, every line for some characters; others opened every line with `[sighs]`. The rule now says a laugh comes right after what it reacts to, only when something is funny, and never first (opening laughs: 17%). On top of that, a laugh or a sigh that opens a line is left out of its voice when one of the character's last three lines opened with the same sound (`calm_opening_sounds`): opening laughs 10%, opening sighs 8% (from 23%), and never two in a row.
- Everyone reads the words alone. Only the voice gets the line with its tags (`speech`), which never reaches a browser. An older speech model chosen with Override gets no tags.

## Playing them

- **A line is read aloud the first time a device asks for it**, so lines nobody hears cost nothing, and every device after the first gets the same clip.
- **Only the host's device plays them by itself**, one after another in chat order, so the room never echoes. Everyone else taps **Play** to hear a line on their own device. Of the host's pages in one browser, the big screen reads them while it's on screen, else the game page; the page reading them holds the turn in `localStorage`.
- **A line shows as its voice starts.** While the host's device is connected, the server holds each new AI line back for its voice: only the host's devices get it, and everyone else gets it once the host's device says it started playing. A held line shows by itself once nobody will read it: its clip couldn't be made, the host's device lets go (muted, the bell off, the chat paused, in the background, or the browser wants a tap first), the host's device is gone for a few seconds, or the oldest line has waited about 90 seconds.
- **The chat waits for the voices.** The director writes its next line only once at most one line waits for its voice, so the chat never runs ahead of what the room hears.
- **One audio element plays everything.** An iPhone only lets a page play sound by itself through an element that already played during a tap.

## The voice service's line

One ElevenLabs account makes only so many things at once and refuses more (some plans allow only 2). So everything the game asks of it, in every game and on the characters page, waits its turn in one queue, two at a time (`providers/queue.py`): a line read aloud first (a room is waiting to hear it), then a voice being designed or cloned, then a picture's music. Checks that make nothing don't wait.
