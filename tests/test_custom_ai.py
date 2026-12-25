"""Custom AI: a host's own AI, connected from a folder by their coding agent (pictureplayoff/custom_ai/). Every adapter
here is a test one written into a temporary folder; the ones that "call a model" use the demo AI, never the network."""

from __future__ import annotations

import dataclasses
import io
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from pictureplayoff import custom_ai
from pictureplayoff.custom_ai import checks, folder, manifest, prompt_files, samples, service, tasks
from pictureplayoff.custom_ai.cli import main as cli
from pictureplayoff.custom_ai.service import CustomAI
from pictureplayoff.db import MIGRATIONS, Database
from pictureplayoff.db.repos import SettingsRepo
from pictureplayoff.providers import ContentBlocked, ImageInput, ProviderError, TransientProviderError
from pictureplayoff.providers.base import UNREACHABLE, WRONG_KEY
from pictureplayoff.providers.demo_provider import DemoTextProvider
from pictureplayoff.settings import SettingsService

from .helpers import make_context

# A custom AI that works: the demo AI behind the contract. It keeps every request it gets, for the tests to look at.
GOOD = '''
from pictureplayoff.custom_ai import Context, PictureRequest, TextRequest
from pictureplayoff.providers.demo_provider import DemoImageProvider, DemoTextProvider

TEXT = DemoTextProvider(None)
PICTURES = DemoImageProvider(None)
SEEN = []


def write(request: TextRequest, ctx: Context) -> str:
    SEEN.append(request)
    if request.task == "check":
        return "red" if request.images else "Ready"
    return TEXT.generate(request.prompt, system=request.system, task=request.task)


def paint(request: PictureRequest, ctx: Context) -> bytes:
    SEEN.append(request)
    if request.kind == "portrait":
        return PICTURES.generate_portrait(request.prompt)
    return PICTURES.generate_scene(request.prompt)
'''

JOBS = {"text": {"sees_pictures": True, "at_once": 2}, "pictures": {"people_photos": 2}}

# Every job: the demo's voices (WAV), music (WAV) and a made-up MP4. Its voices are "custom-1", "custom-2"…, and it
# forgets them when they're deleted, as a service does.
MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2avc1mp41" + bytes(64)
FULL = GOOD + """
from pictureplayoff.custom_ai import MusicRequest, Speech, UnknownVoice, VideoRequest, Voice, VoiceDesign, VoiceSample
from pictureplayoff.providers.base import MusicIdea
from pictureplayoff.providers.demo_provider import DemoMusicProvider, DemoVoiceProvider

VOICE = DemoVoiceProvider(None)
MUSIC = DemoMusicProvider(None)
MADE = []
DELETED = []


def design_voice(request: VoiceDesign, ctx: Context) -> str:
    SEEN.append(request)
    MADE.append(f"custom-{len(MADE) + 1}")
    return MADE[-1]


def clone_voice(request: VoiceSample, ctx: Context) -> str:
    SEEN.append(request)
    MADE.append(f"custom-{len(MADE) + 1}")
    return MADE[-1]


def speak(request: Speech, ctx: Context) -> bytes:
    SEEN.append(request)
    if request.voice_id in DELETED:
        raise UnknownVoice(f"No voice {request.voice_id}")
    return VOICE.speak(request.voice_id, request.text)


def delete_voice(request: Voice, ctx: Context) -> bool:
    DELETED.append(request.voice_id)
    return True


def compose(request: MusicRequest, ctx: Context) -> bytes:
    SEEN.append(request)
    return MUSIC.compose(MusicIdea(title=request.title, tone=request.tone, styles=list(request.styles)), request.seconds)


def film(request: VideoRequest, ctx: Context) -> bytes:
    SEEN.append(request)
    return MP4_BYTES
""".replace("MP4_BYTES", repr(MP4))
EVERY_JOB = {**JOBS, "voices": {"audio_tags": True}, "music": {"seconds": 12}, "videos": {"seconds": 6, "people_photos": 2}}


def write_folder(target: Path, adapter: str = GOOD, jobs: dict[str, Any] | None = None, **extra: Any) -> Path:
    target.mkdir(parents=True, exist_ok=True)
    (target / "adapter.py").write_text(adapter, encoding="utf-8")
    data = {"contract": 1, "name": "Test AI", "local": True, "jobs": JOBS if jobs is None else jobs, **extra}
    (target / "custom_ai.json").write_text(json.dumps(data), encoding="utf-8")
    return target


def make_custom(tmp_path: Path, adapter: str = GOOD, jobs: dict[str, Any] | None = None, **extra: Any) -> CustomAI:
    db = Database(tmp_path / "test.db")
    db.migrate(MIGRATIONS)
    settings = SettingsService(SettingsRepo(db), environ={})
    return CustomAI(settings, write_folder(tmp_path / "custom-ai", adapter, jobs, **extra))


