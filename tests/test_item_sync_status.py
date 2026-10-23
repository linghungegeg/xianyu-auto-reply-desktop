from __future__ import annotations

import builtins
import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

from common.db import local_sqlite  # noqa: F401 - SQLite primary key compilation
from common.models.xy_account import XYAccount
from common.models.xy_catalog_item import XYCatalogItem
from common.services.item_service import (
    ItemService,
    _DESCRIPTION_BACKFILL_INTERVAL,
)
from common.utils.item_info_manager import ItemInfoManager


def item(item_id, status=0):
    return {"id": item_id, "title": "商品" + item_id, "price_text": "8.88", "category_id": "1", "item_status": status}


class ItemSyncStatusTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as conn:
            await conn.run_sync(lambda c: XYAccount.__table__.create(c))
            await conn.run_sync(lambda c: XYCatalogItem.__table__.create(c))
        self.session = async_sessionmaker(self.engine, expire_on_commit=False)()
        self.account = SimpleNamespace(id=1, owner_id=1, account_id="123", unb="123", cookie="unb=123")
        self.service = ItemService(self.session)
        self.service._get_default_reply_status_batch = AsyncMock(return_value={})
        self.service._get_card_status_batch = AsyncMock(return_value=set())
        original_import = builtins.__import__
        def reject_browser_import(name, *args, **kwargs):
            if any(part in name for part in ("item_sku_backfill", "bitbrowser", "browser_compat", "playwright", "DrissionPage")):
                raise AssertionError(f"商品获取不应导入浏览器模块: {name}")
            return original_import(name, *args, **kwargs)
        self.import_guard = patch("builtins.__import__", side_effect=reject_browser_import)
        self.import_guard.start()

    async def asyncTearDown(self):
        self.import_guard.stop()
        await self.session.close()
        await self.engine.dispose()

    async def rows(self):
        rows = (await self.session.execute(select(XYCatalogItem))).scalars().all()
        return {row.item_id: row for row in rows}

    async def test_protocol_status_filters_without_browser_or_detail_requests(self):
        values = [item("online"), item("deleted", -9), item("sold", 1), item("unknown", None)]
        saved, changed = await self.service.save_fetched_items(self.account, values)
        self.assertEqual((saved, changed), (2, 4))
        records = await self.rows()
        self.assertFalse(records["deleted"].metadata_json["listing_visible"])
        self.assertFalse(records["sold"].metadata_json["listing_visible"])
        visible, total = await self.service.list_items_paginated(1)
        self.assertEqual(total, 2)
        self.assertEqual({r["item_id"] for r in visible}, {"online", "unknown"})
        self.assertTrue(all("listing_status" not in r for r in visible))

    async def test_status_refresh_preserves_configuration_and_recovery(self):
        await self.service.save_fetched_items(self.account, [item("a")])
        record = (await self.rows())["a"]
        record.metadata_json = {**record.metadata_json, "sku_config": {"specs": ["套餐"]}, "description": "自定义描述", "multi_quantity_delivery": True}
        record.ai_prompt = "保留提示词"
        await self.session.commit()
        await self.service.save_fetched_items(self.account, [item("a", -9)])
        self.assertFalse(record.metadata_json["listing_visible"])
        self.assertEqual(json.loads(record.metadata_json["detail"])["item_status"], -9)
        self.assertEqual(record.metadata_json["sku_config"], {"specs": ["套餐"]})
        self.assertEqual(record.ai_prompt, "保留提示词")
        await self.service.save_fetched_items(self.account, [item("a")])
        self.assertTrue(record.metadata_json["listing_visible"])
        self.assertEqual(record.metadata_json["description"], "自定义描述")

    async def test_missing_status_preserves_previous_protocol_state(self):
        await self.service.save_fetched_items(self.account, [item("a", -9)])
        await self.service.save_fetched_items(self.account, [item("a", None)])
        record = (await self.rows())["a"]
        self.assertFalse(record.metadata_json["listing_visible"])
        self.assertEqual(record.metadata_json["item_status"], -9)
        await self.service.save_fetched_items(self.account, [item("a", 0)])
        self.assertTrue(record.metadata_json["listing_visible"])

    async def test_old_browser_labels_removed_on_protocol_sync(self):
        await self.service.save_fetched_items(self.account, [item("a")])
        record = (await self.rows())["a"]
        record.metadata_json = {**record.metadata_json, "listing_status": "审核中", "listing_visible": False}
        await self.session.commit()
        await self.service.save_fetched_items(self.account, [item("a", 0)])
        self.assertNotIn("listing_status", record.metadata_json)
        self.assertTrue(record.metadata_json["listing_visible"])

    async def test_user_edited_detail_is_not_overwritten(self):
        await self.service.save_fetched_items(self.account, [item("custom")])
        record = (await self.rows())["custom"]
        record.metadata_json = {**record.metadata_json, "detail": "用户手写的详情"}
        await self.session.commit()
        await self.service.save_fetched_items(self.account, [item("custom", -9)])
        self.assertEqual(record.metadata_json["detail"], "用户手写的详情")

    async def sync(self, pages, **kwargs):
        manager = SimpleNamespace(get_item_list_info=AsyncMock(side_effect=pages), close=AsyncMock())
        with patch("common.utils.item_info_manager.ItemInfoManager", return_value=manager), patch("common.services.item_service.asyncio.sleep", new=AsyncMock()):
            result = await self.service._fetch_all_items_from_account_impl(self.account, **kwargs)
        return result, manager

    async def test_manual_page_fetch_uses_only_list_protocol(self):
        manager = SimpleNamespace(get_item_list_info=AsyncMock(return_value={
            "success": True, "items": [item("a"), item("b", -9)], "has_more": True,
        }), close=AsyncMock())
        with patch("common.utils.item_info_manager.ItemInfoManager", return_value=manager):
            result = await self.service.fetch_items_page_from_account(self.account)
        manager.get_item_list_info.assert_awaited_once_with(1, 20, myid="123")
        manager.close.assert_awaited_once()
        self.assertEqual([row["id"] for row in result["items"]], ["a"])
        self.assertEqual(result["filtered_count"], 1)
        self.assertTrue(result["has_more"])
        self.assertNotIn("unverified_count", result)

    async def test_scheduled_incremental_sync_uses_only_list_protocol(self):
        await self.service.save_fetched_items(self.account, [item("a"), item("b", -9)])
        result, manager = await self.sync([{
            "success": True, "items": [item("a"), item("b", -9)], "has_more": True,
        }], stop_when_page_all_existing=True)
        self.assertTrue(result["success"])
        self.assertEqual(result["total_count"], 1)
        manager.get_item_list_info.assert_awaited_once()
        self.assertEqual(self.account.cookie, "unb=123")

    async def test_filtered_first_page_does_not_stop_pagination(self):
        pages = [
            {"success": True, "items": [item("deleted", -9)], "has_more": True},
            {"success": True, "items": [item("online")], "has_more": False},
        ]
        result, manager = await self.sync(pages)
        self.assertTrue(result["success"])
        self.assertEqual(result["total_count"], 1)
        self.assertEqual(result["filtered_count"], 1)
        self.assertEqual(manager.get_item_list_info.await_count, 2)

    async def test_complete_snapshot_hides_missing_only_for_current_account(self):
        await self.service.save_fetched_items(self.account, [item("gone"), item("live")])
        other = SimpleNamespace(id=2, owner_id=2, account_id="456")
        await self.service.save_fetched_items(other, [item("other")])
        result, _ = await self.sync([{"success": True, "items": [item("live")], "has_more": False}])
        self.assertTrue(result["success"])
        records = await self.rows()
        self.assertFalse(records["gone"].metadata_json["listing_visible"])
        self.assertTrue(records["other"].metadata_json["listing_visible"])
        self.assertEqual(len(records), 3)

    async def test_partial_or_failed_snapshot_does_not_hide_unseen_items(self):
        await self.service.save_fetched_items(self.account, [item("keep")])
        await self.sync([{"success": True, "items": [item("new")], "has_more": True}], max_pages=1)
        self.assertTrue((await self.rows())["keep"].metadata_json["listing_visible"])
        result, _ = await self.sync([{"success": False, "error": "网络异常"}])
        self.assertFalse(result["success"])
        self.assertTrue((await self.rows())["keep"].metadata_json["listing_visible"])

    async def test_empty_complete_snapshot_hides_old_records_without_deleting(self):
        await self.service.save_fetched_items(self.account, [item("old")])
        result, _ = await self.sync([{"success": True, "items": [], "has_more": False}])
        self.assertTrue(result["success"])
        self.assertFalse((await self.rows())["old"].metadata_json["listing_visible"])

    async def test_unknown_status_is_not_defaulted_to_online(self):
        values = [item("unknown", None)]
        await self.service.save_fetched_items(self.account, values)
        self.assertIsNone(values[0]["_listing_visible"])
        self.assertIsNone((await self.rows())["unknown"].metadata_json["item_status"])

    async def test_list_parser_preserves_official_pagination_and_missing_status(self):
        response = SimpleNamespace(headers={}, json=AsyncMock(return_value={"ret": ["SUCCESS::调用成功"], "data": {
            "cardList": [{"cardData": {"id": "1"}}], "nextPage": True,
        }}))
        request = AsyncMock()
        request.__aenter__.return_value = response
        manager = ItemInfoManager("123", "unb=123", session=SimpleNamespace(post=Mock(return_value=request)))
        result = await manager.get_item_list_info()
        self.assertIsNone(result["items"][0]["item_status"])
        self.assertTrue(result["has_more"])

    async def test_list_parser_extracts_images_from_detail_params(self):
        """列表解析必须把图片解析出来（否则复制到素材库没图）。

        真实结构：图片在 ``detailParams.imageInfos``，且是 **JSON 字符串**
        （不是数组），直接当 list 用会取不到任何图。这条链路一旦断开，
        界面表现为「素材没有图片」，但接口本身仍返回成功、不报错。
        """
        image_infos = json.dumps([
            {"url": "http://img/sub.png", "major": False},
            {"url": "http://img/main.png", "major": True},
        ])
        response = SimpleNamespace(headers={}, json=AsyncMock(return_value={
            "ret": ["SUCCESS::调用成功"],
            "data": {"cardList": [{"cardData": {
                "id": "1",
                "title": "商品",
                "priceInfo": {"price": "10", "preText": "¥"},
                "picInfo": {"picUrl": "http://img/pic.png"},
                "detailParams": {"imageInfos": image_infos},
            }}], "nextPage": False},
        }))
        request = AsyncMock()
        request.__aenter__.return_value = response
        manager = ItemInfoManager("123", "unb=123", session=SimpleNamespace(post=Mock(return_value=request)))

        result = await manager.get_item_list_info()

        self.assertEqual(
            result["items"][0]["images"],
            ["http://img/main.png", "http://img/sub.png"],
            "主图应排在首位，且图片必须被解析出来",
        )


