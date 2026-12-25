"""Builds what each viewer is allowed to see of a room.

Pictures stay anonymous until results, prompts stay private until results,
and observers' commentary appears only once the round is decided. With music
on, a ballot picture gets its music only once the whole round's music is in,
so the moment one is ready can't hint whose picture it is, and no picture's
music plays before the vote: your own picture's music waits for it too. Where
its music plays, a picture comes with what the music is like (``musicFeel``),
for the camera moves over it: only what anyone hears in the music anyway.
"""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING, Any

from .. import config
from ..costs import lobby_cost
from ..i18n import Msg
from .models import (
    ART_AI_PREFERRED,
    ART_AI_THEME,
    ART_CHOICE,
    ART_CHOICE_NAME,
    ART_SURPRISE,
    CLOSED,
    DRAWING,
    FINAL,
    LOBBY,
    PLAYERS_CHOICE_NAME,
    PREPARING,
    READY,
    RESULTS,
    SHARED_STYLE_MODES,
    STYLE_SURPRISE_NAME,
    TOPIC,
    VOTING,
    ArtChoice,
    ChatMessage,
    Player,
    Round,
)

if TYPE_CHECKING:
    from .room import GameRoom

CHAT_HISTORY = 150


def _first_sentences(text: str, limit: int = 220) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    sentences = re.split(r"(?<=[.!?])\s+", text)
    result = ""
    for sentence in sentences:
        if len(result) + len(sentence) > limit:
            break
        result = f"{result} {sentence}".strip()
    return result or text[:limit].rsplit(" ", 1)[0] + "…"


def build_view(room: GameRoom, viewer: Player | None) -> dict[str, Any]:
    media = room.ctx.media
    current = room.current
    phase = room.phase

    def avatar(player: Player | None) -> str:
        return media.url(player.avatar_rel) if player and player.avatar_rel else ""

    def player_state(player: Player) -> str:
        if player.left:
            return "left"
        if phase == PREPARING and player.is_ai:
            return player.prep_state or "working"
        if current is None or not player.is_contestant:
            return ""
        if phase == TOPIC:
            return "choosing" if player.id == current.chooser_id else "waiting"
        if phase == DRAWING:
            if player.id in current.submissions:
                if player.id in current.generating:
                    return "generating"
                # With music on, a picture is done once its music is in too (or couldn't be made).
                return "composing" if room.music_holds(current.submissions[player.id]) else "submitted"
            if player.id in current.generating or player.id in current.painting:
                return "generating"
            if player.id in current.skipped:
                return "skipped"
            if player.id in current.errors:
                return "error"
            return "writing"
        if phase == VOTING:
            if player.id in current.votes:
                return "voted"
            return "voting" if any(s.player_id != player.id for s in current.submissions.values()) else "waiting"
        return ""

    players = []
    for player in room.ordered():
        players.append(
            {
                "id": player.id,
                "name": player.name,
                "kind": player.kind,
                "role": player.role,
                "color": player.color,
                "seat": player.seat,
                "isHost": player.id == room.host_id,
                "isMe": viewer is not None and viewer.id == player.id,
                "avatarUrl": avatar(player),
                "score": player.score,
                "votesReceived": player.votes_received,
                "online": player.is_ai or player.connections > 0,
                "left": player.left,
                "activity": player.activity,
                "state": player_state(player),
                "characterId": player.character_id,
                "bio": _first_sentences(player.background) if player.is_ai else "",
                "prepNote": player.prep_note,
            }
        )

    view: dict[str, Any] = {
        "code": room.code,
        "gameId": room.game_id,
        "phase": phase,
        "version": room.version,
        "hostId": room.host_id,
        "options": room.options.as_dict(),
        "totalRounds": room.options.rounds,
        "roundsPlayed": len([r for r in room.rounds if r.finished_at]),
        "players": players,
        "me": _me(room, viewer),
        "round": _round_view(room, current, viewer) if current else None,
        "history": _history(room),
        "standings": room.standings(),
        "chat": _chat(room, viewer),
        "closedReason": room.closed_reason if phase == CLOSED else "",
        # The host closed the room after the crowning (Back to Home): every player goes back to the home page.
        "sentHome": phase == CLOSED and room.sent_home,
        "limits": {
            "minContestants": config.MIN_CONTESTANTS,
            "maxContestants": config.MAX_CONTESTANTS,
            "minRounds": config.MIN_ROUNDS,
            "maxRounds": config.MAX_ROUNDS,
            "defaultRounds": config.DEFAULT_ROUNDS,  # the lobby marks the settings that aren't at their default
            "maxPrompt": config.MAX_PROMPT_LENGTH,
            "maxTopic": config.MAX_TOPIC_LENGTH,
            "maxLanguage": config.MAX_LANGUAGE_LENGTH,
            "minTimer": config.MIN_TIMER_MINUTES,
            "maxTimer": config.MAX_TIMER_MINUTES,
        },
    }
    if phase in (READY, RESULTS):
        # A person who picks the next topic picks its art style too; for an AI player, the host does.
        chooser = room.next_chooser()
        view["nextChooserId"] = chooser.id if chooser else None
    if phase == RESULTS:
        # The rounds whose highlight video is still being made and the crowning waits for (VIDEO_WAIT_SECONDS at most).
        view["videosPending"] = room.videos_holding()
    if phase == LOBBY:
        blocker = room.start_blocker()
        view["startBlocker"] = blocker
        view["startBlockerSettings"] = "settings" in blocker.lower()  # the fix is a key in Settings
        # The company to set up for it, when that's the fix: the setup page's address (/setup/<company>).
        view["startBlockerSetup"] = room.setup_needed() if blocker else ""
        if viewer is not None and viewer.id == room.host_id:
            # What the game will cost on the AI services, roughly: the host's to know (costs.py).
            view["cost"] = lobby_cost(room)
    if phase == FINAL:
        view["final"] = {"champions": room.champions()}
    host = room.host
    if host and viewer and viewer.is_human and viewer.id != host.id and not host.left:
        view["hostOffline"] = host.connections == 0
    return view


