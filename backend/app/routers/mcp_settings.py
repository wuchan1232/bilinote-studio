"""MCP policy is configurable only from a verified desktop session."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, StrictBool

from app.core.studio_auth import has_studio_header
from app.mcp_server import TOOLS
from app.services import mcp_config
from app.utils.response import ResponseWrapper as R


def _desktop(request: Request, response: Response):
    if not has_studio_header(request.scope):
        raise HTTPException(403, "需要桌面会话令牌", headers={"Cache-Control": "no-store"})
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/mcp", dependencies=[Depends(_desktop)])


class McpSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    allow_enqueue: StrictBool


def _no_store(res):
    res.headers["Cache-Control"] = "no-store"
    return res


def _result(cfg):
    snippet = json.dumps(mcp_config.build_client_config_snippet(), ensure_ascii=False, indent=2)
    return _no_store(R.success({**cfg, "client_config_json": snippet, "tools": list(TOOLS)}))


@router.get("/config")
def get_config():
    return _result(mcp_config.read_mcp_config())


@router.put("/config")
def put_config(body: McpSettings):
    try:
        return _result(mcp_config.update_mcp_config(allow_enqueue=body.allow_enqueue))
    except OSError:
        return _no_store(R.error("无法保存 MCP 设置", code=500))
