"""
FastAPI依赖注入模块

功能：
1. 提供数据库会话依赖
2. 提供各种服务类的依赖注入
3. 提供用户认证依赖（当前用户、活跃用户、管理员用户）
4. JWT令牌验证
"""
from __future__ import annotations

import os
import time
import asyncio
from collections.abc import AsyncGenerator

import httpx
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import decode_token
from common.db.session import async_session_maker
from common.models import User, UserRole, UserStatus
from common.schemas.auth import TokenPayload

settings = get_settings()

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"/api/v1/auth/token")
DEFAULT_CLOUD_API_BASE_URL = "https://xy.1yxku.com"
CLOUD_TOKEN_CACHE_TTL_SECONDS = 60
_cloud_token_cache: dict[str, tuple[float, dict]] = {}
_cloud_token_inflight: dict[str, asyncio.Task[dict | None]] = {}


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """获取数据库会话"""
    async with async_session_maker() as session:
        yield session


def _is_local_client_runtime() -> bool:
    return os.environ.get("LOCAL_CLIENT_MODE", "").strip().lower() == "true"


def _get_cloud_api_base_url() -> str:
    return (os.environ.get("CLOUD_API_BASE_URL") or DEFAULT_CLOUD_API_BASE_URL).strip().rstrip("/")


async def _fetch_cloud_token(token: str) -> dict | None:
    cloud_api_base_url = _get_cloud_api_base_url()
    if not cloud_api_base_url:
        return None
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{cloud_api_base_url}/api/v1/auth/verify",
                headers={"Authorization": f"Bearer {token}"},
            )
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("authenticated"):
        return None
    return data


async def _verify_cloud_token(token: str) -> dict | None:
    cached = _cloud_token_cache.get(token)
    now = time.monotonic()
    if cached and cached[0] > now:
        return cached[1]

    task = _cloud_token_inflight.get(token)
    if task is None:
        task = asyncio.create_task(_fetch_cloud_token(token))
        _cloud_token_inflight[token] = task
    try:
        data = await task
    finally:
        if _cloud_token_inflight.get(token) is task:
            _cloud_token_inflight.pop(token, None)

    if not data:
        return None
    _cloud_token_cache[token] = (now + CLOUD_TOKEN_CACHE_TTL_SECONDS, data)
    return data


async def _get_or_sync_local_cloud_user(session: AsyncSession, cloud_user: dict) -> User | None:
    cloud_user_id = cloud_user.get("user_id")
    username = str(cloud_user.get("username") or "").strip()
    if not cloud_user_id or not username:
        return None

    external_id = f"cloud:{cloud_user_id}"
    local_email = f"cloud-{cloud_user_id}@local.client"
    result = await session.execute(select(User).where(User.external_id == external_id))
    user = result.scalar_one_or_none()

    if user is None:
        result = await session.execute(select(User).where(User.username == username))
        user = result.scalar_one_or_none()

    role = UserRole.ADMIN if bool(cloud_user.get("is_admin")) else UserRole.MEMBER
    account_limit = cloud_user.get("account_limit")
    account_limit_value = int(account_limit) if isinstance(account_limit, int) else None

    changed = False
    if user is None:
        user = User(
            external_id=external_id,
            username=username,
            email=local_email,
            password_hash="cloud-auth",
            status=UserStatus.ACTIVE,
            role=role,
            account_limit=account_limit_value,
        )
        session.add(user)
        changed = True
    else:
        updates = {
            "external_id": external_id,
            "status": UserStatus.ACTIVE,
            "role": role,
            "account_limit": account_limit_value,
        }
        if not user.email or (user.email.startswith("cloud:") and user.email.endswith("@local.client")):
            updates["email"] = local_email
        for key, value in updates.items():
            if getattr(user, key) != value:
                setattr(user, key, value)
                changed = True

    if changed:
        await session.commit()
        await session.refresh(user)
    return user


async def _repair_local_cloud_user_email(session: AsyncSession, user: User) -> None:
    external_id = user.external_id or ""
    if not external_id.startswith("cloud:"):
        return
    local_email = f"cloud-{external_id.split(':', 1)[1]}@local.client"
    if user.email == local_email:
        return
    if user.email and not (user.email.startswith("cloud:") and user.email.endswith("@local.client")):
        return
    user.email = local_email
    session.add(user)
    await session.commit()
    await session.refresh(user)


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    session: AsyncSession = Depends(get_db_session),
) -> User:
    """获取当前用户"""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = TokenPayload(**decode_token(token))
    except (JWTError, ValueError):
        if _is_local_client_runtime():
            cloud_user = await _verify_cloud_token(token)
            if cloud_user:
                user = await _get_or_sync_local_cloud_user(session, cloud_user)
                if user:
                    return user
        raise credentials_exception
    if payload.sub is None:
        raise credentials_exception

    # 查询用户
    try:
        local_user_id = int(payload.sub)
    except (TypeError, ValueError):
        local_user_id = 0
    result = await session.execute(select(User).where(User.id == local_user_id))
    user = result.scalar_one_or_none()

    if not user and _is_local_client_runtime() and local_user_id > 0:
        result = await session.execute(select(User).where(User.external_id == f"cloud:{local_user_id}"))
        user = result.scalar_one_or_none()

    if not user and _is_local_client_runtime():
        cloud_user = await _verify_cloud_token(token)
        if cloud_user:
            user = await _get_or_sync_local_cloud_user(session, cloud_user)

    if not user:
        raise credentials_exception
    if _is_local_client_runtime():
        await _repair_local_cloud_user_email(session, user)
    return user


