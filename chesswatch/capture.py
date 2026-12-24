"""Screen capture. All coordinates are physical pixels on the virtual desktop."""
from __future__ import annotations

import ctypes
import sys

import mss
import mss.exception
import numpy as np

from .geometry import Rect


class CaptureError(Exception):
    """The screen cannot be captured at the moment."""


def enable_dpi_awareness() -> None:
    """Make Windows report real pixels on every monitor. Harmless if already set."""
    if sys.platform != "win32":
        return
    try:
        per_monitor_v2 = ctypes.c_void_p(-4)
        ctypes.windll.user32.SetProcessDpiAwarenessContext(per_monitor_v2)
    except (AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()


class ScreenCapture:
    """Grabs parts of the screen. Create and use it on a single thread."""

    def __init__(self) -> None:
        enable_dpi_awareness()
        self._mss = mss.MSS()

    def monitors(self) -> list[Rect]:
        return [Rect(m["left"], m["top"], m["width"], m["height"])
                for m in self._mss.monitors[1:]]

    def grab(self, rect: Rect) -> np.ndarray:
        """Return the pixels of rect as a BGR image."""
        area = {"left": rect.left, "top": rect.top, "width": rect.width, "height": rect.height}
        try:
            shot = self._mss.grab(area)
        except (mss.exception.ScreenShotError, OSError):
            # Locking the PC or changing the display makes the old connection useless.
            try:
                self._mss.close()
                self._mss = mss.MSS()
                shot = self._mss.grab(area)
            except (mss.exception.ScreenShotError, OSError) as error:
                raise CaptureError(str(error)) from error
        bgra = np.frombuffer(shot.bgra, dtype=np.uint8).reshape(shot.height, shot.width, 4)
        return bgra[:, :, :3].copy()

    def close(self) -> None:
        self._mss.close()

    def __enter__(self) -> "ScreenCapture":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
