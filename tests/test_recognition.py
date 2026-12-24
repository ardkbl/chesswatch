import chess
import cv2
import numpy as np
import pytest

from chesswatch import calibration as cal
from chesswatch.geometry import BoardNotFound, Rect, snap_to_board
from chesswatch.recognition import CalibrationError, Recognizer, learn_templates

START = chess.STARTING_BOARD_FEN
MATE = "r1bqk3/pp1p1Qpp/2p5/n2B4/3NP3/2P5/PPP4P/R1B2RK1"
LIGHT, DARK = (176, 214, 237), (98, 135, 184)     # BGR


def read(calibration, image):
    board = snap_to_board(image, calibration.board_on_monitor)
    return calibration.recognizer().read(board.crop(image))


def cell(board, name):
    """A writable view of one square of a White-at-the-bottom board image."""
    square, size = chess.parse_square(name), board.shape[0] // 8
    r, c = 7 - chess.square_rank(square), chess.square_file(square)
    return board[r * size:(r + 1) * size, c * size:(c + 1) * size]


def recolour(square, old, new):
    """Swap a square's background, keeping the smooth edges of its black outline."""
    pixels = square.astype(np.float32)
    share = pixels / np.array(old, np.float32)
    flat = (share.max(axis=2) - share.min(axis=2)) < 0.06
    out = pixels.copy()
    out[flat] = share[flat] * np.array(new, np.float32)
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


# --- whole screenshots --------------------------------------------------------

@pytest.mark.parametrize("name, expected", [
    ("chess", START),
    ("chess1", "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR"),   # highlight on light
    ("chess6", "rnbqkbnr/pppppppp/8/8/3P4/8/PPP1PPPP/RNBQKBNR"),   # highlight on dark
    ("chess2", "r1bq1b1r/pppp1kpp/2n2n2/8/2B1P3/5p2/PPPP3P/RNBQK1NR"),   # check
    ("chess5", MATE),                                              # badges on the kings
])
def test_reads_screenshot(calibration, shot, name, expected):
    assert read(calibration, shot(name)).placement() == expected


@pytest.mark.parametrize("name, covered", [
    ("chess3", {"e8", "g1"}),                                      # mate animation
    ("chess4", {f + r for f in "cdef" for r in "3456"}),           # result dialog
])
def test_covered_squares_are_unreadable_and_never_guessed(calibration, shot, name, covered):
    reading = read(calibration, shot(name))
    assert covered <= {chess.square_name(s) for s in reading.unreadable}
    truth = chess.BaseBoard(MATE)
    for square, symbol in enumerate(reading.symbols):
        if symbol != "?":
            piece = truth.piece_at(square)
            assert symbol == (piece.symbol() if piece else "."), chess.square_name(square)
    with pytest.raises(ValueError):
        reading.placement()


# --- variations made from the screenshots -------------------------------------

@pytest.fixture()
def start_board(calibration, shot):
    return calibration.board.crop(shot("chess")).copy()


def test_kings_and_queens_on_the_other_square_colour(calibration, start_board):
    board = start_board
    for source, target, old, new in [("d1", "d4", LIGHT, DARK), ("e1", "e4", DARK, LIGHT),
                                     ("d8", "d5", DARK, LIGHT), ("e8", "e5", LIGHT, DARK)]:
        cell(board, target)[:] = recolour(cell(board, source), old, new)
    reading = calibration.recognizer().read(board)
    assert [reading.symbols[chess.parse_square(s)] for s in ("d4", "e4", "d5", "e5")] == list("QKqk")


@pytest.mark.parametrize("tint", [(113, 234, 246), (74, 195, 219), (60, 70, 230), (80, 175, 130)])
def test_any_highlight_colour(calibration, start_board, tint):
    for name in ("e1", "d8", "g8", "a7"):
        old = LIGHT if name in ("d1", "g8") else DARK
        cell(start_board, name)[:] = recolour(cell(start_board, name), old, tint)
    cell(start_board, "e4")[:] = tint
    assert calibration.recognizer().read(start_board).placement() == START


