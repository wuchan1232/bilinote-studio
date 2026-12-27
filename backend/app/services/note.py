import json
import logging
import math
import os
import shutil
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import List, Optional, Tuple, Union, Any

from fastapi import HTTPException
from pydantic import HttpUrl
from runtime_env import load_dotenv

from app.downloaders.base import Downloader
from app.db.video_task_dao import delete_task_by_video, insert_video_task
from app.enums.exception import NoteErrorEnum, ProviderErrorEnum
from app.enums.task_status_enums import TaskStatus
from app.enums.note_enums import DownloadQuality
from app.exceptions.note import NoteError
from app.exceptions.provider import ProviderError
from app.gpt.base import GPT
from app.models.audio_model import AudioDownloadResult
from app.models.gpt_model import GPTSource
from app.models.model_config import ModelConfig
from app.models.notes_model import AudioDownloadResult, NoteResult
from app.models.transcriber_model import TranscriptResult, TranscriptSegment
from app.services.constant import SUPPORT_PLATFORM_MAP
from app.services.provider import ProviderService
from app.transcriber.base import Transcriber
from app.transcriber.hints import transcription_hints
from app.utils.note_helper import replace_content_markers, prepend_source_link
from app.utils.screenshot_marker import extract_screenshot_timestamps
from app.utils.status_code import StatusCode
from app.utils.dynamic_frames import nearest_candidate, step_frame
from app.services import note_storage
from app.services import note_diagnostics

# 保留模块级可覆盖槽位，确保单元测试可直接 patch note_service.get_transcriber / generate_screenshot / VideoReader
get_transcriber = None
generate_screenshot = None
VideoReader = None

# ------------------ 环境变量与全局配置 ------------------

# 从 .env 文件中加载环境变量
load_dotenv()

# 后端 API 地址与端口（若有需要可以在代码其他部分使用 BACKEND_BASE_URL）
API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost")
BACKEND_PORT = os.getenv("BACKEND_PORT", "8483")
BACKEND_BASE_URL = f"{API_BASE_URL}:{BACKEND_PORT}"

# 输出目录（用于缓存音频、转写、Markdown 文件，以及存储截图）
NOTE_OUTPUT_DIR = Path(os.getenv("NOTE_OUTPUT_DIR", "note_results"))
NOTE_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
IMAGE_OUTPUT_DIR = os.getenv("OUT_DIR", "./static/screenshots")
# 图片基础 URL（用于生成 Markdown 中的图片链接，需前端静态目录对应）
IMAGE_BASE_URL = os.getenv("IMAGE_BASE_URL", "/static/screenshots")

# 日志配置
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def _cache_task_id(path: Path, kind: str) -> str:
    if path.parent.name == "_meta" and "__" in path.parent.parent.name:
        return path.parent.parent.name.rsplit("__", 1)[-1]
    return path.stem.removesuffix(f"_{kind}")


def _read_transcript_cache(path: Path) -> TranscriptResult:
    import ast
    import re

    data = json.loads(path.read_text(encoding='utf-8'))
    segments = []
    marker = 'FetchedTranscriptSnippet('
    literal = r"""(?P<text>'(?:[^'\\\r\n]|\\.)*'|"(?:[^"\\\r\n]|\\.)*")"""
    number = r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?'
    for row in data.get('segments', []):
        text = row.get('text')
        if isinstance(text, str) and marker in text:
            match = re.fullmatch(
                r'FetchedTranscriptSnippet\(text=' + literal
                + rf',\s*start=(?P<start>{number}),\s*duration=(?P<duration>{number})\)',
                text.strip(),
            )
            if match is None:
                raise ValueError('字幕缓存含无法还原的旧格式，需要重新获取')
            try:
                text = ast.literal_eval(match['text'])
            except (SyntaxError, ValueError) as exc:
                raise ValueError('字幕缓存中的文本字面量无效，需要重新获取') from exc
            start, duration = float(match['start']), float(match['duration'])
            if (marker in text or not math.isfinite(start) or not math.isfinite(duration)
                    or start < 0 or duration < 0):
                raise ValueError('字幕缓存含未解析文本或无效时间，需要重新获取')
            row = {**row, 'text': text.strip(), 'start': start, 'end': start + duration}
        segments.append(TranscriptSegment(**row))
    if not segments or any(not isinstance(seg.text, str) or not seg.text.strip()
                           or not math.isfinite(seg.start) or not math.isfinite(seg.end)
                           or seg.start < 0 or seg.end < seg.start for seg in segments):
        raise ValueError('转写缓存为空或时间戳无效，需要重新转写')
    return TranscriptResult(language=data.get('language'),
                            full_text=' '.join(seg.text.strip() for seg in segments), segments=segments)


