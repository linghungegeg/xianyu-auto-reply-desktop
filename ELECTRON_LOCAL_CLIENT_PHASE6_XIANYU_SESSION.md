# Electron 本地客户端阶段 6：闲鱼登录态本地化闭环

## 1. 阶段范围

本阶段只闭合闲鱼登录态本地化：

1. 扫码登录在本地客户端服务中完成。
2. 账密登录在本地客户端服务中完成。
3. Cookie 写入本地 SQLite 的既有 `xy_accounts` 表。
4. Token 写入本地 SQLite 的既有 `xy_token_cache` 表。
5. Playwright、Patchright、DrissionPage 和真人鼠标滑块的浏览器数据写入 `data/browser_profile/`。
6. Cookie 续期、Token 刷新、本地滑块处理走本地服务。
7. 本地客户端禁止把闲鱼 Cookie、Token、登录密码或浏览器会话上传到云端 Admin。

本阶段不新增第二套闲鱼账号系统、登录流程、Cookie 表、任务调度、扣费、通知或发布包机制。

## 2. 审计结论

### 2.1 账号与 Cookie 存储

现有账号模型 `XYAccount` 已包含：

1. `xy_accounts`
2. `account_id`
3. `cookie`
4. `login_method`
5. `username`
6. `login_password`

阶段 2 已让本地客户端通过 SQLite 创建现有业务模型表。因此 Electron 本地客户端运行时，扫码/账密登录写入的是本地 `data/app.sqlite` 中的既有 `xy_accounts`，不是新账号表。

### 2.2 Token 缓存

现有 Token 缓存模型 `TokenCache` 已包含：

1. `xy_token_cache`
2. `user_id`
3. `token`
4. `device_id`
5. `expire_at`
6. `renew_expire_at`

阶段 2 已验证该表可在本地 SQLite 中初始化和更新。本阶段不新增第二套 Token 缓存。

### 2.3 扫码登录

现有扫码登录入口：

1. `POST /api/v1/qr-login/generate`
2. `GET /api/v1/qr-login/status/{session_id}`
3. `GET /api/v1/qr-login/cookie/{session_id}`

扫码成功后复用 `AccountService.upsert_account_from_qr()` 写入账号表。Electron 本地客户端下，后端服务连接本地 SQLite，因此 Cookie 留在本地。

### 2.4 账密登录

现有账密登录入口：

1. `POST /api/v1/password-login`
2. `GET /api/v1/password-login/check/{session_id}`
3. `DELETE /api/v1/password-login/cancel/{session_id}`

协议登录复用 `password_login_manager`，浏览器登录仍代理到本地 WebSocket 服务。两条路径仍使用现有账号服务和本地数据库，不新增登录流程。

## 3. 本阶段落地

### 3.1 本地浏览器目录

新增统一路径工具：

`common/utils/local_client_paths.py`

本地客户端显式设置 `LOCAL_CLIENT_MODE=true` 时：

1. 数据目录为 `LOCAL_CLIENT_DATA_DIR`。
2. 浏览器 profile 根目录为 `LOCAL_BROWSER_PROFILE_DIR`。
3. 未显式设置 `LOCAL_BROWSER_PROFILE_DIR` 时，回退为 `LOCAL_CLIENT_DATA_DIR/browser_profile`。

非本地客户端模式保持旧路径 `browser_data/`，避免影响云端/开发环境既有行为。

### 3.2 Runtime 环境变量

`launcher.ServiceManager` 为三个本地服务写入：

`LOCAL_BROWSER_PROFILE_DIR=<LOCAL_CLIENT_DATA_DIR>/browser_profile`

该变量和 `LOCAL_SQLITE_PATH` 一起进入 backend-web、websocket、scheduler，本地登录态和浏览器数据统一落在阶段 1 定义的数据目录内。

### 3.3 浏览器数据路径收口

以下既有模块已改为使用统一 profile 根目录：

