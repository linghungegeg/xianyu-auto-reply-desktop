"""
后台任务：在独立线程里跑协程

背景（真实踩过的坑）：
飞书长连接的消息回调由 `feishu_listener_bootstrap` 每次起一个**短命线程**
执行 `asyncio.run(handle_command(...))`。因此指令处理器里**不能**用
`asyncio.create_task` 派发后台工作——`asyncio.run` 在协程返回时会关闭
它的事件循环，挂在上面未完成的任务会被直接取消，任务体一行都不会执行。
（表现为「机器人回了『已开始搬家』，但永远没有结果推送」。）

正确做法：把后台协程交给**独立线程 + 专属事件循环**，它的生命周期
不依赖调用方的事件循环，调用方返回后仍会跑完。

与 `asyncio.create_task` 的区别：
- create_task：依附当前事件循环，循环关闭即取消
- 本模块：自建线程与循环，与调用方的循环无关
"""
from __future__ import annotations

import asyncio
import threading
from typing import Any, Coroutine

from loguru import logger

# 正在运行的后台任务线程（便于排查与测试断言）
_active_threads: list[threading.Thread] = []
_lock = threading.Lock()


def run_coroutine_in_background(coro: Coroutine[Any, Any, Any], *, name: str = "bg-task") -> threading.Thread:
    """在守护线程里运行协程，返回该线程。

    调用方应立即返回，不要 join（后台任务本就是「先受理、后完成」）。
    协程内部异常会被记录，不会影响调用方。
    """
    def _runner() -> None:
        try:
            asyncio.run(coro)
        except Exception as exc:  # noqa: BLE001
            logger.exception(f"后台任务 {name} 执行异常：{exc}")

    thread = threading.Thread(target=_runner, name=name, daemon=True)
    with _lock:
        _active_threads.append(thread)
    thread.start()
    return thread


def active_background_task_count() -> int:
    """仍在运行的后台任务数（排查与测试用）。"""
    with _lock:
        alive = [t for t in _active_threads if t.is_alive()]
        _active_threads[:] = alive
        return len(alive)
