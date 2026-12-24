"""Connects the watcher and the engine, on their own threads, to the windows."""
from __future__ import annotations

import ctypes
import logging
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import chess
import numpy as np
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMessageBox

from .calibration import Calibration
from .capture import ScreenCapture
from .config import Config, ConfigError
from .config import load as load_config
from .engine import Engine, EngineError, check_path, probe
from .recognition import BoardReading
from .tracking import Kind, Tracker, Update
from .watcher import Timings, Watcher

log = logging.getLogger("chesswatch")


@dataclass(frozen=True)
class Seen:
    """What the watcher understood, ready to be passed to the UI thread."""
    update: Update
    board: chess.Board
    white_at_bottom: bool
    reading: BoardReading | None
    timings: Timings


def _open_engine(config: Config, on_result: Callable, on_error: Callable) -> Engine:
    return Engine(str(check_path(config.engine())), config.think_ms, on_result, on_error,
                  config.engine_options(), config.think_ahead, config.top_moves)


class Controller(QObject):
    """Runs one watching session at a time.

    Everything slow happens on the session's own threads. The signals arrive on the UI
    thread, in the order in which things happened.
    """
    started = pyqtSignal()
    stopped = pyqtSignal()
    failed = pyqtSignal(str)            # the session ended because of a problem
    engine_problem = pyqtSignal(str)
    engine_ready = pyqtSignal(object)           # EngineInfo of the running engine
    engine_checked = pyqtSignal(object, object, str)    # path, EngineInfo or None, problem
    changed = pyqtSignal()              # something on the board moved
    updated = pyqtSignal(object)        # Seen
    answered = pyqtSignal(object)       # engine.Result

    def __init__(self, open_capture=ScreenCapture, open_engine=_open_engine) -> None:
        super().__init__()
        self._open_capture, self._open_engine = open_capture, open_engine
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._watcher: Watcher | None = None
        self._engine: Engine | None = None
        self._config = Config()
        self._picture: tuple[np.ndarray, float] | None = None   # from the last session

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, calibration: Calibration, config: Config) -> None:
        self._stop = threading.Event()
        self._config = config           # shared with the window, so changes apply at once
        self._thread = threading.Thread(target=self._run, args=(calibration, config, self._stop),
                                        name="watcher", daemon=True)
        self._thread.start()

    def check_engine(self, path: Path) -> None:
        """Find out whether a program is a usable engine. engine_checked follows."""
        def work() -> None:
            try:
                info, problem = probe(str(check_path(path))), ""
            except EngineError as error:
                info, problem = None, str(error)
            self.engine_checked.emit(path, info, problem)
        threading.Thread(target=work, name="engine check", daemon=True).start()

    def stop(self) -> None:
        """Ask the session to end. The stopped signal follows."""
        self._stop.set()

    def wait(self, seconds: float) -> None:
        if self._thread:
            self._thread.join(seconds)

    @property
    def reading(self) -> BoardReading | None:
        """What is on the board right now, also while out of sync."""
        watcher = self._watcher
        return watcher.reading if watcher else None

    @property
    def picture(self) -> tuple[np.ndarray, float] | None:
        """The last screenshot of the board and when it was taken, also after stopping."""
        watcher = self._watcher
        return watcher.picture if watcher else self._picture

    def resync(self, turn: chess.Color, castling: str, shown: BoardReading) -> None:
        if self._watcher:
            self._watcher.resync(turn, castling, shown)

    def flip(self) -> None:
        if self._watcher:
            self._watcher.flip()

    def set_thinking(self, config: Config, board: chess.Board | None) -> None:
        """Change how long the engine thinks and analyse the current position again."""
        engine = self._engine
        if engine:
            engine.set_thinking(config.think_ms, config.think_ahead, config.top_moves)
            if board:
                engine.analyse(board, loss=self._loss(board))

    def analyse_again(self, board: chess.Board | None) -> None:
        """Answer the current position again after a change of the accuracy or the side."""
        if self._engine and board:
            self._engine.analyse(board, loss=self._loss(board))

    def _loss(self, board: chess.Board) -> int | None:
        engine, watcher = self._engine, self._watcher
        if engine is None or watcher is None or not engine.info.rates_moves:
            return None
        return self._config.loss(board.turn, watcher.white_at_bottom)

    def _run(self, calibration: Calibration, config: Config, stop: threading.Event) -> None:
        engine = None
        try:
            engine = self._open_engine(config, self.answered.emit, self.engine_problem.emit)
            self.engine_ready.emit(engine.info)
            tracker = Tracker()

            def on_change() -> None:
                engine.cancel()
                self.changed.emit()

            def on_update(update: Update, timings: Timings) -> None:
                self.updated.emit(Seen(update, tracker.board.copy(), watcher.white_at_bottom,
                                       watcher.reading, timings))
                if update.kind.in_sync:
                    engine.analyse(tracker.board,
                                   new_game=update.kind in (Kind.NEW_GAME, Kind.RESYNCED),
                                   loss=self._loss(tracker.board))
                else:
                    engine.cancel()

            with self._open_capture() as capture:
                watcher = Watcher(lambda: capture.grab(calibration.board),
                                  calibration.recognizer(), tracker, config.captures_per_second,
                                  on_update, on_change)
                self._watcher, self._engine = watcher, engine
                self.started.emit()
                watcher.run(stop)
        except Exception as error:      # shown in the window, details go to the log
            log.exception("watching stopped")
            self.failed.emit(str(error))
        finally:
            self._picture = self.picture
            self._watcher = self._engine = None
            if engine:
                engine.close()
            self.stopped.emit()


def run_app() -> int:
    from .console import start_logging
    from .ui import ControlWindow
    start_logging()
    if sys.platform == "win32":
        # Otherwise the taskbar groups the window under Python and shows Python's icon.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Chesswatch")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Chesswatch")
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("icon.ico"))))
    # The control window is hidden while calibrating, which must not end the app.
    app.setQuitOnLastWindowClosed(False)
    try:
        config = load_config()
    except (ConfigError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        QMessageBox.critical(None, "Chesswatch", str(error))
        return 1
    window = ControlWindow(config, Controller())

    def unexpected(kind, error, trace) -> None:
        log.critical("unexpected error", exc_info=(kind, error, trace))
        sys.__excepthook__(kind, error, trace)
        window.show_unexpected(error)

    sys.excepthook = unexpected         # PyQt would end the program without a word
    window.closed.connect(app.quit)
    window.show()
    return app.exec()
