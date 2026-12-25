"""Offline demo mode: placeholder pictures, voices, music and canned AI text, no API keys needed.

Useful to try the game flow, to develop the UI without spending money, and
for the automated tests. Pictures are abstract poster cards drawn with
Pillow; AI characters pick topics, write ideas, vote and chat from a small
script of lines, and murmur them aloud without words. With music on, every
picture gets a little chiptune of its own, faster or slower and in a major or
a minor key by its mood, now and then with a soft hum under it.
"""

from __future__ import annotations

import functools
import hashlib
import io
import json
import math
import random
import re
import sys
import threading
import time
import uuid
import wave
from array import array
from collections.abc import Callable, Mapping
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..ai.audio_tags import LAUGH, without_tags
from ..content import prompts
from .base import ImageInput, ImageProvider, MusicIdea, MusicProvider, ProviderError, TextProvider, VoiceProvider

SettingGetter = Callable[[str], Any]

DEMO_TOPICS = [
    "A picnic on a planet with two suns",
    "The world's most dramatic bake sale",
    "Dinosaurs running a coffee shop",
    "A heist at the museum of lost socks",
    "Grandparents at a robot dance battle",
    "A lighthouse keeper's strangest night",
    "Cats ruling a tiny medieval kingdom",
    "The last bus home through a fairy forest",
    "A wedding on a floating island",
    "Superheroes doing their laundry",
]

# What the demo writes for a new topic deck: each pattern takes what the deck should be about.
DECK_PATTERNS = [
    "{x} on the moon", "{x} at a royal wedding", "{x} in the Stone Age", "{x} under the sea", "{x} gone wrong",
    "{x} at the North Pole", "{x} in a haunted house", "A museum of {x}", "{x} on a rainy Monday",
    "{x} at a kids' birthday party", "{x}, the musical", "{x} in ancient Rome", "Tiny {x}", "Giant {x}",
    "{x} at the beach", "{x} on a road trip", "{x} at the night market", "{x} in the year 3000",
    "{x} at the supermarket", "{x} on a cruise ship", "{x} at the Olympics", "{x} in a snow globe",
    "{x} on a first date", "{x} at the dentist", "{x} on the last day of school", "{x} in the jungle",
    "{x} at a talent show", "{x} in a cooking contest", "{x} at a rock concert", "{x} in a traffic jam",
    "{x} at the office party", "{x} in a fairy tale", "{x} on a desert island", "{x} at grandma's house",
    "{x} in a time machine", "{x} at the zoo", "{x} on a rollercoaster", "{x} at a job interview",
    "{x} in a spaceship", "{x} on Halloween night", "{x} at a fancy restaurant", "{x} in a library after dark",
    "{x} at a garage sale", "{x} at the car wash", "{x} in a wild west town", "{x} in a pirate ship",
    "{x} on a camping trip", "{x} at the hair salon", "{x} in a bubble bath", "{x} at a karaoke bar",
    "{x} at a science fair", "{x} on the red carpet", "{x} in a bakery", "{x} in a castle", "{x} at a yard party",
    "{x} on a farm", "{x} at an art gallery", "{x} on a train", "{x} at the airport", "{x} in the rain",
]

VOTE_LINES = [
    "That one made me laugh before I even understood it, and that is the whole game, isn't it?",
    "The colors pulled me in and the little details kept me there. Bold choice, and it paid off.",
    "It tells a story in one frame. The others are pretty, but this one has a plot twist.",
    "I can practically hear that picture. Loud, chaotic, perfect.",
    "Clean idea, clear focus, and a sense of humor. Easy pick for me.",
    "Everyone else drew the topic. This one drew the joke inside the topic.",
    "I kept coming back to it. That's my vote, no regrets.",
]

OBSERVER_LINES = [
    "From up here in the booth, I'd have backed that one: it reads instantly and still rewards a second look.",
    "If I had a vote, it would go to that bold, slightly unhinged composition. The rest played it safe.",
    "That picture has the best sense of timing of the round. The others feel a beat early or late.",
]

CHAT_LINES = [
    "Bold words. Let's see if your next picture backs them up.",
    "I'm saving my best idea for the final round, just so you know.",
    "Honestly, that last round was closer than the votes suggest.",
    "Whoever drew the giant sandwich: I see you, and I respect you.",
    "Strategy tip: make the judges laugh. Works every time.",
]

GREETING_LINES = [
    "Good evening, everyone! {name} here, and I've already cleared a spot on my shelf for the trophy.",
    "Hello, hello! {name} reporting for duty. May the best picture win, as long as it's mine.",
    "{name} has entered the arena. Warm up those imaginations, you're going to need them.",
    "Hi all! I'm {name}. I promise to be gracious when I win. Mostly.",
    "{name} here. I brought snacks and a very competitive spirit. Only one of those is for sharing.",
    "Greetings, fellow artists! {name} is ready to paint circles around all of you.",
    "Evening, everyone. {name} at your service, and at your expense, once the votes come in.",
]

RECAP_LINES = [
    "That last round was a rollercoaster. I did not see those votes coming.",
    "Fair play to the winner, that picture earned it. But the next round is mine.",
    "So close! One more vote and the scoreboard would look very different right now.",
    "I'm still thinking about that winning picture. The bar is officially high.",
    "The standings are getting interesting. Nobody is safe, least of all the leader.",
    "Agreed, mostly. My picture deserved at least one more vote, though. Just saying.",
    "Halfway to glory or halfway to disaster, I can't tell yet. Bring on the next topic!",
]

FINAL_LINES = [
    "What a game! Congratulations to our champion. I demand a rematch, obviously.",
    "Well played, everyone. Some of those pictures will haunt my dreams, in a good way.",
    "A worthy champion! I'll be studying that winning streak for weeks.",
    "That final scoreboard tells a story, and I'm not sure I like my chapter. Rematch?",
    "Bravo to the champion! Next game I'm bringing my secret weapon: better ideas.",
    "I'd like to thank the judges, the topics and my own stubbornness. What a night!",
    "Crowned fair and square. I'll be practicing my acceptance speech for next time.",
]

# A diary of a game that's over: {champion} is whoever was crowned (memory.game_digest's "Champion:" line).
DIARY_LINES = [
    "What a game! {champion} took the crown, and I already have ideas for the rematch.",
    "{champion} won it all this time. I'll remember that winning picture, and I'll be back to beat it.",
    "Another game in the books: {champion} was champion. My pictures deserved more votes, and next time they'll get them.",
    "I had fun tonight. {champion} was crowned, and I promised everyone a comeback.",
]
NO_CHAMPION = "nobody"

