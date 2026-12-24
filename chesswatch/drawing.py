"""How moves are drawn, both on the overlay and on the copy of the board."""
from __future__ import annotations

import math

import chess
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen, QPolygonF

from .recognition import cell_of

COLOUR = QColor(20, 130, 255)
WEAK_COLOUR = QColor(240, 120, 0)   # for moves that are bad on purpose
RANK_COLOURS = (COLOUR, QColor(28, 145, 105), QColor(140, 95, 205))     # best, second, third


def cell(board: QRectF, square: int, white_at_bottom: bool) -> QRectF:
    """Where a square is, if the board fills the given rectangle."""
    row, col = cell_of(square, white_at_bottom)
    w, h = board.width() / 8, board.height() / 8
    return QRectF(board.x() + col * w, board.y() + row * h, w, h)


def paint_move(painter: QPainter, board: QRectF, move: chess.Move, white_at_bottom: bool,
               colour: QColor, mode: str = "arrow", width: float = 1.0) -> None:
    start = cell(board, move.from_square, white_at_bottom)
    end = cell(board, move.to_square, white_at_bottom)
    if mode == "squares":
        _paint_squares(painter, start, end, colour)
    else:
        _paint_arrow(painter, start, end, colour, width)
    if move.promotion:
        _paint_promotion(painter, end, move.promotion, colour)


def _paint_squares(painter: QPainter, start: QRectF, end: QRectF, colour: QColor) -> None:
    width = start.width() * 0.07
    inset = width / 2
    for square, alpha in ((start, 60), (end, 110)):
        fill = QColor(colour)
        fill.setAlpha(alpha)
        painter.setPen(QPen(colour, width, join=Qt.PenJoinStyle.MiterJoin))
        painter.setBrush(fill)
        painter.drawRect(square.adjusted(inset, inset, -inset, -inset))


def _paint_arrow(painter: QPainter, start: QRectF, end: QRectF, colour: QColor,
                 width: float) -> None:
    size = start.width()
    a, b = start.center(), end.center()
    length = math.hypot(b.x() - a.x(), b.y() - a.y())
    ux, uy = (b.x() - a.x()) / length, (b.y() - a.y()) / length
    tail, neck, tip = size * 0.25, length - size * 0.32, length + size * 0.08
    shaft, head = size * 0.09 * width, size * 0.24 * width

    def point(along: float, side: float) -> QPointF:
        return QPointF(a.x() + ux * along - uy * side, a.y() + uy * along + ux * side)

    outline = QPolygonF([point(tail, -shaft), point(neck, -shaft), point(neck, -head),
                         point(tip, 0), point(neck, head), point(neck, shaft),
                         point(tail, shaft)])
    fill = QColor(colour)
    fill.setAlpha(200)
    painter.setPen(QPen(QColor(255, 255, 255, 200), size * 0.02))
    painter.setBrush(fill)
    painter.drawPolygon(outline)


def _paint_promotion(painter: QPainter, end: QRectF, piece: int, colour: QColor) -> None:
    """Name the piece to choose, in the corner of the last square."""
    size = end.width() * 0.4
    badge = QRectF(end.right() - size, end.top(), size, size)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(colour)
    painter.drawEllipse(badge)
    font = painter.font()
    font.setPixelSize(max(8, round(size * 0.7)))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("white"))
    painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, chess.piece_symbol(piece).upper())
