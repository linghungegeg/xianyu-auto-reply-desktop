"""
系统设置路由

功能：
1. 提供系统设置的读取与更新接口
2. 针对日志保留天数（log.retention_days）提供实时生效：
   - 保存成功后立即刷新当前 backend-web 进程的日志保留策略
   - 通过内部 HTTP 通知 websocket / scheduler 服务刷新
   - 未通知成功的服务由各自启动的自动同步任务兜底补齐
"""
from __future__ import annotations

import os
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends
from loguru import logger

from app.api import deps
from app.core.config import get_settings
from app.core.http_client import get_http_client
from common.models.user import User, UserRole
from common.schemas.common import ApiResponse
from common.schemas.system_setting import RemoteTokenTestRequest, SystemSettingUpdate
from app.services.system_setting_service import SENSITIVE_KEYS, SystemSettingService
from common.services.remote_token_api import (
    TOKEN_REMOTE_SECRET_KEY_SETTING_KEY,
    TOKEN_REMOTE_URL_SETTING_KEY,
    is_remote_token_empty_cookies_message,
    request_remote_xianyu_token,
    validate_remote_token_settings,
)
from common.services.remote_token_risk_log_service import record_remote_token_risk_log
from common.services.token_api_mode import (
    TOKEN_API_MODE_REMOTE,
    TOKEN_API_MODE_SETTING_KEY,
    TOKEN_API_MODES,
)
from common.utils.logging_utils import update_log_retention
from common.utils.browser_utils import is_frozen

router = APIRouter(tags=["system_settings"])

# 日志保留天数的设置键，与前端保持一致
LOG_RETENTION_KEY = "log.retention_days"
PASSWORD_LOGIN_MODE_KEY = "password_login.mode"
PASSWORD_LOGIN_MODES = {"protocol", "browser"}
CAPTCHA_SLIDER_MODE_KEY = "captcha.slider_mode"
CAPTCHA_SLIDER_MODES = {"browser", "real_mouse"}
TOKEN_REMOTE_SETTING_KEYS = {
    TOKEN_API_MODE_SETTING_KEY,
    TOKEN_REMOTE_URL_SETTING_KEY,
    TOKEN_REMOTE_SECRET_KEY_SETTING_KEY,
}
WITHDRAW_MIN_AMOUNT_KEY = "withdraw.min_amount"
ACTIVATION_CARD_PRICE_KEYS = {
    "activation_card.price.hour",
    "activation_card.price.day",
    "activation_card.price.week",
    "activation_card.price.month",
    "activation_card.price.quarter",
    "activation_card.price.year",
}
ACTIVATION_CARD_SELF_PURCHASE_ENABLED_KEY = "activation_card.self_purchase_enabled"
ACTIVATION_CARD_DAYS_KEYS = {
    "activation_card.days.day",
    "activation_card.days.week",
    "activation_card.days.month",
    "activation_card.days.quarter",
    "activation_card.days.year",
}
AI_PRICE_SETTING_KEYS = {"ai.price.content", "ai.price.image"}
AI_TEXT_PROVIDER_KEYS = {"ai.text.provider_type", "ai.text.fallback.provider_type"}
AI_TEXT_URL_KEYS = {"ai.text.base_url", "ai.text.fallback.base_url"}
AI_TEXT_TEXT_KEYS = {
    "ai.text.model_name",
    "ai.text.api_key",
    "ai.text.fallback.model_name",
    "ai.text.fallback.api_key",
}
AI_TEXT_REASONING_KEYS = {"ai.text.reasoning_effort", "ai.text.fallback.reasoning_effort"}
AI_IMAGE_PROVIDER_KEYS = {"ai.image.provider_type", "ai.image.fallback.provider_type"}
AI_IMAGE_URL_KEYS = {"ai.image.base_url", "ai.image.fallback.base_url"}
AI_IMAGE_TEXT_KEYS = {
    "ai.image.model_name",
    "ai.image.api_key",
    "ai.image.fallback.model_name",
    "ai.image.fallback.api_key",
}
VERSION_SETTING_KEYS = {
    "software.version.latest",
    "software.version.description",
    "software.version.filename",
    "software.version.download_url",
    "software.version.force_update",
}
PAYMENT_DEFAULT_METHOD_KEY = "payment.default_method"
PAYMENT_ALIPAY_SOURCE_KEY = "payment.alipay_source"
PAYMENT_WXPAY_SOURCE_KEY = "payment.wxpay_source"
PAYMENT_ORDER_TIMEOUT_MINUTES_KEY = "payment.order_timeout_minutes"
PAYMENT_DEFAULT_METHODS = {"alipay", "wxpay", "stripe", "airwallex"}
PAYMENT_ALIPAY_SOURCES = {"official_alipay", "easypay_alipay"}
PAYMENT_WXPAY_SOURCES = {"official_wxpay", "easypay_wxpay"}
EASYPAY_PAYMENT_MODE_KEY = "easypay.payment_mode"
EASYPAY_PAYMENT_MODES = {"qrcode", "popup"}
CURRENCY_SETTING_KEYS = {"stripe.currency", "airwallex.currency"}
STRIPE_PAYMENT_METHODS_KEY = "stripe.payment_methods"
STRIPE_PAYMENT_METHODS = {"card", "link", "alipay", "wechat_pay"}
AIRWALLEX_COUNTRY_CODE_KEY = "airwallex.country_code"
CLOUD_ADMIN_EXECUTION_SETTING_KEYS = {
    PASSWORD_LOGIN_MODE_KEY,
    CAPTCHA_SLIDER_MODE_KEY,
    "account.face_verify_timeout_disable",
    "proxy.api_url",
    "proxy.enabled",
    *TOKEN_REMOTE_SETTING_KEYS,
}

