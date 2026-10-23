"""
激活码公开API路由

功能：
1. 根据机器码生成试用激活码（15天）
2. 根据机器码生成续期码（5天）
3. 同一机器码每种类型每天只能生成一次
4. 所有生成记录写入 xy_activation_logs 表
均为公开接口，无需登录
"""
from __future__ import annotations

import hashlib
import logging
import re
import secrets
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, field_validator
from dateutil.relativedelta import relativedelta
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.deps import get_db_session
from common.models.fund_flow import FundFlow
from common.models.system_setting import SystemSetting
from common.models.user import User
from common.models.user_setting import UserSetting
from common.schemas.common import ApiResponse
from common.utils.time_utils import get_beijing_now_naive, safe_isoformat

logger = logging.getLogger(__name__)

router = APIRouter(tags=["激活码"])

# 激活码生成用的密钥盐值（与 launcher/activation.py 保持一致）
_SECRET_SALT = "XianyuAutoReply@2024#Lic"

# 北京时间时区
_BJ_TZ = timezone(timedelta(hours=8))

# 试用激活码默认天数
_TRIAL_DAYS = 15

# 续期码默认天数
_RENEW_DAYS = 5

_CARD_PERIOD_DAYS = {
    "hour": 0,
    "day": 1,
    "week": 7,
    "month": 30,
    "quarter": 90,
    "year": 365,
}

_CARD_PERIOD_LABELS = {
    "hour": "小时卡",
    "day": "天卡",
    "week": "周卡",
    "month": "月卡",
    "quarter": "季卡",
    "year": "年卡",
}

_CARD_PRICE_KEYS = {period: f"activation_card.price.{period}" for period in _CARD_PERIOD_DAYS}
_CARD_DAYS_KEYS = {period: f"activation_card.days.{period}" for period in _CARD_PERIOD_DAYS}
_CARD_SELF_PURCHASE_ENABLED_KEY = "activation_card.self_purchase_enabled"
_BALANCE_KEY = "balance"

# ========== SQL语句统一管理 ==========

# 查询指定机器码+类型在24小时内的最近一条记录（用于续期码限制）
SQL_CHECK_RECENT_LOG = text("""
    SELECT id, created_at FROM xy_activation_logs
    WHERE machine_id = :machine_id AND code_type = :code_type
      AND created_at >= :since
    ORDER BY created_at DESC
    LIMIT 1
""")

# 查询指定机器码是否已获取过试用激活码（永久限制，一个机器码只能获取一次）
SQL_CHECK_TRIAL_EXISTS = text("""
    SELECT id FROM xy_activation_logs
    WHERE machine_id = :machine_id AND code_type = 'generate'
    LIMIT 1
""")

# 插入激活码生成日志
SQL_INSERT_LOG = text("""
    INSERT INTO xy_activation_logs (machine_id, code_type, generated_code, days, ip_address, created_at)
    VALUES (:machine_id, :code_type, :generated_code, :days, :ip_address, :created_at)
""")

SQL_INSERT_CARD = text("""
    INSERT INTO xy_activation_logs (
        machine_id, code_type, generated_code, days, ip_address, created_at,
        user_id, bind_machine_id, status, period_type, last_event, remark
    )
    VALUES (
        '', :code_type, :generated_code, :days, :ip_address, :created_at,
        NULL, NULL, 'generated', :period_type, 'generate', :remark
    )
""")

SQL_INSERT_PURCHASED_CARD = text("""
    INSERT INTO xy_activation_logs (
        machine_id, code_type, generated_code, days, ip_address, created_at,
        user_id, bind_machine_id, status, period_type, last_event, remark
    )
    VALUES (
        '', :code_type, :generated_code, :days, :ip_address, :created_at,
        :user_id, NULL, 'generated', :period_type, 'purchase', :remark
    )
""")

SQL_COUNT_ADMIN_CARDS = text("""
    SELECT COUNT(*) AS total
    FROM xy_activation_logs
    WHERE code_type LIKE 'card_%'
      AND (:status IS NULL OR status = :status)
""")

SQL_LIST_ADMIN_CARDS = text("""
    SELECT
        l.id,
        l.generated_code,
        l.days,
        l.created_at,
        l.user_id,
        l.bind_machine_id,
        l.status,
        l.period_type,
        l.redeemed_at,
        l.expire_at,
        l.rebind_count,
        l.last_event,
        l.remark,
        u.username
    FROM xy_activation_logs l
    LEFT JOIN xy_users u ON u.id = l.user_id
    WHERE l.code_type LIKE 'card_%'
      AND (:status IS NULL OR l.status = :status)
    ORDER BY l.created_at DESC, l.id DESC
    LIMIT :limit OFFSET :offset
""")

SQL_SUMMARY_ADMIN_CARDS = text("""
    SELECT status, COUNT(*) AS total
    FROM xy_activation_logs
    WHERE code_type LIKE 'card_%'
    GROUP BY status
""")

SQL_SELECT_CARD_FOR_UPDATE = text("""
    SELECT id, user_id, bind_machine_id, status, period_type, days, expire_at, rebind_count
    FROM xy_activation_logs
    WHERE generated_code = :generated_code AND code_type LIKE 'card_%'
    LIMIT 1
    FOR UPDATE
""")

SQL_SELECT_CARD = text("""
    SELECT id, user_id, bind_machine_id, status, period_type, days, expire_at, rebind_count
    FROM xy_activation_logs
    WHERE generated_code = :generated_code AND code_type LIKE 'card_%'
    LIMIT 1
""")

