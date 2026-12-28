"""Bayesian belief-state tracking for partial observability in Scotland Yard.

Modeling Assumption (Uniform Legal-Transition Prior):
Because Detectives do not observe Mr. X's internal decision policy between reveal
rounds, this module models Mr. X's transitions given a publicly observed
transport type `T` using a **uniform legal-transition prior**:
- From any candidate location `u` with prior probability `P(u) > 0`, Mr. X is
  assumed equally likely to move to any destination `v` connected to `u` via
  transport `T` that is NOT currently occupied by a detective.
- Any prior node `u` that has zero legal `T`-moves (no `T`-edge or all `T`-neighbors
  occupied by detectives) is inconsistent with observing `T` and contributes 0 mass.
- The resulting unnormalized distribution is divided by `Z = sum(next_probs)` so
  that `sum(P(v)) == 1.0` holds after every update.
- If `Z <= 0`, a `BeliefInvariantError` is raised rather than producing an invalid
  distribution.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Set as AbstractSet
from types import MappingProxyType

from src.core.graph import CityGraph
from src.core.models import Transport


class BeliefInvariantError(ValueError):
    """Raised when a belief-state update violates probability invariants (e.g., Z = 0)."""


class BeliefState:
    """Tracks a normalized probability distribution over possible Mr. X locations."""

    def __init__(self, probabilities: Mapping[int, float]) -> None:
        self._probabilities: dict[int, float] = {}
        self._set_and_verify(probabilities)

    @classmethod
    def initialize(
        cls,
        graph: CityGraph,
        detective_positions: AbstractSet[int],
    ) -> BeliefState:
        """Create a uniform prior across all nodes not occupied by detectives."""
        candidates = [
            node_id for node_id in sorted(graph.nodes) if node_id not in detective_positions
        ]
        if not candidates:
            raise BeliefInvariantError(
                "Cannot initialize belief state: all city nodes are occupied by detectives."
            )
        uniform_prob = 1.0 / len(candidates)
        return cls({node_id: uniform_prob for node_id in candidates})

    @property
    def probabilities(self) -> Mapping[int, float]:
        """Return a read-only view of `{node_id: probability}` for positive entries."""
        return MappingProxyType(self._probabilities)

    def get_possible_nodes(self) -> set[int]:
        """Return the set of all nodes with strictly positive probability."""
        return set(self._probabilities.keys())

    def probability_at(self, node_id: int) -> float:
        """Return the current belief probability for `node_id` (0.0 if impossible)."""
        return self._probabilities.get(node_id, 0.0)

    def get_highest_probability_node(self) -> int:
        """Return the most likely Mr. X node (deterministic tie-break: lowest node ID)."""
        if not self._probabilities:
            raise BeliefInvariantError("Belief state is empty.")
        return min(
            self._probabilities.keys(),
            key=lambda node_id: (-self._probabilities[node_id], node_id),
        )

    def get_top_hypotheses(self, k: int = 3) -> list[tuple[int, float]]:
        """Return up to `k` highest-probability `(node_id, prob)` pairs."""
        if k <= 0:
            return []
        ranked = sorted(
            self._probabilities.items(),
            key=lambda item: (-item[1], item[0]),
        )
        return ranked[:k]

    def snapshot(self) -> BeliefState:
        """Return an independent copy so public consumers cannot mutate internal state."""
        return BeliefState(self._probabilities)

    def update_on_mr_x_move(
        self,
        graph: CityGraph,
        transport: Transport,
        detective_positions: AbstractSet[int],
    ) -> None:
        """Propagate probabilities forward after observing Mr. X use `transport`.

        Applies the uniform legal-transition assumption across all legal `transport`
        neighbors of each prior node, ignoring detective-occupied destinations, then
        normalizes by `Z`. Raises `BeliefInvariantError` if `Z <= 0`.
        """
        next_unnormalized: dict[int, float] = defaultdict(float)

        for source_node, source_prob in self._probabilities.items():
            if source_prob <= 0.0:
                continue

            legal_destinations = [
                edge.target
                for edge in graph.get_neighbors(source_node, transport=transport)
                if edge.target not in detective_positions
            ]
            if not legal_destinations:
                # Source node is inconsistent with observing `transport`.
                continue

            share = source_prob / len(legal_destinations)
            for dest in legal_destinations:
                next_unnormalized[dest] += share

        self._normalize_and_store(
            next_unnormalized,
            context=(
                f"Mr. X move observation ({transport.value}) with detectives at "
                f"{sorted(detective_positions)}"
            ),
        )

    def update_on_detective_move(self, detective_pos: int) -> None:
        """Eliminate `detective_pos` after a detective enters it without capture."""
        if detective_pos not in self._probabilities:
            return

        remaining = {
            node_id: prob
            for node_id, prob in self._probabilities.items()
            if node_id != detective_pos
        }
        self._normalize_and_store(
            remaining,
            context=f"non-capture elimination at detective node {detective_pos}",
        )

    def update_on_reveal(
        self,
        graph: CityGraph,
        revealed_pos: int,
        detective_positions: AbstractSet[int] | None = None,
    ) -> None:
        """Collapse the belief distribution to the exact revealed Mr. X node."""
        if revealed_pos not in graph.nodes:
            raise BeliefInvariantError(
                f"Cannot collapse belief state to unknown node {revealed_pos}."
            )
        if detective_positions is not None and revealed_pos in detective_positions:
            raise BeliefInvariantError(
                f"Reveal node {revealed_pos} is occupied by a detective without capture."
            )
        self._set_and_verify({revealed_pos: 1.0})

    def _normalize_and_store(
        self, unnormalized: Mapping[int, float], context: str
    ) -> None:
        """Normalize `unnormalized` by Z and enforce strict invariant checks."""
        z_factor = sum(prob for prob in unnormalized.values() if prob > 0.0)
        if not math.isfinite(z_factor) or z_factor <= 0.0:
            raise BeliefInvariantError(
                f"Belief-state normalization failed (Z={z_factor}) during {context}."
            )

        normalized = {
            node_id: prob / z_factor
            for node_id, prob in sorted(unnormalized.items())
            if prob > 0.0
        }
        self._set_and_verify(normalized)

    def _set_and_verify(self, probabilities: Mapping[int, float]) -> None:
        cleaned = {
            node_id: float(prob)
            for node_id, prob in sorted(probabilities.items())
            if prob > 0.0
        }
        if not cleaned:
            raise BeliefInvariantError("Belief state cannot have zero possible locations.")

        total = sum(cleaned.values())
        if not math.isfinite(total) or abs(total - 1.0) > 1e-9:
            raise BeliefInvariantError(
                f"Belief-state probability sum invariant violated: sum={total}."
            )
        self._probabilities = cleaned

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, BeliefState):
            return NotImplemented
        return self._probabilities == other._probabilities

    def __repr__(self) -> str:
        top = ", ".join(f"{n}:{p:.3f}" for n, p in self.get_top_hypotheses(5))
        return f"BeliefState(size={len(self._probabilities)}, top=[{top}])"
