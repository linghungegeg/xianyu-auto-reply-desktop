# 官方推荐：上报鉴权修复（2026-09-30）

修复「官方推荐」上报链路的**阻断性缺陷**：客户端上报不带任何云端凭证，
而云端 `/report` 需要登录鉴权 → 实测返回 **401**，上报永远失败，
「发布成功即进官方推荐」这条主路径实际是空的。

## 复检发现的三个缺陷

| # | 缺陷 | 影响 |
|---|---|---|
| P0 | 客户端 `report_items_to_cloud` 不带任何凭证，云端 `/report` 用 `get_current_active_user` 强制鉴权 | 上报恒 401，功能完全不可用 |
| P1 | 上报只挂在 backend-web 的**批量发布**里 | 单品发布 / 定时发布 / 飞书指令发布都不上报 |
| P2 | 后台联系方式只能新增，`adminDeleteContact` 是死代码（前端无入口） | 配错联系方式无法撤销 |

## P0 的修法：为什么用卡密+机器码，而不是云端登录令牌

上报发生在**发布成功之后的后台流程**里（`_sync_account_items_after_publish`）。
那时：
- 前端的请求上下文早已结束，拿不到 `localStorage.cloud_auth_token`；
- 后端进程里没有、也不该有用户的前端令牌；
- 定时发布（scheduler 进程）更是完全没有前端参与。

打包客户端唯一稳定可用的身份就是本机 `data/license.dat` 里的**卡密 + 机器码**，
云端 `/activation/client/*` 已用同一套凭证做公开端点鉴权（`_select_card_statement`）。
因此 `/report` 改为**双通道**：登录令牌优先，其次卡密+机器码。

校验项（与 `client/status` 对齐）：
1. 卡密存在且 `code_type LIKE 'card_%'`
2. `status == 'redeemed'`
3. `expire_at` 未过期
4. `bind_machine_id` 与请求机器码一致
5. 卡密已关联 `user_id`（未登录过的卡密无法归属上报者，直接拒绝）

> ⚠️ **时区陷阱**：卡密到期时间在库里是**北京时间 naive 值**
> （`activation.py` 用 `get_beijing_now_naive()` 写入）。若用 UTC 比较，
> 过期卡密会多活 8 小时。本补丁用 `get_beijing_now_naive()` 比较，
> 并在 `expire_at` 带时区时先转北京时间再比。

日志只打印打码卡密（`_mask_secret`），不落明文。

## 改动内容

- `backend-web/app/api/routes/official_recommendations.py`
  - `ReportRequest` 新增可选 `card_code` / `machine_id`
  - 新增 `_resolve_report_reporter()`：令牌优先、卡密兜底，返回 `User | None`
  - `report_items` 去掉 `get_current_active_user` 依赖，改用上述解析
  - 新增 `_mask_secret()`（日志打码）
  - 导入补齐：`Request`、`text`、`timedelta`、`JWTError`、`decode_token`、
    `TokenPayload`、`UserStatus`、`get_beijing_now_naive`
- 其余四个文件（模型 / `_exports` / DDL / `cloud_admin_main` 挂载）**本次无改动**，
  一并放在本目录便于部署时核对。

## 端到端验证（已在临时容器 rec-verify 实测通过）

容器内真实 HTTP 打 `/report`：

| 场景 | 结果 |
|---|---|
| 无凭证 | 拒绝「上报凭证无效，请重新激活或登录」 |
| 伪造卡密 | 拒绝 |
| 机器码不匹配 | 拒绝 |
| **本机真实卡密+机器码** | **通过**，商品入库；来源账号的商品自动 `approved` |
| 其他账号上报（未配为来源） | 不进推荐位（`created=0`，需后台先手动添加） |
| 无 `account_id` 上报 | 不自动上架（保持 `pending`） |
| 跨用户联系方式 | A 看 A 的、B 看 B 的，不串号 |

