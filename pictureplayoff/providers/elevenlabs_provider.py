"""ElevenLabs: design a voice for each AI character and read their lines aloud, and compose each picture's music.

Unlike the original game, PicturePlayoff never wipes every voice in your
ElevenLabs account. It only deletes voices it created itself (the ones its
characters have): a character's own when it's deleted or gets a new voice, and
one that someone picks when the account has no room for another voice (it
never picks one by itself).

With music on (the lobby's Music), Eleven Music composes every picture's soundtrack from AI's plan for it
(``ai.agents.write_music``): a composition plan of a few parts, each with its styles, in English
(``composition_plan``). The music has no words: a part is instrumental, or has soft wordless voices in the
background ("ooh", "aah", a hum). When ElevenLabs refuses a plan (a style that names a real artist, say), it suggests
another one, which is tried; a plan it still doesn't take becomes one sentence it composes on its own
(``prompt_text``).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import requests

from ..ai.audio_tags import without_tags
from ..i18n import Msg, join
from .base import (
    BUSY,
    NO_ACCESS,
    NO_BALANCE,
    NO_PAYMENT,
    NOT_IN_COUNTRY,
    SPEND_LIMIT,
    UNREACHABLE,
    WRONG_KEY,
    KeyCheck,
    MusicIdea,
    MusicProvider,
    MusicSection,
    ProviderError,
    ProviderNotConfigured,
    TransientProviderError,
    VoiceNotFound,
    VoiceProvider,
)
from .problems import sentence

log = logging.getLogger(__name__)

API = "https://api.elevenlabs.io"
SettingGetter = Callable[[str], Any]

DEFAULT_SPEECH_MODEL = "eleven_v4_turbo"
DEFAULT_DESIGN_MODEL = "eleven_ttv_v3"
# How many requests the game sends the account at once: lines read aloud, voices designed or cloned, and music, all
# together (ProviderRegistry.audio lines up the rest). An account refuses more than its plan allows (429
# concurrent_limit_exceeded), and some plans allow only 2.
CONCURRENT_REQUESTS = 2
# The game's clips: MP3 at 44.1 kHz and 128 kbps, ElevenLabs' own default, which every plan may use and every
# browser plays.
OUTPUT_FORMAT = "mp3_44100_128"
# How ElevenLabs says a voice isn't in the account (an older answer calls the code "status").
MISSING_VOICE_CODES = ("voice_not_found", "invalid_voice_id")
DEMO_VOICE_PREFIX = "demo-"  # the offline demo's voices (demo_provider): never in an ElevenLabs account
# The kinds of recording a voice can be cloned from (Instant Voice Cloning), by how their file names end.
RECORDING_TYPES = {
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".aac": "audio/aac",
    ".ogg": "audio/ogg", ".oga": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac", ".webm": "audio/webm",
}
# How ElevenLabs says the account's plan can't clone voices.
NO_CLONING_CODES = ("paid_plan_required", "payment_required", "subscription_required", "feature_not_available")
TAGGED_MODEL = re.compile(r"eleven_v(\d+)")


def acts_out_tags(model: str) -> bool:
    """Whether an ElevenLabs speech model acts out audio tags: Eleven v3 and newer (eleven_v3, eleven_v4,
    eleven_v4_turbo). Older ones (eleven_multilingual_v2, eleven_flash_v2_5, eleven_turbo_v2_5) would read them
    aloud."""
    match = TAGGED_MODEL.match((model or "").strip().lower())
    return match is not None and int(match.group(1)) >= 3


class VoiceLimitReached(ProviderError):
    """The ElevenLabs account has no free custom-voice slots."""


class _ElevenLabs:
    """What every ElevenLabs request needs: the API key from Settings."""

    def __init__(self, setting: SettingGetter):
        self.setting = setting

    def _headers(self, json_body: bool = True) -> dict[str, str]:
        api_key = str(self.setting("elevenlabs_api_key") or "").strip()
        if not api_key:
            raise ProviderNotConfigured(Msg("Add your ElevenLabs API key in Settings."))
        headers = {"xi-api-key": api_key}
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers


class ElevenLabsVoiceProvider(_ElevenLabs, VoiceProvider):
    id = "elevenlabs"
    label = "ElevenLabs"
    audio_suffix = ".mp3"

    def _speech_model(self) -> str:
        return str(self.setting("elevenlabs_tts_model") or DEFAULT_SPEECH_MODEL)

    @property
    def audio_tags(self) -> bool:  # type: ignore[override]
        return acts_out_tags(self._speech_model())

    def create_voice(self, description: str, name: str) -> str:
        headers = self._headers()
        design_payload = {
            "voice_description": description,
            "model_id": str(self.setting("elevenlabs_voice_design_model") or DEFAULT_DESIGN_MODEL),
            "auto_generate_text": True,
            "stream_previews": False,
        }
        design = _post(f"{API}/v1/text-to-voice/design", headers, design_payload, "voice design")
        previews = design.get("previews") or []
        generated_voice_id = previews[0].get("generated_voice_id") if previews and isinstance(previews[0], dict) else None
        if not generated_voice_id:
            raise ProviderError("ElevenLabs did not return a generated voice preview.")
        created = _post(
            f"{API}/v1/text-to-voice",
            headers,
            {
                "voice_name": (name or "PicturePlayoff voice")[:100],
                "voice_description": description,
                "generated_voice_id": generated_voice_id,
            },
            "voice creation",
        )
        voice_id = created.get("voice_id")
        if not voice_id:
            raise ProviderError("ElevenLabs did not return a voice id.")
        log.info("ElevenLabs voice created for %s: %s", name, voice_id)
        return str(voice_id)

    def clone_voice(self, audio: bytes, filename: str, name: str) -> str:
        """Instant Voice Cloning: a voice made from a recording (``POST /v1/voices/add``), with the recording's own
        accent. A clone ElevenLabs wants verified first (it sounds like a protected voice) can't be used, so it goes."""
        suffix = f".{filename.rsplit('.', 1)[-1].lower()}" if "." in (filename or "") else ""
        try:
            response = requests.post(
                f"{API}/v1/voices/add",
                headers=self._headers(json_body=False),
                data={"name": (name or "PicturePlayoff voice")[:100], "description": "Cloned from a recording for PicturePlayoff."},
                files=[("files", (f"recording{suffix}", audio, RECORDING_TYPES.get(suffix, "application/octet-stream")))],
                timeout=180,
            )
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise TransientProviderError(f"ElevenLabs voice cloning request failed: {exc}") from exc
        if _cloning_not_allowed(response):
            raise ProviderError(Msg(
                "Your ElevenLabs plan can't clone voices. Instant Voice Cloning needs a paid plan (Starter or above)."
            ))
        _raise_for_status(response, "voice cloning")
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError("ElevenLabs voice cloning returned invalid JSON.") from exc
        voice_id = data.get("voice_id") if isinstance(data, dict) else None
        if not voice_id:
            raise ProviderError("ElevenLabs did not return a voice id.")
        if data.get("requires_verification"):
            try:
                self.delete_voice(str(voice_id))
            except ProviderError as exc:
                log.warning("Could not delete the unverified voice %s: %s", voice_id, exc)
            raise ProviderError(Msg(
                "ElevenLabs wants this voice verified before it can be used: it may sound like a protected voice. "
                "Try another recording."
            ))
        log.info("ElevenLabs voice cloned for %s: %s", name, voice_id)
        return str(voice_id)

    def speak(self, voice_id: str, text: str) -> bytes:
        model = self._speech_model()
        cleaned = (text or "").strip()
        if not acts_out_tags(model):  # a model of one's own (Override) that would read the tags aloud
            cleaned = without_tags(cleaned)
        if not voice_id:
            raise ProviderError("This character has no voice yet.")
        if not cleaned:
            raise ProviderError("Nothing to say.")
        if voice_id.startswith(DEMO_VOICE_PREFIX):
            raise VoiceNotFound("A demo voice isn't an ElevenLabs voice.")
        try:
            response = requests.post(
                f"{API}/v1/text-to-speech/{quote(voice_id, safe='')}",
                params={"output_format": OUTPUT_FORMAT},
                headers=self._headers(),
                json={"text": cleaned, "model_id": model},
                timeout=120,
            )
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise TransientProviderError(f"ElevenLabs speech request failed: {exc}") from exc
        if _voice_missing(response):
            raise VoiceNotFound(f"ElevenLabs has no voice {voice_id} in this account.")
        _raise_for_status(response, "speech")
        if not response.content:
            raise ProviderError("ElevenLabs returned empty audio.")
        return response.content

    def delete_voice(self, voice_id: str) -> bool:
        if voice_id.startswith(DEMO_VOICE_PREFIX):
            return False
        try:
            response = requests.delete(
                f"{API}/v1/voices/{quote(voice_id, safe='')}", headers=self._headers(json_body=False), timeout=60
            )
        except requests.RequestException as exc:
            raise ProviderError(f"ElevenLabs voice deletion failed: {exc}") from exc
        if _voice_missing(response):
            return False
        _raise_for_status(response, "voice deletion")
        return True

    def voice_slots(self) -> tuple[int, int] | None:
        """How many custom voices the account has and how many its plan keeps (``GET /v1/user/subscription``:
        ``voice_slots_used`` and ``voice_limit``). None when ElevenLabs can't say: no key, offline, or a key without
        the User: Read permission."""
        try:
            response = requests.get(f"{API}/v1/user/subscription", headers=self._headers(json_body=False), timeout=20)
        except (ProviderError, requests.RequestException) as exc:
            log.warning("Could not read how many voices the ElevenLabs account keeps: %s", exc)
            return None
        if response.status_code != 200:
            log.warning("Could not read how many voices the ElevenLabs account keeps: status %s", response.status_code)
            return None
        try:
            data = response.json()
        except ValueError:
            return None
        used = data.get("voice_slots_used") if isinstance(data, dict) else None
        limit = data.get("voice_limit") if isinstance(data, dict) else None
        if isinstance(used, int) and isinstance(limit, int) and limit > 0:
            return used, limit
        return None

    def voice_exists(self, voice_id: str) -> bool | None:
        """Asks for the voice's details, which makes no audio: True, False when the account doesn't have it,
        None when ElevenLabs can't say right now (no key, offline, busy)."""
        if voice_id.startswith(DEMO_VOICE_PREFIX):
            return False
        try:
            response = requests.get(
                f"{API}/v1/voices/{quote(voice_id, safe='')}", headers=self._headers(json_body=False), timeout=20
            )
        except (ProviderError, requests.RequestException) as exc:
            log.warning("Could not check ElevenLabs voice %s: %s", voice_id, exc)
            return None
        if response.status_code == 200:
            return True
        if _voice_missing(response):
            return False
        log.warning("Could not check ElevenLabs voice %s: status %s", voice_id, response.status_code)
        return None


