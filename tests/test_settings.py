"""Settings: precedence, validation, masking and the admin PIN."""

from __future__ import annotations

import logging

import pytest

from pictureplayoff import config
from pictureplayoff.db.database import Database
from pictureplayoff.db.migrations import MIGRATIONS
from pictureplayoff.db.repos import SettingsRepo
from pictureplayoff.providers import ProviderRegistry
from pictureplayoff.providers.google_provider import GoogleVideoProvider
from pictureplayoff.providers.xai_provider import XAIVideoProvider
from pictureplayoff.settings import SPEC_BY_KEY, SettingsService


def make_settings(tmp_path, environ=None) -> SettingsService:
    db = Database(tmp_path / "settings.db")
    db.migrate(MIGRATIONS)
    return SettingsService(SettingsRepo(db), environ or {})


def test_saved_value_beats_environment_beats_default(tmp_path):
    settings = make_settings(tmp_path, {"PICTUREPLAYOFF_TEXT_PROVIDER": "google"})
    assert settings.get("text_provider") == "google"
    assert settings.source("text_provider") == "environment"

    settings.update({"text_provider": "demo"})
    assert settings.get("text_provider") == "demo"
    assert settings.source("text_provider") == "saved"

    settings.reset("text_provider")
    assert settings.source("text_provider") == "environment"
    assert settings.get("xai_video_duration_seconds") == 13
    assert settings.source("xai_video_duration_seconds") == "default"


def test_api_keys_only_come_from_the_settings_page(tmp_path, monkeypatch, caplog):
    env_file = tmp_path / ".env"
    env_file.write_text("OPENAI_API_KEY=sk-from-dotenv-123456\n", encoding="utf-8")
    monkeypatch.setattr(config, "env_file_candidates", lambda: [env_file])
    environ = {
        "GEMINI_API_KEY": "gm-key-abcdefgh",
        "GOOGLE_API_KEY": "gg-key-abcdefgh",
        "ELEVENLABS_API_KEY": "el-key-abcdefgh",
        "XAI_API_KEY": "xai-key-abcdefgh",
    }
    with caplog.at_level(logging.WARNING, logger="pictureplayoff.settings"):
        settings = make_settings(tmp_path, environ)
    for key in ("openai_api_key", "google_api_key", "xai_api_key", "elevenlabs_api_key"):
        assert settings.get(key) == "", f"{key} is never read from the environment or .env"
        assert settings.source(key) == "default" and not settings.has(key)
    assert "OPENAI_API_KEY is set" in caplog.text, "the log says why a key in .env does nothing"
    assert "GEMINI_API_KEY / GOOGLE_API_KEY is set" in caplog.text
    assert "XAI_API_KEY is set" in caplog.text

    settings.update({"openai_api_key": "sk-saved-in-app-987654"})
    assert settings.get("openai_api_key") == "sk-saved-in-app-987654"
    assert settings.source("openai_api_key") == "saved"
    assert all("envNames" not in item for item in settings.public_view()["items"])


def test_the_openai_address_is_not_a_setting(tmp_path):
    settings = make_settings(tmp_path, {"OPENAI_BASE_URL": "https://gateway.example/v1"})
    assert "openai_base_url" not in SPEC_BY_KEY
    assert all(item["key"] != "openai_base_url" for item in settings.public_view()["items"])
    with pytest.raises(ValueError):
        settings.update({"openai_base_url": "https://gateway.example/v1"})


def test_values_survive_a_restart(tmp_path):
    make_settings(tmp_path).update({"image_provider": "google", "xai_video_duration_seconds": 4})
    again = make_settings(tmp_path)
    assert again.get("image_provider") == "google"
    assert again.get("xai_video_duration_seconds") == 4


@pytest.mark.parametrize(
    "values",
    [
        {"text_provider": "skynet"},
        {"xai_video_duration_seconds": 0},
        {"xai_video_duration_seconds": 99},
        {"default_rounds": 4},  # the Settings page's Game tab is gone: the host picks rounds in the lobby
        {"not_a_setting": "x"},
        {"admin_pin_hash": "sneaky"},
    ],
)
def test_bad_values_are_rejected(tmp_path, values):
    with pytest.raises(ValueError):
        make_settings(tmp_path).update(values)


def test_public_view_never_contains_secrets(tmp_path):
    settings = make_settings(tmp_path)
    secret = "sk-proj-super-secret-value-1234"
    settings.update({"openai_api_key": secret, "elevenlabs_api_key": "short"})
    view = settings.public_view()
    assert secret not in repr(view)
    keys = {item["key"]: item for item in view["items"]}
    assert keys["openai_api_key"]["isSet"] is True
    assert keys["openai_api_key"]["masked"] == "sk-…1234"
    assert keys["elevenlabs_api_key"]["masked"] == "•••••"
    assert "value" not in keys["openai_api_key"]
    assert "admin_pin_hash" not in keys and "instance_secret" not in keys


