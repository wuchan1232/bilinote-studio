# app/routers/note.py
import json
import io
import re
import hashlib
import os
import uuid
import shutil
import threading
from pathlib import Path
from typing import Optional, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, BackgroundTasks, UploadFile, File
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, validator, field_validator, model_validator
from app.models.generation_options import GenerationOptions
from dataclasses import asdict
from contextlib import contextmanager
from datetime import datetime

from app.db.video_task_dao import get_task_by_video
from app.enums.exception import NoteErrorEnum
from app.enums.note_enums import DownloadQuality
from app.exceptions.note import NoteError
from app.services.note import NoteGenerator, logger, _read_transcript_cache
from app.services import note_storage
from app.services import note_diagnostics
from app.services.task_serial_executor import note_submissions, task_serial_executor
from app.utils.response import ResponseWrapper as R
from app.utils.url_parser import detect_video_platform, extract_video_id, normalize_video_url
from app.validators.video_url_validator import is_supported_video_url
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import StreamingResponse
from app.enums.task_status_enums import TaskStatus
from app.services.media_io import save_upload, fetch_cover

# from app.services.downloader import download_raw_audio
# from app.services.whisperer import transcribe_audio

router = APIRouter()
_active_tasks = set()
_active_requests = {}
_active_lock = threading.RLock()


class RecordRequest(BaseModel):
    video_id: str
    platform: str


class VideoRequest(BaseModel):
    video_url: str
    platform: Optional[str] = None
    quality: DownloadQuality
    screenshot: Optional[bool] = False
    link: Optional[bool] = False
    model_name: str
    provider_id: str
    task_id: Optional[str] = None
    # Preserve this attempt ID across transport retries; renew for explicit regeneration.
    request_id: Optional[str] = None
    format: Optional[list] = []
    style: str = None
    extras: Optional[str]=None
    video_understanding: Optional[bool] = False
    smart_visual_keyframes: Optional[bool] = False
    bilibili_errata: Optional[bool] = False
    video_interval: Optional[int] = 0
    grid_size: Optional[list] = []
    frame_mode: Literal['dynamic', 'fixed'] = 'dynamic'
    output_language: Literal['zh-CN', 'source'] = 'zh-CN'
    generation_options: GenerationOptions = Field(default_factory=GenerationOptions)
    # 客户端（如浏览器插件）已经在用户浏览器里抓到字幕，直接传给后端复用，
    # 跳过 download_subtitles 和音频转写。形如：
    #   {"language": "zh", "full_text": "...", "segments": [{"start","end","text"}, ...]}
    prefetched_transcript: Optional[dict] = None

    @model_validator(mode="before")
    @classmethod
    def normalize_url(cls, data):
        # 自动从分享口令/混合文案提取首个有效 URL 或裸 BV 号，剥离追踪参数并自动纠偏平台。
        if isinstance(data, dict) and data.get("video_url"):
            raw_url = str(data["video_url"])
            raw_platform = str(data.get("platform") or "").strip().lower()
            cleaned = normalize_video_url(raw_url)
            detector = globals().get("detect_video_platform")
            detected = detector(cleaned) if callable(detector) else None
            if detected:
                data["video_url"] = cleaned
                data["platform"] = detected
            elif raw_platform != "local":
                data["video_url"] = cleaned
        return data

    @field_validator("video_url")
    def validate_supported_url(cls, v):
        url = str(v)
        parsed = urlparse(url)
        if parsed.scheme in ("http", "https"):
            # 是网络链接，继续用原有平台校验
            if not is_supported_video_url(url):
                raise NoteError(code=NoteErrorEnum.PLATFORM_NOT_SUPPORTED.code,
                                message=NoteErrorEnum.PLATFORM_NOT_SUPPORTED.message)

        return v


NOTE_OUTPUT_DIR = os.getenv("NOTE_OUTPUT_DIR", "note_results")
UPLOAD_DIR = "uploads"


def save_note_to_file(task_id: str, note):
    return note_storage.save_result(task_id, note)


def _persist_prefetched_transcript(task_id: str, transcript: dict) -> None:
    note_storage.valid_id(task_id)
    """把客户端预取的字幕写到 NoteGenerator 期望的转写缓存文件里。

    NoteGenerator.generate 会优先读 <task_id>_transcript.json，命中即跳过 download_subtitles
    与音频转写流程。要求字段：language(可空)/full_text/segments[{start,end,text}]
    """
    segments = transcript.get("segments") or []
    cleaned_segments = []
    for s in segments:
        text = (s.get("text") or "").strip()
        if not text:
            continue
        cleaned_segments.append({
            "start": float(s.get("start", 0)),
            "end": float(s.get("end", 0)),
            "text": text,
        })
    if not cleaned_segments:
        raise ValueError("prefetched_transcript 没有可用的 segments")

    full_text = transcript.get("full_text") or " ".join(s["text"] for s in cleaned_segments)
    payload = {
        "language": transcript.get("language") or "zh",
        "full_text": full_text,
        "segments": cleaned_segments,
    }

    target = note_storage.cache_path(task_id, "transcript")
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    logger.info(f"已写入客户端预取字幕缓存: {target} ({len(cleaned_segments)} 段)")


@contextmanager
def claim_note(task_id: str):
    """队列任务执行期间登记为活跃，防止同一篇笔记被重复提交、编辑或删除。"""
    with _active_lock:
        if task_id in _active_tasks:
            raise RuntimeError("此笔记正在生成，请等待完成后再试")
        _active_tasks.add(task_id)
    try:
        yield
    finally:
        with _active_lock:
            _active_tasks.discard(task_id)


def _queued_job(task_id: str):
    from app.jobs.manager import get_job_manager

    return get_job_manager().get_queued_job_for_task(task_id)


