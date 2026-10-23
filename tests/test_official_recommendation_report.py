"""官方推荐：上报转换、鉴权与接线位置的测试。

覆盖三个易错点：
1. 上报数据转换（图片只保留字符串 URL、字段名映射）
2. 「来源账号自动上架 / 指定商品需审核」的判定规则
3. 上报的**鉴权凭证**与**接线位置**（漏了任一项上报就是静默失效）

第 3 项来自真实缺陷复检：
- 云端 `/report` 需要鉴权，最初客户端不带任何凭证 → 实测 401，功能完全不可用。
- 上报最初只挂在「批量发布」上，单品/定时/飞书指令发布都不会上报。
"""
from __future__ import annotations

import asyncio
import json
import logging
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from common.services.official_recommendation_report import (
    build_report_items,
    load_client_identity,
    report_account_items_to_cloud,
    report_items_to_cloud,
)

_REPO_ROOT = Path(__file__).resolve().parents[1]


def read_source(relative_path: str) -> str:
    return (_REPO_ROOT / relative_path).read_text(encoding="utf-8")


class BuildReportItemsTests(unittest.TestCase):
    """本地商品记录 -> 云端上报格式。"""

    def test_maps_local_fields_to_cloud_format(self) -> None:
        """本地字段名带 item_ 前缀，云端用不带前缀的名字。"""
        items = build_report_items("2297263553", [{
            "item_id": "1075",
            "title": "标题",
            "item_price": "¥9.90",
            "item_description": "描述",
            "item_category": "50025461",
            "images": ["http://img/a.png"],
        }])
        self.assertEqual(len(items), 1)
        row = items[0]
        self.assertEqual(row["item_id"], "1075")
        self.assertEqual(row["title"], "标题")
        self.assertEqual(row["price"], "¥9.90")
        self.assertEqual(row["description"], "描述")
        self.assertEqual(row["category"], "50025461")
        self.assertEqual(row["images"], ["http://img/a.png"])
        self.assertEqual(row["account_id"], "2297263553")

    def test_filters_non_string_images(self) -> None:
        """图片列表里的非字符串项要被剔除。

        库里 images 可能是历史脏数据（数字/None/嵌套对象），原样上报会让
        云端 JSON 里混入非法值，客户端 <img src> 直接报错。
        """
        items = build_report_items("acc", [{
            "item_id": "1",
            "images": ["http://ok.png", 123, None, {"url": "http://nested.png"}, "", "  "],
        }])
        self.assertEqual(items[0]["images"], ["http://ok.png"])

    def test_non_list_images_becomes_empty(self) -> None:
        for bad in (None, "http://single.png", 123, {}):
            items = build_report_items("acc", [{"item_id": "1", "images": bad}])
            self.assertEqual(items[0]["images"], [], f"images={bad!r} 应归一为空列表")

    def test_skips_items_without_id(self) -> None:
        """没有 item_id 的记录不能上报（云端以 item_id 为唯一键）。"""
        items = build_report_items("acc", [
            {"title": "无ID"},
            {"item_id": "", "title": "空ID"},
            {"item_id": "  ", "title": "空白ID"},
            {"item_id": "ok", "title": "有ID"},
        ])
        self.assertEqual([i["item_id"] for i in items], ["ok"])

    def test_falls_back_to_id_field(self) -> None:
        """列表接口用 id，序列化后用 item_id；两者都要认。"""
        items = build_report_items("acc", [{"id": "999", "title": "t"}])
        self.assertEqual(items[0]["item_id"], "999")

    def test_title_truncated_to_200(self) -> None:
        """云端 title 列是 VARCHAR(200)，超长会插入失败。"""
        items = build_report_items("acc", [{"item_id": "1", "title": "x" * 500}])
        self.assertEqual(len(items[0]["title"]), 200)


