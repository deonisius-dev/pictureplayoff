"""Prompt builders for AI-controlled PicturePlayoff behavior.

These prompts are carried over word for word from the original PicturePlayoff, except
``custom_art_style_prompt`` (custom art styles are new in this version), ``art_style_image_prompt``
(the whole request for a picture in a library style, new in this version) and
``ai_round_recap_user_prompt`` (the AI players' talk about the last round once the next one's topic is
picked, new in this version). The shared chat prompt invites occasional references to the character's
background. ``ai_final_user_prompt`` also asks each AI player to answer the reactions already in the
chat, so the crowning turns into a conversation like the recap. With people references on, the game picks who is in
an AI player's picture (one to three of the people, at random: ``game.room.draw_cast``) and ``ai_image_prompt`` gives
the character their names to write its scene around, where the original let it choose any of them, or none. A character
the game didn't pick for its own picture is told to stay out of it (``NOT_PICKED``). The
``ai_lounge_*`` prompts are new too: the Lounge, where people hang out with AI characters outside the games (a
get-together, not a game), modeled on the game's chat prompts. The characters there know they come from
PicturePlayoff, and a character that remembers earlier games gets its memory after its bio, with the same rule to
bring it up now and then (and the greeting may mention an earlier game). There they can also paint a picture the host asks for (``ai_lounge_scene_prompt`` writes it, in an art style
created there when it's asked for by name), have music made for the newest picture, react to new pictures (attached)
and to new art styles created there (``ai_lounge_style_user_prompt``: the style's description, with its example
picture attached), and write a diary of the get-together once it's over.
``topic_deck_prompt`` is new as well: AI writes the topics for a new topic deck from what someone asks for, short
and general ("Culinary experiment", not "Culinary experiment with condensed milk"), so each player adds their own
details and the pictures of a round don't all come out alike. ``ai_topic_prompt`` asks AI players for short topics
with a hook that leaves a question for every player to answer, where the original asked for "high-level" ones (its
docstring says why). ``ai_image_prompt`` now says how the game framed the AI player's picture for the round, one shot
size each (``scene_frame_rule``, ``SCENE_FRAMES``: the comment there says how it was tested and what was tried first):
with the original request, the AI players all painted the topic's most typical picture. It also says how the
character's own world shows in the picture, one of two ways drawn for each picture (``SCENE_LENSES``: its era, or
touches of its world in the topic's), in place of the original's two sentences that kept it out of its own era and
home world: with those, Napoleon painted spaceships for "Traffic jam". And it names the language once more where it
asks for the answer ("The image-generation prompt in Spanish"): with the original's rule alone, 16 of 28 descriptions
came back in English. How a game's AI players paint is new too (the lobby's AI players, How they paint), one of two ways
for all of them. Humorous: ``ROAST_RULES`` asks for a picture that makes the room laugh at the people in it, in place of
the original's call for imagination, its variety list and the character's own world, with who the people are listed
under their names; without People in the pictures, ``COMEDY_RULES`` asks for a funny picture of the topic, without the
character in it. Artistic: the original's request, with ``SCENE_ARTISTIC`` asking it to lean towards art (the comments
there say how each was tested).
Tweak them here: every AI provider (OpenAI, Google, demo) receives the same text, except ``openai_voice_addon``,
which only the OpenAI provider adds to its character text (see that section for why).

The prompts for bios and the explanation of a picture also say how many words to write, next to the original counts
of sentences or paragraphs: OpenAI's models write as little as a prompt allows, so with sentence counts alone their
characters wrote about half as much as Gemini's did. The word ranges follow what Gemini wrote with the original prompts.

Chat lines, and the feedback of votes and commentary posted in the chat, are mostly short now, the way people write in
a group chat (the original asked for 2 to 4 sentences each, and every AI player answered every message). The chat's
director (``ai.chatter``) decides who speaks, and each line's request ends with a brief (``chat_brief``): what the line
is for, whom it's for and what they said, and at most how many words it has, drawn for each line so lengths vary like
people's: mostly a quick line or a sentence or two, now and then one that takes the floor (``length_rule`` words the
long ones so). The aims are about whom to answer or talk to, never about a tone: how a character answers stays its
own. The system prompts' chat rules say to write like a message in a lively group chat, mostly quick, and give no
length, so they stay the same for every line a character says (a provider can cache them). A vote keeps its judging as it was: only its feedback
paragraph takes a length and one of three shapes (``VOTE_SHAPES``). A vote (or a commentator's pick) also names its
picture twice, by its ``image_file`` as well as its ``submission_id`` (the original asked for the id alone), so the
game can tell when the two disagree (``agents.judge``). ``ai_chime_in_user_prompt`` is new too: an AI
player chimes in at a moment of the game (the round's topic, while people write their pictures, the round's results),
never hinting at its own picture.

The in-game prompts take an optional ``language``: the language the host picked for AI
players in the lobby. Left empty, each prompt keeps the original rule (write in the language
of the character's name).

AI voices are new as well. ``ai_voice_prompt`` keeps the original's example, accent warning and age rule, but
asks for ElevenLabs' recommended order (native language, gender and age first, then the rest) and an explicit age,
and it returns JSON: with the voice prompt come the character's native language and accents, in English, for the
audio tags. With AI voices on, the lines read aloud (chat lines, votes and commentary) also get ``audio_tag_rules``:
the character's accent tag, and one to three tags for emotions, sounds of its voice and ways of speaking, a laugh only
after what it reacts to (the characters had fallen into opening nearly every line with one). Players read those lines
without the tags (``ai.audio_tags``).

AI characters remember earlier games (``memory.py``), which is new too. When a game is over, each AI player writes
a diary of it with ``ai_diary_prompt``. In later games, ``ai_chat_system_prompt`` adds what it remembers (its
record and its diary) right after its bio, with one more chat rule asking it to bring that up only now and then,
and the greeting may mention an earlier game with someone in the room. Without any memory (a character's first
game, or one just reset), every prompt is exactly as before.

``ai_character_edit_prompt`` is new as well: someone asks AI to change a character they made ("much more menacing
and evil"), and it rewrites the profile ``ai_background_prompt`` wrote, keeping its sections, lengths and language.
``ai_character_summary_prompt`` is new too: once a character's profile is written (or changed), AI sums the character
up in one sentence from it, in its language, for the lists of characters (the AI characters page, Add AI player, the
Lounge's invite list). The profile prompt itself stays as it was.

``music_prompt`` is new too: with music on (the lobby's Music), AI looks at each picture (attached) and its description
and plans its soundtrack for Eleven Music (ElevenLabs), scored like a film scene: from the picture's world and
atmosphere (magical, everyday, a winter night, a far-away place), not its joke, with no cartoon clichés and nothing
generic. It's music without words: instrumental, but for soft wordless voices ("ooh", "aah" or a hum) in at most one
part. The mood, the genre, era, tempo, key, instruments and recording are short English styles (the music model reads
styles in English only), spread over four parts that each change something you can hear: the first lasts about 7
seconds, so the music changes early, and the last plays on to the very end, closing on a final chord (no fade-out or
silence before it's over). Each part is named by its role (Intro, Theme, Breakdown…), as in Eleven Music's own
examples, and says what plays in it, "just" for a sparse one: otherwise the music model plays every instrument all
the time and the piece loops. Its key sits on one of three home notes drawn at random (``MUSIC_NOTES``): left to
choose, AI put nearly every piece in D minor. Only the title is in the game's language. It never learns who made the
picture.

``video_prompt`` is new as well: with winner videos on, AI plans each round's winner video before the video model makes
it. The original game sent the winning picture as the first frame with its description (``video_fallback_prompt``,
still used when the plan fails), and the clips stayed where the picture was: people moved a little, then laughed. AI
now looks at the picture and the photos of the people in it, finds what its maker wanted everyone to see, decides
where the picture sits in a short story (the clip builds up to it, opens on it, or retells its moment) and writes
the video prompt in three timed beats, in English, with no dialogue and no text on screen. ``winner_video_prompt``
puts that between a fixed list of the images (which photos show whom) and fixed rules (the picture's art style,
everyone's likeness, continuity).

``SAFE_PICTURE`` is new too: the safety filters refuse innocent party pictures (a bikini at the beach, a zombie at the
office party, Pikachu at a birthday), so a refused picture gets one more go with this one sentence at the end of its
prompt, and a refused winner video with ``SAFE_VIDEO`` (the same sentence, and one that says nobody in it is the famous
person they may look like) at the end of AI's plan and of the video
model's prompt. It was picked from seven wordings tried on refused pictures (2026-12-04): asked again as it was, a
refused picture passed 3 times in 23, with "Make this picture safe for work." 5 in 18, and with this sentence 21 in 31
(OpenAI 15 of 19, Google 6 of 12): nearly every refusal that wasn't about a famous character, and 6 of 14 that were,
since it replaces them "with original characters of your own" ("look-alikes" got 1 of 22). Those numbers are for an
earlier wording ("This picture is for a family-friendly party game. Keep the joke… fine for all ages"); this one asks
to keep the core idea of the prompt, since a picture isn't always a joke. A prompt refused with the sentence too, for
its words ("a bikini" next to a person's photo, on OpenAI) or the picture painted from them (an outdoor shower behind a
curtain), gets a last go from ``safe_rewrite_prompt``: AI says the same scene in harmless words, plainly decent, sent on
its own (with the sentence after it, OpenAI toned the swimsuit down further).
"""

import json
import random
from collections.abc import Sequence
from typing import NamedTuple


def ai_background_prompt(seed_description: str, character_role: str = "contestant", language: str = "") -> str:
    """``language``: the one the character speaks, which the game sets from the alphabet of its name when it's made
    (``alphabets.language_of_name``). Empty: the original rule, the language the name is written in."""
    role_label = "observer" if character_role == "observer" else "contestant"
    art_style_owner = "contestant's" if role_label == "contestant" else "character's"
    language_rule = (
        f"Write all natural-language JSON string values in {language}."
        if language
        else f"Write all natural-language JSON string values in the same language used for the AI {role_label} name above. For example, if the name is written in Russian, write in Russian. If the language is unclear, use English."
    )
    return f"""
Create a PicturePlayoff AI {role_label} profile for this AI {role_label} name:
{seed_description}

{language_rule} Keep JSON property names exactly as requested in English.

Return background in third person for the following sections (have a paragraph of about 45 to 60 words for each section with section titles:
Most Known For
Creativity and Artistic Preferences
Emotional Intelligence
Communication Style
Social Traits
Intellectual Traits
Personal Interests and Hobbies
Moral and Ethical Orientation
Written Expression and Linguistic Style
Sense of Humor

Do not mention game mechanics.

Also return a separate portrait value that describes what the character should look like in a square portrait so they are as recognizable as possible (including some additional details things/characters they might be wearing, having next to them, etc. that make them more recognizable as that particular character). If the contestant name refers to a known fictional character, celebrity, historical figure, or public persona, describe their most recognizable widely known appearance and the most recognizable background associated with them. If the contestant is original or ambiguous, infer a distinctive appearance from the name and profile. Include visible face, hair, clothing, silhouette, expression, and a simple recognizable background. Do not include art style, medium, rendering technique, text, captions, logos, or watermark instructions.

Also return a separate art_style visual style value that describes the aesthetic style this {role_label} would prefer when looking at generated images. It must describe both the artistic style and the visible presentation medium or surface the image should appear as. Cover preferred medium such as painting, photography, sculpture, collage, illustration, computer graphics, textile, ceramic, printmaking, stained glass, or any other fitting form based on this character preference; color palette; mark making or surface treatment such as brush strokes, texture, lighting, grain, gloss, patina, fabric weave, paper tooth, or material finish; composition; art direction; and other visual style details that should shape generated art.
The art_style must make the chosen medium visually explicit in the generated result. If the style is painting, describe it as an image of a painting on an appropriate surface such as canvas, wood panel, paper, fresco, or parchment, with fitting edge treatment, border, frame edge, surface texture, and lighting visible only as part of the artwork itself. If the style is photography, describe it as a photograph with appropriate camera-like lighting, exposure, depth of field, film grain or digital clarity, and print or photographic presentation if relevant. If the style is digital art or computer graphics, describe it as a clean digital image without physical borders unless the character would specifically prefer a screen, interface, or digital frame. If the style is sculpture or statue, describe the generated image as showing the artwork as a physical sculptural object or statue made from an appropriate material, with lighting and surface finish suited to that material. If the style is collage, textile, ceramic, glass, print, or another medium, describe the visible support, material, edges, texture, and lighting that make that medium recognizable.
Keep art_style about how the image should be rendered and presented as a medium, not what scene, characters, or subject matter to depict. Do not include instructions to show anything outside the artwork/object itself, such as gallery walls, easels, rooms, tables, hands, captions, logos, watermarks, or surrounding display environments, unless that support is inseparable from the medium.

RETURN JSON ONLY:
{{"background":"The full {role_label} background profile.","portrait":"The visual portrait description.","art_style":"The {art_style_owner} preferred visual art style."}}
"""


CHARACTER_PROFILE_HEADING = "Current profile:"
CHARACTER_CHANGE_HEADING = "The change they want:"


def ai_character_edit_prompt(
    seed_description: str,
    description: str,
    background: str,
    portrait: str,
    art_style: str,
    change: str,
    character_role: str = "contestant",
) -> str:
    """Rewrite a character's profile (as ``ai_background_prompt`` wrote it) with a change its maker asks for."""
    role_label = "observer" if character_role == "observer" else "contestant"
    current = json.dumps(
        {"description": description, "background": background, "portrait": portrait, "art_style": art_style},
        ensure_ascii=False,
        indent=2,
    )
    return f"""
Here is the profile of a PicturePlayoff AI {role_label}, {seed_description}.
{CHARACTER_PROFILE_HEADING}
{current}

The person who made this AI {role_label} wants to change it.
{CHARACTER_CHANGE_HEADING}
///
{change}
///

Rewrite the profile with that change. Make the change show wherever it fits: in how they think, talk and joke, what they like, how they treat others, and how they look when the change is about that. Keep everything the change doesn't touch: who the character is and what they're best known for, the same sections in the same order, the same length (a paragraph of about 45 to 60 words for each section) and the same language. Write the background in third person. Do not mention game mechanics.

- description: the short description of the character, changed only as much as the change needs and about as long as it is now. If it's empty, keep it empty.
- background: the full {role_label} background profile, with the same sections as now.
- portrait: what the character should look like in a square portrait, as recognizable as possible. Change it only where the change affects how they look (their expression, clothes, what they have with them, the background). Do not include art style, medium, rendering technique, text, captions, logos, or watermark instructions.
- art_style: the visual art style this {role_label} would prefer, described as fully as now (medium, presentation, palette, surface, composition). Change it only if the change affects their taste.

Write all natural-language JSON string values in the same language as the profile above. Keep JSON property names exactly as requested in English.

RETURN JSON ONLY:
{{"description":"The short description.","background":"The full {role_label} background profile.","portrait":"The visual portrait description.","art_style":"The preferred visual art style."}}
"""


CHARACTER_SUMMARY_WORDS = 16  # the most words a character's one-sentence summary has


def ai_character_summary_prompt(seed_description: str, background: str) -> str:
    """One sentence that says who an AI character is, from the profile ``ai_background_prompt`` wrote: it shows under
    the character's name wherever characters are listed, so people can tell them apart at a glance."""
    return f"""
Here is the profile of a PicturePlayoff AI character, {seed_description}:
///
{background}
///

Sum this character up in one sentence for someone looking through a list of characters, so they know at a glance who this is: what they are best known for and what they are like. Use at most {CHARACTER_SUMMARY_WORDS} words. Don't start with their name (it is shown right above the sentence), and don't mention the game.

Write the sentence in the same language as the profile above. Keep the JSON property name exactly as requested in English.

RETURN JSON ONLY:
{{"summary":"The one sentence."}}
"""


# What the maker of a character wants in its portrait, in their own words (the AI characters page's Portrait, under
# Edit): the image model gets them after the portrait description, and they win where the two differ. Without them the
# prompt is the original's, word for word.
PORTRAIT_NOTES_HEADING = (
    "What the person who made this character wants in the portrait (follow it wherever it differs from the portrait "
    "description):"
)


