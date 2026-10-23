# Electron 本地客户端阶段 5：账号密码与 CDK 激活闭环

## 1. 阶段范围

本阶段只闭合账号密码登录与 CDK 激活：

1. Electron GUI 首屏继续打开注册/登录页。
2. 激活入口放在登录后的个人设置页。
3. 客户端生成机器码。
4. 云端 Admin 继续发放 CDK。
5. 客户端兑换 CDK 后保存本地授权缓存。
6. 客户端支持激活状态查询、续期兑换和换绑。
7. 本地客户端未激活或已到期时，拦截核心功能接口。

本阶段不做发布包、安装包、闲鱼登录态本地化、SQLite 迁移或第二套 Admin。

## 2. 审计结论

### 2.1 账号密码登录

现有前端已包含 `/login`、`/register` 路由，后端已包含：

1. `POST /api/v1/auth/login`
2. `POST /api/v1/auth/register`
3. `POST /api/v1/auth/verify`
4. `POST /api/v1/auth/refresh`

阶段 4 已让 Electron 加载 `/login?exe=1`，所以 GUI 打开后就是注册和登录，不新增桌面登录页。

### 2.2 Admin CDK 能力

现有 Admin CDK 能力可复用：

1. Admin 生成卡密：`POST /api/v1/activation/admin/cards`
2. 已复用 `xy_activation_logs`
3. 未新增 `xy_activation_cards` 或第二套授权表
4. 卡密生成结果返回明文仅限生成当次，其余展示使用脱敏值

### 2.3 客户端激活接口

现有云端 Admin 已有客户端公开接口：

1. `POST /api/v1/activation/client/redeem`
2. `POST /api/v1/activation/client/status`
3. `POST /api/v1/activation/client/rebind`

本阶段没有新增重复 API。Electron 通过 `launcher.activation` 调用这些既有接口。

## 3. 本阶段落地

### 3.1 Electron IPC

Electron preload 仅暴露本阶段需要的最小能力：

1. `getMachineId()`
2. `getActivationStatus()`
3. `redeemActivationCard(cardCode)`
4. `rebindActivationCard(cardCode)`

主进程使用 `launcher/electron_activation.py` 作为 IPC 助手。卡密通过 stdin 传入 Python 助手，不进入 URL，也不作为命令行参数。

### 3.2 本地授权缓存

本地授权缓存继续复用现有 `launcher.activation.save_license()` 和 `load_and_verify_license()`。

缓存路径跟随：

1. 优先：`LOCAL_CLIENT_DATA_DIR/license.dat`
2. 默认：`data/license.dat`

本地缓存只作为缓存。`server_card` 类型授权在可连接云端 Admin 时仍会通过云端接口确认状态；云端不可用且本地缓存未过期时仅用于离线容错。

### 3.3 个人设置页激活

登录后的个人设置页在 Electron 本地客户端中会：

1. 自动读取机器码。
2. 查询本地授权缓存状态。
3. 使用卡密兑换授权。
4. 使用卡密执行换绑。
5. 展示到期时间。

非 Electron Web 模式仍沿用现有登录态激活接口。

### 3.4 核心功能拦截

后端在 `LOCAL_CLIENT_MODE=true` 时启用本地授权拦截。未激活或到期时，核心功能 API 返回 403：

`软件未激活或已到期，请在个人设置中完成激活`

当前拦截覆盖：

1. 自动回复相关账号和消息接口
2. 自动发货和卡券接口
3. 商品发布接口
4. 商品监控接口
5. AI 设置和测试接口
6. 生图和素材发布所属的商品发布接口
7. 闲鱼登录、Cookie 刷新和采集相关核心接口

登录、注册、个人设置、激活、公告、版本检查不在本地授权拦截范围内。

## 4. 安全边界

1. CDK 不进入 URL。
2. CDK 不进入普通日志。
3. CDK 不作为 Electron 子进程命令行参数。
4. 机器码可展示给当前客户端用户，但日志和云端响应继续使用脱敏值。
5. 非本机 HTTP 激活接口会被拒绝；生产云端 Admin 必须使用 HTTPS。
6. 闲鱼 Cookie、Token、登录密码、浏览器会话仍不进入云端 Admin。

## 5. 未新增重复机制检查

本阶段未新增：

1. 第二套 Admin。
2. 第二套授权表。
3. 第二套激活服务。
4. 第二套任务调度。
5. 第二套通知。
6. 第二套扣费。
7. 发布包或安装包机制。

## 6. 验收对应

| 验收项 | 结果 |
| --- | --- |
| 未激活不能使用核心功能 | `LOCAL_CLIENT_MODE=true` 下核心 API 统一 403 拦截 |
| 已激活且未到期可以正常使用 | 本地缓存有效且未过期时放行核心 API |
| 到期后核心任务拒绝执行 | `load_and_verify_license()` 过期结果会触发 403 |
| 续期后功能恢复 | 个人设置页卡密兑换成功后写入本地授权缓存 |
| 换绑受 Admin 规则限制 | 复用云端 `/activation/client/rebind` 和既有 `rebind_count` |
| CDK、Token、机器绑定信息不进入 URL 或普通日志 | IPC stdin 传递 CDK；云端响应继续脱敏机器码 |

## 7. 验证记录

本阶段已验证：

1. Phase 5 静态复检测试通过。
2. Phase 2、3、4、5 聚焦回归测试通过：30 passed。
3. Electron 主进程和 preload 语法检查通过。
4. Python 激活助手、本地授权模块和 backend 启动模块语法检查通过。
5. 前端构建通过。
6. Electron smoke 仍可启动登录页。
7. Python 激活 IPC 助手可返回结构化机器码结果。
8. `git diff --check` 通过。
9. 暂存区只包含 Phase 5 相关文件。

验证期间首次 Electron smoke 使用随机端口时，backend 绑定端口被 Windows 拒绝，日志显示 `WinError 10013`。更换固定端口段后 smoke 通过；该失败不是 Phase 5 代码逻辑失败。

## 8. 阶段 6 进入条件

进入阶段 6 前必须满足：

1. 阶段 5 文档、代码、测试已提交稳定点。
2. 工作区无未提交的阶段 5 修改。
3. `参考源/` 目录未进入提交。
4. GUI 首屏仍为注册/登录。
5. 激活入口在个人设置页。
6. 本地授权缓存不能绕过云端 Admin 授权源。
7. 未提前实现发布包、安装包或闲鱼登录态本地化。
