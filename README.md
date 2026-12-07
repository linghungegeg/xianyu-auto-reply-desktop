<div align="center">

# 懒人铺货

**闲鱼多账号自动化系统 · 增强分支** —— 账号托管 · 消息应答 · 自动发货 · 商品搬家与监控 · 发布分销 · 数据统计，桌面客户端与服务端一套代码。

<p>
  <img alt="version" src="https://img.shields.io/badge/version-3.0.2-blue.svg">
  <img alt="license" src="https://img.shields.io/badge/license-AGPL--3.0-orange.svg">
  <img alt="platform" src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg">
  <img alt="python" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="node" src="https://img.shields.io/badge/Node.js-18%2B-339933?logo=node.js&logoColor=white">
</p>

<p>
  <img alt="react" src="https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=white">
  <img alt="electron" src="https://img.shields.io/badge/Electron-31-47848F?logo=electron&logoColor=white">
  <img alt="fastapi" src="https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white">
  <img alt="fork" src="https://img.shields.io/badge/fork%20of-zhinianboke%2Fxianyu--auto--reply-181717?logo=github&logoColor=white">
  <a href="https://github.com/linghungegeg/xianyu-auto-reply-desktop/releases/latest"><img alt="download" src="https://img.shields.io/badge/download-Releases-brightgreen"></a>
  <img alt="status" src="https://img.shields.io/badge/status-%E5%87%86%E5%A4%87%E5%BC%80%E6%BA%90-brightgreen">
  <img alt="prs" src="https://img.shields.io/badge/PRs-welcome-brightgreen">
</p>

**语言：中文（默认） · [English](README.en.md)**

