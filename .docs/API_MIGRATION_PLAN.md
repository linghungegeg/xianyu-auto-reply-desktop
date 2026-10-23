# 改造方案：从「模拟填表」改为「调闲鱼接口」

**背景**：我们和闲管家都是 Electron + 内置浏览器加载闲鱼官方页面。差别在于**调用方式**——
他们直接调页面接口，我们在模拟填表/点击。本文档给出完整改造清单。

**证据来源**：在我们自己的账号窗口里实测（`seller.goofish.com/?site=COMMONPRO#/seller-item/publish`），
从页面 JS 资源挖出接口名，并用 `window.lib.mtop.request` 实测可用。

---

## 执行结果（2026-09-28 完成）

四条主链路已全部切到接口，模拟填表与抓包代码全部删除，`electron/main.cjs`
从 2226 行降到 1985 行。

| 链路 | 接口 | 提交 | 实测结果 |
| --- | --- | --- | --- |
| 发布 | `idle.pc.backend.idleitem.publish` | `7d63ce9` | item_id 落库、库存/价格生效 |
| 发布地址 | `pc.item.publish.lbs.address` | `471f925` | 关键词→省市区+经纬度，非硬编码 |
| 编辑 | `idle.pc.backend.idleitem.edit` | `3eb5675` | 价格/库存/留资卡回读一致 |
| 搜索 | `idlemtopsearch.pc.search` | `483c840` | 3 页各 30 条、页间零重叠 |
| 详情 | `taobao.idle.pc.detail` | `7e163ca` | itemDO 62 字段，SKU 回填兼容 |

**三条踩坑记录**（都是实测才发现的）：

1. **发布地址**：`itemAddrDTO` 必须是对象。素材里的 `address` 是文本关键词，
   直接传会变成字符串并报 `FAIL_BIZ_ITEM_EDIT_INVALID_MAP_LOCATION`。
   `lbs.address` 要 `requestJson` 包一层，且返回的 `location` 是「经度,纬度」，
   而 `gps` 要「纬度,经度」，必须转序。
2. **编辑**：闲鱼是**全量提交**，只传要改的字段会把其余字段清空。
   必须先 `editdetail` 拿完整结构，改字段后整包回传。
3. **搜索**：分页参数是 `pageNumber` + `rowsPerPage`。用 `page`/`pageSize`
   不会报错，但第 2 页会返回第 1 页的内容——静默错误。

## 补修：真实 UI 链路的三个断裂点（2026-09-28，提交 `6ab1307` / `d32d0f5`）

上面那张表是**直接调接口**的验证结果。走真实 UI 链路（前端提交 → 后端 →
Electron）时，图片、SKU、库存三处都是断的，其中**图片会让发布直接失败**：

| 问题 | 现象 | 根因 |
| --- | --- | --- |
| 图片 | `FAIL_BIZ_ITEM_NO_PICS` | 前端传 `images`（本机路径），Electron 读 `image_urls`（CDN 地址），无人生产后者 |
| SKU | 返回 SUCCESS 但规格静默消失 | `inputJson` 是硬编码字段清单，`itemSkuList`/`itemProperties` 从未被读取 |
| 库存 | 前端没有这个字段 | 前端表单、后端请求模型、素材表都没有 stock |

**图片**：旧填表版由发布页自己上传本地图；改接口后必须自己传。现在在
`ElectronAccountPublisher.publish_item`（所有发布入口的唯一汇聚点）先传到
闲鱼 CDN 再转发。

**SKU 的真实结构**（从发布页 bundle 挖出，两个字段成对使用，只给一个会被忽略）：
```js
itemProperties: [{propertyName:'套餐', supportImage:false,
                  propertyValues:[{propertyValue:'基础版'}]}]
itemSkuList:    [{priceInCent:'1200', quantity:6,   // priceInCent 是「分」的字符串
                  propertyList:[{propertyText:'套餐', valueText:'基础版'}]}]
quantity: 各规格库存之和
```

**库存**：素材表加 `stock` 列（MySQL DDL + 增量迁移 + 本地 SQLite 迁移三处），
单品发布页/素材表单/编辑弹窗各加输入框。

**验证方法教训（重要）**：这三个断裂点上一轮「验证通过」却全是坏的，因为验证时
是**手写 payload**（自己填 CDN URL、自己填 itemSkuList），绕过了真实链路。
必须按前端实际提交的形状验证，且**接口返回 SUCCESS 不等于字段生效**——
要回读 `editdetail` 确认。

---

## 一、核心结论

| | 闲管家 | 我们（现状） | 改造后 |
| --- | --- | --- | --- |
| 载体 | Electron 内置浏览器 | Electron 内置浏览器 ✅ **相同** | 不变 |
| 调用方式 | 调页面接口 | 模拟填表 / 抓包 | **调页面接口** |
| 加功能成本 | 传参数 | 逆向 DOM + 写点击 | 传参数 |
| 闲鱼改版 | 不受影响 | **必挂** | 不受影响 |

**关键前提已验证**：我们账号窗口页面里的 `window.lib.mtop.request` **可用且带登录态**
（实测 `mtop.idle.pc.idleitem.preget` 返回 `SUCCESS::调用成功`）。

