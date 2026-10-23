# Electron 本地客户端阶段 4：User Web 嵌入 Electron 闭环

## 1. 阶段范围

本阶段只处理 User Web 嵌入 Electron：

1. 新增最小 Electron 主进程。
2. Electron 启动时复用阶段 3 的本地服务运行时。
3. Electron 加载现有 `frontend/dist` 对应的本地客户端入口。
4. 前端进入 Electron 后强制客户端模式。
5. 普通客户端内不暴露 Admin 导航和 Admin 直达路由。

本阶段不做发布包、不做自动更新改造、不新增第二套前端页面、不新增第二套注册/登录系统。

## 2. 审计结论

### 2.1 前端入口

现有前端已经有注册和登录页面：

1. `/login`
2. `/register`

对应后端接口已经存在：

1. `/api/v1/auth/login`
2. `/api/v1/auth/register`

因此 Electron 不新增注册/登录页面，只加载现有 User Web。

### 2.2 客户端模式

现有前端已经有 `isExeMode` 状态与菜单过滤逻辑：

1. `frontend/src/store/menuVisibilityStore.ts`
2. `frontend/src/config/navigation.ts`
3. `frontend/src/App.tsx`

本阶段复用该状态，不新增第二套路由体系。

### 2.3 本地服务运行时

阶段 3 已经复用 `launcher.ServiceManager` 启动本地服务。本阶段新增的 Python 桥接脚本只调用：

1. `ServiceManager.start_all()`
2. `ServiceManager.stop_all()`

不实现第二套服务管理。

## 3. Electron 主进程

新增文件：

```text
electron/main.cjs
electron/preload.cjs
launcher/electron_runtime.py
```

职责：

1. `electron/main.cjs`
   - 启动 `launcher/electron_runtime.py`。
   - 等待本地前端端口可访问。
   - 创建 `BrowserWindow`。
   - 加载 `http://127.0.0.1:<frontend_port>/login?exe=1`。
   - 退出时停止本地运行时。

2. `electron/preload.cjs`
   - 只暴露 `window.xianyuElectron.isLocalClient`。
   - 不暴露 Node.js 能力给前端。

3. `launcher/electron_runtime.py`
   - 复用 `ServiceManager` 启动和停止本地服务。
   - 保持进程存活直到 Electron 退出。

## 4. 前端客户端模式

Electron 加载 `/login?exe=1` 后，前端会进入客户端模式：

1. `window.xianyuElectron.isLocalClient` 为真时启用。
2. URL 参数 `exe=1` 为真时启用。
3. 启用后写入本地 `localStorage`，避免路由跳转后丢失。

客户端模式下：

1. Admin 菜单不会显示。
2. Admin 直达路由会重定向到可访问的 User 页面。
3. 注册/登录仍复用现有页面。
4. 前端 API 仍使用相对路径，由阶段 3 本地前端服务代理到本地 API。

## 5. Electron 安全设置

`BrowserWindow` 使用：

```text
nodeIntegration=false
contextIsolation=true
sandbox=true
webSecurity=true
allowRunningInsecureContent=false
```

导航限制：

1. 主窗口只允许访问 `127.0.0.1:<frontend_port>`。
2. 非本地客户端 URL 会阻止窗口内导航。
3. 新窗口请求不会在 Electron 内打开。

## 6. 明确未新增的机制

1. 未新增第二套 User 页面。
2. 未新增第二套注册/登录系统。
3. 未新增第二套 Admin。
4. 未新增第二套服务管理。
5. 未新增第二套健康检查协议。
6. 未新增任务调度、扣费、通知或发布包机制。

## 7. 安全边界

1. Electron 只加载本地 `127.0.0.1` 客户端入口。
2. 前端不获得 Node.js 能力。
3. 闲鱼 Cookie、Token、登录密码仍不得进入 URL、普通日志、错误信息或前端响应。
4. 云端 Admin 仍不保存闲鱼 Cookie、Token、登录密码或浏览器会话。
5. 生产云端仍禁止 HTTP 明文回退；本阶段的 HTTP 仅限本机 `127.0.0.1`。

## 8. 验证结果

阶段 4 聚焦验证覆盖：

1. Electron 入口、preload、Python 运行时桥接文件存在。
2. Electron 主进程加载 `/login?exe=1`。
3. Electron 安全配置存在。
4. 前端 Electron 标识类型声明存在。
5. 前端 Electron/`exe=1` 客户端模式启用逻辑存在。
6. Admin 导航和 Admin 直达路由在客户端模式下被阻断。
7. Node 语法检查通过。
8. 前端 TypeScript/Vite 构建通过。
9. 相关 Python 阶段测试通过。
10. 使用临时 SQLite 与动态端口运行 Electron smoke：
    - Electron 进程启动成功。
    - 本地服务运行时启动成功。
    - Electron 加载本地客户端入口后自动退出。
    - 验证生成的 `.env` 已清理。

本阶段不声称已完成发布包和安装包验证。

验证期间 `npm install` 报告 1 个 high severity vulnerability；本阶段未执行 `npm audit fix --force`，避免引入阶段外依赖升级和破坏性变更。

## 9. 阶段 5 进入条件

进入阶段 5 前必须满足：

1. 阶段 4 文档、代码、测试已提交稳定点。
2. 工作区无未提交的阶段 4 修改。
3. `参考源/` 目录未进入提交。
4. Electron 壳、前端客户端模式和 Admin 阻断验证通过。
5. 已明确阶段 5 只做账号密码与 CDK 激活，不提前做发布包。
