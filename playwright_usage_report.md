# Playwright API 精确调用清单调研报告（9 个文件，为 DrissionPage 兼容层设计）

以下行号均以实际文件内容为准，全部经通读 + grep 交叉校验。目标文件之外的支撑文件（`common/utils/bitbrowser_client.py`、`common/services/captcha/playwright_touch.py`、`common/services/captcha/concurrency.py`、`common/utils/local_client_paths.py`、`common/db/local_sqlite.py`、`launcher/service_manager.py`）只作为契约说明引用，它们不在被分析范围但兼容层必须依赖。

---

## 〇、跨文件总览（先读这段）

### 1. Playwright 导入风格三态
| 风格 | 文件 | 说明 |
|---|---|---|
| sync + try/except + `PLAYWRIGHT_AVAILABLE` | cookies_refresh_service.py(L29-34)、cookie_renew_browser_service.py(L42-47)、slider_stealth.py(L39-55，额外含 patchright)、xianyu_slider_stealth.py(L18-24)、slider_elements.py(L14-21)、verification_checker.py(L21-28) | ImportError 时置 `XXX = None` 或 `Page=Any`，运行前检查 AVAILABLE |
| async + try/except + `PLAYWRIGHT_AVAILABLE` | backend-web/app/services/search/browser.py(L34-42) | 同上有兜底 Any |
| async 硬依赖（无 try/except） | xianyu_publisher.py(L24) | `from playwright.async_api import Browser, BrowserContext, Page, async_playwright`，模块顶层裸导入 |
| 函数内导入 | cookies.py(L192-193) | 在 `_run_bitbrowser_cookie_login()` 函数体内 `from playwright.async_api import async_playwright`，无 AVAILABLE 标志 |

### 2. BitBrowser 会话契约（所有文件共用同一通道）
- 全部经由 `common/utils/bitbrowser_client.py` 的 `connect_sync(playwright, profile_key)` / `connect_async(playwright, profile_key)`，**传入已 start 的 playwright 对象 + profile_key 字符串**；返回 `BitBrowserSession{api, profile_id, browser, context}` 或 **None**（未启用/未安装/连接失败且非强制时）。
- 内部实现（bitbrowser_client.py L371/L399）：`playwright.chromium.connect_over_cdp(ws)` → `browser.contexts[0]`。**兼容层必须提供 `chromium.connect_over_cdp(ws)` 并让返回对象的 `contexts[0]`、`browser.close()` 可用**。
- 会话关闭：sync 用 `bitbrowser_session.disconnect_sync()`（内部 = `browser.close()` + 调 BitBrowser API 关 profile）；async 用 `disconnect_async()`；**xianyu_publisher.py 用 `detach_async()`（只断开 CDP 客户端、保留 BitBrowser profile 窗口不关）**。
- profile_key 取值：`f"account:{account_id}"`（cookies_refresh L145、cookie_renew L445、slider_stealth L401-404、real_mouse L513-516）；`f"auto-cookie:{owner_id}"`（cookies.py L198）；普通字符串 `profile_key`（browser.py L122 "search"、xianyu_publisher L136 由 `_build_profile_key` 生成）。

### 3. 线程 / 事件循环模型（E 部分核心结论）
- **sync 风格文件全部跑在「浏览器任务专用线程池」**（`common/services/captcha/concurrency.py::run_browser_task` L545-553 → `ThreadPoolExecutor(thread_name_prefix="browser-task")`，L518-542）。`cookies_refresh_service.py L252`、`cookie_renew_browser_service.py L186-188` 都是 `await run_browser_task(self._sync_..., ...)`；`slider_stealth.py::run_slider_verification` 支持 ProcessPoolExecutor 独立进程（L1623-1666）；`real_mouse_slider.py` 有**专用单线程池** `ThreadPoolExecutor(max_workers=1, thread_name_prefix="real-mouse")`（L1355-1358），并用 `threading._register_atexit`（L1401-1406）在退出时于所属线程关浏览器。
- **sync Playwright 对象绑定创建线程**：slider_stealth.py L691-724 的注释明确说明跨线程调用会抛 "cannot switch to a different thread"；超时用 `threading.Timer` 在别的线程**只做 OS 级强杀进程**（`_kill_browser_processes` L1383-1424，WMI/pkill 按 `--user-data-dir` 匹配），绝不跨线程 close。
- Windows 上 sync 线程内都先设 `asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())`：cookies_refresh L126-130、cookie_renew L406-412、slider_stealth L281-291。
- **async 风格文件跑在 asyncio 事件循环**（backend-web FastAPI）：browser.py L20-32 模块级修 Docker 事件循环策略（DefaultEventLoopPolicy / SelectorEventLoop）；xianyu_publisher.py 全部 `await`；cookies.py L671 用 `asyncio.create_task(_run_bitbrowser_cookie_login(...))` 后台执行。

### 4. 回退路径总览（D 部分）
- 所有文件先 `connect_sync/connect_async`，**返回 None 或抛 BitBrowserError（仅 BITBROWSER_REQUIRED 时抛）就走本地 Playwright 回退**。9 个文件内**没有任何文件直接读 `BITBROWSER_REQUIRED`/`BITBROWSER_ENABLED`/`LOCAL_CLIENT_MODE`**——这些判断全部封装在 bitbrowser_client.py：
  - `_enabled()`（L337-343）：`BITBROWSER_ENABLED` 环境变量（0/false/off/no 关，1/true/on/yes 开，默认 "auto"）；auto 时回落到 `is_explicit_local_client_mode()`。
  - `_required()`（L346-347）：`BITBROWSER_REQUIRED` ∈ {1,true,on,yes} 时连接失败直接 raise。
  - `is_explicit_local_client_mode()`（local_client_paths.py L8-10）= `LOCAL_CLIENT_MODE == "true"`。
  - **"local_sqlite 强制比特主线"**：`common/db/local_sqlite.py L190-210::ensure_local_client_browser_settings()`（本地客户端强制使用 BitBrowser 浏览器主线，写系统设置覆盖项）；启动侧 `launcher/service_manager.py L254-270::_build_common_env` 在本地客户端模式统一设置 `LOCAL_CLIENT_MODE=true`、`LOCAL_SQLITE_PATH=...`、`BITBROWSER_ENABLED=true`、`BITBROWSER_REQUIRED=true`。
- 回退时用的启动方式分两种：**普通 launch + new_context**（cookies_refresh L154-160、xianyu_publisher L142-153）与 **launch_persistent_context**（cookie_renew L458、browser.py L128、slider_stealth L414、real_mouse L521）。

