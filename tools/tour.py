"""Make the tour's sample round (``pictureplayoff/static/tour``): the round a newcomer plays through on ``/tour``
(screens/tour.js) before any AI is connected. It's made the way a game makes a round, with the game's own prompts, on
the AI your Settings use (Google writes and paints by default):

- in each screen language, three AI characters that come with the game (``content/characters``) play: each writes its
  picture for the round's topic (``agents.write_scene``), framed its own way and seen through its own world as a game
  deals them (``game.room.deal_frames`` and ``draw_lens``), and it's painted in that character's own style, as in a
  game with the AI players' art style on **AI preferred**;
- the three descriptions a newcomer picks from are painted Photorealistic, the style a person's picture starts in;
- then each AI character votes on the ballot it would get with each of those, and says why (``agents.judge``: the
  game's own judge, which never learns who made which picture). Judges don't always vote the same way, so each ballot
  is judged up to three times and the take where the newcomer's picture does best is kept.

    .venv/bin/python tools/tour.py               # the pictures and votes still missing
    .venv/bin/python tools/tour.py --revote      # every vote again (a judge costs about a cent a picture it looks at)
    .venv/bin/python tools/tour.py --repaint     # every picture again too, and so every vote
    .venv/bin/python tools/tour.py --only ru     # one language

To paint one character's picture again, delete it (``ru/kot-begemot.jpg``) and run for its language: its round's
ballots are judged again too.

It writes ``<language>.json`` (the round, its players, their pictures' words and every vote), the newcomer's pictures
in ``pictures/`` and each language's AI pictures in ``<language>/``, with a small copy of each character's portrait.
It works in a temporary data folder with the AI keys and settings of your own (``--data-dir``, else where
PicturePlayoff keeps its data), so your library isn't touched. Look at the pictures and read the votes before you
commit them. A screen language without a file of its own gets English's tour.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import random
import secrets
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from PIL import Image  # noqa: E402
from starter_characters import scratch_context  # noqa: E402

from pictureplayoff import config  # noqa: E402
from pictureplayoff.ai import agents, chatter  # noqa: E402
from pictureplayoff.alphabets import language_of_name  # noqa: E402
from pictureplayoff.content import prompts  # noqa: E402
from pictureplayoff.game.models import ART_AI_PREFERRED, ART_DEFAULT, ArtChoice  # noqa: E402
from pictureplayoff.game.pictures import paint, picture_request  # noqa: E402
from pictureplayoff.game.room import deal_frames, draw_lens  # noqa: E402
from pictureplayoff.providers.base import ImageInput, ProviderError  # noqa: E402

TOUR_DIR = config.STATIC_DIR / "tour"
CHARACTERS_DIR = config.CONTENT_DIR / "characters"  # scratch_context points the game away from them
PICTURE_MAX = 1200  # wide enough for the winner's picture on a laptop, small enough to load at once
PORTRAIT_MAX = 256
FEEDBACK_WORDS = 22  # the middle of a game's vote caps (chatter.CAPS["vote"]): a quick line in the chat
TAKES = 3  # how many times each ballot may be judged
GOOD_TAKE = 2  # votes for the newcomer's picture that end the takes (Dracula and Баба-Яга keep to their favorites)
YOU = "you"
COLORS = ("#2FE0B8", "#FF5A5F", "#B57BFF", "#FF8A3D")  # the newcomer, then the AI players (models.PLAYER_COLORS)

# The descriptions a newcomer picks from, three in each round (its "options"). Each is painted once, from its English
# words, and shown in the screen's language. They were picked from a dozen tried on the AI characters below, as the
# ones two of the three judges vote for (Dracula keeps to Dali's painting, and Баба-Яга mostly to Шишкин's): a
# real animal, in no costume, up to mischief with the food somewhere fancy, painted as a photo. The polar bear and the
# giraffe win in both languages; the ostrich only with the English characters, and the bears only with the Russian
# ones (Шишкин can't resist a bear, nor Salvador Dali a hat). So a newcomer usually wins. The judges matter as much:
# a round needs one who likes everyday photos. In English that was Miss Ida Mae, and since 2026-12-08 it's Susan, who
# votes for all three. With the Cheshire Cat in her seat, the newcomer got 1 vote in 27, as all three judges went for
# the fantastic AI pictures.
#
# The French, German, Spanish and Chinese rounds (2026-12-10) reuse these pictures. The judges who vote for the
# newcomer there are Marie-Antoinette and Marcel, Mephisto and Schaffnerin Sabine, Velázquez and Tía Mercedes, and
# 刘姥姥 and 朵朵. German took a cast test. With Dürer, the newcomer got 1 vote in 27: he prized Mephisto's hatching,
# and Mephisto and Sabine went for his stag crashing a banquet. Six casts were then judged on the same pictures:
# a cast member's own animal crasher took the votes (Sisi's stag on the table, Münchhausen's polar bear at dinner),
# and Mephisto, Sabine and Gustav, whose slug eats a garden tomato, gave the newcomer 7 votes in 12.
OPTIONS: dict[str, dict[str, str]] = {
    "polar-bear": {
        "en": "A polar bear wanders into a grand hotel's dessert buffet and licks the ice swan sculpture",
        "ru": "Белый медведь забредает на десертный фуршет в роскошном отеле и лижет ледяного лебедя",
        "fr": "Un ours polaire s’invite au buffet de desserts d’un palace et lèche le cygne de glace",
        "de": "Ein Eisbär verirrt sich ans Dessertbuffet eines Grandhotels und leckt am Eisschwan",
        "es": "Un oso polar se cuela en el buffet de postres de un gran hotel y lame el cisne de hielo",
        "zh": "一头北极熊溜进豪华酒店的甜品自助餐台，舔起了冰雕天鹅",
    },
    "giraffe": {
        "en": "A giraffe leans through the window of a fancy restaurant and nibbles the flowers off the birthday cake",
        "ru": "Жираф просовывает голову в окно шикарного ресторана и объедает цветы с праздничного торта",
        "fr": "Une girafe passe la tête par la fenêtre d’un grand restaurant et grignote les fleurs du gâteau d’anniversaire",
        "de": "Eine Giraffe steckt den Kopf durchs Fenster eines feinen Restaurants und knabbert die Blumen von der "
              "Geburtstagstorte",
        "es": "Una jirafa asoma la cabeza por la ventana de un restaurante elegante y se come las flores del pastel de "
              "cumpleaños",
        "zh": "一只长颈鹿从高级餐厅的窗口探进头来，啃掉了生日蛋糕上的花",
    },
    "ostrich": {
        "en": "An ostrich in a feathered hat sneaks into a fancy Paris tea room and gulps down the macarons",
        "fr": "Une autruche coiffée d’un chapeau à plumes se faufile dans un salon de thé chic à Paris et engloutit les "
              "macarons",
        "de": "Ein Strauß mit Federhut schleicht sich in einen schicken Pariser Teesalon und verschlingt die Macarons",
        "es": "Un avestruz con sombrero de plumas se cuela en un elegante salón de té de París y se traga los macarons",
        "zh": "一只戴着羽毛帽的鸵鸟溜进巴黎一家高雅的茶室，把马卡龙一口吞了下去",
    },
    "tea-bears": {
        "en": "A mother bear and her cubs walk into a fancy hotel lobby and help themselves to the afternoon tea",
        "ru": "Медведица с медвежатами заходит в холл шикарного отеля и угощается послеобеденным чаем",
        "fr": "Une maman ourse et ses oursons entrent dans le hall d’un palace et se servent au thé de l’après-midi",
        "de": "Eine Bärenmutter und ihre Jungen spazieren in die Lobby eines feinen Hotels und bedienen sich am "
              "Nachmittagstee",
        "es": "Una osa y sus oseznos entran al vestíbulo de un hotel elegante y se sirven el té de la tarde",
        "zh": "熊妈妈带着小熊们走进豪华酒店大堂，自顾自地享用起下午茶",
    },
}

# Each language's round: its topic, the game's AI language there (what a host on that screen starts with:
# aiLanguageFor), the three characters who play, who picked the topic, the ballot's order (YOU: the newcomer's) and
# the descriptions to pick from.
ROUNDS: dict[str, dict[str, Any]] = {
    "en": {
        "topic": "The uninvited guest",
        "language": "",
        "cast": ("dracula", "susan", "salvador-dali"),
        "chooser": "dracula",
        "ballot": ("salvador-dali", YOU, "dracula", "susan"),
        "options": ("polar-bear", "giraffe", "ostrich"),
    },
    "ru": {
        "topic": "Незваный гость",
        "language": "Russian",
        "cast": ("kot-begemot", "baba-yaga", "ivan-shishkin"),
        "chooser": "kot-begemot",
        "ballot": ("ivan-shishkin", YOU, "kot-begemot", "baba-yaga"),
        "options": ("polar-bear", "giraffe", "tea-bears"),
    },
    "fr": {
        "topic": "L’invité surprise",
        "language": "French",
        "cast": ("arsene-lupin", "marie-antoinette", "marcel"),
        "chooser": "arsene-lupin",
        "ballot": ("marcel", YOU, "arsene-lupin", "marie-antoinette"),
        "options": ("polar-bear", "giraffe", "ostrich"),
    },
    "de": {
        "topic": "Der ungebetene Gast",
        "language": "German",
        "cast": ("mephisto", "schaffnerin-sabine", "gartenzwerg-gustav"),
        "chooser": "mephisto",
        "ballot": ("schaffnerin-sabine", YOU, "mephisto", "gartenzwerg-gustav"),
        "options": ("polar-bear", "giraffe", "ostrich"),
    },
    "es": {
        "topic": "El invitado sorpresa",
        "language": "Spanish",
        "cast": ("la-catrina", "diego-velazquez", "tia-mercedes"),
        "chooser": "la-catrina",
        "ballot": ("diego-velazquez", YOU, "la-catrina", "tia-mercedes"),
        "options": ("polar-bear", "giraffe", "tea-bears"),
    },
    "zh": {
        "topic": "不速之客",
        "language": "Chinese",
        "cast": ("zhu-bajie", "liu-laolao", "duoduo"),
        "chooser": "zhu-bajie",
        "ballot": ("liu-laolao", YOU, "zhu-bajie", "duoduo"),
        "options": ("polar-bear", "giraffe", "tea-bears"),
    },
}


# Everyday words, to tell whether an AI's picture came back in the round's language. The game's picture prompt asked for
# it only in a rule up above, and the AI wrote the picture in English now and then: two of the three Russian ones
# (2026-12-04) and two of the three Spanish ones on the first try (2026-12-10). It now names the language where it asks
# for the answer too, which fixed it in the tests; the tour shows them under the pictures, so it still checks. The two
# Russian ones were painted again on 2026-12-10, and Бегемот's took three pictures: his raven on a roast pig and his
# bear in a tailcoat each won Шишкин's vote from the newcomer's giraffe. Of six drafts he wrote then, all in Russian, one
# with no real animal in it was painted: the swamp imp in the soup tureen.
ENGLISH_WORDS = frozenset("the and of with on its his her is while into from".split())
ROUND_WORDS = {
    "French": frozenset("le la les des une un et du dans avec sur au aux est".split()),
    "German": frozenset("der die das und ein eine mit im auf den dem ist sich".split()),
    "Spanish": frozenset("el la los las un una y con del en sobre se su".split()),
}
SCENE_TRIES = 5


def in_language(text: str, language: str) -> bool:
    """Whether ``text`` looks written in ``language`` (a round's AI language; empty: each character's own)."""
    if language == "Russian":
        return any("а" <= char.lower() <= "я" for char in text)
    if language == "Chinese":
        return any("\u4e00" <= char <= "\u9fff" for char in text)
    if language not in ROUND_WORDS:
        return True
    words = [word.strip(".,;:!?«»“”\"'()").lower() for word in text.split()]
    return sum(word in ROUND_WORDS[language] for word in words) > sum(word in ENGLISH_WORDS for word in words)


async def write_scene(text, who: agents.Persona, topic: str, frame: str, lens: str) -> dict[str, Any]:  # noqa: ANN001
    """A character's picture for the round, as a game asks for it, asked again (twice at most) when it comes back in
    another language than the round's."""
    for attempt in range(1, SCENE_TRIES + 1):
        scene = await asked(agents.write_scene, text, who, topic, [], (), frame, lens)
        if in_language(scene["prompt"], who.language) or attempt == SCENE_TRIES:
            return scene
        print(f"  {who.name} wrote in another language than {who.language}: asking again", flush=True)
    raise AssertionError("unreachable")


