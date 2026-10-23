# DrissionPage 4.1.1.4 API 精确调研报告

> 调研对象：`E:\懒人铺货\build_output\electron.dist\resources\app\Lib\site-packages\DrissionPage`
> 版本：`version.py` 中 `__version__ = '4.1.1.4'`（4.x 系列，API 与 3.x 差异巨大）
> 说明：以下所有签名、默认值、行为均直接摘自该目录源码（行号已标注），无猜测。
> 顶层导出（`__init__.py`）：`Chromium`、`ChromiumOptions`、`SessionOptions`、`ChromiumPage`、`SessionPage`、`WebPage`、`__version__`。

---

## 0. 关键类关系（先建立心智模型）

- `Chromium`（`_base/chromium.py`）＝浏览器级对象（一个 browser 全局唯一，按 browser_id 单例）。
- `ChromiumBase`（`_pages/chromium_base.py`）＝"页/标签/iframe"基类，**几乎所有 Tab 级 API 都在这里**。
- `ChromiumPage`（`_pages/chromium_page.py`）＝`ChromiumBase` 子类，**它自己就是一个 tab**（`page.tab is page`）。
- `ChromiumTab`（`_pages/chromium_tab.py`）＝`ChromiumBase` 子类，普通 tab 对象（`Chromium(browser, tab_id)`）。
- `MixTab`（`_pages/mix_tab.py`）＝`SessionPage + ChromiumTab` 双模 tab；`browser.get_tab()` 默认返回 `MixTab`。
- 4.x 中**没有 `TabPage` 类名**，用户所问的 "Tab 对象（TabPage）" 即上述 `ChromiumBase` 实例。
- 挂件（widget）体系：`tab.wait` / `tab.set` / `tab.states` / `tab.listen` / `tab.actions` / `tab.rect` / `tab.scroll` / `tab.console` / `tab.screencast` 都是属性返回的子对象。

---

## 1. 连接已运行中的 Chromium（BitBrowser 场景）

### 1.1 构造参数

```python
Chromium(addr_or_opts=None, session_options=None)          # _base/chromium.py:39,57
ChromiumPage(addr_or_opts=None, tab_id=None, timeout=None) # _pages/chromium_page.py:21,35（timeout 即将废弃）
```

`addr_or_opts` 支持的取值（`handle_options`，`_base/chromium.py:457-485`）：

| 传入值 | 处理逻辑 |
|---|---|
| `None` | 自动启动新浏览器（auto_port 模式随机端口） |
| `ChromiumOptions` 对象 | 直接使用 |
| **`str` 且含 `:`** | `ChromiumOptions().set_address(addr_or_opts)` —— **传 `'127.0.0.1:9222'` 完全可以** |
| `int` | `set_local_port(port)` → `127.0.0.1:{port}` |
| 其它 | `ValueError` |

`set_address`（`_configs/chromium_options.py:340-350`）还会把 `localhost` 换成 `127.0.0.1`、剥掉 `http://` 前缀；若以 `ws:`/`wss:` 开头，则把整个 ws 地址存入 `ws_address`（→ 直连 ws 模式，见第 13 节），地址取 `urlparse(address).netloc`。

### 1.2 连接流程（`run_browser`，`_base/chromium.py:488-524`）

1. 若配了 `ws_address` → 直接用 `Driver` 走 websocket 拿 `Target.getTargets`；若该 ws 地址**不含** `'devtools/browser'`（即页面级 ws），标记 `ws_only=True`。
2. 否则先 `connect_browser(opt)`（`_functions/browser.py:24-59`）：`port_is_using` 探测端口；端口被占用或 `existing_only` 时用 `test_connect`（HTTP GET `http://ip:port/json`，**要求至少存在一个 page/webview 类型 tab**）判定接管成功，否则抛 `BrowserConnectError`。
3. 再 GET `http://{address}/json/version`（`requests.Session`，`trust_env=False`、`keep_alive=False`、`Connection: close`）取 `webSocketDebuggerUrl`，`browser_id = url.split('/')[-1]`；headless 判定：`'headless' in json['User-Agent'].lower()`。
4. 若 `/json/version` 拿不到 `webSocketDebuggerUrl`（如端口被非调试服务占用）→ `BrowserConnectError`（`BROWSER_NOT_FOR_CONTROL`）。

浏览器级 ws 地址：`self._ws_address = options.ws_address or f'ws://{self.address}/devtools/browser/{self.id}'`（`chromium.py:81-82`），由 `BrowserDriver` 持有。

### 1.3 Chromium 对象的属性/方法（确切签名）

```python
# 属性
id: str                    # 浏览器 id（webSocketDebuggerUrl 最后一段）
address: str               # '127.0.0.1:9222'
version: str               # Browser.getVersion 的 product
user_data_path: str        # 只读
process_id: Optional[int]  # SystemInfo.getProcessInfo 中 browser 进程
timeout: float             # = timeouts.base
timeouts: Timeout          # Timeout(base, page_load, script)，.as_dict 可转 dict
load_mode: Literal['none','normal','eager']
download_path: str
set: BrowserSetter
states: BrowserStates
wait: BrowserWaiter
tabs_count: int            # 只统计 type in ('page','webview') 且非 devtools://
tab_ids: List[str]         # 非 ws_only：GET /json 的 'id'；ws_only：Target.getTargets 的 'targetId'
latest_tab: Union[MixTab, str]  # = _get_tab(self.tab_ids[0], as_id=not Settings.singleton_tab_obj)
                               # 默认 singleton_tab_obj=True → 返回 MixTab 对象

# 方法
cookies(all_info: bool = False) -> CookiesList          # Storage.getCookies；all_info=False 只留 name/value/domain
new_tab(url=None, new_window=False, background=False, new_context=False) -> MixTab   # Target.createTarget
get_tab(id_or_num=None, title=None, url=None, tab_type='page') -> MixTab            # 参数互斥：id_or_num 非 None 时忽略其余
get_tabs(title=None, url=None, tab_type='page') -> List[MixTab]                     # title/url 均为模糊匹配（in）
close_tabs(tabs_or_ids, others=False) -> None            # 可传 str id / ChromiumTab / 列表元组
activate_tab(id_ind_tab) -> None                         # int 序号（1 起，可负数）或 id 或 Tab 对象；Target.activateTarget
reconnect() -> None                                      # 断开重连浏览器级 driver
clear_cache(cache=True, cookies=True) -> None            # Network.clearBrowserCache / Storage.clearCookies
quit(timeout=5, force=False, del_data=False) -> None     # Browser.close + 停 driver；force=True 时 psutil 杀进程；仅 127.0.0.1 生效
```

