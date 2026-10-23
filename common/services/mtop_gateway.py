"""
mtop 调用适配层

背景：
平台写操作（下架/删除/订单/发货/售后等）此前用「Python 带 Cookie + 手写签名」
直发 h5api.m.goofish.com，请求来源是 Python 进程，与真实浏览器不一致，
是风控暴露的主要来源之一。

本模块提供统一的 mtop 调用入口，优先走 Electron 内置浏览器
（真实登录页面内调用，带真实浏览器指纹与登录态），不可用时回退到
原有的 HTTP 直连方式，保证云端部署（无 Electron）仍可工作。

调用方只需提供：
- account_id：闲鱼账号ID（内置浏览器按它选账号窗口）
- api / data / version：mtop 接口参数
- http_fallback：回退实现（可选）

返回值统一为 mtop 的响应体（含 ret/data），失败时抛 MtopCallError。
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable, Optional

from loguru import logger

from common.services.electron_account_context import (
    AccountBrowserContextError,
    get_electron_account_context,
)

# 回退实现的签名：async (account_id, api, data, version) -> dict
HttpFallback = Callable[[str, str, dict[str, Any], str], Awaitable[dict[str, Any]]]


class MtopCallError(RuntimeError):
    """mtop 调用失败（浏览器不可用、接口报错、登录态失效等）。"""


def _extract_ret(result: Any) -> list[str]:
    """从各种响应形状里取出 ret 数组。"""
    if not isinstance(result, dict):
        return []
    # 内置浏览器返回：{"ok": true, "ret": [...], "data": {...}}
    ret = result.get("ret")
    if isinstance(ret, list):
        return [str(item) for item in ret]
    # 原始 mtop 响应体：{"ret": [...], "data": {...}}
    if isinstance(result.get("data"), dict):
        inner_ret = result["data"].get("ret")
        if isinstance(inner_ret, list):
            return [str(item) for item in inner_ret]
    return []


def _is_success(result: Any) -> bool:
    """判断 mtop 调用是否成功（ret 首项以 SUCCESS 开头）。"""
    if not isinstance(result, dict):
        return False
    if result.get("ok") is False:
        return False
    ret = _extract_ret(result)
    if not ret:
        # 部分接口成功时不返回 ret，只返回 data
        return bool(result.get("data") or result.get("ok"))
    return ret[0].upper().startswith("SUCCESS")


async def call_mtop_via_bridge(
    account_id: str,
    api: str,
    data: Optional[dict[str, Any]] = None,
    *,
    version: str = "1.0",
    show: bool = False,
) -> dict[str, Any]:
    """通过内置浏览器调用 mtop。"""
    context = get_electron_account_context()
    if not context.available:
        raise MtopCallError("内置浏览器上下文未就绪")
    try:
        result = await context.call_mtop(account_id, api, data or {}, version=version, show=show)
    except AccountBrowserContextError as exc:
        raise MtopCallError(f"内置浏览器调用失败：{exc}") from exc
    if not isinstance(result, dict):
        raise MtopCallError("内置浏览器返回格式异常")
    return result


async def call_mtop(
    account_id: str,
    api: str,
    data: Optional[dict[str, Any]] = None,
    *,
    version: str = "1.0",
    show: bool = False,
    http_fallback: Optional[HttpFallback] = None,
    prefer_bridge: bool = True,
) -> dict[str, Any]:
    """统一 mtop 调用入口：优先内置浏览器，失败时回退 HTTP 直连。

    Args:
        account_id: 闲鱼账号ID（内置浏览器按它选账号窗口）
        api: mtop 接口名
        data: 接口参数
        version: 接口版本
        show: 是否显示浏览器窗口（调试用）
        http_fallback: 回退实现，签名 (account_id, api, data, version) -> dict
        prefer_bridge: 是否优先走内置浏览器（云端可传 False 直接用回退）

    Returns:
        mtop 响应体。

    Raises:
        MtopCallError: 内置浏览器与回退实现都失败。
    """
    bridge_error: Optional[Exception] = None

    if prefer_bridge:
        try:
            result = await call_mtop_via_bridge(account_id, api, data, version=version, show=show)
            if _is_success(result):
                return result
            # 接口本身报错（如商品不存在、权限不足）不属于通道问题，
            # 但内置浏览器返回的错误更可信，直接返回给调用方判断
            ret = _extract_ret(result)
            logger.info(f"内置浏览器调用 {api} 未成功：{ret[:1]}")
            return result
        except MtopCallError as exc:
            bridge_error = exc
            if not http_fallback:
                raise
            logger.warning(f"内置浏览器调用 {api} 不可用（{exc}），回退 HTTP 直连")

    if not http_fallback:
        raise MtopCallError(str(bridge_error) if bridge_error else "没有可用的调用通道")

    try:
        return await http_fallback(account_id, api, data or {}, version)
    except Exception as exc:  # noqa: BLE001
        raise MtopCallError(f"HTTP 直连调用失败：{exc}") from exc
