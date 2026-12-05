"""升级包页：选择本机镜像，推到 /userdata/update.img，再执行 update ota。"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ui.theme import BG, MUTED


class OtaPage:
    def __init__(self, app, notebook: ttk.Notebook) -> None:
        self.app = app
        self.frame = tk.Frame(notebook, bg=BG)
        image = app.kit.icon("box")
        options = {"image": image, "compound": "left"} if image is not None else {}
        notebook.add(self.frame, text="升级包", **options)
        self.buttons: list[tk.Button] = []
        self.image_var = tk.StringVar()
        self._build()

    def _build(self) -> None:
        app = self.app
        bar = tk.Frame(self.frame, bg=BG)
        bar.pack(fill="x", padx=16, pady=(12, 0))
        tk.Label(bar, text="镜像", bg=BG, fg=MUTED).pack(side="left")
        app.kit.entry(bar, self.image_var, 48).pack(side="left", padx=(6, 6), ipady=4)
        app.kit.button(bar, "选择", app._pick_ota, "file", "slate").pack(side="left", padx=(0, 14))
        push = app.kit.button(bar, "推送", app._push_ota, "send", "blue")
        upgrade = app.kit.button(bar, "升级", app._start_ota, "box", "amber")
        push.pack(side="left", padx=(0, 6))
        upgrade.pack(side="left")
        self.buttons.extend((push, upgrade))
        note = tk.Frame(self.frame, bg=BG)
        note.pack(fill="x", padx=16, pady=(8, 0))
        app.kit.caption(
            note,
            "本机镜像文件名可以自定。推送后板子上的路径固定是 /userdata/update.img。确认 ls 能看到文件后，再执行 update ota。",
            BG,
        )

        body = tk.Frame(self.frame, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=12)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        outer, card = app.kit.card(body)
        outer.grid(row=0, column=0, sticky="nsew")
        app.kit.heading(card, "推送和升级")
        self.detail = app._text_panel(card, 16)
        self.detail.pack(fill="both", expand=True, pady=(10, 0))

    def show(self, text: str) -> None:
        self.app._set_text(self.detail, text)
