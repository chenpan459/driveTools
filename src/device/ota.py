"""把本机镜像推到板子的 /userdata/update.img，确认后再执行 update ota。"""

from __future__ import annotations

from pathlib import Path

from device.ssh_session import SshError

REMOTE_UPDATE = "/userdata/update.img"
LIST_SCRIPT = "ls -lh /userdata/update.img; echo EXIT:$?\n"
OTA_SCRIPT = "update ota\n"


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


def push_update(session, local: Path, progress, cancel) -> str:
    """上传后执行 ls -lh，返回板上的文件列表。"""
    source = Path(local)
    if not source.is_file():
        raise SshError("请选择升级包")
    if not session.active():
        raise SshError("连接已断开")
    total_size = source.stat().st_size
    if total_size <= 0:
        raise SshError("升级包是空文件")
    sftp = session.client.open_sftp()
    try:
        def tick(done: int, total: int) -> None:
            if cancel.is_set():
                raise SshError("已停止")
            size = total or total_size
            if size:
                progress(f"正在推送 {source.name} → {REMOTE_UPDATE}  {done * 100 // size}%")
            else:
                progress(f"正在推送 {source.name}")

        sftp.put(str(source), REMOTE_UPDATE, callback=tick)
        remote_size = sftp.stat(REMOTE_UPDATE).st_size
    finally:
        sftp.close()
    if remote_size != total_size:
        raise SshError(f"大小不一致：本机 {total_size}，板上 {remote_size}")
    text = _listing(session, cancel)
    if not listing_ok(text):
        raise SshError("推送后没有在板上看到 /userdata/update.img\n" + text.strip())
    return text.strip()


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
    sample = "-rw-r--r-- 1 root root 512M Dec 5 11:00 /userdata/update.img\nEXIT:0\n"
    empty = "-rw-r--r-- 1 root root 0 Dec 5 11:00 /userdata/update.img\nEXIT:0\n"
    missing = "ls: cannot access '/userdata/update.img': No such file or directory\nEXIT:2\n"
    if not listing_ok(sample) or listing_ok(empty) or listing_ok(missing):
        raise RuntimeError("升级包确认判断错误")
