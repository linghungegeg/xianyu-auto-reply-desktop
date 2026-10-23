# Electron 本地客户端阶段 7：核心业务本地闭环

## 1. 阶段范围

本阶段只闭合核心业务在本地客户端运行：

1. 自动回复走本地 WebSocket 服务。
2. 自动发货走本地 WebSocket 服务。
3. 商品发布走本地 backend-web 和本地 Playwright 发布链路。
4. 商品监控走本地 scheduler。
5. AI 生成结果写入本地素材库。
6. 素材库结果进入现有发布链路。
7. AI 主备通道切换继续复用现有 `AITaskService`。
8. 任务去重、扣费去重继续复用现有模型、发布日志和本地 SQLite 锁/缓存。

本阶段不新增第二套 AI 扣费、任务调度、发布链路、通知系统、任务队列或批量发布表。

## 2. 审计结论

### 2.1 自动回复

自动回复仍在 `websocket/app/services/xianyu/auto_reply_service.py` 中运行。该链路按闲鱼账号读取本地 `xy_accounts`，并通过 `distributed_lock` 做同会话/同消息互斥。本地 SQLite 模式下，`distributed_lock` 由 `common/db/redis_client.py` 的 `LocalSQLiteRedis` 落到 `xy_local_locks`，不要求用户部署 Redis。

### 2.2 自动发货与补发货

自动发货仍在 `websocket/app/services/xianyu/auto_delivery_handler.py` 中运行，定时补发货仍在 `scheduler/app/services/scheduler/redelivery_task.py` 中运行。两条链路继续复用 `try_acquire_delivery_lock()` 和 `release_delivery_lock()`，本地 SQLite 模式下锁写入 `xy_local_locks`。

发货内容、卡券、订单、消息日志仍复用现有模型和 WebSocket 内部接口，不新增发货系统。

### 2.3 商品发布

商品发布入口仍为：

1. `POST /api/v1/product-publish/publish/single`
2. `POST /api/v1/product-publish/publish/batch`
3. `GET /api/v1/product-publish/publish/batch/{batch_id}/status`

单品发布和批量发布继续复用：

1. `ProductMaterialService`
2. `PublishExecutorService`
3. `PublishLog`
4. `common.services.publish_execution_service.execute_single_publish`
5. `common.services.xianyu_publish_service`
6. `backend-web/app/services/xianyu_publisher.py`

发布成功、失败、进行中状态均写入现有 `xy_publish_logs`。

### 2.4 商品监控

商品监控入口仍为 `backend-web/app/api/routes/listing_monitor.py`，定时执行仍为 `scheduler/app/services/scheduler/listing_monitor_task.py` 的全局实例 `listing_monitor_task_service`。

采集任务、采集商品、监控日志、价格快照继续复用：

1. `xy_listing_monitor_tasks`
2. `xy_listing_monitor_items`
3. `xy_listing_monitor_logs`
4. `xy_listing_monitor_price_snapshots`

同一监控任务内按 `(monitor_task_id, item_id)` 去重。同一用户跨监控任务下单前复用 `has_owner_ordered_item()` 检查，避免同商品重复下单。

### 2.5 AI 素材与主备通道

素材 AI 入口仍为 `POST /api/v1/product-publish/materials/ai-generate`。该入口继续复用 `AITaskService.create_task()`、`run_with_fallback()` 和 `charge_task_once()`。

主通道失败后，备用通道复用同一个 `xy_ai_tasks.id`。扣费通过 `charge_task_once()` 基于同一任务 ID 幂等执行，余额和 `xy_fund_flows` 在同一事务内更新。

### 2.6 本地 Redis 替代

本地 SQLite 模式下，`get_redis_client()` 返回 `LocalSQLiteRedis`，将 Redis 子集语义收口到：

1. `xy_local_locks`
2. `xy_local_cache`

因此 AI 任务锁、发货锁、自动回复锁、商品缓存读写不要求用户部署 Redis。

## 3. 本阶段落地

### 3.1 批量发布状态可从本地发布日志恢复

原批量发布状态接口依赖 `PublishBatchStatusService` 的内存快照。服务重启后，即使 `xy_publish_logs` 中已有发布结果，接口仍会返回“状态已失效”。

