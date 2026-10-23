"""
系统设置服务

功能：
1. 系统设置CRUD操作
2. 敏感设置过滤
3. 键值对存储和查询
4. XSS防护
"""
from __future__ import annotations

import os
from typing import Dict

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from common.models.system_setting import SystemSetting
from common.services.remote_token_api import (
    TOKEN_REMOTE_SECRET_KEY_SETTING_KEY,
    TOKEN_REMOTE_URL_SETTING_KEY,
)
from common.services.token_api_mode import (
    TOKEN_API_MODE_SETTING_KEY,
    normalize_token_api_mode,
)
from common.utils.text_utils import escape_xss

SENSITIVE_KEYS = {"admin_password_hash"}

DEFAULT_DISCLAIMER_CONTENT = (
    "数据存储说明\n"
    "1. 本系统在运行过程中，为保障服务正常运行，会存储用户账号密码、登录 Cookie、商品信息、卡券信息等业务数据。\n"
    "2. 上述数据仅用于系统功能运行、自动化处理和业务管理，不作为其他用途。\n"
    "3. 请您自行确认服务器环境、账号权限和数据保管措施的安全性。\n\n"
    "用户须知\n"
    "1. 用户应确保使用本系统的行为符合相关平台规则和法律法规。\n"
    "2. 因用户自身违规操作、账号共享、密码泄露、服务器安全问题导致的损失，由用户自行承担。\n"
    "3. 建议用户定期备份重要数据，因系统故障、第三方平台变更、不可抗力等导致的异常或损失，本系统不承担责任。\n"
    "4. 本系统依赖第三方平台接口和网络环境，无法保证服务始终连续、稳定、无中断。\n\n"
    "隐私与风险提示\n"
    "1. 请勿在未充分评估风险的情况下接入生产环境或敏感账号。\n"
    "2. 使用本系统即表示您已充分理解并接受相关风险，并愿意自行承担相应责任。"
)

DEFAULT_LOGIN_SYSTEM_TITLE = "高效专业的\n闲鱼自动化管理平台"
DEFAULT_LOGIN_SYSTEM_DESCRIPTION = "自动回复、智能客服、订单管理、数据分析，一站式解决闲鱼运营难题"
DEFAULT_AUTH_FOOTER_AD_HTML = "© 2026 懒人铺货"
LEGACY_SYSTEM_SETTING_VALUE_UPDATES: tuple[tuple[str, str, str], ...] = (
    ("login.system_name", "闲鱼管理系统", "懒人铺货"),
    ("login.system_name", "闲鱼懒人铺货", "懒人铺货"),
    ("auth.footer_ad_html", "© 2026 划算云服务器 ·<a href=\"http://www.hsykj.com\" target=\"_BLANK\">www.hsykj.com</a>", "© 2026 懒人铺货"),
    ("auth.footer_ad_html", "© 2026 闲鱼懒人铺货", "© 2026 懒人铺货"),
)

