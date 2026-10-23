# 客户端热更（增量更新）发布流程

## 这套机制是什么

客户端支持**只下发业务代码**的增量更新，不走整包替换：

- 热更包约 **7MB**（完整包约 480MB），只含 `common / backend-web / websocket /
  scheduler / frontend/dist / electron / launcher` 七个目录
- **不含** Python 运行时（`Lib` / `DLLs` / `python.exe`）与用户数据（`data/`）
- 客户端启动时自动检查，有更新弹**强制更新**弹窗，带进度条，更新完自动重启服务

## 为什么不用整包替换

| | 整包更新 | 热更（增量） |
|---|---|---|
| 包体积 | ~480MB | ~7MB |
| 覆盖范围 | 全部文件（含 4.8 万个 stdlib 文件） | 642 个业务文件 |
| 风险 | 高（历史上踩过 xcopy 静默截断导致 stdlib 成片缺失） | 低（逐个文件 MD5 校验，失败整体回滚） |
| 用户等待 | 几分钟 | 十几秒 |

## 发布一个新版本

### 1. 打包（和以前一样）

```bash
set RETAIN_USER_DATA=0 && EXE打包构建.bat
```

产出的 `release\懒人铺货\` 就是热更包的源目录。

### 2. 生成热更包

```bash
python scripts/build_hotfix_package.py "release\懒人铺货" --version 3.0.1
```

产出两个文件（默认在 `release\` 下）：

- `hotfix-v3.0.1.zip` —— 热更包本体（约 7MB）
- `hotfix-v3.0.1.json` —— 可直接粘进 `version.json` 的片段

脚本会自动：
- 只收集白名单目录，跳过 `Lib`/`DLLs`/`data`/`logs`/`__pycache__`/`node_modules`
- 为每个文件算 MD5 写进 `manifest.json`
- 打印上传指引

### 3. 发布到云端

在**云端管理后台**（`https://xy.1yxku.com`）用管理员账号上传：

```
POST /api/v1/version/hotfix/publish
  filename      = hotfix-v3.0.1.zip
  version       = 3.0.1
  description   = 修复内容（\n 分隔）
  from_versions = 3.0.0          # 允许从哪些版本热更；留空=任意版本
  file          = <zip 本体>
```

云端会自动：
1. 校验 zip 与 manifest 自洽（缺 manifest、含 `data/`/`Lib/` 的包直接拒绝）
2. 存到热更发布目录
3. 重写 `version.json`（含 `hotfix` 字段）

查看已发布列表：`GET /api/v1/version/hotfix/list`

**备选：直接放文件**（不便调接口时）

把 zip 放到云端热更目录并手工生成 `version.json`：

```bash
# 云端热更目录（容器内路径 /app/static/hotfix，对应宿主卷 current_static_files）
sudo ls /var/lib/docker/volumes/current_static_files/_data/hotfix/
# 放入 hotfix-v3.0.1.zip，再写一份 version.json（格式见下节）
```

### 4. 客户端生效

用户下次启动客户端时：
1. `App.tsx` 静默调 `/version/hotfix/check`
2. 有更新 → 弹强制更新弹窗
3. 点「立即更新」→ 下载（进度条）→ 校验 → 应用 → 重启三个服务
4. 完成，点「重新加载页面」

## 云端部署结构（43.161.194.234）

| 项 | 值 |
|---|---|
| SSH | `ubuntu@43.161.194.234`（密码登录，非 root） |
| 域名 | `https://xy.1yxku.com` → nginx → `127.0.0.1:19000`（frontend 容器） |
| 后端容器 | `xianyu-backend-web`，镜像 `xianyu-cloud-admin-backend:*` |
| 容器内路径 | `/app`（代码）、`/app/static/hotfix`（热更包，走卷持久化） |
| 宿主卷 | `/var/lib/docker/volumes/current_static_files/_data/hotfix` |
| compose | `/opt/xianyu-cloud-admin/current/docker-compose.cloud-admin.yml` |

### 更新云端代码的正确姿势

**不要**用 `/opt/xianyu-cloud-admin/current` 直接 `docker build`——那个目录比线上容器旧
（缺 `payment_gateway_service.py` 等文件），构建会把线上已有的修复回退掉。

