# 售后功能接口清单（2026-09-29 实测挖取）

**结论：售后走闲鱼 mtop 接口，不是 `goofishConnect`。** 竞品的 `goofishConnect.*` 只是他们自己的封装层（加密 preload，我们拿不到），其内部调的就是下面这批 mtop 接口。**我们完全可以自己调。**

## 挖取方法（可复现）

`scripts/probe_after_sales_api_names.py` 的做法，以及手工复核：

1. 在账号窗口打开卖家后台 `https://seller.goofish.com/?site=COMMONPRO`（**不是 IM 页**——IM 页不渲染侧边栏菜单）；
2. 用 `performance.getEntriesByType('resource')` 拿到页面加载的全部 JS；
3. 关键 bundle：**`https://g.alicdn.com/idle-pc/idle-seller-trade/0.0.26/js/main.js`**（3.9MB，交易模块含全部售后逻辑）。这个 URL 是公开 CDN，可直接 curl 下载后 grep，无需登录态；
4. `grep -oE 'mtop\.[a-zA-Z0-9._]+'` 提取接口名。

补充：卖家后台侧边栏「交易」菜单下的真实路由（实测点击得到）：
- 订单管理 → `#/seller-trade/order-manage`
- 退款管理 → `#/seller-trade/refund-manage`
- 评价管理 / 投诉管理 / 退货地址 → 同前缀

**注意**：直接改 `location.hash` 会被重定向回 IM 页，必须点菜单导航（菜单是 JS 渲染的 div，`<a>` 数为 0）。

## 一、售后写操作接口（我们完全缺失，71 个）

### 退款/退货（核心）
| 用途 | 接口 |
| --- | --- |
| 退款详情 | `mtop.taobao.idle.merchant.refund.detail` |
| **同意退款** | `mtop.taobao.idle.merchant.refund.agree.refund` |
| 拒绝退款 | `mtop.taobao.idle.merchant.refund.refuse` |
| 拒绝原因选项 | `mtop.taobao.idle.merchant.refund.refuse.render` |
| 退款服务记录 | `mtop.taobao.idle.merchant.refund.service.record` |
| 退款列表（已有） | `mtop.taobao.idle.merchant.refund.list` |
| 退运费详情 | `mtop.taobao.idle.merchant.postage.refund.detail.query` |
| 退运费支付 | `mtop.taobao.idle.merchant.postage.refund.pay` |
| 退运费拒绝 | `mtop.taobao.idle.merchant.postage.refund.refuse` |
| 退运费拒绝原因 | `mtop.taobao.idle.merchant.postage.refund.refuse.reason.query` |

### 投诉（`cco.shop.complain.*` 一整套）
| 用途 | 接口 |
| --- | --- |
| 投诉列表 | `mtop.taobao.idle.cco.shop.complain.list` |
| 投诉详情 | `mtop.taobao.idle.cco.shop.complain.detail` |
| 提交举证 | `mtop.taobao.idle.cco.shop.complain.submit.proof` |
| 提交主动举证 | `mtop.taobao.idle.cco.shop.complain.submit.active.proof` |
| 提交被动举证 | `mtop.taobao.idle.cco.shop.complain.submit.passive.proof` |
| 拒绝投诉 | `mtop.taobao.idle.cco.shop.complain.refuse` |
| 撤销投诉申请 | `mtop.taobao.idle.cco.shop.complain.apply.revoke` |
| 退款页面 | `mtop.taobao.idle.cco.shop.complain.return.money.page` |

### 小法庭/纠纷（`dispute.*`）
| 用途 | 接口 |
| --- | --- |
| 发起小法庭 | `mtop.taobao.idle.merchant.dispute.create` |
| 小法庭创建页 | `mtop.taobao.idle.merchant.dispute.create.page` |
| 纠纷会话消息 | `mtop.taobao.idle.shop.dispute.message.get.conversation` |
| 发消息 | `mtop.taobao.idle.shop.dispute.message.send` |
| 历史消息 | `mtop.taobao.idle.shop.dispute.message.query.history` |
| 未读列表 | `mtop.taobao.idle.shop.dispute.message.query.unread.list` |
| 标记已读 | `mtop.taobao.idle.shop.dispute.message.mark.read` |