---

## 二、我们现有的「模拟填表/抓包」清单（要改的）

来自 `electron/main.cjs`：

| 函数/常量 | 作用 | 现状 |
| --- | --- | --- |
| `FILL_ACCOUNT_CONTEXT_PUBLISH_FIELDS` | 发布填表（描述/价格/原价/库存/邮费） | 找 label + 塞 input |
| `ADD_ACCOUNT_CONTEXT_SKU_TYPE` | 添加规格类型 | 模拟点击 |
| `OPEN_ACCOUNT_CONTEXT_SKU_TYPE` | 打开规格 | 模拟点击 |
| `PICK_ACCOUNT_CONTEXT_SKU_TYPE` | 选规格 | 模拟点击 |
| `FILL_ACCOUNT_CONTEXT_SKU_VALUES` | 填规格值 | 模拟填表 |
| `FILL_ACCOUNT_CONTEXT_SKU_ROWS` | 填 SKU 价格库存 | 模拟填表 |
| `CLICK_ACCOUNT_CONTEXT_PUBLISH` | 点发布按钮 | 模拟点击 |
| `READ_ACCOUNT_CONTEXT_PUBLISH_RESULT` | 读发布结果 | 读页面 |
| `FILL_ACCOUNT_CONTEXT_PRODUCT_UPDATE_FIELDS` | 编辑填表 | 模拟填表 |
| `READ_ACCOUNT_CONTEXT_PRODUCT_UPDATE_FIELDS` | 读编辑结果 | 读页面 |
| `CLICK_ACCOUNT_CONTEXT_PRODUCT_UPDATE` | 点保存 | 模拟点击 |
| `searchAccountContextItems` | 商品搜索 | `Fetch.enable` 抓包 |
| `readAccountContextItemDetail` | 商品详情 | `Network.getResponseBody` 抓包 |
| `uploadAccountContextImages` | 上传图片 | `DOM.setFileInputFiles` |

**这些都是"人肉模拟"，最脆弱的是 SKU 那串点击。**

---

## 三、闲鱼发布后台的完整能力（实测）

### 3.1 发布页支持的功能项（从页面实际字段提取）

| 功能 | 页面字段 | 接口支持 |
| --- | --- | --- |
| 宝贝图片 | `添加首图` | ✅ |
| **宝贝视频** | `添加视频` | ✅ |
| 宝贝描述 | 必填 | ✅ |
| 价格 | `0.00` | ✅ |
| 原价 | `0.00` | ✅ |
| **库存** | `1`（placeholder） | ✅ **`item.quantity.update`** |
| **规格类型（SKU）** | `添加规格类型（0/2）` | ✅ `supportSkuOrInventory: true` |
| 包邮 | radio | ✅ |
| 按距离计费 | radio | ✅ |
| 一口价 | radio | ✅ |
| **运费模版** | radio + `新建模版` | ✅ `freight.template.*` |
| 无需邮寄 | radio | ✅ |
| 邮费 | `0.00` | ✅ |
| 宝贝所在地 | `搜索地点` | ✅ `item.publish.lbs.address` |
| **智能识别属性** | `上传主图/填写内容后将为你智能识别属性` | ✅ AI 能力 |
| 鱼小铺服务费 | 显示 1.6% | 配置项 |

### 3.2 挖出的发布相关接口（可直接调用）

**发布 / 编辑**
```
mtop.idle.pc.idleitem.publish              发布
mtop.idle.pc.idleitem.edit                 编辑
mtop.idle.pc.idleitem.editDetail           编辑详情
mtop.idle.pc.idleitem.preget               发布前配置（已实测 SUCCESS）
mtop.idle.pc.idleitem.prepublish.check     发布前检查
mtop.idle.pc.backend.idleitem.publish      后台发布
mtop.idle.pc.backend.idleitem.edit         后台编辑
mtop.idle.pc.backend.idleitem.editdetail   后台编辑详情
mtop.idle.pc.backend.idleitem.preget       后台发布配置
mtop.idle.idleitem.draft.publish           草稿发布
mtop.idle.idleitem.draft.edit              草稿编辑
mtop.idle.idleitem.security.check          安全检查
mtop.idle.pc.first.hand.idleitem.publish   一手发布
mtop.idle.pc.first.hand.idleitem.edit      一手编辑
```

**库存 / 价格 / 上下架（**独立接口，这是闲管家的库存能力来源**）**
```
mtop.alibaba.idle.seller.pc.item.quantity.update   库存更新  ← 我们缺的
mtop.alibaba.idle.seller.pc.item.price.update      价格更新
mtop.alibaba.idle.seller.pc.item.info.update       信息更新
mtop.alibaba.idle.seller.pc.item.offline           下架
mtop.alibaba.idle.seller.pc.item.batch.offline     批量下架
mtop.alibaba.idle.seller.pc.item.delete            删除
mtop.alibaba.idle.seller.pc.item.batch.delete      批量删除
mtop.alibaba.idle.seller.platform.item.operate.online  上架
mtop.alibaba.idle.seller.platform.item.export          导出
mtop.alibaba.idle.seller.pc.item.stats.query           统计
mtop.alibaba.idle.seller.pc.common.item.search         搜索
```