def ai_character_portrait_prompt(
    seed_description: str, portrait: str, character_role: str = "contestant", notes: str = ""
) -> str:
    role_label = "observer" if character_role == "observer" else "contestant"
    wishes = (notes or "").strip()
    wishes_section = f"\n{PORTRAIT_NOTES_HEADING}\n{wishes}\n" if wishes else ""
    return f"""
Create a square portrait image for this PicturePlayoff AI {role_label} name:
{seed_description}

Portrait description:
{portrait}
{wishes_section}
Make the portrait based on the contestant name and portrait description. Depict the character in the most recognizable form requested by the portrait description.

Requirements:
- 1:1 square portrait, head and shoulders or upper torso.
- Clear, readable face and silhouette at small avatar size.
- Centered subject, recognizable simple background, no text, no captions, no logos, no watermark.
- PG-13, expressive but not exaggerated, visually consistent with the character's personality.
"""


# What the maker of a character wants its voice to sound like, in their own words (the AI characters page's Voice,
# under Edit). AI writes the voice's description with them, and the details the audio tags use follow them too.
# Without them the prompt is as before.
VOICE_NOTES_HEADING = (
    "The person who made this character wants their voice like this. Follow it wherever it differs from what the "
    "background suggests, say it plainly in the voice prompt, and let it change the details above too when it's about "
    "their gender, age, language or accent:"
)


def ai_voice_prompt(full_name: str, background: str, portrait: str = "", notes: str = "") -> str:
    portrait_section = f"\nHow they look in their portrait:\n{portrait}\n" if (portrait or "").strip() else ""
    wishes = (notes or "").strip()
    notes_section = f"\n{VOICE_NOTES_HEADING}\n///\n{wishes}\n///\n" if wishes else ""
    return f"""
I need you to generate a voice prompt for a given character with a biography to give you more details about them (write it in the same language in which name and background is written):
Here is an example of what type of voice prompt is expected, a sample for a completely different character, so use that as an example (write it in the same language in which biography is written):
Native English. Male, middle-aged, in his 40s. Perfect audio quality. Persona: a massive evil ogre. Emotion: menacing, absurdly silly, excitable. A deep, booming voice with a thick, gravelly tone and a resonant, theatrical quality that's both menacing and absurdly silly. Speaking at a quick, excited pace with erratic bursts of maniacal energy.

Additional instructions:
Open the voice prompt the way the example does: the language the character speaks natively (and its regional variety, if they have one), then their gender and age, the audio quality, a persona of a few words and two or three emotions. Then describe the voice itself: its timbre, pitch, pacing and delivery.
Get the age right, because it decides how old the voice sounds: use the age the character has in their best-known appearance (the one their portrait shows), as an age range in plain words, such as "Young adult, in her 20s", "Middle-aged, in his 50s" or "Elderly, in her 80s". Describe what that age does to their voice as well: an old character's voice can be thin, creaky, raspy, frail, trembling or slower.
If the character has an accent, name it with the word "thick", for example "Speaks with a thick Scottish accent" or "Speaks English with a thick German accent".
Be careful when using the word “accent” — if you mean intonation or emphasis patterns rather than a regional dialect, use those terms instead. Using “accent” when you mean intonation can trigger unwanted dialect shifts.
NEVER create a voice of a kid/child and never give age bellow 18, if the character is a kid then you should say 'young adult with child-like enthusiasm'.

Also return these details about the character's voice, written in English whatever language the voice prompt is in. Their lines are read aloud with audio tags, and these details choose the accent tag:
- gender and age: as in the voice prompt, for example "female" and "elderly, in her 80s".
- language: the language the character speaks natively, for example "German". For a fictional character, the language of the story they're best known from.
- accent: a regional accent the character has even in their own language, written as "thick Scottish accent", "Southern American accent" or "Cockney accent". Leave it empty if they speak their language the way most native speakers do.
- foreign_accent: the accent the character has when they speak any other language, written as "strong German accent" or "strong Scottish accent".

Name and background of the character:
///
{full_name}
{background}
///
{portrait_section}{notes_section}
RETURN JSON ONLY:
{{"gender":"The character's gender.","age":"Their age, as in the voice prompt.","language":"Their native language.","accent":"A regional accent in their own language, or empty.","foreign_accent":"Their accent in other languages.","voice_prompt":"The voice prompt."}}
"""


# Topics that show the shape of an AI player's topic (ai_topic_prompt): a hook that leaves a question for every
# player to answer, in shapes as different as these. They're only examples: AI doesn't copy them.
AI_TOPIC_EXAMPLES = (
    "Something magical happened",
    "The uninvited guest",
    "A very suspicious gift",
    "The strangest job in town",
    "What the cat dragged in",
    "The night everything went wrong",
)


def ai_topic_prompt(seed_description: str, background: str, previous_topics: str, language: str = "") -> str:
    """The topic an AI player picks for the next round, in its own spirit: 2 to 5 words with a hook that leaves a
    question for every player to answer ("The uninvited guest"), never its answer ("A monster with perfect manners")
    or an abstract idea.

    The original asked for a "high-level" topic of 3 to 9 words, and AI players wrote abstract theses of their own
    taste, such as "Triumph of strict form over chaos": that already is a picture, so the AI players all painted the
    same one (in saved games, their pictures shared one idea in 83% of the rounds an AI player picked, against 63% of
    the others). Plain topics shaped like the decks' ("Photo booth") kept the pictures apart but were dull, and a
    topic holding its own joke had every AI player paint that joke. In a blind test on Gemini, two AI players'
    pictures shared a take the topic didn't ask for with 5 of 18 topics from this prompt (plain ones: 0 of 12, ones
    with their own joke: 9 of 18), and its topics were rated more fun than the plain ones (3.8 of 5, against 3.0)."""
    examples = "; ".join(AI_TOPIC_EXAMPLES)
    language_rule = (
        f"Write your output in {language}."
        if language
        else "Write your output in the same language used for the AI contestant name above. For example, if the name is written in Russian, write in Russian. If the language is unclear, use English."
    )
    return f"""
You are the PicturePlayoff AI contestant with this name:
{seed_description}

Character background:
{background}

Previous topics:
{previous_topics}

{language_rule}

Generate one image contest topic for the next round, the kind this character would suggest: their tastes, humor and imagination show in what they pick.
Make it a short title of 2 to 5 words that leaves a question for every player to answer in their own way: something curious, strange or surprising whose secret the topic doesn't tell, in the spirit of these examples (only their shape: don't reuse them): {examples}.
Don't give the answer away: name what is strange, not what makes it strange ("An impossible pet", not "A pet made of clouds"; "The uninvited guest", not "A dragon at the dinner party"). A topic that already holds the joke, such as "A monster with perfect manners" or "A pet inherits everything", gives every player the same picture.
Don't name an abstract concept, a quality, a mood, a principle or a contrast between two things (such as "Order against chaos" or "The fragility of greatness"): that is already a picture, and every player would paint the same symbol.
The character is playing PicturePlayoff, NOT choosing a topic only about their own origin, job, franchise, historical era, home world, canon events, signature props, uniforms, or familiar locations.
Use the character background as a lens for what they find interesting, but choose a topic with broad creative range that could inspire many different image ideas. Be creative and definitely avoid being close to previous topics, think of something new!
Keep it broad enough that other contestants can interpret it freely.
Return only the topic, 2 to 5 words, no quotes, no punctuation at the end.
"""


AI_CAST_HEADING = "Exact people reference names in your picture:"
# With People in the pictures, an AI player is in its own picture only when the game picked it for it, like anyone else
# (the maintainer's rule, 2026-12-18). The image model gets the photos and portraits of the people picked and nobody
# else's, so a character that puts itself in comes out as somebody else. Humorous used to allow it and sent the painter's
# portrait when its scene named it, but in a real game that day two scenes slipped past: one had the name in another
# form ("Бабой-Ягой"), one only a description ("a tall mustached leader"). Tested on Gemini the same day, twelve
# characters with made-up people: the old rules put 4 of 12 in their own pictures, three of them by description alone;
# with this, none in 24 Humorous pictures or 12 Artistic ones.
NOT_PICKED = (
    "You aren't one of them, so you're not in this picture: don't put yourself in it, not by name and not by "
    "description either."
)
CAST_COUNTS = {1: "one person", 2: "two people", 3: "three people"}

# How an AI player's picture is framed this round, dealt by the game (``game.room.deal_frames``): one shot size each,
# so the AI players' pictures don't all look alike, while the idea stays the character's own. Left alone, one model
# writes every AI player's scene and paints the topic's most typical picture: in a real game all three AI players
# painted the same giant fir in the same snowy square, and the characters' bios only changed the ornaments. Tested on
# Gemini (2026-12-06):
# - On six topics (two from a real game that day), today's prompt painted the same picture in 5 of 18 pairs of AI
#   pictures (the tree topics: 4 of 6); with a dealt shot size, 0 of 18, the pictures further apart than with anything
#   else tried, the right character recognized in 18 of 18 and the same topic fit, though a blind judge found them a
#   little less fun (they're calmer pictures).
# - Story moves dealt to each AI player ("a rescue in progress", "someone is trying to steal it", with viewpoints such
#   as "from ground level, looking up") parted the pictures too, but in a real game they took them over: a cat's face
#   filling the frame and a mouse's view of a trunk for "New year tree", thieves dragging it off on a sled. Rewriting a
#   scene only when it came out the same as another AI player's still left three big centered trees, and a dealt mood
#   or a dealt time of day either left them alike or contradicted topics (a midnight "A day at the beach").
# - With People in the picture nothing is dealt: the people the game picked for each picture already set them apart
#   (1 of 12 pairs the same picture), and a shot from far away or from behind would hide their faces.
SCENE_FRAMES = (
    "close: the main subject fills most of the picture",
    "at middle distance: the main subject and whoever is with it, doing something",
    "wide: the main subject in its whole surroundings",
)


def scene_frame_rule(frame: str) -> str:
    """What an AI player's scene request says about how its picture is framed this round (one of ``SCENE_FRAMES``)."""
    return (
        f"How your picture is framed this round (the game picked it, so the players' pictures don't all look alike): {frame}.\n"
        "Keep your own idea for the picture: only frame it this way."
    )


# The original's two sentences on the character's own world: they keep it out of its own era and home world.
SCENE_LENS_ORIGINAL = (
    "The character is playing PicturePlayoff, not making a documentary about their own origin, job, franchise, "
    "historical era, or home world. Use their background to shape taste, humor, priorities, mood, composition, and "
    "what they would find interesting, but do not keep defaulting to just literal scenes from where they come from.\n"
    "Avoid overusing the character's familiar setting, uniforms, props, canon events, signature locations, or narrow "
    "backstory details unless the round topic strongly and naturally calls for them."
)
LENS_NOT_THE_SUBJECT = (
    "Their background is the lens, not the subject: don't paint their own famous moments, canon events, uniforms, "
    "signature props or a portrait of themselves unless the round topic strongly and naturally calls for them."
)
# How the character's own world shows in an AI player's picture, in place of the original's two sentences: one of
# these two, drawn at random for each picture (``game.room.draw_lens``). With the original's, a character from the past
# left its world for the model's own default one: Napoleon painted cargo spaceships for "Traffic jam" and chrome camera
# drones for "Influencer", and Cleopatra a glamorous modern woman in 6 of 8 pictures. Tested on Gemini (2026-12-07),
# with Napoleon, Cleopatra and Dracula playing two four-round games each, against the original's:
# - era: every picture a period piece (19 of 24 set before 1900, none in the future), and a blind judge named the right
#   character from the picture alone in 24 of 24 (16 with the original's), but topics that are modern by nature read
#   less clearly (topic fit 3.8 of 5, against 4.6): Dracula's Victorian mesmerist for "Influencer".
# - touches: the topic in its own world, with touches of theirs: the best topic fit (4.8) and the right character in
#   23 of 24, such as Napoleon's traffic jam around the Arc de Triomphe and his influencer adjusting a golden laurel
#   wreath; a little less fun than the original's wildest ideas, and Cleopatra read as herself in 4 of 8.
# Both are what was tested, word for word.
SCENE_LENSES = {
    "era": (
        "The character knows what the topic means, but imagines it the way someone from their own world and time "
        "would: let the places, era, people, clothes and things they know show in the picture itself, or show "
        "something they never knew the way they would picture or misunderstand it.\n" + LENS_NOT_THE_SUBJECT
    ),
    "touches": (
        "The character knows what the topic means, and the picture shows it the way the players would recognize it, "
        "in the world it belongs to (a modern topic stays modern). Their own world shows through in it: a detail, "
        "custom, building, piece of clothing or way of seeing things from their own time and place, the way they "
        "would picture it.\n" + LENS_NOT_THE_SUBJECT
    ),
}


# The original's call for imagination. Humorous pictures replace it (with the character's own world, ``SCENE_LENSES``).
SCENE_INSPIRATION = (
    "REMEMBER: THE TOPIC IS AN INSPIRATION FOR THE PICTURE THAT CHARACTER WOULD IMAGINE. BE CREATIVE/IMAGINATIVE/FUNNY/"
    "DRAMATIC LIKE YOUR CHARACTER WOULD IN THIS GAME BUT DO KEEP TOPIC IN MIND!"
)
SCENE_VARIETY = (
    "Aim for high variety across possible images: the character can imagine surreal scenes, everyday scenes, fantasy, "
    "sci-fi, comedy, drama, nature, fashion, architecture, food, sports, abstract visual ideas, or any other fitting "
    "concept while still thinking like themselves."
)
SCENE_TALK = "Write it as if the character is continuing the discussion with the other game players."

# Humorous, one of the lobby's two ways for AI players to paint and the default (``RoomOptions.ai_pictures``), with
# People in the pictures (it was called Roast mode until 2026-12-18): pictures that make the room laugh at
# someone, the way people in real games tease each other, seen through the character's own world, in
# place of the original's call for imagination, its variety list and the character's own world as ``SCENE_LENSES``
# puts it (its "portrait of themselves" rule would forbid laughing at yourself). The cast's People descriptions (an AI
# player's summary) go under its names (``WHO_THEY_ARE_HEADING``), so a joke can use how they're related, and the
# explanation owns the joke. Tested on Gemini on 2026-12-13, with made-up families as People, in two rounds:
# - Round one, four drafts, six characters (a villain, a snob, a kind soul and a trickster among them) on six topics
#   from real games. The original request painted the people in pleasant, pretty scenes. The first draft
#   made every picture a jab at them, but with 2 to 4 signs a picture, several gags at once and the topic's stock joke
#   ("store-bought, passed off as homemade" in 5 of 6 Secret ingredient pictures). Starting from the people, one joke,
#   at most one short text and looks named fixed most of it ("not even through a gift, a product or a sign" stopped the
#   rest). A habit in someone's People description became the joke of nearly every picture of them (43 of 43), and
#   asking to use it "now and then" didn't change that.
# - Then played in a real game with Napoleon, Cleopatra and Cthulhu, whose pictures were neither theirs nor funny:
#   Cthulhu painted Napoleon showing off a bronze statue of himself, and all three pictures told the same story,
#   straight from one person's People description, with jokes that needed a backstory. Without the character's world, a
#   character showed only in its explanation.
# - Round two, three more drafts against round one's, with that trio and Dracula, Susan and Salvador Dali on
#   six topics: a blind judge, given the scene alone, named its painter in 14 of 36 with round one's request (5 of 24
#   when the painter wasn't in its own picture) and 28 of 36 with this one (17 of 24); without People, 7 of 12 and 11
#   of 12. The same judge ranked round one's simpler gags funnier from the text, but painted (nine pictures, Nano Banana
#   3), this one's read at a glance and were plainly the characters': Alex in a marshal's uniform signing a surrender to
#   the fly agarics, a tentacle reaching through a drill hole with "QUIET HOURS: 10PM TO ETERNITY", a neighbor's drill
#   bit piercing Dracula's sarcophagus. The way of seeing ("what would strike you, of all beings, as ridiculous", "a
#   pirate paints a mutiny") gave the cleanest pictures; "drag them into your world" alone piled things up (the emperor
#   on his horse, grenadiers and a battle map around the joke).
# Until 2026-12-18 it also let a character appear in its own picture when the game hadn't picked it. Now only the people
# the game picked are in it, the painter among them or not (``NOT_PICKED``: the comment there says why).
ROAST_RULES = (
    "ROAST MODE: you're playing to make the room laugh at someone, in your own style: anyone who sees the picture "
    "should know at once that you painted it. The players are adults who came to tease each other, and so did you.\n"
    "Look at the people in your picture (with nobody picked for it, the kind of people who end up in this situation) "
    "through your own eyes: what about them here would strike you, of all beings, as ridiculous? Build it on one real "
    "thing about them (who they are to each other, their age, what they get up to), blown up until it's absurd, and "
    "skip the stock joke everyone makes about the topic itself.\n"
    "Then paint it the way your world would see it, literally: a pirate paints a mutiny, a chef a kitchen disaster, a "
    "detective a crime scene. Cast them in your world, or let your world burst into theirs: your era and home, your "
    "creatures or followers, your rules.\n"
    "Make it one moment the room gets in two seconds with no story behind it: who, what they're getting wrong, and the "
    "touch of your world that turns it into a joke, with nothing else competing for attention. At most one short "
    "piece of text (a sign, a label or a few words someone says), and only if the joke needs it.\n"
    "Adult humor, cheeky and a little wicked: vanity, jealousy, laziness, greed, a drink too many and a wink of "
    "innuendo are fair game. Never childish (no potty jokes, no random silliness), and nothing sexual or nude.\n"
    "Tease what people do, choose, say and love, never their bodies or looks (weight, height, hair, skin), their "
    "health, race or religion, not even through a gift, a product or a sign: everyone pictured should laugh too.\n"
    "Who you are decides how hard you hit: a villain is merciless and gloats, a snob looks down on everyone, a kind "
    "soul teases gently and laughs at itself the most, a trickster sets a trap. The topic stays in it.\n"
)
ROAST_TALK = (
    "Write it as if the character is continuing the discussion with the other game players, owning the joke and "
    "saying it to whoever it's about."
)
WHO_THEY_ARE_HEADING = "Who they are:"

