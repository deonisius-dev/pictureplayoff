"""Game engine: rooms, rounds, voting and the per-player views."""

from .manager import RoomManager
from .room import GameError, GameRoom

__all__ = ["GameError", "GameRoom", "RoomManager"]
