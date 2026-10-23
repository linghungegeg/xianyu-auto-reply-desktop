from __future__ import annotations

import ast
import contextlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from common.schemas.common import ApiResponse
from scripts.zip_with_progress import zip_dir_with_progress

ROOT = Path(__file__).resolve().parents[1]


def load_function(relative, name, namespace):
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)
    node.decorator_list = []
    node.args.defaults = []
    node.args.kw_defaults = [None for _ in node.args.kwonlyargs]
    exec(compile("from __future__ import annotations\n" + ast.unparse(node), relative, "exec"), namespace)
    return namespace[name]


class ChatResponseTests(unittest.IsolatedAsyncioTestCase):
    async def test_message_api_propagates_failure_and_keeps_true_empty_success(self):
        client = SimpleNamespace(myid="123", get_messages=AsyncMock())
        namespace = {"ApiResponse": ApiResponse, "logger": Mock(),
                     "get_im_session_manager": lambda: SimpleNamespace(get_or_connect=AsyncMock(return_value=client)),
                     "_parse_message": lambda model, user: model}
        handler = load_function("backend-web/app/api/routes/chat_new.py", "get_messages", namespace)
        for body in ({"reason": "Token已失效"}, {}, None):
            client.get_messages.return_value = body
            result = await handler("123", "456", None, 20, SimpleNamespace())
            self.assertFalse(result.success)
            self.assertIsNone(result.data)
        client.get_messages.return_value = {"userMessageModels": [], "hasMore": False}
        result = await handler("123", "456", None, 20, SimpleNamespace())
        self.assertTrue(result.success)
        self.assertEqual(result.data["messages"], [])

    async def test_conversation_api_rejects_absent_list(self):
        client = SimpleNamespace(myid="123", get_conversations=AsyncMock())
        namespace = {"ApiResponse": ApiResponse, "logger": Mock(),
                     "get_im_session_manager": lambda: SimpleNamespace(get_or_connect=AsyncMock(return_value=client))}
        handler = load_function("backend-web/app/api/routes/chat_new.py", "get_conversations", namespace)
        for body in ({"reason": "未连接"}, {}, None):
            client.get_conversations.return_value = body
            result = await handler("123", None, 20, SimpleNamespace())
            self.assertFalse(result.success)
            self.assertIsNone(result.data)


class OverlayUpgradeTests(unittest.TestCase):
    def test_upgrade_changes_code_but_preserves_latest_user_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, installed = root / "new", root / "installed"
            protected = ["resources/app/data/app.sqlite", "resources/app/data/app.sqlite-wal",
                         "resources/app/data/license.dat", "resources/app/data/bitbrowser_profiles.json",
                         "resources/app/backend-web/data/uploads/image.png", "resources/app/data/uploads/card.png",
                         "resources/app/websocket/.env", "resources/app/scheduler/.env",
                         "resources/app/backups/backup.zip", "resources/app/logs/app.log",
                         "resources/app/data/browser_profile/cookies", "data/old-settings.json"]
            program = ["懒人铺货.exe", "resources/app/common/services/item_service.pyc",
                       "resources/app/backend-web/app/api/routes/chat_new.pyc",
                       "resources/app/frontend/dist/assets/app.js", "resources/app/Lib/site-packages/lib/data/needed.json"]
            for name in protected + program:
                new, old = source / name, installed / name
                new.parent.mkdir(parents=True, exist_ok=True)
                old.parent.mkdir(parents=True, exist_ok=True)
                new.write_bytes(b"bundled snapshot")
                old.write_bytes(b"latest user data" if name in protected else b"old program")
            archive = root / "upgrade.zip"
            with contextlib.redirect_stdout(io.StringIO()):
                zip_dir_with_progress(source, archive, upgrade_only=True)
            with zipfile.ZipFile(archive) as package:
                self.assertEqual(set(package.namelist()), set(program))
                package.extractall(installed)
            for name in protected:
                self.assertEqual((installed / name).read_bytes(), b"latest user data", name)
            for name in program:
                self.assertEqual((installed / name).read_bytes(), b"bundled snapshot", name)

    def test_full_package_behavior_still_includes_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "new"
            (src / "data").mkdir(parents=True)
            (src / "data/app.sqlite").write_bytes(b"template")
            with contextlib.redirect_stdout(io.StringIO()):
                zip_dir_with_progress(src, root / "full.zip")
            with zipfile.ZipFile(root / "full.zip") as package:
                self.assertEqual(package.read("data/app.sqlite"), b"template")


if __name__ == "__main__":
    unittest.main()
