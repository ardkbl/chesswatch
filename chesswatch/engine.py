"""Finds the best move with any UCI chess engine, in one process that stays open."""
from __future__ import annotations

import logging
import math
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

import chess
import chess.engine

from .accuracy import choose_weak

log = logging.getLogger("chesswatch")

DOWNLOAD = "https://stockfishchess.org/download/"
HELP = (f"Any chess engine that supports UCI works, for example the free Stockfish: {DOWNLOAD}")
AHEAD_SECONDS = 30      # longest time to keep thinking about one position
TOP_MOVES = 3           # how many good moves to compare
_MIN_DEPTH = 10         # comparisons shallower than this are not worth showing


def describe(score: chess.engine.Score) -> str:
    """In pawns, positive if White is better. M3: White mates in 3, -M3: Black does."""
    if score.is_mate():
        return f"{'-' if score < chess.engine.Cp(0) else ''}M{abs(score.mate())}"
    return f"{score.score() / 100:+.2f}"


class EngineError(Exception):
    """The chess engine is missing or does not work."""


@dataclass(frozen=True)
class Weak:
    """A move that is worse than the best one on purpose."""
    move: chess.Move
    san: str
    loss: int                   # centipawns worse than the best move
    wanted: int                 # the loss that was asked for


@dataclass(frozen=True)
class Line:
    """One of the best moves, and how the game could go on."""
    move: chess.Move
    san: str
    score: chess.engine.Score   # from White's point of view
    depth: int
    reply: str = ""

    def evaluation(self) -> str:
        return describe(self.score)


@dataclass(frozen=True)
class _Job:
    board: chess.Board
    number: int
    game: object
    loss: int | None            # centipawns to give away, if any


@dataclass(frozen=True)
class Result:
    fen: str                    # the position this belongs to
    move: chess.Move
    san: str
    score: chess.engine.Score   # from White's point of view
    depth: int
    engine_ms: float
    ahead: bool = False         # found later, by thinking on after the first answer
    weak: Weak | None = None    # only if it was asked for
    lines: tuple[Line, ...] = ()    # the best moves, this one first. They come later.

    def evaluation(self) -> str:
        return describe(self.score)

    def white_share(self) -> float:
        """White's winning chances from 0 to 1, for the meter.

        One pawn matters a lot in an equal game and little in a won one, so the score is
        bent into a curve. The constant is the one Lichess derived from real games.
        """
        if self.score.is_mate():
            return 0.0 if self.score < chess.engine.Cp(0) else 1.0
        return 1 / (1 + math.exp(-0.00368208 * self.score.score()))


def check_path(path: Path | None) -> Path:
    """Return the path if there is a file, or explain what to do."""
    if path is None:
        problem = "No chess engine is selected."
    elif not path.is_file():
        problem = f"The chess engine was not found at {path}."
    else:
        return path
    raise EngineError(f"{problem} Click \"Choose…\" in the app, or set engine_path in "
                      f"config.json. {HELP}")


def _start(command: str | list[str], options: dict[str, int],
           timeout: float = 10.0) -> chess.engine.SimpleEngine:
    """Open an engine and set the options it knows."""
    # A low priority keeps the PC responsive although engines use many cores.
    flags = (subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
             if sys.platform == "win32" else 0)
    # Some engines look for their files in the current folder.
    folder = str(Path(command).parent) if isinstance(command, str) else None
    process = None
    try:
        process = chess.engine.SimpleEngine.popen_uci(command, timeout=timeout,
                                                      creationflags=flags, cwd=folder)
        settings = {}
        for name, value in options.items():
            if name in process.options:
                highest = process.options[name].max
                settings[name] = value if highest is None else min(value, highest)
        process.configure(settings)
        return process
    except (OSError, chess.engine.EngineError, TimeoutError) as error:
        if process:
            process.close()
        raise EngineError(f"This program could not be started as a chess engine "
                          f"({str(error) or 'it did not answer'}). {HELP}") from error


@dataclass(frozen=True)
class EngineInfo:
    name: str
    rates_moves: bool           # can compare moves, which a lower accuracy needs


def _describe(process: chess.engine.SimpleEngine) -> EngineInfo:
    return EngineInfo(process.id.get("name", "Unnamed engine"), "MultiPV" in process.options)


def probe(command: str | list[str], timeout: float = 10.0) -> EngineInfo:
    """Check that a program really is a chess engine, by letting it find one move."""
    process = _start(command, {}, timeout)
    try:
        board = chess.Board()
        info = process.analyse(board, chess.engine.Limit(time=0.1))
        if "score" not in info:
            raise EngineError("This engine does not report an evaluation, so it cannot be used.")
        return _describe(process)
    except (chess.engine.EngineError, TimeoutError) as error:
        raise EngineError(f"This engine started but found no move "
                          f"({str(error) or 'it did not answer'}).") from error
    finally:
        process.close()


