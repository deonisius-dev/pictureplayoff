# What a game costs

The host sees an estimate at the top of the lobby's settings: what a round costs, what the whole game costs, and what can add to it (a retake, each chat message). It follows every change to the players and settings. The prices and the model are in `pictureplayoff/costs.py`, whose docstring names the price pages. The code wins over this page.

## How it's worked out

- **Prices are the providers' own**, in US dollars, for the models and picture settings this version comes with, checked on the date in `PRICES_CHECKED`. Pictures and videos follow the price lists (per picture, image token or second).
- **AI text is billed per token**, so each request's size is measured on real games (`TEXT_CALLS`: a real bio, chat and history in the prompt, answers as long as saved ones), plus an assumed amount of thinking, which providers don't publish. An AI player's picture idea is the exception: 72 of them on Gemini on 2026-12-18 thought about 1,600 tokens each, twice the amount assumed until then.
- **Google's pictures think first**, billed like text. Measured on 2026-12-08 on Nano Banana 3 at medium, four game pictures thought 2,370 tokens on average (780 to 3,430), so they're priced at 2,400. The 300 assumed before had put a game of 6 players over 4 rounds at $1.61 instead of $1.99. Each image sent in was 1,120 tokens, as assumed.
- **ElevenLabs is counted in credits, never dollars**, because it's paid with a plan's credits: about half a credit a character read aloud, about 300 to design a voice, about 900 a minute of music. What AI writes for them (the music's plan, a voice's profile) is in dollars.
- **The chat is priced by what its director plans**, not by every AI player at every moment: about 1.3 lines for a message that names nobody (1.65 with follow-ups), an opener and maybe an answer for the talk about the last round, about nine optional lines a round, and every AI player at the crowning. Those numbers were measured on whole games on 2026-12-02, at Normal. The game's [Chattiness](chat.md#chattiness) changes how many lines there are, and how many characters a voice reads.
- **People in pictures.** A person's picture is taken to show about half the people the game can put in it, at least one and at most 8; an AI player's, two. Each brings one photo.
- AI voices are priced as if every line is heard. OpenAI's prompt-cache discount is left out.

## Rules for changes

- **A new default model or picture setting needs its price**: `tests/test_costs.py` fails until it has one.
- A price that changes on a known day gets a second rate with its start date (Gemini 3.8 Flash doubles on 2027-01-01).
- A model typed with **Override** has no price: the estimate keeps the default's and names the setting, and Settings says so when Override is pressed.
- When a prompt or a chat-line size changes, its measured size changes too (the word caps rose by a fifth on 2026-12-05, and so did the chat-line sizes).
