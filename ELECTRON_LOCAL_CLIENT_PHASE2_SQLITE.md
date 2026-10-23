# Electron 本地客户端阶段 2：SQLite 本地数据层闭环

## 1. 阶段范围

本阶段只处理本地客户端数据层切换：

1. 建立本地 SQLite 初始化流程。
2. 让 User 侧运行链路默认不依赖 MySQL。
3. 让 Redis 的锁、缓存、TTL、pipeline 基础用法在本地 SQLite 上可运行。
4. 复用现有模型、现有账号表、现有任务表、现有激活/CDK/Admin 机制。

本阶段不做 Electron 主进程、不做本地服务拉起、不做前端嵌入、不做发布包。

## 2. 审计结论

### 2.1 数据库入口

现有数据库统一入口集中在：

1. `common/core/config.py`
   - 原先默认生成 MySQL DSN。
   - 现增加 `DATABASE_BACKEND=sqlite`、`LOCAL_CLIENT_MODE=true`、`LOCAL_CLIENT_DATA_DIR=data`、`LOCAL_SQLITE_PATH`、`SQLITE_BUSY_TIMEOUT`。
   - SQLite 默认文件为 `data/app.sqlite`。

2. `common/db/session.py`
   - 原先始终按 MySQL async engine 参数创建连接。
   - 现按 `settings.is_sqlite_database` 分支，SQLite 使用 `sqlite+aiosqlite` 与 SQLite timeout。

3. `common/db/compat.py`
   - 原先线程本地 engine 使用 MySQL 连接池参数。
   - 现按 SQLite/MySQL 分支创建同步 engine。

4. `common/db/init_database.py`
   - 原先初始化路径面向 MySQL。
   - 现 SQLite 模式进入 `common/db/local_sqlite.py`，复用现有 `Base.metadata` 和默认数据，不走 MySQL 原始 SQL 初始化。

### 2.2 Redis 用途

现有 Redis 入口集中在 `common/db/redis_client.py`，被分布式锁、缓存、任务状态等调用复用。

本阶段没有新增第二套任务系统，只在 SQLite 模式下把同一入口替换为本地适配器：

1. `xy_local_locks`
   - 保存锁 key、value、过期时间。
   - 支持 acquire、release、extend、ttl。

2. `xy_local_cache`
   - 保存普通 key/value 与过期时间。
   - 支持 get、set、delete、ttl、pipeline。

### 2.3 现有模型复用

本阶段复用现有 SQLAlchemy 模型并注册缺失模型：

1. `common/models/_exports.py`
   - 注册 `TokenCache`，确保 SQLite 初始化时创建 `xy_token_cache`。

2. `common/services/token_renewal_cache_service.py`
   - MySQL 继续使用 `ON DUPLICATE KEY UPDATE`。
   - SQLite 使用 `ON CONFLICT DO UPDATE`。
   - 不新增第二套 Cookie/Token 表。

### 2.4 SQLite 兼容点

审计发现少量 MySQL 方言写法会阻塞 SQLite 本地运行，本阶段只做必要兼容：

1. `backend-web/app/api/routes/chat_new.py`
   - `func.IF(...)` 改为 SQLAlchemy `case(...)`。

2. `backend-web/app/api/routes/message_filters.py`
   - `LAST_INSERT_ID()` 在 SQLite 下使用 `last_insert_rowid()`。

3. `backend-web/app/api/routes/activation.py`
   - SQLite 下不使用 `FOR UPDATE`。
   - SQLite 下 `LAST_INSERT_ID()` 使用 `last_insert_rowid()`。
   - 仍复用现有激活、CDK、用户卡密逻辑，不新增授权源。

## 3. 本地目录结构

SQLite 模式启动初始化时保证以下目录存在：

```text
data/app.sqlite
data/uploads/
data/cache/
data/browser_profile/
logs/
```

说明：

1. `data/app.sqlite` 是本地客户端主数据库。
2. `data/uploads/` 保存本地上传文件和素材。
3. `data/cache/` 保存本地缓存文件。
4. `data/browser_profile/` 保存本地浏览器数据。
5. `logs/` 保存客户端本地日志。

## 4. 本阶段已覆盖的数据层能力

1. SQLite 初始化现有 User 必需模型表。
2. 初始化默认系统设置、默认定时任务、默认发货地址配置。
3. 自增主键在 SQLite 下可用。
4. Cookie/Token 缓存表 `xy_token_cache` 可创建并可 upsert。
5. Redis 锁语义在本地 SQLite 下可 acquire、extend、release。
6. Redis 普通缓存和 pipeline 基础行为在本地 SQLite 下可用。
7. 静态上传根目录在 SQLite 模式下指向本地 `data/`。

## 5. 明确未新增的机制

1. 未新增第二套 Admin。
2. 未新增第二套激活系统。
3. 未新增第二套账号表。
4. 未新增第二套扣费流水表。
5. 未新增第二套任务调度。
6. 未新增通知、发布包、launcher 或服务管理机制。
7. 未做 MySQL/SQLite 长期双写。

## 6. 安全边界

1. 本地 SQLite 可保存 User 运行数据、闲鱼账号状态、Cookie/Token 缓存、任务、素材和日志。
2. 云端 Admin 仍只作为授权、用户、套餐、版本、公告和全局策略来源。
3. 本地授权缓存只能作为缓存，不能替代云端授权源。
4. 云端不得保存闲鱼 Cookie、Token、登录密码或浏览器会话。
5. 敏感信息不得进入 URL、普通日志、错误信息或前端响应。
6. 生产环境禁止 HTTP 明文回退。

## 7. 验证结果

阶段 2 的聚焦验证覆盖：

1. 临时 SQLite 数据库初始化成功。
2. 本地目录 `uploads`、`cache`、`browser_profile`、`logs` 创建成功。
3. 关键表存在：`xy_accounts`、`xy_token_cache`、`xy_local_locks`、`xy_local_cache`。
4. `users` 表自增插入成功。
5. `TokenRenewalCacheService.upsert_token_cache` 首次写入和更新写入成功。
6. `DistributedLock` 在 SQLite Redis 适配下 acquire、extend、release 成功。
7. 本地 Redis pipeline 基础 set/get 执行成功。

本阶段验证的是数据层和最小兼容入口，不声称 Electron 运行时、前端嵌入、浏览器自动化或完整业务 E2E 已完成。

## 8. 阶段 3 进入条件

进入阶段 3 前必须满足：

1. 阶段 2 文档、代码、测试已提交稳定点。
2. 工作区无未暂存或未提交的阶段 2 修改。
3. `参考源/` 目录未进入提交。
4. 本地 SQLite 初始化、Token 缓存、锁缓存验证通过。
5. 已明确阶段 3 只做本地服务运行时，不提前做前端嵌入和发布包。

阶段 3 开始后才能处理：

1. 本地 API/WebSocket/scheduler 端口配置。
2. Electron 拉起和停止本地服务。
3. 服务健康检查。
4. 客户端异常状态展示。
