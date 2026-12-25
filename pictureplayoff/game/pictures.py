"""What the image model gets for one picture, and painting it: shared by the game and the Lounge.

A picture in a library style is one request (``prompts.art_style_image_prompt``), read top to bottom: the
style's opening line, the scene untouched, the people, the style's instructions with labels for its
reference pictures, the rules joining scene and style, and a closing line. Photorealistic and "Your own
words" keep the original game's request (``prompts.people_reference_image_prompt`` plus a system
instruction). The Lounge sends exactly what a game sends, so a picture tried there looks like it would
in a round.

Everyone in a picture brings one photo: their front photo from People (a side photo goes to no AI:
``PeopleService.references``), or an AI player's portrait. An image model takes only so many attached images
(``ImageProvider.max_references``: 16 for OpenAI, 14 for Google). When the people's photos and the style's
reference pictures don't all fit, ``fit_images`` leaves out the style's reference pictures (its words still say
how it looks). Everyone's photo always fits: a picture can't have more people than the model takes images
(``ImageProvider.max_people``), and the game and the Lounge refuse more.

The people come from a ``PeopleSource``: a game's is People with its AI players, each with their portrait as
their one photo (``GameRoom.pictured_ai``), and the Lounge's People with the AI characters there
(``lounge.LoungePeople``).

The safety filters refuse innocent party pictures too. A picture refused (``ContentBlocked``), or one the model stopped
without saying why (``NoPicture``: Gemini's ``IMAGE_OTHER``), gets one more go with ``prompts.SAFE_PICTURE`` at the end
of its prompt (``paint``): asked again as it was, it was refused again nearly every time, and asked to be safe for work,
most such pictures came through with their core idea (see ``prompts``). When that go is refused for its words as well,
AI rewrites the description in harmless words for a last go (``agents.safer_description``). The player's description
stays as they wrote it.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable, Iterable
from typing import TYPE_CHECKING, NamedTuple, Protocol

from ..content import prompts
from ..i18n import Msg
from ..providers import (
    BLOCKED_OUTPUT,
    ContentBlocked,
    ImageInput,
    ImageProvider,
    NoPicture,
    TransientProviderError,
    is_safety_error,
)
from ..providers.problems import sentence
from .models import SHARED_STYLE_MODES, ArtChoice

if TYPE_CHECKING:
    from ..content.art_styles import ArtStyle
    from ..library import ArtStyleService

log = logging.getLogger(__name__)

IMAGE_ATTEMPTS = 3
MAX_RETRY_DELAY_SECONDS = 60


class PictureRequest(NamedTuple):
    """What the image model gets for one picture."""

    prompt: str
    references: list[ImageInput]  # the people's photos, then the style's reference pictures
    system_instruction: str


class PeopleSource(Protocol):
    """Who a picture can show: ``references`` gives each named person's ``(name, description, photos)``, in the
    order asked, and leaves out names it doesn't know (People, or a game with its AI players too)."""

    def references(self, names: Iterable[str]) -> list[tuple[str, str, list[ImageInput]]]: ...


class PersonPhotos(NamedTuple):
    """Someone in a picture, with their photo: their front photo from People, or an AI player's portrait."""

    name: str
    description: str
    photos: list[ImageInput]


class StyleReference(NamedTuple):
    """One of a library style's reference pictures (a real artwork), named in the prompt by its title."""

    title: str
    image: ImageInput


def library_style(art_styles: ArtStyleService, art: ArtChoice) -> tuple[str, ArtStyle | None]:
    """A library style's instructions and the style itself (for its opening line and reference pictures).

    The instructions are copied when the style is chosen (``ArtChoice.prompt``), so a custom style deleted
    meanwhile still paints."""
    if art.mode not in SHARED_STYLE_MODES:
        return "", None
    style = art_styles.get(art.style_id)
    return art.prompt or (style.prompt if style else ""), style


def style_references(style: ArtStyle | None) -> list[StyleReference]:
    """A library style's reference pictures, the ones still on disk."""
    found: list[StyleReference] = []
    for reference in style.references if style else ():
        try:
            found.append(StyleReference(reference.title, ImageInput.from_path(reference.path)))
        except OSError as exc:  # a reference that went missing never stops the picture
            log.warning("Skipping the reference picture %s: %s", reference.path, exc)
    return found


