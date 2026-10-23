# 外部浏览器依赖审计报告

**审计时间**: 2026-09-28  
**分支**: `codex/embedded-webview-v2`  
**提交**: `32e9d9e`

---

## 审计范围

本次审计针对以下外部浏览器依赖：
1. Cookie 续期浏览器服务（Playwright/DrissionPage/BitBrowser）
2. 滑块验证服务（Playwright/DrissionPage）
3. BitBrowser 配置与环境变量
4. Playwright/DrissionPage 直接导入

---

## 发现汇总

### 1. Cookie 续期浏览器服务

**模块**: `common/services/cookie_renew_browser_service.py`

**引用位置**:
- `websocket/_bootstrap.py:162` - `enable_local_browser_renew()`
- `websocket/app/api/routes/cookies_refresh.py` - HTTP API 端点
- `common/services/cookie_renew_api_service.py` - API 调用封装

**调用链**:
```
用户请求续期
  ↓
backend-web API
  ↓
websocket HTTP API (/internal/cookies/renew)
  ↓
cookie_renew_browser_service.renew()
  ↓
Playwright/DrissionPage/BitBrowser 启动浏览器
  ↓
打开 https://www.goofish.com/
  ↓
检测是否有登录 iframe
  ↓
如果有"快速进入"按钮，点击并获取新 Cookie
```

**触发场景**:
- Token 接口续期失败后的浏览器兜底
- 用户手动点击"续期 Cookie"按钮
- 定时任务检测 Cookie 即将过期

**本地客户端模式下是否需要**:
- ❌ **不需要**
- Electron 账号上下文已登录，无需浏览器续期
- Cookie 过期时应该提示用户在 Electron 重新登录

**替代方案**:
```python
# 在 Electron 模式下，Cookie 续期改为：
if electron_context.available:
    # 1. 打开账号上下文页面（如果未打开）
    await electron_context.open_account_context(
        account_id=account_id,
        url="https://www.goofish.com/",
        show=False
    )
    # 2. 等待页面刷新（登录态会自动延期）
    await asyncio.sleep(3)
    # 3. 不需要提取 Cookie（Python 层不持有）
    return {"success": True, "message": "Electron 账号上下文已刷新"}
```

**建议**:
- 🔵 **条件禁用** - 本地客户端模式下跳过浏览器续期
- 🟢 **保留代码** - 服务端模式仍需要
- 🟡 **后续优化** - 可考虑移除服务端模式改用 Electron Remote

---

### 2. 滑块验证服务

**模块**: `common/services/captcha/slider_stealth.py` 等

**引用位置**:
- `websocket/app/api/routes/internal.py` - `/internal/solve-captcha` 端点
- `common/services/im_token_api.py` - Token 刷新失败后触发
- `websocket/app/services/xianyu/cookie_token_manager.py` - IM Token 管理

**调用链**:
```
Token 刷新失败（返回 punish 链接）
  ↓
提取 punish URL
  ↓
调用 /internal/solve-captcha
  ↓
slider_stealth.solve()
  ↓
Playwright 启动浏览器
  ↓
打开 punish 页面
  ↓
等待把手出现 → 计算轨迹 → 拖动 → 验证成功
  ↓
获取新 Token/Cookie
```

**触发场景**:
- IM Token 刷新接口返回滑块验证
- 高频操作触发风控

**本地客户端模式下是否需要**:
- 🟡 **可能不需要**
- Electron 账号上下文已在浏览器中登录
- 如果触发滑块，用户可以在 Electron 窗口中手动完成
- **但**: 如果 Electron 窗口最小化或隐藏，用户看不到滑块

**替代方案**:
1. **用户手动验证**（推荐）
   - 检测到滑块时，显示 Electron 账号窗口
   - 提示用户"需要完成安全验证"
   - 用户在真实浏览器环境中手动拖动（更安全）

2. **CDP 注入脚本**（技术风险高）
   - 通过 CDP 在 Electron 页面注入拖动脚本
   - 风险：容易被检测为自动化

