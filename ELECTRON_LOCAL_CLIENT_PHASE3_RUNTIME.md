# Electron 本地客户端阶段 3：本地服务运行时闭环

## 1. 阶段范围

本阶段只处理本地服务运行时：

1. 复用现有 `launcher.ServiceManager`。
2. 复用现有 `backend-web`、`websocket`、`scheduler` 的 `main.py` 和 `_bootstrap.py`。
3. 生成本地客户端 `.env`，让三服务使用 `data/app.sqlite`。
4. 启动器关闭时继续复用现有 `stop_all()` 停止服务。
5. 健康检查继续复用现有 `/health`。

本阶段不做 Electron 主进程、不做前端嵌入、不做打包发布、不新增第二套服务管理。

## 2. 产品入口调整

客户端 GUI 打开后不再以激活页作为首屏。

阶段 3 后的入口策略：

1. GUI 打开即准备本地运行环境。
2. 自动启动本地服务。
3. 自动打开本地客户端入口。
4. 注册/登录复用现有前端页面和后端接口：
   - `/login`
   - `/api/v1/auth/login`
   - `/api/v1/auth/register`
5. 激活、续期、CDK 后移到客户端设置/授权入口，不再阻断 GUI 首屏。

说明：阶段 3 仍是本地运行时阶段，真正的 User Web 嵌入 Electron 属于阶段 4。

## 3. 复用的现有能力

### 3.1 服务启动

复用 `launcher/service_manager.py`：

1. `start_python_service()` 启动 Python 子服务。
2. `start_frontend_server()` 托管现有 `frontend/dist`。
3. `start_all()` 按顺序启动：
   - `backend-web`
   - `websocket`
   - `scheduler`
   - `frontend`
4. `stop_all()` 停止子进程、关闭前端服务并释放端口。

### 3.2 子服务入口

复用现有入口：

1. `backend-web/main.py`
2. `websocket/main.py`
3. `scheduler/main.py`

对应业务启动逻辑仍在各自 `_bootstrap.py`，没有新增第二套服务入口。

### 3.3 健康检查

继续复用现有健康检查：

1. `backend-web`：`/health`
2. `websocket`：`/health`
3. `scheduler`：`/health`

`ServiceManager.start_all()` 启动服务后仍按服务端口等待健康检查通过。

## 4. 本地运行配置

`ServiceManager` 现在生成本地客户端运行配置：

```text
DATABASE_BACKEND=sqlite
LOCAL_CLIENT_MODE=true
LOCAL_CLIENT_DATA_DIR=data
LOCAL_SQLITE_PATH=data/app.sqlite
SQLITE_BUSY_TIMEOUT=30
STATIC_DIR=data
HOST=127.0.0.1
```

默认端口：

```text
backend-web: 8089
websocket:   8090
scheduler:   8091
frontend:    9000
```

端口可通过环境变量覆盖：

```text
BACKEND_WEB_PORT
WEBSOCKET_PORT
SCHEDULER_PORT
FRONTEND_PORT
```

本地服务间通信地址自动生成：

```text
WEBSOCKET_SERVICE_URL=http://127.0.0.1:<websocket_port>
SCHEDULER_SERVICE_URL=http://127.0.0.1:<scheduler_port>
BACKEND_WEB_SERVICE_URL=http://127.0.0.1:<backend_web_port>
FRONTEND_PUBLIC_URL=http://127.0.0.1:<frontend_port>
BACKEND_WEB_PUBLIC_URL=http://127.0.0.1:<backend_web_port>
```

## 5. 本阶段已移除的用户负担

1. GUI 首屏不再要求用户输入 MySQL 配置。
2. GUI 首屏不再要求用户输入 Redis 配置。
3. GUI 首屏不再要求先完成激活。
4. 本地客户端启动不再保存用户填写的数据库密码或 Redis 密码。

## 6. 明确未新增的机制

1. 未新增第二套 launcher。
2. 未新增第二套服务管理。
3. 未新增第二套健康检查协议。
4. 未新增第二套注册/登录系统。
5. 未新增第二套激活系统。
6. 未新增通知、扣费、任务调度或发布包机制。

## 7. 安全边界

1. 本地客户端服务只监听 `127.0.0.1`。
2. 本地 `.env` 不写入用户 MySQL/Redis 密码。
3. 闲鱼 Cookie、Token、登录密码仍不得进入 URL、普通日志、错误信息或前端响应。
4. 生产云端环境仍禁止 HTTP 明文回退。
5. 本地授权缓存只能作为缓存，云端 Admin 仍是授权源。

## 8. 验证结果

阶段 3 聚焦验证覆盖：

1. 本地运行 `.env` 生成。
2. SQLite、本地目录、本地端口写入。
3. 服务间通信 URL 动态生成。
4. 用户 MySQL/Redis 密码不再写入本地客户端服务 `.env`。
5. launcher、GUI、运行状态页语法检查通过。
6. 使用临时 SQLite 与动态端口实际调用 `ServiceManager.start_all()`：
   - `backend-web /health` 返回 200。
   - `websocket /health` 返回 200。
   - `scheduler /health` 返回 200。
   - `frontend /` 返回现有 `index.html`。
   - 验证后已调用 `stop_all()` 停止服务并恢复原 `.env`。

本阶段验证的是本地运行时配置和启动管理入口，不声称 Electron 嵌入、完整 UI E2E 或发布包已完成。

## 9. 阶段 4 进入条件

进入阶段 4 前必须满足：

1. 阶段 3 文档、代码、测试已提交稳定点。
2. 工作区无未提交的阶段 3 修改。
3. `参考源/` 目录未进入提交。
4. 本地服务运行配置验证通过。
5. 已明确阶段 4 只做 User Web 嵌入 Electron，不提前做发布包。

阶段 4 开始后才能处理：

1. Electron 加载现有 User 前端 dist。
2. 前端 API 地址改为本地 API。
3. 普通客户端不暴露 Admin 页面。
4. 激活/CDK 放入客户端设置/授权入口。
