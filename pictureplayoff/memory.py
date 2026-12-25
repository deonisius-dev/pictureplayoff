"""What AI characters remember of earlier games.

When a game starts, each AI player's memory of earlier games goes into its chat prompts, right after its bio
(``ai_chat_system_prompt``), and stays as it is for that whole game (``GameRoom._prepare_ai``). It has two parts:

- **Its record**, worked out from the saved games each time (``MemoryService.memory``): how many games it played and
  won, how its last game went, and for each person in the new game, how many games they played together, who
  finished ahead and who voted for whose pictures. It's exact, costs nothing and isn't forgotten.
- **Its diary**: when a game is over, every AI player in it writes a few sentences about it in its own voice
  (``agents.write_diary``, task ``memory``): how it went, the moment that stuck, anything left open. Only the newest
  ``DIARY_GAMES`` are kept.

The game being played isn't part of it: its chat context has all of that already. Only games that reached the
crowning count. People are known by their name (there are no accounts), and AI players by their character. The
memory stays out of the prompts for topics, pictures and votes, so an AI judge can't guess whose picture is whose
from what it remembers about someone. Resetting a character's memory (on the AI characters page) forgets every game
until then; the topics it picked are kept, so it still doesn't pick them again (``CharacterService.past_topics``).

The Lounge (``lounge.py``), where people hang out with AI characters outside the games, brings the same memory along:
each guest's chat prompts get it, with the person who invited them and the other guests as the people it knows
(``Acquaintance``). And a conversation there is remembered too: once it's over (or a character leaves it), each
character that was there writes a diary of it (``agents.write_lounge_diary``, task ``lounge_diary``), and its newest
``LOUNGE_DIARIES`` join its diary of the games, everywhere it remembers them.

A diary is written outside the room, since closing a room cancels its tasks: once the AI players have reacted to
the crowning, or when the room closes or starts a rematch first. A game without a diary (played before this
version, or whose diary couldn't be written) gets one when the character next joins a game or a chat
(``catch_up``), and a game or chat that starts waits a little for a diary still being written (``settle``).
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from .ai import agents
from .alphabets import language_of_name
from .db.repos import CharacterRepo, GameRepo, MemoryRepo
from .events import LIBRARY, EventHub
from .game.models import CHAT_VIDEO, CHAT_VIDEO_FAILED, CONTESTANT, OBSERVER
from .providers import ProviderNotConfigured, ProviderRegistry
from .util import clean_text, loads

if TYPE_CHECKING:
    from .game.models import Player

log = logging.getLogger(__name__)

DIARY_GAMES = 5  # how many games a character keeps a diary of (the newest), and remembers in its chat
LOUNGE_DIARIES = 3  # and how many of its conversations in the Lounge
MEMORY_WAIT_SECONDS = 20.0  # how long a game that starts waits for a diary still being written
WRITERS = 2  # diaries written at the same time
# What the diary prompt shows of a game: each picture's description and chat line cut to this many characters, and
# the newest chat lines.
PICTURE_CHARS = 200
CHAT_CHARS = 300
CHAT_LINES = 80


@dataclass(frozen=True)
class Acquaintance:
    """Someone in the Lounge (``lounge.py``), as ``MemoryService.memory`` knows the people in a game: a person by their
    name, an AI character by its character."""

    name: str
    character_id: str | None = None

    @property
    def is_ai(self) -> bool:
        return self.character_id is not None


# ==================================================================== helpers
def day(stamp: str | None) -> str:
    """The local day of a saved time (``now_iso``), such as ``2026-11-26``."""
    if not stamp:
        return ""
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))  # Python 3.10 doesn't read a "Z"
    except ValueError:
        return stamp[:10]
    return moment.astimezone().date().isoformat()


# A memory's line about someone in the game (``MemoryService._together``): every one of them is named there.
TOGETHER_LINE = re.compile(
    r"^- (?P<name>.+?): (?:(?P<count>\d+) earlier games? together|your first game together|no games together yet)\..*$",
    re.MULTILINE,
)


def acquaintances(memory: str) -> tuple[str, set[str]]:
    """A memory (``MemoryService.memory``) as the chat's director reads it: its text without the lines about the people
    in the game (which name every one of them), and the names of the ones it has played with before."""
    met = {found["name"] for found in TOGETHER_LINE.finditer(memory or "") if found["count"]}
    return TOGETHER_LINE.sub("", memory or ""), met


def _count(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _times(count: int) -> str:
    return {1: "once", 2: "twice"}.get(count, f"{count} times")


def _ordinal(number: int) -> str:
    suffix = "th" if 10 <= number % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def _names(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:] + "."


def standings(players: Iterable[dict[str, Any]]) -> list[tuple[int, dict[str, Any]]]:
    """A saved game's contestants by round wins, then votes received, ranked as ``GameRoom.standings`` ranks them
    (1, 2, 2, 3)."""
    ranked = sorted(
        (p for p in players if p["role"] == CONTESTANT), key=lambda p: (-p["score"], -p["votes_received"], p["seat"])
    )
    table: list[tuple[int, dict[str, Any]]] = []
    previous: tuple[int, int] | None = None
    rank = 0
    for player in ranked:
        key = (player["score"], player["votes_received"])
        if key != previous:
            rank += 1
            previous = key
        table.append((rank, player))
    return table


def champions(players: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Everyone in first place of a saved game, as ``GameRoom.champions``: nobody if nobody won a round."""
    table = standings(players)
    if not table or table[0][1]["score"] == 0:
        return []
    return [player for rank, player in table if rank == 1]


