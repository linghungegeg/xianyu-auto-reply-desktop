# 阶段 0 审计：Electron 本地客户端产品化

审计日期：2026-08-07

审计范围：

- `frontend` User/Admin 页面与 API 调用边界
- `backend-web` API 路由、数据库初始化、静态资源和服务间调用
- `websocket` 闲鱼账号连接、Cookie/Token、自动回复/发货链路
- `scheduler` 定时任务、监控、续期、补发货/补评价链路
- `launcher` 激活、MySQL/Redis 配置、服务启动/停止/健康检查、Nuitka 打包入口
- `common` 数据模型、MySQL/Redis、AI、素材、监控、发布、扣费和去重能力

本阶段只做审计，不改业务代码。

## 1. 当前融合源码状态

当前源码已经是融合底座，不是两个完全割裂的项目。

现有运行形态：

```text
launcher
  激活校验 / MySQL Redis 配置 / Playwright 浏览器检查 /
  启动 backend-web + websocket + scheduler + frontend 静态服务

frontend
  同一个 React 应用同时包含 User 工作台和 Admin 页面

backend-web
  API 网关、账号管理、订单、素材、发布、监控、AI、激活、Admin

websocket
  闲鱼账号 Cookie 加载、WebSocket/IM、自动回复、自动发货、滑块/Token

scheduler
  订单拉取、商品拉取、登录续期、Token 续期、Cookie 续期、商品监控、补发货、补评价等

MySQL / Redis
  主数据、配置、日志、任务状态、分布式锁
```

代码证据：

- README 描述 `backend-web`、`websocket`、`scheduler` 和 launcher 目录边界：`README.md:113`
- API 聚合在 `backend-web/app/api/routes/_exports.py:91`
- launcher 服务管理说明为启动 4 个子服务：`launcher/service_manager.py:1`
- websocket 启动时初始化并启动 `CookieManager`：`websocket/_bootstrap.py:96`
- scheduler 注册大量定时任务：`scheduler/app/services/scheduler_service.py:18`

## 2. User 前端页面与 Admin 页面边界

同一个 `frontend/src/App.tsx` 同时注册公共页面、User 工作台页面和 Admin 页面。

User 侧应进入 Electron 的页面：

- 仪表盘：`/dashboard`
- 数据总览：`/data-analysis/overview`
- 闲鱼账号管理：`/accounts`
- 在线聊天：`/online-chat-new`
- 商品管理：`/items`
- 卡券管理：`/cards`
- 订单管理：`/orders`
- 分销相关 User 页面：`/distribution/*`
- 商品发布：`/product-publish/materials`、`/single`、`/batch`、`/addresses`、`/logs`
- 商品监控：`/product-monitor/*`
- 自动回复：`/keywords`
- 消息日志：`/message-logs`
- 风控日志：`/risk-logs`
- 消息过滤：`/message-filters`
- 通知渠道/通知消息：`/notification-channels`、`/message-notifications`
- 黑名单：`/blacklist`
- 个人设置：`/personal-settings`
- 关于、教程、反馈、免责声明等普通用户页面

Admin 侧应留云端或从普通客户端裁掉入口：

- `/settings`
- `/admin/users`
- `/admin/logs`
- `/admin/account-login-logs`
- `/admin/db-backup-logs`
- `/admin/data`
- `/admin/*-batches`
- `/admin/scheduled-tasks`
- `/admin/announcements`
- `/admin/ad-manage`
- `/admin/popup-announcements`
- `/admin/fund-flows`

代码证据：

- 公共页面和受保护页面注册：`frontend/src/App.tsx:311`
- User 路由从 `/dashboard` 到 `/about`：`frontend/src/App.tsx:335`
- Admin 路由从 `/admin/users` 到 `/admin/popup-announcements`：`frontend/src/App.tsx:388`
- 主菜单区分 `mainNavItems` 与 `adminNavItems`：`frontend/src/config/navigation.ts:77`
- `adminOnly` 菜单只对管理员显示：`frontend/src/config/navigation.ts:142`
- EXE 模式已有强制隐藏菜单能力，但现在只隐藏商品发布和共享扫码相关入口：`frontend/src/config/navigation.ts:68`
- 前端 API 当前通过同源 `/api/v1` 代理访问，axios `baseURL` 为空：`frontend/src/utils/request.ts:5`