def test_saving_a_key_switches_jobs_that_cannot_run(tmp_path):
    settings = make_settings(tmp_path)
    settings.update({"text_provider": "openai", "image_provider": "demo"})
    settings.update({"google_api_key": "AIza-test-key-123456"})
    assert settings.adopt_new_key("google_api_key") == {"text_provider": "google", "image_provider": "google"}
    settings.update({"openai_api_key": "sk-test-key-123456"})
    assert settings.adopt_new_key("openai_api_key") == {}, "Google can run, so nothing changes"


def test_grok_is_never_a_default_but_its_key_takes_over_jobs_without_one(tmp_path):
    """Google writes, paints and makes the videos until Settings says otherwise. A saved key takes over the jobs
    that can't run: OpenAI's the text and the pictures (it makes no videos, so its key leaves them alone), then
    xAI's the videos."""
    settings = make_settings(tmp_path)
    jobs = ("text_provider", "image_provider", "video_provider")
    assert [settings.get(job) for job in jobs] == ["google", "google", "google"]
    assert [SPEC_BY_KEY[job].choices for job in jobs] == [
        ("openai", "google", "xai", "demo"), ("openai", "google", "xai", "demo"), ("google", "xai")
    ]
    settings.update({"openai_api_key": "sk-test-key-123456"})
    assert settings.adopt_new_key("openai_api_key") == {"text_provider": "openai", "image_provider": "openai"}
    settings.update({"xai_api_key": "xai-test-key-123456"})
    assert settings.adopt_new_key("xai_api_key") == {"video_provider": "xai"}, "only the videos had no key"

    fresh = make_settings(tmp_path / "fresh")
    fresh.update({"xai_api_key": "xai-test-key-123456"})
    assert fresh.adopt_new_key("xai_api_key") == dict.fromkeys(jobs, "xai"), "an xAI key alone can run a game"
    with pytest.raises(ValueError):
        fresh.update({"video_provider": "openai"})


def test_winner_videos_are_made_by_the_ai_chosen_for_them(tmp_path):
    settings = make_settings(tmp_path, {"PICTUREPLAYOFF_VIDEO_PROVIDER": "xai"})
    providers = ProviderRegistry(settings)
    assert isinstance(providers.video(), XAIVideoProvider), "it can come from the environment, like the others"
    assert providers.status()["video"] == {"id": "xai", "label": "xAI Grok", "ready": False}
    assert providers.missing_for_videos() == (
        "xAI Grok is selected for winner videos, but its API key isn't saved in Settings. Add it there or switch videos off."
    )
    settings.update({"xai_api_key": "xai-test-key-123456"})
    assert providers.video_ready() and providers.missing_for_videos() == ""
    assert providers.status()["keys"]["xai"] is True
    settings.update({"video_provider": "google"})
    assert isinstance(providers.video(), GoogleVideoProvider)
    assert providers.status()["video"]["label"] == "Google Gemini" and not providers.video_ready()


def test_winner_videos_last_thirteen_seconds_and_fifteen_at_most(tmp_path):
    settings = make_settings(tmp_path)
    for key in ("google_video_duration_seconds", "xai_video_duration_seconds"):
        assert settings.get(key) == config.DEFAULT_VIDEO_SECONDS == 13
        assert config.MAX_VIDEO_SECONDS == 15, "both video models take up to 15 seconds"
        with pytest.raises(ValueError, match="at most 15"):
            settings.update({key: 16})
        settings.update({key: 15})
        assert settings.get(key) == 15
        settings.update({key: 6})
        assert settings.get(key) == 6
    settings.repo.set_many({"google_video_duration_seconds": 60})  # saved by a version that allowed 60 seconds
    assert SettingsService(settings.repo, {}).get("google_video_duration_seconds") == 15


def test_admin_pin(tmp_path):
    settings = make_settings(tmp_path)
    assert not settings.has_admin_pin
    with pytest.raises(ValueError):
        settings.set_admin_pin("12ab")
    settings.set_admin_pin("2468")
    assert settings.has_admin_pin
    assert settings.check_admin_pin("2468")
    assert not settings.check_admin_pin("1357")
    assert "2468" not in repr(SettingsRepo(settings.repo.db).all())
    settings.set_admin_pin(None)
    assert not settings.has_admin_pin


def test_admin_pin_from_environment(tmp_path):
    settings = make_settings(tmp_path, {"PICTUREPLAYOFF_ADMIN_PIN": "9090"})
    assert settings.has_admin_pin
    assert settings.check_admin_pin("9090")
    assert not settings.check_admin_pin("0000")
    assert not make_settings(tmp_path, {"PICTUREPLAYOFF_ADMIN_PIN": "12"}).has_admin_pin, "too short to be safe"


