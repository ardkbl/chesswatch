import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from chesswatch.calibration_ui import SelectionWindow
from chesswatch.geometry import Rect


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def drag(window, start, end):
    left = Qt.MouseButton.LeftButton
    QTest.mousePress(window, left, pos=QPoint(*start))
    QTest.mouseMove(window, QPoint(*end))
    QTest.mouseRelease(window, left, pos=QPoint(*end))


def open_window(shot, scaling=1.0):
    image = shot("chess")
    window = SelectionWindow(image, Rect(1920, 0, image.shape[1], image.shape[0]))
    window.resize(round(image.shape[1] / scaling), round(image.shape[0] / scaling))
    window.show()
    results = []
    window.accepted.connect(results.append)
    window.cancelled.connect(lambda: results.append(None))
    return window, results


@pytest.mark.parametrize("scaling", [1.0, 1.25, 1.5])
def test_drag_and_save_gives_real_pixels_at_any_scaling(app, shot, scaling):
    window, results = open_window(shot, scaling)
    drag(window, (round(230 / scaling), round(160 / scaling)),
         (round(1050 / scaling), round(955 / scaling)))
    assert window.panel.isVisible()
    window.grab()                                   # exercises the painting code
    window.panel.save.click()
    assert results[0].board == Rect(2158, 153, 808, 808)


def test_wrong_side_keeps_the_window_open_with_a_message(app, shot):
    window, results = open_window(shot)
    drag(window, (230, 160), (1050, 955))
    window.panel.black.setChecked(True)
    window.panel.save.click()
    assert results == [] and "White is at the bottom" in window.panel.message.text()
    window.panel.white.setChecked(True)
    window.panel.save.click()
    assert len(results) == 1


def test_missing_the_board_and_cancelling(app, shot):
    window, results = open_window(shot)
    drag(window, (1090, 430), (1550, 890))
    assert not window.panel.isVisible() and "No chess board" in window._hint
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert results == [None]
