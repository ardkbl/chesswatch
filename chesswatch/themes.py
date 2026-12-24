"""The colours and decorations of the window."""
from __future__ import annotations

import math
from dataclasses import dataclass

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen

GREY, GREEN, AMBER, RED = "#8f877b", "#5fa04e", "#d99a2b", "#e0574f"    # for the status
ORANGE = "#f58a1f"      # like the overlay's colour for moves that are bad on purpose


@dataclass(frozen=True)
class Theme:
    name: str
    background: str
    card: str
    raised: str             # buttons
    hover: str
    text: str
    muted: str
    accent: str             # the main button and whatever is chosen
    accent_hover: str
    on: str                 # switches and the slider
    radius: int = 12        # of the cards. Buttons are a little less round.
    border: str = "transparent"     # around the cards
    festive: bool = False


THEMES = {
    "warm": Theme("Warm", "#262320", "#332f2b", "#474139", "#565046", "#f5efe6", "#b3aa9d",
                  "#4c8a3f", "#5a9d4b", "#5a9d4b"),
    "christmas": Theme("Christmas", "#0f2a1e", "#183b2b", "#28523d", "#33664c", "#fdf6e9",
                       "#a9c7b5", "#b3322c", "#c8403a", "#d8a531", festive=True),
    "simple": Theme("Simple", "#1f1f1f", "#1f1f1f", "#2e2e2e", "#3a3a3a", "#ececec", "#9a9a9a",
                    "#3a6ea5", "#457db8", "#457db8", radius=4, border="#353535"),
}


def mix(first: str, second: str, share: float) -> str:
    """share is how much of the second colour there is, from 0 to 1."""
    a, b = QColor(first), QColor(second)
    return QColor(*(round(x + (y - x) * share) for x, y in
                    zip(a.getRgb()[:3], b.getRgb()[:3]))).name()


def style(t: Theme) -> str:
    off, off_text = mix(t.raised, t.card, 0.6), mix(t.muted, t.card, 0.35)
    round_ = max(3, t.radius - 4)
    return f"""
QWidget {{ color: {t.text}; font-family: "Segoe UI"; font-size: 13px; }}
QWidget#window, QDialog, QMessageBox {{ background: {t.background}; }}
QFrame#card {{ background: {t.card}; border-radius: {t.radius}px; border: 1px solid {t.border}; }}
QLabel, QRadioButton, QCheckBox {{ background: transparent; }}
QLabel[role="muted"] {{ color: {t.muted}; }}
QLabel[role="title"] {{ color: {t.muted}; font-weight: 600; }}
QLabel[role="big"] {{ font-size: 28px; font-weight: 700; }}
QPushButton {{ background: {t.raised}; border: 1px solid transparent; border-radius: {round_}px;
               padding: 7px 10px; }}
QPushButton:hover {{ background: {t.hover}; }}
QPushButton:focus {{ border-color: {t.muted}; }}
QPushButton:checked {{ background: {t.accent}; color: white; font-weight: 600; }}
QPushButton:disabled {{ color: {off_text}; background: {off}; }}
QPushButton:checked:disabled {{ color: {t.muted}; background: {mix(t.accent, t.card, 0.5)}; }}
QPushButton[role="main"] {{ background: {t.accent}; color: white; font-size: 15px;
                            font-weight: 700; padding: 10px; }}
QPushButton[role="main"]:hover {{ background: {t.accent_hover}; }}
QPushButton[role="main"]:disabled {{ background: {mix(t.accent, t.card, 0.7)};
                                     color: {t.muted}; }}
QPushButton[role="stop"] {{ font-size: 15px; font-weight: 700; padding: 10px; }}
QPushButton[role="chip"] {{ padding: 6px 2px; }}
QPushButton[role="fold"] {{ background: transparent; text-align: left; font-weight: 600;
                            padding: 4px 2px; }}
QPushButton[role="fold"]:hover {{ color: white; background: transparent; }}
QPushButton[role="round"] {{ font-size: 16px; font-weight: 700; padding: 0; }}
QLineEdit {{ background: {t.background}; border: 1px solid {t.raised}; border-radius: {round_}px;
             padding: 5px 8px; selection-background-color: {t.accent}; }}
QSpinBox {{ background: transparent; border: none; font-weight: 600;
            selection-background-color: {t.accent}; }}
QSpinBox:disabled {{ color: {off_text}; }}
QSlider {{ min-height: 24px; }}
QSlider::groove:horizontal {{ height: 6px; border-radius: 3px; background: {t.raised}; }}
QSlider::sub-page:horizontal {{ background: {t.on}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {t.text}; width: 18px; height: 18px; margin: -6px 0;
                              border-radius: 9px; }}
QSlider::handle:horizontal:hover, QSlider::handle:horizontal:focus {{ background: white; }}
QSlider::sub-page:horizontal:disabled {{ background: {mix(t.on, t.card, 0.6)}; }}
QSlider::handle:horizontal:disabled {{ background: {off_text}; }}
QToolTip {{ background: {t.raised}; color: {t.text}; border: 1px solid {t.hover}; padding: 4px; }}
"""


_now = THEMES["warm"]


def use(name: str) -> Theme:
    """Choose the theme for everything that is painted from now on."""
    global _now
    _now = THEMES[name]
    return _now


def now() -> Theme:
    return _now


# --- Christmas decorations. They stand still, so they take no time from the arrow. ---

GARLAND_HEIGHT = 24
_BULBS = ("#e8483f", "#f2c14b", "#5fb6e6", "#f7f1e3")


def paint_garland(painter: QPainter, width: float) -> None:
    """A string of lights along the top of the window."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    sags = max(1, round(width / 130))
    span = width / sags

    def height(x: float) -> float:
        return 3 + 9 * math.sin(math.pi * (x % span) / span)

    wire = QPainterPath(QPointF(0, height(0)))
    for x in range(1, round(width) + 1, 2):
        wire.lineTo(x, height(x))
    painter.setPen(QPen(QColor("#0a1c14"), 2))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(wire)
    painter.setPen(Qt.PenStyle.NoPen)
    count = round(width / 26)
    for i in range(count):
        x = (i + 0.5) * width / count
        y, colour = height(x), QColor(_BULBS[i % len(_BULBS)])
        glow = QColor(colour)
        glow.setAlpha(45)
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(x, y + 7), 9, 9)
        painter.setBrush(QColor("#d8a531"))
        painter.drawRect(QRectF(x - 2, y, 4, 3))
        painter.setBrush(colour)
        painter.drawEllipse(QPointF(x, y + 7), 3.6, 5)


def paint_snow(painter: QPainter, area: QRectF, radius: float) -> None:
    """Snow lying on the upper edge of a card."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    shape = QPainterPath()
    shape.addRoundedRect(area, radius, radius)
    painter.setClipPath(shape)
    snow = QPainterPath(QPointF(area.left(), area.top()))
    for x in range(0, round(area.width()) + 4, 4):
        depth = 3.4 + 1.5 * math.sin(x / 17) + 1.1 * math.sin(x / 7.3 + 1)
        snow.lineTo(area.left() + x, area.top() + depth)
    snow.lineTo(area.right(), area.top())
    painter.fillPath(snow, QColor(250, 252, 255, 235))
