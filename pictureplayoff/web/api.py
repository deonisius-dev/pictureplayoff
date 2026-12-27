"""JSON API used by the web app."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from typing import Any, Literal

from pydantic import BaseModel, Field
from starlette.datastructures import UploadFile
from starlette.requests import Request
from starlette.responses import FileResponse, Response
from starlette.routing import Route

from .. import __version__, config, folders, i18n
from ..content.prompts import DEFAULT_ART_STYLE_SYSTEM_INSTRUCTION
from ..custom_ai.contract import JOBS, REQUIRED_JOBS
from ..events import PICTURES, SETTINGS
from ..game import GameError
from ..game.models import ART_CHOICE_NAME, CHAT_VIDEO, CHAT_VIDEO_FAILED
from ..game.pictures import failure_message
from ..game.room import (
    PHOTOREALISTIC,
    art_name,
    opinion_headline,
    stored_music_error,
    video_failed_text,
    video_ready_text,
)
from ..game.view import build_view
from ..i18n import Msg
from ..lounge import MAX_GUESTS
from ..netinfo import lan_addresses
from ..providers import ProviderError
from ..providers.base import WRONG_KEY, music_feel
from ..providers.problems import CUT_SHORT, OTHER_COMPANY, UNKNOWN_SHAPE
from ..qr import qr_svg
from ..settings import KEY_NAMES, MIN_KEY_LENGTH, PROVIDER_FOR_KEY, SPEC_BY_KEY, clean_key, key_owner
from ..util import loads
from .common import (
    ApiError,
    api,
    attach_session,
    ctx_of,
    ensure_session,
    grant_admin,
    is_admin,
    is_local,
    ok,
    on_this_computer,
    parse_body,
    read_session,
    require_admin,
    require_this_computer,
)


# ======================================================================= bodies
class JoinBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)

log = logging.getLogger(__name__)


class CreateRoomBody(JoinBody):
    aiLanguage: str = Field(default="", max_length=200)  # the language the host's screen is in


class AddAiBody(BaseModel):
    characterId: str
    role: Literal["contestant", "observer"] = "contestant"


class NewAiBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=2000)
    role: Literal["contestant", "observer"] = "contestant"


class OptionsBody(BaseModel):
    rounds: int | None = None
    usePeople: bool | None = None
    peopleTags: list[str] | None = Field(default=None, max_length=50)
    topicDecks: list[str] | None = None  # A lobby can select every deck in the library.
    voices: bool | None = None
    videos: bool | None = None
    music: bool | None = None  # every picture gets its own soundtrack
    aiLanguage: str | None = Field(default=None, max_length=200)
    timer: bool | None = None
    timerMinutes: int | None = None
    gameplay: str | None = Field(default=None, max_length=40)  # how art styles are picked (models.GAMEPLAYS)
    styleThemes: list[str] | None = Field(default=None, max_length=50)  # Style each round: the themes to pick from
    aiPictures: str | None = Field(default=None, max_length=20)  # how every AI player paints (models.AI_PICTURES)
    chattiness: str | None = Field(default=None, max_length=20)  # how much they all talk (chatter.CHATTINESS)


class DefaultsBody(BaseModel):
    aiLanguage: str = Field(default="", max_length=200)  # the language the host's screen is in, as for a new game


class MeBody(BaseModel):
    name: str | None = None


class StartBody(BaseModel):
    voiceCheck: bool = True  # false: start even without room in the voice account for every AI player's voice


class RoundBody(BaseModel):
    # Default gameplay: how AI players paint, "choice" (photorealistic), "ai_preferred" (each in their favorite style)
    # or "ai_theme" (all in the library style artStyleId). Style each round, when an AI player picks the topic: the
    # host's style for everyone ("default", "theme" or "surprise").
    artMode: str = Field(default="default", max_length=20)
    artStyleId: str | None = Field(default=None, max_length=200)


class TopicBody(BaseModel):
    topic: str = Field(max_length=400)
    artMode: str | None = Field(default=None, max_length=20)  # Style each round: the style everyone uses
    artStyleId: str | None = Field(default=None, max_length=200)


class DrawBody(BaseModel):
    prompt: str = Field(max_length=4000)
    people: list[str] = Field(default_factory=list, max_length=20)
    artMode: str | None = Field(default=None, max_length=20)
    artStyleId: str | None = Field(default=None, max_length=200)


class DraftBody(DrawBody):
    prompt: str = Field(default="", max_length=4000)


class VoteBody(BaseModel):
    submissionId: str


class ChatBody(BaseModel):
    text: str = Field(max_length=4000)


class PauseChatBody(BaseModel):
    paused: bool


class VoiceBody(BaseModel):
    again: bool = False  # someone pressed play: try a line that couldn't be read aloud once more


class PlaybackBody(BaseModel):
    """One of the host's controls of Play all with music (``GameRoom.playback``)."""

    op: str = Field(max_length=10)
    page: str = Field(default="", max_length=40)  # the host's page that sent it: it plays the music now
    playbackId: str = Field(default="", max_length=40)
    index: int | None = Field(default=None, ge=0, le=100)
    elapsed: float | None = Field(default=None, ge=0, le=3600)  # seconds into the picture's music
    duration: float | None = Field(default=None, ge=0, le=3600)  # the music's length, once known


class CharacterBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=2000)
    regenerate: bool = False


class CharacterEditBody(BaseModel):
    change: str = Field(min_length=1, max_length=2000)  # what AI should change, such as "much more menacing"
    portrait: bool = True  # paint a new portrait from the changed profile
    voice: bool = True  # a designed voice goes, so the next one is designed from the changed profile


class RegenerateBody(BaseModel):
    parts: list[str] = Field(default_factory=lambda: ["profile", "portrait"])
    # What the maker wants in the portrait, in their own words, kept for every new portrait (None: as it was).
    portraitNotes: str | None = Field(default=None, max_length=2000)


class VoiceNotesBody(BaseModel):
    # What the maker wants the voice to sound like, in their own words, kept for every new voice (None: as it was).
    notes: str | None = Field(default=None, max_length=2000)


class ArtStyleBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)


class LoungePictureBody(BaseModel):
    prompt: str = Field(max_length=4000)  # the description, or what a character is asked to paint
    people: list[str] = Field(default_factory=list, max_length=20)
    artMode: str | None = Field(default=None, max_length=20)  # "theme", "default" (Photorealistic), "free" or "own"
    artStyleId: str | None = Field(default=None, max_length=200)
    painter: str | None = Field(default=None, max_length=200)  # a character in the Lounge (its id), or none: the person
    name: str = Field(default="", max_length=80)  # the person's name (a conversation it starts)
    aiLanguage: str | None = Field(default=None, max_length=200)  # the language the characters speak (one it starts)


class LoungeStyleBody(ArtStyleBody):
    """A new art style created in the Lounge: the Art page's form, and what a conversation it starts needs."""

    myName: str = Field(default="", max_length=80)  # the person's name (a conversation it starts)
    aiLanguage: str | None = Field(default=None, max_length=200)  # the language the characters speak (one it starts)


class LoungeInviteBody(BaseModel):
    name: str = Field(default="", max_length=80)  # the person's name in the conversation
    characterIds: list[str] = Field(default_factory=list, max_length=20)
    aiLanguage: str | None = Field(default=None, max_length=200)
    skipVoiceRoom: bool = False  # come without the voices the voice account has no room for


