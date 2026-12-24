import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # no windows during tests
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chesswatch.calibration import calibrate, read_image  # noqa: E402
from chesswatch.geometry import Rect  # noqa: E402

import drawn  # noqa: E402

SHOTS = Path(__file__).parent / "screenshots"       # real ones, only on the developer's PC
ROUGH = Rect(231, 160, 820, 798)       # deliberately sloppy, like a hand-drawn rectangle


def pytest_generate_tests(metafunc):
    """Everything that looks at a board runs with the drawn one, and with real ones if present."""
    if "shot" in metafunc.fixturenames:
        looks = ["drawn", "real"] if SHOTS.is_dir() else ["drawn"]
        metafunc.parametrize("shot", looks, indirect=True, scope="session")


@pytest.fixture(scope="session")
def shot(request):
    if request.param == "drawn":
        return drawn.picture
    return lambda name: read_image(SHOTS / f"{name}.png")


@pytest.fixture(scope="session")
def calibration(shot):
    return calibrate(shot("chess"), ROUGH, white_at_bottom=True)