# The Lounge (lounge.py): a get-together with AI characters, outside the games.
LOUNGE_HELLO_LINES = [
    "Hello, everyone! {name} here. What a lovely idea to get together. What's everyone been up to?",
    "Evening, all! {name} has arrived, and I brought stories. Who wants to go first?",
    "Hi there! I'm {name}. I've been looking forward to a good chat all day.",
    "{name}, at your service. So, what are we talking about tonight?",
    "Greetings, friends! {name} here. Tell me something that made you smile this week.",
    "Well, hello! {name} reporting in. Is there tea, or do I have to rely on my charm?",
]

LOUNGE_LINES = [
    "That reminds me of something that happened to me once. Remind me to tell you the whole story.",
    "I couldn't agree more. Although, between us, I'd have done it a little differently.",
    "Now that is a question! Let me think about it for a second.",
    "Ha! You always know how to make me laugh. What happened next?",
    "Honestly, I've never thought of it that way. Tell me more.",
    "I have a strong opinion about this, and I'm sure you're all about to hear it.",
    "That sounds wonderful. Have you ever tried it yourself?",
]

LOUNGE_PAINT_LINES = [
    "A picture? With pleasure. Give me a minute with my brushes.",
    "Say no more, I know exactly how to paint that. Watch this.",
    "Oh, I've been waiting for someone to ask. One masterpiece, coming up!",
]

LOUNGE_MUSIC_LINES = [
    "Music for it? Leave that to me: it deserves a soundtrack.",
    "I can already hear the tune. Give me a moment.",
]

LOUNGE_PICTURE_LINES = [
    "Look at those colors! I'd hang that on my wall without a second thought.",
    "Now that is a picture with a story. Who's going to tell it?",
    "I keep finding new little details in it. Bravo!",
    "Bold, a little mad, and completely wonderful. More like this, please.",
    "It made me smile before I even understood what was going on in it.",
]

# A new art style created in the Lounge: {style} is its name.
LOUNGE_STYLE_LINES = [
    "{style}! I can already see a dozen pictures I'd paint in it. That example has real character.",
    "So this is {style}. Bold choice. I'm not sure it's my taste yet, but I can't stop looking at it.",
    "{style} has a look all of its own. Who's brave enough to paint the first picture in it?",
    "A brand-new style, and {style} at that. My own brushes are feeling a little jealous.",
]

# A line a character says on its own when the Lounge has gone quiet: to someone ({name}), about the pictures made
# there, or to everyone.
LOUNGE_IDLE_TO_LINES = [
    "{name}, you've gone quiet. What's on your mind?",
    "So, {name}: if you could paint anything tonight, what would it be?",
    "{name}, settle something for me: tea or coffee?",
    "I've been meaning to ask you, {name}: how do you spend a lazy Sunday?",
    "{name}, I still can't decide whether you were joking earlier.",
]
LOUNGE_IDLE_PICTURE_LINES = [
    "I can't stop looking at that last picture. Whose idea was it?",
    "Which picture from tonight would you hang above your fireplace?",
    "That picture from earlier still makes me smile.",
]
LOUNGE_IDLE_LINES = [
    "Well, this is cozy. Who has a story for us?",
    "It's gone quiet in here! Somebody say something outrageous.",
    "A question for everyone: what's the best thing that happened to you this week?",
    "I propose a toast: to good company and better pictures.",
]

LOUNGE_WHY_LINES = [
    "Here it is! I couldn't resist adding a little surprise in the corner. Do you see it?",
    "Done! It came out even better than I imagined. Be honest: do you love it?",
    "There you go. I painted it exactly the way I saw it in my head.",
]

LOUNGE_DIARY_LINES = [
    "A lovely evening in the Lounge with {people}. We talked for ages, and I'd gladly do it again.",
    "Spent time in the Lounge with {people} today. Good company, good pictures, and a few jokes I'll remember.",
    "The Lounge was lively today: {people} and I chatted and made pictures together. Next time I'm bringing better stories.",
]
# A request for a picture or for music, in the demo's lines (it understands the screens' languages).
PAINT_WORDS = re.compile(
    r"paint|draw|picture|image|нарису|картин|рисун|изобраз|peins|peindre|dessin|tableau|\bmalen\b|\bmal mir\b|zeichne|bild"
    r"|pinta|dibuja|cuadro|画",
    re.I,
)
MUSIC_WORDS = re.compile(r"music|song|tune|soundtrack|музык|песн|мелоди|musique|chanson|mélodie|musik|lied|melodie|música|canción|melodía|音乐|歌|曲", re.I)
EVERYONE_WORDS = re.compile(
    r"\b(?:everyone|everybody|all of you|each of you|you all)\b|\bвсе\b|\bвсех\b|каждый"
    r"|\b(?:tout le monde|vous tous|chacun)\b|\b(?:alle|jeder|zusammen)\b|\b(?:todos|todo el mundo)\b|大家|各位|你们",
    re.I,
)

# With AI voices on, the demo's lines read aloud get audio tags: the accent the rules give, then one of these.
DEMO_MOODS = ["[excited]", "[laughs]", "[chuckles]", "[mischievously]", "[sighs]", "[curious]", "[dramatically]"]
DEMO_ACCENTS = ["", "light Irish accent", "thick Scottish accent", "Southern American accent", "light French accent"]
ACCENT_RULE = re.compile(r"start (?:every message|your feedback) with (?:your accent tag, )?(\[[^\[\]]+\])", re.I)

PALETTES = [
    ("#0E1F52", "#FF5A5F", "#FFB71B", "#F2F6FF"),
    ("#13294B", "#4FC3FF", "#B57BFF", "#FFE15A"),
    ("#1B1036", "#FF5FB1", "#2FE0B8", "#F7F3E3"),
    ("#0B2F2A", "#A6E22E", "#FF8A3D", "#E9FFF7"),
    ("#2A0F1F", "#FF9EC7", "#7C9CFF", "#FFF4E6"),
    ("#1E1E3F", "#FFB71B", "#5EF0FF", "#FFFFFF"),
]


class _Deck:
    """Deals lines in shuffled order, so back-to-back picks don't repeat."""

    def __init__(self, lines: list[str]):
        self.lines = list(lines)
        self.queue: list[str] = []
        self.lock = threading.Lock()

    def draw(self) -> str:
        with self.lock:
            if not self.queue:
                self.queue = random.sample(self.lines, len(self.lines))
            return self.queue.pop()


