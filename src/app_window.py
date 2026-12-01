"""编码卡视频节点窗口。"""

from __future__ import annotations

import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from grab import ImageInfo, capture
from hosts import find_host, load_hosts, save_hosts
from probe import build_model_script, build_status_script, judge, parse_markers
from profiles import app_dir
from report import detail_text, new_report_dir, write_report
from ssh_session import SshSession, explain
from win_shell import open_external, open_folder

BG = "#f4f6f8"
PANEL = "#ffffff"
TEXT = "#1b2430"
MUTED = "#5c6b7a"
GREEN = "#0b6a3c"
AMBER = "#8a5600"
RED = "#b42318"
BLUE = "#1d4f91"
GRAY = "#5c6b7a"

STATUS_COLOR = {
    "正常": GREEN,
    "无信号": AMBER,
    "节点号偏移": AMBER,
    "占用": BLUE,
    "异常": RED,
    "未查": GRAY,
    "未完成": GRAY,
    "跳过": GRAY,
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
        self._build()
        self._reload_host_combo()
        self._fill_tree()
        root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build(self) -> None:
        self.root.title("编码卡视频节点")
        self.root.geometry("1200x780")
        self.root.minsize(980, 640)
        self.root.configure(bg=BG)
        family = "Microsoft YaHei UI" if sys.platform == "win32" else "DejaVu Sans"
        mono = "Consolas" if sys.platform == "win32" else "DejaVu Sans Mono"
        self.root.option_add("*Font", (family, 10))
        style = ttk.Style()
        style.configure("Treeview", rowheight=26)
        style.configure("TButton", padding=(8, 4))

        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=10, pady=(8, 4))
        self.board_var = tk.StringVar(value=self.boards[0]["title"])
        self.host_var = tk.StringVar()
        self.port_var = tk.StringVar(value="22")
        self.user_var = tk.StringVar(value="root")
        self.password_var = tk.StringVar()
        self.key_var = tk.StringVar()
        self.saved_var = tk.StringVar()
        self.line_var = tk.StringVar(value="查询只读。抓图会打开视频节点并设置采集格式。")

        self._label(top, "板卡", 0, 0)
        self.board_box = ttk.Combobox(
            top, textvariable=self.board_var, width=28, state="readonly",
            values=[board["title"] for board in self.boards],
        )
        self.board_box.grid(row=0, column=1, padx=4, pady=3, sticky="w")
        self.board_box.bind("<<ComboboxSelected>>", lambda _event: self._on_board())
        self._label(top, "地址", 0, 2)
        ttk.Entry(top, textvariable=self.host_var, width=18).grid(row=0, column=3, padx=4, pady=3)
        self._label(top, "端口", 0, 4)
        ttk.Entry(top, textvariable=self.port_var, width=6).grid(row=0, column=5, padx=4, pady=3)
        self._label(top, "用户", 0, 6)
        ttk.Entry(top, textvariable=self.user_var, width=10).grid(row=0, column=7, padx=4, pady=3)
        self._label(top, "密码", 0, 8)
        ttk.Entry(top, textvariable=self.password_var, width=14, show="*").grid(row=0, column=9, padx=4, pady=3)

        self._label(top, "密钥", 1, 0)
        ttk.Entry(top, textvariable=self.key_var, width=42).grid(row=1, column=1, columnspan=3, padx=4, pady=3, sticky="we")
        ttk.Button(top, text="选择", command=self._browse_key).grid(row=1, column=4, padx=4, pady=3)
        self._label(top, "主机簿", 1, 5)
        self.saved_box = ttk.Combobox(top, textvariable=self.saved_var, width=28, state="readonly")
        self.saved_box.grid(row=1, column=6, columnspan=2, padx=4, pady=3, sticky="w")
        self.saved_box.bind("<<ComboboxSelected>>", lambda _event: self._apply_saved())
        ttk.Button(top, text="保存", command=self._save_host).grid(row=1, column=8, padx=4, pady=3)
        ttk.Button(top, text="删除", command=self._delete_host).grid(row=1, column=9, padx=4, pady=3, sticky="w")

        actions = tk.Frame(self.root, bg=BG)
        actions.pack(fill="x", padx=10, pady=4)
        self.buttons = []
        for text, command in (
            ("连接", self._connect),
            ("查询", self._query),
            ("抓当前路", self._grab_current),
            ("抓全部空闲路", self._grab_all),
        ):
            button = ttk.Button(actions, text=text, command=command)
            button.pack(side="left", padx=(0, 6))
            self.buttons.append(button)
        self.stop_button = ttk.Button(actions, text="停止", command=self._stop, state="disabled")
        self.stop_button.pack(side="left", padx=(0, 6))
        ttk.Button(actions, text="打开结果目录", command=self._open_report).pack(side="left", padx=(8, 6))
        ttk.Button(actions, text="用系统看图打开", command=self._open_image).pack(side="left")

        self.model_label = tk.Label(self.root, text="型号：未连接", bg=BG, fg=MUTED, anchor="w")
        self.model_label.pack(fill="x", padx=12)

        paned = ttk.Panedwindow(self.root, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=10, pady=6)
        left = tk.Frame(paned, bg=PANEL)
        right = tk.Frame(paned, bg=PANEL)
        paned.add(left, weight=1)
        paned.add(right, weight=3)

        self.tree = ttk.Treeview(left, columns=("status",), show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="通路")
        self.tree.heading("status", text="状态")
        self.tree.column("#0", width=150, stretch=True)
        self.tree.column("status", width=90, anchor="center")
        for name, color in STATUS_COLOR.items():
            self.tree.tag_configure(name, foreground=color)
        self.tree.pack(fill="both", expand=True, padx=6, pady=6)
        self.tree.bind("<<TreeviewSelect>>", lambda _event: self._show_selected())

        self.detail = self._text(right, 12, mono)
        self.detail.pack(fill="both", expand=True, padx=6, pady=(6, 3))
        body = tk.Frame(right, bg=PANEL)
        body.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        self.preview = tk.Label(body, text="无预览", bg="#e8eef3", fg=MUTED, width=48, height=12)
        self.preview.pack(side="left", fill="both", expand=True, padx=(0, 6))
        self.image_text = self._text(body, 12, mono)
        self.image_text.pack(side="left", fill="both", expand=True)

        tk.Label(self.root, textvariable=self.line_var, bg=BG, fg=TEXT, anchor="w").pack(fill="x", padx=12, pady=(0, 8))

    def _label(self, parent, text: str, row: int, column: int) -> None:
        tk.Label(parent, text=text, bg=BG, fg=TEXT).grid(row=row, column=column, padx=(8, 2), pady=3, sticky="e")

    def _text(self, parent, height: int, mono: str) -> tk.Text:
        widget = tk.Text(parent, height=height, wrap="word", bg=PANEL, fg=TEXT, relief="flat", font=(mono, 10))
        widget.configure(state="disabled")
        return widget

    def _set_text(self, widget: tk.Text, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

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
            self.model_label.configure(text="型号：未读到", fg=MUTED)
            return
        hints = [str(item).lower() for item in board.get("model_hints") or []]
        if any(hint in model.lower() for hint in hints):
            self.model_label.configure(text=f"型号：{model}", fg=GREEN)
            return
        self.model_label.configure(text=f"型号：{model}（与所选板卡不一致，仍按所选配置查询）", fg=AMBER)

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
        from grab import remote_names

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
            self.preview.configure(image=self.photo, text="")
            return
        self._clear_preview()

    def _clear_preview(self) -> None:
        self.photo = None
        self.preview_source = None
        self.preview.configure(image="", text="无预览")

    def _on_close(self) -> None:
        self.cancel.set()
        self.session.close()
        self.root.destroy()
