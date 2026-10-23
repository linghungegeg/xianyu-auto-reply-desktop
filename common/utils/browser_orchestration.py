"""浏览器编排共享层（纯机械提取，不改变任何行为语义）。

覆盖范围：
- Chrome Singleton 锁文件清理（原 3 份逐字拷贝：滑块 stealth / cookie 续期 / DrissionPage 滑块）
- Windows Proactor 事件循环策略（原 3 份拷贝）
- 全局浏览器槽位 + 账号级互斥锁的 scoped contextmanager
- BitBrowser 连接或本地启动回退决策树（sync/async 双面）
- 浏览器资源栈安全清理

设计约束：所有函数只做结构提取；错误信息文案、清理顺序、锁的获取顺序
均与原实现保持一致。滑块服务（slider_stealth / drissionpage_slider）的
槽位/账号锁跨越整个任务生命周期（init → close），不适用 scoped guard，
继续保留其原有 acquire/close 结构。
"""
from __future__ import annotations

import asyncio
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Iterator, Optional, Tuple

from loguru import logger

from common.utils.browser_client import BuiltinBrowserSession, connect_async, connect_sync

# 注意：concurrency 不做模块级导入。common.services.captcha 包的 __init__ → _exports
# 会导入 slider_stealth，而 slider_stealth 又导入本模块；若本模块再模块级导入
# common.services.captcha.concurrency，会形成「captcha 包初始化 → slider_stealth →
# browser_orchestration（未初始化完）→ concurrency」的循环导入。故在函数内延迟导入。

SINGLETON_LOCK_FILENAMES = ("SingletonLock", "SingletonCookie", "SingletonSocket")

# 反检测 init script（与 cookie 续期服务原注入内容一致）
STEALTH_NAVIGATOR_INIT_SCRIPT = """
                Object.defineProperty(navigator, 'webdriver', {
                    get: () => undefined
                });
                Object.defineProperty(navigator, 'languages', {
                    get: () => ['zh-CN', 'zh', 'en']
                });
                window.chrome = { runtime: {} };
                """


def clean_singleton_lock_files(user_data_dir: Optional[str], log_prefix: str = "") -> None:
    """清理 user_data_dir 中残留的 Chrome Singleton 锁文件。

    Chrome 启动时会在 user_data_dir 创建 SingletonLock / SingletonCookie / SingletonSocket
    三个锁（Windows 上同名为普通文件，Linux 上为符号链接）。如果上一次浏览器进程没有
    干净退出，这些文件会残留，导致下次 launch_persistent_context 立即以
    exit code 21 (PROFILE_IN_USE) 失败。

    仅在已持有账号级互斥锁的前提下调用：此时 user_data_dir 不可能有别的合法 Chrome
    实例正在使用，发现的任何 Singleton* 文件都是孤儿，删除即可。
    """
    try:
        if not user_data_dir or not os.path.isdir(user_data_dir):
            return
        for fname in SINGLETON_LOCK_FILENAMES:
            fpath = os.path.join(user_data_dir, fname)
            # 同时处理普通文件和符号链接（os.path.exists 对已断的链接返回 False）
            if not (os.path.exists(fpath) or os.path.islink(fpath)):
                continue
            try:
                if os.path.islink(fpath):
                    os.unlink(fpath)
                else:
                    os.remove(fpath)
                logger.warning(f"{log_prefix}已清理残留 Chrome 锁文件: {fpath}")
            except Exception as inner_e:
                logger.warning(f"{log_prefix}清理 {fname} 失败（可忽略）: {inner_e}")
    except Exception as e:
        logger.warning(f"{log_prefix}清理 Singleton 锁文件时出错（可忽略）: {e}")


def prepare_windows_proactor_event_loop(log_prefix: str = "") -> None:
    """Windows 上切换 ProactorEventLoop 策略（Playwright 子进程支持）。"""
    if sys.platform != "win32":
        return
    try:
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
        logger.debug(f"{log_prefix}已设置Windows ProactorEventLoop策略")
    except Exception as e:
        logger.warning(f"{log_prefix}设置事件循环策略失败: {e}")


@dataclass
class BrowserGuardResult:
    """槽位/账号锁获取结果。"""

    slot_acquired: bool = False
    lock_acquired: bool = False
    lock_timeout: float = 120.0


