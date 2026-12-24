import queue
import sys
import time
from pathlib import Path

import chess
import chess.engine
import pytest

from chesswatch import config
from chesswatch.engine import DOWNLOAD, Engine, EngineError, Result, check_path, probe

FAKE = Path(__file__).parent / "fake_engine.py"
REAL = next(config.ROOT.glob("stockfish/stockfish*.exe"), None)


@pytest.fixture()
def start():
    """Start an engine that puts its results and errors in a queue."""
    engines = []

    def open_engine(*mode, think_ms=100, command=None, ahead=False, top=False):
        out = queue.Queue()
        engine = Engine(command or [sys.executable, str(FAKE), *map(str, mode)], think_ms,
                        out.put, out.put, think_ahead=ahead, top_moves=top)
        engines.append(engine)
        return engine, out

    yield open_engine
    for engine in engines:
        engine.close()


def after(*moves):
    board = chess.Board()
    for move in moves:
        board.push_san(move)
    return board


def test_result_belongs_to_the_position(start):
    engine, out = start("normal")
    board = after("e4", "e5")
    engine.analyse(board)
    result = out.get(timeout=5)
    assert result.fen == board.fen() and result.move in board.legal_moves
    assert result.san == board.san(result.move)


def test_score_is_from_whites_side(start):
    engine, out = start("normal")                        # always says +25 for the side to move
    engine.analyse(after("e4"))
    assert out.get(timeout=5).evaluation() == "-0.25"
    engine.analyse(after("e4", "e5"))
    assert out.get(timeout=5).evaluation() == "+0.25"


def test_meter_share():
    def share(score):
        return Result("", chess.Move.null(), "", score, 1, 1.0).white_share()
    cp, mate = chess.engine.Cp, chess.engine.Mate
    assert share(cp(0)) == 0.5
    assert 0.55 < share(cp(100)) < 0.65 and share(cp(-100)) == pytest.approx(1 - share(cp(100)))
    assert 0.95 < share(cp(1000)) < 1
    assert (share(mate(3)), share(mate(-3))) == (1.0, 0.0)


def test_only_the_newest_position_is_answered(start):
    engine, out = start("slow")
    boards = [after("e4"), after("e4", "e5"), after("e4", "e5", "Nf3")]
    for board in boards:                                 # each search runs until stopped
        engine.analyse(board)
        time.sleep(0.15)
    engine._search.stop()                                # let the last one finish by itself
    assert out.get(timeout=5).fen == boards[-1].fen()
    assert out.empty()


def test_thinking_ahead_gives_deeper_results_until_the_position_changes(start):
    engine, out = start("deepen", ahead=True)
    first, second = after("e4"), after("e4", "e5")
    engine.analyse(first)
    results = [out.get(timeout=5) for _ in range(6)]
    depths = [r.depth for r in results]
    assert depths == sorted(set(depths)) and {r.fen for r in results} == {first.fen()}
    assert [r.ahead for r in results] == [False] + [True] * 5
    engine.analyse(second)
    while not out.empty():                               # published before the change
        assert out.get().fen == first.fen()
    results = [out.get(timeout=5) for _ in range(3)]
    assert {r.fen for r in results} == {second.fen()} and not results[0].ahead
    engine.cancel()
    time.sleep(0.05)
    while not out.empty():
        out.get()
    with pytest.raises(queue.Empty):
        out.get(timeout=0.2)


def test_the_deepest_result_is_remembered(start):
    engine, out = start("deepen", ahead=True)
    engine.analyse(after("e4"))
    deepest = [out.get(timeout=5) for _ in range(8)][-1]
    engine.cancel()                                      # a square was clicked
    time.sleep(0.05)
    while not out.empty():
        deepest = out.get()
    engine.analyse(after("e4"))
    assert out.get(timeout=5).depth == deepest.depth