SQL_SELECT_ACTIVE_USER_CARD = text("""
    SELECT id, bind_machine_id, expire_at, rebind_count
    FROM xy_activation_logs
    WHERE user_id = :user_id AND status = 'redeemed' AND expire_at > :now
    ORDER BY redeemed_at DESC, id DESC
    LIMIT 1
    FOR UPDATE
""")

SQL_SELECT_ACTIVE_USER_CARD_NO_LOCK = text("""
    SELECT id, bind_machine_id, expire_at, rebind_count
    FROM xy_activation_logs
    WHERE user_id = :user_id AND status = 'redeemed' AND expire_at > :now
    ORDER BY redeemed_at DESC, id DESC
    LIMIT 1
""")

SQL_UPDATE_CARD_REDEEMED = text("""
    UPDATE xy_activation_logs
    SET user_id = :user_id,
        bind_machine_id = :machine_id,
        status = 'redeemed',
        redeemed_at = :redeemed_at,
        expire_at = :expire_at,
        last_event = 'redeem'
    WHERE id = :id
""")

SQL_UPDATE_CARD_REBIND = text("""
    UPDATE xy_activation_logs
    SET bind_machine_id = :machine_id,
        rebind_count = rebind_count + 1,
        last_event = 'rebind'
    WHERE id = :id AND rebind_count < 1
""")

SQL_MARK_EXPIRED_USER_CARDS = text("""
    UPDATE xy_activation_logs
    SET status = 'expired', last_event = 'expire'
    WHERE user_id = :user_id AND status = 'redeemed' AND expire_at <= :now
""")

SQL_MARK_EXPIRED_CARD_BY_CODE = text("""
    UPDATE xy_activation_logs
    SET status = 'expired', last_event = 'expire'
    WHERE generated_code = :generated_code AND status = 'redeemed' AND expire_at <= :now
""")

SQL_MARK_EXPIRED_CARDS = text("""
    UPDATE xy_activation_logs
    SET status = 'expired', last_event = 'expire'
    WHERE code_type LIKE 'card_%' AND status = 'redeemed' AND expire_at <= :now
""")

# 查询指定机器码的历史记录（按创建时间倒序）
SQL_GET_HISTORY = text("""
    SELECT id, machine_id, code_type, generated_code, days, ip_address, created_at
    FROM xy_activation_logs
    WHERE machine_id = :machine_id
    ORDER BY created_at DESC
    LIMIT :limit OFFSET :offset
""")

# 查询指定机器码的历史记录总数
SQL_COUNT_HISTORY = text("""
    SELECT COUNT(*) as total FROM xy_activation_logs
    WHERE machine_id = :machine_id
""")


class ActivationRequest(BaseModel):
    """激活码/续期码请求参数"""
    machine_id: str

    @field_validator("machine_id")
    @classmethod
    def validate_machine_id(cls, v: str) -> str:
        """校验机器码格式：32位十六进制字符串"""
        v = v.strip().upper()
        if len(v) != 32:
            raise ValueError(f"机器码长度应为32位，当前{len(v)}位")
        if not re.match(r'^[0-9A-F]{32}$', v):
            raise ValueError("机器码应为十六进制字符串（0-9, A-F）")
        return v


class AdminCardGenerateRequest(BaseModel):
    period_type: Literal["hour", "day", "week", "month", "quarter", "year"]
    quantity: int = 1
    remark: str = ""

    @field_validator("remark")
    @classmethod
    def validate_remark(cls, v: str) -> str:
        remark = str(v or "").strip()
        if len(remark) > 500:
            raise ValueError("备注不能超过500个字符")
        return remark


class ClientCardPurchaseRequest(BaseModel):
    period_type: Literal["hour", "day", "week", "month", "quarter", "year"]


AdminCardStatus = Literal["generated", "redeemed", "expired"]


class RedeemCardRequest(BaseModel):
    card_code: str
    machine_id: str

    @field_validator("card_code")
    @classmethod
    def validate_card_code(cls, v: str) -> str:
        code = v.strip().upper()
        if not code:
            raise ValueError("请输入卡密")
        return code

    @field_validator("machine_id")
    @classmethod
    def validate_machine_id(cls, v: str) -> str:
        return ActivationRequest.validate_machine_id(v)


class RebindCardRequest(BaseModel):
    machine_id: str

    @field_validator("machine_id")
    @classmethod
    def validate_machine_id(cls, v: str) -> str:
        return ActivationRequest.validate_machine_id(v)


class PublicCardRequest(RedeemCardRequest):
    """客户端EXE使用的卡密请求：未登录前仅依赖卡密和机器码。"""


def _now_bj() -> datetime:
    """获取当前北京时间"""
    return datetime.now(_BJ_TZ)


def _mask_secret(value: str) -> str:
    text_value = str(value or "").strip()
    if len(text_value) <= 8:
        return "***"
    return f"{text_value[:4]}***{text_value[-4:]}"


def _mask_machine_id(value: str) -> str:
    text_value = str(value or "").strip().upper()
    if len(text_value) <= 12:
        return "***"
    return f"{text_value[:6]}***{text_value[-6:]}"


def _generate_card_code() -> str:
    return f"C-{secrets.token_hex(4).upper()}-{secrets.token_hex(4).upper()}-{secrets.token_hex(4).upper()}"


def _add_card_period(base_time: datetime, period_type: str) -> datetime:
    if period_type == "hour":
        return base_time + timedelta(hours=1)
    if period_type == "day":
        return base_time + timedelta(days=1)
    if period_type == "week":
        return base_time + timedelta(weeks=1)
    if period_type == "month":
        return base_time + relativedelta(months=1)
    if period_type == "quarter":
        return base_time + relativedelta(months=3)
    if period_type == "year":
        return base_time + relativedelta(years=1)
    raise ValueError("卡密类型无效")


