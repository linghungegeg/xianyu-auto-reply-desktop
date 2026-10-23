"""browser_compat 功能冒烟（无需真实浏览器）。"""
import sys

sys.path.insert(0, r"E:\懒人铺货")

# 1) 包导入
from common.utils.browser_compat import dp_available, SyncBrowser, PlaywrightTimeoutError  # noqa: F401
from common.utils.browser_compat.async_ import AsyncBridge  # noqa: F401
print("dp_available:", dp_available())
assert dp_available(), "封包内应有 DrissionPage"

# 2) 选择器翻译
from common.utils.browser_compat.selectors import translate

cases = [
    ".nc-container",
    "#nc_1_n1z",
    "text=网页版暂不支持发布此分类",
    'text="确定"',
    'button:has-text("添加首图")',
    '[role="button"]:has-text("确认")',
    '[class*="category"]:has(button)',
    "[role=\"option\"]:visible, li:visible",
    'a.ui-button, a.ui-button-small, button',
    'iframe#alibaba-login-box',
    'div.desc',
    "input, button, textarea",
]
for case in cases:
    print(f"  {case!r:55} => {translate(case)}")

# 断言关键翻译
assert translate("text=添加图片") == [("text:添加图片", False)]
assert translate('text="确定"') == [("text=确定", False)]
assert translate('button:has-text("包邮")')[0][0] == "xpath://button[contains(.,'包邮')]"
assert translate('[class*="category"]:has(button)')[0][0] == "xpath://*[contains(@class,'category')][.//button]"
assert translate("[role=\"option\"]:visible, li:visible")[0][1] is True

# 3) evaluate 翻译
from common.utils.browser_compat.sync import _eval_element, _eval_noarg


class FakeScope:
    def __init__(self):
        self.calls = []

    def run_js(self, script, *args, **kwargs):
        self.calls.append((script, kwargs.get("as_expr", False)))
        return None


f1 = FakeScope()
_eval_noarg(f1, "() => document.body.innerText")
print("noarg-expr:", f1.calls[-1])
assert f1.calls[-1] == ("(() => document.body.innerText)()", True)

f2 = FakeScope()
_eval_noarg(f2, "() => { const b = 1; return b; }")
print("noarg-block:", f2.calls[-1])
assert f2.calls[-1] == ("(() => { const b = 1; return b; })()", True)

f3 = FakeScope()
_eval_element(f3, "el => el.checked")
print("el-expr:", f3.calls[-1])
assert f3.calls[-1][1] is False and "const el = this" in f3.calls[-1][0]

f4 = FakeScope()
_eval_element(f4, "el => { el.style.touchAction = 'none'; }")
print("el-block:", f4.calls[-1])
assert f4.calls[-1][1] is False and "const el = this" in f4.calls[-1][0]

# 4) 线程绑定语义
import threading
from common.utils.browser_compat.sync import SyncMouse, SyncLocator


class FakePage:
    _thread_bound = True

    def _run_cdp(self, method, **params):
        return {}


fp = FakePage()
mouse = SyncMouse(fp)  # type: ignore
mouse._dispatch("mouseMoved", 1.0, 2.0)  # 当前线程 OK


def other_thread():
    try:
        mouse.move(5.0, 5.0)
        print("!!! 跨线程未拦截")
        return False
    except RuntimeError as exc:
        print("跨线程拦截 OK:", str(exc)[:50])
        return True


result = []
t = threading.Thread(target=lambda: result.append(other_thread()))
t.start()
t.join()
assert result[0] is True

print("\nALL SMOKE TESTS PASSED")
