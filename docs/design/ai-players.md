# AI players

How the AI players pick topics, imagine their pictures and vote, and the tests behind it. The prompts are in `pictureplayoff/content/prompts.py`, whose docstring lists every change from the original game; the calls are in `pictureplayoff/ai/agents.py`. The code wins over this page.

## Writing in character

- The character prompts came from the original game. They now give lengths in words as well as sentences: OpenAI's models write as little as a prompt allows, and with sentence counts alone their characters wrote about half as much as Gemini's. The word ranges follow what Gemini wrote with the original prompts.
- OpenAI's models also took the prompts' rules against overdoing a character ("do not repeat … catchphrases") literally and lost its signature voice. So OpenAI alone gets an add-on that brings it back (`openai_voice_addon`): at the end of the developer message for chat lines, where its answer starts with a hidden `angle` the game ignores, and at the end of the request for votes and commentary. Gemini, Grok and the demo get the prompts as they are.
- With the AI language left to each AI, every prompt names the character's own language explicitly ([characters](characters.md)).

## Topics

- An AI chooser writes a topic of 2 to 5 words in its own spirit, with a hook that leaves a question for every player ("The uninvited guest"), never the answer ("A monster with perfect manners") or an abstract idea ("Order against chaos") (`ai_topic_prompt`).
- Why: a topic that already holds its picture or its joke had every AI player paint the same picture. The original prompt's "high-level" topics came out as abstract theses of the character's taste, and plain deck-style topics kept the pictures apart but were dull. The prompt's docstring has the numbers.
- Each character remembers every topic it picked, across games (`character_topics`). Its prompt lists the newest 100 with this game's topics; a repeat gets one more try, and a second repeat falls back to a deck topic.
- **In the game's language**, with no more than the prompt's language rule: on Gemini on 2026-12-11, 40 of 40 topics. That was each language's seven starters on Russian, French, German, Spanish and Chinese screens, and English starters playing in those five languages. Unlike the scene's description (below), the request doesn't name the language again.

## Scenes

### Each AI player's picture is framed its own way

- One model writes every AI player's scene, and left alone it paints the topic's most typical picture. In a real game on 2026-12-06, all three AI players painted the same giant fir in the same snowy square; their bios changed only the ornaments.
- So each round the game deals every AI player a shot size: close (the main subject fills most of the picture), middle distance (the subject and whoever is with it, doing something) or wide (the subject in its whole surroundings). They're shared out in seat order from an order shuffled once per game, so three AI players get all three and each one's moves every round (`deal_frames`, `SCENE_FRAMES`, `scene_frame_rule`). The request says it right after the topic, and that the idea stays the character's own. Nobody sees it.
- Tested on Gemini: the same picture in 0 of 18 pairs of AI pictures, against 5 of 18 without (4 of 6 on the tree topics), with the same topic fit and every character still recognized. A blind judge found the pictures a little calmer.
- Tried first and dropped: dealing each AI player a story move and a viewpoint ("a rescue in progress", "from ground level, looking up") parted the pictures, but in a real game the deal took them over: a cat's face filling the frame, a mouse's view of a tree trunk, thieves dragging the tree off. Rewriting only a scene that came out like another's left three big centered trees. A dealt mood or time of day left the pictures alike or contradicted the topic.
- With People in the pictures nothing is dealt: who is in each picture already sets them apart (1 of 12 pairs alike), and shots from far away or from behind hid faces in the tests.

### Each AI player's picture shows the character's own world

This is how Artistic pictures bring it in (below). Humorous ones have rules of their own for it, so they draw none of these.