def _me(room: GameRoom, viewer: Player | None) -> dict[str, Any] | None:
    if viewer is None:
        return None
    current = room.current
    return {
        "id": viewer.id,
        "name": viewer.name,
        "kind": viewer.kind,
        "role": viewer.role,
        "color": viewer.color,
        "isHost": viewer.id == room.host_id,
        "left": viewer.left,
        "isChooser": bool(current and room.phase == TOPIC and current.chooser_id == viewer.id),
    }


def surprise_hidden(room: GameRoom, current: Round, viewer: Player | None) -> bool:
    """A Style surprise stays secret while people write: each player sees it once their own picture is
    painted, and everyone else (the TV included) once voting starts."""
    if current.art_mode != ART_SURPRISE or current.finished_at or room.phase not in (TOPIC, DRAWING):
        return False
    return viewer is None or viewer.id not in current.submissions


def _art_style(room: GameRoom, current: Round, viewer: Player | None) -> dict[str, Any]:
    if surprise_hidden(room, current, viewer):
        # Built from scratch: nothing about the drawn style may leak into it.
        return {
            "mode": ART_SURPRISE,
            "hidden": True,
            "name": STYLE_SURPRISE_NAME,
            "description": Msg("A random style from the library. Nobody knows which until their picture is painted."),
        }
    info: dict[str, Any] = {"mode": current.art_mode, "id": current.art_style_id, "name": current.art_style_name}
    if current.art_mode in SHARED_STYLE_MODES:
        style = room.ctx.art_styles.get(current.art_style_id)
        if style:
            info.update(style.public())
            info["mode"] = current.art_mode
        info["revealed"] = current.art_mode == ART_SURPRISE
    elif current.art_mode == ART_AI_PREFERRED:
        info["name"] = ART_CHOICE_NAME
        info["description"] = Msg(
            "AI players paint in their own favorite style. Everyone else picks a style for their own picture."
        )
    elif current.art_mode == ART_AI_THEME:
        # The library style the host picked for the AI players (Custom): the host's choice for the next round starts
        # from it.
        style = room.ctx.art_styles.get(current.art_style_id)
        info["name"] = ART_CHOICE_NAME
        info["aiStyle"] = {"id": current.art_style_id, "name": style.name if style else current.art_style_name}
        info["description"] = Msg(
            "AI players paint in {style}. Everyone else picks a style for their own picture.",
            style=style.name if style else current.art_style_name,
        )
    elif current.art_mode == ART_CHOICE:
        info["name"] = PLAYERS_CHOICE_NAME
        info["description"] = Msg("Everyone picks a style for their own picture. AI players paint photorealistic pictures.")
    else:
        info["name"] = Msg("Photorealistic")
        info["description"] = Msg("The default look: photorealistic pictures.")
    return info


