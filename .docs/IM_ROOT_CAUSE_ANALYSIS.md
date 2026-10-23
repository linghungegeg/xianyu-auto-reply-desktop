# 当前 IM 问题的根本原因分析

> **状态：已解决（提交 `5710f21`）。**
> 本文档原先的推测（账号校验异常、窗口创建失败、CDP 初始化失败）**全部错误**，
> 已按下述实测结论重写。原始错误内容仅保留在文末供对照。

---

## 结论

**根因：Electron 账号分区 `persist:<account_id>` 的登录态过期。**

与 CDP、账号 ID、窗口创建、WebSocket 域名过滤均无关。

---

## 根因链

1. 账号分区只在扫码/账密登录时写入一次 Cookie。
2. 之后数据库 Cookie 续期只更新 `xy_accounts.cookie`，**不会回灌到分区**。
3. 分区登录态因此先于数据库过期。打开 `seller.goofish.com/?site=COMMONPRO#/im`
   会落到登录页，并弹出 `passport.goofish.com/mini_login.htm` iframe。
4. **未登录的页面不会创建 IM WebSocket**。`waitForAccountContextImSocket`
   在超时窗口内始终看不到 `wss-goofish.dingtalk.com`，于是抛出异常，
   bridge 返回 400。

这解释了为什么日志里只有 `Target.attachedToTarget` 循环、**从未出现
`Network.webSocketCreated`** —— 页面根本没到建立 IM 连接那一步。

---

## 实测证据

对同一账号 `2650048193` 同时检查两个位置：

| 检查项 | Electron 分区 | 数据库 `xy_accounts.cookie` |
| --- | --- | --- |
| mtop 登录态 | `FAIL_SYS_SESSION_EXPIRED::Session过期` | `SUCCESS::调用成功` |
| `cookie2` | 缺失 | 存在 |
| 页面表现 | 弹出 `mini_login.htm` | — |

即**数据库 Cookie 有效，分区已过期**。

注入数据库 Cookie 到分区后立刻恢复：

| 检查项 | 注入前 | 注入后 |
| --- | --- | --- |
| 页面 mtop 登录态 | `FAIL_SYS_SESSION_EXPIRED` | `SUCCESS::调用成功` |
| 登录 iframe | 存在 | 不存在 |
| `Network.webSocketCreated` | 无 | `wss://wss-goofish.dingtalk.com/`（握手 101） |
| IM 帧 | 0 | `/reg`、`/r/Conversation/listNewestPagination`、`/r/SyncStatus/*` 正常收发 |
| 页面内容 | 登录入口 | 真实会话列表 |

---

## 修复

在建立 IM 链路前，用数据库 Cookie 刷新账号分区（提交 `5710f21`）：

- `electron/main.cjs` - 新增 `/v1/account-context/cookies` 路由与 `applyAccountContextCookies()`
- `common/services/electron_account_context.py` - 新增 `sync_cookies()`
- `websocket/app/services/xianyu/xianyu_async.py` - `_run_electron_im_stream()` 入口同步
- `backend-web/app/services/chat_new/im_session_manager.py` - 预热前同步

### 验收

从**完全清空**的分区出发重启并触发 IM：

- 分区恢复 25 个 goofish Cookie（含 `cookie2`、`unb`、`sgcookie`）
- 页面登录态 `SUCCESS::调用成功`，无登录弹窗，显示真实会话列表
- `wss://wss-goofish.dingtalk.com/` 建立，IM 帧持续到达，心跳正常

---

## 已证伪的替代方案（勿再尝试）

### ❌ 改用 `wss://ws.goofish.pro:8180` 直连

曾一度按解包版 `闲管家` 的方向改成 Python 直连该端点。**已证伪**：

- 实测该端点根路径返回 **HTTP 404**（TCP/TLS 可达，但 WebSocket 握手失败）。
- 解包版走的是它**自有云中转**（`wsAuthKey`、自有协议），与本项目架构无关。
- 该改动已回退，未保留。

### ❌ 改用 `executeJavaScript` / 简化 IM / 回退外部浏览器

这些方案的提出前提是"CDP 拦截不可行"。实测 CDP 链路**完全正常**，
问题只在登录态。无需降低架构。

---

## 附：原始错误内容（已证伪，仅作对照）

- "最可能的原因是 `validateAccountContextRequest` 抛出异常" → 校验通过，非原因。
- "账号窗口不存在或未初始化" → 窗口创建正常。
- "账号 ID 可能不是 2650048193" → 账号 ID 正确。
- "CDP 初始化失败" → CDP 工作正常。
