"""
闲鱼商品自动发布器

功能：
1. 使用 Playwright 无头浏览器自动化操作闲鱼发布页面
2. 支持上传图片、填写标题描述、设置价格等
3. 支持浏览器复用（批量发布时减少启动次数）
4. 支持反检测（隐藏 webdriver 标识）

迁移自旧项目 utils/xianyu_publisher.py，适配新框架异步架构
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import inspect
import json
import os
import re
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlsplit

from loguru import logger

try:
    from playwright.async_api import Browser, BrowserContext, Page, async_playwright
    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False
    Browser = Any
    BrowserContext = Any
    Page = Any
    async_playwright = None
    logger.warning("Playwright 未安装，发布器将使用 DrissionPage 直连 BitBrowser")

# 本地客户端（EXE）不捆绑 playwright 驱动时，走 DrissionPage 直连 BitBrowser 的兼容层
try:
    from common.utils.browser_compat import dp_available as _DP_AVAILABLE
except ImportError:
    _DP_AVAILABLE = lambda: False  # noqa: E731

from common.utils.browser_utils import ensure_playwright_browser_path, get_chromium_executable_path
from common.utils.browser_orchestration import connect_bitbrowser_or_launch_async
from common.db.redis_client import distributed_lock
from common.services.publish_image_service import cleanup_temp_images, download_remote_image
from common.utils.cookie_refresh import cookie_dict_to_playwright_payloads
from common.utils.xianyu_utils import trans_cookies

STEALTH_INIT_SCRIPT = """
    Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
    Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
    Object.defineProperty(navigator, 'languages', { get: () => ['zh-CN', 'zh', 'en'] });
    window.chrome = { runtime: {} };
