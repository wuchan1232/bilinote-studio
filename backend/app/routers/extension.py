"""Desktop-only pairing controls and a public-field-only extension projection."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, ValidationError

from app.core.studio_auth import has_studio_header, has_extension_access
from app.services import extension_pairing as pairing
from app.utils.response import ResponseWrapper as R

router = APIRouter(prefix="/extension")


def _desktop(request: Request, response: Response):
    if not has_studio_header(request.scope):
        raise HTTPException(status_code=403, detail="需要桌面会话令牌")
    response.headers["Cache-Control"] = "no-store"


class PairingSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool | None = None
    allowed_extension_ids: list[str] | None = None


def _config(cfg):
    from app.core.runtime import get_runtime
    from app.services.native_messaging import get_native_host_status
    return R.success({
        **cfg,
        "api_base_hint": f"http://127.0.0.1:{get_runtime().backend_port}",
        "native_host": get_native_host_status(),
    })


@router.get("/pairing", dependencies=[Depends(_desktop)])
def read_pairing():
    return _config(pairing.read_pairing_config())


@router.put("/pairing", dependencies=[Depends(_desktop)])
def update_pairing(body: dict):
    try:
        settings = PairingSettings.model_validate(body)
        return _config(pairing.update_pairing_config(**settings.model_dump()))
    except ValidationError:
        return R.error("配对参数无效", code=400)
    except ValueError as exc:
        return R.error(str(exc), code=400)
    except OSError:
        return R.error("无法保存配对设置", code=500)


@router.post("/pairing/rotate", dependencies=[Depends(_desktop)])
def rotate():
    try:
        return _config(pairing.rotate_pairing_token())
    except OSError:
        return R.error("无法保存配对设置", code=500)


@router.post("/native-host/register", dependencies=[Depends(_desktop)])
def register_native():
    from app.services.native_messaging import register_native_host
    try:
        pairing.assert_official_native_pairing_slot()
        register_native_host()
        cfg = pairing.enable_official_native_pairing()
        return _config(cfg)
    except ValueError as exc:
        return R.error(str(exc), code=400)
    except (RuntimeError, OSError) as exc:
        return R.error(str(exc) or "注册浏览器免配直连失败", code=500)


@router.post("/native-host/unregister", dependencies=[Depends(_desktop)])
def unregister_native():
    from app.services.native_messaging import unregister_native_host
    try:
        unregister_native_host()
        return _config(pairing.read_pairing_config())
    except OSError:
        return R.error("取消浏览器免配直连失败", code=500)


def _models(providers, models):
    names = {str(p["id"]): p.get("name") or str(p["id"]) for p in providers
             if p and p.get("id") and p.get("enabled") and p.get("api_key_configured")}
    rows = []
    for model in models:
        pid = str(model.get("provider_id"))
        name = model.get("model_name")
        if pid not in names or not name:
            continue
        fields = (pid, names[pid], name, model.get("display_name") or name)
        if all(isinstance(v, str) and len(v) <= 200 for v in fields):
            rows.append(dict(zip(("provider_id", "provider_name", "model_name", "display_name"), fields)))
    return rows


@router.get("/status")
def status(request: Request):
    if not (has_studio_header(request.scope) or has_extension_access(request.scope)):
        raise HTTPException(status_code=403, detail="需要配对令牌")
    from app.routers.note import _active_lock, _active_tasks
    from app.services.model import ModelService
    from app.services.provider import ProviderService
    from app.services.purpose_preferences import get_purpose_preferences
    rows = _models(ProviderService.get_all_providers_safe(), ModelService.get_all_models_safe())
    preferred = (get_purpose_preferences() or {}).get("generation") or {}
    selected = next(
        (
            row for row in rows
            if row["provider_id"] == preferred.get("provider_id")
            and row["model_name"] == preferred.get("model_name")
        ),
        rows[0] if rows else {},
    )
    with _active_lock:
        count = len(_active_tasks)
    return R.success(dict(paired=True, models=rows, default_provider_id=selected.get("provider_id"),
                          default_model_name=selected.get("model_name"), active_jobs_count=count))
