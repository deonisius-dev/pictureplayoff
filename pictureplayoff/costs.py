"""What a game costs: the AI services' prices for the models that come with PicturePlayoff, and the host's
estimate in the lobby of one round and of the whole game, from its players and settings.

Prices are US dollars from each provider's own pages, checked on ``PRICES_CHECKED``, except ElevenLabs': it's paid
for with a plan's credits, so its voices and music are counted in credits, apart from the dollars:

- OpenAI: developers.openai.com/api/docs/pricing, the models' pages, and the image generation guide's
  calculator for how many tokens a picture of a given size and quality is.
- Google: aistudio.google.com/docs/pricing, and media-resolution for how many tokens an image sent in is.
- xAI: docs.x.ai/developers/models, per picture and per second, by resolution and quality.
- ElevenLabs: elevenlabs.io/pricing, credits per character read aloud and per minute of music, and its help center
  for designing a voice.

They price what this version comes with: the defaults in ``settings.SPECS`` (``PRICED_SETTINGS`` names the
picture and video settings the prices are for). A model or a picture or video setting typed with Override has
no price here: the estimate keeps the default's price and names those settings (``custom``), and the Settings
page says so when Override is pressed. Only a winner video's length is priced as set: videos are billed by
the second.

Pictures, videos, voices and music are billed per picture, image token, second, character or minute, so those
parts come close to the bill (or to the credits). AI text is billed per token, and how many a request takes depends on what the AI writes and
how long it thinks first: ``TEXT_CALLS`` holds sizes measured on real games, with an assumed amount of
thinking (providers don't publish it). A version that changes a default model or picture setting adds its
price here: ``tests/test_costs.py`` checks.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from statistics import mean
from typing import TYPE_CHECKING, Any

from .ai import chatter
from .config import AI_CAST
from .game.models import GAMEPLAY_STYLE_EACH_ROUND
from .i18n import Msg
from .settings import SPEC_BY_KEY

if TYPE_CHECKING:
    from .game.room import GameRoom
    from .settings import SettingsService

log = logging.getLogger(__name__)

PRICES_CHECKED = date(2026, 11, 28)
MILLION = 1_000_000


# ===================================================================== AI text
@dataclass(frozen=True)
class Rates:
    """Dollars per million tokens: what's sent (``input``) and what comes back, thinking included
    (``output``), from the day ``since`` on (None: from the start)."""

    input: float
    output: float
    since: date | None = None


@dataclass(frozen=True)
class TextModel:
    rates: tuple[Rates, ...]  # in date order: the last one that has started applies
    image_tokens: int  # one picture to judge (its 1600x1200 display copy), sent in
    thinking: float = 1.0  # how much it thinks by default, against TEXT_CALLS' medium effort

    def rates_on(self, day: date) -> Rates:
        started = [rates for rates in self.rates if rates.since is None or rates.since <= day]
        return started[-1] if started else self.rates[0]


TEXT_MODELS: dict[str, TextModel] = {
    # $1 in, $5 out (up to 272K tokens in); reasoning is billed as output, at "medium" effort by default. A
    # 1600x1200 picture at detail "high" is 50 x 38 patches of 32 px, times 1.2 for GPT-5.2 and newer (the
    # images-vision guide, which doesn't list GPT-6.1 Terra yet): 2,280 tokens.
    "gpt-6.1-terra": TextModel((Rates(1.00, 5.00),), image_tokens=2280),
    # $0.75 in and $3.75 out (thinking included) through December 31, 2026, then $1.50 and $7.50. Gemini 3
    # counts an image as 1,120 tokens at the default media resolution, and thinks at "medium" by default.
    "gemini-3.8-flash": TextModel((Rates(0.75, 3.75), Rates(1.50, 7.50, since=date(2027, 1, 1))), image_tokens=1120),
    # $2 in, $6 out (prompts under 200K tokens). It reasons at "high" by default. xAI doesn't say how many
    # tokens a picture is: taken to be about OpenAI's.
    "grok-4.7": TextModel((Rates(2.00, 6.00),), image_tokens=2280, thinking=1.5),
}


@dataclass(frozen=True)
class TextCall:
    """The size of one AI text request, in tokens."""

    prompt: int  # the text sent
    answer: int  # what the AI writes back
    thinking: int  # what it thinks first, at medium effort (assumed)


# Prompts measured with a real character's bio (about 4,150 characters), chat and game so far; answers from
# saved games: a picture idea is about 630 characters with 290 more explaining it, and a vote keeps about 580 to itself
# (its thought_process). A voice's profile is measured on its prompt (the bio and the portrait's description), with its
# answer assumed: the voice prompt and five short details, in JSON. Chat lines are short now (ai/chatter.py draws a
# word cap for each), and so is a vote's feedback: replayed on saved games with Gemini 3.8 Flash (2026-12-01), a chat
# line's answer was about 10 to 45 tokens (a reply about 20, the talk about the last round about 40), and at Gemini's
# "low" thinking (CHAT_LINE_TASKS) it thought no tokens at all on 18 lines, against 300 to 1,000 at medium; the small
# allowance left is for other models. The chat lines' answers here are a fifth longer than measured, as their word caps
# have been since 2026-12-05 (a vote's and a commentator's answers are mostly their judging, which didn't change).
# A picture idea's prompt is about 50 tokens longer since 2026-12-06: how the game frames each AI player's picture
# (game/room.py: deal_frames). Humorous, how AI players paint by default since 2026-12-18, adds about 200 more, and a
# picture idea is thought through for about 1,600 tokens (72 of them on Gemini 3.8 Flash that day, whichever way).
TEXT_CALLS: dict[str, TextCall] = {
    "topic": TextCall(1800, 10, 400),
    "scene": TextCall(2750, 280, 1600),
    "vote": TextCall(2250, 200, 700),  # plus the pictures it judges
    "observe": TextCall(2050, 110, 500),  # plus every picture
    "chat": TextCall(4800, 30, 20),
    "greeting": TextCall(2400, 30, 20),
    "recap": TextCall(5500, 48, 20),
    "final": TextCall(5000, 48, 20),
    # An AI player chimes in at a moment of the game (a word on the topic, while people write, after the results):
    # a chat line's prompt, with the round's results for a reaction to them.
    "chime_in": TextCall(5000, 30, 20),
    "voice_prompt": TextCall(2050, 190, 250),
    # An AI player's diary of a game that's over (memory.py), assumed: its bio and the game (pictures, votes and
    # chat) go in, about 90 words come back.
    "memory": TextCall(4500, 160, 400),
    # The plan of a picture's music (prompts.music_prompt, about 7,100 characters with a description), plus the
    # picture itself: its styles, parts and one sentence back, in JSON (assumed).
    "music_prompt": TextCall(1800, 260, 500),
    # The plan of a winner video (prompts.video_prompt, about 6,300 characters with a long description and two
    # people), plus the winning picture and the people's photos: where the picture sits, its idea, the story and a
    # prompt of about 170 words back, in JSON (assumed). It thinks more than most: it finds the picture's idea and
    # stages it (assumed).
    "video_prompt": TextCall(1600, 330, 1000),
}
# With AI voices on and a speech model that acts out audio tags, the lines read aloud are written with them: the
# prompts for those lines say how (about 480 tokens more) and the answers have about 12 tokens of tags.
TAGGED_TASKS = ("chat", "greeting", "recap", "final", "chime_in", "vote", "observe")
TAG_PROMPT = 480
TAG_ANSWER = 12
# An AI player that remembers earlier games sends what it remembers with each of its chat lines (memory.py): its
# record and its diary of the last five games, about 700 tokens (assumed).
MEMORY_TOKENS = 700
# OpenAI's character text gets the voice add-on (prompts.openai_voice_addon, OpenAI's only): its prompt is about
# 1,120 characters on a chat line and 800 on a vote or commentary, at about 4 characters a token. A chat line's answer
# also starts with a hidden "angle" of about 20 tokens. Task -> (tokens sent, tokens written).
OPENAI_ADDON: dict[str, tuple[int, int]] = {
    "chat": (280, 20),
    "greeting": (280, 20),
    "recap": (280, 20),
    "final": (280, 20),
    "chime_in": (280, 20),
    "vote": (200, 0),
    "observe": (200, 0),
}


# ==================================================================== pictures
@dataclass(frozen=True)
class PictureModel:
    """What one picture costs, by what's sent with it."""

    picture: float  # the picture itself
    edit: float | None = None  # the picture when images are sent with it, when that costs more
    prompt: float = 0.0  # per million tokens of the request's text
    photo: float = 0.0  # each person's photo sent with it (one each: their front photo, or an AI player's portrait)
    reference: float = 0.0  # each of a style's reference pictures sent with it
    thinking: float = 0.0  # planning before it paints

    def cost(self, prompt_tokens: float, photos: float, references: float) -> float:
        picture = self.edit if self.edit is not None and photos + references > 0 else self.picture
        attached = photos * self.photo + references * self.reference
        return picture + prompt_tokens * self.prompt / MILLION + attached + self.thinking


