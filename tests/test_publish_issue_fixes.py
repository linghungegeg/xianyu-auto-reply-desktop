from __future__ import annotations

import ast
import base64
import inspect
import os
import re
import sys
import textwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qs, urlsplit
import unittest
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]


def read_source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def load_functions(relative_path: str, names: set[str]) -> dict[str, Any]:
    source_path = ROOT / relative_path
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    nodes = [
        node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names
    ]
    namespace: dict[str, Any] = {
        "__builtins__": __builtins__,
        "Any": Any,
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source_path), "exec"), namespace)
    return {name: namespace[name] for name in names}


def load_method_source(relative_path: str, class_name: str, method_name: str) -> str:
    source_path = ROOT / relative_path
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(source_path))
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == method_name
            and isinstance(getattr(node, "parent", None), ast.ClassDef)
            and node.parent.name == class_name
        ):
            return ast.get_source_segment(source, node) or ast.unparse(node)

    # ast does not populate parent links by default; use the class body as a
    # fallback so this helper stays independent from the production module.
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == method_name:
                    return ast.get_source_segment(source, child) or ast.unparse(child)
    raise AssertionError(f"method not found: {class_name}.{method_name}")


class AiProviderResponseParsingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.helpers = load_functions(
            "common/services/ai_provider_service.py",
            {
                "clean_ai_text",
                "_clean_ai_output_text",
                "_normalize_message_content",
                "_extract_text_delta_from_openai_stream",
                "_extract_text_value",
                "_describe_openai_result_shape",
                "_extract_text_from_openai_result",
            },
        )

    def test_openai_result_parser_accepts_common_200_shapes(self) -> None:
        extract = self.helpers["_extract_text_from_openai_result"]
        self.assertEqual(extract({"output_text": "生成标题"}), "生成标题")
        self.assertEqual(extract({"choices": [{"text": "补充文案"}]}), "补充文案")
        self.assertEqual(
            extract({"choices": [{"message": {"content": [{"type": "text", "text": "列表文本"}]}}]}),
            "列表文本",
        )
        self.assertEqual(
            extract({"output": [{"content": [{"type": "output_text", "text": "响应文本"}]}]}),
            "响应文本",
        )

    def test_openai_shape_description_excludes_response_text(self) -> None:
        describe = self.helpers["_describe_openai_result_shape"]
        shape = describe({"choices": [{"message": {"role": "assistant", "content": "secret text"}}]})
        self.assertIn("message_keys=role,content", shape)
        self.assertIn("content_type=str", shape)
        self.assertNotIn("secret text", shape)

    def test_ai_output_cleaning_preserves_content_line_breaks(self) -> None:
        clean_config = self.helpers["clean_ai_text"]
        clean_output = self.helpers["_clean_ai_output_text"]
        extract_delta = self.helpers["_extract_text_delta_from_openai_stream"]
        normalize_message_content = self.helpers["_normalize_message_content"]

        self.assertEqual(clean_config(" model\nname "), "modelname")
        self.assertEqual(clean_output("标题\r\n\r\n文案\n"), "标题\n\n文案")
        self.assertEqual(
            normalize_message_content([
                {"type": "text", "text": "第一行"},
                {"type": "text", "text": "第二行"},
            ]),
            "第一行\n第二行",
        )
        self.assertEqual(
            extract_delta({"choices": [{"delta": {"content": "标题\n"}}]}),
            "标题\n",
        )


class BatchPublishFixTests(unittest.TestCase):
    def test_batch_publish_requires_project_and_sends_category(self) -> None:
        backend = read_source("backend-web/app/api/routes/product_publish.py")
        frontend_api = read_source("frontend/src/api/productPublish.ts")
        page = read_source("frontend/src/pages/product-publish/BatchPublish.tsx")

        self.assertIn("category: str = Field(..., min_length=1, max_length=100", backend)
        self.assertIn('return ApiResponse(success=False, message="请选择发布项目")', backend)
        self.assertIn('{**_material_to_dict(m), "category": category}', backend)
        self.assertIn('"category": category', backend)
        self.assertIn("category: string", frontend_api)
        self.assertIn("const [selectedCategory, setSelectedCategory] = useState('')", page)
        self.assertIn("if (!category) { addToast({ type: 'warning', message: '请选择发布项目' }); return }", page)
        self.assertIn("category,", page)

    def test_batch_publish_rejects_invalid_or_duplicate_account_cookies(self) -> None:
        backend = read_source("backend-web/app/api/routes/product_publish.py")
        account_service = read_source("backend-web/app/services/account_service.py")

        self.assertIn("extract_account_user_id_from_cookie(cookie_value)", backend)
        self.assertIn("账号 Cookie 为空", backend)
        self.assertIn("与账号 {duplicate_account_id} 使用同一个登录 Cookie", backend)
        self.assertIn("Cookie 登录账号 {cookie_unb} 与绑定账号不一致", backend)
        self.assertIn("_ensure_cookie_account_available", account_service)
        self.assertIn("extract_account_user_id_from_cookie(cookie_value)", account_service)
        self.assertIn("已绑定到账号 {existing.account_id}", account_service)
        self.assertIn("account.unb = resolved_unb", account_service)