def put(path: Path, text: str) -> None:
    """Write a file in the folder, as a coding agent does (with a new time, so the signature sees it at once)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    later = time.time() + 2
    os.utime(path, (later, later))


def edit(custom: CustomAI, adapter: str) -> None:
    """Change adapter.py."""
    put(custom.path("adapter.py"), adapter)


def png(size: tuple[int, int] = (320, 240), kind: str = "PNG") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (200, 40, 40)).save(buffer, kind)
    return buffer.getvalue()


# ------------------------------------------------------------------ the contract
def test_the_contract_only_grows():
    """Adapters import these: a field may be added (with a default, at the end), never renamed or removed. A change an
    old adapter couldn't take is a new contract number."""
    fields = {cls.__name__: [field.name for field in dataclasses.fields(cls)]
              for cls in (custom_ai.Image, custom_ai.TextRequest, custom_ai.PictureRequest)}
    assert fields == {
        "Image": ["data", "mime_type", "label", "alt"],
        "TextRequest": ["task", "prompt", "system", "images", "json", "schema", "inputs", "temperature",
                        "game_prompt", "game_system"],
        "PictureRequest": ["kind", "prompt", "style", "references", "shape", "game_prompt"],
    }
    assert set(custom_ai.__all__) >= {"Busy", "Refused", "Failed", "Context", "TextRequest", "PictureRequest", "Image",
                                       "TEXT", "PICTURES", "SCENE", "PORTRAIT", "CONTRACT"}
    assert custom_ai.CONTRACT == 1
    ctx = custom_ai.Context(folder=Path("."), secrets={"k": "v"}, options={"o": 1}, timeout=5, log=None)
    assert (ctx.secret("k"), ctx.secret("nope"), ctx.option("o"), ctx.option("x", 2)) == ("v", "", 1, 2)
    with pytest.raises(custom_ai.Failed):
        ctx.write("Hi")  # not from inside write()
    assert custom_ai.Failed("x", problem="wrong_key").problem == "wrong_key"
    assert custom_ai.Failed("x", problem="made up").problem == ""


def test_every_ai_request_is_a_task_with_a_sample():
    """A new AI request needs its task in custom_ai/tasks.py (its answer and inputs) and a sample in samples.py: the
    folder's reference requests and the thorough check come from them."""
    demo_tasks = {name[len("_task_"):] for name in dir(DemoTextProvider) if name.startswith("_task_")}
    assert set(tasks.TASKS) == demo_tasks
    assert set(samples.SAMPLES) == set(tasks.TASKS)
    plain = {name for name, task in tasks.TASKS.items() if not task.json}
    assert plain == {"topic", "safe_rewrite"}
    for task in tasks.TASKS.values():  # strict schemas: every key required, nothing else
        if task.answer:
            assert task.answer["required"] == list(task.answer["properties"]) and not task.answer["additionalProperties"]


def test_every_request_carries_the_inputs_its_prompt_was_built_from():
    requests_made = folder.sample_requests()
    assert set(requests_made) == set(tasks.TASKS)
    for name, request in requests_made.items():
        assert list(request["inputs"]) and set(request["inputs"]) <= set(tasks.inputs_of(name)), name
    scene = requests_made["scene"]["inputs"]
    assert scene["current_topic"] == samples.TOPIC and scene["frame"] == samples.prompts.SCENE_FRAMES[1]
    assert requests_made["chat"]["inputs"]["player_name"] == samples.NAME, "a chat line has its system prompt's too"
    vote = requests_made["vote"]
    assert [image["alt"] for image in vote["images"]] == [description for _id, description in samples.PICTURES]


# ---------------------------------------------------------------- custom_ai.json
def test_custom_ai_json_says_what_is_wrong_with_it():
    good = manifest.parse({"contract": 1, "jobs": {"text": {"sees_pictures": True}, "pictures": {}}})
    assert good.offers("text") and good.offers("pictures") and good.job("text").sees_pictures
    assert good.job("pictures").timeout == 300 and good.job("text").at_once == 1
    more = manifest.parse({"jobs": {"text": {}, "voices": {"audio_tags": True}, "videos": {"seconds": 6, "people_photos": 2}},
                           "colour": "blue"})
    assert more.offers("voices") and more.job("voices").audio_tags and more.job("voices").timeout == 60
    assert more.job("videos").seconds == 6 and more.job("videos").people_photos == 2 and not more.offers("music")
    assert more.job("videos").timeout == 1800, "a video may take many minutes on one GPU"
    assert any('"colour"' in note for note in more.notes), "a newer version's field is a note, not an error"
    with pytest.raises(manifest.ManifestError) as broken:
        manifest.parse({"contract": 7, "jobs": {"text": {"at_once": 0}, "paint": {}, "videos": {"seconds": 600}},
                        "secrets": [{"name": "bad name"}]})
    problems = " ".join(broken.value.problems)
    assert "contract 7" in problems and "at_once" in problems and '"jobs.paint" isn\'t a job' in problems
    assert "secrets[0].name" in problems and '"jobs.videos.seconds"' in problems


