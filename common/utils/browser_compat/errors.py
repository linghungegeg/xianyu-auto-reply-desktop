"""异常类型：playwright 兼容语义（DrissionPage 后端）。

调用方代码依赖两类异常契约（见 playwright_usage_report.md 第十节）：
1. 超时异常：``wait_for_selector`` / ``goto`` 超时被 try/except 广泛捕获；
2. 已分离（detached）/ 已断开（disconnected）：verification_checker 等按
   异常文本里的 'detached' / 'disconnected' 判断 frame 是否已随页面销毁。
"""
from __future__ import annotations


class BrowserCompatError(RuntimeError):
    """兼容层基础错误。"""


class Error(BrowserCompatError):
    """对应 playwright 的 Error 基类。"""


class PlaywrightTimeoutError(TimeoutError):
    """对应 playwright 的 TimeoutError（同时继承内建 TimeoutError）。"""


class DetachedError(Error):
    """元素/frame 已从 DOM 分离。消息文本保证包含 'detached'。"""

    def __init__(self, message: str = "Element is detached from the DOM"):
        super().__init__(message)
        if "detached" not in message.lower():
            raise ValueError("DetachedError message must contain 'detached'")  # 防御


class DisconnectedError(Error):
    """CDP 连接已断开。消息文本保证包含 'disconnected'。"""

    def __init__(self, message: str = "Connection disconnected"):
        super().__init__(message)


class TargetClosedError(Error):
    """目标（标签页）已关闭。"""

    def __init__(self, message: str = "Target page, context or browser has been closed"):
        super().__init__(message)


def translate_dp_error(exc: BaseException) -> BaseException:
    """把 DrissionPage 异常翻译为兼容层异常。

    只翻译"调用方依赖文本判断"的两类，其余原样抛出：
    - ElementLostError / ContextLostError → DetachedError / DisconnectedError
    """
    name = exc.__class__.__name__
    if name == "ElementLostError":
        return DetachedError(f"Element is detached from the DOM ({exc})")
    if name == "ContextLostError":
        return DisconnectedError(f"Execution context was disconnected ({exc})")
    if name == "PageDisconnectedError":
        return DisconnectedError(f"Page connection disconnected ({exc})")
    return exc