def _calc_expire_time(days: int) -> int:
    """
    计算到期时间戳（北京时间）

    Args:
        days: 天数
    Returns:
        到期时间的Unix时间戳（秒）
    """
    expire = _now_bj() + timedelta(days=days)
    return int(expire.timestamp())


def _generate_activation_code(machine_id: str, expire_ts: int) -> str:
    """
    根据机器码和到期时间戳生成激活码

    激活码格式: {到期时间戳hex大写}-{签名16位大写}

    Args:
        machine_id: 32位大写机器码
        expire_ts: 到期时间的Unix时间戳（秒）
    Returns:
        激活码字符串
    """
    expire_hex = format(expire_ts, "X")
    sig = hashlib.sha256(
        f"{machine_id}:{expire_ts}:{_SECRET_SALT}".encode("utf-8")
    ).hexdigest()[:16].upper()
    return f"{expire_hex}-{sig}"


def _build_renew_signature(machine_id: str, duration_seconds: int, issue_marker: str | None = None) -> str:
    """
    构建续期码签名

    Args:
        machine_id: 32位大写机器码
        duration_seconds: 续期时长（秒）
        issue_marker: 可选的唯一标识符（用于防止重复使用）
    Returns:
        16位大写签名字符串
    """
    if issue_marker is None:
        payload = f"{machine_id}:R:{duration_seconds}:{_SECRET_SALT}"
    else:
        payload = f"{machine_id}:R:{duration_seconds}:{issue_marker}:{_SECRET_SALT}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16].upper()


def _generate_renew_code(machine_id: str, duration_seconds: int) -> str:
    """
    生成续期激活码（以R开头，区别于普通激活码）

    续期码格式: R{时长秒数hex大写}-{唯一标识16位hex}-{签名16位大写}
    签名 = SHA256(机器码:R:时长秒数:唯一标识:盐) 取前16位

    Args:
        machine_id: 32位大写机器码
        duration_seconds: 要续期的时长（秒）
    Returns:
        续期码字符串，格式如 "R278D00-A1B2C3D4E5F67890-ABCDEF1234567890"
    """
    # 生成唯一标识符，用于防止续期码被重复使用
    issue_marker = secrets.token_hex(8).upper()
    dur_hex = format(duration_seconds, "X")
    sig = _build_renew_signature(machine_id, duration_seconds, issue_marker)
    return f"R{dur_hex}-{issue_marker}-{sig}"


def _format_expire_time(expire_ts: int) -> str:
    """格式化到期时间为北京时间字符串"""
    dt = datetime.fromtimestamp(expire_ts, tz=_BJ_TZ)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _serialize_admin_card(row) -> dict:
    card = row._mapping if hasattr(row, "_mapping") else row
    period_type = str(card["period_type"] or "").replace("card_", "")
    days = int(card["days"] or 0)
    return {
        "id": card["id"],
        "card_code_masked": _mask_secret(card["generated_code"]),
        "period_type": period_type,
        "days": days,
        "duration_text": _format_card_duration(period_type, days),
        "status": card["status"],
        "user_id": card["user_id"],
        "username": card["username"],
        "machine_id": _mask_machine_id(card["bind_machine_id"]) if card["bind_machine_id"] else None,
        "redeemed_at": safe_isoformat(card["redeemed_at"]),
        "expire_at": safe_isoformat(card["expire_at"]),
        "rebind_count": int(card["rebind_count"] or 0),
        "last_event": card["last_event"],
        "remark": card["remark"],
        "created_at": safe_isoformat(card["created_at"]),
    }


def _normalize_money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


def _parse_non_negative_money(value: str) -> Decimal | None:
    text_value = str(value or "").strip()
    if text_value == "":
        return None
    try:
        amount = Decimal(text_value)
    except (InvalidOperation, ValueError):
        return None
    if amount < 0:
        return None
    return _normalize_money(amount)


def _parse_positive_days(value: str, fallback: int) -> int:
    try:
        days = int(str(value or "").strip())
    except (TypeError, ValueError):
        return fallback
    return days if days > 0 else fallback


def _is_truthy_setting(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"true", "1", "yes", "on"}


def _format_card_duration(period_type: str, days: int) -> str:
    if period_type == "hour":
        return "1小时"
    return f"{days}天"


def _get_card_duration_delta(card, period_type: str) -> timedelta:
    if period_type == "hour":
        return timedelta(hours=1)
    return timedelta(days=_get_card_duration_days(card, period_type))


async def _load_card_products(db: AsyncSession) -> dict:
    keys = list(_CARD_PRICE_KEYS.values()) + list(_CARD_DAYS_KEYS.values()) + [_CARD_SELF_PURCHASE_ENABLED_KEY]
    rows = (await db.execute(select(SystemSetting.key, SystemSetting.value).where(SystemSetting.key.in_(keys)))).all()
    settings = {str(row._mapping["key"]): str(row._mapping["value"] or "") for row in rows}
    purchase_enabled = _is_truthy_setting(settings.get(_CARD_SELF_PURCHASE_ENABLED_KEY))

    products = []
    for period_type, default_days in _CARD_PERIOD_DAYS.items():
        price = _parse_non_negative_money(settings.get(_CARD_PRICE_KEYS[period_type], "0") or "0")
        days = 0 if period_type == "hour" else _parse_positive_days(settings.get(_CARD_DAYS_KEYS[period_type], ""), default_days)
        products.append({
            "period_type": period_type,
            "label": _CARD_PERIOD_LABELS[period_type],
            "price": f"{price:.2f}" if price is not None else "0.00",
            "days": days,
            "duration_text": _format_card_duration(period_type, days),
            "enabled": purchase_enabled,
        })
    return {"purchase_enabled": purchase_enabled, "products": products}