def run_note_task(task_id: str, video_url: str, platform: str, quality: DownloadQuality,
                  link: bool = False, screenshot: bool = False, model_name: str = None, provider_id: str = None,
                  _format: list = None, style: str = None, extras: str = None, video_understanding: bool = False,
                  video_interval=0, grid_size=[], frame_mode='dynamic', generation_options=None, request_id=None,
                  output_language: str = 'zh-CN', smart_visual_keyframes=False, bilibili_errata=False
                  ):

    run_dir = Path("Temp") / "note_jobs" / task_id / uuid.uuid4().hex
    recorder = None
    def _execute_note_task():
        note_storage.check_cancellation(task_id, request_id)
        NoteGenerator._update_status(task_id, TaskStatus.PARSING, message="初始化处理器与解析来源")
        generator = NoteGenerator()
        generator.run_dir = run_dir
        generator.generation_recorder = recorder
        generator.generation_cancel_check = lambda: note_storage.check_cancellation(task_id, request_id)
        return generator.generate(
            video_url=video_url,
            platform=platform,
            quality=quality,
            task_id=task_id,
            model_name=model_name,
            provider_id=provider_id,
            link=link,
            _format=_format,
            style=style,
            extras=extras,
            screenshot=screenshot,
            video_understanding=video_understanding,
            smart_visual_keyframes=smart_visual_keyframes,
            bilibili_errata=bilibili_errata,
            video_interval=video_interval,
            grid_size=grid_size,
            frame_mode=frame_mode,
            generation_options=generation_options,
            request_id=request_id,
            output_language=output_language,
        )

    try:
        if generation_options is not None:
            from app.services.generation_usage import GenerationUsageRecorder
            recorder = GenerationUsageRecorder(task_id, generation_options, request_id=request_id,
                                                model=model_name, provider_id=provider_id)
        if not model_name or not provider_id:
            raise ValueError("请选择模型和提供者")
        logger.info(f"任务进入执行队列 (task_id={task_id})")
        note = task_serial_executor.run(_execute_note_task)
        if not note or not note.markdown:
            if recorder and recorder.data['status'] == 'running':
                recorder.finish('failed')
            logger.warning(f"任务 {task_id} 执行失败，保留诊断文件")
            note_storage.set_status(task_id, "FAILED")
            return
        # Cancellation and committing a completed version have one ordering.
        # Once saving has begun, the endpoint must not promise cancellation.
        with _active_lock:
            note_storage.check_cancellation(task_id, request_id)
            saved = note_storage.save_result(task_id, note, staging=run_dir)
        _sync_concepts(task_id)
        if recorder:
            versions = saved.get('markdown') or []
            if versions and isinstance(versions[0], dict):
                recorder.bind_version(versions[0].get('ver_id'))
            recorder.finish('succeeded')
        # 笔记已保存，翻译在后台进行；先登记再报告完成，界面打开笔记时就能看到进度
        from app.services.caption_translation import auto_start
        auto_start(task_id, output_language)
        NoteGenerator._update_status(task_id, TaskStatus.SUCCESS)
        note_storage.complete_save_recovery(task_id)
        try:
            from app.services.vector_store import VectorStoreManager
            VectorStoreManager().index_task(task_id)
        except Exception as e:
            logger.warning(f"向量索引失败（不影响笔记）: {e}")
        if run_dir.exists():
            try:
                (run_dir / "cleanup_pending.json").write_text(json.dumps({"task_id": task_id}), encoding="utf-8")
                shutil.rmtree(run_dir)
            except OSError as e:
                logger.warning(f"临时截图清理待重试: {run_dir}: {e}")
    except Exception as e:
        if getattr(e, 'cancelled', False):
            if recorder:
                recorder.finish('cancelled')
            note_storage.write_status(task_id, 'FAILED', str(e), cancelled=True)
            note_diagnostics.record_event(task_id, 'generation_cancelled')
            try:
                from app.jobs.manager import get_job_manager
                get_job_manager().sync_task_status(task_id, "CANCELLED", stage_message=str(e), cancelled=True)
            except Exception:
                pass
            return
        note_diagnostics.record_failure(task_id, e)
        if recorder:
            try:
                recorder.finish('failed', e)
            except Exception:
                note_diagnostics.record_event(task_id, 'storage_failure', target='metadata')
        logger.exception("笔记结果保存失败 (task_id=%s)", task_id)
        try:
            NoteGenerator._update_status(task_id, TaskStatus.FAILED, message=str(e))
        except Exception:
            note_diagnostics.record_event(task_id, 'status_write_failed', target='status')
        finally:
            note_diagnostics.record_stage(task_id, 'FAILED')
    finally:
        with _active_lock:
            _active_tasks.discard(task_id)
            _active_requests.pop(task_id, None)


