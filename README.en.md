<div align="center">

# Lanren Puhuo (Xianyu Multi-Account Automation)

**Xianyu multi-account automation · enhanced branch** — account hosting, message handling, auto delivery, item migration and monitoring, publishing and distribution, analytics — one codebase for both the desktop client and the server build.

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
  <img alt="status" src="https://img.shields.io/badge/status-preparing%20open%20source-brightgreen">
  <img alt="prs" src="https://img.shields.io/badge/PRs-welcome-brightgreen">
</p>

**Language: [中文（默认）](README.md) · English**

[Features](#features) · [Differences from upstream](#differences-from-upstream) · [Quick start](#quick-start) · [Tech stack](#tech-stack) · [macOS build](MACOS_BUILD.md)

</div>

> The Chinese README ([README.md](README.md)) is the default entry point. This file is the English translation of it.

---

## What this is

A multi-account automation system for Xianyu (Goofish): one admin backend manages account login, messages, orders, delivery, listings and distribution for many accounts at once. With the bundled desktop client you do not need to run your own server.

This project is an enhanced branch of **[zhinianboke/xianyu-auto-reply](https://github.com/zhinianboke/xianyu-auto-reply)**. The upstream server skeleton is kept intact and fully usable; on top of it this branch adds the desktop client, the embedded browser, the macOS build, item migration and monitoring, plus a round of stability work.

| Item | Value |
|---|---|
| Repository | `xianyu-auto-reply-desktop` (standalone repository, not a GitHub fork) |
| Base | upstream `v3.0.2` |
| Program version | `3.0.2` (`launcher/version.py`) |
| Platforms | Windows 10/11 x64 · macOS arm64 · Linux (Docker) |
| Deployment forms | Desktop client (local SQLite, no server) / server (MySQL + Redis + Docker) |
| License | AGPL-3.0 |

---

## Features

### Accounts and login

| Feature | Description |
|---|---|
| Multi-account management | QR login, password login, face verification, shared QR scan, cookie import and maintenance, per-account start/stop and status switching |
| Renewal pipeline | Login renewal, token renewal, cookies refresh and API cookie renewal, each producing an auditable batch log |
| Session hosting | One persistent browser partition per account, so login state is reused instead of scanning again |
| Proxy management | Per-account proxy configuration and rotation |

### Messages and replies

| Feature | Description |
|---|---|
| Live chat | Conversation list, send and receive, image messages, quick phrases, customer-service order linking |
| Auto reply | Text and image keywords, default reply, per-item reply, reply-once policies |
| AI reply | LLM-backed contextual conversation and replies |
| Message filters | Rules for system messages, generic phrases and custom patterns so system notices do not trigger auto replies |
| Blacklist and risk control | Buyer blacklist, no-delivery rules, credit checks and risk logs |
| Notification channels | DingTalk / Feishu / email / webhook, with multi-channel delivery and a record of every notification send |

### Orders, delivery and money

| Feature | Description |
|---|---|
| Order management | Order polling, status tracking, receipt-confirmation messages, shipping by address |
| Card keys and auto delivery | Card-key library, keyword-triggered delivery, bulk cards, delivery timeout and redelivery, delivery result records |
| After-sales tools | Refund-only, order cancellation and after-sales entry points |
| Distribution | Source management, supply marketplace, distribution cards and pickup, docked items, agent orders, dealers and sub-dealers, settlement |
| Payments and withdrawals | Alipay (official / EasyPay), Stripe, Airwallex; fund flow and withdrawal management |

### Items and content

| Feature | Description |
|---|---|
| Material library | Title, images, description, Taobao code, short link, stock and publish status in one place |
| Publishing | Single publish, batch publish, scheduled publish, address library, publish logs |
| Item migration | Move items into the material library by URL, by seller, or in bulk from monitored items; details are fetched through the in-page mtop API (about 2 seconds per item); images are downloaded concurrently, normalised to JPG and stored locally so the library is self-contained |
| Item management | Live listing list, price edits, publish and unpublish, official-recommendation flag |
| Daily operations | Polish (listing refresh), review backfill and red-flower requests, driven by scheduled jobs or on demand |

### Collection and monitoring

| Feature | Description |
|---|---|
| Xianyu monitoring | Keyword new-listing monitors (price range, newly published, province/city filters), account rotation, per-item failure isolation |
| Collected items | Matched items land in the database and can be migrated or published in bulk |
| Selection analysis | Price, popularity and source based shortlisting |
| Official recommendation | Successful publishes enter the official recommendation pool, reported by the client and reviewed in the backend |

### Analytics and administration

| Feature | Description |
|---|---|
| Dashboard and analytics | Overview, trends, per-account and per-order statistics |
| Scheduled jobs | Every scheduled task in one view, each can be triggered manually for one run |
| Runtime settings | Desktop client runtime parameters (browser, proxy, notifications, backup) |
| Admin backend | Users, card-key activation, announcements, ads and popups, fund flows, withdrawals, log centre (redelivery, review backfill, polish, renewal, backup and more) |
| Misc pages | Tutorial, feedback, ad applications, disclaimer, about |

### Added or enhanced in this branch

| Capability | Description |
|---|---|
| Desktop client | Electron shell plus a local SQLite mode; three Python services are started and supervised by the launcher, system tray resident, ready on double click |
| Embedded browser | Account windows run as persistent partitions inside Electron, so login, cookies, slider captcha and mtop calls share one container |
| **Second-level item migration** | Details are fetched through the in-page API instead of spinning up another browser: about 2 seconds per item; bulk migration runs 3 concurrent workers; images are converted to JPG and stored locally |
| Xianyu monitoring | Keyword new-listing monitors plus selection analysis, with one-click migration of matched items into the material library |
| Card-key activation | Day / week / month / quarter / year cards, one machine one code, in-client redemption, one rebind, service stops at expiry |
| macOS support | `.app` and `.dmg` (arm64), code signing and notarisation, 5 post-build self-checks, nothing written into the app bundle at runtime |
| Feishu commands | Query orders, pending delivery, accounts, items, monitors and status; publish or unpublish and change prices; create monitors and migrate items; with AI configured you can ask in plain language |
| Hot update | Update packages delivered inside the client (application logic on macOS still pending) |

---

## Differences from upstream

| Aspect | Upstream xianyu-auto-reply | This branch |
|---|---|---|
| Deployment | Linux server with Docker as the primary form | Desktop client first, server mode fully preserved |
| Storage | MySQL + Redis | MySQL + Redis, or local SQLite |
| Browser automation | Standalone Chromium process | Embedded Electron browser + per-account persistent partition + internal bridge |
| Platforms | Linux / Windows | Windows portable build + macOS arm64 |
| Artefacts | Docker images, source | Portable EXE, `.app`, `.dmg`, hot-update packages |
| Licensing / activation | None | Card-key activation: one machine one code, rebind, stops at expiry |
| First-run cost | Fill in `.env`, install dependencies, install a browser | Python runtime, site packages and Chromium ship inside the package |
| Diagnostics | Logs | Logs + offline probe scripts + post-build self-checks |

---

## Stability work

- **Cookie ownership checks**: the account identity inside a cookie is verified before it is written to the database or merged into stored fields, so a cookie belonging to another account is rejected instead of silently crossing accounts.
- **Cloud backup**: writes performed by the sync layer are no longer treated as local changes, which stops full snapshots from being generated in a loop; the backup key is persisted after a restore so historical snapshots stay decryptable.
- **Slider captcha**: the account window is brought to the front when verification is needed, and macOS offers a manual drag mode that continues fetching the token once the slider is solved.
- **Token refresh**: the refresh call chain was corrected; failures now report either slider required or login state expired instead of returning 500 every time.
- **IM event stream**: the bridge error body is surfaced, which distinguishes not-logged-in, initialising and debugger conflicts; a dropped stream reconnects and notifies through the window.
- **Process and port hygiene**: leftover service processes from this project are cleaned up before startup, and process identity is decided by pid ownership plus port connectivity so unrelated programs are not killed.
- **Window visibility**: the account window is shown automatically on slider challenges, rejected sessions and event-stream initialisation failures, instead of leaving a silent background failure.

---

## Tech stack

### Backend and automation

| Technology | Role |
|---|---|
| Python 3.11+ | Server runtime |
| FastAPI | Four APIs: backend-web, websocket, scheduler, promotion |
| SQLAlchemy 2.0 | ORM and async sessions (MySQL and SQLite backends) |
| MySQL 8.0 / SQLite | Primary storage (server mode / desktop mode) |
| Redis 7 | Cache, sessions, task assistance (server mode) |
| Playwright + patchright | Login, cookie renewal, publishing, collection |
| APScheduler | Auto delivery, review backfill, polish, order polling, cookie refresh and other scheduled jobs |
| Loguru | Structured logging |

### Frontend

| Technology | Role |
|---|---|
| React 18 + TypeScript | Main system and promotion frontend |
| Vite | Development and builds (`build` / `build:local`) |
| TailwindCSS | Main system UI |
| Zustand | State management |
| Lucide React / Recharts | Icons and charts |

### Desktop and delivery

| Technology | Role |
|---|---|
| Electron 31 | Desktop shell, embedded browser, account context bridge, tray |
| Nuitka | Windows launcher EXE |
| In-house build script | macOS `.app` / `.dmg`, signing, notarisation, self-checks |
| Docker / Compose + Nginx | Server deployment |

---

## Services and ports

| Service | Default port | Responsibility |
|---|---|---|
| `frontend` | 9000 | Main system frontend |
| `backend-web` | 8089 | API gateway and business endpoints |
| `websocket` | 8090 | Xianyu connections, messaging, QR login, order events |
| `scheduler` | 8091 | Scheduled job executor |
| `promotion/backend` | 8092 | Promotion backend API |
| `promotion/frontend` | 9001 | Promotion frontend |

- Each of the three backend services exposes `/health`.
- Docker dependency chain: `mysql/redis → backend-web → websocket → scheduler`, and `frontend → backend-web`.
- The promotion subsystem (`promotion/`) is independent and is not part of the root Compose file; start it separately.

---

## Quick start

### A. Desktop client (no server)

Skip building: grab a ready-made package from **[Releases](https://github.com/linghungegeg/xianyu-auto-reply-desktop/releases/latest)**.

| Platform | File | Notes |
|---|---|---|
| Windows x64 | `lanren-puhuo-3.0.2-win64.zip` (224 MB) | Portable, no installer: unzip and run `lanren-puhuo.exe` |
| macOS arm64 | `lanren-puhuo-3.0.2-arm64.dmg` (598 MB) | Chromium and Python runtime bundled |

> The Windows package has not been smoke-tested on Windows yet — please open an issue if it misbehaves.

**Windows**: run this from the repository root

```bat
EXE打包构建.bat
```

The result is a portable EXE. On first launch it starts the three Python services, initialises the local SQLite database and installs any missing browser dependencies.

**macOS**:

```bash
# one-time environment
curl -LsSf https://astral.sh/uv/install.sh | sh
uv python install 3.12
uv venv .venv --python 3.12

# build with browsers bundled, then run the post-build self-check
.venv/bin/python scripts/build_macos_app.py --with-browsers --verify
```

Artefacts: `dist-mac/懒人铺货.app` and `dist-mac/懒人铺货-3.0.2-arm64.dmg`. An unsigned bundle is blocked by Gatekeeper when distributed; see [MACOS_BUILD.md](MACOS_BUILD.md) for the workarounds.

### B. Run from source (development)

```bash
# 1) Python side: install the union of the three service dependencies
#    Do not pip install -e each package separately: backend-web, websocket and scheduler
#    all provide a top-level app/ package and would overwrite each other
python - <<PY
import tomllib, pathlib
deps = set()
for p in ("backend-web", "websocket", "scheduler"):
    deps.update(tomllib.loads((pathlib.Path(p) / "pyproject.toml").read_text())["project"]["dependencies"])
print("\n".join(sorted(deps)))
PY

# 2) Frontend and Electron
npm install
cd frontend && npm install && npm run build:local -- --outDir dist && cd ..

# 3) Start the client (it starts the three services itself)
npm run electron
```

To debug a single service, copy `backend-web/.env.example` to `backend-web/.env` (same for websocket and scheduler) and align these entries for desktop mode:

```env
DATABASE_BACKEND=sqlite
LOCAL_CLIENT_MODE=true
LOCAL_CLIENT_DATA_DIR=./data
LOCAL_SQLITE_PATH=./data/app.sqlite
LOCAL_BROWSER_PROFILE_DIR=./data/browser_profile
BACKUP_DIR=./backups
TZ=Asia/Shanghai
```

### C. Server deployment with Docker

```bash
# build every image from source and start
bash build.sh rebuild

# or deploy prebuilt remote images (first run)
bash deploy.sh

# subsequent updates
bash update.sh
```

Reference `.env` for server mode:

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

Default entry points: frontend at `http://SERVER_IP:9000`, API docs at `http://SERVER_IP:8089/docs`. Change the default administrator password right after the first deployment.

---

## Repository layout

```text
lanrenpuhuo/
├── backend-web/         # main Web API service (8089)
├── websocket/           # Xianyu connections and message handling (8090)
├── scheduler/           # scheduled jobs (8091)
├── common/              # shared modules (models / DB / browser / notifications)
├── frontend/            # main frontend (9000)
├── electron/            # desktop shell, embedded browser, bridge, tray
├── launcher/            # launcher, service supervision, activation, updates, version
├── promotion/           # promotion subsystem (backend 8092 / frontend 9001)
├── cloud-code/          # cloud admin services
├── docker/              # frontend Dockerfile and Nginx config
├── scripts/             # build, probe and tooling scripts
├── tests/               # tests
├── docs/img/            # WeChat and reward QR codes used by the READMEs
└── MACOS_BUILD.md       # macOS build and signing guide
```

---

## Keeping up with upstream

Upstream updates are ported module by module instead of merging the whole repository. Priority order: `backend-web` business endpoints → `common` data layer and services → `frontend` pages → `docker` and deployment scripts. `electron/`, `launcher/` and `scripts/build_macos_app.py` exist only in this branch and win over upstream on conflict.

```bash
git remote add upstream https://github.com/zhinianboke/xianyu-auto-reply.git
git fetch upstream --depth=1
git diff --stat upstream/main HEAD -- backend-web common frontend
git checkout -b sync/upstream-YYYYMMDD
```

---

## Roadmap

- [ ] Pin dependencies (`requirements.lock` / `uv lock`) so a given version builds reproducibly
- [ ] Single CI entry point that runs the existing tests
- [ ] Complete `.env.example` for all three services
- [ ] Port the updater and hot-update logic to macOS
- [ ] macOS Intel / universal build
- [ ] Simplify the slider captcha flow on desktop (macOS currently needs a manual drag)

---

## Known limitations

- **macOS is arm64 only**: no Intel or universal build yet.
- **Slider captcha on macOS**: real mouse injection relies on Windows `SendInput`; on macOS the flow is manual.
- **macOS updater**: update packages are unpacked with PowerShell, so the macOS side still needs the application logic.
- **Dependencies are not pinned**: builds from different machines can ship different dependency sets; a lock file will be added before the public release.

---

## License and disclaimer

This project inherits the upstream **[GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE)**.

- Upstream states that the project is for study and research only and must not be used commercially; this branch keeps that statement. For commercial use, obtain written permission from the upstream author and the maintainer of this branch.
- This project has no affiliation with the Xianyu platform. It is a technical implementation for automating personal account management. Check that your use complies with platform rules and local law before running it.
- Any consequence of use rests with the user.

### Credits

- **[zhinianboke/xianyu-auto-reply](https://github.com/zhinianboke/xianyu-auto-reply)** — upstream project; the server skeleton and business implementation come from here
- **[XianYuApis](https://github.com/cv-cat/XianYuApis)** — Xianyu API reference
- **[XianyuAutoAgent](https://github.com/shaxiu/XianyuAutoAgent)** — automation processing ideas
- **[myfish](https://github.com/Kaguya233qwq/myfish)** — QR login implementation ideas

---

<div align="center">

### Contact and support

<img src="docs/img/wx.jpeg" width="180" alt="WeChat QR code" />
&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;
<img src="docs/img/zhanshang.png" width="268" alt="Reward QR code" />

<sub>WeChat: scan to add the maintainer&nbsp;&nbsp;|&nbsp;&nbsp;Reward: buy the author a coffee if this saved you time</sub>

<sub>中文说明请见 [README.md](README.md)</sub>

</div>