class SourceAccountStatusRuleTests(unittest.TestCase):
    """状态判定：来源账号自动上架，指定商品需审核。

    这里复刻云端 report_items 的判定逻辑，钉住两条路径的差异。
    """

    def _decide(self, account_id: str, source_map: dict[str, list[int]], rec_id: int):
        """返回 (status, source_type)。"""
        auto = bool(account_id and account_id in source_map and rec_id in source_map[account_id])
        return ("approved", "account") if auto else ("pending", "item")

    def test_source_account_item_auto_approved(self) -> None:
        status, source_type = self._decide("2297263553", {"2297263553": [1]}, 1)
        self.assertEqual((status, source_type), ("approved", "account"))

    def test_other_account_item_needs_review(self) -> None:
        status, source_type = self._decide("999999", {"2297263553": [1]}, 1)
        self.assertEqual((status, source_type), ("pending", "item"))

    def test_same_account_different_position_not_auto(self) -> None:
        """账号只配在推荐位1，上报到推荐位2时不应自动上架。"""
        status, _ = self._decide("2297263553", {"2297263553": [1]}, 2)
        self.assertEqual(status, "pending")

    def test_empty_account_not_auto(self) -> None:
        """没带 account_id 的上报（如手动添加的商品）不能自动上架。"""
        status, _ = self._decide("", {"": [1]}, 1)
        self.assertEqual(status, "pending")


class _FakeResponse:
    def __init__(self, status_code: int = 200, payload: dict | None = None) -> None:
        self.status_code = status_code
        self._payload = payload if payload is not None else {"success": True, "message": "ok"}
        self.text = json.dumps(self._payload, ensure_ascii=False)

    def json(self) -> dict:
        return self._payload


class _FakeClient:
    """记录调用参数的 httpx.AsyncClient 替身。"""

    def __init__(self, response: _FakeResponse) -> None:
        self.response = response
        self.posts: list[dict] = []

    async def __aenter__(self) -> "_FakeClient":
        return self

    async def __aexit__(self, *_exc) -> bool:
        return False

    async def post(self, url, json=None, headers=None):  # noqa: A002 - 对齐 httpx 形参名
        self.posts.append({"url": url, "json": json, "headers": headers})
        return self.response


class ReportAuthTests(unittest.TestCase):
    """上报必须携带云端可校验的凭证。

    真实缺陷：云端 `/report` 需要鉴权（实测未带凭证返回 401），而最初实现
    既不传 token 也不传本机身份 → 上报永远失败且只记一条 warning，功能静默失效。
    """

    def test_sends_card_and_machine_id(self) -> None:
        client = _FakeClient(_FakeResponse())
        with patch("httpx.AsyncClient", return_value=client):
            result = asyncio.run(
                report_items_to_cloud(
                    "2297263553",
                    [{"item_id": "1", "title": "t"}],
                    identity={"card_code": "C-AAAA-BBBB-CCCC", "machine_id": "A" * 32},
                )
            )
        self.assertTrue(result.get("success"))
        self.assertEqual(len(client.posts), 1)
        body = client.posts[0]["json"]
        self.assertEqual(body["card_code"], "C-AAAA-BBBB-CCCC")
        self.assertEqual(body["machine_id"], "A" * 32)
        self.assertIn("items", body)

    def test_skips_when_no_identity(self) -> None:
        """未激活（读不到本机身份）时不应发请求——否则只会拿到 401。"""
        client = _FakeClient(_FakeResponse())
        with patch("httpx.AsyncClient", return_value=client), patch(
            "common.services.official_recommendation_report.load_client_identity",
            return_value=None,
        ):
            result = asyncio.run(report_items_to_cloud("acc", [{"item_id": "1"}]))
        self.assertFalse(result.get("success"))
        self.assertEqual(client.posts, [])

    def test_load_client_identity_returns_none_when_not_activated(self) -> None:
        with patch("launcher.activation.get_local_license_identity", return_value=None), patch(
            "launcher.hardware_id.generate_machine_id", return_value="A" * 32
        ):
            self.assertIsNone(load_client_identity())

    def test_load_client_identity_normalizes_and_validates(self) -> None:
        with patch(
            "launcher.activation.get_local_license_identity",
            return_value={"card_code": " c-aaaa-bbbb-cccc ", "machine_id": " aaaa "},
        ), patch("launcher.hardware_id.generate_machine_id", return_value="A" * 32):
            identity = load_client_identity()
        self.assertEqual(identity, {"card_code": "C-AAAA-BBBB-CCCC", "machine_id": "AAAA"})

    def test_load_client_identity_swallows_import_errors(self) -> None:
        """非打包环境（没有 launcher）不能让上报把发布流程带崩。"""
        with patch(
            "launcher.activation.get_local_license_identity",
            side_effect=ImportError("no launcher"),
        ):
            self.assertIsNone(load_client_identity())