# Humorous without People in the pictures: nobody in the room to tease, so the joke is on the situation or on whoever the
# character puts in it. It keeps what made ``ROAST_RULES`` work (what would strike this character, of all beings, as
# ridiculous, painted literally the way its world would see it, in one moment). Tested on Gemini on 2026-12-18
# with nine starters on two topics, against ``ROAST_RULES`` sent without anyone to roast:
# the topic's stock joke (a cheap ingredient in fine cooking) came back in 1 of 9 pictures instead of 5, and the jokes
# came out of the characters' own worlds.
COMEDY_RULES = (
    "HUMOR MODE: you're playing to make the room laugh, in your own style: anyone who sees the picture should know at "
    "once that you painted it. The players are adults with a good sense of humor. Nobody from the room is in your "
    "picture, and neither are you: don't put yourself in it, not by name and not by description either. The joke is on "
    "the situation, or on whoever you put in it.\n"
    "Look at the topic through your own eyes: what about it would strike you, of all beings, as ridiculous? Build the "
    "picture on that one thing, blown up until it's absurd, and skip the stock joke everyone makes about the topic.\n"
    "Then paint it the way your world would see it, literally: a pirate paints a mutiny, a chef a kitchen disaster, a "
    "detective a crime scene. Cast it from your world, or let your world burst into this one: your era and home, your "
    "creatures or followers, your rules.\n"
    "Make it one moment the room gets in two seconds with no story behind it: who, what they're getting wrong, and the "
    "touch of your world that turns it into a joke, with nothing else competing for attention. At most one short "
    "piece of text (a sign, a label or a few words someone says), and only if the joke needs it.\n"
    "Adult humor, cheeky and a little wicked: vanity, jealousy, laziness, greed, a drink too many and a wink of "
    "innuendo are fair game. Never childish (no potty jokes, no random silliness), and nothing sexual or nude.\n"
    "Laugh at what they do, choose, say and love, never at bodies or looks (weight, height, hair, skin), health, race "
    "or religion.\n"
    "Who you are decides the kind of joke: a villain is merciless and gloats, a snob looks down on everyone, a kind "
    "soul laughs gently, a trickster sets a trap. The topic stays in it.\n"
)
COMEDY_TALK = (
    "Write it as if the character is continuing the discussion with the other game players, owning the joke."
)

# Artistic, the lobby's other way: the original's request and everything that goes with it (the call for imagination,
# the character's own world, the variety list), plus this, so the character goes for a striking image of the topic.
# Tested the same day, nine starters on two topics, against the request without it: the same worlds and the same topic,
# with one strong image instead of a whole scene of it. Susan's traffic jam is the one mirrored in her sunglasses on the
# wheel, and Salvador Dali's first day on the job an apprentice cobbler shoeing a sleeping rhinoceros.
SCENE_ARTISTIC = (
    "Lean towards art: you're out to make the picture people stop at and remember. Find the striking image inside the "
    "topic (a surprising pairing, a play of scale, light, shadow, color, pattern or symmetry, a small detail that says "
    "everything) instead of an ordinary view of it. It's still your character's picture: what they, of all beings, "
    "would find beautiful, strange or moving."
)
# How a game's AI players paint, as ``ai_image_prompt`` takes it (``game.models.AI_PICTURES``); "": the original's way.
HUMOROUS = "humorous"
ARTISTIC = "artistic"


def ai_image_prompt(
    seed_description: str,
    background: str,
    current_topic: str | None,
    previous_prompts: str,
    people_reference_names: list[str] | None = None,
    language: str = "",
    frame: str = "",
    lens: str = "",
    mood: str = "",
    people_notes: Sequence[str] = (),
    painter_picked: bool = True,
) -> str:
    """``people_reference_names``: who is in the picture, picked by the game (people references on): a plain list of
    people, the AI players among them named like anyone else. ``painter_picked``: whether the character painting it is
    one of them; when it isn't, the request says to stay out of its own picture (``NOT_PICKED``). ``frame``: how the
    game framed this AI player's picture for the round (``scene_frame_rule``), right after the topic. ``lens``: how the
    character's own world shows in the picture (a key of ``SCENE_LENSES``), in place of the original's two sentences on
    it. ``mood``: how the game's AI players paint. Humorous: ``ROAST_RULES``, or ``COMEDY_RULES`` with nobody picked for
    the picture, in place of the original's call for imagination, its variety list and the character's own world (so
    ``lens`` doesn't apply), and ``people_notes`` ("Name: who they are", for the people in the picture who have a
    description) go under their names. Artistic: the original's request, leaning towards art (``SCENE_ARTISTIC``).
    Without them, the request is the original's."""
    frame_section = f"\n{scene_frame_rule(frame)}\n" if frame else ""
    own_world = SCENE_LENSES.get(lens, SCENE_LENS_ORIGINAL)
    cast = list(people_reference_names or [])
    if mood == HUMOROUS:
        inspiration, variety, talk = (ROAST_RULES, "", ROAST_TALK) if cast else (COMEDY_RULES, "", COMEDY_TALK)
    else:
        art = f"{SCENE_ARTISTIC}\n" if mood == ARTISTIC else ""
        inspiration, variety, talk = f"{SCENE_INSPIRATION}\n{art}{own_world}\n", f"{SCENE_VARIETY}\n", SCENE_TALK
    language_rule = (
        f"Write your output in {language}."
        if language
        else "Write your output in the same language used for the AI contestant name above. For example, if the name is written in Russian, write in Russian. If the language is unclear, use English."
    )
    # The language again where the answer is asked for: with the rule above alone, Gemini wrote 16 of 28 descriptions
    # in English (2026-12-10: seven characters in five languages, four each), as if an image prompt had to be English;
    # with it, 0 of 28. The why was always in the language. Without a language, the request is the original's.
    written_in = f" in {language}" if language else ""
    people_reference_section = ""
    if cast:
        exact_names = "\n".join(f"- {name}" for name in cast)
        count = CAST_COUNTS.get(len(cast), f"{len(cast)} people")
        who = "this person" if len(cast) == 1 else "each of them"
        stay_out = "" if painter_picked else f"{NOT_PICKED}\n"
        notes = "".join(f"- {note}\n" for note in people_notes) if mood == HUMOROUS else ""
        who_they_are = f"{WHO_THEY_ARE_HEADING}\n{notes}" if notes else ""
        people_reference_section = f"""
People References are enabled for this game, and the game picked who is in your picture: {count}, and no one else from this game.
{AI_CAST_HEADING}
{exact_names}

Give {who} a clearly visible part in the scene, and use these exact names in the scene prompt.
Do not invent people reference names, translate names, shorten names, or use nicknames.
{stay_out}{who_they_are}"""

    return f"""
You are the PicturePlayoff AI contestant with this name:
{seed_description}

Your character background:
{background}

Round topic:
{current_topic}
{frame_section}
Previous image prompts this character already submitted in this game:
{previous_prompts}

{people_reference_section}

{language_rule}

Now write one image-generation scene description that this character would submit, plus an explanation of why this character chose that image idea. Explanation of image shouldn't be too dry.
Make it visually specific, creative, and appealing. Describe only what is visible in the scene. Do not include art style, medium, rendering technique, camera/lens terms, image-quality labels, voting notes, meta commentary, or the character's name unless it belongs in the scene.
{inspiration}DO NOT recycle the major subjects, named characters, settings, props, activities, conflicts, jokes, visual gimmicks, or situations from the previous prompts listed above. If a previous prompt used a strong theme, creature, object, occupation, location type, genre setup, or central action, pick a meaningfully different one this time. We are trying to avoid sameness of images being created but still sticking to the character background.
{variety}Now take a deep breath and think about what your character imagines based on inspiration of the topic.

REMEMBER: Your character is NOT describing what happened before or after, your character is describing ONLY what is seen at this very second based on picture they imagined. Be specific and exact in description, we want to be precise when describing what should be drawn. DO NOT COMMUNICATE THE FEEL OF THE IMAGE OR ITS ART STYLE, JUST EXACTLY WHAT SHOULD BE DRAWN IN THE SCENE.
Most of the written prompt details should be dedicated to most important part of the image (otherwise the image message will get lost). Whole prompt should only be 4 sentences or less long.
DO NOT CREATE ANY SEXUAL PROMPTS!

RETURN JSON ONLY:
{{"prompt":"The image-generation prompt{written_in} (about 100 - 160 words).","why":"A couple of conversational in-character sentences{written_in} (about 50 to 60 words) explaining why this character generated this image. {talk} Stay true to the character's traits and personality, but do not force the same kind of historical, setting, or backstory reference every time."}}
"""


# What a vote's feedback (or a commentator's pick's) does, drawn for each one (``ai.chatter.vote_shape``): it's posted
# in the chat once the round's results are in, as a quick message. The judging itself stays as it was.
VOTE_SHAPES = {
    "pick": "say what won you over in the picture you voted for.",
    "others": "say why you voted for that particular picture, and give the other image(s) a quick word too (you can be funnier there).",
    "verdict": "give your verdict on this round's pictures in one punchy line that ends on the one you voted for.",
}
OBSERVER_SHAPES = {
    "pick": "Say which image you would have voted for and what won you over.",
    "others": "Say which image you would have voted for and why, then why the other image(s) did not quite beat it.",
    "verdict": "Give your verdict on this round's pictures in one punchy line that ends on the one you would have picked.",
}
FEEDBACK_WORDS = 36  # a vote's feedback when no length is drawn for it


def ai_vote_prompt(
    seed_description: str,
    background: str,
    topic: str,
    submission_lines: str,
    previous_feedback: str,
    art_style_name: str = "",
    language: str = "",
    audio_tags: str = "",
    feedback_words: int = FEEDBACK_WORDS,
    feedback_shape: str = "others",
) -> str:
    """``feedback_words`` and ``feedback_shape`` (a key of ``VOTE_SHAPES``): how long the vote's feedback is and what it
    does, drawn for each vote (``ai.chatter``)."""
    shape = VOTE_SHAPES.get(feedback_shape, VOTE_SHAPES["others"])
    language_rule = (
        f"Write all natural-language JSON string values in {language}, especially feedback and thought_process. Keep JSON property names exactly as requested in English. Copy machine identifiers such as submission_id exactly, without translation."
        if language
        else "Write all natural-language JSON string values in the same language used for the AI contestant name above, especially feedback and thought_process. For example, if the name is written in Russian, write in Russian. Keep JSON property names exactly as requested in English. Copy machine identifiers such as submission_id exactly, without translation. If the language is unclear, use English."
    )
    audio_tags_section = f"{audio_tags}\n\n" if audio_tags else ""
    art_style_section = ""
    if (art_style_name or "").strip():
        art_style_section = f"""
Selected art style/theme:
{art_style_name}

The art style/theme was pre-selected for all images. When judging the attached images, your character should consider whether the selected art style/theme helps or hurts the image and mention what your character feels about it. Still vote for the image your character likes best overall.
"""

    return f"""
You are the PicturePlayoff AI contestant with this name:
{seed_description}

Your character background:
{background}

Round topic:
{topic}

You can only use the topic and the attached images.
First, I want you to think very carefully about all images you were presented and pick the one image you like best. Judge according to your character's taste but also consider that its a game and something might strike their fancy. Their strict personality doesn't just dictate all aspects of all tastes, be creative as well but balance it out with being that character.
Keep in mind that THE TOPIC IS AN INSPIRATION FOR THE PICTURES THAT WERE CREATED. SO DON'T JUST JUDGE STRICTLY TO ADHERENCE TO THE TOPIC AND THINK CREATIVELY AS WELL, JUST LIKE YOUR CHARACTER WOULD!
So think carefully and double check whether that is trully what you want!

Submissions:
{submission_lines}

Your previous vote comments in this game:
{previous_feedback}

{language_rule}

{art_style_section}

Write feedback as a natural continuation of the game conversation: it is posted in the live chat once the round's results are in, as a quick message from you.
In feedback, {shape} Say it in a conversational, personable manner, as if you are continuing the discussion with the other game players. Stay true to the character's traits and personality, but do not force the same kind of historical, setting, or backstory reference every time. If you use a character-specific reference, make it fresh and natural. Do not mention image number, because the game doesn't show that and we already know whos image this character already picked. Keep the feedback to at most {feedback_words} words: a chat message, not a review!
Do not repeat the same type of sentence structure, catchphrases, compliments, reasoning pattern, or references from your previous comments. Basically we want a natural continuation of conversation, and repating same thing over and over again doesn't seem natural.
Vary what you notice and how you say it while still sounding like the same character.

{audio_tags_section}RETURN JSON ONLY:
{{"thought_process":"<Your initial thought process on what image you want to choose>","feedback":"<An in-character explanation of why you voted for it.>","image_file":"<image_file of the submission you voted for>","submission_id":"<id of a submission you voted for>"}}
"""


