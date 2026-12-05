"""读取内核日志，并按板卡关键字归类。"""

from __future__ import annotations

import re

ERROR_RE = re.compile(r"error|fail|oops|panic|bug:|timeout|overflow|fault", re.I)
WARN_RE = re.compile(r"warn", re.I)
FORBIDDEN = ("echo on", "echo off", "echo 1 >", "--set-edid", "--set-fmt-video", "--set-dv-bt-timings", "fuser", "> /sys/")


def build_klog_script() -> str:
    """只读 dmesg。不改节点，不写 sysfs。"""
    return "\n".join([
        "export LC_ALL=C",
        "set +e",
        "echo \"===BEGIN klog dmesg===\"",
        "dmesg 2>/dev/null | tail -n 4000",
        "echo \"===END klog dmesg $?===\"",
        "",
    ])


def klog_forbidden(script: str) -> list[str]:
    return [token for token in FORBIDDEN if token in script]


def board_keys(board: dict) -> list[str]:
    found: list[str] = []
    seen = set()
    for path in board.get("paths") or []:
        for item in path.get("dmesg_keys") or []:
            text = str(item).strip()
            key = text.lower()
            if text and key not in seen:
                seen.add(key)
                found.append(text)
    return found


def analyze_dmesg(text: str, keys: list[str]) -> str:
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    errors = [line for line in lines if ERROR_RE.search(line)]
    warns = [line for line in lines if WARN_RE.search(line) and line not in errors]
    grouped: list[tuple[str, list[str]]] = []
    for key in keys:
        hit = [line for line in lines if key.lower() in line.lower()]
        if hit:
            grouped.append((key, hit))
    video_count = len({line for _key, rows in grouped for line in rows})
    rows = [
        f"内核日志 {len(lines)} 行",
        f"错误 {len(errors)}，警告 {len(warns)}，视频相关 {video_count}",
    ]
    if not lines:
        rows.append("没有读到内核日志。")
        return "\n".join(rows)
    if errors:
        rows.append("有错误行，下面是摘录。")
    elif warns:
        rows.append("没有错误行，有警告。")
    else:
        rows.append("没有匹配到错误或警告。")
    rows.append("")
    _append(rows, "错误", errors, 40)
    _append(rows, "警告", warns, 20)
    if grouped:
        rows.append("视频相关")
        for key, hit in grouped:
            rows.append(f"{key}：{len(hit)} 行")
            for line in hit[-12:]:
                rows.append(line)
            rows.append("")
    elif keys:
        rows.append("视频相关：没有命中板卡关键字 " + "、".join(keys))
    return "\n".join(rows).rstrip() + "\n"


def _append(rows: list[str], title: str, lines: list[str], limit: int) -> None:
    if not lines:
        return
    rows.append(f"{title}（{len(lines)}）")
    shown = lines[-limit:]
    if len(lines) > limit:
        rows.append(f"……前面还有 {len(lines) - limit} 行，完整内容在 dmesg.txt")
    rows.extend(shown)
    rows.append("")


def self_check_klog() -> None:
    script = build_klog_script()
    bad = klog_forbidden(script)
    if bad or "dmesg" not in script or "tail -n 4000" not in script:
        raise RuntimeError(f"内核日志脚本不正确：{bad}")
    text = "\n".join([
        "lt7911 probe ok",
        "rkcif error timeout on mipi",
        "hdmirx warn: hpd low",
        "random line",
    ])
    report = analyze_dmesg(text, ["lt7911", "rkcif", "hdmirx"])
    if "错误 1" not in report or "警告 1" not in report or "lt7911：1 行" not in report:
        raise RuntimeError(report)
    if "rkcif error timeout" not in report:
        raise RuntimeError("错误行没有摘出来")