# OpenAI counts an image sent in as about one token per 32x32 patch (measured: a 1088x1360 photo with a short
# prompt came to 1,526 tokens). People photos are kept up to 1600 px (a 1200x1600 one is 38 x 50 = 1,900
# patches); the style library's reference pictures are about 1000 px on their long side. Each person in a picture
# brings one photo: their front photo from People (side photos go to no AI), or an AI player's portrait.
PHOTO_TOKENS = 2000
REFERENCE_TOKENS = 800

PICTURE_MODELS: dict[str, PictureModel] = {
    # 2048x1536 at quality "high" is 2,223 image tokens at $30 per million (the image generation guide's
    # calculator). Text in: $5, images in: $8 per million. "complexity" has no fee of its own.
    "gpt-image-2.6-sunburst": PictureModel(
        picture=2223 * 30 / MILLION, prompt=5.0, photo=PHOTO_TOKENS * 8 / MILLION, reference=REFERENCE_TOKENS * 8 / MILLION,
    ),
    # Nano Banana 3 (its prices checked on 2026-12-08): a 2K picture is 1,680 tokens at $30 per million ($0.0504).
    # Text and images sent in are $1.50 per million, and an image sent in is 1,120 tokens (measured). It thinks
    # before it paints, at $7.50 per million, and the game asks for "medium" (google_provider.PICTURE_THINKING).
    # Measured on 2026-12-08 on four game pictures (two to four people, one in a library style with its reference
    # pictures), it thought 780 to 3,430 tokens, 2,370 on average: priced at 2,400. They cost 6.7¢ to 8.0¢ each.
    "gemini-nano-banana-3": PictureModel(
        picture=1680 * 30 / MILLION, prompt=1.5, photo=1120 * 1.5 / MILLION, reference=1120 * 1.5 / MILLION,
        thinking=2400 * 7.5 / MILLION,
    ),
    # 2K: $0.06 at quality "low", $0.08 at "medium". The game sends no quality ("auto"), which xAI serves as
    # low for a new picture and medium for one made with images sent in, at $0.01 an image.
    "grok-imagine-image-2.0": PictureModel(picture=0.06, edit=0.08, photo=0.01, reference=0.01),
}

