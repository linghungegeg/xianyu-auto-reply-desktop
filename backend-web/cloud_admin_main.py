from __future__ import annotations

import asyncio
import faulthandler
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from loguru import logger

current_dir = Path(__file__).parent
project_root = current_dir.parent
sys.path.insert(0, str(current_dir))
sys.path.insert(0, str(project_root))

from app.core.config import get_settings
from common.utils.logging_utils import setup_logging

faulthandler.enable()
os.environ.setdefault("CLOUD_ADMIN_MODE", "true")
settings = get_settings()

setup_logging(
    log_file=Path(__file__).parent / "logs" / "backend-web.log",
    log_level=settings.log_level,
    third_party_loggers=["uvicorn", "uvicorn.error", "uvicorn.access", "fastapi", "httpx", "httpcore", "sqlalchemy"],
)


async def check_database_connection() -> bool:
    try:
        from common.db.session import async_engine
        from sqlalchemy import text

        async with async_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.error(f"数据库连接失败: {exc}")
        return False


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(f"{settings.project_name} cloud admin 启动中...")
    if not await check_database_connection():
        logger.error("数据库连接失败，服务退出")
        sys.exit(1)

    try:
        from common.db.init_database import init_database

        await init_database()
    except Exception as exc:
        logger.error(f"数据库初始化失败: {exc}")

    try:
        from app.services.jwt_secret_service import ensure_jwt_secret_key

        await ensure_jwt_secret_key(settings)
    except Exception as exc:
        logger.error(f"JWT 密钥自检失败: {exc}")

    from common.utils.logging_utils import apply_db_log_retention, run_db_log_retention_sync

    await apply_db_log_retention()
    log_retention_sync_task = asyncio.create_task(run_db_log_retention_sync())

    static_path = Path(settings.static_dir)
    for upload_dir in [
        static_path / "uploads",
        static_path / "uploads" / "face",
        static_path / "uploads" / "default_reply",
        static_path / "uploads" / "item_reply",
        static_path / "uploads" / "keywords",
        static_path / "uploads" / "confirm_receipt",
        static_path / "uploads" / "images",
        static_path / "uploads" / "files",
    ]:
        upload_dir.mkdir(parents=True, exist_ok=True)

    yield

    log_retention_sync_task.cancel()
    try:
        await log_retention_sync_task
    except asyncio.CancelledError:
        pass

    from app.core.http_client import close_http_client

    await close_http_client()


app = FastAPI(title=settings.project_name, version=settings.version, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

static_path = Path(settings.static_dir)
if static_path.exists():
    app.mount("/static", StaticFiles(directory=str(static_path)), name="static")

from app.api.routes import (
    account_login_logs,
    activation,
    advertisements,
    admin,
    announcements,
    api_cookie_renew_logs,
    auth,
    ai,
    auto_reply_logs,
    captcha,
    cookies_refresh_logs,
    db_backup_logs,
    feedback,
    health,
    geetest,
    popup_announcements,
    payment,
    product_publish,
    qrcode,
    risk_control_logs,
    system_settings,
    token_renewal_logs,
    upload,
    user_settings,
    users,
    version,
)

api_router = APIRouter()
api_router.include_router(health.router, tags=["健康检查"])
api_router.include_router(activation.router, prefix="/activation", tags=["激活码"])
api_router.include_router(auth.router, prefix="/auth", tags=["认证"])
api_router.include_router(captcha.router, tags=["验证码"])
api_router.include_router(geetest.router, tags=["极验验证码"])
api_router.include_router(users.router, prefix="/users", tags=["用户管理"])
api_router.include_router(user_settings.router, prefix="/user-settings", tags=["用户设置"])
api_router.include_router(admin.router, prefix="/admin", tags=["管理员功能"])
api_router.include_router(system_settings.router, prefix="/system-settings", tags=["系统设置"])
api_router.include_router(ai.router, prefix="/ai-reply-settings", tags=["AI回复"])
api_router.include_router(ai.test_router, tags=["AI回复测试"])
api_router.include_router(announcements.router, prefix="/announcements", tags=["公告管理"])
api_router.include_router(popup_announcements.router, prefix="/popup-announcements", tags=["弹窗公告"])
api_router.include_router(version.router, tags=["版本检测"])
api_router.include_router(advertisements.router, prefix="/advertisements", tags=["广告管理"])
api_router.include_router(feedback.router, prefix="/feedbacks", tags=["反馈管理"])
api_router.include_router(payment.router, tags=["支付管理"])
api_router.include_router(product_publish.cloud_ai_router)
api_router.include_router(qrcode.router, tags=["群二维码"])
api_router.include_router(upload.router, prefix="/upload", tags=["文件上传"])
api_router.include_router(auto_reply_logs.router, tags=["消息日志"])
api_router.include_router(account_login_logs.router, tags=["账号登录日志"])
api_router.include_router(db_backup_logs.router, tags=["数据库备份日志"])
api_router.include_router(risk_control_logs.router, tags=["风控日志"])
api_router.include_router(cookies_refresh_logs.router, prefix="/admin", tags=["COOKIES刷新日志"])
api_router.include_router(api_cookie_renew_logs.router, prefix="/admin", tags=["接口续期Cookies日志"])
api_router.include_router(token_renewal_logs.router, prefix="/admin", tags=["Token续期日志"])

# 资金流水（本地客户端个人设置页需要，与 admin 的 /admin/fund-flows 同源不同权限口径）
from fastapi import Depends, Query as _Query
from app.api import deps as _deps
from app.api.routes.distribution import get_fund_flow_service, FundFlowService
from common.models.user import User
from common.utils.auth_scope import resolve_owner_scope

_fund_flow_router = APIRouter(prefix="/distribution", tags=["资金流水"])


@_fund_flow_router.get("/fund-flows")
async def cloud_get_fund_flows(
    page: int = _Query(default=1, ge=1),
    page_size: int = _Query(default=20, ge=1, le=100),
    flow_type: str = _Query(default="", alias="type"),
    current_user: User = Depends(_deps.get_current_active_user),
    service: FundFlowService = Depends(get_fund_flow_service),
):
    """获取资金流水列表（客户端个人设置用；管理员可看所有，普通用户看自己）"""
    user_id, _ = resolve_owner_scope(current_user)
    return await service.get_fund_flows_paginated(
        user_id=user_id,
        flow_type=flow_type,
        page=page,
        page_size=page_size,
    )


api_router.include_router(_fund_flow_router)
app.include_router(api_router, prefix="/api/v1")


@app.get("/health")
async def health_check():
    from common.db.session import async_engine
    from sqlalchemy import text

    db_status = "unknown"
    try:
        async with async_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
            db_status = "connected"
    except Exception:
        db_status = "disconnected"

    return {"success": True, "data": {"service": settings.project_name, "status": "running", "database": db_status}}


def run_server() -> None:
    import uvicorn
    from common.utils.network_utils import resolve_listen_host

    uvicorn.run(
        app,
        host=resolve_listen_host(settings.host, settings.service_port),
        port=settings.service_port,
        log_level="info",
    )


if __name__ == "__main__":
    run_server()
