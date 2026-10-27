# macOS 构建说明

Windows 侧继续用 `EXE打包构建.bat`；macOS 侧用 `scripts/build_macos_app.py`。
两者思路一致：**不编译**，随包带一份 CPython 运行时 + 站点包 + 源码，Electron 直接用它跑
`launcher/electron_runtime.py`。

## 1. 一次性环境准备

```bash
# Python 3.12（项目要求 ≥3.11；系统自带 3.9 不行）
curl -LsSf https://astral.sh/uv/install.sh | sh
uv python install 3.12
uv venv .venv --python 3.12

# 依赖：三个服务 pyproject 的并集（不要把三个包 pip install -e，它们都提供顶层 app/ 会互相覆盖）
uv pip install --python .venv/bin/python -r <(uv run --python .venv/bin/python python - <<'EOF'
import tomllib, pathlib
deps = set()
for p in ("backend-web", "websocket", "scheduler"):
    deps.update(tomllib.loads((pathlib.Path(p)/"pyproject.toml").read_text())["project"]["dependencies"])
print("\n".join(sorted(deps)))
EOF
)

# Electron 与前端
npm install
cd frontend && npm install && npm run build:local -- --outDir dist && cd ..

# 可选：把 Chromium 一起打进去（否则首启需要联网装浏览器）
PLAYWRIGHT_BROWSERS_PATH="$PWD/ms-playwright" .venv/bin/python -m playwright install chromium
PLAYWRIGHT_BROWSERS_PATH="$PWD/ms-playwright" .venv/bin/python -m patchright install chromium
```

## 2. 构建

```bash
# 基础包（约 307 MB dmg）
.venv/bin/python scripts/build_macos_app.py

# 带浏览器 + 构建后自检（约 597 MB dmg）
.venv/bin/python scripts/build_macos_app.py --with-browsers --verify

# 只验证某个已有 .app（例如从 dmg 装出来的那份）
.venv/bin/python scripts/build_macos_app.py --verify-only "/Applications/懒人铺货.app"
```

产物：`dist-mac/懒人铺货.app`、`dist-mac/懒人铺货-<版本>-arm64.dmg`（含 `安装说明.txt`）。

`--verify` 会检查 5 项，任何一项不过即返回非 0：

1. backend-web / websocket / scheduler / frontend 四个服务健康检查
2. 日志确实写入 `~/Library/Logs/懒人铺货/`
3. 主窗口加载成功（CDP 读页面标题）
4. 自动回复决策链路（`scripts/mac_autoreply_probe.py`，真实 `AutoReplyService`）
5. 运行期间没有向 `.app` 包体内写入任何文件（否则签名封印会被破坏）

## 3. 运行时目录约定（与 Windows 包内的相对路径不同）

| 内容 | 位置 |
|---|---|
| 数据库 / 浏览器 profile / 上传 / 备份 / 热更包 | `~/Library/Application Support/懒人铺货/data/` |
| Electron 与三个服务的日志 | `~/Library/Logs/懒人铺货/` |
| 可执行文件与只读资源 | `懒人铺货.app/Contents/Resources/app/` |

实现方式：`electron/main.cjs` 在 macOS 下注入 `LOCAL_CLIENT_DATA_DIR / LOCAL_SQLITE_PATH /
LOCAL_BROWSER_PROFILE_DIR / LOCAL_LOG_DIR / STATIC_DIR / BACKUP_DIR / HOTFIX_RELEASE_DIR /
PYTHONDONTWRITEBYTECODE / HOST=127.0.0.1`，各服务据此把写入全部挪出包体。

## 4. 签名与公证

```bash
CODESIGN_IDENTITY="Developer ID Application: xxx (TEAMID)" \
APPLE_ID="you@example.com" \
APPLE_APP_PASSWORD="app-specific-password" \
APPLE_TEAM_ID="TEAMID" \
.venv/bin/python scripts/build_macos_app.py --with-browsers --verify
```

- 不设 `CODESIGN_IDENTITY`：走 ad-hoc 签名。**本机可用，但对外分发会被 Gatekeeper 拦**，
  用户需右键「打开」或 `xattr -dr com.apple.quarantine "/Applications/懒人铺货.app"`（dmg 内的
  `安装说明.txt` 已写明）。
- 设了证书 + Apple 凭据：脚本会打 hardened runtime、提交 `notarytool --wait` 并 `stapler`。

## 5. 已知限制

- **仅 arm64**：没有产出 Intel/通用包；Python 侧也只有 arm64 运行时。
- **滑块**：真实鼠标注入依赖 Windows `SendInput`（`common/services/captcha/win_input.py`），
  macOS 上只能走 CDP 方案，按项目内实测结论大概率过不了闲鱼风控。
- **更新器/热更**：`launcher/updater.py` 用 PowerShell 展开 zip，macOS 上不可用（热更目录已能写入，但应用逻辑未移植）。
- **激活**：机器码在非 Windows 下走兜底（`launcher/hardware_id.py`），能生成 32 位机器码，但需云端配合验证。

## 6. 本次移植改动的文件

| 文件 | 改动 |
|---|---|
| `electron/main.cjs` | `ready-to-show` 监听提前（mac 上窗口不显示的根因）；托盘 PNG 候选 + 18px；`activate` 唤回；macOS 下数据/日志/静态/备份/热更目录与 `HOST`、`PYTHONDONTWRITEBYTECODE` 注入 |
| `launcher/service_manager.py` | `LOCAL_LOG_DIR` 生效时不写 `.env`、改由子进程环境注入；日志/静态/备份目录按平台下沉 |
| `backend-web/_bootstrap.py`、`websocket/_bootstrap.py`、`scheduler/_bootstrap.py` | 支持 `LOCAL_LOG_DIR` 指定日志文件位置 |
| `scripts/build_macos_app.py`（新增） | mac 打包：图标、bundle id、dmg、签名、公证、自检 |
| `scripts/mac_autoreply_probe.py`（新增） | 自动回复决策链路的离线自检 |
| `scripts/mac_login_probe.mjs`（新增） | 通过 CDP 抓登录请求的排查工具 |