正确做法是**从线上镜像做 overlay**：

```bash
mkdir -p ~/hotfix-overlay/backend-web/app/{services,api/routes}
# 上传改动文件到对应路径
cat > ~/hotfix-overlay/Dockerfile <<'EOF'
FROM xianyu-cloud-admin-backend:<线上镜像标签>
COPY backend-web/app/services/hotfix_service.py /app/backend-web/app/services/hotfix_service.py
COPY backend-web/app/api/routes/version.py /app/backend-web/app/api/routes/version.py
EOF
cd ~/hotfix-overlay
docker build -t xianyu-cloud-admin-backend:hotfix-<日期> .

# 切换容器（--no-build 必须带，否则会重新构建）
cd /opt/xianyu-cloud-admin/current
export CLOUD_ADMIN_BACKEND_IMAGE=xianyu-cloud-admin-backend:hotfix-<日期>
docker compose -f docker-compose.cloud-admin.yml up -d --no-build --force-recreate backend-web
```

### 为什么热更包要放在卷里

容器内 `/app/data` **不在任何挂载卷里**，容器重建即丢失。所以 compose 里加了：

```yaml
environment:
  - HOTFIX_RELEASE_DIR=/app/static/hotfix    # 指向已挂载的 static 卷
```

`hotfix_service._release_dir()` 优先读这个环境变量。

### 为什么 check 走接口而不是静态 version.json

`xy.1yxku.com` 的 443 是前端 SPA 在兜底，**任何不存在的静态路径都会返回
200 + index.html**。客户端 `response.json()` 解析 HTML 会失败。因此：

- 客户端 check 调 `/api/v1/version/hotfix/manifest`（真实接口）
- 服务端自己 check 时优先读本机已发布的 `version.json`，不走网络


## 服务端 version.json 格式

```json
{
  "version": "3.0.1",
  "description": "1. 修复自动发货状态检查\n2. 修复无物流发货",
  "filename": "hotfix-v3.0.1.zip",
  "hotfix": {
    "filename": "hotfix-v3.0.1.zip",
    "md5": "c9b4e752f4c0f330d6709d75cb7980b7",
    "size": 7030927,
    "from_versions": ["3.0.0"]
  }
}
```

`from_versions` 为空数组表示**任意版本都能热更**。如果某次改动涉及 Python 运行时
或数据库结构，就把它设成空以外的具体版本列表——不在列表里的版本会被拒绝热更，
提示用户下载完整包。

## 客户端的安全约束

热更包在客户端侧要过四道校验（`backend-web/app/services/hotfix_service.py`）：

1. **目录白名单** —— 只允许覆盖 7 个业务目录，出现 `Lib`/`DLLs`/`data` 直接拒绝
2. **路径穿越防护** —— 拒绝含 `..` 的路径
3. **体积上限** —— 单文件 64MB、整包解压后 512MB
4. **逐文件 MD5** —— 与 manifest 比对，任一不符即拒绝应用

应用阶段：覆盖前把原文件备份到 `data/hotfix_backup/<版本>/`，任一文件写入失败
即**整体回滚**。所以最坏情况是「没更新成功」，不会出现半个新版本。

## 版本号规则

- `launcher/version.py` 的 `CURRENT_VERSION` 是客户端当前版本
- **发布时必须递增**，否则客户端不会认为自己需要更新
- 更新地址走 `data/update_config.json` 的 `update_url`，默认 `https://xy.1yxku.com`

## 排查

| 现象 | 检查 |
|---|---|
| 客户端不弹更新 | 云端 `version.json` 的 `version` 是否 > 客户端 `CURRENT_VERSION` |
| 提示「不在可热更范围内」 | `from_versions` 没包含用户当前版本，改成包含或留空 |
| 下载失败 | 云端 `/api/v1/version/hotfix/download/<filename>` 能否直接访问 |
| 校验失败 | 重新跑 `build_hotfix_package.py`；包可能在传输中损坏 |
| 更新后功能没变 | 查 `data/hotfix_state.json` 的 `stage`；确认三个服务都重启了 |
| 想回滚 | `data/hotfix_backup/<版本>/` 里有被覆盖前的原文件 |