class XianyuPublisherScriptInjectionTests(unittest.TestCase):
    def test_stealth_script_is_registered_on_context(self) -> None:
        source = read_source("backend-web/app/services/xianyu_publisher.py")
        compat = read_source("common/utils/browser_compat/sync.py")

        self.assertIn("STEALTH_INIT_SCRIPT = \"\"\"", source)
        self.assertIn("await self.context.add_init_script(STEALTH_INIT_SCRIPT)", source)
        self.assertNotIn("await self.page.add_init_script", source)
        self.assertIn("page._init_scripts = list(self._init_scripts)", compat)
        self.assertIn("page._apply_init_scripts()", compat)


class PublishFlowRegressionTests(unittest.TestCase):
    SOURCE_PATH = "backend-web/app/services/xianyu_publisher.py"

    def test_category_selection_has_one_real_dom_path_and_fails_closed(self) -> None:
        source = load_method_source(self.SOURCE_PATH, "XianyuPublisher", "_select_category")

        self.assertIn('"#rc_select_0"', source)
        self.assertIn(".ant-select-selector", source)
        self.assertIn(".ant-select-dropdown:visible", source)
        self.assertIn("未找到可用的网页发布分类", source)
        self.assertIn("return False", source)
        self.assertNotIn('[class*="category"]:has(button)', source)
        self.assertNotIn('button:has-text("分类")', source)

    def test_publish_button_returns_category_failure_to_existing_flow(self) -> None:
        source = load_method_source(self.SOURCE_PATH, "XianyuPublisher", "_click_publish_button")

        self.assertIn('"unsupported_category"', source)
        self.assertNotIn("await self._click_publish_button(result)", source)
        self.assertNotIn("_reopen_category_candidates", source)
        self.assertNotIn("选择第二个分类", source)

    def test_publish_success_is_checked_before_captcha_text(self) -> None:
        source = load_method_source(self.SOURCE_PATH, "XianyuPublisher", "_click_publish_button")

        self.assertLess(source.index("is_item_page ="), source.index("_mark_manual_captcha_required"))
        self.assertIn("发布前截图失败，不影响点击发布", source)
        self.assertIn("发布后截图失败，继续根据页面结果判断", source)

    def test_bitbrowser_cleanup_closes_only_owned_page_before_detach(self) -> None:
        source = read_source(self.SOURCE_PATH)
        for method_name in ("close_only_browser", "close"):
            method = load_method_source(self.SOURCE_PATH, "XianyuPublisher", method_name)
            self.assertIn("page = self.page", method)
            self.assertIn("await page.close()", method)
            self.assertIn("await self._bitbrowser_session.detach_async()", method)
            self.assertLess(method.index("await page.close()"), method.index("await self._bitbrowser_session.detach_async()"))
        self.assertIn("页面保留供人工处理", source)

    def test_single_and_batch_entries_keep_the_shared_lifecycle_contract(self) -> None:
        single = read_source("common/services/xianyu_publish_service.py")
        batch = read_source("backend-web/app/services/publish_execution_service.py")

        self.assertIn("should_close=True", single)
        self.assertIn("reuse_browser=reuse", batch)
        self.assertIn("should_close=False", batch)


class CategoryFallbackBehaviorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.namespace = {
            "os": os,
            "asyncio": SimpleNamespace(sleep=AsyncMock()), "logger": Mock(),
            "inspect": inspect, "urlsplit": urlsplit, "parse_qs": parse_qs,
            "re": re, "base64": base64, "Path": Path,
        }
        methods = ["__init__", "publish_item", "_select_category", "_click_publish_button",
                   "_wait_for_manual_publish", "_normalize_category_text", "_split_category_text",
                   "_get_category_text_lines", "close"]
        source = "from __future__ import annotations\nclass Publisher:\n"
        source += '    FALLBACK_CATEGORY_PRIORITY = ["其他闲置", "游戏其他", "其他游戏服务"]\n'
        for method in methods:
            source += textwrap.indent(textwrap.dedent(load_method_source(
                PublishFlowRegressionTests.SOURCE_PATH, "XianyuPublisher", method)), "    ") + "\n"
        exec(compile(source, "publisher_behavior", "exec"), self.namespace)
        self.publisher = self.namespace["Publisher"]()

    def category_page(self, rejected):
        state = {"selected": "旧分类", "clicks": []}
        select = SimpleNamespace(evaluate=AsyncMock(side_effect=lambda script:
            state["selected"] if "?.textContent" in script else True))
        page = SimpleNamespace(
            query_selector=AsyncMock(side_effect=lambda selector: select if selector == "#rc_select_0" else None),
            wait_for_selector=AsyncMock(), keyboard=SimpleNamespace(press=AsyncMock()),
            evaluate=AsyncMock(side_effect=lambda _: "网页版暂不支持发布此分类" if state["selected"] in rejected else "表单"),
        )
        async def find_option(target):
            async def click():
                state["selected"] = target
                state["clicks"].append(target)
            return SimpleNamespace(click=click)
        self.publisher.page = page
        self.publisher._find_category_option = find_option
        return state

    async def test_rejected_category_moves_to_first_allowed_fallback(self):
        state = self.category_page({"原分类", "其他闲置"})
        self.assertTrue(await self.publisher._select_category("原分类"))
        self.assertEqual(state["clicks"], ["原分类", "其他闲置", "游戏其他"])
        self.assertEqual(self.publisher._selected_category_target, "游戏其他")
        state["clicks"].clear()
        self.assertTrue(await self.publisher._select_category("原分类"))
        self.assertEqual(state["clicks"], ["游戏其他"])

    async def test_three_rejected_categories_return_control_without_submitting(self):
        state = self.category_page(set(self.publisher.FALLBACK_CATEGORY_PRIORITY))
        self.assertFalse(await self.publisher._select_category())
        self.assertEqual(state["clicks"], self.publisher.FALLBACK_CATEGORY_PRIORITY)
        self.assertFalse(await self.publisher._select_category())
        self.assertEqual(len(state["clicks"]), 3)

    async def test_unreadable_page_never_counts_as_available(self):
        self.category_page(set())
        self.publisher.page.evaluate.side_effect = RuntimeError("page disconnected")
        self.assertFalse(await self.publisher._select_category())

    async def test_rejected_before_submit_never_clicks_button(self):
        self.publisher.page = SimpleNamespace(evaluate=AsyncMock(return_value="网页版暂不支持发布此分类"),
                                              wait_for_selector=AsyncMock())
        result = {}
        await self.publisher._click_publish_button(result)
        self.assertEqual(result["failure_reason"], "unsupported_category")
        self.publisher.page.wait_for_selector.assert_not_awaited()

    async def test_short_lived_notice_after_submit_is_caught(self):
        button = SimpleNamespace(is_visible=AsyncMock(return_value=True), is_enabled=AsyncMock(return_value=True))
        click = AsyncMock()
        self.publisher.page = SimpleNamespace(
            evaluate=AsyncMock(side_effect=["表单", "网页版暂不支持发布此分类", "表单"]),
            wait_for_selector=AsyncMock(return_value=button), screenshot=AsyncMock(return_value=b"png"),
            locator=Mock(return_value=SimpleNamespace(first=SimpleNamespace(click=click))),
        )
        result = {}
        await self.publisher._click_publish_button(result)
        self.assertEqual(result["failure_reason"], "unsupported_category")
        click.assert_awaited_once()

    def flow_publisher(self):
        pub = self.publisher
        pub.page = SimpleNamespace(
            goto=AsyncMock(), url="https://www.goofish.com/publish", title=AsyncMock(return_value="发闲置"),
            evaluate=AsyncMock(return_value="添加首图 宝贝图片"), screenshot=AsyncMock(return_value=b"png"),
            query_selector_all=AsyncMock(return_value=[Mock()]),
        )
        pub._build_profile_key = Mock(return_value="account:123")
        for method in ["initialize", "set_cookies", "_upload_images", "_fill_description",
                       "_fill_item_specs", "_fill_price", "_set_ship_time", "_set_free_shipping",
                       "_set_item_address", "close", "_wait_for_manual_publish"]:
            setattr(pub, method, AsyncMock())
        pub._mark_manual_captcha_required = AsyncMock(return_value=False)
        return pub

    async def test_submit_rejection_refills_form_before_retry(self):
        pub = self.flow_publisher()
        async def select(_):
            pub._selected_category_target = "游戏其他" if pub._rejected_category_targets else "其他闲置"
            return True
        async def click(result):
            if not pub._rejected_category_targets:
                result["failure_reason"] = "unsupported_category"
            else:
                result["success"] = True
        pub._select_category = AsyncMock(side_effect=select)
        pub._click_publish_button = AsyncMock(side_effect=click)
        result = await pub.publish_item({"images": ["image"]}, {"cookie": "test"})
        self.assertTrue(result["success"])
        self.assertEqual(pub._fill_price.await_count, 2)
        self.assertEqual(pub._fill_item_specs.await_count, 2)
        pub._wait_for_manual_publish.assert_not_awaited()

    async def test_all_submit_rejections_end_in_manual_once(self):
        pub = self.flow_publisher()
        async def select(_):
            remaining = [c for c in pub.FALLBACK_CATEGORY_PRIORITY if c not in pub._rejected_category_targets]
            if not remaining:
                return False
            pub._selected_category_target = remaining[0]
            return True
        async def click(result):
            result["failure_reason"] = "unsupported_category"
        pub._select_category = AsyncMock(side_effect=select)
        pub._click_publish_button = AsyncMock(side_effect=click)
        await pub.publish_item({"images": ["image"]}, {"cookie": "test"})
        self.assertEqual(pub._click_publish_button.await_count, 3)
        pub._wait_for_manual_publish.assert_awaited_once()

    async def test_manual_cancel_keeps_window_and_does_not_submit(self):
        pub = self.publisher
        pub.page = SimpleNamespace(bring_to_front=AsyncMock(), evaluate=AsyncMock(),
                                   is_closed=AsyncMock(return_value=True), close=AsyncMock())
        result = {}
        await pub._wait_for_manual_publish(result, {"title": "测试素材"})
        self.assertFalse(result["success"])
        self.assertTrue(pub._preserve_page_on_close)
        pub.page.close.assert_not_awaited()
        self.assertEqual(result["failure_reason"], "manual_publish_cancelled")

    async def test_cleanup_preserves_manual_bitbrowser_page(self):
        pub = self.publisher
        page = SimpleNamespace(close=AsyncMock())
        session = SimpleNamespace(detach_async=AsyncMock())
        pub.page = page
        pub._bitbrowser_session = session
        pub._preserve_page_on_close = True
        pub._cleanup_temp_images = Mock()
        pub._release_browser_lock = AsyncMock()
        await pub.close()
        page.close.assert_not_awaited()
        session.detach_async.assert_awaited_once()

    async def test_batch_manual_success_records_and_syncs_without_a_second_publish(self):
        log_service = SimpleNamespace(create_log=AsyncMock(return_value=SimpleNamespace(id=1)), update_log=AsyncMock())
        address = SimpleNamespace(apply_to_item_data=lambda item: item, to_log_fields=lambda: {})
        publisher = SimpleNamespace(publish_item=AsyncMock(return_value={
            "success": True, "message": "人工发布成功", "item_id": "456", "item_url": "https://www.goofish.com/item?id=456",
        }), close=AsyncMock())
        status_service = SimpleNamespace(**{name: AsyncMock() for name in [
            "mark_account_sync_running", "mark_account_sync_result", "mark_account_sync_skipped",
        ]})
        item_service = SimpleNamespace(save_item_sku_config=AsyncMock())
        namespace = dict(self.namespace, PublishLogService=Mock(return_value=log_service),
                         PublishAddressService=Mock(return_value=SimpleNamespace(
                             build_queue_state=AsyncMock(), resolve_publish_address=AsyncMock(return_value=address))),
                         create_xianyu_publisher=Mock(return_value=publisher), STATIC_ROOT=ROOT,
                         PublishBatchStatusService=status_service, ItemService=Mock(return_value=item_service))
        method = textwrap.dedent(load_method_source("backend-web/app/services/publish_execution_service.py",
                                                   "PublishExecutorService", "batch_publish"))
        exec(compile("from __future__ import annotations\n" + method, "batch_publish", "exec"), namespace)
        service = SimpleNamespace(session=Mock(),
                                  _get_account_map=AsyncMock(return_value={"123": SimpleNamespace(cookie="test", show_browser=True)}),
                                  _sync_account_items_after_publish=AsyncMock(return_value={"sync_status": "success"}))
        material = {"id": 3, "title": "测试素材", "sku_config": {"specs": []}}
        result = await namespace["batch_publish"](service, 1, ["123"], [material], "test-batch")
        self.assertEqual(result["success_count"], 1)
        publisher.publish_item.assert_awaited_once()
        log_service.update_log.assert_awaited_once_with(log_id=1, status="success", item_url="https://www.goofish.com/item?id=456", item_id="456")
        service._sync_account_items_after_publish.assert_awaited_once()
        item_service.save_item_sku_config.assert_awaited_once()
        # 关闭人工页面但没有成功时，停止该账号后续素材，避免复用清理接管页。
        publisher.publish_item.reset_mock()
        publisher.publish_item.return_value = {"success": False, "manual_publish_required": True, "message": "未确认成功"}
        await namespace["batch_publish"](service, 1, ["123"], [material, material], "cancel-batch")
        publisher.publish_item.assert_awaited_once()

    async def test_manual_success_requires_matching_owned_item(self):
        pub = self.publisher
        page = SimpleNamespace(bring_to_front=AsyncMock(), evaluate=AsyncMock(),
                               is_closed=Mock(return_value=False), url="https://www.goofish.com/publish?id=999")
        states = iter([
            ("https://www.goofish.com/item?id=999", "别的商品 下架 删除"),
            ("https://www.goofish.com/item?id=456", "测试素材 下架 删除"),
        ])
        async def read(script):
            if "createElement" in script:
                return
            return "测试素材 下架 删除" if "456" in page.url else "别的商品 下架 删除"
        async def sleep(_):
            page.url, _ = next(states)
        page.evaluate.side_effect = read
        self.namespace["asyncio"].sleep.side_effect = sleep
        pub.page = page
        result = {"failure_reason": "unsupported_category"}
        await pub._wait_for_manual_publish(result, {"title": "测试素材"})
        self.assertTrue(result["success"])
        self.assertEqual(result["item_id"], "456")
        self.assertNotIn("failure_reason", result)
        self.assertNotIn("manual_publish_required", result)

    async def test_manual_result_uses_existing_database_log_and_sync(self):
        from sqlalchemy import select
        from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
        from common.db import local_sqlite  # registers SQLite primary key types
        from common.models.publish_log import PublishLog
        from common.services.publish_log_service import PublishLogService

        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(PublishLog.__table__.create)
            maker = async_sessionmaker(engine, expire_on_commit=False)
            log_namespace = dict(self.namespace)
            account = SimpleNamespace(cookie="test", show_browser=True)
            address = SimpleNamespace(apply_to_item_data=lambda item: item, to_log_fields=lambda: {})
            item_service = SimpleNamespace(save_item_sku_config=AsyncMock())
            log_namespace.update(
                PublishLogService=PublishLogService,
                PublishAddressService=Mock(return_value=SimpleNamespace(resolve_publish_address=AsyncMock(return_value=address))),
                _get_account=AsyncMock(return_value=account),
                publish_single_item=AsyncMock(return_value={"success": True, "message": "人工发布成功", "item_id": "456", "item_url": "https://www.goofish.com/item?id=456"}),
                _sync_account_items_after_publish=AsyncMock(return_value={"sync_status": "success"}),
                ItemService=Mock(return_value=item_service),
            )
            tree = ast.parse(read_source("common/services/publish_execution_service.py"))
            function = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "execute_single_publish")
            exec(compile("from __future__ import annotations\n" + ast.unparse(function), "single_publish", "exec"), log_namespace)
            with patch.dict(sys.modules, {"common.db.session": SimpleNamespace(async_session_maker=maker)}):
                async with maker() as session:
                    result = await log_namespace["execute_single_publish"](session, 1, "123", {
                        "title": "测试素材", "price": 8.88, "id": 3, "sku_config": {"specs": []},
                    })
                    log = (await session.execute(select(PublishLog))).scalar_one()
                    await session.refresh(log)
                    self.assertTrue(result["success"])
                    self.assertEqual((log.account_id, log.material_id, log.status, log.item_id), ("123", 3, "success", "456"))
                    self.assertEqual(log.item_url, "https://www.goofish.com/item?id=456")
                    log_namespace["_sync_account_items_after_publish"].assert_awaited_once()
                    item_service.save_item_sku_config.assert_awaited_once()
        finally:
            await engine.dispose()


if __name__ == "__main__":
    unittest.main()