"""


class XianyuPublisher:
    """闲鱼商品发布器
    
    使用 Playwright 控制浏览器完成商品发布流程：
    1. 访问发布页面（需要 Cookie 已注入）
    2. 上传商品图片
    3. 填写标题和描述
    4. 等待分类自动识别，选择分类
    5. 输入价格
    6. 设置包邮
    7. 点击发布，等待跳转到商品详情页
    """

    def __init__(self, static_root: str | Path | None = None):
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        self.playwright = None
        self._bitbrowser_session = None
        self.is_initialized = False
        self.current_cookie: Optional[str] = None
        self.current_profile_key: Optional[str] = None
        self.temp_image_paths: list[str] = []
        self.static_root = Path(static_root) if static_root else None
        self._preserve_page_on_close = False
        self._browser_lock_context = None
        self._browser_lock = None
        self._browser_lock_name: Optional[str] = None
        self._rejected_category_targets: set[str] = set()
        self._selected_category_target = ""

    async def _acquire_browser_lock(self, account_id: str) -> None:
        """锁住账号对应的 BitBrowser profile，覆盖发布器整个生命周期。"""
        lock_name = f"xianyu_browser:{str(account_id or '').strip() or 'anonymous'}"
        if self._browser_lock and self._browser_lock_name == lock_name:
            return

        if self._browser_lock_context:
            await self._release_browser_lock()

        lock_context = distributed_lock(lock_name, expire=3600, timeout=120)
        lock = await lock_context.__aenter__()
        if not lock.is_locked:
            await lock_context.__aexit__(None, None, None)
            raise RuntimeError(f"账号 {account_id} 的浏览器正在被其他任务使用，请稍后重试")

        self._browser_lock_context = lock_context
        self._browser_lock = lock
        self._browser_lock_name = lock_name

    async def _release_browser_lock(self) -> None:
        lock_context = self._browser_lock_context
        self._browser_lock_context = None
        self._browser_lock = None
        self._browser_lock_name = None
        if lock_context:
            await lock_context.__aexit__(None, None, None)

    def _build_profile_key(self, cookie_data: dict, prefix: str = "account") -> str:
        account_id = str(cookie_data.get("account_id") or "").strip()
        if account_id:
            return f"{prefix}:{account_id}"
        cookie = str(cookie_data.get("cookie") or "")
        digest = hashlib.sha256(cookie.encode("utf-8")).hexdigest()[:16] if cookie else "anonymous"
        return f"{prefix}-cookie:{digest}"

    async def _resolve_upload_image_path(self, image_path: str) -> str:
        if re.match(r"^https?://", image_path, re.IGNORECASE):
            file_path = await download_remote_image(image_path)
            self.temp_image_paths.append(file_path)
            return file_path

        if image_path.startswith("/static/") or image_path.startswith("static/"):
            relative_path = image_path.lstrip("/").replace("static/", "", 1)
            if self.static_root:
                return str(self.static_root / relative_path)
            return os.path.abspath(image_path.lstrip("/"))

        if image_path.startswith("/"):
            return image_path

        return os.path.abspath(image_path)

    def _cleanup_temp_images(self):
        if not self.temp_image_paths:
            return
        cleanup_temp_images(self.temp_image_paths)
        self.temp_image_paths = []

    async def initialize(self, headless: bool = True, force_reinit: bool = False, profile_key: str = "publisher"):
        """初始化浏览器（增强反检测）
        
        Args:
            headless: 是否使用无头模式
            force_reinit: 是否强制重新初始化（即使已经初始化）
        """
        if self.is_initialized and not force_reinit and self.current_profile_key == profile_key:
            logger.info("✅ 浏览器已初始化，复用现有实例")
            return

        if self.is_initialized and self.current_profile_key != profile_key:
            logger.info("检测到账号隔离窗口变化，重新初始化浏览器")
            force_reinit = True

        # Docker环境下强制无头模式（容器内无显示器，有头模式会报错）
        if not headless and os.environ.get("BROWSER_HEADLESS", "").lower() == "true":
            logger.info("检测到BROWSER_HEADLESS=true，强制使用无头模式")
            headless = True

        if self.is_initialized and force_reinit:
            await self.close_only_browser()
            if self.playwright:
                await self.playwright.stop()
                self.playwright = None

        account_id = profile_key.split(":", 1)[1] if profile_key.startswith("account:") else profile_key
        await self._acquire_browser_lock(account_id)

        ensure_playwright_browser_path()
        if PLAYWRIGHT_AVAILABLE:
            self.playwright = await async_playwright().start()
        else:
            # 本地客户端：无 playwright 驱动，BitBrowser 连接层走 DrissionPage
            self.playwright = None
            logger.info("发布器使用 DrissionPage 直连 BitBrowser")

        browser_args = [
            "--disable-blink-features=AutomationControlled",
            "--disable-dev-shm-usage",
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-web-security",
            "--disable-features=IsolateOrigins,site-per-process",
            "--window-size=1920,1080",
            "--start-maximized",
        ]

        chromium_path = get_chromium_executable_path()

        launch_kwargs = dict(
            headless=headless,
            args=browser_args,
            ignore_default_args=["--enable-automation"],
        )
        if chromium_path:
            launch_kwargs["executable_path"] = chromium_path

        async def _launch_fallback():
            browser = await self.playwright.chromium.launch(**launch_kwargs)
            context = await browser.new_context(
                viewport={"width": 1920, "height": 1080},
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                ),
                permissions=["geolocation", "notifications"],
                java_script_enabled=True,
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
            )
            return browser, context

        self._bitbrowser_session, self.browser, self.context = await connect_bitbrowser_or_launch_async(
            self.playwright,
            profile_key,
            _launch_fallback,
            "未连接 BitBrowser 且无本地浏览器回退能力，无法执行发布",
        )
        if self._bitbrowser_session:
            logger.info("已连接 BitBrowser 专用发布窗口")

        self.page = await self.context.new_page()

        # 注入 JS 隐藏自动化标识
        if not self.context:
            raise Exception("浏览器上下文未初始化")
        await self.context.add_init_script(STEALTH_INIT_SCRIPT)

        self.page.set_default_timeout(30000)
        self.page.set_default_navigation_timeout(60000)
        self.is_initialized = True
        self.current_profile_key = profile_key

        logger.info("✅ 浏览器初始化成功（已启用反检测）")

    async def set_cookies(self, cookies_str: str):
        """向浏览器注入闲鱼登录 Cookie
        
        Args:
            cookies_str: Cookie 字符串，格式为 key=value; key2=value2
        """
        if not self.context:
            raise Exception("浏览器未初始化，请先调用 initialize()")

        await self.context.clear_cookies()

        cookie_list = cookie_dict_to_playwright_payloads(
            trans_cookies(cookies_str),
            [".goofish.com", ".taobao.com", ".alipay.com"],
        )
        for cookie in cookie_list:
            cookie["httpOnly"] = True
            cookie["secure"] = True
            cookie["sameSite"] = "Lax"

        await self.context.add_cookies(cookie_list)
        self.current_cookie = cookies_str
        logger.info(f"✅ 已注入 {len(cookie_list)} 个 Cookie（覆盖多个域名）")

    async def reinitialize_page(self):
        """复用浏览器实例，只重新创建页面（用于批量发布场景）"""
        if not self.is_initialized or not self.context:
            raise Exception("浏览器未初始化")

        old_page = self.page
        self.page = None
        if old_page:
            try:
                await old_page.close()
            except Exception as exc:
                # 页面可能已被 BitBrowser/用户关闭，不能阻断批量复用。
                logger.debug(f"旧发布页关闭时已失效，继续创建新页: {exc}")

        self.page = await self.context.new_page()
        self.page.set_default_timeout(30000)
        self.page.set_default_navigation_timeout(60000)
        logger.info("✅ 页面已重新创建（浏览器复用）")

    async def publish_item(
        self,
        item_data: dict,
        cookie_data: dict,
        reuse_browser: bool = False,
        should_close: bool = True,
    ) -> dict:
        """发布商品到闲鱼（按原项目完整流程迁回）"""
        result = {
            "success": False,
            "message": "",
            "item_url": None,
            "item_id": None,
            "screenshot": None,
        }
        self._preserve_page_on_close = False

        try:
            logger.info("=" * 80)
            logger.info("📝 开始发布商品")
            logger.info("=" * 80)
            logger.info(f"商品信息: {item_data.get('description', '')[:50]}...")
            logger.info(f"浏览器复用模式: {reuse_browser}")

            headless = not bool(cookie_data.get("show_browser", False))
            logger.info(f"🖥️ 使用{'无头' if headless else '可见'}模式")
            profile_key = self._build_profile_key(cookie_data)
            can_reuse_browser = (
                reuse_browser
                and self.is_initialized
                and self.current_cookie == cookie_data["cookie"]
                and self.current_profile_key == profile_key
            )

            if can_reuse_browser:
                logger.info("🔄 复用现有浏览器，重新创建页面...")
                await self.reinitialize_page()
            else:
                await self.initialize(headless=headless, profile_key=profile_key)

            await self.set_cookies(cookie_data["cookie"])

            logger.info("\n[步骤1] 🌐 先访问闲鱼首页，触发Cookie初始化...")
            try:
                await self.page.goto("https://www.goofish.com", wait_until="domcontentloaded", timeout=30000)
            except Exception as exc:
                # 首页存在长连接/反爬拦截时可能直接断开；发布页仍是后续真实入口。
                logger.warning(f"闲鱼首页访问失败，继续尝试发布页: {exc}")
            await asyncio.sleep(1)

            publish_url = "https://www.goofish.com/publish?spm=a21ybx.item.sidebar.1.297e3da6aDZAmV"
            logger.info(f"\n[步骤2] 🌐 访问发布页面: {publish_url}")
            await self.page.goto(publish_url, wait_until="domcontentloaded", timeout=60000)
            await asyncio.sleep(3)

            current_url = self.page.url
            logger.info("✅ 页面已加载")
            logger.info(f"当前URL: {current_url}")

            if "login" in current_url or "auth" in current_url:
                raise Exception("Cookie已失效，页面跳转到登录页")

            page_title = await self.page.title()
            logger.info(f"页面标题: {page_title}")

            page_text = await self.page.evaluate("() => document.body.innerText")

            if "登录后可以" in page_text or ("立即登录" in page_text and "扫码登录" not in page_text):
                logger.error("Cookie已失效，页面内容包含未登录提示")
                raise Exception("Cookie已失效，页面显示未登录状态")

            if "添加首图" not in page_text and "宝贝图片" not in page_text:
                logger.info("⏳ 等待React渲染发布页面...")
                await asyncio.sleep(5)
                page_text = await self.page.evaluate("() => document.body.innerText")

                if "添加首图" not in page_text and "宝贝图片" not in page_text:
                    logger.error("页面可能不是发布页面，或者Cookie无效")
                    logger.error(f"页面内容: {page_text[:500]}")
                    raise Exception("页面可能不是发布页面，或者Cookie无效")

            screenshot = await self.page.screenshot(full_page=True)
            result["screenshot"] = base64.b64encode(screenshot).decode()

            logger.info("✅ 登录状态正常")
            logger.info("\n⏳ 等待React应用渲染表单元素...")
            try:
                initial_inputs = await self.page.query_selector_all("input")
                logger.info(f"   初始状态: 找到 {len(initial_inputs)} 个input元素")

                if len(initial_inputs) == 0:
                    logger.info("   React应用可能还在渲染，等待表单元素出现...")
                    await self.page.wait_for_selector("input, button, textarea", timeout=30000)
                    logger.info("   ✅ 表单元素已渲染")
                else:
                    logger.info("   ✅ 表单元素已存在")

                all_inputs = await self.page.query_selector_all("input")
                all_buttons = await self.page.query_selector_all("button")
                all_textareas = await self.page.query_selector_all("textarea")
                logger.info(
                    f"   验证结果: {len(all_inputs)} 个input, {len(all_buttons)} 个button, {len(all_textareas)} 个textarea"
                )

            except Exception as e:
                logger.warning(f"   方法1失败，尝试方法2: {e}")
                await self.page.wait_for_function(
                    """
                    () => {
                        const inputs = document.querySelectorAll('input, button, textarea');
                        return inputs.length > 0;
                    }
                    """,
                    timeout=30000,
                )
                logger.info("   ✅ 表单元素已渲染（通过JavaScript）")

                all_inputs = await self.page.query_selector_all("input")
                all_buttons = await self.page.query_selector_all("button")
                all_textareas = await self.page.query_selector_all("textarea")
                logger.info(
                    f"   验证结果: {len(all_inputs)} 个input, {len(all_buttons)} 个button, {len(all_textareas)} 个textarea"
                )

            logger.info("✅ React应用渲染完成")

            if await self._mark_manual_captcha_required(result):
                return result

            logger.info("\n[步骤2] 📷 上传商品图片...")
            images = item_data.get("images", [])
            if not images:
                raise Exception("❌ 未提供商品图片，无法发布")

            logger.info(f"共有 {len(images)} 张图片需要上传")
            await self._upload_images(images)

            logger.info("\n[步骤3] ⏳ 等待图片上传和分类自动识别...")
            await asyncio.sleep(5)

            try:
                category_elements = await self.page.query_selector_all('[class*="category"], [class*="分类"]')
                if category_elements:
                    logger.info(f"✅ 检测到 {len(category_elements)} 个分类相关元素")
            except Exception:
                pass

            logger.info("\n[步骤4] 📝 填写宝贝描述...")
            await self._fill_description(item_data)

            logger.info("\n[步骤5] ⏳ 等待分类自动变化...")
            await asyncio.sleep(3)

            self._rejected_category_targets.clear()
            self._selected_category_target = ""
            # 只在明确收到分类不支持时重试，换分类后复用原表单填写流程。
            for _ in range(len(self.FALLBACK_CATEGORY_PRIORITY) + 1):
                category_available = await self._select_category(item_data.get("category") or "")
                if not category_available:
                    await self._wait_for_manual_publish(result, item_data)
                    break

                logger.info("\n[步骤7] 🏷️ 处理商品规格...")
                await self._fill_item_specs(item_data)
                await asyncio.sleep(1)
                await self._fill_price(item_data)
                await self._set_ship_time()
                await asyncio.sleep(1)
                await self._set_free_shipping()
                await self._set_item_address(item_data)

                result.pop("failure_reason", None)
                await self._click_publish_button(result)
                if result.get("failure_reason") != "unsupported_category":
                    break
                self._rejected_category_targets.add(self._selected_category_target)
                logger.warning(f"分类「{self._selected_category_target}」不支持网页发布，切换下一个候选")
            else:
                await self._wait_for_manual_publish(result, item_data)

            logger.info("\n" + "=" * 80)
            logger.info("📝 发布流程完成")
            logger.info("=" * 80)
            await asyncio.sleep(3)

        except Exception as e:
            error_msg = f"发布失败: {str(e)}"
            result["message"] = error_msg
            logger.error(f"❌ {error_msg}")
            logger.error(f"错误详情: {type(e).__name__}: {str(e)}")

            if self.page:
                try:
                    screenshot = await self.page.screenshot(full_page=True)
                    result["screenshot"] = base64.b64encode(screenshot).decode()
                except Exception:
                    pass

        finally:
            if should_close:
                await self.close()

        return result

    async def _mark_manual_captcha_required(self, result: dict) -> bool:
        """Keep the external profile open when the page requires human verification."""
        captcha_selectors = [".nc-container", "#nc_1_n1z", ".captcha-container"]
        for selector in captcha_selectors:
            try:
                captcha = await self.page.query_selector(selector)
            except Exception:
                captcha = None
            if not captcha or not await captcha.is_visible():
                continue

            return self._set_manual_captcha_required(result, selector)

        current_url = (self.page.url or "").lower()
        if any(token in current_url for token in ("captcha", "punish", "validate")):
            return self._set_manual_captcha_required(result, f"URL:{self.page.url}")

        try:
            page_text = (await self.page.evaluate("() => document.body.innerText"))[:2000]
        except Exception:
            page_text = ""
        if any(text in page_text for text in ("安全验证", "滑动验证", "请完成验证", "验证身份")):
            return self._set_manual_captcha_required(result, "页面文案")

        return False

    def _set_manual_captcha_required(self, result: dict, source: str) -> bool:
        result["manual_captcha_required"] = True
        self._preserve_page_on_close = True
        result["message"] = "检测到验证码，请在内置浏览器窗口中手动完成验证后重新点击发布"
        logger.warning(f"检测到验证码（{source}），已保留 BitBrowser Profile 等待人工验证")
        return True

    async def _upload_images(self, images: list):
        """上传商品图片列表（按原项目流程）"""
        logger.info(f"[步骤4] 📷 上传 {len(images)} 张商品图片...")

        add_image_selectors = [
            'span:has-text("添加首图")',
            'div:has-text("添加首图")',
            '[class*="upload-item"]',
            'button:has-text("添加")',
            'span:has-text("添加图片")',
            'div:has-text("添加图片")',
            'button:has-text("上传")',
            'span:has-text("上传")',
            'div:has-text("上传图片")',
            '[class*="upload"]',
            '[class*="image-upload"]',
            '[class*="upload-trigger"]',
            '.upload-btn',
            '.add-image-btn',
            '.upload-image',
            'i[class*="upload"]',
            'i[class*="image"]',
            'button[class*="upload"]',
            'button[class*="add"]',
            'svg[class*="upload"]',
            'text=添加图片',
            'text=上传图片',
            'text=添加首图',
            'text=上传',
        ]

        add_image_button = None
        for selector in add_image_selectors:
            try:
                add_image_button = await self.page.wait_for_selector(selector, timeout=3000)
                if add_image_button:
                    logger.info(f"✅ 找到上传按钮: {selector}")
                    break
            except Exception:
                continue

        if not add_image_button:
            file_input_selectors = [
                'input[type="file"][accept*="image"]',
                'input[type="file"]',
                'input[accept*="image"]',
                'input.file-input',
                'input[name*="file"]',
                'input[name*="image"]',
            ]

            file_input = None
            for selector in file_input_selectors:
                try:
                    file_input = await self.page.query_selector(selector)
                    if file_input:
                        logger.info(f"✅ 找到文件输入框: {selector}")
                        break
                except Exception:
                    continue

            if not file_input:
                all_inputs = await self.page.query_selector_all("input")
                logger.warning(f"⚠️ 未找到明确的上传按钮，页面共有 {len(all_inputs)} 个input")

                for inp in all_inputs:
                    try:
                        inp_type = await inp.get_attribute("type")
                        inp_accept = await inp.get_attribute("accept")
                        inp_name = await inp.get_attribute("name")
                        if inp_type == "file" or (inp_accept and "image" in inp_accept):
                            logger.info(
                                f"✅ 找到可能的文件输入框: type={inp_type}, accept={inp_accept}, name={inp_name}"
                            )
                            add_image_button = None
                            break
                    except Exception:
                        continue

                if add_image_button is None and not file_input:
                    raise Exception("未找到'添加首图'按钮或文件输入框")

        uploaded_count = 0
        for i, image_path in enumerate(images, 1):
            try:
                file_path = await self._resolve_upload_image_path(str(image_path))

                logger.info(f"上传第 {i}/{len(images)} 张图片: {file_path}")

                if not os.path.exists(file_path):
                    logger.warning(f"⚠️ 图片文件不存在: {file_path}")
                    continue

                file_input = None
                file_input_selectors = [
                    'input[type="file"][accept*="image"]',
                    'input[type="file"]',
                    'input[accept*="image"]',
                ]

                for selector in file_input_selectors:
                    try:
                        file_input = await self.page.query_selector(selector)
                        if file_input:
                            logger.info(f"找到文件输入框: {selector}")
                            break
                    except Exception:
                        continue

                if not file_input:
                    logger.error(f"未找到文件输入框，跳过第 {i} 张图片")
                    continue

                logger.info(f"正在上传图片 {i}（直接写入文件输入框，避免弹出系统选择窗口）...")
                await file_input.set_input_files(file_path)
                logger.info(f"✅ 已选择图片 {i}")

                await asyncio.sleep(5)

                success_indicators = [
                    'img[src*="upload"]',
                    '.imgList img',
                    '[class*="uploaded"] img',
                    '[class*="image-item"] img',
                    'img[src*="temp"]',
                    'img[class*="img"]',
                    '[class*="image"] img',
                    '[class*="photo"] img',
                    '[class*="thumb"] img',
                ]

                uploaded = False
                for indicator in success_indicators:
                    try:
                        uploaded_images = await self.page.query_selector_all(indicator)
                        if len(uploaded_images) >= i:
                            logger.info(f"✅ 图片 {i} 上传成功 (找到 {len(uploaded_images)} 张图片, 使用选择器: {indicator})")
                            uploaded = True
                            uploaded_count += 1
                            break
                    except Exception:
                        continue

                if not uploaded:
                    logger.warning(f"⚠️ 图片 {i} 上传状态不明确，继续")
                    uploaded_count += 1

            except Exception as e:
                logger.warning(f"⚠️ 图片 {i} 上传失败: {e}")
                continue

        if uploaded_count == 0:
            raise Exception("❌ 没有成功上传任何图片")

        logger.info(f"✅ 共上传 {uploaded_count}/{len(images)} 张图片")

    async def _set_item_address(self, item_data: dict):
        address = (item_data.get("address") or "").strip()
        expected_text = (item_data.get("address_expected_text") or "").strip()
        if not address:
            raise Exception("未获取到可用的宝贝所在地")

        if expected_text:
            logger.info(f"\n[步骤13] 📍 设置宝贝所在地，搜索关键词: {address}，期望文本: {expected_text}")
        else:
            logger.info(f"\n[步骤13] 📍 设置宝贝所在地，搜索关键词: {address}")

        trigger_selectors = [
            '[class*="addressWrap"]',
            '[class*="address--"]',
            'div:has-text("宝贝所在地")',
            'span:has-text("宝贝所在地")',
            'label:has-text("宝贝所在地")',
            '[class*="location"]',
            '[class*="address"]',
            '[class*="地区"]',
        ]
        modal_selectors = [
            '.ant-modal-content',
            '.ant-modal-wrap',
            '[role="dialog"]',
        ]

        modal = None
        for selector in trigger_selectors:
            try:
                triggers = await self.page.query_selector_all(selector)
            except Exception:
                continue

            for trigger in triggers:
                try:
                    if not await trigger.is_visible():
                        continue

                    trigger_text = re.sub(r"\s+", " ", (await trigger.inner_text()).strip())
                    if selector in {'[class*="location"]', '[class*="address"]', '[class*="地区"]'} and '宝贝所在地' not in trigger_text:
                        continue
                    # 地址值区域（addressWrap/address--）是当前地址文本，不含「宝贝所在地」字样，单独处理：
                    # 只点地址表单项内的值区域（有 addressWrap 类且文本长度合理）
                    if selector in {'[class*="addressWrap"]', '[class*="address--"]'}:
                        if len(trigger_text) < 2 or len(trigger_text) > 60:
                            continue

                    await trigger.click()
                    await asyncio.sleep(1)

                    for modal_selector in modal_selectors:
                        try:
                            current_modal = await self.page.query_selector(modal_selector)
                            if current_modal and await current_modal.is_visible():
                                modal = current_modal
                                logger.info(f"✅ 已打开宝贝所在地弹窗: {selector}")
                                break
                        except Exception:
                            continue

                    if modal:
                        break
                except Exception:
                    continue

            if modal:
                break

        if not modal:
            raise Exception("未找到宝贝所在地设置入口")

        input_selectors = [
            'input[placeholder*="搜索"]',
            'input[placeholder*="地点"]',
            'input[placeholder*="请输入"]',
            'input[placeholder*="选择"]',
            'input[placeholder*="地址"]',
            'input[class*="search-input"]',
            'input',
        ]

        # 弹窗打开后搜索框可能延迟渲染/处于动画中，循环等待最多 10 秒
        search_input = None
        for _ in range(10):
            roots = [modal] if modal is not None else []
            roots.append(self.page)
            for root in roots:
                for selector in input_selectors:
                    try:
                        inputs = await root.query_selector_all(selector)
                    except Exception:
                        continue
                    for current_input in inputs:
                        try:
                            box = await current_input.bounding_box()
                            if not box or box.get("height", 0) < 20:
                                continue
                            search_input = current_input
                            logger.info(f"✅ 找到宝贝所在地搜索框: {selector}")
                            break
                        except Exception:
                            continue
                    if search_input:
                        break
                if search_input:
                    break
            if search_input:
                break
            await asyncio.sleep(1)

        if not search_input:
            raise Exception("未找到宝贝所在地搜索框")

        await search_input.click()
        await asyncio.sleep(0.3)
        try:
            await search_input.fill("")
        except Exception:
            try:
                await search_input.fill("")
            except Exception:
                await search_input.press("Control+A")
                await search_input.press("Backspace")
        await asyncio.sleep(0.4)
        try:
            await search_input.fill(address)
        except Exception:
            await search_input.type(address, delay=150)
        await asyncio.sleep(2.5)

        # 等待高德联想容器出现（输入后联想可能延迟渲染）
        for _ in range(8):
            try:
                amap_probe = await self.page.query_selector('.amap-sug-result')
                if amap_probe is not None:
                    try:
                        if await amap_probe.is_visible():
                            break
                    except Exception:
                        break
            except Exception:
                pass
            await asyncio.sleep(0.5)

        input_box = None
        try:
            input_box = await search_input.bounding_box()
        except Exception:
            input_box = None

        option_selectors = [
            '.ant-list-item',
            '.ant-select-item-option',
            '[role="option"]',
            '[class*="list"] [class*="item"]',
            '[class*="option"]',
            'li',
            'div',
            'span',
            'button',
            'a',
        ]

        valid_options = []
        seen_texts = set()
        exclude_texts = {"宝贝所在地", address, "确定", "确认", "取消"}

        amap_container = None
        try:
            amap_container = await self.page.query_selector('.amap-sug-result')
            if amap_container and await amap_container.is_visible():
                amap_option_selectors = [
                    '.amap-sug-result [class*="item"]',
                    '.amap-sug-result li',
                    '.amap-sug-result div',
                    '.amap-sug-result span',
                ]
                amap_valid_options = []
                for selector in amap_option_selectors:
                    try:
                        options = await self.page.query_selector_all(selector)
                    except Exception:
                        continue

                    current_valid_options = []
                    for option in options:
                        try:
                            if not await option.is_visible():
                                continue

                            option_text = re.sub(r"\s+", " ", (await option.inner_text()).strip())
                            lines = [line.strip() for line in re.split(r"[\r\n]+", option_text) if line.strip()]
                            normalized_text = " / ".join(lines)
                            if not normalized_text or normalized_text in seen_texts or normalized_text in exclude_texts:
                                continue
                            if any(text in normalized_text for text in ["选择精准地址", "帮你推给更多同城买家", "宝贝所在地", "搜索", "清空", "常用地址", "附近地址"]):
                                continue
                            if len(normalized_text) < 2 or len(normalized_text) > 120:
                                continue
                            if len(lines) > 4:
                                continue

                            box = await option.bounding_box()
                            if not box:
                                continue
                            if box.get("height", 0) < 18 or box.get("height", 0) > 180:
                                continue
                            if box.get("width", 0) < 40:
                                continue

                            current_valid_options.append((normalized_text, option))
                            seen_texts.add(normalized_text)
                        except Exception:
                            continue

                    if current_valid_options:
                        amap_valid_options = current_valid_options
                        break

                if amap_valid_options:
                    valid_options = amap_valid_options
                    option_texts = [text for text, _ in valid_options]
                    if len(option_texts) <= 30:
                        logger.info(f"✅ 在高德地址候选列表中搜索到 {len(valid_options)} 个宝贝所在地候选: {option_texts}")
                    else:
                        logger.info(f"✅ 在高德地址候选列表中搜索到 {len(valid_options)} 个宝贝所在地候选，前10项: {option_texts[:10]}")
        except Exception:
            amap_container = None

        # 候选提取范围：地址弹窗内优先，弹窗匹配不到时回退页面级
        # （页面级提取已排除 .ant-select-dropdown，避免误收分类下拉选项）
        search_roots = []
        if modal is not None:
            search_roots.append(("弹窗", modal))
        search_roots.append(("页面", self.page))

        if not valid_options:
            for root_name, root in search_roots:
                for selector in option_selectors:
                    try:
                        options = await root.query_selector_all(selector)
                    except Exception:
                        continue

                    current_valid_options = []
                    for option in options:
                        try:
                            if not await option.is_visible():
                                continue

                            option_text = re.sub(r"\s+", " ", (await option.inner_text()).strip())
                            lines = [line.strip() for line in re.split(r"[\r\n]+", option_text) if line.strip()]
                            normalized_text = " / ".join(lines)
                            if not normalized_text or normalized_text in seen_texts or normalized_text in exclude_texts:
                                continue
                            if any(text in normalized_text for text in ["选择精准地址", "帮你推给更多同城买家", "宝贝所在地", "搜索", "清空", "常用地址", "附近地址"]):
                                continue
                            if len(normalized_text) < 2 or len(normalized_text) > 80:
                                continue
                            if len(lines) > 3:
                                continue

                            box = await option.bounding_box()
                            if not box:
                                continue
                            if box.get("height", 0) < 18 or box.get("height", 0) > 160:
                                continue
                            if box.get("width", 0) < 40:
                                continue
                            if input_box:
                                if box.get("y", 0) + box.get("height", 0) <= input_box.get("y", 0):
                                    continue
                                if box.get("y", 0) - input_box.get("y", 0) > 700:
                                    continue
                                if box.get("x", 0) + box.get("width", 0) < input_box.get("x", 0) - 120:
                                    continue
                                if box.get("x", 0) > input_box.get("x", 0) + input_box.get("width", 0) + 360:
                                    continue

                            current_valid_options.append((normalized_text, option))
                            seen_texts.add(normalized_text)
                        except Exception:
                            continue

                    if current_valid_options:
                        valid_options = current_valid_options
                        option_texts = [text for text, _ in valid_options]
                        if len(option_texts) <= 30:
                            logger.info(f"✅ 在{root_name}中搜索到 {len(valid_options)} 个宝贝所在地候选: {option_texts}")
                        else:
                            preview_texts = option_texts[:10]
                            logger.info(f"✅ 在{root_name}中搜索到 {len(valid_options)} 个宝贝所在地候选，前10项: {preview_texts}")
                        break

                if valid_options:
                    break

        if not valid_options:
            visible_texts = []
            try:
                nearby_elements = await self.page.query_selector_all('div, li, span, button, a')
                for element in nearby_elements:
                    try:
                        if not await element.is_visible():
                            continue
                        text = re.sub(r"\s+", " ", (await element.inner_text()).strip())
                        if not text or text in visible_texts:
                            continue
                        box = await element.bounding_box()
                        if not box or not input_box:
                            continue
                        if box.get("y", 0) + box.get("height", 0) <= input_box.get("y", 0):
                            continue
                        if box.get("y", 0) - input_box.get("y", 0) > 700:
                            continue
                        if len(text) > 50:
                            continue
                        visible_texts.append(text)
                        if len(visible_texts) >= 8:
                            break
                    except Exception:
                        continue
            except Exception:
                visible_texts = []
            if visible_texts:
                logger.warning(f"⚠️ 未匹配到候选，搜索框附近可见文本: {visible_texts}")
            raise Exception(f"未找到“{address}”对应的宝贝所在地候选")

        candidate_options = valid_options
        confirm_selectors = [
            '.ant-modal-footer button.ant-btn-primary',
            '.ant-modal-footer button',
            'button:has-text("确定")',
            'button:has-text("确认")',
            'button:has-text("完成")',
            '[role="button"]:has-text("确定")',
            '[role="button"]:has-text("确认")',
        ]

        def _normalize_search_keyword(value: str) -> str:
            return re.sub(r"\s+$", "", value or "")

        def _sort_candidate_options(options):
            if not expected_text:
                return options

            normalized_expected_text = _normalize_search_keyword(expected_text)

            def _candidate_sort_key(option_item):
                option_text = _normalize_search_keyword(option_item[0])
                if option_text == normalized_expected_text:
                    return (0, len(option_text), 0)
                if option_text.startswith(normalized_expected_text):
                    return (1, len(option_text), 0)
                if normalized_expected_text in option_text:
                    return (2, len(option_text), option_text.find(normalized_expected_text))
                return (3, len(option_text), 0)

            return sorted(options, key=_candidate_sort_key)

        candidate_options = _sort_candidate_options(candidate_options)

        async def _refresh_address_candidates(search_keyword: str, retry_count: int = 0):
            search_value = search_keyword + (" " * retry_count)
            await search_input.click()
            await asyncio.sleep(0.5)
            try:
                await search_input.fill("")
            except Exception:
                try:
                    await search_input.fill("")
                except Exception:
                    await search_input.press("Control+A")
                    await search_input.press("Backspace")
            await asyncio.sleep(0.4)
            try:
                await search_input.fill(search_value)
            except Exception:
                await search_input.type(search_value, delay=150)
            await asyncio.sleep(2.5)

        async def _collect_current_candidate_options(search_keyword: str):
            normalized_search_keyword = _normalize_search_keyword(search_keyword)
            current_options = []
            current_seen = set()

            async def _append_options(options, max_length: int, max_lines: int, check_input_box: bool):
                for option in options:
                    try:
                        if not await option.is_visible():
                            continue

                        # 排除页面上残留的其他下拉（如分类下拉），只收地址弹窗内元素
                        try:
                            inside_select_dropdown = await option.evaluate(
                                "el => !!el.closest('.ant-select-dropdown')"
                            )
                        except Exception:
                            inside_select_dropdown = False
                        if inside_select_dropdown:
                            continue

                        option_text = re.sub(r"\s+", " ", (await option.inner_text()).strip())
                        lines = [line.strip() for line in re.split(r"[\r\n]+", option_text) if line.strip()]
                        normalized_text = " / ".join(lines)
                        if not normalized_text or normalized_text in current_seen or normalized_text in exclude_texts:
                            continue
                        if any(text in normalized_text for text in ["选择精准地址", "帮你推给更多同城买家", "宝贝所在地", "搜索", "清空", "常用地址", "附近地址"]):
                            continue
                        if _normalize_search_keyword(normalized_text) == normalized_search_keyword:
                            continue
                        if len(normalized_text) < 2 or len(normalized_text) > max_length:
                            continue
                        if len(lines) > max_lines:
                            continue

                        box = await option.bounding_box()
                        if not box:
                            continue
                        if box.get("height", 0) < 18:
                            continue
                        if box.get("width", 0) < 40:
                            continue
                        if check_input_box and input_box:
                            if box.get("y", 0) + box.get("height", 0) <= input_box.get("y", 0):
                                continue
                            if box.get("y", 0) - input_box.get("y", 0) > 700:
                                continue
                            if box.get("x", 0) + box.get("width", 0) < input_box.get("x", 0) - 120:
                                continue
                            if box.get("x", 0) > input_box.get("x", 0) + input_box.get("width", 0) + 360:
                                continue

                        current_options.append((normalized_text, option))
                        current_seen.add(normalized_text)
                    except Exception:
                        continue

            try:
                amap_result = await self.page.query_selector('.amap-sug-result')
                if amap_result and await amap_result.is_visible():
                    amap_option_selectors = [
                        '.amap-sug-result [class*="item"]',
                        '.amap-sug-result li',
                        '.amap-sug-result div',
                        '.amap-sug-result span',
                    ]
                    for selector in amap_option_selectors:
                        try:
                            options = await self.page.query_selector_all(selector)
                        except Exception:
                            continue
                        await _append_options(options, 120, 4, False)
                        if current_options:
                            return current_options
            except Exception:
                pass

            for _, root in search_roots:
                for selector in option_selectors:
                    try:
                        options = await root.query_selector_all(selector)
                    except Exception:
                        continue
                    await _append_options(options, 80, 3, True)
                    if current_options:
                        return current_options

            return current_options

        async def _try_confirm_current_selection() -> bool:
            # 点确定按钮（每次都重新查询，不用 stale 引用）
            for selector in confirm_selectors:
                try:
                    confirm_button = await self.page.query_selector(selector)
                    if confirm_button and await confirm_button.is_visible() and await confirm_button.is_enabled():
                        await confirm_button.click()
                        await asyncio.sleep(1)
                        logger.info("✅ 已确认宝贝所在地")
                        break
                except Exception:
                    continue

            # 检查弹窗是否还开着：重新查询（不用打开时缓存的 modal，避免 stale 误判）
            try:
                current_modal = await self.page.query_selector(".ant-modal-wrap")
                if current_modal and await current_modal.is_visible():
                    return False
            except Exception:
                pass
            logger.info("✅ 宝贝所在地弹窗已关闭")
            return True

        async def _js_click(element) -> bool:
            """JS 原生 click（实测弹窗内 addressItem/联想项必须用 JS click 才会关闭弹窗）。"""
            try:
                await element.evaluate("el => el.click()")
                return True
            except Exception as exc:
                logger.warning(f"JS点击失败: {exc}")
                return False

        async def _find_option_by_text(target_text: str):
            """按文本在弹窗/高德联想/地址列表里重新查找元素（避免 stale 元素无尺寸报错）。"""
            normalized_target = _normalize_search_keyword(target_text)
            selectors = [
                '[class*="addressItem"]',
                '.amap-sug-result [class*="item"]',
                '.amap-sug-result li',
                '[role="option"]',
                '.ant-select-item-option',
                '[class*="list"] [class*="item"]',
                '[class*="option"]',
            ]
            for selector in selectors:
                try:
                    elements = await self.page.query_selector_all(selector)
                except Exception:
                    continue
                for el in elements:
                    try:
                        if not await el.is_visible():
                            continue
                        text_content = re.sub(r"\s+", " ", (await el.inner_text()).strip())
                        if _normalize_search_keyword(text_content) == normalized_target or normalized_target in _normalize_search_keyword(text_content):
                            return el
                    except Exception:
                        continue
            return None

        for selected_index, (selected_text, initial_option) in enumerate(candidate_options, 1):
            try:
                logger.info(f"🎯 尝试选择宝贝所在地[{selected_index}/{len(candidate_options)}]: {selected_text}")
                # 点击前重新按文本查找最新元素，避免元素被刷新后无尺寸
                selected_option = await _find_option_by_text(selected_text)
                if selected_option is None:
                    selected_option = initial_option
                await _js_click(selected_option)
                await asyncio.sleep(1)

                if await _try_confirm_current_selection():
                    return

                logger.warning(f"⚠️ 当前候选选择后弹窗仍未关闭，继续尝试下一个: {selected_text}")

                retry_query = _normalize_search_keyword(selected_text)
                await _refresh_address_candidates(retry_query, selected_index - 1)
                retry_options = _sort_candidate_options(await _collect_current_candidate_options(retry_query))
                if not retry_options:
                    logger.warning(f"⚠️ 使用候选词重试后未找到可用候选，尝试下一个原始候选: {selected_text}")
                    continue

                for retry_index, (retry_text, retry_option) in enumerate(retry_options, 1):
                    try:
                        logger.info(f"↪️ 使用候选词重试[{retry_index}/{len(retry_options)}]: {retry_text}")
                        fresh_option = await _find_option_by_text(retry_text) or retry_option
                        await _js_click(fresh_option)
                        await asyncio.sleep(1)
                        if await _try_confirm_current_selection():
                            return
                        logger.warning(f"⚠️ 候选词重试后弹窗仍未关闭，继续尝试下一个: {retry_text}")
                    except Exception as retry_error:
                        logger.warning(f"⚠️ 候选词重试失败，继续下一个: {retry_text}, 错误: {retry_error}")
            except Exception as e:
                logger.warning(f"⚠️ 尝试宝贝所在地候选失败，继续下一个: {selected_text}, 错误: {e}")

        # 兜底：JS 点击弹窗内的常用地址/附近地址列表第一项（实测可直接选中并关闭弹窗）
        try:
            address_items = await self.page.query_selector_all('[class*="addressItem"]')
            visible_items = []
            for item in address_items:
                try:
                    if await item.is_visible():
                        visible_items.append(item)
                except Exception:
                    continue
            if visible_items:
                logger.info(f"🔄 兜底：JS点击弹窗地址列表第一项（共 {len(visible_items)} 项）")
                first_item = visible_items[0]
                item_text = re.sub(r"\s+", " ", (await first_item.inner_text()).strip())
                logger.info(f"  地址项: {item_text[:30]}")
                await _js_click(first_item)
                await asyncio.sleep(1.5)
                if await _try_confirm_current_selection():
                    return
                logger.warning("⚠️ 地址项点击后弹窗仍未关闭")
        except Exception as fallback_error:
            logger.warning(f"地址列表兜底异常: {fallback_error}")

        raise Exception(f"未找到可关闭宝贝所在地弹窗的“{address}”候选")

    async def _fill_description(self, item_data: dict):
        """填写宝贝描述（按原项目流程）"""
        desc_selectors = [
            'div[data-placeholder*="描述一下宝贝的品牌型号"]',
            'div[data-placeholder*="描述"]',
            'div[contenteditable="true"]',
            '.editor',
            '[class*="editor"]',
        ]

        desc_input = None
        for selector in desc_selectors:
            try:
                desc_input = await self.page.wait_for_selector(selector, timeout=5000)
                if desc_input:
                    is_contenteditable = await desc_input.evaluate('el => el.getAttribute("contenteditable")')
                    if is_contenteditable == "true" or selector.startswith('div[data-placeholder'):
                        logger.info(f"✅ 找到描述输入框: {selector}")
                        break
            except Exception:
                continue

        if not desc_input:
            raise Exception("未找到描述输入框")

        title = item_data.get("title", "")
        description = item_data.get("description", "")

        if title and description:
            full_description = f"{title}\n\n{description}"
        elif title:
            full_description = title
        else:
            full_description = description

        logger.info(f"描述内容: {full_description[:100]}...")
        await desc_input.click()
        await asyncio.sleep(0.5)
        await desc_input.evaluate(f"el => el.innerText = {json.dumps(full_description, ensure_ascii=False)}")

        logger.info("✅ 描述已填写")

    def _get_category_text_lines(self, text: str) -> list[str]:
        return [item.strip() for item in re.split(r"[\r\n]+", text or "") if item.strip()]

    def _split_category_text(self, text: str) -> list[str]:
        parts = []
        for value in self._get_category_text_lines(text):
            if value in {"分类", "*"}:
                continue
            parts.append(value)
        return parts

    def _normalize_category_text(self, text: str) -> str:
        parts = []
        for item in self._split_category_text(text):
            if item not in parts:
                parts.append(item)
        return " / ".join(parts)

    # 原分类不可用时，仅尝试用户指定的三个兜底分类。
    FALLBACK_CATEGORY_PRIORITY = ["其他闲置", "游戏其他", "其他游戏服务"]

    async def _select_category(self, preferred_category: str = "") -> bool:
        """选择原分类或三个兜底分类；耗尽时交由原发布任务等待人工。"""
        logger.info("\n[步骤6] 📂 选择分类...")

        async def has_restricted_category_notice() -> bool:
            body_text = await self.page.evaluate("() => document.body.innerText")
            return "网页版暂不支持发布此分类" in body_text

        category_targets = list(self.FALLBACK_CATEGORY_PRIORITY)
        if preferred_category:
            category_targets = [preferred_category] + [t for t in category_targets if t != preferred_category]
        category_targets = [
            target for target in category_targets
            if target not in self._rejected_category_targets
        ]

        chosen_text = ""
        for target in category_targets:
            try:
                # rc-select 的 input 透明且不可作为鼠标目标，事件必须发给可见 selector。
                select_el = await self.page.query_selector("#rc_select_0")
                if select_el is None:
                    raise Exception("未找到分类 select (rc_select_0)")
                opened = await select_el.evaluate(
                    """
                    el => {
                      const root = el.closest('.ant-select');
                      const selector = root && root.querySelector('.ant-select-selector');
                      if (!selector) return false;
                      selector.dispatchEvent(new MouseEvent('mousedown', {
                        bubbles: true, cancelable: true, view: window
                      }));
                      if (!root.classList.contains('ant-select-open')) selector.click();
                      return true;
                    }
                    """
                )
                if not opened:
                    raise Exception("未找到可点击的分类 selector")
                await self.page.wait_for_selector(".ant-select-dropdown:visible", timeout=5000)

                # 从可见下拉找目标选项
                option_found = None
                for _ in range(3):
                    option_found = await self._find_category_option(target)
                    if option_found is not None:
                        break
                    await asyncio.sleep(0.8)
                if option_found is None:
                    logger.warning(f"⚠️ 分类下拉中未找到「{target}」")
                    try:
                        await self.page.keyboard.press("Escape")
                    except Exception:
                        pass
                    self._rejected_category_targets.add(target)
                    continue
                await option_found.click()
                await asyncio.sleep(2)

                selected_text = await select_el.evaluate(
                    "el => el.closest('.ant-select').querySelector('.ant-select-selection-item')?.textContent || ''"
                )
                if self._normalize_category_text(selected_text) != self._normalize_category_text(target):
                    raise RuntimeError(f"分类未切换到「{target}」，当前显示「{selected_text}」")

                if await has_restricted_category_notice():
                    self._rejected_category_targets.add(target)
                    logger.warning(f"⚠️ 分类「{target}」网页版不支持，换下一个")
                    continue

                await asyncio.sleep(2)
                logger.info("检查是否需要选择子分类...")
                sub_category_supported = True
                for level in range(3):
                    try:
                        sub_category_list = await self.page.query_selector(
                            '[class*="categoryList"]:visible, [class*="ant-dropdown"]:visible'
                        )
                        if not sub_category_list:
                            break
                        sub_options = await sub_category_list.query_selector_all(
                            '[role="option"]:visible, li:visible'
                        )
                        if not sub_options:
                            break
                        sub_text = await sub_options[0].inner_text()
                        logger.info(f"选择第 {level + 2} 级分类: {sub_text}")
                        await sub_options[0].click()
                        await asyncio.sleep(2)
                        if await has_restricted_category_notice():
                            sub_category_supported = False
                            break
                    except Exception as exc:
                        raise RuntimeError(f"子分类选择失败: {exc}") from exc

                if not sub_category_supported:
                    self._rejected_category_targets.add(target)
                    logger.warning(f"⚠️ 分类「{target}」的子分类网页版不支持，换下一个")
                    continue

                chosen_text = target
                self._selected_category_target = target
                logger.info(f"✅ 已选择分类: {target}，未检测到网页发布限制")
                break
            except Exception as exc:
                self._rejected_category_targets.add(target)
                logger.warning(f"⚠️ 分类「{target}」选择异常: {exc}")
                continue

        if not chosen_text:
            logger.warning("未找到可用的网页发布分类，停止自动提交，等待人工发布")
            return False

        logger.info("✅ 分类选择完成")
        return True

    async def _find_category_option(self, target_text: str):
        """在可见的 ant-select-dropdown 中按 aria-label 找分类选项。"""
        try:
            dropdowns = await self.page.query_selector_all(".ant-select-dropdown")
        except Exception:
            return None
        for dd in dropdowns:
            try:
                if not await dd.is_visible():
                    continue
                options = await dd.query_selector_all(".ant-select-item-option, [role='option']")
            except Exception:
                continue
            for opt in options:
                try:
                    if not await opt.is_visible():
                        continue
                    label = ""
                    try:
                        label = await opt.get_attribute("aria-label") or await opt.get_attribute("title") or ""
                    except Exception:
                        label = ""
                    if not label:
                        label = re.sub(r"\s+", " ", (await opt.inner_text()).strip())
                    if self._normalize_category_text(label) == self._normalize_category_text(target_text):
                        return opt
                except Exception:
                    continue
        return None

    async def _fill_item_specs(self, item_data: dict):
        """填写发布页「商品规格」步骤（SKU 规格类型/值 + SKU 价格库存）。

        item_data['sku_config'] = {"specs": [{"name": "颜色", "values": [{"name": "红"}]}], "skus": [{"specs": ["红"], "price": 9.9, "stock": 10}]}
        无配置或解析失败时跳过，保持单规格发布（不影响无 SKU 商品）。
        """
        sku_config = item_data.get("sku_config") or {}
        if not isinstance(sku_config, dict):
            logger.info("ℹ️ sku_config 非对象，跳过商品规格")
            return
        raw_specs = sku_config.get("specs")
        raw_skus = sku_config.get("skus")
        # 极端脏数据（specs/skus 非列表）直接跳过，绝不因规格配置问题中断整单发布
        if not isinstance(raw_specs, list) or (raw_skus is not None and not isinstance(raw_skus, list)):
            logger.info("ℹ️ sku_config.specs/skus 结构异常，跳过商品规格")
            return
        specs = [s for s in raw_specs if isinstance(s, dict) and (s.get("name") or "").strip()]
        if not specs:
            logger.info("ℹ️ 无 SKU 规格配置，跳过商品规格")
            return
        spec_list = [{
            "name": s["name"].strip(),
            "values": [v.get("name", "").strip() for v in (s.get("values") or []) if isinstance(v, dict) and (v.get("name") or "").strip()],
        } for s in specs[:2]]
        spec_list = [s for s in spec_list if s["name"] and s["values"]]
        skus = [
            {"specs": [str(x) for x in (r.get("specs") or [])], "price": r.get("price"), "stock": r.get("stock")}
            for r in (sku_config.get("skus") or []) if isinstance(r, dict)
        ]
        if not spec_list:
            logger.info("ℹ️ SKU 规格解析后为空，跳过商品规格")
            return

        logger.info(f"🏷️ 开始填写商品规格: {json.dumps(spec_list, ensure_ascii=False)} SKU行数={len(skus)}")
        try:
            await self._fill_specs_on_page(spec_list, skus, float(item_data.get("price") or 0))
            logger.info("✅ 商品规格填写完成")
        except Exception as exc:
            logger.warning(f"⚠️ 填写商品规格失败，按单规格继续: {exc}")

    async def _eval_js(self, template: str, **params) -> dict:
        """执行 JS 函数模板（参数以 JSON 内联），兼容 playwright/DrissionPage 双面。"""
        expression = f"({template})({', '.join(json.dumps(v, ensure_ascii=True) for v in params.values())})"
        value = await self.page.evaluate(expression)
        return value if isinstance(value, dict) else {}

    _JS_ADD_SPEC_TYPE = r"""
    () => {
      const span = Array.from(document.querySelectorAll('span')).find(s => (s.textContent || '').includes('添加规格类型'));
      if (!span) return { ok: false, reason: 'no add button' };
      let el = span;
      for (let i = 0; i < 6 && el; i++) {
        el = el.parentElement;
        if (el && el.tagName === 'BUTTON') { el.click(); return { ok: true }; }
      }
      return { ok: false, reason: 'no button parent' };
    }
    """

    _JS_OPEN_SELECT = r"""
    (id) => {
      const i = document.getElementById(id);
      if (!i) return { ok: false, reason: 'no input' };
      i.focus();
      i.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window }));
      return { ok: true };
    }
    """

    _JS_PICK_OPTION = r"""
    (name) => {
      const dd = Array.from(document.querySelectorAll('.ant-select-dropdown')).find(d => !d.className.includes('hidden') && d.getBoundingClientRect().height > 0);
      if (!dd) return { ok: false, reason: 'no dropdown' };
      const opts = Array.from(dd.querySelectorAll('.ant-select-item-option'));
      const target = opts.find(o => ((o.getAttribute('aria-label') || '') + '|' + (o.getAttribute('title') || '')).trim() === name);
      if (!target) return { ok: false, options: opts.map(o => (o.getAttribute('aria-label') || o.getAttribute('title') || '').trim().slice(0, 20)) };
      target.click();
      return { ok: true };
    }
    """

    _JS_CLICK_CUSTOM_SPEC_TYPE = r"""
    () => {
      const dd = Array.from(document.querySelectorAll('.ant-select-dropdown')).find(d => d.getBoundingClientRect().height > 0);
      if (!dd) return { ok: false, reason: 'no dropdown' };
      const el = Array.from(dd.querySelectorAll('*')).find(e => {
        const cls = (e.className || '').toString();
        const t = (e.textContent || '').trim();
        return cls.includes('selectItem--') && (t.includes('自定义类型') || t.includes('输入自定义'));
      });
      if (!el) return { ok: false, reason: 'no custom entry' };
      el.click();
      return { ok: true };
    }
    """

    _JS_UNREADONLY_SPEC_INPUT = r"""
    () => {
      const i = document.getElementById('itemProperties_0_propertyName') || document.querySelector('.ant-select-selection-search-input');
      if (!i) return { ok: false, reason: 'no input' };
      i.removeAttribute('readonly');
      i.removeAttribute('unselectable');
      i.focus();
      return { ok: true };
    }
    """

    _JS_SPEC_TYPE_SELECTED = r"""
    (name) => {
      const area = document.querySelector('[class*="propertyContainer"]');
      if (!area) return { ok: false, reason: 'no area' };
      const sel = area.querySelector('.ant-select-selection-item');
      return { ok: true, selected: sel ? (sel.textContent || '').trim() : '' };
    }
    """

    _JS_FILL_INPUT = r"""
    (id, value) => {
      const i = document.getElementById(id);
      if (!i) return { ok: false, reason: 'no input' };
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(i, value);
      i.dispatchEvent(new Event('input', { bubbles: true }));
      i.dispatchEvent(new Event('change', { bubbles: true }));
      return { ok: true, value: i.value };
    }
    """

    _JS_FILL_SKU_ROW = r"""
    (key, price, stock, index) => {
      const rows = Array.from(document.querySelectorAll('tbody.ant-table-tbody tr.ant-table-row'));
      if (rows.length === 0) return { ok: false, reason: 'no rows', existingRows: [] };
      // 1) data-row-key 精确匹配
      let row = rows.find(r => r.getAttribute('data-row-key') === key) || null;
      // 2) 行文本包含组合（兼容 data-row-key 为「值连写/值+分隔符」的格式）
      if (!row) {
        const variants = [key, key.replace(/-/g, ''), key.replace(/-/g, '/'), key.replace(/-/g, ' '), key.replace(/-/g, ',')];
        row = rows.find(r => {
          const t = (r.textContent || '').replace(/\s+/g, '');
          return variants.some(v => v && t.includes(v));
        }) || null;
      }
      // 3) 按 skus 声明顺序兜底（页面 SKU 行与素材组合同为笛卡尔积顺序）
      if (!row && typeof index === 'number' && index >= 0 && index < rows.length) {
        row = rows[index];
      }
      if (!row) {
        const existing = rows.map(r => r.getAttribute('data-row-key'));
        return { ok: false, reason: 'no row: ' + key, existingRows: existing, rowTexts: rows.map(r => (r.textContent || '').replace(/\s+/g, '').slice(0, 40)) };
      }
      const inputs = Array.from(row.querySelectorAll('input.ant-input'));
      const p = inputs.find(i => i.getAttribute('placeholder') === '0.00');
      const s = inputs.find(i => i.getAttribute('placeholder') === '0');
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      const fire = (el, val) => {
        setter.call(el, val);
        el.dispatchEvent(new Event('input', { bubbles: true }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
        el.dispatchEvent(new Event('blur', { bubbles: true }));
      };
      if (p) fire(p, price);
      if (s) fire(s, stock);
      return { ok: !!(p && s), hasPrice: !!p, hasStock: !!s };
    }
    """

    _PRESET_SPEC_TYPES = {"颜色", "尺码", "容量", "份数", "大小", "高度", "总量"}

    async def _fill_specs_on_page(self, spec_list: list[dict], skus: list[dict], default_price: float):
        """按探测到的发布页 DOM 结构填写规格（预设类型 + 自定义类型均支持）。"""
        # 1. 添加规格类型（最多2组，与素材配置一致）
        for _ in spec_list:
            add_result = await self._eval_js(self._JS_ADD_SPEC_TYPE)
            if not add_result.get("ok"):
                raise Exception(f"添加规格类型失败: {add_result}")
            await asyncio.sleep(0.8)

        # 2. 每组：选类型（预设直接点选；自定义走「输入自定义类型」入口）+ 填值
        for i, spec in enumerate(spec_list):
            type_ok = False
            if spec["name"] in self._PRESET_SPEC_TYPES:
                open_result = await self._eval_js(self._JS_OPEN_SELECT, id=f"itemProperties_{i}_propertyName")
                if not open_result.get("ok"):
                    raise Exception(f"打开规格类型下拉失败: {open_result}")
                await asyncio.sleep(0.8)
                pick_result = await self._eval_js(self._JS_PICK_OPTION, name=spec["name"])
                if not pick_result.get("ok"):
                    raise Exception(f"选择规格类型「{spec['name']}」失败: {pick_result}")
                await asyncio.sleep(0.8)
                type_ok = True
            else:
                type_ok = await self._pick_custom_spec_type(i, spec["name"])
            if not type_ok:
                raise Exception(f"规格类型「{spec['name']}」选择失败")

            for j, value in enumerate(spec["values"]):
                fill_result = await self._eval_js(self._JS_FILL_INPUT, id=f"itemProperties_{i}_propertyValues_{j}_propertyValue", value=value)
                if not fill_result.get("ok"):
                    raise Exception(f"填写规格值「{value}」失败: {fill_result}")
                await asyncio.sleep(0.5)
            await asyncio.sleep(0.8)

        # 3. SKU 表：按组合定位行填价格/库存（先探测表格，不存在则明确跳过避免15s空等）
        table_exists = await self._eval_js("() => { return { ok: !!document.querySelector('tbody.ant-table-tbody tr.ant-table-row') }; }")
        if not table_exists.get("ok"):
            logger.warning("⚠️ 发布页未生成 SKU 表格，跳过 SKU 价格库存填写（规格类型/值已填）")
            return
        await asyncio.sleep(0.5)
        for idx, row_data in enumerate(skus):
            combo = row_data.get("specs") or []
            key = "-".join(str(x) for x in combo)
            if not key:
                continue
            price = row_data.get("price")
            try:
                price_num = float(price)
            except (TypeError, ValueError):
                price_num = None
            # 0/空/非法一律回退商品默认价（含字符串 "0"）
            price_val = price_num if price_num else default_price
            stock = row_data.get("stock")
            try:
                stock_val = int(float(stock)) if stock not in (None, "") else 1
            except (TypeError, ValueError):
                stock_val = 1
            if stock_val < 0:
                stock_val = 1
            fill_row = await self._eval_js(
                self._JS_FILL_SKU_ROW, key=key,
                price=str(price_val), stock=str(stock_val), index=idx,
            )
            if not fill_row.get("ok"):
                logger.warning(f"⚠️ SKU 行「{key}」未找到或输入不全: {fill_row}（发布可能缺少该行价格库存）")
            await asyncio.sleep(0.4)

    async def _pick_custom_spec_type(self, index: int, name: str) -> bool:
        """通过「无合适选项？输入自定义类型」入口输入自定义规格类型名。

        实测 DOM 流程（BitBrowser 真实窗口验证）：
        1. 打开规格类型下拉（真实点击 select）
        2. 真实点击下拉底部的「输入自定义类型」入口（真实鼠标事件才会解除搜索框 readonly）
        3. 点击搜索框聚焦后真实输入类型名 → React 过滤无匹配 → 下拉切换为
           selectDiyInput 输入框 + operationIcon 确认按钮
        4. 往 selectDiyInput 输入类型名 → 点确认图标 → 校验 selection-item 文本
        """
        try:
            # 1. 打开下拉
            select_input = await self.page.query_selector(f"#itemProperties_{index}_propertyName")
            if select_input:
                try:
                    await select_input.click()
                except Exception:
                    pass
            await asyncio.sleep(1.0)

            # 2. 滚动下拉到底 + 点自定义入口（重试：虚拟列表渲染有延迟）
            custom_clicked = False
            for _ in range(10):
                scroll_result = await self._eval_js(
                    """() => {
                      const dd = Array.from(document.querySelectorAll('.ant-select-dropdown')).find(d => d.getBoundingClientRect().height > 0);
                      if (!dd) return { ok: false };
                      const holder = dd.querySelector('.rc-virtual-list-holder');
                      if (holder) holder.scrollTop = holder.scrollHeight;
                      return { ok: true };
                    }"""
                )
                await asyncio.sleep(0.5)
                try:
                    custom = await self.page.query_selector(".ant-select-dropdown .selectItemDiy--lEvRMbGh")
                    if custom is None:
                        custom = await self.page.query_selector(".ant-select-dropdown .selectItem--ADGd7Lt6")
                    if custom is not None:
                        await custom.click()
                        custom_clicked = True
                        break
                except Exception:
                    pass
                await asyncio.sleep(0.5)
            if not custom_clicked:
                logger.warning(f"自定义类型「{name}」未找到自定义入口")
                return False
            await asyncio.sleep(1.0)

            # 3. 聚焦搜索框 + 真实输入类型名（触发过滤 → diy 输入框渲染）
            try:
                await select_input.click()
                await asyncio.sleep(0.4)
                await select_input.fill(name)
            except Exception as exc:
                logger.warning(f"自定义类型「{name}」搜索框输入失败: {exc}")
            await asyncio.sleep(1.2)

            # 4. 等待 selectDiyInput 出现
            diy_input = None
            for _ in range(10):
                try:
                    diy_input = await self.page.query_selector('[class*="selectDiyInput"] input')
                except Exception:
                    diy_input = None
                if diy_input is not None:
                    break
                await asyncio.sleep(0.8)
            if diy_input is None:
                logger.warning(f"自定义类型「{name}」未出现输入框")
                return False
            try:
                await diy_input.fill(name)
                await asyncio.sleep(0.8)
            except Exception as exc:
                logger.warning(f"自定义类型「{name}」diy 输入失败: {exc}")
                return False
            try:
                confirm_icon = await self.page.query_selector(".operationIcon--A7Tydl3O")
                if confirm_icon is not None:
                    await confirm_icon.click()
                else:
                    logger.warning(f"自定义类型「{name}」未找到确认图标")
                    return False
            except Exception as exc:
                logger.warning(f"自定义类型「{name}」确认点击失败: {exc}")
                return False
            await asyncio.sleep(1.2)

            # 5. 校验 selection-item / 规格值输入框
            verify = await self._eval_js(
                """() => {
                  const area = document.querySelector('[class*="propertyContainer"]');
                  const sel = area ? area.querySelector('.ant-select-selection-item') : null;
                  return { selected: sel ? (sel.textContent || '').trim() : '' };
                }"""
            )
            selected = (verify.get("selected") or "").strip()
            if selected == name:
                logger.info(f"✅ 自定义规格类型「{name}」已选中")
                return True
            value_inputs = await self._eval_js(
                """() => {
                  return Array.from(document.querySelectorAll('input[id*="propertyValues"]')).map(x => x.id);
                }"""
            )
            if isinstance(value_inputs, list) and value_inputs:
                logger.info(f"✅ 自定义规格类型「{name}」已生效（规格值输入框出现）")
                return True
            logger.warning(f"⚠️ 自定义规格类型「{name}」未确认选中（当前: {selected or '空'}）")
            return False
        except Exception as exc:
            logger.warning(f"⚠️ 自定义规格类型「{name}」处理异常: {exc}")
            return False

    async def _fill_price(self, item_data: dict):
        """填写售价和原价（按原项目流程）"""
        logger.info("\n[步骤8] 💰 输入价格...")

        price = item_data.get("price", 0)
        logger.info(f"价格: {price}")

        price_selectors = [
            'input[placeholder*="价格"]',
            'input[placeholder*="售价"]',
            'input[placeholder*="多少钱"]',
            '.price input',
            '[class*="price"] input',
        ]

        price_input = None
        for selector in price_selectors:
            try:
                price_input = await self.page.wait_for_selector(selector, timeout=3000)
                if price_input:
                    logger.info(f"✅ 找到价格输入框: {selector}")
                    break
            except Exception:
                continue

        if price_input:
            await price_input.fill(str(price))
            logger.info("✅ 价格已输入")
        else:
            logger.warning("⚠️ 未找到价格输入框")

        logger.info("\n[步骤9] 💰 输入原价（可选）...")

        original_price = item_data.get("original_price", 0)
        if original_price and float(original_price) > 0:
            logger.info(f"原价: {original_price}")

            original_price_selectors = [
                'input[placeholder*="原价"]',
                'input[placeholder*="划线价"]',
                '.original-price input',
                '[class*="original-price"] input',
            ]

            original_price_input = None
            for selector in original_price_selectors:
                try:
                    original_price_input = await self.page.wait_for_selector(selector, timeout=3000)
                    if original_price_input:
                        logger.info(f"✅ 找到原价输入框: {selector}")
                        break
                except Exception:
                    continue

            if original_price_input:
                await original_price_input.fill(str(original_price))
                logger.info("✅ 原价已输入")
            else:
                logger.info("ℹ️ 未找到原价输入框，跳过（原价是可选的）")
        else:
            logger.info("ℹ️ 未设置原价，跳过")

    async def _set_ship_time(self):
        """选择发货时间（服务分区内的发货承诺卡片：24/48小时发货）。

        实测 DOM：div.card--lVTrR9wj 卡片内 div.title--Qjo0qOED 为「XX小时发货」。
        默认选择「48小时发货」（承诺更宽松）；找不到卡片则跳过（非阻断）。
        """
        try:
            cards = await self.page.query_selector_all('[class*="card--"]')
            target_title = None
            fallback_card = None
            for card in cards:
                try:
                    if not await card.is_visible():
                        continue
                    text = re.sub(r"\s+", " ", (await card.inner_text()).strip())
                    if "48小时发货" in text:
                        target_title = card
                        break
                    if "24小时发货" in text and fallback_card is None:
                        fallback_card = card
                except Exception:
                    continue
            chosen = target_title or fallback_card
            if chosen is None:
                logger.info("ℹ️ 未找到发货时间卡片，跳过（使用页面默认值）")
                return
            await chosen.click()
            await asyncio.sleep(1)
            logger.info("✅ 已选择发货时间卡片")
        except Exception as exc:
            logger.warning(f"⚠️ 发货时间选择失败（非阻断）: {exc}")

    async def _set_free_shipping(self):
        """设置发货方式为包邮（按原项目流程）"""
        logger.info("\n[步骤12] 🚚 设置发货方式为包邮...")

        free_shipping_selectors = [
            'button:has-text("包邮")',
            'div:has-text("包邮")',
            '[class*="free-shipping"]',
            '[class*="包邮"]',
        ]

        free_shipping_btn = None
        for selector in free_shipping_selectors:
            try:
                free_shipping_btn = await self.page.query_selector(selector)
                if free_shipping_btn:
                    logger.info(f"✅ 找到包邮按钮: {selector}")
                    break
            except Exception:
                continue

        if free_shipping_btn:
            await free_shipping_btn.click()
            logger.info("✅ 已选择包邮")
        else:
            logger.warning("⚠️ 未找到包邮按钮")

    async def _click_publish_button(self, result: dict):
        """点击发布按钮并等待发布结果（按原项目流程）"""
        logger.info("\n[步骤14] 🎯 点击发布按钮...")

        page_text_before_publish = await self.page.evaluate("() => document.body.innerText")
        if "网页版暂不支持发布此分类" in page_text_before_publish:
            result["success"] = False
            result["message"] = "当前分类不支持网页发布"
            result["failure_reason"] = "unsupported_category"
            return

        publish_selectors = [
            '.publish-button--KBpTVopQ',
            'button.publish-button--KBpTVopQ',
            'button:has-text("发布")',
            'button:has-text("立即发布")',
            'button.publish-btn',
            '.publish-btn button',
            'button[type="submit"]',
        ]

        publish_btn = None
        publish_btn_selector = None
        for selector in publish_selectors:
            try:
                publish_btn = await self.page.wait_for_selector(selector, timeout=5000)
                if publish_btn:
                    if await publish_btn.is_visible() and await publish_btn.is_enabled():
                        publish_btn_selector = selector
                        logger.info(f"✅ 找到发布按钮: {selector}")
                        break
            except Exception:
                continue

        if publish_btn:
            try:
                await self.page.screenshot(full_page=True, timeout=5000)
            except Exception as exc:
                logger.warning(f"发布前截图失败，不影响点击发布: {exc}")

            await asyncio.sleep(2)

            logger.info("🚀 点击发布按钮...")
            publish_target = self.page.locator(publish_btn_selector).first if publish_btn_selector else None
            if publish_target is None:
                raise Exception("未找到可用的发布按钮定位器")
            await publish_target.click(timeout=5000)

            logger.info("\n[步骤15] ⏳ 等待发布完成...")
            # 在原来的等待时段内读取提示，避免短暂提示消失后漏掉换类目。
            for _ in range(16):
                await asyncio.sleep(0.5)
                try:
                    page_text = await self.page.evaluate("() => document.body.innerText")
                except Exception as exc:
                    if "Execution context was destroyed" in str(exc) or "Cannot find context" in str(exc):
                        continue
                    raise
                if "网页版暂不支持发布此分类" in page_text:
                    result["success"] = False
                    result["message"] = "当前分类不支持网页发布"
                    result["failure_reason"] = "unsupported_category"
                    return

            try:
                screenshot_after = await self.page.screenshot(full_page=True, timeout=5000)
                result["screenshot"] = base64.b64encode(screenshot_after).decode()
            except Exception as exc:
                logger.warning(f"发布后截图失败，继续根据页面结果判断: {exc}")

            current_url = self.page.url
            logger.info(f"当前页面URL: {current_url}")

            page_text = await self.page.evaluate('() => document.body.innerText')
            is_item_page = '/item/' in current_url or 'id=' in current_url

            if "网页版暂不支持发布此分类" in page_text:
                result["success"] = False
                result["message"] = "当前分类不支持网页发布"
                result["failure_reason"] = "unsupported_category"
                return

            if is_item_page:
                result["success"] = True
                result["message"] = '商品发布成功（已跳转到商品详情页）'
                result["item_url"] = current_url

                item_id_match = re.search(r'id=(\d+)', current_url)
                if item_id_match:
                    result["item_id"] = item_id_match.group(1)

                logger.info("✅✅✅ 商品发布成功！")
                logger.info("✅ 已跳转到商品详情页")
                logger.info(f"✅ 商品链接: {current_url}")

                has_manage_buttons = '下架' in page_text and '删除' in page_text
                if has_manage_buttons:
                    logger.info("✅ 已找到下架和删除按钮，确认发布成功")
                    result["success_flag"] = 'detected_manage_buttons'
                else:
                    logger.info("⚠️ 未找到下架和删除按钮，但URL已跳转到商品详情页")
                    result["success_flag"] = 'url_jumped'

                return

            if '发布成功' in page_text or '已发布' in page_text:
                result["success"] = True
                result["message"] = '商品发布成功（页面显示成功提示）'
                logger.info("✅✅✅ 商品发布成功（页面显示成功提示）")
                return

            if '成功' in page_text and ('发布' in page_text or '上架' in page_text):
                result["success"] = True
                result["message"] = '商品发布成功（检测到成功提示）'
                logger.info("✅✅✅ 商品发布成功（检测到成功提示）")
                return

            if await self._mark_manual_captcha_required(result):
                return

            if '发布失败' in page_text or '失败' in page_text or '错误' in page_text:
                result["success"] = False
                result["message"] = '商品发布失败，页面显示错误提示'
                result["failure_reason"] = 'error_message_detected'
                logger.error("❌ 商品发布失败，页面显示错误提示")

            elif '发闲置' in current_url or 'publish' in current_url:
                result["success"] = False
                result["message"] = '可能发布失败（页面未跳转，仍停留在发布页）'
                result["failure_reason"] = 'page_not_redirected'
                logger.warning("⚠️ 可能发布失败")
                logger.warning("⚠️ 页面未跳转，仍停留在发布页")
                logger.warning(f"⚠️ 当前URL: {current_url}")
                logger.warning("⚠️ 可能原因：宝贝所在地未设置、内容触发审核、账号风控等")

            else:
                result["success"] = False
                result["message"] = '无法确认发布状态'
                result["failure_reason"] = 'unknown'
                logger.warning("⚠️ 无法确认发布状态")
                logger.warning(f"⚠️ 当前URL: {current_url}")
                logger.warning(f"⚠️ 页面文本: {page_text[:200]}")
                logger.warning("⚠️ 可能原因：宝贝所在地未设置、内容触发审核、账号风控等")

        else:
            result["message"] = '未找到发布按钮'
            logger.error("❌ 未找到发布按钮")

    async def _wait_for_manual_publish(self, result: dict, item_data: dict) -> None:
        """保留当前表单并等待人工结果，成功后回到原有记录和商品同步链路。"""
        self._preserve_page_on_close = True
        result["success"] = False
        result["manual_publish_required"] = True
        result["message"] = "三个兜底分类均不可用，已停止自动提交，请在当前窗口手动发布"
        logger.warning(result["message"])
        await self.page.bring_to_front()
        await self.page.evaluate("""() => {
            let notice = document.getElementById('xianyu-manual-publish-notice');
            if (!notice) {
                notice = document.createElement('div');
                notice.id = 'xianyu-manual-publish-notice';
                notice.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483647;padding:12px;background:#fff3cd;color:#664d03;text-align:center;pointer-events:none';
                document.body.appendChild(notice);
            }
            notice.textContent = '自动切换分类未成功，请手动完成发布。成功后请停留在商品详情页，软件会自动记录；关闭本页可取消等待。';
        }""")
        expected_title = re.sub(r"\s+", "", str(item_data.get("title") or ""))
        while True:
            closed = self.page.is_closed()
            if inspect.isawaitable(closed):
                closed = await closed
            if closed:
                result["message"] = "人工发布窗口已关闭，未确认发布成功"
                result["failure_reason"] = "manual_publish_cancelled"
                return
            try:
                current_url = self.page.url
                parts = urlsplit(current_url)
                item_id = ""
                if parts.hostname in {"www.goofish.com", "goofish.com"}:
                    if parts.path == "/item":
                        item_id = parse_qs(parts.query).get("id", [""])[0]
                    elif re.fullmatch(r"/item/\d+", parts.path):
                        item_id = parts.path.rsplit("/", 1)[-1]
                page_text = await self.page.evaluate("() => document.body.innerText")
                # 必须是商品详情页且有本账号的管理入口，不能把发布页的提示或任意 id 当成功。
                title_matches = expected_title and expected_title in re.sub(r"\s+", "", page_text)
                if item_id.isdigit() and title_matches and "下架" in page_text and "删除" in page_text:
                    result.update(success=True, message="人工发布成功", item_id=item_id,
                                  item_url=current_url, success_flag="manual_publish")
                    result.pop("failure_reason", None)
                    result.pop("manual_publish_required", None)
                    self._preserve_page_on_close = False
                    logger.info(f"人工发布成功，继续记录并同步商品: {item_id}")
                    return
            except Exception as exc:
                # 导航切换时页面上下文可能暂时销毁，保留窗口继续观察。
                logger.warning(f"等待人工发布结果时暂未读取到页面: {exc}")
            await asyncio.sleep(2)

    async def close_only_browser(self):
        """只关闭浏览器，不停止playwright"""
        try:
            if self._bitbrowser_session:
                page = self.page
                self.page = None
                if page and not self._preserve_page_on_close:
                    try:
                        await page.close()
                    except Exception as exc:
                        logger.debug(f"关闭 BitBrowser 发布页失败，继续断开 CDP: {exc}")
                await self._bitbrowser_session.detach_async()
                self._bitbrowser_session = None
                self.context = None
                self.browser = None
                if self._preserve_page_on_close:
                    logger.info("✅ 已断开 BitBrowser CDP，页面保留供人工处理")
                else:
                    logger.info("✅ 已关闭本次发布页并断开 BitBrowser CDP")
            else:
                page = self.page
                self.page = None
                if page:
                    try:
                        await page.close()
                    except Exception as exc:
                        logger.debug(f"关闭本地发布页失败，继续清理浏览器: {exc}")
                if self.context:
                    await self.context.close()
                    self.context = None
                    if self.browser:
                        await self.browser.close()
                        self.browser = None
            logger.info("✅ 浏览器已关闭（保持playwright运行）")
        except Exception as e:
            logger.error(f"关闭浏览器时出错: {e}")
        finally:
            self.is_initialized = False
            self.current_cookie = None
            self.current_profile_key = None
            self._preserve_page_on_close = False
            self._cleanup_temp_images()
            await self._release_browser_lock()

    async def close(self):
        """关闭浏览器和playwright"""
        try:
            if self._bitbrowser_session:
                page = self.page
                self.page = None
                if page and not self._preserve_page_on_close:
                    try:
                        await page.close()
                    except Exception as exc:
                        logger.debug(f"关闭 BitBrowser 发布页失败，继续断开 CDP: {exc}")
                await self._bitbrowser_session.detach_async()
                self._bitbrowser_session = None
                self.context = None
                self.browser = None
                if self._preserve_page_on_close:
                    logger.info("✅ 已断开 BitBrowser CDP，页面保留供人工处理")
                else:
                    logger.info("✅ 已关闭本次发布页并断开 BitBrowser CDP")
            else:
                page = self.page
                self.page = None
                if page:
                    try:
                        await page.close()
                    except Exception as exc:
                        logger.debug(f"关闭本地发布页失败，继续清理浏览器: {exc}")
                if self.context:
                    await self.context.close()
                    if self.browser:
                        await self.browser.close()
            if self.playwright:
                await self.playwright.stop()
            self.is_initialized = False
            self.current_cookie = None
            self.current_profile_key = None
            self._preserve_page_on_close = False
            logger.info("✅ 发布器已关闭")
        except Exception as e:
            logger.error(f"关闭浏览器时出错: {e}")
        finally:
            self._cleanup_temp_images()
            await self._release_browser_lock()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()
