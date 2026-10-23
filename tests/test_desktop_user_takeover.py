import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read_source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


class DesktopUserTakeoverTests(unittest.TestCase):
    def test_desktop_user_has_local_execution_menu_and_routes(self) -> None:
        navigation = read_source("frontend/src/config/navigation.ts")
        app = read_source("frontend/src/App.tsx")
        settings = read_source("frontend/src/pages/settings/Settings.tsx")
        scheduled_tasks_api = read_source("frontend/src/api/scheduledTasks.ts")
        risk_logs_api = read_source("frontend/src/api/riskControlLogs.ts")
        risk_logs = read_source("frontend/src/pages/riskControlLogs/RiskLogs.tsx")

        self.assertIn("localOnly?: boolean", navigation)
        self.assertIn("key: 'local-settings'", navigation)
        self.assertIn("key: 'local-scheduled-tasks'", navigation)
        self.assertIn("entry.localOnly && !isExeMode", navigation)
        self.assertIn('path="local-settings"', app)
        self.assertIn('path="local-scheduled-tasks"', app)
        self.assertIn("import('@/pages/localExecution/ScheduledTasks')", app)
        self.assertIn("import('@/pages/riskControlLogs/RiskLogs')", app)
        self.assertIn("Boolean(user?.is_admin) || isExeMode", settings)
        self.assertIn("const canManageSettings", settings)
        self.assertIn("!user?.is_admin &&", settings)
        self.assertIn("LOCAL_EXECUTION_PREFIX = '/api/v1/local-execution'", scheduled_tasks_api)
        self.assertNotIn("ADMIN_PREFIX", scheduled_tasks_api)
        self.assertIn("getRiskLogs", risk_logs_api)
        self.assertIn("clearRiskLogs", risk_logs_api)
        self.assertNotIn("ADMIN_PREFIX", risk_logs_api)
        self.assertIn("getAccountDetails", risk_logs)
        self.assertNotIn("getAdminAccountDetails", risk_logs)
        self.assertIn("{user?.is_admin ? (", risk_logs)

    def test_backend_local_execution_controls_accept_local_user_only(self) -> None:
        deps = read_source("backend-web/app/api/deps.py")
        bootstrap = read_source("backend-web/_bootstrap.py")
        exports = read_source("backend-web/app/api/routes/_exports.py")
        local_execution = read_source("backend-web/app/api/routes/local_execution.py")
        system_control = read_source("backend-web/app/api/routes/system_control.py")
        system_settings = read_source("backend-web/app/api/routes/system_settings.py")
        admin = read_source("backend-web/app/api/routes/admin.py")
        captcha = read_source("backend-web/app/api/routes/captcha.py")
        risk_control_logs = read_source("backend-web/app/api/routes/risk_control_logs.py")

        self.assertIn("get_current_local_execution_user", deps)
        self.assertIn('os.environ.get("LOCAL_CLIENT_MODE"', deps)
        self.assertIn("if is_local_client:", deps)
        self.assertNotIn('os.environ.get("CLOUD_ADMIN_MODE"', deps)
        self.assertIn("Local execution privileges required", deps)

        self.assertIn('"/api/v1/system-settings"', bootstrap)
        self.assertIn('"/api/v1/system-control"', bootstrap)
        self.assertIn('"/api/v1/local-execution"', bootstrap)
        self.assertNotIn('"/api/v1/admin/scheduled-tasks"', bootstrap)
        self.assertIn('"/api/v1/risk-control-logs"', bootstrap)
        self.assertIn('"/api/v1/captcha/remote-config"', bootstrap)
        self.assertIn("api_router.include_router(local_execution.router", exports)
        self.assertIn('APIRouter(prefix="/local-execution"', local_execution)
        self.assertGreaterEqual(local_execution.count("deps.get_current_local_execution_user"), 3)

        self.assertIn("get_current_local_execution_user", system_control)
        self.assertNotIn("get_current_admin_user", system_control)

        self.assertIn("NON_ADMIN_ALLOWED_KEYS | CLOUD_ADMIN_EXECUTION_SETTING_KEYS", system_settings)
        self.assertIn("桌面端用户只能配置本地执行策略", system_settings)
        self.assertIn("deps.get_current_local_execution_user", system_settings)

        self.assertNotIn("deps.get_current_local_execution_user", admin)
        self.assertNotIn('@router.get("/scheduled-tasks"', admin)
        self.assertNotIn('@router.put("/scheduled-tasks/{task_code}"', admin)
        self.assertNotIn('@router.post("/scheduled-tasks/{task_code}/trigger"', admin)
        self.assertNotIn('@router.delete("/risk-control-logs"', admin)
        self.assertIn("deps.get_current_local_execution_user", captcha)
        self.assertIn("deps.get_current_local_execution_user", risk_control_logs)
        self.assertIn('@router.delete("/risk-control-logs"', risk_control_logs)


if __name__ == "__main__":
    unittest.main()
