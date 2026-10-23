# 设置开关全景审计（全客户端，2026-09-29）

**触发**：用户指出上一轮只讲了支付类，要求「功能开关设置合并这些，我说的是全客户端的，不只是支付」。

**结论先行**：106 项设置里，**本地客户端用户能看见的只有 5 项**，能改的也只有这 5 项；其余 101 项都是云端 admin 下发的配置。所以"合并开关"这件事对本地客户端用户几乎无感——真正受益的是**云端 admin 界面**和**代码维护成本**。

---

## 一、关键前提：本地客户端用户是 MEMBER，不是 ADMIN

实测本地库 `xy_users` 表：`(1, '942906403', 'MEMBER')`。

后端 `PUT /api/v1/system-settings/{key}` 的权限判定：

```python
if current_user.role != UserRole.ADMIN and key not in CLOUD_ADMIN_EXECUTION_SETTING_KEYS:
    return ApiResponse(success=False, message="桌面端用户只能配置本地执行策略")
```

`CLOUD_ADMIN_EXECUTION_SETTING_KEYS` 只有 9 个键：

```
password_login.mode
captcha.slider_mode
account.face_verify_timeout_disable
proxy.api_url
proxy.enabled
token.api_mode
token.remote_secret_key
token.remote_url
```

**实测验证**：用本地 JWT 调 `PUT /system-settings/alipay.app_id` 返回「桌面端用户只能配置本地执行策略」。

## 二、本地客户端界面实际可见的开关（5 项）

`/local-settings` 与 `/settings` 是**同一个组件**（`App.tsx:264` vs `AdminRoutes.tsx:47`），
靠 `isExeMode` / `user.is_admin` 决定渲染分支。

EXE 用户（MEMBER）能看到：

| 设置键 | 界面位置 | 用途 |
| --- | --- | --- |
| `password_login.mode` | 本地执行设置 | 账密登录走协议还是浏览器 |
| `captcha.slider_mode` | 本地执行设置 | 滑块走浏览器自动 or 真实鼠标 |
| `account.face_verify_timeout_disable` | 本地执行设置 | 关闭人脸验证超时 |
| `proxy.api_url` | 代理设置 | 代理 API 地址 |
| `proxy.enabled` | 代理设置 | 代理开关 |

其余全部包在 `{user?.is_admin && systemSettingsExpanded && ...}` 条件里，MEMBER 看不到。

### 2.1 发现一个真实缺陷：Token 设置组件从未被渲染

`frontend/src/pages/settings/` 下有 11 个设置组件，其中：

| 组件 | 在 `Settings.tsx` 渲染次数 |
| --- | --- |
| `SliderModeSetting` | 1 ✓ |
| `PasswordLoginModeSetting` | 1 ✓ |
| **`TokenApiModeSetting`** | **0 ✗** |

`TokenApiModeSetting.tsx` 写好了 UI，配套 `api/tokenApiModeSettings.ts` 也齐备（`updateTokenApiMode`、`updateRemoteTokenSettings`、`testRemoteTokenInterface`），但**没有任何页面 import 并渲染它**。

**后果**：`token.api_mode` / `token.remote_url` / `token.remote_secret_key` 这三个键虽然在后端权限白名单里（本地用户**有权修改**），但**界面上没有任何入口**。用户想切换「网页接口 / 远程接口」拿 Token，或配置远程 Token 服务，只能直接改数据库。

**这是「后端开放但前端没接」的典型缺口**，修复成本很低（`Settings.tsx` 里加一行 `<TokenApiModeSetting />`），建议一并处理。

## 三、106 项的完整分类

| 分类 | 项数 | 本地客户端 | 说明 |
| --- | --- | --- | --- |
| `ai.*` | 22 | 运行时读取（只读） | AI 回复/生图；配置由云端下发 |
| `activation_card.*` | 13 | 运行时读取 | 激活码定价/时长（动态拼键，见下） |
| 支付类（`easypay`/`wxpay`/`stripe`/`airwallex`/`payment`） | 32 | 运行时读取 | 充值/续费走 `payment_gateway_service` |
| `captcha.*` | 8 | 5 项可见 1 项 / 运行时读取 | 滑块策略 |
| `token.*` | 3 | 3 项可写 | Token 获取方式 |
| `disclaimer.*` | 5 | 运行时读取 | 免责声明文案 |
| `software.version.*` | 5 | 运行时读取 | 版本更新提示 |
| `theme.*` | 3 | 运行时读取 | 主题外观 |
| `login.*` | 3 | 运行时读取 | 登录页品牌 |
| `proxy.*` | 2 | **2 项可见可写** | 代理 |
| 其他（`security`/`log`/`user`/`auth`/`email_captcha_enabled`/`login_captcha_enabled`/`password_login`/`registration_enabled`/`show_default_login_info`/`account.face_verify_timeout_disable`） | 10 | 混合 | 见备注 |

