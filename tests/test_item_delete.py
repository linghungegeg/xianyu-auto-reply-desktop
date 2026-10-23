"""
商品删除：平台优先顺序测试

「删除商品」必须**先在闲鱼平台删除，成功后再删本地记录**。
顺序反了会出真事故：闲鱼删除不可逆，若先删本地再删平台，平台侧一旦失败，
本地记录已丢——用户看到「删除成功」，商品却仍在闲鱼在售，
而且本地再无记录可定位它（下次「获取商品」又会把它拉回来）。

本文件锁住这些性质：
1. 平台删除成功 → 才清本地记录
2. 平台删除失败 → 本地记录原样保留（可重试），且如实报错
3. 平台成功但本地清理失败 → 仍算成功（平台侧已达成用户意图），但消息要说明
4. 账号未登录（无 Cookie）→ 直接拒绝，不动任何记录
5. 批量删除只对平台确认成功的商品清本地，失败项保留
"""
from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from common.services.item_service import ItemService


def make_account(cookie: str = "cookie=1") -> MagicMock:
    account = MagicMock()
    account.id = 1
    account.account_id = "acc1"
    account.owner_id = 7
    account.cookie = cookie
    return account


class DeleteOnPlatformThenLocalTests(unittest.IsolatedAsyncioTestCase):
    """单删：平台优先。"""

    async def test_platform_success_then_local_removed(self) -> None:
        service = ItemService(AsyncMock())
        service.delete_item = AsyncMock(return_value=True)
        with patch(
            "common.services.item_delete_service.delete_item_from_xianyu",
            new=AsyncMock(return_value={"success": True, "message": "删除成功"}),
        ):
            result = await service.delete_item_on_platform_then_local(make_account(), "item1")

        self.assertTrue(result["success"])
        self.assertTrue(result["platform_deleted"])
        service.delete_item.assert_awaited_once()

    async def test_platform_failure_keeps_local_record(self) -> None:
        """平台真失败时本地记录必须保留——否则商品再也定位不到。"""
        service = ItemService(AsyncMock())
        service.delete_item = AsyncMock(return_value=True)
        with patch(
            "common.services.item_delete_service.delete_item_from_xianyu",
            new=AsyncMock(return_value={"success": False, "message": "网络重试仍失败: ClientError"}),
        ):
            result = await service.delete_item_on_platform_then_local(make_account(), "item1")

        self.assertFalse(result["success"])
        self.assertFalse(result["platform_deleted"])
        self.assertIn("网络重试仍失败", result["message"])
        service.delete_item.assert_not_awaited()

    async def test_platform_success_local_failure_still_success(self) -> None:
        """平台已删成功即达成用户意图；本地清理失败要如实说明而不是报失败。"""
        service = ItemService(AsyncMock())
        service.delete_item = AsyncMock(side_effect=RuntimeError("db down"))
        with patch(
            "common.services.item_delete_service.delete_item_from_xianyu",
            new=AsyncMock(return_value={"success": True, "message": "删除成功"}),
        ):
            result = await service.delete_item_on_platform_then_local(make_account(), "item1")

        self.assertTrue(result["success"])
        self.assertTrue(result["platform_deleted"])
        self.assertIn("本地记录清理失败", result["message"])

    async def test_missing_cookie_rejected_without_side_effects(self) -> None:
        service = ItemService(AsyncMock())
        service.delete_item = AsyncMock(return_value=True)
        with patch(
            "common.services.item_delete_service.delete_item_from_xianyu",
            new=AsyncMock(side_effect=AssertionError("无 Cookie 不应调用平台")),
        ):
            result = await service.delete_item_on_platform_then_local(make_account(cookie=""), "item1")

        self.assertFalse(result["success"])
        self.assertIn("未登录", result["message"])
        service.delete_item.assert_not_awaited()