> 注意：`ChromiumPage.quit(timeout=5, force=True, del_data=False)`（`chromium_page.py:127`）默认 `force=True`，与 Chromium 不同。

### 1.4 Tab 对象（ChromiumTab / MixTab / ChromiumPage 共用 ChromiumBase）的常用 API

```python
# 属性（_pages/chromium_base.py）
title: str            # Target.getTargetInfo 的 targetInfo.title
url: str              # Target.getTargetInfo 的 targetInfo.url
html: str             # wait.doc_loaded() 后 DOM.getOuterHTML(objectId=self._root_id)
json: Union[dict,None]# 注意：解析页面内第一个 <pre> 元素的文本（self('t:pre', timeout=.5).text）！不是页面 JSON，普通页面返回 None
tab_id: str           # = driver.id（CDP targetId）
active_ele: ChromiumElement  # document.activeElement
load_mode, user_agent, upload_list, session, timeout, timeouts, browser, driver
wait / set / actions / listen / states / scroll / rect / console / screencast   # 挂件

# 方法
get(url, show_errmsg=False, retry=None, interval=None, timeout=None) -> Union[None, bool]
    # retry/interval 默认取 self.retry_times/retry_interval；Page.navigate + 等加载；返回 url 是否可用
refresh(ignore_cache=False) -> None        # Page.reload + wait.load_start()
forward(steps=1) / back(steps=1) -> None   # Page.getNavigationHistory / navigateToHistoryEntry（跳过同 url 记录）
stop_loading() -> None                     # Page.stopLoading
run_cdp(cmd, **cmd_args) -> dict           # 直接执行 CDP（见第 4 节）
run_cdp_loaded(cmd, **cmd_args) -> dict    # 先 wait.doc_loaded() 再执行
run_js(script, *args, as_expr=False, timeout=None) -> Any        # 支持文件路径；超时取 timeouts.script
run_js_loaded(script, *args, as_expr=False, timeout=None) -> Any
run_async_js(script, *args, as_expr=False) -> None
cookies(all_domains=False, all_info=False) -> CookiesList       # Network.getCookies / Storage.getCookies（见第 5 节）
ele(locator, index=1, timeout=None) / eles(locator, timeout=None)          # 见第 2 节
s_ele(locator=None, index=1, timeout=None) / s_eles(locator, timeout=None) # SessionElement 模式（lxml 解析）
get_frame(loc_ind_ele, timeout=None) -> ChromiumFrame            # 见第 10 节
get_frames(locator=None, timeout=None) -> ChromiumElementsList
get_screenshot(path=None, name=None, as_bytes=None, as_base64=None,
               full_page=False, left_top=None, right_bottom=None) -> Union[str, bytes]
    # as_bytes/as_base64 可传 True 或 'jpg','jpeg','png','webp'；full_page=True 用 captureBeyondViewport
session_storage(item=None) / local_storage(item=None)
add_init_js(script) -> str / remove_init_js(script_id=None)     # Page.addScriptToEvaluateOnNewDocument
clear_cache(session_storage=True, local_storage=True, cache=True, cookies=True)
disconnect() / reconnect(wait=0)                                 # 断开/重连本 tab 的 driver
handle_alert(accept=True, send=None, timeout=None, next_one=False)  # 见第 7 节
remove_ele(loc_or_ele) / add_ele(html_or_info, insert_to=None, before=None)
save(path=None, name=None, as_pdf=False, **kwargs)               # 保存网页/mhtml/pdf
close()          # ChromiumTab.close(others=False)；ChromiumPage.close() 关闭当前 tab（不关浏览器）
quit(...)        # 仅 ChromiumPage / Chromium 有
```

**没有 `id` 属性（tab 上用 `tab_id`）；没有 `screenshot` 别名（是 `get_screenshot`）；`json` 是属性不是方法，且语义特殊。**

---

## 2. 元素查找与 Element 对象

### 2.1 查找方法（`_pages/chromium_base.py:429-444`）

```python
ele(locator, index=1, timeout=None)  -> ChromiumElement | ChromiumFrame | NoneElement
eles(locator, timeout=None)          -> ChromiumElementsList
s_ele(locator=None, index=1, timeout=None) -> SessionElement（lxml 静态解析，不实时）
s_eles(locator, timeout=None)        -> SessionElementsList
page(locator, index=1, timeout=None) # __call__ 别名，等价 ele()
```

`index` 从 1 开始，可为负数（倒数第几个）；`index=None` 语义＝eles。找不到：单元素返回 `NoneElement`（假值对象），多元素返回空 `ChromiumElementsList`；若 `Settings.raise_when_ele_not_found=True` 或 `_ele(..., raise_err=True)` 则抛 `ElementNotFoundError`。