def resume_note_task(task_id: str, request_id: str) -> None:
    """按已保存的 formData 继续一篇中断/失败的笔记，供任务队列重建的 runner 调用。

    与 generate_note 一样登记活跃任务，防止继续期间被重复提交、归档或删除。
    转写与音频缓存、分段摘要检查点由 NoteGenerator 自动复用。
    """
    with _active_lock:
        if task_id in _active_tasks:
            raise RuntimeError("此笔记正在生成，不能重复继续")
        task = note_storage.get_task(task_id)
        if not task:
            raise RuntimeError("笔记已不存在，无法继续")
        if task.get("archived_at"):
            raise RuntimeError("笔记已归档，请先恢复再继续")
        form = dict(task.get("formData") or {})
        if not form.get("video_url") or not form.get("model_name") or not form.get("provider_id"):
            raise RuntimeError("缺少原始生成参数，请在笔记详情中重新生成")
        _active_tasks.add(task_id)
        _active_requests[task_id] = (request_id, None)
    try:
        # 先核验排队期间写入的取消标记，避免启动瞬间误清后继续执行。
        note_storage.check_cancellation(task_id, request_id)
        form["request_id"] = request_id
        form.pop("continued_from_request_id", None)
        note_storage.clear_cancellation(task_id)
        note_diagnostics.start_run(task_id, request_id)
        # 记录新的请求 ID，详情页的取消按钮据此匹配当前这次运行
        note_storage.save_task({"id": task_id, "status": "PENDING", "formData": form})
        NoteGenerator._update_status(task_id, TaskStatus.PENDING, message="已从队列继续，等待执行")
        try:
            quality = DownloadQuality(form.get("quality") or DownloadQuality.medium.value)
        except ValueError:
            quality = DownloadQuality.medium
        options = form.get("generation_options")
        if options is None:
            options = {}
        if isinstance(options, dict) and options.get("service_unavailable_retry_attempts") is None:
            options = {**options, "service_unavailable_retry_attempts": options.get("retry_attempts") or 1}
        generation_options = GenerationOptions.model_validate(options)
    except Exception:
        with _active_lock:
            _active_tasks.discard(task_id)
            _active_requests.pop(task_id, None)
        raise
    run_note_task(
        task_id=task_id,
        video_url=form.get("video_url"),
        platform=form.get("platform"),
        quality=quality,
        link=bool(form.get("link")),
        screenshot=bool(form.get("screenshot")),
        model_name=form.get("model_name"),
        provider_id=form.get("provider_id"),
        _format=form.get("format") or [],
        style=form.get("style"),
        extras=form.get("extras"),
        video_understanding=bool(form.get("video_understanding")),
        smart_visual_keyframes=form.get("smart_visual_keyframes") is True,
        bilibili_errata=form.get("bilibili_errata") is True,
        video_interval=form.get("video_interval") or 0,
        grid_size=form.get("grid_size") or [],
        frame_mode=form.get("frame_mode") or "dynamic",
        generation_options=generation_options,
        request_id=request_id,
        output_language=form.get("output_language") or "zh-CN",
    )


@router.post('/delete_task')
def delete_task(data: RecordRequest):
    return R.error(msg="旧删除入口已停用；请按任务 ID 先归档，再从归档区彻底删除", code=410)


class ImportNotes(BaseModel):
    tasks: list[dict]


@router.get('/notes')
def list_notes():
    return R.success(note_storage.list_tasks())


@router.post('/notes/import')
def import_notes(data: ImportNotes):
    try:
        imported = []
        for task in data.tasks:
            note_storage.valid_id(task["id"])
            if (note_storage.ROOT / "_tombstones" / f"{task['id']}.json").exists():
                continue
            try:
                stored = note_storage.stored_for_import(task["id"])
            except note_storage.UnreadableNoteError as exc:
                note_storage.log_skipped(task["id"], exc)
                continue
            if stored:
                imported.append(stored)
                continue
            if task.get("status") not in ("SUCCESS", "FAILED"):
                with _active_lock:
                    if task["id"] not in _active_tasks:
                        task = dict(task, status="FAILED")
            imported.append(note_storage.save_task(task, import_legacy=True))
        return R.success(imported)
    except (ValueError, FileNotFoundError) as exc:
        return R.error(str(exc), code=400)


class UpdateNoteContentRequest(BaseModel):
    structured: Optional[dict] = None
    markdown: Optional[str] = None
    expected_version_id: Optional[str] = None
    expected_updated_at: Optional[str] = None


class RevertNoteAiRequest(BaseModel):
    expected_version_id: Optional[str] = None


def _lookup_identity(url):
    normalized = normalize_video_url(url) or ""
    platform = detect_video_platform(normalized) if normalized else None
    video_id = None
    if platform:
        try:
            try:
                video_id = extract_video_id(normalized, platform)
            except TypeError:
                video_id = extract_video_id(normalized)
        except (ValueError, IndexError, KeyError):
            pass
    if isinstance(video_id, (tuple, list)):
        video_id = next((part for part in video_id if part and part != platform), None)
    return normalized, platform, str(video_id) if video_id else None


@router.get('/notes/lookup-by-url')
def lookup_note_by_url(url: str):
    try:
        normalized, platform, video_id = _lookup_identity(url)
    except ValueError:
        return R.error("视频链接格式错误", code=400)
    match = None
    for task in note_storage.list_tasks():
        if task.get("archived_at"):
            continue
        audio, form = task.get("audioMeta") or {}, task.get("formData") or {}
        source = form.get("video_url") or audio.get("video_url") or ""
        item_platform = audio.get("platform") or form.get("platform")
        item_id = audio.get("video_id") or form.get("video_id")
        try:
            canonical = normalize_video_url(source) if source else ""
        except ValueError:
            canonical = ""
        exact = bool(platform and video_id and item_platform == platform and str(item_id) == video_id)
        if not exact and (match or not normalized or normalized != canonical):
            continue
        name = task.get("note_title") or {}
        title = (name.get("value") or name.get("title") or name.get("text")) if isinstance(name, dict) else name
        match = {"id": task["id"], "title": title or audio.get("title") or task["id"],
                 "status": task.get("status"), "updated_at": task.get("updated_at"),
                 "platform": item_platform or platform, "video_id": str(item_id) if item_id else video_id,
                 "url": canonical or normalized}
        if exact:
            break
    return R.success({"found": match is not None, "normalized_url": normalized,
                      "platform": platform, "video_id": video_id, "note": match})


def _sync_concepts(task_id, *, remove=False):
    try:
        from app.services import concept_index
        (concept_index.remove_note if remove else concept_index.index_note)(task_id)
    except Exception:
        logger.debug("概念索引刷新未完成")


