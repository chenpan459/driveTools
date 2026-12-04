"""主窗口：标题、设备栏，以及视频通路。"""

from __future__ import annotations

import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from analyze.grab import ImageInfo, capture
from analyze.probe import build_model_script, build_status_script, judge, parse_markers
from analyze.profiles import app_dir
from analyze.report import detail_text, new_report_dir, write_report
from device.hosts import find_host, load_hosts, save_hosts
from device.ssh_session import SshSession, explain
from ui.kit import UiKit
from ui.theme import (
    AMBER,
    BG,
    BLUE,
    GREEN,
    LINE,
    LINK_BG,
    MUTED,
    PANEL,
    PANEL2,
    PREVIEW_BG,
    RED,
    SOFT,
    TEXT,
    TONES,
    VERSION,
)
from winutil.win_shell import open_external, open_folder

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


class DesktopApp:
    def __init__(self, root: tk.Tk, boards: list[dict]):
        self.root = root
        self.boards = boards
        self.by_id = {board["id"]: board for board in boards}
        self.session = SshSession()
        self.cancel = threading.Event()
        self.running = False
        self.hosts = load_hosts(app_dir() / "hosts.json")
        self.result = None
        self.images: dict[str, ImageInfo] = {}
        self.report_dir: Path | None = None
        self.photo = None
        self.preview_source = None
        self.ui_font = ("Microsoft YaHei UI", 10) if sys.platform == "win32" else ("TkDefaultFont", 10)
        self.mono = ("Consolas", 10) if sys.platform == "win32" else ("TkFixedFont", 10)
        self.kit = UiKit(root, self.ui_font)
        self._build()
        self._reload_host_combo()
        self._fill_tree()
        root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build(self) -> None:
        self.root.title(f"编码卡视频节点 {VERSION}")
        self.root.geometry("1440x820")
        self.root.minsize(1100, 640)
        self.root.configure(bg=BG)
        self.root.option_add("*Font", self.ui_font)
        self._style()
        self.kit.install_entry_clipboard()
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(2, weight=1)

        self.board_var = tk.StringVar(value=self.boards[0]["title"])
        self.host_var = tk.StringVar()
        self.port_var = tk.StringVar(value="22")
        self.user_var = tk.StringVar(value="root")
        self.password_var = tk.StringVar()
        self.key_var = tk.StringVar()
        self.saved_var = tk.StringVar()
        self.line_var = tk.StringVar(value="查询只读。抓图会打开视频节点并设置采集格式。")

        header = tk.Frame(self.root, bg=PANEL)
        header.grid(row=0, column=0, sticky="ew")
        tk.Frame(header, bg=LINE, height=1).pack(side="bottom", fill="x")
        tk.Frame(header, bg=BLUE, width=4).pack(side="left", fill="y")
        bar = tk.Frame(header, bg=PANEL, padx=16, pady=12)
        bar.pack(side="left", fill="x", expand=True)
        tk.Label(bar, text="编码卡视频节点", bg=PANEL, fg=TEXT, font=(self.ui_font[0], 15, "bold")).pack(side="left")
        tk.Label(bar, text=f"v{VERSION}", bg=PANEL, fg=MUTED).pack(side="left", padx=(8, 0))
        self.status_label = tk.Label(bar, textvariable=self.line_var, bg=PANEL, fg=MUTED, font=self.ui_font, anchor="w")
        self.status_label.pack(side="left", fill="x", expand=True, padx=16)

        device = tk.Frame(self.root, bg=PANEL)
        device.grid(row=1, column=0, sticky="ew")
        tk.Frame(device, bg=LINE, height=1).pack(side="bottom", fill="x")
        controls = tk.Frame(device, bg=PANEL, padx=16, pady=10)
        controls.pack(fill="x")
        row1 = tk.Frame(controls, bg=PANEL)
        row1.pack(fill="x")
        self.board_box = self.kit.choice(row1, "板卡", self.board_var, 28, [board["title"] for board in self.boards])
        self.board_box.bind("<<ComboboxSelected>>", lambda _event: self._on_board())
        self.kit.field(row1, "地址", self.host_var, 16)
        self.kit.field(row1, "端口", self.port_var, 6)
        self.kit.field(row1, "用户", self.user_var, 10)
        tk.Label(row1, text="密码", bg=PANEL, fg=MUTED).pack(side="left")
        secret = self.kit.entry(row1, self.password_var, 12)
        secret.configure(show="*")
        secret.pack(side="left", padx=(6, 14), ipady=4)

        row2 = tk.Frame(controls, bg=PANEL)
        row2.pack(fill="x", pady=(8, 0))
        tk.Label(row2, text="密钥", bg=PANEL, fg=MUTED).pack(side="left")
        self.kit.entry(row2, self.key_var, 42).pack(side="left", padx=(6, 6), ipady=4)
        self.kit.button(row2, "选择", self._browse_key, "file", "slate").pack(side="left", padx=(0, 14))
        self.saved_box = self.kit.choice(row2, "主机簿", self.saved_var, 32, [])
        self.saved_box.bind("<<ComboboxSelected>>", lambda _event: self._apply_saved())
        self.kit.button(row2, "保存", self._save_host, "pin", "slate").pack(side="left", padx=(0, 6))
        self.kit.button(row2, "删除", self._delete_host, "unlink", "red").pack(side="left")

        actions = tk.Frame(controls, bg=PANEL)
        actions.pack(fill="x", pady=(10, 0))
        self.buttons = []
        for text, command, icon, tone in (
            ("连接", self._connect, "link", "green"),
            ("查询", self._query, "read", "blue"),
            ("抓当前路", self._grab_current, "send", "amber"),
            ("抓全部空闲路", self._grab_all, "download", "teal"),
        ):
            button = self.kit.button(actions, text, command, icon, tone)
            button.pack(side="left", padx=(0, 6))
            self.buttons.append(button)
        self.stop_button = self.kit.button(actions, "停止", self._stop, "unlink", "red")
        self.stop_button.pack(side="left", padx=(0, 6))
        self.stop_button.configure(state="disabled")
        tk.Frame(actions, bg=LINE, width=1).pack(side="left", fill="y", padx=10, pady=2)
        self.kit.button(actions, "打开结果目录", self._open_report, "folder", "slate").pack(side="left", padx=(0, 6))
        self.kit.button(actions, "用系统看图打开", self._open_image, "external", "teal").pack(side="left")

        self.model_label = tk.Label(
            device, text="", bg=LINK_BG, fg=GREEN, anchor="w", padx=16, pady=6,
            font=(self.ui_font[0], self.ui_font[1], "bold"),
        )

        body = tk.Frame(self.root, bg=BG)
        body.grid(row=2, column=0, sticky="nsew", padx=16, pady=12)
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=3)
        body.rowconfigure(0, weight=1)

        left_outer, left = self.kit.card(body)
        left_outer.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        self.kit.heading(left, "视频通路")
        self.tree = ttk.Treeview(left, columns=("status",), show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="通路")
        self.tree.heading("status", text="状态")
        self.tree.column("#0", width=150, stretch=True)
        self.tree.column("status", width=90, anchor="center")
        for name, color in STATUS_COLOR.items():
            self.tree.tag_configure(name, foreground=color)
        self.tree.pack(fill="both", expand=True, pady=(10, 0))
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self._show_selected())

        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=3)
        right.rowconfigure(1, weight=2)
        detail_outer, detail = self.kit.card(right)
        detail_outer.grid(row=0, column=0, sticky="nsew", pady=(0, 12))
        self.kit.heading(detail, "节点状态")
        self.detail = self._text_panel(detail, 12)
        self.detail.pack(fill="both", expand=True, pady=(10, 0))

        image_outer, image = self.kit.card(right)
        image_outer.grid(row=1, column=0, sticky="nsew")
        self.kit.heading(image, "抓图")
        preview_row = tk.Frame(image, bg=PANEL)
        preview_row.pack(fill="both", expand=True, pady=(10, 0))
        self.preview = tk.Label(preview_row, text="无预览", bg=PREVIEW_BG, fg=MUTED, width=42, height=10, font=self.ui_font)
        self.preview.pack(side="left", fill="both", expand=True, padx=(0, 12))
        self.image_text = self._text_panel(preview_row, 8)
        self.image_text.pack(side="left", fill="both", expand=True)

    def _style(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=TEXT, bordercolor=LINE, font=self.ui_font)
        style.configure(
            "Treeview", background=PANEL, fieldbackground=PANEL, foreground=TEXT,
            rowheight=32, borderwidth=0, font=self.ui_font,
        )
        style.configure(
            "Treeview.Heading", background=PANEL2, foreground=MUTED, relief="flat",
            font=(self.ui_font[0], self.ui_font[1], "bold"),
        )
        style.map("Treeview", background=[("selected", "#e4eef8")], foreground=[("selected", TEXT)])
        style.configure(
            "TCombobox", fieldbackground=PANEL, background=PANEL, foreground=TEXT,
            arrowcolor=MUTED, padding=(6, 4), bordercolor=LINE,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", PANEL)],
            foreground=[("readonly", TEXT)],
            selectbackground=[("readonly", "#e4eef8")],
            selectforeground=[("readonly", TEXT)],
        )
        style.configure("Vertical.TScrollbar", background="#c5d0dc", troughcolor=BG, bordercolor=BG, arrowcolor=MUTED)
        style.configure("Horizontal.TScrollbar", background="#c5d0dc", troughcolor=BG, bordercolor=BG, arrowcolor=MUTED)

    def _text_panel(self, parent, height: int) -> tk.Text:
        widget = tk.Text(
            parent, height=height, bg=SOFT, fg=TEXT, insertbackground=TEXT, relief="flat", wrap="word",
            font=self.mono, padx=8, pady=8, insertwidth=0, cursor="xterm",
            highlightthickness=1, highlightbackground=LINE, highlightcolor=LINE,
        )
        self.kit.selectable(widget)
        return widget

    def _set_text(self, widget: tk.Text, value: str) -> None:
        widget.delete("1.0", "end")
        widget.insert("1.0", value)

    def _board(self) -> dict:
        chosen = self.board_var.get()
        for board in self.boards:
            if board["title"] == chosen or board["id"] == chosen:
                return board
        return self.boards[0]

    def _on_board(self) -> None:
        if self.running:
            return
        self.result = None
        self.images = {}
        self._fill_tree()
        self._set_text(self.detail, "")
        self._set_text(self.image_text, "")
        self._clear_preview()

    def _fill_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        states = {}
        if self.result and self.result.board_id == self._board()["id"]:
            states = {item.path_id: item.status for item in self.result.paths}
        for path in self._board()["paths"]:
            status = states.get(path["id"], "未查")
            self.tree.insert("", "end", iid=path["id"], text=path["title"], values=(status,), tags=(status,))
        children = self.tree.get_children()
        if children:
            self.tree.selection_set(children[0])
            self._show_selected()

    def _read_form(self, require_secret: bool = True) -> dict | None:
        host = self.host_var.get().strip()
        user = self.user_var.get().strip() or "root"
        try:
            port = int(self.port_var.get().strip() or "22")
        except ValueError:
            messagebox.showerror("编码卡视频节点", "端口应为数字")
            return None
        if not host:
            messagebox.showerror("编码卡视频节点", "请填写地址")
            return None
        if not 1 <= port <= 65535:
            messagebox.showerror("编码卡视频节点", "端口超出范围")
            return None
        key_path = self.key_var.get().strip()
        if require_secret and not key_path and not self.password_var.get():
            messagebox.showerror("编码卡视频节点", "请填写密码或选择密钥")
            return None
        if key_path and not Path(key_path).is_file():
            messagebox.showerror("编码卡视频节点", "密钥文件不存在")
            return None
        return {
            "board": self._board(),
            "host": host,
            "port": port,
            "user": user,
            "password": self.password_var.get(),
            "key_path": key_path,
        }

    def _browse_key(self) -> None:
        chosen = filedialog.askopenfilename(title="选择私钥")
        if chosen:
            self.key_var.set(chosen)

    def _reload_host_combo(self) -> None:
        labels = [f"{item['user']}@{item['host']}:{item['port']}  {item['board']}" for item in self.hosts]
        self.saved_box.configure(values=labels)

    def _apply_saved(self) -> None:
        index = self.saved_box.current()
        if index < 0 or index >= len(self.hosts):
            return
        item = self.hosts[index]
        self.host_var.set(item["host"])
        self.port_var.set(str(item["port"]))
        self.user_var.set(item["user"])
        self.key_var.set(item["key_path"])
        if item["board"] in self.by_id:
            self.board_var.set(self.by_id[item["board"]]["title"])
            self._on_board()

    def _save_host(self) -> None:
        form = self._read_form(require_secret=False)
        if form is None:
            return
        self._upsert(form, fingerprint=None)
        self.line_var.set("已保存到主机簿，密码不会写入")

    def _delete_host(self) -> None:
        index = self.saved_box.current()
        if index < 0 or index >= len(self.hosts):
            messagebox.showinfo("编码卡视频节点", "请先在主机簿里选择一条")
            return
        del self.hosts[index]
        save_hosts(app_dir() / "hosts.json", self.hosts)
        self.saved_var.set("")
        self._reload_host_combo()

    def _upsert(self, form: dict, fingerprint: str | None) -> None:
        item = find_host(self.hosts, form["host"], form["port"])
        if item is None:
            item = {
                "host": form["host"],
                "port": form["port"],
                "user": form["user"],
                "board": form["board"]["id"],
                "key_path": form["key_path"],
                "fingerprint": fingerprint or "",
            }
            self.hosts.append(item)
        else:
            item["user"] = form["user"]
            item["board"] = form["board"]["id"]
            item["key_path"] = form["key_path"]
            if fingerprint is not None:
                item["fingerprint"] = fingerprint
        save_hosts(app_dir() / "hosts.json", self.hosts)
        self._ui(self._reload_host_combo)

    def _connect(self) -> None:
        form = self._read_form()
        if form:
            self._run(lambda: self._connect_task(form))

    def _query(self) -> None:
        form = self._read_form()
        if form:
            self._run(lambda: self._query_task(form))

    def _grab_current(self) -> None:
        form = self._read_form()
        if not form:
            return
        chosen = self.tree.selection()
        if not chosen:
            messagebox.showinfo("编码卡视频节点", "请先选择一条通路")
            return
        if self.result is None or self.result.board_id != form["board"]["id"]:
            messagebox.showinfo("编码卡视频节点", "请先查询，再抓图")
            return
        self._run(lambda: self._grab_task(form, [chosen[0]]))

    def _grab_all(self) -> None:
        form = self._read_form()
        if not form:
            return
        if self.result is None or self.result.board_id != form["board"]["id"]:
            messagebox.showinfo("编码卡视频节点", "请先查询，再抓图")
            return
        ids = [path["id"] for path in form["board"]["paths"]]
        self._run(lambda: self._grab_task(form, ids))

    def _stop(self) -> None:
        self.cancel.set()
        self.session.close()
        self.line_var.set("正在停止…")

    def _open_report(self) -> None:
        if self.report_dir and self.report_dir.exists():
            open_folder(str(self.report_dir))
            return
        messagebox.showinfo("编码卡视频节点", "还没有查询结果")

    def _open_image(self) -> None:
        chosen = self.tree.selection()
        info = self.images.get(chosen[0]) if chosen else None
        if info and info.png_path and Path(info.png_path).is_file():
            open_external(info.png_path)
            return
        messagebox.showinfo("编码卡视频节点", "这一路还没有可打开的图片")

    def _run(self, task) -> None:
        if self.running:
            return
        self.running = True
        self.cancel.clear()
        self._set_busy(True)

        def wrap() -> None:
            try:
                task()
            except Exception as exc:
                if self.cancel.is_set():
                    self._set_line("已停止")
                else:
                    text = explain(exc)
                    self._set_line(text)
                    self._ui(lambda message=text: messagebox.showerror("编码卡视频节点", message))
            finally:
                self.running = False
                self._ui(lambda: self._set_busy(False))

        threading.Thread(target=wrap, daemon=True).start()

    def _set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        for button in self.buttons:
            button.configure(state=state)
        self.stop_button.configure(state="normal" if busy else "disabled")
        box_state = "disabled" if busy else "readonly"
        self.board_box.configure(state=box_state)
        self.saved_box.configure(state=box_state)

    def _ui(self, callback) -> None:
        try:
            self.root.after(0, callback)
        except tk.TclError:
            pass

    def _set_line(self, text: str) -> None:
        self._ui(lambda: self.line_var.set(text))

    def _ask_fingerprint(self, fingerprint: str) -> bool:
        done = threading.Event()
        answer = {"ok": False}

        def ask() -> None:
            answer["ok"] = messagebox.askyesno(
                "确认主机指纹",
                f"第一次连接这台机器。\n\n指纹：{fingerprint}\n\n确认后写入主机簿。密码不会保存。",
            )
            done.set()

        self._ui(ask)
        done.wait()
        return answer["ok"]

    def _known_fingerprint(self, form: dict) -> str:
        item = find_host(self.hosts, form["host"], form["port"])
        return item["fingerprint"] if item else ""

    def _ensure(self, form: dict) -> None:
        if self.session.active() and self.session.host == form["host"] and self.session.port == form["port"]:
            return
        self._set_line(f"正在连接 {form['host']} …")
        fingerprint = self.session.connect(
            form["host"], form["port"], form["user"], form["password"], form["key_path"],
            self._known_fingerprint(form), self._ask_fingerprint,
        )
        self._upsert(form, fingerprint)
        self._read_model(form)

    def _read_model(self, form: dict) -> None:
        text, _timed_out, cancelled = self.session.run_script(build_model_script(), 8, self.cancel)
        if cancelled or self.cancel.is_set():
            return
        section = parse_markers(text).get(("common", "model"))
        model = section.text.strip() if section else ""
        self._ui(lambda: self._set_model(model, form["board"]))

    def _set_model(self, model: str, board: dict) -> None:
        if not model:
            self._show_link("型号：未读到", TONES["amber"][0], AMBER)
            return
        hints = [str(item).lower() for item in board.get("model_hints") or []]
        if any(hint in model.lower() for hint in hints):
            self._show_link(f"已连接，型号：{model}", LINK_BG, GREEN)
            return
        self._show_link(f"型号：{model}（与所选板卡不一致，仍按所选配置查询）", TONES["amber"][0], AMBER)

    def _show_link(self, text: str, bg: str, fg: str) -> None:
        self.model_label.configure(text=text, bg=bg, fg=fg)
        if not self.model_label.winfo_ismapped():
            self.model_label.pack(fill="x")

    def _connect_task(self, form: dict) -> None:
        self._ensure(form)
        if not self.cancel.is_set():
            self._set_line(f"已连接 {form['user']}@{form['host']}")

    def _query_task(self, form: dict) -> None:
        self._ensure(form)
        if self.cancel.is_set():
            self._set_line("已停止")
            return
        self._set_line("正在查询…")
        text, timed_out, cancelled = self.session.run_script(build_status_script(form["board"]), 25, self.cancel)
        result = judge(form["board"], text, timed_out=timed_out, cancelled=cancelled)
        self.result = result
        self.images = {}
        self.report_dir = new_report_dir(form["host"])
        write_report(self.report_dir, form["board"], form["host"], result, self.images)

        def show() -> None:
            self._show_result(result, form["board"])
            if cancelled:
                self.line_var.set("已停止，未返回的通路标为未完成")
            elif timed_out:
                self.line_var.set("查询超时，未返回的通路标为未完成")
            else:
                self.line_var.set(f"查询完成，报告在 {self.report_dir}")
            self._clear_preview()
            self._set_text(self.image_text, "")

        self._ui(show)

    def _grab_task(self, form: dict, ids: list[str]) -> None:
        if self.result is None or self.result.board_id != form["board"]["id"]:
            self._set_line("请先查询当前板卡")
            return
        self._ensure(form)
        if self.report_dir is None:
            self.report_dir = new_report_dir(form["host"])
        states = {item.path_id: item for item in self.result.paths}
        paths = {item["id"]: item for item in form["board"]["paths"]}
        for pid in ids:
            if self.cancel.is_set():
                self._set_line("已停止")
                break
            path = paths[pid]
            self._set_line(f"正在抓 {path['title']} …")
            info = capture(self.session, path, states.get(pid), self.report_dir, self.cancel)
            self.images[pid] = info
            self._cleanup_remote(form, pid)
            write_report(self.report_dir, form["board"], form["host"], self.result, self.images)
            self._ui(lambda current=pid: self._focus_path(current))
        if not self.cancel.is_set():
            self._set_line(f"抓图结束，图片在 {self.report_dir}")

    def _cleanup_remote(self, form: dict, pid: str) -> None:
        from analyze.grab import remote_names

        raw, png = remote_names(pid)
        try:
            if not self.session.active() and not self.cancel.is_set():
                self._ensure(form)
            if self.session.active():
                self.session.remove_files([raw, png])
        except Exception:
            pass

    def _show_result(self, result, board: dict) -> None:
        self._set_model(result.model, board)
        for state in result.paths:
            if self.tree.exists(state.path_id):
                self.tree.item(state.path_id, values=(state.status,), tags=(state.status,))
        if not self.tree.selection():
            children = self.tree.get_children()
            if children:
                self.tree.selection_set(children[0])
        self._show_selected()

    def _focus_path(self, pid: str) -> None:
        if self.tree.exists(pid):
            self.tree.selection_set(pid)
        self._show_path(pid)

    def _show_selected(self) -> None:
        chosen = self.tree.selection()
        if not chosen:
            return
        self._show_path(chosen[0])

    def _show_path(self, pid: str) -> None:
        state = None
        if self.result:
            state = next((item for item in self.result.paths if item.path_id == pid), None)
        if state:
            self._set_text(self.detail, detail_text(state))
        else:
            path = next(item for item in self._board()["paths"] if item["id"] == pid)
            self._set_text(self.detail, f"{path['title']}\n{path['summary']}\n{path.get('note') or ''}")
        info = self.images.get(pid)
        self._set_text(self.image_text, info.render() if info else "")
        self._show_preview(info.png_path if info else "")

    def _show_preview(self, png: str) -> None:
        if png and Path(png).is_file():
            image = Image.open(png)
            image.thumbnail((960, 540))
            self.preview_source = image
            self.photo = ImageTk.PhotoImage(image)
            self.preview.configure(image=self.photo, text="", bg=PREVIEW_BG)
            return
        self._clear_preview()

    def _clear_preview(self) -> None:
        self.photo = None
        self.preview_source = None
        self.preview.configure(image="", text="无预览", bg=PREVIEW_BG, fg=MUTED)

    def _on_close(self) -> None:
        self.cancel.set()
        self.session.close()
        self.root.destroy()
