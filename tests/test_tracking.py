import chess
import pytest

from chesswatch.recognition import BoardReading
from chesswatch.tracking import Kind, ResyncError, Tracker


def look(board, hide=(), tinted=None):
    """What recognition would report for a position."""
    symbols = [board.piece_at(s).symbol() if board.piece_at(s) else "." for s in chess.SQUARES]
    for name in hide:
        symbols[chess.parse_square(name)] = "?"
    marks = frozenset(chess.parse_square(n) for n in tinted) if tinted is not None else frozenset()
    return BoardReading(tuple(symbols), (0.0,) * 64, marks)


def after(*moves, start=None):
    board = chess.Board(start) if start else chess.Board()
    for move in moves:
        board.push_san(move)
    return board


def tracker_at(*moves, start=None):
    """A tracker that followed the game one move at a time."""
    tracker = Tracker()
    board = chess.Board(start) if start else chess.Board()
    tracker.board = board.copy()
    for move in moves:
        board.push_san(move)
        assert tracker.observe(look(board)).moves == (move,)
    return tracker


def follow(tracker, *moves):
    """Play moves on a copy, show only the result, and check the state matches."""
    target = tracker.board.copy()
    for move in moves:
        target.push_san(move)
    update = tracker.observe(look(target))
    assert update.kind is Kind.MOVES and update.moves == moves
    assert tracker.board.fen() == target.fen()
    return update


# --- ordinary moves -----------------------------------------------------------

def test_single_moves_and_captures():
    tracker = tracker_at("e4", "d5", "exd5", "Qxd5", "Nc3")
    assert tracker.board.fen() == after("e4", "d5", "exd5", "Qxd5", "Nc3").fen()


def test_two_moves_at_once():
    follow(Tracker(), "e4", "e5")
    follow(tracker_at("e4", "d5"), "exd5", "Qxd5")       # recapture on the same square


def test_nothing_changed():
    assert tracker_at("e4").observe(look(after("e4"))).kind is Kind.UNCHANGED


# --- castling -----------------------------------------------------------------

READY = "r3k2r/pppqbppp/2npbn2/4p3/4P3/2NPBN2/PPPQBPPP/R3K2R w KQkq - 0 1"


@pytest.mark.parametrize("white", ["O-O", "O-O-O"])
@pytest.mark.parametrize("black", ["O-O", "O-O-O"])
def test_castling_both_sides(white, black):
    tracker = tracker_at(white, black, start=READY)
    assert tracker.board.castling_rights == 0
    follow(tracker_at(start=READY), white, black)        # both in one step


def test_half_finished_castling_is_not_accepted():
    board = chess.Board(READY)
    board.remove_piece_at(chess.E1)
    board.set_piece_at(chess.G1, chess.Piece.from_symbol("K"))    # the rook has not moved yet
    tracker = tracker_at(start=READY)
    assert tracker.observe(look(board)).kind is Kind.OUT_OF_SYNC
    follow(tracker, "O-O")                               # and it recovers by itself


def test_castling_rights_are_lost_after_a_rook_moves():
    tracker = tracker_at("Rg1", "a6", "Rh1", "a5", start=READY)
    assert tracker.board.has_queenside_castling_rights(chess.WHITE)
    assert not tracker.board.has_kingside_castling_rights(chess.WHITE)


# --- en passant ---------------------------------------------------------------

def test_en_passant_by_white_and_black():
    tracker = tracker_at("e4", "a6", "e5", "d5", "exd6")
    assert tracker.board.piece_at(chess.D5) is None
    tracker = tracker_at("a3", "e5", "a4", "e4", "d4", "exd3")
    assert tracker.board.piece_at(chess.D4) is None


def test_en_passant_in_a_two_move_step():
    tracker = tracker_at("e4", "a6", "e5")
    target = after("e4", "a6", "e5", "d5", "exd6")
    assert tracker.observe(look(target)).kind is Kind.MOVES
    assert tracker.board.fen() == target.fen()


def test_late_en_passant_is_refused():
    tracker = tracker_at("e4", "a6", "e5", "d5", "h3", "h6")
    fake = tracker.board.copy()
    fake.remove_piece_at(chess.E5)
    fake.remove_piece_at(chess.D5)
    fake.set_piece_at(chess.D6, chess.Piece.from_symbol("P"))
    assert tracker.observe(look(fake)).kind is Kind.OUT_OF_SYNC


# --- promotion ----------------------------------------------------------------

@pytest.mark.parametrize("move", ["b8=Q", "b8=R", "b8=B", "b8=N", "bxa8=Q", "bxa8=N"])
def test_white_promotion(move):
    tracker = tracker_at(move, start="r7/1P5k/8/8/8/8/8/1K6 w - - 0 1")
    assert tracker.board.peek().promotion


@pytest.mark.parametrize("move", ["g1=Q", "g1=N", "gxh1=R"])
def test_black_promotion(move):
    tracker_at(move, start="6k1/8/8/8/8/8/K5p1/7R b - - 0 1")