# ------------------------------------------------------------------- music
DEFAULT_MUSIC_MODEL = "music_v2_5"
# MP3 at 44.1 kHz and 128 kbps, like the voices: every browser plays it, and 30 seconds is about 480 KB on Wi-Fi.
MUSIC_OUTPUT_FORMAT = "mp3_44100_128"
MUSIC_TIMEOUT_SECONDS = 300
# The music model's limits: a section lasts 3 to 120 seconds, and a plan has up to 50 styles of each kind.
MIN_SECTION_MS = 3000
MAX_SECTION_MS = 120_000
MAX_SECTIONS = 4
MAX_STYLES = 50
MAX_STYLE = 100
MAX_MUSIC_PROMPT = 1000
# How ElevenLabs says the account can't make music: the key, its permissions, its plan or its credits. Then there's
# no point trying the same music another way.
CREDIT_CODES = ("quota_exceeded", "insufficient_credits")
PERMISSION_CODES = ("missing_permissions", "insufficient_permissions")
PAID_PLAN_CODES = ("paid_plan_required", "payment_required", "subscription_required", "feature_not_available")
# A part with soft wordless voices in the background: what its text sings (a sound in parentheses, as ElevenLabs
# writes sounds without words), the style that keeps it soft and in the background, and what it avoids. Every other
# part is instrumental.
VOICE_STYLES = {
    "ooh": "soft wordless ooh choir in the background",
    "aah": "airy wordless aah choir in the background",
    "mm": "gentle wordless humming in the background",
}
WORDLESS = ["lyrics", "lead vocals", "spoken words"]
INSTRUMENTAL = ["vocals", "lyrics"]
# How closely a part keeps to the parts around it (Eleven Music's `context_adherence`: "low", "medium" or "high", its
# default). At high, the later parts kept to the opening's texture and many pieces looped one figure for 30 seconds;
# at medium they follow their own styles more (an A/B on six saved pictures: fewer loops, more changes before the
# end). The first part keeps the default: it sets the piece's direction.
LATER_ADHERENCE = "medium"