class NoteGenerator:
    """
    NoteGenerator 用于执行视频/音频下载、转写、GPT 生成笔记、插入截图/链接、
    以及将任务信息写入状态文件与数据库等功能。
    """

    def __init__(self):
        from app.services.transcriber_config_manager import TranscriberConfigManager
        config_manager = TranscriberConfigManager()
        self.model_size: str = config_manager.get_whisper_model_size()
        self.device: Optional[str] = None
        self.transcriber_type: str = config_manager.get_transcriber_type()
        # Cached/platform subtitles do not require loading a transcription model.
        self.transcriber: Optional[Transcriber] = None
        self.video_path: Optional[Path] = None
        self.video_img_urls=[]
        self.video_image_ranges = []
        self.run_dir: Optional[Path] = None
        self.frame_evidence = []
        self.frame_samples = []
        self.video_duration = 0
        logger.info("NoteGenerator 初始化完成")


    # ---------------- 公有方法 ----------------

    def generate(
        self,
        video_url: Union[str, HttpUrl],
        platform: str,
        quality: DownloadQuality = DownloadQuality.medium,
        task_id: Optional[str] = None,
        model_name: Optional[str] = None,
        provider_id: Optional[str] = None,
        link: bool = False,
        screenshot: bool = False,
        _format: Optional[List[str]] = None,
        style: Optional[str] = None,
        extras: Optional[str] = None,
        output_path: Optional[str] = None,
        video_understanding: bool = False,
        video_interval: int = 0,
        grid_size: Optional[List[int]] = None,
        frame_mode: str = 'dynamic',
        generation_options=None,
        request_id: Optional[str] = None,
        output_language: str = "zh-CN",
        smart_visual_keyframes: bool = False,
        bilibili_errata: bool = False,
    ) -> NoteResult | None:
        """
        主流程：按步骤依次下载、转写、GPT 总结、截图/链接处理、存库、返回 NoteResult。

        :param video_url: 视频或音频链接
        :param platform: 平台名称，对应 SUPPORT_PLATFORM_MAP 中的键
        :param quality: 下载音频的质量枚举
        :param task_id: 用于标识本次任务的唯一 ID，亦用于状态文件和缓存文件命名
        :param model_name: GPT 模型名称
        :param provider_id: 模型供应商 ID
        :param link: 是否在笔记中插入视频片段链接
        :param screenshot: 是否在笔记中替换 Screenshot 标记为图片
        :param _format: 包含 'link' 或 'screenshot' 等字符串的列表，决定后续处理
        :param style: GPT 生成笔记的风格
        :param extras: 额外参数，传递给 GPT
        :param output_path: 下载输出目录（可选）
        :param video_understanding: 是否需要视频拼图理解（生成缩略图）
        :param video_interval: fixed 模式的截帧间隔（秒）
        :param frame_mode: dynamic 按变化/稳定画面/字幕操作选帧；fixed 用固定间隔比较
        :param grid_size: 生成缩略图时的网格大小，如 [3, 3]
        :return: NoteResult 对象，包含 markdown 文本、转写结果和音频元信息
        """
        if grid_size is None:
            grid_size = []
        if frame_mode not in ('dynamic', 'fixed'):
            raise ValueError('frame_mode must be dynamic or fixed')
        visual_enhanced = False
        if smart_visual_keyframes:
            from app.services import model_capabilities
            visual_enhanced = model_capabilities.is_vision_supported(provider_id, model_name) is not False
            video_understanding = visual_enhanced
            if not visual_enhanced:
                logger.warning("模型不支持视觉输入，改用文本生成")
            elif not grid_size:
                grid_size = [2, 2]
        screenshot = screenshot or 'screenshot' in (_format or [])
        self.video_img_urls = []
        self.video_image_ranges = []
        self.frame_evidence = []
        self.frame_samples = []
        self.video_duration = 0
        self.video_path = None
        recorder = getattr(self, 'generation_recorder', None)
        owns_recorder = False
        if recorder is None and generation_options is not None:
            from app.services.generation_usage import GenerationUsageRecorder
            recorder = GenerationUsageRecorder(task_id, generation_options, request_id=request_id,
                                                model=model_name, provider_id=provider_id)
            owns_recorder = True

        try:
            check_cancel = getattr(self, 'generation_cancel_check', lambda: None)
            check_cancel()
            logger.info(f"开始生成笔记 (task_id={task_id})")
            self._update_status(task_id, TaskStatus.PARSING)

            # 获取下载器与 GPT 实例

            downloader = self._get_downloader(platform)
            gpt = self._get_gpt(model_name, provider_id)
            gpt.generation_cancel_check = check_cancel
            gpt.rate_limit_notifier = self._rate_wait_notifier(task_id, TaskStatus.SUMMARIZING)
            if generation_options is not None and callable(getattr(gpt, 'configure_generation', None)):
                gpt.configure_generation(generation_options, recorder, enable_503_retry_default=True)

            # 缓存文件路径
            audio_cache_file = note_storage.cache_path(task_id, "audio")
            transcript_cache_file = note_storage.cache_path(task_id, "transcript")
            markdown_cache_file = note_storage.cache_path(task_id, "markdown")
            for cache_file in (audio_cache_file, transcript_cache_file, markdown_cache_file):
                cache_file.parent.mkdir(parents=True, exist_ok=True)
            # 1. 获取字幕/转写：优先缓存 → 平台字幕 → 音频转写
            transcript = None

            # 尝试读取缓存
            if transcript_cache_file.exists():
                logger.info(f"检测到转写缓存 ({transcript_cache_file})，尝试读取")
                try:
                    transcript = _read_transcript_cache(transcript_cache_file)
                    logger.info(f"已从缓存加载转写结果，共 {len(transcript.segments)} 段")
                except Exception as e:
                    logger.warning(f"加载转写缓存失败: {e}")

            # 缓存没有，尝试获取平台字幕
            if transcript is None:
                logger.info("尝试获取平台字幕（优先于音频下载）...")
                try:
                    transcript = downloader.download_subtitles(video_url)
                    if transcript and transcript.segments:
                        logger.info(f"成功获取平台字幕，共 {len(transcript.segments)} 段")
                        transcript_cache_file.write_text(
                            json.dumps(asdict(transcript), ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                    else:
                        transcript = None
                        logger.info("平台无可用字幕，将下载音频后转写")
                except Exception as e:
                    logger.warning(f"获取平台字幕失败: {e}，将下载音频后转写")
                    transcript = None

            # 2. 下载音频/视频
            # 有字幕时只提取元信息，不下载音视频文件（除非需要截图/视频理解）
            has_transcript = transcript is not None
            is_text_post_source = bool(
                has_transcript
                and callable(getattr(downloader, "is_text_post", None))
                and downloader.is_text_post(video_url)
            )
            need_full_download = (not has_transcript or screenshot or video_understanding) and not is_text_post_source
            check_cancel()
            audio_meta = self._download_media(
                downloader=downloader,
                video_url=video_url,
                quality=quality,
                audio_cache_file=audio_cache_file,
                status_phase=TaskStatus.DOWNLOADING,
                platform=platform,
                output_path=output_path,
                screenshot=screenshot,
                video_understanding=video_understanding,
                video_interval=video_interval,
                grid_size=grid_size,
                skip_download=not need_full_download,
            )

            note_storage.update_audio_metadata(task_id, asdict(audio_meta))
            check_cancel()

            raw_info = audio_meta.raw_info if isinstance(audio_meta.raw_info, dict) else {}
            media_kind = str(raw_info.get("media_kind") or "video")
            local_images = raw_info.get("local_images") if isinstance(raw_info.get("local_images"), list) else []

            # 3. 如果前面没拿到字幕，走转写流程（text_post 在极少数二次降级时也从 post_context 构造）
            if transcript is None:
                if media_kind == "text_post":
                    post_text = str(raw_info.get("post_context") or audio_meta.title or "").strip()
                    if not post_text:
                        raise ValueError("未能提取到有效的图文正文内容")
                    transcript = TranscriptResult(
                        language="zh",
                        full_text=post_text,
                        segments=[TranscriptSegment(start=0.0, end=0.0, text=post_text)],
                    )
                    transcript_cache_file.write_text(
                        json.dumps(asdict(transcript), ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                else:
                    # 标题作为本地 Whisper 的提示词，帮助识别专有名词
                    with transcription_hints(title=audio_meta.title):
                        transcript = self._get_transcript(
                            downloader=downloader,
                            video_url=video_url,
                            audio_file=audio_meta.file_path,
                            transcript_cache_file=transcript_cache_file,
                            status_phase=TaskStatus.TRANSCRIBING,
                            task_id=task_id,
                        )

            check_cancel()
            # Select only after transcription, so operation cues are available.
            if (screenshot or video_understanding) and self.video_path:
                self._update_status(task_id, TaskStatus.FORMATTING, message="选取视频证据帧")
                self._prepare_video_evidence(transcript, task_id, frame_mode, video_interval,
                                             grid_size, video_understanding,
                                             **({'visual_enhanced': True} if visual_enhanced else {}))
            elif video_understanding and not self.video_img_urls and local_images:
                # 纯图文/附带原帖配图场景：直接编码本地化配图传给多模态模型，零 FFmpeg 依赖
                self._prepare_local_image_evidence(local_images)

            # 3. GPT 总结
            check_cancel()
            errata_context = None
            if bilibili_errata and platform == 'bilibili':
                try:
                    from app.downloaders.bilibili_errata import fetch_bilibili_errata
                    errata_context = fetch_bilibili_errata(video_url).get('text') or None
                except Exception:
                    logger.debug("未取得可核验的勘误线索")
                check_cancel()
            markdown = self._summarize_text(
                audio_meta=audio_meta,
                transcript=transcript,
                gpt=gpt,
                markdown_cache_file=markdown_cache_file,
                link=link,
                screenshot=screenshot,
                formats=_format or [],
                style=style,
                extras=extras,
                video_img_urls=self.video_img_urls,
                output_language=output_language,
                **({'errata_context': errata_context} if errata_context else {}),
            )
            note_diagnostics.record_event(task_id, 'model_completed')
            check_cancel()

            # 4. 截图 & 链接替换
            if _format:
                self._update_status(task_id, TaskStatus.FORMATTING, message="整理截图与时间链接")
                markdown = self._post_process_markdown(
                    markdown=markdown,
                    video_path=self.video_path,
                    formats=_format,
                    audio_meta=audio_meta,
                    platform=platform,
                )

            markdown = self._check_tutorial(markdown, audio_meta, transcript)
            markdown = prepend_source_link(markdown, str(video_url))

            check_cancel()
            note_title, note_title_set = self._auto_note_title(
                task_id, gpt, audio_meta, markdown, platform, output_language)

            # 5. 保存记录到数据库
            check_cancel()
            self._update_status(task_id, TaskStatus.SAVING)
            self._save_metadata(video_id=audio_meta.video_id, platform=platform, task_id=task_id)

            # The router publishes SUCCESS only after the complete note is durable.
            frames = []
            for item in self.frame_evidence:
                clean = {key: value for key, value in item.items() if key not in ('path', 'fingerprint')}
                if item.get('path') and self.run_dir:
                    clean['path'] = Path(item['path']).resolve().relative_to(self.run_dir.resolve()).as_posix()
                clean['source_spans'] = [dict(start=seg.start, end=seg.end, text=seg.text)
                                         for seg in transcript.segments
                                         if seg.start-1 <= item['time'] <= seg.end+1]
                frames.append(clean)
            screenshot_evidence = self.run_dir / 'screenshot_evidence.json' if self.run_dir else None
            evidence = dict(schema_version=1, frame_mode=frame_mode, duration=self.video_duration,
                            video_image_ranges=list(self.video_image_ranges or []),
                            frames=frames, screenshots=json.loads(screenshot_evidence.read_text(encoding='utf-8'))
                            if screenshot_evidence and screenshot_evidence.is_file() else [])
            if recorder and owns_recorder:
                recorder.finish('succeeded')
            return NoteResult(markdown=markdown, transcript=transcript, audio_meta=audio_meta, evidence=evidence,
                              note_title=note_title, note_title_set=note_title_set)

        except Exception as exc:
            if getattr(exc, 'cancelled', False):
                raise
            note_diagnostics.record_failure(task_id, exc)
            if recorder:
                try:
                    recorder.finish('failed', exc)
                except Exception as audit_exc:
                    logger.warning('生成用量记录失败：%s', type(audit_exc).__name__)
            logger.error(f"生成笔记流程异常 (task_id={task_id})：{exc}", exc_info=True)
            try:
                self._update_status(task_id, TaskStatus.FAILED, message=str(exc))
            except Exception as status_exc:
                note_diagnostics.record_event(task_id, 'status_write_failed', error_type=type(status_exc).__name__)
                logger.warning('失败状态写入失败：%s', type(status_exc).__name__)
            return None

    @staticmethod
    def _auto_note_title(task_id, gpt, audio_meta, markdown, platform, output_language):
        """Name the note from content already generated; returns (entry, set).

        Naming is optional: any failure here leaves the name unchanged and never fails the note.
        """
        try:
            from app.services import note_naming
            existing = note_storage.get_task(task_id) if task_id else None
            if note_naming.is_manual((existing or {}).get("note_title")):
                return None, False
            mode = note_naming.read_settings(note_storage.ROOT)["mode"]
            title = note_naming.auto_title(
                mode,
                source_title=str(getattr(audio_meta, "title", "") or ""),
                platform=platform or "",
                gpt=gpt,
                note=markdown,
                output_language=output_language,
            )
            return title, True
        except Exception as exc:
            if getattr(exc, "cancelled", False):
                raise
            logger.warning("笔记自动命名跳过：%s", type(exc).__name__)
            return None, False

    @staticmethod
    def delete_note(video_id: str, platform: str) -> int:
        """
        删除数据库中对应 video_id 与 platform 的任务记录

        :param video_id: 视频 ID
        :param platform: 平台标识
        :return: 删除的记录数
        """
        logger.info(f"删除笔记记录 (video_id={video_id}, platform={platform})")
        return delete_task_by_video(video_id, platform)

    # ---------------- 私有方法 ----------------

    def _init_transcriber(self) -> Transcriber:
        """
        根据环境变量 TRANSCRIBER_TYPE 动态获取并实例化转写器
        """
        from app.transcriber import transcriber_provider as _tp

        if self.transcriber_type not in _tp._transcribers:
            logger.error(f"未找到支持的转写器：{self.transcriber_type}")
            raise Exception(f"不支持的转写器：{self.transcriber_type}")

        logger.info(f"使用转写器：{self.transcriber_type}")
        factory = get_transcriber if callable(get_transcriber) else _tp.get_transcriber
        return factory(
            transcriber_type=self.transcriber_type,
            model_size=self.model_size,
        )

    def _get_gpt(self, model_name: Optional[str], provider_id: Optional[str]) -> GPT:
        """
        根据 provider_id 获取对应的 GPT 实例
        :param model_name: GPT 模型名称
        :param provider_id: 供应商 ID
        :return: GPT 实例
        """
        from app.gpt.gpt_factory import GPTFactory

        provider = ProviderService.get_provider_by_id(provider_id)
        if not provider:
            logger.error(f"[get_gpt] 未找到模型供应商: provider_id={provider_id}")
            raise ProviderError(code=ProviderErrorEnum.NOT_FOUND,message=ProviderErrorEnum.NOT_FOUND.message)
        logger.info(f"创建 GPT 实例 {provider_id}")
        config = ModelConfig(
            api_key=provider["api_key"],
            base_url=provider["base_url"],
            model_name=model_name,
            provider=provider["type"],
            name=provider["name"],
            protocol=provider.get("protocol") or "openai-chat",
        )
        return GPTFactory().from_config(config, backend_id=provider_id or "")

    def _get_downloader(self, platform: str) -> Downloader:
        """
        根据平台名称获取对应的下载器实例

        :param platform: 平台标识，需在 SUPPORT_PLATFORM_MAP 中
        :return: 对应的 Downloader 子类实例
        """
        downloader_cls = SUPPORT_PLATFORM_MAP.get(platform)
        logger.debug(f"实例化下载器 -  {platform}")
        instance = None
        if not downloader_cls:
            logger.error(f"不支持的平台：{platform}")
            raise NoteError(code=NoteErrorEnum.PLATFORM_NOT_SUPPORTED.code,
                            message=NoteErrorEnum.PLATFORM_NOT_SUPPORTED.message)
        try:
            instance = downloader_cls
        except Exception as e:
            logger.error(f"实例化下载器失败：{e}")


        logger.info(f"使用下载器：{downloader_cls.__class__}")
        return instance

    @staticmethod
    def _rate_wait_notifier(task_id: Optional[str], status: Union[str, TaskStatus]):
        """Show a provider rate-limit wait in the queue without recording a new stage."""
        def notify(seconds: float, reason: str):
            if not task_id:
                return
            from app.utils.rate_limit import wait_message
            try:
                from app.jobs.manager import get_job_manager
                status_text = status.value if isinstance(status, TaskStatus) else status
                get_job_manager().sync_task_status(task_id, status_text, stage_message=wait_message(seconds, reason))
            except Exception:
                logger.debug("限流等待状态同步失败 task_id=%s", task_id, exc_info=True)
        return notify

    @staticmethod
    def _update_status(task_id: Optional[str], status: Union[str, TaskStatus], message: Optional[str] = None):
        """
        创建或更新 {task_id}.status.json，记录当前任务状态

        :param task_id: 任务唯一 ID
        :param status: TaskStatus 枚举或自定义状态字符串
        :param message: 可选消息，用于记录失败原因等
        """
        if not task_id:
            return

        NOTE_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        status_file = note_storage.status_path(task_id)
        status_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            status_text = status.value if isinstance(status, TaskStatus) else status
            note_storage.write_status(task_id, status_text, message)
            try:
                from app.jobs.progress import set_current_stage
                set_current_stage(task_id, status_text)
            except Exception:
                pass
            try:
                from app.jobs.manager import get_job_manager
                get_job_manager().sync_task_status(task_id, status_text, stage_message=message)
            except Exception:
                pass
            logger.debug("状态文件写入成功: task_id=%s status=%s", task_id, status_text)
        except Exception as e:
            logger.error(f"写入状态文件失败 (task_id={task_id})：{e}")
            raise

    def _handle_exception(self, task_id, exc):
        note_diagnostics.record_failure(task_id, exc)
        logger.error(f"任务异常 (task_id={task_id})", exc_info=True)
        error_message = getattr(exc, 'detail', str(exc))
        if isinstance(error_message, dict):
            try:
                error_message = json.dumps(error_message, ensure_ascii=False)
            except:
                error_message = str(error_message)
        try:
            self._update_status(task_id, TaskStatus.FAILED, message=error_message)
        except Exception as status_exc:
            note_diagnostics.record_event(task_id, 'status_write_failed', error_type=type(status_exc).__name__)
            logger.warning('失败状态写入失败：%s', type(status_exc).__name__)

    def _download_media(
        self,
        downloader: Downloader,
        video_url: Union[str, HttpUrl],
        quality: DownloadQuality,
        audio_cache_file: Path,
        status_phase: TaskStatus,
        platform: str,
        output_path: Optional[str],
        screenshot: bool,
        video_understanding: bool,
        video_interval: int,
        grid_size: List[int],
        skip_download: bool = False,
    ) -> AudioDownloadResult | None:
        """
        1. 检查音频缓存；若不存在，则根据需要下载音频或视频（若需截图/可视化）。
        2. 如果需要视频，下载一次并保留路径；转写完成后再选取证据帧。
        3. 返回 AudioDownloadResult

        :param downloader: Downloader 实例
        :param video_url: 视频/音频链接
        :param quality: 音频下载质量
        :param audio_cache_file: 本地缓存 JSON 文件路径
        :param status_phase: 对应的状态枚举，如 TaskStatus.DOWNLOADING
        :param platform: 平台标识
        :param output_path: 下载输出目录（可为 None）
        :param screenshot: 是否需要在笔记中插入截图
        :param video_understanding: 是否需要生成缩略图
        :param video_interval: 视频截帧间隔
        :param grid_size: 缩略图网格尺寸
        :return: AudioDownloadResult 对象
        """
        task_id = _cache_task_id(audio_cache_file, "audio")
        self._update_status(task_id, status_phase)

        # 已有缓存，尝试加载
        if audio_cache_file.exists():
            logger.info(f"检测到音频缓存 ({audio_cache_file})，直接读取")
            try:
                data = json.loads(audio_cache_file.read_text(encoding="utf-8"))
                cached_audio = AudioDownloadResult(**data)
                cached_kind = (cached_audio.raw_info or {}).get("media_kind") if isinstance(cached_audio.raw_info, dict) else None
                if (screenshot or video_understanding) and cached_kind not in ("text_post", "audio"):
                    cached_video = Path(cached_audio.video_path) if cached_audio.video_path else None
                    if cached_video and cached_video.is_file():
                        self.video_path = cached_video
                    else:
                        video_path_str = downloader.download_video(video_url)
                        self.video_path = Path(video_path_str) if video_path_str else None
                    if self.video_path:
                        cached_audio.video_path = str(self.video_path)
                        audio_cache_file.write_text(json.dumps(asdict(cached_audio), ensure_ascii=False, indent=2), encoding='utf-8')
                return cached_audio
            except Exception as e:
                logger.warning(f"读取音频缓存失败，将重新下载：{e}")

        # 判断是否开启低码率本地回看缓存（仅视频平台生效，不阻断主流程）
        playback_cache_enabled = False
        if platform in ("bilibili", "youtube", "x", "kuaishou"):
            try:
                from app.services import system_maintenance

                playback_cache_enabled = bool(system_maintenance.get_playback_cache_policy().get("enabled"))
            except Exception:
                playback_cache_enabled = False

        # 有字幕且不需要截图/视频理解时，只提取元信息不下载文件（若开启回看缓存则静默补下低码率副本）
        if skip_download:
            logger.info("已有字幕，仅提取视频元信息（不下载音视频）")
            try:
                audio = downloader.download(
                    video_url=video_url,
                    quality=quality,
                    output_dir=output_path,
                    need_video=False,
                    skip_download=True,
                )
                media_kind = (audio.raw_info or {}).get("media_kind") if isinstance(audio.raw_info, dict) else None
                if playback_cache_enabled and media_kind not in ("text_post", "audio"):
                    try:
                        cached_v = downloader.download_video(video_url)
                        if cached_v:
                            self.video_path = Path(cached_v)
                            audio.video_path = str(self.video_path)
                            from app.services import system_maintenance

                            system_maintenance.enforce_playback_cache_policy()
                    except Exception as cache_exc:
                        logger.warning(f"低码率本地回看缓存下载失败（已忽略，不影响笔记生成）：{cache_exc}")
                audio_cache_file.write_text(
                    json.dumps(asdict(audio), ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                logger.info(f"元信息提取完成 ({audio_cache_file})")
                return audio
            except Exception as exc:
                logger.warning(f"元信息提取失败，将尝试完整下载: {exc}")

        # 判断是否需要下载视频
        need_video = screenshot or video_understanding or playback_cache_enabled
        if video_understanding and not grid_size:
            grid_size = [2, 2]

        if need_video:
            try:
                logger.info("开始下载视频")
                if not self.video_path or not self.video_path.is_file():
                    video_path_str = downloader.download_video(video_url)
                    if video_path_str:
                        self.video_path = Path(video_path_str)
                        logger.info(f"视频下载完成：{self.video_path}")
                        if playback_cache_enabled:
                            try:
                                from app.services import system_maintenance

                                system_maintenance.enforce_playback_cache_policy()
                            except Exception:
                                pass
                    else:
                        self.video_path = None
                        logger.info("当前来源无视频流，跳过本地视频下载")
                else:
                    logger.info(f"视频下载完成：{self.video_path}")

            except Exception as exc:
                if playback_cache_enabled and not (screenshot or video_understanding):
                    logger.warning(f"低码率本地回看缓存下载失败（已忽略，继续音频转写）：{exc}")
                    self.video_path = None
                else:
                    logger.error(f"视频下载失败：{exc}")
                    self._handle_exception(task_id, exc)
                    raise

        # 下载音频
        try:
            logger.info("开始下载音频")
            audio = downloader.download(
                video_url=video_url,
                quality=quality,
                output_dir=output_path,
                need_video=need_video,
            )
            if self.video_path:
                audio.video_path = str(self.video_path)
            audio_cache_file.write_text(json.dumps(asdict(audio), ensure_ascii=False, indent=2), encoding="utf-8")
            logger.info(f"音频下载并缓存成功 ({audio_cache_file})")
            return audio
        except Exception as exc:
            logger.error(f"音频下载失败：{exc}")
            self._handle_exception(task_id, exc)
            raise

    def _prepare_video_evidence(self, transcript, task_id, frame_mode='dynamic',
                                video_interval=0, grid_size=None, video_understanding=False, visual_enhanced=False):
        """One local extraction; images reach a model only for explicit video understanding."""
        _vr = globals().get("VideoReader")
        if _vr is None:
            from app.utils.video_reader import VideoReader as _vr

        run_dir = self.run_dir or Path('Temp') / 'note_jobs' / str(task_id) / uuid.uuid4().hex
        self.run_dir = run_dir
        reader = _vr(video_path=str(self.video_path), grid_size=tuple(grid_size or [2, 2]),
                             frame_interval=video_interval if video_interval > 0 else 6,
                             frame_mode=frame_mode, subtitle_segments=transcript.segments,
                             frame_budget=24 if visual_enhanced else 120, save_quality=80,
                             frame_dir=str(run_dir / 'frames'), grid_dir=str(run_dir / 'grids'),
                             manifest_path=str(run_dir / 'frame_evidence.json'))
        if video_understanding and visual_enhanced and frame_mode == 'dynamic' and hasattr(reader, 'extract_frames'):
            reader.extract_frames()
            self.frame_samples = getattr(reader, 'samples', None) or []
            if reader.evidence and all(item.get('path') for item in reader.evidence):
                self._smart_select_visual_frames(reader, grid_size or [2, 2], transcript.segments)
                return
        if video_understanding:
            urls = reader.run()
            if not urls:
                raise ValueError("未取得视频画面，无法执行视频视觉理解；请检查视频文件是否有效或关闭视频理解后重试")
            self.video_img_urls = list(urls)
            self.video_image_ranges = reader.grouped_ranges
        else:
            reader.extract_frames()
            self.video_image_ranges = []
        self.frame_evidence = reader.evidence
        self.frame_samples = getattr(reader, 'samples', None) or []
        self.video_duration = reader.duration

    def _smart_select_visual_frames(self, reader, grid_size, segments):
        """Rank local candidates before constructing model inputs; never send discarded frames."""
        import base64
        from io import BytesIO
        from PIL import Image
        from app.utils.dynamic_frames import frame_information_density, frame_metrics, select_keyframes

        rows, cols = grid_size
        if not (1 <= rows <= 8 and 1 <= cols <= 8 and rows * cols <= 24):
            raise ValueError("视觉网格尺寸超出范围")
        samples, previous = [], None
        for item in sorted(reader.evidence, key=lambda x: x['time']):
            path = Path(item['path']).resolve()
            path.relative_to((self.run_dir / 'frames').resolve())
            with Image.open(path) as im:
                gray = im.convert('L').resize((256, 144))
            g, local, fraction = frame_metrics(previous, gray) if previous is not None else (0, 0, 0)
            sample = dict(item, info_density=frame_information_density(gray))
            sample.setdefault('global_change', g)
            sample.setdefault('local_change', local)
            sample.setdefault('changed_tile_fraction', fraction)
            samples.append(sample)
            previous = gray
        frames = select_keyframes(samples, reader.duration, budget=24,
                                  subtitle_segments=segments, visual_enhanced=True)
        if not frames:
            raise ValueError("未取得有效视觉证据")
        urls, spans = [], []
        size = rows * cols
        for offset in range(0, len(frames), size):
            batch = frames[offset:offset + size]
            grid = Image.new('RGB', (640 * cols, 360 * ((len(batch) + cols - 1) // cols)))
            for i, item in enumerate(batch):
                with Image.open(item['path']) as image:
                    image.thumbnail((640, 360))
                    grid.paste(image.convert('RGB'), (640 * (i % cols), 360 * (i // cols)))
            stream = BytesIO()
            grid.save(stream, 'JPEG', quality=80)
            urls.append('data:image/jpeg;base64,' + base64.b64encode(stream.getvalue()).decode('ascii'))
            spans.append(dict(start=batch[0]['time'], end=min(reader.duration, batch[-1]['time'] + .001)))
        self.video_img_urls, self.video_image_ranges = urls, spans
        self.frame_evidence, self.video_duration = frames, reader.duration


    def _prepare_local_image_evidence(self, local_images: list[dict]) -> None:
        """将纯图文推文等来源的本地化配图直接编码注入多模态输入（零 FFmpeg 依赖）。"""
        from app.downloaders.x_downloader import encode_local_image_data_url

        encoded_urls: list[str] = []
        for item in local_images:
            if not isinstance(item, dict):
                continue
            local_path = item.get("local_path")
            if not local_path:
                continue
            data_url = encode_local_image_data_url(local_path)
            if data_url:
                encoded_urls.append(data_url)
        self.video_img_urls = encoded_urls
        self.video_image_ranges = None if encoded_urls else []


    def _get_transcript(
        self,
        downloader: Downloader,
        video_url: str,
        audio_file: str,
        transcript_cache_file: Path,
        status_phase: TaskStatus,
        task_id: Optional[str] = None,
    ) -> TranscriptResult | None:
        """
        优先获取平台字幕，没有则 fallback 到音频转写

        :param downloader: 下载器实例
        :param video_url: 视频链接
        :param audio_file: 音频文件路径（用于 fallback 转写）
        :param transcript_cache_file: 缓存文件路径
        :param status_phase: 状态枚举
        :param task_id: 任务 ID
        :return: TranscriptResult 对象
        """
        self._update_status(task_id, status_phase)

        # 已有缓存，直接返回
        if transcript_cache_file.exists():
            logger.info(f"检测到转写缓存 ({transcript_cache_file})，尝试读取")
            try:
                return _read_transcript_cache(transcript_cache_file)
            except Exception as e:
                logger.warning(f"加载转写缓存失败，将重新获取：{e}")

        # 1. 先尝试获取平台字幕
        logger.info("尝试获取平台字幕...")
        try:
            transcript = downloader.download_subtitles(video_url)
            if transcript and transcript.segments:
                logger.info(f"成功获取平台字幕，共 {len(transcript.segments)} 段")
                # 缓存结果
                transcript_cache_file.write_text(
                    json.dumps(asdict(transcript), ensure_ascii=False, indent=2),
                    encoding="utf-8"
                )
                return transcript
            else:
                logger.info("平台无可用字幕，将使用音频转写")
        except Exception as e:
            logger.warning(f"获取平台字幕失败: {e}，将使用音频转写")

        # 2. Fallback 到音频转写
        return self._transcribe_audio(
            audio_file=audio_file,
            transcript_cache_file=transcript_cache_file,
            status_phase=status_phase,
        )

    def _transcribe_audio(
        self,
        audio_file: str,
        transcript_cache_file: Path,
        status_phase: TaskStatus,
    ) -> TranscriptResult | None:
        """
        1. 检查转写缓存；若存在则尝试加载，否则调用转写器生成并缓存。
        2. 返回 TranscriptResult 对象

        :param audio_file: 音频文件本地路径
        :param transcript_cache_file: 转写结果缓存路径
        :param status_phase: 对应的状态枚举，如 TaskStatus.TRANSCRIBING
        :return: TranscriptResult 对象
        """
        task_id = _cache_task_id(transcript_cache_file, "transcript")
        self._update_status(task_id, status_phase)

        # 已有缓存，尝试加载
        if transcript_cache_file.exists():
            logger.info(f"检测到转写缓存 ({transcript_cache_file})，尝试读取")
            try:
                return _read_transcript_cache(transcript_cache_file)
            except Exception as e:
                logger.warning(f"加载转写缓存失败，将重新转写：{e}")

        # 调用转写器
        try:
            logger.info("开始转写音频")
            if self.transcriber is None:
                self.transcriber = self._init_transcriber()
            if getattr(self, 'transcriber_type', None) == 'groq':
                transcript = self.transcriber.transcript(file_path=audio_file,
                    cancel_check=getattr(self, 'generation_cancel_check', None),
                    on_rate_wait=self._rate_wait_notifier(task_id, status_phase))
            else:
                transcript = self.transcriber.transcript(file_path=audio_file)
            if not transcript or not transcript.segments or not transcript.full_text.strip():
                raise ValueError('转写引擎未返回有效文本和时间戳，未调用笔记生成模型；请检查音轨或转写服务')
            transcript_cache_file.write_text(json.dumps(asdict(transcript), ensure_ascii=False, indent=2), encoding="utf-8")
            logger.info(f"转写并缓存成功 ({transcript_cache_file})")
            return transcript
        except Exception as exc:
            if getattr(exc, 'cancelled', False):
                raise
            logger.error(f"音频转写失败：{exc}")
            self._handle_exception(task_id, exc)
            raise

    def _summarize_text(
        self,
        audio_meta: AudioDownloadResult,
        transcript: TranscriptResult,
        gpt: GPT,
        markdown_cache_file: Path,
        link: bool,
        screenshot: bool,
        formats: List[str],
        style: Optional[str],
        extras: Optional[str],
        video_img_urls: List[str],
        output_language: str = "zh-CN",
        errata_context: Optional[str] = None,
    ) -> str | None:
        """
        调用 GPT 对转写结果进行总结，生成 Markdown 文本并缓存。

        :param audio_meta: AudioDownloadResult 元信息
        :param transcript: TranscriptResult 转写结果
        :param gpt: GPT 实例
        :param markdown_cache_file: Markdown 缓存路径
        :param link: 是否在笔记中插入链接
        :param screenshot: 是否在笔记中生成截图占位
        :param formats: 包含 'link' 或 'screenshot' 的列表
        :param style: GPT 输出风格
        :param extras: GPT 额外参数
        :return: 生成的 Markdown 字符串
        """
        task_id = _cache_task_id(markdown_cache_file, "markdown")
        self._update_status(task_id, TaskStatus.SUMMARIZING)

        raw_info = audio_meta.raw_info if isinstance(audio_meta.raw_info, dict) else {}
        media_kind = str(raw_info.get("media_kind") or "video")
        # 仅在音视频来源时把原帖正文作为独立背景上下文补充，纯图文来源正文已在 transcript 中
        post_context = (
            raw_info.get("post_context")
            if media_kind != "text_post" and isinstance(raw_info.get("post_context"), str)
            else None
        )

        source = GPTSource(
            title=audio_meta.title,
            segment=transcript.segments,
            tags=raw_info.get("tags", []),
            screenshot=screenshot,
            video_img_urls=video_img_urls,
            video_image_ranges=self.video_image_ranges,
            link=link,
            _format=formats,
            style=style,
            extras=extras,
            checkpoint_key=task_id,
            frame_evidence=[{key: value for key, value in item.items() if key not in ('path', 'fingerprint')}
                            for item in self.frame_evidence],
            structured=True,
            output_language=output_language,
            post_context=post_context,
            **({'errata_context': errata_context} if errata_context else {}),
        )

        try:
            markdown = gpt.summarize(source)
            markdown_cache_file.write_text(markdown, encoding="utf-8")
            logger.info(f"GPT 总结并缓存成功 ({markdown_cache_file})")
            return markdown
        except Exception as exc:
            if getattr(exc, 'cancelled', False):
                raise
            logger.error(f"GPT 总结失败：{exc}")
            self._handle_exception(task_id, exc)
            raise

    def _post_process_markdown(
        self,
        markdown: str,
        video_path: Optional[Path],
        formats: List[str],
        audio_meta: AudioDownloadResult,
        platform: str,
    ) -> str:
        """
        对生成的 Markdown 做后期处理：插入截图和/或插入链接。

        :param markdown: 原始 Markdown 字符串
        :param video_path: 本地视频路径（可为 None）
        :param formats: 包含 'link' 或 'screenshot' 的列表
        :param audio_meta: AudioDownloadResult 元信息，用于链接替换
        :param platform: 平台标识，用于链接替换
        :return: 处理后的 Markdown 字符串
        """
        from app.models.structured_note import extract_structured_note_json

        raw_info = audio_meta.raw_info if isinstance(audio_meta.raw_info, dict) else {}
        local_images = raw_info.get("local_images") if isinstance(raw_info.get("local_images"), list) else []

        structured_doc = extract_structured_note_json(
            markdown,
            fallback_title=audio_meta.title or "",
            platform=platform or "",
            video_id=audio_meta.video_id or "",
        )
        if structured_doc is not None:
            if "screenshot" in formats and video_path:
                structured_doc = self._insert_structured_screenshots(structured_doc, video_path)
            elif "screenshot" in formats and local_images:
                structured_doc = self._insert_local_post_images(structured_doc, local_images)
            return json.dumps(structured_doc, ensure_ascii=False)

        if "screenshot" in formats and video_path:
            markdown = self._insert_screenshots(markdown, video_path)
        elif "screenshot" in formats and local_images:
            img_lines = [
                f"![{item.get('caption') or '原帖配图'}]({item['web_url']})"
                for item in local_images
                if isinstance(item, dict) and item.get("web_url")
            ]
            if img_lines:
                markdown = markdown.rstrip() + "\n\n## 原帖配图\n\n" + "\n\n".join(img_lines)

        if "link" in formats:
            try:
                markdown = replace_content_markers(markdown, video_id=audio_meta.video_id, platform=platform)
            except Exception as e:
                logger.warning(f"链接插入失败，跳过该步骤：{e}")

        return markdown

    def _check_tutorial(self, markdown: str, audio_meta: AudioDownloadResult, transcript: TranscriptResult) -> str:
        """对照字幕标出待核对的数值和可能漏掉的操作；核对本身出错不影响笔记。"""
        from app.models.structured_note import extract_structured_note_json, iter_steps
        from app.utils.tutorial_checks import check_tutorial

        try:
            doc = extract_structured_note_json(markdown) if str(markdown).lstrip().startswith("{") else None
            if doc is None or not any(True for _ in iter_steps(doc)):
                return markdown
            raw_info = audio_meta.raw_info if isinstance(audio_meta.raw_info, dict) else {}
            context = "\n".join(str(value) for value in (audio_meta.title, raw_info.get("tags"), raw_info.get("post_context")) if value)
            check_tutorial(doc, transcript.segments, context=context, visual=bool(self.video_img_urls))
            return json.dumps(doc, ensure_ascii=False)
        except Exception as exc:
            logger.warning("教程核对跳过：%s", type(exc).__name__)
            return markdown

    @staticmethod
    def _insert_local_post_images(doc: dict, local_images: list[dict]) -> dict:
        """为纯图文/长文结构化笔记安全插入本地化配图（零 FFmpeg 依赖）。"""
        valid_images = [
            item for item in local_images
            if isinstance(item, dict) and str(item.get("web_url") or "").strip()
        ]
        if not valid_images:
            return doc

        used = 0
        sections = doc.get("sections") or []
        for section in sections:
            blocks = section.get("blocks") or []
            kept_blocks = []
            for block in blocks:
                if block.get("type") == "screenshot" and not block.get("image_url"):
                    if used < len(valid_images):
                        img = valid_images[used]
                        used += 1
                        block["timestamp"] = 0
                        block["label"] = block.get("label") or f"原帖配图 {used}"
                        block["image_url"] = str(img["web_url"])
                        if not block.get("caption"):
                            block["caption"] = str(img.get("caption") or f"原帖配图 {used}")
                        kept_blocks.append(block)
                    # 多余的空截图占位安全移除
                    continue
                kept_blocks.append(block)
            section["blocks"] = kept_blocks

        remaining = valid_images[used:]
        if remaining and sections:
            target_section = sections[0]
            target_blocks = target_section.setdefault("blocks", [])
            for idx, img in enumerate(remaining, used + 1):
                target_blocks.append({
                    "type": "screenshot",
                    "timestamp": 0,
                    "label": f"原帖配图 {idx}",
                    "caption": str(img.get("caption") or f"原帖配图 {idx}"),
                    "image_url": str(img["web_url"]),
                })
        return doc

    def _take_screenshot(self, video_path: Path, actual_ts: float, index: int) -> str:
        """Save one frame into the note's images folder and return its file name."""
        if not self.run_dir:
            raise RuntimeError("Missing isolated screenshot directory")
        images = self.run_dir / "images"
        # The evidence step already extracted its frames from the video at full size and quality.
        saved = next((Path(item["path"]) for item in self.frame_evidence
                      if item["time"] == actual_ts and item.get("path")), None)
        if saved and saved.is_file() and saved.stat().st_size:
            images.mkdir(parents=True, exist_ok=True)
            return Path(shutil.copyfile(saved, images / f"screenshot_{index:03}_{uuid.uuid4()}.jpg")).name
        _gen_shot = globals().get("generate_screenshot")
        if not callable(_gen_shot):
            from app.utils.video_helper import generate_screenshot as _gen_shot
        path = Path(_gen_shot(str(video_path), str(images), max(0, actual_ts - .001), index))
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError('Screenshot output is missing or empty')
        return path.name

    def _insert_structured_screenshots(self, doc: dict, video_path: Path) -> dict:
        if not self.video_duration:
            import ffmpeg
            from ffmpeg_helper import find_ffmpeg_binary
            self.video_duration = float(ffmpeg.probe(str(video_path), cmd=find_ffmpeg_binary('ffprobe'))['format']['duration'])
        outcomes = []
        idx = 0
        for section in doc.get("sections") or []:
            for block in section.get("blocks") or []:
                if block.get("type") != "screenshot" or block.get("image_url"):
                    continue
                ts = int(block.get("timestamp") or 0)
                try:
                    actual_ts = nearest_candidate(ts, self.frame_evidence, self.video_duration)
                    filename = self._take_screenshot(video_path, actual_ts, idx)
                    img_url = f"images/{filename}"
                    block["timestamp"] = int(round(actual_ts))
                    block["label"] = f"{int(actual_ts // 60):02d}:{int(actual_ts % 60):02d}"
                    block["image_url"] = img_url
                    if not block.get("caption"):
                        block["caption"] = f"视频截图 {int(actual_ts // 60):02d}:{actual_ts % 60:06.3f}"
                    outcomes.append(dict(requested_time=ts, actual_time=actual_ts, path=img_url, success=True))
                except Exception as exc:
                    logger.error(f"生成截图失败 (timestamp={ts})：{exc}")
                    outcomes.append(dict(requested_time=ts, success=False, error=str(exc)))
                    if self.run_dir:
                        self.run_dir.mkdir(parents=True, exist_ok=True)
                        (self.run_dir / 'screenshot_evidence.json').write_text(json.dumps(outcomes, ensure_ascii=False, indent=2), encoding='utf-8')
                    raise
                idx += 1
        outcomes += self._insert_step_screenshots(doc, video_path, idx)
        if self.run_dir and outcomes:
            (self.run_dir / 'screenshot_evidence.json').write_text(json.dumps(outcomes, ensure_ascii=False, indent=2), encoding='utf-8')
        return doc

    def _step_shot_time(self, step: dict, limit: float) -> tuple[float, str]:
        """(time, fingerprint) of the frame that shows this step's result."""
        shot, start, end = step["screenshot"], step.get("start"), step.get("end")
        if start is None:
            return nearest_candidate(shot["timestamp"], self.frame_evidence, self.video_duration), ''
        # 模型看过画面并点名某一刻时，以它为准；否则时间只来自字幕，不可靠。
        if self.video_img_urls and shot["timestamp"] != end and start <= shot["timestamp"] < limit:
            picked = nearest_candidate(shot["timestamp"], self.frame_evidence, self.video_duration)
            if start <= picked < limit:
                return picked, ''
        samples = getattr(self, 'frame_samples', None) or self.frame_evidence
        found = step_frame(start, end, limit, samples, self.video_duration)
        if found:
            return found['time'], found.get('fingerprint') or ''
        return min(max(0.0, float(end)), max(0.0, self.video_duration - .5)), ''

    def _insert_step_screenshots(self, doc: dict, video_path: Path, index: int) -> list[dict]:
        from app.models.structured_note import format_timecode, iter_steps

        steps = [step for _, _, step in iter_steps(doc)]
        starts = sorted({step["start"] for step in steps if step.get("start") is not None})
        outcomes: list[dict] = []
        requested, last_print = 0, None

        def place(shot: dict, actual: float, wanted: int) -> bool:
            nonlocal index
            try:
                name = self._take_screenshot(video_path, actual, index)
            except Exception as exc:
                logger.error(f"生成步骤截图失败 (timestamp={actual})：{exc}")
                outcomes.append(dict(requested_time=wanted, success=False, error=str(exc)))
                return False
            index += 1
            shot.update(timestamp=int(round(actual)), label=format_timecode(actual), image_url=f"images/{name}")
            outcomes.append(dict(requested_time=wanted, actual_time=actual, path=shot["image_url"], success=True))
            return True

        cover = (doc.get("task") or {}).get("image")
        if cover and not cover.get("image_url"):
            requested += 1
            if not place(cover, nearest_candidate(cover["timestamp"], self.frame_evidence, self.video_duration), cover["timestamp"]):
                doc["task"].pop("image")
        for step in steps:
            shot = step.get("screenshot")
            if not shot or shot.get("image_url"):
                continue
            end = step["end"] if step.get("end") is not None else shot["timestamp"]
            following = next((value for value in starts if step.get("start") is not None and value > step["start"]), None)
            limit = end + 15.0 if following is None else max(min(end + 15.0, float(following)), end + 1.0)
            actual, fingerprint = self._step_shot_time(step, limit)
            # 画面和上一张完全相同，再配一次没有信息。
            if fingerprint and fingerprint == last_print:
                step.pop("screenshot")
                continue
            requested += 1
            if place(shot, actual, shot["timestamp"]):
                last_print = fingerprint or None
            else:
                step.pop("screenshot")
        if requested and not any(item["success"] for item in outcomes):
            raise RuntimeError(outcomes[-1]["error"])
        return outcomes

    def _insert_screenshots(self, markdown: str, video_path: Path) -> str | None | Any:
        """
        扫描 Markdown 文本中所有 Screenshot 标记，并替换为实际生成的截图链接。

        :param markdown: 含有 *Screenshot-mm:ss 或 Screenshot-[mm:ss] 标记的 Markdown 文本
        :param video_path: 本地视频文件路径
        :return: 替换后的 Markdown 字符串
        """
        matches: List[Tuple[str, int]] = extract_screenshot_timestamps(markdown)
        if not self.video_duration:
            import ffmpeg
            from ffmpeg_helper import find_ffmpeg_binary
            self.video_duration = float(ffmpeg.probe(str(video_path), cmd=find_ffmpeg_binary('ffprobe'))['format']['duration'])
        outcomes = []
        for idx, (marker, ts) in enumerate(matches):
            try:
                actual_ts = nearest_candidate(ts, self.frame_evidence, self.video_duration)
                filename = self._take_screenshot(video_path, actual_ts, idx)
                img_url = f"images/{filename}"
                markdown = markdown.replace(marker, f"![视频截图 {int(actual_ts//60):02d}:{actual_ts%60:06.3f}]({img_url})", 1)
                outcomes.append(dict(requested_time=ts, actual_time=actual_ts, path=img_url, success=True))
            except Exception as exc:
                logger.error(f"生成截图失败 (timestamp={ts})：{exc}")
                outcomes.append(dict(requested_time=ts, success=False, error=str(exc)))
                if self.run_dir:
                    self.run_dir.mkdir(parents=True, exist_ok=True)
                    (self.run_dir / 'screenshot_evidence.json').write_text(json.dumps(outcomes, ensure_ascii=False, indent=2), encoding='utf-8')
                raise
        if self.run_dir:
            (self.run_dir / 'screenshot_evidence.json').write_text(json.dumps(outcomes, ensure_ascii=False, indent=2), encoding='utf-8')
        return markdown

    @staticmethod
    def _extract_screenshot_timestamps(markdown: str) -> List[Tuple[str, int]]:
        """
        从 Markdown 文本中提取所有 '*Screenshot-mm:ss' 或 'Screenshot-[mm:ss]' 标记，
        返回 [(原始标记文本, 时间戳秒数), ...] 列表。

        :param markdown: 原始 Markdown 文本
        :return: 标记与对应时间戳秒数的列表
        """
        return extract_screenshot_timestamps(markdown)

    def _save_metadata(self, video_id: str, platform: str, task_id: str) -> None:
        """
        将生成的笔记任务记录插入数据库

        :param video_id: 视频 ID
        :param platform: 平台标识
        :param task_id: 任务 ID
        """
        try:
            insert_video_task(video_id=video_id, platform=platform, task_id=task_id)
            logger.info(f"已保存任务记录到数据库 (video_id={video_id}, platform={platform}, task_id={task_id})")
        except Exception as e:
            logger.error(f"保存任务记录失败：{e}")