def test_weak_move_and_changing_the_wish(start):
    engine, out = start("normal")                        # every move is 0.5 worse than the last
    board = after("e4", "e5")
    engine.analyse(board, loss=160)
    weak = out.get(timeout=5).weak
    assert weak.loss == 150 and weak.move == list(board.legal_moves)[3]
    engine.analyse(board)                                # back to the best move: not the old answer
    assert out.get(timeout=5).weak is None


def test_top_moves_come_after_the_first_answer(start):
    engine, out = start("normal", top=True)
    board = after("e4", "e5")
    engine.analyse(board)
    first, second = out.get(timeout=5), out.get(timeout=5)
    assert first.lines == () and second.move == first.move
    assert [line.move for line in second.lines] == list(board.legal_moves)[:3]
    assert [line.evaluation() for line in second.lines] == ["+0.25", "-0.25", "-0.75"]
    engine.analyse(board)                                # only a highlight changed
    assert out.get(timeout=5).lines == second.lines
    engine.analyse(board, loss=100)                      # a lower accuracy has no list
    result = out.get(timeout=5)
    assert result.weak and result.lines == ()
    with pytest.raises(queue.Empty):
        out.get(timeout=0.3)
    engine.analyse(board)                                # and back: the list returns too
    assert out.get(timeout=5).weak is None
    assert out.get(timeout=5).lines == second.lines


@pytest.mark.parametrize("fen, best, others, shown", [
    (chess.STARTING_FEN, 20, (15, -5), True),
    (chess.STARTING_FEN, 20, (25, -5), False),           # the second cannot be better
    ("4k3/8/8/8/8/8/4P3/4K3 b - - 0 1", 20, (25, 40), True),        # for Black, less is more
    ("4k3/8/8/8/8/8/4P3/4K3 b - - 0 1", 20, (15, 40), False),
])
def test_the_list_never_contradicts_the_deeper_best_move(fen, best, others, shown):
    from chess.engine import Cp
    from chesswatch.engine import Line
    moves = list(chess.Board(fen).legal_moves)[:3]
    known = Result(fen, moves[0], "", Cp(best), 20, 400.0)
    lines = [Line(move, "", Cp(score), 15) for move, score in zip(moves, (best, *others))]
    better = Engine._improve(known, lines)
    assert (better is not None) == shown
    if shown:
        assert better.move == known.move and better.depth == 20 and len(better.lines) == 3


def test_top_moves_with_few_legal_moves(start):
    engine, out = start("normal", top=True)
    engine.analyse(chess.Board("7k/8/8/8/8/8/r7/7K w - - 0 1"))     # Kg1 only
    assert out.get(timeout=5).lines == ()
    engine.analyse(chess.Board("7k/8/8/8/8/8/3r4/K7 w - - 0 1"))    # Kb1 only
    assert out.get(timeout=5).san == "Kb1"


def test_top_moves_get_deeper_and_keep_a_better_known_move_first(start):
    engine, out = start("deepen", ahead=True, top=True)
    engine.analyse(chess.Board())
    results = [out.get(timeout=5) for _ in range(8)]
    compared = [r for r in results if r.lines]
    assert compared and all(r.lines[0].move == r.move and len(r.lines) == 3 for r in compared)
    assert all(len({line.move for line in r.lines}) == 3 for r in compared)
    depths = [r.lines[-1].depth for r in compared]
    assert depths == sorted(set(depths))


def test_cancel_drops_the_search(start):
    engine, out = start("slow")
    engine.analyse(after("e4"))
    time.sleep(0.15)
    engine.cancel()
    with pytest.raises(queue.Empty):
        out.get(timeout=0.4)


def test_same_position_again_is_answered_without_searching(start):
    engine, out = start("normal")
    engine.analyse(after("e4"))
    first = out.get(timeout=5)
    engine.cancel()                                      # for example, a square was clicked
    engine.analyse(after("e4"))
    assert out.get(timeout=5) is first


