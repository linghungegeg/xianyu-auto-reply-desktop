from __future__ import annotations

import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch


ROOT = Path(__file__).resolve().parents[1]


def read_source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


class EmbeddedWebviewV2Tests(unittest.TestCase):
    def test_account_context_uses_persistent_per_account_partition(self) -> None:
        source = read_source("electron/main.cjs")

        self.assertIn("partition: `persist:${accountId}`", source)
        self.assertIn("accountBridgeServer.listen(0, '127.0.0.1'", source)
        self.assertIn("crypto.randomBytes(32)", source)
        self.assertIn("ELECTRON_ACCOUNT_BRIDGE_TOKEN", source)
        self.assertIn("/v1/account-context/read-detail", source)
        self.assertIn("/v1/account-context/search", source)
        self.assertIn("idlemtopsearch.pc.search", source)
        self.assertIn("debuggerInstance.sendCommand('Runtime.evaluate'", source)
        # 搜索走接口：不再打开搜索页填表抓包
        search_block = source[source.index("async function searchAccountContextItems"):source.index("async function readAccountContextItemDetail")]
        self.assertIn("await callAccountContextMtop(", search_block)
        self.assertIn("pageNumber: cleanPage", search_block)
        self.assertIn("rowsPerPage: cleanPageSize", search_block)
        self.assertNotIn("loadURL('https://www.goofish.com/')", search_block)
        self.assertNotIn("ACCOUNT_CONTEXT_START_SEARCH", search_block)
        self.assertNotIn("ACCOUNT_CONTEXT_NEXT_SEARCH_PAGE", search_block)
        self.assertNotIn("isAccountSearchResponseUrl", source)
        self.assertNotIn("extractAccountSearchItems", source)
        # 详情也走接口：不再打开商品页 Fetch 抓包
        self.assertIn("mtop.taobao.idle.pc.detail", source)
        self.assertIn("detectAccountDetailCaptcha", source)
        detail_block = source[source.index("async function readAccountContextItemDetail"):source.index("async function inspectAccountContextPage")]
        self.assertIn("await callAccountContextMtop(", detail_block)
        self.assertNotIn("loadURL(itemUrl)", detail_block)
        self.assertNotIn("Fetch.enable", source)
        self.assertNotIn("Fetch.getResponseBody", source)
        self.assertNotIn("isAccountDetailResponseUrl", source)
        self.assertIn("debuggerInstance.detach()", source)
        self.assertIn("/v1/account-context/inspect", source)
        self.assertIn("/v1/account-context/publish", source)
        self.assertIn("Runtime.evaluate", source)
        self.assertIn("context_text", source)
        self.assertIn("page_text", source)
        self.assertIn("document.querySelectorAll('iframe')", source)
        self.assertIn("Accessibility.getFullAXTree", source)
        self.assertIn("description_context", source)

    def test_publish_calls_the_xianyu_mtop_api_instead_of_filling_forms(self) -> None:
        """发布必须走 mtop 接口：模拟填表依赖 DOM，闲鱼改版即失效。

        卖家侧接口缺任一参数都会返回 ``FAIL_BIZ_IDLE_USER_UNAUTHORIZED``
        （站点CODE不能为空），所以三个参数必须同时存在。
        """
        source = read_source("electron/main.cjs")

        publish_block = source[
            source.index("async function publishAccountContextItemViaApi"):
            source.index("async function updateAccountContextProduct")
        ]
        self.assertIn("ACCOUNT_CONTEXT_SELLER_APP_KEY = '34839810'", source)
        self.assertIn("ACCOUNT_CONTEXT_SITE_BIZ_CODE = 'COMMONPRO'", source)
        self.assertIn("accountSite: 'xianyu'", source)
        self.assertIn("idle_site_biz_code: args.siteBizCode", source)
        self.assertIn("mtop.idle.pc.backend.idleitem.publish", publish_block)
        self.assertIn("inputJson: JSON.stringify(inputJson)", publish_block)
        self.assertIn("sourceId: 'pcBackendPublish'", publish_block)
        self.assertIn("itemAddrDTO", publish_block)
        self.assertIn("priceInCent", publish_block)
        self.assertIn("quantity: skuPayload ? skuPayload.totalStock : stock", publish_block)

        route_block = source[source.index("'/v1/account-context/publish'"):]
        route_block = route_block[:route_block.index("/v1/account-context/product-update")]
        self.assertIn("await publishAccountContextItemViaApi(", route_block)

    def test_publish_maps_sku_config_to_the_xianyu_sku_fields(self) -> None:
        """sku_config 必须映射成闲鱼的两个成对字段，否则规格被静默丢弃。

        实测教训：只传 ``itemSkuList`` 不传 ``itemProperties``，接口返回
        ``SUCCESS::调用成功`` 但回读 ``itemSkuList`` 为 None——规格悄悄没了。
        两个字段都要给，且 ``quantity`` 要是各规格库存之和。
        """
        source = read_source("electron/main.cjs")

        self.assertIn("function buildAccountContextSkuPayload", source)
        self.assertIn("itemProperties: skuPayload.itemProperties", source)
        self.assertIn("itemSkuList: skuPayload.itemSkuList", source)
        self.assertIn("simpleItem: skuPayload ? 'false' : 'true'", source)

        sku_block = source[
            source.index("function buildAccountContextSkuPayload"):
            source.index("async function publishAccountContextItemViaApi")
        ]
        # priceInCent 是「分」的字符串
        self.assertIn("priceInCent: String(Math.round(price * 100))", sku_block)
        # propertyList 用 propertyText/valueText 描述每个规格值
        self.assertIn("propertyText: property.propertyName", sku_block)
        self.assertIn("valueText: valueNames[index]", sku_block)
        # 商品级库存是各规格之和
        self.assertIn("totalStock: itemSkuList.reduce((sum, sku) => sum + sku.quantity, 0)", sku_block)

    def test_publish_uploads_local_images_to_the_xianyu_cdn(self) -> None:
        """本机图片必须先传到闲鱼 CDN，否则接口报 FAIL_BIZ_ITEM_NO_PICS。

        回归背景：改成接口发布时漏了这一步（旧填表版由发布页自己上传），
        导致真实链路传本地路径时发布直接失败——手写 CDN URL 的测试测不出来。
        """
        source = read_source("common/services/xianyu_publish_service.py")

        self.assertIn("async def upload_local_images_to_cdn", source)
        self.assertIn("from common.utils.image_uploader import ImageUploader", source)
        self.assertIn('"image_urls": images', source)
        self.assertIn("商品图片上传失败", source)
        # /static/... 形式的素材图片也要能解析成本机路径
        self.assertIn("STATIC_URL_PREFIX = \"/static/\"", source)
        self.assertIn("def _resolve_local_image_path", source)

        publisher_block = source[
            source.index("class ElectronAccountPublisher"):
            source.index("def get_xianyu_publisher_class")
        ]
        self.assertIn("await upload_local_images_to_cdn(", publisher_block)
        # 上传失败要直接返回，不能带着空图片去发布
        self.assertIn("if not images:", publisher_block)

    def test_publish_passes_account_id_to_the_shared_publisher(self) -> None:
        """推广发布曾漏传 account_id（该参数后来变成必填），会 TypeError。"""
        source = read_source("common/services/promotion_publish_execution_service.py")

        self.assertIn("account_id=account_id,", source)

    def test_publish_keeps_the_real_failure_reason(self) -> None:
        """publish 的业务失败原因在 data.message 里，只读顶层会只剩笼统提示。

        实测：批量发布一直报「账号浏览器上下文请求被拒绝」，掩盖了真正的
        ``FAIL_BIZ_JSON_ERROR``（分类名被当成 catId），排查绕了很久。
        """
        source = read_source("common/services/electron_account_context.py")

        self.assertIn('if action == "publish":', source)
        self.assertIn('message = data.get("message")', source)
        # publish 走「返回失败」而不是抛异常，否则调用方拿不到细节
        publish_block = source[
            source.index('if action == "publish":'):
            source.index('raise AccountBrowserContextError(str(message or "账号浏览器上下文请求被拒绝"))')
        ]
        self.assertIn('"success": False', publish_block)
        self.assertNotIn("raise", publish_block)

    def test_publish_rejects_a_text_category_as_cat_id(self) -> None:
        """catId 必须是数字；中文分类名发出去会被闲鱼判非法 JSON。

        前端批量发布页传的是「其他」「数码家电」这类分类名，
        直接当 catId 会报 FAIL_BIZ_JSON_ERROR。
        """
        source = read_source("electron/main.cjs")

        self.assertIn("const rawCategory = String(itemData.category || '').trim()", source)
        self.assertIn("const categoryId = /^\\d+$/.test(rawCategory) ? rawCategory : '50023914'", source)

    def test_scheduled_publish_forwards_material_stock(self) -> None:
        """定时发布自己拼 payload，漏 stock 会让定时发布的商品库存恒为 1。"""
        source = read_source("common/services/scheduled_publish_service.py")

        payload_block = source[
            source.index("def _material_payload"):
            source.index("class ScheduledPublishService")
        ]
        self.assertIn('"stock": material.stock,', payload_block)

    def test_publish_address_is_resolved_instead_of_hardcoded(self) -> None:
        """地址必须解析成结构化对象。

        ``itemData.address`` 是素材里的文本关键词（如「北京市朝阳区」），
        直接塞进 ``itemAddrDTO`` 会变成字符串，闲鱼报
        ``FAIL_BIZ_ITEM_EDIT_INVALID_MAP_LOCATION``。
        """
        source = read_source("electron/main.cjs")

        self.assertIn("async function resolveAccountContextAddress", source)
        self.assertIn("mtop.taobao.idle.pc.item.publish.lbs.address", source)
        self.assertIn("mtop.taobao.idle.local.poi.get", source)
        self.assertIn("ACCOUNT_CONTEXT_FALLBACK_ADDRESS", source)
        self.assertIn("await resolveAccountContextAddress(debuggerInstance, itemData.address)", source)

        # location 是「经度,纬度」，gps 要「纬度,经度」，顺序不能混
        gps_block = source[
            source.index("function formatAccountContextGps"):
            source.index("async function resolveAccountContextAddress")
        ]
        self.assertIn("return `${parts[1]},${parts[0]}`", gps_block)

        # 硬编码地址对象不能留在发布函数里
        publish_block = source[
            source.index("async function publishAccountContextItemViaApi"):
            source.index("async function updateAccountContextProduct")
        ]
        self.assertNotIn("poiId: 'B0FFHULPKN'", publish_block)

    def test_local_search_uses_the_embedded_account_context(self) -> None:
        search_source = read_source("backend-web/app/services/search/searcher.py")
        route_source = read_source("backend-web/app/api/routes/search.py")
        bridge_source = read_source("common/services/electron_account_context.py")

        self.assertIn("is_explicit_local_client_mode()", search_source)
        self.assertIn("get_first_active_account_id", search_source)
        self.assertIn("context.search_items(", search_source)
        self.assertIn("source': 'electron_account_context'", search_source)
        wrapper_source = search_source[search_source.index("async def search_xianyu_items"):]
        self.assertLess(wrapper_source.index("if is_explicit_local_client_mode():"), wrapper_source.index("max_retries = 2"))
        self.assertIn("本地账号浏览器搜索: 1/1", wrapper_source)
        self.assertIn("async def search_items(", bridge_source)
        self.assertIn('"search"', bridge_source)
        self.assertIn("if response.is_error:", bridge_source)
        self.assertIn('body.get("message")', bridge_source)
        self.assertIn("user_id=str(current_user.id)", route_source)

    def test_im_uses_the_embedded_account_context_without_a_python_socket(self) -> None:
        electron_source = read_source("electron/main.cjs")
        bridge_source = read_source("common/services/electron_account_context.py")
        websocket_source = read_source("websocket/app/services/xianyu/xianyu_async.py")
        manager_source = read_source("backend-web/app/services/chat_new/im_session_manager.py")

        self.assertIn("/v1/account-context/im-events", electron_source)
        self.assertIn("/v1/account-context/im-send", electron_source)
        self.assertIn("Network.webSocketFrameReceived", electron_source)
        self.assertIn("Page.addScriptToEvaluateOnNewDocument", electron_source)
        self.assertIn("__xianyuAccountContextImSockets", electron_source)
        self.assertIn("isReady: () =>", electron_source)
        self.assertIn("waitForAccountContextImSocket", electron_source)
        self.assertIn("response.once('close', onResponseClose)", electron_source)
        self.assertNotIn("request.once('close', onRequestClose)", electron_source)
        self.assertIn("stopAccountContextImStream(accountId, { detach: false })", electron_source)
        self.assertIn("Target.setAutoAttach", electron_source)
        self.assertIn("Runtime.executionContextCreated", electron_source)
        self.assertIn("Runtime.runIfWaitingForDebugger", electron_source)
        self.assertIn("if (context.sessionId)", electron_source)
        self.assertIn("stream.debuggerInstance.sendCommand('Runtime.evaluate'", electron_source)
        self.assertIn("async def iter_im_frames", bridge_source)
        self.assertIn("yield None", bridge_source)
        self.assertIn("async def send_im_frame", bridge_source)
        self.assertIn("class ElectronAccountContextSocket", websocket_source)
        self.assertIn("await self._run_electron_im_stream()", websocket_source)
        self.assertIn("await self._context.send_im_frame", websocket_source)
        self.assertIn("if payload is None:", websocket_source)
        self.assertIn("ready_deadline = asyncio.get_running_loop().time() + 15.0", manager_source)

        im_block = electron_source[
            electron_source.index("async function openAccountContextImStream"):
            electron_source.index("async function sendAccountContextImFrame")
        ]
        self.assertLess(
            im_block.index("await waitForAccountContextImSocket"),
            im_block.rindex("response.write(`${JSON.stringify({ event: 'ready' })"),
        )

    def test_account_context_refreshes_partition_cookies_before_im(self) -> None:
        """账号分区只在登录时写入 Cookie，数据库续期必须回灌，否则分区登录态先过期。"""
        electron_source = read_source("electron/main.cjs")
        bridge_source = read_source("common/services/electron_account_context.py")
        websocket_source = read_source("websocket/app/services/xianyu/xianyu_async.py")
        manager_source = read_source("backend-web/app/services/chat_new/im_session_manager.py")

        self.assertIn("/v1/account-context/cookies", electron_source)
        self.assertIn("async function applyAccountContextCookies", electron_source)
        self.assertIn("session.fromPartition(`persist:${accountId}`)", electron_source)
        self.assertIn("partitionSession.cookies.set(", electron_source)
        self.assertIn("async def sync_cookies", bridge_source)

        sync_block = websocket_source[
            websocket_source.index("async def _sync_electron_account_cookies"):
            websocket_source.index("async def _run_electron_im_stream")
        ]
        self.assertIn("await context.sync_cookies(self.cookie_id, cookie)", sync_block)
        self.assertLess(
            websocket_source.index("await self._sync_electron_account_cookies(context)"),
            websocket_source.index("socket = ElectronAccountContextSocket(context, self.cookie_id)"),
        )
        self.assertNotIn("await electron_context.open_account_context(", manager_source)
        self.assertLess(
            manager_source.index("await websocket_client.get_account_status(account_id)", manager_source.index("if electron_context.available:")),
            manager_source.index("await websocket_client.start_account_websocket(account_id)"),
        )

    def test_im_stream_reconnect_is_not_blocked_by_its_own_state(self) -> None:
        """客户端断开后必须能重连：初始化标志不能随 response 一起被清掉。

        曾用 ``ready`` 同时表示「初始化完成」和「当前挂着 response」。断开时
        ``detach: false`` 把它重置为 false 却把条目留在 map 里，之后每次重连都
        被自己的「正在初始化」拒绝，形成永久 400 循环。
        """
        electron_source = read_source("electron/main.cjs")

        self.assertNotIn("stream.ready", electron_source)
        self.assertNotIn("ready: false", electron_source)

        reuse_block = electron_source[
            electron_source.index("async function openAccountContextImStream"):
            electron_source.index("async function sendAccountContextImFrame")
        ]
        self.assertIn("if (!existingStream.initialized)", reuse_block)
        # 调试器已分离的流收不到帧，必须重建而不是复用
        self.assertIn("!existingStream.debuggerInstance.isAttached()", reuse_block)

        detach_block = electron_source[
            electron_source.index("function stopAccountContextImStream"):
            electron_source.index("async function openAccountContextImStream")
        ]
        self.assertIn("stream.response = null", detach_block)
        self.assertNotIn("stream.initialized = false", detach_block)

    def test_electron_im_socket_drops_browser_owned_acks_only(self) -> None:
        import asyncio
        import json
        import sys

        websocket_root = str(ROOT / "websocket")
        sys.path.insert(0, websocket_root)
        try:
            from app.services.xianyu.xianyu_async import ElectronAccountContextSocket

            bridge = SimpleNamespace(send_im_frame=AsyncMock(return_value={"success": True}))
            socket = ElectronAccountContextSocket(bridge, "account-7")
            asyncio.run(socket.send(json.dumps({"code": 200, "headers": {"mid": "1"}})))
            bridge.send_im_frame.assert_not_awaited()

            asyncio.run(socket.send(json.dumps({"lwp": "/r/SingleChatConversation/create"})))
            bridge.send_im_frame.assert_awaited_once()
        finally:
            sys.path.remove(websocket_root)

    def test_product_updates_use_the_xianyu_api_instead_of_filling_forms(self) -> None:
        """编辑走 mtop 接口：editdetail 取结构，改字段后整包回传 edit。

        闲鱼编辑是「全量提交」，只传要改的字段会被当成清空其余字段。
        """
        electron_source = read_source("electron/main.cjs")
        bridge_source = read_source("common/services/electron_account_context.py")

        self.assertIn("productId: payload.product_id", electron_source)
        self.assertIn("price: payload.price", electron_source)
        self.assertIn("skuItems: payload.sku_items", electron_source)
        self.assertIn("contactCard: payload.contact_card", electron_source)
        self.assertIn("mtop.idle.pc.backend.idleitem.editdetail", electron_source)
        self.assertIn("mtop.idle.pc.backend.idleitem.edit'", electron_source)
        self.assertIn("inputJson: JSON.stringify(inputJson)", electron_source)
        self.assertIn("inputJson.leadCard = contactCard ? '1' : '0'", electron_source)
        self.assertIn("inputJson.quantity = String(Math.floor(Number(stock)))", electron_source)
        self.assertNotIn("seller-api.goofish.pro", electron_source)

        update_block = electron_source[
            electron_source.index("async function updateAccountContextProduct"):
            electron_source.index("function writeAccountBridgeResponse")
        ]
        # 先读当前结构再提交，否则会把未传字段清空
        self.assertLess(
            update_block.index("mtop.idle.pc.backend.idleitem.editdetail"),
            update_block.index("mtop.idle.pc.backend.idleitem.edit'"),
        )
        # 填表时代码必须清干净
        self.assertNotIn("FILL_ACCOUNT_CONTEXT_PRODUCT_UPDATE_FIELDS", electron_source)
        self.assertNotIn("submitAccountContextProductUpdate", electron_source)
        self.assertNotIn("CLICK_ACCOUNT_CONTEXT_PRODUCT_UPDATE", electron_source)

        self.assertIn('"sku_items": sku_items', bridge_source)
        self.assertIn('"contact_card": contact_card', bridge_source)
        self.assertNotIn("seller-api.goofish.pro", bridge_source)

        item_route_source = read_source("backend-web/app/api/routes/items.py")
        self.assertIn('"contact_card"', item_route_source)
        self.assertIn("contact_card=payload.get(\"contact_card\")", item_route_source)

    def test_local_publish_uses_electron_context_without_cookie_injection(self) -> None:
        source = read_source("common/services/xianyu_publish_service.py")

        self.assertIn("class ElectronAccountPublisher", source)
        self.assertIn("get_electron_account_context().publish_item", source)
        publisher_source = source.split("class ElectronAccountPublisher", 1)[1].split("def get_xianyu_publisher_class", 1)[0]
        self.assertNotIn('cookie_data["cookie"]', publisher_source)

    def test_local_publish_forwards_material_to_account_context(self) -> None:
        import asyncio
        import tempfile
        from pathlib import Path

        from common.services.xianyu_publish_service import ElectronAccountPublisher

        item_data = {
            "title": "测试标题",
            "description": "测试描述",
            "price": 9.9,
            "images": ["/static/uploads/products/example.png"],
            "sku_config": {"specs": [], "skus": []},
        }
        bridge = SimpleNamespace(publish_item=AsyncMock(return_value={"success": True, "item_id": "1"}))

        class FakeUploader:
            """ImageUploader 是异步上下文管理器，SimpleNamespace 不支持该协议。"""

            def __init__(self, _cookie):
                self.upload_image = AsyncMock(return_value="https://img.alicdn.com/example.jpg")

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

        with tempfile.TemporaryDirectory() as static_root:
            image = Path(static_root) / "uploads" / "products" / "example.png"
            image.parent.mkdir(parents=True)
            image.write_bytes(b"fake-png")
            with patch(
                "common.services.xianyu_publish_service.get_electron_account_context",
                return_value=bridge,
            ), patch(
                "common.utils.image_uploader.ImageUploader",
                FakeUploader,
            ):
                result = asyncio.run(ElectronAccountPublisher(static_root=static_root).publish_item(
                    item_data=item_data,
                    cookie_data={"account_id": "account-7", "cookie": "used-for-cdn-upload"},
                ))

        self.assertTrue(result["success"])
        # 本机路径必须换成 CDN 地址后才转发，否则闲鱼报 FAIL_BIZ_ITEM_NO_PICS
        forwarded = bridge.publish_item.await_args.args[1]
        self.assertEqual(forwarded["image_urls"], ["https://img.alicdn.com/example.jpg"])
        self.assertEqual(forwarded["title"], "测试标题")
        bridge.publish_item.assert_awaited_once_with("account-7", forwarded, show=True)

    def test_scheduled_publish_reuses_existing_scheduler_and_material_owner(self) -> None:
        service_source = read_source("common/services/scheduled_publish_service.py")
        scheduler_source = read_source("scheduler/app/services/scheduler_service.py")

        self.assertIn("ProductMaterial.user_id == owner_id", service_source)
        self.assertIn("execute_single_publish", service_source)
        self.assertIn("TASK_CODE_SCHEDULED_PUBLISH", scheduler_source)
        self.assertIn("_run_scheduled_publish_loop", scheduler_source)

    def test_item_routes_keep_platform_result_explicit(self) -> None:
        source = read_source("backend-web/app/api/routes/items.py")

        self.assertIn('copy-to-material', source)
        self.assertIn('batch-platform-update', source)
        self.assertIn('"platform_status": "manual_required"', source)
        self.assertIn('"platform_readback"', source)

    def test_copy_to_material_never_falls_back_to_raw_detail_json(self) -> None:
        """复制到素材库不能拿 item_detail（原始同步 JSON）当描述。

        item_detail 是一整段 JSON（含标题/价格/分类等字段），
        当成描述写进素材库后发布出去，商品详情会变成一串 JSON 字段，
        用户报过「复制商品后描述是一串字段清单」。
        描述为空时应如实报错，让用户先补描述。
        """
        source = read_source("backend-web/app/api/routes/items.py")

        self.assertNotIn(
            'item.get("item_description") or item.get("item_detail")',
            source,
            "描述不能回退到 item_detail（原始 JSON）",
        )
        self.assertIn("该商品还没有描述", source)

    def test_batch_publish_marks_unstarted_items_for_manual_completion(self) -> None:
        service_source = read_source("backend-web/app/services/publish_execution_service.py")
        route_source = read_source("backend-web/app/api/routes/product_publish.py")

        self.assertIn("for remaining_material in materials[idx + 1:]", service_source)
        self.assertIn("manual_required_count", service_source)
        self.assertIn('"needs_manual_action": manual_required > 0', route_source)

    def test_electron_detail_bridge_parses_sku_and_keeps_account_scope(self) -> None:
        from common.services.item_sku_backfill import ItemSkuBackfillService

        sku_source = read_source("common/services/item_sku_backfill.py")
        self.assertIn("XYCatalogItem.owner_id == account.owner_id", sku_source)
        self.assertIn("XYCatalogItem.account_pk == account.id", sku_source)

        account = SimpleNamespace(account_id="account-7", owner_id=7, id=70)
        detail_body = {
            "data": {
                "itemDO": {
                    "skuList": [{
                        "propertyList": [{
                            "propertyText": "套餐",
                            "valueText": "源码",
                            "propertyId": -1,
                        }],
                        "price": 1234,
                        "features": {"idleOriginalQuantity": "9"},
                    }]
                }
            }
        }
        bridge = SimpleNamespace(
            read_item_detail=AsyncMock(return_value={
                "responses": [{"url": "https://x/idle.pc.detail", "body": detail_body}],
                "detail_response_captured": True,
                "captcha": False,
            })
        )
        with patch.object(ItemSkuBackfillService, "_min_interval", 0), \
                patch("common.services.electron_account_context.get_electron_account_context", return_value=bridge):
            config, captcha = ItemSkuBackfillService().fetch_sku_config_from_electron(account, "item-1")

        self.assertFalse(captcha)
        self.assertEqual(config["specs"][0]["values"][0]["name"], "源码")
        self.assertEqual(config["skus"][0]["price"], 12.34)
        bridge.read_item_detail.assert_awaited_once_with("account-7", "item-1", timeout=20.0, show=True)

    def test_electron_detail_bridge_reports_captcha_and_bridge_errors(self) -> None:
        from common.services.electron_account_context import AccountBrowserContextError
        from common.services.item_sku_backfill import ItemSkuBackfillError, ItemSkuBackfillService

        account = SimpleNamespace(account_id="account-7")
        captcha_bridge = SimpleNamespace(
            read_item_detail=AsyncMock(return_value={"responses": [], "captcha": True})
        )
        with patch.object(ItemSkuBackfillService, "_min_interval", 0), \
                patch("common.services.electron_account_context.get_electron_account_context", return_value=captcha_bridge):
            config, captcha = ItemSkuBackfillService().fetch_sku_config_from_electron(account, "item-1")
        self.assertIsNone(config)
        self.assertTrue(captcha)

        error_bridge = SimpleNamespace(
            read_item_detail=AsyncMock(side_effect=AccountBrowserContextError("bridge unavailable"))
        )
        with patch.object(ItemSkuBackfillService, "_min_interval", 0), \
                patch("common.services.electron_account_context.get_electron_account_context", return_value=error_bridge):
            with self.assertRaises(AccountBrowserContextError):
                ItemSkuBackfillService().fetch_sku_config_from_electron(account, "item-1")

        empty_bridge = SimpleNamespace(
            read_item_detail=AsyncMock(return_value={
                "responses": [], "detail_response_captured": False, "captcha": False,
            })
        )
        with patch.object(ItemSkuBackfillService, "_min_interval", 0), \
                patch("common.services.electron_account_context.get_electron_account_context", return_value=empty_bridge):
            with self.assertRaisesRegex(ItemSkuBackfillError, "未捕获商品详情响应"):
                ItemSkuBackfillService().fetch_sku_config_from_electron(account, "item-1")

    async def _run_local_backfill(self):
        from common.services import item_sku_backfill as module

        class Result:
            def scalars(self):
                return self

            def all(self):
                return []

        class Session:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def execute(self, _statement):
                return Result()

        account = SimpleNamespace(account_id="account-7", owner_id=7, id=70)
        service = module.ItemSkuBackfillService()
        detail_body = {
            "data": {
                "itemDO": {
                    "skuList": [{
                        "propertyList": [{
                            "propertyText": "套餐",
                            "valueText": "源码",
                            "propertyId": -1,
                        }],
                        "price": 1234,
                        "quantity": 9,
                    }]
                }
            }
        }
        sku_config = {
            "specs": [{"name": "套餐", "values": [{"name": "源码"}]}],
            "skus": [{"specs": ["源码"], "price": 12.34, "stock": 9}],
        }
        bridge = SimpleNamespace(
            read_item_detail=AsyncMock(return_value={
                "responses": [{"url": "https://x/idle.pc.detail", "body": detail_body}],
                "detail_response_captured": True,
                "captcha": False,
            })
        )
        with patch.dict("os.environ", {"LOCAL_CLIENT_MODE": "true"}, clear=False), \
                patch("common.db.session.async_session_maker", return_value=Session()), \
                patch.object(service, "fetch_sku_config", side_effect=AssertionError("BitBrowser path used")), \
                patch.object(module.ItemSkuBackfillService, "_min_interval", 0), \
                patch("common.services.electron_account_context.get_electron_account_context", return_value=bridge), \
                patch("common.services.item_service.ItemService") as item_service_cls:
            item_service_cls.return_value.save_item_sku_config = AsyncMock(return_value=True)
            results = await service.backfill_items(account, ["item-1"])

        bridge.read_item_detail.assert_awaited_once_with("account-7", "item-1", timeout=20.0, show=True)
        item_service_cls.return_value.save_item_sku_config.assert_awaited_once_with(
            account=account, item_id="item-1", sku_config=sku_config
        )
        return results

    def test_local_mode_uses_electron_fetcher_and_preserves_account_save_scope(self) -> None:
        import asyncio

        results = asyncio.run(self._run_local_backfill())
        self.assertTrue(results["item-1"]["ok"])


class ScheduledPublishServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_reuses_idempotency_key_for_the_same_owner(self) -> None:
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        import common.db.local_sqlite  # noqa: F401 - registers SQLite bigint compiler
        import common.models  # noqa: F401 - registers all model metadata
        from common.db.base_class import Base
        from common.models.product_material import ProductMaterial
        from common.models.xy_account import XYAccount
        from common.services.scheduled_publish_service import ScheduledPublishService

        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_maker = async_sessionmaker(engine, expire_on_commit=False)
            async with session_maker() as session:
                session.add_all([
                    XYAccount(
                        owner_id=7,
                        account_id="account-7",
                        cookie="unused-by-this-test",
                        login_method="qr",
                    ),
                    ProductMaterial(
                        user_id=7,
                        title="素材",
                        description="描述",
                        price=9.9,
                    ),
                ])
                await session.commit()

                service = ScheduledPublishService(session)
                first = await service.create(
                    owner_id=7,
                    account_id="account-7",
                    material_id=1,
                    scheduled_at=datetime.now(timezone.utc),
                    idempotency_key="same-request",
                )
                second = await service.create(
                    owner_id=7,
                    account_id="account-7",
                    material_id=1,
                    scheduled_at=datetime.now(timezone.utc),
                    idempotency_key="same-request",
                )

                self.assertEqual(first.id, second.id)
                self.assertEqual(first.owner_id, 7)
                self.assertEqual(first.account_id, "account-7")
        finally:
            await engine.dispose()

    async def test_due_task_is_claimed_once_and_reaches_terminal_status(self) -> None:
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        import common.db.local_sqlite  # noqa: F401 - registers SQLite bigint compiler
        import common.models  # noqa: F401 - registers all model metadata
        from common.db.base_class import Base
        from common.models.product_material import ProductMaterial
        from common.models.xy_account import XYAccount
        from common.services.scheduled_publish_service import ScheduledPublishService, TASK_SUCCESS

        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            session_maker = async_sessionmaker(engine, expire_on_commit=False)
            async with session_maker() as session:
                session.add_all([
                    XYAccount(
                        owner_id=8,
                        account_id="account-8",
                        cookie="unused-by-this-test",
                        login_method="qr",
                    ),
                    ProductMaterial(
                        user_id=8,
                        title="素材",
                        description="描述",
                        price=9.9,
                    ),
                ])
                await session.commit()

                service = ScheduledPublishService(session)
                task = await service.create(
                    owner_id=8,
                    account_id="account-8",
                    material_id=1,
                    scheduled_at=datetime.now(timezone.utc),
                    idempotency_key="due-task",
                )
                publish_result = {
                    "success": True,
                    "message": "发布成功",
                    "log_id": 100,
                }
                with patch(
                    "common.services.publish_execution_service.execute_single_publish",
                    new=AsyncMock(return_value=publish_result),
                ) as execute_publish:
                    results = await service.execute_due()
                    repeat_results = await service.execute_due()

                self.assertEqual(len(results), 1)
                self.assertEqual(repeat_results, [])
                self.assertEqual((await session.get(type(task), task.id)).status, TASK_SUCCESS)
                execute_publish.assert_awaited_once()
        finally:
            await engine.dispose()


if __name__ == "__main__":
    unittest.main()
