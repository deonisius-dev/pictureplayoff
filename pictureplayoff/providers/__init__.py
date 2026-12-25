"""AI provider registry.

The rest of the app asks the registry for "the text provider", "the image
provider" or "the video provider" and never cares which company is behind it.
Adding a provider means implementing the small interfaces in :mod:`.base` and
registering it here.

With Custom AI on (the ``ai_source`` setting), a host's own AI does every job it can (``custom_ai``): text and
pictures in this version. Voices, music and winner videos are off then, so the lobby says so.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..i18n import Msg, stored
from ..settings import CUSTOM, KEY_FOR_PROVIDER_ID, KEY_NAMES
from .base import (
    BLOCKED_INPUT,
    BLOCKED_OUTPUT,
    FRAME_END,
    FRAME_REFERENCE,
    FRAME_START,
    REAL_PEOPLE,
    STANDING_PROBLEMS,
    ContentBlocked,
    ImageInput,
    ImageProvider,
    KeyCheck,
    MusicIdea,
    MusicProvider,
    MusicSection,
    NoPicture,
    ProviderError,
    ProviderNotConfigured,
    TextProvider,
    TransientProviderError,
    VideoIdea,
    VideoPerson,
    VideoProvider,
    VideoRequest,
    VoiceNotFound,
    VoiceProvider,
    is_safety_error,
    person_alt,
)
from .demo_provider import DemoImageProvider, DemoMusicProvider, DemoTextProvider, DemoVoiceProvider
from .elevenlabs_provider import (
    CONCURRENT_REQUESTS,
    ElevenLabsMusicProvider,
    ElevenLabsVoiceProvider,
    VoiceLimitReached,
    test_elevenlabs,
)
from .google_provider import (
    GoogleImageProvider,
    GoogleTextProvider,
    GoogleVideoProvider,
    google_sdk_installed,
    test_google,
)
from .openai_provider import OpenAIImageProvider, OpenAITextProvider, test_openai
from .problems import explain
from .queue import RequestQueue
from .xai_provider import XAIImageProvider, XAITextProvider, XAIVideoProvider, test_xai

if TYPE_CHECKING:
    from ..settings import SettingsService

__all__ = [
    "BLOCKED_INPUT",
    "BLOCKED_OUTPUT",
    "FRAME_END",
    "FRAME_REFERENCE",
    "FRAME_START",
    "REAL_PEOPLE",
    "ContentBlocked",
    "ImageInput",
    "ImageProvider",
    "KeyCheck",
    "MusicIdea",
    "MusicProvider",
    "MusicSection",
    "NoPicture",
    "ProviderError",
    "ProviderNotConfigured",
    "ProviderRegistry",
    "TextProvider",
    "TransientProviderError",
    "VideoIdea",
    "VideoPerson",
    "VideoProvider",
    "VideoRequest",
    "VoiceLimitReached",
    "VoiceNotFound",
    "VoiceProvider",
    "is_safety_error",
    "person_alt",
]

PROVIDER_LABELS = {
    "openai": "OpenAI", "google": "Google Gemini", "xai": "xAI Grok", "demo": Msg("Demo mode (offline)"),
    CUSTOM: Msg("Custom AI"),
}
KEY_FOR_PROVIDER = KEY_FOR_PROVIDER_ID
# The custom AI's providers by their ids, as ``note`` gets them, and the job each does.
CUSTOM_JOBS = {"custom_text": "text", "custom_pictures": "pictures", "custom_voices": "voices", "custom_music": "music",
               "custom_videos": "videos"}


class ProviderRegistry:
    def __init__(self, settings: SettingsService, data_dir: Path | None = None):
        from ..custom_ai.service import CustomAI, folder_for

        self.settings = settings
        get = settings.get
        # A host's own AI, connected from its folder (custom_ai/): there's none without a data folder.
        self.custom = CustomAI(settings, folder_for(data_dir, settings.env))
        self._text = {
            "openai": OpenAITextProvider(get),
            "google": GoogleTextProvider(get),
            "xai": XAITextProvider(get),
            "demo": DemoTextProvider(get),
        }
        self._image = {
            "openai": OpenAIImageProvider(get),
            "google": GoogleImageProvider(get),
            "xai": XAIImageProvider(get),
            "demo": DemoImageProvider(get),
        }
        self._video = {"google": GoogleVideoProvider(get), "xai": XAIVideoProvider(get)}
        self._voice = ElevenLabsVoiceProvider(get)
        self._demo_voice = DemoVoiceProvider(get)
        self._music = ElevenLabsMusicProvider(get)
        self._demo_music = DemoMusicProvider(get)
        # Everything asked of the voice and music service, in every game and on the AI characters page, waits its
        # turn here: one ElevenLabs account makes only so many things at once (queue.py). The offline demo's
        # voices and tunes wait the same way.
        self.audio = RequestQueue(CONCURRENT_REQUESTS)

    # --------------------------------------------------------------- lookups
    def custom_on(self) -> bool:
        """Whether the custom AI does the game's jobs (Settings: Where the AI comes from)."""
        return str(self.settings.get("ai_source")) == CUSTOM

    def text(self) -> TextProvider:
        if self.custom_on():
            return self.custom.text
        return self._text[str(self.settings.get("text_provider"))]

    def image(self) -> ImageProvider:
        if self.custom_on():
            return self.custom.pictures
        return self._image[str(self.settings.get("image_provider"))]

    def image_for(self, provider_id: str) -> ImageProvider:
        """A company's picture model, whichever AI paints now (the setup page tests the company it sets up)."""
        return self._image[provider_id]

    def video(self) -> VideoProvider:
        if self.custom_on():
            return self.custom.videos
        return self._video[str(self.settings.get("video_provider"))]

    def voice(self) -> VoiceProvider:
        """ElevenLabs reads the AI players' lines aloud. With the offline demo's AI text, the demo's murmur does:
        its canned lines aren't worth an ElevenLabs credit, and the demo needs no key. With a custom AI, its own."""
        if self.custom_on():
            return self.custom.voices
        return self._demo_voice if self._demo_text() else self._voice

    def voice_service(self, service_id: str) -> VoiceProvider | None:
        """The voice service with this id (``VoiceProvider.id``) when it can be used now, in use or not: a character's
        voice kept for it can then leave its account (``library._drop_voice``)."""
        if service_id == self._voice.id:
            return self._voice if self.settings.has("elevenlabs_api_key") else None
        if service_id == self._demo_voice.id:
            return self._demo_voice
        if service_id == self.custom.voices.id:
            return self.custom.voices if self.custom.loaded().does("voices") else None
        return None

    def music(self) -> MusicProvider:
        """ElevenLabs composes each picture's music (the lobby's Music). With the offline demo's AI text, the demo's
        chiptunes do, as with the voices. With a custom AI, its own."""
        if self.custom_on():
            return self.custom.music
        return self._demo_music if self._demo_text() else self._music

    def music_seconds(self) -> int:
        """How long each picture's music is: Settings' music length, or the custom AI's (custom_ai.json)."""
        if self.custom_on():
            return self.custom.music.seconds()
        return int(self.settings.get("elevenlabs_music_seconds"))

    def _demo_text(self) -> bool:
        return str(self.settings.get("text_provider")) == "demo"

    # ---------------------------------------------------------------- status
    def _ready(self, provider_id: str) -> bool:
        if provider_id == "demo":
            return True
        key = KEY_FOR_PROVIDER.get(provider_id)
        if not key or not self.settings.has(key):
            return False
        if provider_id == "google" and not google_sdk_installed():
            return False
        return True

    def text_ready(self) -> bool:
        if self.custom_on():
            return self.custom.job_ready("text")
        return self._ready(str(self.settings.get("text_provider")))

    def image_ready(self) -> bool:
        if self.custom_on():
            return self.custom.job_ready("pictures")
        return self._ready(str(self.settings.get("image_provider")))

    def video_ready(self) -> bool:
        if self.custom_on():
            return self.custom.job_ready("videos")
        return self._ready(str(self.settings.get("video_provider")))

    def voice_ready(self) -> bool:
        if self.custom_on():
            return self.custom.job_ready("voices")
        return self._demo_text() or self.settings.has("elevenlabs_api_key")

    def music_ready(self) -> bool:
        if self.custom_on():
            return self.custom.job_ready("music")
        return self._demo_text() or self.settings.has("elevenlabs_api_key")

    def missing_for_play(self) -> str:
        """A player-facing reason the game cannot start, or an empty string."""
        if self.custom_on():
            return self.custom.missing_for_play()
        text_id = str(self.settings.get("text_provider"))
        image_id = str(self.settings.get("image_provider"))
        for job, provider_id in (("text", text_id), ("pictures", image_id)):
            if self._ready(provider_id):
                continue
            if provider_id == "google" and self.settings.has("google_api_key"):
                return Msg("Google features need the google-genai package. Run: pip install google-genai")
            provider = PROVIDER_LABELS[provider_id]
            if job == "text":
                return Msg("{provider} is selected for AI text, but its API key isn't saved in Settings.", provider=provider)
            return Msg("{provider} is selected for pictures, but its API key isn't saved in Settings.", provider=provider)
        return ""

    def missing_for_videos(self) -> str:
        """Why winner videos can't be made, for a player, or an empty string."""
        if self.video_ready():
            return ""
        if self.custom_on():
            return self.custom.missing_for("videos")
        video_id = str(self.settings.get("video_provider"))
        if video_id == "google" and self.settings.has("google_api_key"):
            return Msg("Google features need the google-genai package. Run: pip install google-genai")
        return Msg(
            "{provider} is selected for winner videos, but its API key isn't saved in Settings. "
            "Add it there or switch videos off.",
            provider=PROVIDER_LABELS[video_id],
        )

    def status(self) -> dict[str, Any]:
        status = self._companies_status()
        status["source"] = str(self.settings.get("ai_source"))
        status["custom"] = self.custom.view()
        if self.custom_on():
            label = PROVIDER_LABELS[CUSTOM]
            status["text"] = {"id": CUSTOM, "label": label, "ready": self.text_ready()}
            status["image"] = {"id": CUSTOM, "label": label, "ready": self.image_ready(), "maxPeople": self.image().max_people}
            status["video"] = {"id": CUSTOM, "label": label, "ready": self.video_ready()}
            status["voice"] = {"id": CUSTOM, "ready": self.voice_ready(), "clones": self.custom.voices.can_clone()}
            status["music"] = {"id": CUSTOM, "ready": self.music_ready()}
            status.update(demo=False, blockerMissingKey=False, blockerProvider="")
        return status

    def _companies_status(self) -> dict[str, Any]:
        text_id = str(self.settings.get("text_provider"))
        image_id = str(self.settings.get("image_provider"))
        video_id = str(self.settings.get("video_provider"))
        blocker = self.missing_for_play()
        return {
            "text": {"id": text_id, "label": PROVIDER_LABELS[text_id], "ready": self._ready(text_id)},
            # How many faces one picture can have: the game's and the Studio's chips stop there.
            "image": {
                "id": image_id, "label": PROVIDER_LABELS[image_id], "ready": self._ready(image_id),
                "maxPeople": self.image().max_people,
            },
            "video": {"id": video_id, "label": PROVIDER_LABELS[video_id], "ready": self.video_ready()},
            "voice": {"id": self.voice().id, "ready": self.voice_ready()},
            "music": {"id": self.music().id, "ready": self.music_ready()},
            "keys": {
                "openai": self.settings.has("openai_api_key"),
                "google": self.settings.has("google_api_key"),
                "xai": self.settings.has("xai_api_key"),
                "elevenlabs": self.settings.has("elevenlabs_api_key"),
            },
            "googleSdk": google_sdk_installed(),
            "demo": text_id == "demo" or image_id == "demo",
            "blocker": blocker,
            "blockerMissingKey": "isn't saved" in blocker,  # the fix: add that key, or pick another AI
            # The company whose key is missing for text or pictures: the setup page's address (/setup/<company>).
            "blockerProvider": self.missing_play_provider(),
            # Each saved key's last check: whether it worked, and if not, what stands in the way, in plain words.
            "checks": {
                provider: {
                    "ok": check.get("ok", False),
                    "problem": check.get("problem", ""),
                    "message": stored(check.get("message", "")),
                    "standing": check.get("problem", "") in STANDING_PROBLEMS,
                    "at": check.get("at", ""),
                }
                for provider, check in self.settings.key_checks().items()
            },
        }

    def missing_play_provider(self) -> str:
        """The company chosen for text or pictures whose key isn't saved, or ""."""
        if self.custom_on():
            return ""  # no company's key is the fix
        for provider_id in (str(self.settings.get("text_provider")), str(self.settings.get("image_provider"))):
            if provider_id in KEY_FOR_PROVIDER and not self.settings.has(KEY_FOR_PROVIDER[provider_id]):
                return provider_id
        return ""

    def test(self, provider_id: str, key: str | None = None) -> KeyCheck:
        """A tiny real request with the company's key: the saved one, or ``key`` before it's saved."""
        get = self.settings.get
        if key is not None:
            name = KEY_NAMES[provider_id]
            saved = self.settings.get
            get = lambda setting: key if setting == name else saved(setting)  # noqa: E731
        if provider_id == "openai":
            return test_openai(get)
        if provider_id == "google":
            return test_google(get)
        if provider_id == "xai":
            return test_xai(get)
        if provider_id == "elevenlabs":
            return test_elevenlabs(get)
        raise ValueError(f"Unknown provider: {provider_id}")

    def note(self, provider_id: str, error: BaseException | None = None) -> bool:
        """What a request found out about a company's key, kept for Home, Settings and the host's game screen: a
        problem only the person can fix (``STANDING_PROBLEMS``), or that the key works again after one. Returns
        whether that changed anything."""
        if provider_id in CUSTOM_JOBS:  # the custom AI: a server that isn't running, a key its service refused…
            return self.custom.note(CUSTOM_JOBS[provider_id], error)
        if provider_id not in KEY_NAMES:
            return False
        problem = getattr(error, "problem", "") if error is not None else ""
        if error is None:
            current = self.settings.key_checks().get(provider_id)
            if current is None or current.get("ok"):
                return False
            return self.settings.record_check(provider_id, True)
        if problem not in STANDING_PROBLEMS:
            return False
        return self.settings.record_check(provider_id, False, problem, explain(error, provider_id))