NON_ADMIN_ALLOWED_KEYS = {
    "disclaimer.title",
    "disclaimer.content",
    "disclaimer.checkbox_text",
    "disclaimer.agree_button_text",
    "disclaimer.disagree_button_text",
    "login.system_name",
    "login.system_title",
    "login.system_description",
    "auth.footer_ad_html",
    "theme.effect",
    "theme.color_preset",
    "theme.font_family",
    "navigation.hidden_menu_keys",
    "distribution.fee_type",
    "distribution.fee_rate",
    "withdraw.min_amount",
    "runtime.is_exe_mode",
    # 普通用户需读取续期单价以在个人设置中计算续期总价
    "user.renew_month_price",
    *ACTIVATION_CARD_PRICE_KEYS,
    *ACTIVATION_CARD_DAYS_KEYS,
    ACTIVATION_CARD_SELF_PURCHASE_ENABLED_KEY,
}


def _is_cloud_admin_runtime() -> bool:
    return os.environ.get("CLOUD_ADMIN_MODE", "").strip().lower() == "true"


def _is_local_client_runtime() -> bool:
    return (
        os.environ.get("LOCAL_CLIENT_MODE", "").strip().lower() == "true"
        and not _is_cloud_admin_runtime()
    )


def _parse_log_retention_days(raw_value: str) -> tuple[int | None, str | None]:
    """解析日志保留天数输入，范围 1~365，返回 (天数, 错误提示)。"""
    value = str(raw_value or "").strip()
    if not value.isdigit():
        return None, "日志保留天数必须为1到365之间的整数"

    retention_days = int(value)
    if not (1 <= retention_days <= 365):
        return None, "日志保留天数必须为1到365之间的整数"
    return retention_days, None


# 布尔值字符串统一解析：代理开关等场景使用
_TRUE_VALUES = {"true", "1", "yes", "on"}


def _is_truthy(raw_value: str | None) -> bool:
    """把字符串形式的布尔值（'true'/'false'/'1'/'0' 等）统一解析为 bool。"""
    return str(raw_value or "").strip().lower() in _TRUE_VALUES


