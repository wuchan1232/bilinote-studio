"""把浏览器扩展打成发布用的 zip，并输出大小与 SHA-256。"""
import argparse
import hashlib
from pathlib import Path
import zipfile

from build_editions import VERSION

SOURCE = Path(__file__).resolve().parents[1] / "browser_extension"


def package(output, source=SOURCE, version=VERSION):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f"BiliNote-Studio-Browser-Extension-{version}.zip"
    # 按目录收集而不是列文件名：手工打包曾漏掉由 background.js 动态注入的 content.js。
    files = sorted((path for path in source.rglob("*")
                    if path.is_file() and path.relative_to(source).parts[0] != "test"),
                   key=lambda path: path.relative_to(source).as_posix())
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for path in files:
            # 固定时间、顺序和系统标记，相同内容在 Windows 与 Linux 上得到相同的校验值。
            entry = zipfile.ZipInfo(path.relative_to(source).as_posix(), (2026, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            bundle.writestr(entry, path.read_bytes())
    return archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="输出目录")
    archive = package(parser.parse_args().output)
    data = archive.read_bytes()
    print(f"{hashlib.sha256(data).hexdigest()}  {archive.name}  {len(data)} bytes")


if __name__ == "__main__":
    main()