def test_a_saved_model_is_an_override_until_it_is_forgotten(tmp_path):
    settings = make_settings(tmp_path)
    default = SPEC_BY_KEY["openai_text_model"].default
    assert settings.get("openai_text_model") == default and settings.source("openai_text_model") == "default"
    settings.update({"openai_text_model": "my-model"})
    assert settings.get("openai_text_model") == "my-model" and settings.source("openai_text_model") == "saved"
    settings.update({"openai_text_model": None})
    assert settings.get("openai_text_model") == default and settings.source("openai_text_model") == "default"
    assert "openai_text_model" not in SettingsRepo(settings.repo.db).all(), "forgotten, so later versions' defaults apply"
    settings.update({"openai_text_model": "  "})
    assert settings.source("openai_text_model") == "default", "an empty model name means the default"


def test_an_optional_setting_can_be_left_empty(tmp_path):
    settings = make_settings(tmp_path)
    assert settings.get("openai_image_complexity") == "high"
    settings.update({"openai_image_complexity": ""})
    assert settings.get("openai_image_complexity") == "" and settings.source("openai_image_complexity") == "saved"
    assert make_settings(tmp_path).get("openai_image_complexity") == "", "empty means: leave the parameter out"
    entry = next(item for item in settings.public_view()["items"] if item["key"] == "openai_image_complexity")
    assert entry["optional"] is True and entry["value"] == ""
    settings.reset("openai_image_complexity")
    assert settings.get("openai_image_complexity") == "high"


def test_the_image_model_decides_how_many_people_fit_in_a_picture(tmp_path):
    """Each person brings at least their front photo, so a picture has room for as many people as the image
    model takes images: 16 with OpenAI, 14 with Google, 5 with xAI. Browsers get it with the providers' status."""
    settings = make_settings(tmp_path)
    providers = ProviderRegistry(settings)
    for provider_id, most in (("openai", 16), ("google", 14), ("xai", 5), ("demo", 16)):
        settings.update({"image_provider": provider_id})
        assert providers.image().max_people == providers.image().max_references == most
        assert providers.status()["image"]["maxPeople"] == most


def test_installs_that_ran_on_openai_keep_it_when_google_becomes_the_default(tmp_path):
    """OpenAI wrote and painted by default until Google took over. An install with an OpenAI key that never chose
    an AI keeps OpenAI, once; the environment's choice and installs without an OpenAI key are left alone."""
    def earlier(folder, values, environ=None):
        db = Database(folder / "settings.db")
        db.migrate(MIGRATIONS)
        SettingsRepo(db).set_many(values)  # what an earlier version saved
        return SettingsService(SettingsRepo(db), environ or {})

    (tmp_path / "a").mkdir()
    kept = earlier(tmp_path / "a", {"openai_api_key": "sk-proj-earlier"})
    assert (kept.get("text_provider"), kept.get("image_provider")) == ("openai", "openai")
    assert kept.source("text_provider") == "saved"

    (tmp_path / "b").mkdir()
    chosen = earlier(tmp_path / "b", {"openai_api_key": "sk-proj-earlier", "image_provider": "xai"},
                     {"PICTUREPLAYOFF_TEXT_PROVIDER": "demo"})
    assert (chosen.get("text_provider"), chosen.get("image_provider")) == ("demo", "xai"), "what was chosen stays"

    (tmp_path / "c").mkdir()
    fresh = earlier(tmp_path / "c", {})
    assert fresh.get("text_provider") == "google"
    fresh.update({"openai_api_key": "sk-proj-later"})
    again = SettingsService(fresh.repo, {})
    assert again.get("text_provider") == "google", "only once: a key saved later goes through adopt_new_key"


def test_a_pasted_key_is_cleaned_and_its_company_told_by_its_shape():
    from pictureplayoff.settings import clean_key, key_owner

    assert clean_key('  "AQ.Ab12-cd34"\n') == "AQ.Ab12-cd34"
    assert clean_key("Bearer sk-proj-abc\u200bdef") == "sk-proj-abcdef"
    assert clean_key("GEMINI_API_KEY=AIzaSyXYZ") == "AIzaSyXYZ"
    assert clean_key("ab cd\tef") == "abcdef", "a key has no spaces: those are from the copying"
    owners = {"AQ.Ab12": "google", "AIzaSy": "google", "sk-proj-1": "openai", "sk-1": "openai", "xai-1": "xai",
              "sk_1": "elevenlabs", "sk-ant-api03": "", "hello": None}
    assert {key: key_owner(key) for key in owners} == owners


def test_a_key_check_is_kept_until_the_key_changes(tmp_path):
    settings = make_settings(tmp_path)
    settings.update({"google_api_key": "AQ.test-key-1234567890"})
    assert settings.record_check("google", False, "no_payment", "Your key works, but Google paints pictures only after you add a payment card.")
    assert not settings.record_check("google", False, "no_payment", "Your key works, but Google paints pictures only after you add a payment card."), \
        "the same finding again changes nothing"
    assert settings.key_checks()["google"]["problem"] == "no_payment"
    settings.record_check("openai", True)
    assert "openai" not in settings.key_checks(), "only the checks of saved keys"
    settings.update({"google_api_key": "AQ.another-key-0987654321"})
    assert "google" not in settings.key_checks(), "a new key: the last check was of another one"