阶段结论：

- Electron 不需要重写第二套 User UI，应复用现有 React User 页面。
- 普通客户端必须裁掉或阻断 Admin 路由和菜单入口，不能只隐藏菜单。
- 现有 EXE 模式菜单隐藏能力可复用，但后续阶段需要扩大为“客户端 User 版访问边界”。

## 3. backend-web API 边界

User 本地 API 必须覆盖：

- 认证/用户状态：`/auth`、`/users`、`/user-settings`
- 闲鱼账号：`/cookies`、`/qr-login`、`/password-login`、`/cookie-refresh`
- 商品/订单：`/items`、`/orders`
- 商品发布：`/product-publish`、地址库、个人地址
- 商品监控：`/product-monitor/*`
- 自动回复/聊天：`/keywords-with-item-id`、`/messages`、`/default-replies`、`/chat-new`
- AI：`/ai-reply-settings`、`/ai-reply-test`
- 卡券/分销/资金相关 User 页面 API：`/cards`、`/distribution`、`/card-dock`、`/payment`
- 通知/过滤/黑名单/反馈/广告申请等 User API

云端 Admin API 应保留：

- `/admin`
- `/admin` 前缀下的日志、定时任务、数据管理、用户管理
- 激活/CDK 管理接口
- 云端版本、公告、套餐、授权策略接口

代码证据：

- API 聚合入口：`backend-web/app/api/routes/_exports.py:91`
- User 业务路由：`backend-web/app/api/routes/_exports.py:95`
- AI、消息、通知、系统设置路由：`backend-web/app/api/routes/_exports.py:119`
- Admin 功能路由：`backend-web/app/api/routes/_exports.py:148`
- 登录、Cookie、验证码路由：`backend-web/app/api/routes/_exports.py:160`
- Goofish、搜索、在线聊天路由：`backend-web/app/api/routes/_exports.py:172`

阶段结论：

- backend-web 既承载 User 又承载 Admin。
- 后续本地客户端不能复制一套 API，应从现有 router/service 中按边界复用和裁剪。
- Admin 路由如果随客户端一起打包，必须有服务端访问阻断，不能只靠前端隐藏。

## 4. 服务运行依赖审计

### 4.1 MySQL

当前所有服务共享 `common.core.config.BaseConfig` 的 MySQL 配置。

代码证据：

- MySQL 主机、端口、用户、密码、库名和驱动配置：`common/core/config.py:41`
- 同步/异步 MySQL URL 由配置拼接：`common/core/config.py:97`
- `common.db.session` 使用 `settings.async_database_url` 创建异步 SQLAlchemy engine：`common/db/session.py:107`
- backend-web 启动时检查数据库连接，失败退出：`backend-web/_bootstrap.py:44`
- backend-web 启动时执行 `init_database()`：`backend-web/_bootstrap.py:78`
- 初始化脚本包含大量 MySQL 方言 `CREATE TABLE`、`ALTER TABLE` 和索引迁移：`common/db/init_database.py:366`

阶段结论：

- 当前客户端无法脱离 MySQL。
- SQLite 本地化不是改连接串即可完成，必须处理 MySQL 方言 SQL、JSON、索引、`LAST_INSERT_ID()`、`SELECT ... FOR UPDATE` 等兼容问题。

### 4.2 Redis

Redis 当前主要用于连接池和分布式锁。

代码证据：

- Redis 配置项和 URL：`common/core/config.py:63`
- Redis 连接池：`common/db/redis_client.py:23`
- `DistributedLock` 使用 Redis `SET NX EX`：`common/db/redis_client.py:70`
- `distributed_lock` 上下文管理器：`common/db/redis_client.py:226`
- 发货锁 `try_acquire_delivery_lock`：`common/db/redis_client.py:271`
- AI 任务执行和扣费使用 Redis 分布式锁：`common/services/ai_task_service.py:75`
- 订单同步使用 Redis 账号级互斥锁，并在 Redis 不可用时有降级说明：`common/services/order_service.py:750`

