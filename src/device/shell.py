"""交互式 SSH shell。登录规则与查询用的会话相同。"""

from __future__ import annotations

import queue
import re
import socket
import threading

from device.ssh_session import SshSession

_SHELL_ANSI = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b[@-Z\\-_]"
)


def shell_pieces(text: str) -> list[str]:
    """去掉终端颜色码，并把回车、换行和退格拆成单独片段。"""
    cleaned = _SHELL_ANSI.sub("", text).replace("\x7f", "\b")
    return re.findall(r"\r\n|\n|\r|\x08|[^\r\n\x08]+", cleaned)


class ShellSession:
    """保持一条可键盘输入的 shell。"""

    def __init__(self) -> None:
        self.ssh = SshSession()
        self.fingerprint = ""
        self._channel = None
        self._queue: queue.Queue = queue.Queue()
        self._stop = threading.Event()

    def open(self, host: str, port: int, user: str, password: str, key_path: str, known: str, ask_accept) -> str:
        fingerprint = self.ssh.connect(host, port, user, password, key_path, known, ask_accept)
        try:
            channel = self.ssh.client.invoke_shell(term="xterm", width=120, height=40)
        except Exception:
            self.ssh.close()
            raise
        channel.settimeout(0.2)
        self.fingerprint = fingerprint
        self._channel = channel
        self._stop.clear()
        threading.Thread(target=self._read, daemon=True).start()
        return fingerprint

    def _read(self) -> None:
        channel = self._channel
        while channel is not None and not self._stop.is_set():
            try:
                data = channel.recv(65536)
            except (TimeoutError, socket.timeout):
                if self._stop.is_set():
                    return
                if channel.exit_status_ready():
                    self._queue.put(None)
                    return
                continue
            except Exception as exc:
                if self._stop.is_set():
                    return
                self._queue.put(exc)
                return
            if not data:
                self._queue.put(None)
                return
            self._queue.put(data.decode("utf-8", "replace"))

    def send(self, text: str) -> None:
        channel = self._channel
        if channel is None or channel.closed:
            raise RuntimeError("SSH 还没有登录")
        channel.send(text)

    def drain(self) -> list:
        items = []
        while True:
            try:
                items.append(self._queue.get_nowait())
            except queue.Empty:
                return items

    def close(self) -> None:
        self._stop.set()
        channel = self._channel
        self._channel = None
        if channel is not None:
            try:
                channel.close()
            except Exception:
                pass
        self.ssh.close()