class ReportWiringTests(unittest.TestCase):
    """上报必须挂在**所有**发布路径上。

    真实缺陷：最初只挂在 backend-web 的批量发布里，于是单品发布、定时发布、
    飞书指令发布都不会上报——「发布成功就进官方推荐」在这些路径上是空的。
    """

    def test_common_publish_sync_reports(self) -> None:
        """common 的同步函数覆盖单品/定时/飞书指令发布。"""
        source = read_source("common/services/publish_execution_service.py")
        self.assertIn("report_account_items_to_cloud", source)
        # 必须在同步成功分支里（同步失败时商品数据没刷新，上报没意义）
        success_block = source.split('if sync_status == "success":', 1)[1].split("else:", 1)[0]
        self.assertIn("report_account_items_to_cloud", success_block)

    def test_promotion_publish_sync_reports(self) -> None:
        """推广发布有自己的同步函数（按标题过滤），必须单独挂。"""
        source = read_source("common/services/promotion_publish_execution_service.py")
        success_block = source.split('if sync_status == "success":', 1)[1].split("else:", 1)[0]
        self.assertIn("report_account_items_to_cloud", success_block)

    def test_backend_batch_publish_reports(self) -> None:
        """批量发布路径经 backend-web 的同步包装函数上报。"""
        source = read_source("backend-web/app/services/publish_execution_service.py")
        self.assertIn("_report_items_to_official_recommendation", source)
        self.assertIn("report_account_items_to_cloud", source)

    def test_report_uses_shared_helper_not_duplicated(self) -> None:
        """四条路径共用一个实现，避免各写一份而漏字段。"""
        helper = read_source("common/services/official_recommendation_report.py")
        self.assertIn("async def report_account_items_to_cloud", helper)
        self.assertIn("XYCatalogItem", helper)
        # 各发布路径只调用共享助手，不自己查商品表——否则改字段要改多处
        for path in (
            "backend-web/app/services/publish_execution_service.py",
            "common/services/publish_execution_service.py",
            "common/services/promotion_publish_execution_service.py",
        ):
            source = read_source(path)
            self.assertNotIn(
                "XYCatalogItem",
                source,
                f"{path} 不应自己查商品表，应调用 report_account_items_to_cloud",
            )


class ReportAccountItemsTests(unittest.TestCase):
    """共享助手：查库 -> 组装 -> 上报。"""

    def test_returns_false_without_rows(self) -> None:
        class _Result:
            def scalars(self):
                return self

            def all(self):
                return []

        session = AsyncMock()
        session.execute = AsyncMock(return_value=_Result())
        account = type("A", (), {"id": 1, "account_id": "acc"})()
        result = asyncio.run(report_account_items_to_cloud(session, account))
        self.assertFalse(result.get("success"))

    def test_swallows_errors(self) -> None:
        """上报异常不能冒泡到发布流程。"""
        session = AsyncMock()
        session.execute = AsyncMock(side_effect=RuntimeError("db down"))
        account = type("A", (), {"id": 1, "account_id": "acc"})()
        result = asyncio.run(report_account_items_to_cloud(session, account))
        self.assertFalse(result.get("success"))
        self.assertIn("db down", result.get("message", ""))

    def test_maps_row_fields_into_payload(self) -> None:
        row = type("Row", (), {
            "item_id": "1075",
            "title": "标题",
            "price": "¥9.90",
            "metadata_json": {"description": "描述", "images": ["http://img/a.png"], "category": "50025461"},
        })()

        class _Result:
            def scalars(self):
                return self

            def all(self):
                return [row]

        session = AsyncMock()
        session.execute = AsyncMock(return_value=_Result())
        account = type("A", (), {"id": 1, "account_id": "2297263553"})()

        captured: dict = {}

        async def _fake_report(account_id, items, **_kw):
            captured["account_id"] = account_id
            captured["items"] = items
            return {"success": True}

        with patch(
            "common.services.official_recommendation_report.report_items_to_cloud",
            side_effect=_fake_report,
        ):
            asyncio.run(report_account_items_to_cloud(session, account))

        self.assertEqual(captured["account_id"], "2297263553")
        item = captured["items"][0]
        self.assertEqual(item["item_id"], "1075")
        self.assertEqual(item["price"], "¥9.90")
        self.assertEqual(item["description"], "描述")
        self.assertEqual(item["images"], ["http://img/a.png"])
        self.assertEqual(item["category"], "50025461")