class DescriptionBackfillTests(unittest.IsolatedAsyncioTestCase):
    """描述补抓：限速、时间预算、失败不破坏已同步数据。

    列表接口不返回描述正文，所以同步后会逐个商品查详情接口补描述。
    详情接口是真实闲鱼请求，必须限速且有预算上限，否则会触发风控、
    并把同步拖到超过同步锁的 300 秒持有期。
    """

    async def asyncSetUp(self) -> None:
        self.engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with self.engine.begin() as conn:
            await conn.run_sync(lambda c: XYAccount.__table__.create(c))
            await conn.run_sync(lambda c: XYCatalogItem.__table__.create(c))
        self.session = async_sessionmaker(self.engine, expire_on_commit=False)()
        self.account = SimpleNamespace(id=1, owner_id=1, account_id="123", unb="123", cookie="unb=123")
        self.service = ItemService(self.session)

    async def asyncTearDown(self) -> None:
        await self.session.close()
        await self.engine.dispose()

    async def _seed(self, item_ids: list[str], description: str = "") -> None:
        for item_id in item_ids:
            self.session.add(XYCatalogItem(
                owner_id=1, account_pk=1, item_id=item_id, title="t", price="1",
                is_polished=False,
                metadata_json={"description": description, "detail": "{}"},
                created_at=datetime.now(timezone.utc),
            ))
        await self.session.commit()

    def _fake_context(self, *, captcha_after: int | None = None, desc: str = "真实描述"):
        """构造假的 Electron 上下文，记录每次详情请求的时间。"""
        calls: list[float] = []

        async def read_item_detail(account_id, item_id, timeout=None, show=None):
            calls.append(__import__("time").monotonic())
            if captcha_after is not None and len(calls) > captcha_after:
                return {"captcha": True}
            return {"responses": [{"body": json.dumps({
                "data": {"itemDO": {"itemId": item_id, "itemTextDTO": {"desc": desc}}}
            })}]}

        return SimpleNamespace(available=True, read_item_detail=read_item_detail), calls

    async def test_missing_description_selection(self) -> None:
        """只挑描述为空的商品，已有描述的不重复请求详情。"""
        await self._seed(["has-desc"], description="已有描述")
        await self._seed(["no-desc"])

        missing = await self.service._list_items_missing_description(
            self.account, ["has-desc", "no-desc"]
        )
        self.assertEqual(missing, ["no-desc"])

    async def test_blank_description_counts_as_missing(self) -> None:
        await self._seed(["blank"], description="   ")
        missing = await self.service._list_items_missing_description(self.account, ["blank"])
        self.assertEqual(missing, ["blank"])

    async def test_backfill_writes_description_and_is_rate_limited(self) -> None:
        """写入描述，且相邻两次请求之间有限速间隔。"""
        await self._seed(["a", "b", "c"])
        context, calls = self._fake_context()
        with patch("common.services.electron_account_context.get_electron_account_context",
                   return_value=context):
            filled = await self.service._backfill_descriptions(self.account, ["a", "b", "c"])

        self.assertEqual(filled, 3)
        self.assertEqual(len(calls), 3)
        gaps = [calls[i + 1] - calls[i] for i in range(len(calls) - 1)]
        for gap in gaps:
            self.assertGreaterEqual(
                gap, _DESCRIPTION_BACKFILL_INTERVAL * 0.9,
                "相邻详情请求间隔过小，会触发风控",
            )

    async def test_backfill_stops_on_captcha(self) -> None:
        """遇到验证码立即停止，不再继续请求（继续只会加重风控）。"""
        await self._seed(["a", "b", "c", "d"])
        context, calls = self._fake_context(captcha_after=1)
        with patch("common.services.electron_account_context.get_electron_account_context",
                   return_value=context):
            filled = await self.service._backfill_descriptions(self.account, ["a", "b", "c", "d"])

        self.assertEqual(filled, 1)
        self.assertEqual(len(calls), 2, "被验证码拦截后不应继续请求后续商品")

    async def test_backfill_respects_time_budget(self) -> None:
        """超出时间预算即停止，避免把同步拖过同步锁的持有期。"""
        await self._seed(["a", "b", "c"])
        context, calls = self._fake_context()
        with patch("common.services.electron_account_context.get_electron_account_context",
                   return_value=context), \
             patch("common.services.item_service._DESCRIPTION_BACKFILL_BUDGET", 0.0):
            filled = await self.service._backfill_descriptions(self.account, ["a", "b", "c"])

        self.assertEqual(filled, 0)
        self.assertEqual(len(calls), 0, "预算为 0 时不应发出任何详情请求")

    async def test_backfill_skips_when_context_unavailable(self) -> None:
        """内置浏览器不可用时静默跳过，不抛异常、不改数据。"""
        await self._seed(["a"])
        context = SimpleNamespace(available=False)
        with patch("common.services.electron_account_context.get_electron_account_context",
                   return_value=context):
            filled = await self.service._backfill_descriptions(self.account, ["a"])

        self.assertEqual(filled, 0)
        row = (await self.session.execute(select(XYCatalogItem))).scalars().one()
        self.assertEqual((row.metadata_json or {}).get("description"), "")

    async def test_backfill_failure_does_not_break_sync_data(self) -> None:
        """单商品详情请求抛异常时跳过它，其它商品仍照常补，已同步字段不被破坏。"""
        await self._seed(["ok", "boom"])

        calls: list[str] = []

        async def read_item_detail(account_id, item_id, timeout=None, show=None):
            calls.append(item_id)
            if item_id == "boom":
                raise RuntimeError("bridge unavailable")
            return {"responses": [{"body": json.dumps({
                "data": {"itemDO": {"itemId": item_id, "itemTextDTO": {"desc": "好描述"}}}
            })}]}

        context = SimpleNamespace(available=True, read_item_detail=read_item_detail)
        with patch("common.services.electron_account_context.get_electron_account_context",
                   return_value=context):
            filled = await self.service._backfill_descriptions(self.account, ["ok", "boom"])

        self.assertEqual(filled, 1)
        self.assertEqual(calls, ["ok", "boom"])

        rows = {r.item_id: r for r in (await self.session.execute(select(XYCatalogItem))).scalars().all()}
        self.assertEqual((rows["ok"].metadata_json or {}).get("description"), "好描述")
        self.assertEqual((rows["boom"].metadata_json or {}).get("description"), "")
        self.assertEqual(rows["boom"].title, "t")


if __name__ == "__main__":
    unittest.main()