class ElevenLabsMusicProvider(_ElevenLabs, MusicProvider):
    """Eleven Music (``POST /v1/music``): a picture's soundtrack, from AI's plan for it."""

    id = "elevenlabs"
    label = "ElevenLabs"
    audio_suffix = ".mp3"

    def _model(self) -> str:
        return str(self.setting("elevenlabs_music_model") or DEFAULT_MUSIC_MODEL)

    def compose(self, idea: MusicIdea, seconds: int) -> bytes:
        headers = self._headers()
        model = self._model()
        response = self._send(headers, {"composition_plan": composition_plan(idea, seconds, model), "model_id": model})
        suggestion = _suggestion(response, "bad_composition_plan", "composition_plan_suggestion")
        if isinstance(suggestion, dict) and suggestion:
            log.info("ElevenLabs suggested another plan for the music of %r: trying it", idea.title)
            response = self._send(headers, {"composition_plan": suggestion, "model_id": model})
        if response.status_code in (400, 422) and not _account_problem(response):
            log.warning("ElevenLabs didn't take the music plan (%s): composing from a prompt", _detail(response))
            return self._from_prompt(headers, model, idea, seconds)
        return _music(response)

    def _from_prompt(self, headers: dict[str, str], model: str, idea: MusicIdea, seconds: int) -> bytes:
        body: dict[str, Any] = {
            "prompt": prompt_text(idea, seconds),
            "music_length_ms": int(seconds * 1000),
            "model_id": model,
            "force_instrumental": not idea.vocals,
        }
        response = self._send(headers, body)
        suggestion = _suggestion(response, "bad_prompt", "prompt_suggestion")
        if isinstance(suggestion, str) and suggestion.strip():
            log.info("ElevenLabs suggested another prompt for the music of %r: trying it", idea.title)
            response = self._send(headers, {**body, "prompt": suggestion.strip()[:MAX_MUSIC_PROMPT]})
        return _music(response)

    @staticmethod
    def _send(headers: dict[str, str], body: dict[str, Any]) -> requests.Response:
        try:
            return requests.post(
                f"{API}/v1/music",
                params={"output_format": MUSIC_OUTPUT_FORMAT},
                headers=headers,
                json=body,
                timeout=MUSIC_TIMEOUT_SECONDS,
            )
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise TransientProviderError(f"ElevenLabs music request failed: {exc}") from exc


