# DrissionPage 直连 BitBrowser 迁移设计（本地客户端去 playwright 驱动）

> 目标：EXE 封包不再捆绑 playwright / patchright node 驱动（~203 MB → 0）。
> 策略：保留比特主线。本地客户端浏览器自动化全部走 **DrissionPage 直连 BitBrowser CDP**；
> 服务端 Docker 部署保留 playwright 回退路径，行为不变。

## 实施状态（更新于本轮）

已完成并验证：
- [x] `common/utils/browser_compat/` 兼容层（errors/selectors/events/dp_bridge/sync/async_）
- [x] `bitbrowser_client.connect_sync/connect_async` 双后端（playwright 可用走原路径；不可用走 DrissionPage facade）
- [x] 10 个调用方 playwright 导入守卫 + 无 playwright 时的比特强制路径
- [x] 打包清单：EXE打包构建.bat 删 playwright*/patchright*/pyee*；copy_python_runtime_deps.py 改复制 DrissionPage；导入校验改断言 playwright 缺席
- [x] 测试断言更新（tests/test_phase9_packaging_release.py）；backend-web pyproject 加 DrissionPage
- [x] 验证（源码级）：模拟无 playwright 导入全绿（scripts/smoke_slim_client_imports.py）；
  真实 Chromium CDP 端到端全绿（scripts/integration_browser_compat.py：连接/导航/evaluate/
  元素/cookies/鼠标滚轮 CDP/response 事件/CDP 会话/截图/init script/异步面/断开）；
  服务端（playwright 在场）导入回归正常
- [x] 验证（打包级）：EXE 打包流程实测——封包内 playwright/patchright 断言缺席、DrissionPage
  在场、backend-web/websocket/scheduler 冷导入 + pyc 编译 + 字节码导入全部通过；
  **封包体积 680.4 MB → 464.5 MB（-216 MB）**；纯包内隔离 e2e
  （scripts/verify_packaged_browser_compat.py）全绿（鼠标坐标修复已随包编译）
- [ ] 待办（用户环境）：装 BitBrowser 的机器上真机联调（续期/滑块/发布/搜索）；
  正式 release 构建（需先退出运行中的客户端解除 release\ 文件锁）

修复记录：
- mouseWheel 必须带 x/y（CDP 强制字段）；
- `_ATTR_CLAUSE` 正则 `=` 曾在捕获组外导致 `[role="button"]` 翻译丢值；
- **`page.mouse` 必须页面级缓存**（每次属性访问新建实例会丢光标坐标，down() 落点错位——
  已加 e2e 回归：move→down 落点坐标校验）；
- 异步面经专用单线程执行器串行化（DrissionPage 对象非线程安全）；
- 连接已有浏览器绝不可传 UA/headless/user_data_path（否则 DrissionPage 会 quit 重开，关掉比特）；
- EXE打包构建.bat 需 CRLF 行尾（编辑工具改写为 LF 会导致 cmd 解析错乱）。

---

## 1. 现状架构（已核实）

- 本地客户端（EXE）由 `launcher/service_manager.py` 启动 3 个 Python 服务，
  环境变量固定 `BITBROWSER_ENABLED=true`、`BITBROWSER_REQUIRED=true`：
  `common/utils/bitbrowser_client.py` 的 `connect_sync/connect_async` 在 required
  模式下失败即抛 `BitBrowserError`，**playwright 本地 Chromium 回退路径在 EXE 中永远走不到**。
- BitBrowser `/browser/open` 返回 **browser 级 CDP ws**（`ws://127.0.0.1:PORT/devtools/browser/...`），
  同一端口提供 HTTP 端点（`/json/list`、`/json/version`）——DrissionPage 恰好按
  `host:port` 地址连接，无需 ws。
- DrissionPage 4.1.1.4 **已在封包内**（site-packages/DrissionPage，1.6 MB），
  现有 `common/services/captcha/drissionpage_slider.py` 已在用。