def _refresh_after_edit():
    try:
        from app.services import library_search, semantic_search
        if semantic_search.is_enabled():
            notes, _, _ = library_search._catalog()
            semantic_search.schedule_refresh(notes)
    except Exception:
        logger.debug("编辑后语义索引刷新未完成")


def _apply_content_change(task_id, operation, data, background_tasks):
    try:
        with _active_lock:
            if task_id in _active_tasks:
                return R.error("正在生成，暂不能编辑", code=409)
            updated = operation(task_id, **data.model_dump())
    except note_storage.NoteEditConflictError as exc:
        return R.error(str(exc), code=409)
    except FileNotFoundError:
        return R.error("笔记不存在", code=404)
    except ValueError as exc:
        return R.error(str(exc), code=400)
    _sync_concepts(task_id)
    try:
        background_tasks.add_task(_refresh_after_edit)
    except Exception:
        logger.debug("编辑后语义索引刷新未调度")
    return R.success(updated)


@router.put('/notes/{task_id}/content')
def update_note_content(task_id: str, data: UpdateNoteContentRequest, background_tasks: BackgroundTasks):
    return _apply_content_change(task_id, note_storage.save_user_edit, data, background_tasks)


@router.post('/notes/{task_id}/revert-ai')
def revert_note_ai(task_id: str, data: RevertNoteAiRequest, background_tasks: BackgroundTasks):
    return _apply_content_change(task_id, note_storage.revert_user_edit, data, background_tasks)


@router.get('/notes/{task_id}')
def read_note(task_id: str):
    try:
        task = note_storage.get_task(task_id)
        return R.success(task) if task else R.error("笔记不存在", code=404)
    except ValueError as exc:
        return R.error(str(exc), code=400)


def _sync_job_note_state(task_id: str, *, deleted: bool = False) -> None:
    try:
        from app.jobs.manager import get_job_manager
        get_job_manager().sync_note_state(task_id, deleted=deleted)
    except Exception:
        pass


@router.post('/notes/{task_id}/archive')
def archive_note(task_id: str):
    try:
        with _active_lock:
            if task_id in _active_tasks:
                return R.error("正在生成，暂不能归档", code=409)
            updated = note_storage.set_archived(task_id, True)
        _sync_concepts(task_id, remove=True)
        _sync_job_note_state(task_id, deleted=False)
        return R.success(updated)
    except (ValueError, FileNotFoundError) as exc:
        return R.error(str(exc), code=409)


@router.get('/notes/{task_id}/generation-runs')
def generation_runs(task_id: str):
    from app.services.generation_usage import list_generation_runs
    try:
        return R.success(list_generation_runs(task_id))
    except ValueError as exc:
        return R.error(str(exc), code=400)


@router.post('/notes/{task_id}/restore')
def restore_note(task_id: str):
    try:
        updated = note_storage.set_archived(task_id, False)
        _sync_concepts(task_id, remove=False)
        _sync_job_note_state(task_id, deleted=False)
        return R.success(updated)
    except (ValueError, FileNotFoundError) as exc:
        return R.error(str(exc), code=409)


@router.delete('/notes/{task_id}')
def permanently_delete_note(task_id: str):
    try:
        with _active_lock:
            if task_id in _active_tasks:
                return R.error("正在生成，暂不能删除", code=409)
            note_storage.delete_task(task_id)
        _sync_concepts(task_id, remove=True)
        _sync_job_note_state(task_id, deleted=True)
        return R.success({"task_id": task_id})
    except (ValueError, FileNotFoundError) as exc:
        return R.error(str(exc), code=409)
    except Exception:
        logger.exception("彻底删除失败 task_id=%s", task_id)
        return R.error("删除未完成，请保留记录并重试", code=500)


@router.get('/notes/{task_id}/assets/{relative:path}')
def note_image(task_id: str, relative: str):
    try:
        return FileResponse(
            note_storage.asset(task_id, relative),
            headers={"Cache-Control": "private, max-age=3600"},
        )
    except (ValueError, FileNotFoundError):
        raise HTTPException(status_code=404, detail="图片不存在")


@router.post("/upload")
async def upload(file: UploadFile = File(...)):
    return R.success(await save_upload(file, UPLOAD_DIR))


class CancelGenerationRequest(BaseModel):
    request_id: Optional[str] = None


@router.post('/notes/{task_id}/cancel')
def cancel_generation(task_id: str, data: CancelGenerationRequest):
    try:
        note_storage.valid_id(task_id)
    except ValueError:
        return R.error('任务 ID 不合法', code=400)
    with _active_lock:
        task = note_storage.get_task(task_id)
        if not task:
            return R.error('笔记不存在', code=404)
        current_id = (task.get('formData') or {}).get('request_id')
        if data.request_id != current_id:
            return R.error('生成请求已变化，请刷新后重试', code=409)
        if task.get('status') in ('SUCCESS', 'FAILED'):
            return R.success({'task_id': task_id, 'status': task['status'],
                              'cancelled': bool(task.get('cancelled'))})
        queued = _queued_job(task_id)
        if (task_id not in _active_tasks and queued is None) or task.get('status') == 'SAVING':
            return R.error('任务已进入保存或恢复阶段，请等待结果', code=409)
        if queued is None:
            note_storage.request_cancellation(task_id, current_id)
    if queued is not None:
        # 由队列取消：排队中的直接移出，执行中的写入取消标记。
        from app.jobs.manager import get_job_manager
        get_job_manager().cancel(queued.job_id)
    return R.success({'task_id': task_id, 'cancel_requested': True})


