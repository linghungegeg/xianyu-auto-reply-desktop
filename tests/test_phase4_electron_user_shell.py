from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class Phase4ElectronUserShellTests(unittest.TestCase):
    def test_root_package_declares_electron_entry(self) -> None:
        package_data = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))

        self.assertEqual(package_data["main"], "electron/main.cjs")
        self.assertEqual(package_data["scripts"]["electron"], "electron .")
        self.assertIn("electron", package_data["devDependencies"])

    def test_electron_shell_loads_local_user_login_and_uses_runtime_bridge(self) -> None:
        main_source = (ROOT / "electron" / "main.cjs").read_text(encoding="utf-8")
        preload_source = (ROOT / "electron" / "preload.cjs").read_text(encoding="utf-8")
        runtime_source = (ROOT / "launcher" / "electron_runtime.py").read_text(encoding="utf-8")

        self.assertIn("launcher', 'electron_runtime.py'", main_source)
        self.assertIn("/login?exe=1", main_source)
        self.assertIn("nodeIntegration: false", main_source)
        self.assertIn("contextIsolation: true", main_source)
        self.assertIn("sandbox: true", main_source)
        self.assertIn("setWindowOpenHandler", main_source)
        self.assertIn("will-navigate", main_source)
        self.assertIn("contextBridge.exposeInMainWorld('xianyuElectron'", preload_source)
        self.assertIn("ServiceManager(PROJECT_ROOT)", runtime_source)
        self.assertIn("manager.start_all(runtime)", runtime_source)
        self.assertIn("manager.stop_all()", runtime_source)

    def test_frontend_forces_client_mode_and_blocks_admin_routes(self) -> None:
        app_source = (ROOT / "frontend" / "src" / "App.tsx").read_text(encoding="utf-8")
        navigation_source = (ROOT / "frontend" / "src" / "config" / "navigation.ts").read_text(encoding="utf-8")
        vite_env_source = (ROOT / "frontend" / "src" / "vite-env.d.ts").read_text(encoding="utf-8")

        self.assertIn("window.xianyuElectron?.isLocalClient", app_source)
        self.assertIn("new URLSearchParams(window.location.search).get('exe') === '1'", app_source)
        self.assertIn("localClientRuntime || Boolean", app_source)
        self.assertIn("entry.adminOnly && (isExeMode || !isAdmin)", navigation_source)
        self.assertIn("topLevelEntry.adminOnly && (isExeMode || !isAdmin)", navigation_source)
        self.assertIn("xianyuElectron", vite_env_source)


if __name__ == "__main__":
    unittest.main()