# A picture request's text, in tokens: the description and the art style instruction; each person's line
# with the rules around them; a library style's instructions.
PROMPT_TOKENS = 300
PERSON_TOKENS = 60
STYLE_TOKENS = 1300
# People in a person's picture, with people references on: about half of the people the game can put in its pictures
# (People with the host's tags, and the AI players), at least one, and never more than 8 (or than the picture
# model takes images). An AI player's picture shows the people the game picks for it: one to three at random
# (``config.AI_CAST``), so two on average, fewer with fewer to pick from.
PEOPLE_SHARE = 0.5
MAX_PEOPLE_PRICED = 8


# ====================================================================== videos
@dataclass(frozen=True)
class VideoModel:
    second: float  # each second of video
    start: float = 0.0  # the winning picture and the prompt sent in
    photo: float = 0.0  # each photo of a person in the picture sent along with it


VIDEO_MODELS: dict[str, VideoModel] = {
    # 720p: 5,792 tokens a second at $12 per million (about $0.07). The picture and AI's prompt for it (about 600
    # tokens) at $1.50 per million, and each photo of a person too. Google doesn't say how many tokens an image sent to
    # Omni is: taken to be Gemini 3's default, 1,120.
    "gemini-omni-1.2-flash": VideoModel(
        second=5792 * 12 / MILLION, start=(1120 + 600) * 1.5 / MILLION, photo=1120 * 1.5 / MILLION
    ),
    # 720p: $0.14 a second; every image sent in, $0.01: the picture and each photo of a person.
    "grok-imagine-video-1.5": VideoModel(second=0.14, start=0.01, photo=0.01),
}

# The picture and video settings these prices are for (the defaults of this version).
PRICED_SETTINGS = {
    "openai_image_size": "2048x1536",
    "openai_image_quality": "high",
    "google_image_size": "2K",
    "xai_image_resolution": "2k",
    "google_video_resolution": "720p",
    "xai_video_resolution": "720p",
}