### 2.2 locator 字符串格式（`_functions/locator.py:96-206, 523-549`）

| 写法 | 含义 |
|---|---|
| `'text'`（裸文本） | 文本模糊：`//*/text()[contains(., "text")]/..` |
| `'text=xxx'` / `'text:xxx'` / `'text^xxx'` / `'text$xxx'` | 文本精确 / 包含 / 开头 / 结尾 |
| `'xpath://...'`、`'x:'`、`'x='` | XPath（页面级 DOM.performSearch 也用 CSS 化转换） |
| `'css:...'`、`'c:'`、`'c='` | CSS selector |
| `'#id'` / `'.class'` | 转成 `@id=` / `@class=`（属性精确匹配） |
| `'@name=value'`、`'@name:value'`(包含)、`'@name^'`、`'@name$'` | 属性匹配 |
| `'@@a=1@b=2'`（且）、`'@|a=1@b=2'`（或）、`'@!a=1'`（排除） | 多属性 |
| `'tag:div'`、`'t:div'`、`'tag=div'` | 标签名 |
| selenium 风格元组 `('id','xxx')`、`('xpath',...)`、`('css selector',...)` 等 | `translate_loc` 支持（`locator.py:439-474`） |
| 直接传 `ChromiumElement`/`ChromiumFrame` 对象 | 原样返回 |

实现要点：`_find_elements`（`chromium_base.py:446-508`）用 `DOM.performSearch(query=loc, includeUserAgentShadowDOM=True)` 在超时窗口内反复轮询直到命中；元素内查找 `find_by_xpath`/`find_by_css`（`chromium_element.py:971-1075`）用 `Runtime.callFunctionOn` + JS 的 `document.evaluate`/`querySelector`。

### 2.3 ChromiumElement 常用成员（`_elements/chromium_element.py`）

```python
# 属性
tag, html, inner_html, attrs(dict), text, raw_text(=innerText), value(=property('value')),
link, css_path, xpath, comments, child_count,
set(ChromiumElementSetter), states(ElementStates), pseudo, rect(ElementRect),
sr/shadow_root, scroll(ElementScroller), click(Clicker!), wait(ElementWaiter), select(SelectElement)

# 方法
click -> 注意：click 是属性，返回 Clicker 对象；ele.click() 即 Clicker.__call__ -> left()
    Clicker: __call__(by_js=False, timeout=1.5, wait_stop=True)
             left(by_js=False, timeout=1.5, wait_stop=True)   # 滚动到可见→等停止移动→Input.dispatchMouseEvent pressed/released
             right() / middle(get_tab=True) / at(offset_x=None, offset_y=None, button='left', count=1) / multi(times=2)
             to_download(save_path=None, rename=None, suffix=None, new_tab=None, by_js=False, timeout=None)
             to_upload(file_paths, by_js=False)               # 见第 8 节
             for_new_tab(by_js=False, timeout=3)              # 点击并等待新 tab，返回新 MixTab
             for_url_change(text=None, exclude=False, ...) / for_title_change(...)
input(vals, clear=False, by_js=False) -> self    # 文件输入自动转 DOM.setFileInputFiles（见第 8 节）
clear(by_js=False) -> self
hover(offset_x=None, offset_y=None) -> self      # actions.move_to(duration=.1)
drag(offset_x=0, offset_y=0, duration=.5) / drag_to(ele_or_loc, duration=.5)
attr(name) -> str|None      # href/src 自动转绝对链接；'text'/'innerText'/'html'/'innerHTML' 有特殊处理
property(name) / remove_attr(name) / style(style, pseudo_ele='')
src(timeout=None, base64_to_bytes=True) / save(path=None, name=None, timeout=None, rename=True)
get_screenshot(path=None, name=None, as_bytes=None, as_base64=None, scroll_to_center=True)
run_js(script, *args, as_expr=False, timeout=None) / run_async_js(...)
ele/eles/s_ele/s_eles(locator, ...)              # 元素内查找
parent(level_or_loc=1, index=1, timeout=0) / child / prev / next / before / after
children / prevs / nexts / befores / afters      # 复数版本
check(uncheck=False, by_js=False) / focus() / over(timeout=None) / offset(locator=None, x=None, y=None, timeout=None)
east/south/west/north(loc_or_pixel=None, index=1)  # 按屏幕方向找元素
# 元素等待（ElementWaiter）
ele.wait.displayed(timeout=None, raise_err=None) / hidden / deleted / enabled / disabled / covered / not_covered
ele.wait.clickable(wait_moved=True, timeout=None, raise_err=None) / has_rect / stop_moving(timeout=None, gap=.1, raise_err=None)
ele.wait(second, scope=None)                     # 固定睡眠
# 元素状态（ElementStates）
ele.states.is_displayed / is_enabled / is_checked / is_selected / is_alive / is_in_viewport
       / is_whole_in_viewport / is_covered / is_clickable / has_rect
# 元素 rect（ElementRect，_units/rect.py）
ele.rect.location / size / midpoint / click_point / corners / viewport_location / viewport_midpoint
       / viewport_click_point / viewport_corners / screen_location / screen_midpoint / screen_click_point / scroll_position
```

---

## 3. 动作链 Actions（`_units/actions.py`）