DEFAULT_SYSTEM_SETTINGS: dict[str, tuple[str, str | None]] = {
    "disclaimer.title": ("免责声明", "系统免责声明标题"),
    "disclaimer.content": (DEFAULT_DISCLAIMER_CONTENT, "系统免责声明正文"),
    "disclaimer.checkbox_text": ("我已阅读并同意以上免责声明", "免责声明勾选提示文案"),
    "disclaimer.agree_button_text": ("同意并继续", "免责声明同意按钮文案"),
    "disclaimer.disagree_button_text": ("不同意", "免责声明不同意按钮文案"),
    "login.system_name": ("懒人铺货", "登录页系统名称"),
    "login.system_title": (DEFAULT_LOGIN_SYSTEM_TITLE, "登录页系统标题"),
    "login.system_description": (DEFAULT_LOGIN_SYSTEM_DESCRIPTION, "登录页系统描述"),
    "auth.footer_ad_html": (DEFAULT_AUTH_FOOTER_AD_HTML, "登录页和注册页底部广告 HTML"),
    "registration_enabled": ("true", "是否允许用户注册"),
    "login_captcha_enabled": ("true", "登录账号密码时是否需要滑动验证码"),
    "email_captcha_enabled": ("true", "发送邮箱验证码前是否需要图形验证码"),
    "theme.effect": ("solid", "系统主题效果（solid-纯色，gradient-炫彩）"),
    "theme.color_preset": ("ocean", "系统主题颜色预设"),
    "theme.font_family": ("system", "系统主题字体预设"),
    "log.retention_days": ("7", "日志保留天数（所有模块生效，修改后实时刷新各服务日志策略）"),
    "account.face_verify_timeout_disable": ("true", "人脸验证超时是否自动禁用账号"),
    # 代理设置：用于配置网络请求的代理 API URL 和启用开关
    # api_url 默认空字符串表示未配置；enabled 默认 false 表示不启用
    "proxy.api_url": ("", "代理 API 的 URL（可能较长，用于配置外部代理服务）"),
    "proxy.enabled": ("false", "是否启用代理（true/false）"),
    # 用户到期/续期设置
    # renew_month_price：续期一个月的价格（元），空表示未配置（续期功能不可用）
    # register_default_days：注册用户默认有效天数，空表示注册不设置到期日（永不过期）
    "user.renew_month_price": ("", "用户续期一个月的价格（元），空=未配置"),
    "user.register_default_days": ("", "注册用户默认有效天数（空=不设置到期日）"),
    "activation_card.self_purchase_enabled": ("false", "是否开启客户端自助购买卡密"),
    "activation_card.price.hour": ("0", "小时卡购买价格（元）"),
    "activation_card.price.day": ("0", "天卡购买价格（元）"),
    "activation_card.price.week": ("0", "周卡购买价格（元）"),
    "activation_card.price.month": ("0", "月卡购买价格（元）"),
    "activation_card.price.quarter": ("0", "季卡购买价格（元）"),
    "activation_card.price.year": ("0", "年卡购买价格（元）"),
    "activation_card.days.day": ("1", "天卡开通天数"),
    "activation_card.days.week": ("7", "周卡开通天数"),
    "activation_card.days.month": ("30", "月卡开通天数"),
    "activation_card.days.quarter": ("90", "季卡开通天数"),
    "activation_card.days.year": ("365", "年卡开通天数"),
    # real_mouse 过滑块本地/远程排队权重（默认 1:1，多来源同时排队时按比例放行）
    "captcha.real_mouse_weight_local": ("1", "real_mouse过滑块本地排队权重"),
    "captcha.real_mouse_weight_remote": ("1", "real_mouse过滑块远程排队权重"),
    "captcha.block_remote_calls": ("true", "是否禁止外部远程调用backend-web过滑块接口"),
    "captcha.local_slider_disabled": (
        "false",
        "本机是否停止处理滑块；缓存缺失时仍请求Token接口",
    ),
    "captcha.remote_processing_max": ("20", "远程调用允许的最大处理中滑块日志数，0=不限制"),
    "captcha.remote_cooldown_seconds": ("600", "远程调用达到处理中上限后的冷却秒数，0=不冷却"),
    "captcha.remote_cooldown_until": ("0", "远程过滑块调用冷却截止时间戳"),
    "captcha.slider_mode": ("browser", "滑块滑动方式：browser/real_mouse"),
    # 账号密码登录模式：protocol-协议登录 / browser-浏览器登录
    "password_login.mode": ("browser", "账号密码登录模式：protocol/browser"),
    # Token获取方式：web-网页接口 / remote-远程接口
    "token.api_mode": ("web", "Token获取方式：web-网页接口/remote-远程接口"),
    "token.remote_url": ("", "Token远程接口URL"),
    "token.remote_secret_key": ("", "Token远程接口秘钥"),
    # 阶段5：AI生成计费与主备切换规则，继续复用系统设置表。
    "ai.timeout_seconds": ("60", "AI生成请求超时时间（秒）"),
    "ai.failover_enabled": ("true", "AI主通道失败后是否启用备用通道"),
    "ai.price.content": ("0", "AI标题/文案生成单价（元/次）"),
    "ai.price.image": ("0", "AI图片生成单价（元/次）"),
    "ai.text.provider_type": ("openai_compatible", "AI文案主通道类型"),
    "ai.text.base_url": ("", "AI文案主通道Base URL"),
    "ai.text.model_name": ("qwen-plus", "AI文案主通道模型"),
    "ai.text.api_key": ("", "AI文案主通道API Key"),
    "ai.text.reasoning_effort": ("", "AI文案主通道推理等级"),
    "ai.text.fallback.provider_type": ("openai_compatible", "AI文案备用通道类型"),
    "ai.text.fallback.base_url": ("", "AI文案备用通道Base URL"),
    "ai.text.fallback.model_name": ("qwen-plus", "AI文案备用通道模型"),
    "ai.text.fallback.api_key": ("", "AI文案备用通道API Key"),
    "ai.text.fallback.reasoning_effort": ("", "AI文案备用通道推理等级"),
    "ai.image.provider_type": ("openai_compatible", "AI图片主通道类型"),
    "ai.image.base_url": ("", "AI图片主通道Base URL"),
    "ai.image.model_name": ("gpt-image-1", "AI图片主通道模型"),
    "ai.image.api_key": ("", "AI图片主通道API Key"),
    "ai.image.fallback.provider_type": ("openai_compatible", "AI图片备用通道类型"),
    "ai.image.fallback.base_url": ("", "AI图片备用通道Base URL"),
    "ai.image.fallback.model_name": ("gpt-image-1", "AI图片备用通道模型"),
    "ai.image.fallback.api_key": ("", "AI图片备用通道API Key"),
    # 阶段8：Admin 托管客户端版本提示，仍使用全局系统设置表。
    "software.version.latest": ("", "客户端最新版本号（空=沿用远程 version.json 检查）"),
    "software.version.description": ("", "客户端版本更新说明"),
    "software.version.filename": ("", "客户端更新包文件名"),
    "software.version.download_url": ("", "客户端更新包下载地址（生产环境必须 HTTPS）"),
    "software.version.force_update": ("false", "是否强制更新（true/false）"),
    # 支付配置：默认保留现有支付宝当面付行为，后续 provider 接入基于这些键路由。
    "payment.default_method": ("alipay", "默认收款方式：alipay/wxpay/stripe/airwallex"),
    "payment.alipay_source": ("official_alipay", "支付宝来源：official_alipay/easypay_alipay"),
    "payment.wxpay_source": ("official_wxpay", "微信来源：official_wxpay/easypay_wxpay"),
    "payment.order_timeout_minutes": ("30", "支付订单超时时间（分钟）"),
    "easypay.pid": ("", "易支付 PID"),
    "easypay.pkey": ("", "易支付 PKey"),
    "easypay.api_base": ("", "易支付 API 地址"),
    "easypay.cid_alipay": ("", "易支付支付宝通道ID"),
    "easypay.cid_wxpay": ("", "易支付微信通道ID"),
    "easypay.payment_mode": ("qrcode", "易支付模式：qrcode/popup"),
    "easypay.notify_url": ("", "易支付异步通知地址"),
    "easypay.return_url": ("", "易支付同步返回地址"),
    "wxpay.app_id": ("", "微信支付 AppID"),
    "wxpay.mch_id": ("", "微信支付商户号"),
    "wxpay.private_key": ("", "微信支付商户私钥"),
    "wxpay.api_v3_key": ("", "微信支付 APIv3 Key"),
    "wxpay.cert_serial": ("", "微信支付商户证书序列号"),
    "wxpay.public_key": ("", "微信支付平台公钥"),
    "wxpay.public_key_id": ("", "微信支付平台公钥ID"),
    "wxpay.notify_url": ("", "微信支付异步通知地址"),
    "stripe.secret_key": ("", "Stripe Secret Key"),
    "stripe.publishable_key": ("", "Stripe Publishable Key"),
    "stripe.webhook_secret": ("", "Stripe Webhook Secret"),
    "stripe.currency": ("CNY", "Stripe 支付币种"),
    "stripe.payment_methods": ("card,link,alipay,wechat_pay", "Stripe 支付类型，逗号分隔"),
    "airwallex.client_id": ("", "Airwallex Client ID"),
    "airwallex.api_key": ("", "Airwallex API Key"),
    "airwallex.webhook_secret": ("", "Airwallex Webhook Secret"),
    "airwallex.api_base": ("https://api.airwallex.com/api/v1", "Airwallex API Base"),
    "airwallex.country_code": ("CN", "Airwallex 收银台国家/地区代码"),
    "airwallex.currency": ("CNY", "Airwallex 支付币种"),
    "airwallex.account_id": ("", "Airwallex Account ID"),
}

