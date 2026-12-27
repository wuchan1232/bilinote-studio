"""DeepSeek official Speech-to-Text (ASR) transcriber (/v1/tools/asr)."""
from abc import ABC
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

import httpx

from ffmpeg_helper import find_ffmpeg_binary
from app.decorators.timeit import timeit
from app.models.transcriber_model import TranscriptResult, TranscriptSegment
from app.services.deepseek_official import DEEPSEEK_ASR_URL, get_official_deepseek_provider
from app.services.proxy_config_manager import ProxyConfigManager
from app.transcriber.base import Transcriber
from app.utils.logger import get_logger

logger = get_logger(__name__)

# Official DeepSeek ASR limits: <= 8 MiB and <= 120 seconds per request.
# 16 kHz mono 16-bit PCM WAV is ~32 KB/s (~1.92 MB per 60s), leaving ample headroom
# while giving each segment a clean 60-second timestamp range.
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
CHUNK_SECONDS = 60.0
MAX_WORKERS = 4
CACHE_VERSION = 1
FFPROBE_TIMEOUT_SECONDS = 30
FFMPEG_TIMEOUT_SECONDS = 120
RETRYABLE_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})
MAX_RETRIES = 2
RETRY_BACKOFF_BASE = 1.0


class _ASRRequestError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


def _subprocess_kwargs():
    kwargs = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace"}
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if creationflags:
        kwargs["creationflags"] = creationflags
    return kwargs


def _run(command, *, timeout: float = FFMPEG_TIMEOUT_SECONDS):
    try:
        completed = subprocess.run(command, timeout=timeout, **_subprocess_kwargs())
    except subprocess.TimeoutExpired:
        raise RuntimeError("音频处理超时，请检查媒体文件是否完整") from None
    if completed.returncode:
        raise RuntimeError(f"音频处理失败: {completed.stderr[-1500:]}")
    return completed.stdout


def _probe_duration(path: Path) -> float:
    output = _run(
        [
            find_ffmpeg_binary("ffprobe"),
            "-v", "error",
            "-select_streams", "a:0",
            "-show_entries", "format=duration:stream=codec_name",
            "-of", "json",
            str(path),
        ],
        timeout=FFPROBE_TIMEOUT_SECONDS,
    )
    info = json.loads(output)
    streams = info.get("streams") or []
    duration = float(info.get("format", {}).get("duration") or 0)
    if not streams or duration <= 0:
        raise ValueError("音频文件没有可转写的音轨或有效时长")
    return duration


def _fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _slice_to_wav_chunks(path: Path, workdir: str, duration: float, cancel_check=None):
    check = cancel_check or (lambda: None)
    ffmpeg = find_ffmpeg_binary("ffmpeg")
    chunks = []
    start = 0.0
    index = 0
    while start < duration - 0.05:
        check()
        end = min(duration, start + CHUNK_SECONDS)
        output = Path(workdir) / f"ds_chunk_{index:04d}.wav"
        command = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}",
            "-i", str(path),
            "-map", "0:a:0", "-vn",
            "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
            str(output),
        ]
        _run(command, timeout=FFMPEG_TIMEOUT_SECONDS)
        if not output.is_file() or output.stat().st_size <= 44:
            raise RuntimeError(f"第 {index + 1} 段音频切片为空")
        if output.stat().st_size > MAX_UPLOAD_BYTES:
            raise RuntimeError(f"第 {index + 1} 段音频超过 DeepSeek 8 MiB 上传上限")
        chunks.append((output, round(start, 3), round(end, 3)))
        start = end
        index += 1
    return chunks


def _error_message(status_code: int) -> str:
    messages = {
        400: "DeepSeek 音频格式不支持（需 16-bit PCM WAV 或 Ogg Opus）",
        401: "DeepSeek API Key 无效，请在「设置 → 模型与 API」检查官方密钥",
        402: "DeepSeek 账户余额不足，请充值后重试",
        408: "DeepSeek 音频上传超时，请检查网络后重试",
        413: "单段音频超过 8 MiB 限制",
        429: "DeepSeek 转写并发请求过多，请稍后重试",
        503: "DeepSeek 语音服务当前繁忙，请稍后重试",
        504: "DeepSeek 语音识别超时，请稍后重试",
    }
    return messages.get(status_code, f"DeepSeek 语音转写请求失败（HTTP {status_code}）")


def _retry_delay(attempt: int, retry_after_header: str | None = None) -> float:
    default_delay = RETRY_BACKOFF_BASE * (2 ** attempt)
    if retry_after_header:
        try:
            parsed = float(retry_after_header.strip())
            if parsed > 0:
                return min(parsed, 10.0)
        except ValueError:
            pass
    return min(default_delay, 10.0)


