"""Weaker moves on purpose, for example to practise saving a bad position."""
from __future__ import annotations

import math
from collections.abc import Sequence

import chess

LEVELS = {10: "Blunder", 30: "Big mistake", 50: "Mistake", 70: "Inaccuracy",
          85: "Small slip", 100: "Best move"}         # accuracy in percent, and its name
_LIMIT = 1500       # centipawns. Beyond this a position is simply won or lost.


def loss_for_accuracy(accuracy: int) -> int:
    """How many centipawns a move of this accuracy gives away, starting from equality.

    Uses the formulas published by Lichess, which turn a score into winning chances and
    lost winning chances into the accuracy of a move.
    """
    lost_chances = math.log(103.1668 / (accuracy + 3.1669)) / 0.04354 / 100
    left = 0.5 - lost_chances
    return round(math.log((1 - left) / left) / 0.00368208)


def describe_accuracy(accuracy: int) -> str:
    if accuracy == 100:
        return "Always the best move."
    name = LEVELS[min((level for level in LEVELS if level < 100),
                      key=lambda level: abs(level - accuracy))]
    pawns = loss_for_accuracy(accuracy) / 100
    amount = f"about {pawns:.1f}" if pawns >= 0.1 else "less than 0.1"
    return f"{name}: {amount} pawns worse than the best move."


def choose_weak(moves: Sequence[tuple[chess.Move, int, bool]],
                loss: int) -> tuple[chess.Move, int]:
    """Pick the move that gives away about loss centipawns. Returns it with its real loss.

    Each move comes with its score for the side to move and whether it allows a forced
    mate. Such moves are avoided if possible, because then nothing is left to save.
    """
    playable = [m for m in moves if not m[2]] or list(moves)
    best = max(min(score, _LIMIT) for _, score, _ in moves)
    options = [(move, max(0, best - max(-_LIMIT, min(score, _LIMIT))))
               for move, score, _ in playable]
    return min(options, key=lambda option: abs(option[1] - loss))