阶段结论：

- Redis 不是业务数据主库，但承担并发控制。
- 本地化阶段不能新增第二套任务调度，应把现有锁语义迁成 SQLite 事务锁、本地进程锁或二者组合。
- 已有 `xy_token_cache` 明确“替代 Redis 缓存”，可作为后续迁移模式参考：`common/models/token_cache.py:1`

### 4.3 Playwright / Patchright / 浏览器数据

当前浏览器自动化分散在登录、滑块、Cookie 续期、搜索、发布等链路。

代码证据：

- launcher 启动子服务时设置 `PLAYWRIGHT_BROWSERS_PATH`：`launcher/service_manager.py:305`
- 浏览器目录优先级包含打包目录 `ms-playwright`、环境变量和用户缓存目录：`common/utils/browser_utils.py:91`
- 滑块处理使用持久化 `browser_data/user_{id}`：`common/services/captcha/slider_stealth.py:167`
- Cookie 浏览器续期使用 `launch_persistent_context` 和持久化用户数据目录：`common/services/cookie_renew_browser_service.py:412`
- scheduler 会清理 `websocket/browser_data/user_{account_id}`：`scheduler/app/services/scheduler/cleanup_browser_data_task.py:30`
- 商品发布服务通过 Playwright 注入 Cookie 并访问闲鱼页面：`backend-web/app/services/xianyu_publisher.py:147`

阶段结论：

- 后续本地客户端必须将浏览器二进制、profile、临时滑块目录和清理任务统一到客户端本地数据目录。
- 不能把用户闲鱼浏览器 profile 放到云端或公共目录。

### 4.4 静态资源与上传目录

代码证据：

- backend-web 启动时创建 `static/uploads/*`：`backend-web/_bootstrap.py:97`
- 上传目录封装：`backend-web/app/core/paths.py:26`
- launcher 前端静态服务代理 `/static/uploads/` 到 backend-web：`launcher/service_manager.py:27`
- 商品发布 AI 图片只允许 HTTPS、data URL 或本机静态上传路径：`backend-web/app/services/product_publish_service.py:120`

阶段结论：

- 本地客户端需将 `static/uploads` 改到客户端数据目录。
- 素材图片、聊天图片、关键词图片、商品发布图片必须本地持久化并由本地 API 提供访问。

## 5. 闲鱼账号、Cookie、Token、登录态

当前是多闲鱼账号管理。

关键存储：

- `xy_accounts.cookie`
- `xy_accounts.login_method`
- `xy_accounts.username`
- `xy_accounts.login_password`
- `xy_accounts.metadata`
- `xy_accounts.last_login_at`
- `xy_accounts.last_refresh_at`
- `xy_token_cache.token`
- `xy_token_cache.device_id`
- `xy_token_cache.expire_at`
- `xy_cookie_refresh_schedules`
- `xy_account_login_logs`

代码证据：

- 闲鱼账号表字段：`common/models/xy_account.py:31`
- Token 缓存表字段：`common/models/token_cache.py:27`
- 扫码登录成功后 upsert 账号 Cookie：`backend-web/app/services/account_service.py:461`
- 账密登录保存账号、密码、Cookie 和登录方式：`backend-web/app/services/account_service.py:523`
- websocket 启动时从数据库加载所有账号 Cookie：`websocket/app/services/xianyu/cookie_manager.py:101`
- websocket 启动后为启用账号启动任务：`websocket/app/services/xianyu/cookie_manager.py:497`

阶段结论：

- 闲鱼 Cookie、Token、登录密码和浏览器 profile 必须迁到本地 SQLite/本地目录。
- 云端 Admin 后续不能接收、存储或展示这些字段。
- 多账号能力必须保留，一个客户端应支持多个闲鱼账号独立运行。

## 6. AI、扣费、任务去重与素材发布链路