class BatchDeleteUsesSingleDeleteTests(unittest.IsolatedAsyncioTestCase):
    """批量删除逐项复用单删（走内置浏览器），不再自己发 HTTP。"""

    async def test_batch_calls_single_delete_per_item(self) -> None:
        from common.services.item_delete_service import batch_delete_items_from_xianyu

        calls: list[str] = []

        async def fake_single(account_id, cookies_str, item_id, **kwargs):  # noqa: ANN001
            calls.append(item_id)
            return {"success": True, "message": "删除成功", "cookies_str": cookies_str}

        with patch(
            "common.services.item_delete_service.delete_item_from_xianyu",
            new=fake_single,
        ):
            result = await batch_delete_items_from_xianyu(
                account_id="acc1", cookies_str="c", item_ids=["a", "b"],
            )

        self.assertEqual(calls, ["a", "b"])
        self.assertEqual(result["success_count"], 2)
        self.assertEqual(result["fail_count"], 0)

    async def test_session_expired_stops_batch(self) -> None:
        """账号 Session 过期时应停止后续删除，而不是逐项硬撞。"""
        from common.services.item_delete_service import batch_delete_items_from_xianyu

        calls: list[str] = []

        async def fake_single(account_id, cookies_str, item_id, **kwargs):  # noqa: ANN001
            calls.append(item_id)
            return {
                "success": False, "message": "Session已过期",
                "cookies_str": cookies_str, "session_expired": True,
            }

        with patch(
            "common.services.item_delete_service.delete_item_from_xianyu",
            new=fake_single,
        ):
            result = await batch_delete_items_from_xianyu(
                account_id="acc1", cookies_str="c", item_ids=["a", "b", "c"],
            )

        self.assertEqual(calls, ["a"], "Session 过期后不应继续调用")
        self.assertEqual(len(result["results"]), 3)
        self.assertEqual(result["fail_count"], 3)

    async def test_empty_ids_rejected(self) -> None:
        from common.services.item_delete_service import batch_delete_items_from_xianyu

        result = await batch_delete_items_from_xianyu(
            account_id="acc1", cookies_str="c", item_ids=[],
        )
        self.assertFalse(result["success"])
        self.assertIn("没有有效的商品ID", result["message"])


class DeleteMessageHonestyTests(unittest.IsolatedAsyncioTestCase):
    """删除结果文案必须如实区分「已删平台」与「只清了本地」。"""

    async def test_platform_and_local_success_message(self) -> None:
        service = ItemService(AsyncMock())
        service.delete_item = AsyncMock(return_value=True)
        with patch(
            "common.services.item_delete_service.delete_item_from_xianyu",
            new=AsyncMock(return_value={"success": True, "message": "删除成功"}),
        ):
            result = await service.delete_item_on_platform_then_local(make_account(), "item1")
        self.assertIn("闲鱼", result["message"])

    async def test_local_only_when_no_local_record(self) -> None:
        """平台删了但本地本来就没记录：要说明，不能让人以为本地也清过了。"""
        service = ItemService(AsyncMock())
        service.delete_item = AsyncMock(return_value=False)
        with patch(
            "common.services.item_delete_service.delete_item_from_xianyu",
            new=AsyncMock(return_value={"success": True, "message": "删除成功"}),
        ):
            result = await service.delete_item_on_platform_then_local(make_account(), "item1")
        self.assertTrue(result["success"])
        self.assertIn("本地无对应记录", result["message"])


class PlatformItemMissingTests(unittest.IsolatedAsyncioTestCase):
    """平台回「商品不存在」时要继续清本地记录。

    实测发现的真实缺陷：商品在闲鱼上已不存在时，平台返回
    `ITEM_NOT_EXISTED`（不是成功）。若把它当普通失败、保留本地记录，
    这个商品会**永远删不掉**——用户反复看到它、反复删、每次报「不存在」。
    """

    async def test_item_not_existed_still_clears_local(self) -> None:
        service = ItemService(AsyncMock())
        service.delete_item = AsyncMock(return_value=True)
        with patch(
            "common.services.item_delete_service.delete_item_from_xianyu",
            new=AsyncMock(return_value={"success": False, "message": "商品不存在"}),
        ):
            result = await service.delete_item_on_platform_then_local(make_account(), "item1")

        self.assertTrue(result["success"], "平台上本就没有，应视为达成目标")
        service.delete_item.assert_awaited_once()

    async def test_item_not_existed_code_marker(self) -> None:
        """英文错误码同样要识别（内置浏览器路径返回 code）。"""
        from common.services.item_service import _is_item_missing_on_platform

        self.assertTrue(_is_item_missing_on_platform("ITEM_NOT_EXISTED"))
        self.assertTrue(_is_item_missing_on_platform("商品不存在"))
        self.assertTrue(_is_item_missing_on_platform("您要看的宝贝不存在或已被删除啦!"))
        self.assertFalse(_is_item_missing_on_platform("网络重试仍失败: ClientError"))
        self.assertFalse(_is_item_missing_on_platform("Session已过期"))
        self.assertFalse(_is_item_missing_on_platform(""))

    async def test_real_failure_still_keeps_local(self) -> None:
        """真失败（非「不存在」）仍要保留本地记录，可重试。"""
        service = ItemService(AsyncMock())
        service.delete_item = AsyncMock(return_value=True)
        with patch(
            "common.services.item_delete_service.delete_item_from_xianyu",
            new=AsyncMock(return_value={"success": False, "message": "网络重试仍失败: ClientError"}),
        ):
            result = await service.delete_item_on_platform_then_local(make_account(), "item1")

        self.assertFalse(result["success"])
        service.delete_item.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