# ====================================================================== voices
# ElevenLabs takes credits from the account's plan (every plan has its monthly credits, shared by everything it
# makes), so its voices and music are counted in credits, never in dollars. Through the API, reading aloud with a
# Turbo or Flash model (eleven_v4_turbo, the default) takes half a credit a character; Eleven v4, v3 and Multilingual
# v2 take one.
SPEECH_MODEL = "eleven_v4_turbo"
SPEECH_CREDITS = 0.5  # a character read aloud
# Designing a voice (eleven_ttv_v3) is charged by its preview text (ElevenLabs' help center), which ElevenLabs writes:
# about 300 characters, taken to be a credit each, as v3 reads aloud (the rate isn't published).
VOICE_DESIGN_MODEL = "eleven_ttv_v3"
VOICE_DESIGN_CREDITS = 300
# The AI players' chat lines read aloud, in characters: a vote, a commentator's pick, an answer to the chat, the talk
# about the last round, hello, the reaction to the crowning, and a line chimed in at a moment of the game. They're
# mostly short now (ai/chatter.py), now and then long: measured on whole games played against Gemini 3.8 Flash
# (2026-12-02; the long lines of earlier versions were 640, 530, 300, 370, 230 and 410), then raised by a fifth with
# the word caps (2026-12-05). A line is only read aloud once a device plays it, so the estimate is for a game where
# every line is heard.
SPOKEN = {"vote": 168, "comment": 180, "reply": 96, "recap": 174, "greeting": 102, "final": 174, "chime": 96}
# A line read aloud with audio tags has about 40 characters more: an accent tag and one or two others (assumed),
# billed like its words.
TAG_CHARACTERS = 40
# The estimate counts one chat message from the players a round, which names nobody: the chat's director has one or two
# AI players answer it (chatter.expected_replies).
CHAT_MESSAGES_PER_ROUND = 1


# ======================================================================= music
# Eleven Music composes every picture's music (the lobby's Music) for about 900 credits a minute ("the exact cost
# varies by plan"); the Music API needs a paid plan. AI plans each picture's music first (TEXT_CALLS["music_prompt"]),
# which the AI text service bills in dollars. Its length is priced as set (Settings, ElevenLabs).
MUSIC_MODELS = {"music_v2_5": 900 / 60}  # credits a second of music
MUSIC_LENGTH = "elevenlabs_music_seconds"


# ==================================================================== settings
# The settings that change a job's price, by provider, the model first. A value of one's own in any of them
# has no price here. (Aspect ratios cost the same; a video's length is priced as set.)
TEXT_SETTINGS = {"openai": ("openai_text_model",), "google": ("google_text_model",), "xai": ("xai_text_model",)}
PICTURE_SETTINGS = {
    "openai": ("openai_image_model", "openai_image_size", "openai_image_quality", "openai_image_complexity"),
    "google": ("google_image_model", "google_image_size"),
    "xai": ("xai_image_model", "xai_image_resolution"),
}
VIDEO_SETTINGS = {"google": ("google_video_model", "google_video_resolution"), "xai": ("xai_video_model", "xai_video_resolution")}
VIDEO_LENGTH = {"google": "google_video_duration_seconds", "xai": "xai_video_duration_seconds"}
VOICE_SETTINGS = ("elevenlabs_tts_model", "elevenlabs_voice_design_model")
MUSIC_SETTINGS = ("elevenlabs_music_model",)


def default_model(provider: str, job: str) -> str:
    """The model a provider does a job with in this version (``job``: text, image or video): the price
    tables are keyed by it."""
    return str(SPEC_BY_KEY[f"{provider}_{job}_model"].default)


def is_custom(settings: SettingsService, key: str) -> bool:
    """Whether a setting holds a value of one's own (Override) that isn't this version's default."""
    return settings.source(key) == "saved" and str(settings.get(key)) != str(SPEC_BY_KEY[key].default)


# ======================================================================= costs
def text_cost(provider: str, task: str, pictures: int = 0, day: date | None = None, tagged: bool = False) -> float:
    """One AI text request (``task``, looking at ``pictures``), at the provider's default model. ``tagged``: a line
    read aloud, written with audio tags."""
    if provider == "demo":
        return 0.0
    model = TEXT_MODELS[default_model(provider, "text")]
    call = TEXT_CALLS[task]
    rates = model.rates_on(day or date.today())
    tags = tagged and task in TAGGED_TASKS
    addon_sent, addon_written = OPENAI_ADDON.get(task, (0, 0)) if provider == "openai" else (0, 0)
    sent = call.prompt + pictures * model.image_tokens + (TAG_PROMPT if tags else 0) + addon_sent
    received = call.answer + (TAG_ANSWER if tags else 0) + addon_written + call.thinking * model.thinking
    return (sent * rates.input + received * rates.output) / MILLION


