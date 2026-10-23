"""
闲鱼卖家侧 mtop 调用的共享基类。

售后相关的多个服务（退款、订单操作、赔付、小法庭…）都需要同一套调用逻辑：
三个必备参数、签名、令牌过期自动刷新重试、Session 过期上报。

抽到这里避免每个服务重复实现。调用方只需继承 `SellerMtopClient`。

## 三个必备参数（缺任一个都报「站点CODE不能为空」）

    appKey: '34839810'
    accountSite: 'xianyu'
    ext_headers.idle_site_biz_code: 'COMMONPRO'

详见 `.docs/AFTER_SALES_API_INVENTORY.md`。
"""
from __future__ import annotations

import json
import time
from typing import Any

import aiohttp
from loguru import logger

from common.services.order_service import get_goofish_connector
from common.utils.cookie_refresh import (
    handle_token_expired_response,
    is_session_expired_error,
    is_token_expired_error,
    mark_account_session_expired,
    trigger_password_login_async,
    update_account_cookies_in_db,
)
from common.utils.xianyu_utils import generate_sign, trans_cookies

APP_KEY = "34839810"
ACCOUNT_SITE = "xianyu"
IDLE_SITE_BIZ_CODE = "COMMONPRO"
MTOP_BASE = "https://h5api.m.goofish.com/h5"
REFERER = "https://seller.goofish.com/?site=COMMONPRO"
REQUEST_TIMEOUT = 25


class SellerApiError(RuntimeError):
    """闲鱼卖家侧接口调用失败，message 为闲鱼返回的原始原因。"""

    def __init__(self, message: str, ret: list[str] | None = None) -> None:
        super().__init__(message)
        self.ret = ret or []


class SellerMtopClient:
    """按账号 Cookie 鉴权的闲鱼卖家 mtop 客户端。

    每次调用都传入最新 Cookie；令牌过期时自动刷新并重试一次——与
    `item_offline_service` / `item_delete_service` 的处理方式一致。
    """

    def __init__(self, account_id: str, cookies_str: str) -> None:
        self.account_id = account_id
        self.cookies_str = cookies_str

    async def _try_bridge(self, api: str, data: dict[str, Any]) -> dict[str, Any] | None:
        """尝试通过内置浏览器调用；返回 None 表示应回退 HTTP 直连。

        仅在浏览器通道**不可用**时回退。若浏览器成功调用但接口返回业务错误
        （如权限不足、参数不合法），按原样抛错——回退也解决不了业务问题，
        且能让调用方看到真实原因。
        """
        from common.services.mtop_gateway import MtopCallError, call_mtop_via_bridge

        try:
            result = await call_mtop_via_bridge(self.account_id, api, data)
        except MtopCallError as exc:
            logger.info(f"账号 {self.account_id} 调用 {api} 回退 HTTP 直连（{exc}）")
            return None

        ret = result.get("ret", []) if isinstance(result, dict) else []
        ret_str = ret[0] if ret else ""
        if "SUCCESS" in ret_str:
            return result

        # 令牌/Session 过期交给下方 HTTP 路径统一处理（含刷新重试与登录触发）
        if is_token_expired_error(ret) or is_session_expired_error(ret):
            logger.info(f"账号 {self.account_id} 调用 {api} 登录态需刷新，走 HTTP 路径处理")
            return None

        logger.warning(f"账号 {self.account_id} 调用 {api} 失败（内置浏览器）: ret={ret}")
        raise SellerApiError(ret_str or "未知错误", ret)

    async def call_mtop(
        self,
        api: str,
        data: dict[str, Any],
        *,
        value_type: str | None = None,
        is_retry: bool = False,
        extra_params: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """调用闲鱼 mtop 接口，返回原始响应；失败抛 `SellerApiError`。

        Args:
            api: mtop 接口名
            data: 业务参数（会 JSON 序列化后签名）
            value_type: 部分接口要求 `valueType: 'string'`
            is_retry: 内部重试标记
            extra_params: 个别接口需要额外 query 参数（如 `ttid`、`needLoginPC`）

        实现说明：
        优先走 Electron 内置浏览器（真实登录页面内调用，带真实浏览器指纹与
        登录态，风控更友好）；浏览器不可用或调用失败时回退到下方的 HTTP 直连。
        `extra_params` 仅 HTTP 直连需要（浏览器内 mtop 由页面自身处理这些参数），
        因此指定了 `extra_params` 的接口仍走 HTTP，避免参数丢失。
        """
        # 内置浏览器优先：仅对无需额外 query 参数的常规调用生效
        if not extra_params and not is_retry:
            bridge_result = await self._try_bridge(api, data)
            if bridge_result is not None:
                return bridge_result

        cookies = trans_cookies(self.cookies_str)
        token = (cookies.get("_m_h5_tk") or "").split("_")[0]
        timestamp = str(int(time.time() * 1000))
        data_val = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
        sign = generate_sign(timestamp, token, data_val)

        params = {
            "jsv": "2.7.2",
            "appKey": APP_KEY,
            "t": timestamp,
            "sign": sign,
            "v": "1.0",
            "type": "json",
            "accountSite": ACCOUNT_SITE,
            "dataType": "json",
            "timeout": "20000",
            "api": api,
            "sessionOption": "AutoLoginOnly",
        }
        if value_type:
            params["valueType"] = value_type
        if extra_params:
            params.update(extra_params)

        headers = {
            "accept": "application/json",
            "content-type": "application/x-www-form-urlencoded",
            "idle_site_biz_code": IDLE_SITE_BIZ_CODE,
            "cookie": self.cookies_str,
            "Referer": REFERER,
            "user-agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36"
            ),
        }

        async with aiohttp.ClientSession(
            connector=get_goofish_connector(),
            connector_owner=False,
            cookie_jar=aiohttp.DummyCookieJar(),
        ) as session:
            async with session.post(
                f"{MTOP_BASE}/{api}/1.0/",
                params=params,
                data={"data": data_val},
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as response:
                res_json = await response.json()
                ret = res_json.get("ret", [])
                ret_str = ret[0] if ret else ""

                if "SUCCESS" not in ret_str:
                    # 令牌过期 → 刷新 Cookie 后重试一次
                    if not is_retry and is_token_expired_error(ret):
                        logger.warning(
                            f"账号 {self.account_id} 调用 {api} 令牌过期，刷新 Cookie 后重试"
                        )
                        has_new, new_cookies = handle_token_expired_response(
                            response, self.cookies_str
                        )
                        if has_new:
                            await update_account_cookies_in_db(self.account_id, new_cookies)
                            self.cookies_str = new_cookies
                            return await self.call_mtop(
                                api,
                                data,
                                value_type=value_type,
                                is_retry=True,
                                extra_params=extra_params,
                            )

                    # Session 过期 → 标记冷却 + 触发后台密码登录
                    if is_session_expired_error(ret):
                        logger.warning(
                            f"账号 {self.account_id} 调用 {api} Session 过期，触发后台异步密码登录"
                        )
                        mark_account_session_expired(self.account_id)
                        trigger_password_login_async(self.account_id)

                    logger.warning(f"账号 {self.account_id} 调用 {api} 失败: ret={ret}")
                    raise SellerApiError(ret_str or "未知错误", ret)

                return res_json