```python
tab.actions -> Actions（首次访问会 wait.doc_loaded()，_pages/chromium_base.py:255-260）

move_to(ele_or_loc, offset_x=None, offset_y=None, duration=.5) -> self
    # ele_or_loc: 元素对象/定位符/坐标 (x,y)（此时作为绝对页面坐标+offset）；先 scroll.to_see 再换算 client 坐标，然后 move()
move(offset_x=0, offset_y=0, duration=.5) -> self
    # 相对当前光标移动。注意：没有 steps 参数！内部按 num=int(duration*50) 插值，
    # 每步 ~20ms 发一次 Input.dispatchMouseEvent(type='mouseMoved')，duration 决定步数与速度
click(on_ele=None, times=1) -> self        # hold+wait(.05)+release（左键）
r_click(on_ele=None, times=1) / m_click(on_ele=None, times=1)
hold(on_ele=None) / release(on_ele=None) / r_hold / r_release / m_hold / m_release
scroll(delta_y=0, delta_x=0, on_ele=None) -> self
    # Input.dispatchMouseEvent(type='mouseWheel', deltaX=delta_x, deltaY=delta_y) —— 注意参数顺序 delta_y 在前！
up(pixel) / down(pixel) / left(pixel) / right(pixel)   # 等价 move(0,-pixel) 等
key_down(key) / key_up(key) -> self        # 修饰符（CTRL/ALT/SHIFT/META）自动累计进 self.modifier
type(keys, interval=0) -> self             # Input.dispatchKeyEvent 逐字符；支持 Keys 常量
input(text) -> self                        # input_text_or_keys
drag_in(ele_or_loc, files=None, text=None, title=None, baseURL=None) -> self
    # Input.dispatchDragEvent dragEnter + drop；files 时 items=[{'mimeType':'text/plain','data':path}]
wait(second, scope=None) -> self           # 调用 owner.wait(second, scope)
```

playwright 的 `mouse.move(x, y, steps=N)` 没有 1:1 的 steps 参数，对应为 `actions.move(offset_x, offset_y, duration)`（`duration ≈ steps * 0.02`），或 `actions.move_to((x, y), duration=...)` 移动绝对坐标。

---

## 4. 直接执行 CDP 命令

**有，且是公开 API**（`_pages/chromium_base.py:377-393`）：

```python
tab.run_cdp(cmd: str, **cmd_args) -> dict        # 出错抛 CDPError 等（raise_error 映射，_functions/tools.py:162-199）
tab.run_cdp_loaded(cmd, **cmd_args) -> dict      # 先 wait.doc_loaded()
browser._run_cdp(cmd, **cmd_args)                # Chromium 私有版本（Target.* 等浏览器级命令）
```

- 底层：`Driver.run(_method, sessionId=None, **kwargs)`（`_base/driver.py:140-156`），拼 `{'method','params','sessionId'}` 走 websocket 同步等结果；内部支持 `_timeout` 关键字（默认 `Settings.cdp_timeout=30`）。
- **可以执行 `Input.dispatchTouchEvent`**：`tab.run_cdp('Input.dispatchTouchEvent', type='touchStart', touchPoints=[{'x':..,'y':..}])` 等。源码里唯一的特殊处理在 `Driver._send`（`driver.py:76-77`）：若页面有 alert 未处理，`Input.`/`Runtime.` 开头的命令会立即返回 `{'error':'alert exists.'}` 而不是挂死（`raise_error` 映射为 `AlertExistsError`）。
- 库内没有内置 touch 封装（Actions 只用 mouse 事件），触摸操作必须走 run_cdp。

---

## 5. Cookie 操作

```python
# 读取（_pages/chromium_base.py:418-427）
tab.cookies(all_domains=False, all_info=False) -> CookiesList
    # all_domains=False → Network.getCookies（当前域）；True → Storage.getCookies（全部域）
    # all_info=False → [{'name','value','domain'}]；True → CDP 原始完整字段
    #   （name/value/domain/path/expires/httpOnly/secure/session/sameSite/priority/size/partitionKey... 视 CDP 返回）
CookiesList(list 子类) 额外方法：.as_dict() -> {name: value}、.as_str() -> 'n=v; n2=v2'、.as_json()

browser.cookies(all_info=False) -> CookiesList   # Storage.getCookies，all_info=False 只留 name/value/domain

# 写入（_units/cookies_setter.py + _functions/cookies.py）
tab.set.cookies(...)        # CookiesSetter 可调用对象：set_tab_cookies(page, cookies)
browser.set.cookies(...)    # BrowserCookiesSetter：set_browser_cookies → Storage.setCookies（必须带 domain 或 url，否则 ValueError）
tab.set.cookies.remove(name, url=None, domain=None, path=None)   # Network.deleteCookies（无 url/domain 时用当前页 url）
tab.set.cookies.clear()     # Network.clearBrowserCookies；browser.set.cookies.clear() → Storage.clearCookies
```

`set.cookies(...)` 接受的输入格式（`cookies_to_tuple`，`_functions/cookies.py:45-69`）：单个 dict（含 `name`/`value`）、dict 列表/元组、`'name=value; name2=value2'` 字符串、`http.cookiejar.Cookie` 对象、CookieJar。dict 支持的键：`name, value, domain, path, expires(时间戳 int/float 或 'Wdy, DD Mon YYYY HH:MM:SS GMT' 字符串), expiry(同 expires 别名), secure, httpOnly, sameSite('None'/'Lax'/'Strict'), priority('Low'/'Medium'/'High'), sourceScheme, url`。`__Host-`/`__Secure-` 前缀有自动修正（path='/'、secure=True）。

---

## 6. 等待机制（`_units/waiter.py`）

`tab.wait` 返回 `BaseWaiter`（ChromiumTab 是 `TabWaiter`，ChromiumPage 是 `ChromiumPageWaiter`）：

