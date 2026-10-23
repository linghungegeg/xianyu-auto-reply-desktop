# 云端防刷改动（2026-09-30）

针对「注册送天数被批量刷号」做的防护，改在**云端服务端**（`xy.1yxku.com`）。

## 背景：为什么需要

实测（2026-09-30）确认的问题：

1. **同一 IP 换邮箱可无限发验证码** —— 连续 6 次不同邮箱全部成功，零拦截。
2. **IP 可伪造** —— `_get_client_ip` 优先读 `X-Forwarded-For` 的第一个值，
   而该头客户端可任意填写。实测发 `X-Forwarded-For: 9.9.9.9` 时后端就记录
   9.9.9.9，**任何基于 IP 的限制都会被换头绕过**。
3. **注册邮箱无域名限制** —— 临时邮箱（10minutemail 等）可批量注册。
4. **试用领取只限设备码** —— 改注册表/MachineGuid 换一个码即可再领。
5. 图形验证码开关 `email_captcha_enabled` 为 `false`，发码前无需任何验证。

## 改动内容

### 1. 邮箱域名白名单（QQ + Foxmail + Gmail）

`backend-web/app/api/routes/auth.py` 新增 `ALLOWED_EMAIL_DOMAINS` 与
`_is_allowed_registration_email()`，在**注册**端点与**发码**端点
（`captcha.py`）都校验。

放行 `qq.com` / `foxmail.com` / `gmail.com`：这几家都需要实名手机号才能开通，
能显著抬高批量注册成本；临时邮箱与自建域名邮箱不设门槛，故不放行。

校验刻意严谨（都有测试覆盖）：拒绝 `a@qq.com.evil.com`（子域名欺骗）、
`@qq.com`（本地部分为空）、`a@@qq.com`（多 @）、含空白等畸形输入。

### 2. 修 IP 取值漏洞（防伪造）

`backend-web/app/api/routes/activation.py` 的 `_get_client_ip()` 改为
**优先读 `X-Real-IP`**：nginx 用 `proxy_set_header X-Real-IP $remote_addr`
强制覆盖该头，客户端自带的同名头会被丢弃；而 `X-Forwarded-For` 用的是
`$proxy_add_x_forwarded_for`，它保留客户端传来的值再追加真实 IP。

无可信代理覆盖时退化为取 XFF 的**最后一段**（代理追加的那个），而非第一段。

### 3. IP 限领试用（与设备码限制并用）

`activation.py` 新增 `SQL_CHECK_TRIAL_BY_IP`，在 `/activation/generate` 里
于设备码检查之后追加 IP 检查。两条限制缺一不可：

- 只限设备码 → 改机器码即可再领
- 只限 IP → 换网络即可再领

IP 取不到（`unknown`/空）时**不拦**，避免代理缺失把正常用户挡在门外。

**注意：IP 限制只作用于「领权益」，不作用于「注册」。**
需求明确是「注册不限 IP，但同一 IP 只能领一次权益」——同一网络下多人注册
是正常场景，限制注册会误伤。故注册端点**没有**任何 IP 校验，
也没有为此改动数据库表结构（曾误加 `xy_users.register_ip` 字段，已回滚）。

### 4. 开启图形验证码

系统设置 `email_captcha_enabled`：`false` → `true`。
发码前必须先过图形验证码（该逻辑 `captcha.py:414` 已有，只是开关关着）。

`login_captcha_enabled` **未动**（保持 `false`），避免登录也被滑块影响。

### 5. 构建修复：显式安装 greenlet

`backend-web/Dockerfile.cloud-admin-slim` 补装 `greenlet>=3.0.0`。

原因：`pyproject.toml` 只写了宽松的 `sqlalchemy>=2.0.0`，构建时会装到
**2.1.1**，而 sqlalchemy 2.1.x 起 asyncio 扩展**不再自动携带 greenlet**，
导致镜像启动即 `ImportError: requires greenlet`（实测）。线上镜像是 2.0.52
所以没暴露该问题。

## 验证

**单元测试**：`test_antifraud.py`，16 个用例全通过。已确认能捕获旧行为
（把实现换回旧版会失败 4 项）。

**端到端实测**（临时容器，端口 18099，不碰线上 19000）：

| 场景 | 结果 |
|---|---|
| 非白名单邮箱发码 | 拒绝「仅支持 QQ 邮箱、Foxmail 邮箱或 Gmail 邮箱注册」 |
| 非白名单邮箱注册 | 同上拒绝 |
| 白名单邮箱注册 | 域名通过，走到验证码校验 |
| 新 IP + 新机器码领试用 | 成功 |
| **同 IP 换机器码领试用** | **拒绝「当前网络已领取过试用激活码」** |
| 同 IP + 伪造 XFF | 仍拒绝（防伪造生效） |
| 换 IP 领试用 | 成功 |

## 产物与部署

- 镜像：`xianyu-cloud-admin-backend:antifraud-20260930`（487MB）
- 改动前备份：`/opt/xianyu-cloud-admin/backups/antifraud-20260930T032821/`
- 补丁：本目录 `patch_*.diff`（相对**云端部署版本**的差异，非主仓版本）

**注意**：云端部署的代码与 git 主仓**不是同一版本**
（`activation.py` 云端 1011 行 / 主仓 1282 行）。本目录的改动文件与补丁
都是针对**云端部署版本**的，不要直接应用到主仓源码。

部署时需把 compose 的 backend 镜像指向 `antifraud-20260930` 后
`docker compose up -d backend-web`。**本改动尚未部署**。

## 未做的部分

- `registration_enabled` 开关在后端**仍未被读取**（是摆设，只影响前端是否
  显示注册入口）。未修：它是「一键关站」开关，改动影响面大于本次防刷范围。
