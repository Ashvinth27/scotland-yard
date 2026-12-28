"""Structured explanation objects for AI move selection and UI transparency."""

from __future__ import annotations

from dataclasses import dataclass

from src.core.models import Move


@dataclass(frozen=True)
class CandidateEvaluation:
    """Represents one candidate move evaluated by an AI policy."""

    move: Move
    score: float
    notes: str = ""


@dataclass(frozen=True)
class AIDecisionTrace:
    """Explains why an AI agent chose a specific move without exposing secrets."""

    actor_id: str
    actor_name: str
    algorithm_used: str
    search_depth: int
    nodes_explored: int
    pruned_count: int
    candidates: tuple[CandidateEvaluation, ...]
    chosen_move: Move
    reason_summary: str
    elapsed_ms: float = 0.0
