"""The control window with real threads, a drawn board and a small fake engine."""
import sys
import time
from dataclasses import replace
from pathlib import Path

import chess
import pytest
from PyQt6.QtWidgets import QApplication, QFileDialog

from chesswatch import calibration as cal
from chesswatch.app import Controller, _open_engine
from chesswatch.capture import CaptureError
from chesswatch.config import Config
from chesswatch.engine import Engine, EngineInfo
from chesswatch.ui import ControlWindow, ResyncDialog, likely_turn, possible_castling
from test_tracking import look
from test_watcher import Screen

FAKE = str(Path(__file__).parent / "fake_engine.py")
MIDDLE = "r1bq1b1r/pppp1kpp/2n2n2/8/2B1P3/5p2/PPPP3P/RNBQK1NR b KQ - 0 1"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class Desk:
    """A control window looking at a drawn board."""

    def __init__(self, calibration, folder, config=None, open_engine=None):
        cal.save(calibration, folder)
        self.folder, self.board = folder, chess.Board()
        self.screen = Screen(calibration.templates)
        self.show()
        self.saved = []
        self.locked = False
        self.desktop = folder.parent / "desktop"        # never the real one
        self.desktop.mkdir(exist_ok=True)
        self.monitors = [(0, 0, 1919, 1079, 1.0)]
        desk = self

        class Capture:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                pass

            def grab(self, rect):
                if desk.locked:
                    raise CaptureError("access denied")
                return desk.screen.frame

        def fake_engine(config, on_result, on_error):
            return Engine([sys.executable, FAKE, "normal"], config.think_ms, on_result, on_error)

        self.window = ControlWindow(config or Config(captures_per_second=30),
                                    Controller(Capture, open_engine or fake_engine),
                                    lambda c: self.saved.append(replace(c)), folder,
                                    lambda: self.monitors, self.desktop)

    def show(self):
        self.screen.frame = self.screen.draw(self.board)

    def play(self, *moves):
        for move in moves:
            self.board.push_san(move)
        self.show()

    def until(self, condition, seconds=8):
        end = time.monotonic() + seconds
        while not condition():
            assert time.monotonic() < end, f"timed out, status: {self.window.status.text()}"
            QApplication.processEvents()
            time.sleep(0.005)

    def until_answered(self):
        w = self.window
        self.until(lambda: w._current_fen == self.board.fen() and w._result is not None
                   and w._result.fen == self.board.fen())


@pytest.fixture()
def desk(app, calibration, tmp_path):
    desks = []

    def make(**options):
        desks.append(Desk(calibration, tmp_path / "calibration", **options))
        return desks[-1]

    yield make
    for d in desks:
        d.window.close()


def test_a_session_from_start_to_stop(desk):
    d = desk()
    w = d.window
    w.start_button.click()
    d.until_answered()
    assert w.start_button.text() == "Stop" and w.fen.text() == chess.STARTING_FEN
    first = w.overlay.move_shown
    assert first in d.board.legal_moves and w.best.text() == d.board.san(first)
    assert w.evaluation.text() == "+0.25" and 0.5 < w.meter.share < 0.55

    d.play("e4")                                         # Black's turn: no move for White
    d.until_answered()
    assert w.overlay.move_shown is None and w.best.text() == "–"
    assert w.evaluation.text() == "-0.25" and 0.45 < w.meter.share < 0.5

    d.play("e5")
    d.until_answered()
    assert w.overlay.move_shown in d.board.legal_moves
    w.start_button.click()
    d.until(lambda: not w.controller.running and w.start_button.text() == "Start")
    assert w.overlay.move_shown is None and not w.overlay.isVisible()
    assert w.meter.share is None and w.best.text() == "–"