def _record(player: dict[str, Any]) -> tuple[int, int]:
    return player["score"], player["votes_received"]


# ===================================================================== digest
def game_digest(archive: dict[str, Any], me: str) -> str:
    """A saved game (``GameRepo.get_archive``) as its diary prompt tells it: the champion and final standings, each
    round's pictures and votes, and the chat. ``me`` is the AI player writing the diary, "you" in it."""
    players = {player["id"]: player for player in archive["players"]}

    def label(player_id: str | None) -> str:
        player = players.get(player_id or "")
        if player is None:
            return "someone"
        if player["id"] == me:
            return f"{player['name']} (you)"
        roles = ["AI" if player["kind"] == "ai" else "Human"]
        if player["is_host"]:
            roles.append("Host")
        return f"{player['name']} ({', '.join(roles)})"

    rounds = [row for row in archive["rounds"] if row["status"] == "results"]
    lines = [f"Played on {day(archive['game']['finished_at'])}: {_count(len(rounds), 'round')}."]
    crowned = champions(players.values())
    if crowned:
        lines.append(f"Champion{'s' if len(crowned) > 1 else ''}: {_names([label(p['id']) for p in crowned])}")
    else:
        lines.append("Nobody won a round, so there was no champion.")
    lines.append("Final standings:")
    for rank, player in standings(players.values()):
        lines.append(
            f"{rank}. {label(player['id'])}: {_count(player['score'], 'round win')}, "
            f"{_count(player['votes_received'], 'vote')} received"
        )
    for player in players.values():
        if player["role"] == OBSERVER:
            lines.append(f"Commentator: {label(player['id'])}")

    pictures: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for submission in archive["submissions"]:
        pictures[submission["round_id"]].append(submission)
    votes: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for vote in archive["votes"]:
        votes[vote["round_id"]].append(vote)
    picks: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for comment in archive["comments"]:
        picks[comment["round_id"]].append(comment)
    by_id = {submission["id"]: submission for submission in archive["submissions"]}

    for round_ in rounds:
        head = f"Round {round_['number']}, topic: {round_['topic'] or 'no topic'}"
        if round_["art_style_name"]:
            head += f", art style: {round_['art_style_name']}"
        if round_["chooser_player_id"] in players:
            head += f", picked by {label(round_['chooser_player_id'])}"
        lines += ["", head]
        winners = set(loads(round_["winner_player_ids"], []) or [])
        counts = Counter(vote["submission_id"] for vote in votes[round_["id"]])
        for submission in sorted(pictures[round_["id"]], key=lambda s: -counts.get(s["id"], 0)):
            won = ", round winner" if submission["player_id"] in winners else ""
            lines.append(
                f"- {label(submission['player_id'])}, {_count(counts.get(submission['id'], 0), 'vote')}{won}: "
                f"{clean_text(submission['prompt'], PICTURE_CHARS)}"
            )
        for vote in votes[round_["id"]]:
            picked = by_id.get(vote["submission_id"])
            if picked:
                lines.append(f"- {label(vote['voter_player_id'])} voted for {label(picked['player_id'])}'s picture")
        for comment in picks[round_["id"]]:
            picked = by_id.get(comment["submission_id"] or "")
            if picked:
                lines.append(
                    f"- {label(comment['observer_player_id'])} would have picked {label(picked['player_id'])}'s picture"
                )

    chat = [
        message for message in archive["chat"]
        if not message["no_response"] and (message["text"] or "").strip()
        and message["kind"] not in (CHAT_VIDEO, CHAT_VIDEO_FAILED)
    ]
    if chat:
        lines += ["", "Chat, oldest to newest:"]
        for message in chat[-CHAT_LINES:]:
            author = label(message["player_id"]) if message["player_id"] in players else message["author_name"]
            headline = f"[{message['headline']}] " if message["headline"] else ""
            lines.append(f"{author}: {headline}{clean_text(message['text'], CHAT_CHARS)}")
    return "\n".join(lines)


