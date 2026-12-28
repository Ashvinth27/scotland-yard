"""Browser session, hidden-information and local-server tests."""
import gzip
import http.client
import json
import re
import threading

import pytest

from src.core.map_loader import load_default_city_map
from web_game import WEB, AITurnError, Session, StaleStateError, make_server


def test_detective_snapshot_hides_mr_x_and_only_allows_ai_step():
    session = Session()
    state = session.action("/api/new", {"mode": "HUMAN_DETECTIVES", "difficulty": "EASY"})
    assert state["x"] is None
    assert not state["human"]
    assert not state["legal"]
    state = session.action("/api/step", {})
    assert state["human"] and state["legal"]
    assert state["x"] is None
    assert len(state["log"]) == 1


def test_mr_x_can_move_and_restart():
    session = Session()
    state = session.action("/api/new", {"mode": "HUMAN_MR_X", "difficulty": "EASY"})
    assert state["human"] and state["x"] is not None
    destination, tickets = next(iter(state["legal"].items()))
    after = session.action("/api/move", {"destination": int(destination), "transport": tickets[0]})
    assert after["x"] == int(destination)
    assert not after["human"]
    restarted = session.action("/api/restart", {})
    assert restarted["round"] == 1 and not restarted["log"]


# --- Hidden information -----------------------------------------------------

@pytest.mark.parametrize("difficulty", ["EASY", "MEDIUM", "HARD"])
def test_detective_payload_never_depends_on_hidden_position(difficulty):
    """Moving the secret Mr. X must not change a single byte sent to the browser."""
    session = Session()
    state = session.action("/api/new", {"mode": "HUMAN_DETECTIVES", "difficulty": difficulty})
    while not state["over"]:
        secret = session.controller.state.mr_x
        real = secret.position
        revealed_now = bool(state["reveals"]) and state["reveals"][-1][0] == state["round"]
        if state["x"] is None:
            baseline = json.dumps(session.snapshot())
            for fake in (1, 30, 60):
                secret.position = fake
                assert json.dumps(session.snapshot()) == baseline
            secret.position = real
        else:
            assert revealed_now and state["x"] == real == state["reveals"][-1][1]
        if state["human"]:
            destination, tickets = next(iter(state["legal"].items()))
            state = session.action("/api/move", {
                "destination": int(destination), "transport": tickets[0], "version": state["version"]})
        else:
            state = session.action("/api/step", {"version": state["version"]})
    assert state["x"] == session.controller.state.mr_x.position


# --- Actions ----------------------------------------------------------------

@pytest.mark.parametrize("bad", [
    {}, {"destination": True, "transport": "TAXI"}, {"destination": 1.5, "transport": "TAXI"},
    {"destination": "5", "transport": "TAXI"}, {"destination": 999, "transport": "TAXI"},
    {"destination": 5, "transport": "BOAT"}, {"destination": 5, "transport": []}, []])
def test_bad_moves_are_rejected_without_changing_the_match(bad):
    session = Session()
    session.action("/api/new", {"mode": "HUMAN_MR_X", "difficulty": "EASY"})
    before = session.snapshot()
    with pytest.raises(ValueError):
        session.action("/api/move", bad)
    assert session.snapshot() == before


def test_stale_tab_cannot_move_twice():
    session = Session()
    state = session.action("/api/new", {"mode": "HUMAN_DETECTIVES", "difficulty": "EASY"})
    session.action("/api/step", {"version": state["version"]})
    with pytest.raises(StaleStateError):
        session.action("/api/step", {"version": state["version"]})


def test_restart_before_any_match_is_a_clean_error():
    with pytest.raises(ValueError, match="Start a match"):
        Session().action("/api/restart", {})


# --- HTTP boundary ----------------------------------------------------------