class NoPeople:
    """Nobody from People is in the tour's pictures."""

    def references(self, names):  # noqa: ANN001, ANN201 - game.pictures.PeopleSource
        return []


def save_jpeg(data: bytes, path: Path, limit: int, square: bool = False) -> None:
    with Image.open(io.BytesIO(data)) as source:
        image = source.convert("RGB")
        if square:
            side = min(image.size)
            left, top = (image.width - side) // 2, (image.height - side) // 2
            image = image.crop((left, top, left + side, top + side))
        image.thumbnail((limit, limit), Image.Resampling.LANCZOS)
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path, "JPEG", quality=84, optimize=True, progressive=True)


def load_cast(language: str, keys: tuple[str, ...]) -> list[dict[str, Any]]:
    entries = json.loads((CHARACTERS_DIR / f"{language}.json").read_text(encoding="utf-8"))
    found = {entry["key"]: entry for entry in entries}
    missing = [key for key in keys if key not in found]
    if missing:
        sys.exit(f"Not in {language}.json: {', '.join(missing)}")
    return [found[key] for key in keys]


def persona(entry: dict[str, Any], language: str) -> agents.Persona:
    """``language``: the round's AI language; empty, each character speaks its own (its name's alphabet's), as in a game."""
    return agents.Persona(
        name=entry["name"],
        seed=agents.seed_description(entry["name"], entry.get("description", "")),
        background=entry.get("background", ""),
        art_style=entry.get("artStyle", ""),
        language=language or language_of_name(entry["name"]),
    )


