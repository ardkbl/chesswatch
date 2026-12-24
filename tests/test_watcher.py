"""The whole chain from pictures to moves, on boards drawn with the real pieces."""
import random
import threading
import time

import chess
import cv2
import numpy as np
import pytest

from chesswatch import config
from chesswatch.recognition import PIECES, SIZE, square_at
from chesswatch.tracking import Kind, Tracker
from chesswatch.watcher import PROBLEM_DELAY, Watcher

YELLOW = {0: (113, 234, 246), 1: (74, 195, 219)}
CELL = 101


class Screen:
    """Draws boards from calibrated pieces and serves them as captured frames."""

    def __init__(self, templates, white_at_bottom=True):
        self.t, self.white_at_bottom, self.frame, self.now = templates, white_at_bottom, None, 0.0

    def draw(self, board, sliding=0.0, highlight=None):
        """sliding > 0 shows the last move's piece that far from its destination.

        highlight replaces the squares of the last move.
        """
        marks, moved = set(), None
        if board.move_stack:
            move = board.peek()
            marks, moved = {move.from_square, move.to_square}, move
        if highlight is not None:
            marks = {chess.parse_square(name) for name in highlight}
        image = np.empty((8 * SIZE, 8 * SIZE, 3), np.uint8)
        floating = None
        for r in range(8):
            for c in range(8):
                square, shade = square_at(r, c, self.white_at_bottom), (r + c) % 2
                base = YELLOW[shade] if square in marks else (self.t.light, self.t.dark)[shade]
                cell = image[r * SIZE:(r + 1) * SIZE, c * SIZE:(c + 1) * SIZE]
                cell[:] = base
                piece = board.piece_at(square)
                if piece and sliding and square == moved.to_square:
                    floating = (piece, r, c)
                elif piece:
                    self._paste(cell, piece)
        if floating:
            piece, r, c = floating
            home = next((i, j) for i in range(8) for j in range(8)
                        if square_at(i, j, self.white_at_bottom) == moved.from_square)
            y = round((r + (home[0] - r) * sliding) * SIZE)
            x = round((c + (home[1] - c) * sliding) * SIZE)
            self._paste(image[y:y + SIZE, x:x + SIZE], piece)
        return cv2.resize(image, (8 * CELL, 8 * CELL), interpolation=cv2.INTER_LINEAR)

    def _paste(self, cell, piece):
        i = PIECES.index(piece.symbol())
        cell[self.t.masks[i]] = self.t.colours[i][self.t.masks[i]]


class Rig:
    def __init__(self, calibration, white_at_bottom=True):
        self.screen = Screen(calibration.templates, white_at_bottom)
        self.updates, self.changes = [], 0
        self.tracker = Tracker()
        self.watcher = Watcher(lambda: self.screen.frame, calibration.recognizer(), self.tracker,
                               10, lambda u, t: self.updates.append(u), self._changed,
                               clock=lambda: self.screen.now)

    def _changed(self):
        self.changes += 1

    def show(self, board, frames=2, sliding=0.0, highlight=None):
        self.screen.frame = self.screen.draw(board, sliding, highlight)
        for _ in range(frames):
            self.watcher.step()
            self.screen.now += 0.1

    def animate(self, board):
        for left in (0.9, 0.6, 0.3, 0.1):
            self.show(board, frames=1, sliding=left)
        self.show(board)


@pytest.mark.parametrize("seed, white_at_bottom", [(1, True), (2, True), (3, False)])
def test_random_games_with_animations_replies_and_takebacks(calibration, seed, white_at_bottom):
    rng, rig = random.Random(seed), Rig(calibration, white_at_bottom)
    board = chess.Board()
    rig.show(board)
    for _ in range(45):
        if len(board.move_stack) > 2 and rng.random() < 0.1:
            board.pop(), board.pop()                     # take back a pair of moves
            rig.show(board)
        else:
            for _ in range(rng.choice([1, 1, 2])):       # sometimes the reply is instant
                if not board.is_game_over():
                    board.push(rng.choice(list(board.legal_moves)))
            rig.animate(board)
        assert rig.tracker.board.fen() == board.fen()
        if board.is_game_over():
            break
    assert all(u.kind.in_sync for u in rig.updates)


def test_animation_frames_are_ignored_and_change_is_reported_at_once(calibration):
    rig, board = Rig(calibration), chess.Board()
    rig.show(board)
    count, changes = len(rig.updates), rig.changes
    board.push_san("e4")
    rig.show(board, frames=1, sliding=0.7)
    assert rig.changes == changes + 1 and len(rig.updates) == count
    rig.show(board, frames=1, sliding=0.3)
    rig.show(board, frames=1)
    assert len(rig.updates) == count
    rig.show(board, frames=1)
    assert rig.updates[-1].moves == ("e4",) and rig.changes == changes + 1


