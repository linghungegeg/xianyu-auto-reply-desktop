# 启动命令

请在命令行中执行以下命令来启动新版本 Electron：

## Windows 命令提示符 / PowerShell

```bash
cd C:\Users\Administrator\.codex\worktrees\lanren-embedded-v2

# 如果 node_modules 不存在，先安装依赖
npm install

# 启动 Electron
npm run electron
```

## 启动后验证

1. **Electron 窗口应该打开**
2. **检查日志**：
   - 日志位置：`.runtime/electron-user-data/logs/`
   - 应该看到 "AUTO_START_WEBSOCKET=false"
   - 应该看到 "Electron 账号上下文" 相关信息

3. **Python 服务应该自动启动**：
   - Backend-web (端口 8089)
   - WebSocket (端口 8090)
   - Scheduler (端口 8091)

4. **登录账号并测试**：
   - 发布商品
   - 搜索商品
   - 编辑商品
   - **打开聊天页面**（这会触发 IM 按需启动）

## 如果遇到问题

查看错误日志：
```bash
# Electron 日志
type .runtime\electron-user-data\logs\main.log

# Python 服务日志
type websocket\logs\websocket.log
type backend-web\logs\backend.log
```

## IM 验证重点

打开聊天页面时，后台应该显示：
```
【账号ID】启动 Electron IM 连接
【账号ID】Electron IM 连接已建立
```

如果有真实买家消息，应该能看到消息列表和实时更新。
