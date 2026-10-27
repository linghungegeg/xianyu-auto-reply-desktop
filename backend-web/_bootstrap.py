"""
Backend-Web服务核心启动逻辑

所有业务逻辑均在此文件中实现，main.py 仅作为最小入口桩。

功能：
1. 创建FastAPI应用
2. 配置CORS
3. 挂载静态文件目录
4. 设置日志输出（使用loguru）
5. 挂载API路由
6. 统一错误处理
7. 数据库连接检查
"""
from __future__ import annotations

import asyncio
import faulthandler
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from loguru import logger

from app.core.config import get_settings
from app.core.paths import STATIC_ROOT
from common.utils.logging_utils import setup_logging
from common.utils.network_utils import resolve_listen_host

faulthandler.enable()

settings = get_settings()

# 配置日志（控制台 + 文件 + 第三方库拦截）
setup_logging(
    log_file=(Path(os.environ["LOCAL_LOG_DIR"]) if os.environ.get("LOCAL_LOG_DIR") else Path(__file__).parent / "logs") / "backend-web.log",
    log_level=settings.log_level,
    third_party_loggers=["uvicorn", "uvicorn.error", "uvicorn.access", "fastapi", "httpx", "httpcore", "sqlalchemy"],
)


async def check_database_connection():
    """
    检查数据库连接
    
    如果连接失败，记录错误并退出服务
    """
    try:
        from common.db.session import async_engine
        from sqlalchemy import text
        
        logger.info("正在检查数据库连接...")
        async with async_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        logger.info("数据库连接成功")
        return True
    except Exception as e:
        logger.error(f"数据库连接失败: {str(e)}")
        logger.error("请检查数据库配置和网络连接")
        logger.error(f"数据库地址: {settings.mysql_host}:{settings.mysql_port}/{settings.mysql_database}")
        return False


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    logger.info(f"{settings.project_name} 启动中...")
    logger.info(f"服务端口: {settings.service_port}")
    logger.info(f"数据库: {settings.mysql_host}:{settings.mysql_port}/{settings.mysql_database}")

    local_client_runtime = _is_local_client_runtime()
    sqlite_path = settings.local_sqlite_file
    if local_client_runtime and not sqlite_path.is_file():
        logger.error(f"本地客户端 SQLite 数据库不存在: {sqlite_path}")
        sys.exit(1)

    # 检查数据库连接
    if not await check_database_connection():
        logger.error("数据库连接失败，服务退出")
        sys.exit(1)

    # 本地客户端使用打包阶段准备好的 SQLite 数据库，启动时不重复建表；
    # 但老设备升级新包后保留旧库文件，必须每次启动补一次新增列（幂等），
    # 否则新代码模型里新增的字段会导致老库查询报错。
    if local_client_runtime:
        logger.info(f"本地客户端使用随包 SQLite 数据库，跳过启动时 schema 初始化: {sqlite_path}")
        from common.db.local_sqlite import (
            apply_local_sqlite_column_migrations,
            ensure_local_client_browser_settings,
        )

        try:
            await apply_local_sqlite_column_migrations()
        except Exception as exc:
            logger.error(f"本地 SQLite 补列迁移失败: {exc}")
        await ensure_local_client_browser_settings()
    else:
        # 云端/MySQL 启动仍执行完整数据库初始化和迁移。
        try:
            from common.db.init_database import init_database
            await init_database()
        except Exception as e:
            logger.error(f"数据库初始化失败: {e}")
    
    # 自检 JWT 密钥：弱/默认值时自动生成强随机密钥并持久化（源码启动兜底）
    try:
        from app.services.jwt_secret_service import ensure_jwt_secret_key
        await ensure_jwt_secret_key(settings)
    except Exception as e:
        logger.error(f"JWT 密钥自检失败: {e}")
    
    # 从数据库加载日志保留天数配置
    from common.utils.logging_utils import apply_db_log_retention, run_db_log_retention_sync
    await apply_db_log_retention()
    log_retention_sync_task = asyncio.create_task(run_db_log_retention_sync())

    async def start_feishu_listeners() -> None:
        try:
            from common.services.feishu_listener_bootstrap import start_configured_listeners

            await start_configured_listeners()
        except Exception as error:
            logger.warning(f"飞书长连接启动失败（不影响其它功能）: {type(error).__name__}")

    feishu_startup_task = asyncio.create_task(start_feishu_listeners())

    
    # 确保上传目录存在
    static_path = STATIC_ROOT
    upload_dirs = [
        static_path / "uploads",
        static_path / "uploads" / "face",
        static_path / "uploads" / "default_reply",
        static_path / "uploads" / "item_reply",
        static_path / "uploads" / "keywords",
        static_path / "uploads" / "confirm_receipt",
        static_path / "uploads" / "images",
        static_path / "uploads" / "files",
    ]
    for upload_dir in upload_dirs:
        upload_dir.mkdir(parents=True, exist_ok=True)
    
    logger.info(f"静态文件目录: {static_path.absolute()}")
    logger.info("所有上传子目录已创建")
    
    from app.services.hotfix_service import finish_pending_restart

    hotfix_verification_task = asyncio.create_task(finish_pending_restart())
    yield
    hotfix_verification_task.cancel()
    feishu_startup_task.cancel()
    try:
        await feishu_startup_task
    except asyncio.CancelledError:
        pass
    
    logger.info(f"{settings.project_name} 关闭中...")
    
    # 停止所有在线聊天IM会话
    try:
        from app.services.chat_new import get_im_session_manager
        chat_manager = get_im_session_manager()
        await chat_manager.disconnect_all()
        logger.info("所有在线聊天IM会话已停止")
    except Exception as e:
        logger.error(f"停止在线聊天IM会话失败: {e}")
    
    # 关闭HTTP客户端
    from app.core.http_client import close_http_client
    await close_http_client()
    logger.info("HTTP客户端已关闭")

    # 关闭复用的 goofish API 连接池
    from common.services.order_service import close_goofish_connector
    await close_goofish_connector()
    logger.info("goofish API 连接池已关闭")

    log_retention_sync_task.cancel()
    try:
        await log_retention_sync_task
    except asyncio.CancelledError:
        pass