LOCAL_CLIENT_BROWSER_SETTING_OVERRIDES: dict[str, str] = {
    "captcha.slider_mode": "browser",
    "password_login.mode": "browser",
}

# 不需要XSS转义的键（布尔值、数字等）
NO_ESCAPE_KEYS = {
    "registration_enabled",
    "show_default_login_info", 
    "login_captcha_enabled",
    "email_captcha_enabled",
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
    "smtp_port",
    "smtp_use_tls",
    "smtp_use_ssl",
    "distribution.fee_type",
    "distribution.fee_rate",
    "alipay.app_id",
    "alipay.private_key",
    "alipay.alipay_public_key",
    "alipay.gateway_url",
    "alipay.notify_url",
    "ad_price.carousel",
    "ad_price.text",
    "withdraw.notify_email",
    "withdraw.min_amount",
    "log.retention_days",
    "account.face_verify_timeout_disable",
    # 用户到期/续期设置：均为数字字符串，无需 XSS 转义
    "user.renew_month_price",
    "user.register_default_days",
    "activation_card.self_purchase_enabled",
    "activation_card.price.hour",
    "activation_card.price.day",
    "activation_card.price.week",
    "activation_card.price.month",
    "activation_card.price.quarter",
    "activation_card.price.year",
    "activation_card.days.day",
    "activation_card.days.week",
    "activation_card.days.month",
    "activation_card.days.quarter",
    "activation_card.days.year",
    # 代理设置：URL 含 :、/、?、&、= 等字符不能被 XSS 转义；布尔字符串"true"/"false"也无需转义
    "proxy.api_url",
    "proxy.enabled",
    # 远程过滑块配置：URL 含 :// 等字符、秘钥为随机串，均不能被 XSS 转义
    "captcha.remote_service_url",
    "captcha.remote_secret_key",
    # 是否传递账号Cookie：布尔字符串"true"/"false"，无需转义
    "captcha.remote_pass_cookies",
    "captcha.block_remote_calls",
    "captcha.local_slider_disabled",
    "captcha.remote_processing_max",
    "captcha.remote_cooldown_seconds",
    "captcha.remote_cooldown_until",
    "captcha.slider_mode",
    # real_mouse 排队权重：数字字符串，无需 XSS 转义
    "captcha.real_mouse_weight_local",
    "captcha.real_mouse_weight_remote",
    # 账号密码登录模式：枚举字符串，无需转义
    "password_login.mode",
    # Token获取方式：枚举字符串，无需转义
    "token.api_mode",
    # Token远程接口配置：URL 和秘钥不能被 XSS 转义
    TOKEN_REMOTE_URL_SETTING_KEY,
    TOKEN_REMOTE_SECRET_KEY_SETTING_KEY,
    # AI生成计费与主备切换规则：数字/布尔字符串无需转义
    "ai.timeout_seconds",
    "ai.failover_enabled",
    "ai.price.content",
    "ai.price.image",
    "ai.text.provider_type",
    "ai.text.base_url",
    "ai.text.model_name",
    "ai.text.api_key",
    "ai.text.reasoning_effort",
    "ai.text.fallback.provider_type",
    "ai.text.fallback.base_url",
    "ai.text.fallback.model_name",
    "ai.text.fallback.api_key",
    "ai.text.fallback.reasoning_effort",
    "ai.image.provider_type",
    "ai.image.base_url",
    "ai.image.model_name",
    "ai.image.api_key",
    "ai.image.fallback.provider_type",
    "ai.image.fallback.base_url",
    "ai.image.fallback.model_name",
    "ai.image.fallback.api_key",
    # 阶段8：版本提示设置保留原始版本号、文件名和URL字符。
    "software.version.latest",
    "software.version.description",
    "software.version.filename",
    "software.version.download_url",
    "software.version.force_update",
    "payment.default_method",
    "payment.alipay_source",
    "payment.wxpay_source",
    "payment.order_timeout_minutes",
    "easypay.pid",
    "easypay.pkey",
    "easypay.api_base",
    "easypay.cid_alipay",
    "easypay.cid_wxpay",
    "easypay.payment_mode",
    "easypay.notify_url",
    "easypay.return_url",
    "wxpay.app_id",
    "wxpay.mch_id",
    "wxpay.private_key",
    "wxpay.api_v3_key",
    "wxpay.cert_serial",
    "wxpay.public_key",
    "wxpay.public_key_id",
    "wxpay.notify_url",
    "stripe.secret_key",
    "stripe.publishable_key",
    "stripe.webhook_secret",
    "stripe.currency",
    "airwallex.client_id",
    "airwallex.api_key",
    "airwallex.webhook_secret",
    "airwallex.api_base",
    "airwallex.country_code",
    "airwallex.currency",
    "airwallex.account_id",
}