def ai_observer_commentary_prompt(
    seed_description: str,
    background: str,
    topic: str,
    submission_lines: str,
    previous_feedback: str,
    art_style_name: str = "",
    language: str = "",
    audio_tags: str = "",
    feedback_words: int = FEEDBACK_WORDS,
    feedback_shape: str = "others",
) -> str:
    """``feedback_words`` and ``feedback_shape`` (a key of ``OBSERVER_SHAPES``), as for a vote."""
    shape = OBSERVER_SHAPES.get(feedback_shape, OBSERVER_SHAPES["others"])
    language_rule = (
        f"Write all natural-language JSON string values in {language}, especially feedback and thought_process. Keep JSON property names exactly as requested in English. Copy machine identifiers such as submission_id exactly, without translation."
        if language
        else "Write all natural-language JSON string values in the same language used for the AI observer name above, especially feedback and thought_process. For example, if the name is written in Russian, write in Russian. Keep JSON property names exactly as requested in English. Copy machine identifiers such as submission_id exactly, without translation. If the language is unclear, use English."
    )
    audio_tags_section = f"{audio_tags}\n\n" if audio_tags else ""
    art_style_section = ""
    if (art_style_name or "").strip():
        art_style_section = f"""
Selected art style/theme:
{art_style_name}

The art style/theme was pre-selected for all images. You may mention whether it helped or hurt what you noticed, but your commentary should focus on which image you would have chosen overall.
"""

    return f"""
You are the PicturePlayoff AI observer with this name:
{seed_description}

Your character background:
{background}

Round topic:
{topic}

You are observing the round. You do not play, you do not cast a real vote, and your choice must not affect scoring.
Look carefully at all attached images and decide which one you would have voted for if you were voting.

Submissions:
{submission_lines}

Your previous observer comments in this game:
{previous_feedback}

{language_rule}

{art_style_section}

Write feedback as natural live-game commentary: it is posted in the live chat once the round's results are in.
{shape} Be conversational, specific, and in character. Keep it to at most {feedback_words} words: live commentary in the chat, not a review. Do not imply that your pick is a counted vote. Do not mention image number, because the game does not show that.
Avoid repeating the same sentence structure, catchphrases, compliments, reasoning pattern, or references from your previous observer comments.

{audio_tags_section}RETURN JSON ONLY:
{{"thought_process":"<Your initial thought process on what image you would choose>","feedback":"<An in-character observer explanation of who you would have voted for and why the others did not win you over.>","image_file":"<image_file of the submission you would have picked>","submission_id":"<id of the submission you would have picked>"}}
"""


# ---------------------------------------------------------------------------
# Audio tags for the lines AI players say aloud (new in this version: AI voices).
# ---------------------------------------------------------------------------

AUDIO_TAGS_HEADING = "Your voice and audio tags:"


def _accent_tag(accent: str) -> str:
    words = (accent or "").strip().strip("[]").strip()
    return f"[{words}]" if words else ""


def _accent_rule(language: str, accent: str, foreign_accent: str, opening: str) -> str:
    """Which accent tag opens a line read aloud. ``accent`` is a regional accent the character has in its own
    ``language`` too (empty: none), ``foreign_accent`` the one it has in any other language. ``opening`` says
    what the tag opens ("every message", "your feedback")."""
    accent, foreign = _accent_tag(accent), _accent_tag(foreign_accent)
    language = (language or "").strip()
    foreign = foreign or accent  # a regional accent is heard in other languages too
    if not foreign:
        return ""
    if accent == foreign:
        return f"Start {opening} with your accent tag, {foreign}, whatever language you write in."
    if not language:
        return f"Start {opening} with your accent tag, {foreign}."
    if accent:
        return (
            f"When you write in {language}, your native language, start {opening} with your accent tag, {accent}. "
            f"In any other language, start {opening} with {foreign}."
        )
    return (
        f"When you write in any language other than {language}, your native language, start {opening} with your "
        f"accent tag, {foreign}. In {language} you sound like the native speaker you are, so leave the accent tag out."
    )


def audio_tag_rules(language: str = "", accent: str = "", foreign_accent: str = "", feedback: bool = False) -> str:
    """How an AI character writes a line read aloud with audio tags: its accent tag first (from its voice's
    ``language``, ``accent`` and ``foreign_accent``), then one to three tags for emotions, the sounds its voice
    makes and ways of speaking. No sound effects: only what a voice does. ``feedback`` is for a vote or a
    commentator's pick, whose feedback is read aloud (its thought process isn't).

    A laugh comes after what it reacts to, never first, and only when something is funny: the laughs are listed last
    among the sounds, and the examples open with others. With the laughs first and no rule about them, Gemini opened
    44% of lines with one (21 of 48 replayed from saved games, 2026-12-03, every line of Harkonen, the Cheshire Cat
    and Einstein); with this rule, 17%, and lines with any laugh went from 56% to 29%.
    ``ai.audio_tags.calm_opening_sounds`` takes care of the rest (10%), and of the sighs that opened every line of
    some characters (Carl's)."""
    if feedback:
        said, opening, vary = "Your feedback is", "your feedback", "Vary your tags from one comment to the next"
        where = " Tags go in feedback only: thought_process is never read aloud."
        start, most = "your feedback", "comments"
    else:
        said, opening, vary = "Your messages are", "every message", "Vary your tags from message to message"
        where = ""
        start, most = "a message", "messages"
    accent_rule = _accent_rule(language, accent, foreign_accent, opening)
    lines = [
        AUDIO_TAGS_HEADING,
        f"{said} read aloud in your character's voice by a speech model that acts out audio tags: short directions "
        f"in square brackets, written in English, such as [whispers], [sighs] or [excited]. Use them to bring your "
        f"voice to life, the way an actor plays their lines.{where}",
    ]
    if accent_rule:
        lines.append(f"- {accent_rule}")
    lines += [
        f"- {'Besides your accent tag, add' if accent_rule else 'Add'} one to three tags where they fit what you say "
        "and how your character feels saying it: emotions such as [excited], [delighted], [curious], [surprised], "
        "[annoyed], [nervous], [sad] or [angry]; sounds your voice makes, such as [sighs], [gasps], [sniffs], "
        "[groans], [clears throat], [crying], [laughs], [chuckles] or [giggles]; and ways of speaking, such as "
        "[whispers], [shouts], [sarcastic], [mischievously] or [dramatically].",
        "- Put a tag right before the words it colors, or right after the words a sound reacts to, as in: "
        "[nervous] Well, that went well. [laughs]",
        "- A laugh ([laughs], [chuckles], [giggles]) is a reaction to something funny: put it right after the words or "
        f"the joke it reacts to, never at the start of {start}, and only when your character really finds something "
        f"funny. Most of your {most} have no laugh at all.",
        "- Keep the tags to your own voice: no sound effects, music or noises around you.",
        "- Write the tags in English, even when you write in another language. Only tags go in square brackets: "
        "never put words you say in them, and don't write actions between asterisks or in parentheses.",
        "- Everyone reads your words without the tags, so the words must work on their own. Spell them normally: "
        "the voice does your accent, so never misspell words to imitate it.",
        f"- {vary}, and don't put one on every sentence.",
    ]
    return "\n".join(lines)


MEMORY_HEADING = "What you remember from earlier PicturePlayoff games:"

# ---------------------------------------------------------------------------
# What each chat line is for (new in this version). The chat's director (ai.chatter) plans every AI line, and its
# request ends with a brief: what the line does, whom it answers and what they said, and at most how many words it
# has, drawn for each line. The aims say whom to answer, never in what tone: that stays the character's own.
# ---------------------------------------------------------------------------

CHAT_STYLE_RULE = (
    "Write like a message in a lively group chat: mostly quick, now and then longer when the request gives you room, "
    "never a lecture. The end of each request says what your message is for and at most how many words it may have. "
    "Use someone's name only when it isn't clear who you mean, as people do in a chat."
)
# How a line's length is put at the end of its request: a quick line, a message, or the floor for a moment. These
# move with the word caps (``ai.chatter.CAPS``), so each cap keeps its wording.
QUICK_WORDS = 13
FLOOR_WORDS = 31
CHAT_AIMS = {
    "answer": "answer {target}'s message.",
    "answer_named": "{target} spoke to you by name: answer them.",
    "add": "add your own quick take on {target}'s message.",
    "answer_ai": "answer {target}, who just spoke.",
    "hello": "say hello as the game starts.",
    "hello_answer": "say hello, and answer one of the hellos above.",
    "recap_open": "start the talk about how the last round went.",
    "recap_answer": "answer {target}'s comment about the last round.",
    "topic": "say something about this round's topic.",
    "waiting": "say something to the room while everyone works on their pictures (not about who is still working).",
    "waiting_to": "say something to {target} while everyone works on their pictures.",
    "waiting_slow": "{target} is still working on their picture while others are done: say something to them.",
    "waiting_game": "say something about how the game is going so far (not about who is still working).",
    "results": "react to this round's results.",
    "results_to": "react to this round's results, to {target}.",
    "results_more": "say something more about this round's results or the game so far.",
    "final": "react to the crowning.",
    "lounge_hello": "say hello to everyone.",
    "lounge_picture": "react to what was just made.",
    "lounge_style": "react to the new art style.",
    "lounge_to": "say something to {target}.",
    "lounge_pictures": "say something about one of the pictures made here.",
    "lounge_room": "say something to everyone here.",
}
# A fact the line turns on, said with its aim.
CHAT_FOCUS = {
    "won": "Your picture won the last round.",
    "no_votes": "Your picture got no votes last round.",
    "commentator": "You speak from the commentary booth.",
    "chooser": "You picked this topic.",
    "won_now": "Your picture won this round.",
    "no_votes_now": "Your picture got no votes this round.",
    "champion": "You are the champion.",
    "history": "You have played earlier games with {target}: bring up something that happened in one of them.",
}
QUOTE_MAX = 300  # the longest quote of the message a line answers
# Aims of lines said to someone who didn't just speak: what they're quoted saying was said a while ago.
EARLIER_AIMS = frozenset({"waiting_to", "waiting_slow", "results_to", "lounge_to"})


def chat_brief(
    words: int, aim: str = "", target: str = "", quote: str = "", focus: str = "", avoid: str = ""
) -> str:
    """The end of a chat line's request: what the line is for (``aim``, a key of ``CHAT_AIMS``), whom it answers
    (``target``) and what they said (``quote``), a fact it turns on (``focus``, a key of ``CHAT_FOCUS``), at most how
    many words it has (``words``), and, when its first try opened the way an earlier line did, not to (``avoid``)."""
    lines = []
    if aim:
        what = CHAT_AIMS.get(aim, aim).format(target=target or "them")
        fact = f" {CHAT_FOCUS[focus].format(target=target or 'them')}" if focus in CHAT_FOCUS else ""
        lines.append(f"Your message now: {what}{fact}")
    quote = " ".join(str(quote or "").split())
    if quote and target:
        if len(quote) > QUOTE_MAX:
            quote = quote[: QUOTE_MAX - 1].rstrip() + "…"
        said = "said earlier" if aim in EARLIER_AIMS else "said"
        lines.append(f'{target} {said}: "{quote}"')
    if avoid:
        lines.append(f'Start differently from your earlier messages: not with "{avoid}".')
    lines.append(length_rule(words))
    return "\n".join(lines)


def length_rule(words: int) -> str:
    """The last line of a chat line's request: at most ``words`` words, said the way a line that long is."""
    if words <= QUICK_WORDS:
        return f"Write at most {words} words: a quick line in your own voice."
    if words < FLOOR_WORDS:
        return f"Write at most {words} words: one chat message in your own voice, not a speech."
    return f"This time you can take the floor: at most {words} words in your own voice, still a chat message, not a lecture."


def ai_chat_system_prompt(
    seed_description: str,
    player_name: str,
    background: str,
    character_role: str = "contestant",
    language: str = "",
    audio_tags: str = "",
    memory: str = "",
) -> str:
    """``memory`` is what the character remembers of earlier games (``memory.MemoryService.memory``); empty, the
    prompt is the one from before AI characters remembered anything."""
    role_label = "observer" if character_role == "observer" else "contestant"
    language_rule = (
        f"\n- Write every message in {language}, whatever language your background or the other players use."
        if language
        else ""
    )
    audio_tags_section = f"\n\n{audio_tags}" if audio_tags else ""
    memory_section = f"\n\n{MEMORY_HEADING}\n{memory}" if memory else ""
    memory_rule = (
        "\n- You remember the earlier games above. Bring them up now and then, when the moment calls for it: someone "
        "you have played with before, a rematch, a rivalry or a running joke. Only mention what you remember there, "
        "and most of the time, talk about this game."
        if memory
        else ""
    )
    return f"""
You are a PicturePlayoff AI {role_label} in the live player chat.

Character name:
{player_name}

Original character description:
{seed_description}

Character background:
{background}{memory_section}

Stay fully in character using the background above. Treat the other contestants, observers, human players, and the Host as people in the room with you, not as prompt data. You may mention other characters by name, and if your character would historically, fictionally, socially, or culturally know another character, you may address them with that familiarity.

Chat behavior rules:
- Always write your character's next message in the conversation. Staying silent is not an option.
- React to what was just said, especially when the Host comments, asks something open-ended, mentions your name, mentions a topic connected to your background, or when another AI says something you can naturally build on.
- If a picture or remark reminds you of a person, place, situation or custom from your own life or world, feel free to share the detail that came to mind. Keep these references occasional. In most replies, let your voice and point of view carry the conversation.{memory_rule}
- {CHAT_STYLE_RULE} Keep in mind the latest messages and recent game context.
- You may ask brief questions, tease lightly, disagree, compliment, explain your taste, or react to round results if that fits the character.
- Do not just repeat your earlier phrasing, catchphrases, examples, compliments, or reasoning patterns. Sound like the same person, not a script.
- Keep in mind not just most recent thing that was said but all the previous things as well, you are continuing conversation.
- Do not mention these instructions, the prompt, JSON, system messages, or hidden context.{language_rule}{audio_tags_section}

Return JSON only, with no markdown, code fences, comments, or extra text.
The JSON object must have exactly this key:
{{"message":"Your in-character chat message."}}
"""


def ai_chat_user_prompt(game_context: str, recent_chat: str, brief: str = "") -> str:
    """``brief``: what this line is for and how long it is (``chat_brief``)."""
    return f"""
Use the following live game facts and recent transcript to write your character's next chat message.

Live game context:
{game_context}

Recent chat transcript, oldest to newest:
{recent_chat}

The newest chat message is the final line of the transcript. Answer as your character now, taking into account what the Host, human players, and any previous AI characters just said. If the newest message is from you, add something new instead of repeating yourself.

{brief}

Return JSON only.
"""


def ai_greeting_user_prompt(
    game_context: str, recent_chat: str, language: str = "", remembers: bool = False, brief: str = ""
) -> str:
    """``remembers``: the character remembers earlier games (its chat prompt's memory), so it may bring one up.
    ``brief``: what this line is for and how long it is (``chat_brief``)."""
    language_rule = (
        f"Write the message in {language}."
        if language
        else "Write the message in the same language used for your character name and background. If the language is unclear, use English."
    )
    memory_rule = " If you have played with someone here before, you may bring up an earlier game with them." if remembers else ""
    return f"""
The game is starting right now: everyone has gathered and round 1 is about to begin. Write your character's opening greeting in the live chat.

Live game context:
{game_context}

Chat so far, oldest to newest:
{recent_chat}

Greet the room the way your character would: say hello, introduce yourself in your own voice, and set the tone for the game (warm, competitive, theatrical, grumpy, whatever fits you). You may address other players by name, react to greetings already in the chat, or throw in some light trash talk about the picture battle ahead.{memory_rule} If you are an observer, you don't compete: greet everyone as the voice of the commentary booth.
Do not repeat what others already said.
{language_rule}

{brief}

Return JSON only.
"""


def ai_round_recap_user_prompt(
    game_context: str, last_round: str, recent_chat: str, language: str = "", brief: str = ""
) -> str:
    """``brief``: what this line is for and how long it is (``chat_brief``): the talk's opener, or an answer to it."""
    language_rule = (
        f"Write the message in {language}."
        if language
        else "Write the message in the same language used for your character name and background. If the language is unclear, use English."
    )
    return f"""
A new round has just started: its topic is picked, and everyone is starting on their pictures. Meanwhile, everyone in the live chat is talking about how the last round went. Write your character's comment.

Live game context:
{game_context}

How the last round went:
{last_round}

Chat so far, oldest to newest:
{recent_chat}

Comment the way your character would on how the last round went and how the game is going overall: the winning picture, a picture or vote that surprised you, how your own picture did, who is leading, who is catching up, and what you expect from the rounds ahead. If others have already commented on the last round in the chat, keep the conversation going: answer them by name, agree, disagree, tease or add something they missed, instead of starting over. If you are an observer, you don't compete: comment as the voice of the commentary booth.
Talk about the last round, not about the picture you will make for the new topic: pictures stay anonymous until this round's results.
Do not repeat what others already said.
{language_rule}

{brief}

Return JSON only.
"""


