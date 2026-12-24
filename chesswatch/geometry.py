"""Rectangles in physical screen pixels, and snapping a rough selection to the board."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


class BoardNotFound(Exception):
    """No 8x8 grid was found near the given rectangle."""


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def moved(self, dx: int, dy: int) -> "Rect":
        return Rect(self.left + dx, self.top + dy, self.width, self.height)

    def crop(self, image: np.ndarray) -> np.ndarray:
        """Cut this rectangle out of an image. It must lie fully inside."""
        h, w = image.shape[:2]
        if self.left < 0 or self.top < 0 or self.right > w or self.bottom > h:
            raise BoardNotFound("The board rectangle reaches outside the image.")
        return image[self.top:self.bottom, self.left:self.right]


# A pixel step counts as an edge when any colour channel changes by more than this.
_EDGE_STEP = 20


def _best_comb(profile: np.ndarray, start: int, size: int, slack: int) -> tuple[float, int, int]:
    """Find the start and length whose 9 evenly spaced lines hit the strongest edges.

    profile[i] is the share of pixels that change between line i-1 and line i.
    """
    best = (-1.0, start, size)
    fractions = np.arange(9) / 8
    for length in range(max(16, size - 2 * slack), size + 2 * slack + 1):
        offsets = np.rint(fractions * length).astype(int)
        for first in range(max(0, start - slack), start + slack + 1):
            lines = first + offsets
            if lines[-1] >= len(profile):
                break
            score = float(profile[lines].mean())
            if score > best[0]:
                best = (score, first, length)
    return best


def snap_to_board(image: np.ndarray, rough: Rect, slack: float = 0.05,
                  min_score: float = 0.6) -> Rect:
    """Refine a rough rectangle so it lands exactly on the board's outer edges.

    Every line of the chess grid is an edge along nearly its full length, which
    pieces, labels and highlights are not, so the grid stands out clearly.
    """
    pad = max(6, round(max(rough.width, rough.height) * slack))
    h, w = image.shape[:2]
    x0, y0 = max(0, rough.left - 3 * pad), max(0, rough.top - 3 * pad)
    x1, y1 = min(w, rough.right + 3 * pad), min(h, rough.bottom + 3 * pad)
    area = image[y0:y1, x0:x1].astype(np.int16)

    # Measure only along the selection itself, so the page around it has no say.
    rows = slice(max(0, rough.top - y0), rough.bottom - y0)
    cols = slice(max(0, rough.left - x0), rough.right - x0)
    step_x = np.abs(np.diff(area[rows], axis=1)).max(axis=2) > _EDGE_STEP
    step_y = np.abs(np.diff(area[:, cols], axis=0)).max(axis=2) > _EDGE_STEP
    # One extra slot at each end lets a board touch the edge of the image.
    profile_x = np.concatenate([[1.0], step_x.mean(axis=0), [1.0]]) if step_x.size else np.zeros(1)
    profile_y = np.concatenate([[1.0], step_y.mean(axis=1), [1.0]]) if step_y.size else np.zeros(1)

    score_x, left, width = _best_comb(profile_x, rough.left - x0, rough.width, pad)
    score_y, top, height = _best_comb(profile_y, rough.top - y0, rough.height, pad)
    if min(score_x, score_y) < min_score or abs(width - height) > 0.02 * width:
        raise BoardNotFound(
            "No chess board was found there. Drag the rectangle along the board's outer edges."
        )
    return Rect(x0 + left, y0 + top, width, height)
