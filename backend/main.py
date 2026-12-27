import sys
from contextlib import redirect_stdout

if __name__ == "__main__" and "--mcp" in sys.argv:
    with redirect_stdout(sys.stderr):
        from app.mcp_server import main as mcp_main
    raise SystemExit(mcp_main())

if __name__ == "__main__" and (
    "--native-host" in sys.argv
    or any(arg.startswith("chrome-extension://") for arg in sys.argv[1:])
):
    from app.native_host import main as native_host_main
    raise SystemExit(native_host_main())

import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from app.core.studio_auth import StudioCORSMiddleware
from starlette.staticfiles import StaticFiles
from runtime_env import load_dotenv

from app.db.init_db import init_db
from app.db.provider_dao import seed_default_providers
from app.exceptions.exception_handlers import register_exception_handlers
# from app.db.model_dao import init_model_table
# from app.db.provider_dao import init_provider_table
from app.utils.logger import get_logger
from app import create_app
from app.core.runtime import get_runtime
from app.core.studio_auth import StudioAuthMiddleware, resolve_cors_origin_regex
from app.services.transcriber_config_manager import TranscriberConfigManager
from events import register_handler

logger = get_logger(__name__)
load_dotenv()

runtime = get_runtime()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动序列拆成 5 步、每步独立日志 + 异常时打明确的 [startup N/5 FAILED] 标记。
    # 目的：用户 docker logs 一眼能看出后端死在哪一步，避免「容器一直重启但看不出原因」。
    try:
        get_runtime().ensure_dirs()
        logger.info("[startup 1/5] register_handler() — 注册事件处理器")
        register_handler()

        logger.info("[startup 2/5] init_db() — 初始化 SQLite 数据库")
        init_db()

        logger.info("[startup 3/5] TranscriberConfigManager — 读取转写器配置")
        # 转写器不再在启动时强制初始化，而是在首次生成笔记时按需创建。
        # 如果配置了不可用的类型（如 mlx-whisper 未安装），会在使用时报错而非静默回退。
        _cfg = TranscriberConfigManager().get_config()
        logger.info(
            f"           当前转写器: type={_cfg['transcriber_type']}, "
            f"model_size={_cfg['whisper_model_size']}"
        )

        logger.info("[startup 4/5] seed_default_providers() — 初始化默认 LLM 供应商")
        seed_default_providers()

        from app.services.note_storage import (
            cleanup_completed_runs,
            cleanup_deleted_checkpoints,
            clear_restored_tombstones,
            recover_interrupted_runs,
        )
        for task_id in recover_interrupted_runs():
            logger.warning("中断任务已标记为可重试: %s", task_id)
        for pending_dir in cleanup_completed_runs():
            logger.warning("临时截图清理待重试: %s", pending_dir)
        for task_id in clear_restored_tombstones():
            logger.info("已清除恢复笔记的删除标记: %s", task_id)
        cleaned_checkpoints = cleanup_deleted_checkpoints()
        if cleaned_checkpoints:
            logger.info("已清理 %d 份已删笔记遗留检查点", len(cleaned_checkpoints))

        # 默认只标记中断任务等待用户继续（继续会产生模型调用）；设置 BILINOTE_AUTO_RESUME_JOBS=1 时启动即自动继续。
        from app.jobs.manager import get_job_manager
        job_manager = get_job_manager()
        if os.getenv("BILINOTE_AUTO_RESUME_JOBS", "").strip().lower() in ("1", "true", "yes"):
            resumed = job_manager.resume_interrupted()
            logger.info("已自动继续中断任务 %d 个，未能继续 %d 个", len(resumed["resumed"]), len(resumed["failed"]))
        elif job_manager.interrupted_count():
            logger.info("有 %d 个任务因重启中断，可在蒸馏队列中继续", job_manager.interrupted_count())

        # 把已配置的代理 export 到环境变量，让 huggingface_hub（whisper 模型下载）
        # 也能走代理——含转写时的按需下载（issue #417）。
        from app.services.proxy_config_manager import ProxyConfigManager
        _proxy = ProxyConfigManager().apply_to_env()
        if _proxy:
            logger.info(f"           已应用全局代理到环境变量: {_proxy}")

        logger.info("[startup 5/5] 启动完成，等待请求")
    except Exception:
        logger.exception("[startup FAILED] 后端启动期异常，详见堆栈；容器会退出并由 restart 策略决定是否重试")
        raise

    from app.services import extension_pairing, native_messaging
    try:
        native_messaging.write_native_runtime(get_runtime().backend_port)
        if native_messaging.get_native_host_status().get("registered"):
            extension_pairing.ensure_native_pairing_ready()
    except Exception:
        logger.warning("初始化浏览器扩展原生直连状态失败；桌面服务仍可用")
    try:
        yield
    finally:
        native_messaging.clear_native_runtime()
        from app.services import caption_translation
        caption_translation.shutdown()
        from app.services.task_serial_executor import note_submissions
        note_submissions.cancel_waiting()

app = create_app(lifespan=lifespan)

# 桌面安装/受控模式仅放行 Tauri WebView 源，开发/容器模式保留本地端口与扩展兼容。
# Starlette 后注册中间件在外层，因此 CORSMiddleware 放最外层，保证预检与 403 响应均正确携带 CORS 头。
CORS_ORIGIN_REGEX = resolve_cors_origin_regex()

# 不在这里压缩响应：桌面端走本机回环，压缩大笔记只会卡住事件循环；Docker 部署由 nginx 压缩。
app.add_middleware(StudioAuthMiddleware)
register_exception_handlers(app)
app.add_middleware(StudioCORSMiddleware, allow_origin_regex=CORS_ORIGIN_REGEX)
app.mount(
    runtime.static_url_path,
    StaticFiles(directory=str(runtime.static_dir), check_dir=False),
    name="static",
)
app.mount(
    "/uploads",
    StaticFiles(directory=str(runtime.uploads_dir), check_dir=False),
    name="uploads",
)


if __name__ == "__main__":
    cfg = get_runtime()
    logger.info(f"Starting server on {cfg.backend_host}:{cfg.backend_port}")
    uvicorn.run(app, host=cfg.backend_host, port=cfg.backend_port, reload=False)