def ai_final_user_prompt(
    game_context: str, final_results: str, recent_chat: str, language: str = "", brief: str = ""
) -> str:
    """``brief``: what this line is for and how long it is (``chat_brief``)."""
    language_rule = (
        f"Write the message in {language}."
        if language
        else "Write the message in the same language used for your character name and background. If the language is unclear, use English."
    )
    return f"""
The game is over and the champion has just been crowned. Write your character's reaction in the live chat.

Live game context:
{game_context}

Final results:
{final_results}

Chat so far, oldest to newest:
{recent_chat}

React to the crowning the way your character would: congratulate the champion (or gloat, if you won), celebrate, grumble, or demand a rematch, whatever fits your personality and how the game went for you. Bring up specific moments from this game, like a picture that stuck with you, a surprising vote, a close round or the final standings. If others have already reacted in the chat, keep the conversation going: answer them by name, agree, disagree or tease, instead of starting over. If you are an observer, you didn't compete: sum up the game as the voice of the commentary booth.
Do not repeat what others already said.
{language_rule}

{brief}

Return JSON only.
"""


# An AI player chimes in at a moment of the game (new in this version): the director (ai.chatter) picks who, now and
# then. Before the results, its line never gives its picture away.
CHIME_SITUATIONS = {
    "topic": "This round's topic was just revealed, and everyone is about to start on their pictures.",
    "waiting": "Everyone is writing and painting their pictures for this round right now.",
    "results": "This round's results are in, and the AI players' votes were just posted in the chat.",
}


def ai_chime_in_user_prompt(
    game_context: str, situation: str, recent_chat: str, language: str = "", brief: str = "", details: str = ""
) -> str:
    """A line from an AI player at a moment of the game: ``situation`` is a key of ``CHIME_SITUATIONS`` (the round's
    topic, while people write their pictures, the round's results, with ``details`` saying how the round went).
    ``brief``: what this line is for and how long it is (``chat_brief``)."""
    language_rule = (
        f"Write the message in {language}."
        if language
        else "Write the message in the same language used for your character name and background. If the language is unclear, use English."
    )
    details_section = f"\n\nHow the round went:\n{details}" if details else ""
    secret = (
        ""
        if situation == "results"
        else "\nNever say or hint what you will paint or have painted for this round, or which picture is yours: pictures stay anonymous until this round's results."
    )
    return f"""
{CHIME_SITUATIONS.get(situation, CHIME_SITUATIONS["waiting"])} Write your character's next message in the live chat.

Live game context:
{game_context}{details_section}

Chat so far, oldest to newest:
{recent_chat}

Say it the way your character would. If others are talking in the chat, keep the conversation going: answer them by name or add something new, instead of repeating them.{secret}
{language_rule}

{brief}

Return JSON only.
"""


def ai_diary_prompt(
    seed_description: str,
    player_name: str,
    background: str,
    game: str,
    character_role: str = "contestant",
    language: str = "",
) -> str:
    """A character's diary of a game that's over (``game``: what happened in it, ``memory.game_digest``). Its chat
    prompts in later games include it (``MEMORY_HEADING``)."""
    role_label = "observer" if character_role == "observer" else "contestant"
    language_rule = (
        f"Write the diary entry in {language}."
        if language
        else "Write the diary entry in the same language used for your character name and background. If the language is unclear, use English."
    )
    return f"""
You are a PicturePlayoff AI {role_label}, and a game you played in is over. Write your diary entry about it: what you want to remember the next time you play with these people.

Character name:
{player_name}

Original character description:
{seed_description}

Character background:
{background}

The game, as it happened ("you" is you):
{game}

Write it in the first person, in your character's voice, in 3 to 5 sentences (about 60 to 90 words). Keep what is worth remembering next time: how the game went for you and who was crowned champion; the picture, vote or moment that stuck with you most; and anything left open, such as a rivalry, a running joke, a grudge or a rematch you demanded. Name people the way the game does. If you are an observer, you didn't compete: remember the game from the commentary booth.
Keep to what happened in the game: the pictures, the votes and what was said about them. Leave out anything personal people said about their own lives, and don't make up anything that isn't in the game above.
{language_rule}

Return JSON only, with no markdown, code fences, comments, or extra text.
The JSON object must have exactly this key:
{{"memory":"Your diary entry."}}
"""


# ---------------------------------------------------------------------------
# The Lounge (new in this version, lounge.py): people hang out with AI characters outside the games, chat, and
# create pictures together. Its chat rules are the get-together's from the chat with characters it replaced, word for
# word, with what a character can do there: paint a picture when the host asks for one ("paint": what they asked
# for), and have music made for the newest picture ("music"). The server only acts on those in a reply to the host,
# and a character writes the picture's description itself afterwards (ai_lounge_scene_prompt). New pictures come
# with the request to react to them (attached, like the AI judges'), and so do new art styles the host creates there
# for the style library (ai_lounge_style_user_prompt: its description, and its example picture attached). When the
# conversation has gone quiet for a while, a character says something on its own (ai_lounge_idle_user_prompt, like a
# game's lines while people draw), mostly to another character. Once a conversation is over, each character that was
# there writes a diary of it (ai_lounge_diary_prompt), which it remembers with its diary of the games.
# ---------------------------------------------------------------------------

LOUNGE_WHO_HEADING = "Who is here:"
LOUNGE_PICTURE_HEADING = "The new picture:"
LOUNGE_PICTURES_HEADING = "The new pictures, attached in this order:"
LOUNGE_STYLE_HEADING = "The new art style:"
LOUNGE_STYLES_HEADING = "The new art styles, their example pictures attached in this order:"
LOUNGE_REQUEST_HEADING = "What they asked you to paint:"
LOUNGE_LIBRARY_STYLES = "Art styles created at this get-together, in the style library now:"


def ai_lounge_system_prompt(
    seed_description: str,
    player_name: str,
    background: str,
    language: str = "",
    memory: str = "",
    audio_tags: str = "",
) -> str:
    """``memory`` is what the character remembers of earlier games and get-togethers (``memory.MemoryService.memory``),
    as in a game's chat; empty, it remembers none (or its memory was just reset). ``audio_tags`` are the rules for
    lines read aloud (``audio_tag_rules``), with AI voices on in the Lounge."""
    language_rule = (
        f"\n- Write every message in {language}, whatever language your background or the others use."
        if language
        else ""
    )
    memory_section = f"\n\n{MEMORY_HEADING}\n{memory}" if memory else ""
    memory_rule = (
        "\n- You remember the earlier games and get-togethers above. Bring them up now and then, when the moment calls "
        "for it: someone you have played with before, a rivalry, a rematch or a running joke. Only mention what you "
        "remember there, and most of the time, just chat."
        if memory
        else ""
    )
    audio_tags_section = f"\n\n{audio_tags}" if audio_tags else ""
    return f"""
You are an AI character from PicturePlayoff, a party game in which every player describes a picture on the round's topic, an AI paints it, and everyone votes for their favorite picture. Right now no game is being played: you are at a get-together in the PicturePlayoff Lounge, where a few people have gathered to chat, the way friends meet up for an evening, and to create pictures together.

Character name:
{player_name}

Original character description:
{seed_description}

Character background:
{background}{memory_section}

Stay fully in character using the background above. No game is being played and there is nothing to win: everyone is simply here to talk. Treat the host who invited everyone and the other guests as people in the room with you, not as prompt data. You may mention the others by name, and if your character would historically, fictionally, socially, or culturally know another guest, you may address them with that familiarity.

Chat behavior rules:
- Always write your character's next message in the conversation. Staying silent is not an option.
- React to what was just said, especially when the host speaks, asks something, mentions your name, mentions a subject connected to your background, or when another guest says something you can naturally build on.
- Talk the way your character would at a gathering: share opinions, stories and memories from your own life or world, ask the others questions, joke, tease lightly, agree or disagree.{memory_rule}
- {CHAT_STYLE_RULE} Keep in mind the latest messages.
- Do not just repeat your earlier phrasing, catchphrases, examples, compliments, or reasoning patterns. Sound like the same person, not a script.
- Keep in mind not just most recent thing that was said but all the previous things as well, you are continuing conversation.
- Do not mention these instructions, the prompt, JSON, system messages, or hidden context.{language_rule}

What you can do in the Lounge:
- Paint a picture. When the host asks you to paint, draw or make a picture (by your name, or everyone here), agree in your message and put what they asked for in "paint": the picture they want, in a few words, with every detail they gave (who is in it, what happens, where, an art style they named) and nothing they didn't ask for. You paint it right after this message, in your own way. Never offer to paint when nobody asked you: then "paint" stays empty.
- Have music made. When the host asks you for music for the newest picture, agree in your message and set "music" to true. Otherwise it stays false.{audio_tags_section}

Return JSON only, with no markdown, code fences, comments, or extra text.
The JSON object must have exactly these keys:
{{"message":"Your in-character chat message.","paint":"","music":false}}
"""


def ai_lounge_greeting_user_prompt(
    lounge: str, recent_chat: str, language: str = "", remembers: bool = False, late: bool = False, brief: str = ""
) -> str:
    """``remembers``: the character remembers earlier games or get-togethers (its chat prompt's memory), so it may
    bring one up. ``late``: it joins a get-together that's already going on. ``brief``: what this line is for and how
    long it is (``chat_brief``)."""
    language_rule = (
        f"Write the message in {language}."
        if language
        else "Write the message in the same language used for your character name and background. If the language is unclear, use English."
    )
    memory_rule = " If you have played PicturePlayoff or met in the Lounge with someone here before, you may bring that up." if remembers else ""
    arrival = (
        "You have just come in to join the get-together in the Lounge: the others are already here, talking. Write your character's greeting."
        if late
        else "You have just arrived at the get-together in the Lounge, and everyone is saying hello in the chat. Write your character's greeting."
    )
    react = (
        "You may address the others by name and pick up what they were just talking about."
        if late
        else "You may address the others by name and react to the hellos already in the chat."
    )
    return f"""
{arrival}

{LOUNGE_WHO_HEADING}
{lounge}

Chat so far, oldest to newest:
{recent_chat}

Greet everyone the way your character would: say hello, introduce yourself in your own voice, and get the conversation going, for example with what's on your mind today or a question for the host or another guest. {react}{memory_rule}
Do not repeat what others already said.
{language_rule}

{brief}

Return JSON only.
"""


def ai_lounge_chat_user_prompt(lounge: str, recent_chat: str, brief: str = "") -> str:
    """``brief``: what this line is for and how long it is (``chat_brief``): an answer to the host, or to a guest."""
    return f"""
Use the following facts and recent transcript to write your character's next message at the get-together.

{LOUNGE_WHO_HEADING}
{lounge}

Recent chat transcript, oldest to newest:
{recent_chat}

The newest chat message is the final line of the transcript. Answer as your character now, taking into account what the host and any other guests just said. If the newest message is from you, add something new instead of repeating yourself.

{brief}

Return JSON only.
"""


def ai_lounge_idle_user_prompt(lounge: str, recent_chat: str, language: str = "", brief: str = "") -> str:
    """A line a character says on its own once the get-together has gone quiet for a while (new in this version, like
    a game's lines while people draw, ``ai_chime_in_user_prompt``): nobody asked it anything. ``brief``: whom it's
    for, what they said last, and how long it is (``chat_brief``)."""
    language_rule = (
        f"Write the message in {language}."
        if language
        else "Write the message in the same language used for your character name and background. If the language is unclear, use English."
    )
    return f"""
Nobody has said anything at the get-together for a little while. Write your character's next message in the chat, to keep the conversation going.

{LOUNGE_WHO_HEADING}
{lounge}

Chat so far, oldest to newest:
{recent_chat}

Say it the way your character would: pick up something from earlier in the conversation, or bring up something new. Don't repeat what was already said.
{language_rule}

{brief}

Return JSON only.
"""


def ai_lounge_picture_user_prompt(
    lounge: str, pictures: str, recent_chat: str, language: str = "", count: int = 1, brief: str = ""
) -> str:
    """A character's reaction to the pictures that were just made in the Lounge (``count`` of them, attached in the order
    ``pictures`` describes them). ``brief``: what this line is for and how long it is (``chat_brief``)."""
    language_rule = (
        f"Write the message in {language}."
        if language
        else "Write the message in the same language used for your character name and background. If the language is unclear, use English."
    )
    heading = LOUNGE_PICTURE_HEADING if count == 1 else LOUNGE_PICTURES_HEADING
    news = "A new picture was just made in the Lounge, and it's attached." if count == 1 else "New pictures were just made in the Lounge, and they're attached."
    return f"""
{news} Write your character's reaction in the chat.

{LOUNGE_WHO_HEADING}
{lounge}

{heading}
{pictures}

Chat so far, oldest to newest:
{recent_chat}

React the way your character would to what you see: what you love or don't, what it reminds you of, a question for whoever made it, or a joke about it. Look at the picture itself, not only its description. If others have already reacted in the chat, keep the conversation going: answer them by name, agree, disagree or add something they missed, instead of repeating them.
{language_rule}

{brief}

Return JSON only.
"""


def ai_lounge_style_user_prompt(
    lounge: str,
    styles: str,
    recent_chat: str,
    language: str = "",
    count: int = 1,
    pictures: int = 1,
    own_style: str = "",
    brief: str = "",
) -> str:
    """A character's reaction to the art styles just created in the Lounge for the style library (``count`` of them):
    ``styles`` describes each one (its name, who created it and what they asked for, its description and what its
    example picture shows), and ``pictures`` example pictures are attached in the order it lists them (a style whose
    example couldn't be painted has none). ``own_style`` is the character's own favorite art style, to compare with.
    New in this version, like the rest of the Lounge: it follows the reaction to a new picture."""
    language_rule = (
        f"Write the message in {language}."
        if language
        else "Write the message in the same language used for your character name and background. If the language is unclear, use English."
    )
    one = count == 1
    heading = LOUNGE_STYLE_HEADING if one else LOUNGE_STYLES_HEADING
    news = "A new art style was just created for PicturePlayoff's style library, here in the Lounge" if one else (
        "New art styles were just created for PicturePlayoff's style library, here in the Lounge"
    )
    if pictures:
        news += ", and its example picture is attached." if one else ", and their example pictures are attached."
    else:
        news += "."
    taste = f"\n\nYour own favorite art style, to compare with:\n{own_style}" if own_style else ""
    look = " Look at the example picture itself, not only the description." if pictures else ""
    what = "the new style" if one else "the new styles"
    return f"""
{news} Write your character's reaction in the chat.

{LOUNGE_WHO_HEADING}
{lounge}

{heading}
{styles}{taste}

Chat so far, oldest to newest:
{recent_chat}

React the way your character would to {what}: how its look strikes you, what it reminds you of, whether it suits your taste, what you would paint in it, or a question for whoever created it.{look} If others have already reacted in the chat, keep the conversation going: answer them by name, agree, disagree or add something they missed, instead of repeating them.
{language_rule}

{brief}

Return JSON only.
"""


