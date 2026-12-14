"""Authenticated desktop controls and shared byte-range serving."""
import os
from typing import Literal
from fastapi import APIRouter, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field

from app.core.studio_auth import has_studio_header
from app.services import audio_study as audio, media_stream
from app.utils.response import ResponseWrapper as R


def _no_store(res):
    res.headers["Cache-Control"] = "no-store"
    return res


def _error(code, msg):
    return _no_store(JSONResponse(dict(code=code, msg=msg, data=None), status_code=code))


class _Desktop(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def guarded(request: Request):
            if (not os.getenv("STUDIO_IPC_TOKEN", "").strip()
                    or len(request.headers.getlist("x-studio-token")) != 1
                    or not has_studio_header(request.scope)
                    or "x-companion-token" in request.headers
                    or any(k.lower() == "companion_token" for k in request.query_params)):
                return _error(403, "需要桌面授权")
            try:
                return _no_store(await handler(request))
            except RequestValidationError:
                return _error(400, "听学请求参数无效")
            except audio.Invalid as exc:
                return _error(400, str(exc))
            except FileNotFoundError:
                return _error(404, "笔记或曲目不存在")
            except ValueError:
                return _error(400, "听学参数或记录无效")
            except Exception:
                return _error(502, "听学服务不可用，请检查模型、语音引擎与存储设置")
        return guarded


router = APIRouter(prefix="/audio-study", route_class=_Desktop)


class Generate(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False, str_max_length=200)
    scope: Literal["daily_review", "note"]
    task_id: str | None = Field(None, min_length=1)
    mode: Literal["quick", "podcast"] | None = None
    limit: int = Field(8, ge=1, le=500)
    provider_id: str | None = Field(None, min_length=1)
    model_name: str | None = Field(None, min_length=1)
    voice: str | None = Field(None, min_length=1)
    speed: float | None = Field(None, ge=0.5, le=2)


@router.get("/config")
def read_config():
    return _no_store(R.success(audio.read_audio_study_config()))


@router.put("/config")
def update_config(body: dict):
    return _no_store(R.success(audio.update_audio_study_config(body)))


@router.get("/tracks")
def tracks(scope: str | None = None, task_id: str | None = None):
    return R.success({"items": audio.list_tracks(scope, task_id)})


@router.post("/generate")
def generate(body: Generate):
    return R.success(audio.generate_audio_track(**body.model_dump()))


@router.delete("/tracks/{track_id}")
def delete(track_id: str):
    return R.success(audio.delete_track(track_id))


@router.api_route("/tracks/{track_id}/stream", methods=["GET", "HEAD"])
def stream(request: Request, track_id: str):
    try:
        path, _ = audio.get_track_file(track_id)
        size = path.stat().st_size
    except Exception:
        return _error(404, "曲目不存在")
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-store",
               "Content-Type": media_stream.guess_media_type(path)}
    ranges = request.headers.getlist("range")
    try:
        if ranges and (len(ranges) != 1 or not ranges[0].strip()):
            raise ValueError()
        part = media_stream.parse_http_range(request.headers.get("range"), size)
    except ValueError:
        return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
    start, end = part or (0, size - 1)
    if part:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    headers["Content-Length"] = str(end - start + 1)
    status = 206 if part else 200
    if request.method == "HEAD":
        return Response(status_code=status, headers=headers)
    return StreamingResponse(media_stream.iter_file_range(path, start, end),
                             status_code=status, headers=headers)
