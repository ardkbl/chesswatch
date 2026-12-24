"""The shortcut on the Windows desktop.

A shortcut contains full paths, so it has to be made on the PC where it is used. This talks
to Windows directly, because the simpler ways cannot handle every character in a path.
"""
from __future__ import annotations

import ctypes
import os
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from PyQt6.QtCore import QStandardPaths

from .config import ROOT

NAME = "Chesswatch.lnk"
MISSING, OUTDATED, READY = "missing", "outdated", "ready"
_ARGUMENTS = "-m chesswatch"
_LINK_CLASS = uuid.UUID("00021401-0000-0000-C000-000000000046").bytes_le
_SHELL_LINK = uuid.UUID("000214F9-0000-0000-C000-000000000046").bytes_le
_PERSIST_FILE = uuid.UUID("0000010B-0000-0000-C000-000000000046").bytes_le
# Positions of the functions in the two interfaces.
_QUERY, _RELEASE = 0, 2
_GET_FOLDER, _SET_FOLDER, _GET_ARGUMENTS, _SET_ARGUMENTS = 8, 9, 10, 11
_SET_ICON, _GET_PATH, _SET_PATH = 17, 3, 20
_LOAD, _SAVE = 5, 6
_LENGTH = 1024


def _call(item: ctypes.c_void_p, position: int, *arguments, result=None) -> None:
    """Call a function of a COM object. Failures raise OSError."""
    kinds = [type(a) if isinstance(a, ctypes._SimpleCData) else ctypes.c_void_p
             for a in arguments]
    table = ctypes.cast(item, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    kind = ctypes.WINFUNCTYPE(result or ctypes.HRESULT, ctypes.c_void_p, *kinds)
    kind(table[position])(item, *(a if isinstance(a, ctypes._SimpleCData)
                                  else ctypes.cast(a, ctypes.c_void_p) for a in arguments))


@contextmanager
def _open_link() -> Iterator[tuple[ctypes.c_void_p, ctypes.c_void_p]]:
    """An empty shortcut, as the object for its contents and the one for its file."""
    ole32 = ctypes.WinDLL("ole32")
    ready = ole32.CoInitialize(None) >= 0       # negative if Qt has done it differently
    link, file = ctypes.c_void_p(), ctypes.c_void_p()
    try:
        ctypes.OleDLL("ole32").CoCreateInstance(_LINK_CLASS, None, 1, _SHELL_LINK,
                                                ctypes.byref(link))
        _call(link, _QUERY, ctypes.c_char_p(_PERSIST_FILE), ctypes.pointer(file))
        yield link, file
    finally:
        for item in (file, link):
            if item:
                _call(item, _RELEASE, result=ctypes.c_ulong)
        if ready:
            ole32.CoUninitialize()


def write(path: Path, target: Path, arguments: str, folder: Path, icon: Path) -> None:
    text = ctypes.c_wchar_p
    with _open_link() as (link, file):
        _call(link, _SET_PATH, text(str(target)))
        _call(link, _SET_ARGUMENTS, text(arguments))
        _call(link, _SET_FOLDER, text(str(folder)))
        _call(link, _SET_ICON, text(str(icon)), ctypes.c_int(0))
        _call(file, _SAVE, text(str(path.absolute())), ctypes.c_int(1))


def read(path: Path) -> tuple[str, str, str]:
    """The target, the arguments and the folder of a shortcut."""
    size = ctypes.c_int(_LENGTH)
    target, arguments, folder = (ctypes.create_unicode_buffer(_LENGTH) for _ in range(3))
    with _open_link() as (link, file):
        _call(file, _LOAD, ctypes.c_wchar_p(str(path.absolute())), ctypes.c_ulong(0))
        _call(link, _GET_PATH, target, size, ctypes.c_void_p(), ctypes.c_ulong(4))
        _call(link, _GET_ARGUMENTS, arguments, size)
        _call(link, _GET_FOLDER, folder, size)
    return target.value, arguments.value, folder.value


def _works(path: Path) -> bool:
    """Whether a shortcut starts this copy of the app."""
    try:
        target, arguments, folder = read(path)
    except OSError:                 # damaged, or not a real shortcut
        return False
    return (arguments.strip() == _ARGUMENTS and Path(target).is_file()
            and os.path.normcase(folder) == os.path.normcase(ROOT))


def desktop_folder() -> Path:
    """Also right if the desktop is kept in OneDrive or on another drive."""
    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation))


def state(desktop: Path) -> str:
    """READY also if it was renamed. OUTDATED if it starts another copy or nothing at all."""
    if any(_works(path) for path in desktop.glob("*.lnk")):
        return READY
    return OUTDATED if (desktop / NAME).exists() else MISSING


def create(desktop: Path) -> Path:
    """Make the shortcut, or correct the one that is there."""
    quiet = Path(sys.executable).with_name("pythonw.exe")       # opens no console window
    path = desktop / NAME
    write(path, quiet if quiet.is_file() else Path(sys.executable), _ARGUMENTS, ROOT,
          Path(__file__).with_name("icon.ico"))
    return path