# An AI player chiming in at a moment of the game (prompts.ai_chime_in_user_prompt), by the moment.
CHIME_LINES = {
    "topic": [
        "Ooh, good topic.",
        "Now that's a topic I can work with.",
        "Oh no. Oh yes. Oh no.",
        "Finally, something right up my street!",
        "Whoever picked this: bold move.",
    ],
    "waiting": [
        "Who's still working? No pressure. Lots of pressure.",
        "The suspense is unbearable.",
        "Take your time. I'm only aging.",
        "I can hear the brushes squeaking from here.",
        "Somebody's painting a masterpiece. Probably me.",
    ],
    "results": [
        "Well, that settles it!",
        "I demand a recount.",
        "Called it. Totally called it.",
        "The people have spoken, and they're wrong.",
        "Fair. Painful, but fair.",
    ],
}
# Which moment a chime-in's prompt is about, by the words of its situation (prompts.CHIME_SITUATIONS).
CHIME_MOMENTS = (("topic was just revealed", "topic"), ("results are in", "results"))
# The word cap a chat line's prompt gives (prompts.chat_brief, and the feedback of votes and commentary).
WORD_CAP = re.compile(r"at most (\d+) words")

VOTE_DECK = _Deck(VOTE_LINES)
OBSERVER_DECK = _Deck(OBSERVER_LINES)
CHAT_DECK = _Deck(CHAT_LINES)
CHIME_DECKS = {moment: _Deck(lines) for moment, lines in CHIME_LINES.items()}
GREETING_DECK = _Deck(GREETING_LINES)
RECAP_DECK = _Deck(RECAP_LINES)
FINAL_DECK = _Deck(FINAL_LINES)
DIARY_DECK = _Deck(DIARY_LINES)
LOUNGE_HELLO_DECK = _Deck(LOUNGE_HELLO_LINES)
LOUNGE_DECK = _Deck(LOUNGE_LINES)
LOUNGE_PAINT_DECK = _Deck(LOUNGE_PAINT_LINES)
LOUNGE_MUSIC_DECK = _Deck(LOUNGE_MUSIC_LINES)
LOUNGE_PICTURE_DECK = _Deck(LOUNGE_PICTURE_LINES)
LOUNGE_STYLE_DECK = _Deck(LOUNGE_STYLE_LINES)
LOUNGE_IDLE_TO_DECK = _Deck(LOUNGE_IDLE_TO_LINES)
LOUNGE_IDLE_PICTURE_DECK = _Deck(LOUNGE_IDLE_PICTURE_LINES)
LOUNGE_IDLE_DECK = _Deck(LOUNGE_IDLE_LINES)
LOUNGE_WHY_DECK = _Deck(LOUNGE_WHY_LINES)
LOUNGE_DIARY_DECK = _Deck(LOUNGE_DIARY_LINES)


def _rng(*parts: str) -> random.Random:
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return random.Random(int(digest[:16], 16))


def _extract(prompt: str, label: str) -> str:
    match = re.search(rf"{re.escape(label)}\s*\n(.+)", prompt)
    return match.group(1).strip() if match else ""


def _scene_text(prompt: str) -> str:
    """The scene of a picture in a library style (whose prompt opens with the style), else the whole prompt."""
    match = re.search(rf"^{re.escape(prompts.ART_STYLE_SCENE_HEADING)}\n(.+?)(?:\n\s*\n|\Z)", prompt, re.M | re.S)
    return match.group(1).strip() if match else prompt


def _fit(line: str, prompt: str) -> str:
    """A demo line kept within the word cap its prompt gives (chat lines are short now: ai.chatter)."""
    cap = WORD_CAP.search(prompt)
    words = line.split()
    if cap is None or len(words) <= int(cap.group(1)):
        return line
    return " ".join(words[: int(cap.group(1))]).rstrip(",;:-") + "…"


def _tagged(line: str, rules: str, prompt: str = "") -> str:
    """A demo line read aloud with audio tags, when its prompt asks for them (AI voices on): the accent tag the
    rules give, then a mood, or a laugh after the words, as the rules say. ``prompt``: the request, whose word cap
    the line keeps to."""
    line = _fit(line, prompt) if prompt else line
    if prompts.AUDIO_TAGS_HEADING not in rules:
        return line
    accent = ACCENT_RULE.search(rules)
    tag = accent.group(1) if accent else ""
    mood = random.choice(DEMO_MOODS)
    parts = (tag, line, mood) if LAUGH.search(mood) else (tag, mood, line)
    return " ".join(part for part in parts if part)


