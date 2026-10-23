# 闲管家 vs 我们：发布功能实现方式对比

**这份文档只回答一件事：发布（含库存、编辑）两边各是怎么实现的，我们缺什么。**

---

## 一、闲管家的发布实现方式

### 结论：**不是操作页面，是调云端 API**

闲管家的发布链路：

```
Vue 前端  →  自有云 API（sale.product.createProduct）
              ↓
         他们的服务器  →  闲鱼（用他们持有的店铺凭证）
```

**证据**（解包 `asar_chat/js/app.2c337561.js`）：

```js
// 权限键 → API 名映射表
sale_product_create: "sale.product.createProduct",
sale_product_edit:   "sale.product.editProduct",
sale_product_delete: "sale.product.deleteProduct",
sale_product_onlineOrOffline: "sale.product.pubOffProduct",
yx_idleYx_createProduct: "yx.idleYx.createProduct",
yx_idleYx_editProductInfo: "yx.idleYx.editProduct",
yx_idleYx_addStock: "yx.idleYx.addStock",
yx_idleYx_deleteStock: "yx.idleYx.deleteStock",
yx_idleYx_export: "yx.idleYx.exportStock",
```

实际 HTTP 调用封装（同文件）：
```js
B2)("/v1/bucket/upload/presign
B2)("/v1/im/auto/reply/save
...
// B2 = POST 到 api.goofish.pro，encrypt:1（AES 加密）
```

### 他们的发布相关 API 全清单（248 个 API 中的一部分）

| API | 作用 |
| --- | --- |
| `sale.product.createProduct` | **发布商品** |
| `sale.product.editProduct` | **编辑商品** |
| `sale.product.pubOffProduct` | 上架/下架 |
| `sale.product.deleteProduct` | 删除 |
| `sale.product.page` / `manage` | 列表 |
| `sale.product.syncProduct` | 同步 |
| **`sale.product.deleteStock`** | **库存删除** |
| **`sale.product.restoreStock`** | **库存恢复** |
| `sale.product.exportProduct` | 导出 |
| `sale.product.batchEditPriceAddress` | 批量改价+改地址 |
| `sale.product.copyProduct` | **复制商品** |
| `sale.product.copyLink` | 复制链接 |
| `sale.product.cancelRecharge` | 取消直充 |
| `yx.idleYx.createProduct` | 发布（另一通道） |
| **`yx.idleYx.addStock`** | **加库存** |
| **`yx.idleYx.deleteStock`** | **减库存** |
| **`yx.idleYx.exportStock`** | **导出库存** |
| `yx.idleYx.editProduct` | 编辑 |

**关键**：库存是**独立 API**（`addStock`/`deleteStock`/`restoreStock`/`exportStock`），不是发布时的一个字段。他们有完整的库存管理体系。

---

## 二、我们的发布实现方式

### 结论：**CDP 操作闲鱼发布页面**

我们的链路：

```
前端表单  →  Electron bridge  →  CDP 打开闲鱼发布页  →  用 JS 填写表单  →  点发布
```

**证据**（`electron/main.cjs`）：

```js
const ACCOUNT_CONTEXT_IM_URL = 'https://seller.goofish.com/...'
// 打开发布页
await browserWindow.loadURL('https://www.goofish.com/publish')
// 用 JS 填写字段
const FILL_ACCOUNT_CONTEXT_PUBLISH_FIELDS = `({ description, price, originalPrice, stock, postage }) => {
  ...
  const stockInput = byLabel(['库存']) || document.querySelector('input[placeholder="1"]')
  if (!setValue(stockInput, String(stock))) missing.push('库存')
`
```

### 我们发布表单的实际字段（`ProductPublish.tsx`）

| 字段 | 有/无 |
| --- | --- |
| 发布账号 | ✅ |
| 商品标题 | ✅ |
| 商品描述 | ✅ |
| 售价 | ✅ |
| 原价 | ✅ |
| 商品分类 | ✅ |
| 品牌 | ✅ |
| 新旧程度 | ✅ |
| 发货方式 | ✅ |
| 邮费 | ✅ |
| 宝贝所在地 | ✅ |
| **库存** | ❌ **表单里没有** |
| **商品编辑** | ❌ **发布页没有编辑入口** |
| **SKU 规格** | 🟡 素材库里有，发布表单没有 |

**这就是你说的问题**：发布时表单上没有库存字段，也没有编辑功能。

---

## 三、两边的根本差异

| 维度 | 闲管家 | 我们 |
| --- | --- | --- |
| 发布方式 | **调自有云 API** | **CDP 操作闲鱼页面** |
| 库存 | **独立 API**（addStock/deleteStock/restoreStock/exportStock） | 发布时填一个 input |
| 编辑 | `sale.product.editProduct` API | 靠 CDP 回填编辑页 |
| 复制商品 | `sale.product.copyProduct` API | 我们已有（复制到素材库） |
| 批量改价改地址 | `batchEditPriceAddress` API | 部分 |
| 依赖 | 他们服务器 + 店铺凭证 | 闲鱼页面结构（改版就失效） |

### 为什么他们功能更全

**他们走 API，加功能就是加一个接口调用。** 我们走页面操作，每加一个功能都要：
1. 打开对应页面
2. 逆向页面结构
3. 写 JS 填表/点击
4. 处理页面改版

**库存就是典型例子**：他们库存是独立 API，能单独加减、导出、恢复；我们只能在发布时往 input 里塞一个数。

---

## 四、我们缺什么（发布相关）

| 功能 | 闲管家 | 我们 | 说明 |
| --- | --- | --- | --- |
| 发布商品 | ✅ API | ✅ 页面 | 我们能用 |
| **发布时填库存** | ✅ | ❌ | **表单缺字段** |
| **编辑已发布商品** | ✅ API | 🟡 | 商品管理页有，发布页没有 |
| **独立库存管理** | ✅ addStock/deleteStock/restoreStock/exportStock | ❌ | **完全没有** |
| **复制商品** | ✅ API | ✅ | 我们有（复制到素材库） |
| **定时发布** | ✅ | ✅ | 都有 |
| **批量改价+改地址** | ✅ | 🟡 | 有批量改价 |
| 上下架 | ✅ API | 🟡 | 有下架 |
| 导出商品 | ✅ API | ❌ | |

---

## 五、建议

**短期（补齐表单，最快见效）**
1. 发布表单加**库存字段**（前端 + 传给 Electron 填页面）
2. 发布页加**编辑入口**（复用已有的 `update_product` 能力）

**中期（学他们的方式）**
3. 我们已经有 CDP 通道和账号窗口，可以**在页面里直接调闲鱼自己的 API**（类似他们的做法），而不是模拟填表：
   ```js
   // 在账号窗口里执行
   Runtime.evaluate("window.lib.mtop.request({api: 'mtop.idle...'})")
   ```
   这样能拿到页面已登录态，又不用逆向页面结构。

**关于库存的架构问题**
他们的库存是独立体系（加/减/恢复/导出）。我们现在只在发布时填一个数字，**发布后无法管理库存**。如果要追平，需要：
- 商品表加库存字段
- 加库存增减接口
- 商品列表显示/编辑库存
