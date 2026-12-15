"""生成只读查询脚本，并按板卡配置判定通路状态。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

BEGIN_RE = re.compile(r"^===BEGIN ([a-z0-9_]+) ([a-z0-9_]+)===\s*$")
END_RE = re.compile(r"^===END ([a-z0-9_]+) ([a-z0-9_]+) (-?\d+)===\s*$")
DEV_RE = re.compile(r"^/dev/video[0-9]+$")
RANK = {"异常": 5, "无信号": 4, "占用": 3, "节点号偏移": 2, "正常": 1, "未检查": 0, "未完成": 6}
FORBIDDEN = (
    "--set-fmt-video",
    "--stream-",
    "--set-edid",
    "--set-dv-bt-timings",
    "fuser",
    "echo on",
    "echo off",
    "echo 1 >",
    "> /sys/",
)


@dataclass
class Section:
    text: str
    code: int


@dataclass
class CheckItem:
    name: str
    level: str
    detail: str


@dataclass
class PathState:
    path_id: str
    title: str
    summary: str
    note: str
    status: str
    reasons: list[str] = field(default_factory=list)
    items: list[CheckItem] = field(default_factory=list)
    fields: dict[str, str] = field(default_factory=dict)
    raw: str = ""
    resolved_dev: str = ""
    busy: bool = False
    width: int = 0
    height: int = 0
    fourcc: str = ""
    timing_w: int = 0
    timing_h: int = 0


@dataclass
class ProbeResult:
    board_id: str
    model: str
    model_match: bool
    version: str
    raw_text: str
    paths: list[PathState]
    timed_out: bool
    cancelled: bool


def sh_quote(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def ere_escape(text: str) -> str:
    return re.sub(r"([.^$|()*+?{}\[\]\\])", r"\\\1", text)


def _by_version_lines() -> list[str]:
    return [
        'echo "===BEGIN common version==="',
        "sed -n 's/^BY_VERSION=\"\\{0,1\\}\\([^\"]*\\)\"\\{0,1\\}.*/\\1/p' /etc/os-release 2>/dev/null | head -n 1",
        "echo",
        'echo "===END common version $?==="',
    ]


def build_model_script() -> str:
    return "\n".join([
        "export LC_ALL=C",
        "set +e",
        "echo \"===BEGIN common model===\"",
        "tr -d '\\0' < /proc/device-tree/model 2>/dev/null",
        "echo",
        "echo \"===END common model $?===\"",
        *_by_version_lines(),
        "",
    ])


def build_status_script(board: dict) -> str:
    lines = [
        "export LC_ALL=C",
        "set +e",
        _resolve_function(),
        "video_list=$(",
        "  for n in /sys/class/video4linux/video*; do",
        "    [ -e \"$n\" ] || continue",
        "    printf '%s %s\\n' \"${n##*/}\" \"$(cat \"$n/name\" 2>/dev/null)\"",
        "  done",
        ")",
        "subdev_list=$(",
        "  for n in /sys/class/video4linux/v4l-subdev*; do",
        "    [ -e \"$n\" ] || continue",
        "    printf '%s %s\\n' \"${n##*/}\" \"$(cat \"$n/name\" 2>/dev/null)\"",
        "  done",
        ")",
        "echo \"===BEGIN common model===\"",
        "tr -d '\\0' < /proc/device-tree/model 2>/dev/null",
        "echo",
        "echo \"===END common model $?===\"",
        *_by_version_lines(),
        "echo \"===BEGIN common videos===\"",
        "printf '%s\\n' \"$video_list\"",
        "echo \"===END common videos $?===\"",
        "echo \"===BEGIN common subdevs===\"",
        "printf '%s\\n' \"$subdev_list\"",
        "echo \"===END common subdevs $?===\"",
    ]
    for path in board["paths"]:
        lines.extend(_path_block(path))
    lines.append("")
    return "\n".join(lines)


def status_forbidden(script: str) -> list[str]:
    return [token for token in FORBIDDEN if token in script]


def _resolve_function() -> str:
    return r'''
resolve_one() {
  list=$1
  expect_dev=$2
  expect_name=$3
  if ! command -v awk >/dev/null 2>&1; then
    echo "result=missing"
    echo "query=skip"
    echo "error=NO_AWK"
    return
  fi
  parsed=$(printf '%s\n' "$list" | awk -v expect_dev="$expect_dev" -v expect_name="$expect_name" '
BEGIN { count=0; exists=0; matchdev=""; matchname=""; actual="" }
{
  if ($0 == "") next
  node=$1
  name=substr($0, length(node)+2)
  dev="/dev/" node
  if (expect_name != "" && name == expect_name) {
    count++
    matchdev=dev
    matchname=name
  }
  if (dev == expect_dev) {
    exists=1
    actual=name
  }
}
END {
  printf "match_count=%d\n", count
  printf "match_dev=%s\n", matchdev
  printf "match_name=%s\n", matchname
  printf "expect_exists=%d\n", exists
  printf "expect_actual=%s\n", actual
}
')
  match_count=$(printf '%s\n' "$parsed" | sed -n 's/^match_count=//p' | head -n 1)
  match_dev=$(printf '%s\n' "$parsed" | sed -n 's/^match_dev=//p' | head -n 1)
  match_name=$(printf '%s\n' "$parsed" | sed -n 's/^match_name=//p' | head -n 1)
  expect_exists=$(printf '%s\n' "$parsed" | sed -n 's/^expect_exists=//p' | head -n 1)
  expect_actual=$(printf '%s\n' "$parsed" | sed -n 's/^expect_actual=//p' | head -n 1)
  result=missing
  dev=
  name=
  if [ -n "$expect_name" ]; then
    if [ "${match_count:-0}" -eq 1 ]; then
      dev=$match_dev
      name=$match_name
      if [ "$dev" = "$expect_dev" ]; then result=exact; else result=shifted; fi
    elif [ "${match_count:-0}" -gt 1 ]; then
      result=ambiguous
    elif [ "${expect_exists:-0}" -eq 1 ]; then
      result=mismatch
      name=$expect_actual
    else
      result=missing
    fi
  else
    if [ "${expect_exists:-0}" -eq 1 ]; then
      result=exact
      dev=$expect_dev
      name=$expect_actual
    else
      result=missing
    fi
  fi
  echo "result=$result"
  echo "dev=$dev"
  echo "name=$name"
  echo "expect_dev=$expect_dev"
  echo "expect_name=$expect_name"
  if [ "$result" = exact ] || [ "$result" = shifted ]; then
    echo "query=yes"
  else
    echo "query=skip"
  fi
}
'''.strip("\n")


def _path_block(path: dict) -> list[str]:
    pid = path["id"]
    video = path["video"]
    lines = [
        f"echo \"===BEGIN {pid} resolve===\"",
        f"resolved=$(resolve_one \"$video_list\" {sh_quote(video['dev'])} {sh_quote(video.get('name') or '')})",
        "printf '%s\\n' \"$resolved\"",
        f"echo \"===END {pid} resolve $?===\"",
        "dev=$(printf '%s\\n' \"$resolved\" | sed -n 's/^dev=//p' | head -n 1)",
        "query=$(printf '%s\\n' \"$resolved\" | sed -n 's/^query=//p' | head -n 1)",
        f"echo \"===BEGIN {pid} driver===\"",
        "if [ \"$query\" = yes ]; then v4l2-ctl -d \"$dev\" -D 2>&1; else echo SKIP; fi",
        f"echo \"===END {pid} driver $?===\"",
        f"echo \"===BEGIN {pid} format===\"",
        "if [ \"$query\" = yes ]; then v4l2-ctl -d \"$dev\" -V 2>&1; else echo SKIP; fi",
        f"echo \"===END {pid} format $?===\"",
        f"echo \"===BEGIN {pid} busy===\"",
        "if [ \"$query\" != yes ]; then",
        "  echo SKIP",
        "else",
        "  seen=' '",
        "  for fd in /proc/[0-9]*/fd/*; do",
        "    target=$(readlink \"$fd\" 2>/dev/null) || continue",
        "    [ \"$target\" = \"$dev\" ] || continue",
        "    pid=${fd#/proc/}",
        "    pid=${pid%%/*}",
        "    case \"$seen\" in",
        "      *\" $pid \"*) continue ;;",
        "    esac",
        "    seen=\"$seen$pid \"",
        "    cmd=$(cat \"/proc/$pid/comm\" 2>/dev/null)",
        "    echo \"PID=$pid CMD=$cmd\"",
        "  done",
        "fi",
        f"echo \"===END {pid} busy $?===\"",
    ]
    sub = path.get("subdev")
    if sub:
        lines.extend([
            f"echo \"===BEGIN {pid} timings===\"",
            f"echo \"subdev={sub['dev']}\"",
            "echo \"-- query --\"",
            f"v4l2-ctl -d {sh_quote(sub['dev'])} --query-dv-timings 2>&1",
            "echo \"-- get --\"",
            f"v4l2-ctl -d {sh_quote(sub['dev'])} --get-dv-timings 2>&1",
            f"echo \"===END {pid} timings $?===\"",
        ])
    sysfs = path.get("sysfs")
    if sysfs:
        attrs = " ".join(sysfs["attrs"])
        lines.extend([
            f"echo \"===BEGIN {pid} sysfs===\"",
            f"dir={sh_quote(sysfs['dir'])}",
            "if [ -d \"$dir\" ]; then",
            "  echo DIR=present",
            "  echo \"-- list --\"",
            "  ls -1 \"$dir\" 2>&1",
            f"  for attr in {attrs}; do",
            "    echo \"-- attr $attr --\"",
            "    if [ -e \"$dir/$attr\" ]; then cat \"$dir/$attr\" 2>&1; else echo MISSING; fi",
            "  done",
            "else",
            "  echo DIR=absent",
            "fi",
            f"echo \"===END {pid} sysfs $?===\"",
        ])
    i2c = path.get("i2c_detect")
    if i2c:
        lines.extend([
            f"echo \"===BEGIN {pid} i2c===\"",
            "if command -v i2cdetect >/dev/null 2>&1; then",
            f"  i2cdetect -y {int(i2c['bus'])} 2>&1",
            "else",
            "  echo NO_I2CDETECT",
            "fi",
            f"echo \"===END {pid} i2c $?===\"",
        ])
    if path.get("hdmirx"):
        lines.extend([
            f"echo \"===BEGIN {pid} hdmirx===\"",
            "echo \"-- debug --\"",
            "cat /sys/kernel/debug/hdmirx/status 2>&1",
            "echo \"-- class --\"",
            "cat /sys/class/hdmirx/hdmirx/status 2>&1",
            f"echo \"===END {pid} hdmirx $?===\"",
        ])
    if path.get("media_keys"):
        pattern = "|".join(ere_escape(str(item)) for item in path["media_keys"])
        media = path.get("media") or "/dev/media0"
        lines.extend([
            f"echo \"===BEGIN {pid} media===\"",
            "if ! command -v media-ctl >/dev/null 2>&1; then",
            "  echo NO_MEDIA_CTL",
            "else",
            f"  media={sh_quote(media)}",
            f"  pattern={sh_quote(pattern)}",
            "  if [ -e \"$media\" ]; then",
            "    echo \"media=$media\"",
            "    media-ctl -p -d \"$media\" 2>&1 | grep -n -E -C2 -e \"$pattern\" || true",
            "  else",
            "    echo media=missing",
            "    found=",
            "    for candidate in /dev/media*; do",
            "      [ -e \"$candidate\" ] || continue",
            "      if media-ctl -p -d \"$candidate\" 2>/dev/null | grep -q -E -e \"$pattern\"; then",
            "        found=$candidate",
            "        break",
            "      fi",
            "    done",
            "    if [ -n \"$found\" ]; then",
            "      echo \"fallback=$found\"",
            "      media-ctl -p -d \"$found\" 2>&1 | grep -n -E -C2 -e \"$pattern\" || true",
            "    fi",
            "  fi",
            "fi",
            f"echo \"===END {pid} media $?===\"",
        ])
    if path.get("proc"):
        quoted = " ".join(sh_quote(item) for item in path["proc"])
        lines.extend([
            f"echo \"===BEGIN {pid} proc===\"",
            f"for proc_path in {quoted}; do",
            "  echo \"-- $proc_path --\"",
            "  if [ -f \"$proc_path\" ]; then cat \"$proc_path\" 2>&1; else echo MISSING; fi",
            "done",
            f"echo \"===END {pid} proc $?===\"",
        ])
    if path.get("dmesg_keys"):
        pattern = "|".join(ere_escape(str(item)) for item in path["dmesg_keys"])
        lines.extend([
            f"echo \"===BEGIN {pid} dmesg===\"",
            f"dmesg 2>/dev/null | grep -E -e {sh_quote(pattern)} | tail -n 80 || true",
            f"echo \"===END {pid} dmesg $?===\"",
        ])
    return lines


def parse_markers(text: str) -> dict[tuple[str, str], Section]:
    found: dict[tuple[str, str], Section] = {}
    current = None
    body: list[str] = []
    for line in text.splitlines():
        begin = BEGIN_RE.match(line.strip())
        if begin:
            current = (begin.group(1), begin.group(2))
            body = []
            continue
        end = END_RE.match(line.strip())
        if end and current == (end.group(1), end.group(2)):
            found[current] = Section("\n".join(body).strip("\n"), int(end.group(3)))
            current = None
            body = []
            continue
        if current is not None:
            body.append(line)
    return found


def judge(board: dict, text: str, timed_out: bool = False, cancelled: bool = False) -> ProbeResult:
    sections = parse_markers(text)
    model = _section_text(sections, "common", "model").strip()
    version = _section_line(sections, "common", "version")
    hints = [str(item).lower() for item in board.get("model_hints") or []]
    model_match = (not model) or any(hint in model.lower() for hint in hints)
    paths = []
    for path in board["paths"]:
        paths.append(_judge_path(path, sections, timed_out or cancelled))
    return ProbeResult(
        board_id=board["id"],
        model=model,
        model_match=model_match,
        version=version,
        raw_text=text,
        paths=paths,
        timed_out=timed_out,
        cancelled=cancelled,
    )


def _judge_path(path: dict, sections: dict[tuple[str, str], Section], stopped: bool) -> PathState:
    pid = path["id"]
    state = PathState(
        path_id=pid,
        title=path["title"],
        summary=path["summary"],
        note=str(path.get("note") or ""),
        status="未完成",
    )
    resolve = sections.get((pid, "resolve"))
    if resolve is None:
        state.status = "未完成"
        state.reasons = ["查询未完成"]
        state.raw = _raw_for(pid, sections)
        return state
    info = _kv(resolve.text)
    if info.get("error") == "NO_AWK":
        state.status = "异常"
        state.reasons = ["板上没有 awk，无法对应视频节点"]
        state.items = [CheckItem("节点", "异常", "板上没有 awk")]
        state.raw = _raw_for(pid, sections)
        return state
    result = info.get("result") or "missing"
    dev = info.get("dev") or ""
    if dev and not DEV_RE.match(dev):
        result = "missing"
        dev = ""
    name = info.get("name") or ""
    node_item = _node_item(path, result, dev, name)
    if result not in {"exact", "shifted"}:
        state.resolved_dev = ""
        state.items = [node_item]
        state.status = "异常"
        state.reasons = [f"{node_item.name}：{node_item.detail}"]
        state.fields = {
            "实际节点": dev or "无",
            "驱动名": "",
            "四字符码": "",
            "分辨率": "",
            "subdev 时序": "",
            "桥片 sysfs": "",
            "HDMI RX": "",
            "占用": "",
        }
        state.raw = _raw_for(pid, sections)
        return state
    if (pid, "format") not in sections or (pid, "busy") not in sections:
        state.status = "未完成"
        state.reasons = ["查询未完成"]
        state.resolved_dev = dev
        state.raw = _raw_for(pid, sections)
        return state

    state.resolved_dev = dev
    items = [node_item]
    format_text = _section_text(sections, pid, "format")
    driver_text = _section_text(sections, pid, "driver")
    width, height, fourcc = parse_format(format_text)
    state.width, state.height, state.fourcc = width, height, fourcc
    items.append(_format_item(path, format_text, fourcc))
    items.append(_resolution_item(format_text, width, height, fourcc))
    if path.get("sysfs"):
        items.append(_bridge_item(_section_text(sections, pid, "sysfs")))
        items.append(_hpd_item(_section_text(sections, pid, "sysfs")))
    if path.get("hdmirx"):
        items.append(_hdmirx_item(_section_text(sections, pid, "hdmirx")))
    if path.get("subdev"):
        items.append(_timing_item(_section_text(sections, pid, "timings")))
    if path.get("i2c_detect"):
        items.append(_i2c_item(path, _section_text(sections, pid, "i2c")))
    if path.get("media_keys"):
        items.append(_media_item(path, _section_text(sections, pid, "media")))
    busy_text = _section_text(sections, pid, "busy")
    busy_item, busy = _busy_item(busy_text, format_text)
    items.append(busy_item)
    state.busy = busy
    state.items = items
    state.timing_w, state.timing_h = _timing_size(path, sections, pid)
    state.fields = _fields(path, state, dev, name, driver_text, busy_item, sections)
    state.raw = _raw_for(pid, sections)
    serious = [item for item in items if item.level not in {"正常", "未检查"}]
    if not serious:
        state.status = "正常"
        state.reasons = []
    else:
        serious.sort(key=lambda item: RANK.get(item.level, 0), reverse=True)
        state.status = serious[0].level
        state.reasons = [f"{item.name}：{item.detail}" for item in serious]
    if stopped and any(item.level == "未检查" and "未完成" in item.detail for item in items):
        state.status = "未完成"
    return state


def parse_format(text: str) -> tuple[int, int, str]:
    fourcc = ""
    width = 0
    height = 0
    found = re.search(r"Pixel Format\s*:\s*'([A-Z0-9]{4})'", text)
    if found:
        fourcc = found.group(1)
    size = re.search(r"Width/Height\s*:\s*(\d+)\s*/\s*(\d+)", text)
    if size:
        width = int(size.group(1))
        height = int(size.group(2))
    return width, height, fourcc


def render_path(state: PathState, include_raw: bool = True) -> str:
    lines = [
        state.title,
        state.summary,
        f"状态：{state.status}",
    ]
    if state.note:
        lines.append(state.note)
    if state.reasons:
        lines.append("原因：" + "；".join(state.reasons))
    for key in ("实际节点", "驱动名", "四字符码", "分辨率", "subdev 时序", "桥片 sysfs", "HDMI RX", "占用"):
        if state.fields.get(key):
            lines.append(f"{key}：{state.fields[key]}")
    if state.items:
        lines.append("分项：")
        for item in state.items:
            extra = f"（{item.detail}）" if item.detail else ""
            lines.append(f"- {item.name}：{item.level}{extra}")
    if include_raw and state.raw:
        lines.append("原始输出：")
        lines.append(state.raw)
    return "\n".join(lines)


def _fields(path, state, dev, name, driver_text, busy_item, sections) -> dict[str, str]:
    driver = ""
    found = re.search(r"Driver name\s*:\s*(\S+)", driver_text)
    if found:
        driver = found.group(1)
    size = f"{state.width}x{state.height}" if state.width and state.height else ""
    timing = f"{state.timing_w}x{state.timing_h}" if state.timing_w and state.timing_h else ""
    sysfs = _sysfs_brief(_section_text(sections, path["id"], "sysfs")) if path.get("sysfs") else ""
    hdmi = _hdmi_brief(_section_text(sections, path["id"], "hdmirx")) if path.get("hdmirx") else ""
    return {
        "实际节点": f"{dev}  {name}".strip(),
        "驱动名": driver,
        "四字符码": state.fourcc,
        "分辨率": size,
        "subdev 时序": timing,
        "桥片 sysfs": sysfs,
        "HDMI RX": hdmi,
        "占用": "空闲" if busy_item.level == "正常" else busy_item.detail,
    }


def _node_item(path: dict, result: str, dev: str, name: str) -> CheckItem:
    expect = path["video"]["dev"]
    expect_name = path["video"].get("name") or ""
    if result == "exact":
        shown = name or "配置未写名字，按设备号匹配"
        return CheckItem("节点", "正常", f"{dev} {shown}".strip())
    if result == "shifted":
        return CheckItem("节点", "节点号偏移", f"名字在 {dev}，配置写的是 {expect}")
    if result == "ambiguous":
        return CheckItem("节点", "异常", f"名字 {expect_name} 出现多次，无法唯一对应")
    if result == "mismatch":
        return CheckItem("节点", "异常", f"期望名字未出现，{expect} 实际是 {name or '空名字'}")
    if expect_name:
        return CheckItem("节点", "异常", f"驱动未创建节点，没有 {expect_name}")
    return CheckItem("节点", "异常", f"驱动未创建节点 {expect}")


def _format_item(path: dict, text: str, fourcc: str) -> CheckItem:
    if text.strip() == "SKIP" or not text.strip():
        return CheckItem("格式", "未检查", "未读取")
    if _denied(text) and not fourcc:
        return CheckItem("格式", "未检查", "权限不足")
    if re.search(r"Device or resource busy|Device busy", text, re.I) and not fourcc:
        return CheckItem("格式", "未检查", "节点忙，未能读格式")
    if not fourcc:
        first = next((line.strip() for line in text.splitlines() if line.strip()), "没有格式")
        return CheckItem("格式", "异常", first[:160])
    if fourcc != path["fourcc"]:
        return CheckItem("格式", "异常", f"读到 {fourcc}，期望 {path['fourcc']}")
    return CheckItem("格式", "正常", fourcc)


def _resolution_item(text: str, width: int, height: int, fourcc: str) -> CheckItem:
    if text.strip() == "SKIP":
        return CheckItem("分辨率", "未检查", "未读取")
    if not fourcc and (_denied(text) or re.search(r"busy", text, re.I)):
        return CheckItem("分辨率", "未检查", "格式未读到")
    if width > 0 and height > 0:
        return CheckItem("分辨率", "正常", f"{width}x{height}")
    if not fourcc:
        return CheckItem("分辨率", "未检查", "格式未读到")
    return CheckItem("分辨率", "无信号", "没有宽高")


def _bridge_item(text: str) -> CheckItem:
    if "DIR=absent" in text:
        return CheckItem("桥片在位", "异常", "sysfs 目录不存在")
    if "DIR=present" not in text:
        if _denied(text):
            return CheckItem("桥片在位", "未检查", "权限不足")
        return CheckItem("桥片在位", "未检查", "没有读到 sysfs")
    found = []
    for key in ("fwversion", "hdmi_status", "link_state"):
        body = _attr_body(text, key)
        if body and not _denied(body):
            found.append(f"{key}={body.splitlines()[0][:80]}")
    if found:
        return CheckItem("桥片在位", "正常", "；".join(found))
    return CheckItem("桥片在位", "异常", "目录在，但固件或链路状态为空")


def _hpd_item(text: str) -> CheckItem:
    body = None
    for key in ("hpd_ctrl", "hpd_ctl"):
        if f"-- attr {key} --" in text:
            body = _attr_body(text, key)
            break
    if body is None:
        return CheckItem("HPD", "未检查", "没有 HPD 属性")
    if _denied(body):
        return CheckItem("HPD", "未检查", "权限不足")
    token = body.strip().lower()
    if token in {"on", "1", "connected", "high"}:
        return CheckItem("HPD", "正常", body.strip())
    if token in {"off", "0", "disconnected", "low"}:
        return CheckItem("HPD", "无信号", body.strip())
    if not token or token == "missing":
        return CheckItem("HPD", "未检查", "没有读到 HPD")
    return CheckItem("HPD", "未检查", body.strip()[:80])


def _hdmirx_item(text: str) -> CheckItem:
    if not text.strip():
        return CheckItem("HDMI RX", "未检查", "没有读到状态")
    low = text.lower()
    has_plugin = "plugin" in low
    has_disconnect = "disconnected" in low
    if _denied(text) and not has_plugin and not has_disconnect:
        return CheckItem("HDMI RX", "未检查", "权限不足")
    if has_disconnect and not has_plugin:
        return CheckItem("HDMI RX", "无信号", "disconnected")
    if has_plugin:
        unlocks = all(re.search(rf"{name}:\s*Unlock", text, re.I) for name in ("Clk-Ch", "Ch0", "Ch1", "Ch2"))
        if unlocks:
            return CheckItem("HDMI RX", "无信号", "时钟未锁定")
        return CheckItem("HDMI RX", "正常", "plugin")
    if re.search(r"\bconnected\b", low) and "disconnected" not in low:
        return CheckItem("HDMI RX", "未检查", "只看到 HPD connected，没有 plugin 时序")
    return CheckItem("HDMI RX", "未检查", "无法识别 HDMI RX 状态")


def _timing_item(text: str) -> CheckItem:
    if not text.strip():
        return CheckItem("subdev 时序", "未检查", "没有读到")
    query, get = _split_timing(text)
    for label, part in (("query", query), ("get", get)):
        width, height = _active_size(part)
        if width and height:
            return CheckItem("subdev 时序", "正常", f"{label} {width}x{height}")
    if _denied(text):
        return CheckItem("subdev 时序", "未检查", "权限不足")
    return CheckItem("subdev 时序", "无信号", "没有读到宽高")


def _i2c_item(path: dict, text: str) -> CheckItem:
    addr = str(path["i2c_detect"]["addr"]).lower()
    if "NO_I2CDETECT" in text or not text.strip():
        return CheckItem("I2C 探测", "未检查", "没有 i2cdetect")
    if re.search(r"Could not open|No such|Error:|Permission denied", text, re.I):
        return CheckItem("I2C 探测", "未检查", text.strip().splitlines()[0][:120])
    cell = _i2c_cell(text, addr)
    if cell in {addr, "uu"}:
        shown = "驱动已占用该地址" if cell == "uu" else f"看到 {addr}"
        return CheckItem("I2C 探测", "正常", shown)
    if cell == "--":
        return CheckItem("I2C 探测", "异常", f"总线上没有 {addr}")
    return CheckItem("I2C 探测", "未检查", "无法解析 i2cdetect 输出")


def _media_item(path: dict, text: str) -> CheckItem:
    keys = [str(item) for item in path["media_keys"]]
    if "NO_MEDIA_CTL" in text:
        return CheckItem("拓扑", "未检查", "没有 media-ctl")
    if not text.strip():
        return CheckItem("拓扑", "未检查", "没有拓扑输出")
    if path.get("media_all"):
        missing = [key for key in keys if key not in text]
        if missing:
            return CheckItem("拓扑", "异常", "缺少 " + "、".join(missing))
        return CheckItem("拓扑", "正常", "关键字都在")
    hit = [key for key in keys if key in text]
    if hit:
        return CheckItem("拓扑", "正常", "命中 " + "、".join(hit[:4]))
    if "media=missing" in text and "fallback=" not in text:
        return CheckItem("拓扑", "异常", "没有 media 节点")
    return CheckItem("拓扑", "异常", "拓扑里没有配置的桥或 CIF")


def _busy_item(busy_text: str, format_text: str) -> tuple[CheckItem, bool]:
    found = []
    seen = set()
    for pid, cmd in re.findall(r"PID=(\d+)\s+CMD=(.*)", busy_text):
        if pid in seen:
            continue
        seen.add(pid)
        found.append(f"PID {pid} {cmd.strip() or '未知进程'}")
    if found:
        return CheckItem("占用", "占用", "；".join(found)), True
    if re.search(r"Device or resource busy|Device busy", format_text, re.I):
        return CheckItem("占用", "占用", "v4l2-ctl 报告设备忙"), True
    if busy_text.strip() == "SKIP":
        return CheckItem("占用", "未检查", "未读取"), False
    return CheckItem("占用", "正常", "空闲"), False


def _timing_size(path: dict, sections, pid: str) -> tuple[int, int]:
    if path.get("subdev"):
        query, get = _split_timing(_section_text(sections, pid, "timings"))
        for part in (query, get):
            width, height = _active_size(part)
            if width and height:
                return width, height
    if path.get("hdmirx"):
        found = re.search(r"Timing:\s*(\d+)x(\d+)", _section_text(sections, pid, "hdmirx"), re.I)
        if found:
            return int(found.group(1)), int(found.group(2))
    if path.get("sysfs"):
        body = _attr_body(_section_text(sections, pid, "sysfs"), "resolution")
        found = re.search(r"(\d+)x(\d+)", body or "")
        if found:
            return int(found.group(1)), int(found.group(2))
    return 0, 0


def _split_timing(text: str) -> tuple[str, str]:
    query = ""
    get = ""
    if "-- query --" in text:
        query = text.split("-- query --", 1)[1]
        if "-- get --" in query:
            query, get = query.split("-- get --", 1)
    elif "-- get --" in text:
        get = text.split("-- get --", 1)[1]
    return query, get


def _active_size(text: str) -> tuple[int, int]:
    width = re.search(r"Active width:\s*(\d+)", text)
    height = re.search(r"Active height:\s*(\d+)", text)
    if not width or not height:
        return 0, 0
    return int(width.group(1)), int(height.group(1))


def _attr_body(text: str, name: str) -> str | None:
    found = re.search(rf"-- attr {re.escape(name)} --\n(.*?)(?=\n-- attr |\Z)", text, re.S)
    if not found:
        return None
    body = found.group(1).strip()
    if body == "MISSING":
        return ""
    return body


def _sysfs_brief(text: str) -> str:
    if "DIR=absent" in text:
        return "目录不存在"
    if "DIR=present" not in text:
        return ""
    parts = []
    for key in ("fwversion", "hdmi_status", "hpd_ctrl", "hpd_ctl", "link_state", "resolution", "pattern"):
        body = _attr_body(text, key)
        if body:
            parts.append(f"{key}={body.splitlines()[0][:60]}")
    return "；".join(parts)


def _hdmi_brief(text: str) -> str:
    lines = []
    for line in text.splitlines():
        if line.startswith("status:") or line.startswith("Timing:") or line.strip() in {"connected", "disconnected"}:
            lines.append(line.strip())
    return "；".join(lines[:3])


def _i2c_cell(text: str, addr_hex: str) -> str:
    addr = int(addr_hex, 16)
    row = f"{addr & 0xF0:02x}:"
    col = addr & 0x0F
    for line in text.splitlines():
        stripped = line.strip().lower()
        if not stripped.startswith(row):
            continue
        cells = stripped.split()[1:]
        if len(cells) <= col:
            return ""
        return cells[col]
    return ""


def _kv(text: str) -> dict[str, str]:
    data = {}
    allowed = {"result", "dev", "name", "expect_dev", "expect_name", "query", "error"}
    for line in text.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key in allowed:
            data[key] = value.strip()
    return data


def _section_text(sections, pid: str, item: str) -> str:
    section = sections.get((pid, item))
    return section.text if section else ""


def _section_line(sections, pid: str, item: str) -> str:
    text = _section_text(sections, pid, item).strip()
    return text.splitlines()[0].strip() if text else ""


def _raw_for(pid: str, sections) -> str:
    chunks = []
    for (sid, item), section in sections.items():
        if sid == pid:
            chunks.append(f"## {item}\n{section.text}")
    return "\n".join(chunks)


def _denied(text: str) -> bool:
    return bool(re.search(r"Permission denied|Operation not permitted|权限不够", text, re.I))


def _self_check_version_sed() -> None:
    import shutil
    import subprocess

    bash = shutil.which("bash")
    if not bash:
        return
    script = "\n".join(_by_version_lines())
    sample = 'NAME=Buildroot\nBY_VERSION="1.0.0.5"\nID=buildroot\n'
    ran = subprocess.run(
        [bash, "-c", script.replace("/etc/os-release", "/dev/stdin")],
        input=sample,
        text=True,
        capture_output=True,
        check=False,
    )
    parsed = parse_markers(ran.stdout)
    got = parsed.get(("common", "version"))
    if got is None or got.text.strip() != "1.0.0.5":
        raise RuntimeError(f"BY_VERSION 提取失败：{ran.stdout!r} {ran.stderr!r}")


def self_check_judge(boards: list[dict]) -> None:
    by_id = {board["id"]: board for board in boards}
    cpc = by_id["rk3588-cpc2602-mvp"]
    paths = {path["id"]: path for path in cpc["paths"]}
    exact = _sections("path_c", {
        "resolve": "result=exact\ndev=/dev/video31\nname=stream_hdmirx\nquery=yes",
        "format": "Width/Height      : 1920/1080\nPixel Format      : 'BGR3'",
        "driver": "Driver name      : rk_hdmirx",
        "busy": "",
        "hdmirx": "status: plugin\nClk-Ch:Lock Ch0:Lock Ch1:Lock Ch2:Lock\nTiming: 1920x1080p60",
    })
    state = _judge_path(paths["path_c"], exact, False)
    if state.status != "正常" or state.timing_w != 1920 or state.fourcc != "BGR3":
        raise RuntimeError(f"Path C 有信号应判正常，实际 {state.status} {state.reasons}")
    unlocked = _sections("path_c", {
        "resolve": "result=exact\ndev=/dev/video31\nname=stream_hdmirx\nquery=yes",
        "format": "Width/Height      : 1920/1080\nPixel Format      : 'BGR3'",
        "driver": "Driver name      : rk_hdmirx",
        "busy": "",
        "hdmirx": "status: plugin\nClk-Ch:Unlock Ch0:Unlock Ch1:Unlock Ch2:Unlock",
    })
    state = _judge_path(paths["path_c"], unlocked, False)
    if state.status != "无信号":
        raise RuntimeError(f"HDMI 全 Unlock 应判无信号，实际 {state.status}")
    shifted = _sections("path_a", {
        "resolve": "result=shifted\ndev=/dev/video3\nname=stream_cif_dvp_id0_0\nquery=yes",
        "format": "Width/Height      : 1920/1080\nPixel Format      : 'UYVY'",
        "driver": "Driver name      : rkcif",
        "busy": "",
        "timings": "-- query --\nActive width: 1920\nActive height: 1080\n-- get --\nfailed",
        "media": "media=/dev/media0\n- entity rkcif-dvp",
    })
    state = _judge_path(paths["path_a"], shifted, False)
    if state.status != "节点号偏移" or state.resolved_dev != "/dev/video3":
        raise RuntimeError(f"节点号偏移判断错误：{state.status} {state.resolved_dev}")
    busy = _sections("path_b", {
        "resolve": "result=exact\ndev=/dev/video11\nname=stream_cif_mipi_id0_2\nquery=yes",
        "format": "Width/Height      : 1920/1080\nPixel Format      : 'RGB3'",
        "driver": "Driver name      : rkcif",
        "busy": "PID=88 CMD=encapp",
        "timings": "-- query --\nActive width: 1280\nActive height: 720",
        "i2c": "     0  1  2  3  4  5  6  7  8  9  a  b  c  d  e  f\n10: -- -- -- -- -- -- -- -- -- -- -- UU -- -- -- --",
        "media": "lt9211",
    })
    state = _judge_path(paths["path_b"], busy, False)
    if state.status != "占用" or not state.busy:
        raise RuntimeError(f"占用判断错误：{state.status}")
    i2c = next(item for item in state.items if item.name == "I2C 探测")
    if i2c.level != "正常":
        raise RuntimeError(f"I2C UU 应视为在位：{i2c.level} {i2c.detail}")
    if state.timing_w != 1280:
        raise RuntimeError("subdev 时序没有被抓图尺寸使用")
    missing = _sections("path_a", {"resolve": "result=missing\nquery=skip", "format": "SKIP", "busy": "SKIP"})
    state = _judge_path(paths["path_a"], missing, False)
    if state.status != "异常" or state.resolved_dev:
        raise RuntimeError(f"缺节点应判异常：{state.status}")
    state = _judge_path(paths["path_a"], {}, True)
    if state.status != "未完成":
        raise RuntimeError("中断的查询应标未完成")
    hg = {path["id"]: path for path in by_id["rk3588-cpc2603-hg"]["paths"]}
    sized = _sections("lt7911", {
        "resolve": "result=exact\ndev=/dev/video0\nname=\nquery=yes",
        "format": "Width/Height      : 2560/1440\nPixel Format      : 'RGB3'",
        "driver": "Driver name      : rkcif",
        "busy": "",
        "timings": "-- query --\nfailed to query\n-- get --\nfailed",
        "sysfs": "DIR=present\n-- attr fwversion --\n1.2\n-- attr hpd_ctrl --\non\n-- attr resolution --\n2560x1440\n",
        "i2c": "40: -- UU -- -- -- -- -- -- -- -- -- -- -- -- -- --",
        "media": "LT7911",
        "proc": "MISSING",
        "dmesg": "",
    })
    state = _judge_path(hg["lt7911"], sized, False)
    if state.timing_w != 2560 or state.status != "无信号":
        raise RuntimeError(f"LT7911 时序失败时应无信号，尺寸仍用 sysfs：{state.status} {state.timing_w}")
    parsed = parse_markers("===BEGIN common model===\nrk3588\n===END common model 0===\n")
    if parsed[("common", "model")].text.strip() != "rk3588" or parsed[("common", "model")].code != 0:
        raise RuntimeError("标记解析失败")
    version_text = "===BEGIN common version===\n1.0.0.5\n===END common version 0===\n"
    judged = judge(cpc, version_text)
    if judged.version != "1.0.0.5":
        raise RuntimeError(f"BY_VERSION 没有读出：{judged.version!r}")
    _self_check_version_sed()


def _sections(pid: str, items: dict[str, str]) -> dict[tuple[str, str], Section]:
    return {(pid, key): Section(value, 0) for key, value in items.items()}


def self_check_shell() -> None:
    """在有 bash 的机器上跑节点对应逻辑。Windows 上没有 bash 时跳过。"""
    import shutil
    import subprocess

    bash = shutil.which("bash")
    if not bash:
        return
    script = _resolve_function() + r"""
