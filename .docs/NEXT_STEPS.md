# 下一步工作清单

## 立即执行（本轮必须完成）

### 1. 测试环境修复 ⏱️ 30分钟
**目标**: 让 `test_embedded_webview_v2.py` 能够运行

```bash
cd /c/Users/Administrator/.codex/worktrees/lanren-embedded-v2
PYTHONPATH=$PWD python -m pytest tests/test_embedded_webview_v2.py -v --tb=short
```

**预期问题**:
- 缺少依赖模块
- 导入路径错误
- 数据库初始化失败

**解决方案**:
1. 检查所有 import 语句
2. 补充缺失的 mock
3. 跳过需要真实环境的测试

**验收标准**: 至少 80% 测试通过

---

### 2. 外部浏览器依赖审计 ⏱️ 1小时
**目标**: 列出所有外部浏览器调用方，判断可否删除

#### 审计清单

| 模块 | 文件 | 调用方 | 用途 | 是否可删 | 替代方案 |
|------|------|--------|------|----------|----------|
| `cookie_renew_browser_service` | `common/services/` | `websocket/_bootstrap.py:162` | Cookie 续期 | ❓ | 账号上下文刷新 |
| `captcha/slider_stealth` | `common/services/captcha/` | Token 刷新失败 | 滑块验证 | ❓ | CDP 注入？ |
| `BITBROWSER_*` 环境变量 | `electron/main.cjs:1955` | 启动时设置 | 配置标志 | ✅ | 删除或设为 false |
| Playwright 导入 | `common/utils/browser_utils.py` | 多处 | 浏览器启动 | ❓ | 待审计 |
| DrissionPage 导入 | `common/utils/browser_compat.py` | 兼容层 | 浏览器兜底 | ❓ | 待审计 |

#### 执行步骤

1. **Cookie 续期审计**
   ```bash
   cd /c/Users/Administrator/.codex/worktrees/lanren-embedded-v2
   rg "cookie_renew_browser_service" --type py -A 3 -B 3
   ```
   - 记录所有调用位置
   - 判断是否可用 Electron 账号上下文刷新页面替代
   - 如果无法替代，保留但禁用

2. **滑块验证审计**
   ```bash
   rg "captcha.*solve|slider_stealth" --type py -A 3 -B 3
   ```
   - 记录触发场景（Token 刷新失败时）
   - 调研是否可用 CDP 注入脚本替代 Playwright
   - 评估 Electron 账号上下文是否已登录，无需滑块

3. **BitBrowser 配置清理**
   ```bash
   rg "BITBROWSER|BitBrowser" --type js --type py -n
   ```
   - 列出所有引用位置
   - 确认 Electron 模式下不需要 BitBrowser
   - 删除或条件禁用

#### 输出物
创建 `BROWSER_DEPENDENCY_AUDIT.md`，包含：
- 每个依赖的完整调用链
- 可删除 / 需迁移 / 需保留的判断
- 迁移方案设计
- 验证计划

**验收标准**: 清单完整，每项都有明确结论

---

### 3. IM 真实验证准备 ⏱️ 需要用户配合

**前置检查**:
```bash
# 检查当前是否有运行中的 Electron 进程
tasklist | findstr "懒人铺货"

# 如果有，检查版本（日志中应有 "Electron IM 任务已启动"）
# 查看 .runtime/electron-user-data/logs/ 最新日志
```

**验证清单**:
- [ ] 账号已在 Electron 登录（检查 `persist:<accountId>` session）
- [ ] 打开聊天页面，触发按需启动
- [ ] 后台日志显示 "Electron IM 连接已建立"
- [ ] 收到一条真实买家消息
- [ ] 消息出现在聊天界面
- [ ] 发送一条回复消息
- [ ] 触发自动回复规则（如果有配置）

**如果当前没有真实会话**:
- 在 `PROGRESS_SUMMARY.md` 中记录"等待真实会话数据"
- 继续完成其他源码工作
- 不要伪造消息或静态测试冒充真实验证

**验收标准**: 完整消息生命周期通过，或明确记录阻塞原因

---

## 中期任务（稳定后再做）

### 4. 一次性 Electron 重启 ⏱️ 5分钟 + 测试 30分钟

**时机**: 所有源码修改完成后

**操作**:
1. 关闭当前运行的 Electron 进程
2. 启动新 Electron
3. 冒烟测试：发布 → 搜索 → 编辑 → 聊天

**验收标准**: 所有功能正常，日志无错误

---