class SystemSettingService:
    """Provides CRUD helpers for global system settings."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def ensure_default_settings(self) -> None:
        existing_stmt = select(SystemSetting.key, SystemSetting.value).where(SystemSetting.key.in_(tuple(DEFAULT_SYSTEM_SETTINGS.keys())))
        existing_result = await self.session.execute(existing_stmt)
        existing_rows = existing_result.all()
        existing_keys = {row[0] for row in existing_rows}
        existing_values = {row[0]: row[1] for row in existing_rows}

        missing_records = [
            SystemSetting(key=key, value=value, description=description)
            for key, (value, description) in DEFAULT_SYSTEM_SETTINGS.items()
            if key not in existing_keys
        ]

        legacy_updates = [
            (key, legacy_value, new_value)
            for key, legacy_value, new_value in LEGACY_SYSTEM_SETTING_VALUE_UPDATES
            if existing_values.get(key) == legacy_value
        ]

        if missing_records:
            self.session.add_all(missing_records)

        for key, legacy_value, new_value in legacy_updates:
            await self.session.execute(
                update(SystemSetting)
                .where(SystemSetting.key == key, SystemSetting.value == legacy_value)
                .values(value=new_value)
            )

        if missing_records or legacy_updates:
            await self.session.commit()

    async def list_settings(self, include_sensitive: bool = False) -> Dict[str, str]:
        await self.ensure_default_settings()
        stmt = select(SystemSetting)
        result = await self.session.execute(stmt)
        settings: Dict[str, str] = {}
        for entry in result.scalars().all():
            if not include_sensitive and entry.key in SENSITIVE_KEYS:
                continue
            settings[entry.key] = entry.value
        password_login_mode = str(settings.get("password_login.mode") or "").strip().lower()
        settings["password_login.mode"] = (
            password_login_mode
            if password_login_mode in {"protocol", "browser"}
            else "browser"
        )
        slider_mode = str(settings.get("captcha.slider_mode") or "").strip().lower()
        settings["captcha.slider_mode"] = (
            slider_mode if slider_mode in {"browser", "real_mouse"} else "browser"
        )
        if _is_local_client_runtime():
            settings.update(LOCAL_CLIENT_BROWSER_SETTING_OVERRIDES)
        # Token获取方式：非法值统一回落到默认的网页接口
        settings[TOKEN_API_MODE_SETTING_KEY] = normalize_token_api_mode(
            settings.get(TOKEN_API_MODE_SETTING_KEY)
        )
        return settings

    async def set_setting(self, key: str, value: str, description: str | None = None) -> None:
        stmt = select(SystemSetting).where(SystemSetting.key == key)
        result = await self.session.execute(stmt)
        record = result.scalars().first()

        # 对非特殊键的值进行XSS转义
        safe_value = value if key in NO_ESCAPE_KEYS else escape_xss(value)
        safe_description = escape_xss(description) if description else None

        if record:
            record.value = safe_value
            if description is not None:
                record.description = safe_description
        else:
            record = SystemSetting(key=key, value=safe_value, description=safe_description)

        self.session.add(record)
        await self.session.commit()

    async def set_settings(self, settings: Dict[str, tuple[str, str | None]]) -> None:
        """在同一事务中批量保存系统设置。

        Args:
            settings: ``{设置键: (设置值, 设置说明)}`` 映射。

        Returns:
            无返回值；全部设置成功后统一提交。
        """
        if not settings:
            return

        stmt = select(SystemSetting).where(SystemSetting.key.in_(tuple(settings.keys())))
        result = await self.session.execute(stmt)
        records = {record.key: record for record in result.scalars().all()}

        for key, (value, description) in settings.items():
            safe_value = value if key in NO_ESCAPE_KEYS else escape_xss(value)
            safe_description = escape_xss(description) if description else None
            record = records.get(key)
            if record:
                record.value = safe_value
                if description is not None:
                    record.description = safe_description
            else:
                record = SystemSetting(
                    key=key,
                    value=safe_value,
                    description=safe_description,
                )
            self.session.add(record)

        await self.session.commit()


def _is_local_client_runtime() -> bool:
    return os.environ.get("LOCAL_CLIENT_MODE", "").strip().lower() == "true"
