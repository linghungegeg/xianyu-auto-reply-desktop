# 阶段 9：Electron 打包发布闭环

## 审计结论

1. 原有 `EXE打包构建.bat` 输出的是 Nuitka/Python 启动器，不能满足 Electron Windows 客户端打包要求。
2. 已将现有 `release\XianyuAutoReply` 发布目录复用为 Electron 包目录，没有新增第二套发布目录或第二个启动器。
3. Electron 主进程继续复用 `launcher/electron_runtime.py` 和 `launcher/service_manager.py`，本地业务服务仍是现有 `backend-web`、`websocket`、`scheduler`。
4. Electron 包内的 `resources\app` 同时承载现有 Electron 主进程、前端 dist、本地 Python 服务源码和 Python 运行时；浏览器内核改由用户本机安装的 BitBrowser 提供。

## 已实现能力

1. 现有 `EXE打包构建.bat` 生成 Windows Electron 包：
   - `release\XianyuAutoReply\XianyuAutoReply.exe`
   - `release\XianyuAutoReply\resources\app`
   - `release\app-v<version>.zip`
2. 内置前端 `frontend\dist`。
3. 内置本地运行依赖：
   - `backend-web`
   - `websocket`
   - `scheduler`
   - `common`
   - `launcher`
   - `python.exe`、`pythonw.exe`
   - Python `Lib`、`DLLs` 和根目录 DLL
4. 不再内置 Playwright/Patchright Chromium。启动浏览器任务时，客户端自动从 BitBrowser 注册表和本地配置发现安装路径与本地 API 地址，创建并连接仅由客户端管理的专用窗口。
5. 专用窗口仅保存 BitBrowser 返回的本地窗口标识映射到 `data\bitbrowser_profiles.json`，不写入闲鱼 Cookie、Token、登录密码或浏览器会话。
6. 包内会删除已确认的构建/测试工具目录：`artifact_tool_v2`、Nuitka、pip、setuptools、wheel、pytest 及其仅用于构建测试的依赖；不删除业务运行时库。
7. 包内会删除当前运行依赖闭包外且无代码引用的文档/SSH工具库：PDF、Word、PPT 处理库以及 `paramiko`、`invoke`。
8. 首次启动继续使用现有 `ServiceManager` 的 SQLite 初始化路径，不要求 MySQL 或 Redis。
9. Electron 主进程按打包路径解析 `resources\app`，不依赖源码目录。
10. Electron 主进程记录运行时 stdout/stderr、启动异常和退出事件到 `logs\electron-main.log`，复用现有日志目录。
11. 版本号继续读取现有 `launcher/version.py`；版本检查和更新提示继续复用阶段 8 已有版本接口与前端页面。
12. 构建脚本支持 `PYTHON_EXE`、`NPM_CMD`、`SKIP_FRONTEND`、`NO_PAUSE` 环境变量，便于非交互构建和验证。

## 客户端本地继续承载能力

1. SQLite、上传文件、缓存、浏览器 profile 和业务日志继续由本地客户端承载。
2. 闲鱼 Cookie、Token、登录密码和浏览器会话不进入云端 Admin。
3. 发布包不包含 `data`、服务运行时 `.env` 或用户上传数据；首次启动再由现有运行时生成本地配置。

## 复用的现有接口、模型和机制

1. Electron 入口：`electron/main.cjs`。
2. 本地运行时：`launcher/electron_runtime.py`。
3. 服务管理：`launcher/service_manager.py`。
4. SQLite 初始化：`common/db/local_sqlite.py`。
5. 前端构建：`frontend/package.json` 的 `build`。
6. 版本读取：`launcher/version.py`。
7. 发布目录和压缩包：现有 `release\XianyuAutoReply` 与 `release\app-v<version>.zip`。

## 验证结果

### 原阶段 9 打包验证

1. 前端构建：`npm run build` 返回码 0。
2. Electron 开发 smoke：返回码 0，现有本地四个服务均启动成功。
3. Electron Windows 打包：返回码 0，生成 `release\app-v1.0.7.zip`。
4. 包内 Python 自检：
   - `python.exe --version` 成功；
   - `import playwright, patchright, sqlite3` 成功；
   - `DLLs\_sqlite3.pyd` 和 `DLLs\sqlite3.dll` 存在。