def _validate_ai_stage5_setting(key: str, raw_value: str) -> tuple[str | None, str | None]:
    """校验阶段5 AI计费与切换配置，返回 (规范化值, 错误信息)。"""
    value = str(raw_value or "").strip()
    if key == "ai.timeout_seconds":
        if not value.isdigit():
            return None, "AI超时时间必须为5到300之间的整数秒"
        timeout = int(value)
        if not (5 <= timeout <= 300):
            return None, "AI超时时间必须为5到300之间的整数秒"
        return str(timeout), None
    if key == "ai.failover_enabled":
        normalized = "true" if _is_truthy(value) else "false"
        return normalized, None
    if key in AI_PRICE_SETTING_KEYS:
        try:
            price = Decimal(value or "0")
        except (InvalidOperation, ValueError):
            return None, "AI生成单价必须为非负数字（最多两位小数）"
        if price < 0:
            return None, "AI生成单价不能为负数"
        if price > Decimal("10000"):
            return None, "AI生成单价不能超过10000元"
        if price.quantize(Decimal("0.01")) != price:
            return None, "AI生成单价最多保留两位小数"
        return f"{price:.2f}", None
    if key in AI_TEXT_PROVIDER_KEYS or key in AI_IMAGE_PROVIDER_KEYS:
        if value not in {"openai_compatible"}:
            return None, "AI通道类型目前仅支持 openai_compatible"
        return value, None
    if key in AI_TEXT_URL_KEYS or key in AI_IMAGE_URL_KEYS:
        if value and not (value.startswith("https://") or value.startswith("http://127.0.0.1") or value.startswith("http://localhost")):
            return None, "AI通道Base URL必须使用HTTPS；本机开发仅允许localhost"
        return value, None
    if key in AI_TEXT_TEXT_KEYS or key in AI_IMAGE_TEXT_KEYS:
        if len(value) > 1000:
            return None, "AI通道配置过长"
        return value, None
    if key in AI_TEXT_REASONING_KEYS:
        if value not in {"", "low", "medium", "high"}:
            return None, "AI文案推理等级无效"
        return value, None
    return None, None


def _validate_version_setting(key: str, raw_value: str) -> tuple[str | None, str | None]:
    value = str(raw_value or "").strip()
    if key not in VERSION_SETTING_KEYS:
        return None, None
    if len(value) > 1000:
        return None, "版本配置内容过长"
    if key == "software.version.force_update":
        return "true" if _is_truthy(value) else "false", None
    if key == "software.version.latest":
        if value and len(value) > 64:
            return None, "版本号长度不能超过64个字符"
        return value, None
    if key == "software.version.download_url":
        if not value:
            return value, None
        if value.startswith("https://"):
            return value, None
        if str(get_settings().environment).strip().lower() != "production" and (
            value.startswith("http://127.0.0.1") or value.startswith("http://localhost")
        ):
            return value, None
        return None, "更新下载地址必须使用HTTPS；本机开发仅允许localhost"
    return value, None


def _validate_payment_setting(key: str, raw_value: str) -> tuple[str | None, str | None]:
    value = str(raw_value or "").strip()
    if key == PAYMENT_DEFAULT_METHOD_KEY:
        normalized = value.lower()
        if normalized not in PAYMENT_DEFAULT_METHODS:
            return None, "默认收款方式无效，请选择支付宝、微信、Stripe 或 Airwallex"
        return normalized, None
    if key == PAYMENT_ALIPAY_SOURCE_KEY:
        normalized = value.lower()
        if normalized not in PAYMENT_ALIPAY_SOURCES:
            return None, "支付宝来源无效，请选择原生支付宝或易支付支付宝"
        return normalized, None
    if key == PAYMENT_WXPAY_SOURCE_KEY:
        normalized = value.lower()
        if normalized not in PAYMENT_WXPAY_SOURCES:
            return None, "微信来源无效，请选择原生微信支付或易支付微信"
        return normalized, None
    if key == PAYMENT_ORDER_TIMEOUT_MINUTES_KEY:
        if not value.isdigit():
            return None, "订单超时时间必须为1到1440之间的整数分钟"
        timeout_minutes = int(value)
        if not (1 <= timeout_minutes <= 1440):
            return None, "订单超时时间必须为1到1440之间的整数分钟"
        return str(timeout_minutes), None
    if key == EASYPAY_PAYMENT_MODE_KEY:
        normalized = value.lower() or "qrcode"
        if normalized not in EASYPAY_PAYMENT_MODES:
            return None, "易支付模式无效，请选择二维码或收银台跳转"
        return normalized, None
    if key in CURRENCY_SETTING_KEYS:
        normalized = value.upper() or "CNY"
        if len(normalized) != 3 or not normalized.isalpha():
            return None, "支付币种必须为3位字母代码，例如 CNY、USD"
        return normalized, None
    if key == STRIPE_PAYMENT_METHODS_KEY:
        methods = [item.strip().lower() for item in value.split(",") if item.strip()]
        if not methods or any(item not in STRIPE_PAYMENT_METHODS for item in methods):
            return None, "Stripe 支付类型无效，可选 card、link、alipay、wechat_pay"
        if len(set(methods)) != len(methods):
            return None, "Stripe 支付类型不能重复"
        return ",".join(methods), None
    if key == AIRWALLEX_COUNTRY_CODE_KEY:
        normalized = value.upper() or "CN"
        if len(normalized) != 2 or not normalized.isalpha():
            return None, "Airwallex 国家/地区代码必须为2位字母代码，例如 CN、HK"
        return normalized, None
    return None, None


