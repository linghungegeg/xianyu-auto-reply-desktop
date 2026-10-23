# 闲鱼发布接口参数结构（实测挖出）

**来源**：`https://g.alicdn.com/idle-pc/seller-item/0.0.20/js/main.js`（4.4MB，发布页主脚本）
+ 在我们账号窗口内实测调用验证

---

## 一、发布接口调用方式

```js
// 从 main.js 挖出的真实调用代码
gC({
  api: "mtop.idle.pc.first.hand.idleitem.publish",
  v: "1.0",
  data: {
    inputJson: JSON.stringify({
      ...formData,              // 表单数据（见下方结构）
      uniqueCode: oC(),         // 唯一码
      sourceId: PC.getState().sourceId,
      bizcode: "pcMainPublish",
      publishScene: "firstHandPublish",
    }),
  },
})
```

**关键**：所有业务字段打包成 JSON 字符串放在 `inputJson` 里。

---

## 二、inputJson 的完整字段结构

从 main.js 挖出的构造代码：

```js
{
  itemTextDTO: {          // 文本
    desc,                 // 描述
    richTextDesc,         // 富文本描述
    title,                // 标题
    titleDescSeparate: true,
  },
  itemCatDTO: {           // 类目
    catId,                // 类目 ID（默认 50023914）
    catName,
    channelCatId,
  },
  itemPriceDTO: {         // 价格（单位：分）
    priceInCent,          // 售价 × 100
    origPriceInCent,      // 原价 × 100
  },
  itemPostFeeDTO: {       // 邮费
    postPriceInCent,      // 邮费 × 100
  },
  itemAddrDTO: { ... },   // 地址（宝贝所在地）
  itemGroupDTO: { ... },  // 分组
  itemExtendDTO: { ... }, // 扩展
  firstHandDTO: { ... },  // 一手商品
  yhbItemInfoDTO: { ... },// 闲鱼币
  imageInfos: [...],      // 图片信息
  selectedList: [...],    // 已选属性
  itemSkuList: [...],     // SKU 列表
  itemLabelExtList: [...],// 标签
  propertyImageList: [...],// 属性图
  currentCardList: [...], // 服务卡片（留资卡）
  quantity: "1",          // ★ 库存
}
```

**价格单位是「分」**（`priceInCent`、`origPriceInCent`），要 ×100。

---

## 三、库存字段确认

```js
quantity: "1"                          // 默认值
quantity: e.quantity || "1"
quantity: parseInt(e.quantity)
```

**库存字段名 = `quantity`**，字符串或数字。

另有独立库存接口（发布后改库存）：
```
mtop.alibaba.idle.seller.pc.item.quantity.update    ← 库存更新
mtop.alibaba.idle.seller.pc.item.price.update       ← 价格更新
mtop.alibaba.idle.seller.pc.item.info.update        ← 信息更新
```

---

## 四、全部相关接口清单（从 main.js 提取）

### 发布 / 编辑 / 草稿
```
mtop.idle.pc.first.hand.idleitem.publish        一手发布（主用）
mtop.idle.pc.first.hand.idleitem.edit           一手编辑
mtop.idle.pc.first.hand.idleitem.edit.detail    编辑详情
mtop.idle.pc.backend.idleitem.publish           后台发布
mtop.idle.pc.backend.idleitem.edit              后台编辑
mtop.idle.pc.backend.idleitem.editdetail        后台编辑详情
mtop.idle.idleitem.draft.publish                草稿发布
mtop.idle.idleitem.draft.edit                   草稿编辑
mtop.alibaba.idle.item.pc.draft.update          草稿更新
mtop.alibaba.idle.item.pc.draft.get             草稿获取
mtop.alibaba.idle.item.pc.draft.search          草稿搜索
mtop.alibaba.idle.item.pc.draft.delete          草稿删除
mtop.alibaba.idle.idle.pc.draft.batch.delete    草稿批量删除
```

### 商品管理
```
mtop.alibaba.idle.seller.pc.common.item.search      商品搜索
mtop.alibaba.idle.seller.pc.item.quantity.update    库存更新 ★
mtop.alibaba.idle.seller.pc.item.price.update       价格更新 ★
mtop.alibaba.idle.seller.pc.item.info.update        信息更新
mtop.alibaba.idle.seller.pc.item.offline            下架
mtop.alibaba.idle.seller.pc.item.batch.offline      批量下架
mtop.alibaba.idle.seller.pc.item.delete             删除
mtop.alibaba.idle.seller.pc.item.batch.delete       批量删除
mtop.alibaba.idle.seller.platform.item.operate.online   上架
mtop.alibaba.idle.seller.platform.item.export           导出
mtop.alibaba.idle.seller.platform.item.operate.report.get  举报
```

### 服务卡片 / 留资卡
```
mtop.idle.item.first.publish.service.cards.list     首发服务卡片 ★
mtop.idle.pc.backend.publish.service.cards.list     后台服务卡片 ★
mtop.alibaba.idle.pc.service.open                   服务开通
mtop.alibaba.idle.pc.service.status.query           服务状态
```

### 类目 / 品牌 / 属性（AI）
```
mtop.alibaba.idle.seller.platform.cpv.category          类目属性
mtop.alibaba.idle.seller.platform.item.publish.brands   品牌
mtop.alibaba.idle.seller.platform.item.publish.models   型号
mtop.taobao.idle.kgraph.property.recommend              属性推荐（AI）★
mtop.taobao.idle.kgraph.property.search                 属性搜索（AI）
```

