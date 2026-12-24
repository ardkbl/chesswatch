"""The small controls the window is made of."""
from __future__ import annotations

from collections.abc import Mapping, Sequence

from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath
from PyQt6.QtWidgets import (QAbstractSpinBox, QButtonGroup, QCheckBox, QFrame, QGridLayout,
                             QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSlider, QSpinBox,
                             QVBoxLayout, QWidget)

from . import themes
from .drawing import RANK_COLOURS
from .engine import Line
from .themes import AMBER


def label(text: str = "", role: str = "", wrap: bool = False) -> QLabel:
    made = QLabel(text)
    made.setProperty("role", role)
    made.setWordWrap(wrap)
    return made


def button(text: str, role: str = "", tip: str = "") -> QPushButton:
    made = QPushButton(text)
    made.setProperty("role", role)
    made.setToolTip(tip)
    return made


def set_role(widget: QWidget, role: str) -> None:
    """Change the look of a widget that is already shown."""
    if widget.property("role") != role:
        widget.setProperty("role", role)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


class Card(QFrame):
    """A rounded box. With a title it can be folded."""
    toggled = pyqtSignal()

    def __init__(self, title: str = "", folded: bool = False) -> None:
        super().__init__()
        self.setObjectName("card")
        self._title = title
        self._body = QWidget()
        self.content = QVBoxLayout(self._body)
        self.content.setContentsMargins(0, 0, 0, 0)
        self.content.setSpacing(10)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 8 if title else 12, 14, 8 if title else 12)
        layout.setSpacing(6)
        if title:
            self.header = button("", "fold")
            self.header.clicked.connect(lambda: self.fold(not self.folded))
            layout.addWidget(self.header)
        layout.addWidget(self._body)
        if title:
            self.fold(folded)

    @property
    def folded(self) -> bool:
        return self._body.isHidden()

    def fold(self, folded: bool) -> None:
        self._body.setHidden(folded)
        self.header.setText(f"{'▸' if folded else '▾'}   {self._title}")
        margin = 8 if folded else 14
        left, top, right, _ = self.layout().getContentsMargins()
        self.layout().setContentsMargins(left, top, right, margin)
        self.toggled.emit()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if themes.now().festive:
            themes.paint_snow(QPainter(self), QRectF(self.rect()), themes.now().radius)


class Switch(QCheckBox):
    """A check box that looks like a switch."""
    _TRACK = QSize(34, 18)

    def __init__(self, text: str, tip: str = "") -> None:
        super().__init__(text)
        self.setToolTip(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:
        text = self.fontMetrics().horizontalAdvance(self.text())
        return QSize(self._TRACK.width() + 10 + text, max(24, self.fontMetrics().height()))

    minimumSizeHint = sizeHint

    def hitButton(self, position) -> bool:
        return self.rect().contains(position)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(1.0 if self.isEnabled() else 0.45)
        w, h = self._TRACK.width(), self._TRACK.height()
        track = QRectF(1, (self.height() - h) / 2, w, h)
        theme = themes.now()
        painter.setPen(QColor(theme.muted) if self.hasFocus() else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.on if self.isChecked() else theme.hover))
        painter.drawRoundedRect(track, h / 2, h / 2)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("white" if self.isChecked() else theme.muted))
        x = track.right() - h + 3 if self.isChecked() else track.x() + 3
        painter.drawEllipse(QRectF(x, track.y() + 3, h - 6, h - 6))
        painter.setPen(QColor(theme.text))
        painter.drawText(self.rect().adjusted(w + 10, 0, 0, 0),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())


class Choice(QWidget):
    """A row of buttons of which one is chosen."""
    changed = pyqtSignal(object)

    def __init__(self, options: Mapping[object, str], value: object,
                 tips: Mapping[object, str] | None = None) -> None:
        super().__init__()
        self._group = QButtonGroup(self)
        self._buttons: dict[object, QPushButton] = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        for option, text in options.items():
            chip = button(text, "chip", (tips or {}).get(option, ""))
            chip.setCheckable(True)
            chip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            chip.setChecked(option == value)
            self._group.addButton(chip)
            self._buttons[option] = chip
            layout.addWidget(chip)
            chip.toggled.connect(lambda on, option=option: on and self.changed.emit(option))

    @property
    def value(self) -> object:
        return next((option for option, chip in self._buttons.items() if chip.isChecked()), None)

    def choose(self, value: object) -> None:
        """A value that has no button leaves none of them chosen."""
        if value in self._buttons:
            self._buttons[value].setChecked(True)
        elif self.value is not None:
            self._group.setExclusive(False)
            self._buttons[self.value].setChecked(False)
            self._group.setExclusive(True)


