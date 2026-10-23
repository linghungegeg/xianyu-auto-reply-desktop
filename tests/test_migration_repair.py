from __future__ import annotations

import ast
import asyncio
import hashlib
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import types
import unittest
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import httpx

ROOT = Path(__file__).resolve().parents[1]


def load_module(relative: str) -> types.ModuleType:
    source = ROOT / relative
    tree = ast.parse(source.read_text(encoding="utf-8"))
    tree.body = [node for node in tree.body
                 if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
                         and isinstance(node.value.func, ast.Name) and node.value.func.id == "_load_persisted_state")
                 and not (isinstance(node, ast.ImportFrom) and (node.module or "").startswith("app."))]
    module = types.ModuleType("migration_test_" + source.stem)
    module.__file__ = str(source)
    sys.modules[module.__name__] = module
    exec(compile(tree, str(source), "exec"), module.__dict__)
    return module


def make_manifest(files: dict[str, bytes], version: str = "3.0.2") -> dict:
    return {"format": 2, "version": version, "python_magic": importlib.util.MAGIC_NUMBER.hex(),
            "source_revision": "test-revision", "source_hashes": {"common/test.py": "a" * 64},
            "files": {name: {"md5": hashlib.md5(raw).hexdigest(), "size": len(raw)} for name, raw in files.items()}}


def make_zip(files: dict[str, bytes], manifest: dict) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, raw in files.items():
            archive.writestr(name, raw)
        archive.writestr("manifest.json", json.dumps(manifest))
    return stream.getvalue()


class HotfixTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hotfix = load_module("backend-web/app/services/hotfix_service.py")
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.hotfix._project_root = lambda: self.root
        self.hotfix._backup_root = lambda: self.root / "data/backup"
        self.hotfix._release_dir = lambda: self.root / "published"
        self.hotfix._release_dir().mkdir()
        self.files = {"common/test.py": b"value = 2\n"}
        self.manifest = make_manifest(self.files)

    def tearDown(self):
        self.temporary.cleanup()

    def stage(self):
        stage = self.root / "stage"
        for relative, raw in self.files.items():
            destination = stage / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(raw)
        (stage / "manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        return stage

    async def test_publish_rejects_bad_hash_and_mismatched_version(self):
        self.manifest["files"]["common/test.py"]["md5"] = "0" * 32
        result = await self.hotfix.store_published_package(filename="hotfix-v3.0.2.zip", payload=make_zip(self.files, self.manifest), version="3.0.2")
        self.assertFalse(result["success"])
        self.manifest = make_manifest(self.files)
        result = await self.hotfix.store_published_package(filename="hotfix-v3.0.3.zip", payload=make_zip(self.files, self.manifest), version="3.0.3")
        self.assertFalse(result["success"])
        self.assertFalse((self.hotfix._release_dir() / "version.json").exists())

    async def test_publish_and_apply_valid_package(self):
        result = await self.hotfix.store_published_package(filename="hotfix-v3.0.2.zip", payload=make_zip(self.files, self.manifest), version="3.0.2")
        self.assertTrue(result["success"])
        stage = self.stage()
        result = await self.hotfix.apply_staged(str(stage), "3.0.2")
        self.assertTrue(result["success"])
        self.assertEqual((self.root / "common/test.py").read_bytes(), self.files["common/test.py"])
        self.assertEqual(self.hotfix.get_hotfix_status()["stage"], "restarting")
        self.assertEqual(self.hotfix.get_applied_versions(), [])

    async def test_apply_rejects_tampered_cache(self):
        stage = self.stage()
        (stage / "common/test.py").write_text("tampered", encoding="utf-8")
        result = await self.hotfix.apply_staged(str(stage), "3.0.2")
        self.assertFalse(result["success"])
        self.assertFalse((self.root / "common/test.py").exists())

    async def test_apply_rolls_back_all_files_on_replace_failure(self):
        stage = self.stage()
        destination = self.root / "common/test.py"
        destination.parent.mkdir()
        destination.write_bytes(b"original")
        original_replace = os.replace
        def fail_update(source, target):
            if str(source).endswith(".hotfix_tmp"):
                raise OSError("simulated write failure")
            return original_replace(source, target)
        with patch.object(self.hotfix.os, "replace", side_effect=fail_update):
            result = await self.hotfix.apply_staged(str(stage), "3.0.2")
        self.assertFalse(result["success"])
        self.assertEqual(destination.read_bytes(), b"original")

    def test_interrupted_apply_recovers_before_runtime_starts(self):
        destination = self.root / "common/test.py"
        destination.parent.mkdir()
        destination.write_bytes(b"partial-update")
        backup = self.hotfix._backup_root() / "3.0.2/common/test.py"
        backup.parent.mkdir(parents=True)
        backup.write_bytes(b"original")
        self.hotfix._write_json_atomic(self.root / "data/hotfix_transaction.json", {"stage": "applying", "manifest": self.manifest, "existing": ["common/test.py"]})
        self.assertTrue(self.hotfix.recover_interrupted_apply())
        self.assertEqual(destination.read_bytes(), b"original")
        self.assertFalse(self.hotfix.recover_interrupted_apply())

    async def test_failed_restart_never_marks_version_applied(self):
        context = types.SimpleNamespace(available=True, _request=AsyncMock(side_effect=RuntimeError("restart failed")))
        with patch("common.services.electron_account_context.get_electron_account_context", return_value=context):
            result = await self.hotfix.restart_services_after_hotfix()
        self.assertFalse(result["success"])
        self.assertEqual(self.hotfix.get_hotfix_status()["stage"], "failed")
        self.assertEqual(self.hotfix.get_applied_versions(), [])

    async def test_finish_restart_requires_all_service_versions_and_disk_integrity(self):
        self.hotfix._apply_files_sync(self.stage(), self.manifest, "3.0.2")
        self.hotfix._state.update(stage="restarting", version="3.0.2", restart_pid=-1, restart_deadline=time.time() + 3)
        self.hotfix._current_version = lambda: "3.0.2"
        original_client = httpx.AsyncClient
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"data": {"version": "3.0.2", "database": "connected"}}))
        with patch.object(self.hotfix.httpx, "AsyncClient", side_effect=lambda **kwargs: original_client(transport=transport, **kwargs)):
            self.assertTrue(await self.hotfix.finish_pending_restart())
        self.assertEqual(self.hotfix.get_hotfix_status()["stage"], "done")
        self.assertEqual(self.hotfix.get_applied_versions(), ["3.0.2"])

    async def test_no_downgrade_or_same_version_update(self):
        comparison = types.ModuleType("app.services.version_service")
        comparison._compare_versions = lambda current, remote: tuple(map(int, remote.split("."))) > tuple(map(int, current.split(".")))
        self.hotfix._read_local_published_version_json = lambda: {"version": "3.0.2", "hotfix": {"filename": "hotfix-v3.0.2.zip"}}
        with patch.dict(sys.modules, {"app.services.version_service": comparison}):
            self.assertFalse((await self.hotfix.check_hotfix_availability("3.0.2"))["available"])
            self.assertFalse((await self.hotfix.check_hotfix_availability("3.0.3"))["available"])
            self.assertTrue((await self.hotfix.check_hotfix_availability("3.0.1"))["available"])

    def test_manifest_blocks_path_escape_nested_data_and_wrong_runtime(self):
        for relative in ["common/../data/test.py", "common/data/test.py", "common/C:/test.py", "/common/test.py", "frontend/src/test.ts"]:
            manifest = make_manifest({relative: b"test"})
            self.assertIsNotNone(self.hotfix._validate_manifest(manifest))
        self.manifest["python_magic"] = "00000000"
        self.assertIsNotNone(self.hotfix._validate_manifest(self.manifest))

    def test_legacy_published_package_is_not_offered(self):
        published = self.hotfix._release_dir()
        legacy = {"version": "3.0.1", "files": {"common/test.py": {"md5": "0" * 32}}}
        (published / "hotfix-v3.0.1.zip").write_bytes(make_zip({"common/test.py": b"old"}, legacy))
        (published / "version.json").write_text(json.dumps({"version": "3.0.1", "hotfix": {"filename": "hotfix-v3.0.1.zip"}}), encoding="utf-8")
        result = self.hotfix.read_published_manifest()
        self.assertIsNone(result["hotfix"])
        self.assertIn("完整安装包", result["error"])

    async def test_cloud_operations_do_not_import_client_only_background_module(self):
        from common.schemas.common import ApiResponse

        tree = ast.parse((ROOT / "backend-web/app/api/routes/version.py").read_text(encoding="utf-8"))
        functions = [node for node in tree.body if isinstance(node, ast.AsyncFunctionDef)
                     and node.name in {"download_hotfix_api", "apply_hotfix_api"}]
        for node in functions:
            node.decorator_list = []
        namespace = {"ApiResponse": ApiResponse}
        future = ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0)
        module = ast.fix_missing_locations(ast.Module(body=[future, *functions], type_ignores=[]))
        exec(compile(module, "cloud_operations", "exec"), namespace)
        settings = types.ModuleType("app.core.config")
        settings.get_settings = lambda: types.SimpleNamespace(local_client_mode=False)
        services = types.ModuleType("app.services")
        services.hotfix_service = types.SimpleNamespace(get_hotfix_status=Mock())
        modules = {"app": types.ModuleType("app"), "app.services": services,
                   "app.core": types.ModuleType("app.core"), "app.core.config": settings,
                   "common.utils.background_task": None}
        with patch.dict(sys.modules, modules):
            for name in ["download_hotfix_api", "apply_hotfix_api"]:
                result = await namespace[name]()
                self.assertFalse(result.success)
                self.assertIn("桌面客户端", result.message)
        services.hotfix_service.get_hotfix_status.assert_not_called()

    async def test_operation_lock_blocks_concurrent_apply(self):
        self.hotfix._operation_lock.acquire()
        try:
            result = await self.hotfix.apply_staged(str(self.stage()), "3.0.2")
            self.assertFalse(result["success"])
        finally:
            self.hotfix._operation_lock.release()


