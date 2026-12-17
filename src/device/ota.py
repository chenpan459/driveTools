"""把本机镜像推到板子的 /userdata/update.img，确认后再执行 update ota。"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from pathlib import Path

from device.ssh_session import SshError

REMOTE_UPDATE = "/userdata/update.img"
LIST_SCRIPT = "ls -lh /userdata/update.img; echo EXIT:$?\n"
MD5_SCRIPT = "md5sum /userdata/update.img 2>&1\n"
OTA_SCRIPT = "update ota\n"
STALL_SECONDS = 60
PUSH_RETRIES = 3
CHUNK = 32768
MD5_TIMEOUT = 180


def listing_ok(text: str) -> bool:
    """ls -lh 打出了非空的 update.img。"""
    exit_ok = "EXIT:0" in text
    for line in text.splitlines():
        if "update.img" not in line or line.startswith("EXIT:"):
            continue
        parts = line.split()
        if len(parts) >= 5 and parts[0].startswith("-") and parts[4] not in {"0", "0B"}:
            return exit_ok or "EXIT:" not in text
    return False


class PushStalled(SshError):
    """网络卡住或连接断开。done 是本次已写出的字节数，可用于续传。"""

    def __init__(self, message: str, done: int):
        super().__init__(message)
        self.done = done


def push_update(session, local: Path, progress, cancel, offset: int = 0) -> int:
    """从 offset 开始把镜像写到板上，返回写完后的字节数。

    STALL_SECONDS 内没有任何进展时断开这条 SFTP 通道并抛 PushStalled，不再无限等待。
    """
    source = Path(local)
    if not source.is_file():
        raise SshError("请选择升级包")
    if not session.active():
        raise SshError("连接已断开")
    total_size = source.stat().st_size
    if total_size <= 0:
        raise SshError("升级包是空文件")
    offset = max(0, min(offset, total_size))
    sftp = session.client.open_sftp()
    channel = sftp.get_channel()
    channel.settimeout(STALL_SECONDS)
    state = {"done": offset, "beat": time.monotonic(), "stalled": False, "finished": False}
    watcher = threading.Thread(target=_watch, args=(state, channel, cancel), daemon=True)
    watcher.start()
    last = -1

    def report() -> None:
        nonlocal last
        percent = state["done"] * 100 // total_size
        if percent != last:
            last = percent
            tail = "（续传）" if offset else ""
            progress(f"正在推送 {source.name} → {REMOTE_UPDATE}  {percent}%{tail}", percent)

    try:
        report()
        mode = "r+b" if offset else "wb"
        with source.open("rb") as reader, sftp.open(REMOTE_UPDATE, mode) as writer:
            writer.set_pipelined(True)
            if offset:
                reader.seek(offset)
                writer.seek(offset)
            while True:
                if cancel.is_set():
                    raise SshError("已停止")
                chunk = reader.read(CHUNK)
                if not chunk:
                    break
                writer.write(chunk)
                state["done"] += len(chunk)
                state["beat"] = time.monotonic()
                report()
        state["beat"] = time.monotonic()
        remote_size = sftp.stat(REMOTE_UPDATE).st_size
    except SshError:
        if state["stalled"]:
            raise PushStalled(_stall_text(), state["done"])
        raise
    except Exception as exc:
        if cancel.is_set():
            raise SshError("已停止") from exc
        raise PushStalled(_stall_text() if state["stalled"] else f"推送中断：{exc}", state["done"]) from exc
    finally:
        state["finished"] = True
        try:
            sftp.close()
        except Exception:
            pass
    if remote_size != total_size:
        raise SshError(f"大小不一致：本机 {total_size}，板上 {remote_size}")
    return remote_size


def remote_size(session) -> int:
    """板上 update.img 当前的字节数，不存在时返回 0。"""
    sftp = session.client.open_sftp()
    try:
        sftp.get_channel().settimeout(STALL_SECONDS)
        return sftp.stat(REMOTE_UPDATE).st_size or 0
    except OSError:
        return 0
    finally:
        sftp.close()


def verify_update(session, local: Path, cancel) -> str:
    """ls -lh 确认文件在，再比对 md5。返回给用户看的结果。"""
    listing = _listing(session, cancel)
    if not listing_ok(listing):
        raise SshError("推送后没有在板上看到 /userdata/update.img\n" + listing.strip())
    expect = local_md5(Path(local), cancel)
    text, timed_out, cancelled = session.run_script(MD5_SCRIPT, MD5_TIMEOUT, cancel)
    if cancelled:
        raise SshError("已停止")
    lines = [listing.strip(), f"本机 md5：{expect}"]
    if timed_out:
        raise SshError("板上计算 md5 超时\n" + "\n".join(lines))
    got = _md5_from(text)
    if not got:
        lines.append("板上没有 md5sum，只按文件大小确认。")
        return "\n".join(lines)
    lines.append(f"板上 md5：{got}")
    if got != expect:
        raise SshError("md5 不一致，镜像在传输中损坏，请重新推送\n" + "\n".join(lines))
    lines.append("md5 一致")
    return "\n".join(lines)


def local_md5(path: Path, cancel) -> str:
    digest = hashlib.md5()
    with path.open("rb") as reader:
        while True:
            if cancel.is_set():
                raise SshError("已停止")
            chunk = reader.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _md5_from(text: str) -> str:
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == REMOTE_UPDATE and re.fullmatch(r"[0-9a-f]{32}", parts[0]):
            return parts[0]
    return ""


def _watch(state: dict, channel, cancel) -> None:
    while not state["finished"]:
        time.sleep(1)
        if state["finished"]:
            return
        if cancel.is_set() or time.monotonic() - state["beat"] > STALL_SECONDS:
            state["stalled"] = not cancel.is_set()
            try:
                channel.close()
            except Exception:
                pass
            return


def _stall_text() -> str:
    return f"网络卡住，{STALL_SECONDS} 秒没有进展"


def run_ota(session, cancel) -> str:
    """再次确认镜像在，然后执行 update ota。"""
    listing = _listing(session, cancel)
    if cancel.is_set():
        raise SshError("已停止")
    if not listing_ok(listing):
        raise SshError("板上没有可用的 /userdata/update.img，请先推送\n" + listing.strip())
    text, timed_out, cancelled = session.run_script(OTA_SCRIPT, 30, cancel)
    lines = ["板上文件：", listing.strip(), "", "update ota：", text.strip()]
    if cancelled:
        lines.append("已停止")
    elif timed_out:
        lines.append("命令仍在执行，已停止等待输出。设备升级时连接可能会断开。")
    else:
        lines.append("update ota 已返回。设备若开始升级，连接可能会断开。")
    return "\n".join(lines).strip() + "\n"


def _listing(session, cancel) -> str:
    text, timed_out, cancelled = session.run_script(LIST_SCRIPT, 15, cancel)
    if cancelled:
        raise SshError("已停止")
    if timed_out:
        raise SshError("查看 /userdata/update.img 超时")
    return text


def self_check_ota() -> None:
    if REMOTE_UPDATE != "/userdata/update.img":
        raise RuntimeError("升级路径被改动")
    if "update ota" not in OTA_SCRIPT or ">" in OTA_SCRIPT or LIST_SCRIPT.count("update.img") != 1:
        raise RuntimeError("升级命令不正确")
    if ">" in MD5_SCRIPT.replace("2>&1", "") or not MD5_SCRIPT.startswith("md5sum "):
        raise RuntimeError("md5 校验命令不正确")
    md5_line = "0123456789abcdef0123456789abcdef  /userdata/update.img\n"
    if _md5_from(md5_line) != "0123456789abcdef0123456789abcdef" or _md5_from("md5sum: not found\n"):
        raise RuntimeError("md5 解析错误")
    sample = "-rw-r--r-- 1 root root 512M Dec 5 11:00 /userdata/update.img\nEXIT:0\n"
    empty = "-rw-r--r-- 1 root root 0 Dec 5 11:00 /userdata/update.img\nEXIT:0\n"
    missing = "ls: cannot access '/userdata/update.img': No such file or directory\nEXIT:2\n"
    if not listing_ok(sample) or listing_ok(empty) or listing_ok(missing):
        raise RuntimeError("升级包确认判断错误")