@router.post("/generate_note")
def generate_note(data: VideoRequest, background_tasks: BackgroundTasks):
    try:
        if not data.model_name or not data.provider_id:
            return R.error("请选择模型和提供者", code=400)
        task_id = data.task_id or str(uuid.uuid4())
        note_storage.valid_id(task_id)
        payload = data.model_dump(mode="json", exclude={"task_id", "request_id"})
        fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        # Read-only admission checks also run before model readiness: a reconnect must
        # remain readable when settings change while a previously admitted job runs.
        with _active_lock:
            if task_id in _active_tasks:
                if _active_requests.get(task_id) == (data.request_id, fingerprint):
                    return R.success({"task_id": task_id, "reused": True})
                return R.error("此任务正在生成，不能更改本次请求", code=409)
            if _queued_job(task_id) is not None:
                return R.error("此笔记已在队列中，请等待完成或先取消", code=409)
            existing = note_storage.get_task(task_id)
            if existing and existing.get("archived_at"):
                return R.error("请先从归档区恢复笔记再重新生成", code=409)
            admission_path = note_storage.status_path(task_id).with_suffix(".admission.json")
            previous = json.loads(admission_path.read_text(encoding="utf-8")) if admission_path.exists() else {}
            if existing and existing.get("status") in ("SUCCESS", "FAILED"):
                if (not data.request_id and existing.get("status") == "SUCCESS") or (data.request_id and data.request_id == previous.get("request_id")):
                    if data.request_id and fingerprint != previous.get("fingerprint"):
                        return R.error("本次请求已完成；重新生成请使用新的请求 ID", code=409)
                    return R.success({"task_id": task_id, "status": existing["status"], "reused": True})
        # 就绪门禁：本地转写引擎（fast-whisper / mlx-whisper）必须等模型下载完才能跑视频，
        # 否则任务会卡在首次下载（慢 / OOM / 截断），用户只看到一个静默失败的任务。
        # 客户端已抓好字幕（prefetched_transcript）则不需要转写，跳过检查。
        cached_transcript_ready = False
        if existing:
            try:
                _read_transcript_cache(note_storage.cache_path(task_id, "transcript"))
                cached_transcript_ready = True
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                pass
        from app.domains.ingestion.document_parser import is_document_path
        from app.domains.ingestion.subtitle_parser import is_subtitle_path

        local_subtitle_source = (data.platform == "local") and is_subtitle_path(data.video_url)
        local_document_source = (data.platform == "local") and is_document_path(data.video_url)
        # X 与通用网页文章可直接提取图文正文（免下载免转写），放行由管线按实际形态处理
        may_be_text_post = data.platform in ("x", "web")
        if (
            not data.prefetched_transcript
            and not cached_transcript_ready
            and not local_subtitle_source
            and not local_document_source
            and not may_be_text_post
        ):
            from app.services.transcriber_config_manager import TranscriberConfigManager
            readiness = TranscriberConfigManager().is_model_ready()
            if not readiness["ready"]:
                logger.warning(f"拒绝 generate_note：{readiness['reason']}")
                return R.error(
                    msg=readiness["reason"],
                    code=300102,
                    data={
                        "reason": "transcriber_model_not_ready",
                        "transcriber_type": readiness["transcriber_type"],
                        "model_size": readiness["model_size"],
                        "downloading": readiness["downloading"],
                    },
                )

        with _active_lock:
            if task_id in _active_tasks:
                if _active_requests.get(task_id) == (data.request_id, fingerprint):
                    return R.success({"task_id": task_id, "reused": True})
                return R.error("此任务正在生成，不能更改本次请求", code=409)
            if _queued_job(task_id) is not None:
                return R.error("此笔记已在队列中，请等待完成或先取消", code=409)
            # Another worker can finish during the readiness check.
            existing = note_storage.get_task(task_id)
            previous = json.loads(admission_path.read_text(encoding="utf-8")) if admission_path.exists() else {}
            if existing and existing.get("archived_at"):
                return R.error("请先从归档区恢复笔记再重新生成", code=409)
            if existing and existing.get("status") in ("SUCCESS", "FAILED") and ((not data.request_id and existing.get("status") == "SUCCESS") or (data.request_id and data.request_id == previous.get("request_id"))):
                if data.request_id and fingerprint != previous.get("fingerprint"):
                    return R.error("本次请求已完成；重新生成请使用新的请求 ID", code=409)
                return R.success({"task_id": task_id, "status": existing["status"], "reused": True})
            _active_tasks.add(task_id)
            _active_requests[task_id] = (data.request_id, fingerprint)

        try:
            note_storage.clear_cancellation(task_id)
            note_diagnostics.start_run(task_id, data.request_id)
            generation_options = getattr(data, "generation_options", None) or GenerationOptions()
            form_data = data.model_dump(mode="json", exclude={"prefetched_transcript"})
            form_data["generation_options"] = {
                **generation_options.model_dump(mode="json"),
                "service_unavailable_retry_attempts": generation_options.resolve_503_retry_attempts(
                    enable_503_retry_default=True
                ),
            }
            note_storage.create_draft(task_id, form_data)
            if existing:
                # Merge metadata only; keep every prior markdown version and asset.
                note_storage.save_task({"id": task_id, "status": "PENDING", "formData": form_data})
            NoteGenerator._update_status(task_id, TaskStatus.PENDING, message="任务已接收，等待执行")
            admission_path = note_storage.status_path(task_id).with_suffix(".admission.json")
            admission_path.parent.mkdir(parents=True, exist_ok=True)
            temp = admission_path.with_suffix(".tmp")
            temp.write_text(json.dumps({"request_id": data.request_id, "fingerprint": fingerprint}), encoding="utf-8")
            temp.replace(admission_path)
            if data.prefetched_transcript:
                _persist_prefetched_transcript(task_id, data.prefetched_transcript)
            try:
                from app.jobs.manager import get_job_manager
                from app.jobs.models import JobKind, JobSpec

                existing_title = ((existing or {}).get("audioMeta") or {}).get("title") or data.video_url
                get_job_manager().register_external_job(
                    JobSpec(
                        task_id=task_id,
                        kind=JobKind.REGENERATE if existing else JobKind.GENERATE,
                        title=str(existing_title or task_id)[:160],
                        model_name=data.model_name or "",
                        provider_id=data.provider_id or "",
                        payload={"request_id": data.request_id} if data.request_id else {},
                    ),
                    on_cancel=lambda tid=task_id, rid=data.request_id: note_storage.request_cancellation(tid, rid),
                )
            except Exception:
                pass
            background_tasks.add_task(note_submissions.submit, run_note_task, task_id, data.video_url, data.platform, data.quality, data.link,
                                      data.screenshot, data.model_name, data.provider_id, data.format, data.style,
                                      data.extras, data.video_understanding, data.video_interval, data.grid_size, data.frame_mode,
                                      generation_options, data.request_id, data.output_language,
                                      data.smart_visual_keyframes, data.bilibili_errata)
        except Exception as admission_error:
            note_diagnostics.record_failure(task_id, admission_error)
            with _active_lock:
                _active_tasks.discard(task_id)
                _active_requests.pop(task_id, None)
            try:
                NoteGenerator._update_status(task_id, TaskStatus.FAILED, message="任务入队失败，请重试")
            except Exception:
                note_diagnostics.record_event(task_id, 'status_write_failed', target='status')
            finally:
                note_diagnostics.record_stage(task_id, 'FAILED')
            raise
        return R.success({"task_id": task_id})
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _diagnostics_payload(task_id):
    note_storage.valid_id(task_id)
    task = note_storage.get_task(task_id)
    if task is None:
        raise FileNotFoundError('笔记不存在')
    result = note_diagnostics.get_summary(task_id)
    result['save_recovery'] = note_storage.save_recovery_summary(task_id)
    if result.get('historical'):
        phase = task.get('last_active_status')
        try:
            finished_at = datetime.fromisoformat(task.get('finished_at') or '').isoformat()
        except (ValueError, TypeError):
            finished_at = None
        if phase in {'PENDING', 'PARSING', 'DOWNLOADING', 'TRANSCRIBING', 'SUMMARIZING', 'FORMATTING', 'SAVING'}:
            result['stages'] = [{'name': phase, 'status': 'failed' if task.get('status') == 'FAILED' else 'unknown',
                                 'started_at': None, 'finished_at': finished_at, 'duration_ms': None,
                                 'source': 'legacy_status_snapshot'}]
        if task.get('status') == 'FAILED':
            message = str(task.get('statusMessage') or '')
            winerror = re.search(r'\[WinError (\d{1,5})\]', message)
            timed_out = bool(re.search(r'timed?\s*out|timeout|超时', message, re.I))
            result['error'] = {'category': 'filesystem' if winerror else 'timeout' if timed_out else 'historical',
                               'type': 'OSError' if winerror else 'TimeoutError' if timed_out else 'Unknown',
                               'message': '历史文件操作失败；当时的占用进程未记录。' if winerror else
                                          '历史请求超时；未记录完整请求现场。' if timed_out else '历史任务失败，未记录完整现场。',
                               'winerror': int(winerror.group(1)) if winerror else None, 'source': 'legacy_status_snapshot'}
        if result['save_recovery']['available']:
            result['outcomes'].update(model_completed=True, content_saved=True)
    with _active_lock:
        if task_id in _active_tasks:
            result['save_recovery'] = {'available': False, 'reason': '任务正在运行，请完成后重试'}
    return result


