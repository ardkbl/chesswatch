"""Turns a picture of the board into a position.

Each piece is stored as a cut-out without its background. To read a square, its own
background colour is measured, every cut-out is drawn on that colour, and the closest
drawing wins. Highlighted squares therefore need no special treatment, and a king or
queen seen on one square colour during calibration is recognised on both.
"""
from __future__ import annotations

from dataclasses import dataclass

import chess
import cv2
import numpy as np

SIZE = 64            # every square is scaled to SIZE x SIZE before comparing
EMPTY = "."
UNREADABLE = "?"
PIECES = "PNBRQKpnbrqk"

_PIECE_STEP = 30     # calibration: a pixel this far from the background is piece
_MISMATCH = 45       # reading: a pixel this far from the drawing is wrong. Faint
                     # legal-move dots and capture rings stay below it.
_NEIGHBOURS = np.ones((5, 5), np.uint8)
MAX_ERROR = 0.10     # largest share of wrong pixels for a square to count as read
MIN_MARGIN = 0.04    # how much worse the second-best candidate has to be


class CalibrationError(Exception):
    """The picture does not show the starting position as described."""


@dataclass(frozen=True)
class Templates:
    colours: np.ndarray   # (12, SIZE, SIZE, 3) uint8, BGR, in the order of PIECES
    masks: np.ndarray     # (12, SIZE, SIZE) bool, True where the piece is
    light: np.ndarray     # (3,) BGR of a light square
    dark: np.ndarray      # (3,) BGR of a dark square


@dataclass(frozen=True)
class BoardReading:
    """What was seen on each square, indexed like python-chess squares (a1 = 0)."""
    symbols: tuple[str, ...]
    errors: tuple[float, ...]
    tinted: frozenset[int] = frozenset()   # squares drawn in a highlight colour

    @property
    def unreadable(self) -> list[int]:
        return [s for s, symbol in enumerate(self.symbols) if symbol == UNREADABLE]

    @property
    def complete(self) -> bool:
        return UNREADABLE not in self.symbols

    def rotated(self) -> "BoardReading":
        """The same picture read with the other side at the bottom."""
        return BoardReading(self.symbols[::-1], self.errors[::-1],
                            frozenset(63 - s for s in self.tinted))

    def placement(self) -> str:
        """The piece-placement field of a FEN. Only for complete readings."""
        if not self.complete:
            names = ", ".join(chess.square_name(s) for s in self.unreadable)
            raise ValueError(f"Some squares could not be read: {names}")
        board = chess.BaseBoard.empty()
        board.set_piece_map({s: chess.Piece.from_symbol(symbol)
                             for s, symbol in enumerate(self.symbols) if symbol != EMPTY})
        return board.board_fen()

    def diagram(self) -> str:
        """The board as text, White at the bottom, with ? for unreadable squares."""
        lines = [f"{rank + 1}  " + " ".join(self.symbols[rank * 8 + file] for file in range(8))
                 for rank in range(7, -1, -1)]
        return "\n".join(lines + ["", "   a b c d e f g h"])


def square_at(row: int, col: int, white_at_bottom: bool) -> int:
    """The chess square shown at a row and column counted from the top left."""
    return chess.square(col, 7 - row) if white_at_bottom else chess.square(7 - col, row)


def cell_of(square: int, white_at_bottom: bool) -> tuple[int, int]:
    """The row and column where a square is shown, counted from the top left."""
    file, rank = chess.square_file(square), chess.square_rank(square)
    return (7 - rank, file) if white_at_bottom else (rank, 7 - file)


def split_squares(board: np.ndarray) -> np.ndarray:
    """Cut a board image into (8, 8, SIZE, SIZE, 3) squares, row 0 at the top."""
    h, w = board.shape[:2]
    if min(h, w) < 8 * 16:
        raise CalibrationError("The board is too small on screen to recognise the pieces.")
    ys, xs = np.rint(np.arange(9) * h / 8).astype(int), np.rint(np.arange(9) * w / 8).astype(int)
    out = np.empty((8, 8, SIZE, SIZE, 3), np.uint8)
    for r in range(8):
        for c in range(8):
            cell = board[ys[r]:ys[r + 1], xs[c]:xs[c + 1]]
            method = cv2.INTER_AREA if cell.shape[0] >= SIZE else cv2.INTER_LINEAR
            out[r, c] = cv2.resize(cell, (SIZE, SIZE), interpolation=method)
    return out


_ring = np.zeros((SIZE, SIZE), bool)
_ring[2:-2, 2:-2] = True
_ring[5:-5, 5:-5] = False


