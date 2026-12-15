"""编码卡日志页：读取 /proc/uptime 和 /sys/fs/pstore。"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ui.theme import BG


class CardLogPage:
    def __init__(self, app, notebook: ttk.Notebook) -> None:
        self.app = app
        self.frame = tk.Frame(notebook, bg=BG)
        image = app.kit.icon("read")
        options = {"image": image, "compound": "left"} if image is not None else {}
        notebook.add(self.frame, text="编码卡日志", **options)
        self.buttons: list[tk.Button] = []
        self.log_path = ""
        self._build()

    def _build(self) -> None:
        app = self.app
        bar = tk.Frame(self.frame, bg=BG)
        bar.pack(fill="x", padx=16, pady=(12, 0))
        button = app.kit.button(bar, "获取日志", app._grab_cardlog, "download", "blue")
        button.pack(side="left", padx=(0, 6))
        self.buttons.append(button)
        app.kit.button(bar, "打开日志文件", self.open_log, "external", "slate").pack(side="left")
        note = tk.Frame(self.frame, bg=BG)
        note.pack(fill="x", padx=16, pady=(8, 0))
        app.kit.caption(note, "只读取 /proc/uptime 和 /sys/fs/pstore 目录里的文件，不删除记录，不改设备。单个文件最多取 256KB。", BG)

        body = tk.Frame(self.frame, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=12)
        body.columnconfigure(0, weight=2)
        body.columnconfigure(1, weight=3)
        body.rowconfigure(0, weight=1)
        left_outer, left = app.kit.card(body)
        left_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        app.kit.heading(left, "分析结果")
        self.detail = app._text_panel(left, 18)
        self.detail.pack(fill="both", expand=True, pady=(10, 0))
        right_outer, right = app.kit.card(body)
        right_outer.grid(row=0, column=1, sticky="nsew")
        app.kit.heading(right, "原始内容")
        self.raw = app._text_panel(right, 18)
        self.raw.pack(fill="both", expand=True, pady=(10, 0))

    def show(self, text: str, raw: str, log_path: str) -> None:
        self.log_path = log_path
        self.app._set_text(self.detail, text)
        self.app._set_text(self.raw, raw)

    def open_log(self) -> None:
        from tkinter import messagebox

        from winutil.win_shell import open_external

        if self.log_path:
            open_external(self.log_path)
            return
        messagebox.showinfo("编码卡视频节点", "还没有编码卡日志")