def composition_plan(idea: MusicIdea, seconds: int, model: str = DEFAULT_MUSIC_MODEL) -> dict[str, Any]:
    """AI's plan the way Eleven Music takes it: a part (chunk) for each section with its styles (the whole piece's,
    then its own), lasting ``seconds`` together. The music has no words: a part is instrumental (it says so and avoids
    vocals, as ElevenLabs recommends), or has soft wordless voices in the background, its text only their sound
    ("(aah)"). The parts after the first follow their own styles more (``LATER_ADHERENCE``), so the music moves on.
    ``music_v1`` (deprecated) takes the older shape of a plan."""
    sections = _fitted(idea.sections, int(seconds * 1000))
    styles = _phrases(idea.styles)
    avoid = _phrases(idea.avoid)

    def part(local: list[str], voices: str) -> tuple[list[str], list[str], list[str]]:
        """A part's own styles, what it avoids and what it sings."""
        if voices:
            return [*local, VOICE_STYLES[voices]], WORDLESS, [f"({voices})", f"({voices})"]
        return [*local, "instrumental"], INSTRUMENTAL, []

    if model == "music_v1":
        plan_sections = []
        for name, length, local, voices in sections:
            own, unwanted, sung = part(local, voices)
            plan_sections.append({
                "section_name": name, "positive_local_styles": _phrases(own), "negative_local_styles": unwanted,
                "duration_ms": length, "lines": sung,
            })
        return {"positive_global_styles": styles, "negative_global_styles": avoid, "sections": plan_sections}
    chunks = []
    for index, (name, length, local, voices) in enumerate(sections):
        own, unwanted, sung = part(local, voices)
        chunk: dict[str, Any] = {
            "text": "\n".join([f"[{name}]", *sung]),
            "duration_ms": length,
            "positive_styles": _phrases([*styles, *own]),
            "negative_styles": _phrases([*avoid, *unwanted]),
        }
        if index:
            chunk["context_adherence"] = LATER_ADHERENCE
        chunks.append(chunk)
    return {"chunks": chunks}