# 创建FastAPI应用
app = FastAPI(
    title=settings.project_name,
    version=settings.version,
    lifespan=lifespan,
)

# 配置CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


LOCAL_CLIENT_CORE_API_PREFIXES = (
    "/api/v1/cookies",
    "/api/v1/items",
    "/api/v1/orders",
    "/api/v1/product-publish",
    "/api/v1/product-monitor",
    "/api/v1/ai-reply-settings",
    "/api/v1/ai-reply-test",
    "/api/v1/messages",
    "/api/v1/default-replies",
    "/api/v1/message-filters",
    "/api/v1/auto-rate",
    "/api/v1/cards",
    "/api/v1/card-dock",
    "/api/v1/distribution",
    "/api/v1/cookie-refresh",
    "/api/v1/qr-login",
    "/api/v1/password-login",
    "/api/v1/shared-scan",
    "/api/v1/goofish/crawler",
    "/api/v1/system-settings",
    "/api/v1/system-control",
    "/api/v1/local-execution",
    "/api/v1/risk-control-logs",
    "/api/v1/captcha/slider-solve/test",
    "/api/v1/captcha/remote-config",
)

LOCAL_CLIENT_DISABLED_COMMERCIAL_API_PREFIXES = (
    "/api/v1/auth",
    "/api/v1/captcha/generate",
    "/api/v1/captcha/verify",
    "/api/v1/captcha/send-email-code",
    "/api/v1/captcha/verify-email-code",
    "/api/v1/geetest",
    "/api/v1/activation",
    "/api/v1/payment",
    "/api/v1/advertisements",
    "/api/v1/announcements",
    "/api/v1/popup-announcements",
    "/api/v1/feedbacks",
    "/api/v1/version",
)
LOCAL_CLIENT_ALLOWED_AUTH_PATHS = {
    "/api/v1/auth/local-session",
    "/api/v1/auth/verify",
    "/api/v1/auth/refresh",
    "/api/v1/auth/logout",
}

