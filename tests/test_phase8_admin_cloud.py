from __future__ import annotations

import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read_source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


class Phase8AdminCloudTests(unittest.TestCase):
    def test_admin_user_list_exposes_only_masked_authorization_status(self) -> None:
        source = read_source("backend-web/app/api/routes/admin.py")
        tree = ast.parse(source)
        payload_func = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_build_user_payload")
        payload_source = ast.get_source_segment(source, payload_func) or ""

        self.assertIn("_fetch_user_authorization_status", source)
        self.assertIn("xy_activation_logs", source)
        self.assertIn("license_status", payload_source)
        self.assertIn("license_machine_id", payload_source)
        self.assertIn("_mask_machine_id", source)
        self.assertNotIn("generated_code", payload_source)
        self.assertNotIn('"cookie":', payload_source)
        self.assertNotIn("token", payload_source.lower())
        self.assertNotIn("login_password", payload_source)

    def test_admin_cdk_management_reuses_activation_logs_without_full_secret_list(self) -> None:
        source = read_source("backend-web/app/api/routes/activation.py")
        tree = ast.parse(source)
        list_route = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "admin_list_cards")
        serialize_func = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_serialize_admin_card")
        list_source = ast.get_source_segment(source, list_route) or ""
        serialize_source = ast.get_source_segment(source, serialize_func) or ""

        self.assertIn("SQL_LIST_ADMIN_CARDS", source)
        self.assertIn("xy_activation_logs", source)
        self.assertIn('"/admin/cards"', source)
        self.assertIn("_mask_secret", serialize_source)
        self.assertIn("_mask_machine_id", serialize_source)
        self.assertNotIn('"card_code":', serialize_source)
        self.assertNotIn("CREATE TABLE xy_activation_cards", source)
        self.assertNotIn("class ActivationCard", source)
        self.assertIn("summary", list_source)

    def test_version_management_reuses_system_settings_and_enforces_https(self) -> None:
        service_source = read_source("backend-web/app/services/system_setting_service.py")
        route_source = read_source("backend-web/app/api/routes/system_settings.py")
        version_source = read_source("backend-web/app/services/version_service.py")
        version_route_source = read_source("backend-web/app/api/routes/version.py")

        for key in (
            "software.version.latest",
            "software.version.description",
            "software.version.filename",
            "software.version.download_url",
            "software.version.force_update",
        ):
            self.assertIn(key, service_source)
            self.assertIn(key, route_source)
            self.assertIn(key, version_source)
        self.assertIn("check_update_from_managed_settings", version_route_source)
        self.assertIn("更新下载地址必须使用HTTPS", route_source)
        self.assertIn("_is_safe_public_url", version_source)
        self.assertNotIn("CREATE TABLE xy_versions", service_source + route_source + version_source)

    def test_frontend_admin_settings_manage_version_and_cards_are_separate(self) -> None:
        settings_source = read_source("frontend/src/pages/settings/Settings.tsx")
        activation_cards_source = read_source("frontend/src/pages/admin/ActivationCards.tsx")
        activation_api_source = read_source("frontend/src/api/activation.ts")
        app_source = read_source("frontend/src/App.tsx")
        admin_app_source = read_source("frontend/src/AdminApp.tsx")
        navigation_source = read_source("frontend/src/config/navigation.ts")

        self.assertIn("getAdminActivationCards", activation_api_source)
        self.assertIn("card_code_masked", activation_api_source)
        self.assertIn("software.version.latest", settings_source)
        self.assertIn("software.version.download_url", settings_source)
        self.assertIn("版本提示", settings_source)
        self.assertNotIn("卡密状态", settings_source)
        self.assertIn("卡密状态", activation_cards_source)
        self.assertIn('path="admin/activation-cards"', read_source("frontend/src/AdminRoutes.tsx"))
        self.assertIn('path="admin/activation-cards"', admin_app_source)
        self.assertIn("admin-activation-cards", navigation_source)

    def test_settings_sections_are_independent_and_smtp_encryption_is_explicit(self) -> None:
        settings_source = read_source("frontend/src/pages/settings/Settings.tsx")
        settings_types_source = read_source("frontend/src/types/index.ts")
        email_service_source = read_source("backend-web/app/services/email_service.py")
        about_source = read_source("frontend/src/pages/about/About.tsx")
        auth_nav_source = read_source("frontend/src/components/common/AuthNavbar.tsx")
        app_source = read_source("frontend/src/App.tsx")
        admin_app_source = read_source("frontend/src/AdminApp.tsx")

        for section_key in (
            "core",
            "smtp",
            "qrcode",
            "ai",
            "version",
            "appearance",
            "font",
            "branding",
            "footerAd",
            "disclaimer",
            "menu",
            "alipay",
            "withdraw",
            "userExpiry",
            "adFee",
            "distribution",
        ):
            self.assertIn(f"activeAdminSettingsSection === '{section_key}'", settings_source)

        self.assertIn("systemSettingsExpanded", settings_source)
        self.assertIn("const [systemSettingsExpanded, setSystemSettingsExpanded] = useState(true)", settings_source)
        self.assertNotIn("点击展开或收起", settings_source)
        self.assertNotIn("阶段4", settings_source)
        self.assertIn("getSmtpEncryptionMode", settings_source)
        self.assertIn("smtp_use_tls", settings_source)
        self.assertIn("smtp_use_ssl", settings_source)
        self.assertIn("smtp_from_email", settings_source)
        self.assertIn("smtp_from_email?: string", settings_types_source)
        self.assertIn("get_smtp_encryption", email_service_source)
        self.assertIn("use_tls = _parse_optional_bool", email_service_source)
        self.assertIn("use_ssl = _parse_optional_bool", email_service_source)
        self.assertIn("smtp_from_email: Optional[str] = None", email_service_source)
        self.assertIn("sender_email = (smtp_from_email or smtp_user).strip()", email_service_source)
        self.assertIn("server.login(smtp_user, smtp_password)", email_service_source)
        self.assertIn("server.sendmail(sender_email", email_service_source)
        self.assertIn("getQrcodeUrl('wechat')", about_source)
        self.assertNotIn("最新源码", about_source + auth_nav_source + app_source + admin_app_source)
        self.assertNotIn("GetSourceCode", app_source + admin_app_source)
        self.assertNotIn("/get-source-code", auth_nav_source + app_source + admin_app_source)

    def test_cloud_admin_does_not_expose_local_execution_controls(self) -> None:
        cloud_main = read_source("backend-web/cloud_admin_main.py")
        admin_route = read_source("backend-web/app/api/routes/admin.py")
        admin_app = read_source("frontend/src/AdminApp.tsx")
        navigation = read_source("frontend/src/config/navigation.ts")
        settings_page = read_source("frontend/src/pages/settings/Settings.tsx")
        risk_logs = read_source("frontend/src/pages/riskControlLogs/RiskLogs.tsx")
        system_settings = read_source("backend-web/app/api/routes/system_settings.py")
        captcha_route = read_source("backend-web/app/api/routes/captcha.py")
        risk_route = read_source("backend-web/app/api/routes/risk_control_logs.py")

        self.assertIn('os.environ.setdefault("CLOUD_ADMIN_MODE", "true")', cloud_main)
        self.assertNotIn("system_control.router", cloud_main)
        self.assertNotIn("local_execution.router", cloud_main)

        self.assertNotIn("ScheduledTasks", admin_app)
        self.assertNotIn('path="admin/scheduled-tasks"', admin_app)
        self.assertNotIn("DataManagement", admin_app)
        self.assertNotIn('path="admin/data"', admin_app)
        self.assertNotIn("'admin-scheduled-tasks',", navigation)
        self.assertNotIn("'/admin/scheduled-tasks',", navigation)
        self.assertNotIn("'/admin/data',", navigation)
        self.assertLess(navigation.index("key: 'admin-fund-flows'"), navigation.index("key: 'admin-logs'"))
        self.assertLess(navigation.index("key: 'admin-logs'"), navigation.index("key: 'settings'"))

        self.assertIn("showLocalExecutionSettings", settings_page)
        self.assertIn("showLocalExecutionSettings && !user?.is_admin && <ServiceRestartCard />", settings_page)
        self.assertNotIn("showExecutionStrategyControls", risk_logs)
        self.assertNotIn("SliderModeSelector", risk_logs)
        self.assertIn("CLOUD_ADMIN_EXECUTION_SETTING_KEYS", system_settings)
        self.assertIn("云端Admin不配置桌面端执行策略", system_settings)
        self.assertIn("云端Admin不配置桌面端滑块执行策略", captcha_route)
        self.assertIn("云端Admin不配置桌面端滑块执行策略", risk_route)
        self.assertNotIn('@router.get("/scheduled-tasks"', admin_route)
        self.assertNotIn('@router.put("/scheduled-tasks/{task_code}"', admin_route)
        self.assertNotIn('@router.post("/scheduled-tasks/{task_code}/trigger"', admin_route)
        self.assertNotIn('@router.delete("/risk-control-logs"', admin_route)
        self.assertIn("云端Admin不管理桌面端用户业务数据", admin_route)

    def test_phase8_document_records_admin_and_local_boundaries(self) -> None:
        doc = read_source("ELECTRON_LOCAL_CLIENT_PHASE8_ADMIN_CLOUD.md")
        for text in (
            "Admin 云端保留能力",
            "客户端本地继续承载能力",
            "Admin 禁止保存/展示的数据",
            "客户端与 Admin 授权通信边界",
            "阶段 9 进入条件",
        ):
            self.assertIn(text, doc)
        self.assertIn("不触碰阶段 9 打包发布流程", doc)


if __name__ == "__main__":
    unittest.main()