def _validate_withdraw_setting(key: str, raw_value: str) -> tuple[str | None, str | None]:
    value = str(raw_value or "").strip()
    if key != WITHDRAW_MIN_AMOUNT_KEY:
        return None, None
    if value == "":
        return "", None
    try:
        amount = Decimal(value)
    except (InvalidOperation, ValueError):
        return None, "最低提现金额必须为非负数字（最多两位小数）"
    if amount < 0:
        return None, "最低提现金额不能为负数"
    if amount > Decimal("10000"):
        return None, "最低提现金额不能超过10000元"
    if amount.quantize(Decimal("0.01")) != amount:
        return None, "最低提现金额最多保留两位小数"
    return f"{amount:.2f}", None


def _validate_activation_card_setting(key: str, raw_value: str) -> tuple[str | None, str | None]:
    value = str(raw_value or "").strip()
    if key == ACTIVATION_CARD_SELF_PURCHASE_ENABLED_KEY:
        return "true" if _is_truthy(value) else "false", None
    if key in ACTIVATION_CARD_PRICE_KEYS:
        if value == "":
            return "0.00", None
        try:
            price = Decimal(value)
        except (InvalidOperation, ValueError):
            return None, "卡密价格必须为非负数字（最多两位小数）"
        if price < 0:
            return None, "卡密价格不能为负数"
        if price > Decimal("10000"):
            return None, "卡密价格不能超过10000元"
        if price.quantize(Decimal("0.01")) != price:
            return None, "卡密价格最多保留两位小数"
        return f"{price:.2f}", None
    if key in ACTIVATION_CARD_DAYS_KEYS:
        if not value.isdigit():
            return None, "卡密开通天数必须为正整数"
        days = int(value)
        if days <= 0 or days > 3650:
            return None, "卡密开通天数必须为1到3650之间的整数"
        return str(days), None
    return None, None


async def _validate_proxy_setting(
    key: str,
    new_value: str,
    service: SystemSettingService,
) -> str | None:
    """
    代理设置跨键校验：防止绕过前端直接 PUT 产生非法状态。

    - PUT proxy.enabled=true：要求数据库中 proxy.api_url 已非空
    - PUT proxy.api_url=''：要求当前 proxy.enabled 为 false，避免"开着代理但 URL 被清空"

    返回 None 表示校验通过，返回字符串表示错误信息。
    """
    if key not in ("proxy.enabled", "proxy.api_url"):
        return None

    # 读当前已保存的代理设置（仅用于读取另一个键的当前值）
    current_settings = await service.list_settings()

    if key == "proxy.enabled" and _is_truthy(new_value):
        current_api_url = str(current_settings.get("proxy.api_url") or "").strip()
        if not current_api_url:
            return "开启代理前请先填写代理 API 的 URL"

    if key == "proxy.api_url" and not str(new_value or "").strip():
        if _is_truthy(current_settings.get("proxy.enabled")):
            return "代理已启用，请先关闭代理再清空代理 API 的 URL"

    return None


