"""A copy of the board, drawn with the pieces learned during calibration."""
from __future__ import annotations

from collections.abc import Collection, Sequence

import chess
import cv2
import numpy as np
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPainterPath
from PyQt6.QtWidgets import QWidget

from .drawing import cell, paint_move
from .recognition import EMPTY, PIECES, UNREADABLE, Templates

VIEW_SIZE = 400
_HIGHLIGHT = QColor(246, 224, 80, 130)


def to_image(bgr: np.ndarray) -> QImage:
    """A copy of a BGR picture as a Qt image."""
    data = np.ascontiguousarray(bgr)
    h, w = data.shape[:2]
    return QImage(data.data, w, h, 3 * w, QImage.Format.Format_BGR888).copy()


def piece_images(templates: Templates) -> dict[str, QImage]:
    images = {}
    for symbol, colours, mask in zip(PIECES, templates.colours, templates.masks):
        # The cut-outs may contain bits of the coordinates printed on the board. They do not
        # matter for recognition but would be visible here. The piece is the largest part.
        _, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
        piece = labels == 1 + stats[1:, cv2.CC_STAT_AREA].argmax()
        pixels = np.dstack([colours * piece[..., None], piece * np.uint8(255)])
        h, w = mask.shape
        images[symbol] = QImage(np.ascontiguousarray(pixels, np.uint8).data, w, h, 4 * w,
                                QImage.Format.Format_ARGB32_Premultiplied).copy()
    return images


class BoardView(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(VIEW_SIZE, VIEW_SIZE)
        self._images: dict[str, QImage] = {}
        self._light, self._dark = QColor("#f0d9b5"), QColor("#b58863")
        self.symbols: tuple[str, ...] = (EMPTY,) * 64
        self.white_at_bottom = True
        self.highlighted: frozenset[int] = frozenset()
        self.arrows: tuple[tuple[chess.Move, QColor], ...] = ()

    def use_templates(self, templates: Templates) -> None:
        self._images = piece_images(templates)
        self._light, self._dark = (QColor(*(int(v) for v in colour[::-1]))
                                   for colour in (templates.light, templates.dark))
        self.update()

    def show_position(self, symbols: Sequence[str], white_at_bottom: bool,
                      highlighted: Collection[int] = ()) -> None:
        """symbols are indexed like python-chess squares. The arrows are removed."""
        self.symbols, self.white_at_bottom = tuple(symbols), white_at_bottom
        self.highlighted, self.arrows = frozenset(highlighted), ()
        self.update()

    def show_arrows(self, arrows: Sequence[tuple[chess.Move, QColor]]) -> None:
        """The most important one comes first."""
        if tuple(arrows) != self.arrows:
            self.arrows = tuple(arrows)
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing
                               | QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(self.rect())
        shape = QPainterPath()
        shape.addRoundedRect(area, 8, 8)
        painter.setClipPath(shape)
        for square, symbol in enumerate(self.symbols):
            place = cell(area, square, self.white_at_bottom)
            light = (chess.square_file(square) + chess.square_rank(square)) % 2 == 1
            painter.fillRect(place, self._light if light else self._dark)
            if square in self.highlighted:
                painter.fillRect(place, _HIGHLIGHT)
            self._paint_labels(painter, square, place, self._dark if light else self._light)
            if symbol in self._images:
                painter.drawImage(place, self._images[symbol])
            elif symbol == UNREADABLE:
                painter.setPen(QColor(0, 0, 0, 150))
                painter.drawText(place, Qt.AlignmentFlag.AlignCenter, "?")
        for i, (move, colour) in reversed(list(enumerate(self.arrows))):
            paint_move(painter, area, move, self.white_at_bottom, colour,
                       width=1.0 if i == 0 else 0.7)

    def _paint_labels(self, painter: QPainter, square: int, place: QRectF,
                      colour: QColor) -> None:
        font = painter.font()
        font.setPixelSize(11)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(colour)
        inner = place.adjusted(3, 2, -3, -2)
        if place.x() == 0:
            painter.drawText(inner, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                             str(chess.square_rank(square) + 1))
        if place.y() + place.height() >= self.height():
            painter.drawText(inner, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                             chess.FILE_NAMES[chess.square_file(square)])