> 验证用的是**生产 MySQL**（容器与线上共用 `xianyu-mysql`）。测试数据按
> `E2E` / `AUTH` / `CHAIN` / `MACHINE` 前缀标记并已全部清理；
> 期间一度覆盖了原有的全局联系方式记录（`user_id=2, recommendation_id=NULL`），
> 已按原值恢复，最终库内 4 张表行数与验证前一致。

## 部署方式

线上**运行中的容器仍是 `7554a89`**（不含官方推荐）；但
`/opt/xianyu-cloud-admin/current/` 主机目录**已经有**官方推荐代码
（md5 `1cca20ae1e8ac3059d58bc92059a6ab5`，无鉴权修复）。所以：

1. 把本目录 `official_recommendations.py` 覆盖到
   `/opt/xianyu-cloud-admin/current/backend-web/app/api/routes/official_recommendations.py`
   （或对主机目录应用 `report-auth.patch`）
2. 重建并切换镜像（需把 compose 的 backend 镜像标签指到新构建）
3. 重启 `backend-web` 容器

**已于 2026-09-30 部署完成**（见下方「部署记录」）。

## 客户端侧（同一提交内）

- `common/services/official_recommendation_report.py`
  - 新增 `load_client_identity()`：读本机 `license.dat` 的卡密+机器码（大小写归一）
  - 新增 `report_account_items_to_cloud()`：查库→组装→上报，四条路径共用
  - `report_items_to_cloud()` 改为携带 `card_code`/`machine_id`；读不到身份则跳过
- 上报接线扩展到**四条发布路径**：`common/services/publish_execution_service.py`
  （单品/定时/飞书指令）、`common/services/promotion_publish_execution_service.py`
  （推广）、`backend-web/app/services/publish_execution_service.py`（批量）
- 前端后台联系方式表格补上删除入口（修复 P2）

客户端改动需**重新打包 EXE** 才生效。

---

# 部署记录（2026-09-30，已完成）

## 🚨 部署时避开的回退陷阱

`/opt/xianyu-cloud-admin/current/` **比线上运行容器旧**：
- 缺 14 个文件（`backend-web/app/api/routes/backup.py`、
  `backend-web/app/services/payment_gateway_service.py`、`common/services/sku_parser.py`、
  `common/utils/browser_orchestration.py`、`common/utils/browser_compat/*` 等）
- `cloud_admin_main.py` 少 31 行（线上挂载了 `payment` 路由，主机目录没有）
- `init_database.py` 相差约 7700 行

已有的 `official-rec` 镜像正是从该目录构建的，所以**它本身就是回退版**，
直接部署会删掉线上支付/备份等功能。

**因此本次采用「以线上镜像为基底 + 只叠加本次改动」的方式**，不碰主机目录：

```
FROM xianyu-cloud-admin-backend:7554a89        # 线上运行镜像
COPY common/models/official_recommendation.py          # 新增
COPY common/models/_exports.py                         # +11 行
COPY common/db/init_database.py                        # +66 行（4 张表 DDL）
COPY backend-web/app/api/routes/official_recommendations.py   # 新增
COPY backend-web/cloud_admin_main.py                   # +6 行（挂载路由）
```

> 三个被改文件都以**线上容器里的版本**为基线（用
> `docker exec xianyu-backend-web cat` 取出），再精确叠加改动。
> 主机目录版本**没有**被用于构建。

## 部署步骤（已执行）

1. 取线上三个待改文件作为基线，叠加改动（`_exports.py` 11 行、`init_database.py` 66 行、
   `cloud_admin_main.py` 6 行），与基线逐行 diff 确认改动范围。
2. 构建镜像 `xianyu-cloud-admin-backend:official-rec-auth`（overlay 方式）。
3. **部署前验证**（临时容器 `rec-deploy-check`，端口 18098）：
   - 17 个官方推荐路由全部注册
   - 线上功能模块可导入：`payment` / `backup` / `payment_gateway_service` / `sku_parser` 均 OK
   - 真实卡密鉴权端到端：无凭证被拒、本机真实凭证通过、来源账号商品自动 approved
