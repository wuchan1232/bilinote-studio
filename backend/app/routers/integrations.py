"""笔记外带集成路由：写入 Obsidian 库、推送 Anki 闪卡。"""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.utils.response import ResponseWrapper as R

router = APIRouter(tags=["integrations"])


class ObsidianAttachment(BaseModel):
    token: str
    source: str


class ObsidianWriteRequest(BaseModel):
    vault_path: str
    filename: str
    content: str
    task_id: str
    subfolder: Optional[str] = None
    conflict_action: Optional[str] = None
    expected_target_path: Optional[str] = None
    expected_target_sha256: Optional[str] = None
    attachments: List[ObsidianAttachment] = Field(default_factory=list)


class AnkiCard(BaseModel):
    front: str
    back: str
    tags: List[str] = Field(default_factory=list)


class AnkiPushRequest(BaseModel):
    cards: List[AnkiCard]
    deck: Optional[str] = None
    note_type: Optional[str] = None


@router.post("/integrations/obsidian/write")
def write_obsidian(data: ObsidianWriteRequest):
    from app.services import integrations

    try:
        result = integrations.write_obsidian_note(
            vault_path=data.vault_path,
            filename=data.filename,
            content=data.content,
            task_id=data.task_id,
            subfolder=data.subfolder,
            conflict_action=data.conflict_action,
            expected_target_path=data.expected_target_path,
            expected_target_sha256=data.expected_target_sha256,
            attachments=[item.model_dump() for item in data.attachments],
        )
    except integrations.IntegrationError as exc:
        return R.error(str(exc), code=400)
    except OSError as exc:
        return R.error(f"写入 Obsidian 库失败：{exc.strerror or exc}", code=500)
    if result["status"] == "conflict":
        return R.success(result, msg="目标笔记存在冲突，未写入正文")
    if result.get("baseline_synced") is False:
        return R.success(result, msg=result["warning"])
    msg_map = {
        "updated": "已更新 Obsidian 笔记",
        "unchanged": "内容未变化，无需重写",
        "copied": "已另存副本，原文件已保留",
        "created": "已写入 Obsidian 库",
    }
    return R.success(result, msg=msg_map.get(result["status"], "已写入 Obsidian 库"))


@router.get("/integrations/anki/status")
def anki_status():
    from app.services import integrations

    try:
        return R.success(integrations.anki_status())
    except integrations.IntegrationError as exc:
        return R.error(str(exc), code=503)


@router.post("/integrations/anki/push")
def push_anki(data: AnkiPushRequest):
    from app.services import integrations

    try:
        result = integrations.push_anki_cards(
            cards=[card.model_dump() for card in data.cards],
            deck=data.deck,
            note_type=data.note_type,
        )
    except integrations.IntegrationError as exc:
        return R.error(str(exc), code=400)
    return R.success(result, msg=f"已推送 {result['added']} 张闪卡")