**服务卡片（留资卡等）**
```
mtop.idle.item.first.publish.service.cards.list    首发服务卡片
mtop.idle.pc.backend.publish.service.cards.list    后台服务卡片
mtop.idle.item.publish.service.cards.list          服务卡片（需 itemInfoJson 参数）
```

**类目 / 品牌 / 属性（AI 智能识别相关）**
```
mtop.taobao.idle.item.pc.category.list                     类目列表
mtop.taobao.idle.seller.platform.item.pc.search.categories 搜索类目
mtop.taobao.idle.seller.platform.item.pc.category.property.query 类目属性
mtop.alibaba.idle.seller.platform.item.publish.brands      品牌
mtop.alibaba.idle.seller.platform.item.publish.models      型号
mtop.taobao.idleitem.badwords.prepubcheck                  违禁词检查
mtop.taobao.idle.kgraph.property.recommend                 属性推荐（AI）
mtop.taobao.idle.kgraph.property.search                    属性搜索（AI）
```

**运费模版 / 地址**
```
mtop.alibaba.idle.seller.platform.pro.freight.template.detail        模版详情
mtop.alibaba.idle.seller.platform.pro.freight.template.item.query    模版关联
mtop.alibaba.idle.seller.platform.freight.template.pc.item.unbind    解绑
mtop.taobao.idle.pc.item.publish.lbs.address                         发布地址
mtop.taobao.idle.pc.item.publish.lbs.prov.city.address               省市区
mtop.taobao.idle.local.poi.get                                       POI
```

**粉丝价 / 建议价**
```
mtop.alibaba.idle.seller.platform.item.operate.fansprice.get  粉丝价获取
mtop.alibaba.idle.seller.platform.item.operate.fansprice.set  粉丝价设置
mtop.taobao.idle.item.priceadvice                             价格建议
```

**订单售后（顺带挖到的，我们缺的）**
```
mtop.taobao.idle.cco.shop.complain.detail               投诉详情
mtop.taobao.idle.cco.shop.complain.refuse               拒绝投诉
mtop.taobao.idle.cco.shop.complain.apply.revoke         撤销投诉
mtop.taobao.idle.cco.shop.complain.submit.proof         提交举证
mtop.taobao.idle.merchant.compensate.service.detail.query 赔付查询
mtop.taobao.idle.merchant.postage.refund.detail.query     运费退款
mtop.taobao.idle.logistics.guess.mailno                  物流单号推荐
```

---

## 四、改造清单（按优先级）

### P0：发布链路（核心，含库存）

| 改动 | 现状 | 改为 |
| --- | --- | --- |
| 发布商品 | `FILL_*_PUBLISH_FIELDS` 模拟填表 | `mtop.idle.pc.idleitem.publish` |
| 发布前检查 | 无 | `idleitem.prepublish.check` |
| 违禁词检查 | 无 | `badwords.prepubcheck` |
| **库存** | 发布表单**没有**该字段 | 接口传参 + `item.quantity.update` |
| 类目/品牌 | 手填 | `category.list` / `publish.brands` |
| 运费模版 | 只有包邮/邮费 | `freight.template.*` |

### P0：编辑链路

| 改动 | 现状 | 改为 |
| --- | --- | --- |
| 编辑商品 | 模拟填表 | `idleitem.edit` |
| 读编辑详情 | 读页面 | `idleitem.editDetail` |
| **改库存** | 无 | `item.quantity.update` |
| **改价格** | 部分 | `item.price.update` |

### P1：SKU 多规格（最脆弱，收益最大）

现状是一串模拟点击（添加规格类型→打开→选→填值→填行）。
改为接口参数直接传 `skuConfig`。

### P1：搜索 / 详情（去掉抓包）

| 改动 | 现状 | 改为 |
| --- | --- | --- |
| 商品搜索 | `Fetch.enable` 抓包 | `common.item.search` |
| 商品详情 | `Network.getResponseBody` | `item.info` 或详情接口 |

### P1：服务卡片 / 留资卡

`service.cards.list`（需传 `itemInfoJson`）—— **留资卡在这里**。

### P2：其他

- 粉丝价（`fansprice.get/set`）
- 价格建议（`priceadvice`）
- 视频（页面支持"添加视频"）
- 售后投诉（`cco.shop.complain.*`）

---

## 五、风险与验证方式

| 风险 | 应对 |
| --- | --- |
| 接口参数不明（如 `itemInfoJson` 结构） | 用 CDP 抓一次真实发布请求，拿到完整参数 |
| 发布不可逆 | 用测试商品验证，确认后删除 |
| 接口权限 | 已实测 `preget` 可用，说明登录态 OK |

**验证顺序**：
1. 抓一次真实发布请求 → 拿到 `publish` 的完整参数结构
2. 用接口发一个测试商品 → 验证参数正确
3. 改造发布链路，保留模拟填表作为回退
4. 验证通过后，同样处理编辑 / SKU / 搜索
