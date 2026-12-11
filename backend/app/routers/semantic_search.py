import logging
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.services import library_search, note_folders, semantic_search
from app.utils.response import ResponseWrapper as R

router = APIRouter(prefix='/library/semantic')
logger = logging.getLogger(__name__)


class SemanticSettingsRequest(BaseModel):
    enabled: bool
    provider_id: str = ''
    model: str = ''


class ReindexRequest(BaseModel):
    rebuild: bool = False


@router.get('')
def get_status():
    return R.success(semantic_search.status())


@router.put('')
def update_settings(data: SemanticSettingsRequest):
    try:
        before = semantic_search.read_settings()
        settings = semantic_search.save_settings(data.enabled, data.provider_id, data.model)
    except ValueError as error:
        return R.error(str(error), code=400)
    if not settings['enabled']:
        semantic_search.INDEXER.cancel()
    elif settings != before or not semantic_search.status()['indexed_sections']:
        semantic_search.INDEXER.start()
    return R.success(semantic_search.status())


@router.post('/reindex')
def reindex(data: ReindexRequest):
    if not semantic_search.is_enabled():
        return R.error('请先开启语义检索并选择可用的服务商', code=400)
    if semantic_search.INDEXER.running():
        return R.success(semantic_search.status())
    if data.rebuild:
        semantic_search.clear_index()
    semantic_search.INDEXER.synced = (None, None)
    semantic_search.INDEXER.start()
    return R.success(semantic_search.status())


@router.post('/cancel')
def cancel():
    semantic_search.INDEXER.cancel()
    return R.success(semantic_search.status())


@router.delete('/index')
def clear():
    if semantic_search.INDEXER.running():
        return R.error('索引正在建立，请先停止后再清空', code=409)
    semantic_search.clear_index()
    semantic_search.INDEXER.synced = (None, None)
    return R.success(semantic_search.status())


@router.get('/related')
def related(query: str = Query(min_length=1, max_length=500),
            scope: Literal['all', 'folder'] = 'all', folder_id: str | None = None,
            exclude: str = Query(default='', max_length=4000),
            limit: int = Query(default=5, ge=1, le=10)):
    try:
        exclude_ids = [item for item in exclude.split(',') if item][:100]
        return R.success(library_search.semantic_related(query, scope, folder_id, exclude_ids, limit))
    except FileNotFoundError as error:
        return R.error(str(error), code=404)
    except ValueError as error:
        return R.error(str(error), code=400)
    except note_folders.InvalidFolderState as error:
        return R.error(str(error), code=500)
    except OSError:
        logger.exception('Cannot search related notes')
        return R.error('笔记暂时无法读取，请检查磁盘后重试', code=500)