- The original request kept a character out of its own era and home world. Characters from the past then painted the model's default world: Napoleon painted cargo spaceships for "Traffic jam" and camera drones for "Influencer", Cleopatra a glamorous modern woman.
- Now each picture draws one of two ways at random (`draw_lens`, `SCENE_LENSES`): **era** (the character imagines the topic the way someone from its own time and place would, or pictures what it never knew the way it would picture or misunderstand it) or **touches** (the topic stays in its own world, and the character's shows through in a detail, a custom, a building, a piece of clothing or a way of seeing). Both keep the character's famous moments, uniforms, signature props and self-portraits out unless the topic calls for them.
- Tested on Gemini on 2026-12-07, with Napoleon, Cleopatra and Dracula playing two four-round games each. With **era**, 19 of 24 pictures were set before 1900 and a blind judge named the right character from the picture alone in 24 of 24 (16 with the original request), but topics that are modern by nature read less clearly (topic fit 3.8 of 5, against 4.6). With **touches**, topic fit was best (4.8) and the right character was named in 23 of 24. The maintainer liked both, so each picture draws one.
- It's drawn once per picture, so a second try keeps it. Nobody sees it.

### Who is in an AI player's picture

- With People in the pictures on, the game picks one to three people at random for each AI player's picture, from everyone the game's pictures can show, the count drawn too (`draw_cast`, `AI_CAST`). Left to choose, an AI player put the same few people in every picture, often the same ones as the other AI players.
- Its prompt lists those people plainly, AI players named like anyone else, with the rule to give each a clearly visible part and use their exact names. It says nothing about who is an AI player or who was in earlier pictures.
- **A character is in its own picture only when the game picked it for it**, like anyone else. When it didn't, its prompt says to stay out, by name and by description (`NOT_PICKED`), in Humorous and Artistic alike. The image model gets only the photos and portraits of the people picked, so a character that puts itself in comes out as somebody else.
  - Until 2026-12-18 Humorous allowed it, and the game sent the painter's portrait when its scene named it. In a real game that day two scenes slipped past that check: one had the name in another Russian form («Бабой-Ягой»), one only described the character. The maintainer chose the strict rule over a smarter check.
  - Tested on Gemini the same day, with twelve characters and made-up people: the old request put 4 of 12 in their own pictures, three of them by description alone. The new one put in none, in 24 Humorous pictures and 12 Artistic ones ($0.44).

### Humorous or Artistic

- One setting for every AI player in the game (room option `aiPictures`, the lobby's **AI players: How they paint**). Humorous is the default since 2026-12-18, when the maintainer asked for the two. Before, the original's request was the default, and Humorous was a Roast mode switch.
- **Artistic** is the original's request with one paragraph more, `SCENE_ARTISTIC`: go for the striking image inside the topic (a surprising pairing, a play of scale or light, a small detail that says everything) instead of an ordinary view of it, as this character would find it beautiful, strange or moving. Tested on Gemini on 2026-12-18 with nine starters on two topics, against the request without it: the same worlds and topics, with one strong image instead of a whole scene. Susan's traffic jam is mirrored in her sunglasses on the steering wheel; Salvador Dali's first day on the job is an apprentice cobbler shoeing a sleeping rhinoceros.
- **Humorous without People in pictures** has nobody in the room to tease, so `COMEDY_RULES` puts the joke on the situation or on whoever the character puts in it. The rest is what worked for the pictures with people: what would strike this character, of all beings, as ridiculous, painted literally the way its world would see it, in one moment. Tested the same day against the people's prompt sent without anyone in it: the topic's stock joke (a cheap ingredient in fine cooking) came back in 1 of 9 pictures instead of 5. Both tests together cost $1.18, with eight pictures painted.
  - **The character stays out of it** since 2026-12-20, the maintainer's rule, as with People on (above). At first the prompt said the joke could be "on you" and the cast "even you yourself". The characters took that up: 5 of 12 pictures in real games were of their own painter (Cthulhu in all 3 of its own), and 6 of 18 in the test.
  - Told to stay out, by name and by description, none of 27 painted itself (the same nine starters, three topics, $0.21). Their worlds still show: Cthulhu's cultists hold a ceremony on roller skates, Dracula's vampire hunters flail across a marble floor on theirs, and a Roman general wobbles on pink wheels for Cleopatra. Susan, an ordinary influencer, comes closest to herself: a hand with painted nails in two of her three.
  - Artistic keeps self-portraits out in its lens's words, unless the topic calls for one: 0 of 6 in real games.

### Humorous with People in pictures

This was Roast mode until 2026-12-18. Its prompt (`ROAST_RULES`) has changed in one thing since: it no longer invites a character into a picture the game didn't pick it for (above).

- **What it paints.** Pictures that make the room laugh at someone: the people in them, itself too when the game picked it, or the situation. Each character sees the joke through its own world and paints it that way, so the picture shows whose it is: Napoleon turns mushroom picking into a surrender, Cthulhu answers a noisy drill from the abyss.
- **Limits.** The jokes are adult (vanity, jealousy, laziness, a drink too many, a wink of innuendo), never childish, sexual or about bodies, looks, health, race or religion. Each character hits as hard as it would: a villain gloats, a kind soul teases gently and laughs at itself most.
- **The request.** `ROAST_RULES` takes the place of the call for imagination, the variety list and `SCENE_LENSES`, whose "no portrait of themselves" rule would forbid laughing at yourself. Under the people's names, the request says who they are (`WHO_THEY_ARE_HEADING`: their People description, or an AI player's one-sentence summary). The explanation owns the joke (`ROAST_TALK`).
- Modeled on what won votes in seven real games (November and December 2026, about 190 pictures by people): a person's known habit exaggerated, couples and parents teasing each other, role swaps, an embarrassing moment, often a caption or sign with the punchline, and laughing at yourself.
- **Tested on Gemini on 2026-12-13, in two rounds**, with made-up families as People. The two rounds cost about $6.20.
  - **Round one, four drafts.** Six characters (Dracula, Napoleon, Albert Einstein, Cheshire Cat, Воланд, Баронесса Ксения) on six topics from those games. Default painted the people in pleasant, pretty scenes.
    - The first draft made every picture a jab at someone, but with 2 to 4 signs a picture and several gags at once.
    - It kept returning to the topic's stock joke: "store-bought, passed off as homemade" in 5 of 6 Secret ingredient pictures.
    - It let looks jokes slip in (a baldness helmet among swapped gifts), and kind Einstein joked about poisoning.
    - Starting from the people, one joke, at most one short text and looks named fixed most of that. "Not even through a gift, a product or a sign" stopped the rest.
  - **Then it was played in a real game**, with Napoleon, Cleopatra and Cthulhu, and the pictures were neither theirs nor funny.
    - Cthulhu painted Napoleon showing off a bronze statue of himself.
    - All three pictures told the same story, straight from one person's People description.
    - The jokes needed a backstory to get.
    - Without its own world, a character showed only in its explanation.
  - **Round two, three more drafts against round one's**, with that trio plus Dracula, Susan and Salvador Dali on six topics. A blind judge saw only each scene and named its painter:
    - 14 of 36 with round one's request, and 5 of 24 when the painter wasn't in its own picture;
    - 28 of 36 with today's request, and 17 of 24 when it wasn't;
    - without People, 7 of 12 against 11 of 12.
  - **The text judge ranked round one's simple gags funnier.** Nine painted pictures (Nano Banana 3) said otherwise: today's read at a glance and were plainly the characters'. Alex, in a marshal's uniform, signs a surrender to the fly agarics; a tentacle reaches through a drill hole with "QUIET HOURS: 10PM TO ETERNITY"; a neighbor's drill bit pierces Dracula's sarcophagus. As with scenes before, judge Roast changes by the pictures, not by a text judge's laughs.
  - **What made the difference.**
    - Asking what would strike the character, "of all beings", as ridiculous, painted the way its world would see it ("a pirate paints a mutiny"), gave the cleanest pictures.
    - "Drag them into your world" alone piled things up: the emperor on his horse, grenadiers and a battle map around the joke.
    - Воланд's world showed least of the eight characters tried.
- **A habit in someone's People description becomes the joke.** With "burns everything on his barbecue grill" or "sings karaoke at every party" in the descriptions, 41 of 43 pictures of those people joked about it. Asking to use it "now and then" made it 43 of 43. So a host who writes several habits gets personal and varied jokes, and one habit gets the same joke all game. The description also goes to the image model with the photo, as always.
- **Without People, this prompt fell back on the topic's stock joke.** For Secret ingredient, round one's request painted a chef caught with something cheap 5 times in 6, and today's still did 2 or 3 times in 6. Pictures without people have a prompt of their own since (above).

### Descriptions

- The request asks for up to 160 words and keeps up to `MAX_AI_PROMPT_LENGTH` characters. Until 2026-12-07 descriptions were cut at 800 characters, and 43% of those written since 2026-11-30 lost their last sentence, for the image model too.
- **In the game's language.** The request names the language twice: in its language rule, and where it asks for the answer ("The image-generation prompt in Spanish"). With the rule alone, Gemini wrote 16 of 28 descriptions in English, as if an image prompt had to be English; players saw them under the pictures. That count comes from a test on 2026-12-10 (seven characters in five languages, four each). Even French and Chinese characters slipped (Monet 3 of 4). With the language in the answer's format it was 0 of 28; a line just before it got 1 of 28. The explanation was always in the right language. Without a language, the request is the original's.
- A scene that isn't valid, or whose picture fails, is written again once with the same people (`SCENE_ATTEMPTS`), listing the earlier attempt so the new one differs. Then the game paints a simple scene of the people and the topic (`fallback_scene`), and skips the player if that fails too.

## Votes

- **A judge names its pick twice.** The ballot lists each picture's `submission_id` and a name counted from 1 (`image_file=image_1`), and each picture comes right after its name (`ImageInput.label`). Left to count the pictures, with names counted from 0, Gemini's words were now and then about one picture and its id another's: about 1 vote in 50 in whole test games on 2026-12-02. Replayed on the six ballots where it happened, the old request counted the wrong picture in 10 of 36 tries and the new one in none.
- When the two names disagree, or neither is on the ballot, the judge is asked once more (`JUDGE_ATTEMPTS`). Still disagreeing, the name's picture counts. A judge that never names a picture on its ballot votes at random with a generic comment, so its words never go with a picture they aren't about.
- **Feedback is short**, a chat message rather than a review: a word cap and one of three shapes (what won it over; the pick and a word on the others; a one-line verdict: `VOTE_SHAPES`, `OBSERVER_SHAPES`). The judging itself and its reasoning are unchanged.
- **Votes wait for the results.** Posting AI votes during voting would hint at authorship, since nobody votes for their own picture. For the same reason the AI players' chat context hides the round's pictures and votes until its results. The votes then show one after another once the winner's reveal has played (`reveal_at`), the commentator's pick last.
- Memory never reaches topics, scenes, votes or commentary, so a judge can't guess whose picture is whose from what it remembers about someone.
