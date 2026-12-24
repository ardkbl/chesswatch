"""Real shortcuts, but only in temporary folders."""
import subprocess
import sys
from pathlib import Path

import pytest

from chesswatch import shortcut
from chesswatch.config import ROOT

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def test_created_once_and_found_again(tmp_path):
    assert shortcut.state(tmp_path) == shortcut.MISSING
    path = shortcut.create(tmp_path)
    target, arguments, folder = shortcut.read(path)
    assert target.lower().endswith("pythonw.exe") and arguments == "-m chesswatch"
    assert folder.lower() == str(ROOT).lower()
    assert shortcut.state(tmp_path) == shortcut.READY
    path.rename(tmp_path / "My chess.lnk")               # renamed by the user
    assert shortcut.state(tmp_path) == shortcut.READY


def test_command_for_the_installer(tmp_path):
    for expected in ("Shortcut created", "already there"):
        done = subprocess.run([sys.executable, "-m", "chesswatch", "shortcut", str(tmp_path)],
                              cwd=ROOT, capture_output=True, text=True, timeout=30)
        assert done.returncode == 0 and expected in done.stdout, done.stderr
    assert shortcut.state(tmp_path) == shortcut.READY


def test_other_shortcuts_do_not_count(tmp_path):
    program = tmp_path / "program.exe"
    program.write_bytes(b"")
    icon = ROOT / "chesswatch" / "icon.ico"
    shortcut.write(tmp_path / "Other.lnk", program, "", tmp_path, icon)
    (tmp_path / "Damaged.lnk").write_bytes(b"x")
    assert shortcut.state(tmp_path) == shortcut.MISSING
    link = tmp_path / shortcut.NAME
    shortcut.write(link, program, "-m chesswatch", tmp_path / "old copy", icon)
    assert shortcut.state(tmp_path) == shortcut.OUTDATED     # another copy of the app
    shortcut.write(link, tmp_path / "gone.exe", "-m chesswatch", ROOT, icon)
    assert shortcut.state(tmp_path) == shortcut.OUTDATED     # Python is not there any more
    shortcut.create(tmp_path)
    assert shortcut.state(tmp_path) == shortcut.READY


def test_relative_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)                          # Windows itself refuses such a path
    shortcut.create(Path("."))
    assert shortcut.state(Path(".")) == shortcut.state(tmp_path) == shortcut.READY


def test_any_characters_in_the_path(tmp_path):
    folder = tmp_path / "ğış Шахматы 将棋 & 'x'"
    folder.mkdir()
    program = folder / "прога.exe"
    program.write_bytes(b"")
    link = folder / "ярлык.lnk"
    shortcut.write(link, program, "-m chesswatch", folder, program)
    assert shortcut.read(link) == (str(program), "-m chesswatch", str(folder))