def test_promotion_with_the_choice_hidden_waits():
    start = "7k/1P6/8/8/8/8/8/K7 w - - 0 1"
    tracker = tracker_at(start=start)
    assert tracker.observe(look(after("b8=N", start=start), hide=["b8"])).kind is Kind.COVERED
    follow(tracker, "b8=N")


def test_pawn_on_the_last_rank_before_choosing_is_not_accepted():
    tracker = tracker_at(start="7k/1P6/8/8/8/8/8/K7 w - - 0 1")
    board = tracker.board.copy()
    board.remove_piece_at(chess.B7)
    board.set_piece_at(chess.B8, chess.Piece.from_symbol("P"))
    assert tracker.observe(look(board)).kind is Kind.OUT_OF_SYNC


# --- takebacks and stepping through the game ----------------------------------

@pytest.mark.parametrize("undone", [1, 2, 3])
def test_takeback(undone):
    moves = ["e4", "e5", "Nf3", "Nc6", "Bb5"]
    tracker = tracker_at(*moves)
    update = tracker.observe(look(after(*moves[:-undone])))
    assert (update.kind, update.undone) == (Kind.TAKEBACK, undone)
    assert tracker.board.fen() == after(*moves[:-undone]).fen()


def test_takeback_restores_castling_and_captured_pieces():
    tracker = tracker_at("O-O", start=READY)
    assert tracker.observe(look(chess.Board(READY))).kind is Kind.TAKEBACK
    assert tracker.board.fen() == chess.Board(READY).fen()


def test_takeback_is_not_mistaken_for_both_sides_moving_back():
    moves = ["e4", "e5", "Nf3", "Nc6", "Bb5"]
    target = after(*moves[:3])
    tracker = tracker_at(*moves)
    assert tracker.observe(look(target, tinted=["g1", "f3"])).kind is Kind.TAKEBACK
    # Here the highlight shows that the pieces really did go back.
    tracker = tracker_at(*moves)
    assert tracker.observe(look(target, tinted=["b5", "f1"])).moves == ("Nb8", "Bf1")


def test_pawn_moving_twice_is_not_mistaken_for_a_new_game():
    tracker_at("d3", "e5", "d4")                         # looks like a new game with 1.d4 e5


def test_takeback_and_another_move_in_one_step():
    tracker = tracker_at("e4", "e5", "Nf3", "Nc6")
    update = tracker.observe(look(after("e4", "e5", "Nc3")))
    assert (update.kind, update.undone, update.moves) == (Kind.TAKEBACK, 2, ("Nc3",))
    assert tracker.board.fen() == after("e4", "e5", "Nc3").fen()


def test_takeback_into_an_en_passant_that_was_seen_as_one_step():
    start = "4k3/8/8/8/4p3/8/3P1P2/4K3 w - - 0 1"
    tracker = tracker_at(start=start)
    tracker.observe(look(after("d4", "exd3", start=start)))      # or was it d3 exd3?
    tracker.observe(look(after("d4", "exd3", "f4", start=start)))
    tracker.observe(look(after("d4", start=start)))
    assert tracker.board.fen() == after("d4", start=start).fen()


def test_different_move_after_a_takeback():
    tracker = tracker_at("e4", "e5", "Nf3")
    tracker.observe(look(after("e4", "e5")))
    follow(tracker, "Nc3")


def test_jumping_back_and_forward_through_the_move_list():
    moves = ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Ba4"]
    tracker = tracker_at(*moves)
    assert tracker.observe(look(after(*moves[:3]))).undone == 4
    assert tracker.observe(look(after(*moves[:2]))).undone == 1
    update = tracker.observe(look(after(*moves)))
    assert update.kind is Kind.MOVES and update.moves == tuple(moves[2:])
    assert tracker.board.fen() == after(*moves).fen()


# --- new games and a flipped board --------------------------------------------

LONG = ["e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5"]


@pytest.mark.parametrize("moves", [(), ("d4",), ("d4", "d5")])
def test_new_game(moves):
    tracker = tracker_at(*LONG)
    update = tracker.observe(look(after(*moves)))
    assert update.kind is Kind.NEW_GAME and update.moves == moves and not update.flipped
    assert tracker.board.fen() == after(*moves).fen()


@pytest.mark.parametrize("moves", [(), ("e4",), ("d4", "Nf6")])
def test_new_game_as_the_other_colour(moves):
    tracker = tracker_at(*LONG)
    update = tracker.observe(look(after(*moves)).rotated())
    assert update.kind is Kind.NEW_GAME and update.flipped
    assert tracker.board.fen() == after(*moves).fen()


def test_board_flipped_during_a_game():
    tracker = tracker_at(*LONG)
    update = tracker.observe(look(after(*LONG)).rotated())
    assert update.kind is Kind.UNCHANGED and update.flipped
    follow(tracker, "O-O")


# --- never guessing -----------------------------------------------------------