def test_unreadable_custom_ai_json_names_the_line(tmp_path):
    (tmp_path / "custom_ai.json").write_text('{"jobs": {"text": {}},}', encoding="utf-8")
    with pytest.raises(manifest.ManifestError, match="isn't valid JSON.*line 1"):
        manifest.read(tmp_path / "custom_ai.json")


# ------------------------------------------------------------------ prompt files
def test_a_prompt_file_wraps_or_replaces_the_games_prompt(tmp_path):
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    inputs = {"seed_description": "Napoleon", "background": "An emperor.", "previous_topics": "none", "language": ""}
    (prompts / "scene.md").write_text("${prompt}\n\nAnswer with one JSON object and nothing else.", encoding="utf-8")
    (prompts / "topic.md").write_text('You are ${seed_description}. ${background}\nA topic: {"like": "$$5 JSON"}', encoding="utf-8")
    (prompts / "_all.md").write_text("${prompt}\n(be brief)", encoding="utf-8")
    prompt, system = prompt_files.apply_text(tmp_path, "scene", "THE GAME'S PROMPT", "", {})
    assert prompt == "THE GAME'S PROMPT\n\nAnswer with one JSON object and nothing else.\n(be brief)" and system == ""
    prompt, _ = prompt_files.apply_text(tmp_path, "topic", "THE GAME'S PROMPT", "", inputs)
    assert prompt.startswith("You are Napoleon. An emperor.\nA topic: {\"like\": \"$5 JSON\"}")
    assert "THE GAME'S PROMPT" not in prompt, "without ${prompt}, it replaces the game's"
    (prompts / "topic.md").write_text("Hello ${bio}", encoding="utf-8")
    with pytest.raises(prompt_files.PromptFileError, match=r"uses \$\{bio\}.*It has: \$\{prompt\}, \$\{seed_description\}"):
        prompt_files.apply_text(tmp_path, "topic", "x", "", inputs)
    (prompts / "_all.md").write_text("No placeholder", encoding="utf-8")
    with pytest.raises(prompt_files.PromptFileError, match="must contain"):
        prompt_files.apply_text(tmp_path, "scene", "x", "", {})


def test_picture_prompt_files_must_keep_the_description(tmp_path):
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "picture.md").write_text("${style}. ${prompt}, no text", encoding="utf-8")
    assert prompt_files.apply_picture(tmp_path, "scene", "A fox", "Watercolor") == ("A fox", "Watercolor"), "scenes only"
    (tmp_path / "prompts" / "scene.md").unlink(missing_ok=True)
    assert prompt_files.apply_picture(tmp_path, "picture", "A fox", "Watercolor") == ("Watercolor. A fox, no text", "")
    (tmp_path / "prompts" / "portrait.md").write_text("Portrait please", encoding="utf-8")
    with pytest.raises(prompt_files.PromptFileError, match=r"must contain \$\{prompt\}"):
        prompt_files.apply_picture(tmp_path, "portrait", "A fox", "")


def test_prompt_files_are_tried_without_sending_anything(tmp_path):
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "scen.md").write_text("${prompt}", encoding="utf-8")
    (prompts / "vote.md").write_text("${prompt} ${nonsense}", encoding="utf-8")
    (prompts / "notes.txt").write_text("hello", encoding="utf-8")
    (prompts / "chat.system.md").write_text("${system}\nStay short.", encoding="utf-8")
    (prompts / "portrait.md").write_text("A friendly portrait.", encoding="utf-8")
    review = prompt_files.review(tmp_path)
    assert set(review.errors) == {"text", "pictures"}, "each file stops only the job it's for"
    assert "${nonsense}" in " ".join(review.errors["text"]) and "chat.system" not in " ".join(review.errors["text"])
    assert "portrait.md must contain ${prompt}" in " ".join(review.errors["pictures"])
    unused = " ".join(review.unused)
    assert "scen.md isn't used" in unused and "notes.txt isn't used" in unused


def test_a_prompt_file_that_cant_work_stops_its_job_before_anything_is_sent(tmp_path):
    custom = make_custom(tmp_path)
    assert checks.run(custom)["text"].ok and custom.can_play()
    # An update renamed an input this file uses (vote has no ${bio}), and this one is for a request that doesn't exist.
    put(custom.path("prompts", "vote.md"), "Vote for the funniest picture. ${bio}")
    put(custom.path("prompts", "chime.md"), "${prompt}")
    row = custom.view()["rows"][0]
    assert row["status"] == "failed" and "prompts/vote.md uses ${bio}" in row["message"], row
    assert not custom.can_play() and "A prompt file" in custom.missing_for_play()
    assert "prompts/vote.md" in custom.details()["reports"]["text"], "the report for the coding agent names the file"
    sent = custom.loaded().module.SEEN
    assert not checks.run(custom, ["text"])["text"].ok and sent == [], "the check fails without calling the adapter"
    assert any("chime.md isn't used" in note for note in custom.loaded().notes)

    put(custom.path("prompts", "vote.md"), "${prompt}\nVote fast.")
    results = checks.run(custom)
    assert results["text"].ok and results["pictures"].ok and custom.can_play()
    row = custom.view()["rows"][0]
    assert row["status"] == "ok" and any("chime.md isn't used" in warning for warning in row["warnings"])


