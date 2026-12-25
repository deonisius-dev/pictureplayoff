"""Runtime settings: API keys, provider choices, model names and game defaults.

Values are stored in SQLite and edited from the Settings page. API keys exist
only there: they are never read from environment variables or a ``.env`` file.
Other settings can also come from the environment (handy for Docker), and a
value saved in the app always wins over it.

A setting nobody saved follows its default here in the code, so a new version
can move everyone to newer models. A saved value is an override: it stays
until it is reset (the Settings page's Override button), which forgets it.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import config
from .db.repos import SettingsRepo
from .i18n import Msg
from .util import now_iso

log = logging.getLogger(__name__)

# Google writes and paints by default: most people already have a Google account, and one key also makes the winner
# videos. OpenAI was the default until December 2026 (installs that ran on it keep it: ``_keep_earlier_default``).
# Grok (xAI) is an alternative to OpenAI and Google: never a job's default.
TEXT_PROVIDERS = ("openai", "google", "xai", "demo")
IMAGE_PROVIDERS = ("openai", "google", "xai", "demo")
VIDEO_PROVIDERS = ("google", "xai")
# Where the game's AI comes from: the AI companies above (each job its own), or a custom AI the host connects
# themselves (custom_ai/), which does every job it can, and the rest are off.
COMPANIES = "companies"
CUSTOM = "custom"
AI_SOURCES = (COMPANIES, CUSTOM)
# The jobs on the Settings page's "Which AI does what", and the AIs each can choose.
PROVIDER_ROLES = {"text_provider": TEXT_PROVIDERS, "image_provider": IMAGE_PROVIDERS, "video_provider": VIDEO_PROVIDERS}
KEY_FOR_PROVIDER_ID = {"openai": "openai_api_key", "google": "google_api_key", "xai": "xai_api_key"}
PROVIDER_FOR_KEY = {key: provider for provider, key in KEY_FOR_PROVIDER_ID.items()}
# Every company with a key, ElevenLabs (voices and music) included.
KEY_NAMES = {**KEY_FOR_PROVIDER_ID, "elevenlabs": "elevenlabs_api_key"}
COMPANY_FOR_KEY = {key: provider for provider, key in KEY_NAMES.items()}

# Whose a pasted key is, by its shape (the setup page). Google's keys start with "AQ." since May 2026 ("auth keys"),
# "AIza" before; OpenAI's with "sk-proj-" ("sk-" before); xAI's with "xai-"; ElevenLabs' with "sk_". Anthropic's
# "sk-ant-" looks like OpenAI's but isn't a key the game takes. A key of any other shape is never sent to a company
# to find out (that would hand it to the wrong one): the person says whose it is.
KEY_SHAPES = (
    ("sk-ant-", ""),
    ("AQ.", "google"),
    ("AIza", "google"),
    ("xai-", "xai"),
    ("sk_", "elevenlabs"),
    ("sk-", "openai"),
)
# Shorter than any company's whole key (Google's are 39 or 53 characters, OpenAI's well over 100): cut short.
MIN_KEY_LENGTH = 30
_KEY_JUNK = re.compile(r"[\s\u200b-\u200d\ufeff\u2060]+")


def clean_key(raw: str) -> str:
    """A pasted key without what tends to come with it: spaces and line breaks, invisible characters, quotes, a
    "Bearer " in front or a "NAME=" from a line of settings."""
    text = str(raw or "").strip()
    if "=" in text and not text.endswith("="):
        name, _, value = text.partition("=")
        if name.strip().replace("_", "").isalnum() and name.strip().upper() == name.strip():
            text = value
    text = text.strip().strip("\"'`“”‘’").strip()
    if text.lower().startswith("bearer "):
        text = text[7:]
    return _KEY_JUNK.sub("", text)


def key_owner(key: str) -> str | None:
    """The company a key's shape belongs to ("google", "openai", "xai" or "elevenlabs"), "" for a shape the game
    knows but doesn't take, or None when the shape says nothing."""
    for prefix, owner in KEY_SHAPES:
        if key.startswith(prefix):
            return owner
    return None
# Gemini's adjustable safety filters block at one of these levels, from least strict to most. xAI has no such setting.
GOOGLE_SAFETY_THRESHOLDS = ("off", "block_none", "block_only_high", "block_medium_and_above", "block_low_and_above")