### 赔付
| 用途 | 接口 |
| --- | --- |
| 赔付详情 | `mtop.taobao.idle.merchant.compensate.service.detail.query` |
| 同意赔付 | `mtop.taobao.idle.merchant.compensate.service.pay` |
| 拒绝赔付 | `mtop.taobao.idle.merchant.compensate.service.refuse` |
| 拒赔原因 | `mtop.taobao.idle.merchant.compensate.service.refuse.render` |

### 物流/发货
| 用途 | 接口 |
| --- | --- |
| 发货页数据 | `mtop.taobao.idle.logistics.merchant.consign.page.render` |
| 无物流发货（已有） | `mtop.taobao.idle.logistics.merchant.consign.dummy` |
| **修改物流单号（重新发货）** | `mtop.taobao.idle.logistics.merchant.consign.resend` |
| 线下发货 | `mtop.taobao.idle.logistics.merchant.consign.offline` |
| Excel 批量发货 | `mtop.taobao.idle.logistics.merchant.excel.consign.offline` |
| 猜快递单号 | `mtop.taobao.idle.logistics.guess.mailno` |
| 快递查询 | `mtop.cainiao.ld.detail.tradeid.ordercode.mailno.rescode.get.xy` |
| 未发货详情 | `mtop.taobao.idle.merchant.unconsign.detail` |

### 订单操作
| 用途 | 接口 |
| --- | --- |
| **订单备注** | `mtop.taobao.idle.merchant.add.memo` |
| **改价（渲染页）** | `mtop.taobao.idle.trade.merchant.adjust.price.render` |
| **改价（提交）** | `mtop.taobao.idle.trade.merchant.user.adjust.price` |
| **批量延长收货** | `mtop.taobao.idle.trade.merchant.batch.delay.confirm` |
| **批量提醒收货** | `mtop.taobao.idle.trade.merchant.batch.remind.confirm` |
| 订单完整信息 | `mtop.taobao.idle.trade.merchant.full.info` |
| 关闭原因选项 | `mtop.taobao.idle.trade.merchant.order.close.reason.get` |
| 订单计数 | `mtop.taobao.idle.merchant.order.count` |
| 收货地址修改（同意） | `mtop.idle.merchant.order.address.modify.agree` |
| 收货地址修改（拒绝） | `mtop.idle.merchant.order.address.modify.refuse` |
| 收货地址修改信息 | `mtop.idle.merchant.order.get.modify.address.info` |
| 隐私地址详情 | `mtop.idle.trade.order.detail.privacy.address` |

### 评价
| 用途 | 接口 |
| --- | --- |
| 创建评价 | `mtop.taobao.idle.merchant.rate.create` |
| 评价列表（已有） | `mtop.taobao.idle.merchant.rate.list` |

### 退货地址管理
| 用途 | 接口 |
| --- | --- |
| 地址列表 | `mtop.alibaba.idle.seller.platform.merchant.delivery.address.list.query` |
| 地址详情 | `mtop.alibaba.idle.seller.platform.merchant.delivery.address.detail.query` |
| 新增地址 | `mtop.alibaba.idle.seller.platform.merchant.delivery.address.add` |
| 更新地址 | `mtop.alibaba.idle.seller.platform.merchant.delivery.address.update` |
| 删除地址 | `mtop.alibaba.idle.seller.platform.merchant.delivery.address.delete` |
| 设为默认 | `mtop.alibaba.idle.seller.platform.merchant.delivery.address.set.default` |

## 二、权限判定接口（重要）

`mtop.alibaba.idle.seller.platform.sys.menu.query` —— **卖家后台菜单权限查询**。

实测该账号能看到「退款管理/投诉管理/退货地址」，说明它有权限。但页面在直接改 hash 时曾提示「抱歉，您无权访问此页面」，说明权限是按菜单项细粒度控制的。**实现售后前应先用这个接口判定账号有哪些售后权限**，避免对无权限账号报出难懂的错误。

## 三、我方现状

已有 4 个交易模块接口（`rate.list`、`refund.list`、`close.by.seller`、`sold.get`），**全部是读或已有功能**；售后写操作 0 个。

## 四、建议实现顺序

1. **退款处理**：`refund.detail` + `refund.agree.refund` + `refund.refuse`（+ `refuse.render` 拿拒绝原因选项）
2. **修改物流单号**：`logistics.merchant.consign.resend`
3. **订单备注**：`merchant.add.memo`
4. **投诉/举证**：`cco.shop.complain.*`（list → detail → submit.proof）
5. 后续：改价、延长/提醒收货、赔付、小法庭