def test_overlay_is_cleared_as_soon_as_the_board_changes(desk):
    d = desk()
    w = d.window
    w.start_button.click()
    d.until_answered()
    seen = []
    w.controller.changed.connect(lambda: seen.append(w.overlay.move_shown))
    w.controller.answered.connect(lambda result: seen.append(result.fen))
    d.play("e4", "e5")
    d.until_answered()
    d.until(lambda: len(seen) >= 2)                      # this listener is told after the window
    assert seen == [None, d.board.fen()]                 # cleared first, then the new answer


def test_late_answers_are_ignored(desk):
    d = desk()
    w = d.window
    w.start_button.click()
    d.until_answered()
    old = w._result
    w._on_changed()
    w._on_answered(old)
    assert w.overlay.move_shown is None


def test_choices_apply_at_once_and_are_saved(desk):
    d = desk()
    w = d.window
    w.start_button.click()
    d.play("e4")
    d.until_answered()
    shown = {}
    for value in ("both", "white", "black", "bottom"):
        w.side.choose(value)
        shown[value] = w.overlay.move_shown is not None
    assert shown == {"both": True, "white": False, "black": True, "bottom": False}
    w.mode.choose("squares")
    assert d.saved[-1].overlay_mode == "squares" and d.saved[-1].show_moves_for == "bottom"
    before = w._result
    w.think.number.setValue(900)
    d.until(lambda: w._result is not before)             # the same position is searched again
    assert d.saved[-1].think_ms == 900


def test_playing_black_turns_the_board_and_is_remembered(desk):
    d = desk()
    w = d.window
    w.start_button.click()
    d.until_answered()
    d.screen.white_at_bottom = False
    d.play("d4")
    d.until_answered()
    assert w.overlay.move_shown is not None              # Black is at the bottom now
    assert cal.load(d.folder).white_at_bottom is False


def test_out_of_sync_and_resync(desk, monkeypatch):
    d = desk()
    w = d.window
    d.board = chess.Board(MIDDLE)
    d.show()
    w.start_button.click()
    d.until(lambda: "Out of sync" in w.status.text())
    assert w.overlay.move_shown is None

    def answer(dialog):
        dialog.black.setChecked(True)
        assert [k for k, box in dialog.rights.items() if box.isEnabled()] == ["K", "Q"]
        return ResyncDialog.DialogCode.Accepted
    monkeypatch.setattr(ResyncDialog, "exec", answer)
    w.resync_button.click()
    d.until_answered()
    assert "Black to move, in check" in w.status.text() and w.fen.text() == MIDDLE


def test_resync_uses_the_board_as_it_is_now(desk, monkeypatch):
    d = desk()
    w = d.window
    d.board = chess.Board(MIDDLE)
    d.show()
    w.start_button.click()
    d.until(lambda: "Out of sync" in w.status.text())
    d.play("d5", "Bxd5+")                                # the game goes on meanwhile
    d.until(lambda: w.controller.reading.symbols == look(d.board).symbols)
    shown = []

    def answer(dialog):
        shown.append(dialog.findChildren(type(w.status))[1].text())
        dialog.black.setChecked(True)
        return ResyncDialog.DialogCode.Accepted
    monkeypatch.setattr(ResyncDialog, "exec", answer)
    w.resync_button.click()
    d.until(lambda: "In sync" in w.status.text())
    assert shown == [look(d.board).diagram()]
    # The move counters at the end of a FEN cannot be known after a resync.
    assert w.fen.text().split()[:4] == d.board.fen().split()[:4]


def test_resync_is_refused_if_the_board_changed_meanwhile(desk, monkeypatch):
    d = desk()
    w = d.window
    d.board = chess.Board(MIDDLE)
    d.show()
    w.start_button.click()
    d.until(lambda: "Out of sync" in w.status.text())

    def answer(dialog):
        d.play("d5")                                     # while the dialog is open
        d.until(lambda: w.controller.reading.symbols == look(d.board).symbols)
        return ResyncDialog.DialogCode.Accepted
    monkeypatch.setattr(ResyncDialog, "exec", answer)
    w.resync_button.click()
    d.until(lambda: "changed while you were choosing" in w.status.text())


