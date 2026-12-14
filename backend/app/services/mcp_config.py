"""Desktop MCP policy persistence with opt-in video note enqueue."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock

_lock = RLock()


def _path() -> Path:
    if override := os.environ.get("MCP_CONFIG_FILE"):
        return Path(override)
    from app.utils.path_helper import get_data_dir
    return Path(get_data_dir()) / "mcp_config.json"


def read_mcp_config() -> dict:
    with _lock:
        try:
            with _path().open("rb") as stream:
                raw = stream.read(4097)
            if len(raw) <= 4096:
                cfg = json.loads(raw.decode("utf-8"))
                if (isinstance(cfg, dict) and set(cfg) == {"allow_enqueue", "updated_at"}
                        and type(cfg["allow_enqueue"]) is bool
                        and isinstance(cfg["updated_at"], str) and len(cfg["updated_at"]) <= 64):
                    datetime.fromisoformat(cfg["updated_at"])
                    return {"allow_enqueue": cfg["allow_enqueue"], "updated_at": cfg["updated_at"]}
        except (OSError, ValueError, RecursionError, TypeError):
            pass
        return {"allow_enqueue": False, "updated_at": ""}


def update_mcp_config(*, allow_enqueue: bool | None = None) -> dict:
    with _lock:
        if allow_enqueue is None:
            return read_mcp_config()
        if type(allow_enqueue) is not bool:
            raise ValueError("allow_enqueue 必须是布尔值")
        result = dict(allow_enqueue=allow_enqueue, updated_at=datetime.now(timezone.utc).isoformat())
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8")
        try:
            with tmp:
                json.dump(result, tmp, ensure_ascii=False)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        return result


def build_client_config_snippet() -> dict:
    """Only for the authenticated desktop settings page, never an MCP tool."""
    from app.core.runtime import get_runtime
    return {"mcpServers": {"bilinote-studio": {
        "command": sys.executable,
        "args": ["--mcp"] if getattr(sys, "frozen", False) else ["-m", "app.mcp_server"],
        "env": {"BILINOTE_DATA_ROOT": str(get_runtime().base_dir)},
    }}}
