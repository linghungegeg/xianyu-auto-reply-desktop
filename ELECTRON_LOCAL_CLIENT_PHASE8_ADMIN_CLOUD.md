# 阶段 8：Admin 云端管理改造闭环

## 审计结论

1. Admin 后台继续复用现有 `backend-web/app/api/routes/admin.py`、`frontend/src/pages/admin/Users.tsx` 和 `frontend/src/pages/settings/Settings.tsx`，没有新增第二套 Admin。
2. 软件用户继续复用 `common/models/user.py` 的 `xy_users`，用户状态、角色、账号数量上限和到期日分别由 `status`、`role`、`account_limit`、`expire_at` 承载。
3. CDK/激活/换绑继续复用 `backend-web/app/api/routes/activation.py` 与 `xy_activation_logs`，没有新增授权表。
4. 套餐能力继续复用现有用户字段和 `xy_system_settings`：账号数量上限、注册默认天数、续期单价、菜单功能开关、AI价格和策略均在既有模型内管理。
5. 版本提示继续复用 `backend-web/app/services/version_service.py` 和 `xy_system_settings`，不触碰阶段 9 打包发布流程。
6. 公告继续复用 `backend-web/app/api/routes/announcements.py`、`backend-web/app/api/routes/popup_announcements.py` 及现有前端公告页面。
7. Admin 数据管理原有 `xy_accounts` 展示已对 `cookie`、`login_password`、`proxy_pass` 和 AI API Key 做脱敏；阶段 8 新增授权状态也只返回脱敏卡密与脱敏机器码。

## Admin 云端保留能力

1. 管理软件用户：创建、编辑、停用、启用、余额调整、到期日和账号数量上限。
2. 管理 CDK：生成天/周/月/季/年卡密，查看卡密生命周期、兑换用户、到期时间、换绑次数和脱敏机器码。
3. 管理套餐和功能权限：通过用户 `account_limit`、`expire_at`、`user.renew_month_price`、`user.register_default_days`、`navigation.hidden_menu_keys` 等既有字段和设置承载。
4. 管理到期、续期、换绑：用户到期日由 Admin 用户页管理；用户自助续期复用余额扣费链路；CDK 换绑复用既有 `/activation/rebind` 和 `/activation/client/rebind`。
5. 管理版本和公告：版本提示由 `software.version.*` 系统设置承载，公告和弹窗公告复用现有公告路由与页面。
6. 查看客户端授权状态和必要统计：Admin 用户列表展示授权状态，系统设置页展示卡密状态列表。

## 客户端本地继续承载能力

1. 闲鱼 Cookie、Token、登录密码和浏览器 profile 继续由本地客户端承载。
2. 本地运行数据、任务状态、素材、日志和 SQLite 缓存继续留在客户端。
3. 本地授权缓存只作为缓存；云端 `/activation/client/status` 仍是授权源。

## Admin 可查看的数据

1. 软件用户基础信息：用户名、邮箱、手机号、角色、状态、账号数量上限、余额、用户到期日。
2. 授权数据：授权状态、授权到期日、卡密周期、换绑次数、脱敏机器码、脱敏卡密。
3. 必要统计：用户数量、账号数量、卡密数量、业务统计和日志统计。
4. 公告、弹窗公告、版本提示和全局策略设置。

## Admin 禁止保存/展示的数据

1. 用户闲鱼 Cookie。
2. 用户闲鱼 Token。
3. 用户闲鱼登录密码。
4. 浏览器会话和浏览器 profile。
5. 完整机器码、普通历史卡密、API Key、代理密码等敏感字段。

## 客户端与 Admin 授权通信边界

1. 客户端只向云端授权接口发送卡密和机器码，接口为 `/api/v1/activation/client/redeem`、`/api/v1/activation/client/status`、`/api/v1/activation/client/rebind`。
2. 云端返回到期时间和脱敏机器码，不返回闲鱼 Cookie、Token、登录密码或浏览器会话。
3. 生产环境版本下载地址和更新服务器地址必须使用 HTTPS；本机开发仅允许 localhost 明文地址。

## 复用的现有接口和模型

1. Admin 用户：`/api/v1/admin/users`，`xy_users`。
2. CDK/授权：`/api/v1/activation/admin/cards`、`/api/v1/activation/redeem`、`/api/v1/activation/status`、`/api/v1/activation/rebind`、`xy_activation_logs`。
3. 套餐/策略：`/api/v1/system-settings`，`xy_system_settings`。
4. 版本：`/api/v1/version/check`，`version_service.py`，`software.version.*` 系统设置。
5. 公告：`/api/v1/announcements`、`/api/v1/popup-announcements`。

## 阶段 9 进入条件

1. 阶段 8 后端测试、前端构建和敏感字段扫描通过。
2. Git diff 仅包含阶段 8 Admin 云端管理相关改动。
3. 未新增第二套 Admin、用户、套餐、激活、任务调度、通知、扣费或发布结构。
4. 工作区仅暂存并提交阶段 8 相关文件，不包含 `参考源/`、`data/`、`logs/`、`frontend/dist/`、`node_modules/`、`.env`。