当前 AI 已经有统一任务表和扣费状态。

关键存储：

- `xy_ai_tasks`
- `xy_fund_flows`
- `xy_user_settings.balance`
- `xy_product_materials`
- `xy_publish_logs`

代码证据：

- AI 任务表包含 owner、任务类型、主备通道、结果、扣费状态：`common/models/ai_task.py:19`
- 扣费通过 `AITaskService.charge_task_once` 执行，使用 `ai_task_charge:{task_id}` 锁：`common/services/ai_task_service.py:58`
- 扣费写余额和 `FundFlow`：`common/services/ai_task_service.py:119`
- 扣费后将 `task.charge_status` 置为 `charged`：`common/services/ai_task_service.py:141`
- 素材 AI 生成复用统一 AI 任务链路：`backend-web/app/api/routes/product_publish.py:313`
- AI 生成可在扣费同事务前回填素材：`backend-web/app/api/routes/product_publish.py:442`
- 单品发布和批量发布复用 `PublishExecutorService`：`backend-web/app/api/routes/product_publish.py:538`

阶段结论：

- 后续不能新增第二套 AI 任务或扣费系统。
- 如果扣费仍由云端套餐/余额控制，客户端只能最小上报必要任务号/金额/状态，不能上传闲鱼 Cookie、Token、图片本地绝对路径或浏览器 profile。
- 如果扣费完全本地化，也必须保留 `AITask.charge_status` 的一次扣费语义。

## 7. 商品监控、任务状态与去重

关键存储：

- `xy_listing_monitor_categories`
- `xy_listing_monitor_tasks`
- `xy_listing_monitor_items`
- `xy_listing_monitor_logs`
- `xy_listing_monitor_price_snapshots`
- `xy_order_fallback_accounts`
- `xy_collect_fallback_accounts`

代码证据：

- 监控任务保存 owner、模式、AI 判断要求、采集账号、下单账号：`common/models/listing_monitor_task.py:23`
- 采集商品用 `(monitor_task_id, item_id)` 唯一约束区分新增/更新：`common/models/listing_monitor_item.py:22`
- 同用户同商品已下单成功时跳过重复下单：`common/services/listing_monitor_dedup.py:19`
- scheduler 注册商品监控、卖家补全、私信、自动下单任务：`scheduler/app/services/scheduler_service.py:37`

阶段结论：

- 商品监控应迁到本地服务和 SQLite。
- 去重不能丢失，尤其是同用户同商品下单去重、同任务采集商品唯一约束、任务执行日志。
- 多账号下单/私信必须继续按账号隔离。

## 8. 自动回复、发货、订单与卡券

关键存储：

- `xy_keyword_rules`
- `xy_default_replies`
- `xy_default_reply_records`
- `xy_auto_reply_message_logs`
- `xy_ai_chat_messages`
- `xy_orders`
- `xy_cards`
- `xy_card_item_relations`
- `xy_delivery_block_rules`
- `xy_confirm_receipt_messages`
- `xy_agent_orders`
- `xy_dock_records`

代码证据：

- 订单表按 owner、account、buyer 等维度索引：`common/models/xy_order.py:22`
- 卡券表按用户和启用状态索引：`common/models/card.py:17`
- 自动回复关键词规则按 owner 和 account 关联：`common/models/xy_keyword_rule.py:21`
- websocket 内部 API 覆盖发货、取消、发送消息、确认收货等操作：`websocket/app/api/routes/internal.py:940`
- 发货锁由 Redis lock 保护：`common/db/redis_client.py:271`

阶段结论：

- 自动回复、发货、订单、卡券应随 User 客户端本地化。
- 分销/对接卡券涉及多用户云端协作，不能在阶段 2 直接假定完全本地化；需要在后续阶段单独判定“本地可用子集”和“云端协作能力”。

## 9. 激活、CDK、到期、换绑

当前激活/CDK 已经复用 `xy_activation_logs`，没有单独 license 表。

代码证据：

