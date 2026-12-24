"""The transparent window that draws the best move on top of the board."""
from __future__ import annotations

import ctypes
import logging
import sys
from collections.abc import Sequence

import chess
from PyQt6.QtCore import QRect, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QGuiApplication, QPainter
from PyQt6.QtWidgets import QWidget

from .drawing import COLOUR, WEAK_COLOUR, paint_move
from .geometry import Rect

log = logging.getLogger("chesswatch")

_EXCLUDE_FROM_CAPTURE = 0x11        # WDA_EXCLUDEFROMCAPTURE, Windows 10 2004 and later


def to_logical(rect: Rect, screens: Sequence[tuple[int, int, int, int, float]]) -> QRectF:
    """Convert physical pixels to Qt's coordinates.

    Each screen is (x, y, width, height, scale) as Qt reports it: the corner is in
    physical pixels, the size is divided by the scale.
    """
    cx, cy = rect.left + rect.width / 2, rect.top + rect.height / 2
    for x, y, w, h, scale in screens:
        if x <= cx < x + w * scale and y <= cy < y + h * scale:
            return QRectF(x + (rect.left - x) / scale, y + (rect.top - y) / scale,
                          rect.width / scale, rect.height / scale)
    raise ValueError("The board is not on any connected monitor. Recalibrate.")


def monitor_present(monitor: Rect, screens: Sequence[tuple[int, int, int, int, float]]) -> bool:
    """True if a monitor is still where it was, with the same resolution."""
    return any(abs(x - monitor.left) <= 2 and abs(y - monitor.top) <= 2
               and abs(w * scale - monitor.width) <= 2 and abs(h * scale - monitor.height) <= 2
               for x, y, w, h, scale in screens)


def screens() -> list[tuple[int, int, int, int, float]]:
    return [(s.geometry().x(), s.geometry().y(), s.geometry().width(), s.geometry().height(),
             s.devicePixelRatio()) for s in QGuiApplication.screens()]


class Overlay(QWidget):
    """Never takes the mouse or the keyboard."""
    drawn = pyqtSignal()        # a move has just appeared on screen

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus
                         | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._board = QRectF()          # the board inside this window
        self._move: chess.Move | None = None
        self._white_at_bottom, self._mode, self._announce = True, "arrow", False
        self._colour = COLOUR

    def place(self, board: Rect) -> bool:
        """Show the empty overlay over the board.

        Returns False if it cannot be hidden from screen capture. It then stays closed,
        because the app would see its own arrow on the board.
        """
        area = to_logical(board, screens())
        outer: QRect = area.toAlignedRect()
        self._board = area.translated(-outer.x(), -outer.y())
        self._move = None
        self.setGeometry(outer)
        if not self._hide_from_capture():
            self.hide()
            return False
        self.show()
        return True

    def _hide_from_capture(self) -> bool:
        if sys.platform != "win32" or QGuiApplication.platformName() != "windows":
            return True                 # nothing is on a real screen, as in tests
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetWindowDisplayAffinity.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        if user32.SetWindowDisplayAffinity(int(self.winId()), _EXCLUDE_FROM_CAPTURE):
            return True
        log.error("overlay: SetWindowDisplayAffinity failed, error %d", ctypes.get_last_error())
        return False

    def show_move(self, move: chess.Move, white_at_bottom: bool, mode: str,
                  weak: bool = False) -> None:
        wanted = (move, white_at_bottom, mode, WEAK_COLOUR if weak else COLOUR)
        if wanted != (self._move, self._white_at_bottom, self._mode, self._colour):
            self._move, self._white_at_bottom, self._mode, self._colour = wanted
            self._announce = True
            self.repaint()

    def clear(self) -> None:
        if self._move is not None:
            self._move = None
            self.repaint()              # now, not at the next convenient moment

    @property
    def move_shown(self) -> chess.Move | None:
        return self._move

    def paintEvent(self, event) -> None:
        if self._move is None:
            return                      # Qt has already cleared the window
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_move(painter, self._board, self._move, self._white_at_bottom, self._colour,
                   self._mode)
        painter.end()
        if self._announce:
            self._announce = False
            self.drawn.emit()