### 运费模版
```
mtop.alibaba.idle.seller.platform.freight.template.pc.all        全部模版
mtop.alibaba.idle.seller.platform.pro.freight.template.create    创建
mtop.alibaba.idle.seller.platform.pro.freight.template.modify    修改
mtop.alibaba.idle.seller.platform.pro.freight.template.del       删除
mtop.alibaba.idle.seller.platform.pro.freight.template.detail    详情
mtop.alibaba.idle.seller.platform.pro.freight.template.item.query 关联商品
mtop.alibaba.idle.seller.platform.freight.template.pc.item.unbind 解绑
```

### 价格 / 粉丝价
```
mtop.alibaba.idle.seller.platform.item.operate.fansprice.get   粉丝价获取
mtop.alibaba.idle.seller.platform.item.operate.fansprice.set   粉丝价设置
mtop.taobao.idle.item.priceadvice                              价格建议
```

### 地址

```
mtop.taobao.idle.pc.item.publish.lbs.address             发布地址（关键词 -> 结构化地址）
mtop.taobao.idle.pc.item.publish.lbs.prov.city.address   省市区字典
mtop.taobao.idle.local.poi.get                           按坐标反查 POI
```

已实测（`electron/main.cjs` 的 `resolveAccountContextAddress`）：

`lbs.address` 必须用 `requestJson` 包一层，直接传 `keyword` 会报
`FAIL_SYS_BIZPARAM_MISSED::缺少业务参数requestJson`：

```js
{ requestJson: JSON.stringify({ keyword: '广东省深圳市南山区' }) }
```

返回：

```json
{ "data": { "code": "success", "data": { "lbsAddressDTO": {
  "province": "广东", "city": "深圳", "area": "南山区",
  "divisionId": "440305", "location": "113.930478,22.533191"
}}}}
```

`location` 是「**经度,纬度**」，而 `itemAddrDTO.gps` 要「**纬度,经度**」，
必须转序，否则地址会落到地球另一端。

`poi.get` 传 `{longitude, latitude}`，返回 `selectedPoi`（按坐标反查的
POI，字段名是 `prov`/`poi`/`poiId`/`latitude`/`longitude`）与
`commonAddresses`（该账号在闲鱼上的常用地址列表）。

发布时地址解析顺序：`lbs.address` 按关键词解析 → `poi.get` 取账号默认地址
→ 内置兜底。`itemAddrDTO` 必须是对象，传字符串会报
`FAIL_BIZ_ITEM_EDIT_INVALID_MAP_LOCATION`。

---

## 五、改造要点

| 项 | 说明 |
| --- | --- |
| 调用位置 | 账号窗口内 `window.lib.mtop.request({api, data, type:'POST', v, dataType:'json'})` |
| 登录态 | 已有（实测 `preget` 返回 SUCCESS） |
| 库存 | `inputJson.quantity` |
| 价格 | `inputJson.itemPriceDTO.priceInCent`（分，×100） |
| 图片 | `inputJson.imageInfos` |
| SKU | `inputJson.itemSkuList` |
| 留资卡 | `inputJson.currentCardList` + `service.cards.list` 接口 |
| 发布入口 | `mtop.idle.pc.first.hand.idleitem.publish` |
| 编辑入口 | `mtop.idle.pc.first.hand.idleitem.edit` |
| 违禁词 | `mtop.taobao.idleitem.badwords.prepubcheck`（实测可用） |
| 发布前检查 | `mtop.idle.pc.idleitem.prepublish.check`（实测可用） |

**下一步**：抓一次真实发布请求，确认 `inputJson` 每个字段的实际取值格式（尤其 `imageInfos`、`itemSkuList`、`currentCardList`）。

---

## 六、实测捕获的真实请求（2026-09-28）

在页面里挂钩 `lib.mtop.request` 后点击发布，捕获到两个真实请求：

### 1. 发布前检查
```json
{
  "api": "mtop.idle.pc.idleitem.prepublish.check",
  "v": "1.0",
  "data": { "itemInfoJson": "{}" }
}
```

### 2. 服务卡片列表（★ 关键：含 AI 类目预测）
```json
{
  "api": "mtop.idle.pc.backend.publish.service.cards.list",
  "v": "1.0",
  "data": {
    "cpvList": "[{\"cardData\":{\"propertyId\":\"-10000\",\"propertyName\":\"分类\",
        \"valuesList\":[{
          \"catId\":\"50023914\",\"catName\":\"电子资料\",
          \"channelCat1Name\":\"笔记/资料/报纸/期刊\",
          \"channelCat2Name\":\"电子资料\",
          \"channelCatId\":\"202036301\",
          \"from\":\"newPublishChoice\",
          \"predictAlgoSourceFrom\":\"albef_tpp\",     ← AI 算法
          \"predictFrom\":\"text\",                    ← 从描述文本预测
          \"score\":0.10258279740810394,               ← 置信度
          \"trackParams\":{\"description\":\"API测试描述\"}  ← 用的输入
        }, ...]}}]"
  }
}
```

**发现：闲鱼有 AI 类目预测能力。** 我填入描述"API测试描述"后，闲鱼自动推荐了：
- 电子资料（score 0.103）
- DeepSeek服务（score 0.072）
- 软件/程序/网站开发（score 0.043）

算法标识 `albef_tpp`，从描述文本（`predictFrom: "text"`）预测类目。

### 对我们发布页的启示

我们发布时**类目是手填或默认**（`50023914`），而闲鱼自己会预测。
**改成调接口后，可以拿到闲鱼推荐的类目**，比手填准。

### 发布按钮状态
- 页面「发布」按钮 `disabled: true`（表单未填完整）
- 点击无效，所以没产生 publish 请求
- 需要**填完整表单**（标题+描述+图片）才能触发真实发布请求

### 下一步
填完整表单（标题、描述、图片）后点发布，捕获 `inputJson` 的完整内容。
