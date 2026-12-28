"""Entry point for Scotland Yard: New Veridian.

Launches the browser interface by default (`python main.py`). Use `--desktop`
for the Pygame interface and `--cli` for the terminal version.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable

from src.core.models import Difficulty, GameMode, Move, Role, Transport
from src.engine.game_controller import GameController
from src.engine.game_state import PublicGameView

InputFn = Callable[[str], str]
OutputFn = Callable[[str], None]
OpponentMoveFn = Callable[[GameController], Move]


def default_placeholder_opponent_move(controller: GameController) -> Move:
    """Deterministic fallback move selector retained for Phase 4 CLI tests."""
    legal_moves = controller.get_legal_moves_for_current_player()
    if not legal_moves:
        raise RuntimeError("No legal moves available for opponent placeholder.")
    return legal_moves[0]


def ai_opponent_move(controller: GameController) -> Move:
    """Real AI opponent used when playing from the terminal."""
    return controller.choose_ai_move().chosen_move


class CLIGameSession:
    """Interactive terminal session wrapping GameController for Mode A and Mode B."""

    def __init__(
        self,
        controller: GameController | None = None,
        input_fn: InputFn = input,
        output_fn: OutputFn = print,
        opponent_move_fn: OpponentMoveFn = default_placeholder_opponent_move,
    ) -> None:
        self.controller = controller if controller is not None else GameController()
        self.input_fn = input_fn
        self.output_fn = output_fn
        self.opponent_move_fn = opponent_move_fn

    def run(
        self,
        mode: GameMode | None = None,
        difficulty: Difficulty | None = None,
        mr_x_start: int | None = None,
        detective_starts: tuple[int, ...] | list[int] | None = None,
        rng_seed: int | None = 42,
    ) -> None:
        """Run one or more complete matches until the user chooses to quit."""
        selected_mode = mode if mode is not None else self._prompt_mode()
        selected_difficulty = (
            difficulty if difficulty is not None else self._prompt_difficulty()
        )

        self.controller.start_new_game(
            mode=selected_mode,
            difficulty=selected_difficulty,
            mr_x_start=mr_x_start,
            detective_starts=detective_starts,
            rng_seed=rng_seed,
        )

        while True:
            assert self.controller.state is not None
            state = self.controller.state

            if state.is_game_over:
                self._display_game_over()
                if not self._prompt_play_again():
                    self.output_fn("Thanks for playing Scotland Yard: New Veridian!")
                    return
                self.controller.restart_game(rng_seed=rng_seed)
                continue

            current_player = self.controller.get_current_player()
            if current_player.is_human:
                action = self._handle_human_turn()
                if action == "QUIT":
                    self.output_fn("Exited match.")
                    return
                if action == "RESTART":
                    self.output_fn("\n--- Match restarted ---\n")
                    self.controller.restart_game(rng_seed=rng_seed)
                    continue
            else:
                move = self.opponent_move_fn(self.controller)
                outcome = self.controller.apply_move(move)
                self._display_opponent_outcome(current_player.role, outcome)

    def _prompt_mode(self) -> GameMode:
        self.output_fn("\n=== SCOTLAND YARD: NEW VERIDIAN ===")
        self.output_fn("1. Mode A: Play as Detectives (vs Mr. X)")
        self.output_fn("2. Mode B: Play as Mr. X (vs Detectives)")
        while True:
            choice = self.input_fn("Select mode (1 or 2): ").strip()
            if choice == "1":
                return GameMode.HUMAN_DETECTIVES
            if choice == "2":
                return GameMode.HUMAN_MR_X
            self.output_fn("Invalid choice. Please enter 1 or 2.")

    def _prompt_difficulty(self) -> Difficulty:
        self.output_fn("\nSelect Difficulty:")
        self.output_fn("1. Easy   2. Medium   3. Hard")
        while True:
            choice = self.input_fn("Select difficulty (1, 2, or 3): ").strip()
            if choice == "1":
                return Difficulty.EASY
            if choice == "2":
                return Difficulty.MEDIUM
            if choice == "3":
                return Difficulty.HARD
            self.output_fn("Invalid choice. Please enter 1, 2, or 3.")

    def _handle_human_turn(self) -> str:
        """Display sanitized state and prompt until a valid move, restart, or quit."""
        view = self.controller.get_public_view()
        player = self.controller.get_current_player()
        human_pos = self.controller.get_active_human_position()
        assert human_pos is not None

        self._display_turn_status(view, player.name, player.role, human_pos)
        grouped = self.controller.get_legal_moves_grouped()
        self.output_fn("Legal destinations:")
        for dest, transports in grouped.items():
            node = self.controller.graph.get_node(dest)
            t_list = ", ".join(t.value for t in transports)
            self.output_fn(f"  -> Node {dest:2d} ({node.name}, {node.district}) via [{t_list}]")

        while True:
            raw = self.input_fn(
                "Enter move (<node> or <node> <TAXI|BUS|METRO>), 'restart', or 'quit': "
            ).strip()
            if not raw:
                self.output_fn("Empty input. Enter a destination node, 'restart', or 'quit'.")
                continue

            lowered = raw.lower()
            if lowered in ("quit", "exit"):
                return "QUIT"
            if lowered == "restart":
                return "RESTART"

            parsed = self._parse_move_input(raw, player.id, grouped)
            if parsed is None:
                continue

            success, outcome, error_msg = self.controller.try_apply_move(parsed)
            if not success:
                self.output_fn(f"Illegal move: {error_msg}")
                continue

            assert outcome is not None
            for skipped_id in outcome.skipped_detectives:
                self.output_fn(f"Notice: {skipped_id} had no legal moves and was skipped.")
            return "MOVED"

    def _parse_move_input(
        self,
        raw: str,
        player_id: str,
        grouped_legal: dict[int, list[Transport]],
    ) -> Move | None:
        parts = raw.split()
        if len(parts) not in (1, 2):
            self.output_fn("Invalid format. Use '<node>' or '<node> <TAXI|BUS|METRO>'.")
            return None

        try:
            dest = int(parts[0])
        except ValueError:
            self.output_fn(f"Invalid node number: '{parts[0]}'.")
            return None

        if len(parts) == 2:
            try:
                transport = Transport(parts[1].upper())
            except ValueError:
                self.output_fn(
                    f"Unknown transport '{parts[1]}'. Choose TAXI, BUS, or METRO."
                )
                return None
            return Move(player_id=player_id, destination=dest, transport=transport)

        transports = grouped_legal.get(dest)
        if not transports:
            return Move(player_id=player_id, destination=dest, transport=Transport.TAXI)

        if len(transports) == 1:
            return Move(player_id=player_id, destination=dest, transport=transports[0])

        t_options = "/".join(t.value for t in transports)
        chosen_raw = self.input_fn(
            f"Multiple transports to Node {dest} ({t_options}). Choose transport: "
        ).strip()
        try:
            chosen_transport = Transport(chosen_raw.upper())
        except ValueError:
            self.output_fn(f"Unknown transport '{chosen_raw}'. Move cancelled.")
            return None
        return Move(player_id=player_id, destination=dest, transport=chosen_transport)

    def _display_turn_status(
        self,
        view: PublicGameView,
        player_name: str,
        player_role: Role,
        human_pos: int,
    ) -> None:
        node = self.controller.graph.get_node(human_pos)
        self.output_fn("\n" + "=" * 60)
        self.output_fn(
            f"Round {view.round_num}/{view.max_rounds} | "
            f"Active Turn: {player_name} @ Node {human_pos} ({node.name})"
        )
        if player_role == Role.MR_X:
            tickets_str = ", ".join(
                f"{t.value}:{view.mr_x_tickets[t]}" for t in Transport
            )
            self.output_fn(f"Your Tickets (Mr. X): {tickets_str}")
        else:
            if view.revealed_mr_x_position is not None:
                rev_node = self.controller.graph.get_node(view.revealed_mr_x_position)
                self.output_fn(
                    f"ALERT: Mr. X REVEALED at Node {view.revealed_mr_x_position} ({rev_node.name})!"
                )
            elif view.reveal_history:
                last_r, last_n = view.reveal_history[-1]
                self.output_fn(
                    f"Mr. X Status: HIDDEN (Last seen Round {last_r} @ Node {last_n})"
                )
            else:
                self.output_fn("Mr. X Status: HIDDEN (No reveal yet)")

        self.output_fn("Detectives:")
        for det in view.detectives:
            det_node = self.controller.graph.get_node(det.position)
            det_t = ", ".join(f"{t.value}:{det.tickets[t]}" for t in Transport)
            self.output_fn(
                f"  - {det.name}: Node {det.position:2d} ({det_node.name}) | {det_t}"
            )

        if view.mr_x_log:
            recent_log = ", ".join(
                f"R{r}:{t.value}" for r, t in view.mr_x_log[-5:]
            )
            self.output_fn(f"Mr. X Recent Transport Log: {recent_log}")

    def _display_opponent_outcome(self, actor_role: Role, outcome: object) -> None:
        """Print strictly public information after a non-human turn."""
        from src.engine.game_controller import MoveOutcome

        assert isinstance(outcome, MoveOutcome)
        if actor_role == Role.MR_X:
            if outcome.revealed_position is not None:
                self.output_fn(
                    f"[Round {outcome.round_num}] Mr. X traveled by {outcome.move.transport.value} "
                    f"and REVEALED at Node {outcome.revealed_position}!"
                )
            else:
                self.output_fn(
                    f"[Round {outcome.round_num}] Mr. X traveled by {outcome.move.transport.value} (location hidden)."
                )
        else:
            self.output_fn(
                f"[Round {outcome.round_num}] {outcome.move.player_id} moved to Node "
                f"{outcome.move.destination} via {outcome.move.transport.value}."
            )
        for skipped_id in outcome.skipped_detectives:
            self.output_fn(f"Notice: {skipped_id} had no legal moves and was skipped.")

    def _display_game_over(self) -> None:
        view = self.controller.get_public_view()
        self.output_fn("\n" + "*" * 60)
        self.output_fn("GAME OVER!")
        self.output_fn(f"Winner: {view.winner.value if view.winner else 'NONE'}")
        self.output_fn(f"Reason: {view.game_over_reason}")
        self.output_fn(f"Mr. X Final Position: Node {view.revealed_mr_x_position}")
        self.output_fn("*" * 60)

    def _prompt_play_again(self) -> bool:
        while True:
            ans = self.input_fn("Restart match? (y/n): ").strip().lower()
            if ans in ("y", "yes"):
                return True
            if ans in ("n", "no"):
                return False
            self.output_fn("Please enter 'y' or 'n'.")


def main() -> None:
    """Launch the local browser game, desktop interface, or CLI."""
    parser = argparse.ArgumentParser(description="Scotland Yard: New Veridian")
    parser.add_argument(
        "--cli",
        action="store_true",
        help="Run the terminal CLI prototype instead of the Pygame GUI.",
    )
    parser.add_argument("--desktop", action="store_true", help="Use the Pygame desktop interface.")
    parser.add_argument("--no-browser", action="store_true", help="Print the local game address without opening a browser.")
    parser.add_argument("--port", type=int, default=0, help="Local browser server port (default: choose a free port).")
    args = parser.parse_args()

    if args.cli:
        try:
            CLIGameSession(opponent_move_fn=ai_opponent_move).run(rng_seed=None)
        except (EOFError, KeyboardInterrupt):
            print("\nExited match.")
    elif args.desktop:
        from src.ui.app import ScotlandYardApp

        ScotlandYardApp().run()
    else:
        from web_game import serve

        serve(port=args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    main()