async def asked(fn, *args, **kwargs):  # noqa: ANN001, ANN201
    """A text request, asked again (twice at most) when the connection fails: a long run shouldn't stop at one."""
    for attempt in range(1, 4):
        try:
            return await asyncio.to_thread(fn, *args, **kwargs)
        except ProviderError as exc:
            if attempt == 3:
                raise
            print(f"  asking again after: {exc}", flush=True)
            await asyncio.sleep(3 * attempt)
    raise AssertionError("unreachable")


async def paint_to(ctx, path: Path, prompt: str, art: ArtChoice, instruction: str, who: str) -> None:
    provider = ctx.providers.image()
    request = picture_request(ctx.art_styles, NoPeople(), prompt, [], art, provider.max_references, instruction)
    data = await paint(provider, request, user_tag="pictureplayoff-tour", who=who)
    save_jpeg(data, path, PICTURE_MAX)
    print(f"  painted {path.relative_to(TOUR_DIR) if path.is_relative_to(TOUR_DIR) else path}", flush=True)


async def judge_ballot(text, plan: dict[str, Any], cast: list[dict[str, Any]], images: dict[str, ImageInput]):  # noqa: ANN001, ANN201
    """Each AI character's vote on one ballot, as the game's judge gives it: the pictures under random ids (never who
    made them), its own left out."""
    ballot_ids = {owner: secrets.token_hex(4) for owner in plan["ballot"]}
    owners = {submission_id: owner for owner, submission_id in ballot_ids.items()}
    said: dict[str, dict[str, str]] = {}
    for entry in cast:
        entries = [(ballot_ids[owner], images[owner]) for owner in plan["ballot"] if owner != entry["key"]]
        brief = chatter.Brief(words=FEEDBACK_WORDS, shape=chatter.vote_shape())
        result = await asked(agents.judge, text, persona(entry, plan["language"]), plan["topic"], entries, [], "",
                             feedback=brief)
        said[entry["key"]] = {"for": owners[result["submission_id"]], "text": result["feedback"]}
    return said


