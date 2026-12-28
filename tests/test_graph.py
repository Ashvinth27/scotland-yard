"""Phase 2 tests: CityGraph adjacency list, map loader, and New Veridian invariants."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from src import config
from src.core.graph import CityGraph
from src.core.map_loader import MapValidationError, load_city_map, load_default_city_map
from src.core.models import Edge, NodeInfo, Transport


def _make_sample_graph() -> CityGraph:
    """Create a minimal valid 3-node graph for unit tests."""
    graph = CityGraph("Testville")
    graph.add_node(NodeInfo(1, "Alpha", "North", 10, 10))
    graph.add_node(NodeInfo(2, "Beta", "North", 20, 20))
    graph.add_node(NodeInfo(3, "Gamma", "South", 30, 30))
    graph.add_edge(1, 2, Transport.TAXI)
    graph.add_edge(1, 2, Transport.BUS)
    graph.add_edge(2, 3, Transport.METRO)
    return graph


def test_graph_construction_and_adjacency_symmetry() -> None:
    """Undirected edges must appear in both endpoints' adjacency lists."""
    graph = _make_sample_graph()
    assert graph.node_count() == 3
    assert graph.edge_count() == 3

    assert Edge(2, Transport.TAXI) in graph.get_neighbors(1)
    assert Edge(1, Transport.TAXI) in graph.get_neighbors(2)
    assert Edge(2, Transport.BUS) in graph.get_neighbors(1)
    assert Edge(1, Transport.BUS) in graph.get_neighbors(2)
    assert Edge(3, Transport.METRO) in graph.get_neighbors(2)
    assert Edge(2, Transport.METRO) in graph.get_neighbors(3)


def test_neighbor_and_transport_queries() -> None:
    """Filtering neighbors and querying available transports should be exact."""
    graph = _make_sample_graph()

    assert graph.get_neighbor_ids(1) == {2}
    assert graph.get_neighbor_ids(2, Transport.METRO) == {3}
    assert graph.get_neighbor_ids(1, Transport.METRO) == set()
    assert set(graph.get_available_transports(1, 2)) == {Transport.TAXI, Transport.BUS}
    assert graph.has_edge(1, 2, Transport.BUS) is True
    assert graph.has_edge(1, 2, Transport.METRO) is False
    assert graph.has_edge(1, 99) is False

    # Mutating returned neighbor list must not corrupt internal adjacency list.
    neighbors = graph.get_neighbors(1)
    neighbors.clear()
    assert len(graph.get_neighbors(1)) == 2


def test_graph_rejects_invalid_nodes_and_edges() -> None:
    """Graph must reject duplicate nodes, unknown refs, self-loops, and dup edges."""
    graph = _make_sample_graph()

    with pytest.raises(ValueError, match="Duplicate node ID"):
        graph.add_node(NodeInfo(1, "Dup", "North", 0, 0))

    with pytest.raises(ValueError, match="positive"):
        graph.add_node(NodeInfo(0, "Zero", "North", 0, 0))

    with pytest.raises(ValueError, match="unknown node"):
        graph.add_edge(1, 99, Transport.TAXI)

    with pytest.raises(ValueError, match="Self-loop"):
        graph.add_edge(1, 1, Transport.TAXI)

    with pytest.raises(ValueError, match="Duplicate"):
        graph.add_edge(2, 1, Transport.TAXI)  # Reverse direction of existing (1, 2, TAXI)


def test_disconnected_graph_fails_validation() -> None:
    """A graph with unreachable components must fail is_connected() and validate()."""
    graph = _make_sample_graph()
    graph.add_node(NodeInfo(4, "Island", "Offshore", 90, 90))
    graph.add_node(NodeInfo(5, "Reef", "Offshore", 95, 95))
    graph.add_edge(4, 5, Transport.TAXI)

    assert graph.is_connected() is False
    with pytest.raises(ValueError, match="disconnected"):
        graph.validate()


def test_map_loader_rejects_invalid_files(tmp_path: Path) -> None:
    """Map loader must reject invalid transports, missing keys, and duplicate edges."""
    bad_transport_file = tmp_path / "bad_transport.json"
    bad_transport_file.write_text(
        json.dumps(
            {
                "city_name": "Broken",
                "nodes": [
                    {"id": 1, "name": "A", "district": "D1", "x": 0, "y": 0},
                    {"id": 2, "name": "B", "district": "D1", "x": 10, "y": 10},
                ],
                "edges": [{"u": 1, "v": 2, "transport": "HELICOPTER"}],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(MapValidationError, match="Unknown transport"):
        load_city_map(bad_transport_file)

    dup_edge_file = tmp_path / "dup_edge.json"
    dup_edge_file.write_text(
        json.dumps(
            {
                "city_name": "DupEdges",
                "nodes": [
                    {"id": 1, "name": "A", "district": "D1", "x": 0, "y": 0},
                    {"id": 2, "name": "B", "district": "D1", "x": 10, "y": 10},
                ],
                "edges": [
                    {"u": 1, "v": 2, "transport": "TAXI"},
                    {"u": 2, "v": 1, "transport": "TAXI"},
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(MapValidationError, match="Duplicate"):
        load_city_map(dup_edge_file)


def test_default_new_veridian_map_structure_and_districts() -> None:
    """Verify the 60-node, 4-district New Veridian map satisfies all design specs."""
    graph = load_default_city_map()

    assert graph.city_name == "New Veridian"
    assert graph.node_count() == config.NUM_LOCATIONS == 60
    assert set(graph.nodes.keys()) == set(range(1, 61))
    assert graph.is_connected() is True
    graph.validate()

    # Check the four districts have 15 nodes each.
    district_counts = Counter(node.district for node in graph.nodes.values())
    assert dict(district_counts) == {
        "West Harbor": 15,
        "Central Business District": 15,
        "University Quarter": 15,
        "Old Town": 15,
    }

    # Verify all three transport types exist and every node has >= 2 Taxi exits.
    transport_counts: Counter[Transport] = Counter()
    for node_id in graph.nodes:
        taxi_neighbors = graph.get_neighbors(node_id, Transport.TAXI)
        assert len(taxi_neighbors) >= 2, f"Node {node_id} has fewer than 2 Taxi links"
        for edge in graph.get_neighbors(node_id):
            transport_counts[edge.transport] += 1

    # Each undirected edge was counted twice in the loop above.
    assert transport_counts[Transport.TAXI] // 2 == 108
    assert transport_counts[Transport.BUS] // 2 == 32
    assert transport_counts[Transport.METRO] // 2 == 10
    assert graph.edge_count() == 150

    # Verify Metro reaches all 4 districts and detective spawns are valid & distinct.
    metro_districts = {
        graph.get_node(node_id).district
        for node_id in graph.nodes
        if graph.get_neighbors(node_id, Transport.METRO)
    }
    assert len(metro_districts) == 4
    assert len(graph.detective_spawns) == config.NUM_DETECTIVES == 3
    assert all(spawn in graph.nodes for spawn in graph.detective_spawns)
