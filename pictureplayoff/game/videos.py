"""A round's winner video: AI plans it, and the video model makes it from the plan.

The original game sent the winning picture as the video's first frame with its description, and the clips mostly
stayed where the picture was: the people moved a little, then laughed. Now AI looks at the picture first, with the
photos of the people in it (``agents.write_video``, ``prompts.video_prompt``): it finds what the picture's maker
wanted everyone to see and writes the video prompt, beat by beat, as a short story that tells the picture's moment
anew in its world and look, in shots of its own. ``prompts.winner_video_prompt`` puts that between a fixed list of
the images and fixed rules, so every request says the same things about them.

Image 1 of every request is the winning picture. The photos of the people in it follow, one each (People's front
photo, an AI player's portrait), when the video model keeps that many people apart (``VideoProvider.max_references``
and ``max_people``: ``fit_people``; Gemini Omni: 2). They keep the people looking like themselves all through the clip,
while the picture keeps its art style. A picture with more people than that sends none of their photos: sending some
made the rest strangers, and sending all of them mixed faces up, while the picture, painted from their photos, already
shows everyone as themselves. The video model is told to keep anyone in it as the picture shows them. The picture is a
reference, never a frame of the clip (``PLAN_FRAMES``).

When AI's plan fails, the video is made the original way (``fallback``). A video that fails is asked for again
(``ask_again``). One the safety filter refused is planned anew, asked to be safe for work and told that nobody in it is
the famous person they may look like (``prompts.SAFE_VIDEO``, at the end of AI's request and of the video model's
prompt), as a refused picture is. The people's photos stay with it unless the filter said they were the problem; only
when it's refused again does one last try go without them.

Nothing the video model gets names anyone: Gemini Omni refuses a request with a name that looks like a real person's
("we can't create videos with real people's names or likenesses"), and a character called "Vladimir Harkonen" was
enough. AI's plan calls people by their images and look, and ``unnamed`` takes out any name it leaves in.

A picture made in the Lounge gets its movie the same way when someone asks for one (``LoungeService.add_movie``):
``plan(..., lounge=True)`` only changes how AI's request opens, since there is no round, topic or vote.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, replace

from ..ai import agents
from ..content import prompts
from ..providers import (
    BLOCKED_OUTPUT,
    FRAME_REFERENCE,
    FRAME_START,
    REAL_PEOPLE,
    ContentBlocked,
    ImageInput,
    ProviderNotConfigured,
    TextProvider,
    VideoIdea,
    VideoPerson,
    VideoProvider,
    VideoRequest,
)
from ..util import dumps

log = logging.getLogger(__name__)

# Where AI's plan may put the winning picture in its clip: only a reference, never a frame of it. Allowed to open on
# the picture or build up to it and land on it, AI's plans mostly did one or the other (12 saved videos, 2026-12-06:
# end 7, start 3, reference 2). Limited to a reference, worded as before, Gemini Omni still opened on the picture in 3
# videos of 3; worded firmly (prompts.VIDEO_FRAME_RULES), it opened on a shot of its own all 3 times, 2 of them ended
# on a new shot too, and the maintainer liked those videos best.
PLAN_FRAMES = (FRAME_REFERENCE,)


@dataclass(frozen=True)
class Ask:
    """How one request for a video is made: as planned, or another way once one failed (``ask_again``)."""

    safer: bool = False  # the safety filter refused the last one: it ends with prompts.SAFE_VIDEO
    photos: bool = True  # the people's photos come along, when the video model keeps that many apart
    again: bool = False  # one failed for another reason already (the video model sometimes fails at random)


def ask_again(ask: Ask, error: Exception, sent: VideoRequest | None) -> Ask | None:
    """How to ask for a video once more after ``error`` (``sent``: the request it answered, if any), or None to give up.

    Refused by the safety filter: once more asked to be safe for work. The people's photos still go with it, since the
    filter may mind what happens in the video rather than who is in it, unless it said real people were the problem.
    Refused again with their photos, once more without them: the picture alone shows everyone. A video that was made and
    then thrown away was taken with the photos, so they stay. Any other failure gets one more try as it was, but for a
    missing key, which fails the same way every time."""
    if isinstance(error, ProviderNotConfigured):
        return None
    if not isinstance(error, ContentBlocked):
        return None if ask.again else replace(ask, again=True)
    maybe_photos = bool(sent and sent.people) and error.stage != BLOCKED_OUTPUT  # they went along, and no video was made
    if not ask.safer:
        return replace(ask, safer=True, photos=ask.photos and not (maybe_photos and REAL_PEOPLE in error.categories))
    return replace(ask, photos=False) if maybe_photos else None


def record(idea: VideoIdea | None, request: VideoRequest | None, refusals: list[str]) -> str | None:
    """What's kept with a finished video, as JSON: AI's plan, whose photos came along, the whole prompt the video model
    got, and why its safety filter refused the tries before, if it did. None: it was made the original way."""
    if idea is None or request is None:
        return None
    kept = {**idea.as_dict(), "people": [person.name for person in request.people], "sent": request.prompt}
    return dumps({**kept, "refused": refusals} if refusals else kept)


def fit_people(people: list[VideoPerson], photos: int, most: int) -> list[VideoPerson]:
    """The people whose photo comes along (one each: People's front photo, or an AI player's portrait): all of them
    when there are no more than the ``photos`` one video may attach besides the winning picture and the ``most`` people
    its model keeps apart, else none, and the picture alone shows them (``VideoProvider.photos_for``)."""
    people = [person for person in people if person.photos]
    if len(people) > max(0, min(photos, most)):
        return []
    return [replace(person, photos=person.photos[:1]) for person in people]


def plan(
    text: TextProvider,
    video: VideoProvider,
    *,
    topic: str,
    scene: str,
    style: str,
    people: list[VideoPerson],
    picture: ImageInput,
    ask: Ask = Ask(),
    lounge: bool = False,
) -> tuple[VideoIdea, VideoRequest]:
    """AI's plan of the video, and what the video model gets from it. AI sees exactly the images the video model gets,
    in the same order, so the numbers its prompt names are the ones the video model sees. It always hears who is in the
    picture (``people``), photos or not, so it can tell them apart and their names stay out of the prompt. ``ask``: how
    to ask for it, once a try failed: safer (AI's plan and the video model's prompt both end with
    ``prompts.SAFE_VIDEO``), or without the people's photos. ``lounge``: the movie of a picture made in the Lounge
    (lounge.py), planned the same way, without a round or topic."""
    fitted = fit_people(people, video.max_references(), video.max_people()) if ask.photos else []
    photos = [photo for person in fitted for photo in person.photos]
    log.info("%s", photos_note(people, fitted, video, ask))
    legend = images_legend(people, fitted)
    idea = agents.write_video(
        text,
        topic=topic,
        scene=scene,
        style=style,
        people=legend,
        images=[picture, *photos],
        seconds=video.seconds(),
        frames=PLAN_FRAMES,
        safer=ask.safer,
        lounge=lounge,
    )
    idea = replace(idea, prompt=unnamed(idea.prompt, legend))
    prompt = prompts.winner_video_prompt(idea.prompt, idea.frame, [entry for entry in legend if entry.numbers], style)
    if ask.safer:
        prompt = prompts.safe_for_work(prompt, prompts.SAFE_VIDEO)
    return idea, VideoRequest(prompt, picture, idea.frame, fitted)


def photos_note(people: list[VideoPerson], fitted: list[VideoPerson], video: VideoProvider, ask: Ask) -> str:
    """What the log says about the people's photos of a video: how many come along, or why none do."""
    if not people:
        return "Nobody was picked for this picture: the video model gets the picture alone"
    shown = "1 person" if len(people) == 1 else f"{len(people)} people"
    if fitted:
        return f"The picture shows {shown}: the video model gets it and {len(fitted)} of their photos"
    if not ask.photos:
        return f"The picture shows {shown}, whose photos were refused: the video model gets the picture alone this time"
    most = min(video.max_people(), video.max_references())
    return f"The picture shows {shown}, more than the {most} the video model keeps apart: it gets the picture alone"