- playwright 调用方（需适配）：
  - sync：`cookies_refresh_service`、`cookie_renew_browser_service`、
    `slider_stealth`（含继承它的 `xianyu_slider_stealth`）、`real_mouse_slider`
  - async：`search/browser.py`、`xianyu_publisher.py`、`api/routes/cookies.py`

## 2. 总体方案：playwright 兼容层（facade），不做逐文件重写

理由：滑块/真人鼠标/发布/搜索是久经风控打磨的核心逻辑（合计 ~7000 行），
逐文件改写成 DrissionPage 惯用法风险不可控。兼容层让**业务代码零改动**，
只在 `bitbrowser_client` 的连接层二选一：

```
connect_sync(playwright, profile_key)
  ├─ BitBrowser API 就绪 → open_profile() 得到 ws
  ├─ playwright 可用   → 现状：playwright.chromium.connect_over_cdp(ws)   （服务端不变）
  └─ playwright 不可用 → 新：dp_bridge 按 host:port 连 DrissionPage，
                         返回 FacadeSyncBrowser/Context（EXE 主路径）
```

业务代码拿到的 `session.browser / session.context / page / element` 接口签名不变，
在 playwright 与 facade 两种后端上行为一致。

## 3. 模块设计

新增 `common/utils/browser_compat/`：

| 文件 | 内容 |
|---|---|
| `__init__.py` | `playwright_sync_available()` / `playwright_async_available()` 探测（供调用方守卫） |
| `dp_bridge.py` | 从 ws url 解析 host:port；HTTP `/json/list` 选标签页；构造 DrissionPage `Chromium`/`ChromiumPage` |
| `sync.py` | `SyncBrowser` / `SyncContext` / `SyncPage` / `SyncElement` / `SyncFrame` / `SyncLocator` / `SyncMouse` / `SyncKeyboard` / `SyncCDPSession` |
| `async_.py` | 同名 Async* 包装：`await asyncio.to_thread(...)` 调同步实现 |
| `events.py` | `page.on("response"/"dialog"/...)` 事件实现（JS 钩子 + 轮询线程 + CDP 事件） |
| `errors.py` | `DetachedError`/`DisconnectedError`（错误文案含 detached/disconnected，与现有判断兼容） |

### 3.1 连接（dp_bridge）

1. `ws://host:port/devtools/browser/<id>` → 提取 `host:port`。
2. `GET http://host:port/json/list` 取该实例全部 page 目标（BitBrowser 每个 Profile
   独立端口 → 无跨窗口歧义），选 type=page 的目标（通常唯一；多者取最新且 url 含 goofish 的）。
3. `ChromiumPage(addr='host:port', tab_id=<选中的id>)`（4.1.x 支持 tab_id 定位），
   或 `Chromium(addr)` + `get_tab()`。

### 3.2 API 映射（核心表）

