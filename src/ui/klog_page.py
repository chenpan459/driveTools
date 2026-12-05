"""内核日志页：只读抓取 dmesg，并按板卡关键字归类。"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ui.theme import BG


class KlogPage:
    def __init__(self, app, notebook: ttk.Notebook) -> None:
        self.app = app
        self.frame = tk.Frame(notebook, bg=BG)
        image = app.kit.icon("file")
        options = {"image": image, "compound": "left"} if image is not None else {}
        notebook.add(self.frame, text="内核日志", **options)
        self.buttons: list[tk.Button] = []
        self.log_path = ""
        self._build()

    def _build(self) -> None:
        app = self.app
        bar = tk.Frame(self.frame, bg=BG)
        bar.pack(fill="x", padx=16, pady=(12, 0))
        button = app.kit.button(bar, "抓内核日志", app._grab_klog, "download", "blue")
        button.pack(side="left", padx=(0, 6))
        self.buttons.append(button)
        app.kit.button(bar, "打开日志文件", self.open_log, "external", "slate").pack(side="left")
        note = tk.Frame(self.frame, bg=BG)
        note.pack(fill="x", padx=16, pady=(8, 0))
        app.kit.caption(note, "只读取 dmesg 的最后 4000 行。按当前板卡的视频关键字归类错误、警告和相关行，不改设备。", BG)

        body = tk.Frame(self.frame, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=12)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        outer, card = app.kit.card(body)
        outer.grid(row=0, column=0, sticky="nsew")
        app.kit.heading(card, "分析结果")
        self.detail = app._text_panel(card, 18)
        self.detail.pack(fill="both", expand=True, pady=(10, 0))

    def show(self, text: str, log_path: str) -> None:
        self.log_path = log_path
        self.app._set_text(self.detail, text)

    def open_log(self) -> None:
        from tkinter import messagebox

        from winutil.win_shell import open_external

        if self.log_path:
            open_external(self.log_path)
            return
        messagebox.showinfo("编码卡视频节点", "还没有内核日志")
