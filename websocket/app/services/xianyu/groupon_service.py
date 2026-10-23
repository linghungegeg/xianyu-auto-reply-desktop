"""2人小刀（拼购营销）服务：按账号 Cookie 调用闲鱼 mtop 协议。

接口（探测文档确认）：
- 查询：mtop.idle.groupon.item.activity.search（pageNumber/pageSize/groupon/needHeaderInfo/filter/targetId）
- 开启/修改：mtop.idle.groupon.item.activity.open（itemId/price）
- 关闭：mtop.idle.groupon.item.activity.close（itemId）

约束：小刀价必须低于粉丝价（未设粉丝价时低于原价）；低于原价5折且库存>1 需二次确认（前端提示）。
"""
from __future__ import annotations

import json
import time
from typing import Any

import aiohttp
from loguru import logger

from common.utils.xianyu_utils import generate_sign, trans_cookies

_GROUPON_SEARCH_API = "mtop.idle.groupon.item.activity.search"
_GROUPON_OPEN_API = "mtop.idle.groupon.item.activity.open"
_GROUPON_CLOSE_API = "mtop.idle.groupon.item.activity.close"
_BASE_URL = "https://h5api.m.goofish.com/h5"
_APP_KEY = "34839810"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36"
)


def _build_sign(cookies_str: str, data_str: str) -> tuple[dict, dict]:
    cookies = trans_cookies(cookies_str or "")
    token = cookies.get("_m_h5_tk", "").split("_")[0] if cookies.get("_m_h5_tk") else ""
    timestamp = str(int(time.time() * 1000))
    sign = generate_sign(timestamp, token, data_str)
    params = {
        "jsv": "2.7.2",
        "appKey": _APP_KEY,
        "t": timestamp,
        "sign": sign,
        "v": "1.0",
        "type": "originaljson",
        "accountSite": "xianyu",
        "dataType": "json",
        "timeout": "20000",
        "api": "",
        "sessionOption": "AutoLoginOnly",
        "spm_cnt": "a21ybx.groupon.0.0",
    }
    headers = {
        "accept": "application/json",
        "accept-language": "zh-CN,zh;q=0.9,en;q=0.8",
        "content-type": "application/x-www-form-urlencoded",
        "origin": "https://www.goofish.com",
        "referer": "https://www.goofish.com/",
        "user-agent": USER_AGENT,
        "cookie": (cookies_str or "").replace("\n", "").replace("\r", ""),
    }
    return params, headers


def _parse_mtop_response(res_json: Any) -> dict:
    """把 mtop 响应规整为 {success, message, data}。"""
    if not isinstance(res_json, dict):
        return {"success": False, "message": "接口返回异常", "data": None}
    ret = res_json.get("ret") or []
    ret_list = [ret] if isinstance(ret, str) else list(ret)
    if not any("SUCCESS" in str(item) for item in ret_list):
        first = ret_list[0] if ret_list else "未知错误"
        text = str(first)
        if "::" in text:
            text = text.split("::", 1)[1]
        return {"success": False, "message": text or "操作失败", "data": res_json.get("data")}
    return {"success": True, "message": "成功", "data": res_json.get("data")}


def _to_bool(value: Any) -> bool:
    """显式布尔解析：字符串 "false"/"0" 等不能被 Python bool() 误判为 True。"""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"true", "1", "yes", "y", "on"}


