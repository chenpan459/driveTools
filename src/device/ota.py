"""把本机镜像推到板子的 /userdata/update.img，确认后再执行 update ota。

弱网下的传输：
- 按窗口发送，每 WINDOW_BYTES 等板子确认一次，进度和续传点都以板子已确认的字节为准。
- 一段时间没有任何进展就直接关掉底层 socket。只关 SFTP 通道不行：通道关闭要发消息，
  发送缓冲满时这条消息同样发不出去，会一起卡住。
- 断开后由调用方重连，从板上已有的字节数续传，最后比对 md5。
"""

from __future__ import annotations

import hashlib
import re
import socket
import threading
import time
from pathlib import Path

from device.ssh_session import SshError

REMOTE_UPDATE = "/userdata/update.img"
LIST_SCRIPT = "ls -lh /userdata/update.img; echo EXIT:$?\n"
MD5_SCRIPT = "md5sum /userdata/update.img 2>&1\n"
DF_SCRIPT = "df -k /userdata 2>&1\n"
OTA_SCRIPT = "update ota\n"
STALL_DEFAULT = 45
RETRY_DEFAULT = 10
BACKOFF = (3, 5, 10, 20, 30)
CHUNK = 32768
WINDOW_BYTES = 1024 * 1024
IDLE_NOTICE = 5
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
    """网络卡住或连接断开，可以重连后续传。done 是板子已确认的字节数。"""

    def __init__(self, message: str, done: int):
        super().__init__(message)
        self.done = done


def human(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f}{unit}" if unit == "B" else f"{size:.1f}{unit}"
        size /= 1024
    return f"{size:.1f}GB"


