"""Read local media without creating artifacts beside the original file."""

import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
from typing import Optional

from app.downloaders.base import Downloader
from app.enums.note_enums import DownloadQuality
from app.models.audio_model import AudioDownloadResult
from app.utils.video_helper import save_cover_to_static
from ffmpeg_helper import find_ffmpeg_binary

AUDIO_SUFFIXES = {'.mp3', '.m4a', '.wav', '.flac', '.aac', '.ogg', '.opus', '.wma'}


class LocalDownloader(Downloader):
    @staticmethod
    def _source(video_url: str) -> Path:
        if video_url.startswith('/uploads'):
            video_url = os.path.join(os.getcwd(), video_url.lstrip('/'))
        source = Path(video_url).resolve()
        if not source.is_file():
            raise FileNotFoundError(f"本地文件不存在: {source}")
        return source

    @staticmethod
    def _output_directory(source: Path, output_dir: Optional[str] = None) -> Path:
        if output_dir is not None:
            directory = Path(output_dir).resolve()
        else:
            stat = source.stat()
            identity = f"{source}:{stat.st_size}:{stat.st_mtime_ns}"
            key = hashlib.sha256(identity.encode('utf-8')).hexdigest()[:20]
            directory = Path(os.getenv('NOTE_OUTPUT_DIR', 'note_results')).resolve() / 'local_media' / key
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    @staticmethod
    def _run(command: list[str], operation: str, timeout: Optional[int] = None):
        try:
            return subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  check=True, text=True, encoding='utf-8', errors='replace',
                                  timeout=timeout)
        except subprocess.CalledProcessError as exc:
            detail = exc.stderr or ''
            if isinstance(detail, bytes):
                detail = detail.decode('utf-8', errors='replace')
            raise RuntimeError(f"{operation}失败（退出码 {exc.returncode}）：{detail.strip()[-1800:] or '无错误详情'}") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"{operation}超时，请检查本地媒体文件是否可读取") from exc

    def _duration(self, source: Path) -> float:
        return self._probe_media(source)[0]

    def _probe_media(self, source: Path) -> tuple[float, Optional[bool]]:
        result = self._run([
            find_ffmpeg_binary('ffprobe'), '-v', 'error', '-show_entries',
            'format=duration:stream=codec_type,duration:stream_disposition=attached_pic', '-of', 'json', str(source),
        ], '读取媒体时长', timeout=60)
        try:
            info = json.loads(result.stdout)
            streams = info.get('streams', [])
            # Missing stream metadata (e.g. a duration-only probe) is not proof of audio-only.
            has_video = None
            if any(stream.get('codec_type') == 'video' and
                   stream.get('disposition', {}).get('attached_pic') not in (1, '1')
                   for stream in streams):
                has_video = True
            elif streams and all(stream.get('codec_type') for stream in streams):
                has_video = False
            candidates = [info.get('format', {}).get('duration')]
            candidates.extend(stream.get('duration') for stream in info.get('streams', []))
            for candidate in candidates:
                try:
                    duration = float(candidate)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(duration) and duration > 0:
                    return duration, has_video
        except (TypeError, ValueError, AttributeError) as exc:
            raise RuntimeError('ffprobe 返回了无效媒体信息，无法读取时长') from exc
        raise RuntimeError('无法读取有效媒体时长，请确认本地文件不是损坏或未完成下载的视频')

    def extract_cover(self, input_path: str, output_dir: Optional[str] = None, *, duration: Optional[float] = None) -> str:
        source = self._source(input_path)
        directory = self._output_directory(source, output_dir)
        output_path = directory / f'{source.stem}_cover.jpg'
        if output_path.resolve() == source:
            raise ValueError('封面输出路径不能覆盖原媒体文件')
        self._run([
            find_ffmpeg_binary('ffmpeg'), '-nostdin', '-hide_banner', '-loglevel', 'error',
            '-ss', str((duration if duration is not None else self._duration(source)) * .1),
            '-i', str(source), '-frames:v', '1', '-q:v', '2',
            '-y', str(output_path),
        ], '提取封面')
        if not output_path.is_file() or output_path.stat().st_size == 0:
            raise RuntimeError(f'封面图片未生成或为空: {output_path}')
        return str(output_path)

    def convert_to_mp3(self, input_path: str, output_path: Optional[str] = None) -> str:
        source = self._source(input_path)
        if output_path is None:
            output = self._output_directory(source) / f'{source.stem}.mp3'
        else:
            output = Path(output_path).resolve()
            output.parent.mkdir(parents=True, exist_ok=True)
        if output.resolve() == source:
            raise ValueError('音频输出路径不能覆盖原媒体文件')
        self._run([
            find_ffmpeg_binary('ffmpeg'), '-nostdin', '-hide_banner', '-loglevel', 'error',
            '-i', str(source), '-vn', '-acodec', 'libmp3lame', '-y', str(output),
        ], '提取 MP3 音频')
        if not output.is_file() or output.stat().st_size == 0:
            raise RuntimeError(f'MP3 音频未生成或为空: {output}')
        return str(output)

    def is_text_post(self, video_url: str) -> bool:
        from app.domains.ingestion.document_parser import is_document_path

        return is_document_path(video_url)

    def _resolve_original_name(self, source: Path) -> str:
        if source.parent == (Path.cwd() / 'uploads').resolve():
            try:
                return str(json.loads((source.parent / '_names' / (source.name + '.json')).read_text(encoding='utf-8'))['filename'])
            except (OSError, ValueError, KeyError, TypeError):
                pass
        return source.name

    def download_video(self, video_url: str, output_dir: Optional[str] = None) -> Optional[str]:
        from app.domains.ingestion.document_parser import is_document_path
        from app.domains.ingestion.subtitle_parser import is_subtitle_path

        if is_subtitle_path(video_url) or is_document_path(video_url):
            return None
        source = self._source(video_url)
        # 截图默认开启；把纯音频当作视频返回，会在转写之后的取帧阶段整篇失败。
        return str(source) if self._has_video(source, self._probe_media(source)[1]) else None

    def _has_video(self, source: Path, probed: Optional[bool]) -> bool:
        if probed is not None:
            return probed
        suffixes = {source.suffix.lower(), Path(self._resolve_original_name(source)).suffix.lower()}
        return not suffixes & AUDIO_SUFFIXES

    def download_subtitles(self, video_url: str, output_dir: Optional[str] = None, langs: list = None):
        from app.domains.ingestion.document_parser import is_document_path, parse_document_file
        from app.domains.ingestion.subtitle_parser import is_subtitle_path, parse_subtitle_file

        if is_subtitle_path(video_url):
            source = self._source(video_url)
            return parse_subtitle_file(source)
        if is_document_path(video_url):
            source = self._source(video_url)
            transcript, _ = parse_document_file(source, original_name=self._resolve_original_name(source))
            return transcript
        return None

    def download(self, video_url: str, output_dir: Optional[str] = None,
                 quality: DownloadQuality = 'fast', need_video: Optional[bool] = False,
                 skip_download: bool = False) -> AudioDownloadResult:
        from app.domains.ingestion.document_parser import is_document_path, parse_document_file
        from app.domains.ingestion.subtitle_parser import is_subtitle_path, parse_subtitle_file

        source = self._source(video_url)
        original_name = self._resolve_original_name(source)
        title = Path(original_name).stem or source.stem
        if is_subtitle_path(source):
            transcript = parse_subtitle_file(source)
            duration = max((seg.end for seg in transcript.segments), default=0.0)
            return AudioDownloadResult(
                file_path=str(source), title=title, duration=duration, cover_url='',
                platform='local', video_id=source.stem,
                raw_info={'path': str(source), 'source_path': str(source), 'is_subtitle': True},
                video_path=None,
            )
        if is_document_path(source):
            _, doc_meta = parse_document_file(source, original_name=original_name)
            doc_type = str(doc_meta.get('document_type') or '').lower()
            doc_type_label = {'pdf': 'PDF', 'markdown': 'Markdown', 'txt': 'TXT'}.get(doc_type, '文档')
            return AudioDownloadResult(
                file_path=str(source),
                title=doc_meta.get('title') or title,
                duration=0.0,
                cover_url='',
                platform='local',
                video_id=source.stem,
                raw_info={
                    'path': str(source),
                    'source_path': str(source),
                    'media_kind': 'text_post',
                    'source_kind': 'local_document',
                    'is_document': True,
                    'document_type': doc_type,
                    'page_count': doc_meta.get('page_count'),
                    'text_length': doc_meta.get('text_length'),
                    'truncated': bool(doc_meta.get('truncated')),
                    'post_context': doc_meta.get('post_context') or '',
                    'uploader': doc_type_label,
                },
                video_path=None,
            )
        directory = self._output_directory(source, output_dir)
        duration, has_video = self._probe_media(source)
        has_video = self._has_video(source, has_video)
        file_path = self.convert_to_mp3(str(source), str(directory / f'{source.stem}.mp3'))
        cover_path = cover_url = ''
        if has_video:
            cover_path = self.extract_cover(str(source), str(directory), duration=duration)
            cover_url = save_cover_to_static(cover_path)
        return AudioDownloadResult(
            file_path=file_path, title=title, duration=duration, cover_url=cover_url,
            platform='local', video_id=source.stem,
            raw_info={'path': file_path, 'source_path': str(source), 'cover_path': cover_path,
                      'cover_strategy': 'ten-percent' if has_video else 'none',
                      **({} if has_video else {'media_kind': 'audio'})},
            video_path=str(source) if has_video else None,
        )