- 激活码/CDK SQL 都指向 `xy_activation_logs`：`backend-web/app/api/routes/activation.py:60`
- 管理员生成天/周/月/季/年卡密：`backend-web/app/api/routes/activation.py:579`
- 登录用户兑换卡密会更新 `User.expire_at` 和卡密绑定机器：`backend-web/app/api/routes/activation.py:617`
- 登录用户一次换绑：`backend-web/app/api/routes/activation.py:690`
- 登录用户状态校验：`backend-web/app/api/routes/activation.py:727`
- EXE 客户端登录前兑换、状态、换绑接口：`backend-web/app/api/routes/activation.py:754`
- 机器码和卡密日志做了掩码：`backend-web/app/api/routes/activation.py:677`

阶段结论：

- 云端 Admin 必须继续作为授权源。
- 本地客户端只能保存授权缓存，不能新增第二套 license 表绕过云端。
- 客户端到期拦截应复用现有 User.expire_at/CDK 状态语义。

## 10. 当前 launcher 与发布链路

当前 launcher 不是完整业务客户端，而是激活 + 服务管理 + Web 入口。

代码证据：

- launcher 显示 MySQL/Redis 配置页面：`launcher/gui.py:321`
- 启动前验证 MySQL 和 Redis：`launcher/gui.py:480`
- `ServiceManager.generate_env_files` 写入 backend-web/websocket/scheduler `.env`：`launcher/service_manager.py:178`
- 启动 backend-web、websocket、scheduler 后做 `/health` 检查：`launcher/service_manager.py:416`
- 启动 `frontend/dist` 静态服务并代理 `/api/`：`launcher/service_manager.py:379`
- 停止时终止进程树并释放 8089、8090、8091、9000：`launcher/service_manager.py:473`
- Nuitka 脚本打包 launcher，并复制 backend-web/websocket/scheduler/frontend/dist 和浏览器：`EXE打包构建.bat:94`

阶段结论：

- 当前阶段 6 方向是“把现有 Web 服务打进 EXE 包”，不是最终 Electron 成品。
- Electron 产品化阶段应复用当前服务管理思想，但不能再要求用户填写 MySQL/Redis。
- 不应新增第二套 launcher；后续应让 Electron 主进程承接或调用现有服务管理能力。

## 11. 本地化迁移清单

### 11.1 必须本地化

这些能力与用户闲鱼账号、Cookie、任务执行和本机浏览器强相关，必须进入 Electron 客户端：

1. User 前端工作台。
2. User 本地 API。
3. 闲鱼账号管理：`xy_accounts`。
4. 闲鱼 Cookie、Token、Device ID、登录密码、登录日志。
5. Playwright/Patchright 浏览器、`browser_data`、滑块临时 profile。
6. 自动回复、默认回复、关键词规则、AI 聊天上下文。
7. 自动发货、订单、卡券、禁止发货规则。
8. 商品管理、商品发布、素材库、发布日志、发布地址。
9. 商品监控、采集商品、监控日志、价格快照、兜底账号。
10. 本地任务配置和执行日志。
11. 本地上传目录、素材图片、聊天图片、商品图片。
12. 本地锁、冷却、去重、任务状态。

### 11.2 必须保留云端

这些能力应由云端 Admin 继续管理：

1. 软件用户主账号。
2. CDK 生成、兑换记录、到期、续期、换绑规则。
3. 套餐、功能权限、版本策略。
4. 公告、版本检查、官方远程配置。
5. 管理员用户管理。
6. 管理员审计需要的授权状态和最小运行统计。
7. 支付、充值、提现、结算等资金管理能力，除非后续明确改成本地单机无资金系统。

### 11.3 暂不直接迁移，后续单独判定

这些能力涉及云端协作、公共内容或多用户关系，不能在阶段 2 直接搬成本地：

1. 分销货源广场、对接码、上下级分销关系。
2. 广告申请、广告管理、弹窗公告。
3. 意见反馈与管理员回复。
4. 共享多人扫码。
5. 远程滑块/远程过验证服务。
6. 远程官方广告和公告合并展示。
7. 数据库备份下载/上传管理。
8. Admin 数据表直接查看与清理。