## 四之二、实现进度（2026-09-29）

| 项 | 状态 | 提交 |
| --- | --- | --- |
| ① 退款处理 | ✅ 已实现并端到端实测 | `50b0d3a` |
| ② 修改物流单号 | ✅ 已实现并实测 | `ee2e7c2` |
| ③ 订单备注 | ✅ 已实现并实测 | `ee2e7c2` |
| ④ 投诉/举证 | 🟡 列表/详情已实测；**举证/拒绝未实测**（账号无投诉单，且凭证图片需 OSS 直传） | `f2c09c0` |
| ⑤ 订单改价 | ✅ render 实测；提交路径受订单状态限制未跑通（账号无待付款单） | `待提交` |
| ⑥ 延长/提醒收货 | ✅ 链路实测（闲鱼按状态返回 `ORDER_STATUS_NOT_MATCH`，属预期） | `待提交` |
| ⑦ 赔付 | 🟡 接口已实现；账号无赔付单，支付/拒绝未实测 | `待提交` |
| ⑧ 小法庭 | 🟡 接口已实现；账号无纠纷渠道（`DISPUTE_CHANNEL_ERROR`），未实测 | `待提交` |
| ⑨ 退运费 | 🟡 接口已实现；账号无退运费申请，未实测 | `待提交` |

实现位置：`common/services/refund_service.py`（服务）、
`backend-web/app/api/routes/orders.py`（9 个路由）、
`frontend/src/pages/orders/RefundDetailModal.tsx` 与 `OrderOpsModal.tsx`（界面）。

**实现中发现的额外约束**（都已写进代码）：

- **同意退款需支付宝实名验证**：`agree.refund` 要 `authToken`，该令牌由
  `mtop.idle.alipay.verify.url.query`（`bizId` + `scene='REFUND_PC'`）走验证流程产生。
  故拆成 prepare + agree 两步，前端先打开验证链接再提交。
- **可执行操作由服务端下发**：退款详情 `bottomBar` 块按状态给出允许的按钮
  （`code` 字段）。不自己判断「能否同意退款」，避免与平台规则不一致。
- **物流公司可反查**：`logistics.guess.mailno` 按单号识别（SF→顺丰速运、
  ZTO→中通快递），用户不必选 cpCode。
- **备注不能为空**：空串报 `PARAM_INVALID::备注不能为空`，所以只能写入/覆盖，
  无法清空。且不允许 emoji 与特殊符号（前端正则已提取到服务端前置校验）。
- **投诉举证需凭证图片**：闲鱼要求至少一张，且图片须为其可访问的 URL
  （走 `logistics.merchant.oss.sts.get` 取临时凭证 → OSS 直传 → `oss.url.get`）。
  本地 `/static` 地址闲鱼读不到，故举证接口要求调用方提供闲鱼可访问的 URL。

**实现方式**：与我们现有订单读取一致——`mtop.taobao.idle.merchant.*` 系列可直接用账号 Cookie 走 Python HTTP（同 `item_offline_service.py` 的模式），不需要 Electron bridge；带 `appKey=34839810` + `accountSite=xianyu` + `ext_headers.idle_site_biz_code=COMMONPRO` 三个必备参数。

## 五、Python 直调已实测通过（2026-09-29）

**已用纯 Python HTTP 调通**，无需 Electron bridge：

| 接口 | 参数 | 结果 |
| --- | --- | --- |
| `mtop.alibaba.idle.seller.platform.sys.menu.query` | `{}` | `SUCCESS::调用成功` |
| `mtop.taobao.idle.merchant.refund.list` | `{pageNumber:1, rowsPerPage:10, queryType:'refund', refundSearchParam:{}}` | `SUCCESS::调用成功` |

**踩坑（重要）**：`refund.list` 第一次传 `pageSize` 报 `SYSTEM_ERROR::系统错误请稍候再试`，改成 JS 里的真实参数名 **`rowsPerPage`** 并补上必填 **`queryType:'refund'`** 才成功。这与 `searchAccountContextItems` 那次「分页参数名写错不报错但返回错页」是同类陷阱——**参数名必须从页面 JS 里取，不能猜**。

## 六、写操作的参数结构（从 JS 提取）