class DemoTextProvider(TextProvider):
    id = "demo"
    label = "Demo (offline)"

    def __init__(self, setting: SettingGetter | None = None):
        self.setting = setting

    def _sleep(self, scale: float = 0.25) -> None:
        delay = float(self.setting("demo_delay_seconds")) if self.setting else 0.0
        if delay > 0:
            time.sleep(delay * scale * random.uniform(0.6, 1.4))

    def generate(
        self,
        prompt: str,
        *,
        images: list[ImageInput] | None = None,
        system: str | None = None,
        json_mode: bool = False,
        temperature: float | None = None,
        task: str = "",
        inputs: Mapping[str, str] | None = None,  # only a custom AI's prompt files use them
    ) -> str:
        self._sleep()
        handler = getattr(self, f"_task_{task}", None)
        if handler is None:
            return "This is demo text from PicturePlayoff's offline mode."
        return handler(prompt, system or "")

    # ------------------------------------------------------------------ tasks
    def _task_profile(self, prompt: str, _system: str) -> str:
        seed = _extract(prompt, "name:") or "Mystery Guest"
        name = seed.split(":", 1)[0].strip()
        rng = _rng(seed)
        traits = rng.sample(
            ["witty", "dramatic", "curious", "fearless", "nostalgic", "mischievous", "meticulous", "sunny"], 2
        )
        mediums = [
            "a gouache painting on thick cotton paper with visible brush strokes and a soft deckled edge",
            "a glossy 1970s instant photograph with warm color shifts and gentle grain",
            "a chunky linocut print in three inks on textured off-white paper",
            "a clean, vivid digital illustration with bold shapes and crisp edges",
            "a stained glass panel with leaded lines and light glowing through jewel tones",
        ]
        background = (
            f"{name} is best known as a {traits[0]} and {traits[1]} presence who turns every room into a stage.\n\n"
            f"{name} loves pictures with a clear joke or a twist hidden in the details, and prefers bold color to "
            "careful realism.\n\n"
            f"Socially, {name} teases friends warmly, celebrates other people's wins loudly, and never misses a "
            "chance to tell a story."
        )
        return json.dumps(
            {
                "background": background,
                "portrait": f"{name}, smiling with confidence, wearing something unmistakably theirs, simple bright backdrop.",
                "art_style": rng.choice(mediums),
            }
        )

    def _task_character_edit(self, prompt: str, _system: str) -> str:
        """The profile as it was, with the change someone asked for worked in: a new paragraph, the portrait's mood
        and, when there is one, the description."""
        found = re.search(
            rf"{re.escape(prompts.CHARACTER_PROFILE_HEADING)}\n(\{{.*?\n\}})\n", prompt, re.S
        )
        current = json.loads(found.group(1)) if found else {}
        asked = re.search(rf"{re.escape(prompts.CHARACTER_CHANGE_HEADING)}\n///\n(.+?)\n///", prompt, re.S)
        change = " ".join((asked.group(1) if asked else "a little different").split()).rstrip(".")
        description = current.get("description", "")
        return json.dumps(
            {
                "description": f"{description}, now {change}" if description else "",
                "background": f"{current.get('background', '')}\n\nThese days the change everyone notices: {change}.".strip(),
                "portrait": f"{current.get('portrait', '')} Their look says it too: {change}.".strip(),
                "art_style": current.get("art_style", "") or "a clean, vivid digital illustration with bold shapes",
            }
        )

    def _task_character_summary(self, prompt: str, _system: str) -> str:
        """The character in one sentence: what the demo's profile says it's best known as, else something general."""
        known = re.search(r"is best known as an? (.+?)\.", prompt)
        summary = f"A {known.group(1)}." if known else "A character with strong opinions and a story for every picture."
        return json.dumps({"summary": summary[0].upper() + summary[1:]})

    def _task_art_style(self, prompt: str, _system: str) -> str:
        name = _extract(prompt, "art style name:") or "Mystery style"
        rng = _rng(name)
        palette = rng.choice(["soft pastels", "bold primaries", "moody blues and golds", "warm earth tones"])
        medium = rng.choice(["gouache on thick paper", "chunky linocut prints", "glossy clay models", "neon-lit 3D renders"])
        scene = rng.choice(["A cat napping on a sunny windowsill", "A lighthouse on a stormy night", "A picnic in a park"])
        return json.dumps(
            {
                "prompt": (
                    f"Most Important Aspects of This Art: {name} pictures look like {medium}, with a clear, "
                    f"playful mood; Color Scheme: {palette}, used in big confident areas; Composition: one strong "
                    "subject, simple background, generous empty space; Texture and Detail: visible surface texture "
                    f"and hand-made imperfections. In summary, {name} means {medium} in {palette}."
                ),
                "artStyleDescription": (
                    f"{name} is a demo style: {medium} in {palette}, with one bold subject on a simple background.\n\n"
                    f"The offline mode made it up a moment ago, so its whole history is this sentence: no museum has "
                    f"heard of {name} yet."
                ),
                "exampleImagePrompt": scene,
            }
        )

    def _task_voice_prompt(self, prompt: str, _system: str) -> str:
        found = re.search(r"Name and background of the character:\n///\n(.+)", prompt)
        name = found.group(1).strip() if found else "Mystery Guest"
        accent = _rng(name, "accent").choice(DEMO_ACCENTS)
        return json.dumps(
            {
                "gender": "neutral",
                "age": "adult, in their 30s",
                "language": "English",
                "accent": accent,
                "foreign_accent": accent or "light English accent",
                "voice_prompt": (
                    "Native English. Adult, in their 30s. Perfect audio quality. Persona: a playful game show regular. "
                    "Emotion: warm, playful, lively. A warm, expressive voice with playful energy, speaking at a "
                    "lively pace."
                ),
            }
        )

    def _task_topic(self, prompt: str, _system: str) -> str:
        previous = _extract(prompt, "Previous topics:").lower()
        options = [topic for topic in DEMO_TOPICS if topic.lower() not in previous] or DEMO_TOPICS
        return random.choice(options)

    def _task_deck_topics(self, prompt: str, _system: str) -> str:
        about = _extract(prompt, "What the topics should be about:") or "Surprises"
        about = about[:60].strip()
        count = re.search(r"Write (\d+) new topics", prompt)
        listed = prompt.split("Topics the deck already has:", 1)[-1].split("Write every topic", 1)[0].lower()
        had = {line.strip() for line in listed.splitlines() if line.strip()}
        topics = [pattern.format(x=about) for pattern in DECK_PATTERNS]
        topics = [topic[0].upper() + topic[1:] for topic in topics if topic.lower() not in had]
        _rng(about).shuffle(topics)
        return json.dumps({"topics": topics[: int(count.group(1)) if count else 50]})

    def _task_scene(self, prompt: str, _system: str) -> str:
        topic = _extract(prompt, "Round topic:") or "a surprise"
        seed = _extract(prompt, "name:")
        rng = _rng(seed, topic, str(time.time()))
        subject = rng.choice(
            ["a tiny astronaut", "a very serious goose", "two rival chefs", "a sleepy dragon", "a marching band of frogs"]
        )
        setting = rng.choice(["at golden hour", "under neon rain", "on a windy cliff", "in a crowded market"])
        people = []
        names_block = re.search(re.escape(prompts.AI_CAST_HEADING) + r"\n((?:- .+\n?)+)", prompt)
        if names_block:  # people references are on: the game picked who is in the picture, and they all are
            people = [line[2:].strip() for line in names_block.group(1).splitlines() if line.startswith("- ")]
        who = "".join(f"{name} and " for name in people)
        if prompts.ROAST_RULES in prompt or prompts.COMEDY_RULES in prompt:  # Humorous: a joke, owned in the explanation
            names = " and ".join(people) or "The proudest guest at the party"
            target = people[0] if people else "everyone"
            gag = rng.choice(
                [
                    "proudly presenting a disaster as a masterpiece",
                    "hiding the evidence one second too late",
                    "taking a tiny job far too seriously",
                    "dressed for the wrong party entirely",
                    "losing an argument to a houseplant",
                ]
            )
            return json.dumps(
                {
                    "prompt": f"{names}, caught {gag}, inspired by '{topic}'. One small sign spells out the joke, "
                    f"and everyone else in the room is trying not to laugh.",
                    "why": f"Sorry, {target}: '{topic}' made me do it. You'll laugh about it tomorrow. Probably.",
                }
            )
        return json.dumps(
            {
                "prompt": f"{who}{subject} {setting}, inspired by '{topic}'. The main subject fills the center of the frame, "
                f"with one surprising detail in the foreground.",
                "why": f"'{topic}' instantly made me think of {subject}. If it doesn't make you smile, check your pulse.",
            }
        )

    def _pick_submission(self, prompt: str) -> dict[str, str]:
        """A picture on the ballot at random, named both ways, as a judge names its pick."""
        ballot = re.findall(r"submission_id=([\w-]+)(?: image_file=(\w+))?", prompt)
        submission_id, image_file = random.choice(ballot) if ballot else ("", "")
        return {"image_file": image_file, "submission_id": submission_id}

    def _task_vote(self, prompt: str, _system: str) -> str:
        return json.dumps(
            {
                "thought_process": "Demo mode picks at random, but with conviction.",
                "feedback": _tagged(VOTE_DECK.draw(), prompt, prompt),
                **self._pick_submission(prompt),
            }
        )

    def _task_observe(self, prompt: str, _system: str) -> str:
        return json.dumps(
            {
                "thought_process": "Demo commentary.",
                "feedback": _tagged(OBSERVER_DECK.draw(), prompt, prompt),
                **self._pick_submission(prompt),
            }
        )

    def _task_chat(self, prompt: str, system: str) -> str:
        return json.dumps({"message": _tagged(CHAT_DECK.draw(), system, prompt)})

    def _task_greeting(self, prompt: str, system: str) -> str:
        name = _extract(system, "Character name:") or "your rival"
        return json.dumps({"message": _tagged(GREETING_DECK.draw().format(name=name), system, prompt)})

    def _task_recap(self, prompt: str, system: str) -> str:
        return json.dumps({"message": _tagged(RECAP_DECK.draw(), system, prompt)})

    def _task_final(self, prompt: str, system: str) -> str:
        return json.dumps({"message": _tagged(FINAL_DECK.draw(), system, prompt)})

    def _task_chime_in(self, prompt: str, system: str) -> str:
        moment = next((moment for words, moment in CHIME_MOMENTS if words in prompt), "waiting")
        return json.dumps({"message": _tagged(CHIME_DECKS[moment].draw(), system, prompt)})

    def _task_memory(self, prompt: str, _system: str) -> str:
        champion = re.search(r"^Champions?: (.+)$", prompt, re.M)
        crowned = re.sub(r" \([^)]*\)", "", champion.group(1)).strip() if champion else NO_CHAMPION  # no "(Human)"
        return json.dumps({"memory": DIARY_DECK.draw().format(champion=crowned)})

    # The Lounge. A line agrees to paint when the host's newest message asks for a picture, naming this character or
    # everyone, or nobody (then the first one to answer paints it); music the same way.
    def _task_lounge_hello(self, prompt: str, system: str) -> str:
        name = _extract(system, "Character name:") or "a friend"
        line = LOUNGE_HELLO_DECK.draw().format(name=name)
        return json.dumps({"message": _tagged(line, system, prompt), "paint": "", "music": False})

    def _task_lounge_chat(self, prompt: str, system: str) -> str:
        name = _extract(system, "Character name:")
        transcript = prompt.split("oldest to newest:", 1)[-1].split("\n\nThe newest chat message", 1)[0].strip()
        lines = transcript.splitlines()
        said = [(index, match) for index, line in enumerate(lines) if (match := re.match(r"^(.+?) \(Host\): (.*)$", line))]
        asked = ""
        if said:
            index, host = said[-1]
            words = host.group(2)
            guests = re.findall(r"^- (.+?)(?::| \(AI character)", prompt.split("Recent chat transcript", 1)[0], re.M)
            named = [guest for guest in guests if guest.casefold() in words.casefold()]
            first = index == len(lines) - 1  # nobody answered it yet
            if (name and name.casefold() in words.casefold()) or EVERYONE_WORDS.search(words) or (not named and first):
                asked = words
        if asked and PAINT_WORDS.search(asked):
            line = _tagged(LOUNGE_PAINT_DECK.draw(), system, prompt)
            return json.dumps({"message": line, "paint": asked[:200], "music": False})
        if asked and MUSIC_WORDS.search(asked):
            return json.dumps({"message": _tagged(LOUNGE_MUSIC_DECK.draw(), system, prompt), "paint": "", "music": True})
        return json.dumps({"message": _tagged(LOUNGE_DECK.draw(), system, prompt), "paint": "", "music": False})

    def _task_lounge_picture(self, prompt: str, system: str) -> str:
        return json.dumps({"message": _tagged(LOUNGE_PICTURE_DECK.draw(), system, prompt), "paint": "", "music": False})

    def _task_lounge_style(self, prompt: str, system: str) -> str:
        style = re.search(r"^(?:Name|Art style 1): (.+)$", prompt, re.M)
        line = LOUNGE_STYLE_DECK.draw().format(style=style.group(1).strip() if style else "This style")
        return json.dumps({"message": _tagged(line, system, prompt), "paint": "", "music": False})

    def _task_lounge_idle(self, prompt: str, system: str) -> str:
        """A line said on its own when it's quiet: to whoever its brief names, about the pictures, or to everyone."""
        to = re.search(r"^Your message now: say something to (.+?)\.(?: |$)", prompt, re.M)
        if to and to.group(1) != "everyone here":
            line = LOUNGE_IDLE_TO_DECK.draw().format(name=to.group(1))
        elif "one of the pictures made here" in prompt:
            line = LOUNGE_IDLE_PICTURE_DECK.draw()
        else:
            line = LOUNGE_IDLE_DECK.draw()
        return json.dumps({"message": _tagged(line, system, prompt), "paint": "", "music": False})

    def _task_lounge_scene(self, prompt: str, _system: str) -> str:
        request = _extract(prompt, prompts.LOUNGE_REQUEST_HEADING) or "a surprise"
        names_block = re.search(r"People who can be in the picture, each painted from their photos:\n((?:- .+\n?)+)", prompt)
        names = [line[2:].strip() for line in names_block.group(1).splitlines() if line.startswith("- ")] if names_block else []
        wanted = re.search(r" wants (.+?) in the picture", prompt)
        people = [name for name in names if name.casefold() in request.casefold() or (wanted and name in wanted.group(1))]
        who = f"{', '.join(people)} in " if people else ""
        # A style created at this get-together, asked for by name: its exact name, as the prompt asks.
        styles_block = re.search(re.escape(prompts.LOUNGE_LIBRARY_STYLES) + r"\n((?:- .+\n?)+)", prompt)
        styles = [line[2:].strip() for line in styles_block.group(1).splitlines() if line.startswith("- ")] if styles_block else []
        style = next((name for name in styles if name.casefold() in request.casefold()), "")
        return json.dumps(
            {
                "prompt": f"{who}{request}, painted with care: the main subject fills the center of the frame, with one "
                "surprising detail in the foreground.",
                "why": LOUNGE_WHY_DECK.draw(),
                "style": style,
                "people_references": people,
            }
        )

    def _task_lounge_diary(self, prompt: str, _system: str) -> str:
        there = re.search(r"^Who was there: (.+)$", prompt, re.M)
        people = re.sub(r" \([^)]*\)", "", there.group(1)).strip() if there else "friends"  # no "(Human)"
        return json.dumps({"memory": LOUNGE_DIARY_DECK.draw().format(people=people)})

    def _task_safe_rewrite(self, prompt: str, _system: str) -> str:
        """A description the safety filter refused, said again: the demo can't pick gentler words, so it keeps them
        and adds a calm line (only a refusal asks for this, and the demo's pictures are never refused)."""
        match = re.search(rf"{re.escape(prompts.SAFE_REWRITE_HEADING)}\n(.+)\Z", prompt, re.S)
        description = " ".join((match.group(1) if match else "").split()).rstrip(".") or "A calm, friendly scene"
        return f"{description}. Everyone is dressed for the occasion, and nobody gets hurt."

    def _task_music_prompt(self, prompt: str, _system: str) -> str:
        topic = _extract(prompt, prompts.MUSIC_TOPIC_HEADING) or "a surprise"
        scene = _extract(prompt, prompts.MUSIC_SCENE_HEADING)
        if topic == "none":  # a picture from the Lounge has no round topic: its first words name the tune
            topic = " ".join(scene.split()[:4]).rstrip(",.") or "a surprise"
        rng = _rng(topic, scene, str(time.time()))
        words = f"{topic} {scene}".lower()
        tone = next((mood for mood, keys in DEMO_MOODS_BY_WORD if any(key in words for key in keys)), None)
        tone = tone or rng.choice(("everyday", "whimsical", "cozy", "playful", "heartwarming"))
        sound = rng.choice(DEMO_SOUNDS[tone in DEMO_MINOR_TONES])
        voices = rng.choice(prompts.MUSIC_VOICES) if rng.random() < 0.3 else ""  # sparingly
        return json.dumps(
            {
                "scene": f"{topic}, as the picture shows it",
                "title": f"{topic}: a {tone} tune",
                "tone": tone,
                "styles": [sound, f"{tone} mood", "chiptune lead", f"{DEMO_TEMPOS.get(tone, 120)} BPM"],
                "avoid": ["upbeat pop"],
                "sections": [
                    {"name": "Opening", "seconds": 12, "styles": ["solo lead"], "voices": ""},
                    {"name": "Bloom", "seconds": 18, "styles": ["full band"], "voices": voices},
                ],
                "prompt": f"{sound.capitalize()} with a {tone} mood" + (f", a soft wordless {voices} under it" if voices else ""),
            }
        )

    def _task_video_prompt(self, prompt: str, _system: str) -> str:
        topic = _extract(prompt, prompts.VIDEO_TOPIC_HEADING) or "a surprise"
        frames = re.findall(r'^- "(\w+)": ', prompt, re.M) or re.findall(r'Use "(\w+)" for "frame"', prompt) or ["start"]
        beats = re.findall(r"^(\[[^\]\n]+\]) The (?:setup|turn|payoff)", prompt, re.M) or ["", "", ""]
        people = re.findall(r"^- ([^:\n]+): (images? \d+(?:(?:, | and )\d+)*)", prompt, re.M)
        # Nobody by name: the video model refuses names that look like real people's (prompts.video_prompt).
        who = " and ".join(f"the person from {images}" for _name, images in people) or "everyone in the picture"
        frame = random.choice(frames)
        return json.dumps(
            {
                "idea": f"{topic}, and what it leads to",
                "frame": frame,
                "story": f"{who} get ready, something unexpected happens, and the picture's moment lands",
                "prompt": " ".join(
                    (
                        f"{beats[0]} Wide shot: {who} get ready in the picture's world, about to begin.",
                        f"{beats[1]} The camera pushes in as something unexpected happens and {who} react.",
                        f"{beats[2]} A pull-back reveals the whole scene as the picture's moment lands; hold for a beat.",
                        "Sound: the ambience of the place, the sounds of the action and a short music sting at the end.",
                    )
                ),
            }
        )