class Engine:
    """Analyses the newest position only, on its own thread.

    analyse() and cancel() return at once and can be called from any thread. Every call
    makes earlier requests outdated: their search is stopped and their result dropped.
    on_result and on_error are called on the engine's thread.

    With think_ahead, the engine goes on after its first answer until the position changes.
    on_result is then called again for every deeper result. The first answer after the next
    move is not measurably deeper because of it.

    With top_moves, the best few moves are compared after the first answer. Doing it at the
    same time would cost the first answer about three levels of depth.
    """

    def __init__(self, command: str | list[str], think_ms: int,
                 on_result: Callable[[Result], None],
                 on_error: Callable[[str], None] = lambda message: None,
                 options: dict[str, int] | None = None, think_ahead: bool = False,
                 top_moves: bool = False) -> None:
        self._command, self._think_ms, self._options = command, think_ms, options or {}
        self._think_ahead, self._top_moves = think_ahead, top_moves
        self._on_result, self._on_error = on_result, on_error
        self._changed = threading.Condition()
        self._request: _Job | None = None
        self._number = 0                # goes up with every analyse() and cancel()
        self._search: chess.engine.SimpleAnalysisResult | None = None
        self._closing = False
        self._game = object()           # a new one tells the engine to forget the old game
        self._last: Result | None = None
        self._finished_fen = ""         # the position that needs no more thinking ahead
        self._process = _start(command, self._options)      # errors here reach the caller
        self.info = _describe(self._process)
        self._thread = threading.Thread(target=self._work, name="engine", daemon=True)
        self._thread.start()

    def analyse(self, board: chess.Board, new_game: bool = False,
                loss: int | None = None) -> None:
        """loss also asks for a weak move that gives away about that many centipawns."""
        with self._changed:
            if new_game:
                self._game = object()
            self._replace(_Job(board.copy(), self._number + 1, self._game, loss))

    def set_thinking(self, think_ms: int, think_ahead: bool, top_moves: bool) -> None:
        """Takes effect with the next analyse(), also for the same position."""
        with self._changed:
            self._think_ms, self._think_ahead = think_ms, think_ahead
            self._top_moves = top_moves
            self._last, self._finished_fen = None, ""

    def cancel(self) -> None:
        with self._changed:
            self._replace(None)

    def close(self) -> None:
        with self._changed:
            self._closing = True
            self._replace(None)
        self._thread.join(timeout=5)
        self._process.close()

    def _replace(self, request: _Job | None) -> None:
        self._number += 1
        self._request = request
        if self._search is not None:
            try:
                self._search.stop()
            except chess.engine.EngineError:
                pass                    # it is already gone, the thread will notice
        self._changed.notify()

    def _work(self) -> None:
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._closing or self._request is not None)
                if self._closing:
                    return
                job, self._request = self._request, None
            if job.board.is_game_over():
                continue
            try:
                self._answer(job)
            except chess.engine.EngineTerminatedError:
                self._restart(job)
            except chess.engine.EngineError as error:
                log.error("engine: %s", error)
                self._on_error(f"The chess engine reported a problem: {error}")

    def _answer(self, job: _Job) -> None:
        result = self._last
        known = (result is not None and result.fen == job.board.fen()
                 and (result.weak.wanted if result.weak else None) == job.loss)
        if not known:
            self._finished_fen = ""     # this may be the same position with another wish
            result = self._think(job)
        # Else only a highlight changed, and the answer is already known.
        if result and self._publish(result, job.number):
            compare = self._top_moves and job.loss is None and self.info.rates_moves
            if compare or self._think_ahead:
                self._go_deeper(job, result, TOP_MOVES if compare else 1)

    def _publish(self, result: Result, number: int) -> bool:
        """Pass a result on, unless it has become outdated."""
        with self._changed:
            if number != self._number:
                return False
            self._last = result
        self._on_result(result)
        return True

    @contextmanager
    def _searching(self, job: _Job, seconds: float,
                   moves: int | None = None) -> Iterator[chess.engine.SimpleAnalysisResult]:
        """Start a search that analyse() and cancel() can stop. moves > 1 rates several."""
        search = self._process.analysis(job.board, chess.engine.Limit(time=seconds),
                                        multipv=moves, game=job.game)
        with self._changed:
            self._search = search
            if job.number != self._number:
                search.stop()
        try:
            yield search
        finally:
            with self._changed:
                self._search = None

    def _think(self, job: _Job) -> Result | None:
        """The first answer. None if the position became outdated on the way."""
        started, board = time.perf_counter(), job.board
        # A weak move can only be chosen by looking at every move.
        weaken = job.loss is not None and self.info.rates_moves
        moves = board.legal_moves.count() if weaken else None
        with self._searching(job, self._think_ms / 1000, moves) as search:
            best = search.wait()
        elapsed = (time.perf_counter() - started) * 1000
        if job.number != self._number:
            log.info("engine: dropped an outdated search after %.0f ms", elapsed)
            return None
        info = search.multipv[0] if search.multipv else {}
        if best.move is None or "score" not in info:
            raise chess.engine.EngineError("no move was returned")
        return Result(board.fen(), best.move, board.san(best.move), info["score"].white(),
                      info.get("depth", 0), elapsed,
                      weak=self._weak(job, search.multipv) if weaken else None)

    @staticmethod
    def _weak(job: _Job, infos: list[chess.engine.InfoDict]) -> Weak:
        rated = []
        for info in infos:
            if info.get("pv") and "score" in info:
                score = info["score"].relative
                mated = score.is_mate() and score < chess.engine.Cp(0)
                rated.append((info["pv"][0], score.score(mate_score=100_000), mated))
        move, loss = choose_weak(rated, job.loss)
        return Weak(move, job.board.san(move), loss, job.loss)

    def _go_deeper(self, job: _Job, result: Result, count: int) -> None:
        """Think on until the position changes, and publish whatever is new."""
        if self._finished_fen == result.fen:
            return
        started, first_ms = time.perf_counter(), result.engine_ms
        count = min(count, job.board.legal_moves.count())
        newest: dict[int, chess.engine.InfoDict] = {}
        with self._searching(job, AHEAD_SECONDS, count if count > 1 else None) as search:
            for info in search:         # ends soon after the search is stopped
                if ("score" not in info or not info.get("pv")
                        or "lowerbound" in info or "upperbound" in info):
                    continue
                newest[info.get("multipv", 1)] = info
                # The moves can only be compared once all have reached the same depth.
                if len(newest) < count or len({i.get("depth", 0) for i in newest.values()}) > 1:
                    continue
                lines = [self._line(job.board, newest[n]) for n in sorted(newest)]
                better = self._improve(result, lines)
                if better:
                    elapsed = first_ms + (time.perf_counter() - started) * 1000
                    result = replace(better, engine_ms=elapsed) if better.ahead else better
                    self._publish(result, job.number)
                passed = (time.perf_counter() - started) * 1000
                if result.lines and passed >= self._think_ms and not self._think_ahead:
                    search.stop()       # the comparison is done, and no more was asked for
        with self._changed:
            if job.number == self._number:
                self._finished_fen = result.fen

    @staticmethod
    def _line(board: chess.Board, info: chess.engine.InfoDict) -> Line:
        after, names = board.copy(stack=False), []
        for move in info["pv"][:6]:
            names.append(after.san(move))
            after.push(move)
        return Line(info["pv"][0], names[0], info["score"].white(), info.get("depth", 0),
                    " ".join(names[1:]))

    @staticmethod
    def _improve(known: Result, lines: list[Line]) -> Result | None:
        """What the lines add to the known result, or None if that is nothing."""
        best, several = lines[0], tuple(lines) if len(lines) > 1 else ()
        if best.depth > known.depth:
            return replace(known, move=best.move, san=best.san, score=best.score,
                           depth=best.depth, ahead=True, lines=several)
        shown = known.lines[-1].depth if known.lines else 0
        if not several or best.depth <= shown or best.depth < min(_MIN_DEPTH, known.depth):
            return None
        # The known best move was searched deeper, so it stays first.
        same = next((line for line in lines if line.move == known.move), None)
        first = Line(known.move, known.san, known.score, known.depth, same.reply if same else "")
        others = [line for line in lines if line.move != known.move][:len(lines) - 1]
        white = chess.Board(known.fen).turn
        if any(line.score > first.score if white else line.score < first.score
               for line in others):
            return None         # contradicts the deeper search, so wait until it is as deep
        return replace(known, lines=(first, *others))

    def _restart(self, job: _Job) -> None:
        """Replace a crashed process and try the same position once more."""
        log.error("engine: stopped unexpectedly, restarting it")
        try:
            self._process.close()
            self._process = _start(self._command, self._options)
            self._answer(replace(job, game=object()))
        except (EngineError, chess.engine.EngineError) as error:
            log.error("engine: restart failed: %s", error)
            self._on_error("The chess engine keeps stopping. The next move will try again.")
