"""playwright 兼容层（同步面）：基于 DrissionPage 4.1.1.4 实现。

仅覆盖本代码库实际使用的 playwright API 子集（playwright_usage_report.md 第十节），
语义对齐要点：

- 对象线程绑定：page/element/frame/locator 在创建线程之外调用抛
  "cannot switch to a different thread"（与 sync playwright 一致，业务代码已依赖）；
  browser/context 的 close 为防御性实现，允许跨线程（清理路径）。
- 鼠标走 CDP ``Input.dispatchMouseEvent``（与 playwright 同协议、同插值），
  触摸走调用方的 ``Input.dispatchTouchEvent``（经 SyncCDPSession）。
- ``browser.close()`` 只断开 CDP 连接，绝不关闭比特浏览器进程。
"""
from __future__ import annotations

import functools
import threading
import time
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlsplit

from loguru import logger

from .errors import (
    DisconnectedError,
    PlaywrightTimeoutError,
    TargetClosedError,
    translate_dp_error,
)
from .events import ResponseTracker
from .selectors import translate

try:
    from DrissionPage._pages.chromium_frame import ChromiumFrame
    from DrissionPage._functions.keys import Keys
    _DP_AVAILABLE = True
except Exception:  # noqa: BLE001
    ChromiumFrame = Any  # type: ignore
    Keys = None
    _DP_AVAILABLE = False


def dp_available() -> bool:
    return _DP_AVAILABLE


