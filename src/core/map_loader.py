"""JSON map loader and structural validator for New Veridian."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src import config
from src.core.graph import CityGraph
from src.core.models import NodeInfo, Transport


class MapValidationError(ValueError):
    """Raised when a city map file is malformed or violates graph invariants."""


def _parse_transport(raw_value: Any) -> Transport:
    """Convert a JSON transport string into a Transport enum or raise."""
    if not isinstance(raw_value, str):
        raise MapValidationError(f"Transport must be a string, got {raw_value!r}.")
    try:
        return Transport(raw_value.upper())
    except ValueError as exc:
        raise MapValidationError(f"Unknown transport type: {raw_value!r}.") from exc


def load_city_map(filepath: str | Path) -> CityGraph:
    """Load, parse, and validate a city map JSON file into a CityGraph."""
    path = Path(filepath)
    if not path.is_file():
        raise FileNotFoundError(f"City map file not found: {path}")

    try:
        raw_data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise MapValidationError(f"Invalid JSON in map file {path}: {exc}") from exc

    if not isinstance(raw_data, dict):
        raise MapValidationError("Map JSON root must be an object.")

    for required_key in ("city_name", "nodes", "edges"):
        if required_key not in raw_data:
            raise MapValidationError(f"Missing required map key: '{required_key}'.")

    city_name = raw_data["city_name"]
    if not isinstance(city_name, str) or not city_name.strip():
        raise MapValidationError("'city_name' must be a non-empty string.")

    raw_nodes = raw_data["nodes"]
    raw_edges = raw_data["edges"]
    if not isinstance(raw_nodes, list) or not isinstance(raw_edges, list):
        raise MapValidationError("'nodes' and 'edges' must both be JSON arrays.")

    graph = CityGraph(city_name=city_name)

    for entry in raw_nodes:
        if not isinstance(entry, dict):
            raise MapValidationError(f"Each node entry must be an object, got {entry!r}.")
        try:
            node = NodeInfo(
                node_id=int(entry["id"]),
                name=str(entry["name"]),
                district=str(entry["district"]),
                x=int(entry["x"]),
                y=int(entry["y"]),
            )
            graph.add_node(node)
        except (KeyError, TypeError, ValueError) as exc:
            raise MapValidationError(f"Invalid node entry {entry!r}: {exc}") from exc

    for entry in raw_edges:
        if not isinstance(entry, dict):
            raise MapValidationError(f"Each edge entry must be an object, got {entry!r}.")
        try:
            u = int(entry["u"])
            v = int(entry["v"])
            transport = _parse_transport(entry["transport"])
            graph.add_edge(u, v, transport)
        except (KeyError, TypeError, ValueError) as exc:
            raise MapValidationError(f"Invalid edge entry {entry!r}: {exc}") from exc

    # Validate structural graph connectivity before checking optional spawns.
    try:
        graph.validate()
    except ValueError as exc:
        raise MapValidationError(str(exc)) from exc

    spawns = raw_data.get("detective_spawns", [])
    if spawns:
        if not isinstance(spawns, list) or len(set(spawns)) != len(spawns):
            raise MapValidationError("'detective_spawns' must be a list of unique node IDs.")
        validated_spawns: list[int] = []
        for node_id in spawns:
            if not isinstance(node_id, int) or node_id not in graph.nodes:
                raise MapValidationError(
                    f"Detective spawn {node_id!r} does not exist in map nodes."
                )
            validated_spawns.append(node_id)
        graph.detective_spawns = tuple(validated_spawns)

    return graph


def load_default_city_map() -> CityGraph:
    """Load the default New Veridian map from the repository root."""
    project_root = Path(__file__).resolve().parents[2]
    return load_city_map(project_root / config.MAP_FILE_PATH)
