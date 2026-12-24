import chess
import pytest

from chesswatch.accuracy import choose_weak, describe_accuracy, loss_for_accuracy
from chesswatch.config import Config


def test_loss_grows_as_accuracy_falls():
    losses = [loss_for_accuracy(a) for a in range(10, 101, 5)]
    assert losses == sorted(losses, reverse=True)
    assert 900 < losses[0] < 1050 and 150 < loss_for_accuracy(50) < 190 and losses[-1] == 0


def moves(*scores):
    """Moves with their scores. None stands for a move that allows a forced mate."""
    names = [chess.Move.from_uci(f"a1{chess.square_name(s)}") for s in range(8, 8 + len(scores))]
    return [(m, -99_990 if s is None else s, s is None) for m, s in zip(names, scores)]


@pytest.mark.parametrize("scores, loss, index, real", [
    ((30, 0, -140, -900), 170, 2, 170),     # exactly as wanted
    ((30, 20, -900), 170, 1, 10),           # nothing close: rather too good than hopeless
    ((30, -140, None), 2000, 1, 170),       # never into a forced mate ...
    ((None, None), 170, 0, 0),              # ... unless there is nothing else
    ((99_995, 400, 380), 1000, 1, 1100),    # giving away a forced mate
    ((-600,), 170, 0, 0),                   # the only move
])
def test_choice(scores, loss, index, real):
    options = moves(*scores)
    assert choose_weak(options, loss) == (options[index][0], real)


@pytest.mark.parametrize("accuracy, text", [
    (100, "Always the best move."),
    (98, "Small slip: less than 0.1 pawns worse than the best move."),
    (70, "Inaccuracy: about 0.9 pawns worse than the best move."),
    (62, "Inaccuracy: about 1.2 pawns worse than the best move."),
    (10, "Blunder: about 9.7 pawns worse than the best move."),
])
def test_descriptions(accuracy, text):
    assert describe_accuracy(accuracy) == text


def test_who_gets_weaker_moves():
    config = Config(accuracy=50)
    loss = loss_for_accuracy(50)
    white_below, black_below = (chess.WHITE, True), (chess.BLACK, False)
    for side, expected in (("bottom", [loss, None, loss]), ("white", [loss, None, None]),
                           ("black", [None, loss, loss]), ("both", [loss, loss, loss])):
        config.show_moves_for = side
        assert [config.loss(*case) for case in (white_below, (chess.BLACK, True),
                                                black_below)] == expected, side
    assert Config().accuracy == 100 and Config().loss(*white_below) is None
