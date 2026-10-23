from __future__ import annotations

import ast
import asyncio
import json
import subprocess
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]


def run_node(script: str) -> None:
    result = subprocess.run(["node", "-", str(ROOT)], input=script, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)


def load_function(relative: str, name: str, namespace: dict):
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8"))
    node = next(node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name)
    node.decorator_list = []
    module = ast.fix_missing_locations(ast.Module(body=[ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0), node], type_ignores=[]))
    exec(compile(module, relative, "exec"), namespace)
    return namespace[name]


NODE_EXTRACT = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const root = process.argv[2]; const ts = require(root + '/frontend/node_modules/typescript');
function extract(relative, name, globals) {
  const text = fs.readFileSync(root + '/' + relative, 'utf8');
  const tree = ts.createSourceFile(relative, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  let found;
  function visit(node) {
    if (ts.isVariableDeclaration(node) && node.name.getText(tree) === name) found = node;
    ts.forEachChild(node, visit);
  }
  visit(tree); assert(found, name);
  let initializer = found.initializer;
  if (ts.isCallExpression(initializer) && initializer.expression.getText(tree) === 'useCallback') initializer = initializer.arguments[0];
  const context = { exports: {}, ...globals };
  vm.runInNewContext(ts.transpileModule('exports.value = ' + initializer.getText(tree), { compilerOptions: { target: ts.ScriptTarget.ES2020 } }).outputText, context);
  return context.exports.value;
}
"""


class PrecisionTests(unittest.IsolatedAsyncioTestCase):
    async def test_bridge_rejects_unsafe_legacy_numeric_identifiers(self):
        from common.services.order_service import OrderService
        service = OrderService(None)
        for value, accepted in [("5127301659664022338", True), (12345, True), (5127301659664023000, False)]:
            response = {"data": {"module": {"items": [{"commonData": {"orderId": value}}]}}}
            with patch.object(service, "_try_bridge_mtop", new=AsyncMock(return_value=response)):
                result = await service._try_bridge_sold_orders(1, "ALL", "account")
            self.assertEqual(result is not None, accepted)

    def test_parser_preserves_string_and_python_integer_and_rejects_float(self):
        from common.services.order_service import OrderService
        parser = OrderService(None)
        for value in ["5127301659664022338", 5127301659664022338]:
            result = parser._parse_sold_order_item({"commonData": {"orderId": value}})
            self.assertEqual(result["order_no"], "5127301659664022338")
            self.assertIsInstance(result["order_no"], str)
        for value in [5127301659664022338.0, True, "5.1273e18", "invalid"]:
            self.assertIsNone(parser._parse_sold_order_item({"commonData": {"orderId": value}}))

    def test_browser_order_calls_request_string_values_before_json_parse(self):
        run_node(r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const root = process.argv[2]; const text = fs.readFileSync(root + '/electron/main.cjs', 'utf8');
const block = text.slice(text.indexOf('async function callAccountContextMtop('), text.indexOf('const ACCOUNT_CONTEXT_FALLBACK_ADDRESS'));
const requests = [];
const context = { ACCOUNT_CONTEXT_SELLER_APP_KEY: '34839810', ACCOUNT_CONTEXT_SITE_BIZ_CODE: 'COMMONPRO',
  evaluateAccountContextPage: async (_debugger, expression, argument) => {
    const sandbox = { lib: { mtop: { request: async (options) => {
      requests.push(options);
      const raw = options.valueType === 'string' ? '{"orderId":"5127301659664022338"}' : '{"orderId":5127301659664022338}';
      return { ret: ['SUCCESS::ok'], data: JSON.parse(raw) };
    } } } };
    return await vm.runInNewContext('(' + expression + ')(' + JSON.stringify(argument) + ')', sandbox);
  } };
vm.runInNewContext(block + '; globalThis.call = callAccountContextMtop;', context);
(async () => {
  for (const api of ['mtop.taobao.idle.trade.merchant.sold.get', 'mtop.taobao.idle.merchant.refund.list']) {
    const result = await context.call({}, api, {});
    assert.equal(result.data.orderId, '5127301659664022338'); assert.equal(typeof result.data.orderId, 'string');
  }
  await context.call({}, 'mtop.taobao.idle.pc.detail', {});
  assert.equal(requests[2].valueType, undefined);
})().catch(error => { console.error(error); process.exitCode = 1; });
""")