def custom_text_cost(prices: dict[str, float], task: str) -> float:
    """One AI text request to a custom AI, at the price per million tokens its custom_ai.json gives (0 without one):
    the request and answer as measured on real games, without the thinking a company's model was assumed to do."""
    call = TEXT_CALLS[task]
    return (call.prompt + call.answer) * prices.get("text_per_million_tokens", 0.0) / MILLION


def memory_cost(provider: str, day: date | None = None) -> float:
    """What an AI player's memory of earlier games adds to each of its chat lines, at the provider's default model."""
    if provider == "demo":
        return 0.0
    rates = TEXT_MODELS[default_model(provider, "text")].rates_on(day or date.today())
    return MEMORY_TOKENS * rates.input / MILLION


def fit(people: float, references: float, limit: int) -> tuple[float, float]:
    """The photos and style references sent with one picture, as ``game.pictures.fit_images`` leaves them: a photo a
    person (never more people than the model takes images), and the style's references while they fit."""
    people = min(people, limit)
    return people, (references if people + references <= limit else 0.0)


def picture_cost(provider: str, people: float = 0, references: float = 0, style: bool = False, limit: int = 16) -> float:
    """One picture with ``people`` in it (a photo each) and, in a library ``style``, its reference pictures; ``limit``
    is how many images the picture model takes."""
    if provider == "demo":
        return 0.0
    model = PICTURE_MODELS[default_model(provider, "image")]
    photos, kept = fit(people, references, limit)
    prompt = PROMPT_TOKENS + people * PERSON_TOKENS + (STYLE_TOKENS if style else 0)
    return model.cost(prompt, photos, kept)


def video_cost(provider: str, seconds: int, photos: float = 0) -> float:
    """One winner video of ``seconds``, at the provider's default model and resolution, with ``photos`` of the people
    in the winning picture sent along with it."""
    model = VIDEO_MODELS[default_model(provider, "video")]
    return model.start + photos * model.photo + seconds * model.second


def music_credits(seconds: int) -> float:
    """The ElevenLabs credits one picture's music of ``seconds`` takes, at the default music model."""
    return MUSIC_MODELS[str(SPEC_BY_KEY["elevenlabs_music_model"].default)] * seconds


# ================================================================== estimate
def _people(room: GameRoom) -> tuple[float, float]:
    """How many people a person's picture is taken to show, and how many an AI player's, each with one photo (their
    front photo from People, or an AI player's portrait). A person's: about half of the people this game's pictures
    can show (``PEOPLE_SHARE``: People with the host's tags, and the AI players), at least one and at most
    ``MAX_PEOPLE_PRICED``. An AI player's: the middle of what the game picks for it (``AI_CAST``: one to three, never
    more than there are or than the picture model takes). Zeros without people references, or with nobody to show
    (then they're off once the game starts)."""
    if not room.options.use_people:
        return 0.0, 0.0
    showable = len(room.ctx.people.names(room.options.people_tags)) + len(room.pictured_ai())
    if not showable:
        return 0.0, 0.0
    takes = room.ctx.providers.image().max_people
    most = min(MAX_PEOPLE_PRICED, takes)
    cast = min(AI_CAST[1], showable, takes)
    return min(most, max(1.0, showable * PEOPLE_SHARE)), (min(AI_CAST[0], cast) + cast) / 2


def _video_photos(room: GameRoom, people: float) -> float:
    """The people's photos one winner video is taken to send along with the winning picture: one for each of the
    people a picture is taken to show (``_people``) when the video model keeps that many apart, else none
    (``VideoProvider.photos_for``, ``game.videos.fit_people``)."""
    if not people:
        return 0.0
    return float(room.ctx.providers.video().photos_for(people))


def _style(room: GameRoom) -> tuple[bool, float]:
    """One style per round: a library style in every picture, with its reference pictures (how many, on
    average over the game's themes). Everyone picks their own: photorealistic, as AI players paint."""
    if room.options.gameplay != GAMEPLAY_STYLE_EACH_ROUND:
        return False, 0.0
    library = room.ctx.art_styles
    styles = library.in_themes(room.options.style_themes) or library.all()
    return True, (mean(len(style.references) for style in styles) if styles else 0.0)


