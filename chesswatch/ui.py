"""The control window and the resync dialog."""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import chess
from PyQt6.QtCore import QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFontDatabase, QPainter, QPixmap
from PyQt6.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog,
                             QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                             QMessageBox, QRadioButton, QVBoxLayout, QWidget)

from . import calibration as cal
from . import config as settings
from . import shortcut, themes
from .accuracy import LEVELS, describe_accuracy
from .app import Controller, Seen
from .board_view import VIEW_SIZE, BoardView, to_image
from .calibration_ui import CalibrationSession
from .drawing import COLOUR, RANK_COLOURS, WEAK_COLOUR
from .engine import DOWNLOAD, EngineInfo, Result, Weak
from .overlay import Overlay, monitor_present, screens, to_logical
from .recognition import EMPTY, BoardReading, CalibrationError
from .themes import AMBER, GREEN, GREY, ORANGE, RED, THEMES
from .tracking import Kind
from .widgets import (Card, Choice, Meter, MoveList, Percentage, Stepper, Switch, button, label,
                      set_role)

log = logging.getLogger("chesswatch")

_CALIBRATE = "Show a new game on screen, then click Calibrate."
_MOVED = "The monitor setup has changed since calibration. Click Recalibrate."
_SCREENS_MS = 1500  # Windows needs a moment to rearrange everything after a display change
_ACCURACY_MS = 150  # wait until the slider rests before searching again
_PICTURE_MS = 500   # how often the screenshot is renewed while it is shown
_HIDE_MS = 400      # time for the windows to disappear before calibration takes a picture


def possible_castling(reading: BoardReading) -> str:
    """Castling rights that the kings and rooks still allow."""
    def stands(square: int, symbol: str) -> bool:
        return reading.symbols[square] == symbol
    return "".join(letter for letter, king, rook, pieces in (
        ("K", chess.E1, chess.H1, "KR"), ("Q", chess.E1, chess.A1, "KR"),
        ("k", chess.E8, chess.H8, "kr"), ("q", chess.E8, chess.A8, "kr"))
        if stands(king, pieces[0]) and stands(rook, pieces[1]))


def likely_turn(reading: BoardReading) -> chess.Color:
    """A suggestion: the highlighted piece has just moved, so it is the other side's turn."""
    movers = {reading.symbols[s].isupper() for s in reading.tinted if reading.symbols[s] != EMPTY}
    return not movers.pop() if len(movers) == 1 else chess.WHITE


def grown_x(window: QRect, extra: int, screen: QRect, avoid: QRectF | None) -> int:
    """Where the left edge belongs when the window becomes wider by extra.

    It grows to the side that keeps it on the screen and off the board being watched.
    """
    def covers(x: int) -> bool:
        grown = QRectF(x, window.y(), window.width() + extra, window.height())
        return avoid is not None and grown.intersects(avoid)

    fitting = [x for x in (window.x(), window.x() - extra)
               if x >= screen.left() and x + window.width() + extra <= screen.right() + 1]
    if not fitting:
        return max(screen.left(), min(window.x(), screen.right() + 1 - window.width() - extra))
    return next((x for x in fitting if not covers(x)), fitting[0])