async def _validate_remote_token_setting(
    key: str,
    new_value: str,
    service: SystemSettingService,
) -> str | None:
    """Token远程接口跨键校验，防止绕过前端保存非法配置。"""
    if key not in TOKEN_REMOTE_SETTING_KEYS:
        return None

    current_settings = await service.list_settings()
    target_mode = str(current_settings.get(TOKEN_API_MODE_SETTING_KEY) or "").strip().lower()
    target_url = str(current_settings.get(TOKEN_REMOTE_URL_SETTING_KEY) or "").strip()
    target_secret_key = str(
        current_settings.get(TOKEN_REMOTE_SECRET_KEY_SETTING_KEY) or ""
    ).strip()

    if key == TOKEN_API_MODE_SETTING_KEY:
        target_mode = str(new_value or "").strip().lower()
    elif key == TOKEN_REMOTE_URL_SETTING_KEY:
        target_url = str(new_value or "").strip()
    elif key == TOKEN_REMOTE_SECRET_KEY_SETTING_KEY:
        target_secret_key = str(new_value or "").strip()

    if target_mode != TOKEN_API_MODE_REMOTE:
        return None

    return validate_remote_token_settings(target_url, target_secret_key)


async def _notify_log_retention_service(
    service_name: str,
    service_url: str,
    retention_days: int,
) -> dict:
    """通过内部 HTTP 接口通知目标服务刷新日志保留天数。"""
    if not service_url:
        return {
            "success": False,
            "message": f"{service_name}服务地址未配置，将由自动同步任务补齐",
        }

    try:
        response = await get_http_client().post(
            f"{service_url.rstrip('/')}/internal/logs/retention",
            json={"retention_days": retention_days},
        )
        success = bool(response.get("success"))
        default_msg = f"{service_name}服务刷新成功" if success else f"{service_name}服务刷新失败"
        return {
            "success": success,
            "message": str(response.get("message") or default_msg),
        }
    except Exception as e:
        logger.error(f"通知{service_name}服务刷新日志保留天数失败: {e}")
        return {
            "success": False,
            "message": f"{service_name}服务刷新失败: {str(e)}，将由自动同步任务补齐",
        }


async def _refresh_log_retention_runtime(retention_days: int) -> dict:
    """刷新当前服务并广播通知其它服务刷新日志保留天数。"""
    settings = get_settings()
    local_updated = update_log_retention(retention_days)

    results = {
        "backend_web": {
            "success": True,
            "message": "backend-web服务已刷新" if local_updated else "backend-web服务无需变更",
        },
        "websocket": await _notify_log_retention_service(
            "WebSocket", settings.websocket_service_url, retention_days,
        ),
        "scheduler": await _notify_log_retention_service(
            "Scheduler", settings.scheduler_service_url, retention_days,
        ),
        "promotion_backend": {
            "success": True,
            "message": "返佣服务将通过自动同步任务应用最新日志保留天数",
        },
    }
    return results


@router.get("/public")
async def get_public_settings(
    service: SystemSettingService = Depends(deps.get_system_setting_service),
) -> dict[str, str]:
    """获取公开的系统设置（无需登录）"""
    all_settings = await service.list_settings()
    # 只返回公开的配置项
    public_keys = {
        "registration_enabled",
        "show_default_login_info",
        "login_captcha_enabled",
        "email_captcha_enabled",
        "login.system_name",
        "login.system_title",
        "login.system_description",
        "auth.footer_ad_html",
        "theme.effect",
        "theme.color_preset",
        "theme.font_family",
        "navigation.hidden_menu_keys",
        "runtime.is_exe_mode",
    }
    all_settings["runtime.is_exe_mode"] = "true" if is_frozen() else "false"
    return {k: v for k, v in all_settings.items() if k in public_keys}


@router.get("")
async def get_system_settings(
    current_user: User = Depends(deps.get_current_active_user),
    service: SystemSettingService = Depends(deps.get_system_setting_service),
) -> dict[str, str]:
    settings = await service.list_settings()
    settings["runtime.is_exe_mode"] = "true" if is_frozen() else "false"
    if current_user.role == UserRole.ADMIN:
        if _is_cloud_admin_runtime():
            return {key: value for key, value in settings.items() if key not in CLOUD_ADMIN_EXECUTION_SETTING_KEYS}
        return settings
    if _is_local_client_runtime():
        allowed_keys = NON_ADMIN_ALLOWED_KEYS | CLOUD_ADMIN_EXECUTION_SETTING_KEYS
        return {key: value for key, value in settings.items() if key in allowed_keys}
    return {key: value for key, value in settings.items() if key in NON_ADMIN_ALLOWED_KEYS}


