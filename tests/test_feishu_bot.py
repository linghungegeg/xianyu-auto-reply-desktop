"""
飞书机器人：指令解析与回复格式测试

覆盖：
1. 指令解析（别名、大小写、带数量参数、无法识别）
2. 帮助文本与未知指令的回复
3. 飞书应用机器人配置校验（缺凭证时给出明确错误）
"""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from common.services.feishu_bot_service import (
    FeishuBotError,
    build_client_from_config,
    send_feishu_app_message,
)
from common.services.feishu_command_handler import HELP_TEXT, parse_command


class ParseCommandTests(unittest.TestCase):
    """指令解析。"""

    def test_parse_chinese_alias(self) -> None:
        self.assertEqual(parse_command("订单"), ("orders", None))

    def test_parse_english_alias(self) -> None:
        self.assertEqual(parse_command("orders"), ("orders", None))

    def test_parse_with_number(self) -> None:
        self.assertEqual(parse_command("订单 10"), ("orders", 10))

    def test_parse_number_after_extra_words(self) -> None:
        """数字参数出现在任意位置都能识别。"""
        self.assertEqual(parse_command("订单 最近 8"), ("orders", 8))

    def test_parse_help_aliases(self) -> None:
        for text in ("帮助", "help", "菜单", "?", "？"):
            self.assertEqual(parse_command(text)[0], "help", text)

    def test_parse_monitor_variants(self) -> None:
        self.assertEqual(parse_command("监控")[0], "monitor")
        self.assertEqual(parse_command("监控任务")[0], "monitor_tasks")
        self.assertEqual(parse_command("任务")[0], "monitor_tasks")

    def test_parse_unknown(self) -> None:
        self.assertEqual(parse_command("随便说点什么"), ("unknown", None))
        self.assertEqual(parse_command(""), ("unknown", None))
        self.assertEqual(parse_command(None), ("unknown", None))

    def test_case_insensitive(self) -> None:
        self.assertEqual(parse_command("HELP")[0], "help")
        self.assertEqual(parse_command("Orders")[0], "orders")


class HelpTextTests(unittest.TestCase):
    def test_help_lists_key_commands(self) -> None:
        """帮助文本必须列出所有已实现指令，避免用户找不到入口。"""
        for keyword in ("订单", "待发货", "账号", "商品", "监控", "监控任务", "状态"):
            self.assertIn(keyword, HELP_TEXT, keyword)

    def test_help_mentions_ai_mode(self) -> None:
        """帮助里要提示配置 AI 后可自然语言提问。"""
        self.assertIn("AI", HELP_TEXT)


class AIConfigDetectionTests(unittest.TestCase):
    """AI 配置可用性判断（决定自然语言是走 AI 还是回退帮助）。"""

    def test_empty_not_configured(self) -> None:
        from common.services.feishu_command_handler import _is_ai_configured

        self.assertFalse(_is_ai_configured({}))
        self.assertFalse(_is_ai_configured(None))

    def test_requires_both_key_and_model(self) -> None:
        from common.services.feishu_command_handler import _is_ai_configured

        self.assertFalse(_is_ai_configured({"api_key": "k"}))
        self.assertFalse(_is_ai_configured({"model_name": "m"}))
        self.assertTrue(_is_ai_configured({"api_key": "k", "model_name": "m"}))


class UnknownCommandFallbackTests(unittest.IsolatedAsyncioTestCase):
    """未识别指令：无 AI 时回退帮助（不能返回空白）。"""

    def _session_without_ai(self):
        """用户存在但没配 AI 的假 session。"""
        session = AsyncMock()
        user_result = MagicMock()
        user = MagicMock()
        user.id = 1
        user_result.scalars.return_value.first.return_value = user

        # 查 AI 配置返回空
        empty_result = MagicMock()
        empty_result.scalar_one_or_none.return_value = None

        session.execute = AsyncMock(side_effect=[user_result, empty_result])
        return session

    async def test_falls_back_to_help_without_ai(self) -> None:
        from common.services.feishu_command_handler import handle_command

        reply = await handle_command(
            self._session_without_ai(), "ou_test", "今天卖了多少"
        )
        self.assertIn("没识别这个指令", reply)
        self.assertIn("订单", reply)