| playwright（调用方在用） | facade 实现 |
|---|---|
| `browser.close()` | 仅断开引用（绝不关掉用户的比特浏览器）；关闭交给 `BitBrowserApi.close_profile` |
| `context.new_page()` / `context.pages` | DrissionPage `browser.new_tab()` / `browser.tabs` 映射 |
| `context.cookies()` | `tab.cookies(all_domains=True)`（需核对 4.1.1.4 签名） |
| `context.add_cookies(list)` | `tab.set.cookies(list)` |
| `context.clear_cookies()` | 遍历 `tab.cookies(all_domains=True)` 后逐个 `tab.set.cookies.clear(name, domain)`（或 CDP `Network.clearBrowserCookies`，按实现确认） |
| `page.goto(url, wait_until, timeout)` | `tab.get(url, timeout=...)`；wait_until 映射：domcontentloaded→默认，networkidle→等待 `tab.ready_state` 与网络静默轮询，load→`tab.wait.doc_loaded()` |
| `page.url` / `page.title()` | `tab.url` / `tab.title` |
| `page.content()` | `tab.html` |
| `page.evaluate(js / fn+args)` | `tab.run_js(...)`；兼容 `() => {...}`、`el => {...}`、带参三种形态 |
| `page.query_selector(sel)` | `tab.ele(sel)`（css）；支持 `text="..."` 选择器→JS 文本匹配兜底 |
| `page.query_selector_all(sel)` | `tab.eles(sel)` |
| `page.wait_for_selector(sel, timeout)` | `tab.wait.ele_displayed(sel, timeout=...)`（轮询兜底，超时抛 TimeoutError 语义与 pw 一致） |
| `page.wait_for_timeout(ms)` | `time.sleep` |
| `page.reload(...)` | `tab.refresh()` |
| `page.screenshot(...)` | `tab.screenshot(...)` 转 bytes 语义 |
| `page.fill(sel, v)` / `page.click(sel)` / `page.type(sel, v)` | 元素定位后 `ele.input(v)` / `ele.click()` / `ele.input(v, clear=False)` 逐字 |
| `page.locator(sel)` | `SyncLocator`（`count`/`first`/`nth`/`text_content`/`click`/`fill`/`is_visible`/`wait_for`/`all`/`bounding_box`） |
| `page.add_init_script(js)` | 记录脚本；`goto/refresh` 后自动 `run_js` 注入一次（4.1.x 若有原生 init_script 设置则优先） |
| `page.on("response", cb)` | 注入 fetch/XHR 钩子记录 `{url,status,body}` 到 `window.__compat_events`；页面级轮询线程（~200ms）读出并回调；`cb(response)` 需 `.url`/`.json()` 属性 |
| `page.on("dialog", cb)` | `tab.set.auto_handle_alert(on_off=True, accept=按cb语义)` + CDP `Page.javascriptDialogOpening` 若可用（按 4.1.1.4 实际能力定） |
| `page.on("popup"/"page")` | DrissionPage 4.1.x `tab.listen.start('new_tab')` 或轮询 `browser.tabs` 增量（按实际能力定） |
| `element.click(...)` | `ele.click()`（by_js=False，走真实 CDP 点击） |
| `element.is_visible()` | `ele.states.is_displayed` |
| `element.bounding_box()` | `ele.rect.location` + `ele.rect.size` → `{x,y,width,height}` |
| `element.text_content()` / `inner_html()` | `ele.text` / `ele.html` |
| `element.get_attribute(name)` | `ele.attr(name)` |
| `element.evaluate(...)` | `ele.run_js(...)` |
| `element.query_selector(sel)` | `ele.ele(sel)` |
| `element.set_input_files(...)` | 上传文件：`ele.input` 带路径（按 4.1.1.4 上传 API 定） |
| `page.mouse.move(x,y,steps)` | **CDP `Input.dispatchMouseEvent` 逐段插值**（与 playwright 同一协议、同一补点算法，保真轨迹） |
| `page.mouse.down()/up()` | CDP `Input.dispatchMouseEvent`（button=left, clickCount=1） |
| `page.mouse.wheel(dx,dy)` | CDP `Input.dispatchMouseEvent` type=mouseWheel |
| `page.keyboard.press/down/up/type` | CDP `Input.dispatchKeyEvent` + 常用键映射表（Enter/Tab/Escape/Backspace/箭头等） |
| `page.new_cdp_session(page)` + `session.send(method, params)` | `tab.run_cdp(method, **params)` 包装（含 `Input.dispatchTouchEvent` → 触摸滑块原样保留） |
| `page.set_default_timeout(ms)` | 记录默认超时，注入各等待调用 |
| `page.frames` / `frame.*` | DrissionPage 4.1.x `ChromiumFrame`（`tab.get_frame()`）；若能力不足则 CDP 隔离世界兜底；`iframe.content_frame()` 同理 |
| `frame.wait_for_load_state` | 轮询 `frame.url`/readyState |
| `page.close()` | `tab.close()` |
| `context.close()` | facade：断开引用 + 触发 `BitBrowserApi.close_profile`（由 session.disconnect 统一） |

### 3.3 线程模型

- facade 只在其创建线程上被调用（现状：sync 服务都在 `run_browser_task` 线程池线程上跑；
  async 服务在事件循环线程经 `asyncio.to_thread` 调 sync 实现）。
- 事件轮询线程只做「读事件 → 调 handler」，handler 内部若访问页面属性需自行注意；
  现有 handler（capture_slide_response）只读写 Python 变量，安全。