# 本地客户端仍须保留的 version 端点：热更的下载/进度/应用必须在本机执行
# （要写本机磁盘、重启本机服务），不能走云端。
#
# 刻意**不含** hotfix/check：客户端检查更新是走云端的（前端带 cloudApiConfig），
# 本地放行它只会让误调拿到本机空状态，反而掩盖问题。current/check 同属商业接口，
# 仍按 LOCAL_CLIENT_DISABLED_COMMERCIAL_API_PREFIXES 拦截到云端。
LOCAL_CLIENT_ALLOWED_VERSION_PATHS = (
    "/api/v1/version/current",
    "/api/v1/version/hotfix/check",
    "/api/v1/version/hotfix/download",
    "/api/v1/version/hotfix/status",
    "/api/v1/version/hotfix/apply",
)
LOCAL_CLIENT_LICENSE_CACHE_TTL_SECONDS = 30
LOCAL_CLIENT_ACTIVATION_REQUIRED_MESSAGE = "请激活卡密以后使用"
_local_license_cache: dict[str, object] = {
    "key": "",
    "expires_at": 0.0,
    "valid": False,
}


def _is_local_client_runtime() -> bool:
    return os.environ.get("LOCAL_CLIENT_MODE", "").strip().lower() == "true"


def _is_core_api_path(path: str) -> bool:
    return path.startswith("/api/v1/")


def _is_disabled_commercial_api_path(path: str) -> bool:
    if path in LOCAL_CLIENT_ALLOWED_AUTH_PATHS:
        return False
    # 热更的本地端点必须放行：它们要写本机磁盘、重启本机服务，云端做不到。
    if any(path.startswith(allowed) for allowed in LOCAL_CLIENT_ALLOWED_VERSION_PATHS):
        return False
    return any(path.startswith(prefix) for prefix in LOCAL_CLIENT_DISABLED_COMMERCIAL_API_PREFIXES)


def _is_unlicensed_account_binding_path(method: str, path: str) -> bool:
    normalized_method = method.upper()
    if path.startswith("/api/v1/qr-login") or path.startswith("/api/v1/password-login"):
        return True
    if normalized_method == "POST" and path == "/api/v1/cookies":
        return True
    if normalized_method == "PUT" and path.startswith("/api/v1/cookies/") and path.count("/") == 4:
        return True
    return False


def _is_unlicensed_public_path(method: str, path: str) -> bool:
    if method.upper() == "OPTIONS":
        return True
    # 热更端点不要求激活：卡密过期的用户也要能把客户端更新到最新版，
    # 否则他们卡在旧版本里无法自救。
    if any(path.startswith(allowed) for allowed in LOCAL_CLIENT_ALLOWED_VERSION_PATHS):
        return True
    return (
        path.startswith("/api/v1/health")
        or path == "/api/v1/system-settings/public"
        or path in LOCAL_CLIENT_ALLOWED_AUTH_PATHS
    )


def _verify_local_client_license() -> bool:
    try:
        from launcher.activation import _get_license_path, load_local_license_status
        from launcher.hardware_id import generate_machine_id

        license_path = _get_license_path()
        try:
            stat = license_path.stat()
            cache_key = f"{license_path}:{stat.st_mtime_ns}:{stat.st_size}"
        except OSError:
            cache_key = f"{license_path}:missing"

        now = time.monotonic()
        if _local_license_cache["key"] == cache_key and float(_local_license_cache["expires_at"]) > now:
            return bool(_local_license_cache["valid"])

        result = load_local_license_status(generate_machine_id())
        _local_license_cache["key"] = cache_key
        _local_license_cache["expires_at"] = now + LOCAL_CLIENT_LICENSE_CACHE_TTL_SECONDS
        _local_license_cache["valid"] = bool(result.get("valid")) and not bool(result.get("expired"))
    except Exception:
        return False
    return bool(_local_license_cache["valid"])


