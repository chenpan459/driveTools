"""按选定分辨率抓静帧，或把短原始流转成可播放视频。"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from PIL import ImageTk

from ui.theme import BG, MUTED, PANEL, PREVIEW_BG

RESOLUTIONS = (
    ("1600×900", 1600, 900),
    ("1400×900", 1400, 900),
    ("1K（1920×1080）", 1920, 1080),
    ("2K（2560×1440）", 2560, 1440),
    ("4K（3840×2160）", 3840, 2160),
)


class MediaPage:
    def __init__(self, app, notebook: ttk.Notebook) -> None:
        self.app = app
        self.frame = tk.Frame(notebook, bg=BG)
        image = app.kit.icon("send")
        options = {"image": image, "compound": "left"} if image is not None else {}
        notebook.add(self.frame, text="分辨率抓取", **options)
        self.buttons: list[tk.Button] = []
        self.path_var = tk.StringVar()
        self.size_var = tk.StringVar(value=RESOLUTIONS[2][0])
        self.video_path = ""
        self._frames: list = []
        self._photos: list[ImageTk.PhotoImage] = []
        self._index = 0
        self._playing = False
        self._after = None
        self._build()

    def _build(self) -> None:
        app = self.app
        bar = tk.Frame(self.frame, bg=BG)
        bar.pack(fill="x", padx=16, pady=(12, 0))
        self.path_box = app.kit.choice(bar, "通路", self.path_var, 18, [])
        self.size_box = app.kit.choice(bar, "分辨率", self.size_var, 18, [item[0] for item in RESOLUTIONS])
        for text, command, icon, tone in (
            ("抓图片", app._media_still, "download", "blue"),
            ("抓成视频", app._media_clip, "send", "amber"),
        ):
            button = app.kit.button(bar, text, command, icon, tone)
            button.pack(side="left", padx=(0, 6))
            self.buttons.append(button)
        app.kit.button(bar, "播放", self.toggle_play, "external", "teal").pack(side="left", padx=(0, 6))
        app.kit.button(bar, "用系统播放", self.open_video, "folder", "slate").pack(side="left")
        note = tk.Frame(self.frame, bg=BG)
        note.pack(fill="x", padx=16, pady=(8, 0))
        app.kit.caption(
            note,
            "先在节点状态页查询。抓图片只取最后一帧；抓成视频按分辨率取一段短流，在本机转成 AVI。1K 及以下 12 帧，2K 为 8 帧，4K 为 4 帧。",
            BG,
        )

        body = tk.Frame(self.frame, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=12)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        outer, card = app.kit.card(body)
        outer.grid(row=0, column=0, sticky="nsew")
        app.kit.heading(card, "画面")
        row = tk.Frame(card, bg=PANEL)
        row.pack(fill="both", expand=True, pady=(10, 0))
        self.preview = tk.Label(row, text="无预览", bg=PREVIEW_BG, fg=MUTED, width=42, height=12, font=app.ui_font, cursor="hand2")
        self.preview.pack(side="left", fill="both", expand=True, padx=(0, 12))
        self.preview.bind("<Button-1>", lambda _event: self.toggle_play())
        self.detail = app._text_panel(row, 12)
        self.detail.pack(side="left", fill="both", expand=True)
        self.refresh_paths()

    def refresh_paths(self) -> None:
        titles = [path["title"] for path in self.app._board()["paths"]]
        self.path_box.configure(values=titles)
        if titles and self.path_var.get() not in titles:
            self.path_var.set(titles[0])

    def chosen(self) -> tuple[dict | None, tuple[int, int]]:
        title = self.path_var.get()
        path = next((item for item in self.app._board()["paths"] if item["title"] == title), None)
        size = next((item for item in RESOLUTIONS if item[0] == self.size_var.get()), RESOLUTIONS[2])
        return path, (size[1], size[2])

    def show(self, text: str, png: str, frames: list, video: str) -> None:
        self.stop_play()
        self.video_path = video
        self._frames = list(frames)
        self._photos = []
        self._index = 0
        self.app._set_text(self.detail, text)
        if png:
            self.app._show_preview_on(self.preview, png)
            return
        if self._frames:
            self._show_frame(0)
            return
        self.preview.configure(image="", text="无预览", bg=PREVIEW_BG, fg=MUTED)

    def clear(self) -> None:
        self.stop_play()
        self.video_path = ""
        self._frames = []
        self._photos = []
        self.preview.configure(image="", text="无预览", bg=PREVIEW_BG, fg=MUTED)
        self.app._set_text(self.detail, "")

    def toggle_play(self) -> None:
        if self._playing:
            self.stop_play()
            return
        if len(self._frames) < 2:
            self.open_video()
            return
        self._playing = True
        self._tick()

    def open_video(self) -> None:
        from winutil.win_shell import open_external

        if self.video_path:
            open_external(self.video_path)
            return
        from tkinter import messagebox

        messagebox.showinfo("编码卡视频节点", "还没有可播放的视频")

    def stop_play(self) -> None:
        self._playing = False
        if self._after is not None:
            try:
                self.app.root.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None

    def _tick(self) -> None:
        if not self._playing or not self._frames:
            return
        self._show_frame(self._index)
        self._index = (self._index + 1) % len(self._frames)
        self._after = self.app.root.after(125, self._tick)

    def _show_frame(self, index: int) -> None:
        if len(self._photos) != len(self._frames):
            self._photos = [ImageTk.PhotoImage(image) for image in self._frames]
        self.preview.configure(image=self._photos[index], text="", bg=PREVIEW_BG)