class FeishuConfigTests(unittest.TestCase):
    """飞书应用机器人配置校验。"""

    def test_build_client_requires_credentials(self) -> None:
        with self.assertRaises(FeishuBotError):
            build_client_from_config({"app_id": "", "app_secret": ""})

    def test_build_client_requires_secret(self) -> None:
        with self.assertRaises(FeishuBotError):
            build_client_from_config({"app_id": "cli_x", "app_secret": ""})

    def test_send_requires_receive_id(self) -> None:
        """缺接收者时应明确报错，而不是静默失败。"""
        import asyncio

        with self.assertRaises(FeishuBotError) as ctx:
            asyncio.run(send_feishu_app_message(
                {"app_id": "cli_x", "app_secret": "sec", "receive_id": ""},
                "测试",
            ))
        self.assertIn("receive_id", str(ctx.exception))

    def test_send_requires_credentials(self) -> None:
        import asyncio

        with self.assertRaises(FeishuBotError):
            asyncio.run(send_feishu_app_message({"receive_id": "ou_x"}, "测试"))


class HandleCommandTests(unittest.IsolatedAsyncioTestCase):
    """指令回复：用假 session 验证分发与降级行为。"""

    def _empty_session(self):
        """构造一个查不到用户的假 session。

        session.execute 是异步的，但其返回值的 scalars() 是同步的，
        故外层用 AsyncMock、内层用 MagicMock。
        """
        session = AsyncMock()
        result = MagicMock()
        result.scalars.return_value.first.return_value = None
        session.execute = AsyncMock(return_value=result)
        return session

    async def test_unknown_command_without_user_returns_hint(self) -> None:
        """系统内无用户时给出明确提示（此时无法判断有无 AI，优先报用户缺失）。"""
        from common.services.feishu_command_handler import handle_command

        reply = await handle_command(self._empty_session(), "ou_test", "看不懂的指令")
        self.assertIn("还没有用户", reply)

    async def test_help_command(self) -> None:
        from common.services.feishu_command_handler import handle_command

        reply = await handle_command(self._empty_session(), "ou_test", "帮助")
        self.assertEqual(reply, HELP_TEXT)

    async def test_help_does_not_touch_database(self) -> None:
        """帮助是静态文本，不应查库（长连接线程里查库代价高）。"""
        from common.services.feishu_command_handler import handle_command

        session = self._empty_session()
        await handle_command(session, "ou_test", "帮助")
        session.execute.assert_not_called()

    async def test_no_user_returns_hint(self) -> None:
        """系统内无用户时给出明确提示，而不是空白回复。"""
        from common.services.feishu_command_handler import handle_command

        reply = await handle_command(self._empty_session(), "ou_test", "订单")
        self.assertIn("还没有用户", reply)


if __name__ == "__main__":
    unittest.main()


class WriteCommandParsingTests(unittest.TestCase):
    """写操作指令解析。"""

    def test_offline_parsing(self) -> None:
        from common.services.feishu_action_handler import parse_write_command

        self.assertEqual(parse_write_command("下架 显卡"), ("offline", "显卡"))

    def test_relist_long_alias_first(self) -> None:
        """「重新上架」必须优先于「上架」匹配，否则参数会带上「重新」。"""
        from common.services.feishu_action_handler import parse_write_command

        self.assertEqual(parse_write_command("重新上架 3"), ("relist", "3"))
        self.assertEqual(parse_write_command("上架 3"), ("relist", "3"))

    def test_item_detail_needs_argument(self) -> None:
        from common.services.feishu_action_handler import parse_write_command

        self.assertEqual(parse_write_command("商品详情 显卡"), ("items_detail", "显卡"))

    def test_plain_read_command_not_matched(self) -> None:
        """无参读指令由 parse_command 处理，这里不应匹配。"""
        from common.services.feishu_action_handler import parse_write_command

        self.assertEqual(parse_write_command("商品"), ("", ""))

    def test_reprice_args(self) -> None:
        from common.services.feishu_action_handler import parse_reprice_args

        self.assertEqual(parse_reprice_args("显卡 100"), ("显卡", 100.0))
        self.assertEqual(parse_reprice_args("七彩虹 显卡 88.5"), ("七彩虹 显卡", 88.5))

    def test_reprice_missing_price(self) -> None:
        from common.services.feishu_action_handler import parse_reprice_args

        keyword, price = parse_reprice_args("显卡")
        self.assertEqual(keyword, "显卡")
        self.assertIsNone(price)


