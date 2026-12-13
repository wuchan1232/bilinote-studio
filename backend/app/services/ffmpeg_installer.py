"""FFmpeg 一键安装：用户点击后从 BtbN/FFmpeg-Builds 的 GitHub Release 下载 Windows 版，
校验 SHA-256 后只解出 ffmpeg.exe / ffprobe.exe，放进 FFMPEG_BIN_PATH（安装版即数据目录下的 bin）。

安装包本身不内置 FFmpeg；这里只在用户主动点击后，从公开地址下载到用户自己的数据目录。
"""
from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import tempfile
import threading
import zipfile
from pathlib import Path
from typing import Any, Callable, Optional

import requests

DEFAULT_DOWNLOAD_BASE = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest"
SOURCE_PAGE = "https://github.com/BtbN/FFmpeg-Builds/releases"
MAX_ARCHIVE_BYTES = 400 * 1024 * 1024
MAX_CHECKSUMS_BYTES = 2 * 1024 * 1024
MAX_EXTRACTED_BINARY_BYTES = 250 * 1024 * 1024
EXECUTABLES = ("ffmpeg.exe", "ffprobe.exe")
_CHUNK = 1024 * 256

GUIDE = {
    "windows": "从 https://github.com/BtbN/FFmpeg-Builds/releases 下载 win64-gpl 压缩包，把 bin 里的 ffmpeg.exe 和 ffprobe.exe 放进 {dir}，然后刷新。",
    "macos": "在终端运行 brew install ffmpeg，然后重启应用。",
    "linux": "用系统包管理器安装，例如 sudo apt install ffmpeg，然后重启应用。",
}


class FfmpegInstallError(RuntimeError):
    pass


def platform_key() -> str:
    if os.name == "nt":
        return "windows"
    return "macos" if platform.system() == "Darwin" else "linux"


def download_base() -> str:
    base = (os.getenv("FFMPEG_DOWNLOAD_BASE") or DEFAULT_DOWNLOAD_BASE).strip().rstrip("/")
    if not base.lower().startswith("https://"):
        raise FfmpegInstallError("FFmpeg 下载源仅支持 HTTPS 地址")
    return base


def install_dir() -> Path:
    configured = os.getenv("FFMPEG_BIN_PATH")
    if configured:
        return Path(configured)
    root = os.getenv("BILINOTE_DATA_ROOT")
    return (Path(root) if root else Path.cwd()) / "bin"


def _arch_token() -> str:
    machine = platform.machine().lower()
    return "winarm64" if machine in {"arm64", "aarch64"} else "win64"


def choose_asset(checksums_text: str, arch: str = "win64") -> tuple[str, str]:
    """从 checksums.sha256 里选最新的正式版静态 GPL 包；没有正式版时用 master 构建。"""
    entries: dict[str, str] = {}
    for line in checksums_text.splitlines():
        parts = line.strip().split()
        if len(parts) == 2 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            entries[parts[1].lstrip("*")] = parts[0].lower()

    release = re.compile(rf"^ffmpeg-n(\d+)\.(\d+)-latest-{re.escape(arch)}-gpl-\1\.\2\.zip$")
    releases = []
    for name, digest in entries.items():
        match = release.match(name)
        if match:
            releases.append(((int(match.group(1)), int(match.group(2))), name, digest))
    if releases:
        _, name, digest = max(releases)
        return name, digest
    master = f"ffmpeg-master-latest-{arch}-gpl.zip"
    if master in entries:
        return master, entries[master]
    raise FfmpegInstallError("下载源里没有找到适合本机的 FFmpeg 安装包")