@router.get('/notes/{task_id}/diagnostics')
def get_note_diagnostics(task_id: str):
    try:
        return R.success(_diagnostics_payload(task_id))
    except FileNotFoundError:
        return R.error('笔记不存在', code=404)
    except ValueError:
        return R.error('诊断请求不合法', code=400)
    except OSError:
        return R.error('诊断暂时无法读取，请稍后重试', code=503)


@router.get('/notes/{task_id}/diagnostics/export')
def export_note_diagnostics(task_id: str):
    try:
        summary = _diagnostics_payload(task_id)
        bundle = note_diagnostics.export_bundle(task_id, summary_extra={
            key: summary.get(key) for key in ('save_recovery', 'outcomes', 'error', 'historical', 'stages')
        })
        name = f"BiliNote-Studio-diagnostics-{summary.get('trace_id') or task_id}.zip"
        return StreamingResponse(io.BytesIO(bundle), media_type='application/zip',
                                 headers={'Content-Disposition': f'attachment; filename="{name}"', 'Cache-Control': 'no-store'})
    except FileNotFoundError:
        return R.error('笔记不存在', code=404)
    except ValueError:
        return R.error('诊断请求不合法', code=400)
    except OSError:
        return R.error('诊断包暂时无法导出，请稍后重试', code=503)