## 4. 调用方改动（每处极小）

1. 顶部 playwright import 加 try/except 守卫（多数文件已有，补齐
   `real_mouse_slider.py`（第 57 行无条件 import）、`xianyu_slider_stealth.py` 等）。
2. `sync_playwright().start()` / `async_playwright().start()` 调用点：
   playwright 不可用时跳过（`self.playwright = None`），此时必须走
   `connect_sync(None, profile_key)` → facade 会话；若 BitBrowser 也不可用，
   required 模式自然抛 `BitBrowserError("未检测到 BitBrowser...")`。
3. `ensure_playwright_browser_path()` / `get_chromium_executable_path()` 调用
   用 `PLAYWRIGHT_AVAILABLE` 包一层（无 playwright 时跳过，避免无谓告警）。
4. `connect_sync/connect_async` 的 `playwright` 参数改为可空；内部二选一。
5. `common/services/captcha/slider_stealth.py` 的 `__init__`：`if not PLAYWRIGHT_AVAILABLE`
   直接抛错 → 改为允许 DrissionPage 模式（facade 可用时放行）。
6. 其余业务代码**不动**。

## 5. 打包清单改动（EXE打包构建.bat）

1. 包内删除 `Lib/site-packages/playwright`、`Lib/site-packages/patchright`（约 -203 MB）。
2. `pip install` 环节从 requirements 移除 playwright/patchright（保留 DrissionPage）。
3. 校验脚本改断言：`import playwright` 必须失败；`import DrissionPage` 必须成功。
4. `websocket/pyproject.toml`、`backend-web/pyproject.toml`、`scheduler/pyproject.toml`
   增加 `drissionpage`（服务端 Docker 镜像也安装，保持同一套代码可用）；
   保留 playwright/patchright（服务端仍用）。
5. `tests/test_phase9_packaging_release.py` 第 110/348/392 行断言更新。

## 6. 验证计划

1. 单元级：facade 各方法对 `html/tests` 静态页冒烟（query_selector/click/evaluate/
   cookies/mouse CDP 事件计数）。
2. 真机：本机装 BitBrowser，`BITBROWSER_ENABLED=true BITBROWSER_REQUIRED=true` 起
   websocket 服务，跑 cookies 续期 → 检查比特窗口打开/关闭与 cookie 返回。
3. 滑块：本地 punish 链接走 `XianyuSliderStealth`，观察比特窗口内轨迹、x5sec 落盘判定。
4. 服务端回归：Docker 内 `BITBROWSER_ENABLED=false`（缺省 auto+非 local 模式即禁用），
   全量走 playwright 老路径，跑既有测试。
5. 打包验证：EXE 构建后 grep 确认无 playwright/patchright 目录，本地冒烟
   （登录/滑块/cookie 续期/发布/搜索）。

## 7. 风险与对策

| 风险 | 对策 |
|---|---|
| DrissionPage 连比特的标签页选择歧义 | 每 Profile 独立端口；选 type=page 且 url 匹配 goofish 的目标；失败时重试取最新 tab |
| 事件（response/dialog）4.1.1.4 能力不足 | JS 钩子 + 轮询线程兜底（response）；dialog 用 auto_handle + JS alert 钩子 |
| 帧 API 能力不足（登录页 iframe） | `ChromiumFrame` 优先；不足则 CDP 隔离世界实现 query/evaluate |
| CDP 键鼠轨迹与 playwright 细微差异 | 鼠标/触摸全部走同一 CDP 协议；轨迹生成逻辑（trajectory 模块）零改动 |
| facade 引入新 bug 影响风控判定 | facade 仅在「playwright 不可用 + 比特可用」时启用；服务端零影响；上线前按第 6 节全回归 |

## 8. 交付顺序

1. `browser_compat` 包 + 单元冒烟（本轮起）。
2. `bitbrowser_client` 双后端 + 调用方守卫改动。
3. 本机 BitBrowser 真机联调（续期/滑块/发布/搜索）。
4. 打包清单 + 测试断言更新，EXE 全量构建验证。