def votes_for_you(said: dict[str, dict[str, str]]) -> int:
    return sum(1 for vote in said.values() if vote["for"] == YOU)


async def make_round(ctx, language: str, repaint: bool, revote: bool) -> None:
    plan = ROUNDS[language]
    file = TOUR_DIR / f"{language}.json"
    before = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
    cast = load_cast(language, plan["cast"])
    text = ctx.providers.text()
    print(f"{language}: {plan['topic']}", flush=True)

    players = [{"id": YOU, "color": COLORS[0]}]
    pictures: dict[str, dict[str, str]] = {}
    painted: set[str] = set()  # what's painted anew in this run: its ballots are judged again
    # Close, middle and wide shared out among the three, as a game deals them: left alone, two of them painted the
    # same giant anglerfish over the banquet table for "The uninvited guest" (2026-12-08).
    frames = deal_frames(random.sample(prompts.SCENE_FRAMES, len(prompts.SCENE_FRAMES)), 1, len(cast))
    for entry, color, frame in zip(cast, COLORS[1:], frames, strict=True):
        key = entry["key"]
        face = TOUR_DIR / language / f"{key}-face.jpg"
        save_jpeg((CHARACTERS_DIR / language / f"{key}.jpg").read_bytes(), face, PORTRAIT_MAX, square=True)
        players.append({"id": key, "name": entry["name"], "summary": entry.get("summary", ""), "color": color,
                        "portrait": f"{language}/{key}-face.jpg"})
        path = TOUR_DIR / language / f"{key}.jpg"
        kept = (before.get("pictures") or {}).get(key)
        if kept and path.is_file() and not repaint:
            pictures[key] = kept
            continue
        who = persona(entry, plan["language"])
        lens = draw_lens()
        scene = await write_scene(text, who, plan["topic"], frame, lens)
        print(f"  {entry['name']} ({frame.split(':')[0]}, {lens}): {scene['prompt']}", flush=True)
        instruction = prompts.ai_preferred_art_style_instruction(who.art_style) if who.art_style else ""
        await paint_to(ctx, path, scene["prompt"], ArtChoice(mode=ART_AI_PREFERRED), instruction, entry["name"])
        painted.add(key)
        pictures[key] = {"picture": f"{language}/{key}.jpg", "prompt": scene["prompt"], "why": scene["why"]}

    options = []
    for option_id in plan["options"]:
        words = OPTIONS[option_id]
        path = TOUR_DIR / "pictures" / f"{option_id}.jpg"
        if repaint or not path.is_file():
            await paint_to(ctx, path, words["en"], ArtChoice(mode=ART_DEFAULT), prompts.DEFAULT_ART_STYLE_SYSTEM_INSTRUCTION,
                           option_id)
            painted.add(option_id)
        options.append({"id": option_id, "prompt": words.get(language) or words["en"], "picture": f"pictures/{option_id}.jpg"})

    # Every AI character votes on each ballot a newcomer can make, as the game's judge does. A judge doesn't always vote
    # the same way, so each ballot is judged up to TAKES times, and the take where the newcomer's picture did best is
    # kept (the first with GOOD_TAKE votes for it): a newcomer should get a fair shot at winning.
    votes: dict[str, dict[str, dict[str, str]]] = {}
    for option in options:
        kept = (before.get("votes") or {}).get(option["id"])
        stale = revote or bool(painted - set(OPTIONS)) or option["id"] in painted  # a picture on its ballot is new
        if kept and not stale and votes_for_you(kept) >= GOOD_TAKE:
            votes[option["id"]] = kept  # a good take already: judging costs about a cent a picture looked at
            print(f"  {option['id']}: kept ({votes_for_you(kept)} for the newcomer)", flush=True)
            continue
        images = {owner: ImageInput.from_path(TOUR_DIR / (option["picture"] if owner == YOU else pictures[owner]["picture"]))
                  for owner in plan["ballot"]}
        best: tuple[int, dict[str, dict[str, str]]] | None = None
        for take in range(1, TAKES + 1):
            said = await judge_ballot(text, plan, cast, images)
            score = votes_for_you(said)
            print(f"  {option['id']}, take {take}: {score} for the newcomer", flush=True)
            if best is None or score > best[0]:
                best = (score, said)
            if score >= GOOD_TAKE:
                break
        votes[option["id"]] = best[1]
        for voter, vote in best[1].items():
            print(f"    {voter} → {vote['for']}: {vote['text']}", flush=True)

    tour = {
        "topic": plan["topic"],
        "chooser": plan["chooser"],
        "players": players,
        "pictures": pictures,
        "options": options,
        "ballot": list(plan["ballot"]),
        "votes": votes,
    }
    file.write_text(json.dumps(tour, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {file.relative_to(ROOT)}", flush=True)


async def make(languages: list[str], repaint: bool, revote: bool, settings_db: Path) -> None:
    with tempfile.TemporaryDirectory() as folder:
        ctx = scratch_context(settings_db, Path(folder))
        ctx.hub.bind_loop(asyncio.get_running_loop())
        print(f"Writing with {ctx.providers.text().id}, painting with {ctx.providers.image().id}…", flush=True)
        try:
            for language in languages:
                await make_round(ctx, language, repaint, revote)
        finally:
            ctx.db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--only", choices=sorted(ROUNDS), help="one language's round")
    parser.add_argument("--repaint", action="store_true", help="paint every picture again, not only the missing ones")
    parser.add_argument("--revote", action="store_true", help="judge every ballot again, not only the ones without a good take")
    parser.add_argument("--data-dir", type=Path, default=config.default_data_dir(),
                        help="the data folder whose AI keys and settings to use")
    args = parser.parse_args()
    asyncio.run(make([args.only] if args.only else list(ROUNDS), args.repaint, args.revote, args.data_dir / "pictureplayoff.db"))


if __name__ == "__main__":
    main()
