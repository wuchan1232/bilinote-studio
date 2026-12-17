"""Manage Chrome/Edge Native Messaging host manifest, HKCU registry keys, and runtime pointer."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile

from app.native_host import NATIVE_HOST_NAME, OFFICIAL_EXTENSION_ID

CHROME_REG_SUBKEY = rf"Software\Google\Chrome\NativeMessagingHosts\{NATIVE_HOST_NAME}"
EDGE_REG_SUBKEY = rf"Software\Microsoft\Edge\NativeMessagingHosts\{NATIVE_HOST_NAME}"
ALLOWED_ORIGINS = [f"chrome-extension://{OFFICIAL_EXTENSION_ID}/"]


def _data_dir() -> Path:
    override = os.getenv("EXTENSION_PAIRING_FILE", "").strip()
    if override:
        return Path(override).parent
    from app.utils.path_helper import get_data_dir
    return Path(get_data_dir())


def _runtime_pointer_path() -> Path:
    return _data_dir() / "native_runtime.json"


def _native_dir() -> Path:
    return _data_dir() / "native-messaging"


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        name = tmp.name
        try:
            tmp.write(text)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            os.replace(name, path)
        finally:
            tmp.close()
            Path(name).unlink(missing_ok=True)


def write_native_runtime(port: int) -> Path:
    path = _runtime_pointer_path()
    payload = {
        "api_base": f"http://127.0.0.1:{int(port)}",
        "pid": os.getpid(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    _atomic_write_text(path, json.dumps(payload, ensure_ascii=False))
    return path


def clear_native_runtime() -> None:
    path = _runtime_pointer_path()
    try:
        if not path.is_file():
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("pid") == os.getpid():
            path.unlink(missing_ok=True)
    except Exception:
        pass


def build_host_wrapper_script(executable: Path | None = None, main_script: Path | None = None) -> str:
    if getattr(sys, "frozen", False) and main_script is None:
        exe = str((executable or Path(sys.executable)).resolve())
        return f'@echo off\r\nchcp 65001 >nul\r\n"{exe}" --native-host %*\r\n'
    py = str((executable or Path(sys.executable)).resolve())
    script = str((main_script or (Path(__file__).resolve().parents[2] / "main.py")).resolve())
    return f'@echo off\r\nchcp 65001 >nul\r\n"{py}" "{script}" --native-host %*\r\n'


def build_host_manifest(host_path: Path) -> dict:
    return {
        "name": NATIVE_HOST_NAME,
        "description": "BiliNote Studio 浏览器扩展免配直连服务",
        "path": str(host_path.resolve()),
        "type": "stdio",
        "allowed_origins": list(ALLOWED_ORIGINS),
    }


def _read_reg_default(subkey: str) -> str:
    if os.name != "nt":
        return ""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, "")
            return str(value or "").strip()
    except OSError:
        return ""


def _write_reg_default(subkey: str, value: str) -> None:
    if os.name != "nt":
        raise RuntimeError("自动注册仅支持 Windows")
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, value)


def _delete_reg_key(subkey: str) -> None:
    if os.name != "nt":
        return
    import winreg
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, subkey)
    except OSError:
        pass


def _manifest_valid(manifest_path_str: str) -> bool:
    if not manifest_path_str:
        return False
    manifest_path = Path(manifest_path_str)
    if not manifest_path.is_file():
        return False
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if data.get("name") != NATIVE_HOST_NAME or data.get("type") != "stdio":
            return False
        origins = data.get("allowed_origins") or []
        if ALLOWED_ORIGINS[0] not in origins:
            return False
        raw_cmd = str(data.get("path") or "").strip()
        if not raw_cmd:
            return False
        cmd_path = Path(raw_cmd)
        if not cmd_path.is_absolute():
            cmd_path = (manifest_path.parent / cmd_path).resolve()
        return cmd_path.is_file()
    except Exception:
        return False


def get_native_host_status() -> dict:
    supported = os.name == "nt"
    chrome_path = _read_reg_default(CHROME_REG_SUBKEY) if supported else ""
    edge_path = _read_reg_default(EDGE_REG_SUBKEY) if supported else ""
    chrome_ok = _manifest_valid(chrome_path)
    edge_ok = _manifest_valid(edge_path)
    return {
        "supported": supported,
        "registered": chrome_ok or edge_ok,
        "chrome_registered": chrome_ok,
        "edge_registered": edge_ok,
        "manifest_path": chrome_path or edge_path,
        "host_name": NATIVE_HOST_NAME,
        "official_extension_id": OFFICIAL_EXTENSION_ID,
    }


def register_native_host(target_dir: Path | None = None) -> dict:
    if os.name != "nt":
        raise RuntimeError("浏览器原生直连注册仅支持 Windows")
    base_dir = (target_dir or _native_dir()).resolve()
    base_dir.mkdir(parents=True, exist_ok=True)
    wrapper_path = base_dir / "BiliNoteNativeHost.cmd"
    manifest_path = base_dir / f"{NATIVE_HOST_NAME}.json"
    if getattr(sys, "frozen", False):
        # Frozen builds invoke the native binary directly, avoiding cmd.exe codepage/escaping bugs.
        host_target = Path(sys.executable).resolve()
        try:
            wrapper_path.unlink(missing_ok=True)
        except OSError:
            pass
    else:
        _atomic_write_text(wrapper_path, build_host_wrapper_script())
        host_target = wrapper_path
    _atomic_write_text(
        manifest_path,
        json.dumps(build_host_manifest(host_target), ensure_ascii=False, indent=2) + "\n",
    )
    manifest_str = str(manifest_path)
    _write_reg_default(CHROME_REG_SUBKEY, manifest_str)
    _write_reg_default(EDGE_REG_SUBKEY, manifest_str)
    return get_native_host_status()


def unregister_native_host() -> dict:
    _delete_reg_key(CHROME_REG_SUBKEY)
    _delete_reg_key(EDGE_REG_SUBKEY)
    base_dir = _native_dir()
    for name in (f"{NATIVE_HOST_NAME}.json", "BiliNoteNativeHost.cmd"):
        try:
            (base_dir / name).unlink(missing_ok=True)
        except OSError:
            pass
    return get_native_host_status()