class ListedOnlyAndFilterTests(unittest.TestCase):
    """只上报在售商品 / 只上报指定商品。

    为什么需要：
    - 已下架商品进推荐位会让用户点开发现买不到，必须过滤；
    - 「获取商品」要上报本次抓到的商品，而不是每次全量重报。
    """

    @staticmethod
    def _session_for(rows):
        class _Result:
            def scalars(self):
                return self

            def all(self):
                return rows

        session = AsyncMock()
        session.execute = AsyncMock(return_value=_Result())
        return session

    @staticmethod
    def _row(item_id, *, visible=None, title="标题"):
        metadata = {"description": "描述", "images": []}
        if visible is not None:
            metadata["listing_visible"] = visible
        return type("Row", (), {
            "item_id": item_id,
            "title": title,
            "price": "¥1",
            "metadata_json": metadata,
        })()

    def _run(self, rows, **kwargs):
        session = self._session_for(rows)
        account = type("A", (), {"id": 1, "account_id": "acc"})()
        captured: dict = {}

        async def _fake_report(account_id, items, **_kw):
            captured["items"] = items
            return {"success": True}

        with patch(
            "common.services.official_recommendation_report.report_items_to_cloud",
            side_effect=_fake_report,
        ):
            result = asyncio.run(
                report_account_items_to_cloud(session, account, **kwargs)
            )
        return result, captured

    def test_skips_offline_items(self) -> None:
        """listing_visible=False（已下架）不上报。"""
        rows = [self._row("on-sale", visible=True), self._row("off-sale", visible=False)]
        result, captured = self._run(rows)
        self.assertTrue(result.get("success"))
        self.assertEqual([i["item_id"] for i in captured["items"]], ["on-sale"])

    def test_missing_listing_visible_counts_as_on_sale(self) -> None:
        """没有 listing_visible 字段时视为在售（旧数据/未同步过下架状态）。"""
        rows = [self._row("legacy", visible=None)]
        _, captured = self._run(rows)
        self.assertEqual([i["item_id"] for i in captured["items"]], ["legacy"])

    def test_all_offline_skips_report_entirely(self) -> None:
        """全部下架时不发请求（否则会上报空列表）。"""
        rows = [self._row("a", visible=False), self._row("b", visible=False)]
        result, captured = self._run(rows)
        self.assertFalse(result.get("success"))
        self.assertEqual(captured, {})
        self.assertIn("在售", result.get("message", ""))

    def test_can_include_offline_when_disabled(self) -> None:
        """listed_only=False 时不过滤（保留给需要全量的调用方）。"""
        rows = [self._row("off", visible=False)]
        _, captured = self._run(rows, listed_only=False)
        self.assertEqual([i["item_id"] for i in captured["items"]], ["off"])


