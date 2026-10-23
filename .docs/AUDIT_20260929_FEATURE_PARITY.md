# 审计报告：功能对齐 + 可用性 + 开关精简（2026-09-29 第二轮）

**触发**：用户要求「看看客户端里面的功能和闲管家里面的功能对齐了没有，以及我们的所有功能是否可用，那些开关是否可以合并重复了」。

**方法**：直接读双方产物，不依赖上一轮结论（上一轮 `AUDIT_20260929.md` 里「1142 行」「5折限制」两处结论都出过错）。

- 竞品：`E:/懒人铺货/闲管家/_unpack/` 两个已解包应用（`asar_work` 工作台 v1.3.3、`asar_chat` 客服聊天 v1.21.89）
- 我方：后端 403 条注册路由（从运行中 `/openapi.json` 读取）、63 条菜单项、40 个页面目录、106 项系统设置

**稳定点**：`platform-ops-ungated-20260929`

---

## 一、功能对齐结论

### 1.1 总览

| 维度 | 闲管家 | 我们 |
| --- | --- | --- |
| 路由/页面数 | 51 条路由 | 474 个 API 端点、63 条菜单 |
| 加载页面 | `seller.goofish.com`、`www.goofish.com/im` | 完全相同 |
| 调用方式 | 调页面 mtop 接口 | 已全部接口化（无模拟填表） |
| 独有能力面 | `goofishConnect`（92 方法） | 见 1.4 |

**调用方式已对齐**，差距集中在两个方向：他们有一套我们拿不到的注入对象（`goofishConnect`），我们有一套他们没有的业务体系（素材/分销/采集/卡券）。

### 1.2 我们**已经对齐**的（上一轮误判为缺失，本轮核实为已实现）

上一轮审计说「擦亮/小红花/补评价/补发货只有日志没有执行」。**这是错的**——搜索范围漏了 `scheduler/` 目录。实测这些任务都有完整实现并调用真实闲鱼接口：

| 功能 | 实现位置 | 规模 | 调用接口 |
| --- | --- | --- | --- |
| 一键擦亮 | `scheduler/app/services/scheduler/polish_task.py` | 496 行 | `mtop.taobao.idle.item.polish` |
| 求小红花 | `red_flower_task.py` | 514 行 | `mtop.taobao.idlemessage.red.flower` |
| 补评价 | `rate_task.py` | 446 行 | `rate_service.rate_buyer` |
| 补发货 | `redelivery_task.py` | 891 行 | 走 websocket 发货链路 |

调度器共 21 个任务实现文件、7985 行，任务代码与竞品路由高度对应：
`redelivery`/`rate`/`polish`/`day_switch`/`fetch_orders`/`fetch_pending_orders`/`fetch_refund_orders`/`fetch_items`/`login_renew`/`token_renewal`/`cookies_refresh`/`api_cookie_renew`/`close_notice`/`red_flower`/`db_backup`/`delivery_timeout`/`listing_monitor`/`seller_fill`/`dm_send`/`auto_order`/`scheduled_publish`。

### 1.3 真实缺口：售后写操作（P0）

竞品 `sale/refund/*`、`recycle/*` 一套完整售后，我们**只有读取、没有任何写操作**。逐项核实（`grep` 全仓库，排除 test）：

| 功能 | 竞品方法 | 我们 |
| --- | --- | --- |
| 退款/退货处理 | `getRefundDetail`、`agreeRefundReturnGoods` | ❌ 仅读取退款列表 |
| 投诉详情/举证 | `getComplainDetail`、`getComplainSellerSubmitProol` | ❌ 0 命中 |
| 小法庭举证 | `getDisputeSubmitProol` | ❌ 0 命中（`order_service.py` 里的 `dispute_status` 只是**退款列表的查询参数**，不是小法庭） |
| 赔付/拒赔 | `payCompensate`、`refuseCompensate` | ❌ 0 命中 |
| 修改物流单号 | `shippingProof` | ❌ 0 命中 |
| 修改订单价格 | `orderModifyPriceSubmit` | ❌ 0 命中 |
| 修改收货地址 | `getDeliveryaddrv2ListWithConfig` | ❌ 0 命中 |
| 订单备注 | `updateOrderRemark` | ❌ 0 命中 |
| 延长收货 | `receiveDelay` | ❌ 0 命中 |
| 提醒收货 | `remindReceive` | ❌ 0 命中 |

`xy_orders` 有 34 个字段，但没有一个承载投诉/赔付/物流单号信息。

**我们已有的订单写操作**（3 个）：无物流发货、卖家关闭订单、手动发货（发卡券）。

**结论**：这是用户日常最高频的缺失，也是唯一成体系的空白。建议按此顺序补：退款处理 → 修改物流单号 → 订单备注 → 投诉/举证。

### 1.4 我们独有（竞品没有）

素材库、批量发布、定时发布、分销体系（16 个页面）、采集与商品监控（13 个页面）、卡券管理（25 个页面）、卡密自动发货、共享多人扫码、多店铺合并收件箱。

竞品的「商品搬家」「闲鱼币抵扣」「无忧卖」我们没有，但这三个属于低频增值功能，优先级低于售后。

---

## 二、我方功能可用性

### 2.1 前端调用 vs 后端路由：**零死链**

写了 `scripts/audit_api_links.py` 做交叉核对（从运行中后端读 `/openapi.json`，还原前端前缀常量与模板串后逐条比对）：

