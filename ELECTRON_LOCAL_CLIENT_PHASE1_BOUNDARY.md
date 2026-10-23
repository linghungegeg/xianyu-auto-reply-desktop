# 阶段 1 边界确认：云端 Admin 与本地 Electron 客户端

确认日期：2026-08-07

本阶段只确认产品边界和通信面，不修改业务代码，不做 SQLite 迁移，不做 Electron 实现。

审计依据：

- 阶段 0 审计文档：`ELECTRON_LOCAL_CLIENT_PHASE0_AUDIT.md`
- 阶段计划：`ELECTRON_LOCAL_CLIENT_PLAN.md`
- 当前代码复核：`backend-web/app/api/routes/_exports.py`、`activation.py`、`auth.py`、`users.py`、`admin.py`、`system_settings.py`、`version.py`
- 当前数据模型复核：`common/models/user.py`、`user_setting.py`、`system_setting.py`、`xy_account.py`、`token_cache.py`

## 1. 云端 Admin 保留能力

阶段 1 确认后的云端 Admin 产品边界只保留以下能力：

1. 授权管理：软件账号授权、到期、续期、换绑规则、激活状态。
2. 用户管理：软件用户创建、禁用、角色、状态、到期时间、账号数量上限。
3. CDK 管理：生成、兑换记录、绑定机器、过期状态。
4. 套餐与能力策略：账号数量上限、续期价格、功能权限、AI 价格和主备策略等全局策略。
5. 版本管理：当前版本、远程版本检查、更新说明和下载信息。
6. 公告管理：普通公告、弹窗公告、登录页公开展示配置。
7. 全局策略：注册开关、登录验证码开关、登录页品牌配置、客户端允许读取的公开/半公开配置。

现有代码承载情况：

- 用户注册/登录已有 `POST /api/v1/auth/register`、`POST /api/v1/auth/login`。
- Admin 用户管理已有 `/api/v1/admin/users` 系列接口，模型字段包含 `status`、`role`、`account_limit`、`expire_at`。
- CDK/授权已有 `/api/v1/activation/admin/cards`、`/redeem`、`/status`、`/rebind` 和 `/client/*` 接口，复用 `xy_activation_logs`，没有第二套 license 表。
- 全局策略已有 `/api/v1/system-settings`，普通用户只返回 `NON_ADMIN_ALLOWED_KEYS`，管理员可更新策略。
- 版本检查已有 `/api/v1/version/current`、`/api/v1/version/check`。
- 公告已有 `/api/v1/announcements`、`/api/v1/popup-announcements` 及对应公开读取接口。

边界结论：

- 云端 Admin 是授权源和全局策略源。
- 本地客户端可以缓存授权状态，但缓存只能用于离线容错和启动加速，不能绕过云端授权源。
- 不新增第二套 Admin、不新增第二套激活系统、不新增第二套套餐系统。
- 现有 Admin 中数据管理、定时任务管理、日志清理、备份上传下载等运维型能力不纳入阶段 1 的产品边界；本阶段不删除它们，后续阶段只允许按既有架构做暴露范围控制。

## 2. 本地客户端承载能力

本地 Electron 客户端承载所有与普通用户闲鱼账号、运行任务和本机浏览器相关的能力：

1. User 工作台页面和本地 API。
2. 闲鱼账号管理、扫码登录、账密登录、Cookie 续期、Token 续期。
3. 自动回复、自动发货、订单、卡券、黑名单、消息过滤。
4. 商品素材、商品发布、发布日志、发布地址。
5. 商品监控、采集账号、下单账号、监控日志、价格快照。
6. AI 配置、AI 任务状态、AI 生成结果和素材落库。
7. 本地任务队列、任务状态、锁、冷却、去重和执行日志。
8. Playwright/Patchright 浏览器运行时、浏览器 profile、滑块相关本地状态。

必须留在本地的数据：

1. 闲鱼 Cookie。
2. 闲鱼 Token。
3. 闲鱼登录密码。
4. 闲鱼浏览器 profile 和会话数据。
5. 闲鱼账号代理密码。
6. 本地上传文件、素材图片、聊天图片、商品图片。
7. 本地任务执行明细、队列状态、去重状态、冷却状态。

边界结论：

- 云端 Admin 不接收、不保存、不展示用户闲鱼 Cookie、Token、登录密码或浏览器会话。
- 客户端不要求用户手动部署 MySQL 或 Redis；阶段 2 后本地 User 数据层以 SQLite 为目标。
- 客户端不得把敏感信息放入 URL、普通日志、错误信息或前端响应。
- 生产环境禁止 HTTP 明文回退；仅本机开发地址可以使用 `127.0.0.1` 或 `localhost` 明文。

## 3. 客户端本地目录结构

阶段 1 确认客户端运行目录固定为：

```text
data/app.sqlite
data/uploads/
data/cache/
data/browser_profile/
logs/
```

目录职责：

1. `data/app.sqlite`：客户端 User 数据主库，保存本地账号、Cookie/Token 缓存、素材、任务、日志索引和授权缓存。
2. `data/uploads/`：用户上传文件、素材图片、聊天图片、商品发布图片。
3. `data/cache/`：可重建缓存、临时下载、生成中间产物、短期 API 响应缓存；不得作为授权源。
4. `data/browser_profile/`：Playwright/Patchright 持久化浏览器 profile、扫码/账密登录会话、滑块会话。
5. `logs/`：客户端、本地 API、本地 websocket、本地 scheduler 的普通运行日志；日志内容必须脱敏。

目录边界：

