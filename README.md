# Scotland Yard: New Veridian – Human vs. AI Strategy Game

A modular Python strategy game (browser, Pygame desktop and terminal interfaces) built for a **Fundamentals of Artificial Intelligence** project. Play on an original 60-location, 4-district city map (**New Veridian**) featuring **Breadth-First Search (BFS)**, **multi-factor heuristics**, **Minimax with Alpha-Beta Pruning & move ordering**, and **Bayesian Belief-State tracking** under partial observability.

---

## Features

- **Two Complete Playable Modes**:
  - **Mode A (Human vs. AI Mr. X)**: Command *Inspector Crimson*, *Inspector Cobalt*, and *Inspector Amber* to track and trap an AI fugitive.
  - **Mode B (Human Mr. X vs. AI Detectives)**: Evade three cooperating AI detectives across 20 rounds while managing Taxi, Bus, and Metro tickets.
- **Three Distinct AI Difficulty Levels**:
  - **Easy**: Basic 1-ply distance/degree heuristic with ticket budgeting (Mr. X) and uncoordinated 1-step spatial/Taxi pursuit toward the top belief location (Detectives).
  - **Medium**: Multi-factor BFS reachability/mobility heuristic with ticket budgeting (Mr. X) and full belief-state coordination heuristic (Detectives).
  - **Hard**: Move-ordered Alpha-Beta Minimax (Depth 5 for Mr. X; Depth 4 multi-hypothesis expected-value search across top-3 belief locations for Detectives).
- **Strict Hidden-Information Security**: `PublicGameView` enforces a hard boundary so Detective AI and Mode A UI never access Mr. X's unrevealed position or decision trace.
- **Night Network Design**: One look for the browser and Pygame versions: a raised night city, separate Taxi, Bus and Metro routes that differ in colour and shape, and cream for every choice and confirmed fact.
- **Clear AI Reasoning**: Plain-language clues about where Mr. X could be, violet suspect rings on the map, and the scores behind each AI detective's move. Mr. X's own reasoning stays hidden from detectives until the match ends.
- **Simple by Default**: The screen shows the map, the moves you can make and one Confirm Move button. Everything else is in Help and Menu.
- **Tutorial, Settings and Replay**: Learn in three guided moves, adjust four settings, and replay Mr. X's full route after a match.
- **Works Offline**: Fonts, icons and artwork are stored in the project.
- **Non-Blocking AI Loop**: AI computations run in a background worker over immutable snapshots so the UI stays responsive.

---

## Requirements

- **macOS** (tested on Python 3.12.7)
- **Python 3.10+**
- `pygame >= 2.6.0`
- `pytest >= 8.0.0`

---

## Installation (macOS)

From the project root directory (`Scotland Yard`):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

---

## Running the Game

### Browser Interface (default)
```bash
.venv/bin/python main.py
```
The browser and terminal versions need only Python itself; `pygame` is used by
`--desktop`, and `pytest` by the tests.

The game opens a local browser tab with a zoomable night map of the city. If the
browser does not open automatically, copy the local address printed in the terminal.
Keep the terminal running while you play. Press Ctrl+C to stop the game.

To print the address without opening a browser, add `--no-browser`. Use
`--port 8765` to choose a fixed local port.

### Pygame Desktop Interface
```bash
.venv/bin/python main.py --desktop
```

### Terminal CLI Mode
```bash
.venv/bin/python main.py --cli
```
The terminal version plays against the same AI as the other interfaces.

---

## Controls

Both versions work with a mouse or with the keyboard alone. The screen has a top bar,
the map, and a panel with the moves you can make now.

- **Moving**: press a destination such as **Taxi → 12**, or click a ringed station on
  the map. Then press **Confirm Move**. To move without confirming, press `C` or turn
  on **One-click travel** in Settings.
- **More than one ticket fits**: click the same station again to switch between taxi,
  bus and metro, or press the ride you want in the panel.
- **Switching detective**: click another detective's station, or their name beside
  **or move**. Each detective still moves once per round.
- **Help**: three steps to play, **Suggest a move**, and the full rules. Suggestions
  for detectives use public information only.
- **Menu**: Match details, Settings, Restart, Leave to main menu, zoom, and buttons
  that hide taxi, bus or metro routes.
- **Trail**: the row under the map shows the tickets Mr. X used in the latest rounds and
  the last sighting. Press a cream ticket to see it on the map, or **See all**.
- **Reveals**: in rounds 3, 7, 11, 15 and 19 a message over the map and a pulse on the
  station show where Mr. X is. If you play Mr. X, you are warned before that move.
- **Match details**: the tickets Mr. X has used, everyone's tickets, where Mr. X could
  be, AI reasons and the latest moves. Select a cream ticket to see that sighting on
  the map.
- **Zoom and pan**: scroll wheel over the map or Zoom in the Menu, then drag.
  **Show whole map** brings you back. The
  browser version also supports pinching.
- **Leaving a match**: **Leave to main menu** keeps the match so you can resume it. Starting another
  asks first once you are past round 1.
