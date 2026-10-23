# IM 连接超时问题分析与解决方案

## 当前状态

**问题**: 点击"在线聊天"后超时 15 秒，无法连接

**日志显示**:
```
400 Bad Request for url 'http://127.0.0.1:56441/v1/account-context/im-events?account_id=2650048193&show=false'
【2650048193】Electron IM 连接超时未就绪
```

---

## 问题根因

### 架构流程

1. **用户点击"在线聊天"**
2. **Backend 调用 `ImSessionManager.get_or_connect()`**
3. **Python 发送 HTTP GET 到 Electron bridge**: `/v1/account-context/im-events?account_id=2650048193&show=false`
4. **Electron 执行 `openAccountContextImStream()`**:
   - 检查是否已有 stream → 没有
   - 调用 `getOrCreateAccountWindow(accountId, {show: false})` → **创建隐藏窗口**
   - 加载 IM 页面: `https://seller.goofish.com/?site=COMMONPRO#/im`
   - 等待页面加载完成
   - 注入 WebSocket 拦截器
   - 等待 IM WebSocket 建立
   - 返回 ready 事件

### 为什么返回 400？

可能原因：
1. **账号 session 过期** - 页面跳转到登录页
2. **IM WebSocket 初始化超时** - 页面还在加载中
3. **权限问题** - 卖家工作台需要额外权限
4. **网络问题** - 无法连接闲鱼服务器

---

## 调试步骤

### 1. 检查账号窗口状态

Electron 应该创建了一个隐藏的账号浏览器窗口。让我们查看：

```javascript
// 在 Electron DevTools Console 执行
console.log('Account windows:', accountWindows.size)
console.log('Account streams:', accountImStreams.size)

// 查看特定账号
const win = accountWindows.get('2650048193')
if (win) {
  console.log('Window URL:', win.webContents.getURL())
  console.log('Window title:', win.getTitle())
  console.log('Window visible:', win.isVisible())
}
```

### 2. 检查 IM 页面实际状态

由于窗口是隐藏的（`show=false`），我们需要暂时改为可见来诊断：

**临时修改（仅用于调试）**:
```javascript
// electron/main.cjs:1712
show: true,  // 临时改为 true 来查看页面
```

**查看页面后确认**:
- 是否显示登录页面？（session 过期）
- 是否显示 IM 界面但无法加载？（权限问题）
- 是否完全卡在加载中？（网络问题）
- 是否显示"暂无会话"？（正常，但 WebSocket 未建立）

---

## 解决方案

### 方案 A: 预热账号 session（推荐）

在用户点击"在线聊天"之前，先确保账号已在 Electron 中登录：

```python
# backend-web/app/services/chat_new/im_session_manager.py

async def get_or_connect(self, account_id: str):
    # ... 现有代码 ...
    
    if electron_context.available:
        # 1. 先打开账号主页，确保 session 活跃
        await electron_context.open_account_context(
            account_id=account_id,
            url="https://www.goofish.com/",
            show=False
        )
        await asyncio.sleep(2)  # 等待页面加载
        
        # 2. 再启动 IM 连接
        start_response = await websocket_client.start_account_websocket(account_id)
        # ... 后续代码 ...
```

### 方案 B: 增加超时时间和重试

当前 15 秒超时可能不够，特别是首次加载：

```python
# backend-web/app/services/chat_new/im_session_manager.py:145

ready_deadline = asyncio.get_running_loop().time() + 30.0  # 改为 30 秒
```

### 方案 C: 延迟初始化 + 手动触发

不在点击"在线聊天"时立即连接，而是：

1. **软件启动时**，后台预热所有账号的 IM 连接
2. **点击"在线聊天"时**，直接使用已建立的连接

```python
# 在 Electron 启动后自动执行
async def warmup_im_connections():
    accounts = await get_active_accounts()
    for account in accounts:
        try:
            await im_session_manager.get_or_connect(account.account_id)
        except:
            pass  # 忽略失败的账号
```

### 方案 D: 优雅降级

如果 IM 连接失败，显示友好提示而不是超时错误：

```python
# frontend 显示
if (connectionError) {
  return (
    <div>
      <p>IM 连接初始化中，请稍后...</p>
      <Button onClick={retry}>重试</Button>
    </div>
  )
}
```

---

## 立即执行（调试）

**Step 1: 临时显示 IM 窗口**

修改代码，让窗口可见：

```bash
# 修改 electron/main.cjs:1712
show: true  # 改为 true
```

重启 Electron，再次点击"在线聊天"，**告诉我看到了什么页面**

**Step 2: 检查日志**

```bash
# 查看是否有新的错误信息
tail -f websocket/logs/websocket.log | grep 2650048193
```

---

## 预期结果

修复后的流程：

1. ✅ 用户点击"在线聊天"
2. ✅ 后台静默创建隐藏 IM 窗口
3. ✅ 等待 IM WebSocket 建立（2-5 秒）
4. ✅ 连接成功，前端显示聊天界面
5. ✅ 如果有消息，实时推送到前端

---

## 当前需要你做的

**方案 1（快速诊断）**: 
- 我临时修改 `show=true`
- 你重启 Electron
- 再次点击"在线聊天"
- 告诉我看到的页面内容

**方案 2（直接修复）**:
- 我实施"方案 A: 预热 session"
- 增加超时时间到 30 秒
- 你重启验证

你选择哪个方案？或者有其他想法？
