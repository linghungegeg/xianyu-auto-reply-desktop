"""事件支持：page.on("response") / 网络空闲等待（DrissionPage 后端）。

实现策略：在 tab 的 Driver 上注册（链式包装，不破坏 DrissionPage 自身回调）
Network.requestWillBeSent / Network.loadingFinished / Network.loadingFailed /
Network.responseReceived 四个 CDP 事件，自己维护：

- 在途请求计数（用于 wait_for_load_state("networkidle") 的近似实现）；
- 响应记录队列（用于 on("response") 回调，Response 对象按需用
  Network.getResponseBody 取响应体，支持 .json()）。

说明：不使用 DrissionPage 的 tab.listen，因为 listen.start() 会直接覆盖
driver 上的事件回调（driver.set_callback 是替换语义），与本跟踪器冲突。
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable, Dict, List, Optional


class Response:
    """playwright Response 的最小兼容面（.url / .status / .json() / .text()）。"""

    def __init__(self, driver: Any, request_id: str, url: str, status: int):
        self._driver = driver
        self._request_id = request_id
        self._url = url
        self._status = status
        self._body: Optional[str] = None

    @property
    def url(self) -> str:
        return self._url

    @property
    def status(self) -> int:
        return self._status

    @property
    def ok(self) -> bool:
        return 200 <= self._status < 300

    def _load_body(self) -> str:
        if self._body is None:
            try:
                result = self._driver.run(
                    "Network.getResponseBody", requestId=self._request_id
                )
                if isinstance(result, dict) and "error" not in result:
                    self._body = result.get("body") or ""
                else:
                    self._body = ""
            except Exception:
                self._body = ""
        return self._body

    def text(self) -> str:
        return self._load_body()

    def body(self) -> bytes:
        return self._load_body().encode("utf-8", "ignore")

    def json(self) -> Any:
        return json.loads(self._load_body() or "null")


class ResponseTracker:
    """单个 tab 的网络事件跟踪器。

    线程模型：CDP 事件回调在 DrissionPage Driver 的事件线程上执行；
    handlers（业务回调，如 capture_slide_response）只读写 Python 变量，安全。
    """

    def __init__(self, driver: Any):
        self._driver = driver
        self._handlers: List[Callable[[Response], None]] = []
        self._inflight = 0
        self._lock = threading.Lock()
        self._registered = False

    # ---------- 注册 ----------

    def register(self) -> None:
        if self._registered:
            return
        self._registered = True
        events = {
            "Network.requestWillBeSent": self._on_request,
            "Network.loadingFinished": self._on_loaded,
            "Network.loadingFailed": self._on_loaded,
            "Network.responseReceived": self._on_response,
        }
        try:
            for event, callback in events.items():
                previous = self._driver.event_handlers.get(event)
                self._driver.set_callback(event, self._make_chained(previous, callback))
            self._driver.run("Network.enable")
        except Exception:
            # 注册失败不阻断页面操作（响应监听为辅助功能）
            self._registered = False

    @staticmethod
    def _make_chained(previous: Any, callback: Callable[..., None]) -> Callable[..., None]:
        def chained(**kwargs: Any) -> None:
            if previous is not None:
                try:
                    previous(**kwargs)
                except Exception:
                    pass
            try:
                callback(**kwargs)
            except Exception:
                pass
        return chained

    # ---------- 事件处理 ----------

    def _on_request(self, **kwargs: Any) -> None:
        with self._lock:
            self._inflight += 1

    def _on_loaded(self, **kwargs: Any) -> None:
        with self._lock:
            self._inflight = max(0, self._inflight - 1)

    def _on_response(self, **kwargs: Any) -> None:
        response = kwargs.get("response") or {}
        request_id = kwargs.get("requestId") or ""
        url = response.get("url") or ""
        status = response.get("status") or 0
        if not request_id:
            return
        wrapped = Response(self._driver, request_id, url, int(status))
        for handler in list(self._handlers):
            try:
                handler(wrapped)
            except Exception:
                pass

    # ---------- 对外接口 ----------

    def on_response(self, handler: Callable[[Response], None]) -> None:
        self.register()
        self._handlers.append(handler)

    def wait_network_idle(self, timeout: float | None = None) -> bool:
        """等待在途请求归零；返回是否在超时内空闲。timeout 单位：秒。"""
        self.register()
        deadline = time.monotonic() + (timeout or 30.0)
        while time.monotonic() < deadline:
            with self._lock:
                if self._inflight <= 0:
                    return True
            time.sleep(0.05)
        return False

    def close(self) -> None:
        self._handlers.clear()