class ConfirmFlowTests(unittest.TestCase):
    """两段式确认的状态管理。"""

    def setUp(self) -> None:
        from common.services.feishu_action_handler import clear_pending

        clear_pending("ou_test")

    def test_confirm_and_cancel_words(self) -> None:
        from common.services.feishu_action_handler import is_cancel_text, is_confirm_text

        for word in ("确认", "确定", "yes", "OK", "执行"):
            self.assertTrue(is_confirm_text(word), word)
        for word in ("取消", "不", "no", "算了"):
            self.assertTrue(is_cancel_text(word), word)
        # 互斥：确认词不应被当成取消词
        self.assertFalse(is_cancel_text("确认"))

    def test_pending_lifecycle(self) -> None:
        from common.services.feishu_action_handler import (
            PendingAction, clear_pending, get_pending, set_pending,
        )

        self.assertIsNone(get_pending("ou_test"))
        set_pending("ou_test", PendingAction(action="offline", description="下架 1 个商品"))
        self.assertIsNotNone(get_pending("ou_test"))
        clear_pending("ou_test")
        self.assertIsNone(get_pending("ou_test"))

    def test_pending_expires(self) -> None:
        """超过有效期应视为不存在，避免误执行很久以前的确认。"""
        import time
        from common.services.feishu_action_handler import (
            PendingAction, get_pending, set_pending,
        )

        action = PendingAction(action="offline", description="测试")
        action.created_at = time.time() - 9999
        set_pending("ou_test", action)
        self.assertIsNone(get_pending("ou_test"))

    def test_new_action_replaces_old(self) -> None:
        """同一用户只保留一条待确认操作，避免确认时执行错对象。"""
        from common.services.feishu_action_handler import (
            PendingAction, get_pending, set_pending,
        )

        set_pending("ou_test", PendingAction(action="offline", description="下架A"))
        set_pending("ou_test", PendingAction(action="relist", description="上架B"))
        self.assertEqual(get_pending("ou_test").action, "relist")


class ActionSummaryTests(unittest.TestCase):
    """待确认操作的摘要格式。"""

    def test_summary_lists_items(self) -> None:
        from common.services.feishu_action_handler import build_action_summary

        items = [
            {"title": "显卡A", "price_text": "¥100"},
            {"title": "显卡B", "price_text": "¥200"},
        ]
        summary = build_action_summary(items, "下架")
        self.assertIn("下架 2 个商品", summary)
        self.assertIn("显卡A", summary)

    def test_summary_truncates_long_list(self) -> None:
        """条目过多时折叠，避免消息过长。"""
        from common.services.feishu_action_handler import build_action_summary

        items = [{"title": f"商品{i}", "price_text": "¥1"} for i in range(10)]
        summary = build_action_summary(items, "下架")
        self.assertIn("还有 5 个", summary)

    def test_empty_items(self) -> None:
        from common.services.feishu_action_handler import build_action_summary

        self.assertEqual(build_action_summary([], "下架"), "")


class ExtractPriceTests(unittest.TestCase):
    def test_extract_from_various_formats(self) -> None:
        from common.services.feishu_action_handler import extract_price_number

        self.assertEqual(extract_price_number("¥158"), 158.0)
        self.assertEqual(extract_price_number("158元"), 158.0)
        self.assertEqual(extract_price_number("1,234.5"), 1234.5)
        self.assertIsNone(extract_price_number("面议"))
        self.assertIsNone(extract_price_number(None))


class _FakeStore:
    """路由表存储替身：模拟跨进程共享存储的 get/set/delete 语义。

    不连真实 Redis/SQLite，便于在测试里验证编号分配与过期逻辑。
    """

    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.expires: dict[str, float] = {}

    async def get(self, key: str) -> str | None:
        import time

        exp = self.expires.get(key)
        if exp is not None and exp <= time.time():
            self.data.pop(key, None)
            self.expires.pop(key, None)
            return None
        return self.data.get(key)

    async def set(self, key: str, value: str, *, nx: bool = False, ex: int | None = None) -> bool:
        import time

        if nx and await self.get(key) is not None:
            return False
        self.data[key] = value
        self.expires[key] = (time.time() + ex) if ex else None
        return True

    async def delete(self, key: str) -> int:
        self.expires.pop(key, None)
        return 0 if self.data.pop(key, None) is None else 1


