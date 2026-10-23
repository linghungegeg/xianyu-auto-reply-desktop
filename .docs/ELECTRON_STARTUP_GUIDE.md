# Electron 启动与验证指南

## 当前状态

**分支**: `codex/embedded-webview-v2`  
**最新提交**: `023b14a`  
**Electron 进程**: 未运行  
**需要操作**: 启动新版本 Electron 并验证功能

---

## 启动步骤

### 1. 在工作树启动 Electron

```bash
cd /c/Users/Administrator/.codex/worktrees/lanren-embedded-v2

# 检查 Node 依赖
npm install

# 启动 Electron（开发模式）
npm start
```

**或者使用主仓库脚本**:
```bash
cd E:/懒人铺货
# 如果有启动脚本
./start.bat
# 或
npm start
```

---

## 验证清单

### ✅ 基础验证（5 分钟）

启动后检查：

1. **Electron 窗口打开**
   - 主窗口正常显示
   - 可以正常登录

2. **后台服务启动**
   - Python backend-web 服务（端口 8089）
   - Python websocket 服务（端口 8090）
   - Python scheduler 服务（端口 8091）

3. **日志检查**
   - `.runtime/electron-user-data/logs/` 有新日志
   - 日志中有 "AUTO_START_WEBSOCKET=false" 字样
   - 日志中有 "Electron 账号上下文" 相关信息

---

### 🧪 功能冒烟测试（15 分钟）

#### 1. 商品发布
- [ ] 打开发布页面
- [ ] 填写商品信息（标题、价格、图片）
- [ ] 点击发布
- [ ] 验证发布成功

#### 2. 商品搜索
- [ ] 在搜索框输入关键词
- [ ] 点击搜索
- [ ] 验证搜索结果显示

#### 3. 商品编辑
- [ ] 打开已发布商品
- [ ] 修改价格
- [ ] 修改留资卡开关（如果页面有）
- [ ] 保存
- [ ] 验证修改成功

#### 4. IM 聊天（关键）
- [ ] 打开聊天/消息页面
- [ ] 后台日志应显示 "启动 Electron IM 连接"
- [ ] 如果有真实会话，检查是否显示
- [ ] 如果收到新消息，检查是否实时更新
- [ ] 尝试发送一条消息

---

### 🔍 IM 详细验证（需要真实会话）

**前提**: 需要有真实买家发送过消息的账号

#### 接收消息测试
1. 让买家发送一条测试消息
2. 检查聊天界面是否实时显示
3. 查看后台日志：
   ```
   【账号ID】Electron IM 连接已建立
   【账号ID】收到消息: ...
   ```

#### 发送消息测试
1. 在聊天界面输入消息
2. 点击发送
3. 验证对方收到
4. 检查后台日志无错误

#### 自动回复测试（如果配置了关键词）
1. 买家发送包含关键词的消息
2. 验证是否自动回复
3. 检查回复内容正确

---

## 常见问题

### Q1: Electron 启动失败

**检查**:
```bash
# 查看错误日志
cat .runtime/electron-user-data/logs/main.log

# 检查端口占用
netstat -ano | findstr "8089\|8090\|8091"
```

**解决**: 
- 关闭占用端口的进程
- 或修改配置使用其他端口

---

### Q2: IM 连接失败

**可能原因**:
1. 账号未登录 Electron
2. WebSocket 服务未启动
3. 账号上下文初始化失败

**检查日志**:
```bash
# 查看 WebSocket 服务日志
tail -f websocket/logs/websocket.log

# 查看 Electron 日志
tail -f .runtime/electron-user-data/logs/main.log
```

---

### Q3: 没有真实会话怎么办

**当前情况**: IM 代码已就位，但无法验证消息收发

**操作**:
1. 在 `.docs/FINAL_REPORT.md` 中记录：
   ```
   ## IM 验证状态
   
   - 代码已就位: ✅
   - 连接已建立: ✅ (检查日志)
   - 消息收发验证: ⏸️ 等待真实会话数据
   - 阻塞原因: 当前账号无买家消息
   ```

2. 继续进行其他功能验证
3. 后续有真实会话时再补充验证

---

## 验证记录模板

```markdown
## Electron 验证记录

**验证时间**: 2026-09-28  
**验证人**: [你的名字]  
**分支**: codex/embedded-webview-v2 (023b14a)

### 启动验证
- [x] Electron 窗口正常打开
- [x] 三个 Python 服务正常启动
- [x] 日志显示 AUTO_START_WEBSOCKET=false

### 功能验证
- [ ] 商品发布: ✅/❌ [备注]
- [ ] 商品搜索: ✅/❌ [备注]
- [ ] 商品编辑: ✅/❌ [备注]
- [ ] IM 聊天: ✅/❌/⏸️ [备注]

### 问题记录
1. [问题描述]
   - 错误信息: ...
   - 解决方案: ...

### 结论
- 整体状态: 可用/部分可用/不可用
- 阻塞问题: [如果有]
- 建议: [下一步操作]
```

---

## 下一步

验证通过后：
1. 将验证记录追加到 `.docs/FINAL_REPORT.md`
2. 提交验证记录：
   ```bash
   git add .docs/FINAL_REPORT.md
   git commit -m "docs: add Electron verification record"
   ```
3. 继续进行外部浏览器依赖清理

验证失败时：
1. 记录错误日志
2. 诊断问题根因
3. 修复后重新验证