def parse_groupon_items(data: Any) -> dict:
    """把查询返回 data 解析为前端友好的列表结构。

    真实响应（2026-08 真机验证）：
    {"data": {"data": {"items": [...]}, "hasNextPage": false, "serverTime": ...}}
    items[] 字段：itemId/title/imgUrl/price/stock/canGroupon/groupon/grouponPrice/errorDescription
    """
    items: list[dict] = []
    has_next_page = False
    if isinstance(data, dict):
        # 实际返回：{"data": {"items": [...]}, "hasNextPage": false, "serverTime": ...}
        has_next_page = bool(data.get("hasNextPage"))
        inner = data.get("data") if isinstance(data.get("data"), dict) else data
        raw_items = inner.get("items") or inner.get("list") or []
        if isinstance(raw_items, list):
            for item in raw_items:
                if not isinstance(item, dict):
                    continue
                items.append({
                    "item_id": str(item.get("itemId") or ""),
                    "title": str(item.get("title") or ""),
                    "img_url": str(item.get("imgUrl") or ""),
                    "price": item.get("price"),
                    "stock": item.get("stock"),
                    "can_groupon": _to_bool(item.get("canGroupon")),
                    "groupon_price": item.get("grouponPrice"),
                    "error_description": str(item.get("errorDescription") or ""),
                })
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                items.append({
                    "item_id": str(item.get("itemId") or item.get("id") or ""),
                    "title": str(item.get("title") or ""),
                    "img_url": str(item.get("imgUrl") or ""),
                    "price": item.get("price"),
                    "stock": item.get("stock"),
                    "can_groupon": _to_bool(item.get("canGroupon")),
                    "groupon_price": item.get("grouponPrice"),
                    "error_description": str(item.get("errorDescription") or ""),
                })
    return {"items": items, "has_next_page": has_next_page}


class GrouponService:
    """2人小刀 mtop 协议客户端（按账号 Cookie 隔离调用）。"""

    def __init__(self, account_id: str, cookies_str: str):
        self.account_id = account_id
        self.cookies_str = cookies_str or ""

    async def _call(self, api: str, data: dict, timeout: int = 20) -> dict:
        data_str = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        params, headers = _build_sign(self.cookies_str, data_str)
        params["api"] = api
        url = f"{_BASE_URL}/{api}/1.0/"
        async with aiohttp.ClientSession() as session:
            async with session.post(
                url,
                params=params,
                data={"data": data_str},
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                try:
                    res_json = await resp.json()
                except Exception:
                    raw_text = await resp.text()
                    return {"success": False, "message": f"接口返回异常（HTTP {resp.status}）: {raw_text[:200]}", "data": None}
        return _parse_mtop_response(res_json)

    async def search(
        self,
        *,
        groupon: bool = True,
        page_number: int = 1,
        page_size: int = 20,
        target_id: str = "",
        need_header: bool = False,
    ) -> dict:
        """查询小刀宝贝列表。groupon=True 已开启，False 未开启。"""
        data: dict[str, Any] = {
            "pageNumber": int(page_number),
            "pageSize": int(page_size),
            "groupon": bool(groupon),
        }
        if need_header:
            data["needHeaderInfo"] = True
        if target_id:
            data["targetId"] = str(target_id)
        try:
            result = await self._call(_GROUPON_SEARCH_API, data)
        except Exception as exc:
            logger.warning(f"【{self.account_id}】2人小刀查询异常: {exc}")
            return {"success": False, "message": f"查询失败: {exc}", "data": None}
        if result.get("success"):
            result["data"] = parse_groupon_items(result.get("data"))
        return result

    async def open(self, item_id: str, price: float) -> dict:
        """开启/修改小刀价。"""
        # round 到分，避免浮点误差（如 0.1+0.2）；字符串序列化与闲鱼返回 grouponPrice 类型一致
        data = {"itemId": str(item_id), "price": str(round(float(price), 2))}
        try:
            return await self._call(_GROUPON_OPEN_API, data)
        except Exception as exc:
            logger.warning(f"【{self.account_id}】2人小刀开启异常: {exc}")
            return {"success": False, "message": f"开启失败: {exc}", "data": None}

    async def close(self, item_id: str) -> dict:
        """关闭小刀。"""
        data = {"itemId": str(item_id)}
        try:
            return await self._call(_GROUPON_CLOSE_API, data)
        except Exception as exc:
            logger.warning(f"【{self.account_id}】2人小刀关闭异常: {exc}")
            return {"success": False, "message": f"关闭失败: {exc}", "data": None}