@dataclass(frozen=True)
class SettingSpec:
    key: str
    default: Any
    kind: str = "str"  # str | secret | int | float | bool | choice | internal
    env: tuple[str, ...] = ()
    choices: tuple[str, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    group: str = "advanced"
    label: str = ""
    help: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)
    optional: bool = False  # an empty value is a choice of its own (leave the parameter out), not "use the default"


SPECS: tuple[SettingSpec, ...] = (
    # ------------------------------------------------- API keys (Settings page only)
    SettingSpec("openai_api_key", "", "secret", group="keys", label="OpenAI API key"),
    SettingSpec("google_api_key", "", "secret", group="keys", label="Google AI (Gemini) API key"),
    SettingSpec("xai_api_key", "", "secret", group="keys", label="xAI (Grok) API key"),
    SettingSpec("elevenlabs_api_key", "", "secret", group="keys", label="ElevenLabs API key"),
    # ---------------------------------------------------------------- providers
    # Switching to Custom AI has its own request (only on this computer, once its text and pictures pass their checks):
    # the Settings page's generic save refuses it. The environment can set it (Docker, where nobody is "local").
    SettingSpec(
        "ai_source", COMPANIES, "choice", choices=AI_SOURCES, env=("PICTUREPLAYOFF_AI_SOURCE",), group="providers",
        label="Where the AI comes from", help="AI companies, or a custom AI you connect yourself.",
    ),
    SettingSpec(
        "text_provider", "google", "choice", choices=TEXT_PROVIDERS, env=("PICTUREPLAYOFF_TEXT_PROVIDER",),
        group="providers",
        label="AI text", help="Writes AI bios, topics, picture ideas, votes, commentary and chat.",
    ),
    SettingSpec(
        "image_provider", "google", "choice", choices=IMAGE_PROVIDERS, env=("PICTUREPLAYOFF_IMAGE_PROVIDER",),
        group="providers",
        label="Pictures", help="Draws every picture and AI character portrait.",
    ),
    SettingSpec(
        "video_provider", "google", "choice", choices=VIDEO_PROVIDERS, env=("PICTUREPLAYOFF_VIDEO_PROVIDER",),
        group="providers",
        label="Winner videos", help="Makes the short video of each round's winning picture.",
    ),
    # -------------------------------------------------------------- OpenAI models
    SettingSpec("openai_text_model", "gpt-6.1-terra", group="openai", label="Text model"),
    SettingSpec("openai_image_model", "gpt-image-2.6-sunburst", group="openai", label="Picture model",
                help="Also paints AI character portraits, at 1024×1024."),
    SettingSpec("openai_image_size", "2048x1536", group="openai", label="Picture size"),
    SettingSpec("openai_image_quality", "high", group="openai", label="Picture quality"),
    SettingSpec("openai_image_complexity", "high", group="openai", label="Picture complexity", optional=True,
                help="Leave empty if your image model does not support this parameter."),
    # Moderation is as low as each API allows: the least strict filter blocks innocent pictures less often.
    SettingSpec("openai_image_moderation", "low", "choice", choices=("low", "auto"), group="openai",
                label="Picture moderation", help="low is the least strict OpenAI allows; auto is its standard filter."),
    # -------------------------------------------------------------- Google models
    SettingSpec("google_text_model", "gemini-3.8-flash", group="google", label="Text model"),
    SettingSpec("google_image_model", "gemini-nano-banana-3", group="google", label="Picture model",
                help="Also paints AI character portraits, at 1024×1024."),
    SettingSpec("google_image_aspect_ratio", "4:3", group="google", label="Picture aspect ratio"),
    SettingSpec("google_image_size", "2K", group="google", label="Picture size"),
    SettingSpec("google_safety_threshold", "off", "choice", choices=GOOGLE_SAFETY_THRESHOLDS, group="google",
                label="Safety filter",
                help="For text and pictures. off is the least strict Google allows; its child-safety and "
                     "prohibited-content filters can't be turned off."),
    SettingSpec("google_video_model", "gemini-omni-1.2-flash", group="google", label="Winner video model"),
    SettingSpec("google_video_duration_seconds", config.DEFAULT_VIDEO_SECONDS, "int", minimum=4,
                maximum=config.MAX_VIDEO_SECONDS, group="google", label="Winner video length (seconds)"),
    SettingSpec("google_video_resolution", "720p", group="google", label="Winner video resolution"),
    SettingSpec("google_video_aspect_ratio", "16:9", group="google", label="Winner video aspect ratio"),
    # ------------------------------------------------------------ xAI (Grok) models
    SettingSpec("xai_text_model", "grok-4.7", group="xai", label="Text model"),
    SettingSpec("xai_image_model", "grok-imagine-image-2.0", group="xai", label="Picture model",
                help="Also paints AI character portraits, at 1024×1024."),
    SettingSpec("xai_image_aspect_ratio", "4:3", group="xai", label="Picture aspect ratio"),
    SettingSpec("xai_image_resolution", "2k", group="xai", label="Picture size"),
    SettingSpec("xai_video_model", "grok-imagine-video-1.5", group="xai", label="Winner video model"),
    # Image-to-video keeps the winning picture's aspect ratio, so there's no setting for it.
    SettingSpec("xai_video_duration_seconds", config.DEFAULT_VIDEO_SECONDS, "int", minimum=1,
                maximum=config.MAX_VIDEO_SECONDS, group="xai", label="Winner video length (seconds)"),
    SettingSpec("xai_video_resolution", "720p", group="xai", label="Winner video resolution"),
    # ---------------------------------------------------------- ElevenLabs models
    # The audio format isn't a setting: every clip is MP3 (elevenlabs_provider.OUTPUT_FORMAT).
    SettingSpec("elevenlabs_voice_design_model", "eleven_ttv_v3", group="elevenlabs", label="Voice design model"),
    SettingSpec("elevenlabs_tts_model", "eleven_v4_turbo", group="elevenlabs", label="Speech model"),
    # The soundtrack of every picture in a game with music (the lobby's Music).
    SettingSpec("elevenlabs_music_model", "music_v2_5", group="elevenlabs", label="Music model"),
    SettingSpec("elevenlabs_music_seconds", config.DEFAULT_MUSIC_SECONDS, "int", minimum=config.MIN_MUSIC_SECONDS,
                maximum=config.MAX_MUSIC_SECONDS, group="elevenlabs", label="Music length (seconds)"),
    # ---------------------------------------------------------------- demo mode
    # How long the offline demo takes to paint a picture (and a quarter of that to write), to feel like the real
    # thing. Not on the Settings page: the environment sets it (PICTUREPLAYOFF_DEMO_DELAY=0 for instant results).
    # Every game setting is the host's, in the lobby, and a new game starts with the host's last ones.
    SettingSpec("demo_delay_seconds", 2.5, "float", env=("PICTUREPLAYOFF_DEMO_DELAY",), minimum=0, maximum=30,
                group="demo", label="Demo mode picture delay (seconds)"),
    # ------------------------------------------------------------------ updates
    SettingSpec("update_check", True, "bool", env=("PICTUREPLAYOFF_UPDATE_CHECK",), group="updates",
                label="Check for updates", help="Once a day, ask GitHub whether a newer version is out."),
    # ------------------------------------------------------------------ internal
    SettingSpec("admin_pin_hash", "", "internal"),
    SettingSpec("instance_secret", "", "internal"),
    # The last check of each company's key: {provider: {"ok", "problem", "message", "at"}}. The setup page's check
    # writes it, and so does a game or the Lounge when a request fails for a reason only the person can fix (or works
    # again): Home, Settings and the host's game screen show a key that needs attention.
    SettingSpec("key_checks", {}, "internal"),
    # Set once the AI of an install from before Google became the default is kept (``_keep_earlier_default``).
    SettingSpec("earlier_default_kept", False, "internal"),
    # The keys a custom AI asks for in its custom_ai.json ("secrets"), typed on the Settings page: {name: value}.
    # Never written into its folder, masked in browsers, and only its adapter gets them (custom_ai.Context.secret).
    SettingSpec("custom_ai_secrets", {}, "internal"),
    # What requests to the custom AI found that only the host can fix: {job: {"problem", "message", "at"}}.
    SettingSpec("custom_ai_problems", {}, "internal"),
)