class DemoImageProvider(ImageProvider):
    id = "demo"
    label = "Demo (offline)"

    def __init__(self, setting: SettingGetter | None = None):
        self.setting = setting

    @property
    def max_references(self) -> int:
        return 16  # as OpenAI

    def _sleep(self) -> None:
        delay = float(self.setting("demo_delay_seconds")) if self.setting else 0.0
        if delay > 0:
            time.sleep(delay * random.uniform(0.6, 1.6))

    def generate_scene(
        self,
        prompt: str,
        *,
        references: list[ImageInput] | None = None,
        system_instruction: str | None = None,
        user_tag: str | None = None,
    ) -> bytes:
        self._sleep()
        return render_poster(_scene_text(prompt), (1024, 768), seed=f"{prompt}{time.time()}")

    def generate_portrait(self, prompt: str) -> bytes:
        self._sleep()
        name = _extract(prompt, "name:") or prompt[:20]
        return render_portrait(name.split(":", 1)[0].strip())


# ---------------------------------------------------------------- voices
VOICE_RATE = 16000  # samples a second
VOICE_CHARACTERS_PER_SECOND = 50  # a murmur runs faster than speech, so a demo game doesn't drag
VOICE_SECONDS = (1.2, 6.0)  # the shortest line and the longest
# Vowel colours: how strong the first four harmonics of a syllable are.
VOWELS = ((1.0, 0.55, 0.3, 0.12), (1.0, 0.3, 0.45, 0.2), (1.0, 0.7, 0.18, 0.08), (1.0, 0.4, 0.25, 0.3))


