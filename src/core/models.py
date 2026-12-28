"""Core domain models for Scotland Yard: New Veridian.

This module defines the fundamental data types shared across the core rules,
game engine, AI algorithms, and UI layers. Keeping these models independent of
Pygame ensures the entire game logic and AI can be tested headlessly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import NamedTuple


class Transport(str, Enum):
    """Available public transportation types in New Veridian."""

    TAXI = "TAXI"
    BUS = "BUS"
    METRO = "METRO"


class Role(str, Enum):
    """Player roles in the asymmetric pursuit game."""

    MR_X = "MR_X"
    DETECTIVE = "DETECTIVE"


class Difficulty(str, Enum):
    """AI strategic complexity levels."""

    EASY = "EASY"
    MEDIUM = "MEDIUM"
    HARD = "HARD"


class GameMode(str, Enum):
    """Supported Human vs. AI play configurations."""

    HUMAN_DETECTIVES = "HUMAN_DETECTIVES"
    HUMAN_MR_X = "HUMAN_MR_X"


class NodeInfo(NamedTuple):
    """Static metadata and canvas coordinates for a city location."""

    node_id: int
    name: str
    district: str
    x: int
    y: int


class Edge(NamedTuple):
    """Directed view of an undirected transport connection in an adjacency list."""

    target: int
    transport: Transport


class Move(NamedTuple):
    """Represents a single legal or candidate player movement."""

    player_id: str
    destination: int
    transport: Transport


@dataclass
class Player:
    """Represents Mr. X or one of the Detectives.

    Tickets are strictly individual to each Player, are consumed permanently
    on each move, and are never replenished or transferred.
    """

    id: str
    name: str
    role: Role
    position: int
    tickets: dict[Transport, int] = field(default_factory=dict)
    is_human: bool = True

    def has_ticket(self, transport: Transport) -> bool:
        """Return True if this player has at least one ticket for transport."""
        return self.tickets.get(transport, 0) > 0

    def spend_ticket(self, transport: Transport) -> None:
        """Permanently consume one ticket of the given transport type."""
        remaining = self.tickets.get(transport, 0)
        if remaining <= 0:
            raise ValueError(
                f"Player {self.name} has no remaining {transport.value} tickets."
            )
        self.tickets[transport] = remaining - 1
