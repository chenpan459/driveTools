"""主机簿。只保存地址、端口、用户、板卡、密钥路径和指纹，不保存密码。"""

from __future__ import annotations

import json
from pathlib import Path


def load_hosts(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    hosts = []
    for item in data.get("hosts") or []:
        if not isinstance(item, dict) or not str(item.get("host") or "").strip():
            continue
        try:
            port = int(item.get("port") or 22)
        except (TypeError, ValueError):
            port = 22
        hosts.append({
            "host": str(item.get("host")).strip(),
            "port": port,
            "user": str(item.get("user") or "root"),
            "board": str(item.get("board") or ""),
            "key_path": str(item.get("key_path") or ""),
            "fingerprint": str(item.get("fingerprint") or ""),
        })
    return hosts


def save_hosts(path: Path, hosts: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"hosts": hosts}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def find_host(hosts: list[dict], host: str, port: int) -> dict | None:
    for item in hosts:
        if item["host"] == host and int(item["port"]) == port:
            return item
    return None
