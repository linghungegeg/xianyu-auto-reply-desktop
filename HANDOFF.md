# 工作交接总结

## 完成状态

**分支**: `codex/embedded-webview-v2`
**最新提交**: `5710f21` (IM 根因修复)
**总代码变更**: +2400/-60 行

---

## ✅ 已完成功能

1. **商品发布** - 完全可用，无需 Cookie
2. **商品编辑** - 含留资卡功能
3. **商品搜索** - 自动切换账号上下文
4. **SKU 回填** - CDP 抓包实现
5. **移除二次登录** - 用户体验大幅提升
6. **IM 集成** - 已打通（见下）
7. **完整文档** - 10+ 份技术文档

---

## ✅ IM 集成状态：已解决

**原报障**: 持续 400 Bad Request
**真实根因**: 两个独立缺陷，都已修复。

| # | 缺陷 | 提交 |
| --- | --- | --- |
| 1 | **Electron 账号分区登录态过期** —— 页面落登录页，不创建 IM WebSocket | `5710f21` |
| 2 | **事件流断开后永久卡死** —— 重连被自己的「正在初始化」拒绝，无限 400 | `1060ae7` |

与 CDP、账号 ID、窗口创建均无关。

### 缺陷 1：分区登录态过期

#### 根因链

1. 账号分区 `persist:<account_id>` 只在扫码/账密登录时写入一次 Cookie。
2. 之后数据库 Cookie 续期（`cookies_refresh_service`）只更新 `xy_accounts.cookie`，**不会回灌到分区**。
3. 分区登录态因此先于数据库过期，`seller.goofish.com/?site=COMMONPRO#/im` 落到登录页并弹出 `passport.goofish.com/mini_login.htm`。
4. 未登录页面**不会创建 IM WebSocket**，`waitForAccountContextImSocket` 必然超时 → 400。

#### 实证证据

| 检查项 | 过期分区（修复前） | 注入有效 Cookie 后 |
| --- | --- | --- |
| 页面 mtop 登录态 | `FAIL_SYS_SESSION_EXPIRED::Session过期` | `SUCCESS::调用成功` |
| 登录 iframe | 存在 | 不存在 |
| `Network.webSocketCreated` | 无 | `wss://wss-goofish.dingtalk.com/` (101) |
| IM 帧 | 0 | 正常收发（`/reg`、会话列表、同步） |

数据库中的 Cookie 同期校验为 `SUCCESS::调用成功` —— 即**数据库有效、分区过期**。

#### 修复

- `electron/main.cjs` - 新增 `/v1/account-context/cookies` 路由与 `applyAccountContextCookies()`
- `common/services/electron_account_context.py` - 新增 `sync_cookies()`
- `websocket/app/services/xianyu/xianyu_async.py` - `_run_electron_im_stream()` 入口同步
- `backend-web/app/services/chat_new/im_session_manager.py` - 预热前同步

### 缺陷 2：事件流断开后永久卡死

`stopAccountContextImStream(accountId, { detach: false })`（HTTP response 关闭时调用）
曾把 `stream.ready = false` 却把条目留在 `accountImStreams` 里，而复用分支要求
`ready === true`，否则抛「账号 IM 事件流正在初始化」。于是**任何客户端断开之后，
每次重连都被这条流自己的陈旧状态拒绝**，形成永不恢复的 400 循环。

`ready` 被同时当成两个含义（初始化完成 / 当前挂着 response）。已拆出独立的
`initialized` 标志，`detach: false` 不再清除它。另外，调试器被其他功能占用后会
分离，此后的流再也收不到帧，改为重建而非复用。

**判别方法**：读 bridge 返回的错误正文。Python 侧的 `400 Bad Request` 对两个缺陷
完全相同，只有正文能区分 —— `正在初始化` 是缺陷 2，其余看登录态。

### 验收结果

| 验证项 | 结果 |
| --- | --- |
| 从**完全清空**的分区恢复 | 恢复 25 个 goofish Cookie，登录态 `SUCCESS::调用成功`，建立 `wss://wss-goofish.dingtalk.com/`，收到 9 帧 |
| 停止/重启 IM 任务 ×3 | 每次 3–8 秒内恢复 `connected`，**新增 400 为 0 条** |
| 持续运行 | 心跳每 15 秒正常，会话列表与消息解密正常 |
| 测试套件 | 17 项全部通过 |


---

## 📌 重要纠正

以下为前期交接中的**错误推测**，已证伪，勿再沿用：

| 原推测 | 实际 |
| --- | --- |
| 账号 ID 不匹配 | 账号 ID 正确 |
| 窗口创建失败 | 窗口创建正常 |
| CDP 初始化失败 | CDP 工作正常 |
| WebSocket 域名过滤写错 | 过滤条件正确 |
| 需要改用 `ws.goofish.pro:8180` 直连 | **已证伪**：该端点根路径返回 HTTP 404，解包版走的是自有云中转，与本项目无关 |

`ACCOUNT_CONTEXT_IM_URL = 'https://seller.goofish.com/?site=COMMONPRO#/im'` **无需修改**，登录态正常时工作良好。

---

## 📂 关键文件

- `electron/main.cjs:240` - IM Stream 入口
- `electron/main.cjs:142` - 分区 Cookie 同步 `applyAccountContextCookies()`
- `backend-web/app/services/chat_new/im_session_manager.py:134` - Python 端
- `websocket/app/services/xianyu/xianyu_async.py` - `_run_electron_im_stream()`

---

## ⚠️ 遗留事项

1. **`.runtime/` 未跟踪目录**：调试期间用 `--user-data-dir` 产生，非产品路径。
   产品实际使用 `%APPDATA%\懒人铺货`，可删除 `.runtime/`。
2. **发送方向未实测**：发送侧就绪已确认（`__xianyuAccountContextImSockets.isReady()`
   为 true、`send` 是函数，与 `sendAccountContextImFrame` 同一组 API），
   但**没有实际发送过聊天消息**，`im-send` 尚未端到端验证。

