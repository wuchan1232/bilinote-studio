"""Opt-in companion pairing. Config corruption or missing credentials fail closed."""
from __future__ import annotations

from datetime import datetime, timezone
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import tempfile
from threading import RLock

_lock = RLock()
_LAN = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
_TAIL = ipaddress.ip_network("100.64.0.0/10")


def _path():
    if os.getenv("MOBILE_COMPANION_FILE"):
        return Path(os.environ["MOBILE_COMPANION_FILE"])
    from app.utils.path_helper import get_data_dir
    return Path(get_data_dir()) / "mobile_companion.json"


def _validate(cfg):
    if type(cfg["enabled"]) is not bool or not isinstance(cfg["bind_host"], str):
        raise ValueError("启用状态或监听地址无效")
    host, port = cfg["bind_host"], cfg["port"]
    if host:
        try:
            ip = ipaddress.IPv4Address(host)
        except ValueError:
            raise ValueError("请输入本机 IPv4 地址") from None
        if ip.is_multicast or ip.is_reserved:
            raise ValueError("请输入本机 IPv4 地址")
    try:
        from app.core.runtime import get_runtime
        main_port = int(get_runtime().backend_port)
    except (ImportError, AttributeError, OSError, RuntimeError, ValueError, TypeError):
        main_port = None
    if type(port) is not int or not 1024 <= port <= 65535 or port in (8483, main_port):
        raise ValueError("端口须为 1024 至 65535，且不能与主服务冲突")


def read_companion_config() -> dict:
    with _lock:
        empty = dict(enabled=False, token="", bind_host="", port=38490, updated_at="")
        try:
            with _path().open("rb") as stream:
                data = stream.read(4097)
            if len(data) > 4096:
                return empty
            raw = json.loads(data.decode("utf-8"))
            cfg = {key: raw[key] for key in empty}
            _validate(cfg)
            if not re.fullmatch(r"bnm_[0-9a-f]{48}", cfg["token"]):
                return empty
            datetime.fromisoformat(cfg["updated_at"])
            return cfg
        except (KeyError, TypeError, ValueError, OSError, RecursionError):
            return empty


def _save(cfg):
    _validate(cfg)
    cfg["updated_at"] = datetime.now(timezone.utc).isoformat()
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False)
    try:
        with tmp:
            json.dump(cfg, tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return cfg


def update_companion_config(enabled=None, bind_host=None, port=None):
    with _lock:
        cfg = read_companion_config()
        for field, value in (("enabled", enabled), ("bind_host", bind_host), ("port", port)):
            if value is not None:
                cfg[field] = value
        if not cfg["token"]:
            cfg["token"] = "bnm_" + secrets.token_hex(24)
        return _save(cfg)


def rotate_companion_token():
    with _lock:
        return _save(dict(read_companion_config(), token="bnm_" + secrets.token_hex(24)))


def verify_companion_token(token: str) -> bool:
    cfg = read_companion_config()
    return bool(cfg["enabled"] and cfg["token"] and isinstance(token, str)
                and token.isascii() and hmac.compare_digest(token, cfg["token"]))


def _kind(ip):
    if ip in _TAIL:
        return "tailscale"
    if any(ip in network for network in _LAN):
        return "lan"
    return "loopback" if ip.is_loopback else None


def list_local_interfaces() -> list[dict]:
    ips = set()
    try:
        for row in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addr = ipaddress.IPv4Address(row[4][0])
            if _kind(addr) in ("tailscale", "lan"):
                ips.add(addr)
    except (OSError, ValueError):
        pass
    if not ips:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.connect(("8.8.8.8", 80))  # Route lookup only; never send a packet.
                addr = ipaddress.IPv4Address(probe.getsockname()[0])
                if _kind(addr) in ("tailscale", "lan"):
                    ips.add(addr)
        except (OSError, ValueError):
            pass
    return [dict(ip=str(ip), kind=_kind(ip), label=f"{_kind(ip)} · {ip}")
            for ip in sorted(ips or {ipaddress.IPv4Address("127.0.0.1")})]


def build_pairing_urls(cfg: dict) -> list[dict]:
    if not cfg["enabled"] or not cfg["token"]:
        return []
    _validate(cfg)
    host = cfg["bind_host"]
    if host in ("", "0.0.0.0"):
        rows = list_local_interfaces()
    else:
        kind = _kind(ipaddress.IPv4Address(host))
        rows = [dict(ip=host, kind=kind, label=host)] if kind else []
    result = []
    for row in rows:
        base = "http://{}:{}".format(row["ip"], cfg["port"])
        result.append(dict(row, api_base=base, url=base + "/mobile.html#token=" + cfg["token"]))
    return result
