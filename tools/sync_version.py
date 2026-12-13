"""校验并同步 BiliNote Studio 多处应用版本号（以 tools/build_editions.py 的 VERSION 为真值源）。

用法：
  python tools/sync_version.py --check                 # 只读校验全仓版本是否一致（默认）
  python tools/sync_version.py --write                 # 按 build_editions.py 的 VERSION 对齐其余文件
  python tools/sync_version.py --version 0.7.0 --write # 同步全仓（含 build_editions.py）到指定版本
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")


@dataclass(frozen=True)
class VersionEntry:
    label: str
    rel_path: str
    current: str | None
    expected: str
    matched: bool
    note: str = ""


def _read_text(path: Path) -> str:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return handle.read()


def _write_text_preserving_newline(path: Path, content: str) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(content)


def read_source_of_truth_version(root: Path = ROOT) -> str:
    path = root / "tools" / "build_editions.py"
    text = _read_text(path)
    match = re.search(r'(?m)^VERSION\s*=\s*"([^"]+)"', text)
    if not match:
        raise ValueError(f"无法在 {path} 中解析 VERSION 常量")
    version = match.group(1).strip()
    if not SEMVER_RE.match(version):
        raise ValueError(f"非法版本号格式：{version!r}")
    return version


def _replace_single_regex(
    text: str,
    pattern: re.Pattern[str],
    target_version: str,
) -> tuple[str | None, str]:
    match = pattern.search(text)
    if not match:
        return None, text
    current = match.group("version")
    start, end = match.span("version")
    updated = text[:start] + target_version + text[end:]
    return current, updated


def _process_regex_target(
    root: Path,
    rel_path: str,
    label: str,
    pattern: re.Pattern[str],
    target_version: str,
    *,
    write: bool,
    optional: bool = False,
) -> VersionEntry:
    path = root / rel_path
    if not path.exists():
        if optional:
            return VersionEntry(label, rel_path, None, target_version, True, "文件不存在（已跳过）")
        return VersionEntry(label, rel_path, None, target_version, False, "文件缺失")

    text = _read_text(path)
    current, updated = _replace_single_regex(text, pattern, target_version)
    if current is None:
        return VersionEntry(label, rel_path, None, target_version, False, "未匹配到版本字段")

    if current == target_version:
        return VersionEntry(label, rel_path, current, target_version, True)

    if write:
        _write_text_preserving_newline(path, updated)
        return VersionEntry(label, rel_path, target_version, target_version, True, f"已同步 {current} -> {target_version}")
    return VersionEntry(label, rel_path, current, target_version, False, f"漂移：当前 {current}，期望 {target_version}")


def _process_cargo_toml(root: Path, target_version: str, *, write: bool) -> VersionEntry:
    rel_path = "BillNote_frontend/src-tauri/Cargo.toml"
    label = "Cargo.toml [package].version"
    path = root / rel_path
    if not path.exists():
        return VersionEntry(label, rel_path, None, target_version, False, "文件缺失")

    text = _read_text(path)
    section_match = re.search(r"(?ms)^\[package\]\r?\n.*?(?=^\[|\Z)", text)
    if not section_match:
        return VersionEntry(label, rel_path, None, target_version, False, "未找到 [package] 段")

    section = section_match.group(0)
    ver_match = re.search(r'(?m)^version\s*=\s*"(?P<version>[^"]+)"', section)
    if not ver_match:
        return VersionEntry(label, rel_path, None, target_version, False, "未在 [package] 段内找到 version")

    current = ver_match.group("version")
    if current == target_version:
        return VersionEntry(label, rel_path, current, target_version, True)

    if write:
        abs_start = section_match.start() + ver_match.start("version")
        abs_end = section_match.start() + ver_match.end("version")
        updated = text[:abs_start] + target_version + text[abs_end:]
        _write_text_preserving_newline(path, updated)
        return VersionEntry(label, rel_path, target_version, target_version, True, f"已同步 {current} -> {target_version}")
    return VersionEntry(label, rel_path, current, target_version, False, f"漂移：当前 {current}，期望 {target_version}")


def _process_cargo_lock(root: Path, target_version: str, *, write: bool) -> VersionEntry:
    rel_path = "BillNote_frontend/src-tauri/Cargo.lock"
    label = 'Cargo.lock [[package]] name="app"'
    path = root / rel_path
    if not path.exists():
        return VersionEntry(label, rel_path, None, target_version, False, "文件缺失")

    text = _read_text(path)
    pattern = re.compile(
        r'(?m)^\[\[package\]\]\r?\nname\s*=\s*"app"\r?\nversion\s*=\s*"(?P<version>[^"]+)"'
    )
    return _process_regex_target(root, rel_path, label, pattern, target_version, write=write)


def _process_package_lock(root: Path, target_version: str, *, write: bool) -> list[VersionEntry]:
    rel_path = "BillNote_frontend/package-lock.json"
    path = root / rel_path
    if not path.exists():
        return [
            VersionEntry("package-lock.json 根版本", rel_path, None, target_version, True, "文件不存在（已跳过）")
        ]

    # 仅定位文件头部前 30 行中的根包与 packages[""] 版本，绝不触碰下方第三方依赖
    top_pattern = re.compile(
        r'\A\{\r?\n\s*"name":\s*"bilinote-studio",\r?\n\s*"version":\s*"(?P<version>[^"]+)"'
    )
    pkg_pattern = re.compile(
        r'"packages":\s*\{\r?\n\s*"":\s*\{\r?\n\s*"name":\s*"bilinote-studio",\r?\n\s*"version":\s*"(?P<version>[^"]+)"'
    )
    return [
        _process_regex_target(root, rel_path, "package-lock.json 顶层 version", top_pattern, target_version, write=write),
        _process_regex_target(root, rel_path, 'package-lock.json packages[""].version', pkg_pattern, target_version, write=write),
    ]


def sync_or_check_versions(
    *,
    root: Path = ROOT,
    target_version: str | None = None,
    write: bool = False,
) -> tuple[str, list[VersionEntry]]:
    version = (target_version or read_source_of_truth_version(root)).strip()
    if not SEMVER_RE.match(version):
        raise ValueError(f"非法版本号格式：{version!r}（需符合 X.Y.Z 或 X.Y.Z-prerelease）")

    entries: list[VersionEntry] = [
        _process_regex_target(
            root,
            "tools/build_editions.py",
            "build_editions.py VERSION",
            re.compile(r'(?m)^VERSION\s*=\s*"(?P<version>[^"]+)"'),
            version,
            write=write,
        ),
        _process_regex_target(
            root,
            "BillNote_frontend/package.json",
            "package.json version",
            re.compile(r'\A\{\r?\n(?:[^\n]*\n){0,8}?\s*"version":\s*"(?P<version>[^"]+)"'),
            version,
            write=write,
        ),
        *_process_package_lock(root, version, write=write),
        _process_cargo_toml(root, version, write=write),
        _process_cargo_lock(root, version, write=write),
        _process_regex_target(
            root,
            "BillNote_frontend/src-tauri/tauri.conf.json",
            "tauri.conf.json version",
            re.compile(r'\A\{\r?\n(?:[^\n]*\n){0,8}?\s*"version":\s*"(?P<version>[^"]+)"'),
            version,
            write=write,
        ),
        _process_regex_target(
            root,
            "BillNote_frontend/src/pages/SettingPage/about.tsx",
            "about.tsx 兜底版本",
            re.compile(r"VITE_APP_VERSION\s*\|\|\s*'(?P<version>[^']+)'"),
            version,
            write=write,
        ),
        _process_regex_target(
            root,
            "backend/app/services/system_maintenance.py",
            "system_maintenance.py APP_VERSION 常量",
            re.compile(r'(?m)^APP_VERSION\s*=\s*os\.getenv\("APP_VERSION",\s*"(?P<version>[^"]+)"\)'),
            version,
            write=write,
        ),
        _process_regex_target(
            root,
            "backend/app/services/system_maintenance.py",
            "system_maintenance.py check_latest_release 兜底版本",
            re.compile(r'curr\s*=\s*\(current_version\s+or\s+APP_VERSION\)\.strip\(\)\s+or\s+"(?P<version>[^"]+)"'),
            version,
            write=write,
        ),
    ]
    return version, entries


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    parser = argparse.ArgumentParser(description="校验或同步 BiliNote Studio 应用版本号")
    parser.add_argument("--root", type=Path, default=ROOT, help="仓库根目录（默认为当前仓库）")
    parser.add_argument("--version", type=str, default=None, help="目标版本号（默认读取 tools/build_editions.py 的 VERSION）")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="只读校验所有版本位点是否一致（默认模式）")
    mode.add_argument("--write", action="store_true", help="写入同步所有版本位点到目标版本")
    args = parser.parse_args(argv)

    try:
        version, entries = sync_or_check_versions(
            root=args.root.resolve(),
            target_version=args.version,
            write=bool(args.write),
        )
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2

    mismatches = [item for item in entries if not item.matched]
    action_label = "同步" if args.write else "校验"
    print(f"BiliNote Studio 版本号{action_label}目标：v{version}（共检查 {len(entries)} 处）")
    for item in entries:
        status = "OK" if item.matched else "MISMATCH"
        suffix = f" — {item.note}" if item.note else ""
        print(f"  [{status}] {item.label} ({item.rel_path}): {item.current or '<missing>'}{suffix}")

    if mismatches:
        print(f"\n发现 {len(mismatches)} 处版本号不一致，可执行 `python tools/sync_version.py --write` 自动对齐。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