def _find_card_product(products: list[dict], period_type: str) -> dict | None:
    for product in products:
        if product["period_type"] == period_type:
            return product
    return None


def _get_card_duration_days(card, period_type: str) -> int:
    return _parse_positive_days(str(card.get("days") or ""), _CARD_PERIOD_DAYS.get(period_type, 1))


def _build_history_expire_info(code_type: str, generated_code: str) -> tuple[str | None, bool | None, str]:
    if code_type != "generate":
        return None, None, "不适用"

    parts = (generated_code or "").strip().upper().split("-")
    if len(parts) != 2:
        return None, None, "未知"

    try:
        expire_ts = int(parts[0], 16)
    except ValueError:
        return None, None, "未知"

    expired = int(_now_bj().timestamp()) > expire_ts
    return _format_expire_time(expire_ts), expired, "已到期" if expired else "未到期"


def _get_client_ip(request: Request) -> str:
    """获取客户端真实IP地址"""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip.strip()
    return request.client.host if request.client else "unknown"


def _select_card_statement(db: AsyncSession):
    return SQL_SELECT_CARD if db.get_bind().dialect.name == "sqlite" else SQL_SELECT_CARD_FOR_UPDATE


def _select_active_user_card_statement(db: AsyncSession):
    return SQL_SELECT_ACTIVE_USER_CARD_NO_LOCK if db.get_bind().dialect.name == "sqlite" else SQL_SELECT_ACTIVE_USER_CARD


def _last_insert_id_statement(db: AsyncSession):
    return text("SELECT last_insert_rowid()") if db.get_bind().dialect.name == "sqlite" else text("SELECT LAST_INSERT_ID()")


async def _check_daily_limit(
    db: AsyncSession, machine_id: str, code_type: str
) -> dict | None:
    """
    检查指定机器码+类型在24小时内是否已生成过

    Args:
        db: 数据库会话
        machine_id: 机器码
        code_type: 类型（generate / renew）
    Returns:
        None表示未超限，否则返回包含剩余时间的提示信息字典
    """
    since = _now_bj() - timedelta(hours=24)
    result = await db.execute(SQL_CHECK_RECENT_LOG, {
        "machine_id": machine_id,
        "code_type": code_type,
        "since": since,
    })
    row = result.first()
    if row is None:
        return None

    # 计算剩余等待时间
    last_time = row.created_at
    # 确保 last_time 带时区信息
    if last_time.tzinfo is None:
        last_time = last_time.replace(tzinfo=_BJ_TZ)
    next_available = last_time + timedelta(hours=24)
    now = _now_bj()
    remaining = next_available - now
    if remaining.total_seconds() <= 0:
        return None

    hours = int(remaining.total_seconds()) // 3600
    mins = (int(remaining.total_seconds()) % 3600) // 60
    type_name = "获取激活码" if code_type == "generate" else "获取续期码"
    return {
        "message": f"该机器码每天只能{type_name}一次，请{hours}小时{mins}分钟后再试"
    }


async def _save_activation_log(
    db: AsyncSession, machine_id: str, code_type: str,
    generated_code: str, days: int, ip_address: str
) -> None:
    """
    保存激活码生成记录到数据库

    Args:
        db: 数据库会话
        machine_id: 机器码
        code_type: 类型（generate / renew）
        generated_code: 生成的激活码/续期码
        days: 有效天数
        ip_address: 请求IP
    """
    await db.execute(SQL_INSERT_LOG, {
        "machine_id": machine_id,
        "code_type": code_type,
        "generated_code": generated_code,
        "days": days,
        "ip_address": ip_address,
        "created_at": _now_bj(),
    })
    await db.commit()


async def _mark_expired_cards(db: AsyncSession, user_id: int) -> None:
    await db.execute(SQL_MARK_EXPIRED_USER_CARDS, {"user_id": user_id, "now": get_beijing_now_naive()})