def _stage_executables(archive: Path, target: Path, tmp_root: Path) -> dict[str, Path]:
    staged_dir = tmp_root / "staged"
    staged_dir.mkdir(parents=True, exist_ok=True)
    staged: dict[str, Path] = {}
    with zipfile.ZipFile(archive) as bundle:
        members = {}
        for info in bundle.infolist():
            if info.is_dir():
                continue
            normalized = info.filename.replace("\\", "/")
            parts = [part for part in normalized.split("/") if part]
            if ".." in parts:
                continue
            if len(parts) >= 2 and parts[-2] == "bin" and parts[-1] in EXECUTABLES:
                if info.file_size > MAX_EXTRACTED_BINARY_BYTES:
                    raise FfmpegInstallError("压缩包内二进制文件大小异常，已停止解压")
                members.setdefault(parts[-1], info)
        missing = [name for name in EXECUTABLES if name not in members]
        if missing:
            raise FfmpegInstallError(f"压缩包里缺少 {', '.join(missing)}")
        for name in EXECUTABLES:
            dest = staged_dir / name
            written = 0
            with bundle.open(members[name]) as src, dest.open("wb") as out:
                while True:
                    chunk = src.read(_CHUNK)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_EXTRACTED_BINARY_BYTES:
                        raise FfmpegInstallError("解压出的二进制文件过大，已停止安装")
                    out.write(chunk)
            os.chmod(dest, 0o755)
            staged[name] = dest
    return staged