@router.post('/notes/{task_id}/retry-save')
def retry_note_save(task_id: str, expected_request_id: str | None = None, expected_batch_id: str | None = None):
    try:
        note_storage.valid_id(task_id)
    except ValueError:
        return R.error('任务 ID 不合法', code=400)
    with _active_lock:
        if task_id in _active_tasks:
            return R.error('任务正在运行，请勿重复保存', code=409)
        if expected_request_id is not None or expected_batch_id is not None:
            current = (note_storage.get_task(task_id) or {}).get('formData') or {}
            if ((expected_request_id is not None and (current.get('request_id') or '') != expected_request_id)
                    or (expected_batch_id is not None and (current.get('batch_id') or '') != expected_batch_id)):
                return R.error('保存记录不再属于本次请求，请刷新队列', code=409)
        folder = note_storage._note_dir(task_id)
        journal = folder / '_meta' / 'save-recovery.json' if folder else None
        if journal is not None and journal.exists() and not note_storage._read_json(journal):
            return R.error('保存记录损坏，请保留现场并查看详情', code=409)
        recovery = note_storage.save_recovery_summary(task_id)
        if not recovery['available']:
            return R.error(recovery['reason'], code=409)
        _active_tasks.add(task_id)
    try:
        try:
            previous_trace = note_diagnostics.get_summary(task_id).get('trace_id')
        except (OSError, ValueError):
            previous_trace = None
        note_diagnostics.start_run(task_id)
        note_diagnostics.record_event(task_id, 'save_retry_started', origin_trace_id=previous_trace)
        note_diagnostics.record_stage(task_id, 'SAVING')
        saved = note_storage.retry_saved_result(task_id)
    except Exception as error:
        note_diagnostics.record_failure(task_id, error)
        try:
            note_storage.write_status(task_id, 'FAILED', '保存仍未完成，请导出诊断包后重试')
        except Exception:
            note_diagnostics.record_event(task_id, 'status_write_failed', target='status')
        finally:
            note_diagnostics.record_stage(task_id, 'FAILED')
        return R.error('保存仍未完成；已有正文保留，请刷新诊断后重试', code=500)
    finally:
        with _active_lock:
            _active_tasks.discard(task_id)
    # 正文已经提交；不能把队列或诊断刷新失败报告为正文保存失败。
    try:
        from app.jobs.manager import get_job_manager
        form_data = (saved or {}).get('formData') or {}
        get_job_manager().resolve_save_recovered_jobs(
            task_id, request_id=form_data.get('request_id'), batch_id=form_data.get('batch_id'))
    except Exception:
        pass  # 列表刷新和进程重启时会根据持久化结果再次收敛。
    try:
        diagnostics = _diagnostics_payload(task_id)
    except (OSError, ValueError):
        diagnostics = {'task_id': task_id, 'trace_id': None, 'historical': True, 'stages': [], 'error': None,
                       'outcomes': {'model_completed': None, 'content_saved': True, 'index_saved': True},
                       'save_recovery': {'available': False, 'reason': '保存已完成，诊断暂时无法读取'}}
    return R.success({'task': saved, 'diagnostics': diagnostics})


@router.get("/task_status/{task_id}")
def get_task_status(task_id: str):
    try:
        note_storage.valid_id(task_id)
    except ValueError:
        return R.error("任务 ID 不合法", code=400)
    status_path, status_content, result_path, stored = note_storage.poll_task(task_id)
    has_status = status_content is not None
    status_content = status_content or {}
    admission_path = status_path.with_suffix(".admission.json")
    admission = json.loads(admission_path.read_text(encoding="utf-8")) if admission_path.exists() else {}
    request_id = admission.get("request_id") if admission else (stored or {}).get("formData", {}).get("request_id")

    def status_response(payload):
        return R.success({"last_active_status": status_content.get("last_active_status") or (stored or {}).get("last_active_status"),
                          "cancelled": bool(status_content.get('cancelled') or (stored or {}).get('cancelled')),
                          "started_at": status_content.get("started_at") or (stored or {}).get("started_at"),
                          "finished_at": status_content.get("finished_at") or (stored or {}).get("finished_at"),
                          "status_updated_at": status_content.get("status_updated_at") or (stored or {}).get("status_updated_at"),
                          "audio_meta": {"title": ((stored or {}).get("audioMeta") or {}).get("title", "")},
                          **payload, "request_id": request_id})

    # 优先读状态文件
    if has_status:
        status = status_content.get("status") or "UNKNOWN"
        message = status_content.get("message", "")

        if status == TaskStatus.SUCCESS.value:
            if stored:
                return status_response({"status": status, "result": _poll_result(stored),
                                  "message": message, "task_id": task_id})
            # 成功状态的话，继续读取最终笔记内容
            if os.path.exists(result_path):
                with open(result_path, "r", encoding="utf-8") as rf:
                    result_content = json.load(rf)
                return status_response({
                    "status": status,
                    "result": result_content,
                    "message": message,
                    "task_id": task_id
                })
            else:
                # 理论上不会出现，保险处理
                return status_response({
                    "status": "UNKNOWN",
                    "message": "任务完成，但结果文件未找到",
                    "task_id": task_id
                })

        if status == TaskStatus.FAILED.value:
            return status_response({"status": status, "message": message or "任务失败", "task_id": task_id})

        # 处理中状态
        return status_response({
            "status": status,
            "message": message,
            "task_id": task_id
        })

    # 没有状态文件，但有结果
    if stored and stored.get("status") == "SUCCESS":
        return status_response({"status": TaskStatus.SUCCESS.value,
                          "result": _poll_result(stored), "task_id": task_id})
    if stored and stored.get("status") == "FAILED":
        return status_response({"status": "FAILED", "message": stored.get("statusMessage") or "任务失败", "task_id": task_id})
    if not stored and os.path.exists(result_path):
        with open(result_path, "r", encoding="utf-8") as f:
            result_content = json.load(f)
        return status_response({
            "status": TaskStatus.SUCCESS.value,
            "result": result_content,
            "task_id": task_id
        })

    # Missing status is not evidence that a job was accepted.
    if not stored:
        return R.error("任务不存在或尚未接收", code=404,
                       data={"status": "UNKNOWN", "task_id": task_id, "request_id": request_id})
    return status_response({
        "status": "UNKNOWN",
        "message": "任务记录存在，但执行状态暂不可用",
        "task_id": task_id
    })


