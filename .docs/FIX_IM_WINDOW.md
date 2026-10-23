## 修复总结

**问题**: IM 窗口会弹出，不符合预期  
**原因**: 代码中 `show=True` 导致打开可见窗口  
**修复**: 已改为 `show=False`，IM 窗口在后台隐藏运行

**提交**: `1cd1041` fix: hide IM browser window, use background connection

---

## 需要完全重启

由于 Python 服务仍在运行旧代码，需要：

1. **关闭所有 Electron 和 Python 进程**
2. **重新启动**

### 手动操作步骤

```bash
# 1. 关闭所有相关进程
taskkill /F /IM electron.exe
taskkill /F /IM python.exe

# 2. 等待 5 秒

# 3. 重新启动
cd C:\Users\Administrator\.codex\worktrees\lanren-embedded-v2
start-electron.bat
```

### 验证新代码生效

重启后，查看日志应该看到：
- ✅ `AUTO_START_WEBSOCKET=false`
- ✅ `show=false` (不再有 `show=true` 请求)
- ✅ 点击"在线聊天"不会弹出独立窗口

---

**当前状态**: 代码已修复，等待完全重启验证