def fit_images(
    people: list[PersonPhotos], styles: list[StyleReference], limit: int
) -> tuple[list[PersonPhotos], list[StyleReference]]:
    """What fits in the ``limit`` images one picture may attach: everyone's photo (one each) and the style's
    reference pictures, else the style without its reference pictures: its words still say how it looks.

    Nobody after the first ``limit`` people is in the picture (the game and the Lounge refuse more:
    ``ImageProvider.max_people``)."""
    people = [person._replace(photos=person.photos[:1]) for person in people[: max(limit, 0)]]
    if sum(len(person.photos) for person in people) + len(styles) <= limit:
        return people, styles
    return people, []


def people_lines(people: list[PersonPhotos]) -> tuple[list[str], list[ImageInput]]:
    """The people's lines in the original game's ``"Name = (input image 1, input image 2),(description)"``
    format, and their photos in that order."""
    images: list[ImageInput] = []
    lines: list[str] = []
    for person in people:
        indices = []
        for photo in person.photos:
            images.append(photo)
            indices.append(f"input image {len(images)}")
        if indices:
            lines.append(f"{person.name} = ({', '.join(indices)}),({person.description or 'No description'})")
    return lines, images


def picture_request(
    art_styles: ArtStyleService,
    people: PeopleSource,
    prompt: str,
    names: list[str],
    art: ArtChoice,
    limit: int,
    style_instruction: str = "",
) -> PictureRequest:
    """Everything the image model gets for one picture: the prompt, the attached images (the people's
    photos first, then the style's reference pictures) and a system instruction. ``limit`` is how many
    images the model takes (``fit_images`` decides what goes); ``style_instruction`` is the system
    instruction for a picture outside the style library (a library style goes in the prompt itself)."""
    style_prompt, style = library_style(art_styles, art)
    found = [PersonPhotos(*entry) for entry in people.references(names)] if names else []
    paintings = style_references(style) if style_prompt else []
    fitted, kept = fit_images(found, paintings, limit)
    lines, images = people_lines(fitted)
    wanted = sum(len(person.photos) for person in found) + len(paintings)
    if len(images) + len(kept) < wanted:
        log.info(
            "The image model takes %s images: sending %s of %s (%s of %s people, %s of %s style references)",
            limit, len(images) + len(kept), wanted, len(fitted), len(found), len(kept), len(paintings),
        )
    if not style_prompt:
        text = prompts.people_reference_image_prompt(prompt, lines) if lines else prompt
        return PictureRequest(text, images, style_instruction)
    text = prompts.art_style_image_prompt(
        prompt,
        style_prompt,
        style_name=art.name,
        framing=style.framing if style else "",
        people_lines=lines,
        reference_titles=[reference.title for reference in kept],
        first_reference=len(images) + 1,
    )
    return PictureRequest(text, images + [reference.image for reference in kept], "")


def too_many_people(limit: int) -> Msg:
    """Why a picture with more people than the image model takes was refused, and what to do."""
    return Msg.plural(
        limit,
        "One picture can have up to {count} person. Tap a face you picked to take that person out.",
        "One picture can have up to {count} people. Tap a face you picked to take that person out.",
    )