## 12. SQLite 迁移重点表

优先迁移 User 本地闭环表：

```text
xy_accounts
xy_token_cache
xy_cookie_refresh_schedules
xy_account_login_logs
xy_catalog_items
xy_orders
xy_cards
xy_card_item_relations
xy_keyword_rules
xy_default_replies
xy_default_reply_records
xy_ai_chat_messages
xy_ai_tasks
xy_product_materials
xy_publish_addresses
xy_user_publish_addresses
xy_publish_logs
xy_listing_monitor_categories
xy_listing_monitor_tasks
xy_listing_monitor_items
xy_listing_monitor_logs
xy_listing_monitor_price_snapshots
xy_order_fallback_accounts
xy_collect_fallback_accounts
xy_message_filters
xy_notification_channels
xy_message_notifications
xy_personal_blacklist
xy_platform_blacklist
xy_risk_control_logs
xy_auto_reply_message_logs
xy_scheduled_tasks
xy_scheduled_redelivery_log
xy_scheduled_rate_log
xy_scheduled_polish_log
xy_scheduled_login_renew_log
xy_scheduled_token_renewal_log
xy_scheduled_cookies_refresh_log
xy_scheduled_api_cookie_renew_log
xy_scheduled_close_notice_log
```

需要拆分或保留云端主表：

```text
xy_users
xy_user_settings
xy_system_settings
xy_activation_logs
xy_fund_flows
xy_recharge_orders
xy_settlement_records
xy_announcements
xy_popup_announcements
xy_advertisements
xy_feedbacks
xy_feedback_messages
xy_dock_records
xy_dock_code_bindings
xy_agent_orders
```

说明：

- `xy_users` 在本地可保留“当前软件用户缓存/本地 owner 映射”，云端仍是用户主账号源。
- `xy_user_settings` 需要拆分：本地 UI/业务配置留本地，余额/授权相关由云端控制或最小同步。
- `xy_system_settings` 需要拆分：客户端本地运行设置留本地，套餐、通道、价格、公告等全局策略留云端。
- `xy_fund_flows` 是否本地化取决于后续扣费模式；不能在阶段 0 直接判定为完全本地。

## 13. 阶段 0 风险与后续约束

已确认风险：

1. 当前启动链路强依赖 MySQL/Redis，launcher 也要求用户填写连接配置。
2. 数据库初始化大量 MySQL 方言，SQLite 迁移需要专门兼容层或迁移脚本。
3. Redis 分布式锁保护 AI 扣费、发货、订单同步等关键并发点，不能直接删除。
4. Admin/User 共用同一个前端和 backend-web，Electron 客户端必须做服务端级 Admin 阻断。
5. 闲鱼 Cookie/Token/密码当前在数据库中，若部署在云端会集中保存用户闲鱼登录态。
6. 浏览器 profile 当前散落在 `browser_data`、`ms-playwright`、服务 cwd 相关目录，后续必须收敛。
7. 分销、广告、反馈、远程滑块等能力涉及云端协作，不适合和本地 User 闭环一起强行迁移。

阶段 1 入口条件：

1. 明确云端 Admin 和本地客户端的最终边界。
2. 明确本地目录结构。
3. 明确客户端与 Admin 的最小通信接口。
4. 明确哪些现有配置从 `xy_system_settings` 拆到本地，哪些继续由云端下发。

## 14. 独立复检结论

复检项：

1. 是否新增第二套 launcher、激活、扣费、任务调度、通知或发布机制：未新增，本阶段只新增审计文档。
2. 是否误改业务代码：未改业务代码。
3. 是否触碰用户已有无关修改或 `参考源/`：未触碰。
4. 是否把敏感信息写入文档：未写入真实 Cookie、Token、密码、卡密、机器码或 API Key。
5. 是否把构建成功当运行验收：未做运行验收声明，本阶段为审计阶段。

阶段 0 输出：

- 当前 User/Admin/服务/存储边界已审计。
- 本地化、云端保留、暂不迁移清单已输出。
- 阶段 1 入口条件已明确。
