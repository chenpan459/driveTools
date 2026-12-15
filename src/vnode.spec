# -*- mode: python ; coding: utf-8 -*-
"""Windows 上由 build_windows.bat 调用。

生成单个 release\\编码卡视频节点.exe。
"""

import os
import sys
from pathlib import Path

from PyInstaller.config import CONF

src = Path(SPECPATH).resolve()
temp_root = os.environ.get("TEMP") or os.environ.get("TMP") or os.environ.get("TMPDIR") or "/tmp"
work = Path(temp_root) / "vnode-build" / CONF["specnm"]
work.mkdir(parents=True, exist_ok=True)
CONF["workpath"] = str(work)
CONF["warnfile"] = str(work / f"warn-{CONF['specnm']}.txt")
CONF["dot-file"] = str(work / f"graph-{CONF['specnm']}.dot")
CONF["xref-file"] = str(work / f"xref-{CONF['specnm']}.html")
release = src.parent / "release"
release.mkdir(parents=True, exist_ok=True)
CONF["distpath"] = str(release)


def windows_runtime_binaries():
    if sys.platform != "win32":
        return []
    roots = [Path(sys.base_prefix), Path(getattr(sys, "_base_executable", sys.executable)).resolve().parent]
    names = [
        f"python{sys.version_info.major}{sys.version_info.minor}.dll",
        "python3.dll",
        "vcruntime140.dll",
        "vcruntime140_1.dll",
    ]
    found = []
    seen = set()
    for root in roots:
        for name in names:
            path = root / name
            key = name.lower()
            if key in seen or not path.is_file():
                continue
            seen.add(key)
            found.append((str(path), "."))
    return found


a = Analysis(
    [str(src / "vnode_app.py")],
    pathex=[str(src)],
    binaries=windows_runtime_binaries(),
    datas=[
        (str(src.parent / "profiles"), "profiles"),
        (str(src / "assets" / "icons"), "assets/icons"),
        (str(src / "assets" / "app.ico"), "assets"),
        (str(src / "assets" / "app.png"), "assets"),
    ],
    hiddenimports=[
        "analyze",
        "analyze.clip",
        "analyze.grab",
        "analyze.cardlog",
        "analyze.klog",
        "analyze.probe",
        "analyze.profiles",
        "analyze.report",
        "device",
        "device.hosts",
        "device.ssh_session",
        "device.shell",
        "device.ota",
        "winutil",
        "winutil.win_shell",
        "winutil.win_msg",
        "ui",
        "ui.app",
        "ui.theme",
        "ui.kit",
        "ui.status_page",
        "ui.media_page",
        "ui.klog_page",
        "ui.cardlog_page",
        "ui.ssh_page",
        "ui.ota_page",
        "paramiko",
        "paramiko.transport",
        "cryptography",
        "PIL",
        "PIL.Image",
        "PIL.ImageTk",
        "PIL.ImageStat",
        "PIL.PngImagePlugin",
        "tkinter",
        "tkinter.constants",
        "tkinter.commondialog",
        "tkinter.dialog",
        "tkinter.filedialog",
        "tkinter.messagebox",
        "tkinter.ttk",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="编码卡视频节点",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon=str(src / "assets" / "app.ico"),
)