### 同意退款
```js
mtop.taobao.idle.merchant.refund.agree.refund
data: { refundId: string, authToken: string }
```
**注意 `authToken`**——这是个安全令牌，需先从详情/渲染接口拿到。实现时要先调 `refund.detail` 或对应 render 接口取 token，再提交。这是防误操作的机制，不能省略。

### 订单备注
```js
mtop.taobao.idle.merchant.add.memo
data: { orderId: string, memo: string, memoGroup: string }
```

### 退款列表（含搜索）
```js
// 基础分页
{ pageNumber, rowsPerPage, queryType: 'refund', disputeIds, refundSearchParam: { queryCode } }
// 带搜索条件
{ pageNumber, rowsPerPage, queryType: 'refund', refundSearchParam: kK(searchParams) }
```

### 修改物流单号
```js
mtop.taobao.idle.logistics.merchant.consign.resend
// 相关：NK 函数用 { mailNo, tradeId } —— 改单号需 tradeId + 新单号
```

**通用调用封装**：JS 里的 `hO({api, v, data, valueType})` 是他们的统一入口，最终仍走 `lib.mtop.request`。我们复用现有 `call_mtop()` / 手写 HTTP 均可。

## 七、五项补充功能的实现记录（2026-09-29）

服务层 9 个模块、32 个方法，全部在 `common/services/refund_service.py`；
路由拆到 `backend-web/app/api/routes/order_after_sales.py`（17 条）；
共享的 mtop 调用逻辑抽到 `common/services/xianyu_seller_mtop.py`。

### 各接口的参数要点（都从页面 JS 核对过）

| 功能 | 接口 | 关键参数 |
| --- | --- | --- |
| 改价（读） | `trade.merchant.adjust.price.render` | `{orderId}` |
| 改价（写） | `trade.merchant.user.adjust.price` | `{orderId, modifyFee, newTransportFee}`，**单位「分」的字符串**，价格必须 > 0 |
| 延长收货 | `trade.merchant.batch.delay.confirm` | `{orderIdList, delayTime}`，`delayTime` 是**秒**（前端用 60*天*60*24） |
| 提醒收货 | `trade.merchant.batch.remind.confirm` | `{orderIdList, remindAllOrder}` |
| 赔付详情 | `merchant.compensate.service.detail.query` | `{orderId, serviceCode}` + `valueType=string` |
| 赔付支付 | `merchant.compensate.service.pay` | `{amount, orderId, serviceCode, authToken}` + `needLoginPC` |
| 赔付拒绝 | `merchant.compensate.service.refuse` | `sellerRefuseReason`/`refuseProofs` 都要 **JSON 字符串** |
| 小法庭发起 | `merchant.dispute.create` | `{orderId, refundId, text, imageList(JSON字符串), reasonTextId, reasonTag, reasonId, applyJudgeTypeN}` |
| 纠纷会话 | `shop.dispute.message.get.conversation` | `{orderId, refundId, disputeId}` → 返回 `conversationId` |
| 退运费支付 | `merchant.postage.refund.pay` | `{orderId, refundId, payType}` + `ttid` |
| 退运费拒绝 | `merchant.postage.refund.refuse` | `evidence` 是 `[{url, mediaTypeEnum:'IMAGE'}]` 的 JSON 字符串 |

### 一个真实缺陷：批量接口谎报成功（已修）

`batch.delay.confirm` / `batch.remind.confirm` 的 **HTTP 层总是返回
`SUCCESS::调用成功`**，逐单结果在 `module.successNum / failNum / failOrderInfos`。
最初实现只看顶层 ret，于是「订单状态不匹配、成功 0 单」也报「延长收货成功」。

已改为解析 `module` 并如实返回（`_parse_batch_result`），路由层再组装
「已延长 N 个，M 个失败」的文案；全部失败时给出闲鱼的原始原因
（如「订单状态不匹配」「非待买家收货状态」）。

**教训**：闲鱼的批量接口必须解析 `module`，不能只看 `ret`——这与
`mtop` 惯例（`ret` 表示调用是否成功）不同，`ret` 只代表 HTTP 层成功。

### 未实测的部分与原因

- **赔付**：账号无赔付单，`compensate.service.detail.query` 返回
  `QUERY_DETAIL_ERROR::查询详情异常`。支付/拒绝未跑通。
- **小法庭**：账号无纠纷渠道，`dispute.create.page` 返回
  `DISPUTE_CHANNEL_ERROR::获取渠道信息异常`。
