from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from launcher.service_manager import ServiceManager


class Phase3LocalRuntimeTests(unittest.TestCase):
    def test_service_manager_generates_local_sqlite_env_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            for name in ("backend-web", "websocket", "scheduler"):
                (root / name).mkdir()

            manager = ServiceManager(root)
            runtime = manager.get_local_runtime_config()
            manager.generate_env_files(runtime)

            backend_env = (root / "backend-web" / ".env").read_text(encoding="utf-8")
            websocket_env = (root / "websocket" / ".env").read_text(encoding="utf-8")
            scheduler_env = (root / "scheduler" / ".env").read_text(encoding="utf-8")

            self.assertIn("DATABASE_BACKEND=sqlite\n", backend_env)
            self.assertIn("LOCAL_CLIENT_MODE=true\n", backend_env)
            self.assertIn(f"LOCAL_SQLITE_PATH={(root / 'data' / 'app.sqlite').as_posix()}\n", backend_env)
            self.assertIn("WEBSOCKET_SERVICE_URL=http://127.0.0.1:8090\n", backend_env)
            self.assertIn("SCHEDULER_SERVICE_URL=http://127.0.0.1:8091\n", backend_env)
            self.assertIn("BACKEND_WEB_SERVICE_URL=http://127.0.0.1:8089\n", websocket_env)
            self.assertIn("BACKEND_WEB_SERVICE_URL=http://127.0.0.1:8089\n", scheduler_env)

            combined = "\n".join([backend_env, websocket_env, scheduler_env])
            self.assertNotIn("MYSQL_PASSWORD", combined)
            self.assertNotIn("REDIS_PASSWORD", combined)
            self.assertEqual(manager.get_frontend_url(), "http://127.0.0.1:9000")

    def test_service_manager_accepts_local_port_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            for name in ("backend-web", "websocket", "scheduler"):
                (root / name).mkdir()

            env = {
                "BACKEND_WEB_PORT": "18089",
                "WEBSOCKET_PORT": "18090",
                "SCHEDULER_PORT": "18091",
                "FRONTEND_PORT": "19000",
            }
            with patch.dict(os.environ, env, clear=False):
                manager = ServiceManager(root)
                runtime = manager.get_local_runtime_config()
                manager.generate_env_files(runtime)

            self.assertEqual(
                manager.get_service_ports(),
                {
                    "backend-web": 18089,
                    "websocket": 18090,
                    "scheduler": 18091,
                    "frontend": 19000,
                },
            )
            backend_env = (root / "backend-web" / ".env").read_text(encoding="utf-8")
            self.assertIn("BACKEND_WEB_PORT=18089\n", backend_env)
            self.assertIn("WEBSOCKET_SERVICE_URL=http://127.0.0.1:18090\n", backend_env)
            self.assertEqual(manager.get_frontend_url(), "http://127.0.0.1:19000")


if __name__ == "__main__":
    unittest.main()