```python
# BaseWaiter（页/tab 通用）
wait.ele_deleted(loc_or_ele, timeout=None, raise_err=None)
wait.ele_displayed(loc_or_ele, timeout=None, raise_err=None)
wait.ele_hidden(loc_or_ele, timeout=None, raise_err=None)
wait.eles_loaded(locators, timeout=None, any_one=False, raise_err=None)  # 支持单个或列表定位符
wait.load_start(timeout=None, raise_err=None)     # 等待 _is_loading 变为 True（开始加载）
wait.doc_loaded(timeout=None, raise_err=None)     # 等待 _is_loading 变为 False（加载完成）
wait.url_change(text, exclude=False, timeout=None, raise_err=None)   # url 包含 text
wait.title_change(text, exclude=False, timeout=None, raise_err=None)
wait.upload_paths_inputted() -> bool
wait.download_begin(timeout=None, cancel_it=False) -> DownloadMission|bool|dict
wait(second, scope=None)                          # __call__ 睡眠

# TabWaiter 额外
wait.downloads_done(timeout=None, cancel_if_timeout=True)
wait.alert_closed(timeout=None)

# ChromiumPageWaiter 额外（转发到 browser）
page.wait.new_tab(timeout=None, raise_err=None) -> str|False     # 见第 9 节
page.wait.download_begin(...) / page.wait.all_downloads_done(...)

# BrowserWaiter（browser.wait）
browser.wait.new_tab(timeout=None, curr_tab=None, raise_err=None) -> str|False
browser.wait.download_begin(timeout=None, cancel_it=False)
browser.wait.downloads_done(timeout=None, cancel_if_timeout=True)
```

**注意：没有 `load_complete` 方法，对应物是 `doc_loaded()`。** 所有 `raise_err=None` 均遵循 `Settings.raise_when_wait_failed`（默认 False，超时返回 False 不抛异常）。

---

## 7. 对话框（alert/confirm/prompt）处理

DrissionPage 4.x **没有事件回调式 dialog API**（无 page.on('dialog')），是"自动处理 + 阻塞处理"模型：

```python
# 方式 1：自动处理（页面级，_units/setter.py:209-210）
tab.set.auto_handle_alert(on_off=True, accept=True)
    # on_off=True → _alert.auto = accept(True 确认/False 取消)；on_off=None → 恢复不自动处理；on_off=False → 'close'（按取消）
# 全局默认：Settings.set_auto_handle_alert(accept=True)（_functions/settings.py:55-57）
# 浏览器级：browser.set.auto_handle_alert(on_off=True, accept=True)

# 方式 2：出现后手动处理（_pages/chromium_base.py:688-717）
text = tab.handle_alert(accept=True, send=None, timeout=None, next_one=False)
    # 阻塞等待 alert 出现（默认等 self.timeout 秒），返回 alert 文本(str)；没等到返回 False
    # accept=True/False 确认/取消；accept=None 不按键只取文本；send 填充 prompt；next_one=True 预登记处理"下一个"alert

# 状态与等待
tab.states.has_alert -> bool
tab.wait.alert_closed(timeout=None)
```

实现：`_driver_init` 注册 `Page.javascriptDialogOpening/Closed` 回调（`chromium_base.py:116-117`），alert 打开时 `_on_alert_open`（719-735 行）根据 `_alert.auto` → 全局 `Settings.auto_handle_alert` → `handle_next` 顺序自动处理；底层走 `Page.handleJavaScriptDialog`。

---

## 8. 下载与文件上传

**上传（两条等价路径，最终都走 `DOM.setFileInputFiles`）：**

```python
# 路径 A（推荐，`_elements/chromium_element.py:547-549, 678-683`）：
ele = tab.ele('input[type=file]')   # 或任意 file input
ele.input('/path/to/a.txt')         # input() 检测到 type=file 时自动调用 _set_file_input
                                   # 支持：str（可用 \n 分隔多个路径）、list/tuple 路径；内部 Path(i).absolute() 后
                                   # tab.run_cdp('DOM.setFileInputFiles', files=[...], backendNodeId=ele._backend_id)

# 路径 B（拦截文件选择框，`_units/setter.py:198-207` + clicker.py:177-180）：
tab.set.upload_files(['/path/a.txt', '/path/b.txt'])   # 开 Page.setInterceptFileChooserDialog + 回调
ele.click()                                            # 触发 fileChooserOpened → _onFileChooserOpened 填文件
# 或一步：ele.click.to_upload(file_paths, by_js=False)  # = set.upload_files + left() + wait.upload_paths_inputted()
```

**下载：**

```python
tab.set.download_path(path)                 # 先设下载目录（否则 wait.download_begin 抛 RuntimeError）
tab.wait.download_begin(timeout=None, cancel_it=False) -> DownloadMission   # 等一次下载开始
tab.wait.downloads_done(timeout=None, cancel_if_timeout=True)               # 等本 tab 下载全部完成
ele.click.to_download(save_path=None, rename=None, suffix=None, new_tab=None, by_js=False, timeout=None) -> DownloadMission
DownloadMission: .wait(show=True, timeout=None, cancel_if_timeout=True) / .cancel() / .rate / .is_done
```

---

## 9. 新标签页

**`listen.start('new_tab')` 不存在** —— `tab.listen` 是网络数据包监听（Network 事件），与标签页无关。新 tab 检测走 wait 轮询：

```python
# 等待新 tab 出现（推荐，_units/waiter.py:29-45 / 269-270）
new_id = browser.wait.new_tab(timeout=None, curr_tab=None, raise_err=None)   # 返回新 tab id(str)，超时 False
new_id = page.wait.new_tab(timeout=None, raise_err=None)                     # ChromiumPage 便捷转发
# 实现：轮询 browser._newest_tab_id（Target.targetCreated 回调里更新），与 curr_tab 不同即命中

# 主动开新 tab（_base/chromium.py:188-189, 305-336）
new_tab = browser.new_tab(url=None, new_window=False, background=False, new_context=False)  # Target.createTarget
# 点击后等新 tab（clicker.py:182-188）
new_tab = ele.click.for_new_tab(by_js=False, timeout=3)     # 返回新 MixTab
new_tab = ele.click.middle(get_tab=True)                    # 中键打开
```