@pytest.mark.parametrize("share, left, right", [(0.5, 242, 23), (0.95, 242, 23), (0.0, 23, 23),
                                                (None, 71, 71)])
def test_meter_colours(app, share, left, right):
    from chesswatch.widgets import Meter
    meter = Meter()
    meter.resize(400, 26)
    meter.show_share(share)
    image = meter.grab().toImage()
    # Sampled near the top edge, away from the numbers.
    assert (image.pixelColor(100, 3).red(), image.pixelColor(396, 8).red()) == (left, right)


def test_meter_shows_mates_and_results_instead_of_100_percent(app):
    from chesswatch.widgets import Meter
    meter = Meter()
    for args, labels in (((0.53,), ("53%", "47%")), ((0.9999,), ("99%", "1%")),
                         ((1.0, "M2"), ("M2", "")), ((0.0, "M1"), ("", "M1")),
                         ((0.0, "0-1"), ("", "0-1")), ((None,), ("", ""))):
        meter.show_share(*args)
        assert meter.labels() == labels


def test_mate_reaches_the_window(desk):
    import chess.engine
    d = desk()
    w = d.window
    w.start_button.click()
    d.until_answered()
    for mate, text, labels in ((2, "M2", ("M2", "")), (-1, "-M1", ("", "M1"))):
        w._on_answered(replace(w._result, score=chess.engine.Mate(mate)))
        assert w.evaluation.text() == text and w.meter.labels() == labels


def test_thinking_ahead_updates_the_window_and_can_be_switched_off(desk):
    def open_engine(config, on_result, on_error):
        return Engine([sys.executable, FAKE, "deepen"], 50, on_result, on_error,
                      think_ahead=config.think_ahead)
    d = desk(open_engine=open_engine)
    w = d.window
    w.start_button.click()
    d.until_answered()
    d.until(lambda: w._result.ahead and w._result.depth > 15)
    assert w.overlay.move_shown == w._result.move
    w.ahead.setChecked(False)
    assert d.saved[-1].think_ahead is False
    d.until(lambda: not w._result.ahead)


def test_locked_screen_pauses_and_goes_on_by_itself(desk):
    d = desk()
    w = d.window
    w.start_button.click()
    d.until_answered()
    d.locked = True
    d.until(lambda: "cannot be captured" in w.status.text())
    assert w.overlay.move_shown is None and w.controller.running
    d.locked = False
    d.play("e4", "e5")
    d.until_answered()
    assert "In sync" in w.status.text() and w.overlay.move_shown is not None


def test_monitor_changes(desk):
    d = desk()
    w = d.window
    w.start_button.click()
    d.until_answered()
    d.monitors = [(0, 0, 1535, 863, 1.25)]               # only the scaling: it starts again
    w._check_screens()
    d.until(lambda: not w.controller.running or w._current_fen is None)
    d.until_answered()
    d.monitors = [(0, 0, 1280, 720, 1.0)]                # another resolution
    w._check_screens()
    d.until(lambda: "Recalibrate" in w.status.text())
    assert not w.controller.running and not w.overlay.isVisible()
    assert w.start_button.isEnabled() and w.start_button.text() == "Start"


def test_unexpected_errors_are_shown(desk):
    w = desk().window
    w.show_unexpected(RuntimeError("something odd"))
    assert "something odd" in w.status.text() and "chesswatch.log" in w.status.text()


def _until_weak(d, weak=True):
    """Wait for an answer to the current position with or without a weaker move."""
    w = d.window
    d.until(lambda: w._result is not None and w._result.fen == w._current_fen == d.board.fen()
            and (w._result.weak is not None) == weak and w.overlay.move_shown is not None)


