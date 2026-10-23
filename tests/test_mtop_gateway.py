"""
mtop 调用适配层测试

覆盖迁移到内置浏览器后的核心逻辑：
1. 优先走内置浏览器，成功时不再触发 HTTP 回退
2. 内置浏览器不可用时回退 HTTP 直连
3. 两通道都不可用时抛出明确错误
4. ret 解析与成功判定（含各种响应形状）
5. 批量下架响应解析（内置浏览器与 HTTP 直连共用同一份解析逻辑）
"""
from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, patch

from common.services.item_offline_service import _parse_offline_response
from common.services.mtop_gateway import (
    MtopCallError,
    _extract_ret,
    _is_success,
    call_mtop,
)


class ExtractRetTests(unittest.TestCase):
    """ret 提取：兼容内置浏览器与原始 mtop 两种形状。"""

    def test_bridge_shape(self) -> None:
        """内置浏览器返回 {ok, ret, data}。"""
        self.assertEqual(_extract_ret({"ok": True, "ret": ["SUCCESS::调用成功"]}), ["SUCCESS::调用成功"])

    def test_raw_mtop_shape(self) -> None:
        """原始 mtop 响应 ret 在顶层。"""
        self.assertEqual(_extract_ret({"ret": ["SUCCESS::ok"], "data": {}}), ["SUCCESS::ok"])

    def test_missing_ret(self) -> None:
        self.assertEqual(_extract_ret({}), [])
        self.assertEqual(_extract_ret(None), [])


class IsSuccessTests(unittest.TestCase):
    """成功判定。"""

    def test_success_ret(self) -> None:
        self.assertTrue(_is_success({"ok": True, "ret": ["SUCCESS::调用成功"]}))

    def test_failed_ret(self) -> None:
        self.assertFalse(_is_success({"ok": True, "ret": ["FAIL_SYS_TOKEN_EXPIRED::令牌过期"]}))

    def test_ok_false(self) -> None:
        self.assertFalse(_is_success({"ok": False, "ret": ["SUCCESS::x"]}))

    def test_data_without_ret_treated_as_success(self) -> None:
        """部分接口成功时不返回 ret，只返回 data。"""
        self.assertTrue(_is_success({"ok": True, "data": {"foo": "bar"}}))

    def test_empty_response(self) -> None:
        self.assertFalse(_is_success({}))


class CallMtopTests(unittest.IsolatedAsyncioTestCase):
    """统一入口的通道选择与回退。"""

    async def test_prefers_bridge_when_available(self) -> None:
        """内置浏览器成功时不应触发 HTTP 回退。"""
        fallback = AsyncMock(return_value={"ret": ["SUCCESS::from-http"]})
        with patch(
            "common.services.mtop_gateway.call_mtop_via_bridge",
            new=AsyncMock(return_value={"ok": True, "ret": ["SUCCESS::from-bridge"], "data": {}}),
        ):
            result = await call_mtop("acc1", "mtop.test", {"a": 1}, http_fallback=fallback)
        self.assertEqual(result["ret"], ["SUCCESS::from-bridge"])
        fallback.assert_not_called()

    async def test_falls_back_when_bridge_unavailable(self) -> None:
        """内置浏览器不可用时回退 HTTP。"""
        fallback = AsyncMock(return_value={"ret": ["SUCCESS::from-http"]})
        with patch(
            "common.services.mtop_gateway.call_mtop_via_bridge",
            new=AsyncMock(side_effect=MtopCallError("内置浏览器上下文未就绪")),
        ):
            result = await call_mtop("acc1", "mtop.test", {}, http_fallback=fallback)
        self.assertEqual(result["ret"], ["SUCCESS::from-http"])
        fallback.assert_awaited_once()

    async def test_raises_when_both_channels_fail(self) -> None:
        with patch(
            "common.services.mtop_gateway.call_mtop_via_bridge",
            new=AsyncMock(side_effect=MtopCallError("未就绪")),
        ):
            with self.assertRaises(MtopCallError):
                await call_mtop("acc1", "mtop.test", {})

    async def test_business_error_returns_without_fallback(self) -> None:
        """接口本身报错（通道正常）时直接返回，不回退——回退也救不了业务错误。"""
        fallback = AsyncMock()
        with patch(
            "common.services.mtop_gateway.call_mtop_via_bridge",
            new=AsyncMock(return_value={"ok": True, "ret": ["FAIL_BIZ_ITEM_NOT_FOUND::商品不存在"]}),
        ):
            result = await call_mtop("acc1", "mtop.test", {}, http_fallback=fallback)
        self.assertIn("FAIL_BIZ", result["ret"][0])
        fallback.assert_not_called()

    async def test_skip_bridge_when_not_preferred(self) -> None:
        """云端环境可直接指定不走内置浏览器。"""
        fallback = AsyncMock(return_value={"ret": ["SUCCESS::http-only"]})
        with patch(
            "common.services.mtop_gateway.call_mtop_via_bridge",
            new=AsyncMock(side_effect=AssertionError("不应调用内置浏览器")),
        ):
            result = await call_mtop("acc1", "mtop.test", {}, http_fallback=fallback, prefer_bridge=False)
        self.assertEqual(result["ret"], ["SUCCESS::http-only"])


