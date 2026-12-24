"""Command line: python -m chesswatch opens the app. The other commands are extras."""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

try:
    import chess

    from . import calibration as cal
    from . import config
    from .engine import EngineError
    from .geometry import BoardNotFound, Rect, snap_to_board
    from .recognition import CalibrationError
except ModuleNotFoundError as error:
    python = sys.executable.replace("pythonw.exe", "python.exe")
    message = (f"The Python package '{error.name}' is missing. Install everything with:\n"
               f"  \"{python}\" -m pip install -r requirements.txt")
    if sys.stderr is None:      # started from the shortcut, without a console
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "Chesswatch", 0x10)
    sys.exit(message)


def _wait(seconds: int) -> None:
    for left in range(seconds, 0, -1):
        print(f"\rShow the board. Capturing in {left}... ", end="", flush=True)
        time.sleep(1)
    if seconds:
        print("\r" + " " * 40 + "\r", end="")


def _parse_rect(text: str) -> Rect:
    try:
        left, top, width, height = (int(part) for part in text.split(","))
        return Rect(left, top, width, height)
    except ValueError:
        raise argparse.ArgumentTypeError("use LEFT,TOP,WIDTH,HEIGHT in pixels")


def _calibrate(args: argparse.Namespace) -> int:
    if args.image:
        if not args.rect:
            raise CalibrationError("--image also needs --rect LEFT,TOP,WIDTH,HEIGHT.")
        result = cal.calibrate(cal.read_image(args.image), args.rect, not args.black_at_bottom)
    else:
        from PyQt6.QtWidgets import QApplication
        from .calibration_ui import CalibrationSession
        app = QApplication([])
        _wait(args.delay)
        session, results = CalibrationSession(), []
        session.finished.connect(lambda r: (results.append(r), app.quit()))
        session.start()
        app.exec()
        result = results[0] if results else None
    if result is None:
        print("Cancelled. Nothing was saved.")
        return 1
    cal.save(result)
    b = result.board
    print(f"Saved. Board: {b.width} x {b.height} pixels at ({b.left}, {b.top}), "
          f"{'White' if result.white_at_bottom else 'Black'} at the bottom.")
    return 0


def _fen(args: argparse.Namespace) -> int:
    calibration = cal.load()
    if args.image:
        image = cal.read_image(args.image)
        # Screenshots may be cropped by a few pixels, so look for the board again.
        board = snap_to_board(image, calibration.board_on_monitor).crop(image)
    else:
        from .capture import ScreenCapture
        _wait(args.delay)
        with ScreenCapture() as capture:
            board = capture.grab(calibration.board)
    started = time.perf_counter()
    reading = calibration.recognizer().read(board)
    elapsed = (time.perf_counter() - started) * 1000
    print(reading.diagram())
    print()
    if reading.complete:
        print("Position:", reading.placement())
    else:
        print("Unreadable (covered?):",
              " ".join(chess.square_name(s) for s in reading.unreadable))
    print(f"Recognition took {elapsed:.0f} ms")
    return 0 if reading.complete else 2


def _app(args: argparse.Namespace) -> int:
    from .app import run_app
    return run_app()


def _track(args: argparse.Namespace) -> int:
    from .console import track
    track(cal.load(), config.load())
    return 0


def _shortcut(args: argparse.Namespace) -> int:
    from . import shortcut
    folder = args.folder or shortcut.desktop_folder()
    if shortcut.state(folder) == shortcut.READY:
        print("The shortcut is already there.")
    else:
        print(f"Shortcut created: {shortcut.create(folder)}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="chesswatch")
    commands = parser.add_subparsers(dest="command")
    parser.set_defaults(run=_app)

    calibrate = commands.add_parser("calibrate", help="select the board and learn the pieces")
    calibrate.add_argument("--delay", type=int, default=3, help="seconds before capturing")
    calibrate.add_argument("--image", type=Path, help="use a screenshot instead of the screen")
    calibrate.add_argument("--rect", type=_parse_rect, help="rough board position in --image")
    calibrate.add_argument("--black-at-bottom", action="store_true", help="for --image")
    calibrate.set_defaults(run=_calibrate)

    fen = commands.add_parser("fen", help="print the position on the board")
    fen.add_argument("image", nargs="?", type=Path, help="screenshot; default is the live screen")
    fen.add_argument("--delay", type=int, default=3, help="seconds before capturing")
    fen.set_defaults(run=_fen)

    track = commands.add_parser("track", help="follow the game and print the best moves")
    track.set_defaults(run=_track)

    shortcut = commands.add_parser("shortcut", help="put a shortcut on the desktop")
    shortcut.add_argument("folder", nargs="?", type=Path, help="another place than the desktop")
    shortcut.set_defaults(run=_shortcut)

    args = parser.parse_args()
    try:
        return args.run(args)
    except (BoardNotFound, CalibrationError, config.ConfigError, EngineError, OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