@app.middleware("http")
async def local_client_activation_guard(request: Request, call_next):
    if _is_local_client_runtime() and _is_disabled_commercial_api_path(request.url.path):
        return JSONResponse(
            status_code=410,
            content={
                "success": False,
                "code": 410,
                "message": "本地客户端商业接口已迁移至云端，请使用官方云端接口",
                "data": None,
            },
        )
    if (
        _is_local_client_runtime()
        and _is_core_api_path(request.url.path)
        and not _is_unlicensed_public_path(request.method, request.url.path)
        and not _is_unlicensed_account_binding_path(request.method, request.url.path)
    ):
        if not _verify_local_client_license():
            return JSONResponse(
                status_code=403,
                content={
                    "success": False,
                    "code": 403,
                    "message": LOCAL_CLIENT_ACTIVATION_REQUIRED_MESSAGE,
                    "data": None,
                },
            )
    return await call_next(request)

# 挂载静态文件目录
static_path = STATIC_ROOT
if static_path.exists():
    app.mount("/static", StaticFiles(directory=str(static_path)), name="static")
    logger.info(f"静态文件路径已挂载: /static -> {static_path.absolute()}")


# 挂载API路由
from app.api import api_router

app.include_router(api_router, prefix="/api/v1")


@app.get("/health")
async def health_check():
    """
    健康检查接口
    
    Returns:
        服务健康状态
    """
    from common.db.session import async_engine
    from sqlalchemy import text
    
    # 检查数据库连接
    db_status = "unknown"
    try:
        async with async_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            db_status = "connected"
    except Exception as e:
        logger.error(f"数据库连接检查失败: {str(e)}")
        db_status = "disconnected"
    
    from launcher.version import CURRENT_VERSION
    import os

    return {
        "success": db_status == "connected",
        "code": 200,
        "message": "服务运行正常",
        "data": {
            "service": settings.project_name,
            "version": CURRENT_VERSION,
            "pid": os.getpid(),
            "status": "running",
            "database": db_status,
        },
    }


@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    """
    全局异常处理器
    
    捕获所有未处理的异常,返回统一格式的错误响应
    """
    from fastapi import HTTPException
    from fastapi.responses import JSONResponse
    
    # 记录错误日志
    # 注意：loguru 默认对 message 调用 str.format(*args, **kwargs)。
    # 如果用 f-string 把 str(exc) 拼进 message，且 str(exc) 中含有 '{xxx}' 字面量
    # （例如 ResponseValidationError 的报错里就含有 dict repr），
    # loguru 会把这些 '{xxx}' 误认为是 format 占位符，进而抛 KeyError，
    # 让全局异常处理器自身崩溃，掩盖原始错误。
    # 解决：把动态值通过位置参数传入，message 里用 '{}' 占位（args 内的 '{' 不会被二次 format）。
    # 同时用 logger.opt(exception=exc) 让 loguru 自动附带 traceback，替代旧的 exc_info=True。
    logger.opt(exception=exc).error(
        "全局异常捕获: {}: {}\n请求路径: {}\n请求方法: {}",
        type(exc).__name__,
        str(exc),
        request.url.path,
        request.method,
    )
    
    # 处理HTTPException
    if isinstance(exc, HTTPException):
        return JSONResponse(
            status_code=200,  # 统一返回200
            content={
                "success": False,
                "code": exc.status_code,
                "message": exc.detail,
                "data": None,
            },
        )
    
    # 其他异常
    return JSONResponse(
        status_code=200,  # 统一返回200
        content={
            "success": False,
            "code": 500,
            "message": f"服务器内部错误: {str(exc)}",
            "data": None,
        },
    )


def run_server():
    """启动HTTP服务（供 main.py 的 __main__ 块调用）"""
    import uvicorn

    # 解析监听地址：默认 :: 双栈，Windows 或 IPv6 不可用时自动回退到 0.0.0.0
    listen_host = resolve_listen_host(settings.host, settings.service_port)

    uvicorn.run(
        "main:app",
        host=listen_host,
        port=settings.service_port,
        reload=False,
        log_level=settings.log_level.lower(),
    )
