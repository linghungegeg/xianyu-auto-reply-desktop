# 重复功能审计报告（前端 + 后端）

> 审计范围：frontend/src（62,770 行）+ backend-web / websocket / scheduler / common
> 结论：可回收约 **4,500-6,000 行**，其中 ~60% 属低风险机械抽取。
> 全部条目附 文件:行号；只审计、未改动任何代码。

---

## 一、前端（14 项，按收益/风险比排序）

### 高收益低风险（建议第一批做）

| # | 重复项 | 位置 | 方案 | 收益 |
|---|---|---|---|---|
| 1 | **分页条**：~20 个页面三种 UI 形态不一致（「上一页/下一页」文案 / Chevron 图标 / 有无边框） | RiskLogs.tsx:878、Orders.tsx:895-927、DealerDetailModal.tsx:236-267、PersonalSettings.tsx:1785-1818 等约 20 处 | 抽 `<PaginationBar>`（props: page/pageSize/total/onChange，`variant` 开关兼容三种形态） | 省 500-800 行 |
| 2 | **批量删除四件套**：selectedIds + handleBatchDelete + 按钮 + ConfirmModal，10+ 文件各写一份 | Cards.tsx:55,151-159、Orders.tsx:97,337-351、Items.tsx:27,347-372、Keywords.tsx:419、ListingMonitor.tsx:238-261、MessageFilters.tsx:251、PersonalBlacklist.tsx:102、ProductMaterials.tsx:132、PersonalAddressTab.tsx:141、GlobalAddressTab.tsx:137 | 抽 `useSelection` / `useBatchDelete` hooks + `<BatchDeleteButton>` | 省 400-600 行 |
| 3 | **导出下载**：createObjectURL→a.download→click→revoke 逐字重复 5 处 | Accounts.tsx:1060-1067、PersonalBlacklist.tsx:158-165、Keywords.tsx:322-330、PersonalAddressTab.tsx:177-184、DbBackupLogs.tsx:132-139 | 抽 `utils/download.ts::downloadTextFile(name, content)` | 省 ~30 行 |
| 4 | **复制剪贴板**：`copyToClipboard` 工具已存在，却 9+ 处裸写 navigator.clipboard | PersonalSettings.tsx:301/354/561、CardPickup.tsx:205/238、Items.tsx:204、RenewActivation.tsx:58、GetActivation.tsx:64、SharedScanManager.tsx:166/184、MonitorLogs.tsx:166 | 全部改调 utils/clipboard.ts | 省 ~40 行 |
| 5 | **API 双胞胎**：collectFallbackAccount.ts ≈ orderFallbackAccount.ts（100% 结构同，仅 PREFIX 不同） | api/collectFallbackAccount.ts、api/orderFallbackAccount.ts | 抽工厂（同 batchLogFactory 手法） | 省 ~100 行 |
| 6 | **死代码/内联重复**：DisclaimerContent.tsx 83 行零引用；PasswordInput 组件已有，14 处却内联 Eye/EyeOff 重写 | components/common/DisclaimerContent.tsx（0 引用）、各表单的密码显隐按钮 | 删死代码；密码显隐统一用 PasswordInput | 省 ~150 行 |

### 弹窗/页面合并（第二批，中风险）

| # | 重复项 | 重复度 | 方案 | 收益 |
|---|---|---|---|---|
| 7 | DockModal / EditDockModal / SubDockModal（字段完全一致：dockName/feeRate/feeType/remark/submitting） | Jaccard 68-74%、覆盖 78-89% | 单组件 + mode: create/edit/sub（收益/风险比最高） | ~320 行 |
| 8 | PublishAddressFormModal / PersonalAddressFormModal | Jaccard 56.8% | 单组件 + 全局/个人参数 | ~100 行 |
| 9 | DealerDetailModal / SubDealerDetailModal | Jaccard 76%、覆盖 90.7% | 单组件 + 层级参数 | ~260 行 |
| 10 | GlobalAddressTab / PersonalAddressTab（同字段 keyword/pageSize/分页项） | Jaccard 70.4%、覆盖 87.8% | 单 Tab 组件 + 数据源参数 | ~380 行 |
| 11 | ItemCardRelationModal / CardItemRelationModal（商品/卡券挂接弹窗同构） | Jaccard 45.9%、结构相似 85% | 单组件 + 目标类型参数（收益最大但风险中高，最后做） | ~500 行 |
| — | DeliveryBlockRulesModal / RefundCancelModal | Jaccard 仅 29.6%（相同行全是外壳） | **保留**（业务域不同，仅共享 Modal 壳） | — |

