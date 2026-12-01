"""Windows 高分辨率和用系统程序打开文件。"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path


def enable_windows_dpi() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def open_external(path: str) -> None:
    if sys.platform == "win32":
        os.startfile(path)
        return
    command = ["open", path] if sys.platform == "darwin" else ["xdg-open", path]
    subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def open_folder(path: str) -> None:
    target = Path(path).expanduser()
    folder = target if target.is_dir() else target.parent
    open_external(str(folder))