class DemoVoiceProvider(VoiceProvider):
    """Offline voices: an AI character murmurs its lines, with no words, in a hum of its own (a WAV file)."""

    id = "demo"
    label = "Demo (offline)"
    audio_suffix = ".wav"
    audio_tags = True  # the lines get them as with ElevenLabs, so the demo plays the game the same way

    def __init__(self, setting: SettingGetter | None = None):
        self.setting = setting

    def create_voice(self, description: str, name: str) -> str:
        return f"demo-{uuid.uuid4().hex[:12]}"

    def clone_voice(self, audio: bytes, filename: str, name: str) -> str:
        if not audio:
            raise ProviderError("The recording is empty.")
        return f"demo-{uuid.uuid4().hex[:12]}"

    def speak(self, voice_id: str, text: str) -> bytes:
        cleaned = without_tags(text)  # a murmur has no laughs or accents: only the words set its length
        if not voice_id:
            raise ProviderError("This character has no voice yet.")
        if not cleaned:
            raise ProviderError("Nothing to say.")
        return murmur(voice_id, cleaned)

    def delete_voice(self, voice_id: str) -> bool:
        return True

    def voice_exists(self, voice_id: str) -> bool | None:
        return True  # any voice id murmurs, an ElevenLabs one too


def murmur(voice_id: str, text: str) -> bytes:
    """A line said without words: soft syllables in short words, its pitch falling a little toward the end. The
    voice sets the pitch, so every character sounds a little different; the same line always sounds the same."""
    rng = _rng(voice_id, text)
    pitch = 105 + int(hashlib.sha256(voice_id.encode("utf-8")).hexdigest()[:4], 16) % 150  # 105 to 254 Hz
    shortest, longest = VOICE_SECONDS
    total = int(min(longest, max(shortest, len(text) / VOICE_CHARACTERS_PER_SECOND)) * VOICE_RATE)
    samples = array("h", bytes(2 * total))
    at = int(0.08 * VOICE_RATE)
    while at < total - VOICE_RATE // 10:
        for _ in range(rng.randint(1, 4)):  # a word
            length = int(rng.uniform(0.09, 0.2) * VOICE_RATE)
            if at + length >= total:
                break
            height = pitch * (1.08 - 0.16 * at / total) * rng.uniform(0.92, 1.12)
            _syllable(samples, at, length, height, rng.uniform(-0.12, 0.08), rng.choice(VOWELS))
            at += length + int(rng.uniform(0.01, 0.03) * VOICE_RATE)
        at += int(rng.uniform(0.06, 0.16) * VOICE_RATE)
    if sys.byteorder == "big":
        samples.byteswap()  # WAV is little-endian
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(VOICE_RATE)
        out.writeframes(samples.tobytes())
    return buffer.getvalue()