def _guard(fn: Callable[..., Any]) -> Callable[..., Any]:
    """包装 DP 调用：翻译异常 + 保留线程绑定检查。"""

    @functools.wraps(fn)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            return fn(self, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            raise translate_dp_error(exc) from exc

    return wrapper


class _ThreadBound:
    """线程绑定基类：与 sync playwright 对象一致的线程亲和语义。

    ``thread_bound=False`` 时跳过检查（异步面：操作已由专用单线程执行器串行化）。
    """

    def __init__(self, thread_bound: bool = True) -> None:
        self._thread_bound = bool(thread_bound)
        self._owner_thread = threading.get_ident()

    def _check_thread(self) -> None:
        if self._thread_bound and threading.get_ident() != self._owner_thread:
            raise RuntimeError(
                "Playwright facade: sync object cannot switch to a different thread"
            )


# ---------------------------------------------------------------------------
# 键盘按键映射（DrissionPage Keys 常量 + 少量 CDP 直发）
# ---------------------------------------------------------------------------

_KEYS: Dict[str, Any] = {}
if Keys is not None:
    _KEYS = {
        "Enter": Keys.ENTER,
        "Tab": Keys.TAB,
        "Escape": Keys.ESCAPE,
        "Backspace": Keys.BACKSPACE,
        "Delete": Keys.DELETE,
        "Space": Keys.SPACE,
        "Home": Keys.HOME,
        "End": Keys.END,
        "PageUp": Keys.PAGE_UP,
        "PageDown": Keys.PAGE_DOWN,
        "Control": Keys.CONTROL,
        "Shift": Keys.SHIFT,
        "Alt": Keys.ALT,
        # 方向键：DrissionPage 键表 \ue012-\ue015
        "ArrowLeft": "\ue012",
        "ArrowUp": "\ue013",
        "ArrowRight": "\ue014",
        "ArrowDown": "\ue015",
    }

_MODIFIER_NAMES = {"Control": "ctrl", "Shift": "shift", "Alt": "alt", "Meta": "meta"}


def _is_client_ui_page_url(url: str) -> bool:
    """按 URL 判断是否为客户端自身界面页（回环地址）。

    单独暴露给直接持有浏览器对象、绕开 ``context.pages`` 过滤的调用方复用，
    例如真人鼠标引擎在关闭多余页面时需要跳过界面页。

    用 ``urlsplit`` 取 hostname（而非手工切字符串）：手工切法会把
    ``127.0.0.1:9000.evil.com`` 这类主机名误判成回环地址，也会漏掉 IPv6。
    """
    text = (url or "").strip()
    if not text or "//" not in text:
        return False
    try:
        parts = urlsplit(text)
        hostname = parts.hostname
        # 访问 .port 会在端口非法时抛错：像 http://127.0.0.1:9000.evil.com/
        # 这种畸形 URL，urlsplit 仍会「成功」返回 hostname=127.0.0.1，
        # 只看 hostname 会把它误判成界面页。端口非法即按非界面页处理。
        parts.port
    except ValueError:
        return False
    if not hostname:
        return False
    hostname = hostname.strip("[]").lower()
    if hostname in ("127.0.0.1", "localhost", "::1"):
        return True
    # 整个 127.0.0.0/8 都是回环地址。
    if hostname.startswith("127."):
        parts = hostname.split(".")
        return len(parts) == 4 and all(p.isdigit() and 0 <= int(p) <= 255 for p in parts)
    return False


def _is_client_ui_page(page: Any) -> bool:
    """判断该页是否为客户端自身界面页（不是自动化目标）。

    内置浏览器只有一个实例，客户端界面页与账号页共存于同一个浏览器里。
    界面页必须被排除，否则会被当成账号页操作——历史事故：协议登录时账号页
    尚未打开，``pages[0]`` 落到界面页上，滑块把它导航去验证码页、用完又
    ``close()``，用户看到「窗口闪退」；且页面内跳转撞上主窗口的
    ``will-navigate`` 守卫，被丢给系统浏览器打开。

    只认回环地址：``about:blank`` 是刚打开、尚未导航的新窗口，属于可操作页，
    不能当成界面页排除掉。
    """
    try:
        url = getattr(page, "url", "") or ""
    except Exception:  # noqa: BLE001 - 页面可能已关闭
        return False
    return _is_client_ui_page_url(url)


def _pick_primary_page(pages: List[Any]) -> Optional[Any]:
    """从页列表中挑出账号业务页。

    内置浏览器里同时存在本客户端界面页（127.0.0.1/localhost）与账号页，
    后者才是自动化目标；BitBrowser 一账号一实例时只有账号页，结果不变。

    界面页一律排除：账号页尚未打开时返回 None，让调用方走「另开账号窗口」
    的路径，而不是把界面页当账号页用。
    """
    for page in pages:
        if _is_client_ui_page(page):
            continue
        url = (getattr(page, "url", "") or "").lower()
        if url.startswith(("http://", "https://")):
            return page
    # 没有任何非界面页时绝不回退到界面页——那正是劫持事故的来源。
    return None


# ---------------------------------------------------------------------------
# evaluate 表达式翻译（业务代码只传无参箭头函数字符串）
# ---------------------------------------------------------------------------

def _eval_noarg(scope: Any, expression: str, timeout: Optional[float] = None) -> Any:
    """执行 ``() => ...`` 形式：转成 IIFE 后以表达式求值（awaitPromise）。"""
    script = expression.strip()
    if script.startswith("() =>") or script.startswith("async () =>"):
        iife = f"({script})()"
        return scope.run_js(iife, as_expr=True, timeout=timeout)
    if script.startswith("function") or script.startswith("async function"):
        # 已是函数声明：以表达式形式调用一次
        return scope.run_js(f"({script})()", as_expr=True, timeout=timeout)
    # 其余按表达式处理
    return scope.run_js(script, as_expr=True, timeout=timeout)


_ARROW_EL_RE = __import__("re").compile(
    r"^\s*(?:async\s+)?(?:\(\s*([A-Za-z_$][\w$]*)\s*\)|([A-Za-z_$][\w$]*))\s*=>\s*(.*)$",
    __import__("re").S,
)


def _eval_element(scope: Any, expression: str, timeout: Optional[float] = None) -> Any:
    """执行 ``el => ...`` 形式：改写为 function(){const el=this; ...}。

    DrissionPage 的 run_js(as_expr=False) 用 Runtime.callFunctionOn 且 this=元素。
    """
    script = expression.strip()
    m = _ARROW_EL_RE.match(script)
    if m:
        name = m.group(1) or m.group(2)
        body = m.group(3).strip()
        if body.startswith("{"):
            decl = f"function(){{ const {name} = this; {body[1:-1].strip()} }}"
        else:
            decl = f"function(){{ const {name} = this; return {body}; }}"
        return scope.run_js(decl, as_expr=False, timeout=timeout)
    # 兜底：按函数体执行（this=元素）
    return scope.run_js(script, as_expr=False, timeout=timeout)


# ---------------------------------------------------------------------------
# SyncCDPSession
# ---------------------------------------------------------------------------

class SyncCDPSession(_ThreadBound):
    """playwright CDPSession 最小兼容面（tab 会话直通）。"""

    def __init__(self, tab: Any, thread_bound: bool = True):
        super().__init__(thread_bound=thread_bound)
        self._tab = tab
        self._detached = False

    @_guard
    def send(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self._check_thread()
        if self._detached:
            raise DisconnectedError("CDP session detached")
        result = self._tab.run_cdp(method, **(params or {}))
        return result if isinstance(result, dict) else {}

    def detach(self) -> None:
        self._detached = True


# ---------------------------------------------------------------------------
# SyncMouse / SyncKeyboard
# ---------------------------------------------------------------------------

class SyncMouse(_ThreadBound):
    """CDP 鼠标：与 playwright 同协议（Input.dispatchMouseEvent）。"""

    def __init__(self, page: "SyncPage"):
        super().__init__(thread_bound=page._thread_bound)
        self._page = page
        self._x = 0.0
        self._y = 0.0

    @_guard
    def _dispatch(
        self,
        event_type: str,
        x: Optional[float] = None,
        y: Optional[float] = None,
        *,
        button: str = "none",
        buttons: int = 0,
        click_count: int = 0,
        delta_x: float = 0.0,
        delta_y: float = 0.0,
    ) -> None:
        self._check_thread()
        params: Dict[str, Any] = {
            "type": event_type,
            "button": button,
            "buttons": buttons,
            "clickCount": click_count,
            "pointerType": "mouse",
        }
        if x is not None and y is not None:
            params["x"] = x
            params["y"] = y
        if event_type == "mouseWheel":
            # CDP 对 mouseWheel 强制要求 x/y（当前光标位置）
            params["x"] = self._x
            params["y"] = self._y
            params["deltaX"] = delta_x
            params["deltaY"] = delta_y
        self._page._run_cdp("Input.dispatchMouseEvent", **params)

    def move(self, x: float, y: float, steps: int = 1) -> None:
        self._check_thread()
        steps = max(1, int(steps or 1))
        start_x, start_y = self._x, self._y
        for i in range(1, steps + 1):
            ratio = i / steps
            self._dispatch(
                "mouseMoved",
                start_x + (x - start_x) * ratio,
                start_y + (y - start_y) * ratio,
            )
        self._x, self._y = float(x), float(y)

    def down(self) -> None:
        self._check_thread()
        self._dispatch("mousePressed", self._x, self._y, button="left", buttons=1, click_count=1)

    def up(self) -> None:
        self._check_thread()
        self._dispatch("mouseReleased", self._x, self._y, button="left", buttons=0, click_count=1)

    def click(self, x: float, y: float) -> None:
        self.move(x, y)
        self.down()
        self.up()

    def wheel(self, delta_x: float, delta_y: float) -> None:
        self._check_thread()
        self._dispatch("mouseWheel", delta_x=float(delta_x), delta_y=float(delta_y))


class SyncKeyboard(_ThreadBound):
    """键盘：DrissionPage actions（Input.dispatchKeyEvent）。"""

    def __init__(self, page: "SyncPage"):
        super().__init__(thread_bound=page._thread_bound)
        self._page = page

    @_guard
    def press(self, key: str) -> None:
        self._check_thread()
        actions = self._page._tab.actions
        if "+" in key:
            parts = key.split("+")
            mods = [p for p in parts[:-1] if p in _MODIFIER_NAMES]
            main = parts[-1]
            for mod in mods:
                actions.key_down(_MODIFIER_NAMES[mod])
            try:
                actions.type(_KEYS.get(main, main))
            finally:
                for mod in mods:
                    actions.key_up(_MODIFIER_NAMES[mod])
        else:
            actions.type(_KEYS.get(key, key))

    @_guard
    def down(self, key: str) -> None:
        self._check_thread()
        self._page._tab.actions.key_down(_MODIFIER_NAMES.get(key, key))

    @_guard
    def up(self, key: str) -> None:
        self._check_thread()
        self._page._tab.actions.key_up(_MODIFIER_NAMES.get(key, key))

    def type(self, text: str, delay: float = 0.0) -> None:
        self._check_thread()
        interval = max(0.0, float(delay) / 1000.0)
        self._page._tab.actions.type(text, interval=interval)


# ---------------------------------------------------------------------------
# SyncElement / SyncFrame / SyncLocator
# ---------------------------------------------------------------------------

class SyncElement(_ThreadBound):
    """ElementHandle 兼容面（包装 ChromiumElement；iframe 元素可能是 ChromiumFrame）。"""

    def __init__(self, owner: "SyncPage", dp_ele: Any):
        super().__init__(thread_bound=owner._thread_bound)
        self._owner = owner
        self._dp = dp_ele

    def _ele(self) -> Any:
        """取底层 ChromiumElement（ChromiumFrame 包装时转 frame_ele）。"""
        dp = self._dp
        if isinstance(dp, ChromiumFrame):
            return getattr(dp, "frame_ele", None) or dp
        return dp

    @_guard
    def click(self, *args: Any, **kwargs: Any) -> None:
        self._check_thread()
        timeout = kwargs.get("timeout")
        ele = self._ele()
        if timeout is not None:
            ele.click(by_js=False, timeout=float(timeout) / 1000.0)
        else:
            ele.click()

    @_guard
    def fill(self, value: str) -> None:
        self._check_thread()
        self._ele().input(str(value), clear=True)

    @_guard
    def type(self, text: str, delay: float = 0.0) -> None:
        self._check_thread()
        ele = self._ele()
        ele.focus()
        interval = max(0.0, float(delay) / 1000.0)
        self._owner._tab.actions.type(str(text), interval=interval)

    @_guard
    def press(self, key: str) -> None:
        self._check_thread()
        ele = self._ele()
        ele.focus()
        actions = self._owner._tab.actions
        if "+" in key:
            parts = key.split("+")
            mods = [p for p in parts[:-1] if p in _MODIFIER_NAMES]
            main = parts[-1]
            for mod in mods:
                actions.key_down(_MODIFIER_NAMES[mod])
            try:
                actions.type(_KEYS.get(main, main))
            finally:
                for mod in mods:
                    actions.key_up(_MODIFIER_NAMES[mod])
        else:
            actions.type(_KEYS.get(key, key))

    @_guard
    def is_visible(self) -> bool:
        self._check_thread()
        return bool(self._ele().states.is_displayed)

    @_guard
    def is_enabled(self) -> bool:
        self._check_thread()
        return bool(self._ele().states.is_enabled)

    @_guard
    def bounding_box(self) -> Optional[Dict[str, float]]:
        self._check_thread()
        ele = self._ele()
        if not ele.states.has_rect:
            return None
        loc = ele.rect.location
        size = ele.rect.size
        return {
            "x": float(loc[0]),
            "y": float(loc[1]),
            "width": float(size[0]),
            "height": float(size[1]),
        }

    @_guard
    def evaluate(self, expression: str) -> Any:
        self._check_thread()
        return _eval_element(self._ele(), expression)

    @_guard
    def get_attribute(self, name: str) -> Optional[str]:
        self._check_thread()
        value = self._ele().attr(name)
        return str(value) if value is not None else None

    @_guard
    def text_content(self) -> Optional[str]:
        self._check_thread()
        text = self._ele().text
        return str(text) if text is not None else None

    @_guard
    def inner_text(self) -> str:
        self._check_thread()
        return str(self._ele().raw_text or "")

    @_guard
    def inner_html(self) -> str:
        self._check_thread()
        return str(self._ele().html or "")

    @_guard
    def query_selector(self, selector: str) -> Optional["SyncElement"]:
        self._check_thread()
        for loc, visible in translate(selector):
            ele = self._ele().ele(loc, timeout=0)
            if not ele:
                continue
            if visible and not ele.states.is_displayed:
                continue
            return self._owner._wrap_element(ele)
        return None

    @_guard
    def query_selector_all(self, selector: str) -> List["SyncElement"]:
        self._check_thread()
        results: List[SyncElement] = []
        for loc, visible in translate(selector):
            eles = self._ele().eles(loc, timeout=0) or []
            for ele in eles:
                if not ele:
                    continue
                if visible and not ele.states.is_displayed:
                    continue
                results.append(self._owner._wrap_element(ele))
        return results

    @_guard
    def set_input_files(self, files: Any) -> None:
        self._check_thread()
        if isinstance(files, (list, tuple)):
            self._ele().input(list(files))
        else:
            self._ele().input(str(files))

    @_guard
    def screenshot(self) -> bytes:
        self._check_thread()
        data = self._ele().get_screenshot(as_bytes="png")
        return data if isinstance(data, bytes) else b""

    def content_frame(self) -> Optional["SyncFrame"]:
        self._check_thread()
        if isinstance(self._dp, ChromiumFrame):
            return self._owner._wrap_frame(self._dp)
        return None


class SyncFrame(_ThreadBound):
    """Frame 兼容面：主 frame 委托 page；子 frame 包装 ChromiumFrame。"""

    def __init__(self, page: "SyncPage", dp_frame: Any = None):
        super().__init__(thread_bound=page._thread_bound)
        self._page = page
        self._dp = dp_frame  # None = 主 frame
        self._is_main = dp_frame is None

    def _scope(self) -> Any:
        """主 frame 用 page 的 tab；子 frame 用 ChromiumFrame。"""
        return self._page._tab if self._is_main else self._dp

    @property
    @_guard
    def url(self) -> str:
        self._check_thread()
        return str(self._scope().url or "")

    def _url_raw(self) -> str:
        """免线程检查的 URL 读取（异步面属性用）。"""
        try:
            return str(self._scope().url or "")
        except Exception:
            return ""

    @property
    def is_main(self) -> bool:
        return self._is_main

    @_guard
    def query_selector(self, selector: str) -> Optional[SyncElement]:
        self._check_thread()
        for loc, visible in translate(selector):
            ele = self._scope().ele(loc, timeout=0)
            if not ele:
                continue
            if visible and not ele.states.is_displayed:
                continue
            return self._page._wrap_element(ele)
        return None

    @_guard
    def query_selector_all(self, selector: str) -> List[SyncElement]:
        self._check_thread()
        results: List[SyncElement] = []
        for loc, visible in translate(selector):
            eles = self._scope().eles(loc, timeout=0) or []
            for ele in eles:
                if not ele:
                    continue
                if visible and not ele.states.is_displayed:
                    continue
                results.append(self._page._wrap_element(ele))
        return results

    def wait_for_selector(
        self, selector: str, timeout: Optional[float] = None, state: str = "visible"
    ) -> Optional[SyncElement]:
        self._check_thread()
        timeout_ms = timeout if timeout is not None else self._page._default_timeout
        deadline = time.monotonic() + timeout_ms / 1000.0
        while True:
            try:
                element = self.query_selector(selector)
                if element is not None:
                    if state != "visible" or element.is_visible():
                        return element
            except Exception:
                pass
            if time.monotonic() >= deadline:
                raise PlaywrightTimeoutError(
                    f"Timeout {timeout_ms}ms exceeded while waiting for selector \"{selector}\""
                )
            time.sleep(0.05)

    @_guard
    def evaluate(self, expression: str) -> Any:
        self._check_thread()
        return _eval_noarg(self._scope(), expression)

    @_guard
    def content(self) -> str:
        self._check_thread()
        return str(self._scope().html or "")

    def wait_for_load_state(self, state: str = "load", timeout: Optional[float] = None) -> None:
        self._check_thread()
        seconds = (timeout or self._page._default_timeout) / 1000.0
        if state in ("load", "domcontentloaded"):
            self._scope().wait.doc_loaded(timeout=seconds)
        elif state == "networkidle":
            # 子 frame 不追踪网络，退化为文档加载完成
            self._scope().wait.doc_loaded(timeout=seconds)

    def frame_element(self) -> Optional[SyncElement]:
        if self._is_main:
            return None
        self._check_thread()
        frame_ele = getattr(self._dp, "frame_ele", None)
        return SyncElement(self._page, frame_ele) if frame_ele is not None else None

    @property
    def frames(self) -> List["SyncFrame"]:
        return []

    @property
    def page(self) -> "SyncPage":
        return self._page


class SyncLocator(_ThreadBound):
    """Locator 兼容面（仅覆盖报告中的极小用法面）。"""

    def __init__(self, owner: Any, selector: str, index: Optional[int] = None):
        super().__init__(thread_bound=owner._thread_bound)
        self._owner = owner
        self._selector = selector
        self._index = index

    def _all(self) -> List[SyncElement]:
        return self._owner.query_selector_all(self._selector)

    def _pick(self) -> Optional[SyncElement]:
        elements = self._all()
        if not elements:
            return None
        if self._index is None:
            return elements[0]
        return elements[self._index] if 0 <= self._index < len(elements) else None

    def count(self) -> int:
        self._check_thread()
        return len(self._all())

    @property
    def first(self) -> "SyncLocator":
        return SyncLocator(self._owner, self._selector, index=0)

    def nth(self, index: int) -> "SyncLocator":
        return SyncLocator(self._owner, self._selector, index=int(index))

    def all(self) -> List[SyncElement]:
        self._check_thread()
        return self._all()

    def text_content(self) -> Optional[str]:
        self._check_thread()
        element = self._pick()
        return element.text_content() if element else None

    def click(self, timeout: Optional[float] = None) -> None:
        self._check_thread()
        if timeout is None:
            element = self._pick()
            if element is None:
                raise PlaywrightTimeoutError(
                    f"Timeout exceeded while waiting for selector \"{self._selector}\""
                )
            element.click()
            return
        deadline = time.monotonic() + timeout / 1000.0
        while True:
            element = self._pick()
            if element is not None:
                element.click()
                return
            if time.monotonic() >= deadline:
                raise PlaywrightTimeoutError(
                    f"Timeout {timeout}ms exceeded while waiting for selector \"{self._selector}\""
                )
            time.sleep(0.1)

    def fill(self, value: str) -> None:
        self._check_thread()
        element = self._pick()
        if element is None:
            raise PlaywrightTimeoutError(f"Selector \"{self._selector}\" did not match any element")
        element.fill(value)

    def is_visible(self) -> bool:
        self._check_thread()
        element = self._pick()
        return element.is_visible() if element else False

    def bounding_box(self) -> Optional[Dict[str, float]]:
        self._check_thread()
        element = self._pick()
        return element.bounding_box() if element else None


# ---------------------------------------------------------------------------
# SyncPage / SyncContext / SyncBrowser
# ---------------------------------------------------------------------------

class SyncPage(_ThreadBound):
    """Page 兼容面（包装一个 DrissionPage tab：ChromiumPage/MixTab/ChromiumFrame 根）。"""

    def __init__(
        self,
        tab: Any,
        browser: Optional["SyncBrowser"] = None,
        context: Optional["SyncContext"] = None,
        thread_bound: bool = True,
    ):
        super().__init__(thread_bound=thread_bound)
        self._tab = tab
        self._browser = browser
        self._context = context
        self._default_timeout = 30000.0
        self._default_navigation_timeout: Optional[float] = None
        self._closed = False
        self._tracker = ResponseTracker(tab.driver)
        self._init_scripts: List[str] = []
        self._main_frame = SyncFrame(self, None)
        self._child_frames: Dict[int, SyncFrame] = {}
        # 鼠标/键盘必须页面级缓存：SyncMouse 内部维护光标当前位置（x/y 状态），
        # 若每次属性访问都新建实例，down()/wheel() 会丢失上次 move() 的坐标。
        self._mouse_obj = SyncMouse(self)
        self._keyboard_obj = SyncKeyboard(self)

    # ---- 内部 ----

    def _run_cdp(self, method: str, **params: Any) -> Dict[str, Any]:
        self._check_thread()
        if self._closed:
            raise TargetClosedError("Page has been closed")
        result = self._tab.run_cdp(method, **params)
        return result if isinstance(result, dict) else {}

    def _wrap_element(self, dp_ele: Any) -> SyncElement:
        return SyncElement(self, dp_ele)

    def _wrap_frame(self, dp_frame: Any) -> SyncFrame:
        key = id(dp_frame)
        cached = self._child_frames.get(key)
        if cached is None:
            cached = SyncFrame(self, dp_frame)
            self._child_frames[key] = cached
        return cached

    def _refresh_frames(self) -> None:
        try:
            current = list(self._tab.get_frames() or [])
        except Exception:
            current = []
        self._child_frames = {
            key: frame for key, frame in self._child_frames.items() if key in {id(f) for f in current}
        }
        for dp_frame in current:
            self._wrap_frame(dp_frame)

    def _apply_init_scripts(self) -> None:
        for script in self._init_scripts:
            try:
                self._tab.add_init_js(script)
            except Exception:
                logger.debug("browser_compat: add_init_js 失败（忽略）")

    def _url_raw(self) -> str:
        """免线程检查的 URL 读取（异步面属性用；单次轻量 CDP 调用）。"""
        try:
            return str(self._tab.url or "")
        except Exception:
            return ""

    def _frames_raw(self) -> List["SyncFrame"]:
        return [self._main_frame] + list(self._child_frames.values())

    # ---- 导航 ----

    @_guard
    def goto(
        self,
        url: str,
        wait_until: Optional[str] = None,
        timeout: Optional[float] = None,
    ) -> Any:
        self._check_thread()
        seconds = (
            (timeout or self._default_navigation_timeout or self._default_timeout) / 1000.0
        )
        self._tab.get(url, timeout=seconds)
        if wait_until in (None, "load", "domcontentloaded"):
            self._tab.wait.doc_loaded(timeout=seconds)
        elif wait_until == "networkidle":
            self._tracker.wait_network_idle(seconds)
        self._refresh_frames()
        return None

    @_guard
    def reload(self, wait_until: Optional[str] = None, timeout: Optional[float] = None) -> None:
        self._check_thread()
        seconds = (
            (timeout or self._default_navigation_timeout or self._default_timeout) / 1000.0
        )
        self._tab.refresh()
        if wait_until in (None, "load", "domcontentloaded"):
            self._tab.wait.doc_loaded(timeout=seconds)
        elif wait_until == "networkidle":
            self._tracker.wait_network_idle(seconds)
        self._refresh_frames()

    @_guard
    def wait_for_load_state(
        self, state: str = "load", timeout: Optional[float] = None
    ) -> None:
        self._check_thread()
        seconds = (timeout or self._default_timeout) / 1000.0
        if state in ("load", "domcontentloaded"):
            self._tab.wait.doc_loaded(timeout=seconds)
        elif state == "networkidle":
            self._tracker.wait_network_idle(seconds)

    def wait_for_timeout(self, timeout: float) -> None:
        time.sleep(timeout / 1000.0)

    # ---- 属性 ----

    @_guard
    def title(self) -> str:
        self._check_thread()
        return str(self._tab.title or "")

    @property
    @_guard
    def url(self) -> str:
        self._check_thread()
        return str(self._tab.url or "")

    @_guard
    def content(self) -> str:
        self._check_thread()
        return str(self._tab.html or "")

    # ---- JS ----

    @_guard
    def evaluate(self, expression: str) -> Any:
        self._check_thread()
        return _eval_noarg(self._tab, expression)

    @_guard
    def wait_for_function(self, expression: str, timeout: Optional[float] = None) -> Any:
        self._check_thread()
        timeout_ms = timeout if timeout is not None else self._default_timeout
        deadline = time.monotonic() + timeout_ms / 1000.0
        while True:
            try:
                result = self.evaluate(expression)
                if result:
                    return result
            except Exception:
                pass
            if time.monotonic() >= deadline:
                raise PlaywrightTimeoutError(
                    f"Timeout {timeout_ms}ms exceeded while waiting for function"
                )
            time.sleep(0.1)

    # ---- 元素 ----

    @_guard
    def query_selector(self, selector: str) -> Optional[SyncElement]:
        self._check_thread()
        for loc, visible in translate(selector):
            try:
                ele = self._tab.ele(loc, timeout=0)
            except Exception:
                ele = None
            if not ele:
                continue
            if visible and not ele.states.is_displayed:
                continue
            return self._wrap_element(ele)
        return None

    @_guard
    def query_selector_all(self, selector: str) -> List[SyncElement]:
        self._check_thread()
        results: List[SyncElement] = []
        for loc, visible in translate(selector):
            eles = self._tab.eles(loc, timeout=0) or []
            for ele in eles:
                if not ele:
                    continue
                if visible and not ele.states.is_displayed:
                    continue
                results.append(self._wrap_element(ele))
        return results

    def wait_for_selector(
        self, selector: str, timeout: Optional[float] = None, state: str = "visible"
    ) -> Optional[SyncElement]:
        self._check_thread()
        timeout_ms = timeout if timeout is not None else self._default_timeout
        deadline = time.monotonic() + timeout_ms / 1000.0
        while True:
            try:
                element = self.query_selector(selector)
                if element is not None:
                    if state != "visible" or element.is_visible():
                        return element
            except Exception:
                pass
            if time.monotonic() >= deadline:
                raise PlaywrightTimeoutError(
                    f"Timeout {timeout_ms}ms exceeded while waiting for selector \"{selector}\""
                )
            time.sleep(0.05)

    def fill(self, selector: str, value: str, timeout: Optional[float] = None) -> None:
        element = self.wait_for_selector(selector, timeout=timeout)
        if element is None:
            raise PlaywrightTimeoutError(f"Selector \"{selector}\" did not match any element")
        element.fill(value)

    def click(self, selector: str, timeout: Optional[float] = None) -> None:
        element = self.wait_for_selector(selector, timeout=timeout)
        if element is None:
            raise PlaywrightTimeoutError(f"Selector \"{selector}\" did not match any element")
        element.click()

    def type(self, selector: str, text: str, delay: float = 0.0, timeout: Optional[float] = None) -> None:
        element = self.wait_for_selector(selector, timeout=timeout)
        if element is None:
            raise PlaywrightTimeoutError(f"Selector \"{selector}\" did not match any element")
        element.type(text, delay=delay)

    def locator(self, selector: str) -> SyncLocator:
        self._check_thread()
        return SyncLocator(self, selector)

    def text_content(self, selector: str) -> Optional[str]:
        element = self.query_selector(selector)
        return element.text_content() if element is not None else None

    # ---- 脚本/事件/截图 ----

    @_guard
    def add_init_script(self, script: str) -> None:
        self._check_thread()
        self._init_scripts.append(script)
        self._tab.add_init_js(script)

    def on(self, event: str, handler: Callable[..., Any]) -> None:
        self._check_thread()
        if event == "response":
            self._tracker.on_response(handler)
        else:
            logger.warning(f"browser_compat: 不支持的事件类型 page.on({event!r})，已忽略")

    @_guard
    def screenshot(self, full_page: bool = False) -> bytes:
        self._check_thread()
        data = self._tab.get_screenshot(as_bytes="png", full_page=full_page)
        return data if isinstance(data, bytes) else b""

    # ---- 超时/前台/状态/关闭 ----

    def set_default_timeout(self, timeout: float) -> None:
        self._default_timeout = float(timeout)

    def set_default_navigation_timeout(self, timeout: float) -> None:
        self._default_navigation_timeout = float(timeout)

    @_guard
    def bring_to_front(self) -> None:
        self._check_thread()
        try:
            self._tab.set.activate()
        except Exception:
            pass

    @_guard
    def is_closed(self) -> bool:
        if self._closed:
            return True
        try:
            return not bool(getattr(self._tab.driver, "is_running", False))
        except Exception:
            return True

    def close(self) -> None:
        """关闭标签页（尽力而为，允许跨线程）。"""
        if self._closed or getattr(self, "_shared_account_page", False):
            return
        self._closed = True
        try:
            self._tracker.close()
        except Exception:
            pass
        try:
            self._tab.close()
        except Exception:
            logger.debug("browser_compat: tab.close() 失败（忽略）")
        if self._context is not None:
            self._context._remove_page(self)

    def new_cdp_session(self, page: Optional["SyncPage"] = None) -> SyncCDPSession:
        self._check_thread()
        return SyncCDPSession(self._tab, thread_bound=self._thread_bound)

    # ---- 派生对象 ----

    @property
    def mouse(self) -> SyncMouse:
        return self._mouse_obj

    @property
    def keyboard(self) -> SyncKeyboard:
        return self._keyboard_obj

    @property
    def context(self) -> Optional["SyncContext"]:
        return self._context

    @property
    def browser(self) -> Optional["SyncBrowser"]:
        return self._browser

    @property
    def main_frame(self) -> SyncFrame:
        return self._main_frame

    @property
    def frames(self) -> List[SyncFrame]:
        self._check_thread()
        self._refresh_frames()
        return [self._main_frame] + list(self._child_frames.values())


class SyncContext:
    """BrowserContext 兼容面：BitBrowser 窗口 = 一个浏览器实例 + 一个上下文。"""

    def __init__(self, browser: "SyncBrowser", pages: List[SyncPage]):
        self._browser = browser
        self._pages: List[SyncPage] = list(pages)
        self._target_id: str | None = None
        self._init_scripts: List[str] = []
        self._event_handlers: Dict[str, List[Callable[..., Any]]] = {}
        for page in self._pages:
            page._context = self

    @property
    def browser(self) -> "SyncBrowser":
        return self._browser

    @property
    def pages(self) -> List[SyncPage]:
        """页列表，账号业务页排在首位，且不含客户端界面页。

        BitBrowser 的「一账号一实例」下 ``pages[0]`` 必然是账号页，业务代码据此
        取页；内置浏览器一个实例里同时有客户端界面页和账号页，故这里
        ① 把账号页前置、② 把界面页整个排除，让既有调用点语义保持正确。

        排除界面页是必须的：界面页属于客户端自身，既不是自动化目标，也绝不能被
        close()（关掉它用户就看到「窗口闪退」）。账号页尚未打开时返回空列表，
        调用方据此显式处理，而不是误操作界面页。
        """
        live = [p for p in self._live_pages() if not _is_client_ui_page(p)]
        primary = _pick_primary_page(live)
        if primary is None or not live or live[0] is primary:
            return live
        return [primary] + [p for p in live if p is not primary]

    def resync_pages(self) -> None:
        """重新枚举浏览器里的页面，把新出现的页（如刚打开的账号窗口）纳入管理。

        连接建立时只快照了当时的页面；账号窗口是随后由 Electron 主进程打开的，
        不重新枚举就永远看不到它，``pages`` 会一直是空列表。
        """
        try:
            tabs = list(self._browser._list_page_tabs() or [])
        except Exception as exc:  # noqa: BLE001
            logger.debug(f"browser_compat: 重新枚举页面失败（忽略）: {exc}")
            return

        # 以 tab 对象身份与 tab_id 双重去重：tab_id 可能取不到，此时退回对象身份，
        # 否则同一页会被反复追加，pages 列表越滚越长。
        known_tabs = [getattr(p, "_tab", None) for p in self._pages]
        known_ids = {getattr(t, "tab_id", None) for t in known_tabs if t is not None}
        known_ids.discard(None)
        for tab in tabs:
            if any(tab is t for t in known_tabs):
                continue
            tab_id = getattr(tab, "tab_id", None)
            if tab_id is not None and tab_id in known_ids:
                continue
            page = SyncPage(
                tab,
                browser=self._browser,
                context=self,
                thread_bound=getattr(self._browser, "_thread_bound", True),
            )
            page._init_scripts = list(self._init_scripts)
            for event, handlers in self._event_handlers.items():
                for handler in handlers:
                    page.on(event, handler)
            self._pages.append(page)
            if tab_id is not None:
                known_ids.add(tab_id)

    def bind_target(self, target_id: str) -> None:
        if not target_id:
            raise ValueError("账号浏览器目标标识为空")
        self._target_id = str(target_id)
        self.resync_pages()
        for page in self._live_pages():
            page._shared_account_page = True

    def _live_pages(self) -> List[SyncPage]:
        return [page for page in self._pages
                if (self._target_id is None or str(getattr(page._tab, "tab_id", "")) == self._target_id)
                and not page.is_closed()]

    def _primary_page(self) -> Optional[SyncPage]:
        """挑出账号业务页（用于 cookie 读写）。"""
        live = self._live_pages()
        return _pick_primary_page(live)

    def _pages_raw(self) -> List[SyncPage]:
        """免线程检查/免 CDP 的页列表（异步面属性用）。"""
        return [page for page in self._pages
                if self._target_id is None or str(getattr(page._tab, "tab_id", "")) == self._target_id]

    def _remove_page(self, page: SyncPage) -> None:
        if page in self._pages:
            self._pages.remove(page)

    def new_page(self) -> SyncPage:
        tab = self._browser.new_tab()
        page = SyncPage(
            tab,
            browser=self._browser,
            context=self,
            thread_bound=getattr(self._browser, "_thread_bound", True),
        )
        page._init_scripts = list(self._init_scripts)
        page._apply_init_scripts()
        for event, handlers in self._event_handlers.items():
            for handler in handlers:
                page.on(event, handler)
        self._pages.append(page)
        return page

    def add_init_script(self, script: str) -> None:
        self._init_scripts.append(script)
        for page in self.pages:
            page._init_scripts.append(script)
            try:
                page._tab.add_init_js(script)
            except Exception:
                pass

    def cookies(self) -> List[Dict[str, Any]]:
        page = self._primary_page()
        if page is None:
            return []
        try:
            # DrissionPage 的 cookies(all_info=True) 在内置浏览器上返回空，
            # 原生 CDP 返回完整字段，故直接走 CDP。
            result = page._run_cdp("Network.getCookies")
            return [dict(c) for c in (result.get("cookies") or []) if isinstance(c, dict)]
        except Exception:
            return []

    def add_cookies(self, cookies: List[Dict[str, Any]]) -> None:
        page = self._primary_page()
        if page is None:
            return
        page._tab.set.cookies(list(cookies))

    def clear_cookies(self) -> None:
        page = self._primary_page()
        if page is None:
            return
        try:
            page._tab.set.cookies.clear()
        except Exception:
            logger.debug("browser_compat: clear_cookies 失败（忽略）")

    def new_cdp_session(self, page: SyncPage) -> SyncCDPSession:
        return page.new_cdp_session()

    def on(self, event: str, handler: Callable[..., Any]) -> None:
        self._event_handlers.setdefault(event, []).append(handler)
        for page in self.pages:
            page.on(event, handler)

    def close(self) -> None:
        """断开所有页面与浏览器连接（尽力而为，允许跨线程）。"""
        for page in list(self._pages):
            try:
                page.close()
            except Exception:
                pass
        try:
            self._browser.close()
        except Exception:
            pass


class SyncBrowser:
    """Browser 兼容面：包装 DrissionPage Chromium（连接已有比特浏览器实例）。"""

    def __init__(self, dp_browser: Any, primary_tab: Any, thread_bound: bool = True):
        self._dp = dp_browser
        self._thread_bound = bool(thread_bound)
        self._contexts: List[SyncContext] = []
        tabs = self._list_page_tabs()
        if primary_tab is not None and not any(t.tab_id == primary_tab.tab_id for t in tabs):
            tabs.append(primary_tab)
        pages = [SyncPage(t, browser=self, thread_bound=thread_bound) for t in tabs]
        context = SyncContext(self, pages)
        self._contexts.append(context)

    def _list_page_tabs(self) -> List[Any]:
        try:
            return list(self._dp.get_tabs(tab_type="page") or [])
        except Exception:
            return []

    @property
    def contexts(self) -> List[SyncContext]:
        return list(self._contexts)

    def new_tab(self) -> Any:
        return self._dp.new_tab()

    def close(self) -> None:
        """只断开 CDP 连接，不关闭比特浏览器进程（尽力而为，允许跨线程）。"""
        try:
            driver = getattr(self._dp, "driver", None)
            if driver is not None:
                try:
                    driver.stop()
                except Exception:
                    pass
        except Exception:
            logger.debug("browser_compat: browser driver 断开失败（忽略）")