### 5. 兼容层必须覆盖的 API 面（按对象汇总）
- **playwright 对象**：`chromium.launch(**kwargs)`、`chromium.launch_persistent_context(user_data_dir, timeout=..., **kwargs)`、`chromium.connect_over_cdp(ws)`（BitBrowser 用）、`stop()`。
- **browser**：`new_context(...)`、`close()`、`contexts`（列表属性）。
- **context**：`new_page()`、`pages`（列表属性）、`clear_cookies()`、`add_cookies(list)`、`cookies()`、`add_init_script(js)`、`close()`、`new_cdp_session(page)`、`on("response", cb)`。
- **page**：`goto(url, wait_until="domcontentloaded"|默认, timeout=...)`、`reload(wait_until=..., timeout=...)`、`url`、`title()`、`content()`、`evaluate(js字符串)`（**全部为无参 JS 表达式/箭头函数字符串，从未使用函数+参数列表形式**）、`query_selector(sel)`、`query_selector_all(sel)`、`wait_for_selector(sel, timeout=...)`、`wait_for_function(js, timeout=...)`、`wait_for_load_state("networkidle"/"domcontentloaded", timeout=...)`、`wait_for_timeout(ms)`、`locator(sel)`（仅 .count()/.first/.first.text_content()/.first.click(timeout=...)）、`fill(sel, value)`、`click(sel)`、`screenshot(full_page=bool)`、`set_input_files(path)`、`add_init_script(js)`、`set_default_timeout(ms)`、`set_default_navigation_timeout(ms)`、`text_content("body")`、`frames`（列表）、`on("response", cb)`、`close()`、`keyboard.press(key)`、`mouse.move(x,y,steps=...)`、`mouse.down()`、`mouse.up()`、`mouse.wheel(dx,dy)`、`bring_to_front()`、`is_closed()`、`new_cdp_session(page)`、`frame_element()`、`reload(...)`。
- **frame（page 与 iframe frame 同接口）**：`query_selector`、`query_selector_all`、`wait_for_selector(sel, timeout=...)`、`wait_for_load_state(state, timeout=...)`、`evaluate(js)`、`content()`、`url`、`frame_element()`、`frames`。
- **element_handle**：`click()`（仅 xianyu_publisher L1696 用 `click(timeout=5000)`，**其余全部无参数 click**）、`fill(value)`、`type(value, delay=ms)`、`press(key)`、`is_visible()`、`is_enabled()`、`inner_text()`、`text_content()`、`bounding_box()`、`get_attribute(name)`、`evaluate(js)`、`set_input_files(path)`、`screenshot()`、`query_selector(sel)`、`query_selector_all(sel)`。
- **cdp_session**：`send(method, params?)`、`detach()`。方法面：`Network.clearBrowserCache`、`Storage.clearDataForOrigin`、`Emulation.setUserAgentOverride`、`Input.dispatchTouchEvent`（touchStart/touchMove/touchEnd）、`Browser.getWindowForTarget`、`Browser.setWindowBounds`。
- **事件**：`page.on("response", handler)`（slider_stealth L499、browser.py L253）、`context.on("response", handler)`（real_mouse L548）。**无 dialog/popup 监听**。

---

## 一、websocket/app/services/xianyu/cookies_refresh_service.py（255 行）

**A. 导入**：L29-34 模块级 try/except：`from playwright.sync_api import sync_playwright`；成功 `PLAYWRIGHT_AVAILABLE=True`，失败 `sync_playwright=None; PLAYWRIGHT_AVAILABLE=False`。L26 `from common.utils.bitbrowser_client import connect_sync`（无保护）。

**B. 对象创建**：`_sync_refresh_account_cookies()`（L99-237，线程函数）内：L134 `playwright = sync_playwright().start()`；L235 finally `playwright.stop()`。L145-148 `bitbrowser_session = connect_sync(playwright, f"account:{account.account_id}")`；成功则 L150 `browser = bitbrowser_session.browser`、L151 `context = bitbrowser_session.context`；失败（None）则 L154 `browser = playwright.chromium.launch(**launch_kwargs)` + L155-160 `context = browser.new_context(...)`。

**C. 调用清单**：
- L134 | playwright | `sync_playwright().start()` | 启动 sync Playwright
- L137-143 | launch_kwargs | `{"headless": True, "args": self.BROWSER_ARGS}`；`get_chromium_executable_path()` 非空则加 `"executable_path"` | launch 参数
- L145 | — | `connect_sync(playwright, f"account:{account.account_id}")` | 连接 BitBrowser 专用窗口
- L150/L151 | browser/context | `bitbrowser_session.browser` / `bitbrowser_session.context` | 取会话对象
- L154 | browser | `playwright.chromium.launch(**launch_kwargs)` | 回退启动
- L155-160 | context | `browser.new_context(viewport={"width":1280,"height":720}, user_agent=self.USER_AGENT, locale="zh-CN", timezone_id="Asia/Shanghai")` | 建上下文
- L161 | page | `context.new_page()` | 建页
- L162-168 | page | `page.add_init_script("""Object.defineProperty(navigator,'webdriver',{get:()=>undefined});...""")` | 反检测注入
- L170 | context | `context.clear_cookies()` | 清 Cookie
- L171 | context | `context.add_cookies(cookie_payloads)` | 注入 Cookie；payload 结构 `{"name","value","domain",".goofish.com"/".taobao.com"/".alipay.com","path":"/"}`（L89-96）
- L172 | page | `page.goto(self.TARGET_URL, wait_until="domcontentloaded", timeout=60000)` | 导航（wait_until=domcontentloaded）
- L173/L177 | page | `page.wait_for_timeout(2000)` | 等待
- L176 | page | `page.reload(wait_until="domcontentloaded", timeout=60000)` | 循环 3 次刷新
- L179-180 | modal_locator | `page.locator(".ant-modal-body")` → `.count()` | 判断是否弹窗
- L184 | modal_locator.first | `modal_locator.first.text_content() or ""` | 取弹窗文本（try/except 包裹）
- L192 | context | `context.cookies()`（无参）→ `normalize_browser_cookie_snapshot(...)` | 全量取 Cookie
- L215 | page | `page.close()` | finally 清理
- L220 | bitbrowser_session | `bitbrowser_session.disconnect_sync()` | 关 BitBrowser（finally，优先于 context）
- L225 | context | `context.close()` | elif 分支关上下文
- L230 | browser | `browser.close()` | `if browser and not bitbrowser_session`
- L235 | playwright | `playwright.stop()` | 停止

**D. 回退**：`chromium.launch(headless=True, args=[--disable-blink-features=AutomationControlled, --disable-dev-shm-usage, --no-sandbox, --disable-setuid-sandbox, --lang=zh-CN], executable_path 可选)`。无本文件内 BitBrowser 强制判断。

**E. 特性**：sync API；经 `run_browser_task`（L252）跑在浏览器专用线程池；`asyncio.set_event_loop_policy(WindowsProactorEventLoopPolicy())`（L128）；使用 locator + count/first/text_content；wait_for_timeout 替代 time.sleep；无 evaluate/mouse/keyboard/on()。

---

## 二、common/services/cookie_renew_browser_service.py（856 行）

**A. 导入**：L42-47 模块级 try/except `from playwright.sync_api import sync_playwright`，`PLAYWRIGHT_AVAILABLE` 标志同文件一。L39 `from common.utils.bitbrowser_client import connect_sync`。

**B. 对象创建**：`_sync_browser_renew()`（L354-646，线程函数）：L422 `playwright = sync_playwright().start()`；L628 finally `playwright.stop()`。L445 `bitbrowser_session = connect_sync(playwright, f"account:{pure_user_id}")`；成功 L447 `context = bitbrowser_session.context`（**只用 context，不用 session.browser**）；失败走 L458-462 `context = playwright.chromium.launch_persistent_context(user_data_dir, timeout=_BROWSER_TIMEOUT_MS, **launch_kwargs)`（最多 2 次重试，L456-473）。

**C. 调用清单**：
- L425-436 | launch_kwargs | `{"headless": False, "args": self.BROWSER_ARGS, "viewport": {"width":1280,"height":720}, "user_agent": Chrome/146..., "locale":"zh-CN", "timezone_id":"Asia/Shanghai"}` | 持久化上下文参数
- L438-439 | — | `os.environ.get("BROWSER_HEADLESS","").lower()=="true"` → `launch_kwargs["headless"]=True` | Docker 强制无头
- L441-443 | — | `get_chromium_executable_path()` → `launch_kwargs["executable_path"]` | 可执行文件
- L445 | — | `connect_sync(playwright, f"account:{pure_user_id}")` | BitBrowser 连接
- L447 | context | `bitbrowser_session.context` | 取会话上下文
- L451/L472 | — | `_clean_singleton_lock_files(user_data_dir, log_prefix)` | 清 Chrome Singleton 锁文件（launch 前/失败后）
- L458-462 | context | `playwright.chromium.launch_persistent_context(user_data_dir, timeout=30000, **launch_kwargs)` | 持久化启动（2 次尝试，失败 time.sleep(1) 后重试）
- L479-489 | context | `context.add_init_script("""...webdriver/languages/window.chrome...""")` | 上下文级反检测（新页面生效）
- L492 | page | `context.pages[0] if context.pages else context.new_page()` | 复用持久化上下文已有空白页
- L495 | context | `context.clear_cookies()` | 清 Cookie
- L496 | context | `context.add_cookies(cookie_payloads)` | 注入；payload 结构同文件一（L838-845）
- L503-507 | page | `page.goto(_TARGET_URL, wait_until="domcontentloaded", timeout=30000)` | 导航
- L511/L523 | — | `time.sleep(...)` | 页面等待（此处用 time.sleep 非 playwright）
- L538 | context | `browser_cookies = context.cookies()` | 全量取 Cookie；L551-555 解析 `cookie.get("name"/"value")` 合并回原串
- L613 | page | `page.close()` | finally
- L618 | bitbrowser_session | `bitbrowser_session.disconnect_sync()` | finally
- L623 | context | `context.close()` | elif
- L628 | playwright | `playwright.stop()` | finally