**备注**：`registration_enabled`、`show_default_login_info` 虽被 `auth.ts` 用点号访问（`settings.registration_enabled`），静态字符串搜索会漏，实际是活的。

## 四、上一轮结论的修正：激活码定价**不是**死配置

上一轮我说 `activation_card.days/price.*`（11 项）无消费方。**这是错的**——`activation.py:70-71` 用的是**动态拼键**：

```python
_CARD_PERIOD_DAYS = ["hour", "day", "week", "month", "quarter", "year"]
_CARD_PRICE_KEYS = {period: f"activation_card.price.{period}" for period in _CARD_PERIOD_DAYS}
_CARD_DAYS_KEYS = {period: f"activation_card.days.{period}" for period in _CARD_PERIOD_DAYS}
```

静态搜索 `"activation_card.price.day"` 当然搜不到。**教训：审计设置项使用情况时，必须同时考虑动态拼键**，否则会误判为死配置。这类"看起来没人用"的键一旦删掉，激活码定价就崩了。

## 五、真正可合并的项（按收益排序）

### 5.1 支付渠道凭证（32 项 → 可减约 24 项）

现状：5 套渠道各有一套自己的 `api_base`/`notify_url`/密钥：

| 渠道 | 项数 | 键 |
| --- | --- | --- |
| `easypay.*` | 8 | `api_base` `cid_alipay` `cid_wxpay` `notify_url` `payment_mode` `pid` `pkey` `return_url` |
| `wxpay.*` | 8 | `api_v3_key` `app_id` `cert_serial` `mch_id` `notify_url` `private_key` `public_key` `public_key_id` |
| `airwallex.*` | 7 | `account_id` `api_base` `api_key` `client_id` `country_code` `currency` `webhook_secret` |
| `stripe.*` | 5 | `currency` `payment_methods` `publishable_key` `secret_key` `webhook_secret` |
| `payment.*` | 4 | `alipay_source` `default_method` `order_timeout_minutes` `wxpay_source` |

**合并方案**：`payment.provider`（枚举）+ 各 provider 的凭证键，`notify_url`/`api_base` 提到公共层。

**兼容层要求**：`payment_gateway_service.load_settings()` 同时认新旧键——旧键有值就用旧键，否则读新键。因为云端可能还在写旧键。

### 5.2 验证码策略（8 项 → 可减约 3 项）

现状 5 项各有独立用途，**不是简单重复**：

| 键 | 真实用途 | 消费方 |
| --- | --- | --- |
| `captcha.slider_mode` | `browser` / `real_mouse` 二选一 | `slider_mode.py` |
| `captcha.real_mouse_weight_local` | 本地滑块权重 | `weighted_scheduler.py` |
| `captcha.real_mouse_weight_remote` | 远程滑块权重 | `weighted_scheduler.py` |
| `captcha.local_slider_disabled` | 本地滑块禁用 | `cookie_token_manager.py` |
| `captcha.block_remote_calls` | 阻断远程调用 | `captcha.py` |

**合并建议**：`slider_mode` + `local_slider_disabled` 语义重叠（都表达"本地滑块是否启用"），可合并为单一枚举 `captcha.mode`（`browser` / `real_mouse` / `disabled`）。**权重两项不要合并**——它们是给加权调度器做概率分配的，语义独立。

### 5.3 不建议合并的

- `ai.text.*` 与 `ai.text.fallback.*`（各 7~8 项）：主/备双通道，语义清晰，合并会让"故障转移"配置变得难懂。
- `ai.image.*` 与 `ai.image.fallback.*`：同上。

## 六、合并的实施约束

1. **不能删表记录**：`xy_system_settings` 由本地客户端与云端 admin 共用。合并只能在**代码读取层**做兼容（同时认新旧键），并保留旧键一段时间。
2. **本地客户端不显示即可**：对 MEMBER 不可见的键，无需从表里删——`user?.is_admin` 分支已经挡住了。
3. **改前先确认云端有没有写旧键**：若云端 admin 前端仍在写 `easypay.*`，删掉会让充值直接失效。
4. **收益主要是维护成本，不是用户界面**：本地用户只看 5 个开关，合并 28 项支付键对他们零感知。