- **退运费**：账号无退运费申请，返回「系统错误请稍候再试」。
- **改价提交**：账号唯一订单已退款，返回「当前订单状态不支持改价」。

这些接口的参数结构都从页面 JS 核对过，但**首次在真实场景使用时建议先确认
一次预期行为**。举证类操作（赔付拒绝/小法庭/退运费拒绝）还需要闲鱼可访问的
图片 URL（走 OSS 直传），本地地址闲鱼读不到。


## 八、尚未实现的接口清单（37 个，2026-09-29 核实）

上次口头的「42 个」是估算错误——实际未用 **37 个**（交易模块共 73 个，我方已用 36 个，其中售后 29 个）。

### 退货运费/退款时间线（1 个）

- `mtop.taobao.idle.merchant.refund.service.record`

### 收货地址修改（买家申请改地址）（4 个）

- `mtop.idle.merchant.order.address.modify.agree`
- `mtop.idle.merchant.order.address.modify.refuse`
- `mtop.idle.merchant.order.get.modify.address.info`
- `mtop.idle.trade.order.detail.privacy.address`

### 退货地址库（卖家自己的退货地址）（8 个）

- `mtop.alibaba.idle.seller.platform.merchant.delivery.address.add`
- `mtop.alibaba.idle.seller.platform.merchant.delivery.address.delete`
- `mtop.alibaba.idle.seller.platform.merchant.delivery.address.detail.query`
- `mtop.alibaba.idle.seller.platform.merchant.delivery.address.list.query`
- `mtop.alibaba.idle.seller.platform.merchant.delivery.address.set.default`
- `mtop.alibaba.idle.seller.platform.merchant.delivery.address.update`
- `mtop.alibaba.idle.seller.platform.merchant.delivery.place.detail.query`
- `mtop.alibaba.idle.seller.platform.merchant.delivery.place.info.set`

### 发货方式补全（线下/Excel）（3 个）

- `mtop.taobao.idle.logistics.merchant.consign.dummy`
- `mtop.taobao.idle.logistics.merchant.consign.offline`
- `mtop.taobao.idle.logistics.merchant.excel.consign.offline`

### 图片上传（OSS 直传，举证可用）（2 个）

- `mtop.taobao.idle.logistics.merchant.oss.sts.get`
- `mtop.taobao.idle.logistics.merchant.oss.url.get`

### 投诉其他（2 个）

- `mtop.taobao.idle.cco.shop.complain.apply.revoke`
- `mtop.taobao.idle.cco.shop.complain.return.money.page`

### 商品发布辅助（品牌/类目/型号）（3 个）

- `mtop.alibaba.idle.seller.platform.item.publish.brands`
- `mtop.alibaba.idle.seller.platform.item.publish.categories`
- `mtop.alibaba.idle.seller.platform.item.publish.models`

### 订单其他（5 个）

- `mtop.taobao.idle.merchant.order.count`
- `mtop.taobao.idle.merchant.rate.create`
- `mtop.taobao.idle.merchant.unconsign.detail`
- `mtop.taobao.idle.trade.merchant.full.info`
- `mtop.taobao.idle.trade.merchant.order.close.reason.get`

### 自动交易/内部接口（9 个）

- `mtop.alibaba.idle.merchant.autotrade.data.update`
- `mtop.alibaba.idle.merchant.autotrade.trade.api`
- `mtop.alibaba.idle.seller.platform.order.backfill.report`
- `mtop.alibaba.idle.seller.platform.sms.sms.send`
- `mtop.cainiao.geography.frontend.divisionsinfo.get`
- `mtop.cainiao.ld.detail.tradeid.ordercode.mailno.rescode.get.xy`
- `mtop.taobao.idle.merchant.biz.jfzz.transfer`
- `mtop.taobao.merchant.heracles.inno.smart.form.callback`
- `mtop.taobao.merchant.heracles.inno.smart.form.query`

### 建议优先级