4. 备份：`/tmp/backend-web-before-upgrade.json`（容器完整配置）、`/tmp/env.bak-20260930`
5. 改 `.env` 的 `CLOUD_ADMIN_BACKEND_IMAGE` 指向新镜像
6. `docker compose -f docker-compose.cloud-admin.yml up -d --no-build backend-web`
   （先 `--dry-run` 确认只重建 backend-web；`--no-build` 防止误从旧主机目录重建）
7. **上线后验收**：
   - 容器 `Up (healthy)`，镜像 `official-rec-auth`
   - 公网 `https://xy.1yxku.com`：`/health` `/api/v1/announcements/public`
     `/api/v1/version/check` 全部 200
   - 官方推荐 `/public/tags` 未登录返回 401（鉴权生效）
   - 真实卡密端到端验收全部 PASS
8. 清理临时容器 `rec-deploy-check`

> **端口注意**：backend-web 映射到宿主是 `127.0.0.1:19089`（不是 8089）。
> 容器内自测用 8089。宿主机 curl 打 8089 会得到 000。

## 回滚方式

```bash
cd /opt/xianyu-cloud-admin/current
sudo sed -i 's|^CLOUD_ADMIN_BACKEND_IMAGE=.*|CLOUD_ADMIN_BACKEND_IMAGE=xianyu-cloud-admin-backend:7554a89|' .env
sudo docker compose -f docker-compose.cloud-admin.yml --env-file .env up -d --no-build backend-web
```

旧镜像 `7554a89` 仍在本地，回滚只需改回标签重启。

## ⚠️ 遗留：生产库里的验证数据

四张表里存在**上一轮验证（04:54，部署前）**留下的示例数据，**尚未清理**：

| 表 | 内容 |
|---|---|
| `xy_official_recommendations` | id=2，名称「官方精选」 |
| `xy_official_recommendation_items` | id=3，`item_id='T1'`，标题「来源账号商品」，approved |
| `xy_official_recommendation_sources` | id=2，账号 `2297263553` |
| `xy_official_recommendation_contacts` | id=1（user_id=2 全局默认「微信: global123」）、id=2（user_id=2 推荐位2「微信: vip888」） |

这些是**功能演示数据**，不是真实业务数据。若不需要示例，可删；若要留着验证客户端展示，
则保留。`item_id='T1'` 明显是占位值，建议至少删掉这一条商品。

---

# 前端（云端后台 UI）部署记录（2026-09-30，已完成）

## 问题：后台管理页在客户端和云端都访问不到

- **客户端**：admin 后台被**编译期刻意摇除**（`App.tsx` 的
  `IS_LOCAL_CLIENT_FRONTEND ? null : React.lazy(() => import('./AdminRoutes'))`），
  EXE 里 105 个 assets 无任何 admin chunk。这是「客户端纯用户端、管理放云端」的既定设计。
- **云端**：只部署了后端（17 接口），**前端镜像还是 8-28 的 `7554a89`**，
  不含官方推荐页面 → 后台 UI 无处可点。

## 踩坑：云端前端的正确基线怎么定

排查过程（每个结论都有实测证据，避免重蹈「拿旧源码覆盖」的覆辙）：

1. **主机目录 `/opt/xianyu-cloud-admin/current/frontend` 不可用**：
   缺 `cloudApiConfig` 与 `PaginationBar`（官方推荐页面依赖），且 `App.tsx` 无 `AdminRoutesLazy`。
   实测把它当基线构建会报 3 个 TS 错误。
