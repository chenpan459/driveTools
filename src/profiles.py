"""加载并检查板卡配置。"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ORDER = ["rk3588-cpc2602-mvp", "rk3588-cpc2603-hg", "cce01v2"]
FOURCC_INFO = {
    "UYVY": ("uyvy422", 2),
    "RGB3": ("rgb24", 3),
    "BGR3": ("bgr24", 3),
}
ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
DEV_RE = re.compile(r"^/dev/video[0-9]+$")
SUBDEV_RE = re.compile(r"^/dev/v4l-subdev[0-9]+$")
MEDIA_RE = re.compile(r"^/dev/media[0-9]+$")
SYSFS_RE = re.compile(r"^/sys/bus/i2c/devices/[0-9a-fA-F]+-[0-9a-fA-F]+$")
PROC_RE = re.compile(r"^/proc/rkcif[\w.-]*$")
NAME_RE = re.compile(r"^[A-Za-z0-9_.: -]*$")
ATTR_RE = re.compile(r"^[A-Za-z0-9_]+$")
ADDR_RE = re.compile(r"^[0-9a-f]{2}$")


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def profiles_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", app_dir())) / "profiles"
    return app_dir() / "profiles"


def load_profiles() -> list[dict]:
    folder = profiles_dir()
    found = {path.stem: path for path in folder.glob("*.json")}
    missing = [name for name in ORDER if name not in found]
    if missing:
        raise FileNotFoundError(f"缺少板卡配置：{', '.join(missing)}")
    boards = []
    for name in ORDER:
        data = json.loads(found[name].read_text(encoding="utf-8"))
        errors = validate_board(data)
        if errors:
            raise ValueError(f"{name}: " + "；".join(errors))
        boards.append(data)
    return boards


def validate_board(data: dict) -> list[str]:
    errors = []
    if data.get("id") not in ORDER:
        errors.append("id 不在已知板卡列表")
    if not str(data.get("title") or "").strip():
        errors.append("缺少 title")
    hints = data.get("model_hints")
    if not isinstance(hints, list) or not hints:
        errors.append("缺少 model_hints")
    paths = data.get("paths")
    if not isinstance(paths, list) or not paths:
        errors.append("缺少 paths")
        return errors
    seen = set()
    for path in paths:
        errors.extend(_validate_path(path, seen))
    return errors


def _validate_path(path: dict, seen: set[str]) -> list[str]:
    errors = []
    pid = path.get("id")
    label = str(pid or "?")
    if not isinstance(pid, str) or not ID_RE.match(pid):
        errors.append(f"{label} 的 id 不合法")
    elif pid in seen:
        errors.append(f"{label} 重复")
    else:
        seen.add(pid)
    if not str(path.get("title") or "").strip():
        errors.append(f"{label} 缺少 title")
    if not str(path.get("summary") or "").strip():
        errors.append(f"{label} 缺少 summary")
    video = path.get("video") or {}
    dev = str(video.get("dev") or "")
    name = str(video.get("name") or "")
    if not DEV_RE.match(dev):
        errors.append(f"{label} 的 video.dev 不合法")
    if not NAME_RE.match(name):
        errors.append(f"{label} 的 video.name 含有不能放进脚本的字符")
    fourcc = path.get("fourcc")
    info = FOURCC_INFO.get(fourcc)
    if info is None:
        errors.append(f"{label} 的 fourcc 不受支持")
    else:
        pix, bpp = info
        if path.get("grab_pix_fmt") != pix or path.get("grab_bpp") != bpp:
            errors.append(f"{label} 的 grab_pix_fmt / grab_bpp 与 {fourcc} 不一致")
    sub = path.get("subdev")
    if sub is not None:
        if not isinstance(sub, dict) or not SUBDEV_RE.match(str(sub.get("dev") or "")):
            errors.append(f"{label} 的 subdev 不合法")
        elif not NAME_RE.match(str(sub.get("name") or "")):
            errors.append(f"{label} 的 subdev.name 不合法")
    media = str(path.get("media") or "")
    if media and not MEDIA_RE.match(media):
        errors.append(f"{label} 的 media 不合法")
    if not isinstance(path.get("media_keys"), list):
        errors.append(f"{label} 缺少 media_keys")
    if not isinstance(path.get("media_all"), bool):
        errors.append(f"{label} 缺少 media_all")
    sysfs = path.get("sysfs")
    if sysfs is not None:
        if not isinstance(sysfs, dict) or not SYSFS_RE.match(str(sysfs.get("dir") or "")):
            errors.append(f"{label} 的 sysfs.dir 不合法")
        attrs = sysfs.get("attrs") if isinstance(sysfs, dict) else None
        if not isinstance(attrs, list) or not attrs or any(not ATTR_RE.match(str(item)) for item in attrs):
            errors.append(f"{label} 的 sysfs.attrs 不合法")
    i2c = path.get("i2c_detect")
    if i2c is not None:
        bus = i2c.get("bus") if isinstance(i2c, dict) else None
        addr = str(i2c.get("addr") or "") if isinstance(i2c, dict) else ""
        if not isinstance(bus, int) or not 0 <= bus <= 20 or not ADDR_RE.match(addr):
            errors.append(f"{label} 的 i2c_detect 不合法")
    if not isinstance(path.get("hdmirx"), bool):
        errors.append(f"{label} 缺少 hdmirx")
    proc = path.get("proc")
    if not isinstance(proc, list) or any(not PROC_RE.match(str(item)) for item in proc):
        errors.append(f"{label} 的 proc 不合法")
    keys = path.get("dmesg_keys")
    if not isinstance(keys, list):
        errors.append(f"{label} 缺少 dmesg_keys")
    return errors