def test_accuracy_applies_until_it_is_changed_back(desk):
    from chesswatch.drawing import COLOUR, WEAK_COLOUR
    d = desk()
    w = d.window
    assert w.accuracy.value == 100 and w.accuracy_value.text() == "100%"      # the default
    w.start_button.click()
    d.until_answered()
    assert w.overlay.move_shown == w._result.move and w.overlay._colour == COLOUR
    w.accuracy.presets.choose(50)
    assert w.accuracy.slider.value() == 50 and "Mistake" in w.accuracy_text.text()
    for reply in ("e5", "d5", "a6", "a5", "h6"):         # as long as the player likes
        _until_weak(d)
        weak = w._result.weak
        assert w.overlay.move_shown == weak.move != w._result.move
        assert w.board_view.arrows == ((weak.move, WEAK_COLOUR),)
        assert w.overlay._colour == WEAK_COLOUR and w.best.text() == weak.san
        assert w.best_title.text() == "Move at 50%"
        d.play(weak.san)
        d.until_answered()
        assert w.overlay.move_shown is None              # the other side's turn
        d.play(reply)
    _until_weak(d)
    w.hints.setChecked(False)                            # playing without any help
    assert w.overlay.move_shown is None and w.best.text() == "Hidden"
    assert w.evaluation.text() != "–" and w.meter.share is not None
    w.hints.setChecked(True)
    assert w.overlay.move_shown == w._result.weak.move

    w.accuracy.presets.choose(100)                       # in the middle of the game
    _until_weak(d, False)
    assert w.overlay.move_shown == w._result.move and w.overlay._colour == COLOUR
    assert w.best_title.text() == "Best move"


def test_slider_and_presets_follow_each_other(desk):
    d = desk()
    w = d.window
    control = w.accuracy
    for value, chosen in ((62, None), (70, 70), (71, None), (100, 100)):
        control.slider.setValue(value)
        assert (control.value, control.presets.value) == (value, chosen)
        assert w.accuracy_value.text() == f"{value}%"
    for preset in (10, 30, 50, 70, 85, 100):
        control.presets.choose(preset)
        assert control.slider.value() == preset
    assert not d.saved                                   # still where it was
    for value in range(100, 40, -1):                     # dragging: only the end counts
        control.slider.setValue(value)
    d.until(lambda: d.saved)
    assert [c.accuracy for c in d.saved] == [41]


def test_accuracy_is_kept_when_closing_right_after_moving_it(desk):
    d = desk(config=Config(accuracy=70))
    assert d.window.accuracy.presets.value == 70
    d.window.accuracy.slider.setValue(35)
    d.window.close()
    assert d.saved[-1].accuracy == 35


def test_never_shows_the_best_move_as_a_weaker_one(desk):
    """Between changing the accuracy and the new answer there is nothing to show."""
    d = desk()
    w = d.window
    w.start_button.click()
    d.until_answered()
    old = w._result
    w.accuracy.presets.choose(30)
    w._accuracy_changed()
    assert w.overlay.move_shown is None and w.best.text() == "–"
    w._on_answered(old)                                  # was already on its way
    assert w.overlay.move_shown is None
    _until_weak(d)


def test_accuracy_follows_the_side_that_is_shown(desk):
    d = desk(config=Config(captures_per_second=30, accuracy=50))
    w = d.window
    w.start_button.click()
    d.play("e4")
    d.until_answered()
    assert w._result.weak is None                        # Black gets no move at all
    w.side.choose("both")
    _until_weak(d)


def test_three_moves_are_for_the_window_only(desk):
    def open_engine(config, on_result, on_error):
        return Engine([sys.executable, FAKE, "normal"], 50, on_result, on_error,
                      top_moves=config.top_moves)
    d = desk(open_engine=open_engine)
    w = d.window
    w.start_button.click()
    d.until(lambda: w._result is not None and len(w._result.lines) == 3)
    best = [line.move for line in w._result.lines]
    assert [move for move, _ in w.board_view.arrows] == best
    assert w.overlay.move_shown == best[0]
    shown = [(score.text(), move.text()) for score, move, _ in w.lines.rows]
    assert shown == [(line.evaluation(), line.san) for line in w._result.lines]
    w.hints.setChecked(False)
    assert w.board_view.arrows == () and w.lines.rows[0][0].text() == "–"
    w.hints.setChecked(True)
    w.top_moves.setChecked(False)
    assert d.saved[-1].top_moves is False and w.lines.isHidden()
    assert [move for move, _ in w.board_view.arrows] == [w.overlay.move_shown]
    d.until(lambda: not w._result.lines)


