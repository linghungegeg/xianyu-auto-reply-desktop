# CDP IM 集成调试指南

> **状态：问题已解决（提交 `5710f21`）。**
> 根因是**账号分区登录态过期**，不是 CDP 本身。
> 本指南保留 CDP 排查手法；下方"关键疑点"的原推测已被证伪，见文末对照。

## 问题现状

**症状**: 持续 400 Bad Request
**URL**: `http://127.0.0.1:<bridge_port>/v1/account-context/im-events?account_id=2650048193&show=false`
**分支**: `codex/embedded-webview-v2`
**已修复提交**: `5710f21`

### 根因（一句话）

账号分区 `persist:<account_id>` 只在登录时写入 Cookie，数据库 Cookie 续期不回灌，
分区登录态先过期 → 页面落到登录页 → **不创建 IM WebSocket** → 等待超时 → 400。

### 最快判别方法

先看页面是否登录，再看 CDP：

```javascript
// 在账号页面 CDP 会话里执行
await lib.mtop.request({ api: 'mtop.taobao.idlemessage.pc.loginuser.get', data: {}, type: 'POST', v: '1.0', dataType: 'json' })
// FAIL_SYS_SESSION_EXPIRED  → 登录态问题（分区过期），与本指南的 CDP 无关
// SUCCESS::调用成功          → 登录态正常，再按下方 CDP 流程排查
```

---

## 核心代码位置

### Electron 端
- **主文件**: `electron/main.cjs`
- **IM Stream 入口**: `openAccountContextImStream()`
- **Bridge 路由**: `startAccountContextBridge()`
- **分区 Cookie 同步**: `applyAccountContextCookies()`
- **窗口管理**: `getOrCreateAccountWindow()`
- **WebSocket 拦截**: `ACCOUNT_CONTEXT_IM_SOCKET_TRACKER`

### Python 端
- **IM 管理器**: `backend-web/app/services/chat_new/im_session_manager.py`
- **WebSocket 客户端**: `websocket/app/services/xianyu/xianyu_async.py`
- **Stream 消费**: `iter_im_frames()`（`common/services/electron_account_context.py`）

---

## 排查路径（按顺序）

### 第 1 步：登录态（最高优先级）

用上面的 mtop 调用判别。若是 `FAIL_SYS_SESSION_EXPIRED`：

- 检查分区 Cookie 与数据库 Cookie 的差异
- 分区路径（产品）: `%APPDATA%\懒人铺货\Partitions\<account_id>\Network\Cookies`
- 数据库: `data/app.sqlite` 的 `xy_accounts.cookie`

**修复**：`sync_cookies()` 会在 IM 链路建立前自动用数据库 Cookie 刷新分区。
若仍失败，检查 `[account-context:cookie]` 与"账号分区 Cookie 已同步"日志。

### 第 2 步：页面是否建立 WebSocket

登录态正常后，在账号页面 CDP 会话里开 `Network.enable`，
观察是否出现 `Network.webSocketCreated`：

- `wss://wss-goofish.dingtalk.com/` → IM 主连接
- `wss://msgacs.m.taobao.com/accs/auth` → ACCS 通道

**只有 `Target.attachedToTarget` 循环、没有 `webSocketCreated`** = 页面没登录，
回到第 1 步。

### 第 3 步：CDP 链路本身

登录态正常时，这条链路已验证可用：

1. `debugger.attach('1.3')`
2. `Page.addScriptToEvaluateOnNewDocument` 注入 tracker
3. `Runtime.enable` / `Network.enable`
4. `Target.setAutoAttach`（子 target）
5. `waitForAccountContextImSocket` 等待 tracker 报告 socket ready
6. `Network.webSocketFrameReceived` 转发帧到 Python

---

## 快速验证脚本

```javascript
// 在 Electron 账号页面 CDP 会话执行

// 1. 登录态
await lib.mtop.request({ api: 'mtop.taobao.idlemessage.pc.loginuser.get', data: {}, type: 'POST', v: '1.0', dataType: 'json' })

// 2. 是否弹登录框
Array.from(document.querySelectorAll('iframe')).some(f => f.src.includes('mini_login'))

// 3. 页面是否进入聊天界面
document.body.innerText.slice(0, 200)
```

---

## 预期结果

登录态正常时：

```
[IM Stream] accountId: 2650048193
[IM Stream] window URL: https://seller.goofish.com/?site=COMMONPRO#/im
[IM Stream] CDP attached successfully
[IM Stream] Socket tracker installed
[IM Stream] IM WebSocket detected
[IM Stream] Ready event sent
```

页面进入聊天界面并显示真实会话列表。

---

## 已知工作的部分

- ✅ 商品发布（同样使用账号上下文）
- ✅ 商品编辑（同样使用账号上下文）
- ✅ 商品搜索（同样使用账号上下文）
- ✅ IM 接收（本次修复后）

**说明**: 账号上下文机制一直正常；IM 之前失败纯粹因为分区登录态过期。

---

## 文件清单

- `electron/main.cjs` - Electron 主进程
- `backend-web/app/services/chat_new/im_session_manager.py` - IM 管理器
- `websocket/app/services/xianyu/xianyu_async.py` - WebSocket 客户端
- `common/services/electron_account_context.py` - Python bridge 客户端
- `tests/test_embedded_webview_v2.py` - 测试用例

---

## 环境信息

- **Electron**: v31.x
- **Python**: 3.x
- **工作树**: `C:\Users\Administrator\.codex\worktrees\lanren-embedded-v2`
- **账号 ID**: `2650048193`（已确认正确）
- **Bridge 端口**: 动态分配，见 `logs/electron-main.log` 的 `[account-context:started] port=`
- **产品 userData**: `%APPDATA%\懒人铺货`

---

## 已证伪的原推测

| 原推测 | 实际 |
| --- | --- |
| 账号 ID 不匹配 | 账号 ID 正确 |
| 窗口创建失败 | 窗口创建正常 |
| CDP 初始化失败 | CDP 工作正常 |
| WebSocket 域名过滤写错 | 过滤条件正确 |
| 需要改用 `ws.goofish.pro:8180` 直连 | 该端点根路径返回 HTTP 404，且属解包版自有云中转，与本项目无关 |
| 改用 `executeJavaScript` / 简化 IM / 回退浏览器 | 前提不成立，CDP 链路可用，无需降级 |