class BridgeAndCookieTests(unittest.IsolatedAsyncioTestCase):
    async def test_order_bridge_preserves_data_and_amount(self):
        from common.services.order_service import call_bridge_mtop, OrderDetailService
        payload = {"ret": ["SUCCESS::ok"], "ok": True, "data": {"components": [{"render": "orderInfoVO", "data": {"itemInfo": {"price": "1.00"}}}]}}
        with patch("common.services.mtop_gateway.call_mtop_via_bridge", new=AsyncMock(return_value=payload)):
            result = await call_bridge_mtop("test-account", "mtop.test", {})
        detail = OrderDetailService("test-account", "")._parse_order_detail_response("test-order", result)
        self.assertEqual(detail["amount"], "1.00")

    async def test_business_error_is_not_a_transport_error(self):
        from common.services.electron_account_context import ElectronAccountContextClient
        from common.services.mtop_gateway import call_mtop
        context = ElectronAccountContextClient()
        context._base_url = "http://127.0.0.1:1"
        context._token = "test-only"
        payload = {"success": False, "data": {"ok": False, "ret": ["ORDER_ALREADY_DELIVERY::已发货成功"]}}
        original_client = httpx.AsyncClient
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
        fallback = AsyncMock()
        with patch("common.services.electron_account_context.httpx.AsyncClient", side_effect=lambda **kwargs: original_client(transport=transport, **kwargs)), patch("common.services.mtop_gateway.get_electron_account_context", return_value=context):
            result = await call_mtop("test-account", "mtop.test", {}, http_fallback=fallback)
        self.assertEqual(result["ret"], payload["data"]["ret"])
        fallback.assert_not_called()

    async def test_network_failure_does_not_require_password_login(self):
        from common.services.cookie_renew_api_service import CookieRenewApiService
        from common.services.cookie_renew_browser_service import CookieRenewBrowserResult
        service = CookieRenewApiService()
        api_result = {"long_login_has_cookies": False, "new_cookies_str": "unb=test", "api_message": "DNS failed", "response_text": "", "login_expired": False}
        with patch.object(service, "_do_api_renew_with_retry", new=AsyncMock(return_value=api_result)), patch("common.services.cookie_renew_browser_service.cookie_renew_browser_service.renew", new=AsyncMock(return_value=CookieRenewBrowserResult(success=False, message="window unavailable"))):
            result = await service.renew("unb=test", "test-account", source="scheduled_task")
        self.assertFalse(result.need_password_login)
        self.assertFalse(result.success)
        self.assertTrue(service._is_login_expired('{"ret":["FAIL_SYS_SESSION_EXPIRED"]}'))
        self.assertFalse(service._is_login_expired("Cannot connect to host"))

    async def test_cookie_commit_syncs_existing_partition(self):
        from common.services.account_cookie_service import save_account_cookie
        account = types.SimpleNamespace(account_id="test-account", metadata_json={})
        session = types.SimpleNamespace(add=Mock(), commit=AsyncMock())
        context = types.SimpleNamespace(available=True, sync_cookies=AsyncMock())
        with patch("common.services.electron_account_context.get_electron_account_context", return_value=context):
            await save_account_cookie(session, account, "unb=test")
        context.sync_cookies.assert_awaited_once_with("test-account", "unb=test")
        session.commit.assert_awaited_once()

    def test_automatic_recovery_excludes_manual_disable(self):
        scheduler = load_module("scheduler/app/services/scheduler/api_cookie_renew_task.py")
        service = scheduler.ApiCookieRenewTaskService()
        self.assertTrue(service._is_disabled_account(types.SimpleNamespace(status="disabled", disable_reason="Session过期且未配置密码，自动禁用")))
        self.assertFalse(service._is_disabled_account(types.SimpleNamespace(status="disabled", disable_reason="手动停用")))
        self.assertFalse(service._is_disabled_account(types.SimpleNamespace(status="inactive", disable_reason="Session过期且未配置密码，自动禁用")))

    def test_account_page_is_bound_to_target_and_not_closed(self):
        from common.utils.browser_client import BuiltinBrowserSession
        from common.utils.browser_compat.sync import SyncContext
        from common.utils.browser_orchestration import teardown_browser_stack_sync
        page_a = types.SimpleNamespace(_tab=types.SimpleNamespace(tab_id="target-a"), is_closed=lambda: False)
        page_b = types.SimpleNamespace(_tab=types.SimpleNamespace(tab_id="target-b"), is_closed=lambda: False, close=Mock())
        browser = types.SimpleNamespace(_list_page_tabs=lambda: [], close=Mock())
        context = SyncContext(browser, [page_a, page_b])
        session = BuiltinBrowserSession(browser, context)
        response = httpx.Response(200, json={"success": True, "data": {"account_id": "B", "target_id": "target-b"}}, request=httpx.Request("POST", "http://127.0.0.1/state"))
        client = Mock()
        client.__enter__ = Mock(return_value=types.SimpleNamespace(post=Mock(return_value=response)))
        client.__exit__ = Mock(return_value=False)
        with patch("common.services.bridge_credentials.ensure_bridge_credentials", return_value=True), patch("httpx.Client", return_value=client):
            self.assertIs(session.ensure_account_page("B"), page_b)
        self.assertEqual(context.pages, [page_b])
        teardown_browser_stack_sync(page=page_b, bitbrowser_session=session)
        page_b.close.assert_not_called()

    async def test_delivery_waits_for_amount_and_blocks_unknown_or_invalid_amount(self):
        tree = ast.parse((ROOT / "websocket/app/services/xianyu/auto_delivery_handler.py").read_text(encoding="utf-8"))
        method = next(node for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef) and node.name == "_handle_auto_delivery")
        namespace = {"logger": Mock()}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])), "amount_guard", "exec"), namespace)
        scenarios = [
            ([{"amount": 0}, {"amount": "1.00"}], False, True),
            ([{"amount": None}, {"amount": None}], True, True),
            ([{"amount": 0}, {"amount": 0}], True, True),
            ([{"amount": "NaN"}], True, False),
            ([{"amount": "Infinity"}], True, False),
            (RuntimeError("database unavailable"), True, False),
        ]
        for values, blocked, refreshed in scenarios:
            with self.subTest(values=values):
                handler = types.SimpleNamespace(cookie_id="test-account", cookies_str="test-only", _safe_str=str,
                                                _update_delivery_fail_reason=AsyncMock())
                details = types.SimpleNamespace(fetch_and_update_order_detail=AsyncMock(return_value=True))
                with patch("common.db.compat.db_manager.get_order_by_id", side_effect=values), patch("common.services.order_service.OrderDetailService", return_value=details):
                    await namespace["_handle_auto_delivery"](handler, None, {}, "buyer", "buyer-id", "未知商品", "chat", "test",
                                                            override_order_id="order-id", pre_check_result={"action": "block"})
                self.assertEqual(handler._update_delivery_fail_reason.await_count, int(blocked))
                self.assertEqual(details.fetch_and_update_order_detail.await_count, int(refreshed))

    def test_bytecode_restart_uses_existing_entry(self):
        from common.utils.service_restart import _build_start_command
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "backend-web").mkdir()
            (root / "backend-web/main.pyc").write_bytes(b"test")
            with patch("common.utils.service_restart.get_project_root", return_value=root), patch("common.utils.service_restart.is_frozen", return_value=False):
                self.assertEqual(_build_start_command("backend-web")[-1], str(root / "backend-web/main.pyc"))