class Stepper(QWidget):
    """A number with a minus and a plus button. It can also be typed."""

    def __init__(self, low: int, high: int, value: int, step: int = 1, suffix: str = "") -> None:
        super().__init__()
        self.number = QSpinBox()
        self.number.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.number.setRange(low, high)
        self.number.setSingleStep(step)
        self.number.setSuffix(suffix)
        self.number.setKeyboardTracking(False)      # wait for the whole number
        self.number.setValue(value)
        self.changed = self.number.valueChanged
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.less, self.more = button("−", "round"), button("+", "round")
        for side, name, change in ((self.less, "Less", self.number.stepDown),
                                   (self.more, "More", self.number.stepUp)):
            side.setFixedSize(30, 30)
            side.setAccessibleName(name)
            side.setAutoRepeat(True)
            side.clicked.connect(change)
        self.number.setFixedWidth(78 if suffix else 40)
        for part in (self.less, self.number, self.more):
            layout.addWidget(part)

    @property
    def value(self) -> int:
        return self.number.value()


class Percentage(QWidget):
    """A slider with buttons for common values."""

    def __init__(self, presets: Sequence[int], value: int) -> None:
        super().__init__()
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(min(presets), max(presets))
        self.slider.setPageStep(10)
        self.slider.setValue(value)
        self.presets = Choice({preset: f"{preset}%" for preset in presets}, value)
        self.changed = self.slider.valueChanged
        self.changed.connect(self.presets.choose)
        self.presets.changed.connect(self.slider.setValue)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.slider)
        layout.addWidget(self.presets)

    @property
    def value(self) -> int:
        return self.slider.value()


class Elided(QLabel):
    """Text that is cut off with dots instead of making the window wider."""

    def __init__(self) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setPen(QColor(themes.now().muted))
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, text)


class MoveList(QWidget):
    """The best moves with their evaluation and how the game could go on."""

    def __init__(self) -> None:
        super().__init__()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(3, 1)
        self.rows: list[tuple[QLabel, QLabel, Elided]] = []
        for i, colour in enumerate(RANK_COLOURS):
            badge = QLabel(str(i + 1))
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedSize(20, 20)
            badge.setStyleSheet(f"background: {colour.name()}; color: white; font-weight: 700;"
                                "font-size: 11px; border-radius: 10px;")
            score, move, reply = QLabel(), QLabel(), Elided()
            score.setFixedWidth(48)
            move.setMinimumWidth(52)
            move.setStyleSheet("font-weight: 700;")
            for column, part in enumerate((badge, score, move, reply)):
                grid.addWidget(part, i, column)
            self.rows.append((score, move, reply))
        self.show_lines(())

    def show_lines(self, lines: Sequence[Line], note: str = "") -> None:
        """note explains why there are no lines."""
        for i, (score, move, reply) in enumerate(self.rows):
            line = lines[i] if i < len(lines) else None
            score.setText(line.evaluation() if line else "–")
            move.setText(line.san if line else "")
            reply.setText(line.reply if line else note if i == 0 else "")


class Meter(QWidget):
    """A bar showing who is better: the more white, the better for White."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(26)
        self.share: float | None = None
        self.text = ""
        self.show_share(None)

    def show_share(self, share: float | None, text: str = "") -> None:
        """share is White's part from 0 to 1, or None if it is not known.

        text, such as M2 or 1-0, is shown on the better side instead of percentages.
        """
        self.share, self.text = share, text
        self.setToolTip("No evaluation yet" if share is None else text or
                        f"Winning chances: White {share:.0%}, Black {1 - share:.0%}")
        self.update()

    def labels(self) -> tuple[str, str]:
        """What is written on White's and on Black's part."""
        if self.share is None:
            return "", ""
        if self.text:
            return (self.text, "") if self.share >= 0.5 else ("", self.text)
        white = min(99, max(1, round(self.share * 100)))    # only a forced mate is certain
        return f"{white}%", f"{100 - white}%"

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect())
        shape = QPainterPath()
        shape.addRoundedRect(area, 8, 8)
        painter.setClipPath(shape)
        if self.share is None:
            painter.fillRect(area, QColor(themes.now().raised))
            return
        split = area.width() * self.share
        painter.fillRect(area, QColor("#171513"))
        painter.fillRect(QRectF(area.x(), area.y(), split, area.height()), QColor("#f2f2f2"))
        painter.fillRect(QRectF(area.center().x() - 1, area.y(), 2, area.height()),
                         QColor(AMBER))         # the middle, where the game is equal
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        # Each number is written on its own colour, if there is room for it.
        white, black = self.labels()
        for text, colour, part, side in (
                (white, "#171513", split, Qt.AlignmentFlag.AlignLeft),
                (black, "#f2f2f2", area.width() - split, Qt.AlignmentFlag.AlignRight)):
            if part >= 50:
                painter.setPen(QColor(colour))
                painter.drawText(area.adjusted(10, 0, -10, 0),
                                 side | Qt.AlignmentFlag.AlignVCenter, text)
