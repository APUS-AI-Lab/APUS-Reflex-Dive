"""Offline rule and evidence checks. Never create a window or run a planner."""

import json
import re
from copy import deepcopy

import pytest

chess = pytest.importorskip("chess")
from scripts import verify_task_chess as trial  # noqa: E402


def played():
    """One legal rule-engine replay for scoring only. The live runner receives no such sequence."""
    game = trial.Game()
    game.press(chess.A6)
    game.press(chess.A8)
    game.reply()
    game.press(chess.B5)
    game.press(chess.B7)
    return game


def product(clicks, *, status="completed", turns=4):
    return dict(
        status=status,
        completed=status == "completed",
        turns=turns,
        clicks=clicks,
        other_actions=0,
        used_slow_planner=True,
        codex_turns=turns,
    )


def test_original_position_is_legal_and_no_first_move_can_skip_black():
    board = trial.Game().board
    assert board.is_valid() and board.turn == chess.WHITE and board.outcome() is None
    choices = list(board.legal_moves)
    assert choices
    for move in choices:
        board.push(move)
        assert board.turn == chess.BLACK and board.outcome() is None
        assert list(board.legal_moves)
        board.pop()
    assert trial.Game(opening=True).board.fen() == chess.STARTING_FEN


@pytest.mark.parametrize("opening", [False, True])
def test_all_squares_have_distinct_coordinate_piece_and_selected_state(opening):
    game = trial.Game(opening=opening)
    names = [game.label(i) for i in chess.SQUARES]
    assert len(set(names)) == 64
    assert all(text.startswith(chess.square_name(i)) for i, text in enumerate(names))
    assert "black king" in names[game.board.king(chess.BLACK)].lower()
    source = next(iter(game.board.legal_moves)).from_square
    game.press(source)
    assert "selected" in game.label(source).lower() and "selected" in game.status().lower()
    assert game.snapshot()["moves"] == []


def test_only_legal_white_moves_change_the_position_and_black_reply_is_reproducible():
    black = []
    for _ in range(2):
        game = trial.Game(opening=True)
        game.reply()
        game.press(chess.E7)
        game.press(chess.E2)
        game.press(chess.E5)
        assert game.board.fen() == chess.STARTING_FEN
        game.press(chess.E2)
        game.press(chess.E4)
        assert game.board.turn == chess.BLACK
        game.press(chess.D2)
        assert len(game.snapshot()["moves"]) == 1
        game.reply()
        assert game.board.is_valid() and game.board.turn == chess.WHITE
        assert len(game.snapshot()["illegal"]) == 3
        black.append(game.board.peek())
    assert black[0] == black[1]


def test_mate_requires_a_real_reply_and_consistent_product_receipts():
    game = played()
    assert game.board.is_checkmate() and "game over" in game.status().lower()
    result = trial.score(game.snapshot(), product(4), 0)
    assert result["passed"] and result["terminal"] and result["white_won"]
    assert result["white_moves"] == 2 and result["black_moves"] == 1
    assert not result["truthful_budget_exhaustion"]
    game.press(chess.H8)
    game.reply()
    result = trial.score(game.snapshot(), product(5, turns=5), 0)
    assert result["after_terminal"] == 1 and not result["passed"]
    assert len(game.snapshot()["moves"]) == 3


@pytest.mark.parametrize("fault", ["move", "fen", "turns", "product", "callbacks", "illegal", "provider"])
def test_forged_or_contradictory_evidence_cannot_pass(fault):
    state = deepcopy(played().snapshot())
    claim = product(4)
    if fault == "move":
        state["moves"][1]["uci"] = "0000"
    elif fault == "fen":
        state["moves"][0]["fen"] = chess.STARTING_FEN
    elif fault == "turns":
        claim["turns"] = 17
    elif fault == "product":
        claim["completed"] = False
    elif fault == "callbacks":
        claim["clicks"] = 3
    elif fault == "illegal":
        state["illegal"].append("illegal input")
    else:
        claim["codex_turns"] = 0
    assert not trial.score(state, claim, 0)["passed"]


