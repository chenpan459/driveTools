"""只读获取 /proc/uptime 和 /sys/fs/pstore。"""

from __future__ import annotations

import re

FORBIDDEN = (
    "echo on",
    "echo off",
    "echo 1 >",
    "> /sys/",
    "rm ",
    "unlink",
    "--set-edid",
    "--set-fmt-video",
    "fuser",
)
FILE_MARK = re.compile(r"^----- (.+) -----$")


def build_cardlog_script() -> str:
    """读取启动时长和 pstore 目录。不写 sysfs，不删除 pstore 记录。"""
    return "\n".join([
        "export LC_ALL=C",
        "set +e",
        "echo \"===BEGIN card uptime===\"",
        "cat /proc/uptime 2>&1",
        "echo \"===END card uptime $?===\"",
        "echo \"===BEGIN card list===\"",
        "if [ -d /sys/fs/pstore ]; then",
        "  ls -la /sys/fs/pstore 2>&1",
        "else",
        "  echo NO_PSTORE",
        "fi",
        "echo \"===END card list $?===\"",
        "echo \"===BEGIN card files===\"",
        "if [ -d /sys/fs/pstore ]; then",
        "  for path in /sys/fs/pstore/*; do",
        "    [ -f \"$path\" ] || continue",
        "    echo \"----- $path -----\"",
        "    head -c 262144 \"$path\" 2>&1",
        "    echo",
        "  done",
        "fi",
        "echo \"===END card files $?===\"",
        "",
    ])


def cardlog_forbidden(script: str) -> list[str]:
    return [token for token in FORBIDDEN if token in script]


def analyze_cardlog(uptime_text: str, list_text: str, files_text: str) -> str:
    rows = [format_uptime(uptime_text), ""]
    rows.extend(_pstore_summary(list_text, files_text))
    return "\n".join(rows).rstrip() + "\n"


def format_uptime(text: str) -> str:
    parts = text.split()
    if not parts or parts[0] == "cat:":
        return "运行时间：没有读到 /proc/uptime"
    try:
        seconds = float(parts[0])
    except ValueError:
        return "运行时间：没有读到 /proc/uptime"
    idle = ""
    if len(parts) > 1:
        try:
            idle = f"，空闲 {_span(float(parts[1]))}"
        except ValueError:
            idle = ""
    return f"运行时间：{_span(seconds)}{idle}（原始 {parts[0]} 秒）"


def raw_cardlog(uptime_text: str, list_text: str, files_text: str) -> str:
    chunks = [
        "----- /proc/uptime -----",
        uptime_text.strip() or "（空）",
        "",
        "----- /sys/fs/pstore -----",
        list_text.strip() or "（空）",
        "",
        files_text.strip(),
    ]
    return "\n".join(chunks).rstrip() + "\n"


def _span(seconds: float) -> str:
    total = int(seconds)
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    parts = []
    if days:
        parts.append(f"{days} 天")
    if days or hours:
        parts.append(f"{hours} 小时")
    parts.append(f"{minutes} 分")
    parts.append(f"{secs} 秒")
    return " ".join(parts)


def _pstore_summary(list_text: str, files_text: str) -> list[str]:
    if "NO_PSTORE" in list_text:
        return ["pstore：没有 /sys/fs/pstore 目录"]
    names = FILE_MARK.findall(files_text)
    rows = [f"pstore：{len(names)} 个文件" if names else "pstore：目录里没有文件"]
    if names:
        rows.append("文件：")
        rows.extend(names)
        interesting = [name for name in names if "ramoops" in name or "console" in name or "dmesg" in name]
        if interesting:
            rows.append("这些记录通常来自上次重启前保留下来的内核日志。")
    if list_text.strip():
        rows.append("")
        rows.append("目录列表：")
        rows.append(list_text.strip())
    return rows


def self_check_cardlog() -> None:
    script = build_cardlog_script()
    bad = cardlog_forbidden(script)
    if bad or "/proc/uptime" not in script or "/sys/fs/pstore" not in script:
        raise RuntimeError(f"编码卡日志脚本不正确：{bad}")
    if ">" in script.replace("2>&1", ""):
        raise RuntimeError("编码卡日志脚本不应写文件")
    report = analyze_cardlog(
        "3661.50 12.25\n",
        "total 8\n-r-------- 1 root root 1200 console-ramoops-0\n",
        "----- /sys/fs/pstore/console-ramoops-0 -----\nPanic log\n",
    )
    if "1 小时" not in report or "console-ramoops-0" not in report:
        raise RuntimeError(report)
    empty = analyze_cardlog("10 1\n", "NO_PSTORE\n", "")
    if "没有 /sys/fs/pstore" not in empty:
        raise RuntimeError(empty)