def _poll_result(task):
    versions = task.get("markdown") or []
    latest = versions[0].get("content", "") if isinstance(versions, list) and versions else ""
    return {"markdown": latest.replace("../images/", "images/"),
            "transcript": task.get("transcript") or {},
            "audio_meta": task.get("audioMeta") or {},
            "resource_base": task.get("resource_base")}


class UpgradeStructuredRequest(BaseModel):
    provider_id: str = Field(min_length=1, max_length=100)
    model_name: str = Field(min_length=1, max_length=200)
    protocol: Optional[Literal['openai-chat', 'openai-responses', 'anthropic', 'gemini']] = None
    style: Optional[Literal['tutorial', 'knowledge']] = None
    extras: Optional[str] = None
    generation_options: Optional[GenerationOptions] = None


@router.post("/notes/{task_id}/upgrade-structured")
def upgrade_note_structured(task_id: str, data: UpgradeStructuredRequest):
    from app.jobs.models import CancellationToken, JobCancelledError
    from app.services.note_upgrade import upgrade_note_to_structured
    from app.utils.ai_errors import SafeAIError
    try:
        note_storage.valid_id(task_id)
        with _active_lock:
            if task_id in _active_tasks or _queued_job(task_id) is not None:
                return R.error("此笔记正在生成，请等待完成后再升级结构化版本", code=409)
            _active_tasks.add(task_id)
        job_rec = None
        token = CancellationToken()
        try:
            from app.jobs.manager import get_job_manager
            from app.jobs.models import JobKind, JobSpec, JobStatus

            stored_task = note_storage.get_task(task_id) or {}
            title = str(((stored_task.get("audioMeta") or {}).get("title")) or task_id)[:160]
            job_rec = get_job_manager().register_external_job(
                JobSpec(
                    task_id=task_id,
                    kind=JobKind.UPGRADE_STRUCTURED,
                    title=title,
                    model_name=data.model_name or "",
                    provider_id=data.provider_id or "",
                    payload=data.model_dump(mode="json"),
                ),
                on_cancel=token.cancel,
            )
            get_job_manager().update_job(job_rec.job_id, status=JobStatus.SUMMARIZING, progress=40, stage_message="正在升级为结构化笔记")
        except Exception:
            job_rec = None
        try:
            updated = upgrade_note_to_structured(
                task_id,
                provider_id=data.provider_id,
                model_name=data.model_name,
                protocol=data.protocol,
                style=data.style,
                extras=data.extras,
                generation_options=data.generation_options,
                cancel_check=token.raise_if_cancelled,
            )
            if job_rec is not None:
                try:
                    from app.jobs.manager import get_job_manager
                    get_job_manager().complete_job(job_rec.job_id, stage_message="结构化升级完成")
                except Exception:
                    pass
            return R.success(updated)
        except Exception as upgrade_exc:
            if job_rec is not None:
                try:
                    from app.jobs.manager import get_job_manager
                    if token.is_cancelled:
                        get_job_manager().mark_cancelled(job_rec.job_id)
                    else:
                        get_job_manager().fail_job(job_rec.job_id, error_summary=str(upgrade_exc))
                except Exception:
                    pass
            raise
        finally:
            with _active_lock:
                _active_tasks.discard(task_id)
    except SafeAIError as exc:
        return R.error(str(exc), code=502, data={'details': exc.details})
    except JobCancelledError:
        return R.error("升级已取消，原笔记未修改", code=409)
    except (ValueError, FileNotFoundError) as exc:
        return R.error(str(exc), code=400)
    except Exception:
        logger.exception("存量笔记升级结构化版本失败 task_id=%s", task_id)
        return R.error("升级未完成，原笔记内容未修改，请检查模型配置后重试", code=500)


class FillGapRequest(BaseModel):
    version_id: str = Field(min_length=1, max_length=100)
    gap_id: str = Field(min_length=1, max_length=40)
    provider_id: str = Field(min_length=1, max_length=100)
    model_name: str = Field(min_length=1, max_length=200)
    protocol: Optional[Literal['openai-chat', 'openai-responses', 'anthropic', 'gemini']] = None


@router.post("/notes/{task_id}/fill-gap")
def fill_note_gap(task_id: str, data: FillGapRequest):
    from app.services.note_upgrade import fill_gap
    from app.utils.ai_errors import SafeAIError
    try:
        note_storage.valid_id(task_id)
        with _active_lock:
            if task_id in _active_tasks or _queued_job(task_id) is not None:
                return R.error("此笔记正在生成，请等待完成后再补", code=409)
            _active_tasks.add(task_id)
        try:
            return R.success(fill_gap(task_id, **data.model_dump()))
        finally:
            with _active_lock:
                _active_tasks.discard(task_id)
    except SafeAIError as exc:
        return R.error(str(exc), code=502, data={'details': exc.details})
    except (ValueError, FileNotFoundError) as exc:
        return R.error(str(exc), code=400)
    except Exception:
        logger.exception("补写漏掉的步骤失败 task_id=%s", task_id)
        return R.error("没有补上，原笔记没有修改，请检查模型后重试", code=500)


# 媒体流与学习状态路由已独立拆分至 app/domains/media/router.py 与 app/domains/learning/router.py，
# 原路径（/api/notes/{task_id}/media、/api/notes/{task_id}/learning-state、/api/learning/review-bank）保持 100% 兼容。
from app.domains.learning.router import LearningStateUpdateRequest  # noqa: E402,F401


@router.get("/image_proxy")
async def image_proxy(request: Request, url: str):
    content, content_type = await fetch_cover(url)
    return Response(content, media_type=content_type,
                    headers={'Cache-Control': 'public, max-age=86400',
                             'X-Content-Type-Options': 'nosniff'})
