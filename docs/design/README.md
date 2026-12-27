# Design notes

Why parts of PicturePlayoff work the way they do, and what was tested to decide it. Read the note for an area before you change how it behaves or rewrite its prompts.

The code and its docstrings are the source of truth for names and numbers. When a note disagrees with the code, the code wins: fix the note.

| Note | Covers |
| --- | --- |
| [ai-players.md](ai-players.md) | AI players' topics, scenes, descriptions and votes |
| [characters.md](characters.md) | the character library: starter characters, summaries, changes with AI, languages, memory |
| [chat.md](chat.md) | the chat's director: who speaks, when and how much (Chattiness); pausing and @ names |
| [voices.md](voices.md) | AI voices: making them, audio tags, which device plays them, voice slots |
| [music.md](music.md) | every picture's soundtrack, and Play all with music |
| [pictures.md](pictures.md) | what the image model gets, the art style library, people in pictures, refused pictures |
| [videos.md](videos.md) | winner videos, the Gallery's Movies, picture-in-picture |
| [sharing.md](sharing.md) | sharing pictures and movies: the steps on a phone and on a computer, what the networks and browsers allow, the border, videos made in the browser |
| [lounge.md](lounge.md) | the Lounge |
| [lobby-and-setup.md](lobby-and-setup.md) | the host's lobby, remembered settings, topic decks, the setup page, the tour, key problems |
| [installing.md](installing.md) | the installers' questions, the window of an installed copy, stopping the game |
| [costs.md](costs.md) | the lobby's cost estimate |
| [custom-ai.md](custom-ai.md) | a host's own AI: the folder, its contract and checks, prompt files, models that can't see pictures |
| [waiting.md](waiting.md) | the slideshow, Brick breaker and Blot hunt |

Add to a note when a behavior was decided by a test, or by a trade-off someone could undo by accident. Say when you tested and what with.
