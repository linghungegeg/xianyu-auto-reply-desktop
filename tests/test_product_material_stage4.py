from __future__ import annotations

import ast
import base64
import tempfile
import unittest
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]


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
        "Path": Path,
        "base64": base64,
        "json": __import__("json"),
        "mimetypes": __import__("mimetypes"),
        "re": __import__("re"),
        "urlparse": __import__("urllib.parse", fromlist=["urlparse"]).urlparse,
        "uuid4": __import__("uuid", fromlist=["uuid4"]).uuid4,
    }
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source_path), "exec"), namespace)
    return {name: namespace[name] for name in names}


class ProductMaterialStage4Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.helpers = load_functions(
            "backend-web/app/services/product_publish_service.py",
            {
                "_strip_markdown_json",
                "parse_material_ai_content",
                "build_material_content_messages",
                "build_material_image_prompt",
                "build_material_image_prompt_messages",
                "validate_ai_image_ref",
                "local_product_image_to_data_url",
                "persist_ai_generated_image_ref",
            },
        )

    def test_content_parser_accepts_fenced_json_and_drops_extra_fields(self) -> None:
        result = self.helpers["parse_material_ai_content"](
            '```json\n{"title":"新标题","description":"新文案","api_key":"drop"}\n```'
        )
        self.assertEqual(result, {"title": "新标题", "description": "新文案"})
        with self.assertRaises(ValueError):
            self.helpers["parse_material_ai_content"]('{"title":"","description":"缺标题"}')

    def test_content_parser_accepts_labeled_plain_text_from_provider(self) -> None:
        result = self.helpers["parse_material_ai_content"](
            "商品标题：蓝牙耳机全新未拆封\n商品描述：黑色现货，支持当面验货。"
        )
        self.assertEqual(result, {"title": "蓝牙耳机全新未拆封", "description": "黑色现货，支持当面验货。"})

    def test_prompts_include_product_context_and_image_mode(self) -> None:
        payload = {
            "mode": "white_bg",
            "product_type": "数码家电",
            "category": "数码家电",
            "title": "二手相机",
            "description": "成色良好",
            "condition": "95新",
            "brand": "富士",
            "prompt": "突出机身细节",
        }
        content_messages = self.helpers["build_material_content_messages"](payload)
        image_prompt = self.helpers["build_material_image_prompt"](payload, "主体边缘清晰")
        image_messages = self.helpers["build_material_image_prompt_messages"](
            payload,
            ["data:image/png;base64,aGVsbG8="],
        )
        self.assertIn("二手相机", content_messages[1]["content"])
        self.assertIn("第一行是标题", content_messages[0]["content"])
        self.assertNotIn("JSON对象", content_messages[0]["content"])
        self.assertIn("白底商品图", image_prompt)
        self.assertIn("主体边缘清晰", image_prompt)
        self.assertEqual(len(image_messages[0]["content"]), 2)

    def test_image_transport_rejects_http_and_accepts_https_data_and_local_paths(self) -> None:
        validate = self.helpers["validate_ai_image_ref"]
        self.assertEqual(validate("https://cdn.example.test/image.png"), "https://cdn.example.test/image.png")
        self.assertTrue(validate("data:image/png;base64,aGVsbG8=").startswith("data:image/png"))
        self.assertEqual(
            validate("/static/uploads/products/example.png"),
            "/static/uploads/products/example.png",
        )
        with self.assertRaises(ValueError):
            validate("http://cdn.example.test/image.png")

    def test_local_image_conversion_and_generated_data_url_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.png"
            source.write_bytes(b"png-bytes")
            local_ref = "/static/uploads/products/source.png"
            to_data_url = self.helpers["local_product_image_to_data_url"]
            persisted = self.helpers["persist_ai_generated_image_ref"]
            data_url = to_data_url(local_ref, root)
            self.assertTrue(data_url.startswith("data:image/png;base64,"))
            saved_ref = persisted("data:image/png;base64,aGVsbG8=", root)
            saved_path = root / saved_ref.rsplit("/", 1)[-1]
            self.assertTrue(saved_path.exists())
            self.assertEqual(saved_path.read_bytes(), b"hello")

    def test_generation_route_reuses_one_ai_task_and_one_sequential_fallback_call(self) -> None:
        source_path = ROOT / "backend-web/app/api/routes/product_publish.py"
        source = source_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(source_path))
        route = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == "generate_material_ai")
        calls = [
            node
            for node in ast.walk(route)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
        ]
        fallback_calls = [node for node in calls if node.func.attr == "run_with_fallback"]
        self.assertEqual(source.count("task_service.create_task("), 1)
        self.assertEqual(len(fallback_calls), 1)
        self.assertNotIn("asyncio.gather", source)
        self.assertIn("asyncio.create_task(run_stream())", source)
        self.assertIn("task.id", source)

    def test_material_content_generation_has_sse_stream_path(self) -> None:
        source = (ROOT / "backend-web/app/api/routes/product_publish.py").read_text(encoding="utf-8")
        self.assertIn("stream: bool", source)
        self.assertIn("call_ai_text_stream", source)
        self.assertIn("text/event-stream", source)
        self.assertIn("X-Accel-Buffering", source)
        self.assertIn("_load_material_text_ai_settings", source)
        self.assertNotIn("_load_material_ai_settings", source)
        self.assertNotIn("AIReplySettingsService", source)
        self.assertIn("def summarize_task_result", source)
        self.assertIn('"image_count"', source)

    def test_local_client_material_ai_uses_cloud_settings_and_billing(self) -> None:
        source_path = ROOT / "backend-web/app/api/routes/product_publish.py"
        source = source_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(source_path))
        forwarder = next(
            node for node in tree.body
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "_generate_material_ai_via_cloud"
        )
        forwarder_source = ast.get_source_segment(source, forwarder) or ""
        route = next(
            node for node in tree.body
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "generate_material_ai"
        )
        route_source = ast.get_source_segment(source, route) or ""

        self.assertIn('payload["material_id"] = None', forwarder_source)
        self.assertIn('payload["apply_to_material"] = False', forwarder_source)
        self.assertIn('payload["return_image_data"] = True', forwarder_source)
        self.assertIn('payload["stream"] = req.mode == "content"', forwarder_source)
        self.assertIn("local_product_image_to_data_url", forwarder_source)
        self.assertIn("/api/v1/product-publish/materials/ai-generate", forwarder_source)
        self.assertIn("_save_local_material_ai_result", forwarder_source)
        self.assertIn('text/event-stream', forwarder_source)
        self.assertIn('current_event = "message"', forwarder_source)
        self.assertIn('current_event == "done"', forwarder_source)
        self.assertIn('current_event == "error"', forwarder_source)
        self.assertIn("if _is_local_client_runtime():", route_source)
        self.assertIn("_generate_material_ai_via_cloud", route_source)

    def test_local_client_frontend_sends_cloud_token_to_local_material_proxy(self) -> None:
        source = (ROOT / "frontend/src/api/productPublish.ts").read_text(encoding="utf-8")
        self.assertIn("isLocalElectronClientRuntime", source)
        self.assertIn("localStorage.getItem('cloud_auth_token')", source)

    def test_cloud_admin_exposes_the_material_ai_route(self) -> None:
        source = (ROOT / "backend-web/cloud_admin_main.py").read_text(encoding="utf-8")
        self.assertIn("product_publish,", source)
        self.assertIn(
            "api_router.include_router(product_publish.cloud_ai_router)",
            source,
        )


if __name__ == "__main__":
    unittest.main()