---

## 10. 帧（iframe）处理

```python
# 获取 frame 对象（_functions/elements.py:305-338；chromium_base.py:616-622）
frame = tab.get_frame(loc_ind_ele, timeout=None)
    # loc_ind_ele 支持：
    #   str 定位符（'css:...'/'xpath:...' 等 is_str_loc 形式）→ 按定位符找 iframe/frame 元素
    #   裸字符串 → 当作 name 或 id：xpath://*[(name()="iframe" or name()="frame") and (@name=".." or @id="..")]
    #   int 序号（从 1 开始）→ 定位 '@|tag():iframe@|tag():frame' 的第 index 个
    #   tuple 定位符 / ChromiumFrame 对象
frame = tab.get_frames(locator=None, timeout=None)   # 默认 xpath://*[name()="iframe" or name()="frame"]，返回列表

# 自动转换：tab.ele() 找到的 iframe/frame 元素在 _make_ele（chromium_element.py:1147-1153）中自动包装成 ChromiumFrame
# 元素也有：ele.get_frame(loc_or_ind, timeout=None)（_base/base.py:72-76）
```

**`ChromiumFrame` 本身是 `ChromiumBase` 子类**（`_pages/chromium_frame.py`），拿到 frame 后直接在其内操作：

```python
frame.ele('css:#btn') / frame.eles(...) / frame.run_js(...) / frame('t:div')
frame.title / frame.url / frame.html / frame.inner_html / frame.attrs
frame.wait / frame.set / frame.states / frame.listen(FrameListener) / frame.rect / frame.scroll / frame.refresh()
frame.parent() / prev() / next() / before() / after()   # 对 iframe 元素本身
```

同域 iframe 走目标页 driver + `contentDocument` backendNodeId；异域 iframe 用独立 target driver（`frameId`），刷新/导航时自动重连（`_reload`、`Inspector.detached` 回调）。

---

## 11. ChromiumOptions（`_configs/chromium_options.py`）

```python
co = ChromiumOptions(read_file=True, ini_path=None)
co.set_browser_path(path)                  # _browser_path = str(path)
co.set_user_data_path(path)                # set_argument('--user-data-dir', path) + 记录 _user_data_path；并置 _auto_port=False
co.set_argument(arg, value=None)           # 追加 '--arg' 或 '--arg=value'；arg=='--headless' 特殊：value None→'new'，'false'→关闭
co.set_address(address)                    # 'ip:port' / 'http://ip:port'（剥前缀）/ 'ws://...'（进 ws_address 直连模式）
co.set_local_port(port)                    # address='127.0.0.1:{port}'
co.set_timeouts(base=None, page_load=None, script=None)
co.headless(on_off=True)                   # set_argument('--headless', 'new' if on_off else False)
co.no_imgs(on_off=True)                    # set_argument('--blink-settings=imagesEnabled=false', ...)
co.no_js(on_off=True) / mute(on_off=True) / incognito(on_off=True) / ignore_certificate_errors(on_off=True)
co.set_load_mode(value)                    # 'normal' | 'eager' | 'none'
co.set_proxy(proxy) / set_user_agent(ua) / set_user(user='Default')
co.set_download_path(path) / set_tmp_path(path) / set_cache_path(path)
co.existing_only(on_off=True)              # 只连已存在浏览器，不自动启动（配合接管已运行浏览器）
co.auto_port(on_off=True, scope=None)      # 随机端口模式
co.new_env(on_off=True) / use_system_user_path(on_off=True)
co.add_extension(path) / set_pref(arg, value) / set_flag(flag, value=None) / set_retry(times=None, interval=None)
co.save(path=None) / save_to_default()
# 常用组合：co = ChromiumOptions().set_address('127.0.0.1:9222')（端口被占用即接管现有浏览器）
```

---

## 12. 连接已有浏览器的坑（源码层面的结论）

1. **浏览器必须开 `--remote-debugging-port=9222`**。`connect_browser`（`_functions/browser.py:24-59`）先 `port_is_using`（TCP 探测），端口占用 → `test_connect` GET `http://ip:port/json` 且**必须至少有一个 page/webview 类型的 tab**（`test_connect` 内遍历 `r.json()` 找 `type in ('page','webview')`，`browser.py:176-194`），否则 `BrowserConnectError`。→ 若 BitBrowser 打开着但调试端口里暂时没有 page 型 target（全是后台/扩展页），会连不上。
2. **`--remote-allow-origins` 不是必需的**：`Driver.start` 用 `websocket.create_connection(self.address, enable_multithread=True, suppress_origin=True)`（`_base/driver.py:161`），`suppress_origin=True` 不发 Origin 头，绕开了新版 Chrome 的 403 校验。若收到 `'Handshake status 403 Forbidden'`，源码会抛 `EnvironmentError`（提示 UPGRADE_WS，`driver.py:162-166`）——旧版本 DrissionPage 才需要 `--remote-allow-origins=*`。
3. **地址解析逻辑**（`handle_options`→`set_address`→`run_browser`）：`'127.0.0.1:9222'` → `set_address`（剥 http、localhost 归一）→ `run_browser` GET `http://{address}/json/version` 取 `webSocketDebuggerUrl`，`browser_id = url.split('/')[-1]`，浏览器级 ws 拼为 `ws://{address}/devtools/browser/{browser_id}`（`chromium.py:81-82`）。`/json/version` 无 `webSocketDebuggerUrl`（端口被非调试服务占用）→ `BrowserConnectError(BROWSER_NOT_FOR_CONTROL)`。
4. **连接已有浏览器时不要设 user_data_path**：`Chromium.__init__` 有一段"环境不符就 quit 重开"的逻辑（`chromium.py:86-102`）：条件 `(not ws_only and (not ua_set and headless 状态不一致)) or (is_exists and new_env)` 会先 `quit()` 再重启接管。**避免设置 `--user-agent`、`new_env()`、或与现有 headless 状态不一致的 `--headless`**，否则你的 BitBrowser 会被关掉重开。
5. **接管后 `version`/`process_id` 通过 CDP 查询**（`Browser.getVersion`、`SystemInfo.getProcessInfo`），`quit(force=True)` 在 `address.startswith('127.0.0.1')` 时用 psutil 杀进程（`chromium.py:253-299`）——调 `quit()` 会**真的关掉 BitBrowser**，封装层要小心。
6. 传 `'127.0.0.1:9222'` 字符串时若端口**没被占用**且未 `existing_only()`，DrissionPage 会尝试**自己启动**浏览器（`get_launch_args` 自动补 `--user-data-dir` 临时目录 + `--remote-debugging-port`）。