**建议**:
- 🟢 **保留代码** - 服务端模式仍需要
- 🔵 **Electron 模式改用手动验证** - 显示窗口让用户操作
- 🔴 **不建议 CDP 自动化** - 风控风险高

---

### 3. BitBrowser 配置

**环境变量**:
- `BITBROWSER_ENABLED` - 是否启用 BitBrowser
- `BITBROWSER_REQUIRED` - 是否必须使用 BitBrowser

**设置位置**:
- `electron/main.cjs:1954-1955` - 启动 Python runtime 时设置
- `common/db/local_sqlite.py` - 注释提及"强制本地客户端走 BitBrowser"

**引用位置**:
```bash
$ rg "BITBROWSER" -l
electron/main.cjs
backend-web/app/services/search/searcher.py
common/services/item_sku_backfill.py
frontend/src/api/productPublish.ts
backend-web/app/api/routes/product_publish.py
websocket/pyproject.toml
... (共 30+ 个文件)
```

**本地客户端模式下是否需要**:
- ❌ **完全不需要**
- Electron 账号上下文已替代 BitBrowser
- 所有商品操作、IM 都走 Electron

**建议**:
- 🔴 **删除环境变量设置** - `electron/main.cjs` 中移除
- 🔵 **条件跳过检查** - 代码中检测 Electron 模式时跳过 BitBrowser
- 🟡 **后续清理** - 服务端模式确认不需要后全部删除

---

### 4. Playwright/DrissionPage 直接导入

**Playwright 引用**:
```bash
$ rg "from playwright|import playwright" --type py -l
common/services/cookie_renew_browser_service.py
common/utils/browser_utils.py
common/utils/browser_orchestration.py
common/services/captcha/slider_stealth.py
... (共 10+ 个文件)
```

**DrissionPage 引用**:
```bash
$ rg "from DrissionPage|import DrissionPage" --type py -l
common/utils/browser_compat.py
common/services/cookie_renew_browser_service.py
common/services/captcha/slider_drissionpage.py
```

**用途**:
- Cookie 续期浏览器
- 滑块验证浏览器
- 商品发布浏览器（已被 Electron 替代）
- 搜索浏览器（已被 Electron 替代）

**本地客户端模式下是否需要**:
- ❌ **不需要**
- 所有浏览器操作已迁移到 Electron 账号上下文

**包体影响**:
- Playwright: ~200MB（Chromium 浏览器驱动）
- DrissionPage: ~50MB（Chrome DevTools 依赖）
- **如果打包时包含，会严重影响包体大小**

**建议**:
- 🔴 **pyproject.toml 中设为可选依赖** - 本地客户端不打包
- 🔵 **代码中动态导入** - 缺失时降级或跳过
- 🟢 **保留服务端模式使用**

---

## 依赖矩阵

| 依赖 | 用途 | 服务端模式 | 本地客户端模式 | 建议 |
|------|------|-----------|---------------|------|
| `cookie_renew_browser_service` | Cookie 续期 | ✅ 需要 | ❌ 不需要 | 条件禁用 |
| `captcha/slider_stealth` | 滑块验证 | ✅ 需要 | 🟡 改手动 | 保留 + 改交互 |
| `BITBROWSER_*` 环境变量 | 配置标志 | 🟡 可选 | ❌ 不需要 | 删除设置 |
| Playwright | 浏览器驱动 | ✅ 需要 | ❌ 不需要 | 可选依赖 |
| DrissionPage | 浏览器兜底 | 🟡 可选 | ❌ 不需要 | 可选依赖 |

---

## 实施计划

### 阶段 1：条件禁用（本轮完成）⏱️ 1h

**目标**: 本地客户端模式下跳过外部浏览器，不删除代码

