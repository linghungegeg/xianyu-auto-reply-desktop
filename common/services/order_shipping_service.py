"""
闲鱼订单发货与物流操作：线下发货、Excel 批量发货、物流轨迹、退款时间线、赔付转账。

从 `refund_service.py` 拆出，按领域分模块。

## 与本项目已有能力的关系（避免重复实现）

- **无物流发货**：闲鱼页面用 `mtop.taobao.idle.logistics.merchant.consign.dummy`
  （复数 + merchant），我们已用 `mtop.taobao.idle.logistic.consign.dummy`
  （单数 logistic，见 `websocket/app/services/shipping/confirm_service.py`）实现且可用，
  因此这里**不再重复实现**，只补缺失的线下发货与批量发货。
- **物流轨迹**：`cainiao.ld.detail...rescode.get.xy`，按 `tradeId` 或 `mailNo` 查。
- **赔付转账**：`biz.jfzz.transfer` 生成支付单，再 `order.dopay` 拉起支付宝。
  这是投诉赔付的支付链路（不是内部接口）。
"""
from __future__ import annotations

import json
from typing import Any

from loguru import logger

from common.services.xianyu_seller_mtop import SellerApiError, SellerMtopClient

API_CONSIGN_OFFLINE = "mtop.taobao.idle.logistics.merchant.consign.offline"
API_CONSIGN_EXCEL_OFFLINE = "mtop.taobao.idle.logistics.merchant.excel.consign.offline"
API_LOGISTICS_TRACK = "mtop.cainiao.ld.detail.tradeid.ordercode.mailno.rescode.get.xy"
API_REFUND_SERVICE_RECORD = "mtop.taobao.idle.merchant.refund.service.record"
API_ORDER_FULL_INFO = "mtop.taobao.idle.trade.merchant.full.info"
API_UNCONSIGN_DETAIL = "mtop.taobao.idle.merchant.unconsign.detail"
API_COMPLAIN_TRANSFER = "mtop.taobao.idle.merchant.biz.jfzz.transfer"
API_ORDER_DO_PAY = "mtop.order.dopay"
API_ORDER_COUNT = "mtop.taobao.idle.merchant.order.count"
API_CLOSE_REASON = "mtop.taobao.idle.trade.merchant.order.close.reason.get"


