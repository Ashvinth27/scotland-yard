"""Phase 1 tests: verify package structure, dependencies, and config invariants."""

from __future__ import annotations

import importlib
import pytest

from src import config


def test_required_packages_importable() -> None:
    """Both pygame and pytest must be available in the project environment."""
    pygame = importlib.import_module("pygame")
    assert pygame is not None
    assert pytest is not None


def test_package_layers_importable() -> None:
    """All four architectural layers should import cleanly without circular errors."""
    for module_name in ("src", "src.core", "src.engine", "src.ai", "src.ui"):
        module = importlib.import_module(module_name)
        assert module is not None


def test_game_constants_consistent() -> None:
    """Verify round limits, reveal schedule, and ticket pools are mutually valid."""
    assert config.NUM_LOCATIONS >= 30
    assert config.NUM_DETECTIVES == 3
    assert len(config.DETECTIVE_NAMES) == config.NUM_DETECTIVES
    assert config.MAX_ROUNDS == 20

    # Reveal rounds must occur within valid round bounds and in ascending order.
    assert list(config.REVEAL_ROUNDS) == sorted(config.REVEAL_ROUNDS)
    assert all(1 <= r <= config.MAX_ROUNDS for r in config.REVEAL_ROUNDS)

    # Every transport must have a starting ticket count and a UI color.
    for transport in config.TRANSPORTS:
        assert transport in config.MR_X_INITIAL_TICKETS
        assert transport in config.DETECTIVE_INITIAL_TICKETS
        assert transport in config.TRANSPORT_COLORS
        assert config.MR_X_INITIAL_TICKETS[transport] > 0
        assert config.DETECTIVE_INITIAL_TICKETS[transport] > 0

    # Since tickets are permanent and never replenished, Mr. X and each detective
    # must start with at least MAX_ROUNDS total tickets to stay theoretically mobile.
    assert sum(config.MR_X_INITIAL_TICKETS.values()) >= config.MAX_ROUNDS
    assert sum(config.DETECTIVE_INITIAL_TICKETS.values()) >= config.MAX_ROUNDS


def test_ai_search_configuration() -> None:
    """Ensure AI depth and belief constants satisfy expected ordering."""
    assert config.MEDIUM_MR_X_DEPTH >= 2
    assert config.HARD_MR_X_DEPTH > config.MEDIUM_MR_X_DEPTH
    assert config.HARD_DETECTIVE_DEPTH > config.MEDIUM_DETECTIVE_DEPTH
    assert config.HARD_DETECTIVE_BELIEF_TOP_K == 3
    assert config.AI_RESPONSE_TARGET_MS > 0