@router.put("/{key}", response_model=ApiResponse)
async def update_system_setting(
    key: str,
    payload: SystemSettingUpdate,
    current_user: User = Depends(deps.get_current_local_execution_user),
    service: SystemSettingService = Depends(deps.get_system_setting_service),
) -> ApiResponse:
    if _is_cloud_admin_runtime() and key in CLOUD_ADMIN_EXECUTION_SETTING_KEYS:
        return ApiResponse(success=False, message="云端Admin不配置桌面端执行策略")

    # 写入白名单必须与读取白名单一致（读取见 _filter_settings_for_user，用的是
    # NON_ADMIN_ALLOWED_KEYS | CLOUD_ADMIN_EXECUTION_SETTING_KEYS）。
    # 此前这里只认 CLOUD_ADMIN_EXECUTION_SETTING_KEYS，导致前端能读到免责声明、
    # 登录品牌、菜单隐藏等键却存不进去（保存报「桌面端用户只能配置本地执行策略」），
    # 「隐藏菜单设置」因此永远不生效——底部菜单反复出现就是这个原因。
    if (
        current_user.role != UserRole.ADMIN
        and key not in NON_ADMIN_ALLOWED_KEYS
        and key not in CLOUD_ADMIN_EXECUTION_SETTING_KEYS
    ):
        return ApiResponse(success=False, message="桌面端用户只能配置本地执行策略")

    if key in SENSITIVE_KEYS:
        return ApiResponse(success=False, message="该设置需要使用专用接口修改")

    setting_value = payload.value
    if key == PASSWORD_LOGIN_MODE_KEY:
        setting_value = str(payload.value or "").strip().lower()
        if setting_value == "auto":
            setting_value = "browser"
        if setting_value not in PASSWORD_LOGIN_MODES:
            return ApiResponse(
                success=False,
                message="账号密码登录方式无效，请选择协议登录或浏览器登录",
            )
        if _is_local_client_runtime():
            setting_value = "protocol"
    if key == CAPTCHA_SLIDER_MODE_KEY:
        setting_value = str(payload.value or "").strip().lower()
        if setting_value not in CAPTCHA_SLIDER_MODES:
            return ApiResponse(
                success=False,
                message="滑块滑动方式无效，请选择浏览器自动滑动或真实鼠标滑动",
            )
    if key == TOKEN_API_MODE_SETTING_KEY:
        setting_value = str(payload.value or "").strip().lower()
        if setting_value not in TOKEN_API_MODES:
            return ApiResponse(
                success=False,
                message="Token获取方式无效，请选择网页接口或远程接口",
            )
    normalized_ai_value, ai_error = _validate_ai_stage5_setting(key, setting_value)
    if ai_error:
        return ApiResponse(success=False, message=ai_error)
    if normalized_ai_value is not None:
        setting_value = normalized_ai_value
    normalized_version_value, version_error = _validate_version_setting(key, setting_value)
    if version_error:
        return ApiResponse(success=False, message=version_error)
    if normalized_version_value is not None:
        setting_value = normalized_version_value
    normalized_payment_value, payment_error = _validate_payment_setting(key, setting_value)
    if payment_error:
        return ApiResponse(success=False, message=payment_error)
    if normalized_payment_value is not None:
        setting_value = normalized_payment_value
    normalized_withdraw_value, withdraw_error = _validate_withdraw_setting(key, setting_value)
    if withdraw_error:
        return ApiResponse(success=False, message=withdraw_error)
    if normalized_withdraw_value is not None:
        setting_value = normalized_withdraw_value
    normalized_card_value, card_error = _validate_activation_card_setting(key, setting_value)
    if card_error:
        return ApiResponse(success=False, message=card_error)
    if normalized_card_value is not None:
        setting_value = normalized_card_value

    retention_days: int | None = None
    if key == LOG_RETENTION_KEY:
        retention_days, error_message = _parse_log_retention_days(setting_value)
        if error_message:
            return ApiResponse(success=False, message=error_message)

    # 代理设置跨键校验（开启代理必须已配置 URL；代理启用中不允许清空 URL）
    proxy_error = await _validate_proxy_setting(key, setting_value, service)
    if proxy_error:
        return ApiResponse(success=False, message=proxy_error)

    remote_token_error = await _validate_remote_token_setting(key, setting_value, service)
    if remote_token_error:
        return ApiResponse(success=False, message=remote_token_error)

    await service.set_setting(key, setting_value, payload.description)

    if retention_days is None:
        return ApiResponse(success=True, message="系统设置已更新")

    refresh_results = await _refresh_log_retention_runtime(retention_days)
    failed_services = [
        service_name
        for service_name, result in refresh_results.items()
        if not bool(result.get("success"))
    ]
    if failed_services:
        return ApiResponse(
            success=True,
            message="系统设置已更新，日志保留天数已生效，部分服务将由自动同步任务补齐",
            data={
                "retention_days": retention_days,
                "refresh_results": refresh_results,
                "pending_sync_services": failed_services,
            },
        )

    return ApiResponse(
        success=True,
        message="系统设置已更新，日志保留天数已实时生效",
        data={
            "retention_days": retention_days,
            "refresh_results": refresh_results,
            "pending_sync_services": [],
        },
    )


