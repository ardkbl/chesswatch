"""Problems at startup, seen the way a user sees them."""
import subprocess
import sys

import mss.exception
import numpy as np
import pytest

from chesswatch import app, config
from chesswatch.capture import CaptureError, ScreenCapture
from chesswatch.geometry import Rect


def run(code):
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          cwd=config.ROOT, timeout=30)


def test_missing_package_says_how_to_install_it():
    done = run("import sys, runpy; sys.modules['cv2'] = None; sys.argv = ['chesswatch', 'fen'];"
               "runpy.run_module('chesswatch', run_name='__main__')")
    assert done.returncode == 1 and "Traceback" not in done.stderr
    assert "'cv2' is missing" in done.stderr and "requirements.txt" in done.stderr


def test_missing_package_without_a_console_opens_a_message(tmp_path):
    shown = tmp_path / "shown.txt"
    run("import sys, runpy, ctypes, types, pathlib;"
        f"box = lambda *a: pathlib.Path(r'{shown}').write_text(a[1]);"
        "ctypes.windll = types.SimpleNamespace(user32=types.SimpleNamespace(MessageBoxW=box));"
        "sys.modules['cv2'] = None; sys.stderr = None; sys.argv = ['chesswatch'];"
        "runpy.run_module('chesswatch', run_name='__main__')")
    assert "'cv2' is missing" in shown.read_text()


def test_broken_config_opens_a_message_instead_of_the_app(monkeypatch):
    messages = []

    def broken():
        raise config.ConfigError("think_ms must be a whole number")
    monkeypatch.setattr(app, "load_config", broken)
    monkeypatch.setattr(app, "QApplication", lambda args: __import__("types").SimpleNamespace(
        setApplicationName=lambda n: None, setWindowIcon=lambda i: None, setStyle=lambda s: None,
        setQuitOnLastWindowClosed=lambda q: None))
    monkeypatch.setattr(app, "QIcon", lambda path: None)     # needs a real QApplication
    monkeypatch.setattr(app.QMessageBox, "critical", lambda *args: messages.append(args[2]))
    monkeypatch.setattr("chesswatch.console.start_logging", lambda: None)
    assert app.run_app() == 1 and "think_ms" in messages[0]


class FakeMss:
    """Fails a number of times, like a screen that has just been unlocked."""
    failures = 0

    def grab(self, area):
        if FakeMss.failures > 0:
            FakeMss.failures -= 1
            raise mss.exception.ScreenShotError("BitBlt failed")
        w, h = area["width"], area["height"]
        return type("Shot", (), {"bgra": bytes(w * h * 4), "width": w, "height": h})

    def close(self):
        pass


def test_capture_reconnects_once_then_reports(monkeypatch):
    monkeypatch.setattr("chesswatch.capture.mss.MSS", FakeMss)
    capture = ScreenCapture()
    FakeMss.failures = 1
    assert np.shape(capture.grab(Rect(0, 0, 4, 3))) == (3, 4, 3)
    FakeMss.failures = 2
    with pytest.raises(CaptureError, match="BitBlt"):
        capture.grab(Rect(0, 0, 4, 3))