class ParseOfflineResponseTests(unittest.TestCase):
    """批量下架响应解析（两通道共用）。"""

    def _success_payload(self) -> dict:
        return {
            "ret": ["SUCCESS::调用成功"],
            "data": {
                "code": "success",
                "data": {
                    "sucCount": 2,
                    "failCount": 1,
                    "itemProcessResultList": [
                        {"itemId": "1", "success": True},
                        {"itemId": "2", "success": True},
                        {"itemId": "3", "success": False},
                    ],
                },
            },
        }

    def test_parse_success(self) -> None:
        parsed = _parse_offline_response(self._success_payload(), ["1", "2", "3"])
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["suc_count"], 2)
        self.assertEqual(parsed["fail_count"], 1)
        self.assertTrue(parsed["success"])
        self.assertEqual(len(parsed["results"]), 3)

    def test_non_success_ret_returns_none(self) -> None:
        """ret 非 SUCCESS 时返回 None，让调用方决定是否回退。"""
        payload = {"ret": ["FAIL_SYS_TOKEN_EXPIRED::令牌过期"], "data": {}}
        self.assertIsNone(_parse_offline_response(payload, ["1"]))

    def test_business_error_code_returns_none(self) -> None:
        payload = {"ret": ["SUCCESS::调用成功"], "data": {"code": "BATCH_ITEM_DOWN_SHELF_ERROR"}}
        self.assertIsNone(_parse_offline_response(payload, ["1"]))

    def test_missing_counts_falls_back_to_ids(self) -> None:
        """接口未返回计数时按请求的商品ID兜底。"""
        payload = {"ret": ["SUCCESS::ok"], "data": {"code": "success", "data": {}}}
        parsed = _parse_offline_response(payload, ["a", "b"])
        self.assertEqual(parsed["suc_count"], 2)
        self.assertEqual([r["item_id"] for r in parsed["results"]], ["a", "b"])

    def test_counts_derived_from_results(self) -> None:
        payload = {
            "ret": ["SUCCESS::ok"],
            "data": {
                "code": "success",
                "data": {"itemProcessResultList": [
                    {"itemId": "1", "success": True},
                    {"itemId": "2", "success": False},
                ]},
            },
        }
        parsed = _parse_offline_response(payload, ["1", "2"])
        self.assertEqual(parsed["suc_count"], 1)
        self.assertEqual(parsed["fail_count"], 1)

    def test_all_failed_marks_unsuccessful(self) -> None:
        payload = {
            "ret": ["SUCCESS::ok"],
            "data": {
                "code": "success",
                "data": {"itemProcessResultList": [{"itemId": "1", "success": False}]},
            },
        }
        parsed = _parse_offline_response(payload, ["1"])
        self.assertFalse(parsed["success"])


if __name__ == "__main__":
    unittest.main()