def _new_voices(room: GameRoom) -> tuple[int, int]:
    """AI players whose character has no voice yet and gets one designed (a clone of a recording isn't), and how many
    of them AI works out the voice of first (its description and profile). A voice made before voices had profiles gets its profile once, the first game it
    plays: that call (about a third of a cent) isn't counted."""
    voices = profiles = 0
    for player in room.ai_players():
        row = room.ctx.characters.repo.get(player.character_id) if player.character_id else None
        if row is None or row["voice_id"] or row["voice_recording"]:
            continue  # a voice cloned from a recording isn't designed (cloning is part of the ElevenLabs plan)
        voices += 1
        profiles += 0 if row["voice_prompt"] and row["voice_profile"] is not None else 1
    return voices, profiles


def lobby_estimate(room: GameRoom, today: date | None = None) -> dict[str, Any]:
    """What one round and the whole game will cost, roughly, for the host in the lobby: what a round is made
    of, what happens once a game, the price of a retake and of a chat message (one a round is counted), and
    the settings with values of one's own that have no price here. The AI services' parts are in dollars
    (``cost``), and ElevenLabs' in its credits (``credits``): the dollar totals leave them out, and the credits have
    totals of their own."""
    ctx = room.ctx
    settings = ctx.settings
    day = today or date.today()
    options = room.options
    contestants = room.contestants()
    humans = [player for player in contestants if player.is_human]
    ai = [player for player in contestants if player.is_ai]
    observers = room.observers()
    speakers = len(ai) + len(observers)  # the AI players who chat, the commentator too
    rounds = max(1, options.rounds)
    text_id, image_id, video_id = (str(settings.get(key)) for key in ("text_provider", "image_provider", "video_provider"))
    # A custom AI does every job at the prices its custom_ai.json gives (in dollars, voices and music too), if any.
    custom = ctx.providers.custom_on()
    manifest = ctx.providers.custom.manifest() if custom else None
    prices = dict(manifest.prices) if manifest is not None else {}
    if custom:
        text_id = image_id = video_id = "custom"
    videos = options.videos
    # Voices read the AI players' chat lines aloud: the votes and the commentator's pick, the talk about the last
    # round and the answers to the chat. The offline demo's murmur costs nothing. A voice that acts out audio tags
    # gets lines written with them.
    voiced = options.voices and ctx.providers.voice().id != "demo"
    tagged = voiced and ctx.providers.voice().audio_tags
    # Music: every picture gets its own, planned by AI first, a retake's too. The offline demo's tunes cost nothing.
    scored = options.music and ctx.providers.music().id != "demo"
    # ElevenLabs is paid in credits; a custom AI's voices and music in dollars, at its prices.
    audio_service = "custom" if custom else "elevenlabs"

    def text(task: str, pictures: int = 0) -> float:
        if custom:
            return custom_text_cost(prices, task)
        return text_cost(text_id, task, pictures, day, tagged)

    # How much the AI players talk (the lobby's Chattiness): more or fewer lines, and longer or shorter ones. A line's
    # length hardly changes what writing it costs (it's mostly its prompt), but a voice is paid by the character.
    level = options.chattiness
    wordy = chatter.CAP_SCALES.get(level, 1.0)

    def said(kind: str) -> float:
        return SPOKEN[kind] * wordy + (TAG_CHARACTERS if tagged else 0)

    # Pictures: one a player a round, with the people's photos and a library style's reference pictures. The game
    # picks the people in an AI player's picture: fewer than a person's, with many to pick from.
    yours, cast = _people(room)
    style, references = _style(room)
    limit = ctx.providers.image().max_references
    each_yours = prices.get("picture", 0.0) if custom else picture_cost(image_id, yours, references, style, limit)
    each_cast = prices.get("picture", 0.0) if custom else picture_cost(image_id, cast, references, style, limit)
    pictures = len(humans) * each_yours + len(ai) * each_cast
    each = pictures / len(contestants) if contestants else each_yours  # on average, for the breakdown
    people = (len(humans) * yours + len(ai) * cast) / len(contestants) if contestants else yours

    # What AI players write: a topic when it's their turn (players take turns in seat order), a picture idea
    # and a vote each, the commentator's pick, the talk about the last round and the answers to the chat.
    ai_turns = sum(1 for number in range(rounds) if contestants and contestants[number % len(contestants)].is_ai)
    # AI players who remember earlier games send what they remember with each chat line (memory.py).
    remembering = sum(
        1 for player in [*ai, *observers] if player.character_id and ctx.memories.remembers(player.character_id)
    )
    # The chat's director (ai/chatter.py) has one or two AI players answer a person's message, one open the talk about
    # the last round (and maybe another answer), and each round a few optional lines (a word on the topic, lines while
    # people write, reactions to the results): the lines it's expected to plan, not every AI player at every moment.
    replies = chatter.expected_replies(speakers, level=level)
    recap_lines = chatter.expected_recap(speakers, level)
    chimes = chatter.expected_chime_ins(speakers, rounds, level)
    greetings = chatter.expected_greetings(speakers, level)
    remembered = MEMORY_TOKENS * prices.get("text_per_million_tokens", 0.0) / MILLION if custom else memory_cost(text_id, day)
    recall = (remembering / speakers if speakers else 0.0) * remembered  # on each line, on average
    recap = recap_lines * (text("recap") + recall)
    chat = replies * (text("chat") + recall)
    chime_ins = chimes * (text("chime_in") + recall)
    writing = (
        ai_turns / rounds * text("topic")
        + len(ai) * (text("scene") + text("vote", len(contestants) - 1))
        + len(observers) * text("observe", len(contestants))
        + recap
        + CHAT_MESSAGES_PER_ROUND * chat
        + chime_ins
    )

    # A winner video a round: AI plans it from the winning picture and the photos of the people in it, and the video
    # model gets them too.
    if custom:
        seconds = ctx.providers.video().seconds() if videos else 0
        video_photos = _video_photos(room, people) if videos else 0.0
        video = prices.get("video_per_second", 0.0) * seconds
    else:
        seconds = int(settings.get(VIDEO_LENGTH[video_id])) if videos else 0
        video_photos = _video_photos(room, people) if videos else 0.0
        video = video_cost(video_id, seconds, video_photos) if videos else 0.0
    video_plan = text("video_prompt", round(1 + video_photos)) if videos else 0.0
    # Every picture's music: ElevenLabs' credits (or a custom AI's dollars) for the music, and AI's plan for it, which
    # sees the picture.
    music_seconds = (ctx.providers.music_seconds() if custom else int(settings.get(MUSIC_LENGTH))) if scored else 0
    each_music = music_credits(music_seconds) if scored and not custom else 0.0
    each_music_cost = prices.get("music_per_minute", 0.0) * music_seconds / 60 if scored and custom else 0.0
    each_plan = text("music_prompt", 1) if scored else 0.0
    music = len(contestants) * each_music
    music_cost = len(contestants) * each_music_cost
    music_plans = len(contestants) * each_plan
    spoken = (
        len(ai) * said("vote") + len(observers) * said("comment") + recap_lines * said("recap")
        + CHAT_MESSAGES_PER_ROUND * replies * said("reply") + chimes * said("chime")
    ) if voiced else 0
    voice_price = prices.get("voice_per_thousand_characters", 0.0) / 1000  # a custom AI's, a character
    voices = 0.0 if custom else spoken * SPEECH_CREDITS
    voices_cost = spoken * voice_price if custom else 0.0
    reply_spoken = replies * said("reply") if voiced else 0
    recap_spoken = recap_lines * said("recap") if voiced else 0

    # Once a game: the AI players say hello (four of them, and some of the rest) and every one reacts to the crowning
    # (read aloud too), and writes its diary of the game once it's over; a character without a voice gets one, which AI
    # works out first.
    hello = greetings * (text("greeting") + recall) + speakers * (text("final") + recall)
    diaries = speakers * text("memory")
    hello_spoken = greetings * said("greeting") + speakers * said("final") if voiced else 0
    hello_voices = 0.0 if custom else hello_spoken * SPEECH_CREDITS
    hello_voices_cost = hello_spoken * voice_price if custom else 0.0
    new_voices, profiles = _new_voices(room) if voiced else (0, 0)
    voice_design = 0.0 if custom else new_voices * VOICE_DESIGN_CREDITS  # a custom AI's voices have no price to make
    voice_profiles = profiles * text("voice_prompt")

    per_round = pictures + writing + video + video_plan + music_plans + music_cost + voices_cost
    credits_round = voices + music
    # Round 1 has no last round to talk about.
    recap_voice = recap_spoken * voice_price if custom else 0.0
    per_game = rounds * per_round - recap - recap_voice + hello + hello_voices_cost + diaries + voice_profiles
    credits_game = (rounds * credits_round - (0 if custom else recap_spoken * SPEECH_CREDITS) + hello_voices
                    + voice_design)

    priced = []
    if (speakers or scored or videos) and text_id not in ("demo", "custom"):  # AI players write, AI plans music, videos
        priced += [(key, text_id) for key in TEXT_SETTINGS[text_id]]
    if image_id not in ("demo", "custom"):
        priced += [(key, image_id) for key in PICTURE_SETTINGS[image_id]]
    if videos and not custom:
        priced += [(key, video_id) for key in VIDEO_SETTINGS[video_id]]
    if voiced and speakers and not custom:
        priced += [(key, "elevenlabs") for key in VOICE_SETTINGS]
    if scored and not custom:
        priced += [(key, "elevenlabs") for key in MUSIC_SETTINGS]

    round_parts = [
        {"key": "pictures", "cost": pictures, "provider": image_id, "count": len(contestants), "each": each,
         "people": people},  # how many people one picture is taken to show (0: people references off)
        {"key": "writing", "cost": writing, "provider": text_id},
        {"key": "musicPlans", "cost": music_plans, "provider": text_id, "count": len(contestants)},
        {"key": "videoPlan", "cost": video_plan, "provider": text_id},
        {"key": "video", "cost": video, "provider": video_id, "seconds": seconds},
        {"key": "voices", "provider": audio_service, "characters": round(spoken),
         **({"cost": voices_cost} if custom else {"credits": voices})},
        {"key": "music", "provider": audio_service, "count": len(contestants), "seconds": music_seconds,
         **({"cost": music_cost} if custom else {"credits": music})},
    ]
    once_parts = [
        {"key": "hello", "cost": hello, "provider": text_id},
        {"key": "helloVoices", "provider": audio_service, "characters": round(hello_spoken),
         **({"cost": hello_voices_cost} if custom else {"credits": hello_voices})},
        {"key": "memory", "cost": diaries, "provider": text_id, "count": speakers},
        {"key": "voiceProfiles", "cost": voice_profiles, "provider": text_id, "count": profiles},
        {"key": "newVoices", "credits": voice_design, "provider": "elevenlabs", "count": new_voices},
    ]
    return {
        "perRound": round(per_round, 4),
        "perGame": round(per_game, 4),
        "creditsPerRound": round(credits_round),  # ElevenLabs' credits
        "creditsPerGame": round(credits_game),
        "rounds": rounds,
        "round": [_rounded(part) for part in round_parts if _counted(part)],
        "once": [_rounded(part) for part in once_parts if _counted(part)],
        "retake": round(each_yours + each_plan + each_music_cost, 4) if humans else 0.0,
        "retakeCredits": round(each_music) if humans else 0,
        "chatMessage": round(chat + (reply_spoken * voice_price if custom else 0.0), 4),
        "chatMessageCredits": 0 if custom else round(reply_spoken * SPEECH_CREDITS),
        "custom": [
            {"setting": Msg(SPEC_BY_KEY[key].label), "provider": provider}
            for key, provider in priced if is_custom(settings, key)
        ],
        "checked": PRICES_CHECKED.isoformat(),
        # With Custom AI on: whether it runs on this computer, and whether its custom_ai.json gives prices.
        "customAi": {"local": bool(manifest and manifest.local), "priced": bool(prices)} if custom else None,
    }


def _counted(part: dict[str, Any]) -> bool:
    """Whether a part of the estimate costs anything: dollars, or ElevenLabs credits."""
    return part.get("cost", 0) > 0 or part.get("credits", 0) > 0


def _rounded(part: dict[str, Any]) -> dict[str, Any]:
    """A part of the estimate as the lobby gets it: dollars to a hundredth of a cent, credits whole."""
    return {
        key: round(value) if key == "credits" else round(value, 4) if isinstance(value, float) else value
        for key, value in part.items()
    }


def lobby_cost(room: GameRoom) -> dict[str, Any] | None:
    """The host's estimate for the lobby, or None if it can't be worked out: an estimate never breaks the lobby."""
    try:
        return lobby_estimate(room)
    except Exception:
        log.exception("Could not estimate what game %s costs", room.code)
        return None