class ChatImReuseTests(unittest.IsolatedAsyncioTestCase):
    def manager_module(self, status_responses):
        client = types.SimpleNamespace(get_account_status=AsyncMock(side_effect=status_responses),
                                       start_account_websocket=AsyncMock(return_value={"success": True}))
        service = types.ModuleType("app.services.websocket_client")
        service.websocket_client = client
        parent = types.ModuleType("app.services")
        with patch.dict(sys.modules, {"app": types.ModuleType("app"), "app.services": parent,
                                     "app.services.websocket_client": service}):
            spec = importlib.util.spec_from_file_location("test_im_session_manager", ROOT / "backend-web/app/services/chat_new/im_session_manager.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        return module, client

    async def test_opening_chat_reuses_running_im_without_navigation_or_restart(self):
        module, service = self.manager_module([{"success": True, "data": {"is_connected": True}}])
        manager = module.ImSessionManager()
        manager._get_account_context = AsyncMock(return_value=(1, "unb=test"))
        context = types.SimpleNamespace(available=True, sync_cookies=AsyncMock(), open_account_context=AsyncMock())
        with patch("common.services.electron_account_context.get_electron_account_context", return_value=context):
            result = await manager.get_or_connect("test-account")
        self.assertTrue(result.is_connected)
        service.start_account_websocket.assert_not_called()
        context.sync_cookies.assert_not_called()
        context.open_account_context.assert_not_called()

    async def test_disconnected_im_syncs_cookie_and_starts_once_without_homepage_navigation(self):
        module, service = self.manager_module([{"success": True, "data": {"is_connected": False}},
                                              {"success": True, "data": {"is_connected": True}}])
        manager = module.ImSessionManager()
        manager._get_account_context = AsyncMock(return_value=(1, "unb=test"))
        context = types.SimpleNamespace(available=True, sync_cookies=AsyncMock(), open_account_context=AsyncMock())
        with patch("common.services.electron_account_context.get_electron_account_context", return_value=context):
            result = await manager.get_or_connect("test-account")
        self.assertTrue(result.is_connected)
        service.start_account_websocket.assert_awaited_once_with("test-account")
        context.sync_cookies.assert_awaited_once_with("test-account", "unb=test")
        context.open_account_context.assert_not_called()

    def test_reused_electron_stream_revalidates_socket_before_ready(self):
        source = (ROOT / "electron/main.cjs").read_text(encoding="utf-8")
        block = source[source.index("async function openAccountContextImStream"):source.index("async function sendAccountContextImFrame")]
        reused = block[block.index("if (existingStream) {"):block.index("const browserWindow =")]
        self.assertLess(reused.index("await waitForAccountContextImSocket"), reused.index("event: 'ready'"))
        self.assertIn("return await openAccountContextImStream({ accountId, response, show })", reused)
        send = source[source.index("async function sendAccountContextImFrame"):source.index("function detectAccountDetailCaptcha")]
        self.assertLess(send.index("stopAccountContextImStream(accountId)"), send.index("throw new Error(failureMessage)"))


class FeishuStartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_listener_initialization_does_not_block_event_loop(self):
        import threading
        from common.services import feishu_listener_bootstrap as bootstrap
        channel = types.SimpleNamespace(config_payload={"app_id": "test-app", "app_secret": "test-only"}, name="test-channel")
        session = types.SimpleNamespace(execute=AsyncMock(return_value=types.SimpleNamespace(scalars=lambda: types.SimpleNamespace(all=lambda: [channel]))))
        manager = AsyncMock()
        manager.__aenter__.return_value = session
        entered = threading.Event()
        release = threading.Event()
        def slow_listener(*args):
            entered.set()
            release.wait(3)
            return True
        with patch.object(bootstrap, "async_session_maker", return_value=manager), patch.object(bootstrap, "is_listener_running", return_value=False), patch.object(bootstrap, "start_event_listener", side_effect=slow_listener):
            task = asyncio.create_task(bootstrap.start_configured_listeners())
            try:
                for attempt in range(100):
                    if entered.is_set():
                        break
                    await asyncio.sleep(0.01)
                self.assertTrue(entered.is_set())
                self.assertFalse(task.done())
                self.assertFalse(release.is_set())
                await asyncio.wait_for(asyncio.sleep(0.01), timeout=0.2)
            finally:
                release.set()
            self.assertEqual(await task, 1)

    def test_optional_listener_is_not_awaited_before_backend_ready(self):
        tree = ast.parse((ROOT / "backend-web/_bootstrap.py").read_text(encoding="utf-8"))
        lifespan = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "lifespan")
        assigned = [node for node in lifespan.body if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == "feishu_startup_task" for target in node.targets)]
        self.assertEqual(len(assigned), 1)
        self.assertEqual(ast.unparse(assigned[0].value), "asyncio.create_task(start_feishu_listeners())")
        before_yield = lifespan.body[:next(index for index, node in enumerate(lifespan.body) if isinstance(node, ast.Expr) and isinstance(node.value, ast.Yield))]
        self.assertFalse(any(isinstance(node, ast.Expr) and isinstance(node.value, ast.Await)
                             and "feishu" in ast.unparse(node.value).lower() for node in before_yield))


