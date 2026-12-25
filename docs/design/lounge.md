# The Lounge

Where people hang out with AI characters outside the games: chat, pictures, music, movies and voices, with no rounds, votes or scores. It took the place of the Studio and of "Chat with characters" (their old addresses lead there). The service is `pictureplayoff/lounge.py`, whose docstring has the overview; the page is `static/js/screens/lounge.js`. The code wins over this page.

## One conversation per browser

- Each browser has one conversation, kept in the database until it's ended (`lounges`, `lounge_lines`), so a restart doesn't lose it. It's keyed by the session's hash, which is never sent to a browser, and only that browser's live connections get it.
- The page is the conversation: it fills the screen like a chat app and never scrolls itself; the message box stays at the bottom. From 980 px, a column on the right has **End the conversation** at its top, where it's easy to find, then who's here, **Invite** and the settings.

## Characters

- Up to six at a time. Each says hello as it comes in, and each is a copy of its character from when it came in. The chat's director plans who answers the person, as in a game ([chat](chat.md)).
- **How much they talk** is the conversation's Chattiness, as in a game ([chat](chat.md#chattiness)): Quiet, Normal or Chatty, in the Lounge's settings. It counts at once, and the next conversation starts with it.
- **It never goes dead.** Once the conversation has been quiet for 30 to 50 seconds (sometimes longer), a character says something on its own, mostly to another character, at most once to the person, about the pictures made there or to everyone. Only while a Lounge page is open, and only three such lines (one with a single character there; at Quiet one, at Chatty five) until the person does something again, because each one is an AI request: about a quarter of a cent on Gemini, measured on 2026-12-06. After a restart they wait for the person.
- **Only a line that answers the person may start a picture or music** (`Step.act`), so a follow-up never paints the same request twice.
- **Its own prompts** (`ai_lounge_*`) keep the chat rules of the old chat with characters word for word, set the scene as a get-together with the host who invited everyone, and say what a character can do there: paint what the person asks for, and have music made for the newest picture (the answer's JSON: `message`, `paint`, `music`). The server acts on those only in a reply to the person.

## Pictures

- A person's picture is painted exactly as a player's picture in a game would be ([pictures](pictures.md)). A character's is written by the character first (what was asked, the people picked, anyone else only when the request is about them, and the style), then painted in its favorite style unless another was picked, and shown with a few words of its own.
- A style named in the request's own words is painted as "Your own words" with that style, unless it's an art style created in this conversation: then it's painted in that library style.
- One browser has three pictures painted at once and six on their way at most. A failed one keeps its friendly error and can be tried again; a restart marks unfinished ones as failed.
- **Reactions.** When a picture is ready, one or two characters react to it, seeing it, never the one that painted it; a character in the picture is likelier to.
- **Whose a picture is.** A picture belongs to the browser that made it; views only say whether it's yours, and a character's shows who painted it. Its maker sees it while it's painted or failed; everyone else only sees finished ones. Its maker, or an admin, may delete it, add music or a movie, or delete its movie and keep the picture (`LoungeService.delete_movie`).

## Art styles, music and movies

- **Art styles** created there are the same custom styles the Art page makes. Once one is ready, one or two characters look at its example and say what they think; from then on they know the styles created there and can paint in one asked for by name.
- **Music** is planned and composed as for a game picture ([music](music.md)), with no round topic.
- **Movies** are made the way a game's winning picture gets its video ([videos](videos.md)), with a request that opens with what the Lounge is instead of a round and its topic. Nothing makes one by itself: a movie costs more than anything else in the Lounge, so pressing **Create movie** first says how long it is, which AI makes it and about what it costs. Only the picture's maker (or an admin) may ask for one.

## Voices

With **Read their lines aloud** on, every character there gets its voice as when a game starts, and the page reads each new line aloud by itself, showing it as its voice starts, or at once when it won't be read aloud (sound off, page in the background). A character's next line waits for its voice for 30 seconds at most. Characters in open games and other conversations keep their voices when the account is full.

## Ending it

**End the conversation** asks first, then every character there writes its diary of it ([characters](characters.md)). The conversation stays in the database, ended, until they're written (a restart in between writes them at the next start), then it's forgotten with its voice clips. One left quiet for a day ends by itself. The next conversation starts with the last one's options.
