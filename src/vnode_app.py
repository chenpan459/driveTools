#!/usr/bin/env python3
"""编码卡视频节点状态。

    python3 src/vnode_app.py
    python3 src/vnode_app.py --check

Windows 上双击仓库根目录的 编码卡视频节点.bat。
在 Windows 上双击 build_windows.bat，生成 release\\编码卡视频节点.exe。
"""

from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path

VERSION = "1.0.0"


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def install_frozen_excepthook() -> None:
    if not getattr(sys, "frozen", False):
        return
    log_path = app_dir() / "error.log"

    def hook(exc_type, exc, tb) -> None:
        import traceback
        from tkinter import messagebox

        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            log_path.write_text(text, encoding="utf-8")
        except OSError:
            pass
        if not issubclass(exc_type, KeyboardInterrupt):
            try:
                messagebox.showerror("编码卡视频节点", text[-2000:])
            except Exception:
                pass

    sys.excepthook = hook
    if hasattr(threading, "excepthook"):
        def thread_hook(args) -> None:
            hook(args.exc_type, args.exc_value, args.exc_traceback)
        threading.excepthook = thread_hook


def check() -> int:
    from analyze.cardlog import build_cardlog_script, cardlog_forbidden, self_check_cardlog
    from analyze.clip import self_check_avi
    from analyze.grab import build_grab_script, choose_size, grab_forbidden, script_forbidden, self_check_convert
    from analyze.klog import build_klog_script, klog_forbidden, self_check_klog
    from analyze.probe import PathState, build_status_script, self_check_judge, self_check_shell, status_forbidden
    from analyze.profiles import load_profiles
    from device.ota import self_check_ota

    boards = load_profiles()
    for board in boards:
        script = build_status_script(board)
        bad = status_forbidden(script)
        if bad:
            print(f"{board['id']} 的查询脚本含有禁止操作：{bad}", file=sys.stderr)
            return 1
        for path in board["paths"]:
            if f"===BEGIN {path['id']} resolve===" not in script:
                print(f"查询脚本缺少 {path['id']}", file=sys.stderr)
                return 1
            grabbed = build_grab_script(path, path["video"]["dev"], 1920, 1080, path["fourcc"])
            bad = grab_forbidden(grabbed)
            if bad:
                print(f"{board['id']} {path['id']} 的抓图脚本不正确：{bad}", file=sys.stderr)
                return 1
            clip = build_grab_script(path, path["video"]["dev"], 1920, 1080, path["fourcc"], frames=12)
            bad = script_forbidden(clip)
            if bad or "--stream-count=12" not in clip or "SKIP_FFMPEG" not in clip:
                print(f"{board['id']} {path['id']} 的视频脚本不正确：{bad}", file=sys.stderr)
                return 1
    self_check_convert()
    self_check_avi()
    self_check_klog()
    self_check_cardlog()
    bad = cardlog_forbidden(build_cardlog_script())
    if bad or "/sys/fs/pstore" not in build_cardlog_script():
        print(f"编码卡日志脚本不正确：{bad}", file=sys.stderr)
        return 1
    self_check_ota()
    bad = klog_forbidden(build_klog_script())
    if bad or "dmesg" not in build_klog_script():
        print(f"内核日志脚本不正确：{bad}", file=sys.stderr)
        return 1
    self_check_judge(boards)
    self_check_shell()
    sample = PathState(path_id="demo", title="", summary="", note="", status="正常")
    sample.timing_w, sample.timing_h = 2560, 1440
    sample.width, sample.height = 1920, 1080
    width, height, _source = choose_size(sample, {"fourcc": "BGR3"})
    if (width, height) != (2560, 1440):
        print("抓图尺寸没有优先使用时序", file=sys.stderr)
        return 1
    sample.timing_w = sample.timing_h = sample.width = sample.height = 0
    width, height, source = choose_size(sample, {"fourcc": "BGR3"})
    if (width, height) != (1920, 1080) or "1920x1080" not in source:
        print("没有时序时应按 1920x1080 抓", file=sys.stderr)
        return 1
    print("check ok")
    return 0


def main() -> None:
    install_frozen_excepthook()
    parser = argparse.ArgumentParser(description="查看编码卡视频节点状态并抓图")
    parser.add_argument("--check", action="store_true", help="检查配置和转换后退出")
    args = parser.parse_args()
    if args.check:
        raise SystemExit(check())
    from analyze.profiles import load_profiles
    from winutil.win_shell import enable_windows_dpi
    import tkinter as tk
    from ui.app import DesktopApp

    enable_windows_dpi()
    boards = load_profiles()
    root = tk.Tk()
    DesktopApp(root, boards)
    root.mainloop()


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    main()