def _transcribe_chunk(
    client: httpx.Client,
    api_key: str,
    chunk_path: Path,
    *,
    stop_event: threading.Event | None = None,
    cancel_check=None,
) -> dict:
    check = cancel_check or (lambda: None)
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    for attempt in range(MAX_RETRIES + 1):
        check()
        if stop_event is not None and stop_event.is_set():
            raise RuntimeError("DeepSeek 语音转写已中止")
        try:
            with chunk_path.open("rb") as audio_stream:
                response = client.post(
                    DEEPSEEK_ASR_URL,
                    headers=headers,
                    files={"file": (chunk_path.name, audio_stream, "audio/wav")},
                )
        except (httpx.TimeoutException, httpx.TransportError):
            if attempt < MAX_RETRIES:
                delay = _retry_delay(attempt)
                if stop_event is not None:
                    if stop_event.wait(delay):
                        raise RuntimeError("DeepSeek 语音转写已中止") from None
                else:
                    time.sleep(delay)
                continue
            raise _ASRRequestError("DeepSeek 语音服务网络连接异常，请稍后重试", retryable=True) from None

        if response.is_error:
            retryable = response.status_code in RETRYABLE_STATUS_CODES
            if retryable and attempt < MAX_RETRIES:
                delay = _retry_delay(attempt, response.headers.get("Retry-After"))
                if stop_event is not None:
                    if stop_event.wait(delay):
                        raise RuntimeError("DeepSeek 语音转写已中止") from None
                else:
                    time.sleep(delay)
                continue
            raise _ASRRequestError(
                _error_message(response.status_code),
                status_code=response.status_code,
                retryable=retryable,
            )

        try:
            data = response.json()
        except ValueError:
            raise RuntimeError("DeepSeek 语音转写返回格式无效") from None
        if not isinstance(data, dict) or not isinstance(data.get("text"), str):
            raise RuntimeError("DeepSeek 语音转写返回格式无效")
        return data

    raise RuntimeError("DeepSeek 语音转写请求失败")


class DeepSeekASRTranscriber(Transcriber, ABC):
    @timeit
    def transcript(self, file_path: str, *, cancel_check=None, on_rate_wait=None) -> TranscriptResult:
        check = cancel_check or (lambda: None)
        check()
        provider = get_official_deepseek_provider()
        if not provider:
            raise ValueError("尚未启用官方 DeepSeek 模型服务商，请先在「设置 → 模型与 API」配置并启用 DeepSeek 官方密钥")
        api_key = str(provider.get("api_key") or "").strip()
        if not api_key:
            raise ValueError("官方 DeepSeek 未配置 API Key，请先在「设置 → 模型与 API」填写密钥")

        source = Path(file_path)
        duration = _probe_duration(source)
        cache_identity = f"{CACHE_VERSION}:{_fingerprint(source)}:{DEEPSEEK_ASR_URL}"
        cache_dir = Path(os.getenv("NOTE_OUTPUT_DIR", "note_results")) / "deepseek_asr_chunks" / hashlib.sha256(cache_identity.encode()).hexdigest()
        cache_dir.mkdir(parents=True, exist_ok=True)

        with tempfile.TemporaryDirectory(prefix="bilinote-ds-asr-") as workdir:
            check()
            chunks = _slice_to_wav_chunks(source, workdir, duration, cancel_check=check)
            results: list[dict | None] = [None] * len(chunks)
            stop_event = threading.Event()

            def process_one(idx: int):
                if stop_event.is_set():
                    raise RuntimeError("DeepSeek 语音转写已中止")
                check()
                chunk_path, _start, _end = chunks[idx]
                cache_file = cache_dir / f"{idx:04d}-{_fingerprint(chunk_path)}.json"
                if cache_file.is_file():
                    try:
                        cached = json.loads(cache_file.read_text(encoding="utf-8"))
                        if isinstance(cached, dict) and isinstance(cached.get("text"), str):
                            return idx, cached
                    except (OSError, ValueError):
                        pass
                if stop_event.is_set():
                    raise RuntimeError("DeepSeek 语音转写已中止")
                logger.info("DeepSeek ASR 转写第 %s/%s 段 (bytes=%s)", idx + 1, len(chunks), chunk_path.stat().st_size)
                with httpx.Client(timeout=120.0, follow_redirects=False,
                                  **ProxyConfigManager().httpx_options(DEEPSEEK_ASR_URL)) as client:
                    data = _transcribe_chunk(
                        client,
                        api_key,
                        chunk_path,
                        stop_event=stop_event,
                        cancel_check=check,
                    )
                if stop_event.is_set():
                    raise RuntimeError("DeepSeek 语音转写已中止")
                check()
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".tmp", dir=cache_dir, delete=False) as tmp:
                    tmp_path = tmp.name
                    try:
                        json.dump(data, tmp, ensure_ascii=False)
                        tmp.flush()
                    except Exception:
                        tmp.close()
                        Path(tmp_path).unlink(missing_ok=True)
                        raise
                os.replace(tmp_path, cache_file)
                return idx, data

            workers = min(MAX_WORKERS, max(1, len(chunks)))
            if workers == 1:
                for i in range(len(chunks)):
                    idx, data = process_one(i)
                    results[idx] = data
            else:
                pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="ds-asr")
                in_flight = set()
                next_idx = 0
                failed = False
                try:
                    while next_idx < len(chunks) and len(in_flight) < workers:
                        check()
                        in_flight.add(pool.submit(process_one, next_idx))
                        next_idx += 1

                    while in_flight:
                        done, in_flight = wait(in_flight, return_when=FIRST_COMPLETED)
                        for future in done:
                            idx, data = future.result()
                            results[idx] = data
                            check()
                            if next_idx < len(chunks) and not stop_event.is_set():
                                in_flight.add(pool.submit(process_one, next_idx))
                                next_idx += 1
                except BaseException:
                    failed = True
                    stop_event.set()
                    for pending in in_flight:
                        pending.cancel()
                    pool.shutdown(wait=False, cancel_futures=True)
                    raise
                finally:
                    if not failed:
                        pool.shutdown(wait=True)

            segments = []
            raw_chunks = []
            for (chunk_path, start, end), data in zip(chunks, results):
                payload = data or {}
                text = str(payload.get("text") or "").strip()
                raw_chunks.append({"start": start, "end": end, "response": payload})
                if text:
                    segments.append(TranscriptSegment(start=start, end=end, text=text))

            full_text = "\n".join(seg.text for seg in segments)
            return TranscriptResult(
                language=None,
                full_text=full_text,
                segments=segments,
                raw={"provider": "deepseek", "chunks": raw_chunks},
            )