2. **`7554a89` 才含所需依赖**（`PaginationBar` 由 `7cf4f95` 引入、`cloudApiConfig` 已有）。
3. **线上产物结构**（从运行容器提取）：70 个 JS、无 `AdminRoutes-*.js`、无用户端页面
   （Dashboard/Items/Orders 全无）→ 是 **`cloud-admin` 模式**构建。
4. **关键：`AdminApp.tsx` 内联了 35 个 admin 路由，不引用 `AdminRoutes.tsx`**。
   所以 cloud-admin 模式下永远不会产出 `AdminRoutes` chunk。
   **最初我把官方推荐路由加到了 `AdminRoutes.tsx`（错的文件），因此产物里既多出
   `AdminRoutes` chunk、index 引用数也不对（108 vs 线上 64）。改到 `AdminApp.tsx` 后完全匹配。**
5. 构建模式由 compose 的 `build.args.VITE_APP_RUNTIME_MODE: cloud-admin` 注入。
   本地复现要写 `.env.cloud-admin`（`VITE_APP_RUNTIME_MODE=cloud-admin`），
   因为 vite 的 `loadEnv(mode)` 会优先读它；用 `set` 传环境变量在这个 shell 里不可靠。

## 改动清单（相对 git `7554a89`）

| 文件 | 改动 |
|---|---|
| `frontend/src/pages/admin/OfficialRecommendationsAdmin.tsx` | 新增（后台管理页） |
| `frontend/src/api/officialRecommendations.ts` | 新增（云端接口封装） |
| `frontend/src/AdminApp.tsx` | +2 行：lazy 常量 + `<Route path="admin/official-recommendations">` |
| `frontend/src/config/navigation.ts` | +3 行：菜单项、`CLOUD_ADMIN_ALLOWED_MENU_KEYS`、`CLOUD_ADMIN_ALLOWED_PATH_PREFIXES` |

> ⚠️ **云端 admin 有菜单与路径双重白名单**：只加菜单项不加白名单，菜单会被过滤掉
> （`getVisibleNavEntries` 里 `IS_CLOUD_ADMIN_FRONTEND && !ALLOWED_MENU_KEYS.has(key)` 直接 continue），
> 访问路径也会被 `isPathBlockedForUser` 拦。三处必须同改。

构建结果：`npx tsc --noEmit` 通过；产物 **71 个 JS**（线上 70 + 官方推荐 1），
无 `AdminRoutes` chunk、无用户端页面，`index` 引用 65 个（线上 64 + 1）。

## 镜像与部署

```dockerfile
# 多阶段：从零组装 html 目录，避免 COPY 叠加残留
# （单阶段 FROM xianyu-frontend:7554a89 + rm + COPY 会残留旧 index-*.js，实测过）
FROM xianyu-frontend:7554a89 AS base
FROM nginx:1.27-alpine
COPY --from=base /etc/nginx/conf.d/default.conf /etc/nginx/conf.d/default.conf
COPY dist /usr/share/nginx/html
```

镜像：`xianyu-frontend:official-rec`

部署：改 `.env` 的 `FRONTEND_IMAGE=xianyu-frontend:official-rec` →
`docker compose -f docker-compose.cloud-admin.yml --env-file .env up -d --no-build frontend`
（先 `--dry-run` 确认只重建 frontend）。

## 上线后浏览器验收（管理员令牌注入，实测）

访问 `https://xy.1yxku.com/admin/official-recommendations`，四个标签页全部正常：

| 标签页 | 渲染内容 |
|---|---|
| 推荐位 | 「官方精选」排序 99 启用（真实数据） |
| 来源账号 | 账号 `2297263553` 启用 |
| 推荐商品 | 暂无推荐商品（`T1` 占位已按用户要求删除） |
| 联系方式 | 用户2 的「微信: global123」（全局默认）+「微信: vip888」（官方精选专属） |

侧边栏出现「官方推荐」菜单（在「公告管理」之后）。

## 回滚