def test_legal_move_dots_and_capture_rings(calibration, start_board):
    faint = start_board.copy()
    for name in ("e3", "e4"):
        cv2.circle(sq := cell(faint, name).copy(), (50, 50), 17, (0, 0, 0), -1, cv2.LINE_AA)
        cell(faint, name)[:] = sq
    for name in ("a7", "b8", "d8"):
        cv2.circle(sq := cell(faint, name).copy(), (50, 50), 46, (0, 0, 0), 9, cv2.LINE_AA)
        cell(faint, name)[:] = sq
    board = cv2.addWeighted(start_board, 0.86, faint, 0.14, 0)
    assert calibration.recognizer().read(board).placement() == START


@pytest.mark.parametrize("dx, dy", [(-2, 0), (2, 0), (0, -2), (0, 2), (2, 2)])
def test_board_shifted_by_two_pixels(calibration, shot, dx, dy):
    board = calibration.board.moved(dx, dy).crop(shot("chess5"))
    assert calibration.recognizer().read(board).placement() == MATE


@pytest.mark.parametrize("scale", [0.5, 0.75, 1.25, 1.5])
def test_other_board_sizes(calibration, shot, scale):
    image = cv2.resize(shot("chess5"), None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    b = calibration.board
    rough = Rect(*(round(v * scale) for v in (b.left, b.top, b.width, b.height)))
    board = snap_to_board(image, rough).crop(image)
    assert calibration.recognizer().read(board).placement() == MATE


def turned(board):
    """The same position seen from the other side."""
    size = board.shape[0] // 8
    out = np.empty_like(board)
    for r in range(8):
        for c in range(8):
            out[(7 - r) * size:(8 - r) * size, (7 - c) * size:(8 - c) * size] = \
                board[r * size:(r + 1) * size, c * size:(c + 1) * size]
    return out


def test_black_at_the_bottom(calibration, shot, start_board):
    templates = learn_templates(turned(start_board), white_at_bottom=False)
    mate = turned(calibration.board.crop(shot("chess5")))
    assert Recognizer(templates, False).read(mate).placement() == MATE


# --- calibration --------------------------------------------------------------

@pytest.mark.parametrize("rough", [Rect(238, 153, 808, 808), Rect(220, 170, 840, 780),
                                   Rect(250, 140, 790, 830)])
def test_rough_selection_snaps_to_the_exact_board(shot, rough):
    assert snap_to_board(shot("chess"), rough) == Rect(238, 153, 808, 808)


def test_selection_without_a_board_is_rejected(shot):
    with pytest.raises(BoardNotFound):
        snap_to_board(shot("chess"), Rect(1090, 430, 460, 460))


def test_wrong_side_at_the_bottom_is_noticed(shot, calibration):
    with pytest.raises(CalibrationError, match="White is at the bottom"):
        cal.calibrate(shot("chess"), calibration.board, white_at_bottom=False)


@pytest.mark.parametrize("name", ["chess1", "chess2", "chess4"])
def test_only_the_starting_position_is_accepted(shot, calibration, name):
    with pytest.raises(CalibrationError):
        cal.calibrate(shot(name), calibration.board, white_at_bottom=True)


def test_save_and_load(calibration, shot, tmp_path):
    folder = tmp_path / "ayarlar ğış"
    cal.save(calibration, folder)
    loaded = cal.load(folder)
    assert (loaded.board, loaded.monitor, loaded.white_at_bottom) == (
        calibration.board, calibration.monitor, True)
    assert read(loaded, shot("chess5")).placement() == MATE


def test_missing_and_damaged_calibration(tmp_path):
    with pytest.raises(CalibrationError, match="No calibration"):
        cal.load(tmp_path)
    (tmp_path / "calibration.json").write_text("{}")
    with pytest.raises(CalibrationError, match="damaged"):
        cal.load(tmp_path)


def test_board_position_on_a_second_monitor(shot):
    result = cal.calibrate(shot("chess"), Rect(231, 160, 820, 798), True, Rect(1920, 0, 1919, 1079))
    assert result.board == Rect(2158, 153, 808, 808)
    assert result.board_on_monitor == Rect(238, 153, 808, 808)