def test_side_panel(desk):
    d = desk()
    w = d.window
    w.show()
    narrow = w.width()
    w.picture_button.click()
    assert "Click Start first" in w.panel_text.text()
    w.start_button.click()
    d.play("e4")
    d.until_answered()
    d.until(lambda: "Taken at" in w.panel_text.text())
    assert w.width() > narrow + 380 and w.picture.pixmap().width() == 400

    w.board_button.click()                               # one takes the place of the other
    assert not w.picture_button.isChecked() and w.picture.isHidden()
    assert w.board_view.isVisible() and w.panel_text.text() == "Black to move"
    assert "".join(w.board_view.symbols) == "".join(look(d.board).symbols)
    assert w.board_view.highlighted == {chess.E2, chess.E4}
    w.start_button.click()
    d.until(lambda: not w.controller.running and w.start_button.text() == "Start")
    w.picture_button.click()                             # still there after stopping
    assert "Taken at" in w.panel_text.text()
    w.picture_button.click()
    d.until(lambda: w.width() == narrow)
    assert w.panel.isHidden() and not w._picture_timer.isActive()


@pytest.mark.parametrize("x, avoid, expected", [
    (100, None, 100),                   # there is room on the right
    (1500, None, 1080),                 # only on the left
    (600, (1100, 0, 800, 800), 180),    # the board is on the right
    (600, (100, 0, 400, 800), 600),     # the board is on the left
    (600, (0, 0, 1920, 800), 600),      # the board is everywhere
])
def test_panel_opens_beside_the_board(x, avoid, expected):
    from PyQt6.QtCore import QRect, QRectF
    from chesswatch.ui import grown_x
    window, screen = QRect(x, 100, 400, 600), QRect(0, 0, 1920, 1040)
    assert grown_x(window, 420, screen, QRectF(*avoid) if avoid else None) == expected
    assert grown_x(window, 1700, screen, None) == 0      # wider than the screen


def test_game_over(desk):
    d = desk()
    w = d.window
    w.start_button.click()
    d.until_answered()
    for move in ("f3", "e5", "g4", "Qh4#"):
        d.play(move)
        d.until(lambda: w.fen.text() == d.board.fen())
    assert "0-1" in w.status.text() and w.overlay.move_shown is None
    assert w.meter.share == 0.0


def test_flip_while_stopped(desk):
    d = desk()
    d.window.flip_button.click()
    assert cal.load(d.folder).white_at_bottom is False
    assert "Black is at the bottom" in d.window.status.text()


def test_missing_engine_is_shown_in_the_window(desk):
    d = desk(config=Config(engine_path="C:/nowhere/engine.exe"), open_engine=_open_engine)
    d.window.start_button.click()
    d.until(lambda: "stockfishchess.org/download" in d.window.status.text())
    assert d.window.start_button.text() == "Start" and d.window.start_button.isEnabled()


def test_first_run_without_calibration(app, tmp_path):
    for config, hint in ((Config(), "First choose a chess engine"),
                         (Config(engine_path="x.exe"), "click Calibrate")):
        w = ControlWindow(config, Controller(), lambda c: None, tmp_path)
        assert not w.start_button.isEnabled() and w.calibrate_button.text() == "Calibrate"
        assert hint in w.status.text()
        # The button to choose an engine is in the settings, so they open by themselves.
        assert w.settings_card.folded == (config.engine() is not None)
        if config.engine() is None:
            w._on_engine_checked(tmp_path / "e.exe", EngineInfo("Fish 1", True), "")
            assert "Fish 1 is selected" in w.status.text() and "click Calibrate" in w.status.text()
        w.close()


