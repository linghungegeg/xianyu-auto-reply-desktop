from __future__ import annotations

import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read_source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


class Stage5AdminBillingActivationTests(unittest.TestCase):
    def test_ai_task_service_charges_once_with_existing_balance_and_flow(self) -> None:
        source = read_source("common/services/ai_task_service.py")
        tree = ast.parse(source)
        service = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "AITaskService")
        method = next(node for node in service.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "charge_task_once")
        calls = [
            node
            for node in ast.walk(method)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        ]
        self.assertIn("FundFlow", {node.func.id for node in calls})
        self.assertIn("UserSetting", source)
        self.assertIn("before_commit", source)
        self.assertIn('task.charge_status == "charged"', source)
        self.assertIn('task.charge_status = "charged"', source)
        self.assertIn('task.charge_status = "failed"', source)
        self.assertIn('description=f"AI生成扣费', source)

    def test_material_generation_uses_stage5_settings_and_same_task_charge(self) -> None:
        source = read_source("backend-web/app/api/routes/product_publish.py")
        tree = ast.parse(source)
        route = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "generate_material_ai")
        call_attrs = [
            node.func.attr
            for node in ast.walk(route)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        ]
        self.assertEqual(source.count("task_service.create_task("), 1)
        self.assertEqual(call_attrs.count("run_with_fallback"), 1)
        self.assertIn("charge_task_once", call_attrs)
        self.assertIn("_material_ai_task_id", source)
        self.assertIn("request_id", source)
        self.assertIn('stage5_settings["failover_enabled"]', source)
        self.assertIn('timeout_seconds=stage5_settings["timeout_seconds"]', source)
        self.assertIn("_load_material_image_ai_settings", source)
        self.assertIn('"请先在系统设置中配置AI图片主通道"', source)
        self.assertIn("before_commit=lambda: persist_material_result(generated_payload)", source)
        self.assertIn("async def persist_material_result", source)
        self.assertIn("账号已到期，请重新激活或续期后再使用AI生成", source)

    def test_stage5_system_settings_stay_in_existing_settings_table(self) -> None:
        service_source = read_source("backend-web/app/services/system_setting_service.py")
        route_source = read_source("backend-web/app/api/routes/system_settings.py")
        for key in (
            "ai.timeout_seconds",
            "ai.failover_enabled",
            "ai.price.content",
            "ai.price.image",
            "ai.text.api_key",
            "ai.text.fallback.api_key",
            "ai.image.api_key",
            "ai.image.fallback.api_key",
        ):
            self.assertIn(key, service_source)
            self.assertIn(key, route_source)
        self.assertNotIn('"ai.timeout_seconds",\n    "user.renew_month_price"', route_source)
        self.assertNotIn('"ai.price.content"', read_source("common/models/system_setting.py"))

    def test_global_text_ai_settings_include_openai_reasoning_effort(self) -> None:
        system_service_source = read_source("backend-web/app/services/system_setting_service.py")
        system_route_source = read_source("backend-web/app/api/routes/system_settings.py")
        provider_source = read_source("common/services/ai_provider_service.py")
        settings_page_source = read_source("frontend/src/pages/settings/Settings.tsx")

        for source in (system_service_source, system_route_source, settings_page_source):
            self.assertIn("ai.text.reasoning_effort", source)
        self.assertIn('"ai.text.reasoning_effort": ("", "AI文案主通道推理等级")', system_service_source)
        self.assertIn('"reasoning_effort": reasoning_effort', provider_source)

    def test_activation_cards_reuse_activation_logs_and_mask_sensitive_values(self) -> None:
        source = read_source("backend-web/app/api/routes/activation.py")
        self.assertIn("SQL_INSERT_CARD", source)
        self.assertIn("xy_activation_logs", source)
        self.assertIn('Literal["hour", "day", "week", "month", "quarter", "year"]', source)
        self.assertIn("SQL_UPDATE_CARD_REDEEMED", source)
        self.assertIn("SQL_UPDATE_CARD_REBIND", source)
        self.assertIn('"/client/redeem"', source)
        self.assertIn('"/client/status"', source)
        self.assertIn('"/client/rebind"', source)
        self.assertIn('"card_code": plain_code', source)
        self.assertIn("_mask_secret(row.generated_code)", source)
        self.assertIn("_mask_machine_id(req.machine_id)", source)
        self.assertNotIn('"card_code": code', source)
        self.assertNotIn("CREATE TABLE xy_activation_cards", source)


if __name__ == "__main__":
    unittest.main()