class OrderShippingService(SellerMtopClient):
    """发货 / 物流 / 退款时间线 / 赔付转账。"""

    # ==================== 发货 ====================

    async def consign_offline(
        self,
        order_infos: Any,
        mail_no: str,
        cp_code: str,
        address_id: str | int | None = None,
    ) -> dict[str, Any]:
        """线下发货（填快递单号发货）。

        Args:
            order_infos: 订单信息。闲鱼前端把列表 **JSON 字符串化**后提交，
                这里同样处理（传 list/dict 会自动序列化）。
            mail_no: 快递单号
            cp_code: 物流公司编码（可用 `RefundService.guess_courier` 按单号反查）
            address_id: 发货地址 id（闲鱼页面会带，可空）
        """
        if not mail_no:
            raise SellerApiError("请填写快递单号")
        if not cp_code:
            raise SellerApiError("请提供物流公司编码（可用单号反查）")

        payload = order_infos if isinstance(order_infos, str) else json.dumps(
            order_infos, ensure_ascii=False
        )
        data: dict[str, Any] = {
            "orderInfos": payload,
            "mailNo": mail_no,
            "cpCode": cp_code,
        }
        if address_id not in (None, ""):
            data["addressId"] = int(address_id)

        res = await self.call_mtop(API_CONSIGN_OFFLINE, data)
        # 该接口按 module.totalNum/successNum 报逐单结果
        module = (res.get("data") or {}).get("module") or {}
        if module and int(module.get("successNum") or 0) == 0:
            raise SellerApiError("线下发货失败：订单状态不匹配或单号无效")
        logger.info(f"账号 {self.account_id} 线下发货已提交，单号 {mail_no}")
        return {"success": True, "mail_no": mail_no, "module": module}

    async def consign_excel_offline(self, file_key: str) -> dict[str, Any]:
        """Excel 批量发货。

        闲鱼异步处理，提交后返回任务标识，进度在「消息」里查看。

        Args:
            file_key: 已上传到闲鱼的 Excel 文件 key（走图片/文件上传接口取得）
        """
        if not file_key:
            raise SellerApiError("请先上传 Excel 文件")
        res = await self.call_mtop(API_CONSIGN_EXCEL_OFFLINE, {"fileKey": file_key})
        logger.info(f"账号 {self.account_id} Excel 批量发货已提交")
        return {"success": True, "data": res.get("data") or {}}

    # ==================== 物流与时间线 ====================

    async def query_logistics(
        self, trade_id: str = "", mail_no: str = ""
    ) -> dict[str, Any]:
        """查物流轨迹（传订单号或快递单号任一）。"""
        if not trade_id and not mail_no:
            raise SellerApiError("请提供订单号或快递单号")
        data = {"tradeId": trade_id} if trade_id else {"mailNo": mail_no}
        res = await self.call_mtop(API_LOGISTICS_TRACK, data)
        return {"track": (res.get("data") or {}).get("data") or {}}

    async def get_refund_timeline(self, order_id: str) -> dict[str, Any]:
        """取退款时间线（退款记录 + 退运费记录）。"""
        if not order_id:
            raise SellerApiError("缺少订单号")
        res = await self.call_mtop(API_REFUND_SERVICE_RECORD, {"orderId": order_id})
        payload = (res.get("data") or {}).get("data") or {}
        return {
            "refund_records": payload.get("refundRecordList") or [],
            "postage_refund_records": payload.get("postageRefundRecordList") or [],
        }

    async def get_order_full_info(self, tid: str) -> dict[str, Any]:
        """取订单完整信息（闲鱼订单详情接口，字段比列表全）。"""
        if not tid:
            raise SellerApiError("缺少订单号")
        res = await self.call_mtop(API_ORDER_FULL_INFO, {"tid": tid}, value_type="string")
        return {"order": (res.get("data") or {}).get("module") or {}}

    async def get_unconsign_detail(self, order_id: str) -> dict[str, Any]:
        """取未发货订单详情。"""
        if not order_id:
            raise SellerApiError("缺少订单号")
        res = await self.call_mtop(API_UNCONSIGN_DETAIL, {"orderId": order_id})
        return {"detail": (res.get("data") or {}).get("module") or {}}

    # ==================== 赔付转账 ====================

    async def create_complain_transfer(
        self,
        payee: str,
        complain_amount: Any,
        complain_id: str,
    ) -> dict[str, Any]:
        """为投诉创建赔付转账单，返回可支付的业务单号。

        之后需调 `pay_order()` 拉起支付宝完成支付。

        Args:
            payee: 收款方（买家账号）
            complain_amount: 赔付金额
            complain_id: 投诉单号（闲鱼页面把 orderId 传在这里）
        """
        if not payee:
            raise SellerApiError("缺少收款方")
        if complain_id in (None, ""):
            raise SellerApiError("缺少投诉单号")

        res = await self.call_mtop(
            API_COMPLAIN_TRANSFER,
            {"payee": payee, "complainAmount": complain_amount, "complainId": complain_id},
        )
        module = (res.get("data") or {}).get("module") or {}
        biz_order_id = module.get("bizOrderId") or ""
        logger.info(
            f"账号 {self.account_id} 投诉 {complain_id} 赔付转账单已创建，"
            f"业务单号 {biz_order_id}"
        )
        return {"success": True, "biz_order_id": biz_order_id, "module": module}

    async def pay_order(self, order_id: str) -> dict[str, Any]:
        """对已创建的支付单发起支付，返回支付宝跳转地址（需买家/卖家在支付宝完成）。"""
        if not order_id:
            raise SellerApiError("缺少支付单号")
        res = await self.call_mtop(
            API_ORDER_DO_PAY,
            {"orderId": order_id, "code": "pay"},
            extra_params={"needLoginPC": "true", "ttid": "1@tbwang_mac_1.0.0#pc"},
        )
        data = res.get("data") or {}
        return {
            "success": True,
            "alipay_url": data.get("alipayUrl") or "",
            "data": data,
        }


    # ==================== 辅助查询 ====================

    async def get_order_count(self, query_type: str = "REFUND") -> dict[str, Any]:
        """取订单计数（如待处理退款数）。

        Args:
            query_type: 计数类型，闲鱼页面用 `REFUND`
        """
        res = await self.call_mtop(API_ORDER_COUNT, {"queryType": query_type})
        return {"count": (res.get("data") or {}).get("data") or {}}

    async def get_close_reasons(self, biz_order_id: str) -> dict[str, Any]:
        """取关闭订单的原因选项（关闭订单前选原因用）。"""
        if not biz_order_id:
            raise SellerApiError("缺少订单号")
        res = await self.call_mtop(API_CLOSE_REASON, {"bizOrderId": biz_order_id})
        module = (res.get("data") or {}).get("module") or {}
        return {"reasons": module.get("closeReasonList") or []}
