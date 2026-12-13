import logging
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from app.services import note_naming, note_storage
from app.utils.response import ResponseWrapper as R

router = APIRouter()
logger = logging.getLogger(__name__)


class NamingSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: Literal['ai', 'clean', 'original']


class NoteName(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str


@router.get('/note_naming/settings')
def get_settings():
    return R.success(note_naming.read_settings(note_storage.ROOT))


@router.put('/note_naming/settings')
def update_settings(data: NamingSettings):
    try:
        return R.success(note_naming.write_settings(note_storage.ROOT, data.model_dump(), note_storage._atomic_json),
                         msg='命名方式已保存')
    except ValueError as exc:
        return R.error(str(exc), code=400)
    except OSError:
        logger.exception('Cannot save note naming settings')
        return R.error('命名方式保存失败，请检查磁盘后重试', code=500)


def _write(task_id, value, replace_manual=True):
    try:
        return R.success(note_storage.set_note_title(task_id, value, replace_manual=replace_manual))
    except FileNotFoundError as exc:
        return R.error(str(exc), code=404)
    except ValueError as exc:
        return R.error(str(exc), code=400)
    except OSError:
        logger.exception('Cannot save note name task_id=%s', task_id)
        return R.error('笔记名称保存失败，请检查磁盘后重试', code=500)


@router.put('/notes/{task_id}/name')
def rename_note(task_id: str, data: NoteName):
    try:
        note_storage.valid_id(task_id)
        name = note_naming.validate_manual(data.name)
    except ValueError as exc:
        return R.error(str(exc), code=400)
    return _write(task_id, note_naming.entry(name, 'manual'))


def _gpt_for(task):
    """The model that generated the note, or the default generation model."""
    form = task.get('formData') or {}
    provider_id, model_name = form.get('provider_id'), form.get('model_name')
    if not provider_id or not model_name:
        try:
            from app.services.purpose_preferences import get_purpose_preferences
            selection = get_purpose_preferences().get('generation') or {}
            provider_id, model_name = selection.get('provider_id'), selection.get('model_name')
        except Exception:
            return None
    try:
        from app.services.transcript_translator import _build_gpt_from_selection
        built = _build_gpt_from_selection(provider_id, model_name)
        return built[0] if built else None
    except Exception as exc:
        logger.warning('自动命名模型不可用：%s', type(exc).__name__)
        return None


def _latest_content(task):
    versions = task.get('markdown')
    if isinstance(versions, list) and versions and isinstance(versions[0], dict):
        return versions[0].get('structured') or versions[0].get('content') or ''
    return versions if isinstance(versions, str) else ''


@router.post('/notes/{task_id}/name/auto')
def reset_note_name(task_id: str):
    """Drop a manual name and apply the current naming mode (at most one small model request)."""
    try:
        task = note_storage.get_task(task_id)
    except ValueError as exc:
        return R.error(str(exc), code=400)
    if not task:
        return R.error('笔记不存在', code=404)
    mode = note_naming.read_settings(note_storage.ROOT)['mode']
    content = _latest_content(task)
    meta = task.get('audioMeta') or {}
    gpt = _gpt_for(task) if mode == 'ai' and content else None
    value = note_naming.auto_title(
        mode,
        source_title=str(meta.get('title') or ''),
        platform=str(meta.get('platform') or (task.get('formData') or {}).get('platform') or ''),
        gpt=gpt,
        note=content,
        output_language=str((task.get('formData') or {}).get('output_language') or 'zh-CN'),
    )
    return _write(task_id, value)
