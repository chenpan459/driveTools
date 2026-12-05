"""节点状态页：查询通路，并按当前时序抓一帧。"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ui.theme import BG, GREEN, LINE, MUTED, PANEL, PREVIEW_BG, AMBER, BLUE, RED


STATUS_COLOR = {
    "正常": GREEN,
    "无信号": AMBER,
    "节点号偏移": AMBER,
    "占用": BLUE,
    "异常": RED,
    "未查": MUTED,
    "未完成": MUTED,
    "跳过": MUTED,
}


class StatusPage:
    def __init__(self, app, notebook: ttk.Notebook) -> None:
        self.app = app
        self.frame = tk.Frame(notebook, bg=BG)
        image = app.kit.icon("read")
        options = {"image": image, "compound": "left"} if image is not None else {}
        notebook.add(self.frame, text="节点状态", **options)
        self.buttons: list[tk.Button] = []
        self._build()

    def _build(self) -> None:
        app = self.app
        bar = tk.Frame(self.frame, bg=BG)
        bar.pack(fill="x", padx=16, pady=(12, 0))
        for text, command, icon, tone in (
            ("查询", app._query, "read", "blue"),
            ("抓当前路", app._grab_current, "send", "amber"),
            ("抓全部空闲路", app._grab_all, "download", "teal"),
        ):
            button = app.kit.button(bar, text, command, icon, tone)
            button.pack(side="left", padx=(0, 6))
            self.buttons.append(button)
        tk.Frame(bar, bg=LINE, width=1).pack(side="left", fill="y", padx=10, pady=2)
        for text, command, icon, tone in (
            ("打开结果目录", app._open_report, "folder", "slate"),
            ("用系统看图打开", app._open_image, "external", "teal"),
        ):
            app.kit.button(bar, text, command, icon, tone).pack(side="left", padx=(0, 6))

        body = tk.Frame(self.frame, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=12)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=3)
        body.rowconfigure(0, weight=1)

        left_outer, left = app.kit.card(body)
        left_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        app.kit.heading(left, "视频通路")
        self.tree = ttk.Treeview(left, columns=("status",), show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="通路")
        self.tree.heading("status", text="状态")
        self.tree.column("#0", width=150, stretch=True)
        self.tree.column("status", width=90, anchor="center")
        for name, color in STATUS_COLOR.items():
            self.tree.tag_configure(name, foreground=color)
        self.tree.pack(fill="both", expand=True, pady=(10, 0))
        self.tree.bind("<<TreeviewSelect>>", lambda _event: app._show_selected())

        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=3)
        right.rowconfigure(1, weight=2)
        detail_outer, detail = app.kit.card(right)
        detail_outer.grid(row=0, column=0, sticky="nsew", pady=(0, 12))
        app.kit.heading(detail, "节点状态")
        self.detail = app._text_panel(detail, 12)
        self.detail.pack(fill="both", expand=True, pady=(10, 0))

        image_outer, image = app.kit.card(right)
        image_outer.grid(row=1, column=0, sticky="nsew")
        app.kit.heading(image, "抓图")
        preview_row = tk.Frame(image, bg=PANEL)
        preview_row.pack(fill="both", expand=True, pady=(10, 0))
        self.preview = tk.Label(preview_row, text="无预览", bg=PREVIEW_BG, fg=MUTED, width=36, height=8, font=app.ui_font)
        self.preview.pack(side="left", fill="both", expand=True, padx=(0, 12))
        self.image_text = app._text_panel(preview_row, 8)
        self.image_text.pack(side="left", fill="both", expand=True)