`_check_already_logged_in`（L648-703）：L685 `element = page.query_selector(selector)`；L686 `element.is_visible()`；L696 `body_text = page.text_content("body") or ""`（页面级 text_content）。

`_find_and_click_quick_enter`（L705-753）：L724 `iframes = page.query_selector_all("iframe")`；L729 `frame = iframe.content_frame()`；L735-737 `frame.wait_for_load_state("domcontentloaded", timeout=5000)`。

`_try_click_quick_enter_in_frame`（L755-813）：L784 `element = frame.query_selector(selector)`；L785 `element.is_visible()`；L789 `element.click()`（无参）；L797 `buttons = frame.query_selector_all("button")`；L800 `text = btn.text_content() or ""`；L801 `btn.is_visible()`；L805 `btn.click()`。

**D. 回退**：`launch_persistent_context(user_data_dir, timeout=30000, headless=False, args=[11 项 BROWSER_ARGS], viewport, user_agent, locale, timezone_id, executable_path 可选)`；`BROWSER_HEADLESS=true` 强制无头。

**E. 特性**：sync；run_browser_task 专用线程池（L186-188）；持久化上下文模式（无独立 browser 对象）；账号级互斥锁 + 全局槽位（`account_browser_lock_manager.acquire/release`、`concurrency_manager.wait_for_slot/unregister_instance`，L375/395/635/643）；`frame.content_frame()` + `frame.wait_for_load_state`；无 locator/evaluate/mouse/on()；**时间等待全部用 time.sleep**。

---

## 三、backend-web/app/services/search/browser.py（253 行）

**A. 导入**：L34-42 模块级 try/except `from playwright.async_api import async_playwright, Page, BrowserContext, Browser`；失败时 `PLAYWRIGHT_AVAILABLE=False; Page=BrowserContext=Browser=Any`。L16 `from common.utils.bitbrowser_client import connect_async`。

**B. 对象创建**：`BrowserManager` 类。L96 `self.playwright = await async_playwright().start()`；L166 `await self.playwright.stop()`（close_browser）。L122 `self._bitbrowser_session = await connect_async(self.playwright, profile_key)`；成功 L124-125 `self.browser = self._bitbrowser_session.browser; self.context = self._bitbrowser_session.context`；失败 L128-131 `self.context = await self.playwright.chromium.launch_persistent_context(self._user_data_dir, **launch_kwargs)` + `self.browser = self.context.browser`（持久化上下文回退也取 browser）。

**C. 调用清单**：
- L113-119 | launch_kwargs | `{"headless": headless, "args": browser_args, "user_agent": Chrome/120..., "viewport": {"width":1280,"height":720}, "locale":"zh-CN"}`；L120-121 加 `executable_path` | 持久化参数
- L122 | — | `await connect_async(self.playwright, profile_key)` | BitBrowser（profile_key 默认 "search"）
- L124-125 | browser/context | `self._bitbrowser_session.browser` / `.context` | 取会话
- L128-131 | context/browser | `await self.playwright.chromium.launch_persistent_context(self._user_data_dir, **launch_kwargs)`；`self.browser = self.context.browser` | 回退持久化启动
- L135 | page | `await self.context.new_page()` | 建页
- L150 | page | `await self.page.close()` | 关页
- L154 | bitbrowser_session | `await self._bitbrowser_session.disconnect_async()` | 关 BitBrowser
- L159 | context | `await self.context.close()` | elif
- L166 | playwright | `await self.playwright.stop()` | 停止
- L192 | context | `await self.context.clear_cookies()` | 清 Cookie
- L193 | context | `await self.context.add_cookies(cookies)`；结构 `{"name","value","domain":".goofish.com","path":"/"}`（L185-190） | 注入 Cookie
- L207 | page | `await self.page.goto(url, timeout=timeout)` | **无 wait_until（默认 load）**
- L217 | page | `await self.page.wait_for_load_state("networkidle", timeout=timeout)` | 等网络空闲
- L225 | page | `await self.page.fill(selector, value)` | 填输入
- L238 | page | `await self.page.click(selector)` | 点击
- L248 | page.keyboard | `await self.page.keyboard.press(key)` | 按键
- L253 | page | `self.page.on("response", callback)` | 注册响应监听（回调外部传入）

**D. 回退**：L89-92 `BROWSER_HEADLESS=true` 强制无头；L106-107 `DOCKER_ENV=='true'` 时扩展 `--disable-gpu`；launch_persistent_context 不显式传 timeout（默认 30s）；user_data_dir = `get_browser_profile_root()/"search_cache_{sha256(profile_key)[:16]}"`（L99-100）。

**E. 特性**：async API；运行在 asyncio（backend-web）；模块级 Docker 事件循环修复（L20-32）；`page.on("response")`；keyboard.press；无 evaluate/locator/mouse。

---

## 四、backend-web/app/services/xianyu_publisher.py（1838 行）★ 调用量最大的文件

**A. 导入**：L24 模块级**裸导入**（无 try/except）：`from playwright.async_api import Browser, BrowserContext, Page, async_playwright`。L26 `from common.utils.bitbrowser_client import connect_async`。

**B. 对象创建**：`XianyuPublisher` 类。L113 `self.playwright = await async_playwright().start()`；L109（force_reinit 时）与 L1824（close 时）`await self.playwright.stop()`。L136 `self._bitbrowser_session = await connect_async(self.playwright, profile_key)`；成功 L138-139 `self.browser/self.context = session.browser/session.context`；失败 L142 `self.browser = await self.playwright.chromium.launch(**launch_kwargs)` + L143-153 `self.context = await self.browser.new_context(...)`。**关闭语义特殊**：`close_only_browser()`（L1777-1804）与 `close()`（L1806-1832）对 BitBrowser 会话用 `detach_async()`（保留 Profile 窗口），对本地浏览器用 `page.close()/context.close()/browser.close()`。

