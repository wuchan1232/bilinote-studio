"""重启后重建任务执行函数。

队列里的 runner 是内存中的闭包，进程退出后无法持久化。这里按任务类型从已落盘的数据
（笔记 formData、JobSpec.payload）重新构造 runner，使中断任务和历史任务都能从队列继续。
转写/音频缓存与分段摘要检查点由 NoteGenerator 自行复用，因此继续时不会重复已完成的阶段。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from app.jobs.models import CancellationToken, JobCancelledError, JobKind, JobRecord, JobSpec

JobRunner = Callable[[JobRecord, CancellationToken, Callable[..., None]], Any]


@dataclass
class RecoveryPlan:
    runner: JobRunner
    on_cancel: Callable[[], None] | None = None
    payload_updates: dict[str, Any] | None = None


RecoveryFactory = Callable[[JobSpec], RecoveryPlan]


class RecoveryUnavailable(ValueError):
    """无法从已保存数据重建任务；消息直接展示给用户。"""


_FACTORIES: dict[JobKind, RecoveryFactory] = {}


def register_recovery_factory(kind: JobKind, factory: RecoveryFactory) -> None:
    _FACTORIES[kind] = factory


def has_recovery(kind: JobKind) -> bool:
    return kind in _FACTORIES


def build_recovery(spec: JobSpec) -> RecoveryPlan:
    factory = _FACTORIES.get(spec.kind)
    if factory is None:
        raise RecoveryUnavailable("该任务类型暂不支持从队列继续，请在笔记详情中重新生成")
    return factory(spec)


# ---------------- 内置：笔记生成（新建 / 重生成 / 批量条目） ----------------


def _stored_note(task_id: str) -> dict[str, Any]:
    from app.services import note_storage

    try:
        note_storage.valid_id(task_id)
        task = note_storage.get_task(task_id)
    except ValueError:
        raise RecoveryUnavailable("任务 ID 无效，无法继续")
    if not task:
        raise RecoveryUnavailable("笔记已不存在，无法继续")
    if task.get("archived_at"):
        raise RecoveryUnavailable("笔记已归档，请先恢复再继续")
    return task


def _note_generation_factory(spec: JobSpec) -> RecoveryPlan:
    import uuid

    from app.services import note_storage

    task = _stored_note(spec.task_id)
    form = task.get("formData") or {}
    if not form.get("video_url") or not form.get("model_name") or not form.get("provider_id"):
        raise RecoveryUnavailable("缺少原始生成参数，请在笔记详情中重新生成")

    task_id = spec.task_id
    prev_request_id = form.get("request_id") or None
    # 新请求 ID：旧 ID 可能已被取消标记或已登记为完成，沿用会被幂等逻辑直接跳过。
    request_id = str(uuid.uuid4())
    payload_updates: dict[str, Any] = {'request_id': request_id}
    if prev_request_id and prev_request_id != request_id:
        payload_updates['continued_from_request_id'] = prev_request_id

    def _check_batch() -> None:
        # 合集里最后一集可能正是继续的这一篇，课程总览等它结束后才生成。
        if spec.kind == JobKind.BATCH_ITEM:
            from app.services import collection_overview

            collection_overview.schedule_batch_check(spec.batch_id or (spec.payload or {}).get("batch_id"))

    def _runner(record: JobRecord, token: CancellationToken, updater: Callable[..., None]) -> None:
        try:
            _generate(token)
        finally:
            _check_batch()

    def _generate(token: CancellationToken) -> None:
        from app.routers.note import resume_note_task

        token.raise_if_cancelled()
        resume_note_task(task_id, request_id)
        stored = note_storage.get_task(task_id) or {}
        if stored.get("status") == "FAILED":
            message = stored.get("statusMessage") or "生成失败"
            if stored.get("cancelled"):
                raise JobCancelledError(message)
            raise RuntimeError(message)

    def _cancel() -> None:
        note_storage.request_cancellation(task_id, request_id)
        _check_batch()

    return RecoveryPlan(
        runner=_runner,
        on_cancel=_cancel,
        payload_updates=payload_updates,
    )


# ---------------- 内置：结构化升级 ----------------


def _upgrade_structured_factory(spec: JobSpec) -> RecoveryPlan:
    payload = spec.payload or {}
    provider_id = payload.get("provider_id") or spec.provider_id
    model_name = payload.get("model_name") or spec.model_name
    if not provider_id or not model_name:
        raise RecoveryUnavailable("缺少升级参数，请重新发起结构化升级")
    _stored_note(spec.task_id)
    task_id = spec.task_id

    def _runner(_record: JobRecord, token: CancellationToken, updater: Callable[..., None]) -> None:
        from app.jobs.models import JobStatus
        from app.models.generation_options import GenerationOptions
        from app.routers.note import claim_note
        from app.services import note_upgrade

        token.raise_if_cancelled()
        updater(status=JobStatus.SUMMARIZING, progress=42, stage_message="正在升级为结构化笔记")
        options = payload.get("generation_options")
        with claim_note(task_id):
            note_upgrade.upgrade_note_to_structured(
                task_id,
                provider_id=provider_id,
                model_name=model_name,
                protocol=payload.get("protocol"),
                style=payload.get("style"),
                extras=payload.get("extras"),
                generation_options=GenerationOptions.model_validate(options) if isinstance(options, dict) else None,
                cancel_check=token.raise_if_cancelled,
            )

    return RecoveryPlan(runner=_runner)


for _kind in (JobKind.GENERATE, JobKind.REGENERATE, JobKind.BATCH_ITEM):
    register_recovery_factory(_kind, _note_generation_factory)
register_recovery_factory(JobKind.UPGRADE_STRUCTURED, _upgrade_structured_factory)