async def get_current_active_user(current_user: User = Depends(get_current_user)) -> User:
    """获取当前活跃用户"""
    if current_user.status != UserStatus.ACTIVE:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Inactive user")
    return current_user


async def get_current_admin_user(current_user: User = Depends(get_current_active_user)) -> User:
    """获取当前管理员用户"""
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin privileges required")
    return current_user


async def get_current_local_execution_user(current_user: User = Depends(get_current_active_user)) -> User:
    """获取可管理本地执行控制的用户。"""
    if current_user.role == UserRole.ADMIN:
        return current_user

    is_local_client = os.environ.get("LOCAL_CLIENT_MODE", "").strip().lower() == "true"
    if is_local_client:
        return current_user

    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Local execution privileges required")


# ==================== Service 依赖注入 ====================

async def get_user_service(session: AsyncSession = Depends(get_db_session)):
    """获取用户服务"""
    from app.services.user_service import UserService
    return UserService(session)


async def get_account_service(session: AsyncSession = Depends(get_db_session)):
    """获取账号服务"""
    from app.services.account_service import AccountService
    return AccountService(session)


async def get_item_service(session: AsyncSession = Depends(get_db_session)):
    """获取商品服务"""
    from app.services.item_service import ItemService
    return ItemService(session)


async def get_order_service(session: AsyncSession = Depends(get_db_session)):
    """获取订单服务"""
    from app.services.order_service import OrderService
    return OrderService(session)


async def get_card_service(session: AsyncSession = Depends(get_db_session)):
    """获取卡券服务"""
    from app.services.card_service import CardService
    return CardService(session)


async def get_default_reply_service(session: AsyncSession = Depends(get_db_session)):
    """获取默认回复服务"""
    from app.services.default_reply_service import DefaultReplyService
    return DefaultReplyService(session)


async def get_keyword_service(session: AsyncSession = Depends(get_db_session)):
    """获取关键词服务"""
    from app.services.keyword_service import KeywordService
    return KeywordService(session)


async def get_notification_channel_service(session: AsyncSession = Depends(get_db_session)):
    """获取通知渠道服务"""
    from app.services.notification_service import NotificationChannelService
    return NotificationChannelService(session)


async def get_system_setting_service(session: AsyncSession = Depends(get_db_session)):
    """获取系统设置服务"""
    from app.services.system_setting_service import SystemSettingService
    return SystemSettingService(session)



async def get_risk_log_service(session: AsyncSession = Depends(get_db_session)):
    """获取风控日志服务"""
    from app.services.risk_control_log_service import RiskControlLogService
    return RiskControlLogService(session)


async def get_account_login_log_service(session: AsyncSession = Depends(get_db_session)):
    """获取账号登录日志服务"""
    from app.services.account_login_log_service import AccountLoginLogService
    return AccountLoginLogService(session)


async def get_db_backup_log_service(session: AsyncSession = Depends(get_db_session)):
    """获取数据库备份日志服务"""
    from app.services.db_backup_log_service import DbBackupLogService
    return DbBackupLogService(session)


async def get_ai_reply_service(session: AsyncSession = Depends(get_db_session)):
    """获取AI回复设置服务"""
    from app.services.ai_reply_service import AIReplySettingsService
    return AIReplySettingsService(session)


async def get_ai_conversation_service(session: AsyncSession = Depends(get_db_session)):
    """获取AI对话服务"""
    from app.services.ai_conversation_service import AIConversationService
    return AIConversationService(session)


async def get_auth_service(session: AsyncSession = Depends(get_db_session)):
    """获取认证服务"""
    from app.services.auth import AuthService
    return AuthService(session)


async def get_message_notification_service(session: AsyncSession = Depends(get_db_session)):
    """获取消息通知服务"""
    from app.services.notification_service import MessageNotificationService
    return MessageNotificationService(session)


async def get_blacklist_service(session: AsyncSession = Depends(get_db_session)):
    """获取黑名单服务"""
    from app.services.blacklist_service import BlacklistService
    return BlacklistService(session)


async def get_card_dock_service(session: AsyncSession = Depends(get_db_session)):
    """获取分销卡券对接服务"""
    from app.services.card_dock_service import CardDockService
    return CardDockService(session)