@pytest.fixture
def server():
    instance = make_server()
    thread = threading.Thread(target=instance.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    yield instance
    instance.shutdown()
    instance.server_close()
    thread.join()


def call(server, method, path, body=None, **headers):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    try:
        connection.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        response = connection.getresponse()
        return response.status, response.headers, response.read()
    finally:
        connection.close()


def page_token(server):
    page = call(server, "GET", "/")[2].decode()
    return re.search(r'name="game-token" content="([^"]+)"', page).group(1)


def test_server_is_loopback_only_and_rejects_foreign_hosts(server):
    assert server.server_address[0] == "127.0.0.1"
    for path in ("/", "/api/state", "/app.js"):
        status, _, body = call(server, "GET", path, Host=f"evil.example:{server.server_port}")
        assert status == 403 and b"game-token" not in body
    assert call(server, "GET", "/", Host=f"localhost:{server.server_port}")[0] == 200


def test_post_needs_token_and_same_origin(server):
    token = page_token(server)
    body = json.dumps({"mode": "HUMAN_MR_X", "difficulty": "EASY"})
    assert call(server, "POST", "/api/new", body)[0] == 403
    assert call(server, "POST", "/api/new", body, X_Game_Token="wrong")[0] == 403
    assert call(server, "POST", "/api/new", body, X_Game_Token=token, Origin="http://evil.example")[0] == 403
    assert json.loads(call(server, "GET", "/api/state")[2])["started"] is False
    status, _, reply = call(server, "POST", "/api/new", body, X_Game_Token=token,
                            Origin=f"http://127.0.0.1:{server.server_port}")
    assert status == 200 and json.loads(reply)["started"]


def test_malformed_and_stale_requests_get_json_errors(server):
    token = page_token(server)
    assert call(server, "POST", "/api/new", "{not json", X_Game_Token=token)[0] == 400
    assert call(server, "POST", "/api/new", "x" * 5000, X_Game_Token=token)[0] == 400
    assert call(server, "GET", "/../web_game.py")[0] == 404
    call(server, "POST", "/api/new", json.dumps({"mode": "HUMAN_DETECTIVES", "difficulty": "EASY"}), X_Game_Token=token)
    status, _, body = call(server, "POST", "/api/step", json.dumps({"version": -1}), X_Game_Token=token)
    assert status == 409 and json.loads(body)["state"]["started"]


def test_assets_are_compressed_cached_and_protected(server):
    status, headers, packed = call(server, "GET", "/board.svg", Accept_Encoding="gzip")
    assert status == 200 and headers["Content-Encoding"] == "gzip"
    assert gzip.decompress(packed) == (WEB / "board.svg").read_bytes()
    assert len(packed) < 600_000
    assert call(server, "GET", "/board.svg", If_None_Match=headers["ETag"])[::2] == (304, b"")
    policy = call(server, "GET", "/")[1]["Content-Security-Policy"]
    assert "default-src 'none'" in policy and "unsafe" not in policy


def test_page_has_no_inline_code_blocked_by_its_own_policy():
    page = (WEB / "index.html").read_text()
    script = (WEB / "app.js").read_text()
    assert not re.search(r"\sstyle=|\son\w+=|<style|<script>", page)
    assert "style=" not in script


# --- Map data ---------------------------------------------------------------

def test_browser_map_matches_the_game_graph():
    graph = load_default_city_map()
    layout = json.loads((WEB / "layout.json").read_text())
    assert {int(k): v["name"] for k, v in layout["nodes"].items()} == {
        n: info.name for n, info in graph.nodes.items()}
    drawn = {(min(e["u"], e["v"]), max(e["u"], e["v"]), e["transport"]) for e in layout["edges"]}
    assert drawn == {(min(n, e.target), max(n, e.target), e.transport.value)
                     for n, edges in graph.adjacency.items() for e in edges}
    board = (WEB / "board.svg").read_text()
    # Roads are printed; the game draws the coloured lines, so it can dull or hide them.
    assert all(e["d"] in board for e in layout["edges"] if e["transport"] != "METRO")
    assert "#f4c542" not in board


# --- Redesign ---------------------------------------------------------------

def test_shared_theme_texts_and_bundled_fonts_are_served(server):
    from src import presentation
    status, headers, body = call(server, "GET", "/theme.css")
    assert status == 200 and presentation.PALETTE["taxi"].encode() in body
    status, _, body = call(server, "GET", "/content.json")
    texts = json.loads(body)
    assert status == 200 and len(texts["tutorial"]) == 4 and set(texts["difficulties"]) == {"EASY", "MEDIUM", "HARD"}
    status, headers, body = call(server, "GET", "/fonts/Barlow-Regular.ttf")
    assert status == 200 and headers["Content-Type"] == "font/ttf" and body[:4] == b"\x00\x01\x00\x00"
    assert "font-src 'self'" in headers["Content-Security-Policy"]
    assert call(server, "GET", "/city.jpg")[0] == 200
    assert call(server, "GET", "/fonts/../../web_game.py")[0] == 404


def test_recap_reaches_the_browser_only_after_the_match():
    session = Session()
    state = session.action("/api/new", {"mode": "HUMAN_DETECTIVES", "difficulty": "EASY"})
    while not state["over"]:
        assert state["recap"] is None and state["explain"] is None
        if state["human"]:
            destination, tickets = next(iter(state["legal"].items()))
            state = session.action("/api/move", {"destination": int(destination), "transport": tickets[0]})
        else:
            state = session.action("/api/step", {})
    assert state["recap"]["rounds"][-1]["x"] == state["x"]
    assert session.action("/api/restart", {})["recap"] is None


def test_failed_ai_turn_is_reported_and_can_be_retried():
    session = Session()
    server = make_server(session=session)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    session.action("/api/new", {"mode": "HUMAN_DETECTIVES", "difficulty": "EASY"})
    before, working = session.snapshot(), session.controller.step_ai_turn

    def failing():
        raise RuntimeError("secret detail at node 20")

    session.controller.step_ai_turn = failing
    with pytest.raises(AITurnError):
        session.action("/api/step", {})
    status, _, body = call(server, "POST", "/api/step", "{}", X_Game_Token=page_token(server), Content_Type="application/json")
    server.shutdown()
    server.server_close()
    thread.join()
    assert status == 500 and b"secret" not in body and "error" in json.loads(body)
    assert session.snapshot() == before
    session.controller.step_ai_turn = working
    assert session.action("/api/step", {})["human"]


def test_script_only_uses_elements_and_actions_that_exist():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    page = (WEB / "index.html").read_text(encoding="utf-8")
    ids = set(re.findall(r'id="([\w-]+)"', page + script))
    assert set(re.findall(r"\$\('([\w-]+)'\)", script)) <= ids
    used = set(re.findall(r'data-action="([\w-]+)"', page + script))
    block = script[script.index("const actions = {"):script.index("document.addEventListener('click'")]
    assert all(re.search(rf"(^|[\s,{{'])'?{re.escape(name)}'?(\(\)|:|,)", block) for name in used)


def test_hint_endpoint_advises_without_moving():
    session = Session()
    state = session.action("/api/new", {"mode": "HUMAN_MR_X", "difficulty": "EASY"})
    told = session.action("/api/hint", {"version": state["version"]})
    assert told["transport"] in state["legal"][str(told["station"])]
    assert session.snapshot() == state
    with pytest.raises(StaleStateError):
        session.action("/api/hint", {"version": state["version"] - 1})


def test_select_endpoint_swaps_detectives_without_moving_anyone():
    session = Session()
    session.action("/api/new", {"mode": "HUMAN_DETECTIVES", "difficulty": "EASY"})
    state = session.action("/api/step", {})
    assert state["active"] == "detective_1" and state["switch"] == ["detective_2", "detective_3"]
    after = session.action("/api/select", {"detective": "detective_3", "version": state["version"]})
    assert after["active"] == "detective_3" and after["detectives"] == state["detectives"]
    assert after["version"] == state["version"] + 1 and after["x"] is None
    for bad in ("detective_3", "mr_x", None, 7, ["detective_1"]):
        with pytest.raises(ValueError):
            session.action("/api/select", {"detective": bad})
    with pytest.raises(StaleStateError):
        session.action("/api/select", {"detective": "detective_1", "version": state["version"]})
    session.action("/api/new", {"mode": "HUMAN_MR_X", "difficulty": "EASY"})
    with pytest.raises(ValueError):
        session.action("/api/select", {"detective": "detective_1"})