class LoungeOptionsBody(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    aiLanguage: str | None = Field(default=None, max_length=200)  # the language the characters speak (empty: each its own)
    voices: bool | None = None
    music: bool | None = None
    chattiness: str | None = Field(default=None, max_length=20)  # how much the characters talk (chatter.CHATTINESS)
    skipVoiceRoom: bool = False


class LoungeMusicBody(BaseModel):
    aiLanguage: str | None = Field(default=None, max_length=200)  # the music's title's language


class SettingsBody(BaseModel):
    values: dict[str, Any]


class SavedFileBody(BaseModel):
    name: str = Field(max_length=200)  # as the page saved it


class CustomCheckBody(BaseModel):
    jobs: list[Literal["text", "pictures", "voices", "music", "videos"]] | None = None  # None: every job it does
    tasks: bool = False  # also every text request (the thorough check)


class CustomSecretsBody(BaseModel):
    values: dict[str, str | None]  # a key's name in custom_ai.json -> its value (None or "": forget it)


class CustomUseBody(BaseModel):
    on: bool


class SetupKeyBody(BaseModel):
    key: str = Field(min_length=1, max_length=4000)
    # Whose it is, when its shape doesn't say (the person picked it on the setup page).
    provider: Literal["openai", "google", "xai", "elevenlabs"] | None = None


class FirstPictureBody(BaseModel):
    provider: Literal["openai", "google", "xai"] | None = None  # the setup page's company (default: the one chosen)


class DeckBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    topics: list[str] = Field(default_factory=list, max_length=5000)


class TopicIdeasBody(BaseModel):
    about: str = Field(default="", max_length=600)  # what the topics should be about (empty: the deck's name)
    name: str = Field(default="", max_length=80)  # the deck's name
    topics: list[str] = Field(default_factory=list, max_length=5000)  # the topics the deck has so far
    language: str = Field(default="", max_length=200)  # the screen's language, for a request whose own is unclear


class PinBody(BaseModel):
    pin: str = Field(default="", max_length=20)


class TagBody(BaseModel):
    tag: str = Field(min_length=1, max_length=200)


# ===================================================================== helpers
def _room_and_player(request: Request, need_player: bool = True):
    ctx = ctx_of(request)
    room = ctx.rooms.get(request.path_params["code"])
    if room is None:
        raise ApiError("That game is not running anymore.", 404)
    player = room.player_for_session(read_session(request))
    if need_player and (player is None or player.left):
        raise ApiError("Join this game first.", 403)
    return room, player


def _room_response(request: Request, room, player=None, token: str | None = None) -> Response:
    view = build_view(room, player if player is not None else room.player_for_session(read_session(request)))
    return attach_session(ok(view), token)


# ==================================================================== bootstrap
@api
async def bootstrap(request: Request) -> Response:
    ctx = ctx_of(request)
    shash, token = ensure_session(request)
    port = request.url.port or ctx.port
    admin = is_admin(request)
    data = {
        "version": __version__,
        "install": config.install_kind(),
        # Whether a newer version is out: only the people who can install it see this.
        "update": ctx.updates.status() if admin else None,
        "isAdmin": admin,
        "isLocal": is_local(request),
        "canStop": ctx.stop is not None and on_this_computer(request),
        "hasAdminPin": ctx.settings.has_admin_pin,
        "lanUrls": [f"http://{address}:{port}" for address in lan_addresses()],
        "publicUrl": ctx.settings.env.get("PICTUREPLAYOFF_PUBLIC_URL", "").strip().rstrip("/"),
        # The page that opens a phone's share sheet (static/js/share.js). None: the one on the game's own site.
        "sharePage": ctx.settings.env.get("PICTUREPLAYOFF_SHARE_PAGE"),
        "providers": ctx.providers.status(),
        # Before the first game, Home shows what the game makes: example pictures from the style library.
        "examples": _first_run_examples(ctx) if not ctx.games.count_games() else [],
        "rooms": ctx.rooms.summaries(shash),
        # The screen languages with a set of AI characters coming with the game: the lists show the set in the
        # screen's language, else English's (components.listedCharacters).
        "starterLanguages": ctx.characters.starter_languages(),
        "counts": {
            "people": len(ctx.people.list()),
            "characters": len(ctx.characters.listed(i18n.request_language(request))),
            "games": ctx.games.count_games(),
            "artStyles": len(ctx.art_styles),
        },
        "limits": {
            "maxName": config.MAX_NAME_LENGTH,
            "maxPrompt": config.MAX_PROMPT_LENGTH,
            "maxTopic": config.MAX_TOPIC_LENGTH,
            "maxChat": config.MAX_CHAT_LENGTH,
            "maxDescription": config.MAX_DESCRIPTION_LENGTH,
            "maxGuests": MAX_GUESTS,
            "maxLanguage": config.MAX_LANGUAGE_LENGTH,
        },
    }
    return attach_session(ok(data), token)


def _first_run_examples(ctx) -> list[str]:
    """Four example pictures from the shipped style library, the same all day (a new set each day)."""
    shipped = [style for style in ctx.art_styles.all() if not style.custom and style.example_urls]
    picked = random.Random(time.strftime("%Y-%m-%d")).sample(shipped, min(4, len(shipped)))
    return [style.example_urls["displayUrl"] for style in picked]


@api
async def health(request: Request) -> Response:
    """A quick "is it up?" answer. A second start on the same computer asks it to tell whether
    PicturePlayoff with the same data folder is already running, and then just opens that one."""
    ctx = ctx_of(request)
    data: dict[str, Any] = {"app": "PicturePlayoff", "version": __version__}
    if is_local(request):
        data["dataDir"] = str(ctx.paths.data)
        data["program"] = str(config.PACKAGE_DIR)
        data["gamesInPlay"] = ctx.rooms.in_play()  # the Mac app asks before it stops one
    return ok(data)


@api
async def stop_server(request: Request) -> Response:
    """Stop PicturePlayoff for everyone, the way closing its window does. Settings → About asks this, and so does
    ``--stop``, which an installer runs before it replaces the program."""
    require_this_computer(request)
    stop = ctx_of(request).stop
    if stop is None:
        raise ApiError(Msg("PicturePlayoff can't be stopped from here. Stop it where it was started."), 409)
    log.info("Stopping: asked from this computer")
    stop()
    return ok()


@api
async def check_updates(request: Request) -> Response:
    require_admin(request)
    return ok(await ctx_of(request).updates.check())


@api
async def qr(request: Request) -> Response:
    text = request.query_params.get("text", "")[:500]
    if not text:
        raise ApiError("Missing text.")
    return Response(qr_svg(text), media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=3600"})


# ======================================================================== rooms
@api
async def list_rooms(request: Request) -> Response:
    return ok({"rooms": ctx_of(request).rooms.summaries(read_session(request))})


@api
async def create_room(request: Request) -> Response:
    body = await parse_body(request, CreateRoomBody)
    ctx = ctx_of(request)
    shash, token = ensure_session(request)
    room, player = await ctx.rooms.create(body.name, shash, body.aiLanguage, i18n.current.get())
    return _room_response(request, room, player, token)


@api
async def get_room(request: Request) -> Response:
    room, player = _room_and_player(request, need_player=False)
    return _room_response(request, room, player)


@api
async def join_room(request: Request) -> Response:
    body = await parse_body(request, JoinBody)
    ctx = ctx_of(request)
    room = ctx.rooms.get(request.path_params["code"])
    if room is None:
        raise ApiError("That game is not running anymore.", 404)
    shash, token = ensure_session(request)
    player = await room.add_human(body.name, shash)
    return _room_response(request, room, player, token)


@api
async def leave_room(request: Request) -> Response:
    room, player = _room_and_player(request)
    await room.remove_player(player.id, player.id)
    return ok()


@api
async def add_ai(request: Request) -> Response:
    body = await parse_body(request, AddAiBody)
    room, player = _room_and_player(request)
    await room.add_ai(player.id, body.characterId, body.role)
    return _room_response(request, room, player)


@api
async def create_and_add_ai(request: Request) -> Response:
    body = await parse_body(request, NewAiBody)
    room, player = _room_and_player(request)
    if player.id != room.host_id:
        raise GameError("Only the host can add AI players.")
    character = await ctx_of(request).characters.create(body.name, body.description, body.role)
    await room.add_ai(player.id, character["id"], body.role)
    return _room_response(request, room, player)


@api
async def remove_player(request: Request) -> Response:
    room, player = _room_and_player(request)
    await room.remove_player(player.id, request.path_params["player_id"])
    return _room_response(request, room, player)


@api
async def update_options(request: Request) -> Response:
    body = await parse_body(request, OptionsBody)
    room, player = _room_and_player(request)
    await room.update_options(player.id, body.model_dump(exclude_none=True))
    return _room_response(request, room, player)


@api
async def restore_defaults(request: Request) -> Response:
    """The lobby's Restore defaults: every game setting as a new game has it, in the host's screen language."""
    body = await parse_body(request, DefaultsBody)
    room, player = _room_and_player(request)
    await room.restore_defaults(player.id, body.aiLanguage, i18n.current.get())
    return _room_response(request, room, player)


@api
async def update_me(request: Request) -> Response:
    body = await parse_body(request, MeBody)
    room, player = _room_and_player(request)
    await room.update_player(player.id, {key: getattr(body, key) for key in body.model_fields_set})
    return _room_response(request, room, player)


@api
async def start_game(request: Request) -> Response:
    """With AI voices on and the voice account full, a 409 with ``voiceRoom`` (``VoiceRoomNeeded``): the host picks
    voices to delete, or starts again with ``voiceCheck`` false to play without the voices there's no room for."""
    body = await parse_body(request, StartBody)
    room, player = _room_and_player(request)
    await room.start(player.id, body.voiceCheck)
    return _room_response(request, room, player)


@api
async def start_round(request: Request) -> Response:
    body = await parse_body(request, RoundBody)
    room, player = _room_and_player(request)
    await room.start_round(player.id, body.artMode, body.artStyleId)
    return _room_response(request, room, player)


@api
async def topic_suggestion(request: Request) -> Response:
    room, player = _room_and_player(request)
    return ok({"topic": room.suggest_topic(player.id)})


@api
async def choose_topic(request: Request) -> Response:
    body = await parse_body(request, TopicBody)
    room, player = _room_and_player(request)
    await room.choose_topic(player.id, body.topic, body.artMode, body.artStyleId)
    return _room_response(request, room, player)


@api
async def draw(request: Request) -> Response:
    body = await parse_body(request, DrawBody)
    room, player = _room_and_player(request)
    await room.submit_prompt(player.id, body.prompt, body.people, body.artMode, body.artStyleId)
    return _room_response(request, room, player)


@api
async def save_draft(request: Request) -> Response:
    """With a time limit: what a player has written so far, sent when time runs out if they haven't."""
    body = await parse_body(request, DraftBody)
    room, player = _room_and_player(request)
    await room.save_draft(player.id, body.prompt, body.people, body.artMode, body.artStyleId)
    return ok()


@api
async def vote(request: Request) -> Response:
    body = await parse_body(request, VoteBody)
    room, player = _room_and_player(request)
    await room.vote(player.id, body.submissionId)
    return _room_response(request, room, player)


@api
async def force_voting(request: Request) -> Response:
    room, player = _room_and_player(request)
    await room.force_voting(player.id)
    return _room_response(request, room, player)


@api
async def close_voting(request: Request) -> Response:
    room, player = _room_and_player(request)
    await room.close_voting(player.id)
    return _room_response(request, room, player)


@api
async def playback(request: Request) -> Response:
    """The host's Play all with music: every player's screen follows it, and the host's page plays the music."""
    body = await parse_body(request, PlaybackBody)
    room, player = _room_and_player(request)
    await room.playback(player.id, body.op, body.page, body.playbackId, body.index, body.elapsed, body.duration)
    return _room_response(request, room, player)


@api
async def finish_game(request: Request) -> Response:
    room, player = _room_and_player(request)
    await room.finish(player.id)
    return _room_response(request, room, player)


@api
async def rematch(request: Request) -> Response:
    room, player = _room_and_player(request)
    fresh = await ctx_of(request).rooms.rematch(room, player.id)
    return _room_response(request, fresh)


@api
async def close_room(request: Request) -> Response:
    room, player = _room_and_player(request)
    await room.close(player.id)
    return ok()


@api
async def claim_host(request: Request) -> Response:
    room, player = _room_and_player(request)
    await room.claim_host(player.id)
    return _room_response(request, room, player)


@api
async def chat(request: Request) -> Response:
    body = await parse_body(request, ChatBody)
    room, player = _room_and_player(request)
    await room.post_chat(player.id, body.text)
    return ok()


@api
async def pause_chat(request: Request) -> Response:
    """Pause chat: a person stops the AI players' chat for everyone, or resumes it."""
    body = await parse_body(request, PauseChatBody)
    room, player = _room_and_player(request)
    await room.pause_chat(player.id, body.paused)
    return ok()


@api
async def chat_voice(request: Request) -> Response:
    """An AI player's chat line read aloud, made the first time a device asks. A big screen of someone who isn't
    playing may ask too, so this needs no player of the game."""
    body = await parse_body(request, VoiceBody)
    room, _player = _room_and_player(request, need_player=False)
    rel = await room.chat_voice(request.path_params["message_id"], again=body.again)
    return ok({"url": ctx_of(request).media.url(rel)})


@api
async def chat_shown(request: Request) -> Response:
    """The host's device started reading an AI player's line aloud, or won't: it shows in everyone's chat now."""
    room, player = _room_and_player(request)
    await room.show_chat(player.id, request.path_params["message_id"])
    return ok()


# =================================================================== art styles
@api
async def art_styles(request: Request) -> Response:
    # The instructions a photorealistic picture gets, for "See the prompt" next to Photorealistic.
    return ok({"themes": ctx_of(request).art_styles.public(), "photorealisticPrompt": DEFAULT_ART_STYLE_SYSTEM_INSTRUCTION})


@api
async def art_style_prompt(request: Request) -> Response:
    """A style's instructions for the image model (kept out of the list, which they would make ~100 KB larger)."""
    style = ctx_of(request).art_styles.get(request.path_params["style_id"])
    if style is None:
        raise ApiError("This style has no prompt yet.", 404)
    return ok({"id": style.id, "prompt": style.prompt})


@api
async def art_style_example(request: Request) -> Response:
    style = ctx_of(request).art_styles.get(request.path_params["style_id"])
    if style is None or style.example_path is None:
        raise ApiError("No example picture for this style.", 404)
    return FileResponse(style.example_path, headers={"Cache-Control": "public, max-age=86400"})


@api
async def create_art_style(request: Request) -> Response:
    body = await parse_body(request, ArtStyleBody)
    return ok(await ctx_of(request).art_styles.create(body.name, body.description), 201)


@api
async def retry_art_style(request: Request) -> Response:
    return ok(await ctx_of(request).art_styles.retry(request.path_params["style_id"]))


@api
async def repaint_art_style(request: Request) -> Response:
    return ok(await ctx_of(request).art_styles.repaint(request.path_params["style_id"]))


@api
async def delete_art_style(request: Request) -> Response:
    await ctx_of(request).art_styles.delete(request.path_params["style_id"])
    return ok()


# ======================================================================= lounge
# The Lounge (lounge.py): each browser's conversation with AI characters, and the pictures made outside the games.
def _flag(request: Request, name: str) -> bool:
    return request.query_params.get(name, "").lower() in ("1", "true", "yes")


@api
async def get_lounge(request: Request) -> Response:
    return ok({"lounge": ctx_of(request).lounge.view(read_session(request))})


@api
async def update_lounge(request: Request) -> Response:
    """The conversation's options (with AI voices switched on and the voice account full, a 409 with ``voiceRoom``,
    unless ``skipVoiceRoom``). Starts the conversation when the browser has none."""
    body = await parse_body(request, LoungeOptionsBody)
    shash, token = ensure_session(request)
    view = await ctx_of(request).lounge.update(
        shash, name=body.name, language=body.aiLanguage, voices=body.voices, music=body.music,
        chattiness=body.chattiness, skip_room=body.skipVoiceRoom,
    )
    return attach_session(ok({"lounge": view}), token)


@api
async def end_lounge(request: Request) -> Response:
    await ctx_of(request).lounge.end(read_session(request))
    return ok()


@api
async def invite_to_lounge(request: Request) -> Response:
    body = await parse_body(request, LoungeInviteBody)
    shash, token = ensure_session(request)
    view = await ctx_of(request).lounge.invite(shash, body.name, body.characterIds, body.aiLanguage, body.skipVoiceRoom)
    return attach_session(ok({"lounge": view}, 201), token)


@api
async def send_guest_home(request: Request) -> Response:
    view = await ctx_of(request).lounge.send_home(read_session(request) or "", request.path_params["character_id"])
    return ok({"lounge": view})


@api
async def lounge_chat(request: Request) -> Response:
    body = await parse_body(request, ChatBody)
    return ok({"lounge": await ctx_of(request).lounge.say(read_session(request) or "", body.text)})


@api
async def lounge_line_voice(request: Request) -> Response:
    """A character's line read aloud, made the first time the browser asks."""
    body = await parse_body(request, VoiceBody)
    ctx = ctx_of(request)
    rel = await ctx.lounge.line_voice(read_session(request), request.path_params["line_id"], again=body.again)
    return ok({"url": ctx.media.url(rel)})


@api
async def list_lounge_pictures(request: Request) -> Response:
    """Pictures made outside the games, newest first: everyone's finished ones, or (``mine=1``) this browser's."""
    try:
        limit = max(1, min(100, int(request.query_params.get("limit", "48"))))
        offset = max(0, int(request.query_params.get("offset", "0")))
    except ValueError as exc:
        raise ApiError("limit and offset must be numbers.") from exc
    data = ctx_of(request).lounge.list_pictures(
        read_session(request), mine=_flag(request, "mine"), limit=limit, offset=offset, admin=is_admin(request),
    )
    return ok(data)


@api
async def create_lounge_picture(request: Request) -> Response:
    body = await parse_body(request, LoungePictureBody)
    shash, token = ensure_session(request)
    view = await ctx_of(request).lounge.create_picture(
        shash, body.prompt, body.people, body.artMode, body.artStyleId, body.painter, body.name, body.aiLanguage
    )
    return attach_session(ok({"lounge": view}, 201), token)


@api
async def create_lounge_style(request: Request) -> Response:
    """A new art style for the style library, created in this browser's conversation: the characters there react to it
    once AI has written it and painted its example."""
    body = await parse_body(request, LoungeStyleBody)
    shash, token = ensure_session(request)
    data = await ctx_of(request).lounge.create_style(shash, body.name, body.description, body.myName, body.aiLanguage)
    return attach_session(ok(data, 201), token)


def _my_picture(request: Request) -> dict[str, Any]:
    """The picture in the address, if this browser made it (or it's the computer running PicturePlayoff)."""
    row = ctx_of(request).lounge.get_picture(request.path_params["picture_id"])
    viewer = read_session(request)
    if not (viewer and row["owner"] == viewer) and not is_admin(request):
        raise ApiError(
            "This picture was made on another device. Only that device, or the computer running PicturePlayoff, can change it.",
            403,
        )
    return row


@api
async def retry_lounge_picture(request: Request) -> Response:
    row = _my_picture(request)
    return ok(await ctx_of(request).lounge.retry(row["id"], read_session(request), is_admin(request)))


@api
async def lounge_picture_music(request: Request) -> Response:
    body = await parse_body(request, LoungeMusicBody)
    row = _my_picture(request)
    picture = await ctx_of(request).lounge.add_music(row["id"], body.aiLanguage)
    return ok({**picture, "mine": row["owner"] == read_session(request), "canDelete": True})


@api
async def lounge_picture_movie(request: Request) -> Response:
    """A short movie of a picture (its Create movie), made in the background like a game's highlight video."""
    row = _my_picture(request)
    picture = await ctx_of(request).lounge.add_movie(row["id"])
    return ok({**picture, "mine": row["owner"] == read_session(request), "canDelete": True})


@api
async def delete_lounge_movie(request: Request) -> Response:
    """A picture's movie goes, and the picture stays: its maker's to do, or an admin's, like deleting the picture."""
    row = _my_picture(request)
    picture = await ctx_of(request).lounge.delete_movie(row["id"])
    return ok({**picture, "mine": row["owner"] == read_session(request), "canDelete": True})


@api
async def delete_lounge_picture(request: Request) -> Response:
    row = _my_picture(request)
    await ctx_of(request).lounge.delete_picture(row["id"])
    return ok()


# ======================================================================= topics
@api
async def get_topics(request: Request) -> Response:
    decks = ctx_of(request).topics.decks()
    return ok({"decks": decks, "canEdit": is_admin(request), "aiTopics": config.AI_DECK_TOPICS})


@api
async def create_deck(request: Request) -> Response:
    require_admin(request)
    body = await parse_body(request, DeckBody)
    return ok(ctx_of(request).topics.create_deck(body.name, body.topics), 201)


@api
async def update_deck(request: Request) -> Response:
    require_admin(request)
    body = await parse_body(request, DeckBody)
    return ok(ctx_of(request).topics.update_deck(request.path_params["deck_id"], body.name, body.topics))


@api
async def delete_deck(request: Request) -> Response:
    require_admin(request)
    ctx = ctx_of(request)
    deck_id = request.path_params["deck_id"]
    ctx.topics.delete_deck(deck_id)
    for room in list(ctx.rooms.rooms.values()):
        await room.forget_topic_deck(deck_id)
    return ok()


@api
async def topic_ideas(request: Request) -> Response:
    """Topics AI writes for a deck being made or edited. Nothing is saved: they go into the deck's editor."""
    require_admin(request)
    body = await parse_body(request, TopicIdeasBody)
    topics = await ctx_of(request).topics.write_topics(body.about, body.name, body.topics, body.language)
    return ok({"topics": topics})


# ===================================================================== settings
def _settings_view(request: Request) -> dict[str, Any]:
    """Everything the Settings page shows (secrets masked)."""
    ctx = ctx_of(request)
    admin = is_admin(request)
    data = ctx.settings.public_view()
    data["canEdit"] = admin
    data["isLocal"] = is_local(request)
    data["providers"] = ctx.providers.status()
    data["dataDir"] = str(ctx.paths.data) if admin else ""
    return data


@api
async def get_settings(request: Request) -> Response:
    return ok(_settings_view(request))


@api
async def put_settings(request: Request) -> Response:
    require_admin(request)
    body = await parse_body(request, SettingsBody)
    ctx = ctx_of(request)
    if "ai_source" in body.values:  # Custom AI runs code from this computer's disk: its own switch (use_custom_ai)
        raise ApiError(Msg("Switch to Custom AI with its own button in AI settings."))
    switched: dict[str, str] = {}
    try:
        ctx.settings.update(body.values)
        # A newly saved key takes over jobs that can't run, unless this request also picks providers.
        if not any(key.endswith("_provider") for key in body.values):
            for key, value in body.values.items():
                if value:
                    switched.update(ctx.settings.adopt_new_key(key))
    except ValueError as exc:
        raise ApiError(str(exc)) from exc
    ctx.hub.publish(SETTINGS)
    return ok({**_settings_view(request), "switched": switched})


@api
async def reset_setting(request: Request) -> Response:
    """Forget a saved value, so the setting follows its default again (which can change with new versions)."""
    require_admin(request)
    key = request.path_params["key"]
    if key not in SPEC_BY_KEY:
        raise ApiError("Unknown setting.", 404)
    ctx = ctx_of(request)
    try:
        ctx.settings.reset(key)
    except ValueError as exc:
        raise ApiError(str(exc)) from exc
    ctx.hub.publish(SETTINGS)
    return ok(_settings_view(request))


@api
async def test_provider(request: Request) -> Response:
    """A tiny real request with a saved key (Settings' Test, the setup page's Check again). What it finds is kept:
    Home and Settings show a key that needs attention."""
    require_admin(request)
    provider = request.path_params["provider"]
    if provider not in KEY_NAMES:
        raise ApiError("Unknown provider.", 404)
    ctx = ctx_of(request)
    check = await asyncio.to_thread(ctx.providers.test, provider)
    if ctx.settings.has(KEY_NAMES[provider]) and ctx.settings.record_check(provider, check.ok, check.problem, check.message):
        ctx.hub.publish(SETTINGS)
    return ok({"ok": check.ok, "message": check.message, "problem": check.problem})


# ==================================================================== custom AI
# A host's own AI, connected from a folder on this computer by their coding agent (custom_ai/). Creating and showing
# the folder, and switching the game to it, only work on this computer: the admin PIN isn't enough, since that runs
# the folder's code. Checking it and typing its keys need an admin, like the companies' keys.
def _custom_view(request: Request) -> dict[str, Any]:
    ctx = ctx_of(request)
    custom = ctx.providers.custom
    data = {**custom.view(), **custom.details(ctx.paths.data), "on": ctx.providers.custom_on()}
    data["thisComputer"] = on_this_computer(request)
    return data


@api
async def get_custom_ai(request: Request) -> Response:
    require_admin(request)
    return ok(await asyncio.to_thread(_custom_view, request))


@api
async def create_custom_ai(request: Request) -> Response:
    """Make the custom AI folder, with AGENTS.md for the host's coding agent and the starting files."""
    require_this_computer(request)
    from ..custom_ai.folder import create

    ctx = ctx_of(request)
    if ctx.providers.custom.folder is None:
        raise ApiError(Msg("Custom AI needs a data folder."))
    try:
        await asyncio.to_thread(create, ctx.providers.custom, ctx.paths.data)
    except OSError as exc:
        raise ApiError(Msg("The custom AI folder couldn't be made: {error}", error=str(exc))) from exc
    ctx.hub.publish(SETTINGS)
    return ok(await asyncio.to_thread(_custom_view, request))


@api
async def show_custom_ai(request: Request) -> Response:
    """Open the custom AI folder in Finder or Explorer, on this computer."""
    require_this_computer(request)
    folder = ctx_of(request).providers.custom.folder
    if folder is None or not folder.is_dir():
        raise ApiError(Msg("There's no custom AI folder yet."))
    try:
        folders.open_folder(folder)
    except OSError as exc:
        raise ApiError(Msg("The folder couldn't be opened here. It's at {path}", path=str(folder))) from exc
    return ok({"opened": True})


@api
async def show_saved_file(request: Request) -> Response:
    """Show a picture or a video that a browser on this computer has just saved, in its Downloads folder. ``name`` in the
    answer is what the file is really called, or "" when only the folder could be opened."""
    require_this_computer(request)
    body = await parse_body(request, SavedFileBody)
    if not folders.is_file_name(body.name):
        raise ApiError(Msg("That isn't the name of a file."))
    try:
        name = await asyncio.to_thread(folders.show_file, await asyncio.to_thread(folders.downloads), body.name)
    except OSError as exc:
        raise ApiError(Msg("The folder couldn't be opened here. Look for {name} in Downloads.", name=body.name)) from exc
    return ok({"name": name})


@api
async def check_custom_ai(request: Request) -> Response:
    """Check the custom AI with real requests, the way the check command does. It may cost a little on a paid
    service, so it runs only when asked. It runs in the background (a video can take many minutes): the page follows
    each job's row as its result comes in."""
    require_admin(request)
    body = await parse_body(request, CustomCheckBody)
    from ..custom_ai.checks import run as run_checks

    ctx = ctx_of(request)
    custom = ctx.providers.custom
    if not custom.exists():
        raise ApiError(Msg("There's no custom AI folder yet."))
    if custom.checking:
        raise ApiError(Msg("A check is running already."), 409)
    if body.jobs:
        jobs = list(body.jobs)
    else:
        manifest = await asyncio.to_thread(custom.manifest)
        jobs = [job for job in JOBS if manifest is not None and manifest.offers(job)] or list(REQUIRED_JOBS)
    custom.checking = set(jobs)
    ctx.hub.publish(SETTINGS)

    async def check() -> None:
        try:
            await asyncio.to_thread(run_checks, custom, jobs, body.tasks)
        except Exception:  # a broken adapter is a failed check, not a crash: this is only a bug of the game's own
            log.exception("The custom AI's check failed")
        finally:
            custom.checking = set()
            ctx.hub.publish(SETTINGS)

    custom.check_task = asyncio.create_task(check(), name="custom-ai-check")
    return ok(await asyncio.to_thread(_custom_view, request))


@api
async def save_custom_ai_secrets(request: Request) -> Response:
    """The keys the custom AI asks for in its custom_ai.json, typed on the Settings page."""
    require_admin(request)
    body = await parse_body(request, CustomSecretsBody)
    ctx = ctx_of(request)
    custom = ctx.providers.custom
    manifest = await asyncio.to_thread(custom.manifest)
    known = {secret.name for secret in manifest.secrets} if manifest is not None else set()
    for name, value in body.values.items():
        if name not in known:
            raise ApiError(Msg("Your custom AI doesn't ask for a key called {name}.", name=name))
        custom.save_secret(name, clean_key(value) if value else None)
    ctx.hub.publish(SETTINGS)
    return ok(await asyncio.to_thread(_custom_view, request))


@api
async def use_custom_ai(request: Request) -> Response:
    """Where the game's AI comes from: Custom AI (on this computer only, once its text and pictures pass their checks)
    or the AI companies."""
    body = await parse_body(request, CustomUseBody)
    ctx = ctx_of(request)
    if body.on:
        require_this_computer(request)
        if not await asyncio.to_thread(ctx.providers.custom.can_play):
            raise ApiError(Msg("Your custom AI's text and pictures must pass their checks first."))
        ctx.settings.update({"ai_source": "custom"})
    else:
        require_admin(request)
        ctx.settings.update({"ai_source": "companies"})
    ctx.hub.publish(SETTINGS)
    return ok(_settings_view(request))


# ======================================================================== setup
@api
async def setup_key(request: Request) -> Response:
    """A key pasted on the setup page. Its shape says whose it is (else the person picks the company), then a tiny real
    request checks it before anything is saved. A key its company doesn't know isn't saved. Any other is, with what the
    check found: a key that works but can't pay for pictures yet is the next step's, and a busy company passes.
    A new OpenAI, Google or xAI key takes over the jobs that can't run, as in Settings."""
    require_admin(request)
    body = await parse_body(request, SetupKeyBody)
    ctx = ctx_of(request)
    key = clean_key(body.key)
    owner = key_owner(key)
    if owner == "":
        return ok({"ok": False, "saved": False, "provider": "", "problem": "other_company", "message": OTHER_COMPANY})
    provider = owner or body.provider
    if not provider:
        return ok({"ok": False, "saved": False, "provider": "", "problem": "unknown_shape", "message": UNKNOWN_SHAPE})
    if len(key) < MIN_KEY_LENGTH:
        return ok({"ok": False, "saved": False, "provider": provider, "problem": "cut_short", "message": CUT_SHORT})
    check = await asyncio.to_thread(ctx.providers.test, provider, key)
    if check.problem == WRONG_KEY:
        return ok({"ok": False, "saved": False, "provider": provider, "problem": WRONG_KEY, "message": check.message})
    name = KEY_NAMES[provider]
    ctx.settings.update({name: key})
    switched: dict[str, str] = {}
    if name in PROVIDER_FOR_KEY:
        # The company set up here writes and paints from now on: the setup page says so ("Using OpenAI for text and
        # pictures"). Videos move too when the company chosen for them can't run.
        switched = ctx.settings.adopt_new_key(name)
        chosen = {role: provider for role in ("text_provider", "image_provider") if ctx.settings.get(role) != provider}
        if chosen:
            ctx.settings.update(chosen)
            switched.update(chosen)
    ctx.settings.record_check(provider, check.ok, check.problem, check.message)
    ctx.hub.publish(SETTINGS)
    return ok({
        "ok": check.ok, "saved": True, "provider": provider, "problem": check.problem, "message": check.message,
        "switched": switched, "providers": ctx.providers.status(),
    })


# The setup page's first picture, the proof that painting works: something cheerful with nobody in it.
FIRST_PICTURES = (
    Msg("A hermit crab who moved into a teacup"),
    Msg("A snowman on a sunny beach holiday"),
    Msg("A tiny dragon toasting marshmallows over a candle"),
    Msg("A cat conducting an orchestra of kittens"),
    Msg("A lighthouse keeper's cozy kitchen on a stormy night"),
)


@api
async def setup_first_picture(request: Request) -> Response:
    """Paint one picture with the AI chosen for pictures, kept with this browser's pictures in the Gallery. It proves
    what a text check can't: that the account may paint (Google has no free pictures). A failure says why, in plain
    words, and what stands in the way is kept for Home and Settings."""
    require_admin(request)
    body = await parse_body(request, FirstPictureBody)
    ctx = ctx_of(request)
    shash, token = ensure_session(request)
    provider = body.provider or ctx.providers.image().id
    if provider in KEY_NAMES and not ctx.settings.has(KEY_NAMES[provider]):
        raise ApiError(Msg("Paste your key first."))
    prompt = random.choice(FIRST_PICTURES)
    try:
        picture = await ctx.lounge.first_picture(shash, str.__str__(prompt), provider)
    except ProviderError as exc:
        if ctx.providers.note(provider, exc):
            ctx.hub.publish(SETTINGS)
        return attach_session(
            ok({"ok": False, "provider": provider, "problem": exc.problem, "message": failure_message(exc, provider)}),
            token,
        )
    if provider in KEY_NAMES and ctx.settings.record_check(provider, True):
        ctx.hub.publish(SETTINGS)
    return attach_session(ok({"ok": True, "provider": provider, "picture": picture, "prompt": prompt}), token)


_pin_failures: dict[str, list[float]] = {}
PIN_ATTEMPTS = 5
PIN_LOCKOUT_SECONDS = 60.0


@api
async def unlock_admin(request: Request) -> Response:
    body = await parse_body(request, PinBody)
    ctx = ctx_of(request)
    if not ctx.settings.has_admin_pin:
        raise ApiError("No admin PIN is set. Set one on the host computer first.", 400)
    client = request.client.host if request.client else "?"
    now = time.monotonic()
    recent = [t for t in _pin_failures.get(client, []) if now - t < PIN_LOCKOUT_SECONDS]
    if len(recent) >= PIN_ATTEMPTS:
        raise ApiError("Too many wrong PINs. Wait a minute and try again.", 429)
    if not ctx.settings.check_admin_pin(body.pin):
        _pin_failures[client] = [*recent, now]
        await asyncio.sleep(1.0)
        raise ApiError("That PIN is not right.", 403)
    _pin_failures.pop(client, None)
    response = ok({"isAdmin": True})
    grant_admin(response)
    return response


@api
async def set_admin_pin(request: Request) -> Response:
    require_admin(request)
    body = await parse_body(request, PinBody)
    try:
        ctx_of(request).settings.set_admin_pin(body.pin.strip() or None)
    except ValueError as exc:
        raise ApiError(str(exc)) from exc
    return ok({"hasAdminPin": ctx_of(request).settings.has_admin_pin})


# ======================================================================= people
async def _read_upload(value: Any) -> bytes | None:
    if isinstance(value, UploadFile):
        data = await value.read()
        if len(data) > config.MAX_UPLOAD_BYTES:
            raise ApiError("Photos must be smaller than 20 MB.")
        return data or None
    return None


def _form_tags(value: Any) -> list[str] | None:
    """Tags arrive as a JSON list in the ``tags`` form field. No field means "leave them as they are"."""
    if value is None:
        return None
    tags = loads(str(value), None)
    if not isinstance(tags, list):
        raise ApiError("Tags must be a list of names.")
    return [str(tag) for tag in tags]


@api
async def list_people(request: Request) -> Response:
    people = ctx_of(request).people
    return ok({"people": people.list(), "tags": people.tags()})


@api
async def create_person(request: Request) -> Response:
    async with request.form(max_part_size=config.MAX_UPLOAD_BYTES) as form:
        front = await _read_upload(form.get("front"))
        side = await _read_upload(form.get("side"))
        person = await asyncio.to_thread(
            ctx_of(request).people.create,
            str(form.get("name") or ""),
            str(form.get("description") or ""),
            front,
            side,
            _form_tags(form.get("tags")),
        )
    return ok(person, 201)


@api
async def update_person(request: Request) -> Response:
    async with request.form(max_part_size=config.MAX_UPLOAD_BYTES) as form:
        front = await _read_upload(form.get("front"))
        side = await _read_upload(form.get("side"))
        person = await asyncio.to_thread(
            ctx_of(request).people.update,
            request.path_params["person_id"],
            str(form.get("name") or ""),
            str(form.get("description") or ""),
            front,
            side,
            str(form.get("removeSide") or "").lower() in ("1", "true", "yes"),
            _form_tags(form.get("tags")),
        )
    return ok(person)


@api
async def delete_person(request: Request) -> Response:
    ctx_of(request).people.delete(request.path_params["person_id"])
    return ok()


@api
async def remove_people_tag(request: Request) -> Response:
    """Delete a tag from everyone on the People page. The people stay."""
    body = await parse_body(request, TagBody)
    ctx = ctx_of(request)
    changed = ctx.people.remove_tag(body.tag)
    for room in list(ctx.rooms.rooms.values()):
        await room.forget_people_tag(body.tag)
    return ok({"changed": changed, "tags": ctx.people.tags()})


# =================================================================== characters
@api
async def list_characters(request: Request) -> Response:
    return ok({"characters": ctx_of(request).characters.list()})


@api
async def create_character(request: Request) -> Response:
    body = await parse_body(request, CharacterBody)
    return ok(await ctx_of(request).characters.create(body.name, body.description), 201)


@api
async def update_character(request: Request) -> Response:
    body = await parse_body(request, CharacterBody)
    return ok(
        await ctx_of(request).characters.update(
            request.path_params["character_id"], body.name, body.description, body.regenerate
        )
    )


@api
async def edit_character(request: Request) -> Response:
    """AI changes the character as someone asks ("much more menacing and evil"), in the background."""
    body = await parse_body(request, CharacterEditBody)
    characters = ctx_of(request).characters
    return ok(await characters.edit(request.path_params["character_id"], body.change, body.portrait, body.voice))


@api
async def regenerate_character(request: Request) -> Response:
    body = await parse_body(request, RegenerateBody)
    characters = ctx_of(request).characters
    return ok(await characters.regenerate(request.path_params["character_id"], body.parts, body.portraitNotes))


@api
async def character_voice_sample(request: Request) -> Response:
    """The character's sample, with a voice made first if it has none (Create voice, which sends what the voice should
    sound like: ``notes``)."""
    body = await parse_body(request, VoiceNotesBody)
    ctx = ctx_of(request)
    url = await ctx.characters.voice_sample(
        request.path_params["character_id"], ctx.rooms.characters_in_use(), body.notes
    )
    return ok({"url": url})


@api
async def character_new_voice(request: Request) -> Response:
    """Another voice for the character (New voice), designed with ``notes`` when given, and its sample."""
    body = await parse_body(request, VoiceNotesBody)
    ctx = ctx_of(request)
    url = await ctx.characters.new_voice(request.path_params["character_id"], ctx.rooms.characters_in_use(), body.notes)
    return ok({"url": url})


@api
async def character_recording(request: Request) -> Response:
    """A recording of someone speaking (the form's ``recording`` file) to clone the character's voice from. Answers
    with a sample in the new voice."""
    ctx = ctx_of(request)
    async with request.form(max_part_size=config.MAX_UPLOAD_BYTES) as form:
        upload = form.get("recording")
        if not isinstance(upload, UploadFile):
            raise ApiError("Choose a recording first.")
        audio = await upload.read()
        filename = upload.filename or ""
    url = await ctx.characters.set_recording(
        request.path_params["character_id"], audio, filename, ctx.rooms.characters_in_use()
    )
    return ok({"url": url})


@api
async def delete_character_voice(request: Request) -> Response:
    """The character's voice leaves the voice account, to make room for another: someone picked it when the account
    was full. Never one of a character in an open game. ``freed``: whether that made room (false: it was gone)."""
    ctx = ctx_of(request)
    freed = await ctx.characters.remove_voice(request.path_params["character_id"], ctx.rooms.characters_in_use())
    return ok({"freed": freed})


@api
async def remove_character_recording(request: Request) -> Response:
    """The character's voice is designed again instead of cloned from its recording."""
    return ok(await ctx_of(request).characters.remove_recording(request.path_params["character_id"]))


@api
async def delete_character(request: Request) -> Response:
    ctx = ctx_of(request)
    character_id = request.path_params["character_id"]
    for room in ctx.rooms.rooms.values():
        if room.phase not in ("lobby", "closed", "final") and any(
            p.character_id == character_id and not p.left for p in room.players.values()
        ):
            raise ApiError("This character is playing in a game right now. Delete it after the game.")
    await ctx.characters.delete(character_id)
    return ok()


@api
async def reset_character_memory(request: Request) -> Response:
    """Reset memory: the character forgets every game so far (its diary and its record), in a game it's playing
    too. The topics it picked are kept, so it doesn't pick them again."""
    ctx = ctx_of(request)
    character_id = request.path_params["character_id"]
    ctx.characters.get_row(character_id)
    await ctx.memories.reset(character_id)
    await ctx.rooms.forget_memory(character_id)
    return ok(ctx.characters.public(ctx.characters.get_row(character_id)))


# ====================================================================== gallery
def _archive_players(ctx, players: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "id": p["id"],
            "name": p["name"],
            "kind": p["kind"],
            "role": p["role"],
            "color": p["color"],
            "isHost": bool(p["is_host"]),
            "avatarUrl": ctx.media.url(p["avatar_image"]) if p["avatar_image"] else "",
            "score": p["score"],
            "votesReceived": p["votes_received"],
            "background": p["background"],
        }
        for p in players
    ]


def _champions(players: list[dict[str, Any]]) -> list[str]:
    contestants = [p for p in players if p["role"] == "contestant"]
    if not contestants:
        return []
    best = max((p["score"], p["votes_received"]) for p in contestants)
    if best[0] == 0:
        return []
    return [p["id"] for p in contestants if (p["score"], p["votes_received"]) == best]


@api
async def list_games(request: Request) -> Response:
    ctx = ctx_of(request)
    try:
        limit = max(1, min(100, int(request.query_params.get("limit", "40"))))
        offset = max(0, int(request.query_params.get("offset", "0")))
    except ValueError as exc:
        raise ApiError("limit and offset must be numbers.") from exc
    games = []
    for game in ctx.games.list_games(limit, offset):
        games.append(
            {
                "id": game["id"],
                "status": game["status"],
                "createdAt": game["created_at"],
                "startedAt": game["started_at"],
                "finishedAt": game["finished_at"],
                "updatedAt": game["updated_at"],
                "roundsPlayed": game["rounds_played"],
                "totalRounds": game["total_rounds"],
                "players": _archive_players(ctx, game["players"]),
                "champions": _champions(game["players"]),
                "covers": [ctx.media.variant_url(cover["image_path"], "thumb") for cover in game["covers"]][:4],
            }
        )
    return ok({"games": games, "total": ctx.games.count_games(), "canDelete": is_admin(request)})


@api
async def get_game(request: Request) -> Response:
    ctx = ctx_of(request)
    archive = ctx.games.get_archive(request.path_params["game_id"])
    if archive is None:
        raise ApiError("That game is not in the gallery.", 404)
    game = archive["game"]
    live = any(
        room.game_id == game["id"] and room.phase not in ("final", "closed") for room in ctx.rooms.rooms.values()
    )
    # Lines a game still being played doesn't show yet: waiting for their voice, or for their time (votes after results).
    held = {
        m.id for room in ctx.rooms.rooms.values() if room.game_id == game["id"] for m in room.chat if m.held or m.reveal_at
    }
    names = {p["id"]: p["name"] for p in archive["players"]}
    authors = {s["id"]: names.get(s["player_id"]) for s in archive["submissions"]}
    # Whether a picture won its round: in games from version 1.1.0, a winner could pick any picture of the round
    # for its highlight video.
    round_winners = {r["number"]: set(loads(r["winner_player_ids"], [])) for r in archive["rounds"]}
    authors_by_picture = {s["id"]: s["player_id"] for s in archive["submissions"]}

    def chat_text(message: Any) -> str:
        """What a chat message says. The game's own lines about a video are written anew, so they translate."""
        author, number = authors.get(message["submission_id"]), message["round_number"]
        if message["kind"] == CHAT_VIDEO:
            winning = authors_by_picture.get(message["submission_id"]) in round_winners.get(number, set())
            return video_ready_text(author, number, winning)
        if message["kind"] == CHAT_VIDEO_FAILED:
            return video_failed_text(author, number)
        return message["text"]
    rounds = []
    for round_row in archive["rounds"]:
        if live and round_row["status"] != "results":
            continue  # the round is still being played: its pictures stay anonymous
        submissions = [s for s in archive["submissions"] if s["round_id"] == round_row["id"]]
        votes = [v for v in archive["votes"] if v["round_id"] == round_row["id"]]
        comments = [c for c in archive["comments"] if c["round_id"] == round_row["id"]]
        by_id = {s["id"]: s for s in submissions}
        winners = loads(round_row["winner_player_ids"], [])
        rounds.append(
            {
                "number": round_row["number"],
                "topic": round_row["topic"],
                "status": round_row["status"],
                "artStyleName": art_name(round_row["art_style_name"], ctx.art_styles.get(round_row["art_style_id"]))
                or (PHOTOREALISTIC if round_row["art_style_mode"] == "default" else ART_CHOICE_NAME),
                "artStyleMode": round_row["art_style_mode"],
                "chooserId": round_row["chooser_player_id"],
                "winners": winners,
                "submissions": sorted(
                    [
                        {
                            "id": s["id"],
                            "playerId": s["player_id"],
                            "prompt": s["prompt"],
                            "why": s["why"],
                            "people": loads(s["people_refs"], []),
                            "artStyleName": art_name(s["art_style_name"], ctx.art_styles.get(s["art_style_id"])),
                            "votes": sum(1 for v in votes if v["submission_id"] == s["id"]),
                            "voterIds": [v["voter_player_id"] for v in votes if v["submission_id"] == s["id"]],
                            "isWinner": s["player_id"] in winners,
                            **ctx.media.image_urls(s["image_path"]),
                            **_archive_music(ctx, s),
                        }
                        for s in submissions
                    ],
                    key=lambda item: -item["votes"],
                ),
                "votes": [
                    {
                        "voterId": v["voter_player_id"],
                        "submissionId": v["submission_id"],
                        "authorId": by_id[v["submission_id"]]["player_id"] if v["submission_id"] in by_id else None,
                        "feedback": v["feedback"],
                    }
                    for v in votes
                ],
                "comments": [
                    {
                        "observerId": c["observer_player_id"],
                        "submissionId": c["submission_id"],
                        "authorId": by_id[c["submission_id"]]["player_id"] if c["submission_id"] in by_id else None,
                        "feedback": c["feedback"],
                    }
                    for c in comments
                ],
                "video": (
                    {
                        "status": round_row["video_status"],
                        "url": ctx.media.url(round_row["video_path"]) if round_row["video_path"] else "",
                        "error": round_row["video_error"] or "",
                        "playerId": by_id[round_row["video_submission_id"]]["player_id"]
                        if round_row["video_submission_id"] in by_id else None,
                        "submissionId": round_row["video_submission_id"],  # the picture it was made from
                    }
                    if round_row["video_status"] else None
                ),
            }
        )
    return ok(
        {
            "id": game["id"],
            "status": game["status"],
            "createdAt": game["created_at"],
            "finishedAt": game["finished_at"],
            "totalRounds": game["total_rounds"],
            "options": loads(game["options"], {}),
            "players": _archive_players(ctx, archive["players"]),
            "champions": _champions(archive["players"]),
            "rounds": rounds,
            "live": live,
            "chat": [
                {
                    "id": m["id"],
                    "playerId": m["player_id"],
                    "authorName": m["author_name"],
                    "text": chat_text(m),
                    "noResponse": bool(m["no_response"]),
                    "kind": m["kind"],
                    "headline": (
                        opinion_headline(m["kind"], authors.get(m["submission_id"]))
                        if m["kind"] in ("vote", "comment") and m["headline"] else m["headline"]
                    ),
                    "round": m["round_number"],
                    "createdAt": m["created_at"],
                }
                for m in archive["chat"]
                if m["id"] not in held  # a line waiting for its voice in the game shows here once it's read aloud
            ],
            "canDelete": is_admin(request),
        }
    )


def _archive_music(ctx: Any, row: dict[str, Any]) -> dict[str, Any]:
    """A saved picture's music (as ``view.music_view`` gives it in a game): composing, ready to play with its title, or
    why it couldn't be made. Nothing for a picture without music."""
    status = row["music_status"]
    if not status:
        return {}
    idea = loads(row["music_idea"], {}) if row["music_idea"] else {}
    ready = status == "ready" and bool(row["music_path"])
    return {
        "musicStatus": status,
        "musicUrl": ctx.media.url(row["music_path"]) if ready else "",
        "musicFeel": music_feel(idea) if ready else {},
        "musicTitle": str(idea.get("title") or "") if ready and isinstance(idea, dict) else "",
        "musicError": stored_music_error(row["music_error"]) if status == "failed" else "",
    }


@api
async def gallery_pictures(request: Request) -> Response:
    """Finished pictures from every game, in random order, with their topic and who made them: what the
    slideshow and the brick breaker show while players wait for the pictures of a round. Only rounds whose
    results are in, so it can't give a ballot away."""
    ctx = ctx_of(request)
    try:
        limit = max(1, min(120, int(request.query_params.get("limit", "60"))))
    except ValueError:
        limit = 60
    pictures = [
        {
            "id": row["id"],
            "gameId": row["game_id"],
            "round": row["number"],
            "topic": row["topic"] or "",
            "isWinner": row["player_id"] in loads(row["winner_player_ids"], []),
            "author": {
                "name": row["name"],
                "kind": row["kind"],
                "color": row["color"],
                "avatarUrl": ctx.media.url(row["avatar_image"]) if row["avatar_image"] else "",
            },
            **ctx.media.image_urls(row["image_path"]),
        }
        for row in ctx.games.random_pictures(limit)
    ]
    return ok({"pictures": pictures})


@api
async def gallery_movies(request: Request) -> Response:
    """The Gallery's Movies: every winner video from every game, newest first, each with its round's topic, the
    winning picture it was made from (its poster) and who made that picture (only rounds whose results are in), and
    every movie made in the Lounge, with its picture and who painted it when a character did (never whose it is).
    ``canDelete``: an admin may delete any of them, but not one from a game still being played, and whoever made a
    Lounge picture its movie."""
    ctx = ctx_of(request)
    admin, viewer = is_admin(request), read_session(request)
    playing = {room.game_id for room in ctx.rooms.rooms.values() if room.phase not in ("final", "closed")}
    try:
        limit = max(1, min(100, int(request.query_params.get("limit", "48"))))
        offset = max(0, int(request.query_params.get("offset", "0")))
    except ValueError as exc:
        raise ApiError("limit and offset must be numbers.") from exc
    rows = ctx.games.movies(limit, offset)
    movies = [
        {**_lounge_movie(ctx, row), "canDelete": admin or (viewer is not None and row["owner"] == viewer)}
        if row["source"] == "lounge" else {**_game_movie(ctx, row), "canDelete": admin and row["game_id"] not in playing}
        for row in rows
    ]
    return ok({"movies": movies, "total": ctx.games.count_movies()})


def _real_people(row: dict[str, Any]) -> list[str]:
    """The real people in a movie's picture, not the AI players or characters in it: whoever shares it is reminded to
    ask them first (static/js/share.js)."""
    ai = {name.lower() for name in (row["ai_names"] or "").split("\n")}
    return [name for name in loads(row["people_refs"], []) if name.lower() not in ai]


def _game_movie(ctx: Any, row: dict[str, Any]) -> dict[str, Any]:
    """A game's winner video, as the Gallery's Movies show it: the winning picture it was made from is its poster."""
    return {
        "source": "game",
        "id": row["id"],
        "gameId": row["game_id"],
        "round": row["number"],
        "topic": row["topic"] or "",
        "videoUrl": ctx.media.url(row["video_path"]),
        "pictureId": row["video_submission_id"],
        "prompt": row["prompt"] or "",
        "people": _real_people(row),
        "madeAt": row["made_at"],
        "gameCreatedAt": row["game_created_at"],
        "author": {
            "name": row["name"],
            "kind": row["kind"],
            "color": row["color"],
            "avatarUrl": ctx.media.url(row["avatar_image"]) if row["avatar_image"] else "",
        } if row["player_id"] else None,
        **(ctx.media.image_urls(row["image_path"]) if row["image_path"] else {}),
    }


def _lounge_movie(ctx: Any, row: dict[str, Any]) -> dict[str, Any]:
    """A movie made in the Lounge, as the Gallery's Movies show it: its picture is its poster."""
    return {
        "source": "lounge",
        "id": row["id"],
        "videoUrl": ctx.media.url(row["video_path"]),
        "pictureId": row["id"],
        "prompt": row["prompt"] or "",
        "people": _real_people(row),
        "request": row["request"] or "",
        "painter": {"name": row["painter_name"]} if row["painter_name"] else None,
        "madeAt": row["made_at"],
        **(ctx.media.image_urls(row["image_path"]) if row["image_path"] else {}),
    }


def _require_not_playing(ctx: Any, game_id: str) -> None:
    """The gallery deletes nothing from a game still being played: its rounds are still on everyone's screens."""
    for room in ctx.rooms.rooms.values():
        if room.game_id == game_id and room.phase not in ("final", "closed"):
            raise ApiError("This game is still being played.")


@api
async def delete_game(request: Request) -> Response:
    require_admin(request)
    ctx = ctx_of(request)
    game_id = request.path_params["game_id"]
    _require_not_playing(ctx, game_id)
    ctx.games.delete_game(game_id)
    ctx.media.delete_folder(f"games/{game_id}")
    return ok()


@api
async def delete_game_picture(request: Request) -> Response:
    """One picture leaves the gallery, with its round's highlight video if that was made from it."""
    require_admin(request)
    ctx = ctx_of(request)
    game_id = request.path_params["game_id"]
    _require_not_playing(ctx, game_id)
    picture = ctx.games.game_picture(game_id, request.path_params["picture_id"])
    if picture is None:
        raise ApiError("That picture is not in the gallery.", 404)
    ctx.games.delete_picture(picture["id"])
    ctx.media.delete(picture["image_path"])
    ctx.media.delete(picture["music_path"])
    if picture["video_submission_id"] == picture["id"] and picture["video_path"]:
        ctx.media.delete(picture["video_path"])
    return ok()


@api
async def delete_game_movie(request: Request) -> Response:
    """A round's highlight video leaves the gallery. The winning picture it was made from stays."""
    require_admin(request)
    ctx = ctx_of(request)
    game_id = request.path_params["game_id"]
    _require_not_playing(ctx, game_id)
    rel = ctx.games.delete_movie(game_id, request.path_params["number"])
    if rel is None:
        raise ApiError("That movie is not in the gallery.", 404)
    ctx.media.delete(rel)
    ctx.hub.publish(PICTURES)  # every page showing the Gallery's Movies asks again
    return ok()


ROUTES = [
    Route("/api/bootstrap", bootstrap),
    Route("/api/health", health),
    Route("/api/stop", stop_server, methods=["POST"]),
    Route("/api/updates/check", check_updates, methods=["POST"]),
    Route("/api/qr.svg", qr),
    Route("/api/rooms", list_rooms),
    Route("/api/rooms", create_room, methods=["POST"]),
    Route("/api/rooms/{code}", get_room),
    Route("/api/rooms/{code}/join", join_room, methods=["POST"]),
    Route("/api/rooms/{code}/leave", leave_room, methods=["POST"]),
    Route("/api/rooms/{code}/ai", add_ai, methods=["POST"]),
    Route("/api/rooms/{code}/ai/new", create_and_add_ai, methods=["POST"]),
    Route("/api/rooms/{code}/players/{player_id}", remove_player, methods=["DELETE"]),
    Route("/api/rooms/{code}/options", update_options, methods=["PATCH"]),
    Route("/api/rooms/{code}/options/defaults", restore_defaults, methods=["POST"]),
    Route("/api/rooms/{code}/me", update_me, methods=["PATCH"]),
    Route("/api/rooms/{code}/start", start_game, methods=["POST"]),
    Route("/api/rooms/{code}/round", start_round, methods=["POST"]),
    Route("/api/rooms/{code}/topic-suggestion", topic_suggestion),
    Route("/api/rooms/{code}/topic", choose_topic, methods=["POST"]),
    Route("/api/rooms/{code}/draw", draw, methods=["POST"]),
    Route("/api/rooms/{code}/draft", save_draft, methods=["PUT"]),
    Route("/api/rooms/{code}/vote", vote, methods=["POST"]),
    Route("/api/rooms/{code}/force-voting", force_voting, methods=["POST"]),
    Route("/api/rooms/{code}/playback", playback, methods=["POST"]),
    Route("/api/rooms/{code}/close-voting", close_voting, methods=["POST"]),
    Route("/api/rooms/{code}/finish", finish_game, methods=["POST"]),
    Route("/api/rooms/{code}/rematch", rematch, methods=["POST"]),
    Route("/api/rooms/{code}/close", close_room, methods=["POST"]),
    Route("/api/rooms/{code}/claim-host", claim_host, methods=["POST"]),
    Route("/api/rooms/{code}/chat", chat, methods=["POST"]),
    Route("/api/rooms/{code}/chat/pause", pause_chat, methods=["POST"]),
    Route("/api/rooms/{code}/chat/{message_id}/voice", chat_voice, methods=["POST"]),
    Route("/api/rooms/{code}/chat/{message_id}/shown", chat_shown, methods=["POST"]),
    Route("/api/art-styles", art_styles),
    Route("/api/art-styles", create_art_style, methods=["POST"]),
    Route("/api/art-styles/example/{style_id:path}", art_style_example),
    Route("/api/art-styles/{style_id}", delete_art_style, methods=["DELETE"]),
    Route("/api/art-styles/{style_id}/prompt", art_style_prompt),
    Route("/api/art-styles/{style_id}/retry", retry_art_style, methods=["POST"]),
    Route("/api/art-styles/{style_id}/example", repaint_art_style, methods=["POST"]),
    Route("/api/lounge", get_lounge),
    Route("/api/lounge", update_lounge, methods=["PATCH"]),
    Route("/api/lounge", end_lounge, methods=["DELETE"]),
    Route("/api/lounge/guests", invite_to_lounge, methods=["POST"]),
    Route("/api/lounge/guests/{character_id}", send_guest_home, methods=["DELETE"]),
    Route("/api/lounge/chat", lounge_chat, methods=["POST"]),
    Route("/api/lounge/lines/{line_id}/voice", lounge_line_voice, methods=["POST"]),
    Route("/api/lounge/pictures", list_lounge_pictures),
    Route("/api/lounge/pictures", create_lounge_picture, methods=["POST"]),
    Route("/api/lounge/pictures/{picture_id}/retry", retry_lounge_picture, methods=["POST"]),
    Route("/api/lounge/pictures/{picture_id}/music", lounge_picture_music, methods=["POST"]),
    Route("/api/lounge/pictures/{picture_id}/movie", lounge_picture_movie, methods=["POST"]),
    Route("/api/lounge/pictures/{picture_id}/movie", delete_lounge_movie, methods=["DELETE"]),
    Route("/api/lounge/pictures/{picture_id}", delete_lounge_picture, methods=["DELETE"]),
    Route("/api/lounge/styles", create_lounge_style, methods=["POST"]),
    Route("/api/topics", get_topics),
    Route("/api/topic-decks", create_deck, methods=["POST"]),
    Route("/api/topic-ideas", topic_ideas, methods=["POST"]),
    Route("/api/topic-decks/{deck_id}", update_deck, methods=["PUT"]),
    Route("/api/topic-decks/{deck_id}", delete_deck, methods=["DELETE"]),
    Route("/api/settings", get_settings),
    Route("/api/settings", put_settings, methods=["PUT"]),
    Route("/api/settings/reset/{key}", reset_setting, methods=["POST"]),
    Route("/api/settings/test/{provider}", test_provider, methods=["POST"]),
    Route("/api/custom-ai", get_custom_ai),
    Route("/api/custom-ai/folder", create_custom_ai, methods=["POST"]),
    Route("/api/custom-ai/show", show_custom_ai, methods=["POST"]),
    Route("/api/custom-ai/check", check_custom_ai, methods=["POST"]),
    Route("/api/custom-ai/secrets", save_custom_ai_secrets, methods=["PUT"]),
    Route("/api/custom-ai/use", use_custom_ai, methods=["POST"]),
    Route("/api/setup/key", setup_key, methods=["POST"]),
    Route("/api/setup/first-picture", setup_first_picture, methods=["POST"]),
    Route("/api/admin/unlock", unlock_admin, methods=["POST"]),
    Route("/api/admin/pin", set_admin_pin, methods=["PUT"]),
    Route("/api/people", list_people),
    Route("/api/people", create_person, methods=["POST"]),
    Route("/api/people/tags/remove", remove_people_tag, methods=["POST"]),
    Route("/api/people/{person_id}", update_person, methods=["POST"]),
    Route("/api/people/{person_id}", delete_person, methods=["DELETE"]),
    Route("/api/characters", list_characters),
    Route("/api/characters", create_character, methods=["POST"]),
    Route("/api/characters/{character_id}", update_character, methods=["PUT"]),
    Route("/api/characters/{character_id}", delete_character, methods=["DELETE"]),
    Route("/api/characters/{character_id}/regenerate", regenerate_character, methods=["POST"]),
    Route("/api/characters/{character_id}/edit", edit_character, methods=["POST"]),
    Route("/api/characters/{character_id}/voice-sample", character_voice_sample, methods=["POST"]),
    Route("/api/characters/{character_id}/new-voice", character_new_voice, methods=["POST"]),
    Route("/api/characters/{character_id}/recording", character_recording, methods=["POST"]),
    Route("/api/characters/{character_id}/recording", remove_character_recording, methods=["DELETE"]),
    Route("/api/characters/{character_id}/voice", delete_character_voice, methods=["DELETE"]),
    Route("/api/characters/{character_id}/memory", reset_character_memory, methods=["DELETE"]),
    Route("/api/games", list_games),
    Route("/api/gallery/pictures", gallery_pictures),
    Route("/api/share/show", show_saved_file, methods=["POST"]),
    Route("/api/gallery/movies", gallery_movies),
    Route("/api/games/{game_id}", get_game),
    Route("/api/games/{game_id}", delete_game, methods=["DELETE"]),
    Route("/api/games/{game_id}/pictures/{picture_id}", delete_game_picture, methods=["DELETE"]),
    Route("/api/games/{game_id}/rounds/{number:int}/movie", delete_game_movie, methods=["DELETE"]),
]