async def paint(
    provider: ImageProvider,
    request: PictureRequest,
    *,
    user_tag: str,
    who: str,
    rewrite: Callable[[], Awaitable[PictureRequest]] | None = None,
) -> bytes:
    """Paint one picture: up to ``IMAGE_ATTEMPTS`` tries, with backoff, while the provider calls it a passing
    problem (busy, timed out, rate limited). A picture the safety filter refused, or one the model stopped without
    (``NoPicture``), gets one more go with ``prompts.SAFE_PICTURE`` at the end of its prompt: asked again as it was, it
    was nearly always refused again. When that go is refused too, the last go is AI's rewrite of the description alone
    (``rewrite``: the request built from ``agents.safer_description``), without the sentence: the rewrite already says
    it in harmless words. That's for the words refused again (OpenAI reads "a bikini" whatever follows) and for a
    picture painted from them and thrown away again (an outdoor shower behind a curtain: said plainly that only her
    head shows, it passed). It comes last because it tones down more of the scene than the sentence does. Raises the
    provider's error once it gives up."""
    try:
        return await _paint(provider, request, user_tag=user_tag, who=who)
    except (ContentBlocked, NoPicture) as exc:
        log.warning("The picture for %s was refused, trying it safe for work: %s", who, exc)
    try:
        return await _paint(provider, _safe_for_work(request), user_tag=user_tag, who=who)
    except (ContentBlocked, NoPicture) as exc:
        if rewrite is None:
            raise
        log.warning("The picture for %s was refused again, asking AI for other words: %s", who, exc)
        refused = exc
    try:
        request = await rewrite()
    except Exception as exc:  # no rewrite, no third go: the player hears why it was refused
        log.warning("Couldn't rewrite the description of the picture for %s: %s", who, exc)
        raise refused from exc
    log.info("The picture for %s is asked for in other words: %s", who, request.prompt)
    return await _paint(provider, request, user_tag=user_tag, who=who)


def _safe_for_work(request: PictureRequest) -> PictureRequest:
    return request._replace(prompt=prompts.safe_for_work(request.prompt, prompts.SAFE_PICTURE))


async def _paint(provider: ImageProvider, request: PictureRequest, *, user_tag: str, who: str) -> bytes:
    """One request to paint, tried again while the provider calls the problem a passing one."""
    for attempt in range(1, IMAGE_ATTEMPTS + 1):
        try:
            return await asyncio.to_thread(
                provider.generate_scene,
                request.prompt,
                references=request.references,
                system_instruction=request.system_instruction,
                user_tag=user_tag,
            )
        except TransientProviderError as exc:
            log.warning("Transient picture error for %s (attempt %s): %s", who, attempt, exc)
            retry_after = exc.retry_after
            if attempt < IMAGE_ATTEMPTS and (retry_after is None or retry_after <= MAX_RETRY_DELAY_SECONDS):
                delay = max(retry_after or 0, min(2 ** (attempt - 1), 8)) + random.uniform(0, 0.5)
                await asyncio.sleep(min(delay, MAX_RETRY_DELAY_SECONDS))
                continue
            raise
    raise AssertionError("unreachable")  # the last attempt returns or raises


def failure_message(error: str | BaseException, provider: str = "") -> Msg:
    """What someone is told when their picture couldn't be painted: a safety refusal in friendly words (whether it
    refused the prompt or the finished picture, and why when the provider says), what stands in the way when the
    provider (``provider``, its id) knows (the key, the payment…: ``providers/problems.py``), else the provider's reason."""
    if isinstance(error, ContentBlocked):
        return blocked_message(error)
    plain = sentence(provider, getattr(error, "problem", "")) if provider else None
    if plain is not None:
        return plain
    message = str(error)
    if is_safety_error(message):
        return Msg("The AI's safety filter blocked this prompt. Try describing it differently.")
    detail = " ".join(message.split())[:300]
    if isinstance(message, Msg) and len(message) <= 300:
        detail = message  # the provider's own friendly sentence, translated with the rest
    return Msg("The picture could not be created: {detail}", detail=detail or Msg("unknown error"))


def blocked_message(error: ContentBlocked) -> Msg:
    """A safety refusal in friendly words. A finished picture that was thrown away may well pass another time (the
    filter judges what came out), a refused prompt needs other words. The categories are the provider's own words, at
    the end so the Lounge's stored message still translates (``lounge.stored_picture_error``)."""
    reasons = ", ".join(error.categories)
    if error.stage == BLOCKED_OUTPUT:
        if reasons:
            return Msg(
                "The AI's safety filter blocked the finished picture. Try again, or describe it a little "
                "differently. Flagged as: {detail}",
                detail=reasons,
            )
        return Msg("The AI's safety filter blocked the finished picture. Try again, or describe it a little differently.")
    if reasons:
        return Msg("The AI's safety filter blocked this prompt. Try describing it differently. Flagged as: {detail}",
                   detail=reasons)
    return Msg("The AI's safety filter blocked this prompt. Try describing it differently.")