1. **Cookie 续期**
   ```python
   # common/services/cookie_renew_browser_service.py
   async def renew(...):
       from common.services.electron_account_context import get_electron_account_context
       electron_context = get_electron_account_context()
       if electron_context.available:
           return await _renew_via_electron_context(account_id)
       # 原有浏览器续期逻辑
   ```

2. **滑块验证**
   ```python
   # websocket/app/api/routes/internal.py
   @router.post("/internal/solve-captcha")
   async def solve_captcha(...):
       if electron_context.available:
           return {
               "success": False,
               "message": "请在账号浏览器窗口中手动完成安全验证",
               "show_window": True,
           }
   ```

3. **BitBrowser 配置**
   ```javascript
   // electron/main.cjs:1954
   env: {
       // BITBROWSER_ENABLED: 'auto',  // 删除
       // BITBROWSER_REQUIRED: '...',  // 删除
   }
   ```

**验收**: 本地客户端启动不依赖外部浏览器

---

### 阶段 2：依赖可选化（后续）⏱️ 2h

**目标**: 打包时不包含 Playwright/DrissionPage

1. **修改 `pyproject.toml`**
   ```toml
   [tool.poetry.dependencies]
   # playwright = "^1.40.0"  # 移到 extras
   
   [tool.poetry.extras]
   server = ["playwright", "DrissionPage"]
   ```

2. **动态导入**
   ```python
   try:
       from playwright.sync_api import sync_playwright
       PLAYWRIGHT_AVAILABLE = True
   except ImportError:
       PLAYWRIGHT_AVAILABLE = False
   ```

3. **构建脚本调整**
   ```bash
   # 本地客户端打包时跳过 server extras
   poetry install --no-dev --without server
   ```

**验收**: 本地客户端包体 < 100MB

---

### 阶段 3：代码删除（最后）⏱️ 3h

**前提**: 
- 服务端模式确认不再使用 BitBrowser
- 所有功能验证通过

**删除清单**:
- `common/utils/browser_compat.py` - DrissionPage 兼容层
- `common/utils/browser_orchestration.py` - BitBrowser 连接
- `tests/test_bitbrowser_*.py` - BitBrowser 测试
- `scripts/*bitbrowser*.py` - BitBrowser 脚本

**保留**:
- `cookie_renew_browser_service.py` - 服务端模式仍需要
- `captcha/slider_stealth.py` - 服务端模式仍需要

---

## 风险评估

| 风险 | 影响 | 概率 | 缓解措施 |
|------|------|------|----------|
| 本地客户端 Cookie 过期无法自动续期 | 用户需要重新登录 | 高 | 提示用户"登录已过期，请重新登录" |
| 滑块验证手动完成失败率高 | IM 功能不可用 | 中 | 提供详细操作指引 |
| 包体仍然很大 | 用户下载/存储成本高 | 中 | 分阶段实施依赖可选化 |
| 服务端模式误删依赖 | 服务端功能损坏 | 低 | 分阶段删除，每步验证 |

---

## 预期收益

### 用户体验
- ✅ 不需要配置外部浏览器
- ✅ 不需要理解 BitBrowser 概念
- ✅ 登录态统一在 Electron 管理

### 包体大小
- 当前（估算）: 300MB+（包含 Playwright）
- 阶段 1 后: 300MB（代码仍在）
- 阶段 2 后: <100MB（不打包浏览器驱动）
- 对比参考客户端: 几十 MB

### 维护成本
- ✅ 减少浏览器兼容性问题
- ✅ 减少 BitBrowser 配置支持成本
- ✅ 代码更简洁

---

## 结论

**立即执行**:
- ✅ 阶段 1：条件禁用（本轮完成）

**后续执行**:
- 🟡 阶段 2：依赖可选化（打包前）
- 🟡 阶段 3：代码删除（稳定后）

**不建议**:
- ❌ 一次性删除所有外部浏览器代码（风险高）
- ❌ 本地客户端用 CDP 自动化滑块（风控风险）

**核心原则**: 
分阶段推进，每步独立验证，保留服务端模式兼容性
