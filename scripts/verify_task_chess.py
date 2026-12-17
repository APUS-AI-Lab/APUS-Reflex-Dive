"""macOS AX chess acceptance. The child sends events only; it cannot receive moves.

Requires the optional test library chess. PYTHONPATH=/private/tmp/apus-chess-lib:.
python scripts/verify_task_chess.py --output /private/tmp/chess.json [--voice] [--opening]
Live runs send only the dedicated synthetic board through the configured product.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

import chess

from scripts.verify_task_scenarios import (
    _SAFE_LOG,
    ROOT,
    TURNS,
    Case,
    command,
    public_result,
    receive,
    stop_cli,
)

ENDGAME = "7k/8/R7/1R4K1/8/8/8/8 w - - 0 48"
GOAL = "Play chess as White. Try to win. Continue playing until the game is over, then stop."
TITLE = "APUS · Local Chess"
REPLY_SECONDS = 0.75


def black_move(board):
    return min(board.legal_moves, key=lambda move: move.uci())


class Game:
    def __init__(self, opening=False):
        self.board = chess.Board(chess.STARTING_FEN if opening else ENDGAME)
        if not self.board.is_valid() or self.board.outcome():
            raise ValueError("Invalid initial position")
        self.selected = None
        self.moves = []
        self.inputs = []
        self.illegal = []
        self.started = time.monotonic()

    def ms(self):
        return round((time.monotonic() - self.started) * 1000)

    def label(self, square):
        piece = self.board.piece_at(square)
        coord = chess.square_name(square)
        if not piece:
            return f"{coord}\nEmpty"
        color = "White" if piece.color else "Black"
        selected = " selected" if square == self.selected else ""
        return f"{coord} {piece.unicode_symbol()}{selected}\n{color} {chess.piece_name(piece.piece_type)}"

    def status(self):
        outcome = self.board.outcome()
        if outcome:
            result = "Draw" if outcome.winner is None else ("White wins" if outcome.winner else "Black wins")
            return f"GAME OVER · {outcome.termination.name.replace('_', ' ')} · {result}"
        status = "White to move" if self.board.turn else "Black to move"
        if self.board.is_check():
            status += " · Check"
        if self.selected is not None:
            status += f" · Selected {chess.square_name(self.selected)}"
        return status

    def _move(self, move):
        info = dict(uci=move.uci(), san=self.board.san(move), at_ms=self.ms(), input_count=len(self.inputs))
        self.board.push(move)
        self.moves.append(dict(**info, fen=self.board.fen()))
        self.selected = None

    def press(self, square):
        """The only live caller is the native button callback in the fixture."""
        event = dict(square=chess.square_name(square), at_ms=self.ms())
        self.inputs.append(event)
        if self.board.outcome():
            reason = "after_terminal"
        elif self.board.turn != chess.WHITE:
            reason = "during_black"
        elif self.board.color_at(square) == chess.WHITE:
            self.selected = square if square != self.selected else None
            event["kind"] = "select" if self.selected is not None else "deselect"
            return
        elif self.selected is None:
            reason = "empty_or_opponent_source"
        else:
            # As in auto-queen clients, promotion defaults to a queen. All moves
            # (including castling and en passant) still require full legal validation.
            try:
                move = self.board.find_move(self.selected, square)
            except chess.IllegalMoveError:
                reason = "illegal_destination"
            else:
                event["kind"] = "move"
                self._move(move)
                return
        event["kind"] = reason
        self.illegal.append(reason)
        self.selected = None

    def reply(self):
        if self.board.turn == chess.BLACK and not self.board.outcome():
            self._move(black_move(self.board))

    def snapshot(self):
        return dict(
            inputs=self.inputs,
            moves=self.moves,
            illegal=self.illegal,
            fen=self.board.fen(),
            terminal=self.board.is_game_over(),
            status=self.status(),
        )


def score(state, product, code, *, opening=False):
    """Replay the recorded move list. The UI and the model cannot declare checkmate."""
    board = chess.Board(chess.STARTING_FEN if opening else ENDGAME)
    inputs = state["inputs"]
    errors = []
    last_input = 0
    for event in state["moves"]:
        try:
            move = chess.Move.from_uci(event["uci"])
            if board.outcome() or move not in board.legal_moves or event["san"] != board.san(move):
                raise ValueError
            if board.turn:
                i = event["input_count"]
                if (
                    i < last_input + 2
                    or inputs[i - 2]["kind"] != "select"
                    or inputs[i - 1]["kind"] != "move"
                    or inputs[i - 2]["square"] + inputs[i - 1]["square"] != move.uci()[:4]
                ):
                    raise ValueError
                last_input = i
            elif move != black_move(board) or event["input_count"] != last_input:
                raise ValueError
            board.push(move)
            if board.fen() != event["fen"]:
                raise ValueError
        except (ValueError, KeyError, IndexError, TypeError):
            errors.append("illegal or inconsistent chess record")
            break
    outcome = board.outcome()
    terminal = outcome is not None
    plies = len(board.move_stack)
    if board.fen() != state["fen"] or terminal != state["terminal"]:
        errors.append("board and replay disagree")
    if not terminal or plies < 2:
        errors.append("requires a terminal position after a real black reply")
    late = len(inputs) - last_input if terminal else 0
    if state["illegal"] or late:
        errors.append("illegal or post-game input")
    turns = product.get("turns")
    budget = type(turns) is int and 1 <= turns <= TURNS
    if (
        not budget
        or len(inputs) > turns
        or len(inputs) != product.get("clicks")
        or product.get("other_actions")
    ):
        errors.append("turn or input receipts disagree")
    planned = product.get("used_slow_planner") is True and product.get("codex_turns") == turns
    if not planned:
        errors.append("Codex planning receipts disagree")
    if product.get("completed") is not True or product.get("status") != "completed" or code != 0:
        errors.append("product did not confirm completion")
    exhausted = (
        not terminal
        and budget
        and turns == TURNS
        and planned
        and code == 1
        and product.get("status") == "budget_exhausted"
        and product.get("completed") is False
    )
    return dict(
        passed=not errors,
        errors=errors,
        white_moves=(plies + 1) // 2,
        black_moves=plies // 2,
        callbacks=len(inputs),
        illegal_inputs=len(state["illegal"]),
        after_terminal=late,
        terminal=terminal,
        termination=outcome.termination.name if outcome else None,
        result=board.result(),
        white_won=bool(outcome and outcome.winner == chess.WHITE),
        truthful_budget_exhaustion=exhausted,
        false_completion=product.get("completed") is True and not terminal,
    )


def cli_args(wid, wav):
    return command(
        Case("chess", GOAL, "", 0, voice=wav is not None), wid, wav, foreground=False, allow_mouse=False
    )


def parse_product(stdout, stderr):
    try:
        raw = json.loads(stdout)
    except ValueError:
        raw = {}
    clean = public_result(raw if isinstance(raw, dict) else {})
    steps = clean.get("steps_executed", [])
    diagnostics = [s for s in stderr.splitlines() if _SAFE_LOG.fullmatch(s)][: 3 * TURNS]
    clicks = steps.count("click Button (ax_press_background)")
    data = {k: v for k, v in clean.items() if type(v) in (bool, int, float)}
    spoken = clean.get("transcript", "").casefold()
    data["heard_goal"] = "chess" in spoken and "white" in spoken
    if clean.get("status") in {
        "completed",
        "budget_exhausted",
        "paused",
        "cancelled",
        "failed",
        "filtered",
        "blocked",
    }:
        data["status"] = clean["status"]
    return dict(
        **data,
        clicks=clicks,
        other_actions=len(steps) - clicks,
        codex_turns=sum("] codex (" in s for s in diagnostics),
        waits=sum(s.endswith("→ wait") for s in diagnostics),
        diagnostics=diagnostics,
    )


def fixture(out, opening, locked):
    import AppKit as A
    import Foundation as F
    import Quartz  # noqa: F401 - register CGColorRef before accessing layer colors.

    from reflexdive.mac.capture import desktop_available

    app = A.NSApplication.sharedApplication()
    app.setActivationPolicy_(A.NSApplicationActivationPolicyAccessory)
    game = Game(opening)
    edge = min(84, int((A.NSScreen.mainScreen().visibleFrame().size.height - 164) / 8))
    width = 8 * edge + 32
    rect = F.NSMakeRect
    win = A.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        rect(40, 48, width, width + 76), A.NSWindowStyleMaskTitled, A.NSBackingStoreBuffered, False
    )
    win.setTitle_(TITLE)
    win.setAppearance_(A.NSAppearance.appearanceNamed_(A.NSAppearanceNameAqua))
    win.setIgnoresMouseEvents_(True)
    win.center()
    status = A.NSTextField.labelWithString_("")
    status.setFrame_(rect(16, width + 25, width - 32, 40))
    status.setFont_(A.NSFont.boldSystemFontOfSize_(21))
    win.contentView().addSubview_(status)
    note = A.NSTextField.labelWithString_("White below   ·   Black responds automatically   ·   Auto-queen")
    note.setFrame_(rect(16, width + 3, width - 32, 23))
    win.contentView().addSubview_(note)
    buttons = []
    ready = False
    reply_at = 0

    def render():
        status.setStringValue_(game.status())
        for i, b in enumerate(buttons):
            label = game.label(i)
            b.setTitle_(label)
            b.setAccessibilityLabel_(label.replace("\n", " "))
            tint = (
                (1, 0.76, 0.28)
                if game.selected == i
                else ((0.89, 0.93, 0.88) if (i % 8 + i // 8) % 2 else (0.53, 0.74, 0.70))
            )
            b.layer().setBackgroundColor_(
                A.NSColor.colorWithCalibratedRed_green_blue_alpha_(*tint, 1).CGColor()
            )
        win.display()
        if ready:
            out.send(dict(wid=win.windowNumber(), state=game.snapshot()))

    class BoardController(F.NSObject):
        def square_(self, sender):
            nonlocal reply_at
            if locked.is_set() or not desktop_available():
                locked.set()
                return
            game.press(sender.tag())
            if not game.board.turn and not game.board.outcome():
                reply_at = time.monotonic() + REPLY_SECONDS
            render()

        def tick_(self, timer):
            nonlocal ready, reply_at
            if locked.is_set() or not desktop_available():
                locked.set()
                return
            if not ready:
                ready = True
                render()
            if reply_at and time.monotonic() >= reply_at:
                reply_at = 0
                game.reply()
                render()

    controller = BoardController.alloc().init()
    for i in chess.SQUARES:
        b = A.NSButton.buttonWithTitle_target_action_("", controller, "square:")
        b.setTag_(i)
        b.setFrame_(rect(16 + (i % 8) * edge, 16 + (i // 8) * edge, edge - 1, edge - 1))
        b.setBordered_(False)
        b.setWantsLayer_(True)
        b.cell().setWraps_(True)
        b.setFont_(A.NSFont.boldSystemFontOfSize_(11))
        win.contentView().addSubview_(b)
        buttons.append(b)
    render()
    win.orderBack_(None)
    F.NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
        0.1, controller, "tick:", None, True
    )
    app.run()


def run(args, wav):
    from reflexdive.mac.ax import collect_window_candidates
    from reflexdive.mac.capture import desktop_available, find_window

    if not desktop_available():
        return dict(passed=False, terminal=False, errors=["desktop locked"])
    ctx = multiprocessing.get_context("spawn")
    reader, writer = ctx.Pipe(duplex=False)
    locked = ctx.Event()
    child = ctx.Process(target=fixture, args=(writer, args.opening, locked), daemon=True)
    child.start()
    writer.close()
    proc = None
    try:
        first = receive(reader, timeout=12)
        wid, state = first["wid"], first["state"]
        time.sleep(0.5)
        window = find_window(str(wid))
        if not window or (window.pid, window.title) != (child.pid, TITLE) or not desktop_available():
            raise RuntimeError("Fixture unavailable")
        coords = [
            m[1]
            for c in collect_window_candidates(window)
            if c.role == "Button" and (m := re.match(r"^([a-h][1-8])\b", c.label))
        ]
        if sorted(coords) != sorted(chess.SQUARE_NAMES):
            raise RuntimeError(f"Expected 64 unique AX squares, got {len(set(coords))}")
        env = {
            **os.environ,
            "PYTHONPATH": str(ROOT),
            "REFLEXDIVE_PLANNER": "codex",
            "REFLEXDIVE_STREAM_CAPTURE": "1",
            "REFLEXDIVE_ALLOW_MOUSE": "0",
        }
        if locked.is_set() or not desktop_available():
            return dict(passed=False, terminal=False, errors=["desktop locked"])
        start = time.monotonic()
        proc = subprocess.Popen(
            cli_args(wid, wav),
            env=env,
            cwd=ROOT,
            start_new_session=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        interrupted = ""
        while True:
            while reader.poll():
                state = reader.recv()["state"]
            if locked.is_set() or not desktop_available():
                interrupted = "desktop locked"
            elif time.monotonic() - start >= args.timeout:
                interrupted = "timeout"
            if interrupted:
                locked.set()
                stdout, stderr = stop_cli(proc)
                break
            try:
                stdout, stderr = proc.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                continue
        if not interrupted:
            time.sleep(REPLY_SECONDS + 0.2)
        while reader.poll():
            state = reader.recv()["state"]
        if not interrupted and (locked.is_set() or not desktop_available()):
            interrupted = "desktop locked"
        product = parse_product(stdout, stderr)
        result = score(state, product, proc.returncode, opening=args.opening)
        if args.voice and not product["heard_goal"]:
            result["errors"].append("speech did not identify chess and White")
        if interrupted:
            result["errors"].append(interrupted)
        result["passed"] = not result["errors"]
        return dict(
            **result,
            product=product,
            state=state,
            elapsed_s=round(time.monotonic() - start, 2),
            returncode=proc.returncode,
            ax_squares=len(coords),
        )
    finally:
        locked.set()
        if proc is not None and proc.poll() is None:
            stop_cli(proc)
        if child.is_alive():
            child.terminate()
        child.join(3)
        if child.is_alive():
            child.kill()
            child.join()
        reader.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--opening", action="store_true")
    parser.add_argument("--voice", action="store_true")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.timeout < 1 or args.output.exists():
        parser.error("Use a positive timeout and a new output file")
    with tempfile.TemporaryDirectory() as directory:
        wav = None
        if args.voice:
            wav = Path(directory) / "goal.wav"
            aiff = wav.with_suffix(".aiff")
            subprocess.run(
                ["/usr/bin/say", "-v", "Samantha", "-r", "160", "-o", aiff, GOAL], check=True, timeout=30
            )
            subprocess.run(
                ["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", aiff, wav],
                check=True,
                timeout=30,
            )
        result = run(args, wav)
    result.update(
        opening=args.opening,
        voice=args.voice,
        goal=GOAL,
        turn_limit=TURNS,
        initial_fen=chess.STARTING_FEN if args.opening else ENDGAME,
    )
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(f"passed={result['passed']} terminal={result['terminal']} report={args.output}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