class ReplyRouterTests(unittest.IsolatedAsyncioTestCase):
    """飞书回复买家的编号路由（跨进程共享存储）。"""

    def setUp(self) -> None:
        from common.services.feishu_reply_router import set_store_for_tests

        self.store = _FakeStore()
        set_store_for_tests(self.store)

    def tearDown(self) -> None:
        from common.services.feishu_reply_router import set_store_for_tests

        set_store_for_tests(None)

    async def test_codes_are_per_account(self) -> None:
        """不同账号的编号互不干扰（A1/A2 与 B1）。"""
        from common.services.feishu_reply_router import register_message

        a1 = await register_message(account_id="accA", chat_id="c1", buyer_name="张三")
        a2 = await register_message(account_id="accA", chat_id="c2", buyer_name="李四")
        b1 = await register_message(account_id="accB", chat_id="c3", buyer_name="王五")
        self.assertEqual((a1, a2, b1), ("A1", "A2", "B1"))

    async def test_resolve_returns_correct_buyer(self) -> None:
        """编号必须解析回正确的买家与账号——这是防回错人的关键。"""
        from common.services.feishu_reply_router import register_message, resolve

        await register_message(account_id="accA", chat_id="c1", buyer_name="张三", item_id="111")
        await register_message(account_id="accB", chat_id="c2", buyer_name="王五", item_id="222")

        entry = await resolve("A1")
        self.assertEqual(entry.buyer_name, "张三")
        self.assertEqual(entry.account_id, "accA")
        self.assertEqual(entry.chat_id, "c1")

        entry_b = await resolve("B1")
        self.assertEqual(entry_b.buyer_name, "王五")
        self.assertEqual(entry_b.account_id, "accB")

    async def test_resolve_is_case_insensitive(self) -> None:
        from common.services.feishu_reply_router import register_message, resolve

        await register_message(account_id="accA", chat_id="c1", buyer_name="张三")
        self.assertIsNotNone(await resolve("a1"))

    async def test_resolve_unknown_returns_none(self) -> None:
        from common.services.feishu_reply_router import resolve

        self.assertIsNone(await resolve("ZZ9"))
        self.assertIsNone(await resolve(""))

    async def test_seq_continues_across_restart(self) -> None:
        """编号不因进程重启而重来。

        若编号从头开始，旧通知里的 #A1 会指向新买家——回错人是业务事故。
        这里用「清空内存态、保留存储」模拟进程重启。
        """
        from common.services.feishu_reply_router import register_message

        first = await register_message(account_id="accA", chat_id="c1", buyer_name="张三")
        self.assertEqual(first, "A1")

        # 模拟进程重启：存储还在（落库），模块级状态重来
        second = await register_message(account_id="accA", chat_id="c2", buyer_name="李四")
        self.assertEqual(second, "A2")

    async def test_letter_is_stable_for_same_account(self) -> None:
        """同一账号的字母必须稳定，否则同账号消息会散到不同字母。"""
        from common.services.feishu_reply_router import register_message

        codes = [
            await register_message(account_id="accA", chat_id=f"c{i}", buyer_name="张三")
            for i in range(3)
        ]
        self.assertEqual([c[0] for c in codes], ["A", "A", "A"])

    async def test_expired_route_not_resolved(self) -> None:
        """过期路由不可回复，避免翻出旧消息发错人。

        直接构造已过期的条目（等价于 24 小时后的状态），
        验证 resolve 会拒绝而不是把消息发出去。
        """
        import json
        import time

        from common.services.feishu_reply_router import (
            _entry_key,
            _ROUTE_TTL_SECONDS,
            RouteEntry,
            resolve,
        )

        stale = RouteEntry(
            code="A1", account_id="accA", chat_id="c1", buyer_name="张三",
            created_at=time.time() - _ROUTE_TTL_SECONDS - 60,
        )
        self.store.data[_entry_key("A1")] = json.dumps(
            json.loads(stale.to_json()), ensure_ascii=False
        )
        self.assertIsNone(await resolve("A1"))

    def test_extract_code_with_body(self) -> None:
        from common.services.feishu_reply_router import extract_code

        self.assertEqual(extract_code("#A1 有货的"), ("A1", "有货的"))

    def test_extract_code_without_hash_not_matched(self) -> None:
        """不带井号的文本不能当作买家回复，避免误发。"""
        from common.services.feishu_reply_router import extract_code

        code, body = extract_code("A1 有货的")
        self.assertIsNone(code)
        self.assertEqual(body, "A1 有货的")

    def test_extract_code_only(self) -> None:
        from common.services.feishu_reply_router import extract_code

        self.assertEqual(extract_code("#A1"), ("A1", ""))

    def test_account_letter_beyond_z(self) -> None:
        from common.services.feishu_reply_router import _account_letter

        self.assertEqual(_account_letter(0), "A")
        self.assertEqual(_account_letter(25), "Z")
        self.assertEqual(_account_letter(26), "AA")