def test_impossible_changes_are_out_of_sync_and_keep_the_position():
    tracker = tracker_at("e4", "e5")
    before = tracker.board.fen()
    board = tracker.board.copy()
    board.remove_piece_at(chess.D1)                      # as if the queen is being dragged
    assert tracker.observe(look(board)).kind is Kind.OUT_OF_SYNC
    assert tracker.board.fen() == before
    follow(tracker, "Qh5")


def test_three_unseen_moves_are_out_of_sync():
    assert Tracker().observe(look(after("e4", "e5", "Nf3"))).kind is Kind.OUT_OF_SYNC


def test_same_pieces_but_different_castling_rights_need_the_highlight():
    # The rooks went out and back. The pieces stand as they did after 1...Nf6, when both
    # sides could still castle, so either a rook moved or four moves were taken back.
    moves = ["Nf3", "Nf6", "Rg1", "Rg8", "Rh1"]
    target = after(*moves, "Rh8")

    tracker = tracker_at(*moves)
    assert tracker.observe(look(target)).kind is Kind.OUT_OF_SYNC

    tracker = tracker_at(*moves)
    assert tracker.observe(look(target, tinted=["g8", "h8"])).moves == ("Rh8",)
    assert not tracker.board.has_kingside_castling_rights(chess.BLACK)

    tracker = tracker_at(*moves)
    assert tracker.observe(look(target, tinted=["g8", "f6"])).kind is Kind.TAKEBACK
    assert tracker.board.has_kingside_castling_rights(chess.BLACK)


def test_a_piece_held_over_a_square_is_not_a_move():
    moves = ["e4", "e5"]
    hover = look(after(*moves, "Bb5"), tinted=["e7", "e5", "f1"])     # f1 is picked up
    tracker = tracker_at(*moves)
    assert tracker.observe(hover).kind is Kind.UNCONFIRMED
    assert tracker.board.fen() == after(*moves).fen()
    assert tracker.observe(look(after(*moves, "Bc4"), tinted=["f1", "c4"])).moves == ("Bc4",)
    # If it stays like that, highlights are probably switched off or used differently.
    assert tracker_at(*moves).observe(hover, lasting=True).moves == ("Bb5",)


@pytest.mark.parametrize("tinted", [["e1", "g1"], ["e1", "h1"]])
def test_castling_is_confirmed_by_either_style_of_highlight(tinted):
    castled = after("O-O", start=READY)
    assert tracker_at(start=READY).observe(look(castled, tinted=tinted)).moves == ("O-O",)


def test_covered_squares():
    tracker = tracker_at("e4", "e5")
    assert tracker.observe(look(tracker.board, hide=["a1", "b1"])).kind is Kind.COVERED
    # The move is clear although unrelated squares are hidden.
    assert tracker.observe(look(after("e4", "e5", "Nf3"), hide=["a8", "h8"])).moves == ("Nf3",)
    # Black may have answered under the cover, so the turn is not certain.
    unsure = look(after("e4", "e5", "Nf3", "Bc5"), hide=["f8", "c5"])
    assert tracker_at("e4", "e5").observe(unsure).kind is Kind.COVERED
    # The destination is hidden, so the bishop could have gone to several squares.
    hidden = look(after("e4", "e5", "Nf3", "Bc5"), hide=["c5", "d6", "b4"])
    assert tracker.observe(hidden).kind is Kind.COVERED
    everything = look(tracker.board, hide=[chess.square_name(s) for s in range(40)])
    assert "not visible" in tracker.observe(everything).reason


def test_checkmate_with_the_kings_hidden():
    tracker = tracker_at("e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6")
    mate = after("e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6", "Qxf7#")
    assert tracker.observe(look(mate, hide=["e8", "f8", "e1", "f1"])).moves == ("Qxf7#",)
    assert tracker.board.is_checkmate()


# --- resync -------------------------------------------------------------------

MIDDLE = "r1bq1b1r/pppp1kpp/2n2n2/8/2B1P3/5p2/PPPP3P/RNBQK1NR b KQ - 1 7"


def test_resync_then_carry_on():
    tracker = Tracker()
    board = chess.Board(MIDDLE)
    assert tracker.observe(look(board)).kind is Kind.OUT_OF_SYNC
    assert tracker.resync(look(board), chess.BLACK, "KQ").kind is Kind.RESYNCED
    assert tracker.board.fen().split()[:4] == board.fen().split()[:4]
    follow(tracker, "d5", "Bxd5+")


@pytest.mark.parametrize("turn, castling, message", [
    (chess.WHITE, "KQ", "other side's turn"),            # Black is in check
    (chess.BLACK, "KQkq", "starting squares"),           # the black king has moved
    (chess.BLACK, "xyz", "not valid"),
])
def test_resync_refuses_nonsense(turn, castling, message):
    tracker = Tracker()
    with pytest.raises(ResyncError, match=message):
        tracker.resync(look(chess.Board(MIDDLE)), turn, castling)
    assert tracker.board.fen() == chess.STARTING_FEN


def test_resync_needs_a_complete_reading():
    with pytest.raises(ResyncError, match="Uncover"):
        Tracker().resync(look(chess.Board(), hide=["e4"]), chess.WHITE, "KQkq")
