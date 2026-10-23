"""
闲鱼商品发布辅助与投诉补充操作。

从 `refund_service.py` 拆出。两类内容：

1. **发布辅助**（`alibaba.idle.seller.platform.item.publish.*`）：品牌 / 类目 / 型号
   级联数据。发布商品时选完类目要拿品牌与型号列表。
   注意：本项目已有发布链路（`product_publish` 等），这里的接口是**补充**，
   用于发布表单的级联选择，不替代已有发布实现。

2. **投诉补充**：撤销投诉申请、投诉退款页面数据。
"""
from __future__ import annotations

from typing import Any

from loguru import logger

from common.services.xianyu_seller_mtop import SellerApiError, SellerMtopClient

API_PUBLISH_BRANDS = "mtop.alibaba.idle.seller.platform.item.publish.brands"
API_PUBLISH_CATEGORIES = "mtop.alibaba.idle.seller.platform.item.publish.categories"
API_PUBLISH_MODELS = "mtop.alibaba.idle.seller.platform.item.publish.models"
API_COMPLAIN_REVOKE = "mtop.taobao.idle.cco.shop.complain.apply.revoke"
API_COMPLAIN_RETURN_MONEY = "mtop.taobao.idle.cco.shop.complain.return.money.page"


class PublishAuxService(SellerMtopClient):
    """发布辅助数据（品牌/类目/型号）与投诉补充操作。"""

    # ==================== 发布辅助（级联数据） ====================
    #
    # 实测响应形态（与多数接口不同，多一层嵌套）：
    #   categories: data.data.selectIdleCategories（三级类目树，含 childrenCategoryDOs）
    #   brands:     需要 channelCategoryId（实测缺该参数报 FAIL_SYS_BIZPARAM_MISSED）

    async def get_publish_categories(self, **params: Any) -> dict[str, Any]:
        """取发布可选类目（三级类目树）。"""
        res = await self.call_mtop(API_PUBLISH_CATEGORIES, dict(params))
        payload = (res.get("data") or {}).get("data") or {}
        categories = payload.get("selectIdleCategories") if isinstance(payload, dict) else payload
        return {"categories": categories or []}

    async def get_publish_brands(self, channel_category_id: str = "", **params: Any) -> dict[str, Any]:
        """取指定类目下的品牌列表。

        Args:
            channel_category_id: 渠道类目 id（必填，实测缺它报
                `FAIL_SYS_BIZPARAM_MISSED::缺少业务参数channelCategoryId`）
        """
        if not channel_category_id and not params.get("channelCategoryId"):
            raise SellerApiError("请提供渠道类目 id（channelCategoryId）")
        body = dict(params)
        if channel_category_id:
            body["channelCategoryId"] = channel_category_id
        res = await self.call_mtop(API_PUBLISH_BRANDS, body)
        return {"brands": (res.get("data") or {}).get("data") or []}

    async def get_publish_models(self, **params: Any) -> dict[str, Any]:
        """取指定品牌下的型号列表。"""
        res = await self.call_mtop(API_PUBLISH_MODELS, dict(params))
        return {"models": (res.get("data") or {}).get("data") or []}

    # ==================== 投诉补充 ====================

    async def revoke_complaint(self, complain_id: str) -> dict[str, Any]:
        """撤销投诉申请（卖家侧撤诉）。

        闲鱼返回 `data.success` 表示业务是否成功，故按它判断而非只看 `ret`。
        """
        if not complain_id:
            raise SellerApiError("缺少投诉单号")
        res = await self.call_mtop(
            API_COMPLAIN_REVOKE,
            {"complainId": complain_id},
            extra_params={"needLoginPC": "true"},
        )
        payload = res.get("data") or {}
        if payload.get("success") is False:
            raise SellerApiError(payload.get("msg") or "撤销投诉失败")
        logger.info(f"账号 {self.account_id} 投诉 {complain_id} 已撤销")
        return {"success": True, "data": payload}

    async def get_complaint_return_money_page(self, order_id: str) -> dict[str, Any]:
        """取投诉退款页面数据（赔付金额等，供发起赔付用）。"""
        if not order_id:
            raise SellerApiError("缺少订单号")
        res = await self.call_mtop(
            API_COMPLAIN_RETURN_MONEY,
            {"orderId": order_id},
            extra_params={"needLoginPC": "true"},
        )
        return {"page": res.get("data") or {}}