@contextmanager
def account_browser_guard(
    pure_user_id: str,
    *,
    acquire_slot: bool = True,
    acquire_lock: bool = True,
    lock_timeout: Optional[float] = None,
    slot_timeout: Optional[int] = None,
    log_prefix: str = "",
) -> Iterator[BrowserGuardResult]:
    """获取全局浏览器槽位 + 账号级互斥锁，退出时按逆序（先锁后槽位）释放。

    语义与原内联实现一致：
    - 槽位获取失败（超时/异常）时不再尝试账号锁，由调用方检查结果并决定错误文案；
    - 账号锁超时默认取 concurrency_manager.wait_timeout（120 秒）；
    - 释放顺序必须「先账号锁、后槽位」，让排队中的同账号实例尽快拿到锁。
    """
    result = BrowserGuardResult()
    # 延迟导入避免循环导入（见模块顶部注释）
    from common.services.captcha.concurrency import (
        account_browser_lock_manager,
        concurrency_manager,
    )

    if acquire_slot:
        try:
            result.slot_acquired = bool(
                concurrency_manager.wait_for_slot(pure_user_id, timeout=slot_timeout)
            )
        except Exception as exc:
            logger.warning(f"{log_prefix}获取浏览器槽位异常: {exc}")
            result.slot_acquired = False
    try:
        should_acquire_lock = acquire_lock and (result.slot_acquired or not acquire_slot)
        if should_acquire_lock:
            if lock_timeout is None:
                try:
                    lock_timeout = float(
                        getattr(concurrency_manager, "wait_timeout", 120) or 120
                    )
                except Exception:
                    lock_timeout = 120.0
            result.lock_timeout = lock_timeout
            logger.info(
                f"{log_prefix}获取账号级浏览器互斥锁（超时 {lock_timeout:.0f} 秒）..."
            )
            result.lock_acquired = bool(
                account_browser_lock_manager.acquire(pure_user_id, timeout=lock_timeout)
            )
        yield result
    finally:
        if result.lock_acquired:
            try:
                account_browser_lock_manager.release(pure_user_id)
                logger.info(f"{log_prefix}账号级浏览器互斥锁已释放")
            except Exception as e:
                logger.warning(f"{log_prefix}释放账号锁时出错: {e}")
        if result.slot_acquired:
            try:
                concurrency_manager.unregister_instance(pure_user_id)
                logger.info(f"{log_prefix}浏览器槽位已释放")
            except Exception as e:
                logger.warning(f"{log_prefix}释放槽位时出错: {e}")


def connect_bitbrowser_or_launch_sync(
    playwright: Any,
    profile_key: str,
    launch_fallback: Callable[[], Tuple[Any, Any]],
    no_fallback_message: str,
) -> Tuple[Optional[BuiltinBrowserSession], Any, Any]:
    """连接 BitBrowser 专用窗口；失败时回退调用方提供的本地启动或抛错。

    Returns:
        (session, browser, context)：session 非 None 表示已连上 BitBrowser 专用窗口，
        否则为本地启动回退结果（browser 可能为 None，取决于回退实现）。
    """
    session = connect_sync(playwright, profile_key)
    if session:
        return session, session.browser, session.context
    if playwright is None:
        # 无 playwright 且未连上 BitBrowser（required 模式已在 connect_sync 抛错，此处仅防御）
        raise RuntimeError(no_fallback_message)
    browser, context = launch_fallback()
    return None, browser, context


async def connect_bitbrowser_or_launch_async(
    playwright: Any,
    profile_key: str,
    launch_fallback: Callable[[], Awaitable[Tuple[Any, Any]]],
    no_fallback_message: str,
) -> Tuple[Optional[BuiltinBrowserSession], Any, Any]:
    """Async 版 :func:`connect_bitbrowser_or_launch_sync`。"""
    session = await connect_async(playwright, profile_key)
    if session:
        return session, session.browser, session.context
    if playwright is None:
        # 无 playwright 且未连上 BitBrowser（required 模式已在 connect_async 抛错，此处仅防御）
        raise RuntimeError(no_fallback_message)
    browser, context = await launch_fallback()
    return None, browser, context


def teardown_browser_stack_sync(
    *,
    page: Any = None,
    bitbrowser_session: Optional[BuiltinBrowserSession] = None,
    context: Any = None,
    browser: Any = None,
    playwright: Any = None,
) -> None:
    """按原内联清理顺序安全释放浏览器资源栈。

    顺序：page → BitBrowser 会话（或本地 context）→ 本地 browser → playwright 驱动。
    """
    if page and not bitbrowser_session:
        try:
            page.close()
        except Exception:
            pass
    if bitbrowser_session:
        try:
            bitbrowser_session.disconnect_sync()
        except Exception:
            pass
    elif context:
        try:
            context.close()
        except Exception:
            pass
    if browser and not bitbrowser_session:
        try:
            browser.close()
        except Exception:
            pass
    if playwright:
        try:
            playwright.stop()
        except Exception:
            pass
