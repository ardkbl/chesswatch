"""Live tracking and best moves in the terminal."""
from __future__ import annotations

import logging
import threading
import time
from logging.handlers import RotatingFileHandler

import chess

from .calibration import Calibration
from .capture import ScreenCapture
from .config import ROOT, Config
from .engine import Engine, Result, check_path
from .tracking import Kind, Tracker, Update
from .watcher import Timings, Watcher

log = logging.getLogger("chesswatch")
LOG_FILE = ROOT / "chesswatch.log"
HELP = """Commands (type and press Enter):
  resync w KQkq   use the position on screen; w or b to move, then castling rights or -
  flip            the board is shown from the other side
  quit            stop"""


def start_logging() -> None:
    try:
        handler = RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=1,
                                      encoding="utf-8")
    except OSError as error:
        print(f"No log is written: {error}")
        return
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.setLevel(logging.INFO)
    log.addHandler(handler)


def describe(update: Update, board: chess.Board) -> str | None:
    """One or more lines for the terminal, or None if there is nothing to say."""
    if update.kind is Kind.COVERED:
        return f"-- Waiting: {update.reason}"
    if update.kind is Kind.OUT_OF_SYNC:
        return (f"!! OUT OF SYNC: {update.reason}\n"
                "   If it does not recover by itself, type for example: resync w KQkq")
    if update.kind is Kind.UNCHANGED and not update.flipped:
        return None
    text = {Kind.UNCHANGED: "Board flipped",
            Kind.MOVES: " ".join(update.moves),
            Kind.TAKEBACK: " ".join((f"Takeback ({update.undone})", *update.moves)),
            Kind.NEW_GAME: " ".join(("New game", *update.moves)),
            Kind.RESYNCED: "Resynced"}[update.kind]
    if board.is_game_over():
        state = f"game over {board.result()}"
    else:
        state = f"{'White' if board.turn else 'Black'} to move{', check' * board.is_check()}"
    return f"{text:<14} {state}\n   {board.fen()}"


class _Session:
    """Prints what the watcher and the engine report. Each calls from its own thread."""

    def __init__(self, config: Config) -> None:
        self.tracker = Tracker()
        self._told = False              # whether the user knows that tracking is in sync
        self._printed_fen = ""          # the position whose best move was printed last
        self._stable_at = 0.0
        self.engine = Engine(str(check_path(config.engine())), config.think_ms,
                             self._on_result, lambda message: print(f"!! {message}"),
                             config.engine_options(), config.think_ahead)

    def on_change(self) -> None:
        self.engine.cancel()

    def on_update(self, update: Update, timings: Timings) -> None:
        board = self.tracker.board
        text = describe(update, board)
        if update.kind.in_sync:
            if text is None and not self._told:
                text = f"In sync\n   {board.fen()}"
            self._told = True
            self._stable_at = timings.stable_at
        else:
            self._told = False
            self._printed_fen = ""
        if text:
            print(text)
            if timings.stages and update.kind.in_sync:
                print(f"   {timings}")
        if update.kind.in_sync:
            self.engine.analyse(board, new_game=update.kind in (Kind.NEW_GAME, Kind.RESYNCED))
        else:
            self.engine.cancel()

    def _on_result(self, result: Result) -> None:
        if result.fen == self._printed_fen:
            return                      # the board only changed its highlights
        self._printed_fen = result.fen
        total = (time.perf_counter() - self._stable_at) * 1000
        log.info("BEST %s %s depth %d (engine %.0f ms, stable board to result %.0f ms)",
                 result.san, result.evaluation(), result.depth, result.engine_ms, total)
        print(f"   >> Best: {result.san}   eval {result.evaluation()}   depth {result.depth}   "
              f"(engine {result.engine_ms:.0f} ms, {total:.0f} ms after the board was stable)")


def track(calibration: Calibration, config: Config) -> None:
    start_logging()
    stop = threading.Event()
    session = _Session(config)

    def watch() -> None:
        # The capture object has to be created on the thread that uses it.
        try:
            with ScreenCapture() as capture:
                nonlocal watcher
                watcher = Watcher(lambda: capture.grab(calibration.board),
                                  calibration.recognizer(), session.tracker,
                                  config.captures_per_second, session.on_update,
                                  session.on_change)
                ready.set()
                watcher.run(stop)
        except Exception as error:      # shown to the user, details go to the log
            log.exception("tracking stopped")
            print(f"Error: tracking stopped: {error}. Press Enter to exit.")
        finally:
            stop.set()
            ready.set()

    watcher: Watcher | None = None
    ready = threading.Event()
    thread = threading.Thread(target=watch, name="watcher", daemon=True)
    thread.start()
    ready.wait()
    print("Watching the board.\n" + HELP + "\n")
    try:
        while not stop.is_set():
            words = input().split()
            if stop.is_set() or not words:
                continue
            command, details = words[0].lower(), words[1:]
            if command in ("quit", "q", "exit"):
                break
            if command == "flip" and not details:
                watcher.flip()
            elif command == "resync" and len(details) == 2 and details[0].lower() in ("w", "b"):
                watcher.resync(details[0].lower() == "w", details[1])
            else:
                print(HELP)
    except (EOFError, KeyboardInterrupt):
        pass
    stop.set()
    thread.join(timeout=2)
    session.engine.close()
    print("Stopped.")
