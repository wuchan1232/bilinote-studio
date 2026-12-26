import shutil
from pathlib import Path

from runtime_env import load_dotenv
import subprocess
import os
import uuid
from ffmpeg_helper import find_ffmpeg_binary
load_dotenv()
api_path = os.getenv("API_BASE_URL", "http://localhost")
BACKEND_PORT= os.getenv("BACKEND_PORT", 8483)

BACKEND_BASE_URL = f"{api_path}:{BACKEND_PORT}"

from typing import Optional
import math
import tempfile


def generate_screenshot(video_path: str, output_dir: str, timestamp: float, index: int) -> str:
    """Return a fresh JPEG; retry an undecodable end seek at bounded earlier positions."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    if not Path(video_path).is_file():
        raise RuntimeError(f"Screenshot failed: input file not found: {video_path}")
    start = float(timestamp)
    if not math.isfinite(start):
        raise ValueError("Screenshot timestamp must be finite")
    start = max(0.0, start)
    seeks = dict.fromkeys((start, max(0.0, start - 0.5), max(0.0, start - 2.0), 0.0))
    binary = find_ffmpeg_binary("ffmpeg")
    output_path = output_dir / f"screenshot_{index:03}_{uuid.uuid4()}.jpg"
    # Only publish this invocation's successful attempt. ffmpeg may exit 0
    # without writing anything; neither a previous attempt nor an old JPEG counts.
    with tempfile.TemporaryDirectory(prefix=".screenshot-", dir=output_dir) as temporary:
        errors = []
        for attempt, seek in enumerate(seeks):
            candidate = Path(temporary) / f"{attempt}.jpg"
            command = [binary, "-nostdin", "-loglevel", "error", "-y", "-ss", str(seek),
                       "-i", str(video_path), "-frames:v", "1", "-q:v", "2", str(candidate)]
            result = subprocess.run(command, capture_output=True, text=True, errors="replace")
            if result.returncode == 0 and candidate.is_file() and candidate.stat().st_size:
                candidate.replace(output_path)
                return str(output_path)
            detail = result.stderr.strip()[-200:] or "no frame produced"
            errors.append(f"{seek:g}s (exit {result.returncode}): {detail}")
    raise RuntimeError(f"Screenshot failed at {timestamp}s: " + "; ".join(errors))



def save_cover_to_static(local_cover_path: str, subfolder: Optional[str] = "cover") -> str:
    """
    将封面图片保存到 static 目录下，并返回前端可访问的路径
    :param local_cover_path: 本地原封面路径（比如提取出来的jpg）
    :param subfolder: 子目录，默认是 cover，可以自定义
    :return: 前端访问路径，例如 /static/cover/xxx.jpg
    """
    # 项目根目录
    project_root = os.getcwd()

    # static目录
    static_dir = os.path.join(project_root, "static")

    # 确定目标子目录
    target_dir = os.path.join(static_dir, subfolder or "cover")
    os.makedirs(target_dir, exist_ok=True)

    # 拷贝文件
    file_name = os.path.basename(local_cover_path)
    target_path = os.path.join(target_dir, file_name)
    shutil.copy2(local_cover_path, target_path)  # 保留原时间戳、权限
    image_relative_path = f"/static/{subfolder}/{file_name}".replace("\\", "/")
    url_path = f"{BACKEND_BASE_URL.rstrip('/')}/{image_relative_path.lstrip('/')}"
    # 返回前端可访问的路径
    return url_path