**C. 调用清单**（按对象/流程）：
- L128-132 | launch_kwargs | `{"headless": headless, "args": browser_args(8 项), "ignore_default_args": ["--enable-automation"]}`；L133-134 加 `executable_path` | launch 参数
- L136 | — | `await connect_async(self.playwright, profile_key)` | BitBrowser（profile_key = `f"account:{account_id}"` 或 `f"account-cookie:{digest}"`，L55-61）
- L142 | browser | `await self.playwright.chromium.launch(**launch_kwargs)` | 回退
- L143-153 | context | `await self.browser.new_context(viewport={"width":1920,"height":1080}, user_agent=Chrome/120, permissions=["geolocation","notifications"], java_script_enabled=True, locale="zh-CN", timezone_id="Asia/Shanghai")` | 上下文
- L155 | page | `await self.context.new_page()` | 建页
- L158-163 | page | `await self.page.add_init_script("""webdriver/plugins/languages/window.chrome""")` | 反检测
- L165-166 / L212-213 | page | `self.page.set_default_timeout(30000)`、`set_default_navigation_timeout(60000)` | 默认超时
- L181 | context | `await self.context.clear_cookies()` | 清 Cookie
- L189-199 | context | `await self.context.add_cookies(cookie_list)`；**每项含 name/value/domain/path/httpOnly=True/secure=True/sameSite="Lax"**（3 域名 × N 字段） | 注入 Cookie
- L259 | page | `await self.page.goto("https://www.goofish.com", wait_until="domcontentloaded", timeout=30000)` | 首页导航
- L267 | page | `await self.page.goto(publish_url, wait_until="domcontentloaded", timeout=60000)` | 发布页导航
- L270/L1708 | page | `current_url = self.page.url` | 属性访问
- L277 | page | `page_title = await self.page.title()` | 标题
- L280/L289/L1711 | page | `await self.page.evaluate("() => document.body.innerText")` | **JS 表达式字符串（无参数）**取页面文本
- L296/L401/L1688/L1705 | page | `await self.page.screenshot(full_page=True)` | 截图（base64 编码后存 result）
- L302/L312-314/L332-334/L487 | page | `await self.page.query_selector_all("input"/"button"/"textarea")` | 表单元素计数
- L307 | page | `await self.page.wait_for_selector("input, button, textarea", timeout=30000)` | 等表单渲染
- L321-329 | page | `await self.page.wait_for_function("""() => {...}""", timeout=30000)` | JS 等待（无参数函数体字符串）
- L356 | page | `await self.page.query_selector_all('[class*="category"], [class*="分类"]')` | 分类检测
- L416-417 | page | `await self.page.query_selector(sel)` → `await captcha.is_visible()` | 验证码检测（`.nc-container`/`#nc_1_n1z`/`.captcha-container`）
- L459 | page | `await self.page.wait_for_selector(selector, timeout=3000)` | 找上传按钮（24 个选择器循环）
- L479/L527 | page | `await self.page.query_selector(selector)` | 找文件输入框
- L492-494 | element | `await inp.get_attribute("type"/"accept"/"name")` | 判断文件输入
- L539 | element | `await file_input.set_input_files(file_path)` | **上传文件（单路径字符串）**
- L559 | page | `await self.page.query_selector_all(indicator)` | 上传成功指示（9 个选择器）
- L609 | page | `await self.page.query_selector_all(selector)` | 宝贝所在地触发元素
- L615/L628 | element | `await trigger.is_visible()` / `await current_modal.is_visible()` | 可见性
- L618 | element | `trigger_text = await trigger.inner_text()` | 文本
- L622 | element | `await trigger.click()` | 点击（无参）
- L627 | page | `await self.page.query_selector(modal_selector)` | 弹窗
- L656 | **modal(element_handle)** | `inputs = await modal.query_selector_all(selector)` | 元素级 query_selector_all
- L662 | element | `await current_input.is_visible()` | 可见性
- L664/L692 | element | `box = await current_input.bounding_box()` | 定位（height<20 过滤）
- L679/L908 | element | `await search_input.click()` | 聚焦输入框
- L682/L911 | element | `await search_input.fill("")` | 清空（fill 空串）
- L684-685/L913-914 | element | `await search_input.press("Control+A")` / `await search_input.press("Backspace")` | 备用清空（fill 失败时）
- L687/L916 | element | `await search_input.type(address, delay=150)` | **逐字符输入（delay=150ms）**
- L715-716 | page | `await self.page.query_selector('.amap-sug-result')` → `is_visible()` | 高德候选容器
- L726/L784/L977/L989 | page 或 modal | `await root.query_selector_all(selector)` | 候选选项（.ant-list-item/[role="option"]/li/div/span/button/a 等 9 个）
- L733/L791/L847/L927 | element | `await option.is_visible()` | 过滤可见
- L736/L794/L849/L930 | element | `await option.inner_text()` | 文本
- L748/L806/L852/L944 | element | `box = await option.bounding_box()` | 尺寸/坐标过滤（height 18-180、width>=40、y/x 范围）
- L844 | page | `await self.page.query_selector_all('div, li, span, button, a')` | 兜底邻近文本
- L1002-1004 | modal(element) | `confirm_button = await modal.query_selector(selector)` → `is_visible()` + `is_enabled()` → `await confirm_button.click()` | 确认按钮（.ant-modal-footer button.ant-btn-primary 等 6 个）
- L1014 | modal(element) | `await modal.is_visible()` | 弹窗是否关闭
- L1032/L1050 | element | `await selected_option.click()` / `await retry_option.click()` | 选择候选
- L1075 | page | `desc_input = await self.page.wait_for_selector(selector, timeout=5000)` | 描述输入框
- L1077 | element | `is_contenteditable = await desc_input.evaluate('el => el.getAttribute("contenteditable")')` | JS 表达式
- L1098 | element | `await desc_input.click()` | 聚焦
- L1100 | element | `await desc_input.evaluate(f"el => el.innerText = {json.dumps(full_description, ensure_ascii=False)}")` | **JS 表达式注入文本**
- L1125/L1233/L1252/L1281/L1337/L1483/L1592 | page | `await self.page.query_selector(selector)` | 分类/包邮等元素
- L1128/L1173/L1236/L1312/L1346/L1491 | element | `await option.inner_text()` | 分类文本
- L1162/L1303/L1344 | page | `await self.page.query_selector_all(selector)` | 分类选项
- L1182 | element | `box = await option.bounding_box()` | 分类候选排序（y/x/height/width）
- L1246/L1289/L1341/L1400 | element | `await category_element.click()` | 打开分类
- L1323/L1352/L1439/L1456/L1497 | page | `await self.page.wait_for_selector(restricted_selector, timeout=2000/1000)` | "网页版暂不支持发布此分类" 检测（`text=...` 选择器）
- L1392/L1417 | page | `await self.page.wait_for_selector(selector, timeout=2000)` | 固定分类元素/列表
- L1432/L1452/L1467/L1638/L1652 | element | `await first/second/third_category.click()` | 分类选择
- L1488 | element | `sub_options = await sub_category_list.query_selector_all('[role="option"]:visible, li:visible')` | **:visible 伪类**
- L1534/L1563 | page | `await self.page.wait_for_selector(selector, timeout=3000)` | 价格输入框
- L1542/L1571 | element | `await price_input.fill(str(price))` | 填价格
- L1600 | element | `await free_shipping_btn.click()` | 包邮
- L1609/L1641/L1654 | page | `await self.page.query_selector('text=网页版暂不支持发布此分类')` | 发布前警告
- L1678 | page | `publish_btn = await self.page.wait_for_selector(selector, timeout=5000)` | 发布按钮
- L1680 | element | `await publish_btn.is_visible() and await publish_btn.is_enabled()` | 可用性
- L1693 | locator | `publish_target = self.page.locator(publish_btn_selector).first if publish_btn_selector else None` | **locator().first**
- L1696 | locator | `await publish_target.click(timeout=5000)` | **locator click 带 timeout**
- L1781/L1810 | bitbrowser_session | `await self._bitbrowser_session.detach_async()` | 断开 CDP 保留 Profile
- L1789/L1818 | page | `await self.page.close()` | 关页
- L1792/L1820 | context | `await self.context.close()` | 关上下文
- L1795/L1822 | browser | `await self.browser.close()` | 关浏览器
- L1824 | playwright | `await self.playwright.stop()` | 停止

**D. 回退**：L101-104 `BROWSER_HEADLESS=true` 强制无头；L126-134 `get_chromium_executable_path` → `executable_path`；`chromium.launch(headless, args, ignore_default_args=["--enable-automation"])` + `new_context(...)`。

**E. 特性**：async；asyncio 运行；硬依赖导入；**locator().first.click(timeout=5000)** 是全部文件唯一的 locator 链式调用带参点击；evaluate 全部为 JS 表达式字符串；element_handle 方法面最全（fill/press/type/bounding_box/is_visible/is_enabled/inner_text/click/get_attribute/set_input_files/evaluate/screenshot）；`text=` 选择器、`:visible` 伪类；detach_async 语义；无 mouse、无 cdp_session、无 on()。