_BOOLEAN_WORDS = {"1": True, "true": True, "yes": True, "on": True, "0": False, "false": False, "no": False, "off": False}


def _label(spec: SettingSpec) -> str:
    """A setting's name on the Settings page, in the viewer's language."""
    return Msg(spec.label) if spec.label else spec.key

SPEC_BY_KEY: dict[str, SettingSpec] = {spec.key: spec for spec in SPECS}

KEY_LINKS = {
    "openai_api_key": "https://platform.openai.com/api-keys",
    "google_api_key": "https://aistudio.google.com/apikey",
    "xai_api_key": "https://console.x.ai/team/default/api-keys",
    "elevenlabs_api_key": "https://elevenlabs.io/app/developers/api-keys",
}

# Variables that filled in API keys in earlier versions. They are ignored now (keys are typed on
# the Settings page only), and a key that is still set in one of them gets a note in the log.
IGNORED_KEY_VARIABLES = {
    "openai_api_key": ("OPENAI_API_KEY",),
    "google_api_key": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "xai_api_key": ("XAI_API_KEY",),
    "elevenlabs_api_key": ("ELEVENLABS_API_KEY",),
}


def load_env_file(paths: list[Path]) -> dict[str, str]:
    """Parse simple ``KEY=value`` lines from the first ``.env`` file found."""
    values: dict[str, str] = {}
    for path in paths:
        if not path.is_file():
            continue
        try:
            for raw_line in path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.startswith("export "):
                    line = line[len("export "):]
                key, value = line.split("=", 1)
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                values[key.strip()] = value
        except OSError as exc:
            log.warning("Could not read %s: %s", path, exc)
        break
    return values