def background_colour(square: np.ndarray) -> np.ndarray:
    """The most common colour along the inside edge of a square."""
    pixels = square[_ring].astype(np.int32)
    bins = pixels // 8
    keys = bins[:, 0] * 1024 + bins[:, 1] * 32 + bins[:, 2]
    common = np.bincount(keys).argmax()
    centre = pixels[keys == common].mean(axis=0)
    near = np.abs(pixels - centre).max(axis=1) <= 10
    return np.rint(np.median(pixels[near], axis=0)).astype(np.int16)


def _label_zone(row: int, col: int) -> np.ndarray:
    """Where the board's coordinates are printed: ranks top left, files bottom right."""
    zone = np.zeros((SIZE, SIZE), bool)
    if col == 0:
        zone[:round(0.28 * SIZE), :round(0.22 * SIZE)] = True
    if row == 7:
        zone[round(0.72 * SIZE):, round(0.78 * SIZE):] = True
    return zone


_valid = np.ones((8, 8, SIZE, SIZE), bool)
_valid[:, :, :2] = _valid[:, :, -2:] = False
_valid[:, :, :, :2] = _valid[:, :, :, -2:] = False
for _r in range(8):
    for _c in range(8):
        _valid[_r, _c] &= ~_label_zone(_r, _c)


def _plain(colour: np.ndarray, base: np.ndarray) -> bool:
    return np.abs(colour - base).max() <= 25


def _plausible_background(colour: np.ndarray, base: np.ndarray) -> bool:
    """Tell a plain or tinted square from a dialog covering the board.

    Highlights are bright, saturated tints. Dialogs are dark, grey or white.
    """
    if _plain(colour, base):
        return True
    high, low = float(colour.max()), float(colour.min())
    return high >= 0.6 * float(base.max()) and (high - low) >= 0.25 * high