def push_update(session, local: Path, progress, cancel, offset: int = 0, stall: int = STALL_DEFAULT) -> int:
    """从 offset 开始把镜像写到板上，返回板上的字节数。

    progress(text, percent) 会在进度变化和长时间无进展时调用。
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
    transport = session.client.get_transport()
    sftp = session.client.open_sftp()
    sftp.get_channel().settimeout(stall)
    state = {
        "done": offset, "beat": time.monotonic(), "stalled": False, "finished": False,
        "speed": 0.0, "samples": [(time.monotonic(), offset)],
    }
    tail = "（续传）" if offset else ""

    def text(extra: str = "") -> tuple[str, int]:
        percent = state["done"] * 100 // total_size
        speed = f"  {human(state['speed'])}/s" if state["speed"] else ""
        body = f"{percent}%  {human(state['done'])}/{human(total_size)}{speed}{tail}{extra}"
        return body, percent

    def confirmed(count: int) -> None:
        now = time.monotonic()
        state["done"] = count
        state["beat"] = now
        samples = state["samples"]
        samples.append((now, count))
        while len(samples) > 2 and now - samples[0][0] > 8:
            samples.pop(0)
        span = samples[-1][0] - samples[0][0]
        if span > 0.5:
            state["speed"] = (samples[-1][1] - samples[0][1]) / span
        progress(*text())

    def idle(seconds: int) -> None:
        progress(*text(f"  已 {seconds} 秒没有进展，{max(0, stall - seconds)} 秒后断开重连"))

    watcher = threading.Thread(target=_watch, args=(state, transport, cancel, stall, idle), daemon=True)
    watcher.start()
    try:
        progress(*text())
        mode = "r+b" if offset else "wb"
        with source.open("rb") as reader, sftp.open(REMOTE_UPDATE, mode) as writer:
            writer.set_pipelined(True)
            if offset:
                reader.seek(offset)
                writer.seek(offset)
            sent = offset
            sizes: list[int] = []
            acked = {"bytes": offset}

            def one_acked() -> None:
                acked["bytes"] += sizes.pop(0) if sizes else 0
                state["done"] = acked["bytes"]
                state["beat"] = time.monotonic()

            while True:
                if cancel.is_set():
                    raise SshError("已停止")
                chunk = reader.read(CHUNK)
                if not chunk:
                    break
                writer.write(chunk)
                state["beat"] = time.monotonic()
                sent += len(chunk)
                sizes.append(len(chunk))
                if sent - acked["bytes"] >= WINDOW_BYTES:
                    _drain(sftp, writer, one_acked)
                    confirmed(acked["bytes"])
            _drain(sftp, writer, one_acked)
            confirmed(sent)
        state["beat"] = time.monotonic()
        size_now = sftp.stat(REMOTE_UPDATE).st_size
    except Exception as exc:
        if cancel.is_set():
            raise SshError("已停止") from exc
        raise _classify(exc, state, total_size, stall) from exc
    finally:
        state["finished"] = True
        try:
            sftp.close()
        except Exception:
            pass
    if size_now != total_size:
        raise SshError(f"大小不一致：本机 {total_size}，板上 {size_now}")
    return size_now


def _drain(sftp, writer, acked) -> None:
    """等前面发出的写请求全部被板子确认。每确认一个请求调用一次 acked。"""
    reqs = getattr(writer, "_reqs", None)
    if reqs is None:
        writer.flush()
        return
    while reqs:
        req = reqs.popleft()
        kind, _msg = sftp._read_response(req)
        if kind is not None and kind != 101:
            raise OSError(f"板上返回异常应答 {kind}")
        acked()


def _classify(exc: Exception, state: dict, total: int, stall: int) -> SshError:
    where = f"停在 {human(state['done'])}/{human(total)}（{state['done'] * 100 // total}%）"
    if isinstance(exc, SshError):
        return exc
    if state["stalled"] or isinstance(exc, (socket.timeout, TimeoutError)):
        return PushStalled(f"网络卡住：{stall} 秒没有收到板子回应，{where}", state["done"])
    message = str(exc).strip() or exc.__class__.__name__
    lower = message.lower()
    if "no space" in lower or getattr(exc, "errno", None) == 28:
        return SshError(f"板上空间不足，{where}")
    if "permission" in lower:
        return SshError(f"没有写入 {REMOTE_UPDATE} 的权限")
    if isinstance(exc, (EOFError, ConnectionError)) or "dropped" in lower or "closed" in lower or "eof" in lower:
        return PushStalled(f"连接断开：{message}，{where}", state["done"])
    if isinstance(exc, OSError) and message == "Failure":
        return SshError(f"板上写入失败（SFTP Failure），常见原因是空间不足，{where}")
    return PushStalled(f"推送中断：{exc.__class__.__name__} {message}，{where}", state["done"])


def _watch(state: dict, transport, cancel, stall: int, idle) -> None:
    noticed = 0
    while not state["finished"]:
        time.sleep(1)
        if state["finished"]:
            return
        waited = int(time.monotonic() - state["beat"])
        if cancel.is_set() or waited >= stall:
            state["stalled"] = not cancel.is_set()
            _kill(transport)
            return
        if waited >= IDLE_NOTICE and waited != noticed:
            noticed = waited
            idle(waited)


def _kill(transport) -> None:
    if transport is None:
        return
    sock = getattr(transport, "sock", None)
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except Exception:
        pass
    packetizer = getattr(transport, "packetizer", None)
    try:
        packetizer.close()
    except Exception:
        pass


def free_space(session, cancel) -> int | None:
    """/userdata 可用字节数，读不到时返回 None。"""
    text, timed_out, cancelled = session.run_script(DF_SCRIPT, 15, cancel)
    if cancelled:
        raise SshError("已停止")
    if timed_out:
        return None
    return _df_avail(text)


def _df_avail(text: str) -> int | None:
    rows = [line.split() for line in text.splitlines() if line.strip()]
    for parts in reversed(rows):
        numbers = [item for item in parts if item.isdigit()]
        if len(numbers) >= 3:
            return int(numbers[2]) * 1024
    return None


def remote_size(session, stall: int = STALL_DEFAULT) -> int:
    """板上 update.img 当前的字节数，不存在时返回 0。"""
    sftp = session.client.open_sftp()
    try:
        sftp.get_channel().settimeout(stall)
        return sftp.stat(REMOTE_UPDATE).st_size or 0
    except OSError:
        return 0
    finally:
        sftp.close()


def check_space(session, local: Path, offset: int, cancel) -> str:
    """推送前确认 /userdata 放得下，返回一行说明。"""
    total = Path(local).stat().st_size
    avail = free_space(session, cancel)
    if avail is None:
        return "没有读到 /userdata 剩余空间，继续推送"
    existing = remote_size(session)
    need = total - offset if offset else total - existing
    if need > avail:
        raise SshError(
            f"板上空间不足：/userdata 剩余 {human(avail)}，还需要 {human(max(0, need))}"
            f"（镜像 {human(total)}，板上已有 update.img {human(existing)}）"
        )
    return f"/userdata 剩余 {human(avail)}，镜像 {human(total)}"


def resume_point(session, local: Path, cancel, stall: int = STALL_DEFAULT) -> tuple[int, str]:
    """板上已有的半截 update.img 和本机镜像开头一致时，返回可以续传的位置。"""
    total = Path(local).stat().st_size
    size = remote_size(session, stall)
    if size <= 0 or size >= total:
        return 0, ""
    text, timed_out, cancelled = session.run_script(_prefix_script(size), MD5_TIMEOUT, cancel)
    if cancelled:
        raise SshError("已停止")
    got = "" if timed_out else _md5_from(text.replace("  -", f"  {REMOTE_UPDATE}"))
    if not got:
        return 0, f"板上已有 {human(size)} 的 update.img，无法校验，从头推送"
    if got != local_md5(Path(local), cancel, size):
        return 0, f"板上已有 {human(size)} 的 update.img 与本机镜像不同，从头推送"
    return size, f"板上已有本镜像的前 {human(size)}，从断点续传"


def _prefix_script(size: int) -> str:
    return f"head -c {int(size)} {REMOTE_UPDATE} | md5sum 2>&1\n"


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
        raise Md5Mismatch("md5 不一致，镜像在传输中损坏\n" + "\n".join(lines))
    lines.append("md5 一致")
    return "\n".join(lines)


class Md5Mismatch(SshError):
    pass


def local_md5(path: Path, cancel, limit: int | None = None) -> str:
    digest = hashlib.md5()
    left = limit
    with path.open("rb") as reader:
        while left is None or left > 0:
            if cancel.is_set():
                raise SshError("已停止")
            want = 1024 * 1024 if left is None else min(1024 * 1024, left)
            chunk = reader.read(want)
            if not chunk:
                break
            digest.update(chunk)
            if left is not None:
                left -= len(chunk)
    return digest.hexdigest()


def _md5_from(text: str) -> str:
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == REMOTE_UPDATE and re.fullmatch(r"[0-9a-f]{32}", parts[0]):
            return parts[0]
    return ""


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
    for script in (MD5_SCRIPT, DF_SCRIPT, _prefix_script(1024)):
        if ">" in script.replace("2>&1", ""):
            raise RuntimeError("校验命令不应写文件")
    md5_line = "0123456789abcdef0123456789abcdef  /userdata/update.img\n"
    if _md5_from(md5_line) != "0123456789abcdef0123456789abcdef" or _md5_from("md5sum: not found\n"):
        raise RuntimeError("md5 解析错误")
    df = "Filesystem     1K-blocks    Used Available Use% Mounted on\n/dev/mmcblk0p8  10240000 2048000   8192000  20% /userdata\n"
    if _df_avail(df) != 8192000 * 1024 or _df_avail("df: not found") is not None:
        raise RuntimeError("df 解析错误")
    sample = "-rw-r--r-- 1 root root 512M Dec 5 11:00 /userdata/update.img\nEXIT:0\n"
    empty = "-rw-r--r-- 1 root root 0 Dec 5 11:00 /userdata/update.img\nEXIT:0\n"
    missing = "ls: cannot access '/userdata/update.img': No such file or directory\nEXIT:2\n"
    if not listing_ok(sample) or listing_ok(empty) or listing_ok(missing):
        raise RuntimeError("升级包确认判断错误")