---

## 五、backend-web/app/api/routes/cookies.py（1390 行）

**A. 导入**：**无模块级 playwright import**。L192-193（`_run_bitbrowser_cookie_login` 函数体内）：`from playwright.async_api import async_playwright`、`from common.utils.bitbrowser_client import BitBrowserError, connect_async`。

**B. 对象创建**：L197 `async with async_playwright() as playwright:`（**async 上下文管理器，无显式 .stop()**）；L198 `bitbrowser_session = await connect_async(playwright, f"auto-cookie:{owner_id}")`；L202 `context = bitbrowser_session.context`。BitBrowser 为**唯一路径**：connect_async 返回 None 即 `raise BitBrowserError`（L200）。

**C. 调用清单**：
`_reset_bitbrowser_login_context`（L145-181）：
- L146 | context | `page = await context.new_page()` | 新建干净页
- L147 | context | `for old_page in list(context.pages)` | 遍历现有页
- L151 | page | `await old_page.close()` | 关旧页
- L156 | context | `await context.clear_cookies()` | 清 Cookie
- L161 | context | `session = await context.new_cdp_session(page)` | **新建 CDP 会话**
- L163 | session | `await session.send("Network.clearBrowserCache")` | 清浏览器缓存
- L171-174 | session | `await session.send("Storage.clearDataForOrigin", {"origin": origin, "storageTypes": "all"})` | 清 5 个闲鱼 origin 存储（goofish.com/passport.goofish.com/h5api.m.goofish.com/m.goofish.com/login.taobao.com）
- L176 | session | `await session.detach()` | 分离 CDP 会话
- L180 | page | `await page.goto("about:blank", wait_until="domcontentloaded", timeout=10000)` | 复位页面
`_run_bitbrowser_cookie_login`（L184-269）：
- L197 | playwright | `async with async_playwright() as playwright:` | 启动（自动 stop）
- L198 | — | `await connect_async(playwright, f"auto-cookie:{owner_id}")` | 连接
- L202 | context | `bitbrowser_session.context` | 取上下文
- L203 | page | `await _reset_bitbrowser_login_context(context)` | 复位
- L205 | page | `await page.goto("https://www.goofish.com", wait_until="domcontentloaded", timeout=30000)` | 打开闲鱼等登录
- L209 | context | `cookies = await context.cookies()` | **轮询循环**（每 2s，L258）取 Cookie 判断登录
- L267 | bitbrowser_session | `await bitbrowser_session.disconnect_async()` | finally 关闭

**D. 回退**：无本地 launch 回退——BitBrowser 失败即失败（这是"登录窗口"专用路径）。

**E. 特性**：async；`asyncio.create_task` 后台（L671）；**CDP 会话完整使用（new_cdp_session + send + detach）**；`context.pages` 遍历；无 evaluate/locator/mouse/on()；全局 `BITBROWSER_LOGIN_SESSIONS` 状态字典。

---

## 六、common/services/captcha/slider_stealth.py（1665 行）★ CDP 触摸核心

**A. 导入**：L39-48 模块级 try/except `from playwright.sync_api import sync_playwright, Page, Browser, BrowserContext, ElementHandle`（`PLAYWRIGHT_AVAILABLE`）；L50-55 额外 try/except `from patchright.sync_api import sync_playwright as patchright_sync_playwright`（`PATCHRIGHT_AVAILABLE`，可选的 Patchright 分支）；L36 `from common.utils.bitbrowser_client import connect_sync`；L30-34 `from common.services.captcha.playwright_touch import SLIDER_USER_AGENT, configure_slider_user_agent, dispatch_touch_drag`。

**B. 对象创建**：`PlaywrightSliderService.init_browser()`（L268-513）内：L305（Patchright 可用且有反检测时）`self.playwright = patchright_sync_playwright().start()`，并置 `self._cdp_touch_enabled=True`；否则 L309 `self.playwright = sync_playwright().start()`。L401-404 `self._bitbrowser_session = connect_sync(self.playwright, f"account:{self.pure_user_id}")`；成功 L406-407 `self.browser/self.context = session.browser/session.context`；失败 L414-418 `self.context = self.playwright.chromium.launch_persistent_context(self.user_data_dir, timeout=30000, **launch_kwargs)`（2 次重试 L410-443）。L450 `self.browser = self.context.browser`（持久化上下文补 browser）。清理 `_cleanup()`（L1490-1558）：L1497 `page.close()`；L1507 `bitbrowser_session.disconnect_sync()`；L1520 `context.close()`；L1531 `browser.close()`；L1542 `playwright.stop()`。