class MonitorAndPublishTests(unittest.IsolatedAsyncioTestCase):
    async def test_selected_monitor_account_and_cross_day_counter(self):
        module = load_module("scheduler/app/services/scheduler/monitor_task.py")
        service = module.MonitorTaskService()
        from datetime import datetime
        task = types.SimpleNamespace(is_enabled=True, is_deleted=False, today_run_count=24, today_run_date="2026-10-08", interval_minutes=10)
        session = types.SimpleNamespace(get=AsyncMock(return_value=task), commit=AsyncMock())
        manager = AsyncMock()
        manager.__aenter__.return_value = session
        collector = types.SimpleNamespace(run_once=AsyncMock(return_value={"success": True}))
        with patch.object(module, "async_session_maker", return_value=manager), patch.object(module, "MonitorCollector", return_value=collector), patch.object(module, "get_beijing_now_naive", return_value=datetime(2026, 10, 9, 8)):
            await service._run_single(1, "B")
        collector.run_once.assert_awaited_once_with(task, trigger_type="auto", account_id="B")
        self.assertEqual(task.today_run_count, 1)

    async def test_running_publish_recovers_without_republishing(self):
        from common.services.scheduled_publish_service import ScheduledPublishService
        task = types.SimpleNamespace(status="running", publish_log_id=None)
        session = types.SimpleNamespace(scalars=AsyncMock(return_value=[task]), commit=AsyncMock())
        service = ScheduledPublishService(session)
        self.assertEqual(await service.recover_interrupted(), 1)
        self.assertEqual(task.status, "manual_required")
        self.assertIn("避免重复发布", task.last_error)


if __name__ == "__main__":
    unittest.main()