# ==================================================================== service
class MemoryService:
    """Every AI character's memory of earlier games: its record and its diary (see the module docstring)."""

    def __init__(
        self, repo: MemoryRepo, games: GameRepo, characters: CharacterRepo, providers: ProviderRegistry, hub: EventHub
    ):
        self.repo = repo
        self.games = games
        self.characters = characters
        self.providers = providers
        self.hub = hub
        self._jobs: dict[tuple[str, str], asyncio.Task] = {}  # (character id, game id): its diary being written
        self._writers: asyncio.Semaphore | None = None

    # -------------------------------------------------------------- reading
    def memory(self, character_id: str, people: Sequence[Player | Acquaintance], lounge: bool = False) -> str:
        """What the character remembers of earlier games, for its chat prompts in a game with ``people`` (everyone
        else in it): its record, its earlier games with each of them, and its diary, of its conversations in the
        Lounge too. Empty when it has finished no game and had no conversation in the Lounge yet (or none since its
        memory was reset). ``lounge``: the people are with it in the Lounge (``lounge.py``), not in a game."""
        games = self.repo.games(character_id)
        visits = self.repo.visits(character_id, LOUNGE_DIARIES)
        if not games and not visits:
            return ""
        by_game = self._players(games)
        votes = self.repo.votes([game["game_id"] for game in games])
        lines = [f"Today is {date.today().isoformat()}."]
        if games:
            lines += [self._record(games, by_game), self._last_game(games[0], by_game)]
        if people:
            lines.append("The people at this get-together:" if lounge else "The people in this game:")
            lines += [self._together(person, games, by_game, votes, lounge) for person in people]
        diaries = self.repo.diaries(character_id, DIARY_GAMES)
        if visits:
            # Its games and its conversations in the Lounge, newest first, each saying which it was.
            entries = [(entry["finished_at"] or "", "a game", entry["text"]) for entry in diaries]
            entries += [(entry["happened_at"] or "", "in the Lounge", entry["text"]) for entry in visits]
            entries.sort(key=lambda entry: entry[0], reverse=True)
            lines.append("Your diary of earlier games and get-togethers in the PicturePlayoff Lounge, newest first:")
            lines += [f"- {day(when)}, {where}: {text}" for when, where, text in entries]
        elif diaries:
            lines.append("Your diary of earlier games, newest first:")
            lines += [f"- {day(entry['finished_at'])}: {entry['text']}" for entry in diaries]
        return "\n".join(lines)

    def remembers(self, character_id: str) -> bool:
        """Whether the character has an earlier game or conversation to remember, for the cost estimate."""
        return bool(self.repo.games(character_id) or self.repo.visits(character_id, 1))

    def view(self, character_id: str) -> dict[str, Any]:
        """What the character remembers, for the AI characters page: how many games, how many it won, its diary of
        its games and of its conversations in the Lounge (``lounge``), newest first, and whether one is being
        written."""
        games = self.repo.games(character_id)
        by_game = self._players(games)
        entries = [
            (entry["finished_at"] or "", {"date": day(entry["finished_at"]), "text": entry["text"], "lounge": False})
            for entry in self.repo.diaries(character_id, DIARY_GAMES)
        ]
        entries += [
            (entry["happened_at"] or "", {"date": day(entry["happened_at"]), "text": entry["text"], "lounge": True})
            for entry in self.repo.visits(character_id, LOUNGE_DIARIES)
        ]
        entries.sort(key=lambda entry: entry[0], reverse=True)
        return {
            "games": len(games),
            "champion": sum(1 for game in games if self._won(game, by_game)),
            "diary": [entry for _when, entry in entries],
            "writing": self.writing(character_id),
        }

    def _players(self, games: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        by_game: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in self.repo.players([game["game_id"] for game in games]):
            by_game[row["game_id"]].append(row)
        return by_game

    @staticmethod
    def _won(game: dict[str, Any], by_game: dict[str, list[dict[str, Any]]]) -> bool:
        return any(player["id"] == game["player_id"] for player in champions(by_game[game["game_id"]]))

    def _record(self, games: list[dict[str, Any]], by_game: dict[str, list[dict[str, Any]]]) -> str:
        played = [game for game in games if game["role"] == CONTESTANT]
        won = [game for game in played if self._won(game, by_game)]
        parts = []
        if played:
            parts.append(f"played {_count(len(played), 'game')}")
        if won:
            parts.append(f"champion {_times(len(won))} (the last time on {day(won[0]['finished_at'])})")
        if len(games) > len(played):
            parts.append(f"commentated {_count(len(games) - len(played), 'game')}")
        return f"Your record in earlier games: {', '.join(parts)}."

    @staticmethod
    def _last_game(game: dict[str, Any], by_game: dict[str, list[dict[str, Any]]]) -> str:
        players = by_game[game["game_id"]]
        crowned = champions(players)
        when = f"Your last game, on {day(game['finished_at'])}"
        if any(player["id"] == game["player_id"] for player in crowned):
            others = [player["name"] for player in crowned if player["id"] != game["player_id"]]
            return f"{when}: you were champion{f', with {_names(others)}' if others else ''}."
        result = (
            f"{_names([player['name'] for player in crowned])} {'was' if len(crowned) == 1 else 'were'} champion"
            if crowned else "nobody won a round"
        )
        if game["role"] != CONTESTANT:
            return f"{when}: you were the commentator, and {result}."
        table = standings(players)
        place = next((rank for rank, player in table if player["id"] == game["player_id"]), len(table))
        return f"{when}: {result}, and you finished {_ordinal(place)} of {len(table)}."

    def _together(
        self,
        person: Player | Acquaintance,
        games: list[dict[str, Any]],
        by_game: dict[str, list[dict[str, Any]]],
        votes: list[dict[str, Any]],
        lounge: bool = False,
    ) -> str:
        """The character's earlier games with ``person``: how many, how often they were champion, who finished ahead
        and who voted for whose pictures. A person is known by their name, an AI player by its character."""
        name = person.name

        def same(row: dict[str, Any]) -> bool:
            if person.is_ai:
                return row["kind"] == "ai" and row["character_id"] == person.character_id
            return row["kind"] == "human" and row["name"].casefold() == name.casefold()

        shared: list[tuple[dict[str, Any], dict[str, Any]]] = []  # (the character, them) in each game together
        for game in games:
            rows = by_game[game["game_id"]]
            theirs = next((row for row in rows if same(row) and row["id"] != game["player_id"]), None)
            mine = next((row for row in rows if row["id"] == game["player_id"]), None)
            if theirs and mine:
                shared.append((mine, theirs))
        if not shared:
            return f"- {name}: {'no games together yet' if lounge else 'your first game together'}."
        text = f"- {name}: {_count(len(shared), 'earlier game')} together."
        crowned = sum(
            1 for _mine, theirs in shared
            if any(player["id"] == theirs["id"] for player in champions(by_game[theirs["game_id"]]))
        )
        if crowned:
            text += f" {name} was champion {_times(crowned)}."
        both = [(mine, theirs) for mine, theirs in shared if mine["role"] == theirs["role"] == CONTESTANT]
        ahead = sum(1 for mine, theirs in both if _record(theirs) > _record(mine))
        behind = sum(1 for mine, theirs in both if _record(mine) > _record(theirs))
        finishes = []
        if ahead:
            finishes.append(f"{name} finished ahead of you {_times(ahead)}")
        if behind:
            finishes.append(f"you finished ahead of {name} {_times(behind)}")
        if finishes:
            text += " " + _sentence(" and ".join(finishes))
        mine_ids = {mine["id"] for mine, _theirs in shared}
        their_ids = {theirs["id"] for _mine, theirs in shared}
        gave = sum(1 for vote in votes if vote["voter_player_id"] in mine_ids and vote["author_player_id"] in their_ids)
        got = sum(1 for vote in votes if vote["voter_player_id"] in their_ids and vote["author_player_id"] in mine_ids)
        ballots = []
        if gave:
            ballots.append(f"you voted for {name}'s pictures {_times(gave)}")
        if got:
            ballots.append(f"{name} voted for your pictures {_times(got)}")
        if ballots:
            text += " " + _sentence(" and ".join(ballots))
        return text

    # -------------------------------------------------------------- writing
    def game_over(self, game_id: str) -> None:
        """A game is over: every AI player that played it to the end writes its diary of it (only for a game that
        reached the crowning)."""
        game = self.repo.game(game_id)
        if game is None or game["status"] != "finished":
            return
        for character_id in self.repo.game_characters(game_id):
            self._write(character_id, game_id)

    def catch_up(self, character_id: str) -> None:
        """The diary of the character's newest games that have none yet: games played before this version, or whose
        diary couldn't be written."""
        for game in self.repo.games(character_id)[:DIARY_GAMES]:
            if not self.repo.has_diary(character_id, game["game_id"]):
                self._write(character_id, game["game_id"])

    def writing(self, character_id: str) -> bool:
        return any(writer == character_id for writer, _game in self._jobs)

    async def settle(self, character_id: str, timeout: float = MEMORY_WAIT_SECONDS) -> None:
        """Wait, ``timeout`` seconds at most, for the character's diaries still being written."""
        jobs = [task for (writer, _game), task in list(self._jobs.items()) if writer == character_id]
        if jobs:
            await asyncio.wait(jobs, timeout=timeout)

    def _write(self, character_id: str, game_id: str) -> None:
        key = (character_id, game_id)
        if key in self._jobs:
            return
        task = asyncio.create_task(self._run(character_id, game_id))
        self._jobs[key] = task
        task.add_done_callback(lambda _done, key=key: self._jobs.pop(key, None))
        self.hub.publish(LIBRARY)  # the character's page says a diary is being written

    def _limit(self) -> asyncio.Semaphore:
        if self._writers is None:
            self._writers = asyncio.Semaphore(WRITERS)
        return self._writers

    async def _run(self, character_id: str, game_id: str) -> None:
        try:
            async with self._limit():
                row = self.characters.get(character_id)
                archive = self.games.get_archive(game_id)
                if row is None or archive is None or self.repo.has_diary(character_id, game_id):
                    return
                me = next(
                    (
                        player for player in archive["players"]
                        if player["kind"] == "ai" and player["character_id"] == character_id and not player["left_at"]
                    ),
                    None,
                )
                if me is None:
                    return
                options = loads(archive["game"]["options"], {}) or {}
                persona = agents.Persona(
                    name=me["name"],
                    seed=agents.seed_description(row["name"], row["description"]),
                    background=row["background"] or me["background"],
                    role=me["role"],
                    # The game's AI language, else the one the character speaks.
                    language=str(options.get("aiLanguage") or "") or row.get("speaks") or language_of_name(row["name"]),
                )
                digest = game_digest(archive, me["id"])
                diary = await asyncio.to_thread(agents.write_diary, self.providers.text(), persona, digest)
                # Forgotten while it was being written: the character or the game is gone, or its memory was reset.
                since = self.repo.since(character_id)
                game = self.repo.game(game_id)
                if self.characters.get(character_id) is None or game is None:
                    return
                if since and (game["finished_at"] or "") <= since:
                    return
                self.repo.add_diary(character_id, game_id, diary, DIARY_GAMES)
                log.info("%s wrote a diary of game %s", me["name"], game_id)
        except asyncio.CancelledError:
            raise
        except ProviderNotConfigured as exc:
            log.info("No diary of game %s for character %s: %s", game_id, character_id, exc)
        except Exception as exc:
            log.warning("Could not write the diary of game %s for character %s: %s", game_id, character_id, exc)
        finally:
            self.hub.publish(LIBRARY)

    def lounge_over(
        self, character_id: str, lounge_id: str, persona: agents.Persona, conversation: str, happened_at: str
    ) -> asyncio.Task:
        """A conversation in the Lounge is over for the character (it ended, or the character left it): it writes its
        diary of it (``conversation``: what happened there, ``lounge.conversation_digest``). The task ends once it's
        saved, or couldn't be written."""
        key = (character_id, f"lounge:{lounge_id}")
        existing = self._jobs.get(key)
        if existing is not None:
            return existing
        task = asyncio.create_task(self._run_visit(character_id, lounge_id, persona, conversation, happened_at))
        self._jobs[key] = task
        task.add_done_callback(lambda _done, key=key: self._jobs.pop(key, None))
        self.hub.publish(LIBRARY)  # the character's page says a diary is being written
        return task

    def has_visit(self, character_id: str, lounge_id: str) -> bool:
        return any(entry["lounge_id"] == lounge_id for entry in self.repo.visits(character_id, LOUNGE_DIARIES))

    async def _run_visit(
        self, character_id: str, lounge_id: str, persona: agents.Persona, conversation: str, happened_at: str
    ) -> None:
        try:
            async with self._limit():
                if self.characters.get(character_id) is None:
                    return
                diary = await asyncio.to_thread(agents.write_lounge_diary, self.providers.text(), persona, conversation)
                # Forgotten while it was being written: the character is gone, or its memory was reset.
                since = self.repo.since(character_id)
                if self.characters.get(character_id) is None or (since and happened_at <= since):
                    return
                self.repo.add_visit(character_id, lounge_id, diary, happened_at, LOUNGE_DIARIES)
                log.info("%s wrote a diary of a conversation in the Lounge", persona.name)
        except asyncio.CancelledError:
            raise
        except ProviderNotConfigured as exc:
            log.info("No diary of a Lounge conversation for character %s: %s", character_id, exc)
        except Exception as exc:
            log.warning("Could not write the diary of a Lounge conversation for character %s: %s", character_id, exc)
        finally:
            self.hub.publish(LIBRARY)

    # ---------------------------------------------------------------- reset
    async def reset(self, character_id: str) -> None:
        """The character forgets every game and conversation in the Lounge so far: its diary and its record (which
        starts again from now). The topics it picked are kept, so it doesn't pick them again."""
        for (writer, _game), task in list(self._jobs.items()):
            if writer == character_id:
                task.cancel()
        self.repo.reset(character_id)
        self.hub.publish(LIBRARY)

    async def shutdown(self) -> None:
        jobs = list(self._jobs.values())
        for job in jobs:
            job.cancel()
        if jobs:
            await asyncio.gather(*jobs, return_exceptions=True)