**C. 调用清单**：
- L296-303 | — | `get_chromium_executable_path("patchright", strict_revision=True)` | Patchright 浏览器可用性
- L333-341 | args | `SLIDER_BROWSER_ARGS`(5 项) 或 `BROWSER_ARGS`(~50 项) + `--window-size={w}` + `--lang={lang}` + `--accept-lang={...}`（来自 get_random_browser_features()） | 启动参数
- L346-355 | launch_kwargs | `{"headless": self.headless, "args": args, "locale": "zh-CN", "accept_downloads": True, "ignore_https_errors": True, "extra_http_headers": {"Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"}}` | 基础参数
- L356-370 | launch_kwargs（add_stealth_script=True） | headless 时 `viewport={'width':1920,'height':1080}`，否则 `no_viewport=True`；`timezone_id='Asia/Shanghai'`；非 CDP touch 时 `ignore_default_args=['--enable-automation']`；`user_agent=SLIDER_USER_AGENT`；**`has_touch=self._cdp_touch_enabled`**；`is_mobile=False`；headless 时 `screen={'width':1920,'height':1080}` | 反检测分支参数
- L371-378 | launch_kwargs（add_stealth_script=False） | `viewport={'width':1980,'height':1024}`；`user_agent=Chrome/138` | 密码登录分支参数
- L379-382 | — | `executable_path = self._find_browser_executable()`（frozen 时 patchright 或 playwright 的 chromium）→ `launch_kwargs['executable_path']` | 可执行文件
- L383-393 | — | `prefer_system_chrome`（win32 + 无 executable + 非 CDP touch）→ `launch_kwargs['channel']='chrome'` | **优先系统 Chrome**
- L401-404 | — | `connect_sync(self.playwright, f"account:{self.pure_user_id}")` | BitBrowser
- L414-418 | context | `self.playwright.chromium.launch_persistent_context(self.user_data_dir, timeout=30000, **launch_kwargs)` | 持久化启动
- L432-433 | — | channel 启动失败 → `launch_kwargs.pop('channel', None)` | 回退内置 Chromium
- L450 | browser | `self.browser = self.context.browser` | 补 browser 引用
- L456-459 | page | `self.page = self.context.pages[0] if (add_stealth_script and self.context.pages) else self.context.new_page()` | 复用/新建页
- L474 | page | `self.page.add_init_script(get_stealth_script(browser_features))` | 反检测
- L476 | — | `configure_slider_user_agent(self.context, self.page)`（**间接**：内部 `context.new_cdp_session(page)` + `session.send("Emulation.setUserAgentOverride", {userAgent, acceptLanguage, platform, userAgentMetadata(完整 brand/UA-CH 列表)})`，playwright_touch.py L32-60） | UA Client Hints 覆盖
- L483-499 | page | `self.page.on("response", capture_slide_response)`；处理器读 `response.url`（含 "/slide"）、`response.json().get("result",{}).get("code")` → `self._slide_response_code` | **Baxia 响应码捕获**
- L564/L1030/L1317 | page | `current_url = self.page.url` | URL 属性
- L565/L792/L1031 | page | `page_content = self.page.content()` | 页面 HTML
- L585/L1056 | — | `self.verification_checker.calculate_slide_distance(slider_button, slider_track)` | 计算距离（见文件 9b）
- L597/L1068 | — | `self._simulate_slide(slider_button, trajectory)` | 执行滑动
- L604/L1085 | — | `self.verification_checker.check_verification_success_fast(slider_button, max_confirm_wait=...)` | 结果判定
- L757 | page | `self.page.goto(target_url, wait_until="domcontentloaded", timeout=goto_timeout)`（goto_timeout = min(browser_timeout*1000//2, 15000)） | 导航
- L780 | page.mouse | `self.page.mouse.move(640, 360)` | 页面预热移动
- L782 | page.mouse | `self.page.mouse.wheel(0, random.randint(200, 500))` | 滚轮
- L788/L1323 | page | `self.page.title()` | 标题
- L916/L926/L1340 | context | `self.context.cookies()` | x5sec 读取 / 全量 Cookie
- L962 | frame | `element = frame.query_selector(selector)`（重试按钮 5 个选择器） | 找刷新按钮
- L963 | element | `element.is_visible()` | 可见性
- L964 | element | `element.click()` | 点击（无参）
- L1166 | element | `button_box = slider_button.bounding_box()` | 滑块按钮中心坐标
- L1178-1180 | element | `slider_button.evaluate("element => { element.style.touchAction = 'none'; }")`（CDP touch 模式） | 禁止滚动
- L1182 | — | `dispatch_touch_drag(self.page, start_x, start_y, trajectory)`（**间接**：内部 `page.context.new_cdp_session(page)` + `session.send("Input.dispatchTouchEvent", {"type": "touchStart"/"touchMove"/"touchEnd", "touchPoints": [{"id":0,"x","y","radiusX":4,"radiusY":4,"rotationAngle":0,"force":0.5,"tangentialPressure":0}], "modifiers":0, "timestamp"})`，playwright_touch.py L83-118） | **CDP 触摸拖动**
- L1194-1198 | page.mouse | `self.page.mouse.move(start_x+offset_x, start_y+offset_y, steps=random.randint(5,10))` | 接近滑块（随机偏移 -30~-10, -15~15）
- L1201-1205 | page.mouse | `self.page.mouse.move(start_x, start_y, steps=random.randint(3,6))` | 精确到位
- L1214 | page.mouse | `self.page.mouse.down()` | 按下
- L1241-1245 | page.mouse | `self.page.mouse.move(current_x, current_y, steps=len(segment))` | **逐段回放轨迹（每段 steps=段内点数）**
- L1252 | element | `current_style = slider_button.get_attribute("style")` | 读取 left 计算最终位置
- L1273/L1292 | page.mouse | `self.page.mouse.up()` | 松开（正常/异常路径）
- L1497 | page | `self.page.close()` | 清理
- L1507 | bitbrowser_session | `self._bitbrowser_session.disconnect_sync()` | 清理
- L1520 | context | `self.context.close()` | 清理
- L1531 | browser | `self.browser.close()` | 清理
- L1542 | playwright | `self.playwright.stop()` | 清理
- L1553 | — | `self._slider_profile_tempdir.cleanup()` | 临时 profile 清理

**D. 回退**：三层回退——① connect_sync → ② channel='chrome' 系统 Chrome → ③ channel pop 后内置 Chromium；patchright 不可用 → 普通 sync_playwright。`BROWSER_HEADLESS=true` 强制无头（L153-155）。

**E. 特性**：sync；线程（浏览器任务池/独立进程）；**Patchright 双引擎**；**CDP 双通道（Emulation.setUserAgentOverride + Input.dispatchTouchEvent）**；`page.on("response")` 事件；mouse.move/down/up/wheel；ElementHandle bounding_box/evaluate/get_attribute/is_visible/click；**超时守护 threading.Timer 跨线程只做 OS 级强杀**（L691-724、L1383-1424），注释明确"绝不能跨线程调用 context.close()/browser.close()"；临时目录 profile（L319-330）；launch_persistent_context 参数含 has_touch/is_mobile/no_viewport/screen/accept_downloads/ignore_https_errors/extra_http_headers。

---

## 七、common/services/captcha/real_mouse_slider.py（1480 行）★ 物理鼠标 + 共享浏览器

**A. 导入**：L57 模块级**裸导入** `from playwright.sync_api import sync_playwright`（无 try/except、无 AVAILABLE 标志——本模块对 playwright 是硬依赖）；L55 `from common.utils.bitbrowser_client import connect_sync`。

**B. 对象创建**：`_RealMouseSolver.init_browser()`（L507-556）：L512 `self.pw = sync_playwright().start()`；L513-516 `self._bitbrowser_session = connect_sync(self.pw, f"account:{self.pure_id}")`；成功 L518 `self.context = self._bitbrowser_session.context`；失败 L521-532 `self.context = self.pw.chromium.launch_persistent_context(self.browser_dir, ...)`。`close()`（L682-698）：L683 `page.close()`；L685 `disconnect_sync()`（BitBrowser）或 L687 `context.close()`；L688 `pw.stop()`。`force_kill()`（L700-714，看门狗线程回调）：L710 `self._bitbrowser_session.disconnect_sync()`（跨线程但仅 BitBrowser 会话路径）或 OS 强杀。

**C. 调用清单**：
- L521-532 | context | `self.pw.chromium.launch_persistent_context(self.browser_dir, channel="chrome", headless=False, args=_BROWSER_ARGS(10 项), no_viewport=True, locale="zh-CN", timezone_id="Asia/Shanghai", ignore_https_errors=True, extra_http_headers={"Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"}, timeout=30000)` | **回退=系统真实 Chrome（channel="chrome"）+ 有头 + no_viewport**
- L536/L537 | context | `self.context.add_init_script(_STEALTH_MINIMAL)`、`add_init_script(_CAP_JS)` | 反检测 + 鼠标事件捕获注入
- L539-548 | context | `self.context.on("response", _on_resp)`；处理器读 `resp.url`（含 "/slide" 且 "_____tmd_____"）、`resp.json().get("result",{}).get("code")` → `self._slide_code` | 响应码捕获
- L549-550 | context | `pages = list(self.context.pages)`；`self.page = pages[0] if pages else self.context.new_page()` | 复用/新建页
- L551-555 | page | `extra_page.close()` | 关多余页
- L556/L658/L925 | page | `self.page.bring_to_front()` | 置前台
- L599/L607 | context | `_ = self.context.pages`；`list(self.context.pages)` | 存活检查/遍历
- L605 | page | `self.page.is_closed()` | 关闭检查
- L606/L640 | context | `self.context.new_page()` | 新建页
- L610 | page | `self.page.evaluate("() => 1")` | 冒烟检查
- L646/L652 | context | `self.context.clear_cookies()` | 清 Cookie（两次）
- L647/L653/L741 | context | `remaining = self.context.cookies()` | Cookie 残留校验
- L650/L672 | context | `session = self.context.new_cdp_session(self.page)` | **CDP 会话**
- L673 | session | `session.send("Network.clearBrowserCache")` | 清缓存
- L675-678 | session | `session.send("Storage.clearDataForOrigin", {"origin": origin, "storageTypes": "all"})`（4+1 origin） | 清站点存储
- L750 | page | `u = self.page.url or ""` | URL（punish 判断）
- L758/L1284/L1318 | page | `for frame in self.page.frames:` | frame 遍历
- L760-769 | frame | `frame.evaluate("""() => { ... }""")`（清除 data-xianyu-rm-slider 标记） | 复位标记
- L770-871 | frame | `frame.evaluate("""() => { ... }""")`（大段 JS：可见性判断 + 选择器 + hint 文本扫描 + 评分选滑块）→ 返回 marked bool | **滑块定位（JS 标记）**
- L874-876 | frame | `btn = frame.query_selector(marker_handle)`、`track = frame.query_selector(marker_track)`、`btn.is_visible()` | 取标记元素
- L885 | frame | `frame.evaluate("""() => Boolean(...)""")` | 淘宝全轨滑块识别
- L912 | context | `session = self.context.new_cdp_session(self.page)` | CDP 会话
- L913 | session | `win = session.send("Browser.getWindowForTarget")` | 取窗口
- L914-917 | session | `session.send("Browser.setWindowBounds", {"windowId": win["windowId"], "bounds": {"windowState": "maximized"}})` | **最大化窗口（登录滑块必需）**
- L969/L1099 | page | `self.page.goto(target, wait_until="domcontentloaded", timeout=15000)` | 导航（含失败刷新新链接）
- L977/L1101 | page | `content = self.page.content()` | 过期页判断
- L1122 | element | `box = btn.bounding_box()` | 滑块按钮中心
- L1129 | — | `compute_slider_distance(frame, btn, track)`（外部函数，real_mouse_coordinates.py） | 滑轨距离
- L1151 | element | `track_box = track.bounding_box() if track else None` | 轨道框
- L1157 | — | `build_geometry_mapper(self.page)`（外部） | 视口→屏幕映射
- L1167 | page | `dpr = self.page.evaluate("() => window.devicePixelRatio") or 1.0` | 登录场景校准
- L1169 | frame | `frame.evaluate("() => { window.__cal = []; }")` | 重置捕获
- L1172 | page.mouse | `self.page.mouse.move(mx, my, steps=3)` | 登录校准移动（触发捕获）
- L1176 | frame/page | `cal = frame.evaluate("() => window.__cal || []") or self.page.evaluate("() => window.__cal || []")` | 读捕获事件
- L1259 | frame | `observed = frame.evaluate("() => window.__cal || []") or []` | 登录轨迹统计
- L1286 | frame | `fr.evaluate("()=>!!(document.querySelector('.nc_ok_icon')||document.querySelector('.btn_ok'))")` | 成功标志
- L1321-1323 | frame | `el = fr.query_selector(sel)` → `el.is_visible()` → `el.click()` | 重试按钮（5 个选择器）
- L683 | page | `self.page.close()` | 关闭
- L685/L710 | bitbrowser_session | `self._bitbrowser_session.disconnect_sync()` | 关闭/看门狗
- L687 | context | `self.context.close()` | 关闭
- L688 | pw | `self.pw.stop()` | 停止

**D. 回退**：BitBrowser 失败 → `launch_persistent_context(browser_dir, channel="chrome", headless=False, ...)`（真实 Chrome、必须可见窗口）；`_kill_browser_processes`（L716-736，WMI 按 chrome.exe + browser_dir 匹配强杀）。

**E. 特性**：sync；**专用单线程执行器（max_workers=1，thread_name_prefix="real-mouse"）** 保证 Playwright 对象同线程（L1344-1406，含 `threading._register_atexit` 优雅关闭）；context.on("response")；frame.evaluate 大量无参 JS；page.frames 遍历；CDP 四方法（Network.clearBrowserCache / Storage.clearDataForOrigin / Browser.getWindowForTarget / Browser.setWindowBounds）；page.mouse.move 仅登录校准；bring_to_front / is_closed；**物理鼠标（pyautogui/SendInput）与 Playwright 混合**——Playwright 只做定位/校准/判定；无 locator、无 expect；共享浏览器 + 跨进程文件锁（msvcrt，L558-592）。

---

## 八、common/services/captcha/xianyu_slider_stealth.py（1690 行）

**A. 导入**：L18-24 模块级 try/except `from playwright.sync_api import sync_playwright, Page`（`PLAYWRIGHT_AVAILABLE`）。**继承 `PlaywrightSliderService`（slider_stealth.py）**，浏览器创建/清理全部走父类。

**B. 对象创建**：无直接 start/stop；L153 `self.init_browser(add_stealth_script=False)`（密码登录分支：无反检测脚本、viewport 1980x1024 + Chrome/138 UA）；L408 finally `self.close()`（父类 _cleanup）。

**C. 调用清单**：
- L158/L185 | page | `self.page.goto(login_url, wait_until='domcontentloaded', timeout=30000)` | 登录页导航
- L167 | page | `self.page.url`；L168 `self.page.title()` | 诊断
- L420 | — | `self._try_click_quick_enter_in_page(self.page, "主页面")` | 快速进入
- L425/L526/L1026 | page | `iframes = self.page.query_selector_all("iframe")` / `('iframe')` | iframe 遍历
- L430/L531/L1032 | element | `frame = iframe.content_frame()` | 取 iframe frame
- L436 | frame | `frame.wait_for_load_state("domcontentloaded", timeout=5000)` | 等 iframe 加载
- L472/L518/L542/L573/L806/L870/L886/L941/L954/L991/L1136/L1151 | frame/page | `element = frame.query_selector(selector)` | 大量元素查找（含 `f'text="{keyword}"'` 文本选择器）
- L473/L487/L519/L543/L574/L814/L871/L887/L942/L955/L992/L1137/L1152 | element | `element.is_visible()` | 可见性
- L475/L489/L1214/L1280 | element | `element.click()` / `link.click()` / `verify_button.click()` | 点击
- L486 | element | `text = btn.text_content() or ""` | 文本
- L535 | frame | `frame.wait_for_selector('#fm-login-id', timeout=3000)` | 等登录表单
- L567 | — | `self._find_limao_full_slider()` | Limao 全轨滑块定位
- L618/L1165 | page/frame | `content = self.page.content()` / `frame_content = frame.content()` | 内容检测
- L646/L648 | page.mouse | `page.mouse.move(start_x - 6, start_y + 1, steps=3)`；`page.mouse.move(start_x, start_y, steps=2)` | Limao 拖动接近
- L650 | page.mouse | `page.mouse.down()` | 按下
- L659 | page.mouse | `page.mouse.move(start_x + distance * eased, start_y, steps=1)`（steps 循环 ~28-56 次） | **Limao 全轨拖动（每点 steps=1）**
- L662 | page.mouse | `page.mouse.up()` | 松开（finally）
- L673-674 | — | `context = _value(getattr(self.page, "context", None))`；`pages = _value(getattr(context, "pages", None))` | 兼容取值（callable 解包）
- L686-687 | page | `frames = list(_value(getattr(candidate, "frames", [])) or [])`；`main_frame = _value(getattr(candidate, "main_frame", None))` | frame 枚举
- L699 | frame | `frame_box = frame.frame_element().bounding_box()` | **frame_element() = 该 frame 对应的 <iframe> 元素句柄**，取其 bounding_box 得 iframe 在页面中的偏移（frame_x/frame_y，用于把 frame 内坐标换算成页面坐标）
- L718 | frame | `frame.evaluate("""() => {...}""")`（返回 `{x, y, maxX}` 或 null） | 滑块句柄定位
- L806 | page | `element = self.page.query_selector(selector)` | 登录成功检测
- L810 | element | `child_count = element.evaluate('el => el.children.length')` | 子元素计数
- L864/L933/L986 | page | `frames_to_check = [self.page] + list(self.page.frames)` | **主页面 + 所有子 frame 联合遍历**
- L872/L888/L1211/L1268/L1273 | element | `element.inner_text()` | 文本
- L1004 | page | `self.page.reload(wait_until="domcontentloaded", timeout=30000)` | 刷新重试
- L1029/L1275 | element | `iframe_id = iframe.get_attribute('id')`；`href = verify_button.get_attribute('href')` | 属性
- L1034/L1127/L1291/L1300 | frame | `frame_url = frame.url` | frame URL
- L1071/L1339 | page | `iframe_element = self.page.query_selector('iframe#alibaba-login-box')` | 人脸 iframe
- L1073/L1341 | element | `screenshot_bytes = iframe_element.screenshot()` | **元素截图**
- L1077/L1081/L1345/L1350 | page | `screenshot_bytes = self.page.screenshot(full_page=False)` | 整页截图
- L1208 | frame | `all_links = frame.query_selector_all('a')` | 链接遍历
- L1237-1253 | frame | `href = frame.evaluate("""() => {...}""")`（找 desc 含"拍摄脸部"的 li → 点"立即验证"返回 href） | JS 定位人脸验证
- L1263/L1266/L1271 | element | `list_items = frame.query_selector_all('li')`；`desc_div = li.query_selector('div.desc')`；`verify_button = li.query_selector('a.ui-button, a.ui-button-small, button')` | 方法2 定位
- L1539 | context | `cookies_list = self.context.cookies()` | 取 Cookie

**D. 回退**：全部继承父类；本文件仅控制 `add_stealth_script=False` 分支（密码登录，viewport 1980x1024 + UA Chrome/138，见 slider_stealth.py L371-378）。

**E. 特性**：sync；线程模型同父类；**`frame.frame_element().bounding_box()` 是本文件独有的 frame→元素句柄用法**；`page.frames` 主页面+子 frame 联合检查模式（`[self.page] + list(self.page.frames)`）；`text=` 选择器、`:visible` 伪类；element.screenshot()；element.evaluate('el => el.children.length')；page.mouse.move/down/up（Limao 拖动）；frame.wait_for_selector / frame.wait_for_load_state；无 locator、无 cdp_session、无 on()。

---

## 九a、common/services/captcha/slider_elements.py（335 行）

**A. 导入**：L14-21 模块级 try/except `from playwright.sync_api import Page, ElementHandle, Frame`（`PLAYWRIGHT_AVAILABLE`；失败置 Any）。

**B. 对象创建**：无（纯查找器，构造接收 page 与 user_id）。

**C. 调用清单**：
- L109/L196 | page | `frames = self.page.frames` | frame 枚举
- L113 | frame | `button_element = frame.query_selector("#nc_1_n1z")` | 快查滑块按钮
- L114/L117 | element | `button_element.is_visible()` / `track_element.is_visible()` | 可见性
- L116 | frame | `track_element = frame.query_selector("#nc_1_n1t")` | 快查轨道
- L119/L121/L123 | frame | `container_element = frame.query_selector("#baxia-dialog-content")` / `(".nc-container")` / `("#nc_1_wrapper")` | 容器三级回退
- L151/L202 | frame | `element = target_frame.query_selector(selector)` / `frame.query_selector(selector)` | 容器选择器循环（9 个 CONTAINER_SELECTORS）
- L154/L205 | element | `element.is_visible()` | 可见性
- L171/L184 | page | `element = self.page.wait_for_selector(selector, timeout=1000)` | 主页容器查找
- L265/L274 | frame | `element = search_frame.query_selector(selector)`（fast_mode） | 按钮快查
- L268/L271 | page/frame | `element = self.page.wait_for_selector(selector, timeout=3000)` / `search_frame.wait_for_selector(selector, timeout=3000)` | 按钮等待
- L278 | element | `is_visible = element.is_visible()` | 可见性过滤
- L305/L310 | frame | `element = track_search_frame.query_selector(selector)` | 轨道快查
- L308 | page | `element = self.page.wait_for_selector(selector, timeout=3000)` | 轨道等待
- L314 | element | `if not element.is_visible()` | 可见性过滤

**D. 回退**：无（不创建浏览器）。**E. 特性**：sync；纯 Page/Frame/ElementHandle 类型；`wait_for_selector` 超时 1000/3000ms；无 evaluate/mouse/locator。

---

## 九b、common/services/captcha/verification_checker.py（399 行）

**A. 导入**：L21-28 模块级 try/except `from playwright.sync_api import Page, ElementHandle, Frame`（`PLAYWRIGHT_AVAILABLE`）。

**B. 对象创建**：无。

**C. 调用清单**：
- L109 | page | `page_content = self.page.content()` | 刮刮乐检测
- L141 | element | `button_box = slider_button.bounding_box()` | 按钮框
- L146 | element | `track_box = slider_track.bounding_box()` | 轨道框
- L155-166 | page | `precise_distance = self.page.evaluate("""() => {...}""")`（querySelector('#nc_1_n1z')/('.nc_iconfont')/('#nc_1_n1t')/('.nc_scale') 取 rect 差） | **JS 精确距离**
- L228/L374 | frame | `_ = target_frame.url if hasattr(target_frame, 'url') else None`（异常含 'detached'/'disconnected' 判 frame 分离） | frame 存活检查
- L262 | page | `element = self.page.query_selector(selector)`（SUCCESS_SELECTORS 3 个） | 成功标志
- L263 | element | `element.is_visible()` | 可见性
- L271 | page | `slider = self.page.query_selector("#nc_1_n1z")` | 滑块消失检测
- L272 | element | `slider.is_visible()` | 可见性
- L321 | page | `last_url = self.page.url or ""` | 二次确认 URL 轮询
- L371 | page | `container = self.page.query_selector(".nc-container")` | 主页容器
- L375 | frame | `container = target_frame.query_selector(".nc-container")` | frame 容器
- L387 | element | `is_visible = container.is_visible()` | 容器可见性

**D. 回退**：无。**E. 特性**：sync；ElementHandle.bounding_box / is_visible；page.evaluate 无参 JS；page.url 属性；frame 分离（detached/disconnected）异常模式识别（L230-233/L376-381/L390-393）——**兼容层对已分离 frame 上的调用应抛含 "detached"/"disconnected" 的异常**。

---

## 十、给兼容层（DrissionPage 后端）的关键设计提示

1. **双 API 面**：需同时提供 sync（`sync_api`：start()/stop() 返回对象可同步调用）与 async（`async_api`：async_playwright() 支持 `async with` 和 `.start()/.stop()`，方法全部 await）两套入口，且 **sync 对象必须线程绑定**（跨线程调用应抛 "cannot switch to a different thread"）。
2. **connect_over_cdp**：BitBrowser 全链路依赖 `chromium.connect_over_cdp(ws)` + 返回对象 `.contexts[0]` + `.close()`；兼容层需支持从 ws:// CDP 地址接入并复用其 context/page。
3. **launch_persistent_context 参数面最宽**：headless/args/executable_path/channel/viewport/no_viewport/screen/user_agent/locale/timezone_id/ignore_default_args/accept_downloads/ignore_https_errors/extra_http_headers/has_touch/is_mobile/timeout，缺一不可。
4. **evaluate 只传无参 JS 字符串**（`"() => ..."` 或 `"el => ..."`），无函数+参数列表形式；`page.wait_for_function` 同理。
5. **CDP 会话**需要：`context.new_cdp_session(page)`、`session.send(method, params?)`（Network.clearBrowserCache、Storage.clearDataForOrigin、Emulation.setUserAgentOverride、Input.dispatchTouchEvent、Browser.getWindowForTarget、Browser.setWindowBounds）、`session.detach()`。
6. **事件**：仅 `page.on("response", cb)` 与 `context.on("response", cb)`；cb 用到 `response.url`、`response.json()`。
7. **locator 用法极小**：`.count()`、`.first.text_content()`、`.first.click(timeout=5000)`。
8. **Cookie 结构**：add_cookies 最少 4 字段（name/value/domain/path），发布器还会带 httpOnly/secure/sameSite="Lax"；cookies() 返回值按 dict 用 name/value。
9. **选择器面**：含 Playwright 特有语法 `:has-text()`、`text=`、`:visible`、`[role=...]`、`has()`（`'[class*="category"]:has(button)'`），DrissionPage 后端需翻译这些选择器。
10. **异常契约**：`wait_for_selector`/`goto` 超时抛异常且代码用 try/except 捕获后继续；frame 分离异常文本含 "detached"/"disconnected"（verification_checker 依赖）；页面元素 `is_visible()` 对已分离元素抛错也被广泛捕获。