5. 直接启动包内 `XianyuAutoReply.exe`：
   - 返回码 0；
   - 包内日志记录 `backend-web`、`websocket`、`scheduler`、`frontend` 均为 `true`；
   - 临时目录生成 `app.sqlite`；
   - 使用包内 `resources\app\pythonw.exe` 启动服务。
6. 阶段 9 静态测试、阶段 3/4/5 相关测试均通过。

### BitBrowser 减包改造验证

1. `python -m unittest tests.test_bitbrowser_client tests.test_bitbrowser_discovery tests.test_phase9_packaging_release tests.test_phase8_admin_cloud tests.test_phase7_core_business_local_closure tests.test_phase6_xianyu_local_session tests.test_phase5_electron_activation tests.test_phase4_electron_user_shell tests.test_phase3_local_runtime` 通过，结果为 40 passed。
2. `python -m py_compile` 覆盖 BitBrowser 客户端、现有浏览器启动点和本地运行时，返回码 0。
3. `node --check electron/main.cjs` 返回码 0。
4. `git diff --check` 返回码 0。
5. BitBrowser 本地 API smoke 通过：自动发现安装、启动本地服务、创建临时专用窗口、打开并返回 CDP、Playwright 连接成功、关闭并删除临时窗口；复查临时 smoke 窗口数量为 0。
6. 本次未重建新的 `release\app-v<version>.zip`；旧 `build_output/` 与 `release/` 已按忽略目录清理。

## 未覆盖风险

1. 本阶段未在全新 Windows 用户环境完成安装、权限、杀毒软件和无网络场景验收。
2. 本阶段未验证真实版本下载、替换、回滚和更新失败恢复。
3. 本阶段 smoke 结束后发现服务子进程需要独立复检清理；本次验证进程已结束，服务退出链路未作为阶段 9 新功能扩展。
4. 浏览器真实闲鱼登录、业务任务和多账号场景留到阶段 10。
5. BitBrowser 专用窗口的创建、打开和 CDP 连接已经按官方本地 API 接入；实际闲鱼登录、真实鼠标滑块和 DrissionPage 兜底链路仍需在装有 BitBrowser 的干净 Windows 环境完成端到端验收。
6. 未重新生成减包后的 zip，当前只能按已审计体积估算：去掉 `ms-playwright` 约减少 1.45GB，再去掉构建/测试/文档/SSH 工具目录、`pandas/numpy`、本地包不需要的 MySQL/Redis 客户端约减少 360MB；完整包体仍受 Electron 和 Python 运行时影响，200MB 目标需要后续做干净运行时依赖裁剪。
7. `pandas/numpy` 已裁剪：代码全文未发现运行引用，并且在阻断 `pandas/numpy` 导入后阶段 3-9 相关测试仍通过；Excel 导入导出继续使用 `openpyxl`。
8. 本地 SQLite 模式不再顶层导入 `redis`；打包脚本会排除 `redis`、`asyncmy`、`pymysql`，云端 Docker 依赖声明保持不变。

## 未修改的邻近问题

1. 未改造阶段 10 的完整业务验收。
2. 未新增安装器、自动更新器或第二套发布服务。
3. 未修改云端 Admin、用户、套餐、激活、扣费、通知和任务调度机制。
4. 未修改 `参考源/`、用户数据、日志历史和环境文件。
5. 未修改 DrissionPage 兜底浏览器内核选择；它仍保留原有 Playwright/Chromium 可执行文件探测逻辑。

## 阶段 10 进入条件

1. 使用按本脚本重新生成的 `release\app-v<version>.zip` 在新机器完成真实启动。
2. 完成新用户、CDK、到期、续期、换绑和本地闲鱼登录态验收。
3. 完成自动回复、自动发货、商品发布、商品监控、AI、素材发布、主备切换和去重验收。
4. 完成断网/弱网、重启恢复、敏感信息和授权边界复检。
5. 保持 Admin 云端不保存闲鱼 Cookie、Token、登录密码或浏览器会话。
