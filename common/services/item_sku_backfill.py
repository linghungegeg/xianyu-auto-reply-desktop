# -*- coding: utf-8 -*-
"""商品 SKU 组合回填服务。

闲鱼列表接口不带 SKU，只有商品详情接口（mtop.taobao.idle.pc.detail）返回
skuList/idleItemSkuList。本地客户端模式通过 Electron 账号浏览器上下文读取该响应，
其他模式沿用 BitBrowser；解析成素材同款 sku_config 结构并写回商品表 metadata。

实测详情响应结构：
data.itemDO.skuList = [
  {"propertyList": [{"propertyText": "套餐", "valueText": "源码", "propertyId": -1, ...}],
   "price": 100,              # 单位：分（100 = ¥1）
   "features": {"idleOriginalQuantity": "999"}},
  ...
]
data.itemDO.idleItemSkuList = [ {"propertyList": [...], "price": 100, "quantity": 999}, ... ]
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any, Dict, List, Optional

from loguru import logger
from sqlalchemy import select

from common.models.xy_account import XYAccount
from common.utils.local_client_paths import is_explicit_local_client_mode


class ItemSkuBackfillError(RuntimeError):
    """回填失败（可向上层展示具体原因）。"""


def parse_sku_config_from_detail(body: Any) -> Optional[dict]:
    """从详情接口响应体解析 sku_config（与素材库同构）。

    Returns:
        {"specs": [{"name", "values": [{"name"}]}], "skus": [{"specs", "price", "stock"}]} 或 None
    """
    if not isinstance(body, dict):
        return None
    item_do = ((body.get("data") or {}).get("itemDO")) or {}
    if not isinstance(item_do, dict):
        return None
    sku_list = item_do.get("skuList") or item_do.get("idleItemSkuList") or []
    if not isinstance(sku_list, list) or not sku_list:
        return None

    # 第一遍：收集规格组（propertyId → 名称/值）
    spec_order: List[int] = []
    spec_names: Dict[int, str] = {}
    spec_values: Dict[int, List[str]] = {}
    seen_values: Dict[int, set] = {}
    rows: List[dict] = []

    for sku in sku_list:
        if not isinstance(sku, dict):
            continue
        props = sku.get("propertyList") or []
        if not isinstance(props, list) or not props:
            continue
        combo: List[str] = []
        for prop in props:
            if not isinstance(prop, dict):
                continue
            name = str(prop.get("propertyText") or "").strip()
            value = str(prop.get("valueText") or prop.get("actualValueText") or "").strip()
            pid = prop.get("propertyId")
            if pid is None:
                continue
            if not name and not value:
                continue
            # 自定义类型（propertyId=-1）与预设类型的名称都取 propertyText
            if pid not in spec_names:
                spec_names[pid] = name
                spec_order.append(pid)
                spec_values[pid] = []
                seen_values[pid] = set()
            if value and value not in seen_values[pid]:
                seen_values[pid].add(value)
                spec_values[pid].append(value)
            combo.append(value)

        if not combo:
            continue
        raw_price = sku.get("price")
        try:
            price_yuan = float(raw_price) / 100.0  # 详情接口 price 单位为分
        except (TypeError, ValueError):
            price_yuan = 0.0
        stock = sku.get("quantity")
        if stock is None:
            try:
                stock = int(float(sku.get("features", {}).get("idleOriginalQuantity") or 0))
            except (TypeError, ValueError):
                stock = 0
        else:
            try:
                stock = int(float(stock))
            except (TypeError, ValueError):
                stock = 0
        rows.append({"specs": combo, "price": price_yuan, "stock": max(0, stock)})

    if not spec_order:
        return None

    specs = [
        {"name": spec_names[pid] or f"规格{idx + 1}", "values": [{"name": v} for v in spec_values[pid]]}
        for idx, pid in enumerate(spec_order)
        if spec_values[pid]
    ]
    specs = [s for s in specs if s["name"] and s["values"]]
    if not specs:
        return None

    return {"specs": specs, "skus": rows}


class ItemSkuBackfillService:
    """逐商品拉详情回填 SKU（串行 + 限速，独立于发布器）。"""

    _serial_lock = threading.Lock()
    _min_interval = 3.0  # 每商品最小间隔（风控限速）
    _last_fetch_at = 0.0

    def __init__(self):
        self._browser = None
        self._page = None
        self._session = None

    # ---------- 浏览器会话 ----------

    def _ensure_browser(self, account: XYAccount) -> Any:
        """连接内置 Electron 浏览器，挑出该账号的闲鱼页。

        本地客户端统一使用内置浏览器（按 ``persist:<account_id>`` 分区隔离），
        不再有 BitBrowser 专用窗口。
        """
        from common.utils.browser_client import connect_builtin_sync

        if self._browser is not None:
            return self._page

        account_id = getattr(account, "account_id", "") or ""
        if not account_id:
            raise ItemSkuBackfillError("账号信息缺失，无法定位账号页面")
        session = connect_builtin_sync()
        if session is None:
            raise ItemSkuBackfillError("未接入内置浏览器，请确认客户端已启动")
        browser = session.browser
        context = browser.contexts[0] if browser.contexts else None
        if context is None:
            raise ItemSkuBackfillError("内置浏览器未提供可用上下文")
        page = session.ensure_account_page(account_id)
        if page is None:
            raise ItemSkuBackfillError("未能取得账号页（账号窗口打开失败）")
        self._browser = browser
        self._page = page
        logger.info(f"【SKU回填】账号 {account_id} 已接入内置浏览器")
        return self._page

    def close(self) -> None:
        try:
            if self._browser is not None:
                self._browser.close()
        except Exception:
            pass
        self._browser = None
        self._page = None

    # ---------- 回填 ----------

    def fetch_sku_config(
        self, account: XYAccount, item_id: str, timeout: float = 20.0
    ) -> tuple[Optional[dict], bool]:
        """打开商品详情页抓 SKU（同步阻塞，调用方应放入线程池）。

        返回 (sku_config 或 None, 是否被风控需要人工过码)。
        详情接口被风控（punish/滑块）时返回 (None, True)，由用户人工在
        BitBrowser 窗口完成验证后再次回填即可采集。
        """
        with self._serial_lock:
            # 限速
            wait = self._min_interval - (time.time() - self._last_fetch_at)
            if wait > 0:
                time.sleep(wait)

            page = self._ensure_browser(account)
            self._inject_cookies(page, account)

            captured, captcha_url = self._open_detail_and_collect(page, item_id, timeout)
            for body in captured:
                sku_config = parse_sku_config_from_detail(body)
                if sku_config and sku_config.get("skus"):
                    self._last_fetch_at = time.time()
                    return sku_config, False
            if captcha_url:
                logger.warning(
                    f"【SKU回填】商品 {item_id} 详情被风控（需要滑块验证），"
                    "请在内置浏览器窗口人工完成验证后再次回填"
                )
            self._last_fetch_at = time.time()
            return None, bool(captcha_url)

    def fetch_sku_config_from_electron(
        self, account: XYAccount, item_id: str, timeout: float = 20.0
    ) -> tuple[Optional[dict], bool]:
        """从 Electron 账号浏览器桥接读取详情响应，不接触账号 Cookie。"""
        with self._serial_lock:
            wait = self._min_interval - (time.time() - self._last_fetch_at)
            if wait > 0:
                time.sleep(wait)

            account_id = str(getattr(account, "account_id", "") or "").strip()
            if not account_id:
                raise ItemSkuBackfillError("账号信息缺失，无法定位 Electron 账号浏览器")

            from common.services.electron_account_context import get_electron_account_context

            payload = asyncio.run(
                get_electron_account_context().read_item_detail(
                    account_id,
                    str(item_id),
                    timeout=timeout,
                    show=True,
                )
            )
            if not isinstance(payload, dict):
                raise ItemSkuBackfillError("Electron 账号浏览器返回格式无效")

            if payload.get("captcha"):
                self._last_fetch_at = time.time()
                logger.warning(
                    f"【SKU回填】商品 {item_id} 详情被 Electron 账号浏览器风控，"
                    "需要人工完成验证后再次回填"
                )
                return None, True

            responses = payload.get("responses")
            if payload.get("detail_response_errors"):
                raise ItemSkuBackfillError("Electron 账号浏览器读取商品详情响应失败")
            if payload.get("detail_response_captured") is not True or not isinstance(responses, list) or not responses:
                raise ItemSkuBackfillError("Electron 账号浏览器未捕获商品详情响应")

            valid_detail_response = False
            for response in responses:
                if not isinstance(response, dict):
                    continue
                body = response.get("body")
                if isinstance(body, str):
                    try:
                        body = json.loads(body)
                    except (TypeError, ValueError):
                        continue
                item_do = ((body.get("data") or {}).get("itemDO")) if isinstance(body, dict) else None
                if not isinstance(item_do, dict):
                    continue
                valid_detail_response = True
                sku_config = parse_sku_config_from_detail(body)
                if sku_config and sku_config.get("skus"):
                    self._last_fetch_at = time.time()
                    return sku_config, False

            if not valid_detail_response:
                raise ItemSkuBackfillError("Electron 账号浏览器详情响应缺少 itemDO")
            self._last_fetch_at = time.time()
            return None, False

    def _inject_cookies(self, page: Any, account: XYAccount) -> None:
        """把账号 Cookie 注入绑定窗口（窗口可能无登录态或登录态已过期）。

        关键：不清除窗口已有 Cookie、不覆盖窗口已有字段——人工在窗口过码后
        产生的新 x5sec 等凭证保留在窗口里，只补充窗口缺失的库字段。
        历史事故：每次 clear 后注入旧 Cookie，把用户刚过码的新凭证冲掉，
        导致永远重复风控。
        """
        try:
            ctx = getattr(page, "context", None)
            if ctx is not None and hasattr(ctx, "cookies") and hasattr(ctx, "add_cookies"):
                cookie_str = getattr(account, "cookie", "") or ""
                if cookie_str:
                    from common.utils.cookie_refresh import cookie_dict_to_playwright_payloads
                    from common.utils.xianyu_utils import trans_cookies

                    cookie_dict = trans_cookies(cookie_str)
                    payloads = cookie_dict_to_playwright_payloads(
                        {k: v for k, v in cookie_dict.items() if v},
                        [".goofish.com", ".taobao.com"],
                    )
                    # 窗口已有字段保留窗口值（人工过码新凭证），只补缺失字段
                    window_keys = set()
                    try:
                        for c in ctx.cookies():
                            window_keys.add((c.get("name"), c.get("domain")))
                    except Exception:
                        pass
                    to_add = [
                        p for p in payloads
                        if (p.get("name"), p.get("domain")) not in window_keys
                    ]
                    if to_add:
                        ctx.add_cookies(to_add)
                    logger.info(
                        f"【SKU回填】账号 {getattr(account, 'account_id', '')} "
                        f"补充注入 {len(to_add)} 个Cookie（窗口已有 {len(window_keys)} 个字段保留窗口值）"
                    )
        except Exception as exc:
            logger.warning(f"【SKU回填】注入Cookie失败: {exc}")

    def _open_detail_and_collect(
        self, page: Any, item_id: str, timeout: float
    ) -> tuple[List[dict], Optional[str]]:
        """打开商品详情页，收集 detail 接口响应；返回 (响应列表, 风控 punish URL 或 None)。"""
        captured: List[dict] = []
        captcha_urls: List[str] = []
        lock = threading.Lock()

        def on_resp(resp):
            try:
                if "idle.pc.detail" not in resp.url and "idle.item.detail" not in resp.url:
                    return
                body = resp.json()
                with lock:
                    captured.append(body)
                    ret = body.get("ret") or []
                    ret_str = str(ret)
                    data = body.get("data") or {}
                    punish = data.get("url") if isinstance(data, dict) else None
                    if ("FAIL_SYS" in ret_str) and punish and "punish" in str(punish):
                        captcha_urls.append(str(punish))
            except Exception:
                pass

        page.on("response", on_resp)
        try:
            page.goto(f"https://www.goofish.com/item?id={item_id}", wait_until="domcontentloaded", timeout=30000)
        except Exception as exc:
            logger.warning(f"【SKU回填】打开商品详情页异常: {item_id}: {exc}")
        deadline = time.time() + timeout
        while time.time() < deadline:
            with lock:
                bodies = list(captured)
                punish_url = captcha_urls[0] if captcha_urls else None
            for body in bodies:
                sku_config = parse_sku_config_from_detail(body)
                if sku_config and sku_config.get("skus"):
                    return bodies, None
            if punish_url and not bodies:
                time.sleep(0.5)
                continue
            time.sleep(0.5)
        with lock:
            bodies = list(captured)
            punish_url = captcha_urls[0] if captcha_urls else None
        return bodies, punish_url

    async def backfill_items(self, account: XYAccount, item_ids: List[str]) -> Dict[str, dict]:
        """批量回填并写库。返回 {item_id: {"ok": bool, "sku_config": dict|None, "error": str, "captcha": bool}}

        - 已确认无 SKU 的商品（metadata.sku_no_config）直接跳过，不重复采集；
        - 被风控的商品返回 captcha=True，供上层提示人工过码，不缓存（过码后重采）。
        """
        from sqlalchemy.orm.attributes import flag_modified
        from common.db.session import async_session_maker
        from common.models.xy_catalog_item import XYCatalogItem
        from common.services.item_service import ItemService

        results: Dict[str, dict] = {}
        loop = asyncio.get_running_loop()

        # 过滤：已确认无 SKU 的商品直接跳过
        pending_ids: List[str] = []
        async with async_session_maker() as session:
            stmt = select(XYCatalogItem).where(
                XYCatalogItem.owner_id == account.owner_id,
                XYCatalogItem.account_pk == account.id,
                XYCatalogItem.item_id.in_([str(i) for i in item_ids]),
            )
            items = {i.item_id: i for i in (await session.execute(stmt)).scalars().all()}
        for item_id in item_ids:
            item = items.get(str(item_id))
            if item is not None and (item.metadata_json or {}).get("sku_no_config"):
                results[str(item_id)] = {"ok": True, "sku_config": None, "error": "商品无SKU组合（已缓存，跳过）", "captcha": False}
            else:
                pending_ids.append(str(item_id))

        fetcher = (
            self.fetch_sku_config_from_electron
            if is_explicit_local_client_mode()
            else self.fetch_sku_config
        )
        for item_id in pending_ids:
            try:
                sku_config, is_captcha = await loop.run_in_executor(
                    None, fetcher, account, item_id
                )
                if is_captcha:
                    results[item_id] = {"ok": False, "sku_config": None, "error": "风控需要人工过码", "captcha": True}
                    continue
                if sku_config is None:
                    # 详情正常但没有 SKU：写缓存标记，下次跳过
                    try:
                        async with async_session_maker() as session:
                            item = items.get(str(item_id))
                            if item is None:
                                item = (await session.execute(
                                    select(XYCatalogItem).where(
                                        XYCatalogItem.owner_id == account.owner_id,
                                        XYCatalogItem.account_pk == account.id,
                                        XYCatalogItem.item_id == str(item_id),
                                    )
                                )).scalars().first()
                            if item is not None:
                                metadata = item.metadata_json or {}
                                metadata["sku_no_config"] = True
                                item.metadata_json = metadata
                                flag_modified(item, "metadata_json")
                                await session.commit()
                    except Exception as exc:
                        logger.warning(f"【SKU回填】写无SKU缓存失败 {item_id}: {exc}")
                    results[item_id] = {"ok": True, "sku_config": None, "error": "商品无SKU组合（已缓存，跳过）", "captcha": False}
                    continue
                saved = False
                try:
                    async with async_session_maker() as session:
                        saved = await ItemService(session).save_item_sku_config(
                            account=account, item_id=item_id, sku_config=sku_config
                        )
                except Exception as exc:
                    logger.warning(f"【SKU回填】写库失败 {item_id}: {exc}")
                results[item_id] = {"ok": bool(saved), "sku_config": sku_config if saved else None,
                                    "error": "" if saved else "写入商品表失败", "captcha": False}
            except Exception as exc:
                results[item_id] = {"ok": False, "sku_config": None, "error": str(exc)[:200], "captcha": False}
        return results


_backfill_service: Optional[ItemSkuBackfillService] = None


def get_sku_backfill_service() -> ItemSkuBackfillService:
    global _backfill_service
    if _backfill_service is None:
        _backfill_service = ItemSkuBackfillService()
    return _backfill_service