- 后端注册路由 **403** 条
- 已核对前端调用 **367** 条
- 疑似死链 **0** 条（初版脚本报的 5 条经人工核实全是我脚本的正则边界问题，如 `selectable/all${qs ? ...}` 后端确有该路由）

### 2.2 菜单 vs 页面：一致

63 条菜单路径中 19 条「未在 `App.tsx` 找到」全部是 admin 路由——它们在懒加载的 `AdminRoutes.tsx`（31 条路由），属设计如此，非缺失。

### 2.3 本地客户端（EXE）不可见的功能

`navigation.ts` 定义了三类隐藏规则，实测均生效：

- `EXE_FORCED_HIDDEN_MENU_KEYS` = `product-monitor`、`goofish-scheduled-crawler`（EXE 强制隐藏）
- `adminOnly` 菜单（含「系统设置」）在 EXE 模式隐藏（`navigation.ts:299`）
- `localOnly` 菜单（运行设置、执行任务）在非 EXE 模式隐藏

**注意**：`local-settings`（运行设置）在 EXE 模式**可见**，且包含 `showLocalExecutionSettings` 分支。这符合预期。

---

## 三、开关重复与可合并项

### 3.1 先纠正一个判断：支付设置**不是**死配置

上一轮说「`activation_card.*`(12) + 支付类(32) = 44 项在本地客户端是死配置」。**这个结论只对了一半**：

- 本地客户端**确实有**充值/续费页面（`personalSettings/RechargeModal.tsx`、`RenewModal.tsx`）与分销资金页（`distribution/FundFlows.tsx`），会走 `payment_gateway_service` / `recharge_service`
- 所以 `easypay.*`、`wxpay.*`、`stripe.*`、`airwallex.*`、`payment.*` 是**活的**，只是「系统设置」页面本身是 `adminOnly`，EXE 用户改不了这些值——值由云端下发

真正在本地客户端用不到的是 `activation_card.*`（12 项，云端激活码定价体系）。

### 3.2 真实发现的配置缺口：`alipay.*` 5 项缺失

`payment_gateway_service.load_settings()` 读取 15 个键，其中 **5 个在设置表里不存在**：

```
✗ alipay.app_id
✗ alipay.private_key
✗ alipay.alipay_public_key
✗ alipay.gateway_url
✗ alipay.notify_url
```

而数据库当前值是 `payment.default_method = alipay` + `payment.alipay_source = official_alipay`——**默认路径正好是缺凭证的那条**。

**为什么缺失：本地客户端无权配置这些键**。实测 `PUT /api/v1/system-settings/alipay.app_id` 返回：

```
{"success":false,"message":"桌面端用户只能配置本地执行策略"}
```

本地客户端（`LOCAL_CLIENT_MODE=true`）经 `NON_ADMIN_ALLOWED_KEYS | CLOUD_ADMIN_EXECUTION_SETTING_KEYS` 过滤后，**只能写 9 个本地执行策略键**：

```
password_login.mode
captcha.slider_mode
account.face_verify_timeout_disable
proxy.api_url
proxy.enabled
token.api_mode
token.remote_secret_key
token.remote_url
（+ 免责声明/登录品牌等 NON_ADMIN 只读展示项）
```

支付凭证只能由**云端 admin** 下发。所以这不是「本地 UI 支持但用户没填」，而是**设计上就由云端负责**。

**影响**：若云端 admin 也没填这 5 项，走原生支付宝的充值会失败并提示「生成支付二维码失败」。上线充值前需确认云端已填，或把 `payment.alipay_source` 切到 `easypay_alipay`。

### 3.3 可合并候选（按收益排序）

| 项 | 现状 | 建议 | 收益 |
| --- | --- | --- | --- |
| 支付渠道凭证 | 5 套渠道各有一套 `api_base`/`notify_url`/密钥，共 32 项 | 统一为 `payment.provider` + 各 provider 凭证 | 减 ~28 项 |
| 验证码策略 | `captcha.real_mouse_weight_local`/`_remote` + `slider_mode` + `local_slider_disabled` 四项语义重叠 | 合并为单一 `captcha.mode` 枚举 | 减 3 项 |
| `activation_card.*` | 12 项，本地客户端不用 | **本地不显示即可**，不要删表（与云端共用） | 界面减 12 项 |

**重要约束**：`xy_system_settings` 是本地客户端与云端 admin **共用同一张表**。合并必须在「代码读取层」做兼容（同时认新旧键），不能直接删表记录，否则云端 admin 会读到空值。

---

## 四、结论与建议

1. **功能对齐度比上一轮结论好**。擦亮/小红花/补评价/补发货全部已实现（上一轮误判），调用方式与竞品同源。
2. **唯一成体系缺口是售后写操作**（退款/投诉/小法庭/赔付/物流单号/订单备注/改价/改地址/延长收货），共 10 项，全部 0 命中。这是 P0。
3. **我方功能可用性良好**：367 条前端调用零死链，菜单与路由一致，EXE 隐藏规则生效。
4. **开关精简的真实收益在支付类（~28 项）**，但要注意支付凭证**只能由云端 admin 配置**（本地客户端只允许写 9 个本地执行策略键），合并时要保留这条权限边界。
5. 上一轮的两处错误结论（擦亮等"只有日志"、支付设置"是死配置"）已在本报告纠正——**教训是搜索范围必须覆盖 `scheduler/`，且「本地客户端是否需要」要以运行时调用方为准，不能只看页面可见性**。
