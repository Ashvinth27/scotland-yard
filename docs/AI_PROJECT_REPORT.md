# Scotland Yard: New Veridian — Fundamentals of Artificial Intelligence Project Report

## 1. Introduction

**Scotland Yard: New Veridian** is a turn-based, asymmetric pursuit-and-evasion strategy game implemented in Python and Pygame. Inspired by the classic *Scotland Yard* board game, one fugitive (**Mr. X**) navigates an interconnected urban transport network while a team of three investigators (**Detectives**) coordinates to deduce Mr. X's hidden movements and capture him before 20 rounds elapse.

Because Mr. X moves covertly between scheduled reveal rounds while Detectives share open board visibility and cooperate as a team, the domain naturally combines **graph search**, **heuristic evaluation**, **adversarial game-tree search**, **Alpha-Beta pruning**, and **probabilistic belief-state reasoning under partial observability**.

---

## 2. Problem Statement

In an asymmetric hidden-information pursuit game on a weighted/typed city graph:
1. How can an autonomous fugitive (**Mr. X**) plan evasive paths that maximize survival distance, retain future escape routes, conserve scarce transit tickets, and anticipate multi-step detective counterplay?
2. How can autonomous **Detectives** track a hidden opponent without cheating (zero access to Mr. X's secret state), narrow down possible locations from sparse public clues (transport types and non-capture checks), and coordinate three agents to surround and intercept the fugitive within a 20-round deadline?

---

## 3. Project Objectives

- Design an original, connected 60-node city graph (**New Veridian**) across 4 districts supporting Taxi, Bus, and Metro transit.
- Implement genuine, testable AI algorithms without unnecessary third-party AI libraries:
  - **Breadth-First Search (BFS)** for shortest paths, all-pairs distance tables, and ticket-constrained routing.
  - **Multi-factor Heuristic Evaluation** for both Mr. X and Detective teams.
  - **Minimax Search** and **Alpha-Beta Pruning with Move Ordering**.
  - **Bayesian Belief-State Tracking** enforcing strict probability conservation ($\sum P(v) = 1.0$).
- Enforce an airtight **information firewall** (`PublicGameView`) preventing Detective AI from accessing hidden Mr. X coordinates.
- Support two complete **Human vs. AI** modes across three algorithmically distinct difficulty levels (**Easy**, **Medium**, **Hard**).
- Deliver a responsive, non-blocking **Pygame** desktop interface with live AI decision transparency.

---

## 4. Proposed Solution

We built a clean 4-layer software architecture separating **Domain Core** (`src/core`), **Game Engine** (`src/engine`), **AI Agents** (`src/ai`), and **Presentation** (`src/ui`).

### PEAS Representation
- **Performance Measure**:
  - *Mr. X AI*: Surviving all 20 rounds (+10000), trapping all detectives, maximizing minimum distance & escape exits.
  - *Detective AI*: Capturing Mr. X (+10000, sooner preferred), minimizing expected belief distance, reducing Mr. X's open escape exits, maximizing district spread.
- **Environment**: 60-node, 150-edge New Veridian city graph; 3 detectives + 1 Mr. X; individual finite ticket pools; 20-round horizon.
- **Actuators**: Selecting a legal `(destination, transport)` `Move` on a player's turn.
- **Sensors**:
  - *Mr. X*: Exact positions of all 3 detectives, remaining tickets, round counter (fully observable).
  - *Detectives*: Detective positions, ticket counts, Mr. X's announced transport types, reveal-round positions (`3, 7, 11, 15, 19`), and non-capture outcomes (partially observable).

### Task Environment Properties
- **Observability**: Fully observable for Mr. X; **Partially observable** for Detectives.
- **Agents**: Multi-agent, asymmetric adversarial (`1` fugitive vs. `3` cooperative detectives).
- **Determinism**: Deterministic state transitions given chosen moves; uncertain hidden opponent location modeled probabilistically by Detectives.
- **Episodic vs. Sequential**: **Sequential** (every ticket spent and move made constrains all future turns).
- **Static vs. Dynamic**: Static (the board waits during a player's turn).
- **Discrete vs. Continuous**: Discrete nodes, turns, rounds, and ticket counts.

---

## 5. Game Rules

1. **City & Players**: 60 locations across 4 districts; 1 Mr. X vs. 3 Detectives (*Inspector Crimson*, *Inspector Cobalt*, *Inspector Amber*).
2. **Turn Order**: Mr. X moves first, then each detective once. AI detectives go in the order 1, 2, 3; a human may choose the order (`GameController.select_detective`).
3. **Individual Permanent Tickets**:
   - **Mr. X**: `10 Taxi, 7 Bus, 5 Metro` (22 total).
   - **Each Detective**: `10 Taxi, 8 Bus, 4 Metro` (22 total).
   - Tickets are individual to each player, consumed permanently when used, and **never replenished or transferred**.
4. **Movement & Collisions**:
   - Moves require a valid graph edge matching the chosen transport and $\ge 1$ matching ticket.
   - Two detectives **cannot** occupy the same node.
   - Mr. X **cannot** voluntarily move onto a detective's node.
   - Passing voluntarily is disallowed; a detective with zero legal moves is automatically skipped.
5. **Reveal Schedule**: Mr. X's exact node is publicly revealed immediately after Mr. X moves on **Rounds 3, 7, 11, 15, and 19**. Between reveals, only the transport type used is announced.
6. **Victory Conditions**:
   - **Detectives Win**: Any detective moves onto Mr. X's node (immediate capture, even in Round 20), OR Mr. X has zero legal moves at the start of Mr. X's turn.
   - **Mr. X Wins**: Mr. X survives all **20 rounds**, OR all 3 detectives simultaneously have zero legal moves at round end.

---

## 6. System Architecture

```text
+---------------------------------------------------------------+
|                PRESENTATION LAYER (src/ui/)                   |
|   ScotlandYardApp, MapRenderer, Cartography, Motion,          |
|   HudPanel, Widgets, Theme                                    |
|   (60 FPS Pygame loop + non-blocking ThreadPoolExecutor)      |
+-------------------------------+-------------------------------+
                                | Reads PublicGameView / Sends Move
                                v
+---------------------------------------------------------------+
|               APPLICATION ENGINE (src/engine/)                |
|   GameController, GameState, PublicGameView (Firewall)        |
+---------------+-------------------------------+---------------+
                |                               |
                v                               v
+-------------------------------+   +---------------------------+
|       DOMAIN CORE (src/core/) |   |      AI ENGINE (src/ai/)  |
| CityGraph, MapLoader, Models, |   | Pathfinder (BFS),         |
| RulesEngine (Zero Pygame)     |   | BeliefState, Heuristics,  |
+-------------------------------+   | MinimaxSolver, Agents     |
                                    +---------------------------+
```

### Strict Information Security Firewall
`GameState` holds the true `mr_x.position`, while `GameState.to_public_view()` creates an immutable `PublicGameView` snapshot that:
- Never includes `mr_x` or unrevealed positions (`revealed_mr_x_position` is `None` outside reveal rounds and game over).
- Clones `BeliefState` via `.snapshot()` so Detective AI cannot mutate engine memory.
- Redacts `last_ai_trace` whenever `actor_id == "mr_x"` during active Mode A play.

---

## 7. Technologies Used

- **Python 3.12**: Core language with `dataclasses`, `enum`, `typing`, `collections.deque`, and `concurrent.futures.ThreadPoolExecutor`.
- **Pygame 2.6**: Desktop interface that shares its night city map, fonts and wording with the browser version.
- **Pytest 9.2**: Automated unit, integration, threading, and security test suite (121 tests).
- **JSON**: Declarative city map storage (`data/city_map.json`).

---

## 8. Graph Representation

New Veridian is stored as an undirected multigraph in `CityGraph` (`src/core/graph.py`) using an **adjacency list** (`dict[int, list[Edge]]`):
- **Nodes (60)**: Grouped into 4 districts of 15 nodes each — *West Harbor* (`1–9, 37–42`), *Central Business District* (`10–18, 43–48`), *University Quarter* (`19–27, 49–54`), and *Old Town* (`28–36, 55–60`).
- **Edges (150 undirected links)**:
  - **108 Taxi** links (local street grid & outer perimeter loop; every node has $\ge 2$ Taxi exits).
  - **32 Bus** links (medium-distance arterial routes across 32 stops).
  - **10 Metro** links (express transit connecting 8 central hubs across all districts).
- **Duplicate Protection**: Canonical keys `(min(u, v), max(u, v), transport)` forbid duplicate same-transport links and self-loops while permitting multi-modal corridors (e.g., Node 8 ↔ Node 20 via Taxi, Bus, and Metro).

---

## 9. BFS Pathfinding

`Pathfinder` (`src/ai/pathfinding.py`) implements queue-based Breadth-First Search (`collections.deque`) in two forms:

1. **Precomputed All-Pairs Distance Matrix**: On map load, runs `bfs_distances()` from all 60 nodes ($1.68\text{ ms}$ total), allowing heuristics and Minimax leaf scoring to look up hop distances `distance(u, v)` in $O(1)$ time.
2. **Ticket-Aware BFS (`bfs_shortest_path`)**: When `tickets` are supplied, BFS searches over state tuples `(node, taxi_left, bus_left, metro_left)` while respecting `blocked_nodes` (teammate positions).

### Pseudocode: Ticket-Aware BFS
```text
queue <- deque([(start, taxi, bus, metro)])
visited <- {start_state}
while queue is not empty:
    (u, t, b, m) <- queue.popleft()
    for edge in graph.neighbors(u):
        if edge.target in blocked_nodes: continue
        if remaining_ticket(edge.transport) <= 0: continue
        next_state <- consume_ticket(edge.target, t, b, m, edge.transport)
        if next_state not in visited:
            parent[next_state] <- (state, edge)
            if edge.target == goal: return reconstruct_path(next_state)
            visited.add(next_state)
            queue.append(next_state)
return None
```

**Worked Example**: From Node 1 to Node 11 with `{TAXI: 1, BUS: 0, METRO: 1}`, any `BUS` route is skipped due to `0 BUS` tickets, and BFS returns the valid 2-hop path `1 --TAXI--> 2 --METRO--> 11`.

---

## 10. Heuristic Evaluation

Because searching 20 full rounds (80 plies) to game end is intractable, non-terminal nodes are scored using domain heuristics (`src/ai/heuristics.py`):

- **Mr. X Evaluation (`evaluate_mr_x_state`)**:
  - Terminal capture: `-10000.0`; zero legal exits: `-9000.0`.
  - Combines **minimum distance** to nearest detective (`28.0 × min_dist`), **average distance** (`6.0 × avg_dist`), **1-step legal exits** (`9.0 × exits`), **2-step BFS reachable frontier** (`1.5 × reach_2`), **ticket diversity & reserve**, Metro/Bus **hub bonus**, and steep **trap penalties** (`-150.0` at distance 1, `-35.0` at distance 2, `-80.0` when exits $\le 1$).
- **Detective Evaluation (`evaluate_detectives_state`)**:
  - Takes only `detective_positions` and probabilistic `hypotheses` (never `mr_x.position`).
  - Sums probability-weighted proximity (`-35.0 × min_d - 10.0 × avg_d`), **open-exit restriction** around each hypothesis (`-12.0 × open_exits`), **adjacent ring coverage** (`+14.0`), **district coverage** (`+10.0 × distinct_districts`), and **pairwise detective spread** to prevent all 3 detectives from clumping down one street.

---

## 11. Minimax Algorithm

`MinimaxSolver` (`src/ai/minimax.py`) models turns as an alternating adversarial tree:
- **MAX (`turn_idx == 0`)**: Mr. X maximizes the zero-sum evaluation `mr_x_score - 0.35 * det_score`.
- **MIN (`turn_idx ∈ {1, 2, 3}`)**: Detectives 1, 2, and 3 move sequentially and minimize Mr. X's score. Sequential MIN nodes allow Detective 2 to plan around Detective 1's simulated move without exploding the branching factor to $b^3$.
- Terminal capture returns `-(10000 + remaining_depth)` so Detectives prefer faster captures and Mr. X prefers delaying capture; 20-round escape returns `+(10000 + remaining_depth)`.

---

## 12. Alpha-Beta Pruning

Alpha-Beta pruning maintains two bounds across the tree:
- $\alpha$: highest score MAX is already guaranteed to achieve.
- $\beta$: lowest score MIN is already guaranteed to force.

Whenever $\alpha \ge \beta$ inside a node, remaining sibling moves are pruned without affecting the optimal root decision. To maximize cutoffs without altering the exact Minimax score, `MinimaxSolver._order_moves()` sorts candidate moves by fast 1-ply evaluation before recursion.

### Worked Example (`Early Game, Depth 4`)
At `Mr. X = 20, Detectives = (4, 16, 31)`:
- **Unpruned Minimax**: Explores **1,858 nodes** (`37.31 ms`), score `30.47`.
- **Alpha-Beta (No Ordering)**: Explores **781 nodes** (`14.59 ms`, `58.0%` saved), score `30.47`.
- **Alpha-Beta (Move Ordered)**: Explores **247 nodes** (`9.21 ms`, **`86.7%` saved**), identical optimal score **`30.47`**.

---

## 13. Belief-State Reasoning

Between reveal rounds, `BeliefState` (`src/ai/belief_state.py`) tracks a normalized probability distribution $P_t(v)$ over all 60 city nodes.

### Explicit Modeling Assumption
We apply a **Uniform Legal-Transition Prior**: given prior probability $P_t(u)$ and publicly observed transport $T$, let $N_T(u, D_t)$ be the set of destinations reachable from $u$ via $T$ not occupied by detectives $D_t$. Any prior node $u$ with $|N_T(u, D_t)| = 0$ is inconsistent with observing $T$ and contributes $0$ mass; otherwise $u$ distributes $P_t(u)$ equally among all $v \in N_T(u, D_t)$:
$$\tilde{P}_{t+1}(v) = \sum_{\substack{u : P_t(u) > 0 \\ v \in N_T(u, D_t)}} \frac{P_t(u)}{|N_T(u, D_t)|}, \qquad P_{t+1}(v) = \frac{\tilde{P}_{t+1}(v)}{Z}, \qquad Z = \sum_{w \in V} \tilde{P}_{t+1}(w)$$

### Invariant Safeguards
1. **Capture-First Ordering**: On a detective move, `GameController` checks capture **before** calling `update_on_detective_move(dest)`. Only non-capturing moves zero out `dest` and re-normalize.
2. **Reveal Collapse**: On Rounds `3, 7, 11, 15, 19`, `update_on_reveal()` collapses the distribution to `{revealed_pos: 1.0}`.
3. **Zero-Normalization Error**: If $Z \le 0$ or the distribution becomes empty, `BeliefInvariantError` is raised loudly rather than fabricating an invalid distribution.

---

## 14. AI Difficulty Levels

All three levels produce distinct algorithmic behavior—never random move noise:

| Difficulty | Mr. X AI | Detective AI (`PublicGameView` Only) |
|---|---|---|
| **Easy** | 1-ply basic heuristic (`10 * min_dist + 1.5 * degree`); ignores 2-hop traps. A ticket-endurance penalty (also used by Medium) stops Mr. X stranding himself. | 1-step spatial & Taxi-first pursuit toward the **highest-probability node** in `BeliefState` (falling back to last revealed node if unavailable) without flank spreading or Bus/Metro express leaps. |
| **Medium** | Full multi-factor BFS & 2-step reachability heuristic (`evaluate_mr_x_state`). | Full `BeliefState` heuristic (`evaluate_detectives_state`) weighing all positive nodes, open-exit containment, district spread, and pairwise coordination. |
| **Hard** | Move-ordered Alpha-Beta Minimax (**Depth 5**) over `SearchState`. | Evaluates the **top 3 belief hypotheses** independently at **Depth 4** via exact open-window root Alpha-Beta (`evaluate_all_root_moves_alphabeta`) and chooses the move maximizing **normalized belief-weighted expected value** $-\sum_{k=1}^K \tilde{P}(h_k) V(s, m, h_k)$. |

---

## 15. Both Game Modes

- **Mode A (`HUMAN_DETECTIVES`)**: The human clicks destinations and selects transports for Crimson, Cobalt, and Amber. AI Mr. X executes `step_ai_turn()` asynchronously. Hidden positions and Mr. X's `AIDecisionTrace` are withheld from `PublicGameView` until reveal rounds or match completion.
- **Mode B (`HUMAN_MR_X`)**: The human controls Mr. X (seeing their own token and optional AI belief overlay). All three AI Detectives execute sequentially using strictly sanitized `PublicGameView` snapshots and display live decision traces in the HUD.

---

## 16. Browser and Pygame Interfaces

Both interfaces share one design, called Night Network. `src/presentation.py` holds the colours, wording, AI explanations and replay, so the two versions cannot drift apart. The browser version is in `web/` with `web_game.py`. The Pygame version is in `src/ui/` (`theme.py`, `widgets.py`, `scene.py`, `map_renderer.py`, `hud_panel.py`, `dialogs.py`, `app.py`).

- **Map**: Taxi, Bus and Metro differ in colour and icon shape. Both versions place stations from `web/layout.json` and support hiding routes, zoom and pan. Routes are drawn dull, and only the rides available now are lit.
- **AI transparency**: Violet rings show the belief state. Match details, in the Menu, explains it in words and, when the player is Mr. X, shows the scores of each AI detective's options.
- **Hints**: `presentation.hint` asks the Medium AI for a move. Detectives are advised from `PublicGameView` only, and the match does not change.
- **Hidden information**: Screens are built from `PublicGameView`. `MatchRecorder` releases Mr. X's route only after the match has ended.
- **Responsiveness**: Pygame AI turns run on a worker thread while the screen draws a frozen snapshot. A failed AI turn keeps the match and waits for the player to press Try again.
- **Accessibility**: Every screen works from the keyboard, interface text is at least 14 px, and motion can be reduced.

---

## 17. Testing and Results

The automated `pytest` suite comprises **121 passing tests** across 12 test modules:
- `tests/test_phase1_setup.py` (4 tests): Environment, packages, and rule constant consistency.
- `tests/test_graph.py` (6 tests): Adjacency lists, symmetry, connectivity, duplicate/self-loop rejection, 60-node map integrity.
- `tests/test_rules.py` (10 tests): Turn order, detectives moving in any order, permanent tickets, collisions, immediate capture, skipped stuck detectives, reveal timing, Round 20 escape/capture, and Mr. X ticket-exhaustion loss.
- `tests/test_bfs.py` (6 tests): Known shortest paths, ticket-restricted BFS, unreachable components, hypothesis distances, and heuristic scoring.
- `tests/test_minimax.py` (5 tests): MAX/MIN behavior, terminal depth tie-breaking, exact `minimax == alphabeta` equivalence across depths, pruning efficiency, and legal simulated transitions.
- `tests/test_belief_state.py` (5 tests): Initialization, exact numerical propagation/elimination, `Z = 0` invariant errors, reveal collapse, and full 20-round true-location retention.
- `tests/test_security.py` (4 tests): `PublicGameView` firewall, snapshot isolation, Mode A AI-trace redaction, and behavioral invariance across Easy/Medium/Hard when hidden Mr. X locations differ.
- `tests/test_game_modes.py` (12 tests): End-to-end scripted Mode A/B games, invalid CLI inputs, match restarts, all difficulties in both modes, and Hard multi-hypothesis vs. Easy divergence.
- `tests/test_ui.py` (26 tests): Click and keyboard play, resizing, reveals, tutorial, leaving and resuming, AI failure and retry, threading safety, and a pixel check that a hidden position changes nothing on screen.
- `tests/test_presentation.py` (12 tests): Matching colours, fonts and settings in both versions, contrast and text size, replay accuracy and secrecy.
- `tests/test_web_game.py` (27 tests): Payload secrecy, request validation, local-server security, failure recovery and map data.
- `tests/test_ticket_endurance.py` (4 tests): Mr. X ticket budgeting and the CLI opponent.

---

## 18. Performance Benchmarks

Measured via `.venv/bin/python docs/benchmark_minimax.py`:

### BFS Execution Speed
- **All-pairs distance precomputation ($60 \times 60$)**: `1.6849 ms`
- **Single unconstrained BFS path (`1 → 60`)**: `0.0922 ms`
- **Single ticket-aware BFS path (`1 → 60`)**: `1.4669 ms`

### Minimax vs. Alpha-Beta Pruning (3 Representative Scenarios)

| Scenario | Depth | Unpruned Nodes | AB Ordered Nodes | Node Reduction | Unpruned (ms) | AB Ordered (ms) |
|---|---:|---:|---:|---:|---:|---:|
| Early Game (`Mr. X @ 20`) | 2 | 46 | 24 | 47.8% | 1.088 | 0.659 |
| Early Game (`Mr. X @ 20`) | 3 | 442 | 74 | 83.3% | 10.203 | 2.555 |
| Early Game (`Mr. X @ 20`) | 4 | 1,858 | 247 | **86.7%** | 37.310 | 9.212 |
| Mid-Game Pursuit (`D1 @ 10`) | 4 | 790 | 269 | 65.9% | 15.790 | 6.576 |
| Tight Endgame (`Mr. X @ 8`) | 4 | 1,385 | 301 | 78.3% | 27.471 | 8.637 |
| Depth-5 Lookahead (All 3) | 5 | — | 874–973 | — | — | 23.949–32.621 |

*60-Node Spacious Perimeter Map Comparison*: Single-hypothesis Depth-4/5 Alpha-Beta runs in `6.6–32.6 ms`. Hard Detective AI (`57.955 ms` wall time across 3 hypotheses, `1,858` nodes explored, `2,633` pruned) stays comfortably under the `200 ms` interactive target while evaluating all top-3 belief hypotheses independently using `evaluate_all_root_moves_alphabeta`. At Depth 4+, move ordering delivers **65.9%–86.7%** node savings.

### End-to-End AI Turn Latency (Target Benchmark: `< 200 ms`)
- **Mr. X**: Easy `0.048 ms` | Medium `0.154 ms` | Hard (Depth 5) `13.516 ms`
- **Detective (3 Hypotheses)**: Easy `0.035 ms` | Medium `0.095 ms` | Hard (Depth 4 × 3) `57.955 ms`

---

## 19. Limitations

1. **Belief-Weighted Determinized Minimax (Not a True POMDP)**: Hard Detective AI solves each of the top-3 belief hypotheses independently as a *determinized* perfect-information game tree (`SearchState`). Inside each simulated future subtree, simulated detectives act as though that hypothesis were known with certainty rather than branching over future transport-only observation sets. Consequently, it does **not** perform true imperfect-information reasoning such as information-gathering moves or POMDP belief-tree planning.
2. **Top-3 Hypothesis Cap**: When the belief state is dispersed across more than 3 nodes (e.g., Rounds 1–2), Hard Detective Minimax looks ahead only on the top 3 candidates, though Medium/heuristic scoring covers the full distribution.
3. **Uniform Legal-Transition Prior**: `BeliefState` assumes Mr. X selects uniformly among legal matching transport edges rather than modeling Mr. X's evasive heuristic inside the transition filter.
4. **Heuristic Weight Tuning**: Heuristic weights were validated across automated unit/match tests rather than large-scale reinforcement learning or self-play optimization.

---

## 20. Future Improvements

- **Information-Set Monte Carlo Tree Search (IS-MCTS)** for true imperfect-information lookahead without determinization bias.
- **Full-round Detective Joint Action Search / Policy Conditioning** inside `BeliefState` transitions (Bayesian opponent modeling).
- **Double-Move & Black Ticket Mechanics** from the commercial board game.
- **Scrollable Multi-Detective AI History Drawer** in the UI to inspect all 3 detectives' traces from a round simultaneously.

---

## 21. Conclusion

**Scotland Yard: New Veridian** demonstrates a complete, verifiable integration of classical Artificial Intelligence techniques—BFS pathfinding, domain heuristics, Minimax, Alpha-Beta pruning with move ordering, and mathematically consistent Bayesian belief tracking—inside an engaging, responsive Pygame desktop application backed by 59 passing automated tests.