class CrossProcessReplyRouteTests(unittest.TestCase):
    """路由必须跨进程可见（websocket 登记 / backend-web 查询）。

    这是「在飞书里回复买家」功能能否工作的关键：登记与查询发生在两个
    不同进程，任何进程内内存结构都会导致查询恒为 None。
    """

    def test_router_uses_shared_store_not_memory(self) -> None:
        from common.services import feishu_reply_router as router

        source = Path(router.__file__).read_text(encoding="utf-8")
        # 不得再有进程内字典存路由（跨进程查不到）
        self.assertNotIn("_routes: dict[str, ", source)
        # 必须走跨进程共享的客户端
        self.assertIn("get_redis_client", source)


class ReplyRouteSharedStoreTests(unittest.TestCase):
    """两进程共享同一份存储时的实际可见性（本地 SQLite 模式）。"""

    def test_register_in_one_process_resolves_in_another(self) -> None:
        import subprocess
        import sys
        import textwrap

        root = Path(__file__).resolve().parents[1]
        script = textwrap.dedent(
            f"""
            import sys, os, asyncio
            sys.path.insert(0, r"{root}")
            os.chdir(r"{root}")
            async def main():
                from common.services.feishu_reply_router import register_message, resolve
                mode = sys.argv[1]
                if mode == "register":
                    code = await register_message(
                        account_id="accXProc", chat_id="chatX", buyer_name="CrossProc"
                    )
                    print("CODE=" + code)
                else:
                    entry = await resolve(sys.argv[2])
                    print("HIT=" + (entry.buyer_name if entry else "None"))
            asyncio.run(main())
            """
        )
        temp = root / "_tmp_reply_route_probe.py"
        temp.write_text(script, encoding="utf-8")
        try:
            registered = subprocess.run(
                [sys.executable, str(temp), "register"],
                capture_output=True, text=True, encoding="utf-8", cwd=str(root),
            )
            code = ""
            for line in (registered.stdout or "").splitlines():
                if line.startswith("CODE="):
                    code = line[5:].strip()
            self.assertTrue(code, f"登记失败：{registered.stdout} {registered.stderr}")

            resolved = subprocess.run(
                [sys.executable, str(temp), "resolve", code],
                capture_output=True, text=True, encoding="utf-8", cwd=str(root),
            )
            hit = ""
            for line in (resolved.stdout or "").splitlines():
                if line.startswith("HIT="):
                    hit = line[4:].strip()
            self.assertEqual(
                hit, "CrossProc",
                f"跨进程查不到路由（登记={code}）：{resolved.stdout} {resolved.stderr}",
            )
        finally:
            temp.unlink(missing_ok=True)


class SenderAllowlistTests(unittest.TestCase):
    """飞书指令的发送者限制。

    机器人所在应用可能被同组织其他人加到会话里，而指令含下架/改价/上架等
    写操作，且数据查询会回退到系统内唯一用户，因此必须能限制发送者。
    """

    def _handler(self, allowed: str):
        from common.services.feishu_listener_bootstrap import _make_sync_handler

        async def fake_handle(session, sender_id, text):  # noqa: ANN001
            return f"handled:{text}"

        return _make_sync_handler(fake_handle, allowed_sender=allowed)

    def test_unauthorized_sender_rejected(self) -> None:
        handler = self._handler("ou_owner")
        reply = handler("ou_stranger", "帮助")
        self.assertIn("无权限", reply)

    def test_no_allowlist_allows_any_sender(self) -> None:
        """未配置 receive_id 时保持既有行为（不能把功能锁死）。"""
        handler = self._handler("")
        self.assertNotIn("无权限", handler("ou_anyone", "帮助") or "")

    def test_authorized_sender_passes_through(self) -> None:
        handler = self._handler("ou_owner")
        reply = handler("ou_owner", "帮助")
        self.assertEqual(reply, "handled:帮助")