- **If the AI or the connection fails**: the match is kept and **Try again** appears.

| Key | Action |
| --- | --- |
| `Tab`, `Enter` | Move between controls, choose (arrow keys also move in Pygame) |
| `Esc` | Cancel the selection, then show hidden routes |
| `H` / `I` / `C` | Suggest a move / match details / one-click travel |
| `0` or `A`, `1`, `2`, `3` | Show all routes; hide or show taxi, bus, metro |
| `B` | Show or hide suspect rings |
| `+`, `-` | Zoom (in the browser, with the map focused; `0` fits) |
| `F`, `R` | Fit the map, restart (Pygame) |
| `←`, `→` | Step through the replay (Pygame, or with the browser slider focused) |

Browser settings are remembered on this computer. Pygame settings last until you
close the window. The server accepts connections only from this computer and forgets
the match when it stops.

---

## Running Automated Tests & Benchmarks

Run the full automated `pytest` suite:
```bash
.venv/bin/pytest -v
```

The map is generated. After editing `web/layout.json` or the artwork in
`generate_board.py`, rebuild it:
```bash
.venv/bin/python generate_board.py
```
This takes about 15 seconds. Refreshing the two pictures in `assets/` also needs
Google Chrome or Chromium. The game itself does not.

Run the BFS, Minimax vs. Alpha-Beta, and AI response-latency benchmark:
```bash
.venv/bin/python docs/benchmark_minimax.py
```

---

## Project Folder Structure

```text
Scotland Yard/
├── main.py                        # Entry point (browser default, --desktop and --cli options)
├── web_game.py                    # Local-only browser server and session API
├── generate_board.py              # Builds the map, menu city and route curves
├── assets/                        # Pictures and Barlow fonts (SIL Open Font License)
├── web/                           # Browser interface (HTML, CSS, JS, map)
├── requirements.txt               # External dependencies (pygame, pytest)
├── README.md                      # Setup, controls, and project documentation
├── data/
│   └── city_map.json              # Original 60-node, 4-district New Veridian city map
├── src/
│   ├── config.py                  # Rules, ticket pools, AI search depths, UI constants
│   ├── presentation.py            # Colours, wording and replay shared by both versions
│   ├── core/
│   │   ├── models.py              # Transport, Role, Difficulty, GameMode, Edge, Move, Player
│   │   ├── graph.py               # CityGraph (adjacency list + validation)
│   │   ├── map_loader.py          # JSON loader + graph integrity validator
│   │   └── rules.py               # Legal move rules, collisions, capture, reveal checks
│   ├── engine/
│   │   ├── game_state.py          # GameState + strict PublicGameView firewall
│   │   └── game_controller.py     # Turn cycle, ticket deduction, skips, AI step integration
│   ├── ai/
│   │   ├── pathfinding.py         # BFS shortest paths, ticket-aware BFS, 60x60 matrix
│   │   ├── belief_state.py        # Normalized Bayesian belief tracker (raises on Z=0)
│   │   ├── heuristics.py          # Mr. X & Detective multi-factor evaluation functions
│   │   ├── minimax.py             # SearchState, Minimax, Move-Ordered Alpha-Beta Pruning
│   │   ├── decision_trace.py      # AIDecisionTrace & CandidateEvaluation records
│   │   └── agents.py              # Easy / Medium / Hard AI policies for both roles
│   └── ui/
│       ├── theme.py               # Shared palette, bundled fonts, drawing caches
│       ├── widgets.py             # Icons, player pieces, buttons and text helpers
│       ├── scene.py               # What one moment of a match may show
│       ├── map_renderer.py        # Night map, stations, pieces, zoom and pan
│       ├── hud_panel.py           # Top bar, move panel, trail and result
│       ├── dialogs.py             # Menu, Help, Match details and Settings
│       └── app.py                 # Screens, input, settings and AI worker
├── tests/
│   ├── test_phase1_setup.py       # Package & config invariants
│   ├── test_graph.py              # Graph construction & New Veridian map validation
│   ├── test_rules.py              # Rules, skips, reveals, Round 20 & exhaustion edge cases
│   ├── test_bfs.py                # BFS pathfinding, ticket limits, heuristic tests
│   ├── test_minimax.py            # Minimax == Alpha-Beta equivalence & pruning stats
│   ├── test_belief_state.py       # Belief math, Z=0 invariant errors, full-game tracking
│   ├── test_security.py           # PublicGameView isolation & behavioral invariance
│   ├── test_game_modes.py         # Mode A/B scripted & AI games across all difficulties
│   ├── test_ticket_endurance.py   # Mr. X ticket budgeting & CLI opponent
│   ├── test_presentation.py       # Shared look, readability, secrecy and replay
│   ├── test_web_game.py           # Browser payload secrecy, HTTP security, map data
│   └── test_ui.py                 # Pygame screens, resizing, AI threading, and audit checks
└── docs/
    ├── AI_PROJECT_REPORT.md       # Complete 21-section academic project report
    └── benchmark_minimax.py       # Reproducible BFS, Minimax, and Alpha-Beta benchmarks
```