# Words a name may have that any prompt uses too ("The Baron"): never taken out on their own.
COMMON_WORDS = {"the", "and", "for", "with", "from", "into", "onto", "over", "under", "of", "in", "on", "at", "to", "by"}


def unnamed(text: str, people: list[prompts.VideoImages]) -> str:
    """AI's video prompt without the names of the people in the picture, should it use one anyway: a name becomes the
    person's images ("the person from image 2"), or "someone" for a person whose photos don't come along. A name of
    several words goes whole, in any case, and then each of its words that starts with a capital ("Vladimir",
    "Harkonen"), as written: "Gen Z girl" takes "Gen" but leaves "a little girl" alone. A one-word name goes as written
    and capitalized, so "Iris" goes and "her iris" stays."""
    swaps: list[tuple[str, int, str]] = []  # pattern, flags, what it becomes
    for person in people:
        words = person.name.split()
        if not words:
            continue
        instead = f"the person from {prompts.images_label(person.numbers)}" if person.numbers else "someone"
        if len(words) > 1:
            swaps.append((r"\s+".join(re.escape(word) for word in words), re.IGNORECASE, instead))
            parts = {word for word in words if word[:1].isupper()}
        else:
            parts = {words[0], words[0][:1].upper() + words[0][1:]}
        swaps += [(re.escape(part), 0, instead) for part in parts if len(part) > 1 and part.lower() not in COMMON_WORDS]
    for pattern, flags, instead in sorted(swaps, key=lambda swap: len(swap[0]), reverse=True):
        text = re.sub(rf"(?<!\w){pattern}(?!\w)", instead, text, flags=flags)
    return text


def fallback(scene: str, picture: ImageInput, safer: bool = False) -> VideoRequest:
    """The video the original way, when AI's plan fails: the winning picture is its first frame, and its description
    the prompt (``safer``: asked to be safe for work, after a refusal)."""
    prompt = prompts.video_fallback_prompt(scene)
    return VideoRequest(prompts.safe_for_work(prompt, prompts.SAFE_VIDEO) if safer else prompt, picture, FRAME_START, [])


def images_legend(people: list[VideoPerson], fitted: list[VideoPerson]) -> list[prompts.VideoImages]:
    """Everyone in the picture, and the images of the request that show them: image 1 is the winning picture, then
    the photos of the people who came along (``fitted``), in order. The others have none."""
    sent = {person.name: len(person.photos) for person in fitted}
    legend: list[prompts.VideoImages] = []
    number = 2
    for person in people:
        count = sent.get(person.name, 0)
        legend.append(
            prompts.VideoImages(person.name, person.description, list(range(number, number + count)), person.portrait)
        )
        number += count
    return legend
