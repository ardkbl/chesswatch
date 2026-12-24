"""The loop that captures the board, waits for it to settle, and tracks the game."""
from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import chess
import cv2
import numpy as np

from .capture import CaptureError
from .recognition import BoardReading, Recognizer
from .tracking import Kind, ResyncError, Tracker, Update

log = logging.getLogger("chesswatch")

PROBLEM_DELAY = 1.0     # seconds a problem must last before it is reported, so that
                        # dragging a piece or a passing window does not raise alarms
CONFIRM_DELAY = 1.0     # seconds before a move is accepted without its highlight
RETRY_DELAY = 1.0       # seconds between attempts while the screen cannot be captured
MOVING_LIMIT = 2.0      # seconds without a still picture before reading it anyway


def differs(a: np.ndarray, b: np.ndarray) -> bool:
    """True if two frames show a visible difference."""
    return a.shape != b.shape or cv2.norm(a, b, cv2.NORM_INF) > 8


@dataclass
class Timings:
    """Milliseconds spent in each stage."""
    stages: dict[str, float] = field(default_factory=dict)
    stable_at: float = 0.0      # clock time when the board was seen to be stable

    def __str__(self) -> str:
        return ", ".join(f"{name} {ms:.0f} ms" for name, ms in self.stages.items())


class Watcher:
    """Runs on its own thread. Both callbacks are called on that thread.

    on_change() fires the moment anything on the board moves.
    on_update(update, timings) fires when a stable board has been understood.
    """

    def __init__(self, grab: Callable[[], np.ndarray], recognizer: Recognizer, tracker: Tracker,
                 captures_per_second: int, on_update: Callable[[Update, Timings], None],
                 on_change: Callable[[], None] = lambda: None,
                 clock: Callable[[], float] = time.perf_counter) -> None:
        self._grab, self._recognizer, self.tracker = grab, recognizer, tracker
        self._interval = 1 / captures_per_second
        self._on_update, self._on_change, self._clock = on_update, on_change, clock
        self._frame: np.ndarray | None = None
        self._settled = False
        self._changed_at = 0.0      # when the last difference was seen
        self._moving_since = 0.0    # when the picture stopped being still, or was last read
        self._reading: BoardReading | None = None
        self.picture: tuple[np.ndarray, float] | None = None    # the last one and its time
        self._problem: tuple[Update, Timings] | None = None     # not reported yet
        self._unconfirmed: Timings | None = None                # a move that may be a drag
        self._capture_broken = False
        self._reported: Kind | None = None                      # what the user was told
        self._commands: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()

    @property
    def reading(self) -> BoardReading | None:
        """What was last seen on the board."""
        return self._reading

    @property
    def white_at_bottom(self) -> bool:
        return self._recognizer.white_at_bottom

    # These two may be called from any thread. They take effect in the loop.
    def resync(self, turn: chess.Color, castling: str, shown: BoardReading | None = None) -> None:
        """shown is the board the user was looking at when choosing, if any."""
        self._commands.put(lambda: self._resync(turn, castling, shown))

    def flip(self) -> None:
        self._commands.put(self._flip)

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            started = self._clock()
            while not self._commands.empty():
                self._commands.get()()
            try:
                self.step()
            except CaptureError as error:
                self._capture_failed(error)
                stop.wait(RETRY_DELAY)
            else:
                stop.wait(max(0.0, self._interval - (self._clock() - started)))

    def step(self) -> None:
        """Capture one frame and act on it."""
        started = self._clock()
        frame = self._grab()
        now = self._clock()
        self.picture = frame, time.time()
        if self._capture_broken:
            log.info("capture works again")
            self._capture_broken, self._reported = False, None
        if self._frame is None or differs(frame, self._frame):
            if self._settled or self._frame is None:
                self._moving_since = now
                self._on_change()
            self._frame, self._settled, self._changed_at = frame, False, now
            self._problem = self._unconfirmed = None
            if now - self._moving_since >= MOVING_LIMIT:
                # Something keeps moving, such as a video or another window. Look anyway,
                # so that the user is told about it. A wrong reading does no harm here,
                # because only legal moves are accepted.
                self._moving_since = now
                self._understand(frame, Timings({"capture": (now - started) * 1000}, now))
                self._report_problem()
            return
        if self._settled:
            if self._problem and now - self._problem[1].stable_at >= PROBLEM_DELAY:
                self._report_problem()
            if self._unconfirmed and now - self._unconfirmed.stable_at >= CONFIRM_DELAY:
                self._understand(frame, Timings(stable_at=now), lasting=True)
            return
        # Two equal frames in a row: nothing is moving any more.
        self._settled = True
        timings = Timings({"capture": (now - started) * 1000,
                           "settle": (now - self._changed_at) * 1000}, stable_at=now)
        self._understand(frame, timings)

    def _capture_failed(self, error: CaptureError) -> None:
        if self._capture_broken:
            return
        log.warning("capture failed: %s", error)
        self._capture_broken = True
        self._frame, self._settled, self._problem, self._unconfirmed = None, False, None, None
        self._on_change()
        self._on_update(Update(Kind.COVERED, reason="The screen cannot be captured. Is the PC "
                               "locked? This goes on by itself."), Timings())

    def _understand(self, frame: np.ndarray, timings: Timings, lasting: bool = False) -> None:
        self._unconfirmed = None
        started = self._clock()
        self._reading = self._recognizer.read(frame)
        read = self._clock()
        update = self.tracker.observe(self._reading, lasting)
        timings.stages["recognise"] = (read - started) * 1000
        timings.stages["track"] = (self._clock() - read) * 1000
        if update.flipped:
            self._turn_recognizer()
        log.info("%s %s (%s)", update.kind.name, " ".join(update.moves) or update.reason, timings)
        if update.kind is Kind.OUT_OF_SYNC:
            log.info("  seen %s, highlighted: %s, expected %s", self._reading.placement(),
                     " ".join(chess.square_name(s) for s in sorted(self._reading.tinted)) or "-",
                     self.tracker.board.fen())
        if update.kind.in_sync:
            self._problem = self._reported = None
            self._on_update(update, timings)
        elif update.kind is Kind.UNCONFIRMED:
            self._unconfirmed = timings
        else:
            self._problem = (update, timings)

    def _report_problem(self) -> None:
        """Pass on the current problem, unless the user already knows about it."""
        problem, self._problem = self._problem, None
        if problem and problem[0].kind is not self._reported:
            self._reported = problem[0].kind
            self._on_update(*problem)

    def _turn_recognizer(self) -> None:
        self._recognizer.white_at_bottom = not self._recognizer.white_at_bottom
        self._reading = self._reading.rotated() if self._reading else None

    def _flip(self) -> None:
        self._turn_recognizer()
        if self._reading and self._settled:
            self._understand(self._frame, Timings(stable_at=self._clock()))

    def _resync(self, turn: chess.Color, castling: str, shown: BoardReading | None) -> None:
        timings = Timings(stable_at=self._clock())
        self._problem = self._unconfirmed = None
        try:
            if self._reading is None or not self._settled:
                raise ResyncError("The board is still moving. Try again in a moment.")
            if shown and shown.symbols != self._reading.symbols:
                raise ResyncError("The board changed while you were choosing. Try again.")
            update = self.tracker.resync(self._reading, turn, castling)
        except ResyncError as error:
            update = Update(Kind.OUT_OF_SYNC, reason=str(error))
        self._reported = None if update.kind.in_sync else update.kind
        log.info("resync: %s %s", update.kind.name, update.reason)
        self._on_update(update, timings)
