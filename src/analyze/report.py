"""把一次查询和抓图写成报告目录。"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from analyze.grab import ImageInfo
from analyze.probe import PathState, ProbeResult, render_path
from analyze.profiles import app_dir


def new_report_dir(host: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe = re.sub(r"[^0-9A-Za-z._-]+", "_", host).strip("._") or "host"
    folder = app_dir() / "reports" / f"{stamp}_{safe}"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def write_report(folder: Path, board: dict, host: str, result: ProbeResult, images: dict[str, ImageInfo]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "raw.txt").write_text(result.raw_text, encoding="utf-8")
    lines = [
        f"地址：{host}",
        f"板卡：{board.get('title') or board.get('id')}",
        f"型号：{result.model or '未读到'}",
        f"版本：{result.version or '未读到'}",
        f"时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
    ]
    if result.model and not result.model_match:
        lines.append("型号与所选板卡不一致，结果仍按所选配置。")
        lines.append("")
    for state in result.paths:
        lines.append(render_path(state))
        image = images.get(state.path_id)
        if image is not None:
            lines.append("图像数据：")
            lines.append(image.render())
            (folder / f"{state.path_id}_image.txt").write_text(image.render() + "\n", encoding="utf-8")
        lines.append("")
    report = folder / "report.txt"
    report.write_text("\n".join(lines), encoding="utf-8")
    return report


def detail_text(state: PathState) -> str:
    text = render_path(state)
    if len(text) > 20000:
        return text[:20000] + "\n…（其余在报告的 raw.txt）"
    return text
