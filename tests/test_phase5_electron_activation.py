from __future__ import annotations
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def read_source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


class Phase5ElectronActivationTests(unittest.TestCase):
    def test_electron_activation_ipc_uses_stdin_and_existing_launcher_activation(self) -> None:
        main_source = read_source("electron/main.cjs")
        preload_source = read_source("electron/preload.cjs")
        helper_source = read_source("launcher/electron_activation.py")

        self.assertIn("ipcMain.handle('xianyu:activation:get-machine-id'", main_source)
        self.assertIn("ipcMain.handle('xianyu:activation:redeem'", main_source)
        self.assertIn("child.stdin.end(requestBody)", main_source)
        self.assertIn("激活接口请求超时", main_source)
        self.assertIn("[scriptPath, action]", main_source)
        self.assertNotIn("[scriptPath, action, card", main_source)
        self.assertIn("getMachineId", preload_source)
        self.assertIn("getActivationStatus", preload_source)
        self.assertIn("redeemActivationCard", preload_source)
        self.assertIn("rebindActivationCard", preload_source)
        self.assertIn("from launcher.activation import", helper_source)
        self.assertIn("redeem_server_card", helper_source)
        self.assertIn("rebind_server_card", helper_source)
        self.assertIn("load_local_license_status", helper_source)
        self.assertNotIn("load_and_verify_license", helper_source)
        self.assertIn("generate_machine_id", helper_source)

    def test_launcher_activation_cache_uses_local_data_dir_and_https_admin(self) -> None:
        source = read_source("launcher/activation.py")
        self.assertIn('os.environ.get("LOCAL_CLIENT_DATA_DIR"', source)
        self.assertIn("def _is_safe_activation_base_url", source)
        self.assertIn('parsed.scheme == "https"', source)
        self.assertIn('parsed.hostname in {"127.0.0.1", "localhost", "::1"}', source)
        self.assertIn('"服务端激活接口必须使用 HTTPS"', source)
        self.assertIn("_LICENSE_HEARTBEAT_INTERVAL_SECONDS", source)
        self.assertIn("last_heartbeat_ts", source)
        self.assertIn("心跳验证失败，请联网后重试", source)
        self.assertIn("machine_matched = stored_mid == current_machine_id", source)
        self.assertIn("只有当前机器码不匹配时才枚举较慢的历史候选机器码", source)

    def test_personal_settings_hosts_local_activation_without_admin_route(self) -> None:
        source = read_source("frontend/src/pages/personalSettings/PersonalSettings.tsx")
        self.assertIn("window.xianyuElectron?.isLocalClient", source)
        self.assertIn("loadLocalActivationStatus", source)
        self.assertIn("electronApi.getMachineId", source)
        self.assertIn("electronApi.getActivationStatus", source)
        self.assertIn("electronApi.redeemActivationCard", source)
        self.assertIn("electronApi.rebindActivationCard", source)
        self.assertIn("卡密换绑", source)

    def test_local_client_startup_does_not_block_on_activation_status(self) -> None:
        source = read_source("frontend/src/App.tsx")
        self.assertNotIn("getActivationStatus?.()", source)
        self.assertNotIn("activationState", source)
        self.assertNotIn("xianyu-local-activation-updated", source)
        gate = read_source("frontend/src/components/auth/ProtectedRouteGate.tsx")
        self.assertIn("setMenuState('ready')", gate)
        self.assertIn("mergeSettings={localClientRuntime ? mergeLocalClientMenuSettings : undefined}", source)

    def test_local_client_core_guard_blocks_unlicensed_core_paths_only_in_local_mode(self) -> None:
        source = read_source("backend-web/_bootstrap.py")
        websocket_source = read_source("backend-web/app/services/websocket_client.py")
        self.assertIn("LOCAL_CLIENT_CORE_API_PREFIXES", source)
        self.assertIn('os.environ.get("LOCAL_CLIENT_MODE"', source)
        self.assertIn('"/api/v1/product-publish"', source)
        self.assertIn('"/api/v1/product-monitor"', source)
        self.assertIn('"/api/v1/ai-reply-test"', source)
        self.assertIn('"/api/v1/cookies"', source)
        self.assertIn("load_local_license_status(generate_machine_id())", source)
        self.assertNotIn("load_and_verify_license(generate_machine_id())", source)
        self.assertIn('LOCAL_CLIENT_ACTIVATION_REQUIRED_MESSAGE = "请激活卡密以后使用"', source)
        self.assertIn("load_local_license_status(generate_machine_id())", websocket_source)
        self.assertNotIn("load_and_verify_license(generate_machine_id())", websocket_source)

    def test_admin_cdk_still_reuses_activation_logs(self) -> None:
        source = read_source("backend-web/app/api/routes/activation.py")
        self.assertIn("SQL_INSERT_CARD", source)
        self.assertIn("xy_activation_logs", source)
        self.assertIn('"/client/redeem"', source)
        self.assertIn('"/client/status"', source)
        self.assertIn('"/client/rebind"', source)
        self.assertNotIn("CREATE TABLE xy_activation_cards", source)

    def test_server_card_heartbeat_skips_remote_check_until_due(self) -> None:
        import launcher.activation as activation

        machine_id = "A" * 32
        now_dt = datetime(2026, 1, 1, 12, 0, tzinfo=activation._BJ_TZ)
        now_ts = int(now_dt.timestamp())
        expire_ts = now_ts + 86400
        heartbeat_ts = now_ts - (activation._LICENSE_HEARTBEAT_INTERVAL_SECONDS - 60)

        with tempfile.TemporaryDirectory() as tmpdir:
            license_path = Path(tmpdir) / "license.dat"
            with patch.object(activation, "_get_license_path", return_value=license_path), \
                 patch("launcher.hardware_id.generate_machine_id_candidates", return_value=[machine_id]), \
                 patch.object(activation, "_now_bj", return_value=now_dt), \
                 patch.object(activation, "_request_server_card") as request_mock:
                self.assertTrue(
                    activation.save_license(
                        machine_id,
                        "CARD-1234",
                        expire_ts,
                        last_heartbeat_ts=heartbeat_ts,
                        license_type="server_card",
                    )
                )
                result = activation.load_and_verify_license(machine_id)
                self.assertTrue(result["valid"])
                request_mock.assert_not_called()
                saved = json.loads(license_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["last_heartbeat_ts"], heartbeat_ts)

    def test_server_card_heartbeat_refreshes_after_due_and_keeps_compatibility(self) -> None:
        import launcher.activation as activation

        machine_id = "B" * 32
        now_dt = datetime(2026, 1, 1, 12, 0, tzinfo=activation._BJ_TZ)
        now_ts = int(now_dt.timestamp())
        expire_ts = now_ts + 86400
        heartbeat_ts = now_ts - (activation._LICENSE_HEARTBEAT_INTERVAL_SECONDS + 60)
        next_expire_dt = now_dt + timedelta(days=2)
        next_expire_ts = int(next_expire_dt.timestamp())

        with tempfile.TemporaryDirectory() as tmpdir:
            license_path = Path(tmpdir) / "license.dat"
            with patch.object(activation, "_get_license_path", return_value=license_path), \
                 patch("launcher.hardware_id.generate_machine_id_candidates", return_value=[machine_id]), \
                 patch.object(activation, "_now_bj", return_value=now_dt), \
                 patch.object(
                     activation,
                     "_request_server_card",
                     return_value={
                         "success": True,
                         "message": "激活验证通过",
                         "data": {"expire_at": next_expire_dt.isoformat()},
                     },
                 ) as request_mock:
                self.assertTrue(
                    activation.save_license(
                        machine_id,
                        "CARD-5678",
                        expire_ts,
                        last_heartbeat_ts=heartbeat_ts,
                        license_type="server_card",
                    )
                )
                result = activation.load_and_verify_license(machine_id)
                self.assertTrue(result["valid"])
                request_mock.assert_called_once_with("status", machine_id, "CARD-5678")
                saved = json.loads(license_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["last_heartbeat_ts"], now_ts)
                self.assertEqual(saved["expire_ts"], next_expire_ts)

    def test_legacy_server_card_license_without_heartbeat_field_still_loads(self) -> None:
        import hashlib
        import launcher.activation as activation

        machine_id = "C" * 32
        now_dt = datetime(2026, 1, 1, 12, 0, tzinfo=activation._BJ_TZ)
        expire_ts = int((now_dt + timedelta(days=1)).timestamp())
        legacy_hash = hashlib.sha256(
            f"{machine_id}:CARD-LEGACY:{expire_ts}:{activation._SECRET_SALT}".encode("utf-8")
        ).hexdigest()[:16].upper()

        with tempfile.TemporaryDirectory() as tmpdir:
            license_path = Path(tmpdir) / "license.dat"
            license_path.write_text(
                json.dumps(
                    {
                        "machine_id": machine_id,
                        "activation_code": "CARD-LEGACY",
                        "expire_ts": expire_ts,
                        "check_hash": legacy_hash,
                        "license_type": "server_card",
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            with patch.object(activation, "_get_license_path", return_value=license_path), \
                 patch("launcher.hardware_id.generate_machine_id_candidates", return_value=[machine_id]), \
                 patch.object(activation, "_now_bj", return_value=now_dt), \
                 patch.object(activation, "_request_server_card") as request_mock:
                result = activation.load_and_verify_license(machine_id)
                self.assertTrue(result["valid"])
                request_mock.assert_not_called()
                saved = json.loads(license_path.read_text(encoding="utf-8"))
                self.assertIn("last_heartbeat_ts", saved)
                self.assertEqual(saved["expire_ts"], expire_ts)


if __name__ == "__main__":
    unittest.main()