1. Cookie 浏览器续期：`common/services/cookie_renew_browser_service.py`
2. Playwright 滑块：`common/services/captcha/slider_stealth.py`
3. DrissionPage 滑块：`common/services/captcha/drissionpage_slider.py`
4. 真人鼠标滑块：`common/services/captcha/real_mouse_slider.py`
5. 搜索浏览器缓存：`backend-web/app/services/search/browser.py`
6. 禁用账号浏览器数据清理：`scheduler/app/services/scheduler/cleanup_browser_data_task.py`

### 3.4 禁止云端接收登录态

本地客户端显式模式下：

1. 远程 Token 接口配置校验直接拒绝，避免 `data.cookies` 被发送到远程 Token 服务。
2. 外部 Cookie 同步接口直接拒绝，避免本地客户端开放外部回传入口。
3. 仍保留本地网页接口、本地浏览器续期、本地滑块处理。

## 4. 验收对应

| 验收项 | 结果 |
| --- | --- |
| 客户端重启后闲鱼账号仍可恢复 | 账号 Cookie 写入本地 SQLite 既有 `xy_accounts` |
| 多个闲鱼账号可同时管理 | 复用既有 `xy_accounts.account_id` 账号体系 |
| 一个账号失效不影响其他账号 | 浏览器 profile 使用 `user_<account_id>` 隔离 |
| 发布时使用对应账号 Cookie | 发布链路仍通过既有账号表读取对应账号 Cookie |
| 自动回复使用对应账号 WebSocket 连接 | WebSocket 服务仍从既有账号表读取账号 Cookie |
| 没有上传闲鱼 Cookie/Token 到云端 | 本地模式禁用远程 Token 请求和外部 Cookie 同步 |

## 5. 验证记录

本阶段已验证：

1. `python -m pytest tests/test_phase6_xianyu_local_session.py tests/test_phase5_electron_activation.py tests/test_phase4_electron_user_shell.py tests/test_phase3_local_runtime.py tests/test_phase2_sqlite_local_data_layer.py tests/test_stage5_admin_billing_activation.py tests/test_listing_monitor_stage2.py tests/test_listing_monitor_stage3.py tests/test_product_material_stage4.py` 通过，结果为 35 passed。
2. `python -m py_compile` 已覆盖本阶段修改的 Python 文件，语法检查通过。
3. `node --check electron/main.cjs` 和 `node --check electron/preload.cjs` 通过。
4. `npm --prefix frontend run build` 通过。构建输出保留既有 Browserslist/baseline 数据过期提示，以及 `autoRate.ts` 在 `Accounts.tsx` 中同时静态/动态导入的 Vite 提示；本阶段未修改该邻近问题。
5. `XIANYU_ELECTRON_SMOKE=1 npm run electron` 通过，退出码为 0。smoke 使用临时 `LOCAL_CLIENT_DATA_DIR`，并注入 `LOCAL_SQLITE_PATH`、`LOCAL_BROWSER_PROFILE_DIR` 所需运行时环境。
6. Electron smoke 后复检 `backend-web/.env`、`websocket/.env`、`scheduler/.env` 均不存在。
7. 本地路径 helper 在 `LOCAL_CLIENT_MODE=true` 时解析到 `data/browser_profile/`。
8. 远程 Token 和外部 Cookie 同步在本地模式下有拒绝分支。
9. `git diff --check` 通过，仅有仓库既有 CRLF 换行提示。

## 6. 安全边界

1. 闲鱼 Cookie 不进入云端 Admin。
2. 闲鱼 Token 不进入云端 Admin。
3. 闲鱼登录密码不进入云端 Admin。
4. 浏览器 profile 不进入云端 Admin。
5. 本地日志不得输出明文 Cookie、Token 或登录密码。
6. 生产云端仍禁止 HTTP 明文回退。

## 7. 阶段 7 进入条件

进入阶段 7 前必须满足：

1. 阶段 6 文档、代码、测试已提交稳定点。
2. 工作区无未提交的阶段 6 修改。
3. `参考源/` 目录未进入提交。
4. 本地 SQLite 和本地浏览器 profile 路径验证通过。
5. 本地模式不允许远程 Token 接口接收 Cookie。
6. 本地模式不开放外部 Cookie 同步。
7. 未提前做发布包或安装包。
