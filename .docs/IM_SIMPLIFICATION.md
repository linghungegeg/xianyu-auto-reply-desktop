# IM 集成简化方案

## 问题诊断

原架构要求：
1. WebSocket 服务启动时自动从数据库加载所有账号 Cookie
2. 为每个账号创建 `XianyuAsync` 实例并建立 IM 连接
3. 用户必须先在数据库注册账号 Cookie 才能使用 IM
4. **导致本地客户端用户需要"二次登录"：Electron 已登录，还要再提供 Cookie**

## 简化方案

### 核心思路
**本地客户端模式下，IM 连接完全依赖 Electron 已登录账号上下文，不需要 Cookie。**

### 实施要点

#### 1. 禁用 WebSocket 自动启动
```javascript
// electron/main.cjs:1954
env: {
  AUTO_START_WEBSOCKET: 'false',  // 本地客户端不自动启动
}
```

#### 2. XianyuAsync 支持无 Cookie 初始化
```python
# websocket/app/services/xianyu/xianyu_async.py:91
def __init__(self, cookies_str: str = None, ...):
    electron_context = get_electron_account_context()
    if not cookies_str and not electron_context.available:
        raise ValueError("未提供cookies")
    # Electron 模式允许空 Cookie
```

#### 3. IM 管理器按需启动
```python
# backend-web/app/services/chat_new/im_session_manager.py:134
async def get_or_connect(self, account_id: str):
    electron_context = get_electron_account_context()
    if electron_context.available:
        # 按需启动 Electron IM 流
        await websocket_client.start_account_websocket(account_id)
        # 等待连接就绪（最多 15 秒）
        # 创建代理客户端（不需要 Cookie）
        return MainImClientProxy(account_id, "", True)
```

#### 4. WebSocket 服务支持 Electron 模式
```python
# websocket/app/api/routes/internal.py:155
@router.post("/accounts/{account_id}/start")
async def start_account(account_id: str, ...):
    if electron_context.available:
        # 伪造空 Cookie 启动任务
        await manager._add_cookie_async(account_id, "", None)
        return {"mode": "electron"}
```

## 用户体验对比

### 简化前
1. 用户在 Electron 登录账号 A
2. 用户还需要在系统设置中添加账号 A 的 Cookie
3. WebSocket 服务启动时自动连接所有账号
4. 打开聊天页面才能看到消息

### 简化后
1. 用户在 Electron 登录账号 A
2. **直接打开聊天页面**，系统自动按需建立 IM 连接
3. 不需要二次登录或提供 Cookie

## 技术优势

1. **零配置**：用户不需要手动管理账号 Cookie
2. **即时启动**：只在需要时建立 IM 连接，节省资源
3. **状态同步**：IM 登录态与 Electron 账号上下文一致
4. **简化调试**：减少 Cookie 同步、过期、不匹配等问题

## 向后兼容

服务端模式（非 Electron 环境）仍走原逻辑：
- 从数据库读取 Cookie
- 自动启动 WebSocket 连接
- 需要用户提供完整 Cookie

## 遗留工作

1. **真实验证**：需要在有真实会话的账号上测试消息收发
2. **错误处理**：Electron IM 启动失败时的降级策略
3. **重连逻辑**：Electron 窗口关闭后的 IM 重连
4. **文档更新**：用户手册需要说明本地客户端 IM 使用流程
