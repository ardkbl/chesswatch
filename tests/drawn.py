"""Pictures of a game in a browser, drawn here so that the tests need nobody's artwork.

They show the difficult cases of a real site: coordinates inside the squares, the last move's
highlight, badges, an animation and a dialog on top of the board. The pieces come from python-chess.
"""
from functools import lru_cache

import chess
import chess.svg
import cv2
import numpy as np
from PyQt6.QtCore import QByteArray, QRectF
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer

LEFT, TOP, CELL = 238, 153, 101                     # where the board is
LIGHT, DARK = (176, 214, 237), (98, 135, 184)       # BGR, as everywhere here
YELLOW = (113, 234, 246), (74, 195, 219)            # the last move on light and dark squares
WHITE, RED, GREEN = (255, 255, 255), (60, 60, 225), (80, 175, 130)
MATE = "r1bqk3/pp1p1Qpp/2p5/n2B4/3NP3/2P5/PPP4P/R1B2RK1"
POSITIONS = {                                       # the pieces and the last move
    "chess": (chess.STARTING_BOARD_FEN, ""),
    "chess1": ("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR", "e2 e4"),
    "chess2": ("r1bq1b1r/pppp1kpp/2n2n2/8/2B1P3/5p2/PPPP3P/RNBQK1NR", "f1 c4"),
    "chess3": (MATE, "h5 f7"),
    "chess4": (MATE, "h5 f7"),
    "chess5": (MATE, "h5 f7"),
    "chess6": ("rnbqkbnr/pppppppp/8/8/3P4/8/PPP1PPPP/RNBQKBNR", "d2 d4"),
}


@lru_cache(maxsize=None)
def _piece(symbol):
    image = QImage(CELL, CELL, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    svg = chess.svg.piece(chess.Piece.from_symbol(symbol))
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(3, 3, CELL - 6, CELL - 6))
    painter.end()
    data = np.frombuffer(image.constBits().asstring(image.sizeInBytes()), np.uint8)
    return data.reshape(CELL, CELL, 4).astype(np.float32)


def _corner(name):
    square = chess.parse_square(name)
    return LEFT + chess.square_file(square) * CELL, TOP + (7 - chess.square_rank(square)) * CELL


def _text(image, text, x, y, size, colour, thickness=1):
    cv2.putText(image, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, size, colour, thickness, cv2.LINE_AA)


def _badge(image, name, colour):
    x, y = _corner(name)
    cv2.circle(image, (x + 95, y + 17), 18, colour, -1, cv2.LINE_AA)
    cv2.circle(image, (x + 95, y + 17), 7, WHITE, 3, cv2.LINE_AA)


def _mated_king(image, name, colour, label):
    """The square is tinted, the king fades out, and a label covers part of it."""
    x, y = _corner(name)
    square = image[y:y + CELL, x:x + CELL]
    square[:] = cv2.addWeighted(square, 0.25, np.full_like(square, colour), 0.75, 0)
    cv2.ellipse(image, (x + 50, y + 60), (27, 19), 35, 0, 360, (30, 30, 30), -1, cv2.LINE_AA)
    cv2.rectangle(image, (x + 35, y), (x + 150, y + 36), WHITE, -1)
    _text(image, label, x + 45, y + 25, 0.7, colour, 2)


def _dialog(image):
    """The result of the game, over the squares c3 to f6 and parts of their neighbours."""
    x, y, right, bottom = LEFT + 198, TOP + 188, LEFT + 610, TOP + 618
    cv2.rectangle(image, (x, y), (right, bottom), (33, 36, 38), -1)
    _text(image, "You won the game!", x + 40, y + 42, 1.1, WHITE, 2)
    cv2.circle(image, (x + 55, y + 175), 34, (120, 150, 190), -1, cv2.LINE_AA)
    cv2.rectangle(image, (x + 95, y + 150), (right - 15, y + 212), WHITE, -1)
    _text(image, "A nice tactical move.", x + 105, y + 187, 0.7, (40, 40, 40), 2)
    for i, colour in enumerate(((190, 150, 100), GREEN, (170, 190, 40))):
        left = x + 15 + i * 130
        cv2.rectangle(image, (left, y + 225), (left + 120, y + 285), (45, 48, 50), -1)
        _text(image, f"{i + 1} good", left + 15, y + 262, 0.7, colour, 2)
    cv2.rectangle(image, (x + 15, y + 302), (right - 15, y + 358), GREEN, -1)
    _text(image, "Review the game", x + 90, y + 339, 0.9, WHITE, 2)
    for left, label in ((x + 15, "New game"), (x + 210, "Rematch")):
        cv2.rectangle(image, (left, y + 370), (left + 185, y + 415), (60, 62, 65), -1)
        _text(image, label, left + 25, y + 400, 0.8, WHITE, 2)


@lru_cache(maxsize=None)
def _draw(name):
    placement, last = POSITIONS[name]
    board, marks = chess.BaseBoard(placement), last.split()
    image = np.full((1079, 1919, 3), (43, 46, 48), np.uint8)
    cv2.rectangle(image, (1080, TOP), (1580, TOP + 808), (33, 36, 38), -1)      # the list of moves
    for row in range(12):
        _text(image, f"{row + 1}.  e4   e5", 1110, 230 + row * 50, 0.7, (190, 190, 190))
    for square in chess.SQUARES:
        rank, file, where = chess.square_rank(square), chess.square_file(square), chess.square_name(square)
        x, y = _corner(where)
        dark = (rank + file) % 2 == 0
        cell = image[y:y + CELL, x:x + CELL]
        cell[:] = YELLOW[dark] if where in marks else (LIGHT, DARK)[dark]
        if file == 0:
            _text(cell, str(rank + 1), 5, 26, 0.6, (DARK, LIGHT)[dark], 2)
        if rank == 0:
            _text(cell, "abcdefgh"[file], 84, 94, 0.55, (DARK, LIGHT)[dark], 2)
        if piece := board.piece_at(square):
            drawn = _piece(piece.symbol())
            cell[:] = np.rint(drawn[..., :3] + cell * (1 - drawn[..., 3:] / 255)).clip(0, 255)
    if name == "chess3":
        _mated_king(image, "e8", RED, "Mate")
        _mated_king(image, "g1", GREEN, "Winner")
    elif name in ("chess4", "chess5"):
        _badge(image, "e8", RED)
        _badge(image, "g1", GREEN)
    if name == "chess4":
        _dialog(image)
    return image


def picture(name):
    return _draw(name).copy()
