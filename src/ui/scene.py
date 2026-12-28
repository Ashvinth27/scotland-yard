"""Everything the desktop screen may show for one moment of a match."""

from __future__ import annotations

from dataclasses import dataclass, field

from src.core.models import Difficulty, GameMode, Transport
from src.engine.game_state import PublicGameView


@dataclass(frozen=True)
class Scene:
    """Built from the public view. `mr_x_pos` is None whenever it is secret."""

    view: PublicGameView
    mode: GameMode
    difficulty: Difficulty
    mr_x_pos: int | None
    human_turn: bool
    legal: dict[int, list[Transport]] = field(default_factory=dict)
    switch: tuple[str, ...] = ()   # Detectives who could move now instead.
    suspects: list[tuple[int, float]] = field(default_factory=list)
    clue: str = ""
    tip: str = ""
    explain: dict | None = None
    recap: dict | None = None

    @property
    def as_mr_x(self) -> bool:
        return self.mode == GameMode.HUMAN_MR_X

    def position_of(self, player_id: str) -> int | None:
        if player_id == "mr_x":
            return self.mr_x_pos
        return next(d.position for d in self.view.detectives if d.id == player_id)
