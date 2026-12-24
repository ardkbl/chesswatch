"""Creating, saving and loading a calibration."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import cv2
import numpy as np

from .geometry import Rect, snap_to_board
from .recognition import PIECES, CalibrationError, Recognizer, Templates, learn_templates

DEFAULT_DIR = Path(__file__).resolve().parent.parent / "calibration"
_VERSION = 1


@dataclass(frozen=True)
class Calibration:
    board: Rect               # physical pixels on the virtual desktop
    monitor: Rect             # the monitor the board was on, same coordinates
    white_at_bottom: bool
    templates: Templates

    @property
    def board_on_monitor(self) -> Rect:
        """The board relative to the top-left corner of its monitor."""
        return self.board.moved(-self.monitor.left, -self.monitor.top)

    def recognizer(self) -> Recognizer:
        return Recognizer(self.templates, self.white_at_bottom)


def calibrate(image: np.ndarray, rough: Rect, white_at_bottom: bool,
              monitor: Rect | None = None) -> Calibration:
    """Calibrate from a picture of a whole monitor showing the starting position.

    rough is relative to the image. monitor is where that monitor sits on the
    virtual desktop, by default the top-left corner.
    """
    if monitor is None:
        monitor = Rect(0, 0, image.shape[1], image.shape[0])
    exact = snap_to_board(image, rough)
    templates = learn_templates(exact.crop(image), white_at_bottom)
    return Calibration(exact.moved(monitor.left, monitor.top), monitor, white_at_bottom, templates)


def _piece_file(symbol: str) -> str:
    return f"{'white' if symbol.isupper() else 'black'}_{symbol.upper()}.png"


def _write_png(path: Path, image: np.ndarray) -> None:
    # cv2.imwrite cannot handle non-ASCII paths on Windows, so encode in memory.
    path.write_bytes(cv2.imencode(".png", image)[1].tobytes())


def read_image(path: Path, flags: int = cv2.IMREAD_COLOR) -> np.ndarray:
    data = np.frombuffer(Path(path).read_bytes(), np.uint8)
    image = cv2.imdecode(data, flags) if data.size else None
    if image is None:
        raise ValueError(f"{path} is not a readable image.")
    return image


def save(calibration: Calibration, folder: Path = DEFAULT_DIR) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    t = calibration.templates
    for i, symbol in enumerate(PIECES):
        alpha = t.masks[i].astype(np.uint8) * 255
        _write_png(folder / _piece_file(symbol), np.dstack([t.colours[i], alpha]))
    for name, colour in (("empty_light", t.light), ("empty_dark", t.dark)):
        size = t.masks.shape[1]
        _write_png(folder / f"{name}.png", np.full((size, size, 3), colour, np.uint8))
    info = {"version": _VERSION, "board": asdict(calibration.board),
            "monitor": asdict(calibration.monitor),
            "white_at_bottom": calibration.white_at_bottom}
    (folder / "calibration.json").write_text(json.dumps(info, indent=2), encoding="utf-8")


def save_orientation(white_at_bottom: bool, folder: Path = DEFAULT_DIR) -> None:
    """Remember that the board was turned around."""
    path = folder / "calibration.json"
    info = json.loads(path.read_text(encoding="utf-8"))
    info["white_at_bottom"] = white_at_bottom
    path.write_text(json.dumps(info, indent=2), encoding="utf-8")


def load(folder: Path = DEFAULT_DIR) -> Calibration:
    try:
        info = json.loads((folder / "calibration.json").read_text(encoding="utf-8"))
        if info["version"] != _VERSION:
            raise CalibrationError("The saved calibration is from another version. Recalibrate.")
        pieces = [read_image(folder / _piece_file(s), cv2.IMREAD_UNCHANGED) for s in PIECES]
        light, dark = (read_image(folder / f"empty_{n}.png")[0, 0].astype(np.int16)
                       for n in ("light", "dark"))
        templates = Templates(np.stack([p[:, :, :3] for p in pieces]),
                              np.stack([p[:, :, 3] > 0 for p in pieces]), light, dark)
        return Calibration(Rect(**info["board"]), Rect(**info["monitor"]),
                           bool(info["white_at_bottom"]), templates)
    except FileNotFoundError:
        raise CalibrationError("No calibration saved yet. Run: python -m chesswatch calibrate")
    except (KeyError, TypeError, ValueError, IndexError) as error:
        raise CalibrationError(f"The saved calibration is damaged ({error}). Recalibrate.")