@router.post("/test-email", response_model=ApiResponse)
async def test_email_send(
    email: str,
    current_user: User = Depends(deps.get_current_admin_user),
) -> ApiResponse:
    """发送测试邮件"""
    from app.services.email_service import send_test_email
    
    success, message = await send_test_email(email)
    return ApiResponse(success=success, message=message)


@router.post("/test-token-remote", response_model=ApiResponse)
async def test_token_remote_interface(
    payload: RemoteTokenTestRequest,
    current_user: User = Depends(deps.get_current_local_execution_user),
) -> ApiResponse:
    """测试远程 Token 接口连通性与返回格式。"""
    if _is_cloud_admin_runtime():
        return ApiResponse(success=False, message="云端Admin不配置桌面端Token获取策略")
    if current_user.role != UserRole.ADMIN and not _is_local_client_runtime():
        return ApiResponse(success=False, message="桌面端用户只能配置本地执行策略")

    error_message = validate_remote_token_settings(
        payload.remote_url,
        payload.remote_secret_key,
    )
    if error_message:
        return ApiResponse(success=False, message=error_message)

    try:
        result = await request_remote_xianyu_token(
            payload.remote_url,
            payload.remote_secret_key,
            timeout_seconds=30,
        )
    except Exception as exc:
        logger.error(f"测试远程Token接口异常: {type(exc).__name__}: {exc}")
        await record_remote_token_risk_log(
            account_identifier="系统设置远程接口测试",
            success=False,
            message=f"{type(exc).__name__}: {exc}",
            owner_id=current_user.id,
            call_user=current_user.username,
            event_description="系统设置测试远程Token接口",
        )
        return ApiResponse(
            success=False,
            message=f"远程接口测试失败：{type(exc).__name__}: {exc}",
        )

    # 连通性测试传空 Cookie，远程接口仅抱怨 Cookie 长度时说明地址与秘钥已通过校验，视为测试通过
    connectivity_only = not result.success and is_remote_token_empty_cookies_message(result.message)
    connectivity_passed = result.success or connectivity_only

    # 风控日志按「是否真的取到 Token」记录，避免出现「获取Token成功；说明：参数cookies长度不足」这类矛盾文案；
    # 仅连通性通过的场景在事件描述中说明原因
    await record_remote_token_risk_log(
        account_identifier="系统设置远程接口测试",
        success=result.success,
        message=result.message,
        api_mode=result.api_mode,
        status_code=result.status_code,
        duration_seconds=result.duration_seconds,
        owner_id=current_user.id,
        call_user=current_user.username,
        event_description=(
            "系统设置测试远程Token接口：地址与秘钥校验通过，因测试只传空Cookie未取Token"
            if connectivity_only
            else "系统设置测试远程Token接口"
        ),
    )

    if not connectivity_passed:
        return ApiResponse(
            success=False,
            message=f"远程接口返回：{result.message or '未返回错误说明'}",
        )

    if connectivity_only:
        return ApiResponse(
            success=True,
            message="远程接口连通性测试成功，请点击保存",
            data={
                "token": "",
                "device_id": "",
                "api_mode": result.api_mode,
            },
        )

    return ApiResponse(
        success=True,
        message="远程接口测试成功",
        data={
            "token": result.token,
            "device_id": result.device_id,
            "api_mode": result.api_mode,
        },
    )