def test_after_a_game_update_the_rows_ask_for_a_new_check(tmp_path, monkeypatch):
    custom = make_custom(tmp_path)
    assert checks.run(custom)["text"].ok and custom.can_play()
    monkeypatch.setattr(service, "__version__", "99.0")
    assert not custom.can_play(), "the adapter now runs inside a game it wasn't checked with"
    assert [row["status"] for row in custom.view()["rows"][:2]] == ["updated", "updated"]
    assert "PicturePlayoff was updated" in custom.missing_for_play()
    assert checks.run(custom)["text"].ok and custom.can_play()

    # A check from before checks kept the game's version can't tell an update from an edit.
    checks_file = custom.path(".status", "checks.json")
    data = json.loads(checks_file.read_text(encoding="utf-8"))
    for check in data["jobs"].values():
        del check["version"]
    put(checks_file, json.dumps(data))
    monkeypatch.setattr(service, "__version__", "100.0")
    assert [row["status"] for row in custom.view()["rows"][:2]] == ["changed", "changed"]
    assert "Your custom AI changed" in custom.missing_for_play()


def test_an_adapter_that_imports_the_examples_is_told_to_copy_them(tmp_path):
    custom = make_custom(tmp_path, "from .examples import helper\n" + GOOD)
    put(custom.path("examples", "helper.py"), "VALUE = 1\n")
    loaded = custom.loaded()
    assert not loaded.error, loaded.error
    assert any("imports from examples/" in note for note in loaded.notes), loaded.notes


# ---------------------------------------------------------------------- loading
def test_a_broken_adapter_says_why_and_where(tmp_path):
    custom = make_custom(tmp_path, adapter="def write(request, ctx)\n    return 'ok'\n")
    loaded = custom.loaded()
    assert "adapter.py didn't load: SyntaxError" in loaded.error and "adapter.py" in loaded.trace
    edit(custom, "def write(request, ctx):\n    return 'ok'\n")
    assert "has no paint(request, ctx) function" in custom.loaded().error
    with pytest.raises(ProviderError, match="doesn't load"):
        custom.text.generate("Hi", task="check")


def test_a_changed_folder_loads_fresh(tmp_path):
    custom = make_custom(tmp_path)
    first = custom.loaded()
    assert first is custom.loaded(), "unchanged: the same module"
    edit(custom, GOOD.replace('return "red" if request.images else "Ready"', 'return "Changed"'))
    second = custom.loaded()
    assert second.signature != first.signature and second.module is not first.module
    assert custom.text.generate("Hi", task="check") == "Changed"


def test_adapter_errors_become_the_games(tmp_path):
    adapter = '''
import requests
from pictureplayoff.custom_ai import Busy, Failed, Refused

def write(request, ctx):
    kind = request.prompt
    if kind == "busy":
        raise Busy("The GPU is busy.", retry_after=3)
    if kind == "refused":
        raise Refused("Too spicy.", stage="input", categories=["sexual"])
    if kind == "key":
        raise Failed("Venice refused the key " + ctx.secret("venice_key") + ".", problem="wrong_key")
    if kind == "down":
        session = requests.Session()
        session.trust_env = False  # never through a proxy
        session.get("http://127.0.0.1:9/nothing", timeout=1)
    if kind == "401":
        response = requests.Response()
        response.status_code, response._content, response.url = 401, b"bad key", "http://127.0.0.1/v1/chat"
        response.raise_for_status()
    if kind == "slow":
        import time
        time.sleep(3)
    return 42

def paint(request, ctx):
    return b"not a picture"
'''
    custom = make_custom(tmp_path, adapter, jobs={"text": {"timeout": 5}, "pictures": {}},
                         secrets=[{"name": "venice_key", "label": "Venice API key"}])
    custom.save_secret("venice_key", "sk-very-secret-123")

    def fails(prompt: str) -> ProviderError:
        with pytest.raises(ProviderError) as caught:
            custom.text.generate(prompt, task="adapter")
        return caught.value

    busy = fails("busy")
    assert isinstance(busy, TransientProviderError) and busy.retry_after == 3
    refused = fails("refused")
    assert isinstance(refused, ContentBlocked) and refused.stage == "input" and refused.categories == ("sexual",)
    key = fails("key")
    assert key.problem == WRONG_KEY and "sk-very-secret-123" not in str(key) and "•••" in str(key)
    assert "sk-very-secret-123" not in custom.last_trace["text"], "nor in what's copied for the coding agent"
    down = fails("down")
    assert down.problem == UNREACHABLE and "127.0.0.1:9" in str(down)
    assert fails("401").problem == WRONG_KEY
    assert "returned int, not text" in str(fails("other"))
    with pytest.raises(ProviderError, match="13 bytes that aren't a picture. They start with: not a picture"):
        custom.pictures.generate_scene("A fox")