---

## 13. CDP websocket 直接使用

**有底层封装类，可直接用 ws url 连接：**

```python
from DrissionPage._base.driver import Driver, BrowserDriver

d = Driver(_id, address, owner=None)
    # address 传 ws://...；内部 websocket.create_connection(address, enable_multithread=True, suppress_origin=True)
    # 自动起两个 daemon 线程：_recv_loop（收消息）、_handle_event_loop（派发事件）
d.run(_method, sessionId=None, **kwargs) -> dict     # 同步发 CDP 命令等结果；内部 _timeout 参数，默认 30s
d.set_callback(event, callback, immediate=False)     # 注册 CDP 事件回调（如 'Page.javascriptDialogOpening'）
d.start() / d.stop() / d.is_running / d.session_id
BrowserDriver.get(url) -> requests.Response          # 静态 HTTP GET（/json 用）

# 浏览器级：BrowserDriver(id, ws_address, owner)，按 id 单例（BROWSERS dict）
```

- **也必须能走 http 发现路径**：高层流程是 `http://host:port/json`（`tab_ids`、`_connect_browser`、`test_connect`）与 `http://host:port/json/version`（browser_id）并用；但 `ChromiumOptions().set_address('ws://host:port/devtools/browser/xxx')` 可完全绕过 http 进入 `ws_only` 模式（此时 `tab_ids` 走 `Target.getTargets`，tab driver 用 `Target.attachToTarget(flatten=True)` 建 session，`chromium.py:398-408, 170-177`）。
- 依赖：`websocket-client`（`from websocket import ...`）、`requests`。

---

## 14. 线程 / 同步模式注意点

- **整体是同步阻塞模型**：每次 `run_cdp`/`run_js` 同步等 websocket 结果（`Driver._send` 用 `method_results[id]` 队列 + 0.2s 轮询）。
- **websocket 层支持多线程**：`create_connection(..., enable_multithread=True)`，且每次命令有独立递增 id 与结果队列，并发 send 在传输层可行。
- **对象层是单例共享，不是线程安全的**：
  - `Chromium` 按 browser_id 全局单例（`_BROWSERS`，创建时有 `Lock`）；`ChromiumPage` 按 browser 单例（`_PAGES`）；`ChromiumTab` 按 tab_id 单例（受 `Settings.singleton_tab_obj=True` 控制）。→ 多个线程拿到的**是同一个对象**，共享同一 `Driver`。
  - `ChromiumBase` 的可变状态（`_is_loading`、`_ready_state`、`_root_id`、`_upload_list`、Alert 状态）没有锁保护；`Driver.alert_flag` 也是单份。并发操作同一 tab 会互相踩状态。
- **实践结论（与官方文档一致）**：一个线程持有一个 Tab/Page 对象、各自顺序操作；不同线程不要共享同一个 tab 对象；若要真并行，应使用不同浏览器实例（不同端口/`new_env`），或为每个线程单独 `ChromiumPage('ip:port')`（同一浏览器下页面对象仍是同一个，避免并发用同一 tab）。
- 无 async/await 版本；`run_async_js` 只是不等待结果（`_timeout=0`），非真正并发执行模型。

---

## 总结：playwright → DrissionPage 兼容层映射表