class ChatRenderingTests(unittest.TestCase):
    def test_first_message_has_title_and_self_and_duplicate_messages_do_not_add_unread(self):
        run_node(NODE_EXTRACT + r"""
const update = extract('frontend/src/pages/chat-new/ChatNew.tsx', 'updateConvList', {});
const message = { messageId: 'message-1', itemTitle: '商品名称', senderId: 'buyer', isSelf: false, time: 123 };
let conversations = update([], 'chat', 'hello', message, false);
assert.equal(conversations[0].itemTitle, '商品名称'); assert.equal(conversations[0].unreadCount, 1);
conversations = update(conversations, 'chat', 'hello', message, false);
assert.equal(conversations[0].unreadCount, 1);
conversations = update(conversations, 'chat', 'hello', { ...message, itemTitle: '新商品名' }, false); assert.equal(conversations[0].itemTitle, '新商品名');
conversations = update(conversations, 'chat', 'reply', { ...message, messageId: 'message-2', isSelf: true, itemTitle: '' }, false);
assert.equal(conversations[0].unreadCount, 1); assert.equal(conversations[0].itemTitle, '新商品名');
const append = extract('frontend/src/pages/chat-new/ChatNew.tsx', 'appendMsg', {}); assert.equal(append([message], message).length, 1);
assert.equal(update([], 'chat', 'reply', { ...message, isSelf: true }, false)[0].unreadCount, 0);
""")

    def test_read_ack_failure_and_newer_messages_keep_redpoint(self):
        run_node(NODE_EXTRACT + r"""
let conversations = [{ cid: 'chat', lastMessageId: 'new', unreadCount: 1 }]; const cache = { account: { convs: conversations } };
let fail = false; let requests = 0; const errors = []; const visible = { current: true }; const document = { hidden: false };
const read = extract('frontend/src/pages/chat-new/ChatNew.tsx', 'syncConversationRead', {
  document, isChatVisibleRef: visible, markChatRead: async () => { requests++; if (fail) throw new Error('rejected'); },
  convsCacheRef: { current: cache }, activeAccountIdRef: { current: 'account' }, activeCidRef: { current: 'chat' },
  setConversations: callback => { conversations = callback(conversations); }, addToast: error => errors.push(error),
});
(async () => {
  await read('account', 'chat', 'old'); assert.equal(conversations[0].unreadCount, 1);
  fail = true; await read('account', 'chat', 'new'); assert.equal(errors.length, 1); assert.equal(conversations[0].unreadCount, 1);
  fail = false; await read('account', 'chat', 'new'); assert.equal(conversations[0].unreadCount, 0); assert.equal(cache.account.convs[0].unreadCount, 0);
  const count = requests; visible.current = false; await read('account', 'chat', 'new'); assert.equal(requests, count);
  visible.current = true; document.hidden = true; await read('account', 'chat', 'new'); assert.equal(requests, count);
})().catch(error => { console.error(error); process.exitCode = 1; });
""")


class ReadSyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_selected_conversation_and_message_are_acknowledged(self):
        instance = SimpleNamespace(request_lwp=AsyncMock(return_value={"code": 200, "body": {}}))
        service = types.ModuleType("app.services.xianyu.cookie_manager")
        service.get_manager = lambda: SimpleNamespace(instances={"account": instance})
        handler = load_function("websocket/app/api/routes/internal.py", "mark_chat_read", {})
        with patch.dict(sys.modules, {"app.services.xianyu.cookie_manager": service}):
            result = await handler("account", "chat", SimpleNamespace(message_id="specific-message"))
        self.assertTrue(result["success"])
        instance.request_lwp.assert_awaited_once_with("/r/Conversation/clearRedPoint", [[{"cid": "chat@goofish", "messageId": "specific-message"}]])
        instance.request_lwp.return_value = {"code": 400, "body": {"reason": "denied"}}
        with patch.dict(sys.modules, {"app.services.xianyu.cookie_manager": service}):
            self.assertFalse((await handler("account", "chat", SimpleNamespace(message_id="specific-message")))["success"])

    async def test_bodyless_read_ack_is_dispatched_before_heartbeat_filter(self):
        future = asyncio.get_running_loop().create_future()
        async def frames(*args, **kwargs):
            yield json.dumps({"code": 200, "headers": {"mid": "read-ack"}})
            await asyncio.sleep(10)
        context = SimpleNamespace(iter_im_frames=frames)
        state = SimpleNamespace(CONNECTING="connecting", CONNECTED="connected", RECONNECTING="reconnecting")
        namespace = {"asyncio": asyncio, "json": json, "time": __import__("time"), "ConnectionState": state,
                     "ElectronAccountContextSocket": Mock(return_value=SimpleNamespace()), "logger": Mock()}
        handler = load_function("websocket/app/services/xianyu/xianyu_async.py", "_run_electron_im_stream", namespace)
        def dispatch(message):
            if message["headers"]["mid"] == "read-ack" and not future.done():
                future.set_result(message)
        account = SimpleNamespace(cookie_id="account", cleanup_task=SimpleNamespace(done=lambda: False),
                                  _sync_electron_account_cookies=AsyncMock(), connection_manager=SimpleNamespace(ws=None, set_connection_state=Mock(), handle_heartbeat_response=Mock(return_value=True)),
                                  _dispatch_mid_response=dispatch, _create_tracked_task=Mock(), _interruptible_sleep=AsyncMock(), _safe_str=str)
        with patch("common.services.electron_account_context.get_electron_account_context", return_value=context):
            task = asyncio.create_task(handler(account))
            try:
                result = await asyncio.wait_for(future, timeout=0.5)
                self.assertEqual(result["code"], 200)
            finally:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        account._create_tracked_task.assert_not_called()

    async def test_push_includes_catalog_title_exact_message_id_and_numeric_timestamp(self):
        payloads = []
        settings = types.ModuleType("app.core.config")
        settings.get_settings = lambda: SimpleNamespace(backend_web_service_url="http://127.0.0.1")
        response = AsyncMock()
        response.__aenter__.return_value = SimpleNamespace()
        session = SimpleNamespace(post=Mock(side_effect=lambda url, json: payloads.append(json) or response))
        manager = AsyncMock()
        manager.__aenter__.return_value = session
        handler = load_function("websocket/app/services/xianyu/xianyu_async.py", "forward_chat_push", {"asyncio": asyncio, "time": __import__("time"), "aiohttp": SimpleNamespace(ClientSession=Mock(return_value=manager), ClientTimeout=Mock()), "logger": Mock()})
        account = SimpleNamespace(cookie_id="account", myid="seller", message_handler=SimpleNamespace(extract_message_id=lambda message: "message-id"), _safe_str=str)
        with patch.dict(sys.modules, {"app.core.config": settings}), patch("common.db.compat.db_manager.get_item_info", return_value={"title": "商品名称"}):
            await handler(account, {"send_user_id": "buyer", "chat_id": "chat", "item_id": "item", "send_message": "test", "raw_message": {"1": {"5": 1791565000000}}})
        self.assertEqual(payloads[0]["message"]["itemTitle"], "商品名称")
        self.assertEqual(payloads[0]["message"]["messageId"], "message-id")
        self.assertEqual(payloads[0]["message"]["time"], 1791565000000)


