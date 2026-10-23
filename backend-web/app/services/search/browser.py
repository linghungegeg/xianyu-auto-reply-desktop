"""
浏览器管理器

管理Playwright浏览器的初始化和关闭
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import sys
from typing import Any, Dict, List, Optional

from loguru import logger
from common.utils.browser_utils import ensure_playwright_browser_path, get_chromium_executable_path
from common.utils.browser_orchestration import connect_bitbrowser_or_launch_async
from common.utils.local_client_paths import get_browser_profile_root
from common.utils.cookie_refresh import cookie_dict_to_playwright_payloads
from common.utils.xianyu_utils import trans_cookies

# 修复Docker环境中的asyncio事件循环策略问题
if sys.platform.startswith('linux') or os.getenv('DOCKER_ENV'):
    try:
        asyncio.set_event_loop_policy(asyncio.DefaultEventLoopPolicy())
    except Exception as e:
        logger.warning(f"设置事件循环策略失败: {e}")

if os.getenv('DOCKER_ENV'):
    try:
        if hasattr(asyncio, 'SelectorEventLoop'):
            loop = asyncio.SelectorEventLoop()
            asyncio.set_event_loop(loop)
    except Exception as e:
        logger.warning(f"设置SelectorEventLoop失败: {e}")

try:
    from playwright.async_api import async_playwright, Page, BrowserContext, Browser
    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False
    Page = Any
    BrowserContext = Any
    Browser = Any
    logger.warning("Playwright 未安装，搜索将使用 DrissionPage 直连 BitBrowser")

# 本地客户端（EXE）不捆绑 playwright 驱动时，走 DrissionPage 直连 BitBrowser 的兼容层
try:
    from common.utils.browser_compat import dp_available as _DP_AVAILABLE
except ImportError:
    _DP_AVAILABLE = lambda: False  # noqa: E731


class BrowserManager:
    """浏览器管理器"""

    # 浏览器启动参数
    DEFAULT_BROWSER_ARGS = [
        '--no-sandbox',
        '--disable-setuid-sandbox',
        '--disable-dev-shm-usage',
        '--no-first-run',
        '--disable-extensions',
        '--disable-default-apps',
        '--no-default-browser-check',
        '--lang=zh-CN',
        '--accept-lang=zh-CN,zh,en-US,en'
    ]

    DOCKER_BROWSER_ARGS = [
        '--disable-gpu',
    ]

    def __init__(self):
        self.playwright = None
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self._user_data_dir: Optional[str] = None
        self._bitbrowser_session = None
        self._profile_key: Optional[str] = None

    @property
    def is_available(self) -> bool:
        """检查Playwright是否可用"""
        return PLAYWRIGHT_AVAILABLE

    async def init_browser(self, headless: bool = True, profile_key: str = "search") -> bool:
        """初始化浏览器（使用持久化上下文）"""
        if not PLAYWRIGHT_AVAILABLE and not _DP_AVAILABLE():
            raise Exception("浏览器自动化组件未安装（无 Playwright 且无 DrissionPage），无法使用真实搜索功能")

        if self.browser and self._profile_key == profile_key:
            return True
        if self.browser:
            await self.close_browser()

        # Docker环境下强制无头模式（容器内无显示器，有头模式会报错）
        if not headless and os.environ.get("BROWSER_HEADLESS", "").lower() == "true":
            logger.info("检测到BROWSER_HEADLESS=true，强制使用无头模式")
            headless = True

        try:
            if PLAYWRIGHT_AVAILABLE:
                ensure_playwright_browser_path()
                self.playwright = await async_playwright().start()
            else:
                # 本地客户端：无 playwright 驱动，BitBrowser 连接层走 DrissionPage
                self.playwright = None
                logger.info("使用 DrissionPage 直连 BitBrowser（搜索）")

            # 设置持久化数据目录
            profile_digest = hashlib.sha256(profile_key.encode("utf-8")).hexdigest()[:16]
            self._user_data_dir = str(get_browser_profile_root() / f"search_cache_{profile_digest}")
            os.makedirs(self._user_data_dir, exist_ok=True)
            logger.info(f"使用持久化数据目录: {self._user_data_dir}")

            # 构建浏览器参数
            browser_args = self.DEFAULT_BROWSER_ARGS.copy()
            if os.getenv('DOCKER_ENV') == 'true':
                browser_args.extend(self.DOCKER_BROWSER_ARGS)

            logger.info("正在启动浏览器（中文模式，持久化缓存）...")
            chromium_path = get_chromium_executable_path()

            # 使用持久化上下文
            launch_kwargs = dict(
                headless=headless,
                args=browser_args,
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                viewport={'width': 1280, 'height': 720},
                locale='zh-CN',
            )
            if chromium_path:
                launch_kwargs["executable_path"] = chromium_path
            async def _launch_fallback():
                context = await self.playwright.chromium.launch_persistent_context(
                    self._user_data_dir,
                    **launch_kwargs,
                )
                return context.browser, context

            self._bitbrowser_session, self.browser, self.context = await connect_bitbrowser_or_launch_async(
                self.playwright,
                profile_key,
                _launch_fallback,
                "未连接 BitBrowser 且无本地浏览器回退能力，无法执行搜索",
            )
            if self._bitbrowser_session:
                logger.info("已连接 BitBrowser 专用搜索窗口")
            logger.info("浏览器启动成功（持久化上下文已创建）...")

            self.page = await self.context.new_page()
            self._profile_key = profile_key
            logger.info("浏览器初始化完成")

            return True

        except Exception as e:
            logger.error(f"浏览器初始化失败: {e}")
            await self.close_browser()
            raise

    async def close_browser(self):
        """关闭浏览器"""
        try:
            if self.page:
                await self.page.close()
                self.page = None

            if self._bitbrowser_session:
                await self._bitbrowser_session.disconnect_async()
                self._bitbrowser_session = None
                self.context = None
                self.browser = None
            elif self.context:
                await self.context.close()
                self.context = None

            self.browser = None
            self._profile_key = None

            if self.playwright:
                await self.playwright.stop()
                self.playwright = None

            logger.debug("浏览器已关闭（缓存已保存）")

        except Exception as e:
            logger.warning(f"关闭浏览器时出错: {e}")

    async def set_cookies(self, cookie_value: str) -> bool:
        """设置浏览器cookies"""
        try:
            if not cookie_value or not self.context:
                return False

            cookies = cookie_dict_to_playwright_payloads(
                trans_cookies(cookie_value),
                ['.goofish.com'],
            )

            await self.context.clear_cookies()
            await self.context.add_cookies(cookies)
            logger.info(f"成功设置 {len(cookies)} 个cookies到浏览器")
            return True

        except Exception as e:
            logger.error(f"设置浏览器cookies失败: {str(e)}")
            return False

    async def navigate_to(self, url: str, timeout: int = 30000) -> bool:
        """导航到指定URL"""
        try:
            if not self.page:
                return False

            await self.page.goto(url, timeout=timeout)
            return True

        except Exception as e:
            logger.error(f"导航失败: {e}")
            return False

    async def wait_for_network_idle(self, timeout: int = 15000):
        """等待网络空闲"""
        if self.page:
            await self.page.wait_for_load_state("networkidle", timeout=timeout)

    async def fill_input(self, selector: str, value: str) -> bool:
        """填充输入框"""
        try:
            if not self.page:
                return False

            await self.page.fill(selector, value)
            return True

        except Exception as e:
            logger.error(f"填充输入框失败: {e}")
            return False

    async def click(self, selector: str) -> bool:
        """点击元素"""
        try:
            if not self.page:
                return False

            await self.page.click(selector)
            return True

        except Exception as e:
            logger.error(f"点击元素失败: {e}")
            return False

    async def press_key(self, key: str):
        """按下键盘按键"""
        if self.page:
            await self.page.keyboard.press(key)

    def on_response(self, callback):
        """注册响应监听器"""
        if self.page:
            self.page.on("response", callback)
