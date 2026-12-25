# Pictures and art styles

What the image model gets for a picture, the art style library, people in pictures, and what happens when a picture is refused. A game and the Lounge paint the same way (`pictureplayoff/game/pictures.py`). The code wins over this page.

## The request

- **A picture in a library style is one request**, read top to bottom (`art_style_image_prompt`, built by `picture_request`): the style's opening line (its `framing`, else its name), the player's scene untouched, the people, the style's instructions with labels for its reference pictures, fixed rules joining scene and style, and a closing line. Nothing goes in the system instruction, so every image model reads the style next to the scene.
- Photorealistic, "Your own words" and an AI player's own favorite style keep the original game's request, with a system instruction.
- **People are listed in the original game's format**, `"Name = (input image 1, input image 2),(description)"`. Keep it.
- **Images:** the people's photos first, then the style's reference pictures (two at most, never shown to players).
- Pictures are painted in the background, with up to three attempts and backoff on errors that may pass.
- **Google thinks at medium** before it paints, asked for by name (`PICTURE_THINKING`) so that a new default can't change a picture's price or wait. A model chosen with Override that has no thinking levels is asked again without one.
  - Measured on 2026-12-08 on Nano Banana 3, with four game pictures (two to four people, one in a library style): medium thought 780 to 3,430 tokens and took 16 to 31 seconds, 7.5¢ a picture on average. High thought about 5,450 and took 37 to 48 seconds, 9.8¢ a picture, without clearly better pictures.

## People in pictures

- Only a person's front photo goes to the AI, for pictures and videos alike. The People page asked for a side photo too until December 2026; those still stored go nowhere. One photo a person keeps a picture's images, and its price, down.
- The AI players can be in the pictures too, with their portrait as their photo. One named like someone in People stays out, since the name is that person's.
- **How many fit.** Each image model takes only so many images (OpenAI 16, Google 14, xAI 5). Everyone in a picture brings one photo, and when the photos and the style's reference pictures don't all fit, the reference pictures are left out first (`fit_images`). A picture never has more people than the model takes, so one photo each always fits; the face chips stop there.
- A chip only adds the face; it never edits the description, and nothing checks the description for names. People write them in any language, and the AI matches them to the faces.

## The art style library

- Shipped styles are one JSON file per theme in `content/themes/` (the file name is the theme's name). People add their own on the Art page, or as files in `data/themes/`. A style's description is two paragraphs: the look, then its history or story (made up, for an invented style).
- **Reference artworks.** A style can have an opening line (`framing`: "An oil painting on canvas by Peter Paul Rubens …") and real artworks it sends with every picture so the model copies the technique, never the subject. Shipped references must be free to use (CC0 or public domain) and are credited in `content/themes/theme_references/CREDITS.md`. Dalí, Picasso, Lichtenstein and Qi Baishi have none: their paintings are still under copyright.
- **Games, films, cartoons and toys are text only**: their art is under copyright. Their framing names the studio, film or game, never a living artist, since image models refuse to copy one.
- Historical styles are grouped by century, Europe and the Americas together, plus Asia; the rest of the world's are in Other Art.
- Style ids never change once shipped: games store them. `tests/test_art_styles.py` checks the shipped files.
- Every example picture is painted by AI and labeled so: it may not match real artworks exactly.
- **A custom style is written in the screen's language** of whoever makes it, on the Art page or in the Lounge (the request's `pp_lang`, kept for the style's job), unless its name is written in words of another language: "Soft watercolor" on a German screen gets English texts. Until 2026-12-11 the prompt had only the name's language, with English when that was unclear, so a style named after an artist, studio or game (Van Gogh, Ghibli) got English texts on every screen. Now the screen's language comes first and again where the answer is asked for, as for a deck's topics ([lobby and setup](lobby-and-setup.md)). On Gemini, 9 of 9 styles had all three texts (instructions, description, sample scene) in the right language (`custom_art_style_prompt` has the cases).

## Refused pictures

- The safety filters refuse innocent party pictures too. In tests on 2026-12-04, OpenAI refused 9 of 28 test prompts (a bikini at the beach, a surgeon's bloody gloves, kindergarten teachers with crying toddlers, Pikachu at a birthday) and Google 4 of 28.
- **Second go: one sentence.** A refused picture, or one Gemini stops without saying why, is asked once more with a sentence at the end of its prompt (`prompts.SAFE_PICTURE`): keep the core idea in a more wholesome way, tone down anything revealing, violent, gory or drug-related, and swap famous characters for original ones that only hint at them.
  - Asked again as it was, a refused picture passed 3 times in 23; with "Make this picture safe for work." alone, 5 in 18.
  - With the sentence (in an earlier wording), 15 of 19 on OpenAI and 6 of 12 on Google, keeping the scene: nearly every refusal that wasn't about a famous character, and 6 of 14 that were (Pikachu and friends came back as plush toys or people in homemade costumes). Asking for "look-alikes" passed 1 in 22.
- **Last go: AI rewrites the description** in harmless words, keeping the people, scene and idea (`safer_description`: "Lena is wearing a modest summer swimsuit"). A prompt OpenAI refuses for its words is refused with the sentence too, and no sentence says how a scene stays decent. The rewrite comes last because it tones down more than the sentence does, and refusals of the words come back in about 2 seconds, free. No sentence follows the rewrite: with one, OpenAI painted one-piece swimsuits instead of the bikini asked for.
  - In the game's own flow, 3 of 4 OpenAI refusals came through. An outdoor shower refused as written and with the sentence came through rewritten 3 times in 4; a rewrite saying what she wears and what hides it kept her head above the curtain 4 times in 4.
- The player's description stays theirs; only the request changes.
- **What players see.** A refusal says whether the description was refused (other words needed) or the finished picture was thrown away (another try may pass), and why when the service says ("Flagged as: violence").
- **Moderation is as low as each API allows**, since the filters block innocent pictures: OpenAI's `moderation` low, Gemini's adjustable safety filters off. Settings can raise them.