def _local_range(images: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Smallest and largest value around every pixel, for a stack of images."""
    low = np.stack([cv2.erode(i, _NEIGHBOURS, borderType=cv2.BORDER_REPLICATE) for i in images])
    high = np.stack([cv2.dilate(i, _NEIGHBOURS, borderType=cv2.BORDER_REPLICATE) for i in images])
    return low, high


def _outside(values: np.ndarray, low: np.ndarray, high: np.ndarray) -> np.ndarray:
    return ((values < low - _MISMATCH) | (values > high + _MISMATCH)).any(axis=-1)


class Recognizer:
    def __init__(self, templates: Templates, white_at_bottom: bool) -> None:
        self.templates = templates
        self.white_at_bottom = white_at_bottom
        self._drawn: dict[bytes, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
        # The last picture and result of every cell, so unchanged ones cost nothing.
        self._cells: dict[tuple[int, int], tuple[np.ndarray, str, float, bool]] = {}

    def _pieces_on(self, background: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """All 12 pieces drawn on a background colour, with their local ranges."""
        key = background.tobytes()
        if key not in self._drawn:
            if len(self._drawn) >= 32:      # odd colours come and go, do not hoard them
                self._drawn.clear()
            t = self.templates
            drawn = np.where(t.masks[..., None], t.colours, background).astype(np.int16)
            self._drawn[key] = (drawn, *_local_range(drawn))
        return self._drawn[key]

    def _scores(self, square: np.ndarray, background: np.ndarray, valid: np.ndarray) -> np.ndarray:
        """Share of wrong pixels for the empty square (first) and each of PIECES.

        A pixel is right if its colour occurs right next to it in the other picture,
        which forgives a board that is a pixel or two off or slightly resized. Both
        directions are checked, so neither picture may contain anything extra.
        """
        off = np.abs(square - background).max(axis=2) > _MISMATCH
        empty = (off & valid).sum() / valid.sum()
        if empty < 0.02:
            return np.concatenate([[empty], np.ones(12)])
        drawn, low, high = self._pieces_on(background)
        seen_low, seen_high = _local_range(square[None])
        wrong = _outside(square, low, high) | _outside(drawn, seen_low, seen_high)
        pieces = (wrong & valid).sum(axis=(1, 2)) / valid.sum()
        return np.concatenate([[empty], pieces])

    def _read_cell(self, picture: np.ndarray, row: int, col: int) -> tuple[str, float, bool]:
        """Return the symbol, its error, and whether the square is highlighted."""
        background = background_colour(picture)
        scores = self._scores(picture, background, _valid[row, col])
        first, second = np.argsort(scores)[:2]
        base = self.templates.light if (row + col) % 2 == 0 else self.templates.dark
        error = float(scores[first])
        if (error > MAX_ERROR or scores[second] - scores[first] < MIN_MARGIN
                or not _plausible_background(background, base)):
            return UNREADABLE, error, False
        return EMPTY if first == 0 else PIECES[first - 1], error, not _plain(background, base)

    def read(self, board: np.ndarray) -> BoardReading:
        squares = split_squares(board).astype(np.int16)
        symbols, errors, tinted = [UNREADABLE] * 64, [1.0] * 64, set()
        for row in range(8):
            for col in range(8):
                picture = squares[row, col]
                known = self._cells.get((row, col))
                if known is None or not np.array_equal(known[0], picture):
                    known = (picture, *self._read_cell(picture, row, col))
                    self._cells[row, col] = known
                square = square_at(row, col, self.white_at_bottom)
                symbols[square], errors[square] = known[1], known[2]
                if known[3]:
                    tinted.add(square)
        return BoardReading(tuple(symbols), tuple(errors), frozenset(tinted))


def _on_label_line(pixels: np.ndarray, light: np.ndarray, dark: np.ndarray) -> np.ndarray:
    """True for pixels that are a blend of the two square colours, as labels are."""
    axis = (light - dark).astype(np.float32)
    along = ((pixels - dark) @ axis) / max(float(axis @ axis), 1.0)
    nearest = dark + np.clip(along, 0, 1)[..., None] * axis
    return np.abs(pixels - nearest).max(axis=-1) <= _PIECE_STEP


def learn_templates(board: np.ndarray, white_at_bottom: bool) -> Templates:
    """Build piece cut-outs from a board image showing the starting position."""
    squares = split_squares(board).astype(np.int16)
    empty = [(r, c) for r in range(2, 6) for c in range(8)]
    colours = {rc: background_colour(squares[rc]) for rc in empty}
    light = np.median([v for (r, c), v in colours.items() if (r + c) % 2 == 0], axis=0)
    dark = np.median([v for (r, c), v in colours.items() if (r + c) % 2 == 1], axis=0)
    light, dark = light.astype(np.int16), dark.astype(np.int16)
    if light.sum() <= dark.sum() + 30:
        raise CalibrationError(
            "The squares do not alternate light and dark. Check the selected rectangle.")

    start = chess.Board()
    samples: dict[str, list[tuple[np.ndarray, np.ndarray]]] = {p: [] for p in PIECES}
    for r in range(8):
        for c in range(8):
            square = squares[r, c]
            base = light if (r + c) % 2 == 0 else dark
            if np.abs(background_colour(square) - base).max() > 25:
                raise CalibrationError(
                    "A square is highlighted or covered. Show the starting position of a "
                    "new game, with nothing on top of the board, before any move.")
            mask = np.abs(square - base).max(axis=2) > _PIECE_STEP
            zone = _label_zone(r, c)
            mask[zone] &= ~_on_label_line(square[zone], light, dark)
            mask[:2] = mask[-2:] = False
            mask[:, :2] = mask[:, -2:] = False
            piece = start.piece_at(square_at(r, c, white_at_bottom))
            has_piece = mask.mean() > 0.08
            if has_piece != (piece is not None):
                raise CalibrationError(
                    "This is not the starting position. Start a new game and try again.")
            if piece:
                samples[piece.symbol()].append((square, mask))

    cutouts, masks = [], []
    for symbol in PIECES:
        images = np.stack([s for s, _ in samples[symbol]])
        votes = np.stack([m for _, m in samples[symbol]])
        mask = votes.mean(axis=0) > 0.5
        weight = votes[..., None].astype(np.float32)
        colour = (images * weight).sum(axis=0) / np.maximum(weight.sum(axis=0), 1)
        cutouts.append(np.rint(colour).astype(np.uint8))
        masks.append(mask)
    templates = Templates(np.stack(cutouts), np.stack(masks), light, dark)

    white, black = (np.mean([templates.colours[i][templates.masks[i]].mean() for i in group])
                    for group in (range(6), range(6, 12)))
    if white <= black:
        side = "Black" if white_at_bottom else "White"
        raise CalibrationError(f"It looks like {side} is at the bottom, not the other way round.")

    reading = Recognizer(templates, white_at_bottom).read(board)
    if not reading.complete or reading.placement() != start.board_fen():
        raise CalibrationError(
            "The saved pieces could not be told apart reliably. Zoom in on the board and retry.")
    return templates
