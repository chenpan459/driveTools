"""升级包页：选择本机镜像，可添加多台后逐台推送并执行 update ota。"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from ui.theme import BG, MUTED, PANEL


class OtaPage:
    def __init__(self, app, notebook: ttk.Notebook) -> None:
        self.app = app
        self.frame = tk.Frame(notebook, bg=BG)
        image = app.kit.icon("box")
        options = {"image": image, "compound": "left"} if image is not None else {}
        notebook.add(self.frame, text="升级包", **options)
        self.buttons: list[tk.Button] = []
        self.image_var = tk.StringVar()
        self.host_var = tk.StringVar(value=app.host_var.get() or "172.21.61.168")
        self.port_var = tk.StringVar(value=app.port_var.get() or "22")
        self.user_var = tk.StringVar(value=app.user_var.get() or "root")
        self.targets_data: list[dict] = []
        self._build()

    def _build(self) -> None:
        app = self.app
        bar = tk.Frame(self.frame, bg=BG)
        bar.pack(fill="x", padx=16, pady=(12, 0))
        tk.Label(bar, text="镜像", bg=BG, fg=MUTED).pack(side="left")
        app.kit.entry(bar, self.image_var, 42).pack(side="left", padx=(6, 6), ipady=4)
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
            "添加多台后按列表逐台执行。列表为空时只处理上方地址这一台。密码和密钥用上方输入，不写入列表。镜像传到 /userdata/update.img 后再执行 update ota。",
            BG,
        )

        body = tk.Frame(self.frame, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=12)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        left_outer, left = app.kit.card(body)
        left_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        app.kit.heading(left, "设备")
        row = tk.Frame(left, bg=PANEL)
        row.pack(fill="x", pady=(10, 0))
        app.kit.field(row, "地址", self.host_var, 18)
        row2 = tk.Frame(left, bg=PANEL)
        row2.pack(fill="x", pady=(8, 0))
        app.kit.field(row2, "端口", self.port_var, 6)
        app.kit.field(row2, "用户", self.user_var, 10)
        actions = tk.Frame(left, bg=PANEL)
        actions.pack(fill="x", pady=(8, 0))
        add = app.kit.button(actions, "添加", self.add_current, "pin", "slate")
        remove = app.kit.button(actions, "删除", self.remove_selected, "unlink", "red")
        add.pack(side="left", padx=(0, 6))
        remove.pack(side="left")
        self.buttons.extend((add, remove))
        self.tree = ttk.Treeview(left, columns=("port", "user"), show="tree headings", selectmode="extended")
        self.tree.heading("#0", text="地址")
        self.tree.heading("port", text="端口")
        self.tree.heading("user", text="用户")
        self.tree.column("#0", width=140, stretch=True)
        self.tree.column("port", width=60, anchor="center", stretch=False)
        self.tree.column("user", width=80, anchor="center", stretch=False)
        self.tree.pack(fill="both", expand=True, pady=(10, 0))

        right_outer, right = app.kit.card(body)
        right_outer.grid(row=0, column=1, sticky="nsew")
        app.kit.heading(right, "推送和升级")
        self.detail = app._text_panel(right, 16)
        self.detail.pack(fill="both", expand=True, pady=(10, 0))

    def add_current(self) -> None:
        host = self.host_var.get().strip()
        user = self.user_var.get().strip() or "root"
        try:
            port = int(self.port_var.get().strip() or "22")
        except ValueError:
            messagebox.showerror("编码卡视频节点", "端口应为数字")
            return
        if not host:
            messagebox.showerror("编码卡视频节点", "请填写地址")
            return
        if not 1 <= port <= 65535:
            messagebox.showerror("编码卡视频节点", "端口超出范围")
            return
        key_path = self.app.key_var.get().strip()
        iid = f"{host}:{port}"
        item = {"host": host, "port": port, "user": user, "key_path": key_path}
        for index, old in enumerate(self.targets_data):
            if old["host"] == host and old["port"] == port:
                self.targets_data[index] = item
                self.tree.item(iid, text=host, values=(port, user))
                return
        self.targets_data.append(item)
        self.tree.insert("", "end", iid=iid, text=host, values=(port, user))

    def remove_selected(self) -> None:
        chosen = list(self.tree.selection())
        if not chosen:
            messagebox.showinfo("编码卡视频节点", "请先选择要删除的设备")
            return
        for iid in chosen:
            host, _, port_text = iid.partition(":")
            try:
                port = int(port_text)
            except ValueError:
                port = 0
            self.targets_data = [item for item in self.targets_data if not (item["host"] == host and item["port"] == port)]
            self.tree.delete(iid)

    def targets(self) -> list[dict]:
        return [dict(item) for item in self.targets_data]

    def show(self, text: str) -> None:
        self.app._set_text(self.detail, text)