### 横向改造（追加，单独立项）

| # | 重复项 | 位置 | 方案 | 收益 |
|---|---|---|---|---|
| 13 | **ModalShell**：Accounts.tsx 内含 13+ 个内联 Modal 重复 `modal-overlay` 外壳；全站 Modal 层级不一致（ConfirmModal/DisclaimerModal z-[200] vs PopupAnnouncementModal z-[100]，抽壳时统一层级） | Accounts.tsx（13+ 处）、components/common/*Modal* | 抽全站 `ModalShell`（overlay/容器/层级统一），比合并单一 Modal 对收益更大 | 横向收益 >500 行 |
| 14 | **成功率公式**：`((success/total)*100).toFixed(1)` 复制 9 处；BatchLogList.tsx:327-352 内联清空弹窗未复用 ConfirmModal | BatchLogList.tsx 等 9 处 | 抽 `renderRateText()`；清空弹窗改调 ConfirmModal | ~40 行 |

### 路由/守卫重复（第三批）

| # | 重复项 | 方案 | 收益 |
|---|---|---|---|
| 12 | App.tsx(455行) vs AdminApp.tsx(275行)：PageLoading、ProtectedRoute(182)/ProtectedAdminRoute(149，~140 行共享)、bootstrapTheme、~30 个 admin 懒加载、admin 路由段全重复 | 抽 `useProtectedRouteGuard` + admin 路由配置数组 | 250-300 行 |

### 已收敛（确认无需动）
批次日志 9 组页面（BatchLogList/BatchLogDetail + batchLogFactory 已统一）、FallbackAccountManager、PublishAddresses Tab 壳、AuthNavbar。
**排除误报**：「续期」两处语义不同（Accounts 续登录 token vs PersonalSettings/RenewModal 会员续期），非重复。

---

## 二、后端（5 大簇，按收益/风险比排序）

| # | 重复簇 | 位置 | 方案 | 收益/风险 |
|---|---|---|---|---|
| 1 | **批次日志**：5 类已收敛，4 类仍内联 SQL（login_renew/close_notice/cookies_refresh/api_cookie_renew）+ **"清空10天前日志"接口 8 份逐字同模板** + 分页参数校验/响应组装复制 | admin.py:1080-1211、1254-1375；cookies_refresh_logs.py:22-151；api_cookie_renew_logs.py:43-215；清空: admin.py:884/922/960/1045/1215/1379、api_cookie_renew_logs.py:218、product_publish.py:1050 | 4 类并入 ScheduledBatchLogService（status 列参数化）；抽 `clear_old_logs(model, days=10)` 与分页响应助手 | **500-700 行 / 低** |
| 2 | **Cookie 工具**：5+ 处内联 split(';')/split('=')、多域 payload 展开、导出/合并（标准件 trans_cookies/cookie_refresh 已存在未复用） | xianyu_utils.py:53-66、browser.py:194-204、xianyu_publisher.py:208-222、cookies.py:133-142、cookie_renew_browser_service.py:566-608/834-871、cookies_refresh_service.py:78-103 | trans_cookies 空值容忍化；新增 cookie_dict_to_playwright_payloads / browser_cookies_to_header | 80-120 行 / 低 |
| 3 | **AI 配置归一化**：DEFAULT 字典 3 份、_extract_* 三段式 3 份、build_fallback_settings 2 份、文本归一化 2 份（请求构造本身已集中） | ai_reply_service.py:25-45/54-75、user_ai_config_service.py:21-34/75-95/181-198、ai_reply_engine.py:332-348/350-373/715-732/95-114 | 单一 DEFAULT + normalize_ai_settings_payload 入口 | 120-160 行 / 低 |
| 4 | **浏览器编排层**：7 处各自"启动→连比特→建页→注 cookie→清理"；_clean_singleton_lock_files 三处逐字同（slider_stealth.py:241-275、cookie_renew_browser_service.py:335-358、drissionpage_slider.py:175-197）；反检测脚本 4 处内联（browser_features 标准版未复用） | 见报告一 | 抽 BrowserSession 决策树 + 槽位/账号锁 contextmanager；**顺带修复 cookies_refresh_service 缺账号锁/槽位的隐患** | 450-550 行 / 中（风控链路，分服务灰度） |
| 5 | **滑块判定/距离/轨迹**：距离计算 2 份 JS 逐字同（verification_checker.py:126-195 vs real_mouse_coordinates.py:73-103）；x5sec 判定 5+ 处；轨迹 2 套同构三阶段 | 见报告二 | 只"提取函数+改调用"，不改算法，抽取后跑验证码放行回归 | 200-300 行 / 中高 |

---

## 三、合并执行顺序（推荐）

**第一批（低风险机械抽取，可并行）**
1. 前端 1-6：PaginationBar / 批量删除 hooks / 下载与剪贴板工具 / API 工厂 / 死代码清理
2. 后端 1-3：批次日志收敛 + clear_old_logs、Cookie 工具、AI 归一化

**第二批（中风险弹窗合并，逐项回归）**
3. 前端 7-10：Dock 三件套 → 地址表单 → 分销商详情 → 地址 Tab
4. 前端 12：App/AdminApp 路由守卫抽取

**第三批（谨慎，需灰度/放行回归）**
5. 前端 11：Item/Card 挂接弹窗合并（收益最大、风险中高）
6. 后端 4：浏览器编排抽取（顺带修 cookies_refresh 缺锁隐患）
7. 后端 5：滑块收敛

总计预期回收：**前端 ~3,500-4,600 行 + 后端 ~1,400-1,900 行**。

---

## 四、执行状态（2025-XX 去重重构阶段，已复检）

### 已完成

| 阶段 | 条目 | 落地 | 提交 |
|---|---|---|---|
| 前端第一批 | #1 PaginationBar（三种形态 variant） | `components/common/PaginationBar.tsx`，页面批量换用 | 7cf4f95 |
| 前端第一批 | #2 useBatchDelete 泛型 hook（pruneTo / onDeleted 透传结果） | `hooks/useBatchDelete.ts`，Orders/Cards/ListingMonitor/MessageFilters/PersonalBlacklist/ProductMaterials 等接入 | 7cf4f95 |
| 前端第一批 | #3 导出下载 | `utils/download.ts::downloadBlob`，5 处换用 | 17d8734 |
| 前端第一批 | #4 复制剪贴板 | 裸写 navigator.clipboard 9+ 处改调 utils/clipboard | 17d8734 |
| 前端第一批 | #5 API 双胞胎 | collectFallbackAccount/orderFallbackAccount 抽工厂 | 98b28db |
| 前端第一批 | #6 死代码 | DisclaimerContent.tsx 删除 | 98b28db |
| 前端第二批 | #7 Dock 三件套 | DockFormModal（create/edit/sub）+ mode，删 DockModal/EditDockModal/SubDockModal | 9b5a2a9 |
| 前端第二批 | #8 地址表单 | AddressFormModal（全局/个人参数），删 PublishAddressFormModal/PersonalAddressFormModal | 9b5a2a9 |
| 前端第二批 | #9 分销商详情 | DealerDetailModal(mode)，删 SubDealerDetailModal | 013bcc2 |
| 前端第二批 | #10 地址 Tab | AddressListTab，删 GlobalAddressTab/PersonalAddressTab | 013bcc2 |
| 前端第二批 | #12 路由守卫 + admin 懒加载 | ProtectedRouteGate + AdminRoutes 独立模块 + `IS_LOCAL ? null : React.lazy(...)` 编译期折叠（修 React.lazy 副作用致 rollup 不摇树）；**验证 local 构建 admin chunk = 0、full = 18** | aaa9ebb |
| 前端第三批 | #11 挂接弹窗 | RelationPickerModal 泛型骨架，ItemCardRelationModal/CardItemRelationModal 改薄适配器 | 2b76bba |
| 前端第三批 | #14 成功率公式 | renderSuccessRateText()（fallback 语义与原实现对齐为 '0%'）；BatchLogList 清空弹窗复用 ConfirmModal | 720d316 |
| 后端 #1 | 批次日志收敛 + clear_old_logs | ScheduledBatchLogService：clear_old_logs(model, days, extra_filters)、extra_summary_columns/extra_columns/account_status_model 参数化；4 类新 list/get（login_renew/close_notice/cookies_refresh/api_cookie_renew）；8 份"清空10天前"内联接口替换；cookies_refresh/api_cookie_renew 保留路由级日期校验分支（含 user_id 作用域） | 720d316 |
| 后端 #2 | Cookie 工具 | trans_cookies 空值容忍化；cookie_dict_to_playwright_payloads / browser_cookies_to_header | 720d316 |
| 后端 #3 | AI 配置归一化 | AI_SETTINGS_DEFAULT 单份 + normalize_ai_settings_payload（7 兼容开关）+ build_fallback_settings 收敛 | 720d316 |
| 前端第一批（补） | #6 PasswordInput 统一 | PasswordInput 扩展（受控 visible/onVisibleChange、样式透传、multiline/masked/rightSlot）；Login×2/Register/ForgotPassword/Accounts×2/Settings×4/PersonalSettings×2 共 12 处内联显隐迁入；保留多字段共享显隐与关窗复位语义 | a214e3e |
| 后端 #4 | 浏览器编排层 | `common/utils/browser_orchestration.py`：clean_singleton_lock_files（3 份拷贝合并）、prepare_windows_proactor_event_loop（3 份）、STEALTH_NAVIGATOR_INIT_SCRIPT（2 份）、account_browser_guard（槽位+账号锁 scoped contextmanager）、connect_bitbrowser_or_launch_sync/async（7 调用方收敛）、teardown_browser_stack_sync；**修复 cookies_refresh_service 缺槽位/账号锁隐患**；concurrency 延迟导入规避循环 | ae0b727 |
| 前端 #13 | ModalShell 全站外壳 | `components/common/ModalShell.tsx`（variant css/motion）+ MODAL_Z 层级策略；ConfirmModal/DisclaimerModal/PopupAnnouncementModal/GetLocalVersion 手写遮罩收敛；Accounts 13 处内联弹窗 + 导入弹窗迁入；Items/CardFormModal/RelationPickerModal 的 60/70 魔法数字改常量；其余页面弹窗已统一走 CSS 壳 .modal-overlay（无重复，保持） | cf5cbe4 |

### 延期（已备方案，留灰度）

| 条目 | 延期理由 | 已备方案 |
|---|---|---|
| 后端 #5 滑块判定/距离/轨迹收敛 | 纯提取不改算法，但必须跑验证码放行回归，本机无测试环境 | 方案已审计；留放行回归 |

### 偏差记录

- Items.tsx（一套选择集驱动 6 种批量操作）与 Keywords.tsx（逐条循环 + 部分成功统计）**未套用 useBatchDelete**：前者选择集语义更宽，后者交互模型不同，强行套用会改变行为。
- 批量删除接入时修正两处原代码 bug：Set 误用 `.length`（改 `.size`/`.has`）、全选应调 toggleSelectAll。
- PasswordInput 迁移：Settings「第三方密钥显示」为按钮切换而非输入框，不在 PasswordInput 范围；PersonalSettings 备用 API Key 原无显隐按钮（共享主 Key 状态），迁入后补了自己的显隐按钮但保持共享显隐状态（行为不变、可用性提升）。
- 浏览器编排：滑块服务（slider_stealth/drissionpage_slider）槽位/账号锁跨任务生命周期持有，不适用 scoped guard，保留原 acquire/close 结构；backend-web 两处无回退分支的异常类型由 Exception 收紧为 RuntimeError（消息不变、捕获路径一致）。
- ModalShell：`modal-overlay` CSS 壳站点（30+ 处）本身已无重复标记，未做纯 churn 式改写；Accounts 13 处为审计点名目标已迁入 React 壳。

### 复检证据

- `tsc --noEmit` 全量 exit 0；后端 19 个改动文件 + 本次 8 个文件 py_compile 0 失败。
- `scripts/smoke_browser_compat.py`、`scripts/smoke_slim_client_imports.py` 全过（DrissionPage 兼容层随包验证）。
- 浏览器编排行为冒烟：guard 获取/释放顺序（先账号锁后槽位）验证通过；无回退分支 RuntimeError 文案验证通过。
- Vite 双模式构建：local 模式 admin chunk = 0（摇树生效），full 模式含 AdminRoutes/admin 等后台 chunk（云端后台完整）。