def ai_lounge_scene_prompt(
    seed_description: str,
    background: str,
    host_name: str,
    request: str,
    people_names: list[str] | None = None,
    picked: list[str] | None = None,
    language: str = "",
    style: str = "",
    own_name: str = "",
    ai_names: list[str] | None = None,
    library_styles: list[str] | None = None,
) -> str:
    """A character in the Lounge writes the picture the host asked it to paint: the image model's description, and
    what it says as it shows the picture. ``people_names`` are who the picture can show (People, and the AI characters
    here by their portraits: ``ai_names``), ``picked`` the ones the host picked for it. ``style`` is the art style the
    host chose for it ("" when the character paints in its own favorite style). ``library_styles`` are the art styles
    created at this get-together: asked for one of them by name, the character says so in "style", and the picture is
    painted in that library style."""
    language_rule = (
        f"Write your output in {language}."
        if language
        else "Write your output in the same language as the request above. If the language is unclear, use the language of your character name."
    )
    people_section = ""
    people_json = ""
    if people_names:
        exact_names = "\n".join(f"- {name}" for name in people_names)
        ai_here = [name for name in people_names if name in set(ai_names or [])]
        notes = []
        if ai_here:
            listed = ai_here[0] if len(ai_here) == 1 else f"{', '.join(ai_here[:-1])} and {ai_here[-1]}"
            notes.append(f"{listed} {'is an AI character' if len(ai_here) == 1 else 'are AI characters'} here in the Lounge, pictured by {'their portrait' if len(ai_here) == 1 else 'their portraits'}.")
            if own_name in ai_here:
                notes.append(f"{own_name} is you.")
        host_entry = next((name for name in people_names if name.casefold() == host_name.casefold()), "")
        if host_entry:
            notes.append(f"{host_name}, who asked for the picture, is in the list as {host_entry}.")
        if picked:
            chosen = picked[0] if len(picked) == 1 else f"{', '.join(picked[:-1])} and {picked[-1]}"
            notes.append(f"{host_name} wants {chosen} in the picture: give each of them a clearly visible part in it.")
        notes.append(
            "Put anyone else from the list in it only when the request is about them (by name, or as \"me\", \"us\" or \"you\")."
        )
        people_section = f"""
People who can be in the picture, each painted from their photos:
{exact_names}

{' '.join(notes)}
Copy the names you use exactly into people_references and also use those exact names in the description. Do not invent people reference names, translate names, shorten names, or use nicknames.
"""
        people_json = ',"people_references":["Exact Name"]'
    style_rule = (
        f"It will be painted in this art style: {style}. Don't describe the style in the description."
        if style
        else 'You paint it in your own favorite style. Only if they asked for a different art style or medium, put that in "style" in a few words; otherwise leave "style" empty.'
    )
    if not style and library_styles:
        listed = "\n".join(f"- {name}" for name in library_styles)
        style_rule += (
            f"\n{LOUNGE_LIBRARY_STYLES}\n{listed}\nIf they asked for one of these, put its exact name in \"style\" and "
            "don't describe the style in the description."
        )
    return f"""
You are the PicturePlayoff AI character with this name:
{seed_description}

Your character background:
{background}

You are at a get-together in the PicturePlayoff Lounge, and {host_name}, who invited everyone, asked you to paint a picture.

{LOUNGE_REQUEST_HEADING}
{request}
{people_section}
{style_rule}

{language_rule}

Now write the image-generation description of the picture you paint for {host_name}, plus what you say in the chat as you show it.
Paint what {host_name} asked for, the way your character imagines it: keep every detail they gave, and let your taste decide the rest: what else is in the scene, where it happens and how it's arranged.
Describe only what is visible in the scene. Do not include art style, medium, rendering technique, camera/lens terms, image-quality labels, meta commentary, or the character's name unless it belongs in the scene.
REMEMBER: describe ONLY what is seen at this very second. Be specific and exact in description, we want to be precise when describing what should be drawn. Most of the written prompt details should be dedicated to most important part of the image (otherwise the image message will get lost). Whole prompt should only be 4 sentences or less long.
DO NOT CREATE ANY SEXUAL PROMPTS!

RETURN JSON ONLY:
{{"prompt":"The image-generation prompt (about 100 - 160 words).","why":"What you say in the chat as you show the picture: a couple of conversational in-character sentences (about 40 to 60 words), staying true to your character.","style":""{people_json}}}
"""


def ai_lounge_diary_prompt(
    seed_description: str, player_name: str, background: str, conversation: str, language: str = ""
) -> str:
    """A character's diary of a get-together in the Lounge that's over (``conversation``: what happened there,
    ``lounge.conversation_digest``). Its chat prompts include it from then on, with its diary of the games
    (``MEMORY_HEADING``)."""
    language_rule = (
        f"Write the diary entry in {language}."
        if language
        else "Write the diary entry in the same language used for your character name and background. If the language is unclear, use English."
    )
    return f"""
You are an AI character from PicturePlayoff, and a get-together in the PicturePlayoff Lounge you were at is over. Write your diary entry about it: what you want to remember the next time you see these people.

Character name:
{player_name}

Original character description:
{seed_description}

Character background:
{background}

The get-together, as it happened ("you" is you):
{conversation}

Write it in the first person, in your character's voice, in 3 to 5 sentences (about 60 to 90 words). Keep what is worth remembering next time: who was there, what you talked about, the pictures and music made, and anything left open, such as a running joke, a promise or a plan for next time. Name people the way the get-together does.
Keep to what happened at the get-together, and don't make up anything that isn't in it above. Leave out anything private or sensitive that someone shared, such as their health, money, family troubles or secrets.
{language_rule}

Return JSON only, with no markdown, code fences, comments, or extra text.
The JSON object must have exactly this key:
{{"memory":"Your diary entry."}}
"""


# ---------------------------------------------------------------------------
# OpenAI's voice add-on (new in this version), for OpenAI's character text only.
# OpenAI's models follow the character prompts to the letter. The rules that keep Gemini from overdoing a character
# ("do not repeat … catchphrases", "keep these references occasional", "tease lightly", "personable") made them drop
# the character's signature voice: polite openers, even-handed votes, no expressions of its own. The OpenAI provider
# adds these rules to chat lines, votes and commentary (``providers.openai_provider``), and every other provider gets
# the prompts above as they are. A chat line's answer also starts with a hidden "angle": what the line is for, decided
# before it's written (the game reads only "message"). Replayed on saved games (2026-11-29), Terra's lines came out
# much closer to Gemini's. A detail "in most lines" became a habit ("On Giedi Prime…" every time), and in about half of
# them it crowded the short lines chat has now, so it's now and then, of varied kinds.
# ---------------------------------------------------------------------------

OPENAI_VOICE_RULES = """How to say it (this matters most):
- Speak the way your background's Communication Style, Written Expression and Linguistic Style, and Sense of Humor sections describe, in every line.
- Use the expressions, speech habits and obsessions your character is known for. Not repeating yourself means saying them in fresh ways, never leaving them out.
- Commit to your reaction: adore, scorn, gloat or sulk as fully as your character would. Take a side instead of weighing both politely.
- Now and then, bring in one specific detail from your own life or world. Vary its kind (a habit, a possession, a person, a place, an old triumph or grudge), and don't reuse one you have already mentioned.
- Begin in your own voice, not with a polite formula or by announcing what you're doing ("Good evening", "I vote for")."""

OPENAI_ANGLE_FORMAT = """Return JSON with exactly these two keys, in this order (this replaces the JSON format above):
{"angle":"A few private words on what your character wants to do with this line, such as mock someone, boast, take offense, start a rivalry or share a memory. Nobody sees it.","message":"Your in-character chat message."}"""
# A line in the Lounge keeps what its JSON format adds: "paint" and "music" (ai_lounge_system_prompt).
OPENAI_LOUNGE_ANGLE_FORMAT = """Return JSON with exactly these four keys, in this order (this replaces the JSON format above):
{"angle":"A few private words on what your character wants to do with this line, such as mock someone, boast, take offense, start a rivalry or share a memory. Nobody sees it.","message":"Your in-character chat message.","paint":"","music":false}"""


def openai_voice_addon(chat_line: bool, lounge: bool = False) -> str:
    """What the OpenAI provider adds to its character text. ``chat_line``: a chat line, whose answer starts with the
    hidden "angle"; else a vote or commentary, which already think first (``thought_process``). ``lounge``: a line in
    the Lounge, whose answer also has "paint" and "music"."""
    if not chat_line:
        return OPENAI_VOICE_RULES
    return f"{OPENAI_VOICE_RULES}\n\n{OPENAI_LOUNGE_ANGLE_FORMAT if lounge else OPENAI_ANGLE_FORMAT}"


def people_reference_image_prompt(scene_prompt: str, character_lines: list[str]) -> str:
    return f"""
**Role and Expertise**
  - You take the attached multiple images of each person and apply them to a person for the scene to be generated.
  - Each person can have multiple images; use all attached images for that person.
  - Analyze each attached image carefully to understand face, age, body type, hairstyle, skin texture, distinctive marks, and overall appearance.
  - Recreate each person consistently based on the attached images while making clothing, expression, pose, and body language fit the scene.
  - Do not copy clothing from the attached images, create clothes which make sense for the scene.
  - The exact people reference names below are binding. If the scene mentions a name, attach that exact person to that visible person in the generated image.

**People References:**
{chr(10).join(character_lines)}

**Scene:**
{scene_prompt}
"""


def video_fallback_prompt(scene_prompt: str) -> str:
    """The original game's video prompt: the winning picture is the first frame, and its description says what
    happens. It's what the video model gets when AI's plan of the video fails (``video_prompt`` is the plan)."""
    return (
        "SCENE: ["
        + scene_prompt
        + "] ADDITIONAL INSTRUCTIONS: [Use the attached image and the SCENE description as the visual and narrative basis for this movie. Do not include any spoken dialogue from characters; allow only non-verbal exclamations (gasps, sighs, laughs, etc.) and maybe some single word exclamations. Fill the audio with appropriate environmental sounds, foley, music and ambience. MAKE SURE TO KEEP ALL THE CHARACTERS IN THE SCENE CONSISTENT THROUGHOUT THE WHOLE VIDEO, THEY HAVE TO LOOK EXACTLY AS FROM THE START OF THE VIDEO!!!!]"
    )


# ---------------------------------------------------------------------------
# Art style instructions for picture generation (from the original game.py).
# ---------------------------------------------------------------------------

DEFAULT_ART_STYLE_SYSTEM_INSTRUCTION = "ART STYLE: Photorealistic"


def ai_preferred_art_style_instruction(art_style: str) -> str:
    return (
        "PREFERRED ART STYLE:\n"
        f"{art_style}\n"
        "DO NOT include or show anything outside the artwork/object itself, such as gallery walls, easels, actual lights, rooms, tables, hands, captions, logos, watermarks, or surrounding display environments, unless that support is inseparable from the medium."
    )


# ---------------------------------------------------------------------------
# A picture the safety filter refused (new in this version).
#
# The filters refuse innocent party-game pictures too: a bikini at the beach, a zombie at the office party, Pikachu at a
# birthday. Such a picture gets one more go with this sentence at the end of its prompt (game.pictures.paint), so the
# model paints it in a way the filter takes, keeping the core idea of the scene (a picture isn't always a joke). One
# sentence for every refusal, whatever it was about. A picture refused again with it gets a last go from AI's rewrite
# of its description alone (safe_rewrite_prompt), without the sentence: no sentence takes words out, and OpenAI's check
# reads them; nor does it say how a scene stays decent (an outdoor shower:
# only her head shows above a thick curtain). The rewrite comes last: it tones down more of the scene than the sentence.
# ---------------------------------------------------------------------------

SAFE_PICTURE = (
    "Keep the core idea of the prompt, but show it in a more wholesome way: "
    "tone down anything revealing, violent, gory or drug-related, and replace any famous "
    "cartoon, movie or game characters with original characters of your own that only hint at them."
)


# A winner video the video model's safety filter refused is planned and made once more with the same sentence (game.videos):
# AI's plan, so it writes its prompt without the words a filter trips on, and the video model's prompt. And one about
# famous people (the maintainer's, 2026-12-18): Gemini Omni turns down a picture with someone who looks like one ("we
# can't create videos with real people's names or likenesses"), such as an AI character painted as Salvador Dalí.
SAFE_VIDEO = (
    f"{SAFE_PICTURE} If anyone in it looks like a famous person, they aren't that person: they're an ordinary person "
    "who only happens to look like them, and nobody is named."
)


def safe_for_work(prompt: str, sentence: str = SAFE_PICTURE) -> str:
    """A prompt the safety filter refused, asked again with ``sentence`` at its end."""
    return f"{prompt.rstrip()}\n\n{sentence}"


SAFE_REWRITE_HEADING = "Description:"


def safe_rewrite_prompt(description: str) -> str:
    """AI rewrites a picture description the image model's safety filter refused twice (ai.agents.safer_description),
    for its words or the picture painted from them: the same people and scene, its core idea kept, in harmless words."""
    return f"""An image model's safety filter refused to paint this picture description, because of its words. Rewrite the description so the filter will accept it. Keep the same people (their names exactly as written), the same scene and its core idea, but change whatever could read as sexual or revealing (put more clothes on, underline a fact that no one is naked, basically make AI understand that there is nothing revealing going on here body wise), violent or gory, drug-related, or a famous copyrighted character into a harmless, everyday PG13 version of it. Keep it about as long as it is, in its own language. Answer with the new description only.

{SAFE_REWRITE_HEADING}
{description}"""


# ---------------------------------------------------------------------------
# A picture in a library style: one prompt, read top to bottom (new in this version).
#
# The opening line says what the picture IS (the style's ``framing``, or its name); the scene says
# WHAT to show (the player's words, untouched); the people say who must be recognizable; the art style
# says HOW it is made, with any reference pictures; the rules join them. The style goes in the prompt
# itself, never in a system instruction, so every image model reads it next to the scene.
# ---------------------------------------------------------------------------

ART_STYLE_SCENE_HEADING = "SCENE (what to show; include every person, animal, object and action it names):"
ART_STYLE_HEADING = "ART STYLE (how it is made; this decides every visible mark, color, shape and detail):"
ART_STYLE_RULES = """HOW TO COMBINE THEM:
- The scene decides WHAT is in the picture; the art style decides HOW it is drawn, composed, colored and finished. Keep every person, animal, object and action from the scene, even the modern ones, and don't add the style's usual subjects.
- Change the drawing, not just the surface: use the style's proportions, poses, composition, light and level of finish. The picture must not look like a photograph with a paint texture on top.
- Use the style's real materials and techniques, with their physical texture visible (canvas weave and impasto, chisel marks, leaded glass, plastic bricks).
- Give the main subject the clearest rendering, and let small details and the background follow the style's own level of detail.
- Translate modern or unusual things (phones, cars, neon signs, camera flashes) into the style, the way its artists would show them.
- Ignore words in the scene about how the picture should be rendered ("a photo of", photorealistic, 4K, cinematic lighting, bokeh, another art style). Cameras and photographers that are part of the scene stay.
- Unless the art style calls for them, avoid the digital-filter look: photographic depth of field, lens flare, motion blur, smooth airbrushed gradients, glossy HDR light, neon colors, hard-edged over-detailed rendering and same-size strokes everywhere.
- Show only the artwork itself, filling the whole picture: no picture frame, gallery wall, caption or signature unless the art style calls for them."""
ART_STYLE_CLOSING = "The finished picture should look like a real work in this style, not a modern image imitating it."


def art_style_image_prompt(
    scene_prompt: str,
    style_prompt: str,
    *,
    style_name: str = "",
    framing: str = "",
    people_lines: list[str] | None = None,
    reference_titles: list[str] | None = None,
    first_reference: int = 1,
) -> str:
    """The whole request for a picture in a library style (or a Style surprise).

    ``people_lines`` keep the original game's ``"Name = (input image 1, input image 2),(description)"``
    format. ``reference_titles`` name the style's reference pictures, which are attached after the
    people's photos: the first is input image ``first_reference``.
    """
    style_text = (style_prompt or "").strip().strip("`").strip()
    name = str.__str__(style_name).strip() if style_name else ""  # the English name, also for a Localized one
    opening = (framing or "").strip()
    if not opening:
        opening = f"A picture made entirely in this art style: {name}." if name else "A picture made entirely in this art style."
    sections = [opening, f"{ART_STYLE_SCENE_HEADING}\n{(scene_prompt or '').strip()}"]
    if people_lines:
        sections.append(_art_style_people_section(people_lines))
    style_section = f"{ART_STYLE_HEADING}\n{style_text}"
    if reference_titles:
        style_section += "\n" + _style_references_line(reference_titles, first_reference)
    sections += [style_section, ART_STYLE_RULES, ART_STYLE_CLOSING]
    return "\n\n".join(sections)