def prompt_text(idea: MusicIdea, seconds: int) -> str:
    """The whole piece in a few words, for the music model to compose on its own: AI's sentence (else its styles),
    without words, and how long it is."""
    text = (idea.prompt or ", ".join(idea.styles[:12]) or f"{idea.tone or 'everyday'} film score").strip().rstrip(".")
    voices = " Only soft wordless background vocals, no lyrics or words." if idea.vocals else " Instrumental only."
    return f"{text}.{voices} {int(seconds)} seconds long."[:MAX_MUSIC_PROMPT]


def _fitted(sections: list[MusicSection], total: int) -> list[tuple[str, int, list[str], str]]:
    """The sections as the music model takes them: as many as fit (each at least ``MIN_SECTION_MS``), lasting
    ``total`` milliseconds together, in the proportions AI planned: (name, length, its styles, its voices)."""
    kept = sections[: max(1, min(MAX_SECTIONS, total // MIN_SECTION_MS))] or [MusicSection("Music", total / 1000)]
    lengths = _durations([section.seconds for section in kept], total)
    return [
        (
            (section.name or "Music").strip()[:100] or "Music",
            length,
            _phrases(section.styles),
            section.voices if section.voices in VOICE_STYLES else "",
        )
        for section, length in zip(kept, lengths, strict=True)
    ]


def _durations(planned: list[float], total: int) -> list[int]:
    """Split ``total`` milliseconds in the proportions planned, each part at least ``MIN_SECTION_MS``."""
    weights = [max(0.0, float(value or 0)) for value in planned]
    if sum(weights) <= 0:
        weights = [1.0] * len(planned)
    fixed: dict[int, float] = {}  # the parts lifted to the shortest length
    while True:
        free = [index for index in range(len(planned)) if index not in fixed]
        left = total - sum(fixed.values())
        weight = sum(weights[index] for index in free)
        lengths = {index: left * weights[index] / weight if weight else left / len(free) for index in free}
        short = [index for index, length in lengths.items() if length < MIN_SECTION_MS]
        if not short or len(short) == len(free):
            break
        for index in short:
            fixed[index] = MIN_SECTION_MS
    exact = [int(min(MAX_SECTION_MS, max(MIN_SECTION_MS, fixed.get(index, lengths.get(index, 0)))))
             for index in range(len(planned))]
    exact[-1] += total - sum(exact)  # what rounding left over
    return exact


def _phrases(items: list[str]) -> list[str]:
    """Styles as the music model takes them: no repeats, each one short, not too many."""
    seen: set[str] = set()
    kept: list[str] = []
    for item in items:
        phrase = " ".join(str(item or "").split())[:MAX_STYLE]
        if phrase and phrase.casefold() not in seen:
            seen.add(phrase.casefold())
            kept.append(phrase)
    return kept[:MAX_STYLES]


def _data(response: requests.Response) -> dict[str, Any]:
    """The ``data`` ElevenLabs sends with an error, such as its suggestion for a prompt or plan it refused."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        return {}
    if not isinstance(detail, dict):
        return {}
    data = detail.get("data")
    return data if isinstance(data, dict) else {}


def _suggestion(response: requests.Response, code: str, key: str) -> Any:
    """What ElevenLabs suggests instead of a prompt or plan it refused (it names a real artist, say), if it does."""
    if response.status_code < 400 or _problem_status(response) != code:
        return None
    data = _data(response)
    if key in data:
        return data[key]
    try:
        return response.json().get("detail", {}).get(key)
    except (ValueError, AttributeError):
        return None


def _account_problem(response: requests.Response) -> bool:
    """ElevenLabs says the key or the account can't make music (its permissions, plan or credits)."""
    code = _problem_status(response)
    return response.status_code in (401, 402) or code in (*CREDIT_CODES, *PERMISSION_CODES, *PAID_PLAN_CODES)


def _detail(response: requests.Response) -> str:
    code, message = _problem(response)
    return f"status {response.status_code}" + (f", {code}" if code else "") + (f": {message[:200]}" if message else "")


def _music(response: requests.Response) -> bytes:
    """The track, or why there isn't one, in plain words. What the key, its permissions, the plan or the credits stand
    in the way of fails the same way every time (``ProviderNotConfigured``: the game doesn't try it again)."""
    if response.status_code < 400:
        if not response.content:
            raise ProviderError("ElevenLabs returned empty music.")
        return response.content
    code, _message = _problem(response)
    if code in PERMISSION_CODES:
        raise ProviderNotConfigured(Msg(
            "Your ElevenLabs key isn't allowed to make music. On the ElevenLabs API Keys page, edit the key and set "
            "Music Generation to Access."
        ))
    if code in CREDIT_CODES:
        raise ProviderNotConfigured(Msg(
            "The ElevenLabs credits are used up, so the pictures have no music for now. "
            "They refill with your plan, or you can upgrade it."
        ))
    if code in PAID_PLAN_CODES or response.status_code == 402:
        raise ProviderNotConfigured(Msg("Music needs a paid ElevenLabs plan (Starter or above)."))
    if response.status_code == 401:
        raise ProviderNotConfigured(Msg("ElevenLabs rejected this key (401). Check that it is copied completely."))
    if code in ("bad_prompt", "bad_composition_plan"):
        raise ProviderError(Msg("ElevenLabs wouldn't compose music for this picture."))
    _raise_for_status(response, "music")
    raise ProviderError(f"ElevenLabs music failed with status {response.status_code}.")


TEST_TEXT = "Ready."
TEST_VOICE_ID = "JBFqnCBsd6RMkjVDRZzb"  # "George", a default voice available to older accounts
TEST_OUTPUT_FORMAT = "mp3_22050_32"  # the smallest format, available on every plan


def test_elevenlabs(
    setting: SettingGetter, session_factory: Callable[[], requests.Session] = requests.Session
) -> KeyCheck:
    """A real but tiny request: read one word aloud with a default voice (about 6 credits).

    First it reads how many credits are left this month, when the key is allowed to.
    """
    api_key = str(setting("elevenlabs_api_key") or "").strip()
    if not api_key:
        return KeyCheck(False, Msg("No ElevenLabs API key saved yet."))
    session = session_factory()
    session.headers.update({"xi-api-key": api_key})
    try:
        usage = session.get(f"{API}/v1/user/subscription", timeout=20)
        left = _credits_left(usage)
        if usage.status_code == 401 and _problem_status(usage) not in ("missing_permissions", "insufficient_permissions"):
            return _test_problem(usage)
        if left == 0:
            return KeyCheck(False, Msg(
                "The key works, but this month's ElevenLabs credits are used up. "
                "They refill with your plan, or you can upgrade it."
            ), NO_BALANCE)
        speech = _test_speech(session, setting, TEST_VOICE_ID)
        if _test_voice_unavailable(speech):
            # Free accounts can use voices they designed, including PicturePlayoff characters.
            listing = session.get(f"{API}/v2/voices", params={"voice_type": "personal", "page_size": 1}, timeout=20)
            if listing.status_code != 200:
                return _test_problem(listing)
            other = _first_voice_id(listing)
            if not other:
                return KeyCheck(False, Msg(
                    "ElevenLabs couldn't find a voice to read the test word. In AI characters, open or create a character "
                    "and choose Create voice. Then test the key again."
                ))
            speech = _test_speech(session, setting, other)
    except requests.RequestException as exc:
        return KeyCheck(False, Msg("Could not reach ElevenLabs: {detail}", detail=str(exc)), UNREACHABLE)
    finally:
        session.close()
    if speech.status_code == 200 and speech.content:
        credits = (
            Msg.plural(left, "{count} credit is left this month.", "{count} credits are left this month.")
            if left is not None else ""
        )
        return KeyCheck(True, join(Msg("It works: ElevenLabs read a word aloud. The key is valid and has credits."), credits))
    return _test_problem(speech)


def _test_speech(session: requests.Session, setting: SettingGetter, voice_id: str) -> requests.Response:
    return session.post(
        f"{API}/v1/text-to-speech/{quote(voice_id, safe='')}",
        params={"output_format": TEST_OUTPUT_FORMAT},
        json={"text": TEST_TEXT, "model_id": str(setting("elevenlabs_tts_model") or DEFAULT_SPEECH_MODEL)},
        timeout=60,
    )


def _credits_left(response: requests.Response) -> int | None:
    """Credits left this month, or None when the key may not read them."""
    if response.status_code != 200:
        return None
    try:
        data = response.json()
    except ValueError:
        return None
    limit = data.get("character_limit") if isinstance(data, dict) else None
    used = data.get("character_count") if isinstance(data, dict) else None
    if isinstance(limit, int) and isinstance(used, int):
        return max(0, limit - used)
    return None


def _first_voice_id(response: requests.Response) -> str | None:
    try:
        voices = response.json().get("voices")
    except (ValueError, AttributeError):
        return None
    for voice in voices or []:
        if isinstance(voice, dict) and voice.get("voice_id"):
            return str(voice["voice_id"])
    return None


def _problem(response: requests.Response) -> tuple[str, str]:
    """Read the error code, called status in older ElevenLabs responses."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    if isinstance(detail, dict):
        return str(detail.get("code") or detail.get("status") or "").lower(), str(detail.get("message") or "").strip()
    if isinstance(detail, str):
        return "", detail.strip()
    return "", ""


def _problem_status(response: requests.Response) -> str:
    return _problem(response)[0]


def _voice_missing(response: requests.Response) -> bool:
    """ElevenLabs says the voice asked for isn't in this account."""
    if response.status_code == 404:
        return True
    return response.status_code in (400, 422) and _problem_status(response) in MISSING_VOICE_CODES


def _cloning_not_allowed(response: requests.Response) -> bool:
    """ElevenLabs says this account's plan can't clone voices."""
    if response.status_code not in (400, 401, 402, 403):
        return False
    code, message = _problem(response)
    if code in NO_CLONING_CODES:
        return True
    words = f"{code} {message}".lower()
    return "clon" in words and any(word in words for word in ("plan", "subscription", "upgrade", "can_not", "cannot"))


def _test_voice_unavailable(response: requests.Response) -> bool:
    if response.status_code not in (400, 401, 402, 403, 404):
        return False
    code, message = _problem(response)
    if code in ("voice_not_found", "invalid_voice_id", "voice_access_denied"):
        return True
    # Some plans report the shared Voice Library restriction as a subscription error.
    return code in ("paid_plan_required", "payment_required", "subscription_required", "feature_not_available") and (
        "voice" in message.lower() and "library" in message.lower()
    )


def _test_problem(response: requests.Response) -> KeyCheck:
    """Say what a failed key test means, in plain words, and what stands in the way."""
    code, message = _problem(response)
    problem = _problem_of(response.status_code, code, message)
    plain = sentence("elevenlabs", problem)
    if plain is not None:
        return KeyCheck(False, plain, problem)
    detail = (message or (response.text or "").strip())[:300] or Msg("no details given")
    return KeyCheck(
        False, Msg("ElevenLabs answered with status {status}: {detail}", status=str(response.status_code), detail=detail),
        problem,
    )


def _problem_of(status: int, code: str, message: str) -> str:
    """What stands in the way, from an ElevenLabs error's status, code and words (``base.PROBLEMS``), or ""."""
    words = f"{code} {message}".lower()
    if code == "invalid_api_key" or (status == 401 and not code):
        return WRONG_KEY
    if code == "detected_unusual_activity":  # its free plan is blocked on VPNs and shared connections; paid plans aren't
        return NO_PAYMENT
    if code in CREDIT_CODES or status == 402:
        return SPEND_LIMIT if "limit" in words and "key" in words else NO_BALANCE
    if code in PERMISSION_CODES:
        return NO_ACCESS
    if code in PAID_PLAN_CODES:
        return NO_PAYMENT
    if "country" in words or "region" in words:
        return NOT_IN_COUNTRY
    if status == 429 or status >= 500:
        return BUSY
    return ""


def _post(url: str, headers: dict[str, str], payload: dict[str, Any], label: str) -> dict[str, Any]:
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=120)
    except (requests.Timeout, requests.ConnectionError) as exc:
        raise TransientProviderError(f"ElevenLabs {label} request failed: {exc}") from exc
    _raise_for_status(response, label)
    try:
        data = response.json()
    except ValueError as exc:
        raise ProviderError(f"ElevenLabs {label} returned invalid JSON.") from exc
    if not isinstance(data, dict):
        raise ProviderError(f"ElevenLabs {label} returned an unexpected response.")
    return data


def _raise_for_status(response: requests.Response, label: str) -> None:
    if response.status_code < 400:
        return
    detail = (response.text or "").strip()
    if len(detail) > 500:
        detail = detail[:500] + "..."
    message = f"ElevenLabs {label} failed with status {response.status_code}: {detail}"
    lowered = detail.lower()
    if "voice_limit" in lowered or ("limit" in lowered and "voice" in lowered and response.status_code in (400, 403)):
        raise VoiceLimitReached(message)
    if response.status_code == 429 or response.status_code >= 500:
        raise TransientProviderError(message)
    code, words = _problem(response)
    raise ProviderError(message, problem=_problem_of(response.status_code, code, words))