def _commit_staged_executables(staged: dict[str, Path], target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    backups: dict[Path, Path] = {}
    placed: list[Path] = []
    stage_names: list[Path] = []
    try:
        for name in EXECUTABLES:
            dest = target / name
            fd, stage_tmp = tempfile.mkstemp(prefix=f".{name}-stage-", dir=str(target))
            os.close(fd)
            stage_path = Path(stage_tmp)
            stage_names.append(stage_path)
            shutil.copyfile(staged[name], stage_path)
            os.chmod(stage_path, 0o755)

        for name, stage_path in zip(EXECUTABLES, stage_names):
            dest = target / name
            if dest.exists():
                fd, bak_tmp = tempfile.mkstemp(prefix=f".{name}-bak-", dir=str(target))
                os.close(fd)
                bak_path = Path(bak_tmp)
                os.replace(dest, bak_path)
                backups[dest] = bak_path
            os.replace(stage_path, dest)
            placed.append(dest)
    except BaseException:
        for dest in placed:
            try:
                if dest.exists():
                    dest.unlink()
            except OSError:
                pass
        for dest, bak_path in backups.items():
            try:
                if bak_path.exists():
                    os.replace(bak_path, dest)
            except OSError:
                pass
        for tmp_path in stage_names:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
        raise
    else:
        for bak_path in backups.values():
            try:
                if bak_path.exists():
                    bak_path.unlink()
            except OSError:
                pass


def _verify_staged_pair(staged: dict[str, Path]) -> bool:
    """Verify staged binaries directly by absolute path before touching target/PATH."""
    import subprocess

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    for name in EXECUTABLES:
        exe = staged.get(name)
        if not exe or not exe.is_file():
            return False
        try:
            proc = subprocess.run(
                [str(exe), "-version"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                creationflags=creationflags,
            )
            if proc.returncode != 0:
                return False
        except OSError:
            return False
    return True


def _activate(target: Path) -> None:
    """让当前进程立刻用上新装的 FFmpeg，不必重启后端。"""
    os.environ["FFMPEG_BIN_PATH"] = str(target)
    entries = os.environ.get("PATH", "").split(os.pathsep)
    normalized = {os.path.normcase(os.path.normpath(entry)) for entry in entries if entry}
    if os.path.normcase(os.path.normpath(str(target))) not in normalized:
        os.environ["PATH"] = str(target) + os.pathsep + os.environ.get("PATH", "")


class FfmpegInstaller:
    def __init__(
        self,
        session_factory: Callable[[], requests.Session] = requests.Session,
        checker: Optional[Callable[[], bool]] = None,
    ):
        self._session_factory = session_factory
        self._checker = checker
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._state: dict[str, Any] = {"status": "idle", "downloaded": 0, "total": 0, "message": ""}

    def _check(self) -> bool:
        if self._checker:
            return self._checker()
        from ffmpeg_helper import check_ffmpeg_exists

        return check_ffmpeg_exists()

    def _set(self, **changes: Any) -> None:
        with self._lock:
            self._state.update(changes)

    def state(self) -> dict[str, Any]:
        with self._lock:
            snapshot = dict(self._state)
        key = platform_key()
        snapshot.update(
            platform=key,
            installable=key == "windows",
            install_dir=str(install_dir()),
            source=SOURCE_PAGE,
            guide=GUIDE[key].format(dir=install_dir()),
        )
        return snapshot

    def start(self) -> dict[str, Any]:
        if platform_key() != "windows":
            raise FfmpegInstallError("一键安装目前只支持 Windows，请按提示手动安装")
        with self._lock:
            if self._thread and self._thread.is_alive():
                return dict(self._state)
            self._state = {"status": "downloading", "downloaded": 0, "total": 0, "message": "正在获取下载信息"}
            self._thread = threading.Thread(target=self._run_safely, name="ffmpeg-install", daemon=True)
            self._thread.start()
        return self.state()

    def wait(self, timeout: Optional[float] = None) -> None:
        thread = self._thread
        if thread:
            thread.join(timeout)

    def _run_safely(self) -> None:
        try:
            self.run()
        except FfmpegInstallError as exc:
            self._set(status="error", message=str(exc))
        except requests.RequestException:
            self._set(status="error", message="下载失败：连不上 GitHub，请检查网络或代理后重试")
        except (OSError, zipfile.BadZipFile) as exc:
            self._set(status="error", message=f"安装失败：{exc}")
        except Exception as exc:
            self._set(status="error", message=f"安装失败：{type(exc).__name__}")

    def run(self) -> None:
        base = download_base()
        target = install_dir()
        session = self._session_factory()
        try:
            response = session.get(f"{base}/checksums.sha256", timeout=30)
            response.raise_for_status()
            resp_url = getattr(response, "url", None)
            if isinstance(resp_url, str) and resp_url and not resp_url.lower().startswith("https://"):
                raise FfmpegInstallError("FFmpeg 下载源跳转到了非 HTTPS 地址，已中止")
            checksum_text = response.text
            if len(checksum_text.encode("utf-8", errors="ignore")) > MAX_CHECKSUMS_BYTES:
                raise FfmpegInstallError("校验清单文件过大，已停止解析")
            name, expected = choose_asset(checksum_text, _arch_token())

            self._set(status="downloading", message=f"正在下载 {name}")
            with tempfile.TemporaryDirectory(prefix="bilinote-ffmpeg-") as tmpdir:
                tmp_root = Path(tmpdir)
                archive = tmp_root / name
                digest = hashlib.sha256()
                with session.get(f"{base}/{name}", stream=True, timeout=60) as download:
                    download.raise_for_status()
                    dl_url = getattr(download, "url", None)
                    if isinstance(dl_url, str) and dl_url and not dl_url.lower().startswith("https://"):
                        raise FfmpegInstallError("FFmpeg 安装包跳转到了非 HTTPS 地址，已中止")
                    raw_length = str(download.headers.get("Content-Length") or "").strip()
                    try:
                        total = int(raw_length) if raw_length else 0
                    except ValueError:
                        total = 0
                    if total < 0 or total > MAX_ARCHIVE_BYTES:
                        raise FfmpegInstallError("安装包大小异常，已停止下载")
                    self._set(total=total)
                    received = 0
                    with archive.open("wb") as out:
                        for chunk in download.iter_content(_CHUNK):
                            if not chunk:
                                continue
                            received += len(chunk)
                            if received > MAX_ARCHIVE_BYTES:
                                raise FfmpegInstallError("安装包大小异常，已停止下载")
                            digest.update(chunk)
                            out.write(chunk)
                            self._set(downloaded=received)

                self._set(status="verifying", message="正在校验文件")
                if digest.hexdigest() != expected:
                    raise FfmpegInstallError("下载的文件校验不通过，已丢弃，请重试")

                self._set(status="extracting", message="正在解压并验证")
                staged = _stage_executables(archive, target, tmp_root)
                verified = self._checker() if self._checker else _verify_staged_pair(staged)
                if not verified:
                    raise FfmpegInstallError("已解压，但 FFmpeg 无法运行，请检查安全软件是否拦截")
                _commit_staged_executables(staged, target)
        finally:
            session.close()

        _activate(target)
        if not self._check():
            raise FfmpegInstallError("已安装，但 FFmpeg 无法在目标目录运行，请检查安全软件是否拦截")
        self._set(status="done", message="FFmpeg 已安装")


_installer = FfmpegInstaller()


def get_installer() -> FfmpegInstaller:
    return _installer