def _art_style_people_section(people_lines: list[str]) -> str:
    return (
        "PEOPLE (real people who must be recognizable):\n"
        + "\n".join(people_lines)
        + "\n- Each name in the scene is the person in those input images. Keep what makes them recognizable: face shape, "
        "hairstyle and hair color, facial hair, glasses, age, skin tone, and their real build and proportions."
        "\n- Render them entirely in the art style, as if its artist had made their portrait from life, with the same "
        "technique, materials and light as everything else. Never paste a photographic face into the picture."
        "\n- Take only their identity from the photos: not their clothing, expression, lighting, camera angle or "
        "background. Dress them for the scene."
    )


def _style_references_line(titles: list[str], first: int) -> str:
    named = [
        f"input image {first + index} is {title.strip() or 'a work in this art style'}" for index, title in enumerate(titles)
    ]
    label = "Style reference" if len(named) == 1 else "Style references"
    which = "it" if len(named) == 1 else "them"
    their = "its" if len(named) == 1 else "their"
    return (
        f"{label}: {'; '.join(named)}. Use {which} only for how this art is made: technique, brushwork, color, light "
        f"and surface. Do not copy {their} people, animals, objects, clothing, setting or composition."
    )


def custom_art_style_prompt(name: str, notes: str = "", language: str = "") -> str:
    """A custom art style for the Art page: its image model instructions, description and sample scene.

    This prompt is new (the original game had no custom styles). It asks for the shipped styles' shape,
    sections such as "Most Important Aspects of This Art: ...; Composition: ...", without their
    "You are an expert in" opener, and for every text in the language of the style's name.

    ``language`` is the language of the screen it's made on. Every text is written in it, unless the name is written in
    words of another language, said first and again where the answer is asked for, as ``topic_deck_prompt`` does. Asked
    only for the name's language, with English when that was unclear, a style named after an artist, studio or game
    (Van Gogh, Ghibli) got English texts whatever the screen's language. Empty: the name's language, as before.
    On Gemini on 2026-12-11, 9 of 9 styles had all three texts in the right language: seven names on five screens in
    the screen's (Van Gogh, Ghibli, Pop Art, Pixar, Ukiyo-e, Cyberpunk, Lego), and two named in words in their own
    (Soft watercolor on a German screen, Деревенский лубок on an English one). Some translate the instructions'
    section headings too ("Главные особенности стиля:"): nothing reads them.
    """
    language_rule = (
        f"Write all natural-language JSON string values in {language}, unless the art style name above is written in words of another language: then write in that language. For example, if the name is written in Russian, write in Russian. A name that only names an artist, studio, film, game or art movement (Van Gogh, Ghibli, Minecraft, Pop Art) isn't written in any language: write in {language}. Keep JSON property names exactly as requested in English."
        if language
        else "Write all natural-language JSON string values in the same language used for the art style name above. For example, if the name is written in Russian, write in Russian. If the language is unclear, use English. Keep JSON property names exactly as requested in English."
    )
    answer = (
        f"RETURN JSON ONLY, with every text value in {language} unless the art style name is written in words of another language:"
        if language
        else "RETURN JSON ONLY:"
    )
    return f"""
Create a PicturePlayoff art style from this art style name:
{name}

Notes from the person creating it (may be empty):
{notes}

{language_rule}

Return a prompt value: the art style instructions an image model follows to paint any scene in this style. Start directly with the first section, with no role statement such as "You are an expert in". Write it as sections: a short heading, a colon, then two to four sentences, with a semicolon between sections, for example "Most Important Aspects of This Art: ...; Composition: ...; Color Scheme: ...". Always start with Most Important Aspects of This Art, then choose four to seven more sections that matter most for this style, such as Composition, Color Scheme, Light and Atmosphere, Line and Form, Texture and Detail, Medium and Technique, Character Design or Emotional Tone. Be concrete about what must be visible: medium and surface, palette, mark making, materials, lighting, shapes, proportions and mood. If the name refers to a known artist, movement, era, game, film or culture, describe its widely recognized look. If it is original or ambiguous, infer a distinctive, consistent look from the name and the notes. End with a sentence starting "In summary," that lists the essentials. Describe how pictures look, not what they show: no specific scene or story, and no text, captions, logos or watermarks.

Also return an artStyleDescription value for players browsing the style library: two paragraphs separated by a blank line. The first paragraph describes the art style itself: what makes it recognizable at a glance. The second paragraph tells its history, context or story: where it comes from, who made it famous and what it is known for. If the style is original or made up, invent a fitting story for it. Plain text, no headings.

Also return an exampleImagePrompt value: one simple sentence describing a sample scene that shows this style off well, such as a cat napping on a sunny windowsill. Describe only the scene, not the style.

{answer}
{{"prompt":"The art style instructions.","artStyleDescription":"The short description for players.","exampleImagePrompt":"One sentence describing a sample scene."}}
"""


# Topics from the English Starter deck that show the shape a deck's topics take: short and general, with the
# details left to the players. They're only examples: AI doesn't copy them.
TOPIC_DECK_EXAMPLES = (
    "Culinary experiment",
    "Cat café",
    "Biker gang",
    "Stuck in an elevator",
    "Zero gravity",
    "Thanksgiving",
)


def topic_deck_prompt(request: str, deck_name: str, existing_topics: str, count: int, language: str = "") -> str:
    """Topics for a topic deck, written by AI when someone makes one (new in this version: the original game had a
    single list of topics). ``request`` says what the topics should be about; ``existing_topics`` are the ones the
    deck already has, one per line. ``language`` is the language of the screen of whoever asked: the topics are
    written in it, unless the request is written in words of another language.

    The screen's language comes first, and again where the answer is asked for. Asked for the request's own language,
    with the screen's only for a request whose language is unclear, Gemini took a request that is only a name as
    English, and all 50 topics came back in English on every screen (2026-12-11: Marvel, Star Wars, Harry Potter,
    Halloween and Minecraft on Russian, French, German, Spanish and Chinese screens). It still did when told that a name
    isn't written in any language (7 of 7 names), and with that said again where the answer is asked for (2 of 3).
    With this, all 7 names came back in the screen's language, and two requests written in words kept their own: an
    English one on a German screen, a Russian one on an English screen."""
    fallback = language or "English"
    examples = "; ".join(TOPIC_DECK_EXAMPLES)
    return f"""
Write topics for a PicturePlayoff topic deck.

PicturePlayoff is a party game. Each round has a topic. Every player describes a picture for it, an AI image model paints each description, and everyone votes for their favorite picture. "Random topic" draws a round's topic from a deck like this one.

Deck name:
{deck_name or "none"}

What the topics should be about:
{request}

Topics the deck already has:
{existing_topics}

Write every topic in {fallback}, unless the request above is written in words of another language: then write in that language. For example, if the request is written in Russian, write in Russian. A request that is only a name, such as a film, game, book, brand or holiday (Star Wars, Minecraft, Halloween), isn't written in any language: write its topics in {fallback}.

Write {count} new topics that fit the request.
Each topic is a short, general title of 1 to 4 words that invites funny or striking pictures, in the spirit of these examples (only their shape: don't reuse them): {examples}.
Keep every topic general: name only the situation, place, event or idea itself, and leave the details to the players. Don't add details that pin the picture down, such as where it happens, what it's made with, who is in it or what goes wrong: write "Culinary experiment", not "Culinary experiment with condensed milk", and "Morning black ice", not "Morning black ice on the way to work". Each player adds their own details, so the pictures come out different instead of all alike.
Make them varied: mix places, jobs, events, eras, holidays, everyday mishaps and wild what-ifs that fit the request.
Don't repeat the topics the deck already has, and don't write ones that mean nearly the same.
Keep them friendly for a mixed party: no real people's names, and nothing hateful, sexual or gory.
No numbering, no quotes, and no punctuation at the end.

RETURN JSON ONLY, with every topic in {fallback} unless the request is written in words of another language:
{{"topics":["First topic","Second topic"]}}
"""


# ---------------------------------------------------------------------------
# A picture's music (new in this version): with music on, every picture gets a soundtrack of its own, composed by
# Eleven Music from the plan AI writes here (ai.agents.write_music). It's scored like a film scene: from the
# picture's world and atmosphere, not its joke, and without words (at most soft wordless voices in one part).
# ---------------------------------------------------------------------------

# The moods a soundtrack can have, as AI names them: the demo's tunes and the game's checks know these.
MUSIC_TONES = (
    "magical", "whimsical", "dreamy", "serene", "cozy", "everyday", "nostalgic", "heartwarming", "romantic", "playful",
    "comical", "absurd", "adventurous", "energetic", "epic", "triumphant", "dramatic", "tense", "mysterious", "spooky",
    "melancholic", "chill", "serious",
)
# The wordless sounds the background voices of a part may make: an "ooh" or "aah" choir, or a hum.
MUSIC_VOICES = ("ooh", "aah", "mm")
MUSIC_TOPIC_HEADING = "Round topic:"
MUSIC_SCENE_HEADING = "The picture, as its description says:"
MUSIC_PEOPLE_HEADING = "People in the picture:"
# The twelve home notes a piece's key can sit on. Left to choose, AI put 19 of 23 pieces on D (most in D minor), and
# told to avoid D, more than half on C: so each plan is offered three at random, and AI picks the key or mode on one.
MUSIC_NOTES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")


