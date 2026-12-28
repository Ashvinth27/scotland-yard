"""Pure game rules for movement validation, collisions, reveals, and capture.

All functions in this module are stateless and independent of Pygame and AI,
making them safe to reuse across the game engine, Minimax search, and tests.
"""

from __future__ import annotations

from collections.abc import Iterable

from src import config
from src.core.graph import CityGraph
from src.core.models import Move, Player, Role


class RulesEngine:
    """Enforces Scotland Yard: New Veridian movement and win/loss rules."""

    @staticmethod
    def get_legal_moves(
        graph: CityGraph,
        player: Player,
        detective_positions: set[int] | frozenset[int],
    ) -> list[Move]:
        """Return all valid moves for player from their current node.

        Rules enforced:
        - Destination must be connected by an edge of the chosen transport.
        - Player must have at least 1 ticket for that transport.
        - Detectives cannot enter a node occupied by another detective.
        - Mr. X cannot voluntarily enter a node occupied by any detective.
        """
        legal_moves: list[Move] = []
        for edge in graph.get_neighbors(player.position):
            if not player.has_ticket(edge.transport):
                continue
            if edge.target in detective_positions:
                continue
            legal_moves.append(
                Move(
                    player_id=player.id,
                    destination=edge.target,
                    transport=edge.transport,
                )
            )

        legal_moves.sort(key=lambda m: (m.destination, m.transport.value))
        return legal_moves

    @staticmethod
    def validate_move(
        graph: CityGraph,
        player: Player,
        move: Move,
        detective_positions: set[int] | frozenset[int],
    ) -> tuple[bool, str]:
        """Validate a single move and return (is_valid, error_message)."""
        if move.player_id != player.id:
            return (
                False,
                f"Move belongs to player '{move.player_id}', not '{player.id}'.",
            )

        if move.destination not in graph.nodes:
            return False, f"Destination node {move.destination} does not exist."

        if not graph.has_edge(player.position, move.destination, move.transport):
            return (
                False,
                f"No {move.transport.value} connection from {player.position} "
                f"to {move.destination}.",
            )

        if not player.has_ticket(move.transport):
            return (
                False,
                f"{player.name} has 0 remaining {move.transport.value} tickets.",
            )

        if move.destination in detective_positions:
            if player.role == Role.DETECTIVE:
                return (
                    False,
                    f"Node {move.destination} is already occupied by a detective.",
                )
            return (
                False,
                f"Mr. X cannot voluntarily move onto detective node {move.destination}.",
            )

        return True, ""

    @staticmethod
    def check_capture(
        mr_x_position: int, detective_positions: Iterable[int]
    ) -> bool:
        """Return True if any detective occupies Mr. X's current node."""
        return mr_x_position in detective_positions

    @staticmethod
    def is_reveal_round(
        round_num: int,
        reveal_rounds: tuple[int, ...] = config.REVEAL_ROUNDS,
    ) -> bool:
        """Return True if Mr. X must reveal their location on round_num."""
        return round_num in reveal_rounds