class SettingsService:
    """Typed access to settings with a database > environment > default order."""

    def __init__(self, repo: SettingsRepo, environ: Mapping[str, str] | None = None):
        self.repo = repo
        file_env = load_env_file(config.env_file_candidates())
        merged = {**file_env, **(os.environ if environ is None else environ)}
        self.env = {key: value for key, value in merged.items() if isinstance(value, str)}
        self._values = repo.all()
        if not self._values.get("instance_secret"):
            secret = secrets.token_hex(32)
            repo.set_many({"instance_secret": secret})
            self._values["instance_secret"] = secret
        self._keep_earlier_default()
        self._note_ignored_keys()

    def _keep_earlier_default(self) -> None:
        """OpenAI wrote and painted by default until Google took over. An install that ran on that default with an
        OpenAI key keeps OpenAI: the choice is saved, once, unless the environment picks the AI."""
        if self._values.get("earlier_default_kept"):
            return
        kept: dict[str, Any] = {"earlier_default_kept": True}
        if str(self._values.get("openai_api_key") or "").strip():
            for role in ("text_provider", "image_provider"):
                spec = SPEC_BY_KEY[role]
                if self._saved(spec) is None and self._env_value(spec) is None:
                    kept[role] = "openai"
        self.repo.set_many(kept)
        self._values.update(kept)

    def _note_ignored_keys(self) -> None:
        for key, names in IGNORED_KEY_VARIABLES.items():
            found = [name for name in names if self.env.get(name, "").strip()]
            if found and not self.has(key):
                log.warning(
                    "%s is set, but PicturePlayoff only uses API keys saved on the Settings page. Paste the key there.",
                    " / ".join(found),
                )

    # ----------------------------------------------------------------- reading
    def _env_value(self, spec: SettingSpec) -> str | None:
        if spec.kind == "secret":
            return None  # API keys come from the Settings page only
        for name in spec.env:
            value = self.env.get(name, "").strip()
            if value:
                return value
        return None

    def _saved(self, spec: SettingSpec) -> Any:
        """The value saved in the app, or None. An empty text only counts for an optional setting."""
        stored = self._values.get(spec.key)
        if stored is None or (stored == "" and not spec.optional):
            return None
        return stored

    def get(self, key: str) -> Any:
        spec = SPEC_BY_KEY[key]
        stored = self._saved(spec)
        if stored is not None:
            return self._coerce(spec, stored)
        env_value = self._env_value(spec)
        if env_value is not None:
            return self._coerce(spec, env_value)
        return spec.default

    def source(self, key: str) -> str:
        """Where a setting's value comes from: "saved" (an override typed in the app), "environment" or "default"."""
        spec = SPEC_BY_KEY[key]
        if self._saved(spec) is not None:
            return "saved"
        if self._env_value(spec) is not None:
            return "environment"
        return "default"

    def has(self, key: str) -> bool:
        return bool(str(self.get(key) or "").strip())

    @property
    def instance_secret(self) -> str:
        return str(self._values.get("instance_secret") or "")

    def internal(self, key: str) -> Any:
        """An internal setting's value (the game keeps these itself: no request can change them)."""
        spec = SPEC_BY_KEY[key]
        if spec.kind != "internal":
            raise ValueError(f"{key} isn't an internal setting")
        value = self._values.get(key)
        return spec.default if value is None else value

    def set_internal(self, key: str, value: Any) -> None:
        if SPEC_BY_KEY[key].kind != "internal":
            raise ValueError(f"{key} isn't an internal setting")
        self.repo.set_many({key: value})
        self._values[key] = value

    # ----------------------------------------------------------------- writing
    def update(self, values: Mapping[str, Any]) -> dict[str, Any]:
        """Validate and persist user edits. Unknown or internal keys are rejected. ``None``, or an empty
        value (unless the setting is optional), forgets the saved value: the default applies again."""
        cleaned: dict[str, Any] = {}
        forget: list[str] = []
        for key, raw in values.items():
            spec = SPEC_BY_KEY.get(key)
            if spec is None or spec.kind == "internal":
                raise ValueError(Msg("Unknown setting: {key}", key=key))
            if raw is None:
                forget.append(key)
                continue
            value = str(raw).strip() if spec.kind == "secret" else self._coerce(spec, raw, strict=True)
            if value == "" and not spec.optional:
                forget.append(key)
                continue
            cleaned[key] = value
        if cleaned:
            self.repo.set_many(cleaned)
            self._values.update(cleaned)
        for key in forget:
            self.reset(key)
        for key in (*cleaned, *forget):
            if key in COMPANY_FOR_KEY:  # a new key (or none): its last check was of another one
                self.forget_check(COMPANY_FOR_KEY[key])
        return cleaned

    # -------------------------------------------------------------- key checks
    def key_checks(self) -> dict[str, dict[str, Any]]:
        """Each company's last key check (``key_checks``), for the companies whose key is saved."""
        checks = self._values.get("key_checks")
        if not isinstance(checks, dict):
            return {}
        return {
            provider: dict(check) for provider, check in checks.items()
            if isinstance(check, dict) and provider in KEY_NAMES and self.has(KEY_NAMES[provider])
        }

    def record_check(self, provider: str, ok: bool, problem: str = "", message: str = "") -> bool:
        """Keep what a company's key check (or a request) found. Returns whether that changed anything."""
        checks = self._values.get("key_checks")
        checks = dict(checks) if isinstance(checks, dict) else {}
        entry = {"ok": bool(ok), "problem": "" if ok else str(problem or ""), "message": "" if ok else str(message or "")}
        before = checks.get(provider)
        if isinstance(before, dict) and all(before.get(key) == value for key, value in entry.items()):
            return False
        checks[provider] = {**entry, "at": now_iso()}
        self.repo.set_many({"key_checks": checks})
        self._values["key_checks"] = checks
        return True

    def forget_check(self, provider: str) -> None:
        checks = self._values.get("key_checks")
        if isinstance(checks, dict) and provider in checks:
            checks = {name: check for name, check in checks.items() if name != provider}
            self.repo.set_many({"key_checks": checks})
            self._values["key_checks"] = checks

    def adopt_new_key(self, key: str) -> dict[str, str]:
        """After an OpenAI, Google or xAI key is saved, switch the jobs that can't run right now (demo mode,
        or a provider without a key) to that provider, where it can do them. Returns what changed."""
        provider = PROVIDER_FOR_KEY.get(key)
        if provider is None or not self.has(key):
            return {}
        changes: dict[str, str] = {}
        for role, choices in PROVIDER_ROLES.items():
            if provider not in choices:
                continue  # OpenAI makes no videos
            current = str(self.get(role))
            current_key = KEY_FOR_PROVIDER_ID.get(current)
            if current == "demo" or (current_key and not self.has(current_key)):
                changes[role] = provider
        if changes:
            self.update(changes)
        return changes

    def reset(self, key: str) -> None:
        spec = SPEC_BY_KEY[key]
        if spec.kind == "internal":
            raise ValueError(Msg("Unknown setting: {key}", key=key))
        self.repo.delete(key)
        self._values.pop(key, None)

    # --------------------------------------------------------------- admin PIN
    def set_admin_pin(self, pin: str | None) -> None:
        if not pin:
            self.repo.set_many({"admin_pin_hash": ""})
            self._values["admin_pin_hash"] = ""
            return
        if not pin.isdigit() or not 4 <= len(pin) <= 12:
            raise ValueError(Msg("The admin PIN must be 4 to 12 digits."))
        if self.env_admin_pin:
            log.info("PICTUREPLAYOFF_ADMIN_PIN is set; it keeps working alongside the PIN saved in the app.")
        salt = secrets.token_hex(16)
        digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 200_000).hex()
        stored = f"{salt}${digest}"
        self.repo.set_many({"admin_pin_hash": stored})
        self._values["admin_pin_hash"] = stored

    @property
    def env_admin_pin(self) -> str:
        """A PIN preset with PICTUREPLAYOFF_ADMIN_PIN (handy for Docker, where nobody is "local")."""
        pin = self.env.get("PICTUREPLAYOFF_ADMIN_PIN", "").strip()
        return pin if pin.isdigit() and 4 <= len(pin) <= 12 else ""

    @property
    def has_admin_pin(self) -> bool:
        return bool(self._values.get("admin_pin_hash") or self.env_admin_pin)

    def env_flag(self, name: str) -> bool:
        return self.env.get(name, "").strip().lower() in ("1", "true", "yes", "on")

    def check_admin_pin(self, pin: str) -> bool:
        if self.env_admin_pin and hmac.compare_digest(str(pin).strip(), self.env_admin_pin):
            return True
        stored = str(self._values.get("admin_pin_hash") or "")
        if not stored or "$" not in stored:
            return False
        salt, digest = stored.split("$", 1)
        candidate = hashlib.pbkdf2_hmac("sha256", str(pin).encode(), salt.encode(), 200_000).hex()
        return hmac.compare_digest(candidate, digest)

    # ----------------------------------------------------------------- display
    @staticmethod
    def mask(secret: str) -> str:
        secret = secret or ""
        if not secret:
            return ""
        if len(secret) <= 8:
            return "•" * len(secret)
        return f"{secret[:3]}…{secret[-4:]}"

    def public_view(self) -> dict[str, Any]:
        """Everything the Settings page needs. Secrets are masked, never sent."""
        items = []
        for spec in SPECS:
            if spec.kind == "internal":
                continue
            value = self.get(spec.key)
            entry: dict[str, Any] = {
                "key": spec.key,
                "kind": spec.kind,
                "group": spec.group,
                "label": _label(spec),
                "help": Msg(spec.help) if spec.help else "",
                "source": self.source(spec.key),
                "default": spec.default,
            }
            if spec.kind == "secret":
                entry["isSet"] = bool(value)
                entry["masked"] = self.mask(str(value or ""))
                entry["link"] = KEY_LINKS.get(spec.key, "")
            else:
                entry["value"] = value
            if spec.optional:
                entry["optional"] = True
            if spec.choices:
                entry["choices"] = list(spec.choices)
            if spec.minimum is not None:
                entry["min"] = spec.minimum
            if spec.maximum is not None:
                entry["max"] = spec.maximum
            items.append(entry)
        return {"items": items, "hasAdminPin": self.has_admin_pin}

    # ---------------------------------------------------------------- coercion
    @staticmethod
    def _coerce(spec: SettingSpec, raw: Any, strict: bool = False) -> Any:
        try:
            if spec.kind == "int":
                value: Any = int(float(raw))
            elif spec.kind == "float":
                value = float(raw)
            elif spec.kind == "bool":
                value = raw if isinstance(raw, bool) else _BOOLEAN_WORDS[str(raw).strip().lower()]
            elif spec.kind == "choice":
                value = str(raw).strip().lower()
                if value not in spec.choices:
                    raise ValueError(Msg("{label} must be one of: {choices}", label=_label(spec), choices=", ".join(spec.choices)))
            else:
                value = str(raw).strip()
        except (TypeError, ValueError, KeyError) as exc:
            if strict:
                message = "" if isinstance(exc, KeyError) else str(exc)  # KeyError: not a yes/no word
                raise ValueError(message or Msg("Invalid value for {label}", label=_label(spec))) from exc
            return spec.default
        if spec.kind in ("int", "float"):
            if spec.minimum is not None and value < spec.minimum:
                if strict:
                    raise ValueError(Msg("{label} must be at least {value}.", label=_label(spec), value=f"{spec.minimum:g}"))
                value = type(value)(spec.minimum)
            if spec.maximum is not None and value > spec.maximum:
                if strict:
                    raise ValueError(Msg("{label} must be at most {value}.", label=_label(spec), value=f"{spec.maximum:g}"))
                value = type(value)(spec.maximum)
        return value
