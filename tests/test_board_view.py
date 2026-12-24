import chess
import cv2
import numpy as np
import pytest
from PyQt6.QtWidgets import QApplication

from chesswatch.board_view import BoardView, piece_images
from chesswatch.drawing import COLOUR
from chesswatch.recognition import UNREADABLE


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def view(app, calibration):
    view = BoardView()
    view.use_templates(calibration.templates)
    return view


def symbols(board):
    return [p.symbol() if (p := board.piece_at(s)) else "." for s in chess.SQUARES]


def picture(view):
    image = view.grab().toImage().convertToFormat(view.grab().toImage().Format.Format_BGR888)
    data = np.frombuffer(image.constBits().asstring(image.sizeInBytes()), np.uint8)
    return data.reshape(image.height(), image.bytesPerLine())[:, :image.width() * 3].reshape(
        image.height(), image.width(), 3).copy()


@pytest.mark.parametrize("white_at_bottom", [True, False])
def test_the_copy_shows_the_same_position(view, calibration, white_at_bottom):
    """The recogniser is the judge: it reads the drawn copy like the real board."""
    board = chess.Board("r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/2NP1N2/PPP2PPP/R1BQK2R b KQkq - 0 5")
    view.show_position(symbols(board), white_at_bottom, [chess.D2, chess.D3])
    recognizer = calibration.recognizer()
    recognizer.white_at_bottom = white_at_bottom
    reading = recognizer.read(picture(view))
    assert reading.placement() == board.board_fen()
    assert reading.tinted == {chess.D2, chess.D3}


def test_arrows_and_unreadable_squares(view):
    seen = symbols(chess.Board())
    view.show_position(seen, True)
    plain = picture(view)
    view.show_arrows([(chess.Move.from_uci("e2e4"), COLOUR)])
    changed = np.abs(picture(view).astype(int) - plain).max(axis=2) > 8
    ys, xs = np.nonzero(changed)
    assert 200 <= xs.min() and xs.max() < 250 and 190 <= ys.min() and ys.max() < 350    # e-file
    seen[chess.A4] = UNREADABLE
    view.show_position(seen, True)
    assert view.arrows == () and (picture(view)[200:250, :50] != plain[200:250, :50]).any()


def test_pieces_have_no_leftovers_of_the_coordinates(app, calibration):
    for image in piece_images(calibration.templates).values():
        solid = np.array([[image.pixelColor(x, y).alpha() > 0 for x in range(image.width())]
                          for y in range(image.height())], np.uint8)
        assert cv2.connectedComponents(solid)[0] == 2   # the background and the piece


def test_works_without_a_calibration(app):
    view = BoardView()
    view.show_position(symbols(chess.Board()), True)
    assert not view.grab().isNull()