def test_a_call_that_takes_too_long_is_given_up(tmp_path, monkeypatch):
    """Python can't stop a thread: the game stops waiting for it, and its daemon thread never holds up quitting."""
    from pictureplayoff.custom_ai import service

    with pytest.raises(TimeoutError):
        service.run_for(0.1, time.sleep, 1)
    assert service.run_for(1, lambda value: value * 2, 21) == 42
    custom = make_custom(tmp_path)

    def too_slow(timeout, *args):
        raise TimeoutError(f"no answer in {timeout:g} seconds")

    monkeypatch.setattr(service, "run_for", too_slow)
    with pytest.raises(TransientProviderError, match="took longer than 120 seconds"):
        custom.text.generate("Hi", task="topic")


def test_at_once_holds_back_the_next_request(tmp_path):
    adapter = '''
import threading, time
LOCK = threading.Lock()
RUNNING = [0]
MOST = [0]

def write(request, ctx):
    with LOCK:
        RUNNING[0] += 1
        MOST[0] = max(MOST[0], RUNNING[0])
    time.sleep(0.2)
    with LOCK:
        RUNNING[0] -= 1
    return "ok"

def paint(request, ctx):
    return b""
'''
    custom = make_custom(tmp_path, adapter, jobs={"text": {"at_once": 1}, "pictures": {}})
    threads = [threading.Thread(target=custom.text.generate, args=("Hi",), kwargs={"task": "topic"}) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert custom.loaded().module.MOST[0] == 1


# ------------------------------------------------------------------ the requests
def test_answers_are_cleaned_and_json_is_asked_for_once_more(tmp_path):
    adapter = '''
CALLS = []

def write(request, ctx):
    CALLS.append(request)
    if len(CALLS) == 1:
        return "<think>Hmm, a fox {maybe}</think>Sure! Here it is"
    return "```json\\n{\\"prompt\\": \\"A fox\\", \\"why\\": \\"Because\\"}\\n```"

def paint(request, ctx):
    return b""
'''
    custom = make_custom(tmp_path, adapter)
    answer = custom.text.generate("Describe a picture", task="scene")
    calls = custom.loaded().module.CALLS
    assert answer == '{"prompt": "A fox", "why": "Because"}'
    assert len(calls) == 2 and "wasn't one JSON object" in calls[1].prompt
    first = calls[0]
    assert first.json and first.schema == tasks.TASKS["scene"].answer, "scene parses JSON though the call doesn't ask"


def test_a_text_model_that_cant_see_pictures_reads_their_descriptions(tmp_path):
    custom = make_custom(tmp_path, jobs={"text": {"sees_pictures": False}, "pictures": {}})
    result = samples.SAMPLES["vote"](custom.text)
    request = custom.loaded().module.SEEN[-1]
    assert request.task == "vote" and request.images == ()
    assert "described in words instead" in request.prompt
    for _submission, description in samples.PICTURES:
        assert description in request.prompt
    assert "image_file=image_1: A walrus" in request.prompt
    assert result["submission_id"] in {submission for submission, _ in samples.PICTURES}


def test_a_text_model_that_sees_pictures_gets_them(tmp_path):
    custom = make_custom(tmp_path)
    samples.SAMPLES["vote"](custom.text)
    request = custom.loaded().module.SEEN[-1]
    assert [image.label for image in request.images] == ["image_file=image_1", "image_file=image_2"]
    assert request.images[0].alt and "described in words" not in request.prompt


def test_pictures_are_checked_before_the_game_keeps_them(tmp_path):
    adapter = '''
SIZE = [None]

def write(request, ctx):
    return "ok"

def paint(request, ctx):
    return SIZE[0]
'''
    custom = make_custom(tmp_path, adapter, jobs={"text": {}, "pictures": {"people_photos": 1}})
    module = custom.loaded().module
    module.SIZE[0] = png()
    assert custom.pictures.generate_scene("A fox") == module.SIZE[0], "a PNG is kept as it came"
    module.SIZE[0] = png(kind="BMP")
    assert custom.pictures.generate_scene("A fox").startswith(b"\x89PNG"), "another kind becomes a PNG"
    module.SIZE[0] = png((40, 30))
    with pytest.raises(ProviderError, match="only 40×30"):
        custom.pictures.generate_scene("A fox")
    module.SIZE[0] = "a string"
    with pytest.raises(ProviderError, match="returned str"):
        custom.pictures.generate_portrait("A fox")
    photo = ImageInput(png(), "image/png")
    with pytest.raises(ProviderError, match="1 photos in one picture at most"):
        custom.pictures.generate_scene("Two people", references=[photo, photo])


def test_paint_gets_the_style_the_references_and_its_own_text_job(tmp_path):
    adapter = GOOD.replace("def paint(request: PictureRequest, ctx: Context) -> bytes:\n    SEEN.append(request)",
                           "def paint(request: PictureRequest, ctx: Context) -> bytes:\n    SEEN.append(request)\n"
                           "    SEEN.append(ctx.write('Shorten this'))")
    custom = make_custom(tmp_path, adapter)
    photo = ImageInput(png(), "image/png", alt="Sam: short hair")
    custom.pictures.generate_scene("Sam on a boat", references=[photo], system_instruction="ART STYLE: Watercolor")
    seen = custom.loaded().module.SEEN
    request = next(item for item in seen if isinstance(item, custom_ai.PictureRequest))
    assert (request.kind, request.style, request.shape) == ("scene", "ART STYLE: Watercolor", "4:3")
    assert request.references[0].label == "input image 1" and request.references[0].alt == "Sam: short hair"
    assert any(isinstance(item, custom_ai.TextRequest) and item.task == "adapter" for item in seen)


# ------------------------------------------------------------------- the checks
def test_the_checks_say_what_works_and_keep_it(tmp_path):
    custom = make_custom(tmp_path)
    results = checks.run(custom)
    assert results["text"].ok and results["pictures"].ok, (results["text"].message, results["pictures"].message)
    assert "Sees pictures" in results["text"].detail and "up to 2 people" in results["pictures"].detail
    assert custom.can_play() and custom.missing_for_play() == ""
    assert {path.name for path in custom.path(".status").iterdir()} >= {"checks.json", "check-scene.png",
                                                                          "check-portrait.png", "check-people.png"}
    edit(custom, GOOD + "\n# changed\n")
    assert not custom.can_play(), "a changed folder needs a new check"
    assert "changed since its last check" in custom.missing_for_play()
    assert [row["status"] for row in custom.view()["rows"][:2]] == ["changed", "changed"]


def test_a_check_says_why_a_job_failed(tmp_path):
    custom = make_custom(tmp_path, GOOD.replace('return "red" if request.images else "Ready"',
                                                'return "blue" if request.images else "Ready"'))
    results = checks.run(custom)
    assert not results["text"].ok and "didn't see a red circle" in results["text"].message
    assert "“blue”" in results["text"].message
    assert results["pictures"].ok
    row = custom.view()["rows"][0]
    assert row["status"] == "failed" and "red circle" in row["message"]
    assert "text" in custom.details()["reports"] and "Check it again:" in custom.details()["reports"]["text"]


def test_ready_says_what_isnt_running(tmp_path):
    custom = make_custom(tmp_path, GOOD + "\n\ndef ready(ctx):\n    return 'LM Studio isn\\'t running on port 1234.'\n")
    results = checks.run(custom)
    assert not results["text"].ok and "LM Studio isn't running" in results["text"].message


def test_the_thorough_check_sends_every_task(tmp_path):
    custom = make_custom(tmp_path)
    checks.run(custom, tasks=True)
    summary = custom.view()["tasks"]
    assert summary == {"passed": 26, "total": 26, "failed": [], "at": summary["at"], "current": True}


def test_check_messages_come_back_in_the_viewers_language(tmp_path):
    from pictureplayoff.i18n import Msg, localize

    custom = make_custom(tmp_path)
    checks.run(custom)
    detail = custom.view()["rows"][0]["detail"]
    assert isinstance(detail, Msg)
    assert "Видит картинки" in localize(detail, "ru")


# ----------------------------------------------------------------- the folder
def test_the_folder_is_made_for_the_hosts_coding_agent(tmp_path):
    db = Database(tmp_path / "test.db")
    db.migrate(MIGRATIONS)
    custom = CustomAI(SettingsService(SettingsRepo(db), environ={}), tmp_path / "data" / "custom-ai")
    written = folder.create(custom, tmp_path / "data")
    assert written == ["adapter.py", "custom_ai.json", "NOTES.md"]
    agents = custom.path("AGENTS.md").read_text(encoding="utf-8")
    assert str(custom.folder) in agents and "custom-ai --data-dir" in agents and "{{" not in agents
    assert custom.path("CLAUDE.md").read_text() == "@AGENTS.md\n"
    assert (custom.path("reference", "requests", "scene.json")).is_file()
    assert "`scene`" in custom.path("reference", "tasks.md").read_text(encoding="utf-8")
    assert custom.path("examples", "comfyui_workflow.json").is_file()
    assert custom.view()["state"] == "template", "custom_ai.json offers no job yet"
    custom.path("adapter.py").write_text("# the agent's own\n", encoding="utf-8")
    assert folder.create(custom, tmp_path / "data") == [], "the agent's files are never written over"
    assert custom.path("adapter.py").read_text() == "# the agent's own\n"
    assert not folder.refresh(custom, tmp_path / "data"), "nothing to refresh for the same version"
    custom.path("AGENTS.md").write_text("old", encoding="utf-8")
    assert folder.refresh(custom, tmp_path / "data") and custom.path("AGENTS.md").read_text() == agents


def test_agents_md_fits_every_coding_agent():
    """Codex reads 32 KiB of AGENTS.md in all; the game's own stays under 16 KiB, and so does this one."""
    assert len((folder.TEMPLATES / "AGENTS.md").read_bytes()) < 16 * 1024


def test_the_check_command_works_for_a_coding_agent(tmp_path, capsys):
    data = tmp_path / "data"
    assert cli(["--data-dir", str(data), "new"]) == 0
    assert cli(["--data-dir", str(data), "check"]) == 1, "no jobs yet"
    assert "lists no jobs yet" in capsys.readouterr().out
    write_folder(data / "custom-ai")
    assert cli(["--data-dir", str(data), "check", "--job", "text"]) == 0
    out = capsys.readouterr().out
    assert "text: ok" in out and "pictures: ok" not in out
    assert cli(["--data-dir", str(data), "check", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] and set(report["jobs"]) == {"text", "pictures"}
    assert cli(["--data-dir", str(data), "requests", "--task", "vote"]) == 0
    assert json.loads(capsys.readouterr().out)["task"] == "vote"


# ------------------------------------------------------------------ the game
def test_custom_ai_does_every_job_it_can_once_switched_on(data_dir, run):
    async def scenario():
        ctx = await make_context(data_dir)
        providers = ctx.providers
        write_folder(ctx.paths.data / "custom-ai")
        assert not providers.custom_on() and providers.status()["custom"]["state"] == "written"
        ctx.settings.update({"ai_source": "custom"})
        assert providers.text().id == "custom_text" and providers.image().id == "custom_pictures"
        assert not providers.text_ready() and "hasn't been checked yet" in providers.missing_for_play()
        assert not (providers.voice_ready() or providers.music_ready() or providers.video_ready())
        assert "winner videos" in providers.missing_for_videos()
        await __import__("asyncio").to_thread(checks.run, providers.custom)
        assert providers.text_ready() and providers.image_ready() and providers.missing_for_play() == ""
        status = providers.status()
        assert status["source"] == "custom" and status["text"]["id"] == "custom" and status["image"]["maxPeople"] == 2
        assert "folder" not in status["custom"] and "reports" not in status["custom"], "no paths for every screen"
        # A problem a request found (the server stopped answering) stands until a request works again.
        error = ProviderError("Your custom AI can't reach 127.0.0.1:1234. Is it running?", problem=UNREACHABLE)
        assert providers.note("custom_pictures", error)
        assert providers.status()["custom"]["attention"]
        assert providers.note("custom_pictures")
        assert not providers.status()["custom"]["attention"]
        await ctx.rooms.shutdown()

    run(scenario())


# ------------------------------------------------------- voices, music and videos
def test_voices_music_and_videos_reach_the_adapter_as_the_contract_says(tmp_path):
    from pictureplayoff.providers.base import MusicIdea, MusicSection, VideoPerson, VideoRequest, VoiceNotFound

    custom = make_custom(tmp_path, FULL, EVERY_JOB)
    seen = custom.loaded().module.SEEN
    voice = custom.voices
    assert voice.audio_tags and voice.can_clone()
    voice_id = voice.create_voice("A deep, slow voice with a Scottish accent", "PicturePlayoff Mira")
    design = seen[-1]
    assert voice_id == "custom-1" and design.description.startswith("A deep") and design.language == "English"
    assert "Mira here" in design.sample_text and design.name == "PicturePlayoff Mira"
    line = voice.speak(voice_id, "[laughs] Привет всем!")
    assert line[:4] == b"RIFF" and seen[-1].language == "Russian", "a line's language is its alphabet's"
    assert voice.clone_voice(b"ID3recording", "recording.mp3", "PicturePlayoff Mira") == "custom-2"
    assert seen[-1].audio == b"ID3recording" and seen[-1].filename == "recording.mp3"
    assert voice.delete_voice("custom-1")
    with pytest.raises(VoiceNotFound):
        voice.speak("custom-1", "Hello")  # it's gone: the game makes a new one

    plan = MusicIdea(title="Harbor Waltz", tone="everyday", styles=["waltz", "accordion"], avoid=["drums"],
                     sections=[MusicSection("Theme", 8, ["accordion melody"], "ooh")])
    assert custom.music.seconds() == 12
    assert custom.music.compose(plan, 12)[:4] == b"RIFF"
    asked = seen[-1]
    assert (asked.seconds, asked.title, asked.styles, asked.avoid) == (12, "Harbor Waltz", ("waltz", "accordion"), ("drums",))
    assert asked.prompt == "waltz, accordion", "a plan without a sentence gets its styles"
    assert asked.parts[0].name == "Theme" and asked.parts[0].voices == "ooh"

    picture = ImageInput(png(), "image/png", "picture.png", alt="A fox on a bench")
    people = [VideoPerson("Sam", "a cheerful person", [ImageInput(png(), "image/png", "sam.png", alt="Sam")])]
    assert custom.videos.seconds() == 6 and custom.videos.max_references() == 2
    assert custom.videos.generate_video(VideoRequest("Image 1 comes to life", picture, "reference", people)) == MP4
    film = seen[-1]
    assert film.picture.label == "image 1" and film.people[0].photos[0].label == "image 2"
    assert (film.frame, film.seconds, film.picture.alt) == ("reference", 6, "A fox on a bench")


def test_audio_and_videos_are_checked_before_the_game_keeps_them(tmp_path):
    from pictureplayoff.custom_ai.providers import checked_audio, checked_video, video_codec

    custom = make_custom(tmp_path)
    assert checked_audio(custom, b"ID3\x04rest", "speak") == b"ID3\x04rest"
    with pytest.raises(ProviderError, match="OGG audio, which iPhones and iPads can't play"):
        checked_audio(custom, b"OggS\x00\x02", "speak")
    with pytest.raises(ProviderError, match="aren't audio. They start with: {.error"):
        checked_audio(custom, b'{"error": "model not loaded"}', "compose")
    with pytest.raises(ProviderError, match="WebM"):
        checked_video(custom, b"\x1a\x45\xdf\xa3" + bytes(40))
    with pytest.raises(ProviderError, match="aren't an MP4"):
        checked_video(custom, b"not a video at all")
    assert video_codec(MP4) == "h264" and video_codec(b"....ftypisom....hvc1") == "h265"
    two_lines = FULL.replace('MADE.append(f"custom-{len(MADE) + 1}")\n    return MADE[-1]', 'return "two\\nlines"', 1)
    custom = make_custom(tmp_path / "two", two_lines, EVERY_JOB)
    with pytest.raises(ProviderError, match="one short line"):
        custom.voices.create_voice("A voice", "PicturePlayoff Mira")


def test_the_checks_try_voices_music_and_videos(tmp_path):
    custom = make_custom(tmp_path, FULL, EVERY_JOB)
    results = checks.run(custom)
    assert all(check.ok for check in results.values()), {job: check.message for job, check in results.items()}
    assert set(results) == {"text", "pictures", "voices", "music", "videos"}
    assert "Acts out tags like [laughs] and copies voices" in results["voices"].detail
    assert "12 s of music" in results["music"].detail and "6-second video" in results["videos"].detail
    made = {path.name for path in custom.path(".status").iterdir()}
    assert {"check-voice.wav", "check-voice-copy.wav", "check-music.wav", "check-video.mp4"} <= made
    assert custom.loaded().module.DELETED == ["custom-1", "custom-2"], "the check's voices don't stay in an account"
    rows = {row["job"]: row for row in custom.view()["rows"]}
    assert rows["voices"]["status"] == "ok" and rows["voices"]["audioTags"] and rows["voices"]["clones"]
    assert not rows["videos"]["required"] and rows["videos"]["seconds"] == 6
    assert custom.missing_for("videos") == "" and custom.cant("music") == ""


def test_optional_jobs_say_why_a_game_cant_have_them(tmp_path):
    custom = make_custom(tmp_path, FULL, {**JOBS, "voices": {}})
    checks.run(custom, ["text", "pictures"])
    assert custom.can_play(), "text and pictures are all a game needs"
    assert "voices haven't passed a check" in custom.missing_for("voices")
    assert custom.missing_for("music") == "Your custom AI doesn't make music. Switch music off to start."
    assert custom.cant("videos") == "Your custom AI doesn't make videos."
    rows = {row["job"]: row for row in custom.view()["rows"]}
    assert rows["music"]["status"] == "missing" and not rows["music"]["required"]
    assert custom.view()["canPlay"], "an optional job that's missing never stops a game"


def test_a_rehearsal_plays_a_game_on_the_custom_ai(tmp_path):
    import asyncio

    from pictureplayoff.custom_ai.rehearse import rehearse, report

    custom = make_custom(tmp_path, FULL, EVERY_JOB)
    assert all(check.ok for check in checks.run(custom).values())
    lines: list[str] = []
    found = asyncio.run(rehearse(custom.path(), {}, rounds=1, voices=True, music=True, videos=True, minutes=2,
                                 say=lines.append))
    assert not found.problem, (found.problem, lines)
    assert len(found.rounds) == 1 and any("3 AI players" in line for line in lines)
    done = {(call.job, call.what) for call in found.calls}
    assert {("text", "scene"), ("text", "vote"), ("pictures", "paint"), ("music", "compose"), ("videos", "film")} <= done
    assert ("voices", "design_voice") in done and ("voices", "speak") in done, sorted(done)
    assert not any(call.error for call in found.calls)
    assert any(line.startswith("Rounds, from their start") for line in report(found))
    assert not (tmp_path / "custom-ai" / "pictureplayoff.db").exists(), "it plays in a folder of its own"


def test_rehearse_and_the_function_requests_work_from_the_command_line(tmp_path, capsys):
    data = tmp_path / "data"
    write_folder(data / "custom-ai", FULL, EVERY_JOB)
    assert cli(["--data-dir", str(data), "rehearse"]) == 1, "not checked yet"
    assert "hasn't been checked yet" in capsys.readouterr().out
    assert cli(["--data-dir", str(data), "check", "--json"]) == 0
    capsys.readouterr()
    assert cli(["--data-dir", str(data), "rehearse", "--skip", "videos", "--json"]) == 0
    found = json.loads(capsys.readouterr().out)
    assert found["ok"] and not any(row["job"] == "videos" for row in found["requests"])
    assert cli(["--data-dir", str(data), "requests", "--task", "compose"]) == 0
    assert json.loads(capsys.readouterr().out)["request"]["seconds"] == 30