def test_no_search_when_the_game_is_over(start):
    engine, out = start("normal")
    engine.analyse(after("f3", "e5", "g4", "Qh4#"))
    with pytest.raises(queue.Empty):
        out.get(timeout=0.4)


def test_restarts_after_a_crash(start, tmp_path):
    engine, out = start("crash-once", tmp_path / "crashed")
    engine.analyse(after("e4"))
    assert out.get(timeout=10).fen == after("e4").fen()


def test_reports_repeated_crashes_and_survives(start):
    engine, out = start("crash")
    for _ in range(2):
        engine.analyse(after("e4"))
        assert "keeps stopping" in out.get(timeout=10)


def test_missing_engine_says_where_to_get_one(tmp_path):
    for path in (None, tmp_path / "missing.exe", tmp_path):
        with pytest.raises(EngineError, match=DOWNLOAD):
            check_path(path)


def test_a_file_that_is_not_a_program(tmp_path):
    wrong = tmp_path / "stockfish.exe"
    wrong.write_text("not a program")
    for attempt in (lambda: Engine(str(wrong), 100, print), lambda: probe(str(wrong))):
        with pytest.raises(EngineError, match="could not be started as a chess engine"):
            attempt()


@pytest.fixture()
def program(tmp_path):
    """A fake engine as a file that can be chosen, in a folder with a difficult name."""
    folder = tmp_path / "motor klasörü ğış"
    folder.mkdir()

    def make(mode):
        path = folder / f"{mode}.cmd"
        path.write_text(f'@chcp 65001 >nul\n@"{sys.executable}" "{FAKE}" {mode}\n',
                        encoding="utf-8")       # chcp: so that cmd reads it as UTF-8
        return str(path)
    return make


def test_probe_accepts_real_engines_only(program):
    assert (probe(program("normal")).name, probe(program("normal")).rates_moves) == (
        "Fake Engine 1.0", True)
    assert probe(program("plain")).rates_moves is False
    for mode in ("silent", "crash"):
        with pytest.raises(EngineError):
            probe(program(mode), timeout=1.5)


def test_options_are_limited_to_what_the_engine_allows(program):
    engine = Engine(program("normal"), 50, print, options={"Threads": 64, "Unknown": 5})
    engine.close()                                       # 64 threads would be refused


def test_engine_that_cannot_rate_moves_still_gives_the_best_move(start):
    engine, out = start("plain")
    engine.analyse(after("e4"), loss=100)
    result = out.get(timeout=5)
    assert result.weak is None and result.move in after("e4").legal_moves


@pytest.mark.skipif(REAL is None, reason="no engine in the stockfish folder")
def test_real_stockfish(start):
    engine, out = start(command=str(REAL), think_ms=200)
    engine.analyse(chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"))
    result = out.get(timeout=5)
    assert (result.san, result.evaluation()) == ("Ra8#", "M1")
    engine.analyse(after("f3", "e5", "g4"), new_game=True)
    result = out.get(timeout=5)
    assert (result.san, result.evaluation()) == ("Qh4#", "-M1")
    engine.set_thinking(200, False, True)
    engine.analyse(after("e4", "e5"))
    result = out.get(timeout=5)
    while not result.lines:
        result = out.get(timeout=5)
    assert len(result.lines) == 3 and result.lines[0].move == result.move
    assert all(len(line.reply.split()) >= 2 for line in result.lines)
    engine.analyse(after("e4", "e5"), loss=300)
    while not result.weak:
        result = out.get(timeout=5)
    out.queue.clear()
    engine.set_thinking(200, False, False)
    engine.analyse(after("e4", "e5"), loss=300)
    weak = out.get(timeout=5).weak
    assert weak.move in after("e4", "e5").legal_moves and 150 < weak.loss < 600
    engine.analyse(chess.Board())
    assert 190 <= out.get(timeout=5).engine_ms < 400