本阶段只改 `backend-web/app/api/routes/product_publish.py`：

1. 内存快照存在时保持原行为。
2. 内存快照不存在但 `xy_publish_logs` 有该 `batch_id` 时，从既有发布日志聚合总数、成功数、失败数、进行中数、待执行数和账号维度状态。
3. 自动获取商品的同步状态在该降级路径标记为 `unknown`，因为该信息原本只在内存快照中，不伪造成功。
4. 不新增批量发布表、不新增任务队列、不改变发布执行链路。

## 4. 验收对应

| 验收项 | 结果 |
| --- | --- |
| 主通道成功 | AI 任务仍由 `run_with_fallback()` 先执行主通道 |
| 主失败备成功 | 备用通道复用同一 `xy_ai_tasks.id` |
| 主备都失败有明确错误 | `AITaskService` 将任务置为 `failed` 并记录错误类型 |
| 重复请求不重复扣费 | `charge_task_once()` 按任务 ID 和 `charge_status` 幂等扣费 |
| 重复任务不重复执行 | AI 任务锁、发货锁、监控下单去重均落到既有本地锁/模型 |
| 素材 AI 结果能继续发布 | AI 结果回填 `xy_product_materials`，发布链路读取同一素材库 |
| 多账号任务互不串号 | 发布、监控、自动回复、发货均按 `account_id` 和 `owner_id` 查询既有账号 |

## 5. 验证记录

本阶段已验证：

1. `C:\Users\Administrator\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe -m pytest tests/test_phase7_core_business_local_closure.py -vv` 通过，结果为 6 passed。
2. `C:\Users\Administrator\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe -m py_compile backend-web/app/api/routes/product_publish.py tests/test_phase7_core_business_local_closure.py` 通过。
3. `C:\Users\Administrator\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe -m pytest tests/test_phase7_core_business_local_closure.py tests/test_phase6_xianyu_local_session.py tests/test_phase5_electron_activation.py tests/test_phase4_electron_user_shell.py tests/test_phase3_local_runtime.py tests/test_phase2_sqlite_local_data_layer.py tests/test_stage5_admin_billing_activation.py tests/test_listing_monitor_stage2.py tests/test_listing_monitor_stage3.py tests/test_product_material_stage4.py` 通过，结果为 41 passed。
4. `node --check electron/main.cjs` 和 `node --check electron/preload.cjs` 通过。
5. `npm --prefix frontend run build` 通过。构建输出保留既有 Browserslist/baseline 数据过期提示，以及 `autoRate.ts` 在 `Accounts.tsx` 中同时静态/动态导入的 Vite 提示；本阶段未修改该邻近问题。
6. `XIANYU_ELECTRON_SMOKE=1 npm run electron` 通过，退出码为 0。smoke 使用临时 `LOCAL_CLIENT_DATA_DIR`、本地 SQLite、backend/websocket/scheduler/frontend 固定测试端口。
7. Electron smoke 后复检 `backend-web/.env`、`websocket/.env`、`scheduler/.env` 均不存在。

## 6. 安全边界

1. 本阶段未新增云端回传闲鱼 Cookie、Token、登录密码或浏览器会话。
2. 批量发布状态恢复只读取本地 `xy_publish_logs` 聚合数据，不返回 Cookie 或 Token。
3. AI 主备配置仍从既有系统设置或账号 AI 设置读取，本阶段不新增 AI 配置源。
4. 扣费仍复用 `xy_fund_flows` 和 `xy_ai_tasks.charge_status`。
5. 生产云端仍禁止 HTTP 明文回退。

## 7. 阶段 8 进入条件

进入阶段 8 前必须满足：

1. 阶段 7 文档、代码、测试已提交稳定点。
2. 工作区无未提交的阶段 7 修改。
3. `参考源/` 目录未进入提交。
4. 自动回复、自动发货、商品发布、商品监控、AI 素材、主备切换和去重/扣费去重均有本地复用证据。
5. 未新增第二套 AI 扣费、任务调度、发布链路、通知系统或批量发布表。
6. 未提前做 Admin 云端管理改造。
7. 未提前做发布包或安装包。
