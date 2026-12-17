"""主窗口：标题、设备栏，以及视频通路。"""

from __future__ import annotations

import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from analyze.cardlog import analyze_cardlog, build_cardlog_script, raw_cardlog
from analyze.grab import ImageInfo, capture, capture_clip
from analyze.klog import analyze_dmesg, board_keys, build_klog_script
from analyze.probe import build_model_script, build_status_script, judge, parse_markers
from analyze.profiles import app_dir
from analyze.report import detail_text, new_report_dir, write_report
from device.hosts import find_host, load_hosts, save_hosts
from device.ota import (
    BACKOFF,
    Md5Mismatch,
    PushStalled,
    check_space,
    human,
    push_update,
    remote_size,
    resume_point,
    run_ota,
    verify_update,
)
from device.ssh_session import SshError, SshSession, explain
from ui.kit import UiKit
from ui.cardlog_page import CardLogPage
from ui.klog_page import KlogPage
from ui.media_page import MediaPage
from ui.ota_page import OtaPage
from ui.ssh_page import SshPage
from ui.status_page import StatusPage
from ui.theme import (
    ACCENT,
    AMBER,
    BG,
    GREEN,
    INK,
    INK_MUTED,
    INK_TEXT,
    LINE,
    LINK_BG,
    MUTED,
    PANEL,
    PANEL2,
    PREVIEW_BG,
    SELECT,
    SOFT,
    TEXT,
    TONES,
    VERSION,
    asset_path,
)
from winutil.win_shell import open_external, open_folder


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
        self._set_app_icon()
        self.root.geometry("1440x820")
        self.root.minsize(1100, 640)
        self.root.configure(bg=BG)
        self.root.option_add("*Font", self.ui_font)
        self._style()
        self.kit.install_entry_clipboard()
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(2, weight=1)

        self.board_var = tk.StringVar(value=self.boards[0]["title"])
        self.host_var = tk.StringVar(value="172.21.61.168")
        self.port_var = tk.StringVar(value="22")
        self.user_var = tk.StringVar(value="root")
        self.password_var = tk.StringVar(value="bymt2023")
        self.key_var = tk.StringVar()
        self.saved_var = tk.StringVar()
        self.line_var = tk.StringVar(value="查询只读。抓图会打开视频节点并设置采集格式。")

        header = tk.Frame(self.root, bg=INK)
        header.grid(row=0, column=0, sticky="ew")
        tk.Frame(header, bg=ACCENT, height=3).pack(side="bottom", fill="x")
        bar = tk.Frame(header, bg=INK, padx=16, pady=12)
        bar.pack(side="left", fill="x", expand=True)
        tk.Label(bar, text="编码卡视频节点", bg=INK, fg=INK_TEXT, font=(self.ui_font[0], 15, "bold")).pack(side="left")
        tk.Label(bar, text=f"v{VERSION}", bg=INK, fg=INK_MUTED).pack(side="left", padx=(8, 0))
        self.status_label = tk.Label(bar, textvariable=self.line_var, bg=INK, fg=INK_MUTED, font=self.ui_font, anchor="w")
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
        self.kit.field(row1, "密码", self.password_var, 12)
        self.connect_button = self.kit.button(row1, "连接", self._connect, "link", "green")
        self.connect_button.pack(side="left", padx=(0, 6))
        self.stop_button = self.kit.button(row1, "停止", self._stop, "unlink", "red")
        self.stop_button.pack(side="left")
        self.stop_button.configure(state="disabled")

        row2 = tk.Frame(controls, bg=PANEL)
        row2.pack(fill="x", pady=(8, 0))
        tk.Label(row2, text="密钥", bg=PANEL, fg=MUTED).pack(side="left")
        self.kit.entry(row2, self.key_var, 42).pack(side="left", padx=(6, 6), ipady=4)
        self.kit.button(row2, "选择", self._browse_key, "file", "slate").pack(side="left", padx=(0, 14))
        self.saved_box = self.kit.choice(row2, "主机簿", self.saved_var, 32, [])
        self.saved_box.bind("<<ComboboxSelected>>", lambda _event: self._apply_saved())
        self.kit.button(row2, "保存", self._save_host, "pin", "slate").pack(side="left", padx=(0, 6))
        self.kit.button(row2, "删除", self._delete_host, "unlink", "red").pack(side="left")

        self.model_label = tk.Label(
            device, text="", bg=LINK_BG, fg=GREEN, anchor="w", padx=16, pady=6,
            font=(self.ui_font[0], self.ui_font[1], "bold"),
        )

        notebook = ttk.Notebook(self.root)
        notebook.grid(row=2, column=0, sticky="nsew")
        self.status = StatusPage(self, notebook)
        self.media = MediaPage(self, notebook)
        self.klog = KlogPage(self, notebook)
        self.cardlog = CardLogPage(self, notebook)
        self.ssh_page = SshPage(self, notebook)
        self.ota = OtaPage(self, notebook)
        self.tree = self.status.tree
        self.detail = self.status.detail
        self.preview = self.status.preview
        self.image_text = self.status.image_text
        self.buttons = [
            self.connect_button,
            *self.status.buttons,
            *self.media.buttons,
            *self.klog.buttons,
            *self.cardlog.buttons,
            *self.ota.buttons,
        ]

    def _set_app_icon(self) -> None:
        ico = asset_path("app.ico")
        png = asset_path("app.png")
        try:
            if sys.platform == "win32" and ico.is_file():
                self.root.iconbitmap(default=str(ico))
            elif png.is_file():
                self._app_icon = tk.PhotoImage(file=str(png))
                self.root.iconphoto(True, self._app_icon)
        except tk.TclError:
            pass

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
        style.map("Treeview", background=[("selected", SELECT)], foreground=[("selected", TEXT)])
        style.configure(
            "TCombobox", fieldbackground=PANEL, background=PANEL, foreground=TEXT,
            arrowcolor=MUTED, padding=(6, 4), bordercolor=LINE,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", PANEL)],
            foreground=[("readonly", TEXT)],
            selectbackground=[("readonly", SELECT)],
            selectforeground=[("readonly", TEXT)],
        )
        style.configure("Vertical.TScrollbar", background=LINE, troughcolor=BG, bordercolor=BG, arrowcolor=MUTED)
        style.configure("Horizontal.TScrollbar", background=LINE, troughcolor=BG, bordercolor=BG, arrowcolor=MUTED)
        style.configure(
            "Horizontal.TProgressbar", background=ACCENT, troughcolor=PANEL2, bordercolor=LINE,
            lightcolor=ACCENT, darkcolor=ACCENT, thickness=12,
        )
        style.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(16, 10, 16, 0))
        style.configure(
            "TNotebook.Tab", background=PANEL2, foreground=MUTED, padding=(14, 6, 14, 6),
            font=self.ui_font, borderwidth=1, relief="flat",
        )
        same = (14, 6, 14, 6)
        style.map(
            "TNotebook.Tab",
            background=[("selected", PANEL), ("!selected", PANEL2)],
            foreground=[("selected", ACCENT), ("!selected", MUTED)],
            padding=[("selected", same), ("!selected", same)],
            expand=[("selected", (0, 0, 0, 0)), ("!selected", (0, 0, 0, 0))],
            lightcolor=[("selected", PANEL), ("!selected", PANEL2)],
            darkcolor=[("selected", PANEL), ("!selected", PANEL2)],
            bordercolor=[("selected", ACCENT), ("!selected", LINE)],
        )
        style.layout(
            "TNotebook.Tab",
            [
                ("Notebook.tab", {
                    "sticky": "nswe",
                    "children": [
                        ("Notebook.padding", {
                            "side": "top",
                            "sticky": "nswe",
                            "children": [
                                ("Notebook.label", {"side": "left", "sticky": ""}),
                            ],
                        })
                    ],
                })
            ],
        )

    def _text_panel(self, parent, height: int) -> tk.Text:
        widget = tk.Text(
            parent, height=height, bg=SOFT, fg=TEXT, insertbackground=TEXT, relief="flat", wrap="word",
            font=self.mono, padx=8, pady=8, insertwidth=0, cursor="xterm",
            highlightthickness=1, highlightbackground=LINE, highlightcolor=LINE,
        )
        self.kit.selectable(widget)
        return widget

    def _log_panel(self, parent) -> tk.Text:
        holder = tk.Frame(parent, bg=SOFT)
        holder.pack(fill="both", expand=True, pady=(10, 0))
        widget = self._text_panel(holder, 18)
        bar = ttk.Scrollbar(holder, orient="vertical", command=widget.yview)
        widget.configure(yscrollcommand=bar.set)
        widget.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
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
        self.media.refresh_paths()
        self.media.clear()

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
        for box in (self.board_box, self.saved_box, self.media.path_box, self.media.size_box):
            box.configure(state=box_state)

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

    def _ensure(self, form: dict, read_model: bool = True) -> None:
        if self.session.active() and self.session.host == form["host"] and self.session.port == form["port"]:
            return
        self._set_line(f"正在连接 {form['host']} …")
        fingerprint = self.session.connect(
            form["host"], form["port"], form["user"], form["password"], form["key_path"],
            self._known_fingerprint(form), self._ask_fingerprint,
        )
        self._upsert(form, fingerprint)
        if read_model:
            self._read_model(form)

    def _read_model(self, form: dict) -> None:
        text, _timed_out, cancelled = self.session.run_script(build_model_script(), 8, self.cancel)
        if cancelled or self.cancel.is_set():
            return
        sections = parse_markers(text)
        model_section = sections.get(("common", "model"))
        version_section = sections.get(("common", "version"))
        model = model_section.text.strip() if model_section else ""
        version = version_section.text.strip().splitlines()[0].strip() if version_section and version_section.text.strip() else ""
        self._ui(lambda: self._set_model(model, form["board"], version))

    def _set_model(self, model: str, board: dict, version: str = "") -> None:
        version_text = f"版本：{version}" if version else "版本：未读到"
        if not model:
            self._show_link(f"型号：未读到，{version_text}", TONES["amber"][0], AMBER)
            return
        hints = [str(item).lower() for item in board.get("model_hints") or []]
        if any(hint in model.lower() for hint in hints):
            self._show_link(f"已连接，型号：{model}，{version_text}", LINK_BG, GREEN)
            return
        self._show_link(f"型号：{model}，{version_text}（与所选板卡不一致，仍按所选配置查询）", TONES["amber"][0], AMBER)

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
        self._set_model(result.model, board, result.version)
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
        self._show_preview_on(self.preview, png)

    def _show_preview_on(self, label: tk.Label, png: str) -> None:
        if png and Path(png).is_file():
            image = Image.open(png)
            image.thumbnail((960, 540))
            label._photo = ImageTk.PhotoImage(image)
            label.configure(image=label._photo, text="", bg=PREVIEW_BG)
            return
        label._photo = None
        label.configure(image="", text="无预览", bg=PREVIEW_BG, fg=MUTED)

    def _clear_preview(self) -> None:
        self.photo = None
        self.preview_source = None
        self._show_preview_on(self.preview, "")

    def _media_still(self) -> None:
        form = self._read_form()
        path, size = self.media.chosen()
        if not form or path is None:
            return
        if self.result is None or self.result.board_id != form["board"]["id"]:
            messagebox.showinfo("编码卡视频节点", "请先在节点状态页查询")
            return
        self.media.stop_play()
        self._run(lambda: self._media_still_task(form, path, size))

    def _media_clip(self) -> None:
        form = self._read_form()
        path, size = self.media.chosen()
        if not form or path is None:
            return
        if self.result is None or self.result.board_id != form["board"]["id"]:
            messagebox.showinfo("编码卡视频节点", "请先在节点状态页查询")
            return
        self.media.stop_play()
        self._run(lambda: self._media_clip_task(form, path, size))

    def _media_state(self, form: dict, path: dict):
        if self.result is None:
            return None
        return next((item for item in self.result.paths if item.path_id == path["id"]), None)

    def _media_still_task(self, form: dict, path: dict, size: tuple[int, int]) -> None:
        self._ensure(form)
        if self.cancel.is_set():
            self._set_line("已停止")
            return
        if self.report_dir is None:
            self.report_dir = new_report_dir(form["host"])
        width, height = size
        self._set_line(f"正在按 {width}x{height} 抓 {path['title']} …")
        info = capture(
            self.session, path, self._media_state(form, path), self.report_dir, self.cancel,
            size=size, stem=f"{path['id']}_{width}x{height}",
        )
        self._cleanup_remote(form, path["id"])
        (self.report_dir / f"{path['id']}_{width}x{height}_image.txt").write_text(info.render(), encoding="utf-8")

        def show() -> None:
            self.media.show(info.render(), info.png_path, [], "")
            self.line_var.set(f"抓图结束，图片在 {self.report_dir}")

        self._ui(show)

    def _media_clip_task(self, form: dict, path: dict, size: tuple[int, int]) -> None:
        self._ensure(form)
        if self.cancel.is_set():
            self._set_line("已停止")
            return
        if self.report_dir is None:
            self.report_dir = new_report_dir(form["host"])
        width, height = size
        self._set_line(f"正在按 {width}x{height} 抓 {path['title']} 的视频…")
        info, frames = capture_clip(
            self.session, path, self._media_state(form, path), self.report_dir, self.cancel, width, height,
        )
        self._cleanup_remote(form, path["id"])
        (self.report_dir / f"{path['id']}_{width}x{height}_image.txt").write_text(info.render(), encoding="utf-8")

        def show() -> None:
            self.media.show(info.render(), "" if frames else info.png_path, frames, info.video_path)
            if info.video_path:
                self.line_var.set(f"视频已生成，点击播放。文件在 {info.video_path}")
            else:
                self.line_var.set(info.judgement or "没有生成视频")

        self._ui(show)

    def _pick_ota(self) -> None:
        chosen = filedialog.askopenfilename(
            title="选择升级镜像",
            filetypes=[("镜像", "*.img"), ("全部文件", "*.*")],
        )
        if chosen:
            self.ota.image_var.set(chosen)

    def _ota_forms(self) -> list[dict] | None:
        targets = self.ota.targets()
        current = self._read_form(require_secret=not targets)
        if not current:
            return None
        if not targets:
            return [current]
        forms = []
        missing = []
        for item in targets:
            password = item["password"] or current["password"]
            key_path = item["key_path"] or current["key_path"]
            if not password and not key_path:
                missing.append(item["host"])
            forms.append({
                "board": current["board"],
                "host": item["host"],
                "port": item["port"],
                "user": item["user"],
                "password": password,
                "key_path": key_path,
            })
        if missing:
            messagebox.showerror("编码卡视频节点", "下面设备没有密码，也没有密钥：\n" + "\n".join(missing))
            return None
        return forms

    def _push_ota(self) -> None:
        forms = self._ota_forms()
        local = self.ota.image_var.get().strip()
        if not forms:
            return
        if not local or not Path(local).is_file():
            messagebox.showinfo("编码卡视频节点", "请选择升级镜像")
            return
        weak = self.ota.weak_settings()
        if weak is None:
            return
        preview = "\n".join(f"{item['user']}@{item['host']}:{item['port']}" for item in forms[:12])
        if len(forms) > 12:
            preview += f"\n……共 {len(forms)} 台"
        if not messagebox.askyesno(
            "推送并升级",
            f"镜像推送并校验通过后，会自动对下面 {len(forms)} 台设备执行 update ota。\n{preview}\n\n设备会开始升级，连接可能会断开。继续？",
        ):
            return
        self._run(lambda: self._push_ota_task(forms, Path(local), *weak))

    def _push_ota_task(self, forms: list[dict], local: Path, stall: int, retries: int) -> None:
        lines = [
            f"本机文件：{local}（{human(local.stat().st_size)}）",
            "板上路径：/userdata/update.img",
            f"共 {len(forms)} 台；推送并校验通过后自动执行 update ota。一次传 32KB，连续 {stall} 秒无回应才重连，最多 {retries} 次",
            "",
        ]
        done = self._each_ota(
            forms, lines, lambda form, index: self._push_one(form, index, len(forms), local, stall, retries),
        )
        text = "\n".join(lines).rstrip() + "\n"

        def show() -> None:
            self.ota.show(text)
            self.line_var.set(f"推送并升级结束，成功 {done}/{len(forms)}")

        self._ui(show)

    def _push_one(self, form: dict, index: int, total: int, local: Path, stall: int, retries: int) -> str:
        host = form["host"]
        notes: list[str] = []
        started = time.monotonic()

        def note(text: str) -> None:
            notes.append(f"{time.strftime('%H:%M:%S')} {text}")

        def progress(text: str, percent: int) -> None:
            self._set_line(f"{index}/{total} {host} 推送 {text}")
            self._ui(lambda: self.ota.set_current(f"{host} {text}", percent))

        self._ui(lambda: self.ota.set_current(f"{host} 检查板上空间和断点", None))
        offset, resumed = resume_point(self.session, local, self.cancel, stall)
        if resumed:
            note(resumed)
        note(check_space(self.session, local, offset, self.cancel))
        for full_try in range(2):
            self._transfer(form, local, stall, retries, offset, progress, note)
            self._set_line(f"{index}/{total} {host} 推送完成，正在校验 md5 …")
            self._ui(lambda: self.ota.set_current(f"{host} 正在校验 md5", None))
            try:
                checked = verify_update(self.session, local, self.cancel)
                break
            except Md5Mismatch as exc:
                if full_try:
                    raise
                note(f"{str(exc).splitlines()[0]}，从头重新推送一次")
                offset = 0
        cost = int(time.monotonic() - started)
        note(f"推送完成，用时 {cost // 60} 分 {cost % 60} 秒，开始升级")
        self._set_line(f"正在升级 {index}/{total} {host} …")
        self._ui(lambda: self.ota.set_current(f"{host} 正在执行 update ota，等待板上返回", None))
        upgraded = run_ota(self.session, self.cancel).strip()
        note("升级命令已下发")
        return f"[{host}] 推送并升级完成\n" + "\n".join(notes) + "\n" + checked + "\n" + upgraded

    def _transfer(self, form: dict, local: Path, stall: int, retries: int, offset: int, progress, note) -> None:
        """推送一台。网络卡住或断开时退避、重连，再从板上已有的字节续传。"""
        host = form["host"]
        failures = 0
        while True:
            try:
                push_update(self.session, local, progress, self.cancel, offset, stall)
                return
            except PushStalled as exc:
                reason = str(exc)
                done = exc.done
            if self.cancel.is_set():
                raise SshError("已停止")
            failures += 1
            note(reason)
            if failures > retries:
                raise SshError(f"{reason}。已重连续传 {retries} 次仍未完成，网络恢复后再推送会从断点继续")
            while True:
                wait = BACKOFF[min(failures - 1, len(BACKOFF) - 1)]
                for left in range(wait, 0, -1):
                    if self.cancel.is_set():
                        raise SshError("已停止")
                    self._ui(lambda s=left, n=failures: self.ota.set_current(
                        f"{host} {reason}；{s} 秒后第 {n}/{retries} 次重连", None,
                    ))
                    time.sleep(1)
                self.session.close()
                try:
                    self._ensure(form, read_model=False)
                    offset = min(remote_size(self.session, stall), done)
                    break
                except Exception as exc:
                    if self.cancel.is_set():
                        raise SshError("已停止") from exc
                    failures += 1
                    note(f"第 {failures - 1} 次重连失败：{explain(exc)}")
                    if failures > retries:
                        raise SshError(f"重连失败：{explain(exc)}。已重试 {retries} 次") from exc
            note(f"第 {failures} 次重连成功，从 {human(offset)} 续传")

    def _start_ota(self) -> None:
        forms = self._ota_forms()
        if not forms:
            return
        preview = "\n".join(f"{item['user']}@{item['host']}:{item['port']}" for item in forms[:12])
        if len(forms) > 12:
            preview += f"\n……共 {len(forms)} 台"
        if not messagebox.askyesno(
            "升级",
            f"将对下面 {len(forms)} 台设备执行 update ota。\n{preview}\n\n设备会开始升级，连接可能会断开。继续？",
        ):
            return
        self._run(lambda: self._ota_task(forms))

    def _ota_task(self, forms: list[dict]) -> None:
        lines = [f"共 {len(forms)} 台，逐台执行 update ota", ""]
        done = self._each_ota(forms, lines, lambda form, index: self._ota_one(form, index, len(forms)))
        text = "\n".join(lines).rstrip() + "\n"

        def show() -> None:
            self.ota.show(text)
            self.line_var.set(f"升级结束，成功 {done}/{len(forms)}")

        self._ui(show)

    def _ota_one(self, form: dict, index: int, total: int) -> str:
        self._set_line(f"正在升级 {index}/{total} {form['host']} …")
        self._ui(lambda: self.ota.set_current(f"{form['host']} 正在执行 update ota，等待板上返回", None))
        return f"[{form['host']}] 升级已下发\n{run_ota(self.session, self.cancel).strip()}"

    def _each_ota(self, forms: list[dict], lines: list[str], action) -> int:
        total = len(forms)
        done = 0
        finished = 0
        stopped = False
        start = "\n".join(lines)
        self._ui(lambda: (self.ota.show(start), self.ota.set_total(f"0/{total}", 0, total)))
        for index, form in enumerate(forms, 1):
            if self.cancel.is_set():
                stopped = True
                break
            host = form["host"]
            self._ui(lambda h=host, i=index: (
                self.ota.set_total(f"第 {i}/{total} 台 {h}", i - 1, total),
                self.ota.set_current(f"{h} 正在连接", None),
            ))
            self.session.close()
            ok = False
            try:
                self._ensure(form, read_model=False)
                if self.cancel.is_set():
                    stopped = True
                    break
                lines.append(action(form, index))
                done += 1
                ok = True
            except Exception as exc:
                if self.cancel.is_set():
                    stopped = True
                    break
                lines.append(f"[{host}] 失败：{explain(exc)}")
            finished += 1
            lines.append("")
            snapshot = "\n".join(lines)
            result = f"{host} 完成" if ok else f"{host} 失败"
            self._ui(lambda text=snapshot, r=result, good=ok: (
                self.ota.show(text),
                self.ota.set_current(r, 100 if good else 0),
            ))
        self.session.close()
        if stopped:
            lines.append("已停止")
        summary = f"{'已停止' if stopped else '结束'}，成功 {done}/{total}"
        self._ui(lambda: (
            self.ota.set_total(summary, finished, total),
            self.ota.set_current("已停止" if stopped else "结束", 0 if stopped else 100),
        ))
        return done

    def _grab_klog(self) -> None:
        form = self._read_form()
        if form:
            self._run(lambda: self._klog_task(form))

    def _klog_task(self, form: dict) -> None:
        self._ensure(form)
        if self.cancel.is_set():
            self._set_line("已停止")
            return
        self._set_line("正在读取内核日志…")
        text, timed_out, cancelled = self.session.run_script(build_klog_script(), 20, self.cancel)
        section = parse_markers(text).get(("klog", "dmesg"))
        body = section.text if section else ""
        report = analyze_dmesg(body, board_keys(form["board"]))
        if cancelled:
            report = "已停止，下面是已返回的部分。\n" + report
        elif timed_out:
            report = "读取超时，下面是已返回的部分。\n" + report
        if self.report_dir is None:
            self.report_dir = new_report_dir(form["host"])
        log_path = self.report_dir / "dmesg.txt"
        log_path.write_text(body, encoding="utf-8")
        (self.report_dir / "klog.txt").write_text(report, encoding="utf-8")

        def show() -> None:
            self.klog.show(report, body, str(log_path))
            self.line_var.set(f"内核日志已分析，文件在 {log_path}")

        self._ui(show)

    def _grab_cardlog(self) -> None:
        form = self._read_form()
        if form:
            self._run(lambda: self._cardlog_task(form))

    def _cardlog_task(self, form: dict) -> None:
        self._ensure(form)
        if self.cancel.is_set():
            self._set_line("已停止")
            return
        self._set_line("正在读取 /proc/uptime 和 /sys/fs/pstore …")
        text, timed_out, cancelled = self.session.run_script(build_cardlog_script(), 30, self.cancel)
        sections = parse_markers(text)
        uptime = sections.get(("card", "uptime"))
        listing = sections.get(("card", "list"))
        files = sections.get(("card", "files"))
        uptime_text = uptime.text if uptime else ""
        list_text = listing.text if listing else ""
        files_text = files.text if files else ""
        report = analyze_cardlog(uptime_text, list_text, files_text)
        raw = raw_cardlog(uptime_text, list_text, files_text)
        if cancelled:
            report = "已停止，下面是已返回的部分。\n" + report
        elif timed_out:
            report = "读取超时，下面是已返回的部分。\n" + report
        if self.report_dir is None:
            self.report_dir = new_report_dir(form["host"])
        log_path = self.report_dir / "pstore.txt"
        log_path.write_text(raw, encoding="utf-8")
        (self.report_dir / "cardlog.txt").write_text(report, encoding="utf-8")

        def show() -> None:
            self.cardlog.show(report, raw, str(log_path))
            self.line_var.set(f"编码卡日志已读取，文件在 {log_path}")

        self._ui(show)

    def _on_close(self) -> None:
        self.media.stop_play()
        self.ssh_page.shutdown()
        self.cancel.set()
        self.session.close()
        self.root.destroy()
