# The lobby, setup and the first visit

How a host gets from nothing to a game: the setup page, the tour, the lobby, its remembered settings and the topic decks. The code wins over this page.

## Every step says what to do now, once

Many players are new to games like this, or over 60. So each screen opens with one short instruction (`guide()` in `components.js`) and has one main button at the bottom. While that button can't do its job yet it looks switched off but stays tappable: its note says why ("Needs 2 more players"), and a tap shows what to do first. Rules live in **How to play** in the game menu, not on every screen.

## The host's lobby

- **Two steps: Players, then Game settings.** The settings are a step of their own so that every host goes through them before every game: the big features used to be folded into a list marked "(optional)", and hosts didn't know the game had AI voices or music. A rematch or a reload starts on Players again.
- **Game features** (People in pictures, AI voices, Music, Winner videos) are cards with a switch. One whose AI service has no key says so, with the way to set it up, and its switch stays off. **More settings** fold into one line each with their current value.
- **AI players** come between the two, once the game has an AI player: **How they paint** (Humorous or Artistic, [AI players](ai-players.md)) and **Chattiness** (Quiet, Normal or Chatty, [chat](chat.md#chattiness)), one setting each for all of them, with a line on what the one picked means. The maintainer wanted both here on 2026-12-18, for the whole game: until then, Humorous was a Roast mode switch on the Players step, off by default, and each character had a Chattiness of its own. The other players see how they paint under "This game has".
- **Which AI writes and which paints** sit above the settings, a tap away, with a crown over the best at each (Google for text, OpenAI for pictures). It's this computer's setting, not the game's, so only an admin can change it and **Restore defaults** leaves it alone.
- **The estimated cost** opens the step, for the host only ([costs](costs.md)).
- **The invite** says devices must be on the same Wi-Fi as this computer, since the address opens nowhere else, with tips folded under "A device can't open it?". A server with a public address (`PICTUREPLAYOFF_PUBLIC_URL`) says none of that.

## Remembered settings

- A new game starts with the settings of its host's last game (kept per browser session in `host_settings`), as far as they still hold: a deleted tag, deck or theme, a number out of range, or a feature whose AI isn't set up any more goes back to a new game's. In another screen language, the AI language follows the screen, and so does a Starter deck that was the only one picked.
- Settings that aren't at their default get an amber dot, and **Restore defaults** puts every one back as a new game has it; the commentator leaves too.
- The default number of rounds dropped from 6 to 4 in December 2026. Saved settings record the default they were saved under, so a host who never changed the rounds gets the new default.

## Topic decks

- **Starter decks** come with the game, one per screen language (`content/decks/<code>.txt`). They're read at startup and never stored, so a new version can update them; to change one, an admin copies it to a new deck. Every screen language needs one (a test checks).
- A new game picks every custom deck plus the Starter deck in the host's screen language.
- **Topics are short and general**, 1 to 4 words naming the situation, place or idea with no details that pin the picture down: "Culinary experiment", not "Culinary experiment with condensed milk". Every player adds their own details, so a round's pictures don't come out alike. AI writes a deck's topics the same way, and a test checks the Starter decks' lengths.
- **AI writes a deck's topics in the screen's language**, unless the request is written in words of another language: an English request on a German screen gets English topics, a Russian one on an English screen Russian topics. The prompt says the screen's language first, and again where it asks for the answer. Asked for the request's own language instead, with the screen's only when that was unclear, Gemini took a request that is only a name as English: Star Wars on a French screen got 50 topics of 50 in English, and so did Marvel, Harry Potter, Halloween and Minecraft on the other screens (2026-12-11). Saying that a name isn't written in any language didn't change it. Now all 7 names tried come back in the screen's language (`topic_deck_prompt` has the numbers).

## Home on the first visit

- Until the AI is set up, a welcome card takes the host card's place, with **Set it up now**, the tour and a way in for someone who already has a key.
- **Play in your language** lists every language the game speaks, each written in its own language ("Русский", "中文"), so newcomers find theirs without reading English. It sits under the game's description, not in the welcome card: on a phone it shows before any setup text, and on a laptop the setup button doesn't move down. English stays the default (the game doesn't follow the browser's language), and the row says the language can be changed any time at the top of the page. It goes away with the welcome card. Added 2026-12-11 so people find out the game speaks other languages.

## The setup page

- **Google by default** for text, pictures and videos since December 2026: most people have a Google account, and one key covers all three. An install that already had an OpenAI key and never chose keeps OpenAI. OpenAI paints the best pictures; Grok is there for people who already use it.
- **One trip at a time.** Each company's steps are a checklist, each one trip to the company's site in a new tab, told in five small steps at most with the company's own button names. The steps were checked against the companies' pages on 2026-12-04 ([API_KEYS.md](../API_KEYS.md)). Their sites change: check them again before a release. The instructions stay on screen: folded away, they lost people.
- **The key is recognized by its shape** (Google's `AQ.` or `AIza`, OpenAI's `sk-`, xAI's `xai-`, ElevenLabs' `sk_`) and checked at once with one tiny request. A key of an unknown shape is never sent to a company to find out whose it is, and a key its company rejects isn't saved.
- **A test picture ends it** (about 5 cents, kept in the Gallery's Lounge section): a key that writes may still not be allowed to paint (Google has no free pictures).
- **Key problems.** Each provider turns its company's error replies into one word (a wrong key, no payment, no money left, a limit, an ID check, a country) and a plain sentence. A problem only the person can fix isn't retried, and it's shown with **Fix it** on Home, in Settings and to the host during a game, until a request works again.

## The tour

- A sample round to play through in about two minutes before anything is set up (`/tour`). It changes nothing: no room, no settings. Three starter characters play with "you", using the game's own screens.
- **The round is made in advance** by `tools/tour.py`, with the game's own prompts: each character writes its picture for the topic, and judges every ballot the newcomer can make without learning who made what. The three descriptions to pick from were chosen from a dozen tried on the judges, as the ones two of the three characters vote for (a real animal, in no costume, up to mischief with food somewhere fancy). A judge doesn't always vote the same way, so the tool judges each ballot up to three times and keeps the take where the newcomer does best. So a newcomer usually wins the round, and otherwise ties.
- Every character in a tour must come with the game (`tests/test_tour.py`). After the English starter set changed on 2026-12-06, the English round was made again on 2026-12-08 with Dracula, Susan and Salvador Dali, on Gemini (Nano Banana 3 pictures), for about $0.60 in all.
  - **The cast decides whether a newcomer can win.** With the Cheshire Cat in Susan's seat, the newcomer got 1 vote in 27: all three judges love the fantastic and voted for the AI pictures. With Susan, who likes everyday photos as Miss Ida Mae did, the newcomer got 2 votes on every ballot on the first take (Susan's and Dali's; Dracula keeps to Dali's painting).
  - **Each AI picture is framed the way a game frames it** (close, middle or wide, and a lens of the character's own world). Without that, the Cheshire Cat and Dali both painted a giant anglerfish floating over the banquet table.
- **French, German, Spanish and Chinese rounds** (2026-12-10) reuse the newcomer's four pictures, with the topic in each language (L’invité surprise, Der ungebetene Gast, El invitado sorpresa, 不速之客). Each cast is three of that language's starters, with the one who picks the topic first: Arsène Lupin, Marie-Antoinette and Marcel; Mephisto, Schaffnerin Sabine and Gartenzwerg Gustav; La Catrina, Diego Velázquez and Tía Mercedes; 猪八戒, 刘姥姥 and 朵朵. On every ballot two or three of them vote for the newcomer. The four rounds cost about $3 on Gemini (20 pictures and 162 judge calls), the German cast test included.
  - **German needed a cast test.** With Dürer in the cast, the newcomer got 1 vote in 27: he prized Mephisto's hatching over a photo, and Mephisto and Sabine went for Dürer's stag crashing a banquet. Six casts were then judged on the same pictures. A cast member's own animal crasher took the votes (Sisi's stag on the table, Münchhausen's polar bear at dinner). Mephisto, Sabine and Gustav, whose slug eats a garden tomato, gave the newcomer 7 votes in 12.
  - **The game's picture prompt slips into English.** It asks for the round's language, but the AI often wrote the description in English: 2 of 3 in the Russian round, all of the first German try, and Velázquez four times running. French and Chinese came back right. `tools/tour.py` now asks again (`in_language`, up to five times) before it paints. Real games had the same slip, until the prompt named the language where it asks for the answer, later the same day ([AI players](ai-players.md)).
- **The Russian round was painted again** on 2026-12-10, after that fix, for its two English descriptions: Бегемот's and Шишкин's are new, and Баба-Яга's toad stayed. Шишкин now paints a woodcutter as the forest's uninvited guest. Бегемот's picture took three tries, as Шишкин's vote decides whether the newcomer can win:
  - His raven on a roast pig won Шишкин's vote over the giraffe, which then got 1 vote in 6 takes.
  - His bear in a tailcoat won Шишкин's vote over the polar bear and the giraffe.
  - Then Бегемот wrote six drafts (all in Russian), and one with no real animal was painted: a swamp imp climbing out of a soup tureen. The newcomer got 2 votes on every ballot on the first take.
  - It cost about 80 cents: 4 pictures, 9 descriptions and 54 judge calls.
  - **Browsers check the tour's pictures every time** (`no-cache`, like code), so a picture painted again under the same name shows up at once. With a week's cache, the old stag showed under the woodcutter's words and votes.
