"""界面颜色、字号和资源路径。"""

from __future__ import annotations

import sys
from pathlib import Path

VERSION = "1.0.0"

BG = "#f3efe7"
PANEL = "#fffdf8"
PANEL2 = "#efe8dc"
LINE = "#e0d6c8"
TEXT = "#2a241c"
MUTED = "#6f6558"
GREEN = "#1f6b45"
AMBER = "#9a5b12"
RED = "#a33b2b"
BLUE = "#3f5f86"
INK = "#241f1a"
INK_TEXT = "#f6f1e8"
INK_MUTED = "#cbbfae"
ACCENT = "#c46b2c"
SOFT = "#faf7f2"
PREVIEW_BG = "#f6f1e6"
LINK_BG = "#e7f3ea"
SELECT = "#f3e2d0"
TONES = {
    "plain": (PANEL, TEXT, "#f6f1e8"),
    "slate": ("#f6f1e8", TEXT, "#ebe3d6"),
    "blue": ("#f8efe4", ACCENT, "#f0e0cc"),
    "teal": ("#e8f3ef", "#1d6b5c", "#d5ebe4"),
    "green": ("#e8f4ec", GREEN, "#d4eadc"),
    "amber": ("#fbf3e6", AMBER, "#f3e4c8"),
    "red": ("#fbeeee", RED, "#f4d8d4"),
}


def asset_path(name: str) -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS")) / "assets" / name
    return Path(__file__).resolve().parents[1] / "assets" / name