def music_view(media: Any, music: dict[str, Any] | None, playable: bool = True) -> dict[str, Any]:
    """A picture's music, for whoever may know whose picture it is: whether it's being composed, ready or failed;
    once it's made, where to play it (unless it isn't ``playable`` yet) and what it's like, and its title, or else why
    it couldn't be made. Nothing without music."""
    if not music:
        return {}
    status = music.get("status") or ""
    ready = status == "ready" and bool(music.get("rel"))
    return {
        "musicStatus": status,
        "musicUrl": media.url(music.get("rel")) if ready and playable else "",
        "musicFeel": music.get("feel") or {} if ready and playable else {},
        "musicTitle": music.get("title", "") if ready else "",
        "musicError": music.get("error", "") if status == "failed" else "",
    }


def music_play(media: Any, music: dict[str, Any] | None, playable: bool = True) -> dict[str, Any]:
    """Only where to play a picture's music, and what it's like (the ballot's pictures, the final reel, the chat's):
    empty strings and nothing when there's none to play."""
    view = music_view(media, music, playable)
    return {"musicUrl": view.get("musicUrl", ""), "musicFeel": view.get("musicFeel") or {}}


def _art(art: ArtChoice | None) -> dict[str, Any] | None:
    if art is None:
        return None
    return {"mode": art.mode, "styleId": art.style_id, "name": art.name}


def _round_view(room: GameRoom, current: Round, viewer: Player | None) -> dict[str, Any]:
    media = room.ctx.media
    phase = room.phase
    contestants = room.contestants()
    data: dict[str, Any] = {
        "id": current.id,
        "number": current.number,
        "topic": current.topic,
        "chooserId": current.chooser_id,
        "artStyle": _art_style(room, current, viewer),
        "locked": current.locked,
        "submittedCount": len(current.submissions),
        "contestantCount": len(contestants),
    }
    if phase == DRAWING and current.deadline is not None:
        # Time left rather than a clock time, so a phone whose clock is off still counts down right.
        data["timer"] = {
            "seconds": room.options.timer_minutes * 60,
            "endsInMs": max(0, round((current.deadline - time.time()) * 1000)),
            "timeUp": current.time_up,
        }
    if viewer is not None and viewer.is_contestant and phase == DRAWING:
        own = current.submissions.get(viewer.id)
        pending = current.generating.get(viewer.id)
        data["mine"] = {
            "submission": (
                {
                    "id": own.id,
                    "prompt": own.prompt,
                    "people": own.people,
                    "art": _art(own.art),
                    **media.image_urls(own.image_rel),
                    # Its music plays from the vote on, like everyone's: not while the others still make theirs.
                    **music_view(media, own.music, playable=False),
                }
                if own else None
            ),
            "generating": pending is not None,
            "pendingPrompt": pending["prompt"] if pending else "",
            "pendingPeople": pending["people"] if pending else [],
            "pendingArt": (
                {"mode": ART_SURPRISE, "styleId": None, "name": STYLE_SURPRISE_NAME}
                if pending and surprise_hidden(room, current, viewer)
                else _art(pending.get("art")) if pending else None
            ),
            "error": current.errors.get(viewer.id, ""),
            "canRetake": room.can_retake(viewer.id),
            "retakeUsed": viewer.id in current.retake_used,
            "skipped": viewer.id in current.skipped,
            "autoSent": viewer.id in current.auto_sent,
            # What this phone last saved of the description (with a time limit), so a reload keeps it.
            "draft": (current.drafts.get(viewer.id) or {}).get("prompt", ""),
        }
    if phase in (VOTING, RESULTS, FINAL) and current.submissions:
        ordered = sorted(current.submissions.values(), key=lambda s: s.sort_key)
        if phase == VOTING:
            # With music on, the ballot's pictures get their music all at once, when the last of it is in: which one
            # was ready first could say whose picture it is (everyone saw who finished first). Only where to play it.
            pending = room.options.music and room.music_pending(current)
            if room.options.music:
                data["musicPending"] = pending
            data["ballot"] = [
                {
                    "id": submission.id,
                    "number": index,
                    "isMine": viewer is not None and submission.player_id == viewer.id,
                    **media.image_urls(submission.image_rel),
                    **music_play(media, submission.music, playable=not pending),
                }
                for index, submission in enumerate(ordered, start=1)
            ]
            my_vote = current.votes.get(viewer.id) if viewer else None
            data["myVote"] = my_vote.submission_id if my_vote else None
            data["voterIds"] = [p.id for p in room.voters()]
            data["votedIds"] = list(current.votes)
            if current.playback is not None:
                data["playback"] = playback_view(room, current.playback, viewer)
    if phase in (RESULTS, FINAL):
        data["results"] = results_view(room, current)
    return data