class ResyncDialog(QDialog):
    """Asks for what the picture cannot show."""

    def __init__(self, reading: BoardReading, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Resync")
        board = QLabel(reading.diagram())
        board.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.white, self.black = QRadioButton("White"), QRadioButton("Black")
        (self.white if likely_turn(reading) else self.black).setChecked(True)
        turn = QHBoxLayout()
        turn.addWidget(self.white)
        turn.addWidget(self.black)

        possible = possible_castling(reading)
        self.rights: dict[str, QCheckBox] = {}
        grid = QGridLayout()
        for i, (letter, text) in enumerate((("K", "White O-O"), ("Q", "White O-O-O"),
                                            ("k", "Black O-O"), ("q", "Black O-O-O"))):
            box = QCheckBox(text)
            box.setEnabled(letter in possible)
            box.setChecked(letter in possible)
            self.rights[letter] = box
            grid.addWidget(box, i // 2, i % 2)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form = QFormLayout()
        form.addRow("Side to move:", turn)
        form.addRow("Can still castle:", grid)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("The board is read like this:"))
        layout.addWidget(board)
        layout.addLayout(form)
        layout.addWidget(QLabel("Untick castling if that king or rook has already moved."))
        layout.addWidget(buttons)

    def turn(self) -> chess.Color:
        return self.white.isChecked()

    def castling(self) -> str:
        return "".join(k for k, box in self.rights.items() if box.isChecked()) or "-"


class ControlWindow(QWidget):
    closed = pyqtSignal()

    def __init__(self, config: settings.Config, controller: Controller,
                 save_config: Callable[[settings.Config], None] = settings.save,
                 calibration_dir=cal.DEFAULT_DIR, get_screens=screens,
                 desktop: Path | None = None) -> None:
        super().__init__()
        self.config, self.controller = config, controller
        self._save_config, self._calibration_dir = save_config, calibration_dir
        self._get_screens = get_screens
        self._desktop = desktop or shortcut.desktop_folder()
        self._screens = get_screens()
        self.overlay = Overlay()
        self.calibration: cal.Calibration | None = None
        self._session: CalibrationSession | None = None
        self._after_stop: Callable[[], None] | None = None
        self._seen: Seen | None = None          # the last thing the watcher reported
        self._current_fen: str | None = None    # None while the board is changing
        self._result: Result | None = None
        self._failure = ""
        self._overlay_works = True
        self._shift = 0             # how far the side panel has moved the window
        self._build()
        self._connect()
        try:
            self._use_calibration(cal.load(calibration_dir))
            self._status("Ready. Click Start when your board is on screen.", GREY)
        except CalibrationError as error:
            missing = not (calibration_dir / "calibration.json").exists()
            self._status(_CALIBRATE if missing else str(error), AMBER)
        if config.engine() is None:
            self._status("Welcome! First choose a chess engine, for example the free Stockfish from "
                         f"{DOWNLOAD}. Click “Choose…” in the settings below.", AMBER)
            self.settings_card.fold(False)
        self._refresh_controls()

    # --- layout -------------------------------------------------------------------

    def _build(self) -> None:
        self.setObjectName("window")
        self.setWindowTitle("Chesswatch")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.status_colour = GREY
        main = QVBoxLayout()
        main.setSpacing(10)
        for part in (self._build_status(), self._build_buttons(), self._build_moves(),
                     self._build_accuracy(), self._build_views(), self._build_settings()):
            main.addWidget(part)
            part.setFixedWidth(372)
        main.addStretch()
        layout = QHBoxLayout(self)
        layout.setSpacing(12)
        layout.addLayout(main)
        layout.addWidget(self._build_panel(), 0, Qt.AlignmentFlag.AlignTop)
        # The window follows its contents, also when parts of it are folded away.
        layout.setSizeConstraint(QHBoxLayout.SizeConstraint.SetFixedSize)
        self._use_theme()

    def _use_theme(self) -> None:
        theme = themes.use(self.config.theme)
        self.setStyleSheet(themes.style(theme))
        top = 14 + (themes.GARLAND_HEIGHT if theme.festive else 0)
        self.layout().setContentsMargins(14, top, 14, 14)
        self._status(self.status.text(), self.status_colour)
        for part in self.findChildren(QWidget):
            part.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if themes.now().festive:
            themes.paint_garland(QPainter(self), self.width())

    def _build_status(self) -> QWidget:
        self._status_box = QFrame()
        self._status_box.setObjectName("status")
        self._dot = QLabel()
        self._dot.setFixedSize(12, 12)
        self.status = label(wrap=True)
        self.status.setMinimumHeight(36)
        row = QHBoxLayout(self._status_box)
        row.setContentsMargins(14, 6, 14, 6)
        row.setSpacing(10)
        row.addWidget(self._dot)
        row.addWidget(self.status, 1)
        return self._status_box

    def _build_buttons(self) -> QWidget:
        self.start_button = button("Start", "main")
        self.calibrate_button = button("Recalibrate", tip="Select the board on the screen again")
        self.flip_button = button("Flip board", tip="The other side is at the bottom")
        self.resync_button = button("Resync…", tip="Take the position from the screen")
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8)
        grid.addWidget(self.start_button, 0, 0, 1, 3)
        for i, part in enumerate((self.calibrate_button, self.flip_button, self.resync_button)):
            grid.addWidget(part, 1, i)
            grid.setColumnStretch(i, 1)
        return box

    def _build_moves(self) -> QWidget:
        card = Card()
        self.best_title = label("Best move", "title")
        self.best, self.evaluation = label("–", "big"), label("–", "big")
        numbers = QGridLayout()
        numbers.setVerticalSpacing(0)
        numbers.addWidget(self.best_title, 0, 0)
        numbers.addWidget(label("Evaluation", "title"), 0, 1)
        numbers.addWidget(self.best, 1, 0)
        numbers.addWidget(self.evaluation, 1, 1)
        for column in (0, 1):
            numbers.setColumnStretch(column, 1)
        self.meter = Meter()
        self.details = label(" ", "muted")
        self.lines = MoveList()
        self.hints = Switch("Show moves", "Switch this off to play without any help.")
        self.hints.setChecked(True)
        self.top_moves = Switch("Top 3 moves", "Lists the three best moves here. The real board "
                                "only gets the best one. Improving that one while you wait "
                                "takes a little longer.")
        self.top_moves.setChecked(self.config.top_moves)
        self.lines.setVisible(self.config.top_moves)
        switches = QHBoxLayout()
        switches.addWidget(self.hints)
        switches.addStretch()
        switches.addWidget(self.top_moves)
        card.content.addLayout(numbers)
        card.content.addWidget(self.meter)
        card.content.addWidget(self.details)
        card.content.addWidget(self.lines)
        card.content.addLayout(switches)
        return card

    def _build_views(self) -> QWidget:
        self.board_button = button("Board copy", tip="A copy of the board with the moves")
        self.picture_button = button("Last screenshot", tip="What the app last saw")
        self.copy_button = button("Copy FEN", tip="Copy the position as text, for other programs")
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        for part in (self.board_button, self.picture_button, self.copy_button):
            row.addWidget(part, 1)
        for part in (self.board_button, self.picture_button):
            part.setCheckable(True)
        return box

    def _build_panel(self) -> QWidget:
        self.panel = Card()
        self.board_view = BoardView()
        self.picture = QLabel()
        self.picture.setFixedSize(VIEW_SIZE, VIEW_SIZE)
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.panel_text = label(role="muted", wrap=True)
        self.fen = QLineEdit()
        self.fen.setReadOnly(True)
        self.fen.setPlaceholderText("FEN of the current position")
        for part in (self.board_view, self.picture, self.panel_text, self.fen):
            self.panel.content.addWidget(part)
        self.panel.hide()
        self._picture_timer = QTimer(self)
        self._picture_timer.setInterval(_PICTURE_MS)
        self._picture_timer.timeout.connect(self._show_picture)
        return self.panel

    def _build_accuracy(self) -> QWidget:
        card = Card()
        self.accuracy = Percentage(tuple(LEVELS), self.config.accuracy)
        self.accuracy.setToolTip("Lower it to get into a bad position on purpose, and then try "
                                 "to save the game.")
        self.accuracy_value = label()
        self.accuracy_text = label(role="muted", wrap=True)
        self._accuracy_timer = QTimer(self)
        self._accuracy_timer.setSingleShot(True)
        self._accuracy_timer.setInterval(_ACCURACY_MS)
        title = QHBoxLayout()
        title.addWidget(label("Accuracy", "title"))
        title.addStretch()
        title.addWidget(self.accuracy_value)
        card.content.addLayout(title)
        card.content.addWidget(self.accuracy)
        card.content.addWidget(self.accuracy_text)
        return card

    def _build_settings(self) -> QWidget:
        card = Card("Settings", folded=True)
        self.engine_name = label(wrap=True)
        self.engine_button = button("Choose…")
        self.mode = Choice({"arrow": "Arrow", "squares": "Squares"}, self.config.overlay_mode)
        self.side = Choice({"bottom": "Me", "white": "White", "black": "Black", "both": "Both"},
                           self.config.show_moves_for,
                           {"bottom": "The side at the bottom of the board"})
        self.think = Stepper(10, 60_000, self.config.think_ms, step=100, suffix=" ms")
        self.think.setToolTip("More time finds deeper moves but shows them later.")
        self.ahead = Switch("Keep thinking until the next move",
                            "The arrow appears just as fast and is then improved while you "
                            "wait. Keeps the processor busy between moves.")
        self.ahead.setChecked(self.config.think_ahead)
        engine = QHBoxLayout()
        engine.addWidget(self.engine_name, 1)
        engine.addWidget(self.engine_button)
        think = QHBoxLayout()
        think.addWidget(self.think)
        think.addStretch()
        self.theme = Choice({key: theme.name for key, theme in THEMES.items()}, self.config.theme)
        self.shortcut_text = label()
        self.shortcut_button = button("Create")
        link = QHBoxLayout()
        link.addWidget(self.shortcut_text, 1)
        link.addWidget(self.shortcut_button)
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignVCenter)
        for text, part in (("Chess engine", engine), ("Show move as", self.mode),
                           ("Show moves for", self.side), ("Think time", think),
                           ("Theme", self.theme), ("Desktop shortcut", link)):
            form.addRow(label(text, "muted"), part)
        card.content.addLayout(form)
        card.content.addWidget(self.ahead)
        self.settings_card = card
        self._name_engine(None)
        return card

    def _connect(self) -> None:
        self.start_button.clicked.connect(self._toggle)
        self.calibrate_button.clicked.connect(self._recalibrate)
        self.flip_button.clicked.connect(self._flip)
        self.resync_button.clicked.connect(self._resync)
        self.copy_button.clicked.connect(
            lambda: QApplication.clipboard().setText(self.fen.text()))
        self.engine_button.clicked.connect(self._choose_engine)
        self.board_button.clicked.connect(lambda on: self._show_panel("board" if on else ""))
        self.picture_button.clicked.connect(lambda on: self._show_panel("picture" if on else ""))
        self.settings_card.toggled.connect(self._settings_opened)
        self.theme.changed.connect(self._theme_changed)
        self.shortcut_button.clicked.connect(self._create_shortcut)
        self.hints.toggled.connect(self._show_result)
        self.top_moves.toggled.connect(self._thinking_changed)
        self.mode.changed.connect(self._settings_changed)
        self.side.changed.connect(self._settings_changed)
        self.think.changed.connect(self._thinking_changed)
        self.ahead.toggled.connect(self._thinking_changed)
        self.accuracy.changed.connect(self._accuracy_moved)
        self._accuracy_timer.timeout.connect(self._accuracy_changed)
        c = self.controller
        c.started.connect(self._on_started)
        c.stopped.connect(self._on_stopped)
        c.failed.connect(self._on_failed)
        c.engine_problem.connect(lambda text: self._status(text, RED))
        c.engine_ready.connect(self._name_engine)
        c.engine_checked.connect(self._on_engine_checked)
        c.changed.connect(self._on_changed)
        c.updated.connect(self._on_updated)
        c.answered.connect(self._on_answered)
        self.overlay.drawn.connect(self._on_drawn)
        # Asking for the screens now and then also notices changes of size and scaling.
        self._screen_timer = QTimer(self)
        self._screen_timer.setInterval(_SCREENS_MS)
        self._screen_timer.timeout.connect(self._check_screens)
        self._screen_timer.start()

    def _status(self, text: str, colour: str) -> None:
        self.status.setText(text)
        self.status_colour = colour
        theme = themes.now()
        self._dot.setStyleSheet(f"background: {colour}; border-radius: 6px;")
        # Problems get a coloured frame, so that they are not overlooked.
        frame = colour if colour in (RED, AMBER) else theme.border
        self._status_box.setStyleSheet(f"QFrame#status {{ background: {theme.card}; border-radius:"
                                       f" {theme.radius}px; border: 2px solid {frame}; }}")

    def _refresh_controls(self) -> None:
        running, ready = self.controller.running, self.calibration is not None
        self.start_button.setText("Stop" if running else "Start")
        set_role(self.start_button, "stop" if running else "main")
        self.start_button.setEnabled(running or ready)
        self.calibrate_button.setText("Recalibrate" if ready else "Calibrate")
        self.flip_button.setEnabled(ready)
        self.resync_button.setEnabled(running)
        self.copy_button.setEnabled(bool(self.fen.text()))

    def _use_calibration(self, calibration: cal.Calibration) -> None:
        self.calibration = calibration
        self.board_view.use_templates(calibration.templates)

    # --- the panel at the side ----------------------------------------------------

    def _show_panel(self, view: str) -> None:
        """Open the panel with the "board" or the "picture", or close it with ""."""
        self.board_button.setChecked(view == "board")
        self.picture_button.setChecked(view == "picture")
        for part in (self.board_view, self.fen):
            part.setVisible(view == "board")
        self.picture.setVisible(view == "picture")
        if view == "picture":
            self._show_picture()
            self._picture_timer.start()
        else:
            self._picture_timer.stop()
            self._describe_board()
        if bool(view) == self.panel.isHidden():
            self._open_panel(bool(view))

    def _open_panel(self, opened: bool) -> None:
        extra = self.panel.sizeHint().width() + self.layout().spacing()
        x = self.x() - self._shift
        if opened:
            x = grown_x(self.frameGeometry(), extra, self.screen().availableGeometry(),
                        self._watched_area())
            self._shift = x - self.x()
        else:
            self._shift = 0
        self.panel.setVisible(opened)
        if x != self.x():
            self.move(x, self.y())
        QTimer.singleShot(0, self._keep_on_screen)

    def _keep_on_screen(self) -> None:
        """Move up if unfolding a part has pushed the lower edge off the screen."""
        frame, screen = self.frameGeometry(), self.screen().availableGeometry()
        if frame.bottom() > screen.bottom():
            self.move(self.x(), max(screen.top(), screen.bottom() + 1 - frame.height()))

    def _watched_area(self) -> QRectF | None:
        try:
            return to_logical(self.calibration.board, screens()) if self.calibration else None
        except ValueError:              # that monitor is not connected
            return None

    def _show_picture(self) -> None:
        taken = self.controller.picture
        if taken is None:
            self.picture.setText("No screenshot yet")
            self.panel_text.setText("Click Start first.")
            return
        frame, moment = taken
        ratio = self.devicePixelRatioF()
        size = round(VIEW_SIZE * ratio)
        pixmap = QPixmap.fromImage(to_image(frame)).scaled(
            size, size, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation)
        pixmap.setDevicePixelRatio(ratio)
        self.picture.setPixmap(pixmap)
        self.panel_text.setText(f"Taken at {time.strftime('%H:%M:%S', time.localtime(moment))}. "
                                "The arrow is never in it.")

    def _show_board(self, seen: Seen) -> None:
        board, reading = seen.board, seen.reading
        tinted = reading.tinted if reading else ()
        if seen.update.kind.in_sync or reading is None:
            symbols = [EMPTY if (piece := board.piece_at(square)) is None else piece.symbol()
                       for square in chess.SQUARES]
            if board.move_stack:
                last = board.peek()
                tinted = (last.from_square, last.to_square)
        else:
            symbols = reading.symbols
        self.board_view.show_position(symbols, seen.white_at_bottom, tinted)
        if self.board_button.isChecked():
            self._describe_board()

    def _describe_board(self) -> None:
        if self._seen is None:
            text = "Click Start to see your board here."
        elif not self._seen.update.kind.in_sync:
            text = "Not in sync. This is what can be read on the screen."
        elif self._seen.board.is_game_over():
            text = f"Game over {self._seen.board.result()}"
        else:
            text = f"{'White' if self._seen.board.turn else 'Black'} to move"
        self.panel_text.setText(text)

    # --- buttons and settings -----------------------------------------------------

    def _toggle(self) -> None:
        if self.controller.running:
            self.start_button.setEnabled(False)
            self.controller.stop()
        else:
            self._start()

    def _start(self) -> None:
        self._seen = self._current_fen = self._result = None
        self._failure = ""
        self._screens = self._get_screens()
        if not monitor_present(self.calibration.monitor, self._screens):
            self._status(_MOVED, RED)
            self._refresh_controls()
            return
        try:
            visible = self.overlay.place(self.calibration.board)
        except ValueError as error:
            self._status(str(error), RED)
            return
        self._overlay_works = visible
        self._status("Starting…", GREY)
        self.controller.start(self.calibration, self.config)
        self._refresh_controls()

    def _check_screens(self) -> None:
        """Start again after a display change, so that the overlay is in the right place."""
        now = self._get_screens()
        if now == self._screens:
            return
        log.info("screens changed: %s", now)
        self._screens = now
        if self.controller.running and self._after_stop is None:
            self._after_stop = self._start
            self.controller.stop()

    def _recalibrate(self) -> None:
        if self.controller.running:
            self._after_stop = self._begin_calibration
            self.controller.stop()
        else:
            self._begin_calibration()

    def _begin_calibration(self) -> None:
        self.overlay.hide()
        self.hide()
        self._session = CalibrationSession()
        self._session.finished.connect(self._calibrated)
        QTimer.singleShot(_HIDE_MS, self._open_calibration)

    def _open_calibration(self) -> None:
        try:
            self._session.start()
        except Exception as error:      # the screen could not be captured
            log.exception("calibration could not start")
            self.show()
            self._status(f"The screen could not be captured: {error}", RED)
            self._refresh_controls()

    def _calibrated(self, result: cal.Calibration | None) -> None:
        self.show()
        if result is None:
            self._status("Calibration cancelled", GREY)
            self._refresh_controls()
            return
        self._use_calibration(result)
        self._start()
        try:
            cal.save(result, self._calibration_dir)
        except OSError as error:
            self._status(f"The calibration could not be saved: {error}", AMBER)

    def _flip(self) -> None:
        if self.controller.running:
            self.controller.flip()
        else:
            self._remember_side(not self.calibration.white_at_bottom)
            self._status(f"Stopped. {self._side_text()}", GREY)

    def _side_text(self) -> str:
        return f"{'White' if self.calibration.white_at_bottom else 'Black'} is at the bottom."

    def _remember_side(self, white_at_bottom: bool) -> None:
        if white_at_bottom != self.calibration.white_at_bottom:
            self.calibration = replace(self.calibration, white_at_bottom=white_at_bottom)
            try:
                cal.save_orientation(white_at_bottom, self._calibration_dir)
            except (OSError, ValueError) as error:
                log.error("the side at the bottom could not be saved: %s", error)

    def _resync(self) -> None:
        reading = self.controller.reading
        if reading is None or not reading.complete:
            QMessageBox.information(self, "Resync", "Part of the board cannot be read. "
                                    "Make sure the whole board is visible and try again.")
            return
        dialog = ResyncDialog(reading, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.controller.resync(dialog.turn(), dialog.castling(), reading)

    def _settings_changed(self) -> None:
        self.config.overlay_mode = self.mode.value
        self.config.show_moves_for = self.side.value
        self._store_config()
        self._show_result()
        if self.config.accuracy < 100:      # the side decides who gets the weaker moves
            self.controller.analyse_again(self._current_board())

    def _settings_opened(self) -> None:
        if not self.settings_card.folded:
            self._check_shortcut()
        QTimer.singleShot(0, self._keep_on_screen)

    def _theme_changed(self, name: str) -> None:
        self.config.theme = name
        self._store_config()
        self._use_theme()

    def _check_shortcut(self) -> None:
        state = shortcut.state(self._desktop)
        self.shortcut_button.setVisible(state != shortcut.READY)
        self.shortcut_button.setText("Create" if state == shortcut.MISSING else "Repair")
        self.shortcut_text.setText({shortcut.READY: "✓  On your desktop",
                                    shortcut.MISSING: "Not created yet",
                                    shortcut.OUTDATED: "Out of date"}[state])

    def _create_shortcut(self) -> None:
        try:
            shortcut.create(self._desktop)
        except OSError as error:
            self._status(f"The shortcut could not be created: {error}", RED)
        self._check_shortcut()

    def _name_engine(self, info: EngineInfo | None) -> None:
        """Show which engine is in use. Its real name is known once it has been started."""
        path = self.config.engine()
        self.engine_name.setText(info.name if info else path.stem if path else "None selected")
        self.engine_name.setToolTip(str(path or ""))
        self._engine_info = info
        self.top_moves.setEnabled(self._rates_moves())
        self._describe_accuracy()

    def _rates_moves(self) -> bool:
        return self._engine_info is None or self._engine_info.rates_moves

    def _choose_engine(self) -> None:
        current = self.config.engine()
        folder = str(current.parent if current else settings.ROOT)
        chosen, _ = QFileDialog.getOpenFileName(self, "Choose a chess engine", folder,
                                                "Programs (*.exe *.bat *.cmd);;All files (*)")
        if chosen:
            self.engine_button.setEnabled(False)
            self.engine_name.setText("Checking…")
            self.controller.check_engine(Path(chosen))

    def _on_engine_checked(self, path: Path, info: EngineInfo | None, problem: str) -> None:
        self.engine_button.setEnabled(True)
        if info is None:
            self._name_engine(self._engine_info)        # keep the engine that works
            self._status(f"{path.name} was not selected. {problem}", RED)
            return
        self.config.set_engine(path)
        self._name_engine(info)
        next_step = "" if self.calibration else f" {_CALIBRATE}"
        self._status(f"{info.name} is selected.{next_step}", GREEN)
        self._store_config()
        if self.controller.running:
            self._after_stop = self._start
            self.controller.stop()

    def _accuracy_moved(self) -> None:
        self._describe_accuracy()
        self._accuracy_timer.start()

    def _accuracy_changed(self) -> None:
        """Applies from now on, until it is changed again."""
        self._accuracy_timer.stop()
        if self.accuracy.value != self.config.accuracy:
            self.config.accuracy = self.accuracy.value
            self._store_config()
            self._show_result()
            self.controller.analyse_again(self._current_board())

    def _describe_accuracy(self) -> None:
        possible, value = self._rates_moves(), self.accuracy.value
        self.accuracy.setEnabled(possible)
        self.accuracy_value.setText(f"{value if possible else 100}%")
        lowered = possible and value < 100
        self.accuracy_value.setStyleSheet("font-size: 16px; font-weight: 700;"
                                          + (f"color: {ORANGE};" if lowered else ""))
        self.accuracy_text.setText(describe_accuracy(value) if possible else
                                   "This engine cannot compare moves, so it always shows its "
                                   "best one.")

    def _current_board(self) -> chess.Board | None:
        """The position, unless the board is changing or out of sync."""
        return self._seen.board if self._seen and self._current_fen else None

    def _thinking_changed(self) -> None:
        self.config.think_ms = self.think.value
        self.config.think_ahead = self.ahead.isChecked()
        self.config.top_moves = self.top_moves.isChecked()
        self.lines.setVisible(self.config.top_moves)
        self._store_config()
        self._show_result()
        self.controller.set_thinking(self.config, self._current_board())

    def _store_config(self) -> None:
        try:
            self._save_config(self.config)
        except OSError as error:
            self._status(f"The settings could not be saved: {error}", AMBER)

    # --- news from the session ----------------------------------------------------

    def _on_started(self) -> None:
        self._status("Looking at the board…", GREY)
        self._refresh_controls()

    def _on_failed(self, message: str) -> None:
        self._failure = message

    def _on_stopped(self) -> None:
        self.controller.wait(1)
        self._current_fen = None
        self._show_result()
        self.overlay.hide()
        self._status(self._failure or "Stopped", RED if self._failure else GREY)
        self._refresh_controls()
        action, self._after_stop = self._after_stop, None
        if action:
            action()

    def _on_changed(self) -> None:
        self._current_fen = None        # answers still on their way are now outdated
        self.overlay.clear()

    def _on_updated(self, seen: Seen) -> None:
        self._seen = seen
        self._remember_side(seen.white_at_bottom)
        board, update = seen.board, seen.update
        self._show_board(seen)
        self.fen.setText(board.fen())
        self.fen.setCursorPosition(0)
        self.copy_button.setEnabled(True)
        if not update.kind.in_sync:
            self._current_fen = None
            if update.kind is Kind.OUT_OF_SYNC:
                self._status(f"Out of sync. {update.reason} If it stays like this, click Resync.",
                             RED)
            else:
                self._status(f"Waiting. {update.reason}", AMBER)
        elif board.is_game_over():
            self._current_fen = None
            self._status(f"Game over  {board.result()}", GREY)
            self._show_result()
            self.meter.show_share({"1-0": 1.0, "0-1": 0.0}.get(board.result(), 0.5),
                                  board.result())
            return
        else:
            self._current_fen = board.fen()
            turn = "White" if board.turn else "Black"
            self._status(f"In sync. {turn} to move{', in check' if board.is_check() else ''}"
                         + ("" if self._overlay_works else
                            "\nThe overlay cannot be hidden from capture, so it is off."), GREEN)
        self._show_result()

    def _on_answered(self, result: Result) -> None:
        if result.fen == self._current_fen:
            self._result = result
            self._show_result()

    def _fits(self, result: Result) -> bool:
        """Whether a result belongs to this position and to the chosen accuracy."""
        if self._current_fen is None or result.fen != self._current_fen:
            return False
        loss = self.config.loss(self._seen.board.turn, self._seen.white_at_bottom)
        return (result.weak.wanted if result.weak else None) == (
            loss if self._rates_moves() else None)

    def _show_result(self) -> None:
        """Bring the numbers, the overlay and the copy of the board up to date."""
        lowered = self.config.accuracy < 100 and self._rates_moves()
        self.best_title.setText(f"Move at {self.config.accuracy}%" if lowered else "Best move")
        self.best.setStyleSheet(f"color: {ORANGE};" if lowered else "")
        if self._current_fen is None:
            self.evaluation.setText("–")
            self.meter.show_share(None)
            self.details.setText(" ")
        shown: Result | Weak | None = None
        lines = ()
        result = self._result
        if result is not None and self._fits(result):
            self.evaluation.setText(result.evaluation())
            mate = f"M{abs(result.score.mate())}" if result.score.is_mate() else ""
            self.meter.show_share(result.white_share(), mate)
            text = f"Depth {result.depth}. Positive is better for White."
            if not self.config.wants_move(self._seen.board.turn, self._seen.white_at_bottom):
                text = f"Depth {result.depth}. Waiting for the other side."
            elif self.hints.isChecked():
                shown = result.weak or result
                if result.weak:
                    text = f"About {result.weak.loss / 100:.1f} pawns worse than the best move."
                elif self.config.top_moves:
                    lines = result.lines
            self.details.setText(text)
        self.best.setText(shown.san if shown else "–" if self.hints.isChecked() else "Hidden")
        self.lines.show_lines(lines, "Only shown at 100% accuracy" if lowered else "")
        if shown is None:
            self.overlay.clear()
            self.board_view.show_arrows(())
            return
        self.board_view.show_arrows([(line.move, colour) for line, colour in
                                     zip(lines, RANK_COLOURS)]
                                    or [(shown.move, WEAK_COLOUR if lowered else COLOUR)])
        if self._overlay_works:
            self.overlay.show_move(shown.move, self._seen.white_at_bottom,
                                   self.config.overlay_mode, weak=lowered)

    def _on_drawn(self) -> None:
        if self._result and self._result.ahead:
            log.info("DEEPER %s %s depth %d", self._result.san, self._result.evaluation(),
                     self._result.depth)
        elif self._result and self._seen and self._seen.timings.stages:
            total = (time.perf_counter() - self._seen.timings.stable_at) * 1000
            log.info("DRAWN %s %s depth %d (%s, engine %.0f ms, stable board to drawn %.0f ms)",
                     (self._result.weak or self._result).san, self._result.evaluation(),
                     self._result.depth, self._seen.timings, self._result.engine_ms, total)

    def show_unexpected(self, error: BaseException) -> None:
        """Last resort for mistakes in this program. It keeps running if it can."""
        self._status(f"Unexpected error: {error}. Details are in chesswatch.log.", RED)

    def closeEvent(self, event) -> None:
        self._after_stop = None
        self._accuracy_changed()        # in case the slider has only just been moved
        self._screen_timer.stop()
        self._picture_timer.stop()
        self.controller.stop()
        self.controller.wait(6)
        self.overlay.close()
        self.closed.emit()
        super().closeEvent(event)