class OverviewRefreshTests(unittest.TestCase):
    def test_axis_dates_are_replaced_by_fresh_response_without_restart(self):
        run_node(NODE_EXTRACT + r"""
const sequence = { current: 0 }; const refreshing = { current: false }; const dates = []; let calls = 0; const loading = [];
const fetchData = extract('frontend/src/pages/data_analysis/DataOverview.tsx', 'fetchData', {
  selectedAccountId: 1, dateType: 'recent1d', customStartDate: '', customEndDate: '', toCompactDate: value => value.replaceAll('-', ''),
  requestSequenceRef: sequence, refreshingRef: refreshing, setLoading: value => loading.push(value), addToast: error => { throw Error(error.message); },
  getSellerSummary: async () => ({ success: true, data: { data: { graphBannerBenchData: { bannerDataList: [], graphDataList: [{ ds: ++calls === 1 ? '20261009' : '20261010' }] } } } }),
  setBannerData: () => {}, setGraphData: rows => dates.push(rows[0].ds),
});
(async () => { await fetchData(); await fetchData(true); assert.deepEqual(dates, ['20261009', '20261010']); assert.equal(loading.filter(value => value).length, 1); })().catch(error => { console.error(error); process.exitCode = 1; });
""")

    def test_interval_and_visibility_cleanup_and_custom_dates_not_changed(self):
        run_node(NODE_EXTRACT + r"""
const relative = 'frontend/src/pages/data_analysis/DataOverview.tsx'; const text = fs.readFileSync(root + '/' + relative, 'utf8');
const tree = ts.createSourceFile(relative, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX); let callback;
function visit(node) { if (ts.isCallExpression(node) && node.expression.getText(tree) === 'useEffect' && node.arguments[0]?.getText(tree).includes('DATA_REFRESH_INTERVAL_MS')) callback = node.arguments[0].getText(tree); ts.forEachChild(node, visit); } visit(tree); assert(callback);
let interval; let cleared = false; const calls = []; const listeners = {}; const document = { hidden: false, addEventListener: (name, fn) => listeners[name] = fn, removeEventListener: name => delete listeners[name] };
const context = { exports: {}, selectedAccountId: 1, dateType: 'recent1d', fetchData: background => calls.push(background), DATA_REFRESH_INTERVAL_MS: 60000, requestSequenceRef: { current: 0 }, refreshingRef: { current: false }, document,
 setLoading: () => {}, window: { setInterval: (fn, delay) => { interval = fn; assert.equal(delay, 60000); return 1; }, clearInterval: () => cleared = true, addEventListener: (name, fn) => listeners[name] = fn, removeEventListener: name => delete listeners[name] } };
vm.runInNewContext(ts.transpileModule('exports.effect = ' + callback, { compilerOptions: { target: ts.ScriptTarget.ES2020 } }).outputText, context);
const cleanup = context.exports.effect(); assert.equal(calls.length, 1); document.hidden = true; interval(); assert.equal(calls.length, 1);
document.hidden = false; interval(); listeners.focus(); assert.equal(calls.length, 3); cleanup(); assert(cleared); assert.equal(Object.keys(listeners).length, 0);
context.dateType = 'customDate'; assert.equal(context.exports.effect(), undefined); assert.equal(calls.length, 3);
""")


if __name__ == "__main__":
    unittest.main()