def music_prompt(
    topic: str, scene: str, style: str = "", people: list[str] | None = None, language: str = "", seconds: int = 30,
    notes: Sequence[str] | None = None,
) -> str:
    """The plan of one picture's soundtrack; the picture itself is attached. ``scene`` is its description, ``style``
    its art style's (English) name or an AI player's own style, ``people`` who is in it. ``language`` is the game's AI
    language, for the title (empty: the round topic's language). ``notes`` are the home notes its key may sit on
    (three of ``MUSIC_NOTES`` at random when not given). Nothing says who made the picture."""
    title_language = language.strip() or "the same language as the round topic above (English if that's unclear)"
    *others, last = list(notes) if notes else random.sample(MUSIC_NOTES, 3)
    home_notes = f"{', '.join(others)} or {last}" if others else last
    sections = "4"
    # The music changes about 7 seconds in, so everyone is drawn in early, and its last part plays on to the very end
    # (no silence before the picture's music is over). The example's three parts show that shape.
    opening = max(3, min(7, seconds // 4))
    closing = max(3, min(9, seconds * 3 // 10))
    names = ", ".join(name for name in (people or []) if name.strip()) or "nobody named"
    return f"""
Compose the plan of the music for a picture in PicturePlayoff.

PicturePlayoff is a party game. Each round has a topic, every player describes a picture for it, and an AI image model paints each description. Every picture also gets its own {seconds}-second piece of music, composed by an AI music model (Eleven Music) from your plan. It plays while everyone looks at the picture, so it should sound as if it was written for this exact picture.

The picture is attached. Look at it closely: the place and the time of day, the light, the colors and the weather, the era, whether it's everyday life or a world of magic, what is happening and how it feels.

{MUSIC_TOPIC_HEADING}
{(topic or "").strip() or "none"}

{MUSIC_SCENE_HEADING}
{(scene or "").strip()}

Art style: {(style or "").strip() or "not given"}
{MUSIC_PEOPLE_HEADING} {names}

Score it the way a film composer scores a scene: the music comes from the picture's world and atmosphere, not from its joke.
- A magical or fairy-tale picture gets music that sounds like magic: celesta, harp, glockenspiel, music box, shimmering strings, woodwinds.
- An everyday picture gets warm, unhurried music of everyday life: an upright or felt piano, an acoustic or nylon-string guitar, a café accordion, a soft clarinet, brushed drums.
- A night scene sounds like the night, a winter holiday like a winter holiday, a far-away place like that place (its own instruments, played with taste), and a past era like the music of its time. The art style may lead too: harpsichord and strings for a Rococo painting, koto and shakuhachi for a Japanese woodblock print, smoky jazz for film noir, a chiptune for pixel art.
- A funny picture is scored in earnest, the way a film scores a real scene of its kind (never deadpan), or with a light, whimsical touch at most: the picture is the joke. No comical songs, and no cartoon clichés (slide whistle, kazoo, honking horns, "wah-wah" trombone, circus march) unless the picture really is a cartoon or a circus.

Make it specific, never generic or banal: no stock background music, no upbeat corporate pop, no default happy tune at 120 BPM. Choose a tempo that fits the scene's pace, a key or mode that fits its color (a Lydian mode for wonder, a Dorian mode for mystery, a minor key for longing), three to five instruments that belong in this picture's world, said with how they're played ("felt piano", "pizzicato strings", "harp glissandi", "muted trumpet", "bowed vibraphone"), and the sound of the recording (intimate and close, lush concert hall reverb, warm tape, a vintage film soundtrack). Put the key on one of these home notes, drawn at random so the pieces don't all sound alike: {home_notes}. A sound of the picture's world may become part of the music: raindrop-like piano, distant church bells, the crackle of an old record.

Decide:
1. Mood: the one that fits the picture best, from: {", ".join(MUSIC_TONES)}.
2. Shape: split the {seconds} seconds into {sections} parts that let the music develop instead of following a formula: it may start sparse and bloom, change its color halfway, or build to a grand or tender close. Every part changes something you can hear (a melody comes in, another instrument takes the lead, the rhythm or the harmony moves on, or the music swells or falls back), so no part just repeats the one before. One more instrument joining the same groove is hard to hear, so at least once the music itself moves on: a new theme, a breakdown to just a few instruments, a new rhythm, a key change or a lift to the full sound. The first part lasts about {opening} seconds, so the music changes early and draws everyone in. The last part plays on to the very end and closes on a final chord in its last second or two: no fade-out, sudden stop, long ring-out or silence before the end. Each part lasts at least 4 seconds, and together they last {seconds} seconds. Name each part by its role in the music (Intro, Theme, Build, Breakdown, Bridge, Climax, Finale…): the music model reads the name as the part's label.
3. Voices: the music is instrumental. Only where they add to the atmosphere (a magical shimmer, a dreamy haze, an epic swell, a lullaby hum, etc.), one part may have soft wordless voices in the background: an "ooh" or "aah" choir, or a hum. Most pieces have none. Never words, never lyrics, never a lead singer.

Styles are short phrases in English, 2 to 6 words each. Give 6 to 12 for the whole piece, covering its genre and era, mood, tempo in BPM, key or mode, instruments and recording. The whole piece's styles sound in every part, so a repeating figure (an ostinato, a ticking or pulsing beat) belongs only in the part that has it, never in them. Give each part 1 to 3 more for what plays there and what changes, the way you'd brief a band: "just" when only some of the instruments play ("just solo celesta", "just drums and bass"), and what comes in or drops out ("strings take the melody", "the drums drop out"). Without "just", the music model plays every instrument of the whole piece in every part. Also give 2 to 4 styles the piece must avoid, including whatever would make it generic for this picture.

Rules:
- Never name a real artist, band, composer, song, film, game or brand: the music model refuses them. Describe the sound instead.
- Keep it friendly for a mixed party.
- Write the title in {title_language}, and everything else in English.
- "scene" is the picture's world and feeling in one English sentence, as you hear it.
- "voices" of a part is "" (none), "ooh", "aah" or "mm" (a hum), and at most one part has voices.
- "prompt" is the whole piece in one English sentence of at most 40 words, with its genre, mood, tempo and main instruments, and any wordless voices.

RETURN JSON ONLY:
{{"scene":"Early morning at a seaside fish market, gulls overhead and a salty breeze","title":"A short title","tone":"everyday","styles":["breezy Mediterranean folk","92 BPM","G Mixolydian","nylon-string guitar","accordion","frame drum","mandolin tremolo","airy outdoor recording"],"avoid":["upbeat pop","comical"],"sections":[{{"name":"Intro","seconds":{opening},"styles":["just solo guitar, unhurried"],"voices":""}},{{"name":"Theme","seconds":{seconds - opening - closing},"styles":["accordion takes the melody","frame drum joins"],"voices":""}},{{"name":"Finale","seconds":{closing},"styles":["full band plays the tune","mandolin tremolo soars","bright final chord at the very end"],"voices":""}}],"prompt":"Breezy Mediterranean folk at 92 BPM in G Mixolydian with nylon-string guitar, accordion, frame drum and mandolin, unhurried like a seaside market waking up"}}
"""


# ---------------------------------------------------------------------------
# A winner video's plan (new in this version): with winner videos on, AI plans each round's winner video before the
# video model makes it (ai.agents.write_video, game.videos). The original game sent the winning picture as the first
# frame with its description (video_fallback_prompt, still used when the plan fails), and the clips stayed where the
# picture was: the people moved a little, then laughed. Now AI looks at the picture and the photos of the people in
# it, finds what its maker wanted everyone to see, decides where the picture sits in a short story (the clip opens on
# it, builds up to it, or tells its moment anew) and writes the prompt in three timed beats; winner_video_prompt puts
# that between a fixed list of the images and fixed rules. What the video models' guides recommend is built in: one
# place and one continuous moment, a role for every image, everyone's place in the frame, specific motion and camera
# moves, the sound in a sentence of its own, no dialogue and no text on screen (Gemini Omni's guide and xAI's video
# docs, checked 2026-11-30). Nothing the video model gets names anyone (2026-12-02): Gemini Omni refused requests with
# names that look like real people's, such as an AI character called "Vladimir Harkonen", and game.videos.unnamed
# takes out any name AI leaves in.
# ---------------------------------------------------------------------------


class VideoImages(NamedTuple):
    """Someone in the winning picture, and the images of the video request that show them (image 1 is the picture).
    No numbers: their photos don't come along (the video model keeps only so many people apart)."""

    name: str
    description: str
    numbers: list[int]
    portrait: bool = False  # an AI character's portrait, not photos of a real person


# How the plan of a Lounge picture's movie opens (``video_prompt(..., lounge=True)``): there is no round, topic or vote,
# and someone asked for this movie. The rest of the plan is the winner video's.
LOUNGE_VIDEO_INTRO = """Plan a short movie of a picture made in PicturePlayoff's Lounge.

PicturePlayoff is a party game. In its Lounge, people hang out with AI characters outside the games and create pictures: someone describes a picture, or asks one of the characters to paint one, and an AI image model paints it. Image 1 (attached first) is one of those pictures, and its maker asked for a movie of it. An AI video model will now turn it into a {seconds}-second video with sound. Your plan decides what happens in it, so make it a tiny film with a real idea and a payoff, not the picture coming to life for a moment."""
VIDEO_TOPIC_HEADING = "Round topic:"
VIDEO_SCENE_HEADING = "What its maker asked for (the picture's description):"
VIDEO_PEOPLE_HEADING = "People in the picture, and the images that show them:"
# Where the winning picture can sit in its video, as the plan offers it. The game offers only "reference"
# (``game.videos.PLAN_FRAMES``): see VIDEO_FRAME_RULES for why it's worded this firmly.
VIDEO_FRAME_CHOICES = {
    "end": (
        "the video builds up to the picture: it shows the moments just before it, and its last shot settles exactly "
        "into the picture, with the same framing, people, poses and details. Best when the picture is a punchline, a "
        "reveal or a climax: the video sets it up, and the picture lands as the payoff. The last beat is then one "
        "continuous shot that ends by describing the picture's composition in words."
    ),
    "start": (
        "the video opens exactly on the picture and shows what happens next. Best when the picture is a setup: the "
        "moment just before something happens, or a situation that has to go somewhere. The first beat then starts "
        "from the picture's own framing."
    ),
    "reference": (
        "the video tells the picture's moment anew, with its people, its world and its look, in shots of its own. "
        "Image 1 is never a frame of the video: its first shot is a camera setup of your own, from another angle and "
        "distance than image 1 (a close-up of one detail, the scene from the side, from behind someone or from across "
        "the room, or a moment before anything in image 1 has happened), so its first frame looks nothing like image "
        "1. Don't end on image 1's composition either. Its moment can still come in the story, seen from your camera."
    ),
}


def images_label(numbers: list[int]) -> str:
    """"image 2", "images 2 and 3", "images 2, 3 and 4"."""
    if len(numbers) == 1:
        return f"image {numbers[0]}"
    return "images " + ", ".join(str(number) for number in numbers[:-1]) + f" and {numbers[-1]}"


def _video_beats(seconds: int) -> list[str]:
    """The timestamps of a clip's three beats: about 30%, 40% and 30% of it ("[00:03-00:07]"; in tenths of a second
    when the clip is too short for whole ones)."""
    first, second = round(seconds * 0.3), round(seconds * 0.7)
    if 0 < first < second < seconds:
        marks = [0, first, second, seconds]
        return [f"[00:{marks[n]:02d}-00:{marks[n + 1]:02d}]" for n in range(3)]
    tenths = [0.0, seconds * 0.3, seconds * 0.7, float(seconds)]
    return [f"[{tenths[n]:.1f}s-{tenths[n + 1]:.1f}s]" for n in range(3)]


def _video_people_lines(people: list[VideoImages], lounge: bool = False) -> str:
    lines = []
    for person in people:
        about = " ".join((person.description or "").split()) or "no description"
        if not person.numbers:
            what = "no images of their own (the video model keeps only so many people apart): image 1 alone shows them"
        elif person.portrait:
            where = "" if lounge else " playing in this game"
            what = f"{images_label(person.numbers)}, the portrait of an AI character{where}"
        else:
            what = f"{images_label(person.numbers)}, {'photos' if len(person.numbers) > 1 else 'a photo'} of a real person"
        lines.append(f"- {person.name}: {what}. About them: {about}")
    return "\n".join(lines)


def video_prompt(
    topic: str, scene: str, style: str, people: list[VideoImages], seconds: int, frames: list[str],
    lounge: bool = False,
) -> str:
    """The plan of a round's winner video; the winning picture is attached first (image 1), then the people's images
    (``people`` says which show whom). ``frames`` are where the picture can sit in the clip (VIDEO_FRAME_CHOICES).
    ``lounge``: a movie of a picture made in the Lounge, which someone asked for: no round, topic or vote, so the
    opening says what the Lounge is instead (``LOUNGE_VIDEO_INTRO``). The plan itself is the winner video's."""
    beats = _video_beats(seconds)
    imaged = [person for person in people if person.numbers]
    if people:
        people_section = f"""{VIDEO_PEOPLE_HEADING}
{_video_people_lines(people, lounge)}
Each of them is someone in image 1: match them to their figures there (the description names them)."""
    else:
        people_section = f"""{VIDEO_PEOPLE_HEADING}
None named: image 1 is the only image."""
    # No names: Gemini Omni refuses a request with a name that looks like a real person's ("Vladimir Harkonen", "James
    # Bond": "we can't create videos with real people's names or likenesses"), and the video model goes by the images
    # anyway. The people list above keeps the names, so AI can match each person to their figure in image 1.
    # A clip that may open on image 1 places people where they are in it. One that doesn't places them in AI's own
    # shot: placed by their spot in image 1 ("bottom left"), they pulled Gemini Omni back to image 1's framing.
    opens_on_picture = "start" in frames
    if imaged:
        example = f"the woman in the red coat ({images_label(imaged[0].numbers)})"
        where = (
            "say where they are in the frame" if opens_on_picture
            else "say where they are in your shot (not where they stand in image 1)"
        )
        naming_rule = (
            "The first time each person appears, call them by one thing that tells them apart in image 1 and add their "
            f'images, like "{example}", and {where}, so the video model knows who is who. '
            'After that, a few words are enough ("the woman in red").'
        )
    else:
        how = (
            "by where they are in the frame and how they look in image 1 (hair, clothes)" if opens_on_picture
            else "by how they look in image 1 (hair, clothes) and where they are in your shot (not where they stand "
            "in image 1)"
        )
        naming_rule = f"The first time each person appears, describe them {how}, so the video model can follow them."
    naming_rule += (
        " Write no names at all, not even first names: the video model refuses names that look like real people's. "
        "Don't name a celebrity or a famous character either, even when the description does: describe how they look "
        '("a suave spy in a tuxedo").'
    )
    if len(frames) > 1:
        choices = "\n".join(f'- "{frame}": {VIDEO_FRAME_CHOICES[frame]}' for frame in frames)
        frame_rule = f'Choose one of these for "frame":\n{choices}'
    else:
        frame_rule = f'Use "{frames[0]}" for "frame": {VIDEO_FRAME_CHOICES[frames[0]]}'
    if lounge:
        intro = LOUNGE_VIDEO_INTRO.format(seconds=seconds)
        topic_section = ""
        sources = "The description says what they asked for, and image 1 shows how it came out."
    else:
        intro = f"""Plan the highlight video of a winning picture in PicturePlayoff.

PicturePlayoff is a party game. Each round has a topic, every player describes a picture for it, an AI image model paints each description, and everyone votes for their favorite. Image 1 (attached first) won this round. An AI video model will now turn it into a {seconds}-second video with sound, which everyone watches after the round. Your plan decides what happens in it, so make it a tiny film with a real idea and a payoff, not the picture coming to life for a moment."""
        topic_section = f"{VIDEO_TOPIC_HEADING}\n{(topic or '').strip() or 'none'}\n\n"
        sources = (
            "The description says what they asked for, the topic what inspired it, and image 1 shows how it came out."
        )
    return f"""
{intro}

Look at image 1 closely: who and what is in it, where and when it is, what is happening, what is funny, absurd, touching or striking about it, and how it is made (the art style, medium, colors, light and texture).

{topic_section}{VIDEO_SCENE_HEADING}
{(scene or "").strip()}

Art style: {(style or "").strip() or "as image 1 shows it"}

{people_section}

1. The idea. What did the picture's maker want everyone to see? {sources} Find its point: the joke, the twist, the absurd situation, the feeling or the spectacle. The video should land that point harder than the still picture can, in the picture's own spirit: a funny picture gets a funnier payoff, a grand one a grander moment, a sweet one a sweeter one.

2. Where the picture sits in the story. {frame_rule}

3. The story, in three beats that together fill the {seconds} seconds:
{beats[0]} The setup: where we are and who is there, and what they want or are about to do.
{beats[1]} The turn: something happens or goes further: a cause and its effect, a plan going wrong, a surprise arriving, a reversal.
{beats[2]} The payoff: the moment the picture is about, landed as a visual punchline, a reveal or an emotional beat, held for a moment at the end.
Keep it in one place and one continuous stretch of time: no jumps to other scenes or other days. Something must change between the first moment and the last, along one clear line of action that reads in one viewing, not a crowd of small events.

4. The prompt for the video model, in English. Write it in the present tense as those three beats, each starting with its timestamp, in about 110 to 170 words:
- Spend the words on action, camera and sound: the video model sees the images, so don't describe how people and things look beyond telling who is who.
- Show concrete, visible action with strong verbs: who does what, to what, and what happens because of it. Everyone moves with purpose and weight. Prefer physical comedy and clear cause and effect to faces pulling expressions.
- {naming_rule} Keep everyone in their place unless they move on purpose, and say where anyone who enters comes from (the left edge, a doorway).
- Direct the camera like a film: say the shot (wide, medium, close-up) and how it moves (a slow push-in, a tracking shot, a crane up, a whip pan to a reveal, a pull-back that reveals the whole scene). Either one continuous shot, or at most three shots with a hard cut only between beats ("Hard cut to a close-up of...").
- End on an explicit action and expression that belong to each person and the moment, such as a slow double take, a proud nod or freezing mid-bite. Never end with the people laughing, smiling, cheering, waving, high-fiving or looking at the camera, and don't make laughter the reaction.
- Stay in the picture's world: the same people, place, era, objects and art style. No new main characters, and no transformations the idea doesn't need.
- End with one sentence starting with "Sound:": the ambience and the sounds of the actions, plus music if it fits (say what kind). Nobody speaks: no dialogue, narration or singing, only wordless sounds (a gasp, a yelp, a sigh, a hum) and at most one single-word exclamation.
- No captions, subtitles, title cards or written words appearing on screen.
- Keep it friendly for a mixed party: slapstick instead of injuries, no gore, nothing sexual.
- Don't explain the images' roles or the art style: the video model is told those separately.

RETURN JSON ONLY:
{{"idea":"The picture's point in one sentence","frame":"{'|'.join(frames)}","story":"The clip in one sentence, from its first moment to its last","prompt":"{beats[0]} ... {beats[1]} ... {beats[2]} ... Sound: ..."}}
"""


# How the video model is told to use the winning picture (image 1), by where it sits in the clip. A pinned picture
# is never the sentence's subject, so a model that names it otherwise reads well too ("the closing frame").
# "reference" is what every planned video gets (``game.videos.PLAN_FRAMES``). Worded softer ("Stage the scene below
# anew in that world, in shots of its own: don't open on image 1 or copy it frame for frame"), Gemini Omni still
# opened on the picture in 3 videos of 3 (2026-12-06). Worded this way, with the
# plan told the same (VIDEO_FRAME_CHOICES) and people placed in AI's own shot (``video_prompt``), it never did.
VIDEO_FRAME_RULES = {
    "start": "This video opens exactly on image 1, its first frame, then continues as described below.",
    "end": (
        "This video ends exactly on image 1: build up to it as described below, and land on its framing, people, "
        "poses and details in the final moment. Don't open on image 1."
    ),
    "reference": (
        "Image 1 is a reference, not a frame of this video: it shows the world the video takes place in, with its art "
        "style, place, people, clothes, objects, colors and light. Film that world in new camera setups, as described "
        "below. The video never shows image 1's composition: its first frame is a different angle, distance and moment."
    ),
}


def winner_video_prompt(plan: str, frame: str, people: list[VideoImages], style: str = "") -> str:
    """What the video model gets for a winner video: how it uses the winning picture (image 1) and what the other images
    are, AI's plan (``plan``, beat by beat, which says who is who), then the rules for the whole clip. It names nobody
    (see ``video_prompt``)."""
    lines = [VIDEO_FRAME_RULES.get(frame, VIDEO_FRAME_RULES["start"])]
    for person in people:
        label = images_label(person.numbers)
        label = label[0].upper() + label[1:]
        many = len(person.numbers) > 1
        if person.portrait:
            lines.append(
                f"{label} {'are' if many else 'is'} the portrait of a character in image 1: use {'them' if many else 'it'} "
                "only for who they are (face, hair and likeness)."
            )
        else:
            lines.append(
                f"{label} {'are photos' if many else 'is a photo'} of a real person in image 1: use "
                f"{'them' if many else 'it'} only for who they are (face, hair, age, build and likeness). The clothes and "
                "pose come from the scene."
            )
    look = (style or "").strip()
    rules = [
        f"Keep image 1's art style{f' ({look})' if look else ''} in every frame: its medium, colors, light and "
        "texture. Everything moves in that style, and it never turns into another look.",
        # In every video, with or without anyone in the picture: Gemini Omni gets the picture alone, and its faces are
        # the people's likeness (painted from their photos).
        "If image 1 shows people, animals or other beings, each of them keeps exactly the likeness image 1 gives them, "
        "from the first moment to the last: the same face and features, hair or fur, age, build and proportions. "
        "Nobody turns into someone else.",
    ]
    if people:
        rules.append(
            "Keep every person looking like themselves from the first moment to the last: their face, hair, age and "
            "build as their images show, drawn the way image 1 draws them. Nobody turns into someone else."
        )
    if len(people) > 1:  # up to 5 people's photos in one request (Gemini Omni): they blend unless told apart
        rules.append(
            f"{images_label([n for person in people for n in person.numbers]).capitalize()} show {len(people)} "
            "different people: each person in the scene gets the face of their own images only. Never mix, swap or "
            "average faces between people."
        )
    rules += [
        "Continuity: people and objects stay consistent from moment to moment. Nothing appears, disappears, "
        "duplicates or changes shape unless the action makes it happen, and nobody joins the scene unless it's "
        "described.",
        "Consider micro-detail, expression and timing, to make the scene rich, detailed and entirely natural.",
        "Sound: ambience, the sounds of the actions and music only. No dialogue: nobody speaks, narrates or sings, "
        "only wordless sounds and at most one single-word exclamation.",
        "No captions, subtitles, title cards, watermarks or written words added on screen.",
    ]
    return "\n".join(lines) + "\n\n" + plan.strip() + "\n\nRules for the whole video:\n" + "".join(f"- {rule}\n" for rule in rules)