| 优先级 | 功能 | 理由 |
| --- | --- | --- |
| P1 | 收货地址修改（`order.address.modify.agree/refuse`、`get.modify.address.info`） | 买家改地址是高频请求，卖家需同意/拒绝 |
| P1 | 退款时间线（`refund.service.record`） | 补全退款详情的时间线展示 |
| P2 | 退货地址库（`delivery.address.*` 6 个） | 同意退货退款时要选退货地址（见下方关联说明） |
| P2 | 发货方式补全（`consign.offline` 线下发货、`excel.consign.offline` 批量） | 已有无物流发货与改单号，线下发货对实物商品有用 |
| P3 | 商品发布辅助（品牌/类目/型号 3 个） | 发布时可选品牌型号，非售后范畴 |
| P3 | 投诉撤销/退款页 | 低频 |
| P2 | **投诉赔付转账**（`biz.jfzz.transfer`） | 参数 `{payee, complainAmount, complainId}`，后接 `order.dopay` 拉起支付宝。**这是投诉赔付的支付链路**，之前误归为内部接口 |
| P2 | 物流轨迹查询（`cainiao.ld.detail...rescode.get.xy`） | 按 `tradeId` 或 `mailNo` 查物流，改单号后可校验 |
| P3 | 未发货详情（`unconsign.detail`）、订单完整信息（`full.info`）、关闭原因（`order.close.reason.get`）、订单计数（`order.count`）、补评价（`rate.create`） | 辅助展示类 |
| — | `autotrade.*`、`sms.send`、`heracles.*`（表单引擎）、`cainiao.geography.*`（行政区划） | 内部/短信/表单/地理数据，业务价值低 |

### 重要关联：同意退货退款可能需要退货地址

同意退货退款时闲鱼需要退货地址 id——竞品的
`agreeRefundReturnGoods(orderId, refundId, addressId)` 第三个参数就是它。

当前实现的 `agree_refund` 只传 `refundId + authToken`。**若买家申请的是
「退货退款」而非「仅退款」，可能需要补 addressId**。现有测试订单是「仅退款」，
未覆盖该场景，首次遇到退货退款时应先验证。

## 九、完整缺口盘点（回答「是不是只差 P1-P3」）

**不完全是。** P1-P3 共 21 个，但未实现的 37 个里还有：

- **P2 级漏判 2 个**（已补入上表）：`biz.jfzz.transfer` 是投诉赔付的支付链路，
  `cainiao.ld...rescode.get.xy` 是物流轨迹查询——两者都被我最初误归为「不建议做」。
- **7 个未归类**：`oss.sts.get`/`oss.url.get`（闲鱼页面的图片直传路径，我们已有
  `ImageUploader` 替代，不需要）、`order.count`、`rate.create`、`unconsign.detail`、
  `full.info`、`order.close.reason.get`（辅助展示类）。
- **6 个确实不建议做**：`autotrade.trade.api`/`autotrade.data.update`（闲鱼页面的
  通用动作分发器，按 `params` 转发，不是独立业务）、`sms.send`（短信）、
  `heracles.inno.smart.form.*`（表单引擎）、`cainiao.geography.*`（行政区划数据）。

**结论**：按「功能是否完整」算，确实只剩 P1-P3 这些；但严格说 P2 里应补两项，
P3 与「不建议做」的边界是我按业务价值划的，不是技术限制。

### 接口数 ≠ 功能数：三处需要澄清

统计「未用接口」会高估缺口，因为有些能力我们已用**别的接口**实现：

1. **补评价**：交易模块用 `mtop.taobao.idle.merchant.rate.create`(v1.0)，我们用的是
   `mtop.taobao.idle.rate.create`(v4.0)——**两个不同接口**，但我们的补评价已实测可用
   （`scheduler` 的 `rate_task` + `common/services/rate_service.py`）。所以这不算缺口。
2. **图片上传**：`oss.sts.get` / `oss.url.get` 是闲鱼页面的 OSS 直传路径；我们已用
   `ImageUploader`（`stream-upload.goofish.com`）替代，实测同样返回闲鱼可访问的 URL。
   这两个接口不需要实现。
3. **订单计数/完整信息/关闭原因**（`order.count`、`full.info`、`order.close.reason.get`）：
   属界面辅助数据，我们用自己的数据库查询即可，不必调闲鱼。

## 十、P1-P3 已全部实现（2026-09-29）

新增 3 个服务模块、25 条路由，售后路由总数达 54 条。

### 结构

| 模块 | 文件 | 内容 |
| --- | --- | --- |
| 地址 | `common/services/order_address_service.py` | 收货地址修改审核、退货地址库（6）、发货地（2） |
| 发货物流 | `common/services/order_shipping_service.py` | 线下发货、Excel 批量发货、物流轨迹、退款时间线、赔付转账 |
| 发布辅助 | `common/services/publish_aux_service.py` | 类目/品牌/型号级联、投诉撤销、投诉退款页 |
| 路由 | `backend-web/app/api/routes/order_address_shipping.py` | 25 条 |