```bash
cd /opt/xianyu-cloud-admin/current
sudo sed -i 's|^FRONTEND_IMAGE=.*|FRONTEND_IMAGE=xianyu-frontend:7554a89|' .env
sudo docker compose -f docker-compose.cloud-admin.yml --env-file .env up -d --no-build frontend
```

备份：`/tmp/frontend-before-upgrade.json`、`/tmp/env.before-frontend.bak`

---

# 显示/隐藏改造 + 隐藏防覆盖（2026-09-30，已部署）

## 需求

用户要求把「通过/拒绝」简化为**显示/隐藏**（单个 + 批量），不搞审核那套。

## 改动

| 层 | 改动 |
|---|---|
| 云端模型 | `OfficialRecommendationItem` 新增 `hidden_by_admin`（TINYINT(1) NOT NULL DEFAULT 0） |
| 云端 DDL | 建表语句加列；`COLUMN_MIGRATIONS` 加迁移（老库启动自动补列，实测生效） |
| 云端路由 | `POST /items/review` 的 action 改为 `show`/`hide`（兼容旧 `approve`/`reject`） |
| 云端路由 | 上报逻辑：`if auto_approved and not hidden_by_admin` 才改状态 |
| 云端路由 | `/public` 加 `hidden_by_admin is False` 双重过滤兜底 |
| 前端 | 按钮改「显示/隐藏」+「批量显示/隐藏」，状态文案「已显示/已隐藏」 |

## 🚨 关键缺陷：隐藏会被上报撤销（已修）

原上报逻辑是：

```python
if auto_approved:
    row.status = _STATUS_APPROVED     # ← 无条件覆盖
```

管理员刚隐藏的商品，下一次客户端同步上报就把它改回 approved —— **隐藏形同虚设**。
来源账号的商品尤其明显（它们每次同步都会命中 `auto_approved`）。

修法：隐藏时打 `hidden_by_admin=1`，上报看到该标记就只刷新快照字段、不动状态；
显示时清除标记。已实测验证：隐藏后上报同一条商品，状态仍为 `rejected`/`hidden=1`。

## 两个踩坑（都实测过，写在这里避免重犯）

**① 字段加错了类。** `OfficialRecommendation`（推荐位）与
`OfficialRecommendationItem`（推荐商品）**都有 `sort_order`**，我用它当锚点
匹配到了前者，于是字段加在推荐位类上、ORM 里查不到该列。
必须用 item 类特有的锚点（如 `item_id` 或 `sort_order` + `synced_at` 组合）。

**② 基础镜像的 .pyc 盖住了新 .py。** 基础镜像里的
`__pycache__/official_recommendation.cpython-311.pyc` 时间戳**晚于** COPY 进来的
`.py`，Python 按 mtime 判断后加载了旧 pyc —— 表现是「文件里有字段、ORM 里没有」。
Dockerfile 里 COPY 之后**必须删掉对应 `__pycache__`**：

```dockerfile
RUN rm -f /app/common/models/__pycache__/official_recommendation*.pyc \
          /app/common/db/__pycache__/init_database*.pyc \
          /app/backend-web/app/api/routes/__pycache__/official_recommendations*.pyc
```

> 排查提示：用 `inspect.getsource()` 看实际加载的源码，比 `grep` 文件更可靠
> （grep 看的是磁盘文件，getsource 看的是 Python 真正加载的内容）。

## 验收（实测）

| 项 | 结果 |
|---|---|
| hide 接口 | `rejected` + `hidden_by_admin=1` |
| show 接口 | `approved` + `hidden_by_admin=0` |
| **隐藏后上报同一条** | **状态仍 rejected/hidden=1（未被覆盖）**，快照字段正常更新 |
| `/public` 可见数 | = `status=approved` 且 `hidden=0` 的数量 |
| 前端界面 | 每行「显示/隐藏」、批量「批量显示（N）/批量隐藏」、筛选「已显示/已隐藏/待审核」 |