| playwright | DrissionPage 4.1.1.4 | 备注 |
|---|---|---|
| `page.goto(url)` | `tab.get(url, timeout=...)` | 返回 bool 而非 Response；自带 retry |
| `page.evaluate(js, arg)` | `tab.run_js(js, *args, as_expr=False)` | 函数体用 `arguments[0]`；表达式用 `as_expr=True`；`ele.run_js` 同理 |
| `page.locator(sel).click()` / `page.click(sel)` | `tab.ele(sel).click()` | 内部等可见可点、滚动、模拟鼠标；`by_js=True` 走 JS click |
| `page.fill(sel, text)` | `tab.ele(sel).input(text, clear=True)` | |
| `page.type(sel, text)` | `tab.ele(sel).input(text)` | 非 clear 时逐字符（Input.dispatchKeyEvent） |
| `page.inner_text(sel)` / `text_content` | `tab.ele(sel).text` / `.raw_text` | |
| `page.get_attribute(sel, name)` | `tab.ele(sel).attr(name)` | href/src 返回绝对 URL |
| `page.title()` / `page.url` | `tab.title` / `tab.url` | 属性不是方法 |
| `page.content()` | `tab.html` | |
| `page.screenshot(path=...)` | `tab.get_screenshot(path=..., full_page=False)` | `as_bytes='png'`/`as_base64=True` 对应字节/base64 返回 |
| `locator.screenshot()` | `ele.get_screenshot(...)` | |
| `page.wait_for_selector(sel, state='visible')` | `tab.wait.ele_displayed(sel)` 或 `ele.wait.displayed()` | state='hidden'→`ele_hidden`；attached→`eles_loaded` |
| `page.wait_for_load_state('load'/'domcontentloaded')` | `tab.wait.doc_loaded()` | **没有 load_complete 方法** |
| `page.wait_for_load_state('networkidle')` | `tab.listen.start(); tab.listen.wait_silent(timeout=...)` | 近似实现（监听 Network 事件计数归零）；无原生 networkidle |
| `page.wait_for_timeout(ms)` | `tab.wait(seconds)` | |
| `page.wait_for_function(js)` | 循环 `tab.run_js(js)` 直到真值 | 无内置方法 |
| `page.mouse.move(x, y, steps=N)` | `tab.actions.move(dx, dy, duration≈N*0.02)` 或 `actions.move_to((x,y), duration=...)` | **无 steps 参数**，duration 控制插值步数 |
| `page.mouse.click(x, y)` | `tab.actions.click((x, y))` | 坐标形式 move_to+click |
| `page.mouse.down()/up()` | `tab.actions.hold()/release()` | |
| `page.mouse.wheel(dx, dy)` | `tab.actions.scroll(delta_y=dy, delta_x=dx)` | 注意参数顺序 |
| `page.keyboard.type(text)` | `tab.actions.type(text, interval=)` | |
| `page.keyboard.press('Enter')` | `tab.actions.type(Keys.ENTER)` | `Keys` 常量在 `_functions/keys.py` |
| `page.keyboard.down/up(key)` | `tab.actions.key_down(key)/key_up(key)` | |
| `page.new_cdp_session().send(cmd, params)` | `tab.run_cdp(cmd, **params)` | 1:1；无独立 session 概念，用 tab 自身 session；浏览器级命令用 `browser._run_cdp`（私有） |
| `page.on('dialog')` | 无事件；`tab.set.auto_handle_alert(on_off, accept)` 或 `tab.handle_alert(accept, send, timeout)` | 阻塞式 |
| `page.on('console')` | `tab.console.start(); tab.console.messages()/wait()/steps()` | |
| `page.on('request'/'response')` | `tab.listen.start(targets, method, res_type); tab.listen.wait()/steps()` → DataPacket(request/response/body) | 网络监听，非事件回调 |
| `page.expect_popup()` / `context.wait_for_event('page')` | `browser.wait.new_tab(curr_tab=tab_id)` 或 `ele.click.for_new_tab()` | 轮询 `_newest_tab_id` |
| `context.new_page()` | `browser.new_tab(url=None, new_window=False, background=False, new_context=False)` | |
| `context.add_cookies([...])` | `tab.set.cookies([...])` / `browser.set.cookies([...])` | 字典键名兼容（name/value/domain/path/expires/secure/sameSite/priority） |
| `context.cookies()` | `tab.cookies(all_domains=True, all_info=True)` | all_info=True 才含 path/expires 等完整字段 |
| `page.frames` / `frame.frame_locator(sel)` | `tab.get_frame(loc_or_ind)` → `frame.ele(sel)` | ChromiumFrame 也是 ChromiumBase |
| `page.reload()` / `go_back()` / `go_forward()` | `tab.refresh()` / `tab.back()` / `tab.forward()` | |
| `page.bring_to_front()` | `tab.set.activate()`（TabSetter）或 `browser.activate_tab(tab_id)` | |
| `page.close()` | `tab.close()` | ChromiumPage.close() 只关当前 tab |
| `page.set_viewport_size()` | `tab.set.window.size(w, h)`（Browser.setWindowBounds）或 `run_cdp('Emulation.setDeviceMetricsOverride',...)` | 窗口级，无纯 viewport 设置 |
| `page.set_extra_http_headers()` | `tab.set.headers({...})` | Network.setExtraHTTPHeaders |
| `page.set_input_files(sel, files)` | `tab.ele(sel).input(files)`（file input 直接 DOM.setFileInputFiles）或 `tab.set.upload_files(files)`+click | 两条路都可行 |
| `page.expect_download()` | `ele.click.to_download(...)` / `tab.wait.download_begin()` + `downloads_done()` | |
| `page.route()`（请求拦截） | 无对应；仅 `tab.set.blocked_urls(urls)`（Network.setBlockedURLs） | 功能最弱的一项，需 run_cdp 扩展 |
| `browser.close()` | `browser.quit(timeout=5, force=..., del_data=...)` | force=True 会杀进程 |
| `frame` 级 `run_cdp` | `frame.run_cdp(cmd, **kwargs)`（同域/异域均可） | |

**需要变通的重点**：① `mouse.move` 无 steps（用 duration 换算）；② 无 dialog/console/request 事件回调（改自动处理/轮询/监听器）；③ 无 networkidle（listen.wait_silent 近似）；④ 无请求路由拦截（仅 blocked_urls）；⑤ `json` 属性语义与 playwright 不同；⑥ 截图方法是 `get_screenshot` 而非 `screenshot`；⑦ tab 上没有 `id`（用 `tab_id`）；⑧ 连接已有浏览器有"环境不符会被 quit 重开"的坑（勿设 UA/headless/new_env）；⑨ `Input.dispatchTouchEvent` 需自行通过 `tab.run_cdp` 发送，库无内置 touch 封装。