class FetchItemsReportsTests(unittest.TestCase):
    """「获取商品」必须把本次抓到的商品上报云端。

    真实缺口：上报原先只挂在发布路径上，用户只点「获取商品」时
    推荐位永远为空——与「我同步了商品，推荐位就该有内容」的直觉不符。
    """

    @staticmethod
    def _helper_module():
        """把 items.py 里的上报助手单独抽出来执行，避免导入整个 app 包。"""
        import sys
        import textwrap

        source = read_source("backend-web/app/api/routes/items.py")
        start = source.index("async def _report_fetched_items_to_cloud")
        end = source.index("@items_router.post", start)
        block = textwrap.dedent(source[start:end])

        captured: dict = {}

        async def _fake_report(session, account, **kwargs):
            captured["session"] = session
            captured["kwargs"] = kwargs
            return {"success": True}

        # 被测代码在函数体内 `from common.services.official_recommendation_report
        # import report_account_items_to_cloud`，所以直接替换该模块的该属性。
        import common.services.official_recommendation_report as real_mod

        namespace = {
            "Any": object,
            "Dict": dict,
            "ItemService": object,
            "logger": logging.getLogger("test"),
        }
        exec(compile(block, "items_report_helper", "exec"), namespace)
        helper = namespace["_report_fetched_items_to_cloud"]
        patcher = patch.object(real_mod, "report_account_items_to_cloud", _fake_report)
        return helper, captured, patcher

    def _run_helper(self, fetch_result):
        helper, captured, patcher = self._helper_module()

        class _Svc:
            session = "SESSION"

        class _Account:
            id = 1
            account_id = "2297263553"

        with patcher:
            asyncio.run(helper(_Svc(), _Account(), fetch_result))
        return captured

    def test_uses_raw_list_key_id(self) -> None:
        """列表接口返回的原始 item 字典里商品 ID 的键是 ``id``。

        这是真实踩过的坑：代码只认 ``item_id``，而同步返回的 items 用的是
        ``id``，于是 item_ids 恒为空、上报被静默跳过（日志里连一行都没有）。
        """
        captured = self._run_helper({
            "success": True,
            # 原始列表接口结构：键是 id
            "items": [{"id": "1088556332825", "title": "t1"}, {"id": "1075722893712"}],
        })
        self.assertEqual(
            captured.get("kwargs", {}).get("only_item_ids"),
            ["1088556332825", "1075722893712"],
            "未从原始列表结构的 id 字段提取商品 ID",
        )

    def test_accepts_serialized_item_id_too(self) -> None:
        """序列化后的响应用 ``item_id``，也要认（两个键都兼容）。"""
        captured = self._run_helper({"items": [{"item_id": "999"}]})
        self.assertEqual(captured.get("kwargs", {}).get("only_item_ids"), ["999"])

    def test_skips_when_no_items(self) -> None:
        """抓取失败/无商品时不发请求。"""
        self.assertEqual(self._run_helper({"items": []}), {})
        self.assertEqual(self._run_helper(None), {})

    def test_route_calls_report_after_fetch(self) -> None:
        source = read_source("backend-web/app/api/routes/items.py")
        self.assertIn("_report_fetched_items_to_cloud", source)
        # 单账号与多账号两个分支都要上报：逐个分支断言，避免只看总数漏掉一条。
        # 用行首匹配（^）而不是子串匹配——注释掉调用后子串仍在，会漏判。
        import re

        call_re = re.compile(r"^\s*await _report_fetched_items_to_cloud\(", re.MULTILINE)

        single_branch = source.split("if payload.cookie_id:", 1)[1].split(
            "accounts = await account_service.list_accounts", 1
        )[0]
        self.assertRegex(
            single_branch,
            call_re,
            "单账号分支（cookie_id）获取商品后没有上报",
        )

        multi_branch = source.split(
            "accounts = await account_service.list_accounts", 1
        )[1].split("# ==================== 商品搜索", 1)[0]
        self.assertRegex(
            multi_branch,
            call_re,
            "多账号分支获取商品后没有上报",
        )

    def test_report_helper_only_sends_fetched_ids(self) -> None:
        source = read_source("backend-web/app/api/routes/items.py")
        block = source.split("async def _report_fetched_items_to_cloud", 1)[1].split(
            "@items_router.post", 1
        )[0]
        self.assertIn("only_item_ids=item_ids", block)
        # 抓取失败/无商品时不应上报
        self.assertIn("if not item_ids:", block)


if __name__ == "__main__":
    unittest.main()