[功能清单](#功能清单) · [与上游差异](#与上游差异) · [快速开始](#快速开始) · [技术栈](#技术栈) · [macOS 构建](MACOS_BUILD.md)

</div>

---

## 这是什么

闲鱼多账号自动化系统：一套后台管住多账号的登录、消息、订单、发货、商品与分销，配上桌面客户端后不用自己搭服务器也能跑。

本项目是 **[zhinianboke/xianyu-auto-reply](https://github.com/zhinianboke/xianyu-auto-reply)** 的增强分支 —— 上游的服务端骨架保留可用，本分支在其上补了桌面客户端、内置浏览器、macOS 打包、商品搬家与监控等能力，并做了一轮稳定性改造。

| 项 | 值 |
|---|---|
| 仓库 | `xianyu-auto-reply-desktop`（独立仓库发布，非 GitHub fork） |
| 基线 | 上游 `v3.0.2` |
| 程序版本 | `3.0.2`（`launcher/version.py`） |
| 运行平台 | Windows 10/11 x64 · macOS arm64 · Linux（Docker） |
| 使用形态 | 桌面客户端（本地 SQLite，免服务器） / 服务端（MySQL + Redis + Docker） |
| 许可 | AGPL-3.0 |

---

## 功能清单

### 账号与登录

| 功能 | 说明 |
|---|---|
| 多账号管理 | 扫码登录、密码登录、人脸验证、共享扫码、Cookie 导入与维护、启停与状态切换 |
| 续期体系 | 登录续期、Token 续期、Cookies 刷新、接口续期 Cookies，四类批次都有日志可查 |
| 会话托管 | 账号级浏览器分区常驻，登录态可复用，不用反复扫码 |
| 代理管理 | 账号级代理配置与轮换 |

### 消息与应答

| 功能 | 说明 |
|---|---|
| 在线聊天 | 会话列表、消息收发、图片消息、快速短语、客服订单联动 |
| 自动回复 | 文本 / 图片关键词、默认回复、商品专属回复、只回复一次等策略 |
| AI 回复 | 接入大模型做上下文对话与智能应答 |
| 消息过滤 | 系统消息、通用短语、指定规则过滤，避免对系统通知自动应答 |
| 黑名单与风控 | 买家黑名单、禁止发货规则、信用与风控日志 |
| 通知渠道 | 钉钉 / 飞书 / 邮件 / Webhook，支持多渠道并发通知与关闭记录 |

### 交易与资金

| 功能 | 说明 |
|---|---|
| 订单管理 | 订单拉取、状态跟踪、确认收货消息、地址发货 |
| 卡券与自动发货 | 卡券库、关键词触发发货、批量卡券、发货超时与补发货、发货结果记录 |
| 售后工具 | 仅退款、取消订单、售后处理入口 |
| 分销 | 货源管理、货源广场、分销卡券与提货、对接商品、代理订单、分销商与下级分销商、结算 |
| 支付与提现 | 支付宝（官方 / 易支付）、Stripe、Airwallex；资金流水与提现管理 |

### 商品与内容

| 功能 | 说明 |
|---|---|
| 素材库 | 标题、图片、详情、淘口令、短链、库存、发布状态集中管理 |
| 发布 | 单品发布、批量发布、定时发布、地址库、发布日志 |
| 商品搬家 | 按链接、按卖家、从监控商品批量搬家入素材库；详情走账号页内 mtop 接口，单件约 2 秒；图片并发下载、统一转 JPG 落本地，素材库自包含 |
| 商品管理 | 在售商品列表、改价、上下架、官方推荐标记 |
| 日常运营 | 擦亮、补评价、求小红花，支持定时任务与手动触发 |

### 采集与监控

| 功能 | 说明 |
|---|---|
| 闲鱼监控 | 关键词上新监控（价格区间、新发布、省市区筛选）、账号轮换、单商品失败隔离 |
| 采集商品 | 监控命中的商品入库，可直接批量搬家或发布 |
| 选品分析 | 按价格、热度、来源做选品参考 |
| 官方推荐 | 发布成功后进入官方推荐池，客户端上报 + 后台审核 |

### 数据与后台

| 功能 | 说明 |
|---|---|
| 仪表盘 / 数据分析 | 数据总览、趋势、账号与订单维度统计 |
| 执行任务 | 全部定时任务总览，可手动触发单轮 |
| 运行设置 | 本地客户端的运行参数（浏览器、代理、通知、备份等） |
| Admin 后台 | 用户、卡密激活、公告、广告与弹窗、资金流水、提现、日志中心（补发货 / 补评价 / 擦亮 / 续期 / 备份等） |
| 其他 | 使用教程、意见反馈、广告申请、免责声明、关于 |

### 本分支新增与增强

| 能力 | 说明 |
|---|---|
| 桌面客户端 | Electron 壳 + 本地 SQLite 模式，三个 Python 服务由启动器拉起与托管，托盘常驻，双击即用 |
| 内置浏览器 | 账号窗口在 Electron 内以持久化分区运行，登录、Cookie、滑块、mtop 调用都在同一容器 |
| **秒级商品搬家** | 详情抓取走账号页内接口而不是另起浏览器，单件约 2 秒；批量搬家 3 并发，图片下载后转 JPG 落本地 |
| 闲鱼监控 | 关键词上新监控与选品分析，可把命中商品一键搬进素材库 |
| 卡密激活 | 天 / 周 / 月 / 季 / 年卡，一机一码、客户端兑换、一次换绑、到期停用 |
| macOS 支持 | `.app` / `.dmg`（arm64）、签名与公证、打包后 5 项自检，运行时不往包体写文件 |
| 飞书指令 | 查询订单 / 待发货 / 账号 / 商品 / 监控 / 状态，操作上下架与改价，建监控、加入搬家；配置 AI 后可直接用自然语言提问 |
| 热更 | 客户端内更新包下发与生效（macOS 侧应用逻辑待补） |

---

## 与上游差异

| 维度 | 上游 xianyu-auto-reply | 本分支 |
|---|---|---|
| 部署形态 | 以 Linux 服务器 + Docker 为主 | 桌面客户端优先，服务端模式完整保留 |
| 数据存储 | MySQL + Redis | MySQL + Redis，或本地 SQLite |
| 浏览器自动化 | 独立 Chromium 进程 | Electron 内置浏览器 + 账号级持久分区 + 内部 bridge |
| 平台 | Linux / Windows | Windows 绿色版 + macOS arm64 |
| 交付物 | Docker 镜像、源码 | 绿色 EXE、`.app`、`.dmg`、热更包 |
| 授权 | 无 | 卡密激活：一机一码、换绑、到期停用 |
| 首启成本 | 配 `.env`、装依赖、装浏览器 | 包内自带 Python 运行时、站点包与 Chromium |
| 诊断 | 日志 | 日志 + 离线探针脚本 + 打包后自检 |

---

## 稳定性改造

- **Cookie 归属校验**：写库与字段合并前校验 Cookie 内的账号身份，跨账号的 Cookie 一律拒绝写入，避免多账号串线。
- **云端备份**：同步回写不再被判定为本地变更，避免反复生成全量快照；恢复后持久化密钥，历史快照仍可解密。
- **滑块处理**：需要验证时把账号窗口显示出来；macOS 提供人工滑动模式，拖完自动继续取 Token。
- **Token 刷新**：修正刷新接口的调用链，失败时明确回传「需滑块」或「登录态失效」，不再一律 500。
- **IM 事件流**：透出 bridge 错误正文，能区分未登录、初始化中与调试器冲突；断流自动重连并弹窗提示。
- **进程与端口**：启动前清理本项目残留服务；进程识别改为 pid 归属 + 端口连通性双重判定，避免误杀其他程序。
- **窗口可见性**：滑块、会话被拒、事件流初始化失败时自动显示账号窗口，不给用户一个静默失败的后台。

---

## 技术栈

### 后端与自动化

| 技术 | 用途 |
|---|---|
| Python 3.11+ | 服务端运行时 |
| FastAPI | backend-web / websocket / scheduler / promotion 四套 API |
| SQLAlchemy 2.0 | ORM 与异步会话（MySQL + SQLite 双后端） |
| MySQL 8.0 / SQLite | 主数据存储（服务端模式 / 本地客户端模式） |
| Redis 7 | 缓存、会话、任务辅助（服务端模式） |
| Playwright + patchright | 登录、Cookie 续期、发布、采集 |
| APScheduler | 自动发货、补评价、擦亮、订单拉取、Cookie 刷新等定时任务 |
| Loguru | 结构化日志 |

### 前端

| 技术 | 用途 |
|---|---|
| React 18 + TypeScript | 主系统与返佣前端 |
| Vite | 开发与构建（`build` / `build:local` 双模式） |
| TailwindCSS | 主系统 UI |
| Zustand | 状态管理 |
| Lucide React / Recharts | 图标与图表 |

### 桌面与交付

| 技术 | 用途 |
|---|---|
| Electron 31 | 桌面壳、内置浏览器、账号上下文 bridge、托盘 |
| Nuitka | Windows 启动器 EXE |
| 自研打包脚本 | macOS `.app` / `.dmg`、签名、公证、自检 |
| Docker / Compose + Nginx | 服务端部署 |

---

## 服务与端口

| 服务 | 默认端口 | 职责 |
|---|---|---|
| `frontend` | 9000 | 主系统前端 |
| `backend-web` | 8089 | 主系统 API 网关与业务接口 |
| `websocket` | 8090 | 闲鱼连接、消息收发、扫码登录、订单联动 |
| `scheduler` | 8091 | 定时任务执行器 |
| `promotion/backend` | 8092 | 返佣后端 API |
| `promotion/frontend` | 9001 | 返佣前端 |

- 三个后端服务都提供 `/health` 健康检查。
- Docker 依赖链：`mysql/redis → backend-web → websocket → scheduler`，`frontend → backend-web`。
- 返佣子系统（`promotion/`）前后端独立，不在根目录 Compose 编排内，需单独启动。

---

## 快速开始

### A. 桌面客户端（免服务器）

不想自己打包，直接下现成包：[**Releases**](https://github.com/linghungegeg/xianyu-auto-reply-desktop/releases/latest)

| 平台 | 文件 | 用法 |
|---|---|---|
| Windows x64 | `lanren-puhuo-3.0.2-win64.zip`（224 MB） | 绿色免安装，解压后双击 `lanren-puhuo.exe` |
| macOS arm64 | `lanren-puhuo-3.0.2-arm64.dmg`（598 MB） | 内置 Chromium 与 Python 运行时 |

> Windows 包尚未在 Windows 实机验证，遇到问题请提 issue。

**Windows**：仓库根目录执行

```bat
EXE打包构建.bat
```

产物是绿色版 EXE。首次启动会自动拉起三个 Python 服务、初始化本地 SQLite、安装缺失的浏览器依赖。

**macOS**：

```bash
# 一次性环境
curl -LsSf https://astral.sh/uv/install.sh | sh
uv python install 3.12
uv venv .venv --python 3.12

# 打包（带浏览器 + 打包后自检）
.venv/bin/python scripts/build_macos_app.py --with-browsers --verify
```

产物：`dist-mac/懒人铺货.app`、`dist-mac/懒人铺货-3.0.2-arm64.dmg`。未签名的包对外分发会被 Gatekeeper 拦，处理方式见 [MACOS_BUILD.md](MACOS_BUILD.md)。

### B. 源码本地跑（开发调试）

```bash
# 1) Python 侧：装三个服务依赖的并集
#    不要分别 pip install -e，backend-web / websocket / scheduler 顶层都叫 app/，会互相覆盖
python - <<PY
import tomllib, pathlib
deps = set()
for p in ("backend-web", "websocket", "scheduler"):
    deps.update(tomllib.loads((pathlib.Path(p) / "pyproject.toml").read_text())["project"]["dependencies"])
print("\n".join(sorted(deps)))
PY

# 2) 前端 + Electron
npm install
cd frontend && npm install && npm run build:local -- --outDir dist && cd ..

# 3) 起客户端（内部自动拉起三个服务）
npm run electron
```

需要单独调试某个服务时，把 `backend-web/.env.example` 复制成 `backend-web/.env`（websocket、scheduler 同理），本地模式重点对齐这几项：

```env
DATABASE_BACKEND=sqlite
LOCAL_CLIENT_MODE=true
LOCAL_CLIENT_DATA_DIR=./data
LOCAL_SQLITE_PATH=./data/app.sqlite
LOCAL_BROWSER_PROFILE_DIR=./data/browser_profile
BACKUP_DIR=./backups
TZ=Asia/Shanghai
```

### C. 服务端 Docker 部署

```bash
# 本地源码全量构建并启动
bash build.sh rebuild

# 或远程镜像一键部署（首次）
bash deploy.sh

# 后续更新
bash update.sh
```

服务端模式的 `.env` 参考：

```env
ENVIRONMENT=development
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=root
MYSQL_DATABASE=xianyu_data
REDIS_HOST=127.0.0.1
REDIS_PORT=6379
REDIS_DB=0
BACKEND_WEB_PORT=8089
WEBSOCKET_PORT=8090
SCHEDULER_PORT=8091
WEBSOCKET_SERVICE_URL=http://127.0.0.1:8090
SCHEDULER_SERVICE_URL=http://127.0.0.1:8091
BACKEND_WEB_SERVICE_URL=http://127.0.0.1:8089
CORS_ORIGINS=*
TZ=Asia/Shanghai
```

默认入口：前端 `http://服务器IP:9000`，API 文档 `http://服务器IP:8089/docs`。首次部署请立刻修改默认管理员口令。

---

## 目录结构

```text
lanrenpuhuo/
├── backend-web/         # 主 Web API 服务（8089）
├── websocket/           # 闲鱼连接与消息处理（8090）
├── scheduler/           # 定时任务（8091）
├── common/              # 主系统与返佣共享模块（模型 / DB / 浏览器 / 通知）
├── frontend/            # 主系统前端（9000）
├── electron/            # 桌面壳、内置浏览器、bridge、托盘
├── launcher/            # 启动器、服务托管、激活、更新、版本号
├── promotion/           # 返佣子系统（backend 8092 / frontend 9001）
├── cloud-code/          # 云端 Admin 相关服务
├── docker/              # 前端 Dockerfile 与 Nginx 配置
├── scripts/             # 打包、探针、工具脚本
├── tests/               # 测试
├── docs/img/            # README 用的微信 / 赞赏码
└── MACOS_BUILD.md       # macOS 构建与签名说明
```

---

## 与上游同步

上游有新版本时按模块移植，不做整仓合并；移植优先级：`backend-web` 业务接口 → `common` 数据层与服务 → `frontend` 页面 → `docker` 与部署脚本。`electron/`、`launcher/`、`scripts/build_macos_app.py` 是本分支独有，冲突时以本分支为准。

```bash
git remote add upstream https://github.com/zhinianboke/xianyu-auto-reply.git
git fetch upstream --depth=1
git diff --stat upstream/main HEAD -- backend-web common frontend
git checkout -b sync/upstream-YYYYMMDD
```

---

## 后续计划

- [ ] 依赖锁定（`requirements.lock` / `uv lock`），保证同版本可复现构建
- [ ] 统一 CI 入口，把现有测试纳进流水线
- [ ] 三个服务的 `.env.example` 补齐全部变量
- [ ] macOS 更新器与热更逻辑移植
- [ ] macOS Intel / 通用包
- [ ] 桌面端把滑块验证流程再简化（macOS 目前依赖人工拖动）

---

## 已知限制

- **macOS 仅 arm64**：暂未产出 Intel / 通用包。
- **macOS 滑块**：真实鼠标注入依赖 Windows `SendInput`，mac 上走人工滑动。
- **macOS 更新器**：更新包解压依赖 PowerShell，mac 侧应用逻辑待补。
- **依赖未锁版本**：不同构建机打出来的包依赖可能不同，开源前会补 lock。

---

## 许可证与免责

本项目沿用上游 **[GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE)**。

- 上游声明「仅供学习研究，严禁商业用途」，本分支沿用该声明；商业使用请先取得上游作者与本分支维护者的书面许可。
- 本项目与闲鱼平台无任何隶属关系，仅做个人账号自动化管理的技术实现。使用前请自行确认符合平台规则与当地法律法规。
- 一切使用后果由使用者自行承担。

### 特别鸣谢

- **[zhinianboke/xianyu-auto-reply](https://github.com/zhinianboke/xianyu-auto-reply)** —— 本项目上游，服务端骨架与业务实现来自这里
- **[XianYuApis](https://github.com/cv-cat/XianYuApis)** —— 闲鱼接口技术参考
- **[XianyuAutoAgent](https://github.com/shaxiu/XianyuAutoAgent)** —— 自动化处理实现思路
- **[myfish](https://github.com/Kaguya233qwq/myfish)** —— 扫码登录实现思路

---

<div align="center">

### 联系与支持

<img src="docs/img/wx.jpeg" width="180" alt="微信二维码" />
&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;
<img src="docs/img/zhanshang.png" width="268" alt="赞赏码" />

<sub>微信：扫码加好友（备注「懒人铺货」）&nbsp;&nbsp;|&nbsp;&nbsp;赞赏：觉得省了时间，请作者喝杯咖啡</sub>

<sub>English README: [README.en.md](README.en.md)</sub>

</div>
