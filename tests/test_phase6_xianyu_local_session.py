from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def read_source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


class Phase6XianyuLocalSessionTests(unittest.TestCase):
    def test_existing_account_and_token_tables_are_reused_for_local_sqlite(self) -> None:
        account_source = read_source("common/models/xy_account.py")
        token_source = read_source("common/models/token_cache.py")
        sqlite_source = read_source("common/db/local_sqlite.py")

        self.assertIn('__tablename__ = "xy_accounts"', account_source)
        self.assertIn("cookie: Mapped[str]", account_source)
        self.assertIn("login_password", account_source)
        self.assertIn('__tablename__ = "xy_token_cache"', token_source)
        self.assertIn("Base.metadata.create_all", sqlite_source)
        self.assertIn('data_dir / "browser_profile"', sqlite_source)

    def test_local_browser_profile_paths_use_phase1_directory(self) -> None:
        service_source = read_source("launcher/service_manager.py")
        renew_source = read_source("common/services/cookie_renew_browser_service.py")
        slider_source = read_source("common/services/captcha/slider_stealth.py")
        drission_source = read_source("common/services/captcha/drissionpage_slider.py")
        real_mouse_source = read_source("common/services/captcha/real_mouse_slider.py")
        cleanup_source = read_source("scheduler/app/services/scheduler/cleanup_browser_data_task.py")
        search_source = read_source("backend-web/app/services/search/browser.py")

        self.assertIn('"LOCAL_BROWSER_PROFILE_DIR"', service_source)
        self.assertIn("get_account_browser_profile_dir", renew_source)
        self.assertIn("get_account_browser_profile_dir", slider_source)
        self.assertIn("get_browser_profile_root() / \"slider_sessions\"", slider_source)
        self.assertIn("get_account_browser_profile_dir", drission_source)
        self.assertIn("get_browser_profile_root() / \"real_mouse_shared\"", real_mouse_source)
        self.assertIn("get_browser_profile_root()", cleanup_source)
        self.assertIn('search_cache_', search_source)

    def test_local_client_paths_resolve_to_data_browser_profile_when_enabled(self) -> None:
        from common.utils.local_client_paths import (
            get_account_browser_profile_dir,
            get_browser_profile_root,
            is_explicit_local_client_mode,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(
                os.environ,
                {
                    "LOCAL_CLIENT_MODE": "true",
                    "LOCAL_CLIENT_DATA_DIR": tmpdir,
                    "LOCAL_BROWSER_PROFILE_DIR": "",
                },
                clear=False,
            ):
                self.assertTrue(is_explicit_local_client_mode())
                self.assertEqual(get_browser_profile_root(), Path(tmpdir) / "browser_profile")
                self.assertEqual(
                    get_account_browser_profile_dir("abc"),
                    Path(tmpdir) / "browser_profile" / "user_abc",
                )

    def test_local_client_blocks_remote_token_and_external_cookie_sync(self) -> None:
        remote_source = read_source("common/services/remote_token_api.py")
        external_source = read_source("backend-web/app/api/routes/external_cookie.py")

        self.assertIn("is_explicit_local_client_mode", remote_source)
        self.assertIn("本地客户端模式不使用远程 Token 接口", remote_source)
        self.assertIn("is_explicit_local_client_mode", external_source)
        self.assertIn("本地客户端模式不开放外部 Cookie 同步", external_source)

    def test_qr_and_password_login_still_use_existing_account_service(self) -> None:
        qr_source = read_source("backend-web/app/api/routes/qr_login.py")
        password_source = read_source("backend-web/app/api/routes/password_login.py")

        self.assertIn("AccountService", qr_source)
        self.assertIn("upsert_account_from_qr", qr_source)
        self.assertIn("qr_login_manager.generate_qr_code", qr_source)
        self.assertIn("password_login_manager.start", password_source)
        self.assertIn("_proxy_ws_login", password_source)
        self.assertNotIn("CREATE TABLE xy_xianyu_accounts", qr_source + password_source)

    def test_automatic_password_recovery_uses_browser_login(self) -> None:
        backend_password_source = read_source("backend-web/app/api/routes/password_login.py")
        token_manager_source = read_source("websocket/app/services/xianyu/cookie_token_manager.py")
        internal_source = read_source("websocket/app/api/routes/internal.py")

        self.assertIn("show_browser: bool = False", backend_password_source)
        self.assertNotIn('@router.post("/internal-refresh/{account_id}")', backend_password_source)
        self.assertIn("login_with_password_playwright", token_manager_source)
        self.assertNotIn("request_protocol_password_login", token_manager_source)
        self.assertIn("login_with_password_playwright", internal_source)
        self.assertNotIn("转交 Backend-Web 协议密码登录", internal_source)


if __name__ == "__main__":
    unittest.main()
