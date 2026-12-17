"""SSH 连接、指纹确认、执行脚本和取回抓图文件。"""

from __future__ import annotations

import base64
import hashlib
import re
import socket
import threading
import time

import paramiko

SAFE_REMOTE = re.compile(r"^/tmp/vcheck_[a-z0-9_]+\.(raw|png)$")
CONNECT_TIMEOUT = 60
KEEPALIVE_SECONDS = 15


class SshError(Exception):
    pass


class FingerprintMismatch(SshError):
    def __init__(self, saved: str, current: str):
        self.saved = saved
        self.current = current
        super().__init__(
            "主机指纹不一致，已停止。\n"
            f"已保存：{saved}\n"
            f"本次：{current}\n"
            "若确认这台机器更换过系统，先从主机簿删除这一条，再重新连接。"
        )


def explain(exc: Exception) -> str:
    if isinstance(exc, SshError):
        return str(exc)
    if isinstance(exc, paramiko.AuthenticationException):
        return "登录失败，请检查用户名、密码或密钥"
    if isinstance(exc, paramiko.BadHostKeyException):
        return "主机指纹不一致，已停止"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return f"连接超时（{CONNECT_TIMEOUT} 秒）"
    if isinstance(exc, ConnectionRefusedError):
        return "连接被拒绝"
    if isinstance(exc, socket.gaierror):
        return "地址无法解析"
    text = str(exc).strip() or exc.__class__.__name__
    return f"连接失败：{text}"


def key_fingerprint(key) -> str:
    digest = hashlib.sha256(key.asbytes()).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def _host_name(host: str, port: int) -> str:
    if port == 22:
        return host
    return f"[{host}]:{port}"


def _load_key(path: str, password: str):
    errors = []
    for cls in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey):
        try:
            return cls.from_private_key_file(path, password=password or None)
        except paramiko.PasswordRequiredException as exc:
            raise SshError("密钥需要口令，请把口令填在密码栏") from exc
        except (paramiko.SSHException, OSError) as exc:
            errors.append(exc)
    raise SshError("无法读取密钥文件") from (errors[-1] if errors else None)


class SshSession:
    def __init__(self) -> None:
        self.client: paramiko.SSHClient | None = None
        self.fingerprint = ""
        self.host = ""
        self.port = 22

    def active(self) -> bool:
        if self.client is None:
            return False
        transport = self.client.get_transport()
        return bool(transport and transport.is_active())

    def close(self) -> None:
        client = self.client
        self.client = None
        if client is not None:
            try:
                client.close()
            except Exception:
                pass

    def connect(self, host: str, port: int, user: str, password: str, key_path: str, known: str, ask_accept) -> str:
        """确认指纹后再登录。ask_accept(fingerprint) 在第一次见到该指纹时调用。"""
        self.close()
        key, fingerprint = _peek_key(host, port, CONNECT_TIMEOUT)
        if known and known != fingerprint:
            raise FingerprintMismatch(known, fingerprint)
        if not known and not ask_accept(fingerprint):
            raise SshError("未确认主机指纹，已取消连接")
        pkey = _load_key(key_path, password) if key_path else None
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        client.get_host_keys().add(_host_name(host, port), key.get_name(), key)
        try:
            client.connect(
                hostname=host,
                port=port,
                username=user,
                password=None if pkey else password,
                pkey=pkey,
                timeout=CONNECT_TIMEOUT,
                banner_timeout=CONNECT_TIMEOUT,
                auth_timeout=CONNECT_TIMEOUT,
                look_for_keys=False,
                allow_agent=False,
            )
        except (socket.timeout, TimeoutError) as exc:
            client.close()
            raise SshError(f"{host} 登录超时：{CONNECT_TIMEOUT} 秒内没有完成认证") from exc
        except Exception:
            client.close()
            raise
        transport = client.get_transport()
        if transport is not None:
            transport.set_keepalive(KEEPALIVE_SECONDS)
        self.client = client
        self.fingerprint = fingerprint
        self.host = host
        self.port = port
        return fingerprint

    def run_script(self, script: str, timeout: float, cancel: threading.Event) -> tuple[str, bool, bool]:
        if not self.active():
            raise SshError("连接已断开")
        stdin, stdout, _stderr = self.client.exec_command("sh -s 2>&1", timeout=timeout)
        channel = stdout.channel
        payload = script if script.endswith("\n") else script + "\n"
        stdin.write(payload)
        stdin.flush()
        try:
            stdin.channel.shutdown_write()
        except Exception:
            pass
        channel.settimeout(0.2)
        chunks: list[bytes] = []
        deadline = time.monotonic() + timeout
        timed_out = False
        cancelled = False
        try:
            while True:
                if cancel.is_set():
                    cancelled = True
                    channel.close()
                    break
                if time.monotonic() > deadline:
                    timed_out = True
                    channel.close()
                    break
                try:
                    if channel.recv_ready():
                        data = channel.recv(65536)
                        if not data:
                            break
                        chunks.append(data)
                        continue
                    if channel.exit_status_ready():
                        while channel.recv_ready():
                            data = channel.recv(65536)
                            if not data:
                                break
                            chunks.append(data)
                        break
                except (socket.timeout, TimeoutError):
                    continue
                time.sleep(0.05)
        except Exception:
            # 停止或超时关掉通道时，保留已经读到的标记，让已完成的通路仍能显示。
            if cancel.is_set():
                cancelled = True
            elif time.monotonic() > deadline:
                timed_out = True
            else:
                raise
        text = b"".join(chunks).decode("utf-8", "replace")
        if timed_out:
            text += "\n===LOCAL TIMEOUT===\n"
        if cancelled:
            text += "\n===LOCAL CANCEL===\n"
        return text, timed_out, cancelled

    def get_file(self, remote: str, local) -> None:
        if not SAFE_REMOTE.match(remote):
            raise SshError("拒绝下载非本次抓图文件")
        if not self.active():
            raise SshError("连接已断开")
        local.parent.mkdir(parents=True, exist_ok=True)
        sftp = self.client.open_sftp()
        try:
            sftp.get(remote, str(local))
        finally:
            sftp.close()

    def remove_files(self, paths: list[str]) -> None:
        safe = []
        for path in paths:
            if not SAFE_REMOTE.match(path):
                raise SshError("拒绝删除非本次抓图文件")
            safe.append(path)
        if not safe or not self.active():
            return
        command = "rm -f " + " ".join(safe)
        _stdin, stdout, _stderr = self.client.exec_command(command, timeout=8)
        stdout.read()


def _peek_key(host: str, port: int, timeout: float):
    try:
        sock = socket.create_connection((host, port), timeout)
    except (socket.timeout, TimeoutError) as exc:
        raise SshError(
            f"连接 {host}:{port} 超时：{int(timeout)} 秒内没有响应。"
            "请确认地址正确、设备已开机，并且本机能 ping 通。"
        ) from exc
    except ConnectionRefusedError as exc:
        raise SshError(f"{host}:{port} 拒绝连接，设备上的 SSH 服务可能没有启动") from exc
    except OSError as exc:
        raise SshError(f"连不到 {host}:{port}：{exc.strerror or exc}") from exc
    transport = paramiko.Transport(sock)
    try:
        transport.banner_timeout = timeout
        transport.start_client(timeout=timeout)
        key = transport.get_remote_server_key()
        return key, key_fingerprint(key)
    except (paramiko.SSHException, EOFError, OSError) as exc:
        raise SshError(f"{host}:{port} 端口已连通，但 {int(timeout)} 秒内没有完成 SSH 握手，设备可能正忙或网络卡顿") from exc
    finally:
        transport.close()
