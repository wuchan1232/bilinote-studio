"""Desktop controls for the separate, opt-in mobile listener."""
from threading import RLock

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, ValidationError

from app.core.studio_auth import has_studio_header, has_companion_access
from app.services import mobile_companion as pairing, mobile_companion_server as service
from app.utils.response import ResponseWrapper as R

router = APIRouter(prefix="/companion")
_operations = RLock()


def _desktop(request: Request, response: Response):
    if not has_studio_header(request.scope):
        raise HTTPException(403, "需要桌面会话令牌", headers={"Cache-Control": "no-store"})
    response.headers["Cache-Control"] = "no-store"


class _Config(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    enabled: bool | None = None
    bind_host: str | None = None
    port: int | None = None


def _no_store(res):
    res.headers["Cache-Control"] = "no-store"
    return res


def _view():
    cfg = pairing.read_companion_config()
    status = service.get_companion_server_status()
    urls = pairing.build_pairing_urls(cfg) if status["running"] else []
    return _no_store(R.success(dict(cfg, running=status["running"], status=status,
                                     interfaces=pairing.list_local_interfaces(),
                                     pairing_url=urls[0]["url"] if urls else "", urls=urls)))


@router.get("/config", dependencies=[Depends(_desktop)])
def get_config():
    with _operations:
        return _view()


@router.put("/config", dependencies=[Depends(_desktop)])
def configure(body: dict):
    with _operations:
        try:
            changes = _Config.model_validate(body)
            cfg = pairing.update_companion_config(**changes.model_dump())
            status = service.sync_companion_server()
            if cfg["enabled"] and not status["running"]:
                service.stop_companion_server()
                pairing.update_companion_config(enabled=False)
                return _no_store(R.error(status["error"] or "伴侣服务启动失败", code=400))
            if status["error"]:
                return _no_store(R.error(status["error"], code=400))
            return _view()
        except ValidationError:
            return _no_store(R.error("伴侣设置格式无效", code=400))
        except ValueError as exc:
            return _no_store(R.error(str(exc), code=400))
        except OSError:
            return _no_store(R.error("无法保存伴侣设置", code=500))


@router.post("/rotate", dependencies=[Depends(_desktop)])
def rotate():
    with _operations:
        try:
            pairing.rotate_companion_token()
            return _view()
        except OSError:
            return _no_store(R.error("无法更新伴侣令牌", code=500))


@router.get("/ping")
def ping(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if not (has_studio_header(request.scope) or has_companion_access(request.scope)):
        raise HTTPException(403, "需要有效令牌", headers={"Cache-Control": "no-store"})
    return _no_store(R.success({"ok": True}))
