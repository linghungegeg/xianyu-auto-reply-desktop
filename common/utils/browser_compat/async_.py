"""playwright 兼容层（异步面）：Async* 包装 sync 实现。

所有同步操作串行跑在一个专用单线程执行器上（DrissionPage 对象非线程安全，
单线程执行器既保证串行又避免事件循环被 CDP 阻塞）。

对事件循环线程的少数同步访问（如 ``page.url`` 属性）走免线程检查的原始读取
（driver 层支持多线程并发 send，单次轻量 CDP 调用风险可控）。
"""
from __future__ import annotations

import asyncio
import functools
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

from .sync import (
    SyncBrowser,
    SyncCDPSession,
    SyncContext,
    SyncElement,
    SyncLocator,
    SyncPage,
)


class AsyncBridge:
    """专用单线程执行器：把 sync 兼容层调用搬到固定线程串行执行。"""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="browser-compat-async"
        )

    def run(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> asyncio.Future:
        loop = asyncio.get_running_loop()
        if kwargs:
            return loop.run_in_executor(
                self._executor, functools.partial(fn, *args, **kwargs)
            )
        return loop.run_in_executor(self._executor, fn, *args)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


class AsyncPage:
    def __init__(self, sync_page: SyncPage, bridge: AsyncBridge):
        self._sync = sync_page
        self._bridge = bridge

    # 同步属性（playwright async API 中这些也是属性，不 await）
    @property
    def url(self) -> str:
        return self._sync._url_raw()

    @property
    def mouse(self) -> "AsyncMouse":
        return AsyncMouse(self._sync, self._bridge)

    @property
    def keyboard(self) -> "AsyncKeyboard":
        return AsyncKeyboard(self._sync, self._bridge)

    @property
    def context(self) -> "AsyncContext":
        return self._sync._context._async_proxy

    @property
    def frames(self) -> List[Any]:
        return self._sync._frames_raw()

    # 同步方法（不 await）
    def locator(self, selector: str) -> "AsyncLocator":
        return AsyncLocator(self._sync.locator(selector), self._bridge)

    def on(self, event: str, handler: Callable[..., Any]) -> None:
        self._sync.on(event, handler)

    def set_default_timeout(self, timeout: float) -> None:
        self._sync.set_default_timeout(timeout)

    def set_default_navigation_timeout(self, timeout: float) -> None:
        self._sync.set_default_navigation_timeout(timeout)

    # 异步方法
    async def goto(self, url: str, wait_until: Optional[str] = None, timeout: Optional[float] = None) -> Any:
        return await self._bridge.run(self._sync.goto, url, wait_until=wait_until, timeout=timeout)

    async def reload(self, wait_until: Optional[str] = None, timeout: Optional[float] = None) -> None:
        return await self._bridge.run(self._sync.reload, wait_until=wait_until, timeout=timeout)

    async def title(self) -> str:
        return await self._bridge.run(self._sync.title)

    async def content(self) -> str:
        return await self._bridge.run(self._sync.content)

    async def evaluate(self, expression: str) -> Any:
        return await self._bridge.run(self._sync.evaluate, expression)

    async def query_selector(self, selector: str) -> Optional[AsyncElement]:
        element = await self._bridge.run(self._sync.query_selector, selector)
        return AsyncElement(element, self._bridge) if element is not None else None

    async def query_selector_all(self, selector: str) -> List[AsyncElement]:
        elements = await self._bridge.run(self._sync.query_selector_all, selector)
        return [AsyncElement(e, self._bridge) for e in elements]

    async def wait_for_selector(self, selector: str, timeout: Optional[float] = None, state: str = "visible") -> Optional[AsyncElement]:
        element = await self._bridge.run(
            self._sync.wait_for_selector, selector, timeout=timeout, state=state
        )
        return AsyncElement(element, self._bridge) if element is not None else None

    async def wait_for_function(self, expression: str, timeout: Optional[float] = None) -> Any:
        return await self._bridge.run(self._sync.wait_for_function, expression, timeout=timeout)

    async def wait_for_load_state(self, state: str = "load", timeout: Optional[float] = None) -> None:
        return await self._bridge.run(self._sync.wait_for_load_state, state=state, timeout=timeout)

    async def wait_for_timeout(self, timeout: float) -> None:
        return await self._bridge.run(self._sync.wait_for_timeout, timeout)

    async def fill(self, selector: str, value: str, timeout: Optional[float] = None) -> None:
        return await self._bridge.run(self._sync.fill, selector, value, timeout=timeout)

    async def click(self, selector: str, timeout: Optional[float] = None) -> None:
        return await self._bridge.run(self._sync.click, selector, timeout=timeout)

    async def type(self, selector: str, text: str, delay: float = 0.0, timeout: Optional[float] = None) -> None:
        return await self._bridge.run(self._sync.type, selector, text, delay=delay, timeout=timeout)

    async def add_init_script(self, script: str) -> None:
        return await self._bridge.run(self._sync.add_init_script, script)

    async def screenshot(self, full_page: bool = False) -> bytes:
        return await self._bridge.run(self._sync.screenshot, full_page=full_page)

    async def bring_to_front(self) -> None:
        return await self._bridge.run(self._sync.bring_to_front)

    async def is_closed(self) -> bool:
        return await self._bridge.run(self._sync.is_closed)

    async def close(self) -> None:
        return await self._bridge.run(self._sync.close)

    async def new_cdp_session(self, page: Optional["AsyncPage"] = None) -> "AsyncCDPSession":
        sync_target = page._sync if page is not None else self._sync
        session = await self._bridge.run(sync_target.new_cdp_session)
        return AsyncCDPSession(session, self._bridge)


class AsyncMouse:
    def __init__(self, sync_page: SyncPage, bridge: AsyncBridge):
        self._sync = sync_page
        self._bridge = bridge

    async def move(self, x: float, y: float, steps: int = 1) -> None:
        await self._bridge.run(self._sync.mouse.move, x, y, steps=steps)

    async def down(self) -> None:
        await self._bridge.run(self._sync.mouse.down)

    async def up(self) -> None:
        await self._bridge.run(self._sync.mouse.up)

    async def click(self, x: float, y: float) -> None:
        await self._bridge.run(self._sync.mouse.click, x, y)

    async def wheel(self, delta_x: float, delta_y: float) -> None:
        await self._bridge.run(self._sync.mouse.wheel, delta_x, delta_y)


class AsyncKeyboard:
    def __init__(self, sync_page: SyncPage, bridge: AsyncBridge):
        self._sync = sync_page
        self._bridge = bridge

    async def press(self, key: str) -> None:
        await self._bridge.run(self._sync.keyboard.press, key)

    async def down(self, key: str) -> None:
        await self._bridge.run(self._sync.keyboard.down, key)

    async def up(self, key: str) -> None:
        await self._bridge.run(self._sync.keyboard.up, key)

    async def type(self, text: str, delay: float = 0.0) -> None:
        await self._bridge.run(self._sync.keyboard.type, text, delay=delay)


class AsyncElement:
    def __init__(self, sync_element: SyncElement, bridge: AsyncBridge):
        self._sync = sync_element
        self._bridge = bridge

    async def click(self, *args: Any, **kwargs: Any) -> None:
        return await self._bridge.run(self._sync.click, *args, **kwargs)

    async def fill(self, value: str) -> None:
        return await self._bridge.run(self._sync.fill, value)

    async def type(self, text: str, delay: float = 0.0) -> None:
        return await self._bridge.run(self._sync.type, text, delay=delay)

    async def press(self, key: str) -> None:
        return await self._bridge.run(self._sync.press, key)

    async def is_visible(self) -> bool:
        return await self._bridge.run(self._sync.is_visible)

    async def is_enabled(self) -> bool:
        return await self._bridge.run(self._sync.is_enabled)

    async def inner_text(self) -> str:
        return await self._bridge.run(self._sync.inner_text)

    async def text_content(self) -> Optional[str]:
        return await self._bridge.run(self._sync.text_content)

    async def bounding_box(self) -> Optional[Dict[str, float]]:
        return await self._bridge.run(self._sync.bounding_box)

    async def get_attribute(self, name: str) -> Optional[str]:
        return await self._bridge.run(self._sync.get_attribute, name)

    async def evaluate(self, expression: str) -> Any:
        return await self._bridge.run(self._sync.evaluate, expression)

    async def set_input_files(self, files: Any) -> None:
        return await self._bridge.run(self._sync.set_input_files, files)

    async def screenshot(self) -> bytes:
        return await self._bridge.run(self._sync.screenshot)

    async def query_selector(self, selector: str) -> Optional["AsyncElement"]:
        element = await self._bridge.run(self._sync.query_selector, selector)
        return AsyncElement(element, self._bridge) if element is not None else None

    async def query_selector_all(self, selector: str) -> List["AsyncElement"]:
        elements = await self._bridge.run(self._sync.query_selector_all, selector)
        return [AsyncElement(e, self._bridge) for e in elements]

    def content_frame(self) -> Any:
        frame = self._sync.content_frame()
        return AsyncFrame(frame, self._bridge) if frame is not None else None


class AsyncFrame:
    def __init__(self, sync_frame: Any, bridge: AsyncBridge):
        self._sync = sync_frame
        self._bridge = bridge

    @property
    def url(self) -> str:
        return self._sync._url_raw()

    async def query_selector(self, selector: str) -> Optional[AsyncElement]:
        element = await self._bridge.run(self._sync.query_selector, selector)
        return AsyncElement(element, self._bridge) if element is not None else None

    async def query_selector_all(self, selector: str) -> List[AsyncElement]:
        elements = await self._bridge.run(self._sync.query_selector_all, selector)
        return [AsyncElement(e, self._bridge) for e in elements]

    async def wait_for_selector(self, selector: str, timeout: Optional[float] = None) -> Optional[AsyncElement]:
        element = await self._bridge.run(self._sync.wait_for_selector, selector, timeout=timeout)
        return AsyncElement(element, self._bridge) if element is not None else None

    async def wait_for_load_state(self, state: str = "load", timeout: Optional[float] = None) -> None:
        return await self._bridge.run(self._sync.wait_for_load_state, state=state, timeout=timeout)

    async def evaluate(self, expression: str) -> Any:
        return await self._bridge.run(self._sync.evaluate, expression)

    async def content(self) -> str:
        return await self._bridge.run(self._sync.content)


class AsyncLocator:
    def __init__(self, sync_locator: SyncLocator, bridge: AsyncBridge):
        self._sync = sync_locator
        self._bridge = bridge

    @property
    def first(self) -> "AsyncLocator":
        return AsyncLocator(self._sync.first, self._bridge)

    def nth(self, index: int) -> "AsyncLocator":
        return AsyncLocator(self._sync.nth(index), self._bridge)

    async def count(self) -> int:
        return await self._bridge.run(self._sync.count)

    async def text_content(self) -> Optional[str]:
        return await self._bridge.run(self._sync.text_content)

    async def click(self, timeout: Optional[float] = None) -> None:
        return await self._bridge.run(self._sync.click, timeout=timeout)

    async def fill(self, value: str) -> None:
        return await self._bridge.run(self._sync.fill, value)

    async def is_visible(self) -> bool:
        return await self._bridge.run(self._sync.is_visible)

    async def bounding_box(self) -> Optional[Dict[str, float]]:
        return await self._bridge.run(self._sync.bounding_box)


class AsyncCDPSession:
    def __init__(self, sync_session: SyncCDPSession, bridge: AsyncBridge):
        self._sync = sync_session
        self._bridge = bridge

    async def send(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return await self._bridge.run(self._sync.send, method, params)

    async def detach(self) -> None:
        return await self._bridge.run(self._sync.detach)


class AsyncContext:
    def __init__(self, sync_context: SyncContext, bridge: AsyncBridge):
        self._sync = sync_context
        self._bridge = bridge
        sync_context._async_proxy = self

    @property
    def pages(self) -> List[AsyncPage]:
        """可操作页列表（与同步面一致：已排除客户端界面页）。

        不能直接用 ``_pages_raw()``——那会连客户端界面页一起返回，调用方
        （如登录前重置上下文）可能把它关掉，用户就看到「窗口闪退」。
        新出现的页（如刚打开的账号窗口）需先 ``resync_pages()`` 才会进入列表。
        """
        return [p._async_proxy for p in self._sync.pages if hasattr(p, "_async_proxy")]

    async def resync_pages(self) -> None:
        """重新枚举页面，把新出现的页（如刚打开的账号窗口）纳入管理。"""
        await self._bridge.run(self._sync.resync_pages)
        # 新建的 SyncPage 还没有 async 代理，这里补上，否则 pages 会漏掉它们。
        for page in self._sync._pages_raw():
            if not hasattr(page, "_async_proxy"):
                page._async_proxy = AsyncPage(page, self._bridge)

    async def new_page(self) -> AsyncPage:
        page = await self._bridge.run(self._sync.new_page)
        proxy = AsyncPage(page, self._bridge)
        page._async_proxy = proxy
        return proxy

    async def cookies(self) -> List[Dict[str, Any]]:
        return await self._bridge.run(self._sync.cookies)

    async def add_cookies(self, cookies: List[Dict[str, Any]]) -> None:
        return await self._bridge.run(self._sync.add_cookies, cookies)

    async def clear_cookies(self) -> None:
        return await self._bridge.run(self._sync.clear_cookies)

    async def add_init_script(self, script: str) -> None:
        return await self._bridge.run(self._sync.add_init_script, script)

    async def new_cdp_session(self, page: AsyncPage) -> AsyncCDPSession:
        session = await self._bridge.run(self._sync.new_cdp_session, page._sync)
        return AsyncCDPSession(session, self._bridge)

    def on(self, event: str, handler: Callable[..., Any]) -> None:
        self._sync.on(event, handler)

    async def close(self) -> None:
        return await self._bridge.run(self._sync.close)


class AsyncBrowser:
    def __init__(self, sync_browser: SyncBrowser, bridge: AsyncBridge):
        self._sync = sync_browser
        self._bridge = bridge

    @property
    def contexts(self) -> List[AsyncContext]:
        return [c._async_proxy for c in self._sync.contexts if hasattr(c, "_async_proxy")]

    async def close(self) -> None:
        return await self._bridge.run(self._sync.close)


def wrap_browser(sync_browser: SyncBrowser, bridge: AsyncBridge) -> AsyncBrowser:
    """把一个 SyncBrowser 及其上下文/页面挂上 async 代理并返回 AsyncBrowser。"""
    async_browser = AsyncBrowser(sync_browser, bridge)
    for context in sync_browser.contexts:
        proxy = AsyncContext(context, bridge)
        for page in context._pages_raw():
            page_proxy = AsyncPage(page, bridge)
            page._async_proxy = page_proxy
    return async_browser