run_case() {
  resolved=$(resolve_one "$1" "$2" "$3")
  printf '%s\n' "$resolved"
}
printf '%s\n' 'CASE exact'
run_case "$(printf '%s\n' 'video31 stream_hdmirx')" /dev/video31 stream_hdmirx
printf '%s\n' 'CASE shifted'
run_case "$(printf '%s\n' 'video22 stream_hdmirx')" /dev/video11 stream_hdmirx
printf '%s\n' 'CASE ambiguous'
run_case "$(printf '%s\n' 'video11 stream_hdmirx' 'video22 stream_hdmirx')" /dev/video11 stream_hdmirx
printf '%s\n' 'CASE missing'
run_case "$(printf '%s\n' 'video0 other')" /dev/video31 stream_hdmirx
printf '%s\n' 'CASE number'
run_case "$(printf '%s\n' 'video0 lt7911')" /dev/video0 ''
"""
    done = subprocess.run([bash, "-s"], input=script, text=True, capture_output=True, timeout=10, check=False)
    if done.returncode != 0:
        raise RuntimeError(done.stderr.strip() or "节点对应脚本执行失败")
    text = done.stdout

    def block(name: str) -> str:
        return text.split(f"CASE {name}", 1)[1].split("CASE ", 1)[0]

    exact = block("exact")
    shifted = block("shifted")
    ambiguous = block("ambiguous")
    missing = block("missing")
    number = block("number")
    if "result=exact" not in exact or "dev=/dev/video31" not in exact:
        raise RuntimeError(f"精确匹配失败：{exact}")
    if "result=shifted" not in shifted or "dev=/dev/video22" not in shifted:
        raise RuntimeError(f"节点号偏移匹配失败：{shifted}")
    if "result=ambiguous" not in ambiguous or "query=skip" not in ambiguous:
        raise RuntimeError(f"重名匹配失败：{ambiguous}")
    if "result=missing" not in missing:
        raise RuntimeError(f"缺节点匹配失败：{missing}")
    if "result=exact" not in number or "dev=/dev/video0" not in number:
        raise RuntimeError(f"按设备号匹配失败：{number}")