### 实测状态

| 功能 | 状态 |
| --- | --- |
| 隐私地址、退货地址列表、物流轨迹、退款时间线、订单完整信息、未发货详情、发布类目 | ✅ 返回真实数据 |
| 收货地址修改 info | ✅ 链路通（该订单已退款，闲鱼按状态拒绝，属预期） |
| 发布类目树 | ✅ 实测 98 个顶层类目、26 个二级、7 个三级 |
| 发货地 | 🟡 `FAIL_BIZ_IDLE_USER_UNAUTHORIZED::无权限访问`——该账号无此权限，错误原样透传 |
| 退货地址库写操作 / 线下发货 / Excel 发货 / 赔付转账 | 🟡 参数已核对，无对应业务数据未跑通 |

### 实现中发现的两处细节

1. **退货地址这批接口的响应是 `data.data` 两层**，且用 `code/msg` 表示业务结果——
   `ret` 始终是 SUCCESS。查询无数据时返回 `{"code":"success","data":null}`，
   所以不能只看 `ret`，要按 `code` 判断（已在 `_parse_address_response` 处理）。
2. **发布品牌接口需要 `channelCategoryId`**，实测缺它报
   `FAIL_SYS_BIZPARAM_MISSED::缺少业务参数channelCategoryId`。已加前置校验给出可读提示。

### 未实现的 12 个（确实不建议做）

`autotrade.trade.api` / `autotrade.data.update`（闲鱼页面的通用动作分发器，按 `params`
转发，非独立业务）、`sms.send`（短信）、`heracles.inno.smart.form.*`（表单引擎）、
`cainiao.geography.*`（行政区划数据）、`oss.sts.get` / `oss.url.get`（我们已用
`ImageUploader` 替代）。

## 十一、服务端驱动机制与售后工具页（2026-09-29 最终）

### 闲鱼的售后页面是「服务端驱动」的

详情响应里的 `bottomBar` 按当前状态给出允许的操作按钮，每个按钮带
`clickEvent.data.mtop`（含 **apiName / apiVersion / params**），页面用这套参数提交：

```js
hO({api: W.apiName, v: W.apiVersion,
    data: {addressId: j, addressType: A, ...W.params}})
```

**因此「同意退货退款」的 `addressId` 不是硬编码参数**，而是随服务端下发的按钮数据一起传。
我们据此实现了：

| 方法 | 路由 | 说明 |
| --- | --- | --- |
| `execute_action()` | `/orders/refund/execute-action` | 通用按钮执行器，按服务端下发的 apiName/params 提交，支持补 addressId |
| `agree_refund_with_address()` | `/orders/refund/agree-with-address` | 同意退款 + 指定退货地址 |

非接口类按钮（`click_event_type` 为 `url`，如「联系买家」）没有 `mtop` 字段，
`execute_action` 给出可读提示让用户去闲鱼端处理。

**实测**：带 addressId 提交时闲鱼只报 `缺少业务参数authToken`、**未报 addressId 非法**，
说明该参数被接受。

### 售后工具页（`/after-sales-tools`）

复检时发现 30 个 API「有后端无界面」——退货地址库、发货、发布辅助等能力用户根本用不到。
新增「售后工具」页承载：

- 退货地址库：列表 / 新增 / 删除 / 设为默认（同意退货退款要用它的 addressId）
- 发货：线下发货（单号自动识别物流公司）、Excel 批量发货、发货地查询
- 发布辅助数据：类目树 → 品牌 → 型号级联

### 交付前复检清单（9 项，可复用）

1. 服务模块能否 import
2. 前端调用 vs 后端路由（找死链）
3. 所有路由是否返回 5xx
4. TypeScript 类型检查
5. **前端导出函数是否被界面调用**（本次就是它发现了 30 个无入口 API）
6. 新页面是否进构建产物
7. 菜单路径 vs 路由一致性
8. 前端 API 路径 vs 后端注册路由
9. 核心功能端到端回归

**教训**：`tsc` 不会报「导出了但没人用」，所以「加完后端接口」不等于「功能可用」——
必须确认前端有入口。