def test_a_short_problem_is_silent_and_a_lasting_one_is_reported_once(calibration):
    rig, board = Rig(calibration), chess.Board()
    rig.show(board)
    dragged = board.copy()
    dragged.remove_piece_at(chess.D1)
    count = len(rig.updates)
    rig.show(dragged, frames=5)
    rig.show(board)
    assert [u.kind for u in rig.updates[count:]] == [Kind.UNCHANGED]
    rig.show(dragged, frames=round(PROBLEM_DELAY * 10) + 10)
    assert [u.kind for u in rig.updates[count + 1:]] == [Kind.OUT_OF_SYNC]


def test_dragging_a_piece_slowly_over_the_board(calibration):
    rig, board = Rig(calibration), chess.Board()
    for move in ("e4", "e5"):
        board.push_san(move)
        rig.show(board)
    count = len(rig.updates)
    for square in ("Bd3", "Bb5"):                        # pausing over two squares
        hover = board.copy()
        hover.push_san(square)
        rig.show(hover, frames=6, highlight=["e7", "e5", "f1"])
    assert len(rig.updates) == count
    board.push_san("Bc4")
    rig.show(board)
    assert [u.moves for u in rig.updates[count:]] == [("Bc4",)]


def test_moves_without_their_highlight_are_accepted_after_a_moment(calibration):
    rig, board = Rig(calibration), chess.Board()
    board.push_san("e4")
    rig.show(board, frames=5, highlight=["a1"])          # a square the user marked
    assert rig.updates == []
    rig.show(board, frames=10, highlight=["a1"])
    assert [u.moves for u in rig.updates] == [("e4",)]


def test_a_picture_that_never_stops_moving_is_reported_once(calibration):
    rig = Rig(calibration)
    noise = np.random.default_rng(0)
    for _ in range(70):                                  # seven seconds of video
        rig.screen.frame = noise.integers(0, 255, (808, 808, 3), np.uint8)
        rig.watcher.step()
        rig.screen.now += 0.1
    assert [u.kind for u in rig.updates] == [Kind.COVERED]
    rig.show(chess.Board())
    assert rig.updates[-1].kind is Kind.UNCHANGED


def test_moves_are_followed_while_something_small_keeps_blinking(calibration):
    rig, board = Rig(calibration), chess.Board()
    board.push_san("e4")
    for i in range(30):
        rig.screen.frame = rig.screen.draw(board)
        rig.screen.frame[402:406, 402:406] = 255 * (i % 2)
        rig.watcher.step()
        rig.screen.now += 0.1
    assert rig.tracker.board.fen() == board.fen()


def test_new_game_from_the_other_side_turns_the_recognition(calibration):
    rig, board = Rig(calibration), chess.Board()
    rig.show(board)
    for move in ("e4", "e5", "Nf3"):
        board.push_san(move)
        rig.show(board)
    rig.screen.white_at_bottom = False
    board = chess.Board()
    for move in ("d4", "d5", "c4"):
        board.push_san(move)
        rig.show(board)
        assert rig.tracker.board.fen() == board.fen()
    assert rig.updates[-3].kind is Kind.NEW_GAME and rig.updates[-3].flipped


def test_resync_and_flip_commands(calibration):
    middle = chess.Board("r1bq1b1r/pppp1kpp/2n2n2/8/2B1P3/5p2/PPPP3P/RNBQK1NR b KQ - 0 1")
    rig = Rig(calibration, white_at_bottom=False)
    rig.show(middle, frames=2)
    rig.watcher.flip()                                   # calibrated for the wrong side
    rig.watcher.resync(chess.BLACK, "KQ")
    stop = threading.Event()
    thread = threading.Thread(target=rig.watcher.run, args=(stop,))
    thread.start()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not (
            rig.updates and rig.updates[-1].kind is Kind.RESYNCED):
        time.sleep(0.01)
    stop.set()
    thread.join()
    assert rig.updates[-1].kind is Kind.RESYNCED
    assert rig.tracker.board.fen() == middle.fen()


def test_config(tmp_path):
    path = tmp_path / "config.json"
    assert config.load(path) == config.Config() and path.exists()
    path.write_text('{"captures_per_second": 5}')
    assert config.load(path).captures_per_second == 5
    assert '"think_ms": 400' in path.read_text()         # new settings are added to the file
    path.write_text('{"stockfish_path": "old/engine.exe"}')     # from an earlier version
    assert config.load(path).engine_path == "old/engine.exe"
    assert "stockfish_path" not in path.read_text()
    path.write_text('{"practice_accuracy": 95, "practice_moves": 3, "think_ms": 300}')
    assert (config.load(path).accuracy, config.load(path).think_ms) == (100, 300)
    assert "practice" not in path.read_text()
    for bad in ('{"captures_per_second": 0}', '{"captures_per_second": "x"}', '{"typo": 1}', '{"think_ms": 5}',
                '{"engine_path": 3}', '{"accuracy": 9}', '{"accuracy": 101}', '{"theme": "x"}', r'{"engine_path": "C:\Users\x"}', '[', '[]'):
        path.write_text(bad)
        with pytest.raises(config.ConfigError):
            config.load(path)
