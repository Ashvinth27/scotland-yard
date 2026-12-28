"""Adjacency-list graph representation for the New Veridian city map."""

from __future__ import annotations

from collections import deque

from src.core.models import Edge, NodeInfo, Transport


class CityGraph:
    """Undirected multigraph representing city locations and transport links.

    Internally stored as an adjacency list (`dict[int, list[Edge]]`) so neighbor
    lookups, BFS traversal, and AI search state expansion are fast and simple.
    Multiple edges between the same pair of nodes are permitted ONLY when they
    use different `Transport` types (e.g., both TAXI and BUS between 5 and 6).
    """

    def __init__(self, city_name: str = "New Veridian") -> None:
        self.city_name = city_name
        self.nodes: dict[int, NodeInfo] = {}
        self.adjacency: dict[int, list[Edge]] = {}
        self._edge_keys: set[tuple[int, int, Transport]] = set()
        self.detective_spawns: tuple[int, ...] = ()

    def add_node(self, node: NodeInfo) -> None:
        """Register a city location in the graph."""
        if node.node_id <= 0:
            raise ValueError(f"Node ID must be positive, got {node.node_id}.")
        if node.node_id in self.nodes:
            raise ValueError(f"Duplicate node ID: {node.node_id}.")
        if not node.name.strip():
            raise ValueError(f"Node {node.node_id} must have a non-empty name.")
        if not node.district.strip():
            raise ValueError(f"Node {node.node_id} must have a non-empty district.")

        self.nodes[node.node_id] = node
        self.adjacency[node.node_id] = []

    def add_edge(self, u: int, v: int, transport: Transport) -> None:
        """Add a bidirectional transport edge between nodes u and v."""
        if u not in self.nodes:
            raise ValueError(f"Edge references unknown node u={u}.")
        if v not in self.nodes:
            raise ValueError(f"Edge references unknown node v={v}.")
        if u == v:
            raise ValueError(f"Self-loop edges are not allowed (node {u}).")
        if not isinstance(transport, Transport):
            raise ValueError(f"Invalid transport type: {transport!r}.")

        canonical_key = (min(u, v), max(u, v), transport)
        if canonical_key in self._edge_keys:
            raise ValueError(
                f"Duplicate {transport.value} edge between {u} and {v}."
            )

        self._edge_keys.add(canonical_key)
        self.adjacency[u].append(Edge(target=v, transport=transport))
        self.adjacency[v].append(Edge(target=u, transport=transport))

    def get_node(self, node_id: int) -> NodeInfo:
        """Return metadata for a node ID, raising KeyError if unknown."""
        return self.nodes[node_id]

    def get_neighbors(
        self, node_id: int, transport: Transport | None = None
    ) -> list[Edge]:
        """Return all incident edges from node_id, optionally filtered by transport."""
        if node_id not in self.adjacency:
            raise KeyError(f"Unknown node ID: {node_id}")
        edges = self.adjacency[node_id]
        if transport is None:
            return list(edges)
        return [edge for edge in edges if edge.transport == transport]

    def get_neighbor_ids(
        self, node_id: int, transport: Transport | None = None
    ) -> set[int]:
        """Return unique destination node IDs reachable in 1 step from node_id."""
        return {edge.target for edge in self.get_neighbors(node_id, transport)}

    def get_available_transports(self, u: int, v: int) -> list[Transport]:
        """Return all transport types directly connecting u and v."""
        return [
            edge.transport
            for edge in self.get_neighbors(u)
            if edge.target == v
        ]

    def has_edge(
        self, u: int, v: int, transport: Transport | None = None
    ) -> bool:
        """Return True if an edge exists between u and v (optionally matching transport)."""
        if u not in self.adjacency or v not in self.adjacency:
            return False
        for edge in self.adjacency[u]:
            if edge.target == v and (transport is None or edge.transport == transport):
                return True
        return False

    def node_count(self) -> int:
        """Return the number of locations in the graph."""
        return len(self.nodes)

    def edge_count(self) -> int:
        """Return the number of undirected edges in the graph."""
        return len(self._edge_keys)

    def is_connected(self) -> bool:
        """Return True if every node is reachable from every other node via BFS."""
        if not self.nodes:
            return False
        start_node = min(self.nodes)
        visited: set[int] = {start_node}
        queue: deque[int] = deque([start_node])

        while queue:
            current = queue.popleft()
            for edge in self.adjacency[current]:
                if edge.target not in visited:
                    visited.add(edge.target)
                    queue.append(edge.target)

        return len(visited) == len(self.nodes)

    def validate(self) -> None:
        """Verify structural graph invariants and raise ValueError on failure."""
        if self.node_count() < 2:
            raise ValueError("CityGraph must contain at least 2 nodes.")
        if not self.is_connected():
            raise ValueError("CityGraph is disconnected; all locations must be reachable.")
        for node_id in self.nodes:
            if not self.adjacency.get(node_id):
                raise ValueError(f"Node {node_id} is isolated with no edges.")