def _wav(pcm: bytes, rate: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(pcm)
    return buffer.getvalue()


# ----------------------------------------------------------------- music
# What the demo's AI text makes of a picture: its tone from a few words in the topic and the description (else a
# cheerful one at random), a sound and four lines to sing.
DEMO_MOODS_BY_WORD = (
    ("spooky", ("ghost", "haunted", "zombie", "vampire", "halloween", "призрак", "зомби", "вампир", "fantôme",
                "vampir", "gespenst", "fantasma", "vampiro", "鬼", "僵尸", "吸血鬼")),
    ("magical", ("magic", "wizard", "fairy", "unicorn", "spell", "волшеб", "маги", "фея", "сказ", "единорог", "magie",
                 "sorcier", "fée", "licorne", "zauber", "einhorn", "magia", "mago", "hada", "unicornio", "魔法", "仙女", "独角兽")),
    ("epic", ("dragon", "battle", "hero", "castle", "knight", "space", "дракон", "битв", "рыцар", "космос", "bataille",
              "château", "chevalier", "drache", "schlacht", "ritter", "dragón", "batalla", "castillo", "caballero", "龙", "战", "骑士",
              "太空")),
    ("romantic", ("love", "wedding", "date", "kiss", "любов", "свадьб", "свидани", "amour", "mariage", "liebe",
                  "hochzeit", "amor", "boda", "爱", "婚礼", "约会")),
    ("melancholic", ("rain", "lonely", "goodbye", "дожд", "одинок", "pluie", "regen", "lluvia", "雨", "孤独")),
    ("mysterious", ("mystery", "secret", "detective", "тайн", "секрет", "детектив", "mystère", "détective",
                    "geheimnis", "detektiv", "misterio", "secreto", "神秘", "侦探")),
    ("cozy", ("kitchen", "tea", "breakfast", "sofa", "кухн", "чай", "завтрак", "диван", "cuisine", "thé", "küche",
              "frühstück", "cocina", "desayuno", "厨房", "茶", "早餐")),
)
DEMO_MINOR_TONES = {"dramatic", "serious", "tense", "mysterious", "spooky", "melancholic"}
DEMO_SOUNDS = {
    False: ("sunny 8-bit folk", "gentle chiptune waltz", "warm 16-bit pastoral", "toy piano lullaby"),
    True: ("moody 8-bit waltz", "eerie chiptune organ", "brooding 16-bit nocturne"),
}
MUSIC_RATE = 16000  # samples a second
DEMO_MUSIC_SECONDS = 12  # a demo tune is short, so a demo game doesn't drag
# How fast each tone plays (beats a minute); the minor tones (DEMO_MINOR_TONES) play in a minor key.
DEMO_TEMPOS = {
    "magical": 84, "whimsical": 112, "dreamy": 70, "serene": 64, "cozy": 80, "everyday": 96, "nostalgic": 76,
    "heartwarming": 96, "romantic": 84, "playful": 132, "comical": 152, "absurd": 160, "adventurous": 124,
    "energetic": 140, "epic": 104, "triumphant": 120, "dramatic": 92, "tense": 126, "mysterious": 80, "spooky": 72,
    "melancholic": 76, "chill": 90, "serious": 88,
}
MAJOR_SCALE = (0, 2, 4, 5, 7, 9, 11)
MINOR_SCALE = (0, 2, 3, 5, 7, 8, 10)


class DemoMusicProvider(MusicProvider):
    """Offline music: a little chiptune for every picture, by its mood, with a soft hum under its second half when the
    plan has wordless voices (a WAV file). It takes the demo's picture delay to compose."""

    id = "demo"
    label = "Demo (offline)"
    audio_suffix = ".wav"

    def __init__(self, setting: SettingGetter | None = None):
        self.setting = setting

    def compose(self, idea: MusicIdea, seconds: int) -> bytes:
        delay = float(self.setting("demo_delay_seconds")) if self.setting else 0.0
        if delay > 0:
            time.sleep(delay * random.uniform(0.8, 1.6))
        return chiptune(f"{idea.title}|{idea.prompt}", idea.tone, idea.vocals)


def chiptune(seed: str, tone: str, voices: bool = False, seconds: float = DEMO_MUSIC_SECONDS) -> bytes:
    """A tune in eighth notes: a two-bar melody over a bass line that walks a four-chord loop, with a tick on every
    beat, and with ``voices``, a soft hum of the chord under its second half. Each eighth note is drawn once
    (``_eighth``) and reused, so a tune takes a moment to make."""
    rng = _rng(seed, tone)
    minor = tone in DEMO_MINOR_TONES
    scale = MINOR_SCALE if minor else MAJOR_SCALE
    chords = (0, 5, 2, 6) if minor else (0, 4, 5, 3)  # i VI III VII, or I V vi IV
    root = 220.0 * 2 ** (rng.randint(-4, 3) / 12)
    length = int(MUSIC_RATE * 60 / DEMO_TEMPOS.get(tone, 120) / 2)
    motif: list[int | None] = []
    degree = 0
    for _ in range(16):
        degree = max(-2, min(9, degree + rng.choice((-2, -1, -1, 0, 1, 1, 2))))
        motif.append(None if rng.random() < 0.15 else degree)
    steps = max(16, int(seconds * MUSIC_RATE / length) // 8 * 8)
    frames = []
    for index in range(steps):
        bar = index // 8
        note = 0 if index >= steps - 4 else motif[index % 16]  # it ends on the home note
        if bar % 4 == 3 and note is not None and index < steps - 4:
            note += 2  # the last bar of each loop goes a little higher
        melody = _pitch(root * 2, scale, note) if note is not None else 0.0
        bass = _pitch(root / 2, scale, chords[bar % 4])
        hum = bass * 4 if voices and index >= steps // 2 else 0.0
        frames.append(_eighth(length, round(melody, 1), round(bass, 1), index % 2 == 0, round(hum, 1)))
    return _wav(b"".join(frames), MUSIC_RATE)


def _pitch(base: float, scale: tuple[int, ...], degree: int) -> float:
    octave, step = divmod(degree, len(scale))
    return base * 2 ** ((scale[step] + 12 * octave) / 12)


@functools.lru_cache(maxsize=1024)
def _eighth(length: int, melody: float, bass: float, tick: bool, hum: float = 0.0) -> bytes:
    """One eighth note of a tune, as 16-bit samples: the melody (a chip lead), the bass, a tick on the beat and a soft
    hum with vibrato (``hum``: its pitch, 0 for none), faded in and out."""
    samples = array("h", bytes(2 * length))
    step = 2 * math.pi / MUSIC_RATE
    attack, release, tick_length = int(0.008 * MUSIC_RATE), int(0.05 * MUSIC_RATE), int(0.025 * MUSIC_RATE)
    noise = random.Random(length * 31 + int(bass * 10) + int(melody * 7)).random
    for i in range(length):
        envelope = min(1.0, i / attack, (length - i) / release)
        value = 0.0
        if melody:
            phase = step * melody * i
            value += 0.27 * (math.sin(phase) + math.sin(3 * phase) / 3 + math.sin(5 * phase) / 5)
        if hum:
            value += 0.12 * math.sin(step * hum * i + 0.3 * math.sin(step * 5.5 * i))
        if bass:
            phase = step * bass * i
            value += 0.3 * (math.sin(phase) + 0.25 * math.sin(2 * phase))
        if tick and i < tick_length:
            value += 0.2 * (2 * noise() - 1) * (1 - i / tick_length)
        samples[i] = int(max(-1.0, min(1.0, value * envelope)) * 26000)
    if sys.byteorder == "big":
        samples.byteswap()  # WAV is little-endian
    return samples.tobytes()


def _syllable(samples: array, start: int, length: int, pitch: float, glide: float, weights: tuple[float, ...]) -> None:
    """One syllable into ``samples``: a few harmonics of a gliding pitch, faded in and out."""
    attack, release = int(0.018 * VOICE_RATE), int(0.05 * VOICE_RATE)
    scale = 32767 * 0.32 / sum(weights)
    step = 2 * math.pi / VOICE_RATE
    phase = 0.0
    for i in range(length):
        phase += step * pitch * (1 + glide * i / length)
        envelope = min(1.0, i / attack, (length - i) / release)
        value = sum(weight * math.sin((k + 1) * phase) for k, weight in enumerate(weights))
        samples[start + i] = int(scale * envelope * value)


# --------------------------------------------------------------- drawing
def _font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def _hex(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return tuple(int(color[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: Any, width: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    line = ""
    for word in words:
        candidate = f"{line} {word}".strip()
        if draw.textlength(candidate, font=font) <= width:
            line = candidate
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def render_poster(prompt: str, size: tuple[int, int], seed: str) -> bytes:
    rng = _rng(seed)
    base, accent_a, accent_b, ink = (_hex(color) for color in rng.choice(PALETTES))
    width, height = size
    image = Image.new("RGB", size, base)
    shapes = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(shapes)
    for _ in range(9):
        color = rng.choice([accent_a, accent_b, ink])
        alpha = rng.randint(60, 190)
        x, y = rng.randint(-100, width), rng.randint(-100, height)
        radius = rng.randint(60, 260)
        if rng.random() < 0.5:
            draw.ellipse((x, y, x + radius, y + radius), fill=(*color, alpha))
        else:
            angle = rng.uniform(0, math.pi)
            points = [
                (x + math.cos(angle + k * 2.1) * radius, y + math.sin(angle + k * 2.1) * radius) for k in range(3)
            ]
            draw.polygon(points, fill=(*color, alpha))
    shapes = shapes.filter(ImageFilter.GaussianBlur(radius=1.2))
    image.paste(shapes, (0, 0), shapes)
    overlay = ImageDraw.Draw(image)
    margin = int(width * 0.07)
    font = _font(int(width * 0.038))
    lines = _wrap(overlay, prompt[:220], font, width - margin * 2)[:6]
    line_height = int(width * 0.05)
    box_top = height - margin - line_height * len(lines) - 24
    overlay.rectangle((margin - 18, box_top - 18, width - margin + 18, height - margin + 6), fill=base)
    for index, line in enumerate(lines):
        overlay.text((margin, box_top + index * line_height), line, font=font, fill=ink)
    small = _font(int(width * 0.024))
    overlay.text((margin, margin - 10), "DEMO PICTURE", font=small, fill=accent_b)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def render_portrait(name: str) -> bytes:
    rng = _rng(name)
    base, accent_a, accent_b, ink = (_hex(color) for color in rng.choice(PALETTES))
    size = 512
    image = Image.new("RGB", (size, size), base)
    draw = ImageDraw.Draw(image)
    draw.ellipse((40, 40, size - 40, size - 40), fill=accent_a)
    draw.ellipse((150, 330, size - 150, size + 120), fill=accent_b)
    initials = "".join(part[0] for part in name.split()[:2]).upper() or "?"
    font = _font(170)
    box = draw.textbbox((0, 0), initials, font=font)
    draw.text(
        ((size - (box[2] - box[0])) / 2 - box[0], (size - (box[3] - box[1])) / 2 - box[1] - 30),
        initials,
        font=font,
        fill=ink,
    )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
