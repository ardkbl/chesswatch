"""The window for dragging a rectangle over the board."""
from __future__ import annotations

import numpy as np
from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QRadioButton,
                             QVBoxLayout, QWidget)

from .calibration import Calibration, calibrate
from .capture import ScreenCapture
from .geometry import BoardNotFound, Rect, snap_to_board
from .recognition import CalibrationError

_HINT = "Drag a rectangle over the chess board. It snaps to the edges.  Esc cancels."


class _Panel(QFrame):
    """Asks which side is at the bottom once the board has been found."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setStyleSheet("QFrame { background: #202020; border-radius: 8px; }"
                           "QLabel, QRadioButton { color: white; font-size: 14px; }"
                           "QRadioButton::indicator { width: 12px; height: 12px; border: 2px solid"
                           " #bbbbbb; border-radius: 8px; }"
                           "QRadioButton::indicator:checked { background: #00dc78; }"
                           "QPushButton { font-size: 14px; padding: 6px 14px; }")
        self.message = QLabel("Board found. Which side is at the bottom?")
        self.message.setWordWrap(True)
        self.white = QRadioButton("White at the bottom")
        self.black = QRadioButton("Black at the bottom")
        self.white.setChecked(True)
        self.save = QPushButton("Save")
        self.retry = QPushButton("Drag again")
        self.cancel = QPushButton("Cancel")
        buttons = QHBoxLayout()
        for button in (self.save, self.retry, self.cancel):
            buttons.addWidget(button)
        layout = QVBoxLayout(self)
        for item in (self.message, self.white, self.black):
            layout.addWidget(item)
        layout.addLayout(buttons)
        self.setFixedWidth(360)
        self.hide()


class SelectionWindow(QWidget):
    """Shows a frozen picture of one monitor and lets the user pick the board on it.

    Mouse positions are converted using the picture's own size, so the result is in
    real pixels whatever the display scaling is.
    """
    accepted = pyqtSignal(object)
    cancelled = pyqtSignal()

    def __init__(self, image: np.ndarray, monitor: Rect) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self._image, self._monitor = image, monitor
        h, w = image.shape[:2]
        self._picture = QImage(image.tobytes(), w, h, 3 * w, QImage.Format.Format_BGR888).copy()
        self._start: QPointF | None = None
        self._drag: QRectF | None = None
        self._board: Rect | None = None
        self._hint = _HINT
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.panel = _Panel(self)
        self.panel.setCursor(Qt.CursorShape.ArrowCursor)
        self.panel.save.clicked.connect(self._save)
        self.panel.retry.clicked.connect(self._reset)
        self.panel.cancel.clicked.connect(self.cancelled)

    def _pixels_per_unit(self) -> tuple[float, float]:
        h, w = self._image.shape[:2]
        return w / self.width(), h / self.height()

    def _reset(self) -> None:
        self._drag = self._board = self._start = None
        self._hint = _HINT
        self.panel.hide()
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._reset()
            self._start = event.position()

    def mouseMoveEvent(self, event) -> None:
        if self._start is not None:
            self._drag = QRectF(self._start, event.position()).normalized()
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._start is None:
            return
        drag = QRectF(self._start, event.position()).normalized()
        self._reset()
        sx, sy = self._pixels_per_unit()
        rough = Rect(round(drag.x() * sx), round(drag.y() * sy),
                     round(drag.width() * sx), round(drag.height() * sy))
        if min(rough.width, rough.height) < 100:
            return
        try:
            self._board = snap_to_board(self._image, rough)
        except BoardNotFound as error:
            self._hint = str(error)
            self.update()
            return
        self._show_panel("Board found. Which side is at the bottom?")

    def _show_panel(self, message: str) -> None:
        self.panel.message.setText(message)
        self.panel.adjustSize()
        sx, sy = self._pixels_per_unit()
        x = self._board.right / sx + 16
        if x + self.panel.width() > self.width():
            x = max(0, self._board.left / sx - 16 - self.panel.width())
        self.panel.move(round(x), round(min(self._board.top / sy,
                                            self.height() - self.panel.height())))
        self.panel.show()
        self.panel.raise_()
        self.update()

    def _save(self) -> None:
        try:
            result = calibrate(self._image, self._board, self.panel.white.isChecked(),
                               self._monitor)
        except (BoardNotFound, CalibrationError) as error:
            self._show_panel(str(error))
            return
        self.accepted.emit(result)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.drawImage(QRectF(self.rect()), self._picture)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 110))
        sx, sy = self._pixels_per_unit()
        if self._board:
            b = self._board
            area = QRectF(b.left / sx, b.top / sy, b.width / sx, b.height / sy)
        else:
            area = self._drag
        if area:
            source = QRectF(area.x() * sx, area.y() * sy, area.width() * sx, area.height() * sy)
            painter.drawImage(area, self._picture, source)
            painter.setPen(QPen(QColor(0, 220, 120), 2))
            painter.drawRect(area)
            if self._board:
                painter.setPen(QPen(QColor(0, 220, 120, 150), 1))
                for i in range(1, 8):
                    x, y = area.x() + area.width() * i / 8, area.y() + area.height() * i / 8
                    painter.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
                    painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
        font = painter.font()
        font.setPixelSize(20)
        painter.setFont(font)
        box = QRectF(0, 0, self.width(), 48)
        painter.fillRect(box, QColor(0, 0, 0, 200))
        painter.setPen(QColor("white"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self._hint)


class CalibrationSession(QObject):
    """Opens a selection window on every monitor. Emits a Calibration, or None."""
    finished = pyqtSignal(object)

    def __init__(self) -> None:
        super().__init__()
        self._windows: list[SelectionWindow] = []
        self._done = False

    def start(self) -> None:
        with ScreenCapture() as capture:
            shots = [(monitor, capture.grab(monitor)) for monitor in capture.monitors()]
        for monitor, image in shots:
            # Qt keeps each screen's top-left corner in real pixels, only sizes scale.
            screen = min(QGuiApplication.screens(), key=lambda s: (
                abs(s.geometry().x() - monitor.left) + abs(s.geometry().y() - monitor.top)))
            window = SelectionWindow(image, monitor)
            window.accepted.connect(self._finish)
            window.cancelled.connect(lambda: self._finish(None))
            window.setGeometry(screen.geometry())
            window.showFullScreen()
            self._windows.append(window)
        self._windows[0].activateWindow()

    def _finish(self, result: Calibration | None) -> None:
        if self._done:
            return
        self._done = True
        for window in self._windows:
            window.close()
        self.finished.emit(result)