@router.post("/generate", response_model=ApiResponse)
async def generate_trial_activation(
    req: ActivationRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    生成试用激活码（公开接口，无需登录）
    默认有效期15天，同一机器码只能获取一次
    """
    try:
        # 检查该机器码是否已获取过试用激活码（永久限制）
        exists_result = await db.execute(SQL_CHECK_TRIAL_EXISTS, {
            "machine_id": req.machine_id,
        })
        if exists_result.first():
            return ApiResponse(success=False, message="该机器码已获取过试用激活码，每个机器码只能获取一次")

        expire_ts = _calc_expire_time(_TRIAL_DAYS)
        code = _generate_activation_code(req.machine_id, expire_ts)
        expire_str = _format_expire_time(expire_ts)

        # 记录生成日志
        ip = _get_client_ip(request)
        await _save_activation_log(
            db, req.machine_id, "generate", code, _TRIAL_DAYS, ip
        )

        logger.info(f"生成试用激活码: machine_id={req.machine_id[:8]}***, days={_TRIAL_DAYS}, ip={ip}")

        return ApiResponse(
            success=True,
            message="激活码生成成功",
            data={
                "activation_code": code,
                "expire_time": expire_str,
                "days": _TRIAL_DAYS,
                "machine_id": req.machine_id,
            }
        )
    except Exception as e:
        logger.error(f"生成试用激活码失败: {e}")
        return ApiResponse(success=False, message=str(e))


@router.post("/renew", response_model=ApiResponse)
async def generate_renew_activation(
    req: ActivationRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
):
    """
    生成续期码（公开接口，无需登录）
    默认续期5天，同一机器码每天只能生成一次
    """
    try:
        # 检查24小时内是否已生成过
        limit_result = await _check_daily_limit(db, req.machine_id, "renew")
        if limit_result:
            return ApiResponse(success=False, message=limit_result["message"])

        duration_seconds = _RENEW_DAYS * 86400
        code = _generate_renew_code(req.machine_id, duration_seconds)

        # 记录生成日志
        ip = _get_client_ip(request)
        await _save_activation_log(
            db, req.machine_id, "renew", code, _RENEW_DAYS, ip
        )

        logger.info(f"生成续期码: machine_id={req.machine_id[:8]}***, days={_RENEW_DAYS}, ip={ip}")

        return ApiResponse(
            success=True,
            message="续期码生成成功",
            data={
                "renew_code": code,
                "days": _RENEW_DAYS,
                "machine_id": req.machine_id,
            }
        )
    except Exception as e:
        logger.error(f"生成续期码失败: {e}")
        return ApiResponse(success=False, message=str(e))


@router.post("/history", response_model=ApiResponse)
async def get_activation_history(
    req: ActivationRequest,
    page: int = 1,
    page_size: int = 20,
    db: AsyncSession = Depends(get_db_session),
):
    """
    查询激活码生成历史记录（公开接口，无需登录）
    
    根据机器码查询该机器的所有激活码/续期码生成记录，按创建时间倒序排列
    """
    try:
        # 查询总数
        count_result = await db.execute(SQL_COUNT_HISTORY, {
            "machine_id": req.machine_id,
        })
        total = count_result.scalar() or 0
        
        # 查询记录列表
        offset = (page - 1) * page_size
        result = await db.execute(SQL_GET_HISTORY, {
            "machine_id": req.machine_id,
            "limit": page_size,
            "offset": offset,
        })
        rows = result.fetchall()
        
        # 格式化结果
        records = []
        for row in rows:
            created_at = row.created_at
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=_BJ_TZ)
            expire_time, expired, expire_status = _build_history_expire_info(row.code_type, row.generated_code)
            records.append({
                "id": row.id,
                "code_type": row.code_type,
                "code_type_name": "激活码" if row.code_type == "generate" else "续期码",
                "generated_code": _mask_secret(row.generated_code),
                "days": row.days,
                "ip_address": row.ip_address,
                "expire_time": expire_time,
                "expired": expired,
                "expire_status": expire_status,
                "created_at": created_at.strftime("%Y-%m-%d %H:%M:%S"),
            })
        
        total_pages = (total + page_size - 1) // page_size
        
        return ApiResponse(
            success=True,
            message="查询成功",
            data={
                "records": records,
                "total": total,
                "page": page,
                "page_size": page_size,
                "total_pages": total_pages,
            }
        )
    except Exception as e:
        logger.error(f"查询激活码历史失败: {e}")
        return ApiResponse(success=False, message=str(e))


@router.post("/admin/cards", response_model=ApiResponse)
async def admin_generate_cards(
    req: AdminCardGenerateRequest,
    request: Request,
    current_user: User = Depends(deps.get_current_admin_user),
    db: AsyncSession = Depends(get_db_session),
):
    """管理员生成小时/天/周/月/季/年卡密，复用 xy_activation_logs 记录生命周期。"""
    if req.quantity < 1 or req.quantity > 100:
        return ApiResponse(success=False, message="单次生成数量必须在1到100之间")

    now = get_beijing_now_naive()
    ip = _get_client_ip(request)
    cards: list[dict[str, str | int]] = []
    for _ in range(req.quantity):
        code = _generate_card_code()
        plain_code = code
        await db.execute(SQL_INSERT_CARD, {
            "code_type": f"card_{req.period_type}",
            "generated_code": code,
            "days": _CARD_PERIOD_DAYS[req.period_type],
            "ip_address": ip,
            "created_at": now,
            "period_type": req.period_type,
            "remark": req.remark,
        })
        card_id = (await db.execute(_last_insert_id_statement(db))).scalar()
        cards.append({
            "id": int(card_id or 0),
            "card_code": plain_code,
            "card_code_masked": _mask_secret(code),
            "period_type": req.period_type,
            "days": _CARD_PERIOD_DAYS[req.period_type],
            "duration_text": _format_card_duration(req.period_type, _CARD_PERIOD_DAYS[req.period_type]),
        })

    await db.commit()
    logger.info(
        "管理员生成卡密: admin_id=%s, period=%s, quantity=%s, ip=%s",
        current_user.id,
        req.period_type,
        req.quantity,
        ip,
    )
    return ApiResponse(success=True, message="卡密生成成功", data={"cards": cards})


@router.get("/admin/cards", response_model=ApiResponse)
async def admin_list_cards(
    status_filter: AdminCardStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(deps.get_current_admin_user),
    db: AsyncSession = Depends(get_db_session),
):
    """管理员查看卡密生命周期，仍复用 xy_activation_logs，不返回完整卡密或机器码。"""
    now = get_beijing_now_naive()
    await db.execute(SQL_MARK_EXPIRED_CARDS, {"now": now})
    await db.commit()

    params = {"status": status_filter, "limit": limit, "offset": offset}
    total = (await db.execute(SQL_COUNT_ADMIN_CARDS, params)).scalar() or 0
    rows = (await db.execute(SQL_LIST_ADMIN_CARDS, params)).all()
    items = [_serialize_admin_card(row) for row in rows]
    summary = {
        "generated": 0,
        "redeemed": 0,
        "expired": 0,
    }
    summary_rows = (await db.execute(SQL_SUMMARY_ADMIN_CARDS)).all()
    for row in summary_rows:
        item_status = str(row._mapping["status"] or "")
        if item_status in summary:
            summary[item_status] = int(row._mapping["total"] or 0)
    return ApiResponse(
        success=True,
        message="查询成功",
        data={
            "items": items,
            "total": total,
            "limit": limit,
            "offset": offset,
            "summary": summary,
        },
    )


@router.get("/card-products", response_model=ApiResponse)
async def get_card_products(
    _: User = Depends(deps.get_current_active_user),
    db: AsyncSession = Depends(get_db_session),
):
    """客户端读取可购买卡密商品，只返回服务端价格、时长和开关配置。"""
    product_data = await _load_card_products(db)
    return ApiResponse(success=True, message="查询成功", data=product_data)


@router.post("/client/purchase", response_model=ApiResponse)
async def purchase_card(
    req: ClientCardPurchaseRequest,
    request: Request,
    current_user: User = Depends(deps.get_current_active_user),
    db: AsyncSession = Depends(get_db_session),
):
    """客户端购买卡密：客户端只提交类型，价格和天数全部以服务端配置为准。"""
    product_data = await _load_card_products(db)
    if not product_data["purchase_enabled"]:
        return ApiResponse(success=False, message="卡密自助购买未开放")
    product = _find_card_product(product_data["products"], req.period_type)
    if not product or not product["enabled"] or product["price"] is None:
        return ApiResponse(success=False, message="该卡密暂未开放购买")

    price = _parse_non_negative_money(str(product["price"]))
    if price is None:
        return ApiResponse(success=False, message="卡密价格配置有误，请联系管理员")
    days = int(product["days"])
    if req.period_type != "hour" and days <= 0:
        return ApiResponse(success=False, message="卡密天数配置有误，请联系管理员")

    lock_stmt = select(UserSetting).where(
        UserSetting.user_id == current_user.id,
        UserSetting.key == _BALANCE_KEY,
    ).with_for_update()
    balance_setting = (await db.execute(lock_stmt)).scalar_one_or_none()
    try:
        balance_before = Decimal(balance_setting.value or "0") if balance_setting else Decimal("0")
    except (InvalidOperation, ValueError):
        await db.rollback()
        return ApiResponse(success=False, message="账户余额数据异常，请联系管理员")

    balance_before = _normalize_money(balance_before)
    if balance_before < price:
        await db.rollback()
        return ApiResponse(
            success=False,
            message=f"余额不足，购买{product['label']}需 ¥{price:.2f}，当前余额 ¥{balance_before:.2f}",
        )

    balance_after = _normalize_money(balance_before - price)
    if balance_setting:
        balance_setting.value = f"{balance_after:.2f}"
    else:
        balance_setting = UserSetting(
            user_id=int(current_user.id),
            key=_BALANCE_KEY,
            value=f"{balance_after:.2f}",
            description="用户余额",
        )
        db.add(balance_setting)

    now = get_beijing_now_naive()
    card_code = _generate_card_code()
    purchase_remark = f"客户端充值{product['label']}"
    await db.execute(SQL_INSERT_PURCHASED_CARD, {
        "code_type": f"card_{req.period_type}",
        "generated_code": card_code,
        "days": days,
        "ip_address": _get_client_ip(request),
        "created_at": now,
        "period_type": req.period_type,
        "user_id": int(current_user.id),
        "remark": purchase_remark,
    })
    card_id = int((await db.execute(_last_insert_id_statement(db))).scalar() or 0)

    db.add(FundFlow(
        user_id=int(current_user.id),
        type="expense",
        amount=f"{price:.2f}",
        balance_before=f"{balance_before:.2f}",
        balance_after=f"{balance_after:.2f}",
        description=f"{purchase_remark}，卡密ID: {card_id}",
    ))

    await db.commit()
    logger.info(
        "用户购买卡密: user_id=%s, card_id=%s, card=%s, period=%s, days=%s, price=%s",
        current_user.id,
        card_id,
        _mask_secret(card_code),
        req.period_type,
        days,
        f"{price:.2f}",
    )
    return ApiResponse(
        success=True,
        message="购买成功",
        data={
            "card_code": card_code,
            "period_type": req.period_type,
            "days": days,
            "duration_text": product["duration_text"],
            "price": f"{price:.2f}",
            "balance": f"{balance_after:.2f}",
            "created_at": safe_isoformat(now),
        },
    )


@router.post("/redeem", response_model=ApiResponse)
async def redeem_card(
    req: RedeemCardRequest,
    current_user: User = Depends(deps.get_current_active_user),
    db: AsyncSession = Depends(get_db_session),
):
    """客户端兑换卡密：同一张卡密只绑定一个用户和一个机器码。"""
    now = get_beijing_now_naive()
    await _mark_expired_cards(db, int(current_user.id))

    row = (await db.execute(_select_card_statement(db), {"generated_code": req.card_code})).first()
    if row is None:
        await db.rollback()
        return ApiResponse(success=False, message="卡密无效，请检查后重试")
    card = row._mapping

    status_text = str(card["status"] or "")
    if status_text == "expired" or (card["expire_at"] and card["expire_at"] <= now):
        await db.execute(SQL_MARK_EXPIRED_USER_CARDS, {"user_id": current_user.id, "now": now})
        await db.commit()
        return ApiResponse(success=False, message="卡密已到期，请重新获取有效卡密")
    if status_text == "redeemed":
        same_user = int(card["user_id"] or 0) == int(current_user.id)
        same_machine = str(card["bind_machine_id"] or "").upper() == req.machine_id
        if same_user and same_machine:
            return ApiResponse(
                success=True,
                message="卡密已兑换，无需重复兑换",
                data={"expire_at": safe_isoformat(card["expire_at"]), "machine_id": _mask_machine_id(req.machine_id)},
            )
        await db.rollback()
        return ApiResponse(success=False, message="卡密已被兑换或机器码不匹配")
    if status_text != "generated":
        await db.rollback()
        return ApiResponse(success=False, message="卡密状态不可兑换")

    active_row = (await db.execute(
        _select_active_user_card_statement(db),
        {"user_id": current_user.id, "now": now},
    )).first()
    if active_row is not None:
        active_machine = str(active_row._mapping["bind_machine_id"] or "").upper()
        if active_machine and active_machine != req.machine_id:
            await db.rollback()
            return ApiResponse(success=False, message="当前账号已绑定其他机器，请先使用一次换绑")

    user = (await db.execute(select(User).where(User.id == current_user.id).with_for_update())).scalar_one()
    period_type = str(card["period_type"] or "").replace("card_", "")
    base_time = user.expire_at if user.expire_at and user.expire_at > now else now
    expire_at = base_time + _get_card_duration_delta(card, period_type)
    user.expire_at = expire_at
    await db.execute(SQL_UPDATE_CARD_REDEEMED, {
        "id": card["id"],
        "user_id": current_user.id,
        "machine_id": req.machine_id,
        "redeemed_at": now,
        "expire_at": expire_at,
    })
    await db.commit()
    logger.info(
        "用户兑换卡密: user_id=%s, card=%s, machine=%s, period=%s",
        current_user.id,
        _mask_secret(req.card_code),
        _mask_machine_id(req.machine_id),
        period_type,
    )
    return ApiResponse(
        success=True,
        message="卡密兑换成功",
        data={"expire_at": safe_isoformat(expire_at), "machine_id": _mask_machine_id(req.machine_id)},
    )


@router.post("/rebind", response_model=ApiResponse)
async def rebind_card(
    req: RebindCardRequest,
    current_user: User = Depends(deps.get_current_active_user),
    db: AsyncSession = Depends(get_db_session),
):
    """客户端一次换绑：复用当前用户有效卡密记录，不新增第二个绑定关系。"""
    now = get_beijing_now_naive()
    await _mark_expired_cards(db, int(current_user.id))
    row = (await db.execute(
        _select_active_user_card_statement(db),
        {"user_id": current_user.id, "now": now},
    )).first()
    if row is None:
        await db.commit()
        return ApiResponse(success=False, message="当前账号没有有效激活，请先重新激活")

    card = row._mapping
    current_machine = str(card["bind_machine_id"] or "").upper()
    if current_machine == req.machine_id:
        await db.rollback()
        return ApiResponse(success=False, message="新机器码与当前绑定机器一致，无需换绑")
    if int(card["rebind_count"] or 0) >= 1:
        await db.rollback()
        return ApiResponse(success=False, message="该激活记录已使用过一次换绑")

    await db.execute(SQL_UPDATE_CARD_REBIND, {"id": card["id"], "machine_id": req.machine_id})
    await db.commit()
    logger.info(
        "用户换绑卡密: user_id=%s, from=%s, to=%s",
        current_user.id,
        _mask_machine_id(current_machine),
        _mask_machine_id(req.machine_id),
    )
    return ApiResponse(success=True, message="换绑成功", data={"machine_id": _mask_machine_id(req.machine_id)})


@router.post("/status", response_model=ApiResponse)
async def activation_status(
    req: RebindCardRequest,
    current_user: User = Depends(deps.get_current_active_user),
    db: AsyncSession = Depends(get_db_session),
):
    """查询当前账号激活状态；到期时写回既有激活日志状态。"""
    now = get_beijing_now_naive()
    await _mark_expired_cards(db, int(current_user.id))
    row = (await db.execute(
        _select_active_user_card_statement(db),
        {"user_id": current_user.id, "now": now},
    )).first()
    await db.commit()
    if row is None:
        return ApiResponse(success=False, message="当前账号未激活或已到期，请重新激活")
    card = row._mapping
    bind_machine = str(card["bind_machine_id"] or "").upper()
    if bind_machine != req.machine_id:
        return ApiResponse(success=False, message="机器码不匹配，请使用已绑定设备或执行一次换绑")
    return ApiResponse(
        success=True,
        message="激活有效",
        data={"expire_at": safe_isoformat(card["expire_at"]), "machine_id": _mask_machine_id(req.machine_id)},
    )


@router.post("/client/redeem", response_model=ApiResponse)
async def client_redeem_card(
    req: PublicCardRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """EXE客户端兑换卡密：登录前使用，复用 xy_activation_logs，不创建第二套license表。"""
    now = get_beijing_now_naive()
    row = (await db.execute(_select_card_statement(db), {"generated_code": req.card_code})).first()
    if row is None:
        await db.rollback()
        return ApiResponse(success=False, message="卡密无效，请检查后重试")
    card = row._mapping

    if card["expire_at"] and card["expire_at"] <= now:
        await db.execute(SQL_MARK_EXPIRED_CARD_BY_CODE, {"generated_code": req.card_code, "now": now})
        await db.commit()
        return ApiResponse(success=False, message="卡密已到期，请重新获取有效卡密")

    status_text = str(card["status"] or "")
    if status_text == "redeemed":
        same_machine = str(card["bind_machine_id"] or "").upper() == req.machine_id
        if same_machine:
            await db.rollback()
            return ApiResponse(
                success=True,
                message="卡密已兑换，无需重复兑换",
                data={
                    "expire_at": safe_isoformat(card["expire_at"]),
                    "machine_id": _mask_machine_id(req.machine_id),
                },
            )
        await db.rollback()
        return ApiResponse(success=False, message="卡密已绑定其他机器，请使用换绑")
    if status_text != "generated":
        await db.rollback()
        return ApiResponse(success=False, message="卡密状态不可兑换")

    period_type = str(card["period_type"] or "").replace("card_", "")
    expire_at = now + _get_card_duration_delta(card, period_type)
    await db.execute(SQL_UPDATE_CARD_REDEEMED, {
        "id": card["id"],
        "user_id": None,
        "machine_id": req.machine_id,
        "redeemed_at": now,
        "expire_at": expire_at,
    })
    await db.commit()
    logger.info(
        "客户端兑换卡密: card=%s, machine=%s, period=%s",
        _mask_secret(req.card_code),
        _mask_machine_id(req.machine_id),
        period_type,
    )
    return ApiResponse(
        success=True,
        message="卡密兑换成功",
        data={"expire_at": safe_isoformat(expire_at), "machine_id": _mask_machine_id(req.machine_id)},
    )


@router.post("/client/claim", response_model=ApiResponse)
async def claim_client_card(
    req: PublicCardRequest,
    current_user: User = Depends(deps.get_current_active_user),
    db: AsyncSession = Depends(get_db_session),
):
    """将本机登录前兑换的空用户卡密关联到当前云端账号。"""
    now = get_beijing_now_naive()
    row = (await db.execute(_select_card_statement(db), {"generated_code": req.card_code})).first()
    if row is None:
        await db.rollback()
        return ApiResponse(success=False, message="卡密无效，无法关联用户")
    card = row._mapping
    if str(card["status"] or "") != "redeemed" or not card["expire_at"] or card["expire_at"] <= now:
        await db.rollback()
        return ApiResponse(success=False, message="卡密未激活或已到期，无法关联用户")
    if str(card["bind_machine_id"] or "").upper() != req.machine_id:
        await db.rollback()
        return ApiResponse(success=False, message="机器码不匹配，无法关联用户")
    bound_user_id = card["user_id"]
    if bound_user_id is not None and int(bound_user_id) != int(current_user.id):
        await db.rollback()
        return ApiResponse(success=False, message="卡密已关联其他用户")
    if bound_user_id is None:
        await db.execute(
            text("UPDATE xy_activation_logs SET user_id = :user_id, last_event = 'claim' WHERE id = :id AND user_id IS NULL"),
            {"id": card["id"], "user_id": current_user.id},
        )
        await db.commit()
        logger.info("客户端卡密关联用户: user_id=%s, card=%s", current_user.id, _mask_secret(req.card_code))
    else:
        await db.rollback()
    return ApiResponse(success=True, message="卡密已关联当前用户")


@router.post("/client/status", response_model=ApiResponse)
async def client_activation_status(
    req: PublicCardRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """EXE客户端校验卡密状态。"""
    now = get_beijing_now_naive()
    row = (await db.execute(_select_card_statement(db), {"generated_code": req.card_code})).first()
    if row is None:
        await db.rollback()
        return ApiResponse(success=False, message="卡密无效，请重新激活")
    card = row._mapping
    if card["expire_at"] and card["expire_at"] <= now:
        await db.execute(SQL_MARK_EXPIRED_CARD_BY_CODE, {"generated_code": req.card_code, "now": now})
        await db.commit()
        return ApiResponse(success=False, message="卡密已到期，请重新激活")
    if str(card["status"] or "") != "redeemed":
        await db.rollback()
        return ApiResponse(success=False, message="卡密尚未兑换")
    if str(card["bind_machine_id"] or "").upper() != req.machine_id:
        await db.rollback()
        return ApiResponse(success=False, message="机器码不匹配，请使用已绑定设备或执行一次换绑")
    await db.rollback()
    return ApiResponse(
        success=True,
        message="激活有效",
        data={"expire_at": safe_isoformat(card["expire_at"]), "machine_id": _mask_machine_id(req.machine_id)},
    )


@router.post("/client/rebind", response_model=ApiResponse)
async def client_rebind_card(
    req: PublicCardRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """EXE客户端一次换绑：卡密本身作为换绑凭证，仍复用原记录。"""
    now = get_beijing_now_naive()
    row = (await db.execute(_select_card_statement(db), {"generated_code": req.card_code})).first()
    if row is None:
        await db.rollback()
        return ApiResponse(success=False, message="卡密无效，请重新激活")
    card = row._mapping
    if card["expire_at"] and card["expire_at"] <= now:
        await db.execute(SQL_MARK_EXPIRED_CARD_BY_CODE, {"generated_code": req.card_code, "now": now})
        await db.commit()
        return ApiResponse(success=False, message="卡密已到期，请重新激活")
    if str(card["status"] or "") != "redeemed":
        await db.rollback()
        return ApiResponse(success=False, message="卡密尚未兑换")
    current_machine = str(card["bind_machine_id"] or "").upper()
    if current_machine == req.machine_id:
        await db.rollback()
        return ApiResponse(success=False, message="新机器码与当前绑定机器一致，无需换绑")
    if int(card["rebind_count"] or 0) >= 1:
        await db.rollback()
        return ApiResponse(success=False, message="该激活记录已使用过一次换绑")
    await db.execute(SQL_UPDATE_CARD_REBIND, {"id": card["id"], "machine_id": req.machine_id})
    await db.commit()
    logger.info(
        "客户端换绑卡密: card=%s, from=%s, to=%s",
        _mask_secret(req.card_code),
        _mask_machine_id(current_machine),
        _mask_machine_id(req.machine_id),
    )
    return ApiResponse(success=True, message="换绑成功", data={"machine_id": _mask_machine_id(req.machine_id)})