def test_choosing_an_engine(desk, tmp_path, monkeypatch):
    def program(mode):
        path = tmp_path / f"{mode}.cmd"
        path.write_text(f'@chcp 65001 >nul\n@"{sys.executable}" "{FAKE}" {mode}\n',
                        encoding="utf-8")       # chcp: so that cmd reads it as UTF-8
        return path

    def choose(path):
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(path), ""))
        w.engine_button.click()
        assert not w.engine_button.isEnabled()           # it is being checked
        d.until(w.engine_button.isEnabled)

    d = desk(config=Config(captures_per_second=30), open_engine=_open_engine)
    w = d.window
    assert w.engine_name.text() == "None selected"
    choose(program("normal"))
    assert w.engine_name.text() == "Fake Engine 1.0" and "is selected" in w.status.text()
    assert Path(d.saved[-1].engine_path) == tmp_path / "normal.cmd"
    w.start_button.click()
    d.until_answered()

    choose(program("plain"))                             # switched while watching
    d.until(lambda: "plain" in str(w.config.engine()) and w._current_fen is None)
    d.until_answered()
    assert w.controller.running and not w.accuracy.isEnabled()
    w.accuracy.slider.setValue(50)                       # has no effect with this engine
    w._accuracy_changed()
    d.until_answered()
    d.until(lambda: w.overlay.move_shown == w._result.move)
    assert w.accuracy_value.text() == "100%" and w.best_title.text() == "Best move"
    w.accuracy.slider.setValue(100)
    w._accuracy_changed()

    saved = len(d.saved)
    choose(program("crash"))                             # refused, the old one stays
    assert "crash.cmd was not selected" in w.status.text() and len(d.saved) == saved
    assert w.engine_name.text() == "Fake Engine 1.0" and w.controller.running
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: ("", ""))
    w.engine_button.click()                              # the dialog was cancelled
    assert w.engine_button.isEnabled() and len(d.saved) == saved


def test_shortcut_button(desk):
    from chesswatch import shortcut
    d = desk()
    w = d.window
    w.settings_card.fold(False)
    assert w.shortcut_text.text() == "Not created yet"
    w.shortcut_button.click()
    assert "On your desktop" in w.shortcut_text.text() and w.shortcut_button.isHidden()
    made = d.desktop / shortcut.NAME
    made.write_bytes(b"damaged")
    w.settings_card.fold(True)
    w.settings_card.fold(False)                          # it looks again when opened
    assert w.shortcut_button.text() == "Repair" and not w.shortcut_button.isHidden()
    w.shortcut_button.click()
    assert shortcut.state(d.desktop) == shortcut.READY
    made.unlink()
    d.desktop.rmdir()                                    # cannot be written
    w.shortcut_button.click()
    assert "could not be created" in w.status.text()
    assert w.shortcut_text.text() == "Not created yet"


def test_themes_apply_at_once_and_are_saved(desk):
    from chesswatch.config import THEME_NAMES
    from chesswatch.themes import THEMES
    assert tuple(THEMES) == THEME_NAMES and len(THEMES) == 3
    d = desk()
    w = d.window
    w.start_button.click()
    d.until_answered()
    move, status = w.overlay.move_shown, w.status.text()
    pictures = []
    for name in ("christmas", "simple", "warm"):
        w.theme.choose(name)
        assert d.saved[-1].theme == name
        QApplication.processEvents()
        image = w.grab().toImage()
        assert image.pixelColor(5, image.height() - 5).name() == THEMES[name].background
        pictures.append(image)
        # The game goes on as if nothing had happened.
        assert (w.overlay.move_shown, w.status.text()) == (move, status)
    assert pictures[0].height() > pictures[1].height() == pictures[2].height()   # the garland
    w.close()


def test_resync_suggestions():
    reading = look(chess.Board(MIDDLE), tinted=["f1", "c4"])
    assert possible_castling(reading) == "KQ"
    assert likely_turn(reading) is chess.BLACK           # White's bishop has just moved
