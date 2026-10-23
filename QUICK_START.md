# 🎯 立即执行指南

## 当前状态

✅ **代码已更新** - 所有 IM 简化代码已提交  
✅ **依赖已安装** - Electron v31.7.7 已就绪  
✅ **文档已完善** - 5 份技术文档已保存  
⏸️ **等待启动** - 需要你双击启动

---

## 🚀 启动步骤（1 分钟）

### 方式 1：双击启动（推荐）

1. 打开文件夹：`C:\Users\Administrator\.codex\worktrees\lanren-embedded-v2`
2. 双击 `start-electron.bat`
3. Electron 窗口会自动打开

### 方式 2：命令行启动

```bash
cd C:\Users\Administrator\.codex\worktrees\lanren-embedded-v2
npm run electron
```

---

## ✅ 启动后验证（5 分钟）

### 1. 窗口检查
- [ ] Electron 主窗口打开
- [ ] 可以看到登录页面或主界面

### 2. 后台日志检查

打开日志文件：
```
.runtime\electron-user-data\logs\main.log
```

应该看到：
- ✅ `AUTO_START_WEBSOCKET=false` （新代码已生效）
- ✅ `Electron 账号浏览器上下文` 相关信息
- ✅ Python 服务启动成功（backend-web, websocket, scheduler）

### 3. 登录账号

如果还未登录，先登录一个闲鱼账号

---

## 🧪 功能测试（15 分钟）

### 测试 1: 商品发布 ✅
1. 点击"发布商品"
2. 填写标题、价格、上传图片
3. 点击发布
4. **预期**: 成功发布，不需要输入 Cookie

### 测试 2: 商品搜索 ✅
1. 在搜索框输入关键词（如"手机"）
2. 点击搜索
3. **预期**: 显示搜索结果

### 测试 3: 商品编辑 ✅
1. 打开已发布的商品
2. 修改价格
3. 切换"留资卡"开关（如果页面有）
4. 保存
5. **预期**: 修改成功

### 测试 4: IM 聊天 🔴 **关键测试**

1. **打开聊天/消息页面**
2. **观察后台日志**，应该看到：
   ```
   【账号ID】启动 Electron IM 连接
   【账号ID】Electron IM 连接已建立
   ```

3. **如果有真实会话**：
   - [ ] 会话列表正常显示
   - [ ] 打开一个会话，消息记录正常
   - [ ] 发送一条测试消息
   - [ ] 对方能收到消息

4. **如果没有真实会话**：
   - 记录日志中显示的连接状态
   - 在 `.docs/FINAL_REPORT.md` 中标记"IM 待真实验证"
   - 继续其他功能测试

---

## 📝 验证记录

完成测试后，请记录结果：

```
## 验证结果

**时间**: 2026-09-28  
**分支**: codex/embedded-webview-v2 (8db526f)

### 功能测试
- 商品发布: ✅ / ❌ [备注]
- 商品搜索: ✅ / ❌ [备注]
- 商品编辑: ✅ / ❌ [备注]
- IM 聊天: ✅ / ❌ / ⏸️ [备注]

### 问题
1. [如果有问题，描述这里]

### 结论
[可用 / 部分可用 / 需要修复]
```

将记录追加到 `.docs/FINAL_REPORT.md` 末尾

---

## 🔄 下一步（验证通过后）

### 立即执行
1. 提交验证记录
   ```bash
   cd C:\Users\Administrator\.codex\worktrees\lanren-embedded-v2
   git add .docs/FINAL_REPORT.md
   git commit -m "docs: add verification results"
   ```

2. 继续清理外部浏览器依赖（减小包体）

### 后续工作
- 包体评估
- 参考客户端功能对比
- 打包发布准备

---

## ❓ 常见问题

**Q: Electron 启动失败**
- 查看 `.runtime/electron-user-data/logs/main.log`
- 检查端口 8089/8090/8091 是否被占用

**Q: Python 服务未启动**
- 检查 Python 是否在环境变量中
- 查看日志文件 `websocket/logs/websocket.log`

**Q: IM 连接失败**
- 确认账号已在 Electron 登录
- 查看日志是否有 "Electron IM 连接已建立"
- 检查 WebSocket 服务是否正常

**Q: 没有真实会话怎么办**
- 在文档中记录"等待真实会话验证"
- 其他功能正常即可
- 后续有真实会话时补充验证

---

## 📂 文件位置

- **启动脚本**: `start-electron.bat`
- **使用说明**: `START_HERE.md`
- **技术文档**: `.docs/` 目录
- **日志位置**: `.runtime/electron-user-data/logs/`

---

## 🎯 关键目标

本次验证的核心目标：
1. ✅ 确认新代码已加载（日志中有 AUTO_START_WEBSOCKET=false）
2. ✅ 商品发布/编辑/搜索功能正常
3. 🔴 **IM 能否按需启动并连接**（关键）
4. 🟡 有真实会话时，消息收发是否正常（理想情况）

如果 1-3 都通过，即使没有真实会话验证，也可以认为本轮工作基本完成。

---

**立即操作**: 双击 `start-electron.bat` 开始验证！