def playback_view(room: GameRoom, playback: dict[str, Any], viewer: Player | None) -> dict[str, Any]:
    """The host's Play all with music, which every screen follows: the ballot picture on (``index``), whether it's
    paused, and how far its music is (as time gone and the music's length, so a device whose clock is off still
    draws it right). The host's pages also learn which of them plays the music (``conductor``)."""
    elapsed = playback["elapsed"] + (0.0 if playback["paused"] else max(0.0, time.time() - playback["since"]))
    data = {
        "id": playback["id"],
        "index": playback["index"],
        "count": playback["count"],
        "paused": playback["paused"],
        "elapsedMs": round(elapsed * 1000),
        "durationMs": round((playback["duration"] or 0.0) * 1000),
    }
    if viewer is not None and viewer.id == room.host_id:
        data["conductor"] = playback["conductor"]
    return data


def results_view(room: GameRoom, current: Round) -> dict[str, Any]:
    media = room.ctx.media
    counts = current.tally()
    submissions = []
    for submission in current.submissions.values():
        voters = [vote.voter_id for vote in current.votes.values() if vote.submission_id == submission.id]
        submissions.append(
            {
                "id": submission.id,
                "playerId": submission.player_id,
                "prompt": submission.prompt,
                "why": submission.why,
                "people": submission.people,
                "artStyleName": submission.art.name,
                "votes": counts.get(submission.id, 0),
                "voterIds": voters,
                "isWinner": submission.player_id in current.winners,
                "sortKey": submission.sort_key,
                **media.image_urls(submission.image_rel),
                **music_view(media, submission.music),
            }
        )
    submissions.sort(key=lambda s: (-s["votes"], s["sortKey"]))
    by_id = {s.id: s for s in current.submissions.values()}
    votes = [
        {
            "voterId": vote.voter_id,
            "submissionId": vote.submission_id,
            "authorId": by_id[vote.submission_id].player_id if vote.submission_id in by_id else None,
            "feedback": vote.feedback,
        }
        for vote in current.votes.values()
    ]
    comments = [
        {
            "observerId": comment.observer_id,
            "submissionId": comment.submission_id,
            "authorId": by_id[comment.submission_id].player_id if comment.submission_id in by_id else None,
            "feedback": comment.feedback,
        }
        for comment in current.comments.values()
    ]
    video = None
    if current.video:
        info = current.video
        video = {
            "status": info.get("status"),
            "playerId": info.get("playerId"),  # whose winning picture the video is made of
            "submissionId": info.get("submissionId"),
            "url": media.url(info.get("rel")) if info.get("rel") else "",
            "error": info.get("error", ""),
            "attempt": info.get("attempt", 1),  # 2 or more while it's tried again after a failure
            # Still being made, but the crowning doesn't wait any more: it comes to the chat and the Gallery.
            "late": info.get("status") == "generating" and not room.video_holds(info),
        }
    return {
        "winners": current.winners,
        "submissions": submissions,
        "votes": votes,
        "comments": comments,
        "commentsPending": sorted(current.commenting),
        "video": video,
        "skipped": sorted(current.skipped),
    }


