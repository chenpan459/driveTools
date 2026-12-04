"""界面颜色、字号和资源路径。"""

from __future__ import annotations

import sys
from pathlib import Path

VERSION = "1.0.0"

BG = "#eef1f5"
PANEL = "#ffffff"
PANEL2 = "#f4f7fb"
LINE = "#d5dee8"
TEXT = "#172033"
MUTED = "#5c6b7c"
GREEN = "#0b6a3c"
AMBER = "#8a5600"
RED = "#b42318"
BLUE = "#1d4f91"
SOFT = "#f7f9fb"
PREVIEW_BG = "#f3faf6"
LINK_BG = "#e7f6ee"
TONES = {
    "plain": (PANEL, TEXT, "#f2f5f8"),
    "slate": ("#f4f7fb", TEXT, "#e7edf3"),
    "blue": ("#e8f1fb", BLUE, "#d5e6f8"),
    "teal": ("#e7f6f3", "#0f6b62", "#d3eeea"),
    "green": ("#e8f6ee", GREEN, "#d3f0e1"),
    "amber": ("#fff6e8", AMBER, "#ffe8c7"),
    "red": ("#fdeeee", RED, "#f8d6d2"),
}


def asset_path(name: str) -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS")) / "assets" / name
    return Path(__file__).resolve().parents[1] / "assets" / name