### 5. 外部浏览器代码删除 ⏱️ 2小时

**前提**: 第 2 步审计完成，替代方案已验证

**执行**:
1. 按审计清单逐项删除
2. 每删除一个模块，跑最小相关测试
3. 形成独立 commit

**注意**:
- 不要一次性删除所有，避免无法回滚
- 每个 commit 独立可测试
- 保留"可能需要的"代码，标记 `# TODO: 确认可删除后移除`

---

### 6. 参考客户端功能对比 ⏱️ 1.5小时

**目标**: 确认我们有而参考项目没有的功能，删除；确认参考项目有而我们没有的功能，补充

**操作**:
```bash
cd E:/懒人铺货/闲管家/_unpack

# 搜索关键类和方法
rg "NApiGoofishPCIMStore|NApiXgjAccountStore" -A 5 -B 5
rg "class.*Store|export.*Store" --type js
```

**输出**: `FEATURE_COMPARISON.md` 表格

| 参考功能 | 参考调用链 | 我们的实现 | 状态 | 优先级 | 实现方案 |
|----------|------------|------------|------|--------|----------|
| IM 本地存储 | `GoofishPCIMDbStore` | ❌ 无 | 缺失 | P1 | SQLite + IPC |
| 自动回复配置 | `NApiXgjAutoReplyStore` | ✅ 数据库表 | 完成 | - | - |
| 账号管理 | `NApiXgjAccountStore` | ✅ `XYAccount` 模型 | 完成 | - | - |

---

### 7. 包体评估与瘦身 ⏱️ 2小时

**时机**: 依赖清理完成后

**操作**:
1. 定位打包配置
   ```bash
   rg --files | rg 'electron-builder|package.*json|build.*ya?ml'
   ```

2. 构建测试包
   ```bash
   # 根据实际打包脚本调整
   npm run build
   ```

3. 分析产物
   - Electron 壳体积
   - Node 依赖体积
   - Python runtime 体积
   - 是否包含 Playwright/BitBrowser

4. 输出报告
   - 免安装包：`xxx.zip` - XX MB
   - 安装包：`xxx-setup.exe` - YY MB
   - 对比参考客户端包体（几十 MB）

**如果包体仍远大于参考客户端**:
- 确认 Python runtime 是否必须打包
- 确认是否可以移除 Chromium（Electron 自带）
- 确认是否可以移除外部浏览器驱动

---

## 长期优化（可选）

### 8. 代码拆分 ⏱️ 4小时
- `xianyu_async.py` 拆分为 `im_stream.py`, `lwp_client.py` 等
- `electron/main.cjs` 拆分为多个模块

### 9. 集成测试补充 ⏱️ 6小时
- 端到端测试需要真实 Electron 环境
- 考虑使用 Spectron 或 Playwright for Electron

### 10. 文档更新 ⏱️ 3小时
- 用户手册：如何使用本地客户端
- 开发文档：如何调试 Electron 账号上下文
- API 文档：bridge 接口说明

---

## 当前阻塞项

1. **IM 真实验证** - 需要有真实会话的账号（需用户提供）
2. **Electron 重启** - 需要确认所有源码修改完成
3. **外部浏览器审计** - 需要逐项分析调用方

**建议优先级**: 2 → 1 → 3

---

## 验收标准（分支可合并）

- [x] 所有提交符合规范，commit message 清晰
- [x] IM 简化完成，移除二次登录
- [ ] 测试套件至少 80% 通过
- [ ] IM 真实验证通过（或明确记录阻塞原因）
- [ ] 外部浏览器审计完成，形成清单
- [ ] Electron 重启验证通过
- [ ] 代码无明显质量问题（`git diff --check` 通过）
- [ ] 包体评估完成，大小可接受或有优化方案

**当前进度**: 2/8 ✅

---

## 时间预估

| 任务 | 预估时间 | 依赖 | 状态 |
|------|----------|------|------|
| 测试修复 | 30min | 无 | 🟡 待开始 |
| 浏览器审计 | 1h | 无 | 🟡 待开始 |
| IM 验证准备 | 1h（+用户配合） | 无 | 🟡 待开始 |
| Electron 重启 | 5min + 30min 测试 | 前三项 | ⚪ 未开始 |
| 代码删除 | 2h | 审计完成 | ⚪ 未开始 |
| 功能对比 | 1.5h | 无 | ⚪ 未开始 |
| 包体评估 | 2h | 代码删除 | ⚪ 未开始 |

**总计**: ~8 小时（不含 IM 真实验证等待时间）