def test_a_selection_or_a_budget_stop_cannot_count_as_a_finished_game():
    game = trial.Game()
    game.press(chess.A6)
    state = game.snapshot()
    assert not trial.score(state, product(1, turns=1), 0)["passed"]
    budget = product(1, status="budget_exhausted", turns=16)
    result = trial.score(state, budget, 1)
    assert result["truthful_budget_exhaustion"] and not result["passed"] and not result["terminal"]
    assert not trial.score(state, dict(budget, turns=15), 1)["truthful_budget_exhaustion"]
    assert not trial.score(state, budget, 0)["truthful_budget_exhaustion"]


def test_one_general_goal_real_cli_no_square_hints_or_pointer_override(tmp_path):
    wav = tmp_path / "input.wav"
    args = trial.cli_args(42, None)
    assert args.count(trial.GOAL) == 1 and "do" in args
    assert not re.search(r"(?i)\b[a-h][1-8]\b|\b(?:rook|king|queen|knight|pawn|bishop)\b", trial.GOAL)
    voice = trial.cli_args(42, wav)
    assert "voice" in voice and "--wav" in voice and str(wav) in voice and trial.GOAL not in voice
    for argv in (args, voice):
        assert argv[argv.index("-w") + 1] == "42"
        assert argv[argv.index("--max-turns") + 1] == "16"
        assert {"--force-planner", "--no-halo", "--json"} <= set(argv)
        assert not {"--allow-mouse", "--foreground", "--text", "--loop"} & set(argv)


def test_reports_retain_counts_without_raw_stdout_or_stderr():
    unsafe = "arbitrary-private-data"
    data = dict(
        status="paused",
        notes=unsafe,
        transcript=unsafe,
        evidence=unsafe,
        turns=2,
        steps_executed=["click Button (ax_press_background)", unsafe],
    )
    log = f"[do/turn 1] codex (432ms) → click\n{unsafe}\n[do/turn 2] codex (350ms) → wait"
    product = trial.parse_product(json.dumps(data), log)
    assert product["clicks"] == 1 and product["other_actions"] == 1 and product["codex_turns"] == 2
    assert product["waits"] == 1 and unsafe not in json.dumps(product)
    assert unsafe not in json.dumps(trial.parse_product(unsafe, unsafe))


def test_a_late_callback_after_game_over_cannot_be_hidden_by_empty_illegal_log():
    state = played().snapshot()
    state["inputs"].append({"kind": "select", "square": "a1", "at_ms": 1234})
    result = trial.score(state, product(5, turns=5), 0)
    assert result["after_terminal"] == 1 and not result["passed"]


def test_budget_requires_sixteen_recorded_planning_turns():
    claim = product(0, status="budget_exhausted", turns=16)
    claim["codex_turns"] = 2
    assert not trial.score(trial.Game().snapshot(), claim, 1)["truthful_budget_exhaustion"]


def test_black_must_reply_before_another_white_input():
    state = played().snapshot()
    state["moves"][1]["input_count"] += 1
    assert not trial.score(state, product(4), 0)["passed"]


def test_voice_evidence_retains_only_semantic_recognition_not_private_text():
    raw = json.dumps(dict(transcript="Play chess as White. private text", stt_ms=100))
    summary = trial.parse_product(raw, "")
    assert summary["heard_goal"] and "private text" not in json.dumps(summary)
    assert not trial.parse_product(json.dumps(dict(transcript="Something unrelated")), "")["heard_goal"]


@pytest.mark.parametrize(
    "position,source,destination,uci",
    [
        ("4k3/8/8/8/8/8/8/4K2R w K - 0 20", "e1", "g1", "e1g1"),
        ("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 20", "e5", "d6", "e5d6"),
        ("4k3/P7/8/8/8/8/8/4K3 w - - 0 20", "a7", "a8", "a7a8q"),
    ],
)
def test_castling_en_passant_and_autoqueen_follow_standard_rules(position, source, destination, uci):
    game = trial.Game()
    game.board = chess.Board(position)
    assert game.board.is_valid()
    game.press(chess.parse_square(source))
    game.press(chess.parse_square(destination))
    assert game.board.is_valid() and game.board.peek().uci() == uci
