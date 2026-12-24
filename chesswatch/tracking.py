"""Keeps the game state by finding the legal moves that explain what is on the board.

Nothing is guessed. A change is accepted only if every explanation leads to the same
game state. Otherwise the tracker keeps its last known position and says so.
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum, auto

import chess

from .recognition import EMPTY, UNREADABLE, BoardReading


class Kind(Enum):
    UNCHANGED = auto()
    MOVES = auto()          # one or more legal moves were played
    TAKEBACK = auto()
    NEW_GAME = auto()
    RESYNCED = auto()       # the position was set by the user
    COVERED = auto()        # something hides part of the board
    OUT_OF_SYNC = auto()    # no single legal explanation
    UNCONFIRMED = auto()    # looks like a move, but may be a piece that is being dragged

    @property
    def in_sync(self) -> bool:
        return self not in (Kind.COVERED, Kind.OUT_OF_SYNC, Kind.UNCONFIRMED)


@dataclass(frozen=True)
class Update:
    kind: Kind
    moves: tuple[str, ...] = ()     # in standard notation, oldest first
    undone: int = 0                 # number of moves taken back
    flipped: bool = False           # the board is now seen from the other side
    reason: str = ""


class ResyncError(Exception):
    """The position cannot be set as asked."""


class _Seen:
    """A reading as bitboards, so thousands of positions can be compared quickly."""

    def __init__(self, reading: BoardReading) -> None:
        self.known = 0
        self.white = self.black = 0
        self.types = [0] * 6
        for square, symbol in enumerate(reading.symbols):
            if symbol == UNREADABLE:
                continue
            bit = 1 << square
            self.known |= bit
            if symbol != EMPTY:
                piece = chess.Piece.from_symbol(symbol)
                self.types[piece.piece_type - 1] |= bit
                if piece.color:
                    self.white |= bit
                else:
                    self.black |= bit

    def fits(self, board: chess.Board) -> bool:
        known = self.known
        return (board.occupied_co[chess.WHITE] & known == self.white
                and board.occupied_co[chess.BLACK] & known == self.black
                and board.pawns & known == self.types[0]
                and board.knights & known == self.types[1]
                and board.bishops & known == self.types[2]
                and board.rooks & known == self.types[3]
                and board.queens & known == self.types[4]
                and board.kings & known == self.types[5])


@dataclass
class _Explanation:
    board: chess.Board
    update: Update

    def state(self) -> tuple:
        """What decides the rest of the game. Equal states are the same explanation."""
        b = self.board
        ep = b.ep_square if b.has_legal_en_passant() else None
        return b.board_fen(), b.turn, b.clean_castling_rights(), ep

    def matches_highlight(self, tinted: frozenset[int]) -> bool:
        if not self.board.move_stack:
            return not tinted
        move = self.board.peek()
        return {move.from_square, move.to_square} <= tinted

    def looks_dragged(self, reading: BoardReading) -> bool:
        """True if squares are highlighted, but not the ones this move would highlight.

        A piece held over a square looks as if it had moved there. The site highlights
        both squares only when the move is really played.
        """
        if not self.update.moves or not reading.tinted:
            return False
        move, before = self.board.peek(), self.board.copy()
        before.pop()
        expected = {move.from_square, move.to_square}
        if before.is_castling(move):
            expected = {move.from_square}       # sites differ on the second square
        return not expected <= reading.tinted | set(reading.unreadable)


def _forward(start: chess.Board, seen: _Seen, depth: int) -> Iterator[chess.Board]:
    """Positions that fit after 1 to depth legal moves."""
    board = start.copy()

    def search(left: int) -> Iterator[chess.Board]:
        for move in list(board.legal_moves):
            board.push(move)
            if seen.fits(board):
                yield board.copy()
            if left > 1:
                yield from search(left - 1)
            board.pop()

    yield from search(depth)


def _san_since(board: chess.Board, plies: int) -> tuple[str, ...]:
    """Names of the last moves on a board."""
    replay = board.copy()
    moves = [replay.pop() for _ in range(plies)][::-1]
    names = []
    for move in moves:
        names.append(replay.san(move))
        replay.push(move)
    return tuple(names)


class Tracker:
    """The source of truth for the game. Use it from one thread."""

    def __init__(self) -> None:
        self.board = chess.Board()
        # Moves that were taken back, next one first. Stepping through the move list
        # on the site looks like takebacks, and this lets a jump forward be followed.
        self._undone: list[chess.Move] = []

    def observe(self, reading: BoardReading, lasting: bool = False) -> Update:
        """Compare the board with the game and follow what happened.

        lasting means the picture has not changed for a while. A move is then accepted
        even if the highlighted squares do not confirm it.
        """
        seen = _Seen(reading)
        if seen.fits(self.board):
            if reading.complete:
                return Update(Kind.UNCHANGED)
            return self._covered(reading)

        options = list(self._explanations(seen, reading.complete))
        if not options and reading.complete:
            options = list(self._takeback_and_move(seen))
        explanation = self._single(options, reading)
        if explanation is None and not reading.complete:
            return self._covered(reading)
        if explanation is None:
            explanation = self._from_the_other_side(reading)
        if explanation is None:
            return Update(Kind.OUT_OF_SYNC, reason="No single legal move explains this position.")
        if explanation.update.kind is not Kind.NEW_GAME and not lasting \
                and explanation.looks_dragged(reading):
            return Update(Kind.UNCONFIRMED, explanation.update.moves)
        self._accept(explanation)
        return explanation.update

    def resync(self, reading: BoardReading, turn: chess.Color, castling: str) -> Update:
        """Start again from what is on the board, with details only the user knows.

        castling is the FEN field, such as "KQkq" or "-".
        """
        if not reading.complete:
            raise ResyncError("Part of the board cannot be read. Uncover it and try again.")
        board = chess.Board(None)
        board.set_board_fen(reading.placement())
        board.turn = turn
        try:
            board.set_castling_fen(castling)
        except ValueError:
            raise ResyncError(f"'{castling}' is not valid. Use letters from KQkq, or -.")
        if board.castling_rights != board.clean_castling_rights():
            raise ResyncError("Castling is only possible while that king and rook are "
                              "on their starting squares.")
        if not board.is_valid():
            problem = board.status()
            if problem & chess.STATUS_OPPOSITE_CHECK:
                raise ResyncError("The side that just moved would be in check. "
                                  "Is it the other side's turn?")
            raise ResyncError(f"This is not a legal position ({problem!s}).")
        self.board, self._undone = board, []
        return Update(Kind.RESYNCED)

    @staticmethod
    def _covered(reading: BoardReading) -> Update:
        hidden = reading.unreadable
        if len(hidden) > 32:
            return Update(Kind.COVERED, reason="The board is not visible at its saved place.")
        names = " ".join(chess.square_name(s) for s in hidden)
        return Update(Kind.COVERED, reason=f"Cannot read {names}.")

    def _explanations(self, seen: _Seen, complete: bool) -> Iterator[_Explanation]:
        """Everything that could have happened, most ordinary first."""
        single = [_Explanation(b, Update(Kind.MOVES, _san_since(b, 1)))
                  for b in _forward(self.board, seen, 1)]
        yield from single

        board = self.board.copy()
        for undone in range(1, len(board.move_stack) + 1):
            board.pop()
            if seen.fits(board):
                # Clearing a longer game is a new game rather than a takeback.
                restart = undone > 2 and board.fen() == chess.STARTING_FEN
                yield _Explanation(board.copy(), Update(Kind.NEW_GAME) if restart
                                   else Update(Kind.TAKEBACK, undone=undone))

        board = self.board.copy()
        for plies, move in enumerate(self._undone, 1):
            board.push(move)
            if seen.fits(board):
                yield _Explanation(board.copy(), Update(Kind.MOVES, _san_since(board, plies)))

        # A second move always shows, unless it happened under something that covers it.
        if not (single and complete):
            for board in _forward(self.board, seen, 2):
                plies = len(board.move_stack) - len(self.board.move_stack)
                yield _Explanation(board, Update(Kind.MOVES, _san_since(board, plies)))

        yield from self._new_game(seen)

    def _takeback_and_move(self, seen: _Seen) -> Iterator[_Explanation]:
        """A takeback followed at once by another move.

        This also repairs the one case where two moves seen as a single step have two
        possible histories: d3 exd3 and d4 exd3 en passant leave the same position.
        """
        board = self.board.copy()
        for undone in range(1, min(4, len(board.move_stack)) + 1):
            board.pop()
            for found in _forward(board, seen, 1):
                yield _Explanation(found, Update(Kind.TAKEBACK, _san_since(found, 1), undone))

    @staticmethod
    def _new_game(seen: _Seen, flipped: bool = False) -> Iterator[_Explanation]:
        start = chess.Board()
        if seen.fits(start):
            yield _Explanation(start, Update(Kind.NEW_GAME, flipped=flipped))
        for board in _forward(start, seen, 2):
            names = _san_since(board, len(board.move_stack))
            yield _Explanation(board, Update(Kind.NEW_GAME, names, flipped=flipped))

    @staticmethod
    def _single(everything: list[_Explanation],
                reading: BoardReading) -> _Explanation | None:
        """The best explanation, or None if there is none or they lead to different games."""
        # The same pieces can still mean a different turn or different castling rights.
        # The highlighted last move is real evidence, so it is used first. Without it, a
        # new game that nobody saw start is less likely than the current one going on.
        highlighted = [e for e in everything if e.matches_highlight(reading.tinted)]
        ongoing = [e for e in everything if e.update.kind is not Kind.NEW_GAME]
        states = {e.state() for e in everything}
        for options in ((highlighted, everything) if len(states) == 1 else (highlighted, ongoing)):
            if len({e.state() for e in options}) == 1:
                return options[0]
        return None

    def _from_the_other_side(self, reading: BoardReading) -> _Explanation | None:
        """Notice that the board was flipped, usually by a new game as the other colour."""
        turned = reading.rotated()
        seen = _Seen(turned)
        if seen.fits(self.board):
            return _Explanation(self.board, Update(Kind.UNCHANGED, flipped=True))
        return self._single(list(self._new_game(seen, flipped=True)), turned)

    def _accept(self, explanation: _Explanation) -> None:
        old, new, update = self.board.move_stack, explanation.board.move_stack, explanation.update
        if update.kind is Kind.TAKEBACK:
            self._undone = [] if update.moves else old[len(new):] + self._undone
        elif update.kind is Kind.MOVES:
            played = new[len(old):]
            follows = self._undone[:len(played)] == played
            self._undone = self._undone[len(played):] if follows else []
        elif update.kind is Kind.NEW_GAME:
            self._undone = []
        self.board = explanation.board
