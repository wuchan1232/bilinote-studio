"""Local pairing state. Read on each authorization so revocation is immediate."""
from __future__ import annotations

import hmac
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
from datetime import datetime, timezone
from threading import RLock

_lock = RLock()
_PREFIX = "chrome-extension://"


def _path():
    override = os.getenv("EXTENSION_PAIRING_FILE")
    if override:
        return Path(override)
    from app.utils.path_helper import get_data_dir
    return Path(get_data_dir()) / "extension_pairing.json"


def generate_extension_token():
    return f"bne_{secrets.token_hex(24)}"


def _ids(values):
    if not isinstance(values, list) or len(values) > 5:
        raise ValueError("最多允许 5 个扩展 ID")
    result = []
    for raw in values:
        if not isinstance(raw, str) or len(raw) > 100:
            raise ValueError("扩展 ID 无效")
        key = raw.strip().lower().removeprefix(_PREFIX)
        if not re.fullmatch("[a-p]{32}", key):
            raise ValueError("扩展 ID 须为 32 位 a-p 字母")
        if key not in result:
            result.append(key)
    return result


def read_pairing_config():
    with _lock:
        empty = dict(enabled=False, token="", allowed_extension_ids=[], updated_at="")
        try:
            with _path().open("rb") as stream:
                blob = stream.read(4097)
            if len(blob) > 4096:
                return empty
            cfg = json.loads(blob.decode("utf-8"))
            if (not isinstance(cfg, dict) or type(cfg.get("enabled")) is not bool
                    or not re.fullmatch("bne_[0-9a-f]{48}", cfg["token"])
                    or not isinstance(cfg["updated_at"], str) or len(cfg["updated_at"]) > 64):
                return empty
            datetime.fromisoformat(cfg["updated_at"])
            return dict(enabled=cfg["enabled"], token=cfg["token"],
                        allowed_extension_ids=_ids(cfg["allowed_extension_ids"]),
                        updated_at=cfg["updated_at"])
        except (KeyError, ValueError, TypeError, OSError, RecursionError):
            return empty


def _save(cfg):
    cfg["updated_at"] = datetime.now(timezone.utc).isoformat()
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        name = tmp.name
        try:
            json.dump(cfg, tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            os.replace(name, path)
        finally:
            tmp.close()
            Path(name).unlink(missing_ok=True)
    return cfg


def update_pairing_config(enabled=None, allowed_extension_ids=None):
    with _lock:
        cfg = read_pairing_config()
        if enabled is not None:
            if type(enabled) is not bool:
                raise ValueError("enabled 须为布尔值")
            cfg["enabled"] = enabled
        if allowed_extension_ids is not None:
            cfg["allowed_extension_ids"] = _ids(allowed_extension_ids)
        if not cfg["token"]:
            cfg["token"] = generate_extension_token()
        return _save(cfg)


def rotate_pairing_token():
    with _lock:
        return _save(dict(read_pairing_config(), token=generate_extension_token()))


def _allowed(cfg, origin):
    return cfg["enabled"] and any(origin == _PREFIX + key for key in cfg["allowed_extension_ids"])


def is_allowed_extension_origin(origin: str) -> bool:
    return _allowed(read_pairing_config(), origin)


def verify_extension_token(token: str, origin: str = "") -> bool:
    cfg = read_pairing_config()
    return bool(cfg["enabled"] and cfg["token"] and isinstance(token, str)
                and token.isascii() and hmac.compare_digest(token, cfg["token"])
                and (origin == "" or _allowed(cfg, origin)))
