"""
COOKIES续期浏览器服务

功能：
1. 在 WebSocket 服务内执行账号 COOKIES 浏览器续期
2. 使用同步 Playwright 在线程中启动浏览器
3. 与现有浏览器槽位管理器共用并发控制（共享编排层 account_browser_guard）
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loguru import logger

from common.utils.cookie_refresh import (
    build_playwright_cookie_payloads_from_snapshot,
    cookie_dict_to_playwright_payloads,
    get_cookie_refresh_snapshot,
    normalize_browser_cookie_snapshot,
    normalize_cookie_string,
    parse_cookie_string,
)
from common.utils.browser_utils import ensure_playwright_browser_path, get_chromium_executable_path
from common.utils.browser_orchestration import (
    STEALTH_NAVIGATOR_INIT_SCRIPT,
    account_browser_guard,
    connect_bitbrowser_or_launch_sync,
    prepare_windows_proactor_event_loop,
    teardown_browser_stack_sync,
)
from common.services.captcha.concurrency import concurrency_manager, run_browser_task
from common.db.redis_client import distributed_lock

try:
    from playwright.sync_api import sync_playwright
    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    sync_playwright = None
    PLAYWRIGHT_AVAILABLE = False

# 本地客户端（EXE）不捆绑 playwright 驱动时，走 DrissionPage 直连 BitBrowser 的兼容层
try:
    from common.utils.browser_compat import dp_available as _DP_AVAILABLE
except ImportError:
    _DP_AVAILABLE = lambda: False  # noqa: E731


@dataclass(slots=True)
class CookiesRefreshAccountContext:
    """COOKIES续期账号上下文。"""

    account_id: str
    cookie: str
    metadata_json: dict[str, Any] | None


@dataclass(slots=True)
class CookiesRefreshBrowserResult:
    """浏览器续期执行结果。"""

    success: bool
    message: str
    cookies: list[dict[str, Any]]


class CookiesRefreshService:
    """COOKIES续期浏览器服务。"""

    TARGET_URL = "https://www.goofish.com/"
    USER_AGENT = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
    BROWSER_ARGS = [
        "--disable-blink-features=AutomationControlled",
        "--disable-dev-shm-usage",
        "--no-sandbox",
        "--disable-setuid-sandbox",
        "--lang=zh-CN",
    ]
    COOKIE_DOMAINS = [".goofish.com", ".taobao.com", ".alipay.com"]

    def _build_cookie_payloads(self, account: CookiesRefreshAccountContext) -> list[dict[str, Any]]:
        """构造 Playwright 可识别的 Cookie 列表。"""
        cookie_payloads = build_playwright_cookie_payloads_from_snapshot(
            get_cookie_refresh_snapshot(account.metadata_json)
        )
        if cookie_payloads:
            return cookie_payloads

        cookie_string = normalize_cookie_string(account.cookie or "")
        try:
            cookie_dict = parse_cookie_string(cookie_string)
        except Exception as exc:
            logger.warning(f"【COOKIES续期】Cookie解析失败: {exc}")
            cookie_dict = {}
        return cookie_dict_to_playwright_payloads(cookie_dict, self.COOKIE_DOMAINS)

    def _sync_refresh_account_cookies(
        self,
        account: CookiesRefreshAccountContext,
    ) -> CookiesRefreshBrowserResult:
        """在线程中同步执行浏览器 COOKIES 续期（槽位 + 账号锁由共享守卫统一管理）。"""
        if (not PLAYWRIGHT_AVAILABLE or sync_playwright is None) and not _DP_AVAILABLE():
            return CookiesRefreshBrowserResult(
                success=False,
                message="浏览器自动化组件未安装（无 Playwright 且无 DrissionPage），无法执行COOKIES续期",
                cookies=[],
            )

        # 账号级互斥锁按纯账号ID上锁（与滑块/浏览器续期共用同一把锁），
        # 防止同一账号的浏览器实例并发占用持久化目录（修复历史缺锁隐患）
        pure_user_id = (
            concurrency_manager._extract_pure_user_id(account.account_id)
            if account.account_id
            else "unknown"
        )
        with account_browser_guard(pure_user_id, log_prefix="【COOKIES续期】") as guard:
            if not guard.slot_acquired:
                return CookiesRefreshBrowserResult(
                    success=False,
                    message="等待浏览器槽位超时，跳过本次COOKIES续期",
                    cookies=[],
                )
            if not guard.lock_acquired:
                return CookiesRefreshBrowserResult(
                    success=False,
                    message=(
                        f"账号 {pure_user_id} 浏览器实例被其它任务占用，"
                        f"等待 {guard.lock_timeout:.0f} 秒未释放"
                    ),
                    cookies=[],
                )
            return self._sync_refresh_account_cookies_guarded(account)

    def _sync_refresh_account_cookies_guarded(
        self,
        account: CookiesRefreshAccountContext,
    ) -> CookiesRefreshBrowserResult:
        """已持有全局槽位与账号级互斥锁，执行 COOKIES 续期主体。"""
        playwright = None
        browser = None
        context = None
        page = None
        bitbrowser_session = None

        try:
            cookie_payloads = self._build_cookie_payloads(account)
            if not cookie_payloads:
                return CookiesRefreshBrowserResult(
                    success=False,
                    message="账号Cookie为空，且无可用Cookie快照，无法注入浏览器",
                    cookies=[],
                )

            prepare_windows_proactor_event_loop("【COOKIES续期】")

            if PLAYWRIGHT_AVAILABLE:
                ensure_playwright_browser_path()
                logger.info(f"【COOKIES续期】账号 {account.account_id} 启动Playwright...")
                playwright = sync_playwright().start()
                logger.info(f"【COOKIES续期】账号 {account.account_id} Playwright启动成功")
            else:
                # 本地客户端：无 playwright 驱动，BitBrowser 连接层走 DrissionPage
                playwright = None
                logger.info(f"【COOKIES续期】账号 {account.account_id} 使用 DrissionPage 直连 BitBrowser")

            launch_kwargs: dict[str, Any] = {
                "headless": True,
                "args": self.BROWSER_ARGS,
            }
            chromium_path = get_chromium_executable_path()
            if chromium_path:
                launch_kwargs["executable_path"] = chromium_path

            def _launch_fallback():
                browser = playwright.chromium.launch(**launch_kwargs)
                context = browser.new_context(
                    viewport={"width": 1280, "height": 720},
                    user_agent=self.USER_AGENT,
                    locale="zh-CN",
                    timezone_id="Asia/Shanghai",
                )
                return browser, context

            bitbrowser_session, browser, context = connect_bitbrowser_or_launch_sync(
                playwright,
                f"account:{account.account_id}",
                _launch_fallback,
                "未连接 BitBrowser 且无本地浏览器回退能力，无法执行COOKIES续期",
            )
            if bitbrowser_session:
                logger.info(f"【COOKIES续期】账号 {account.account_id} 已连接浏览器上下文")
            page = context.new_page()
            page.add_init_script(STEALTH_NAVIGATOR_INIT_SCRIPT)

            context.clear_cookies()
            context.add_cookies(cookie_payloads)
            page.goto(self.TARGET_URL, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(2000)

            for _ in range(3):
                page.reload(wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(2000)

            modal_locator = page.locator(".ant-modal-body")
            modal_count = modal_locator.count()
            if modal_count > 0:
                modal_text = ""
                try:
                    modal_text = modal_locator.first.text_content() or ""
                except Exception:
                    modal_text = ""
                message = "页面存在 ant-modal-body，判定续期失败"
                if modal_text:
                    message = f"{message}: {modal_text[:120]}"
                return CookiesRefreshBrowserResult(success=False, message=message, cookies=[])

            refreshed_cookies = normalize_browser_cookie_snapshot(context.cookies())
            if not refreshed_cookies:
                return CookiesRefreshBrowserResult(
                    success=False,
                    message="页面刷新完成，但未获取到浏览器Cookie",
                    cookies=[],
                )

            return CookiesRefreshBrowserResult(
                success=True,
                message=f"页面校验通过，全量获取到 {len(refreshed_cookies)} 个浏览器Cookie",
                cookies=refreshed_cookies,
            )
        except Exception as exc:
            logger.error(f"【COOKIES续期】账号 {account.account_id} 浏览器续期失败: {exc}")
            return CookiesRefreshBrowserResult(
                success=False,
                message=f"浏览器续期异常: {exc}",
                cookies=[],
            )
        finally:
            # 浏览器资源栈清理（槽位与账号锁由 account_browser_guard 统一释放）
            teardown_browser_stack_sync(
                page=page,
                bitbrowser_session=bitbrowser_session,
                context=context,
                browser=browser,
                playwright=playwright,
            )

    async def refresh_account_cookies(
        self,
        account_id: str,
        cookie: str,
        metadata_json: dict[str, Any] | None,
    ) -> CookiesRefreshBrowserResult:
        """执行单个账号的浏览器 COOKIES 续期。"""
        account = CookiesRefreshAccountContext(
            account_id=account_id,
            cookie=cookie,
            metadata_json=metadata_json,
        )
        # 浏览器续期为长阻塞任务，走专用线程池，避免占用 asyncio 默认线程池拖垮 aiohttp
        pure_user_id = concurrency_manager._extract_pure_user_id(account_id)
        async with distributed_lock(f"xianyu_browser:{pure_user_id}", expire=3600, timeout=120) as browser_lock:
            if not browser_lock.is_locked:
                return CookiesRefreshBrowserResult(
                    success=False,
                    message=f"账号 {pure_user_id} 的浏览器正在被其他任务使用，请稍后重试",
                    cookies=[],
                )
            return await run_browser_task(self._sync_refresh_account_cookies, account)


cookies_refresh_service = CookiesRefreshService()
