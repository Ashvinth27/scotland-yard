"""Breadth-First Search (BFS) pathfinding and precomputed city distances.

All pathfinding operates purely on CityGraph without any Pygame or hidden-state
dependencies. An all-pairs distance matrix is precomputed once on initialization
so heuristic evaluations and Minimax leaf scoring run in O(1) lookup time.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping, Set as AbstractSet

from src.core.graph import CityGraph
from src.core.models import Move, Transport


class Pathfinder:
    """Provides exact BFS shortest paths, ticket-aware BFS, and distance queries."""

    def __init__(self, graph: CityGraph) -> None:
        self.graph = graph
        self._all_pairs_distances: dict[int, dict[int, int]] = {
            node_id: self.bfs_distances(node_id) for node_id in graph.nodes
        }
        self._endurance_cache: dict[tuple[int, int, int, int], int] = {}

    def distance(self, u: int, v: int) -> int | None:
        """Return precomputed unweighted shortest hop count between u and v, or None."""
        if u not in self.graph.nodes:
            raise KeyError(f"Unknown source node ID: {u}")
        if v not in self.graph.nodes:
            raise KeyError(f"Unknown target node ID: {v}")
        return self._all_pairs_distances[u].get(v)

    def bfs_distances(
        self,
        start: int,
        allowed_transports: AbstractSet[Transport] | None = None,
        blocked_nodes: AbstractSet[int] | None = None,
    ) -> dict[int, int]:
        """Compute shortest hop distances from start to all reachable nodes via BFS.

        Note: `start` itself has distance 0 even if `blocked_nodes` is provided,
        while intermediate/destination nodes in `blocked_nodes` cannot be entered.
        """
        if start not in self.graph.nodes:
            raise KeyError(f"Unknown start node ID: {start}")

        blocked = blocked_nodes or frozenset()
        distances: dict[int, int] = {start: 0}
        queue: deque[int] = deque([start])

        while queue:
            current = queue.popleft()
            next_dist = distances[current] + 1
            for edge in self.graph.get_neighbors(current):
                if (
                    allowed_transports is not None
                    and edge.transport not in allowed_transports
                ):
                    continue
                if edge.target in blocked or edge.target in distances:
                    continue
                distances[edge.target] = next_dist
                queue.append(edge.target)

        return distances

    def bfs_shortest_path(
        self,
        start: int,
        goal: int,
        player_id: str = "agent",
        tickets: Mapping[Transport, int] | None = None,
        allowed_transports: AbstractSet[Transport] | None = None,
        blocked_nodes: AbstractSet[int] | None = None,
    ) -> list[Move] | None:
        """Find a shortest legal path from start to goal using BFS.

        When `tickets` is supplied, BFS tracks `(node, taxi_left, bus_left, metro_left)`
        states so a path never uses more tickets of any transport than available.
        Returns an ordered list of Moves, or None if goal is unreachable.
        """
        if start not in self.graph.nodes:
            raise KeyError(f"Unknown start node ID: {start}")
        if goal not in self.graph.nodes:
            raise KeyError(f"Unknown goal node ID: {goal}")

        blocked = blocked_nodes or frozenset()
        if start == goal:
            return []
        if goal in blocked:
            return None

        if tickets is None:
            return self._bfs_unconstrained_path(
                start, goal, player_id, allowed_transports, blocked
            )

        return self._bfs_ticket_aware_path(
            start, goal, player_id, tickets, allowed_transports, blocked
        )

    def _bfs_unconstrained_path(
        self,
        start: int,
        goal: int,
        player_id: str,
        allowed_transports: AbstractSet[Transport] | None,
        blocked: AbstractSet[int],
    ) -> list[Move] | None:
        """Standard BFS over node IDs when ticket limits are not active."""
        visited: set[int] = {start}
        parent: dict[int, tuple[int, Move]] = {}
        queue: deque[int] = deque([start])

        while queue:
            current = queue.popleft()
            neighbors = sorted(
                self.graph.get_neighbors(current),
                key=lambda e: (e.target, e.transport.value),
            )
            for edge in neighbors:
                if (
                    allowed_transports is not None
                    and edge.transport not in allowed_transports
                ):
                    continue
                if edge.target in blocked or edge.target in visited:
                    continue

                move = Move(player_id, edge.target, edge.transport)
                parent[edge.target] = (current, move)
                if edge.target == goal:
                    return self._reconstruct_node_path(start, goal, parent)

                visited.add(edge.target)
                queue.append(edge.target)

        return None

    def _bfs_ticket_aware_path(
        self,
        start: int,
        goal: int,
        player_id: str,
        tickets: Mapping[Transport, int],
        allowed_transports: AbstractSet[Transport] | None,
        blocked: AbstractSet[int],
    ) -> list[Move] | None:
        """Ticket-constrained BFS tracking remaining individual ticket counts."""
        start_state = (
            start,
            max(0, tickets.get(Transport.TAXI, 0)),
            max(0, tickets.get(Transport.BUS, 0)),
            max(0, tickets.get(Transport.METRO, 0)),
        )
        visited: set[tuple[int, int, int, int]] = {start_state}
        parent: dict[
            tuple[int, int, int, int],
            tuple[tuple[int, int, int, int], Move],
        ] = {}
        queue: deque[tuple[int, int, int, int]] = deque([start_state])

        while queue:
            state = queue.popleft()
            current, taxi_left, bus_left, metro_left = state

            neighbors = sorted(
                self.graph.get_neighbors(current),
                key=lambda e: (e.target, e.transport.value),
            )
            for edge in neighbors:
                if (
                    allowed_transports is not None
                    and edge.transport not in allowed_transports
                ):
                    continue
                if edge.target in blocked:
                    continue

                next_taxi, next_bus, next_metro = taxi_left, bus_left, metro_left
                if edge.transport == Transport.TAXI:
                    if next_taxi <= 0:
                        continue
                    next_taxi -= 1
                elif edge.transport == Transport.BUS:
                    if next_bus <= 0:
                        continue
                    next_bus -= 1
                else:
                    if next_metro <= 0:
                        continue
                    next_metro -= 1

                next_state = (edge.target, next_taxi, next_bus, next_metro)
                if next_state in visited:
                    continue

                move = Move(player_id, edge.target, edge.transport)
                parent[next_state] = (state, move)
                if edge.target == goal:
                    return self._reconstruct_ticket_path(start_state, next_state, parent)

                visited.add(next_state)
                queue.append(next_state)

        return None

    @staticmethod
    def _reconstruct_node_path(
        start: int,
        goal: int,
        parent: dict[int, tuple[int, Move]],
    ) -> list[Move]:
        moves: list[Move] = []
        cursor = goal
        while cursor != start:
            prev_node, move = parent[cursor]
            moves.append(move)
            cursor = prev_node
        moves.reverse()
        return moves

    @staticmethod
    def _reconstruct_ticket_path(
        start_state: tuple[int, int, int, int],
        goal_state: tuple[int, int, int, int],
        parent: dict[
            tuple[int, int, int, int],
            tuple[tuple[int, int, int, int], Move],
        ],
    ) -> list[Move]:
        moves: list[Move] = []
        cursor = goal_state
        while cursor != start_state:
            prev_state, move = parent[cursor]
            moves.append(move)
            cursor = prev_state
        moves.reverse()
        return moves

    def reachable_within(
        self,
        start: int,
        max_steps: int,
        tickets: Mapping[Transport, int] | None = None,
        blocked_nodes: AbstractSet[int] | None = None,
    ) -> set[int]:
        """Return all destination nodes reachable within max_steps moves (excluding start)."""
        if max_steps <= 0:
            return set()
        if tickets is None:
            distances = self.bfs_distances(start, blocked_nodes=blocked_nodes)
            return {
                node_id
                for node_id, dist in distances.items()
                if 1 <= dist <= max_steps
            }

        blocked = blocked_nodes or frozenset()
        start_state = (
            start,
            max(0, tickets.get(Transport.TAXI, 0)),
            max(0, tickets.get(Transport.BUS, 0)),
            max(0, tickets.get(Transport.METRO, 0)),
        )
        visited: set[tuple[int, int, int, int]] = {start_state}
        queue: deque[tuple[tuple[int, int, int, int], int]] = deque([(start_state, 0)])
        reached: set[int] = set()

        while queue:
            state, depth = queue.popleft()
            if depth >= max_steps:
                continue
            current, taxi_left, bus_left, metro_left = state
            for edge in self.graph.get_neighbors(current):
                if edge.target in blocked:
                    continue
                next_taxi, next_bus, next_metro = taxi_left, bus_left, metro_left
                if edge.transport == Transport.TAXI:
                    if next_taxi <= 0:
                        continue
                    next_taxi -= 1
                elif edge.transport == Transport.BUS:
                    if next_bus <= 0:
                        continue
                    next_bus -= 1
                else:
                    if next_metro <= 0:
                        continue
                    next_metro -= 1

                next_state = (edge.target, next_taxi, next_bus, next_metro)
                if next_state not in visited:
                    visited.add(next_state)
                    if edge.target != start:
                        reached.add(edge.target)
                    queue.append((next_state, depth + 1))

        return reached

    def distances_to_hypotheses(
        self,
        detective_pos: int,
        hypotheses: Mapping[int, float],
        tickets: Mapping[Transport, int] | None = None,
    ) -> dict[int, int | None]:
        """Compute shortest distances from a detective to candidate Mr. X belief nodes."""
        if tickets is None:
            return {node_id: self.distance(detective_pos, node_id) for node_id in hypotheses}

        results: dict[int, int | None] = {}
        for node_id in hypotheses:
            path = self.bfs_shortest_path(
                detective_pos, node_id, tickets=tickets
            )
            results[node_id] = len(path) if path is not None else None
        return results

    def ticket_endurance(self, node: int, tickets: Mapping[Transport, int]) -> int:
        """Return the longest walk (in moves) `tickets` can pay for from `node`.

        Ignores detectives, so it is an upper bound: if it is lower than the
        number of rounds left, Mr. X is certain to run out of usable tickets.
        Results are memoised because they depend only on the static map.
        """
        return self._endurance(
            node,
            tickets.get(Transport.TAXI, 0),
            tickets.get(Transport.BUS, 0),
            tickets.get(Transport.METRO, 0),
        )

    def _endurance(self, node: int, taxi: int, bus: int, metro: int) -> int:
        key = (node, taxi, bus, metro)
        cached = self._endurance_cache.get(key)
        if cached is not None:
            return cached
        best = 0
        total = taxi + bus + metro
        for edge in self.graph.get_neighbors(node):
            if edge.transport == Transport.TAXI and taxi:
                length = 1 + self._endurance(edge.target, taxi - 1, bus, metro)
            elif edge.transport == Transport.BUS and bus:
                length = 1 + self._endurance(edge.target, taxi, bus - 1, metro)
            elif edge.transport == Transport.METRO and metro:
                length = 1 + self._endurance(edge.target, taxi, bus, metro - 1)
            else:
                continue
            if length > best:
                best = length
                if best == total:  # Every ticket is used; nothing can beat this.
                    break
        self._endurance_cache[key] = best
        return best