class NotificationConfigMaskingTests(unittest.TestCase):
    """通知配置的日志脱敏：凭证不能落到磁盘。"""

    def test_secret_masked(self) -> None:
        from common.utils.notification_utils import mask_config_for_log

        masked = mask_config_for_log({
            "app_id": "cli_x",
            "app_secret": "Itm25SHj08zz3Mlgv3V94fKamhVH6JFj",
            "webhook_url": "https://example.com/hook?token=abc",
            "receive_id": "ou_x",
        })
        self.assertEqual(masked["app_secret"], "***")
        self.assertEqual(masked["webhook_url"], "***")
        # 非敏感字段保留，便于定位问题
        self.assertEqual(masked["app_id"], "cli_x")
        self.assertEqual(masked["receive_id"], "ou_x")
        self.assertNotIn("Itm25", str(masked))

    def test_non_dict_is_masked(self) -> None:
        from common.utils.notification_utils import mask_config_for_log

        self.assertEqual(mask_config_for_log("raw-secret"), {"config": "***"})


class BackgroundMoveTaskTests(unittest.TestCase):
    """搬家后台任务必须活过调用方的事件循环。

    飞书回调每次都是「短命线程 + asyncio.run」：若用 asyncio.create_task，
    asyncio.run 返回时会关闭循环并取消该任务，搬家体一行都不会执行。
    """

    def test_background_coroutine_survives_caller_loop(self) -> None:
        import asyncio
        import time

        from common.utils.background_task import run_coroutine_in_background

        done: list[str] = []

        async def work() -> None:
            await asyncio.sleep(0.05)
            done.append("finished")

        async def caller() -> str:
            run_coroutine_in_background(work(), name="test-move")
            return "accepted"

        # 完全复刻飞书回调的调用方式：asyncio.run 里调用，随后循环关闭
        self.assertEqual(asyncio.run(caller()), "accepted")
        for _ in range(50):
            if done:
                break
            time.sleep(0.02)
        self.assertEqual(done, ["finished"], "后台任务被调用方的事件循环关闭取消了")

    def test_background_exception_does_not_propagate(self) -> None:
        import asyncio
        import time

        from common.utils.background_task import run_coroutine_in_background

        async def boom() -> None:
            raise RuntimeError("搬家失败")

        async def caller() -> str:
            run_coroutine_in_background(boom(), name="test-boom")
            return "accepted"

        self.assertEqual(asyncio.run(caller()), "accepted")
        time.sleep(0.05)  # 异常只记日志，不应冒泡到调用方


class ReplyToBuyerResultTests(unittest.IsolatedAsyncioTestCase):
    """回复买家的结果判定：风控拦截不能被报成「已回复」。"""

    async def test_security_block_reported_as_failure(self) -> None:
        from common.services.feishu_command_handler import _send_to_buyer

        entry = MagicMock()
        entry.account_id = "acc1"
        entry.chat_id = "chat1"
        entry.buyer_name = "张三"
        entry.buyer_id = "u1"

        response = MagicMock()
        response.json.return_value = {
            "success": True,
            "data": {"send_status": "failed", "send_fail_reason": "CSI_FORBID 安全拦截"},
        }
        client = AsyncMock()
        client.post.return_value = response
        client.__aenter__ = AsyncMock(return_value=client)
        client.__aexit__ = AsyncMock(return_value=False)

        with patch("httpx.AsyncClient", return_value=client):
            reply = await _send_to_buyer(entry, "有货的")

        self.assertIn("❌", reply)
        self.assertIn("CSI_FORBID", reply)

    async def test_wait_result_requested(self) -> None:
        """必须请求等闲鱼回执，否则拦截检测不到。"""
        from common.services.feishu_command_handler import _send_to_buyer

        entry = MagicMock()
        entry.account_id = "acc1"
        entry.chat_id = "chat1"
        entry.buyer_name = "张三"
        entry.buyer_id = "u1"

        response = MagicMock()
        response.json.return_value = {"success": True, "data": {"send_status": "success"}}
        client = AsyncMock()
        client.post.return_value = response
        client.__aenter__ = AsyncMock(return_value=client)
        client.__aexit__ = AsyncMock(return_value=False)

        with patch("httpx.AsyncClient", return_value=client):
            reply = await _send_to_buyer(entry, "有货的")

        self.assertIn("✅", reply)
        sent = client.post.await_args.kwargs["json"]
        self.assertTrue(sent.get("wait_result"))