- 不把 `data/browser_profile/` 上传到云端。
- 不把 `data/app.sqlite` 作为云端 Admin 的主库副本。
- 不在 `data/cache/` 中保存可替代明文 Cookie/Token 的长期副本。
- 不在 `logs/` 中记录 Cookie、Token、登录密码、卡密原文、机器码原文或浏览器会话内容。

## 4. 客户端与 Admin 最小通信接口

客户端与云端 Admin 只保留授权、账号、版本、公告和策略所必需的最小通信面。

| 能力 | 复用/定义接口 | 当前状态 | 边界要求 |
| --- | --- | --- | --- |
| 注册 | `POST /api/v1/auth/register` | 已有 | 只传软件账号注册信息；不得传闲鱼账号信息。 |
| 登录 | `POST /api/v1/auth/login` | 已有 | 只用于软件账号；返回软件登录凭证；不得传闲鱼 Cookie/Token。 |
| CDK 兑换 | `POST /api/v1/activation/client/redeem`、登录后可复用 `POST /api/v1/activation/redeem` | 已有 | CDK 和机器码只放请求体；日志和响应必须脱敏。 |
| 激活状态查询 | `POST /api/v1/activation/client/status`、登录后可复用 `POST /api/v1/activation/status` | 已有 | 云端返回授权状态、到期时间和脱敏机器码；本地缓存不是授权源。 |
| 续期 | `POST /api/v1/users/renew`；卡密续期继续走 CDK 兑换语义 | 已有 | 复用现有余额/到期逻辑；不新增第二套续期表。 |
| 换绑 | `POST /api/v1/activation/client/rebind`、登录后可复用 `POST /api/v1/activation/rebind` | 已有 | 复用 `xy_activation_logs.rebind_count` 规则；不在本地绕过云端限制。 |
| 版本检查 | `GET /api/v1/version/current`、`GET /api/v1/version/check` | 已有 | 生产更新地址必须使用 HTTPS；下载信息不得携带敏感参数。 |
| 套餐能力查询 | 复用 `/api/v1/users/me`、`/api/v1/system-settings` 和现有授权/用户字段，后续在既有 Admin 策略模型内补齐能力字段 | 部分已有 | 只能返回功能开关、额度、价格、到期等非敏感策略；不得新增第二套套餐服务。 |
| 公告读取 | `/api/v1/announcements/public`、`/api/v1/popup-announcements/public` | 已有 | 只读取公开公告内容；不得夹带客户端本地状态或闲鱼账号数据。 |

通信约束：

1. 云端请求只允许使用 HTTPS；生产环境不允许自动降级到 HTTP。
2. Cookie、Token、登录密码、浏览器会话、浏览器 profile、本地文件绝对路径不得出现在请求 URL。
3. 错误响应只返回可操作错误码/消息，不回显敏感输入。
4. 普通日志只能记录脱敏后的卡密、机器码、用户 ID、版本号和策略键名。
5. 客户端授权缓存必须带来源、过期时间和最近云端校验时间，缓存失效后必须重新向云端确认。

## 5. 禁止云端保存的数据

云端 Admin 禁止保存或展示以下数据：

1. 闲鱼 Cookie 原文。
2. 闲鱼 IM Token 原文。
3. 闲鱼登录密码。
4. Playwright/Patchright 浏览器 profile、LocalStorage、SessionStorage、IndexedDB、CacheStorage。
5. 浏览器会话目录压缩包或任意可恢复登录态的快照。
6. 本地上传图片的客户端绝对路径。
7. 用户本地 SQLite 文件或可恢复其中敏感字段的备份。

允许云端保存的最小授权/策略数据：

1. 软件用户 ID、用户名、邮箱、手机号、角色、状态。
2. 软件账号密码哈希。
3. 到期时间、账号数量上限、套餐/能力策略。
4. CDK 生命周期记录、脱敏机器绑定信息、兑换/换绑/过期状态。
5. 版本号、公告、全局策略键值。
6. 必要的授权审计和最小运行统计，且不得包含闲鱼登录态。

## 6. 阶段 2 进入条件

进入阶段 2 前必须满足：

1. 阶段 1 文档已提交为本地稳定点。
2. 工作区无阶段 1 以外暂存内容。
3. 没有业务代码改动混入阶段 1。
4. `参考源/` 目录未被暂存。
5. 本地目录结构已作为目标边界确认，但尚未创建业务迁移实现。
6. SQLite 迁移范围必须只覆盖 User 本地闭环所需表，不迁移云端 Admin 授权源。
7. 套餐能力查询若需补字段，必须在现有 `system_settings`、`users`、`activation` 或 Admin 策略边界内扩展，不得新增第二套服务。

## 7. 阶段 1 验收自检

验收标准覆盖：

1. 云端 Admin 边界已限定为授权、用户、套餐、版本、公告和全局策略。
2. 闲鱼 Cookie、Token、登录密码、浏览器数据已确认只留本地客户端。
3. 本地目录结构已定义为 `data/app.sqlite`、`data/uploads/`、`data/cache/`、`data/browser_profile/`、`logs/`。
4. 客户端与 Admin 的最小通信接口已列出，并标明当前复用状态。
5. 禁止云端保存的数据已明确列出。
6. 阶段 2 进入条件已明确。

独立复检项：

1. 本阶段不修改业务代码。
2. 本阶段不新增 SQLite 迁移。
3. 本阶段不新增 Electron 实现。
4. 本阶段不新增第二套 Admin、激活、服务管理、任务调度、扣费、通知或发布包机制。
5. 本阶段不暂存 `参考源/` 目录。
6. 本阶段文档不包含真实 Cookie、Token、登录密码、卡密、机器码、API Key 或浏览器会话内容。
