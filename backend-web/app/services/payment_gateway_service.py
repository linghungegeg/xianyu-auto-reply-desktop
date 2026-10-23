"""
支付网关适配层

把系统设置里的支付配置统一映射成订单创建、状态查询、异步通知验签。
当前客户端仍以二维码为主，因此所有 provider 都尽量返回可展示的二维码/URL/凭证，
后续前端再按 provider 类型做专门渲染。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import random
import re
import string
import time
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, Optional
from urllib.parse import urlencode, urlparse

import requests
from Crypto.Cipher import AES
from Crypto.Hash import SHA256
from Crypto.PublicKey import RSA
from Crypto.Signature import pkcs1_15
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.alipay_service import AlipayService
from common.models.system_setting import SystemSetting
from common.utils.time_utils import get_beijing_now_naive

logger = logging.getLogger(__name__)

PAYMENT_METHOD_ALIPAY = "alipay"
PAYMENT_METHOD_WXPAY = "wxpay"
PAYMENT_METHOD_STRIPE = "stripe"
PAYMENT_METHOD_AIRWALLEX = "airwallex"

PAYMENT_ALIPAY_OFFICIAL = "official_alipay"
PAYMENT_ALIPAY_EASYPAY = "easypay_alipay"
PAYMENT_WXPAY_OFFICIAL = "official_wxpay"
PAYMENT_WXPAY_EASYPAY = "easypay_wxpay"

EASYPAY_SUCCESS_CODE = 1
EASYPAY_SUCCESS_STATUS = 1
WXPAY_SUCCESS = "SUCCESS"
STRIPE_EVENT_SUCCESS = "payment_intent.succeeded"
STRIPE_EVENT_FAILED = "payment_intent.payment_failed"
AIRWALLEX_EVENT_SUCCESS = "payment_intent.succeeded"
AIRWALLEX_EVENT_CANCELLED = "payment_intent.cancelled"
WXPAY_NOTIFY_EVENT = "TRANSACTION.SUCCESS"
WXPAY_API_BASE = "https://api.mch.weixin.qq.com"
STRIPE_API_BASE = "https://api.stripe.com/v1"
MAX_RESPONSE_SIZE = 1 << 20


@dataclass
class PaymentGatewayResult:
    success: bool
    message: str | None = None
    payment_method: str | None = None
    provider_source: str | None = None
    order_no: str | None = None
    trade_no: str | None = None
    amount: str | None = None
    qr_code: str | None = None
    pay_url: str | None = None
    client_secret: str | None = None
    intent_id: str | None = None
    publishable_key: str | None = None
    currency: str | None = None
    country_code: str | None = None
    payment_env: str | None = None
    result_type: str | None = None
    metadata: dict[str, str] | None = None


class PaymentGatewayService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def load_settings(self) -> dict[str, str]:
        keys = [
            "payment.default_method",
            "payment.alipay_source",
            "payment.wxpay_source",
            "alipay.app_id",
            "alipay.private_key",
            "alipay.alipay_public_key",
            "alipay.gateway_url",
            "alipay.notify_url",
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
            "stripe.payment_methods",
            "airwallex.client_id",
            "airwallex.api_key",
            "airwallex.webhook_secret",
            "airwallex.api_base",
            "airwallex.country_code",
            "airwallex.currency",
            "airwallex.account_id",
        ]
        stmt = select(SystemSetting).where(SystemSetting.key.in_(keys))
        result = await self.session.execute(stmt)
        return {row.key: row.value for row in result.scalars().all()}

    async def create_payment(
        self,
        order_no: str,
        amount: str,
        subject: str,
        body: str = "",
        payment_method: str | None = None,
        client_ip: str = "",
        is_mobile: bool = False,
        notify_url: str = "",
        return_url: str = "",
    ) -> PaymentGatewayResult:
        settings = await self.load_settings()
        method = self._normalize_method(payment_method or settings.get("payment.default_method") or PAYMENT_METHOD_ALIPAY)
        if method == PAYMENT_METHOD_ALIPAY:
            source = self._normalize_alipay_source(settings.get("payment.alipay_source"))
            if source == PAYMENT_ALIPAY_EASYPAY:
                return self._create_easypay_payment(
                    settings=settings,
                    order_no=order_no,
                    amount=amount,
                    subject=subject,
                    body=body,
                    payment_type=PAYMENT_METHOD_ALIPAY,
                    client_ip=client_ip,
                    is_mobile=is_mobile,
                    notify_url=notify_url,
                    return_url=return_url,
                )
            return self._create_alipay_payment(settings, order_no, amount, subject, body, notify_url)

        if method == PAYMENT_METHOD_WXPAY:
            source = self._normalize_wxpay_source(settings.get("payment.wxpay_source"))
            if source == PAYMENT_WXPAY_EASYPAY:
                return self._create_easypay_payment(
                    settings=settings,
                    order_no=order_no,
                    amount=amount,
                    subject=subject,
                    body=body,
                    payment_type=PAYMENT_METHOD_WXPAY,
                    client_ip=client_ip,
                    is_mobile=is_mobile,
                    notify_url=notify_url,
                    return_url=return_url,
                )
            return self._create_wxpay_payment(settings, order_no, amount, subject, notify_url)

        if method == PAYMENT_METHOD_STRIPE:
            return self._create_stripe_payment(settings, order_no, amount, subject)

        if method == PAYMENT_METHOD_AIRWALLEX:
            return self._create_airwallex_payment(settings, order_no, amount, subject, return_url)

        return PaymentGatewayResult(success=False, message=f"不支持的支付方式: {method}")

    async def query_payment_status(
        self,
        order_no: str,
        trade_no: str = "",
        payment_method: str | None = None,
        provider_source: str | None = None,
    ) -> PaymentGatewayResult:
        settings = await self.load_settings()
        methods = self._query_method_priority(payment_method or settings.get("payment.default_method") or PAYMENT_METHOD_ALIPAY)
        for method in methods:
            try:
                result = self._query_payment_by_method(
                    settings, method, order_no, trade_no, provider_source
                )
            except Exception as exc:
                logger.warning(f"查询支付状态失败: method={method}, order_no={order_no}, error={exc}")
                continue
            if result is None:
                continue
            if result.success and result.result_type == "paid":
                return result
            if result.success and result.result_type in {"pending", "failed"}:
                return result
        return PaymentGatewayResult(success=False, message="未找到匹配的支付通道")

    async def verify_notification(
        self,
        raw_body: str,
        headers: dict[str, str],
        provider_hint: str | None = None,
    ) -> PaymentGatewayResult:
        settings = await self.load_settings()
        methods = self._notification_method_priority(provider_hint or "", headers)
        for method in methods:
            try:
                result = self._verify_notification_by_method(settings, method, raw_body, headers)
            except Exception as exc:
                logger.warning(f"支付通知验签失败: method={method}, error={exc}")
                continue
            if result is not None:
                return result
        return PaymentGatewayResult(success=False, message="通知验签失败")

    def _create_alipay_payment(
        self,
        settings: dict[str, str],
        order_no: str,
        amount: str,
        subject: str,
        body: str,
        notify_url: str,
    ) -> PaymentGatewayResult:
        config = {
            "app_id": settings.get("alipay.app_id", ""),
            "private_key": settings.get("alipay.private_key", ""),
            "alipay_public_key": settings.get("alipay.alipay_public_key", ""),
            "gateway_url": settings.get("alipay.gateway_url", "https://openapi.alipay.com/gateway.do"),
            "notify_url": settings.get("alipay.notify_url", ""),
        }
        service = AlipayService(config)
        result = service.create_f2f_pay({
            "out_trade_no": order_no,
            "total_amount": amount,
            "subject": subject,
            "body": body,
            "timeout_express": "30m",
            "notify_url": notify_url or config["notify_url"],
        })
        if not result or not result.get("success"):
            error_msg = (result or {}).get("error", "生成支付二维码失败")
            return PaymentGatewayResult(success=False, message=error_msg, payment_method=PAYMENT_METHOD_ALIPAY)
        return PaymentGatewayResult(
            success=True,
            payment_method=PAYMENT_METHOD_ALIPAY,
            provider_source=PAYMENT_ALIPAY_OFFICIAL,
            order_no=order_no,
            trade_no=order_no,
            amount=amount,
            qr_code=result.get("qr_code"),
            result_type="qrcode",
        )

    def _create_easypay_payment(
        self,
        settings: dict[str, str],
        order_no: str,
        amount: str,
        subject: str,
        body: str,
        payment_type: str,
        client_ip: str,
        is_mobile: bool,
        notify_url: str,
        return_url: str,
    ) -> PaymentGatewayResult:
        pid = settings.get("easypay.pid", "").strip()
        pkey = settings.get("easypay.pkey", "").strip()
        api_base = self._normalize_easypay_api_base(settings.get("easypay.api_base", ""))
        if not pid or not pkey or not api_base:
            return PaymentGatewayResult(success=False, message="易支付配置不完整", payment_method=payment_type)
        mode = (settings.get("easypay.payment_mode") or "qrcode").strip().lower()
        notify_url_value = notify_url or settings.get("easypay.notify_url", "").strip()
        return_url_value = return_url or settings.get("easypay.return_url", "").strip()
        if not notify_url_value or not return_url_value:
            return PaymentGatewayResult(success=False, message="易支付回调地址或跳转地址未配置", payment_method=payment_type)
        upstream_type = payment_type
        if payment_type == PAYMENT_METHOD_ALIPAY:
            upstream_type = "alipay"
        elif payment_type == PAYMENT_METHOD_WXPAY:
            upstream_type = "wxpay"
        params = {
            "pid": pid,
            "type": upstream_type,
            "out_trade_no": order_no,
            "notify_url": notify_url_value,
            "return_url": return_url_value,
            "name": subject,
            "money": amount,
        }
        if body:
            params["body"] = body
        if mode != "popup":
            params["clientip"] = client_ip.strip() or "127.0.0.1"
        cid = self._resolve_easypay_cid(settings, upstream_type)
        if cid:
            params["cid"] = cid
        if is_mobile:
            params["device"] = "mobile"
        params["sign"] = self._easypay_sign(params, pkey)
        params["sign_type"] = "MD5"

        if mode == "popup":
            return PaymentGatewayResult(
                success=True,
                payment_method=payment_type,
                provider_source=PAYMENT_ALIPAY_EASYPAY if payment_type == PAYMENT_METHOD_ALIPAY else PAYMENT_WXPAY_EASYPAY,
                order_no=order_no,
                trade_no=order_no,
                amount=amount,
                pay_url=f"{api_base}/submit.php?{urlencode(params)}",
                qr_code=f"{api_base}/submit.php?{urlencode(params)}",
                result_type="redirect",
            )

        body_bytes, status = self._easypay_post(api_base + "/mapi.php", params)
        if status < 200 or status >= 300:
            return PaymentGatewayResult(success=False, message=f"易支付创建失败 HTTP {status}: {self._summarize(body_bytes)}", payment_method=payment_type)
        try:
            data = json.loads(body_bytes.decode("utf-8", errors="ignore"))
        except Exception:
            return PaymentGatewayResult(success=False, message=f"易支付返回非JSON: {self._summarize(body_bytes)}", payment_method=payment_type)
        if int(data.get("code") or 0) != EASYPAY_SUCCESS_CODE:
            return PaymentGatewayResult(success=False, message=str(data.get("msg") or "易支付创建失败"), payment_method=payment_type)
        qrcode = str(data.get("qrcode") or data.get("payurl") or data.get("payurl2") or "")
        if is_mobile and str(data.get("payurl2") or "").strip():
            qrcode = str(data.get("payurl2"))
        return PaymentGatewayResult(
            success=True,
            payment_method=payment_type,
            provider_source=PAYMENT_ALIPAY_EASYPAY if payment_type == PAYMENT_METHOD_ALIPAY else PAYMENT_WXPAY_EASYPAY,
            order_no=order_no,
            trade_no=str(data.get("trade_no") or order_no),
            amount=amount,
            qr_code=qrcode,
            pay_url=str(data.get("payurl") or data.get("payurl2") or ""),
            result_type="qrcode",
        )

    def _create_wxpay_payment(
        self,
        settings: dict[str, str],
        order_no: str,
        amount: str,
        subject: str,
        notify_url: str,
    ) -> PaymentGatewayResult:
        required = [
            settings.get("wxpay.app_id", "").strip(),
            settings.get("wxpay.mch_id", "").strip(),
            settings.get("wxpay.private_key", "").strip(),
            settings.get("wxpay.api_v3_key", "").strip(),
            settings.get("wxpay.cert_serial", "").strip(),
            settings.get("wxpay.public_key", "").strip(),
            settings.get("wxpay.public_key_id", "").strip(),
        ]
        if not all(required):
            return PaymentGatewayResult(success=False, message="微信支付配置不完整", payment_method=PAYMENT_METHOD_WXPAY)
        total = self._yuan_to_fen(amount)
        if total is None:
            return PaymentGatewayResult(success=False, message="微信支付金额格式不正确", payment_method=PAYMENT_METHOD_WXPAY)
        payload = {
            "appid": settings.get("wxpay.app_id", "").strip(),
            "mchid": settings.get("wxpay.mch_id", "").strip(),
            "description": subject,
            "out_trade_no": order_no,
            "notify_url": notify_url or settings.get("wxpay.notify_url", "").strip(),
            "amount": {"total": total, "currency": "CNY"},
        }
        if not payload["notify_url"]:
            return PaymentGatewayResult(success=False, message="微信支付通知地址未配置", payment_method=PAYMENT_METHOD_WXPAY)
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        url = WXPAY_API_BASE + "/v3/pay/transactions/native"
        headers = self._wxpay_authorization_headers(
            method="POST",
            url_path="/v3/pay/transactions/native",
            body=body,
            mch_id=settings.get("wxpay.mch_id", "").strip(),
            private_key=settings.get("wxpay.private_key", "").strip(),
            cert_serial=settings.get("wxpay.cert_serial", "").strip(),
        )
        headers["Content-Type"] = "application/json"
        headers["Accept"] = "application/json"
        resp = requests.post(url, data=body.encode("utf-8"), headers=headers, timeout=30)
        if resp.status_code < 200 or resp.status_code >= 300:
            return PaymentGatewayResult(success=False, message=f"微信支付创建失败 HTTP {resp.status_code}: {self._summarize(resp.content)}", payment_method=PAYMENT_METHOD_WXPAY)
        try:
            data = resp.json()
        except Exception:
            return PaymentGatewayResult(success=False, message=f"微信支付返回非JSON: {self._summarize(resp.content)}", payment_method=PAYMENT_METHOD_WXPAY)
        code_url = str(data.get("code_url") or "")
        if not code_url:
            return PaymentGatewayResult(success=False, message="微信支付未返回 code_url", payment_method=PAYMENT_METHOD_WXPAY)
        return PaymentGatewayResult(
            success=True,
            payment_method=PAYMENT_METHOD_WXPAY,
            provider_source=PAYMENT_WXPAY_OFFICIAL,
            order_no=order_no,
            trade_no=order_no,
            amount=amount,
            qr_code=code_url,
            result_type="qrcode",
            metadata={"currency": "CNY"},
        )

    def _create_stripe_payment(
        self,
        settings: dict[str, str],
        order_no: str,
        amount: str,
        subject: str,
    ) -> PaymentGatewayResult:
        secret_key = settings.get("stripe.secret_key", "").strip()
        currency = self._normalize_currency(settings.get("stripe.currency", "CNY"), "CNY")
        if not secret_key:
            return PaymentGatewayResult(success=False, message="Stripe Secret Key 未配置", payment_method=PAYMENT_METHOD_STRIPE)
        amount_minor = self._amount_to_minor_unit(amount, currency)
        if amount_minor is None:
            return PaymentGatewayResult(success=False, message="Stripe 金额格式不正确", payment_method=PAYMENT_METHOD_STRIPE)
        methods = self._normalize_stripe_payment_methods(settings.get("stripe.payment_methods"))
        payload = {
            "amount": amount_minor,
            "currency": currency.lower(),
            "description": subject,
            "metadata[orderId]": order_no,
        }
        payload_pairs = [(key, value) for key, value in payload.items()]
        payload_pairs.extend(("payment_method_types[]", method) for method in methods)
        headers = {"Authorization": f"Bearer {secret_key}"}
        resp = requests.post(STRIPE_API_BASE + "/payment_intents", data=payload_pairs, headers=headers, timeout=30)
        if resp.status_code < 200 or resp.status_code >= 300:
            return PaymentGatewayResult(success=False, message=f"Stripe 创建失败 HTTP {resp.status_code}: {self._summarize(resp.content)}", payment_method=PAYMENT_METHOD_STRIPE)
        data = resp.json()
        client_secret = str(data.get("client_secret") or "")
        intent_id = str(data.get("id") or "")
        if not client_secret or not intent_id:
            return PaymentGatewayResult(success=False, message="Stripe 未返回 client_secret 或 id", payment_method=PAYMENT_METHOD_STRIPE)
        return PaymentGatewayResult(
            success=True,
            payment_method=PAYMENT_METHOD_STRIPE,
            provider_source=PAYMENT_METHOD_STRIPE,
            order_no=order_no,
            trade_no=intent_id,
            amount=amount,
            client_secret=client_secret,
            qr_code=client_secret,
            intent_id=intent_id,
            publishable_key=settings.get("stripe.publishable_key", "").strip(),
            currency=currency,
            result_type="client_secret",
        )

    def _create_airwallex_payment(
        self,
        settings: dict[str, str],
        order_no: str,
        amount: str,
        subject: str,
        return_url: str,
    ) -> PaymentGatewayResult:
        client_id = settings.get("airwallex.client_id", "").strip()
        api_key = settings.get("airwallex.api_key", "").strip()
        webhook_secret = settings.get("airwallex.webhook_secret", "").strip()
        api_base = self._normalize_airwallex_api_base(settings.get("airwallex.api_base", "").strip())
        if not client_id or not api_key or not webhook_secret or not api_base:
            return PaymentGatewayResult(success=False, message="Airwallex 配置不完整", payment_method=PAYMENT_METHOD_AIRWALLEX)
        currency = self._normalize_currency(settings.get("airwallex.currency", "CNY"), "CNY")
        amount_dec = self._decimal_amount(amount)
        if amount_dec is None or amount_dec <= 0:
            return PaymentGatewayResult(success=False, message="Airwallex 金额格式不正确", payment_method=PAYMENT_METHOD_AIRWALLEX)
        token = self._airwallex_access_token(api_base, client_id, api_key, settings.get("airwallex.account_id", "").strip())
        if not token:
            return PaymentGatewayResult(success=False, message="Airwallex 获取令牌失败", payment_method=PAYMENT_METHOD_AIRWALLEX)
        payload = {
            "request_id": self._deterministic_request_id("payment-intent", order_no, amount, currency),
            "amount": str(amount_dec),
            "currency": currency,
            "merchant_order_id": order_no,
            "return_url": return_url or "",
            "metadata": {"order_id": order_no},
        }
        if subject.strip():
            payload["descriptor"] = subject.strip()
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        account_id = settings.get("airwallex.account_id", "").strip()
        if account_id:
            headers["x-on-behalf-of"] = account_id
        resp = requests.post(
            api_base + "/pa/payment_intents/create",
            json=payload,
            headers=headers,
            timeout=30,
        )
        if resp.status_code < 200 or resp.status_code >= 300:
            return PaymentGatewayResult(success=False, message=f"Airwallex 创建失败 HTTP {resp.status_code}: {self._summarize(resp.content)}", payment_method=PAYMENT_METHOD_AIRWALLEX)
        data = resp.json()
        intent_id = str(data.get("id") or "")
        client_secret = str(data.get("client_secret") or "")
        if not intent_id or not client_secret:
            return PaymentGatewayResult(success=False, message="Airwallex 未返回 payment intent", payment_method=PAYMENT_METHOD_AIRWALLEX)
        return PaymentGatewayResult(
            success=True,
            payment_method=PAYMENT_METHOD_AIRWALLEX,
            provider_source=PAYMENT_METHOD_AIRWALLEX,
            order_no=order_no,
            trade_no=intent_id,
            amount=amount,
            client_secret=client_secret,
            qr_code=client_secret,
            intent_id=intent_id,
            currency=currency,
            country_code=(settings.get("airwallex.country_code") or "CN").strip().upper(),
            payment_env="prod" if "api.airwallex.com" in api_base else "demo",
            result_type="client_secret",
            metadata={"currency": currency},
        )

    def _query_payment_by_method(
        self,
        settings: dict[str, str],
        method: str,
        order_no: str,
        trade_no: str,
        provider_source: str | None = None,
    ) -> PaymentGatewayResult | None:
        if method == PAYMENT_METHOD_ALIPAY:
            source = provider_source or self._normalize_alipay_source(settings.get("payment.alipay_source"))
            if source == PAYMENT_ALIPAY_EASYPAY:
                return self._query_easypay_status(settings, order_no, trade_no, PAYMENT_METHOD_ALIPAY)
            return self._query_alipay_status(settings, order_no, trade_no)
        if method == PAYMENT_METHOD_WXPAY:
            source = provider_source or self._normalize_wxpay_source(settings.get("payment.wxpay_source"))
            if source == PAYMENT_WXPAY_EASYPAY:
                return self._query_easypay_status(settings, order_no, trade_no, PAYMENT_METHOD_WXPAY)
            return self._query_wxpay_status(settings, order_no, trade_no)
        if method == PAYMENT_METHOD_STRIPE:
            return self._query_stripe_status(settings, order_no, trade_no)
        if method == PAYMENT_METHOD_AIRWALLEX:
            return self._query_airwallex_status(settings, order_no, trade_no)
        return None

    def _verify_notification_by_method(
        self,
        settings: dict[str, str],
        method: str,
        raw_body: str,
        headers: dict[str, str],
    ) -> PaymentGatewayResult | None:
        if method == PAYMENT_METHOD_ALIPAY:
            source = self._normalize_alipay_source(settings.get("payment.alipay_source"))
            if source == PAYMENT_ALIPAY_EASYPAY:
                return self._verify_easypay_notification(settings, raw_body, PAYMENT_METHOD_ALIPAY)
            return self._verify_alipay_notification(settings, raw_body)
        if method == PAYMENT_METHOD_WXPAY:
            source = self._normalize_wxpay_source(settings.get("payment.wxpay_source"))
            if source == PAYMENT_WXPAY_EASYPAY:
                return self._verify_easypay_notification(settings, raw_body, PAYMENT_METHOD_WXPAY)
            return self._verify_wxpay_notification(settings, raw_body, headers)
        if method == PAYMENT_METHOD_STRIPE:
            return self._verify_stripe_notification(settings, raw_body, headers)
        if method == PAYMENT_METHOD_AIRWALLEX:
            return self._verify_airwallex_notification(settings, raw_body, headers)
        return None

    def _query_alipay_status(self, settings: dict[str, str], order_no: str, trade_no: str) -> PaymentGatewayResult:
        config = {
            "app_id": settings.get("alipay.app_id", ""),
            "private_key": settings.get("alipay.private_key", ""),
            "alipay_public_key": settings.get("alipay.alipay_public_key", ""),
            "gateway_url": settings.get("alipay.gateway_url", "https://openapi.alipay.com/gateway.do"),
            "notify_url": settings.get("alipay.notify_url", ""),
        }
        service = AlipayService(config)
        result = service.query_order(trade_no or order_no)
        if not result:
            return PaymentGatewayResult(success=False, message="支付宝查询失败", payment_method=PAYMENT_METHOD_ALIPAY)
        return PaymentGatewayResult(
            success=True,
            payment_method=PAYMENT_METHOD_ALIPAY,
            provider_source=PAYMENT_ALIPAY_OFFICIAL,
            order_no=order_no,
            trade_no=result.get("trade_no") or trade_no or order_no,
            amount=str(result.get("amount") or ""),
            result_type=result.get("status", "pending"),
            metadata=result.get("metadata"),
        )

    def _query_easypay_status(
        self,
        settings: dict[str, str],
        order_no: str,
        trade_no: str,
        payment_method: str,
    ) -> PaymentGatewayResult:
        pid = settings.get("easypay.pid", "").strip()
        pkey = settings.get("easypay.pkey", "").strip()
        api_base = self._normalize_easypay_api_base(settings.get("easypay.api_base", ""))
        if not pid or not pkey or not api_base:
            return PaymentGatewayResult(success=False, message="易支付配置不完整", payment_method=payment_method)
        params = {
            "act": "order",
            "pid": pid,
            "key": pkey,
            "out_trade_no": order_no or trade_no,
        }
        body, status = self._easypay_get(api_base + "/api.php", params)
        if status < 200 or status >= 300:
            return PaymentGatewayResult(success=False, message=f"易支付查询失败 HTTP {status}: {self._summarize(body)}", payment_method=payment_method)
        data = self._json_or_none(body)
        if not data:
            return PaymentGatewayResult(success=False, message=f"易支付查询返回非JSON: {self._summarize(body)}", payment_method=payment_method)
        status_text = str(data.get("trade_status") or data.get("status") or data.get("data", {}).get("trade_status") or data.get("data", {}).get("status") or "")
        is_paid = status_text in {WXPAY_SUCCESS, "TRADE_SUCCESS", "TRADE_FINISHED", str(EASYPAY_SUCCESS_STATUS)}
        trade = str(data.get("trade_no") or data.get("data", {}).get("trade_no") or trade_no or order_no)
        money = str(data.get("money") or data.get("data", {}).get("money") or "")
        return PaymentGatewayResult(
            success=True,
            payment_method=payment_method,
            provider_source=PAYMENT_ALIPAY_EASYPAY if payment_method == PAYMENT_METHOD_ALIPAY else PAYMENT_WXPAY_EASYPAY,
            order_no=order_no,
            trade_no=trade,
            amount=money,
            result_type="paid" if is_paid else "pending",
            metadata={"raw_status": status_text} if status_text else None,
        )

    def _query_wxpay_status(self, settings: dict[str, str], order_no: str, trade_no: str) -> PaymentGatewayResult:
        mch_id = settings.get("wxpay.mch_id", "").strip()
        private_key = settings.get("wxpay.private_key", "").strip()
        cert_serial = settings.get("wxpay.cert_serial", "").strip()
        if not mch_id or not private_key or not cert_serial:
            return PaymentGatewayResult(success=False, message="微信支付配置不完整", payment_method=PAYMENT_METHOD_WXPAY)
        trade = trade_no or order_no
        url_path = f"/v3/pay/transactions/out-trade-no/{trade}"
        query = f"?mchid={mch_id}"
        headers = self._wxpay_authorization_headers(
            method="GET",
            url_path=url_path + query,
            body="",
            mch_id=mch_id,
            private_key=private_key,
            cert_serial=cert_serial,
        )
        headers["Accept"] = "application/json"
        resp = requests.get(WXPAY_API_BASE + url_path + query, headers=headers, timeout=30)
        if resp.status_code < 200 or resp.status_code >= 300:
            return PaymentGatewayResult(success=False, message=f"微信支付查询失败 HTTP {resp.status_code}: {self._summarize(resp.content)}", payment_method=PAYMENT_METHOD_WXPAY)
        data = resp.json()
        status_text = str(data.get("trade_state") or "")
        amount = ""
        if isinstance(data.get("amount"), dict):
            total = data["amount"].get("total")
            if total is not None:
                amount = f"{Decimal(int(total)) / Decimal('100'):.2f}"
        return PaymentGatewayResult(
            success=True,
            payment_method=PAYMENT_METHOD_WXPAY,
            provider_source=PAYMENT_WXPAY_OFFICIAL,
            order_no=order_no,
            trade_no=str(data.get("transaction_id") or trade),
            amount=amount,
            result_type="paid" if status_text == WXPAY_SUCCESS else "pending",
            metadata={"trade_state": status_text} if status_text else None,
        )

    def _query_stripe_status(self, settings: dict[str, str], order_no: str, trade_no: str) -> PaymentGatewayResult:
        secret_key = settings.get("stripe.secret_key", "").strip()
        if not secret_key or not trade_no:
            return PaymentGatewayResult(success=False, message="Stripe 配置不完整", payment_method=PAYMENT_METHOD_STRIPE)
        resp = requests.get(f"{STRIPE_API_BASE}/payment_intents/{trade_no}", headers={"Authorization": f"Bearer {secret_key}"}, timeout=30)
        if resp.status_code < 200 or resp.status_code >= 300:
            return PaymentGatewayResult(success=False, message=f"Stripe 查询失败 HTTP {resp.status_code}: {self._summarize(resp.content)}", payment_method=PAYMENT_METHOD_STRIPE)
        data = resp.json()
        status_text = str(data.get("status") or "")
        amount = ""
        if data.get("amount") is not None:
            currency = self._normalize_currency(settings.get("stripe.currency", "CNY"), "CNY")
            amount = self._minor_unit_to_amount(int(data.get("amount") or 0), currency)
        return PaymentGatewayResult(
            success=True,
            payment_method=PAYMENT_METHOD_STRIPE,
            provider_source=PAYMENT_METHOD_STRIPE,
            order_no=order_no,
            trade_no=str(data.get("id") or trade_no),
            amount=amount,
            result_type="paid" if status_text == "succeeded" else "pending",
            metadata={"status": status_text} if status_text else None,
        )

    def _query_airwallex_status(self, settings: dict[str, str], order_no: str, trade_no: str) -> PaymentGatewayResult:
        api_base = self._normalize_airwallex_api_base(settings.get("airwallex.api_base", "").strip())
        token = self._airwallex_access_token(api_base, settings.get("airwallex.client_id", "").strip(), settings.get("airwallex.api_key", "").strip(), settings.get("airwallex.account_id", "").strip())
        if not api_base or not token or not trade_no:
            return PaymentGatewayResult(success=False, message="Airwallex 配置不完整", payment_method=PAYMENT_METHOD_AIRWALLEX)
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        account_id = settings.get("airwallex.account_id", "").strip()
        if account_id:
            headers["x-on-behalf-of"] = account_id
        resp = requests.get(
            api_base + f"/pa/payment_intents/{trade_no}",
            headers=headers,
            timeout=30,
        )
        if resp.status_code < 200 or resp.status_code >= 300:
            return PaymentGatewayResult(success=False, message=f"Airwallex 查询失败 HTTP {resp.status_code}: {self._summarize(resp.content)}", payment_method=PAYMENT_METHOD_AIRWALLEX)
        data = resp.json()
        status_text = str(data.get("status") or "")
        amount = ""
        raw_amount = data.get("amount")
        if raw_amount is not None:
            if isinstance(raw_amount, dict):
                amount = str(raw_amount.get("value") or "")
            else:
                amount = str(raw_amount)
        return PaymentGatewayResult(
            success=True,
            payment_method=PAYMENT_METHOD_AIRWALLEX,
            provider_source=PAYMENT_METHOD_AIRWALLEX,
            order_no=order_no,
            trade_no=str(data.get("id") or trade_no),
            amount=amount,
            result_type="paid" if status_text.upper() == "SUCCEEDED" else "pending",
            metadata={"status": status_text} if status_text else None,
        )

    def _verify_alipay_notification(self, settings: dict[str, str], raw_body: str) -> PaymentGatewayResult | None:
        config = {
            "app_id": settings.get("alipay.app_id", ""),
            "private_key": settings.get("alipay.private_key", ""),
            "alipay_public_key": settings.get("alipay.alipay_public_key", ""),
            "gateway_url": settings.get("alipay.gateway_url", "https://openapi.alipay.com/gateway.do"),
            "notify_url": settings.get("alipay.notify_url", ""),
        }
        service = AlipayService(config)
        params = {k: v for k, v in self._parse_form_body(raw_body).items()}
        if not params:
            return None
        if not service.verify_notify(params):
            return None
        trade_status = str(params.get("trade_status") or "")
        status = "success" if trade_status in {"TRADE_SUCCESS", "TRADE_FINISHED"} else "failed"
        return PaymentGatewayResult(
            success=True,
            payment_method=PAYMENT_METHOD_ALIPAY,
            provider_source=PAYMENT_ALIPAY_OFFICIAL,
            order_no=str(params.get("out_trade_no") or ""),
            trade_no=str(params.get("trade_no") or ""),
            amount=str(params.get("total_amount") or params.get("buyer_pay_amount") or params.get("receipt_amount") or ""),
            result_type=status,
            metadata={"trade_status": trade_status},
        )

    def _verify_easypay_notification(
        self,
        settings: dict[str, str],
        raw_body: str,
        payment_method: str,
    ) -> PaymentGatewayResult | None:
        params = self._parse_form_body(raw_body)
        sign = str(params.get("sign") or "")
        if not sign:
            return None
        pkey = settings.get("easypay.pkey", "").strip()
        if not self._easypay_verify_sign(params, pkey, sign):
            return None
        status_text = str(params.get("trade_status") or params.get("status") or "")
        status = "success" if status_text in {"TRADE_SUCCESS", str(EASYPAY_SUCCESS_STATUS), "1"} else "failed"
        return PaymentGatewayResult(
            success=True,
            payment_method=payment_method,
            provider_source=PAYMENT_ALIPAY_EASYPAY if payment_method == PAYMENT_METHOD_ALIPAY else PAYMENT_WXPAY_EASYPAY,
            order_no=str(params.get("out_trade_no") or ""),
            trade_no=str(params.get("trade_no") or ""),
            amount=str(params.get("money") or ""),
            result_type=status,
            metadata={"trade_status": status_text} if status_text else None,
        )

    def _verify_wxpay_notification(self, settings: dict[str, str], raw_body: str, headers: dict[str, str]) -> PaymentGatewayResult | None:
        serial = str(headers.get("Wechatpay-Serial") or headers.get("wechatpay-serial") or "").strip()
        if serial and settings.get("wxpay.public_key_id", "").strip() and serial != settings.get("wxpay.public_key_id", "").strip():
            return None
        signature = str(headers.get("Wechatpay-Signature") or headers.get("wechatpay-signature") or "").strip()
        timestamp = str(headers.get("Wechatpay-Timestamp") or headers.get("wechatpay-timestamp") or "").strip()
        nonce = str(headers.get("Wechatpay-Nonce") or headers.get("wechatpay-nonce") or "").strip()
        if not signature or not timestamp or not nonce:
            return None
        public_key = settings.get("wxpay.public_key", "").strip()
        if not self._wxpay_verify_headers(raw_body, timestamp, nonce, signature, public_key):
            return None
        data = self._wxpay_decrypt_notification(raw_body, settings.get("wxpay.api_v3_key", "").strip())
        if not data:
            return None
        trade_state = str(data.get("trade_state") or "")
        status = "success" if trade_state == WXPAY_SUCCESS else "failed"
        amount = ""
        if isinstance(data.get("amount"), dict) and data["amount"].get("total") is not None:
            amount = self._minor_unit_to_amount(int(data["amount"]["total"]), "CNY")
        return PaymentGatewayResult(
            success=True,
            payment_method=PAYMENT_METHOD_WXPAY,
            provider_source=PAYMENT_WXPAY_OFFICIAL,
            order_no=str(data.get("out_trade_no") or ""),
            trade_no=str(data.get("transaction_id") or ""),
            amount=amount,
            result_type=status,
            metadata={"trade_state": trade_state} if trade_state else None,
        )

    def _verify_stripe_notification(self, settings: dict[str, str], raw_body: str, headers: dict[str, str]) -> PaymentGatewayResult | None:
        secret = settings.get("stripe.webhook_secret", "").strip()
        signature = str(headers.get("stripe-signature") or headers.get("Stripe-Signature") or "").strip()
        if not secret or not signature:
            return None
        event = self._stripe_construct_event(raw_body, signature, secret)
        if not event:
            return None
        event_type = str(event.get("type") or "")
        if event_type not in {STRIPE_EVENT_SUCCESS, STRIPE_EVENT_FAILED}:
            return None
        intent = event.get("data", {}).get("object", {}) or {}
        status = "success" if event_type == STRIPE_EVENT_SUCCESS else "failed"
        amount = ""
        if intent.get("amount") is not None:
            amount = self._minor_unit_to_amount(int(intent.get("amount") or 0), str(intent.get("currency") or settings.get("stripe.currency", "CNY")))
        return PaymentGatewayResult(
            success=True,
            payment_method=PAYMENT_METHOD_STRIPE,
            provider_source=PAYMENT_METHOD_STRIPE,
            order_no=str(intent.get("metadata", {}).get("orderId") or ""),
            trade_no=str(intent.get("id") or ""),
            amount=amount,
            result_type=status,
            metadata={"currency": str(intent.get("currency") or "")},
        )

    def _verify_airwallex_notification(self, settings: dict[str, str], raw_body: str, headers: dict[str, str]) -> PaymentGatewayResult | None:
        secret = settings.get("airwallex.webhook_secret", "").strip()
        timestamp = str(headers.get("x-timestamp") or headers.get("X-Timestamp") or "").strip()
        signature = str(headers.get("x-signature") or headers.get("X-Signature") or "").strip().lower()
        if not secret or not timestamp or not signature:
            return None
        if not self._airwallex_verify_signature(raw_body, timestamp, signature, secret):
            return None
        event = self._json_or_none(raw_body.encode("utf-8"))
        if not event:
            return None
        name = str(event.get("name") or "")
        if name not in {AIRWALLEX_EVENT_SUCCESS, AIRWALLEX_EVENT_CANCELLED}:
            return None
        intent_obj = (event.get("data") or {}).get("object", {})
        intent = intent_obj if isinstance(intent_obj, dict) else self._json_or_none(intent_obj)
        if not intent:
            return None
        status = "success" if name == AIRWALLEX_EVENT_SUCCESS else "failed"
        amount = ""
        if intent.get("amount") is not None:
            try:
                amount = str(intent.get("amount"))
            except Exception:
                amount = ""
        return PaymentGatewayResult(
            success=True,
            payment_method=PAYMENT_METHOD_AIRWALLEX,
            provider_source=PAYMENT_METHOD_AIRWALLEX,
            order_no=str(intent.get("merchant_order_id") or ""),
            trade_no=str(intent.get("id") or ""),
            amount=amount,
            result_type=status,
            metadata={"status": str(intent.get("status") or "")},
        )

    def _normalize_method(self, method: str) -> str:
        normalized = str(method or "").strip().lower()
        return {
            "alipay_direct": PAYMENT_METHOD_ALIPAY,
            "wxpay_direct": PAYMENT_METHOD_WXPAY,
            "card": PAYMENT_METHOD_STRIPE,
            "link": PAYMENT_METHOD_STRIPE,
        }.get(normalized, normalized)

    def _normalize_stripe_payment_methods(self, raw_methods: str | None) -> list[str]:
        methods = [
            item.strip().lower()
            for item in str(raw_methods or "card,link,alipay,wechat_pay").split(",")
            if item.strip()
        ]
        normalized = [item for item in methods if item in {"card", "link", "alipay", "wechat_pay"}]
        return list(dict.fromkeys(normalized)) or ["card"]

    def _normalize_alipay_source(self, source: str | None) -> str:
        value = str(source or PAYMENT_ALIPAY_OFFICIAL).strip().lower()
        return value if value in {PAYMENT_ALIPAY_OFFICIAL, PAYMENT_ALIPAY_EASYPAY} else PAYMENT_ALIPAY_OFFICIAL

    def _normalize_wxpay_source(self, source: str | None) -> str:
        value = str(source or PAYMENT_WXPAY_OFFICIAL).strip().lower()
        return value if value in {PAYMENT_WXPAY_OFFICIAL, PAYMENT_WXPAY_EASYPAY} else PAYMENT_WXPAY_OFFICIAL

    def _query_method_priority(self, method: str) -> list[str]:
        method = self._normalize_method(method)
        candidates = [method] if method else []
        for fallback in [PAYMENT_METHOD_ALIPAY, PAYMENT_METHOD_WXPAY, PAYMENT_METHOD_STRIPE, PAYMENT_METHOD_AIRWALLEX]:
            if fallback not in candidates:
                candidates.append(fallback)
        return candidates

    def _notification_method_priority(self, hint: str, headers: dict[str, str]) -> list[str]:
        hint = self._normalize_method(hint)
        methods: list[str] = []
        if hint:
            methods.append(hint)
        header_blob = " ".join(f"{k}:{v}" for k, v in headers.items()).lower()
        if "stripe-signature" in header_blob and PAYMENT_METHOD_STRIPE not in methods:
            methods.insert(0, PAYMENT_METHOD_STRIPE)
        if "wechatpay" in header_blob and PAYMENT_METHOD_WXPAY not in methods:
            methods.insert(0, PAYMENT_METHOD_WXPAY)
        if "x-signature" in header_blob and PAYMENT_METHOD_AIRWALLEX not in methods:
            methods.insert(0, PAYMENT_METHOD_AIRWALLEX)
        if "sign" in header_blob and PAYMENT_METHOD_ALIPAY not in methods:
            methods.append(PAYMENT_METHOD_ALIPAY)
        for fallback in [PAYMENT_METHOD_ALIPAY, PAYMENT_METHOD_WXPAY, PAYMENT_METHOD_STRIPE, PAYMENT_METHOD_AIRWALLEX]:
            if fallback not in methods:
                methods.append(fallback)
        return methods

    def _normalize_easypay_api_base(self, api_base: str) -> str:
        base = str(api_base or "").strip()
        if not base:
            return ""
        parsed = urlparse(base)
        if parsed.scheme and parsed.netloc:
            path = parsed.path.rstrip("/")
            for suffix in ["/submit.php", "/mapi.php", "/api.php"]:
                if path.lower().endswith(suffix):
                    path = path[: -len(suffix)]
            return parsed._replace(path=path.rstrip("/"), params="", query="", fragment="").geturl().rstrip("/")
        return base.rstrip("/")

    def _resolve_easypay_cid(self, settings: dict[str, str], upstream_type: str) -> str:
        if upstream_type.startswith("alipay"):
            return settings.get("easypay.cid_alipay", "").strip() or settings.get("easypay.cid", "").strip()
        return settings.get("easypay.cid_wxpay", "").strip() or settings.get("easypay.cid", "").strip()

    def _easypay_post(self, url: str, params: dict[str, str]) -> tuple[bytes, int]:
        resp = requests.post(url, data=params, headers={"Content-Type": "application/x-www-form-urlencoded"}, timeout=10)
        return resp.content[:MAX_RESPONSE_SIZE], resp.status_code

    def _easypay_get(self, url: str, params: dict[str, str]) -> tuple[bytes, int]:
        resp = requests.get(url, params=params, timeout=10)
        return resp.content[:MAX_RESPONSE_SIZE], resp.status_code

    def _easypay_sign(self, params: dict[str, str], pkey: str) -> str:
        keys = sorted(k for k, v in params.items() if k not in {"sign", "sign_type"} and str(v).strip() != "")
        query = "&".join(f"{k}={params[k]}" for k in keys) + pkey
        return hashlib.md5(query.encode("utf-8")).hexdigest()

    def _easypay_verify_sign(self, params: dict[str, str], pkey: str, sign: str) -> bool:
        return hmac.compare_digest(self._easypay_sign(params, pkey), sign.lower())

    def _parse_form_body(self, raw_body: str) -> dict[str, str]:
        from urllib.parse import parse_qsl

        if not raw_body:
            return {}
        return {k: v for k, v in parse_qsl(raw_body, keep_blank_values=True)}

    def _wxpay_authorization_headers(
        self,
        method: str,
        url_path: str,
        body: str,
        mch_id: str,
        private_key: str,
        cert_serial: str,
    ) -> dict[str, str]:
        nonce = self._random_string(32)
        timestamp = str(int(time.time()))
        message = f"{method}\n{url_path}\n{timestamp}\n{nonce}\n{body}\n"
        key = RSA.import_key(self._format_rsa_private_key(private_key))
        signature = pkcs1_15.new(key).sign(SHA256.new(message.encode("utf-8")))
        auth = (
            'WECHATPAY2-SHA256-RSA2048 '
            f'mchid="{mch_id}",nonce_str="{nonce}",timestamp="{timestamp}",'
            f'serial_no="{cert_serial}",signature="{base64.b64encode(signature).decode("utf-8")}"'
        )
        return {"Authorization": auth}

    def _wxpay_verify_headers(self, raw_body: str, timestamp: str, nonce: str, signature: str, public_key: str) -> bool:
        message = f"{timestamp}\n{nonce}\n{raw_body}\n"
        key = RSA.import_key(self._format_rsa_public_key(public_key))
        try:
            pkcs1_15.new(key).verify(SHA256.new(message.encode("utf-8")), base64.b64decode(signature))
            return True
        except Exception:
            return False

    def _wxpay_decrypt_notification(self, raw_body: str, api_v3_key: str) -> dict[str, Any] | None:
        payload = self._json_or_none(raw_body.encode("utf-8"))
        if not payload:
            return None
        resource = payload.get("resource") or {}
        ciphertext = base64.b64decode(str(resource.get("ciphertext") or ""))
        nonce = str(resource.get("nonce") or "").encode("utf-8")
        associated_data = str(resource.get("associated_data") or "").encode("utf-8")
        if len(api_v3_key) != 32:
            return None
        try:
            cipher = AES.new(api_v3_key.encode("utf-8"), AES.MODE_GCM, nonce=nonce)
            cipher.update(associated_data)
            plaintext = cipher.decrypt_and_verify(ciphertext[:-16], ciphertext[-16:])
            return json.loads(plaintext.decode("utf-8"))
        except Exception:
            return None

    def _stripe_construct_event(self, raw_body: str, signature: str, webhook_secret: str) -> dict[str, Any] | None:
        timestamp = ""
        expected = []
        for part in signature.split(","):
            key, _, value = part.partition("=")
            if key == "t":
                timestamp = value
            elif key == "v1":
                expected.append(value)
        if not timestamp or not expected:
            return None
        payload = f"{timestamp}.{raw_body}".encode("utf-8")
        digest = hmac.new(webhook_secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
        if not any(hmac.compare_digest(digest, item) for item in expected):
            return None
        return self._json_or_none(raw_body.encode("utf-8"))

    def _airwallex_access_token(self, api_base: str, client_id: str, api_key: str, account_id: str) -> str:
        if not api_base or not client_id or not api_key:
            return ""
        headers = {"Content-Type": "application/json", "x-client-id": client_id, "x-api-key": api_key}
        if account_id:
            headers["x-login-as"] = account_id
        resp = requests.post(api_base + "/authentication/login", headers=headers, timeout=30)
        if resp.status_code < 200 or resp.status_code >= 300:
            return ""
        data = self._json_or_none(resp.content)
        return str(data.get("token") or "") if data else ""

    def _airwallex_verify_signature(self, raw_body: str, timestamp: str, signature: str, secret: str) -> bool:
        mac = hmac.new(secret.encode("utf-8"), digestmod=hashlib.sha256)
        mac.update(timestamp.encode("utf-8"))
        mac.update(raw_body.encode("utf-8"))
        return hmac.compare_digest(mac.hexdigest().lower(), signature.lower())

    def _normalize_airwallex_api_base(self, api_base: str) -> str:
        base = str(api_base or "").strip()
        if not base:
            return ""
        if base.endswith("/"):
            base = base[:-1]
        if not base.endswith("/api/v1"):
            return ""
        return base

    def _json_or_none(self, raw: bytes | str) -> dict[str, Any] | None:
        try:
            if isinstance(raw, dict):
                return raw
            if isinstance(raw, bytes):
                return json.loads(raw.decode("utf-8"))
            return json.loads(raw)
        except Exception:
            return None

    def _summarize(self, raw: bytes) -> str:
        text = raw.decode("utf-8", errors="ignore")
        text = " ".join(text.split())
        return text[:256] if text else "<empty>"

    def _format_rsa_private_key(self, raw: str) -> str:
        return self._format_pem_key(raw, "PRIVATE KEY")

    def _format_rsa_public_key(self, raw: str) -> str:
        return self._format_pem_key(raw, "PUBLIC KEY")

    def _format_pem_key(self, raw: str, key_type: str) -> str:
        raw = str(raw or "").strip()
        for tag in (
            f"-----BEGIN {key_type}-----",
            f"-----END {key_type}-----",
            "-----BEGIN RSA PRIVATE KEY-----",
            "-----END RSA PRIVATE KEY-----",
            "-----BEGIN RSA PUBLIC KEY-----",
            "-----END RSA PUBLIC KEY-----",
        ):
            raw = raw.replace(tag, "")
        raw = raw.replace("\n", "").replace("\r", "").replace(" ", "")
        lines = [raw[i : i + 64] for i in range(0, len(raw), 64)]
        return f"-----BEGIN {key_type}-----\n" + "\n".join(lines) + f"\n-----END {key_type}-----"

    def _random_string(self, length: int) -> str:
        alphabet = string.ascii_letters + string.digits
        return "".join(random.choice(alphabet) for _ in range(length))

    def _decimal_amount(self, amount: str) -> Decimal | None:
        try:
            value = Decimal(str(amount))
        except (InvalidOperation, ValueError):
            return None
        if value <= 0:
            return None
        return value

    def _yuan_to_fen(self, amount: str) -> int | None:
        value = self._decimal_amount(amount)
        if value is None:
            return None
        return int((value * Decimal("100")).quantize(Decimal("1")))

    def _minor_unit_to_amount(self, value: int, currency: str) -> str:
        currency = self._normalize_currency(currency, "CNY")
        if currency in {"JPY", "KRW"}:
            return f"{Decimal(value):.2f}"
        return f"{Decimal(value) / Decimal('100'):.2f}"

    def _amount_to_minor_unit(self, amount: str, currency: str) -> int | None:
        value = self._decimal_amount(amount)
        if value is None:
            return None
        currency = self._normalize_currency(currency, "CNY")
        if currency in {"JPY", "KRW"}:
            return int(value.to_integral_value())
        return int((value * Decimal("100")).quantize(Decimal("1")))

    def _normalize_currency(self, raw: str, fallback: str) -> str:
        value = str(raw or "").strip().upper()
        if not value:
            value = fallback
        if len(value) != 3 or not value.isalpha():
            return fallback
        return value

    def _deterministic_request_id(self, *parts: str) -> str:
        digest = hashlib.sha256("\x00".join(parts).encode("utf-8")).hexdigest()
        return f"{digest[:8]}-{digest[8:12]}-{digest[12:16]}-{digest[16:20]}-{digest[20:32]}"
