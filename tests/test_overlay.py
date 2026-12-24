import chess
import pytest
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtWidgets import QApplication

from chesswatch.geometry import Rect
from chesswatch.drawing import cell
from chesswatch.overlay import Overlay, monitor_present, to_logical


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("rect, screens, expected", [
    # one normal monitor
    (Rect(238, 153, 808, 808), [(0, 0, 1920, 1080, 1.0)], (238, 153, 808, 808)),
    # 150 % scaling
    (Rect(300, 150, 900, 900), [(0, 0, 1280, 720, 1.5)], (200, 100, 600, 600)),
    # a scaled second monitor to the right of a normal one, and to the left of it
    (Rect(2020, 100, 800, 800), [(0, 0, 1920, 1080, 1.0), (1920, 0, 1536, 864, 1.25)],
     (2000, 80, 640, 640)),
    (Rect(-2460, 200, 1200, 1200), [(0, 0, 1920, 1080, 1.0), (-2560, 0, 1280, 720, 2.0)],
     (-2510, 100, 600, 600)),
])
def test_physical_pixels_to_qt_coordinates(rect, screens, expected):
    assert to_logical(rect, screens) == QRectF(*expected)


def test_board_on_a_monitor_that_is_gone():
    with pytest.raises(ValueError, match="Recalibrate"):
        to_logical(Rect(2000, 0, 800, 800), [(0, 0, 1920, 1080, 1.0)])


def test_monitor_present():
    screens = [(0, 0, 1920, 1080, 1.0), (1920, 0, 1536, 864, 1.25)]
    assert monitor_present(Rect(0, 0, 1920, 1080), screens)
    assert monitor_present(Rect(1920, 0, 1920, 1080), screens)
    assert not monitor_present(Rect(1920, 0, 2560, 1440), screens)
    assert not monitor_present(Rect(-1920, 0, 1920, 1080), screens)


@pytest.fixture()
def overlay(app):
    window = Overlay()
    assert window.place(Rect(0, 0, 800, 800))
    yield window
    window.close()


def painted(overlay):
    """The squares, as seen by White at the bottom, whose centre has been painted."""
    image = overlay.grab().toImage()
    return {chess.square_name(chess.square(c, 7 - r)) for r in range(8) for c in range(8)
            if image.pixelColor(c * 100 + 50, r * 100 + 50).alpha() > 0
            and image.pixelColor(c * 100 + 50, r * 100 + 50).blue() > 60}


def test_window_ignores_mouse_and_keyboard(overlay):
    for flag in (Qt.WindowType.WindowTransparentForInput, Qt.WindowType.WindowStaysOnTopHint,
                 Qt.WindowType.WindowDoesNotAcceptFocus, Qt.WindowType.FramelessWindowHint):
        assert overlay.windowFlags() & flag


def test_squares_from_both_sides(overlay):
    move = chess.Move.from_uci("g1f3")
    overlay.show_move(move, True, "squares")
    assert cell(overlay._board, chess.G1, overlay._white_at_bottom) == QRectF(600, 700, 100, 100)
    assert cell(overlay._board, chess.F3, overlay._white_at_bottom) == QRectF(500, 500, 100, 100)
    overlay.show_move(move, False, "squares")
    assert cell(overlay._board, chess.G1, overlay._white_at_bottom) == QRectF(100, 0, 100, 100)
    assert cell(overlay._board, chess.F3, overlay._white_at_bottom) == QRectF(200, 200, 100, 100)


def test_drawing_and_clearing(overlay):
    drawn = []
    overlay.drawn.connect(lambda: drawn.append(1))
    empty = painted(overlay)
    for mode, squares in (("squares", {"a1", "a4"}), ("arrow", {"a2", "a3", "a4"})):
        overlay.show_move(chess.Move.from_uci("a1a4"), True, mode)
        assert painted(overlay) - empty == squares
    overlay.show_move(chess.Move.from_uci("a7a8q"), True, "arrow")
    overlay.grab()
    assert len(drawn) == 3
    overlay.clear()
    assert overlay.move_shown is None and painted(overlay) == empty
