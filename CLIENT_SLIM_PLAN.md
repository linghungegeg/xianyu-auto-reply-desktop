# 客户端瘦身方案（保留 Electron）

> 目标：把 EXE 客户端封包从 **680 MB 压到 ~300 MB 级别**，Electron 壳不动。
> 前提：user / admin 已经拆开（云端 admin 走 backend-web 的 cloud-admin 构建），
> 本地 EXE 是**纯用户端**，管理端页面和"只有后台才用"的依赖不再进包。

---

## 一、680 MB 是怎么来的（实测 breakdown）

| 部分 | 大小 | 性质 |
|---|---|---|
| `XianyuAutoReply.exe`（Electron 壳：Chromium+V8+Node） | 172.5 MB | 固定，保留 |
| Electron 根目录 DLL/dat（icudtl、libGLESv2、ffmpeg…） | ~45 MB | 固定，保留 |
| `locales\`（40 种语言包） | 38.3 MB | **可裁到 2 MB** |
| `resources\app\Lib`（整份 Python 3.14 安装目录） | 385.1 MB | 大头，可大幅裁 |
| ├ site-packages | 330.8 MB | 其中 playwright 驱动 101 MB + patchright 驱动 103 MB |
| ├ Lib/test（Python 自带测试） | 32.5 MB | 纯垃圾 |
| ├ __pycache__（.pyc） | 61 MB | 全树合计，可删 |
| ├ idlelib / ensurepip / pydoc_data / unittest / tkinter | ~6 MB | 基本用不到 |
| 业务代码（backend-web + websocket + scheduler + common + launcher） | ~8 MB | 要保留 |
| 前端 `frontend/dist` | 6.1 MB | 可压到 ~2 MB |
| data / logs / 其他 | ~2 MB | 保留 |

关键事实：
1. **Chromium 浏览器本身不在包里**——现有 `launcher/browser_setup.py` 已经是"首启 pip install playwright + install chromium"的逻辑，包内固化的是 101 MB 的 playwright **驱动**（node.exe + JS）。
2. patchright（103 MB）全项目只有 `common/services/captcha/slider_stealth.py` 一处 import，且有 playwright 回退，可以整体删除。
3. `tests/test_phase9_packaging_release.py` 第 110 行还断言"playwright 和 patchright 都要打进包"——这个断言要一起改。

---

## 二、分阶段执行方案

### 阶段 1：清垃圾（1 天，-230 MB → ~450 MB）

| 动作 | 位置 | 省 |
|---|---|---|
| 删 patchright 依赖，`slider_stealth.py` 只留 playwright 回退 | `site-packages/patchright`、`slider_stealth.py` 50-55 行、`tests/test_phase9_packaging_release.py` | **103 MB** |
| locales 只留 `en-US.pak` + `zh-CN.pak` | `EXE打包构建.bat` 打包清单 | **36 MB** |
| 删 `Lib/test` | 打包清单加删除规则 | **32.5 MB** |
| 删 `Lib/idlelib`、`Lib/ensurepip`、`Lib/pydoc_data`、`Lib/tkinter`* | 打包清单 | **~4 MB** |
| 删全树 `__pycache__`（.pyc 61 MB） | 打包后清理脚本（已有 `launcher/compile_pyc.py`，可反向加清理） | **61 MB**（首启稍慢 ~2-3 秒，可接受） |
| 删 `site-packages/PyInstaller` + `_pyinstaller_hooks_contrib`（构建工具不该进包） | 打包清单 | **5 MB** |

\* tkinter 0.6 MB 是 launcher 桌面 GUI 用的，**保留**；idlelib 才是 tkinter 的 IDE，可删。

### 阶段 2：浏览器驱动运行时化（2-3 天，-101 MB → ~350 MB）

现状：playwright 驱动 101 MB 固化在包里，但浏览器（~150 MB）本来就是首启下载的。
所以驱动也可以一样处理：

1. 包内删 `site-packages/playwright/driver` 目录，只保留 playwright 的 Python 包（~4 MB）。
2. 复用现有 `launcher/browser_setup.py::install_playwright_package()`：
   - 有网用户：首启自动 `pip install playwright`（锁定版本，如 `playwright==1.x.y`）+ `install chromium`。
   - 离线用户：`data/offline_deps/` 放 playwright wheel + chromium 离线包，配合现有 `离线依赖打包.bat` 生成。
3. 启动流程改为：用到浏览器功能的第一次调用前才触发安装（scheduler/websocket 启动时检查，缺了才装）。
4. 风险控制：版本必须锁定，避免 pip 拉到不兼容新版本导致滑块逻辑失效。

### 阶段 3：用尽 user/admin 拆分红利（2-3 天，-20~30 MB → ~320 MB）

既然云端 admin 已独立，本地 EXE 是纯用户端：

1. **前端本地构建瘦身**：`vite.config.ts` 新增 `VITE_APP_RUNTIME_MODE=local`（或复用 full 构建开关剔除 admin 路由），EXE 里的 `frontend/dist` 只含用户页面 + 本地设置页，去掉 Users/Logs/批次日志/公告管理等 ~20 个 admin 路由。6.1 MB → ~2.5 MB（叠加图片 WebP 压缩）。
2. **backend-web 本地版裁模块**：打包时剔除 admin-only 的 API 路由文件（用户管理、激活卡管理、云端公告推送等，本地用不到）。
3. **依赖面收紧**（逐个 grep import 核实后删）：
   - `openai` 11.7 MB —— 若 AI 打磨改走云端 API 可删；
   - `openpyxl` 1.9 MB —— 无 Excel 导出则删；
   - `DrissionPage` 1.6 MB —— 核实是否有服务在用；
   - `lxml` 8.9 MB / `Crypto` 6.7 MB —— 核实使用点，按需保留。

### 阶段 4：Python 运行时最小化（可选，3-5 天，再 -50~80 MB → ~250-270 MB）

1. 把"整份 Python 安装目录"换成 **embeddable Python + 按需 site-packages**：只装三个服务实际 import 到的 stdlib 模块（打包后自动扫 import 生成清单）。
2. **保持"单运行时 + 源码服务"结构**——不要把每个服务单独 PyInstaller 打包，否则 playwright 驱动会在 2-3 个服务里重复出现，反而变大。
3. 服务代码继续用现有 `.pyc` 编译发布（`compile_pyc.py`），不改运行方式。

---

## 三、目标对比

| 版本 | 封包大小 | 说明 |
|---|---|---|
| 现状 | **680 MB** | 双驱动 + 整份 Python + 全量页面 |
| 阶段 1 完成 | **~450 MB** | 纯清理，零业务风险 |
| 阶段 2 完成 | **~350 MB** | 驱动运行时化 |
| 阶段 3 完成 | **~320 MB** | 纯用户端功能面 |
| 阶段 4 完成 | **~250-270 MB** | 最小 Python 运行时 |

**保留 Electron 的地板：~250 MB**（壳 220 + Python 运行时 ~60 + 必需依赖 ~60 + 代码/前端 ~12，浏览器和驱动按需安装）。
要继续往下只能二选一：换壳（你已否定）或浏览器自动化上云（离线能力受损）。

补充：安装包层面再把最终目录打 7z/NSIS 压缩，安装包还能到 150-180 MB 左右；配合现有 `launcher/updater.py`，增量更新也会明显变小。

---

## 四、执行顺序与验收标准

1. **阶段 1**（先做，风险最低）：封包 ≤ 460 MB，启动、登录、滑块验证、cookie 刷新四项冒烟全过。
2. **阶段 2**：删驱动后，断网用离线包装 playwright+chromium 走通滑块验证；联网首启自动安装走通。
3. **阶段 3**：EXE 里访问 `/admin/*` 路由返回 404/跳转，用户全部功能不受影响；云 admin 不受影响。
4. **阶段 4**：封包 ≤ 270 MB，三服务健康检查全绿。

建议按 1→2→3 依次落地，每阶段独立打包验证一次（用现有 `EXE打包构建.bat` + `tests/test_phase9_packaging_release.py` 扩展断言）。