def _history(room: GameRoom) -> list[dict[str, Any]]:
    media = room.ctx.media
    items = []
    for round_ in room.rounds:
        if not round_.finished_at:
            continue
        winning = [s for s in round_.submissions.values() if s.player_id in round_.winners]
        items.append(
            {
                "number": round_.number,
                "topic": round_.topic,
                "artStyleName": round_.art_style_name,
                "winners": round_.winners,
                "images": [
                    {
                        "id": s.id,
                        "playerId": s.player_id,
                        "people": s.people,
                        **media.image_urls(s.image_rel),
                        **music_play(media, s.music),
                    }
                    for s in winning
                ],
            }
        )
    return items


def _chat_picture(room: GameRoom, message: ChatMessage) -> dict[str, Any]:
    """The picture an AI vote or pick in the chat is about.

    These messages are only posted once a round's results are in; the finished-round check
    keeps it that way, so the chat can never show a ballot picture next to a name.
    """
    if not message.submission_id:
        return {}
    round_ = next((r for r in room.rounds if r.number == message.round_number), None)
    submission = round_.submission_by_id(message.submission_id) if round_ else None
    if round_ is None or submission is None or not round_.finished_at:
        return {}
    media = room.ctx.media
    return {"picture": {
        "id": submission.id, **media.image_urls(submission.image_rel), **music_play(media, submission.music),
    }}


def _chat_message(room: GameRoom, message: ChatMessage) -> dict[str, Any]:
    return {
        "id": message.id,
        "playerId": message.player_id,
        "authorName": message.author_name,
        "text": message.text,
        "noResponse": message.no_response,
        "kind": message.kind,
        "headline": message.headline,
        "round": message.round_number,
        "createdAt": message.created_at,
        # An AI player's line read aloud (AI voices): its clip, once someone has played it.
        "voice": bool(message.audio_rel) or room.voice_speaker(message) is not None,
        "audioUrl": room.ctx.media.url(message.audio_rel) if message.audio_rel else "",
        # Waiting for its voice: only the host's devices get it, to read it aloud, and they show it once it starts.
        "held": message.held,
        **_chat_picture(room, message),
    }


def _chat(room: GameRoom, viewer: Player | None) -> dict[str, Any]:
    # Lines in the order they were shown (one that waited for its voice comes in as it's read aloud), then, for
    # the host's devices only, the lines still waiting, in the order they'll be read.
    # Lines waiting for their time (the AI votes after the results) reach nobody until it comes.
    shown = sorted(
        (message for message in room.chat if not message.held and not message.reveal_at), key=lambda message: message.order
    )
    held = [message for message in room.chat if message.held] if viewer is not None and viewer.id == room.host_id else []
    messages = [_chat_message(room, message) for message in [*shown[-CHAT_HISTORY:], *held]]
    person = viewer is not None and viewer.is_human and not viewer.left
    ai_present = bool(room.ai_players())
    return {
        "messages": messages,
        "responderId": room.chat_responder_id,
        "canSend": person and room.phase != CLOSED,
        "aiPresent": ai_present,
        # Pause chat: someone paused the AI players' chat for everyone (who: a player id), and anyone may resume it.
        "paused": room.chat_paused,
        "pausedBy": room.chat_paused_by or "",
        "canPause": person and ai_present and room.phase not in (LOBBY, PREPARING, CLOSED),
    }
