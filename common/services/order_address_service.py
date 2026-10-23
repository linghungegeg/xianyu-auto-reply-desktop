"""
闲鱼订单地址相关操作：收货地址修改审核 + 退货地址库 + 发货地设置。

从 `refund_service.py` 拆出——售后功能增多后单文件过长（原文件已 977 行），
按领域分模块更易维护。mtop 调用与令牌重试逻辑在 `SellerMtopClient` 基类。

## 两套地址概念，别混淆

- **收货地址修改**（`idle.merchant.order.address.modify.*`）：买家下单后申请改收货地址，
  卖家同意/拒绝。参数是 `{bizOrderId, deliverId}`。
- **退货地址库**（`alibaba.idle.seller.platform.merchant.delivery.address.*`）：
  卖家自己的退货地址簿（同意退货退款时选它）。参数是 `{contactId}`。
  注意这批接口的响应是 `data.data` 两层嵌套，且 `code/msg` 表示业务结果。
- **发货地设置**（`...merchant.delivery.place.*`）：卖家默认发货地。
  实测该账号访问返回 `FAIL_BIZ_IDLE_USER_UNAUTHORIZED::无权限访问`——
  可能需要额外权限，实现保留但错误原样透传。
"""
from __future__ import annotations

from typing import Any

from loguru import logger

from common.services.xianyu_seller_mtop import SellerApiError, SellerMtopClient

# ---- 收货地址修改（买家申请） ----
API_ADDR_MODIFY_INFO = "mtop.idle.merchant.order.get.modify.address.info"
API_ADDR_MODIFY_AGREE = "mtop.idle.merchant.order.address.modify.agree"
API_ADDR_MODIFY_REFUSE = "mtop.idle.merchant.order.address.modify.refuse"
API_PRIVACY_ADDRESS = "mtop.idle.trade.order.detail.privacy.address"

# ---- 退货地址库（卖家自己的地址簿） ----
API_RETURN_ADDR_LIST = "mtop.alibaba.idle.seller.platform.merchant.delivery.address.list.query"
API_RETURN_ADDR_DETAIL = "mtop.alibaba.idle.seller.platform.merchant.delivery.address.detail.query"
API_RETURN_ADDR_ADD = "mtop.alibaba.idle.seller.platform.merchant.delivery.address.add"
API_RETURN_ADDR_UPDATE = "mtop.alibaba.idle.seller.platform.merchant.delivery.address.update"
API_RETURN_ADDR_DELETE = "mtop.alibaba.idle.seller.platform.merchant.delivery.address.delete"
API_RETURN_ADDR_SET_DEFAULT = "mtop.alibaba.idle.seller.platform.merchant.delivery.address.set.default"

# ---- 发货地 ----
API_DELIVERY_PLACE_DETAIL = "mtop.alibaba.idle.seller.platform.merchant.delivery.place.detail.query"
API_DELIVERY_PLACE_SET = "mtop.alibaba.idle.seller.platform.merchant.delivery.place.info.set"


class OrderAddressService(SellerMtopClient):
    """订单地址相关（收货地址修改审核 / 退货地址库 / 发货地）。"""

    # ==================== 收货地址修改（买家申请） ====================

    async def get_address_modify_info(self, biz_order_id: str) -> dict[str, Any]:
        """查买家是否申请了修改收货地址。

        返回 `modifyStatus`（`WAITING` 表示待处理）、改前/改后地址、`modifyDeliverId`
        （同意/拒绝时要回传的 deliverId）。
        """
        if not biz_order_id:
            raise SellerApiError("缺少订单号")
        res = await self.call_mtop(API_ADDR_MODIFY_INFO, {"bizOrderId": biz_order_id})
        module = (res.get("data") or {}).get("module") or {}
        return {
            "modify_status": module.get("modifyStatus") or "",
            "modify_address": module.get("modifyAddressInfoVO") or {},
            "current_address": module.get("nowAddressInfoVO") or {},
            # 同意/拒绝接口要用的 deliverId
            "modify_deliver_id": module.get("modifyDeliverId") or "",
        }

    async def agree_address_modify(self, biz_order_id: str, deliver_id: str) -> dict[str, Any]:
        """同意买家修改收货地址。"""
        return await self._decide_address_modify(API_ADDR_MODIFY_AGREE, biz_order_id, deliver_id, "同意")

    async def refuse_address_modify(self, biz_order_id: str, deliver_id: str) -> dict[str, Any]:
        """拒绝买家修改收货地址。"""
        return await self._decide_address_modify(API_ADDR_MODIFY_REFUSE, biz_order_id, deliver_id, "拒绝")

    async def _decide_address_modify(
        self, api: str, biz_order_id: str, deliver_id: str, action: str
    ) -> dict[str, Any]:
        if not biz_order_id:
            raise SellerApiError("缺少订单号")
        if not deliver_id:
            raise SellerApiError(
                f"{action}修改地址需要 deliverId，请先调 get_address_modify_info 获取"
            )
        res = await self.call_mtop(
            api, {"bizOrderId": biz_order_id, "deliverId": deliver_id}
        )
        logger.info(f"账号 {self.account_id} 订单 {biz_order_id} 已{action}修改地址")
        return {"success": True, "data": res.get("data") or {}}

    async def get_privacy_address(
        self, biz_order_id: str, page_source: str = "order_list"
    ) -> dict[str, Any]:
        """取订单的隐私收货地址（脱敏展示用）。"""
        if not biz_order_id:
            raise SellerApiError("缺少订单号")
        res = await self.call_mtop(
            API_PRIVACY_ADDRESS,
            {"bizOrderId": biz_order_id, "pageSource": page_source},
            value_type="string",
            extra_params={"needLoginPC": "true"},
        )
        return {"address": (res.get("data") or {}).get("data") or {}}

    # ==================== 退货地址库（卖家自己的地址簿） ====================

    @staticmethod
    def _parse_address_response(res: dict[str, Any]) -> Any:
        """退货地址这批接口的响应是 `data.data` 两层，且用 `code/msg` 表示业务结果。

        实测查询成功但无数据时返回 `{"code": "success", "msg": "成功", "data": null}`，
        所以不能只看 `ret`（它始终是 SUCCESS），要按 `code` 判断业务成败。
        """
        payload = res.get("data") or {}
        code = str(payload.get("code") or "").lower()
        if code and code != "success":
            raise SellerApiError(payload.get("msg") or "操作失败")
        return payload.get("data")

    async def list_return_addresses(self) -> dict[str, Any]:
        """取退货地址列表。

        实测该账号无配置时返回 `code=success, data=null`——属正常空结果。
        """
        res = await self.call_mtop(API_RETURN_ADDR_LIST, {})
        addresses = self._parse_address_response(res)
        return {"addresses": addresses if isinstance(addresses, list) else []}

    async def get_return_address(self, contact_id: str) -> dict[str, Any]:
        """取单个退货地址详情。"""
        if not contact_id:
            raise SellerApiError("缺少地址 id")
        res = await self.call_mtop(API_RETURN_ADDR_DETAIL, {"contactId": contact_id})
        return {"address": self._parse_address_response(res) or {}}

    async def add_return_address(self, address: dict[str, Any]) -> dict[str, Any]:
        """新增退货地址。

        Args:
            address: 地址字段（contactName / mobilePhone / provinceName /
                cityName / districtName / detailAddress 等，与闲鱼页面一致）
        """
        if not address:
            raise SellerApiError("请填写地址信息")
        res = await self.call_mtop(API_RETURN_ADDR_ADD, address)
        logger.info(f"账号 {self.account_id} 退货地址已新增")
        return {"success": True, "data": self._parse_address_response(res)}

    async def update_return_address(self, address: dict[str, Any]) -> dict[str, Any]:
        """更新退货地址（需带 contactId）。"""
        if not address.get("contactId"):
            raise SellerApiError("缺少地址 id")
        res = await self.call_mtop(API_RETURN_ADDR_UPDATE, address)
        logger.info(f"账号 {self.account_id} 退货地址已更新")
        return {"success": True, "data": self._parse_address_response(res)}

    async def delete_return_address(self, contact_id: str) -> dict[str, Any]:
        """删除退货地址。"""
        if not contact_id:
            raise SellerApiError("缺少地址 id")
        res = await self.call_mtop(API_RETURN_ADDR_DELETE, {"contactId": contact_id})
        logger.info(f"账号 {self.account_id} 退货地址已删除")
        return {"success": True, "data": self._parse_address_response(res)}

    async def set_default_return_address(self, contact_id: str) -> dict[str, Any]:
        """设为默认退货地址。"""
        if not contact_id:
            raise SellerApiError("缺少地址 id")
        res = await self.call_mtop(API_RETURN_ADDR_SET_DEFAULT, {"contactId": contact_id})
        logger.info(f"账号 {self.account_id} 默认退货地址已设置")
        return {"success": True, "data": self._parse_address_response(res)}

    # ==================== 发货地 ====================

    async def get_delivery_place(self) -> dict[str, Any]:
        """取默认发货地。

        实测该账号返回 `FAIL_BIZ_IDLE_USER_UNAUTHORIZED::无权限访问`——
        可能需要特定权限，错误原样抛出由上层提示。
        """
        res = await self.call_mtop(API_DELIVERY_PLACE_DETAIL, {})
        return {"place": (res.get("data") or {}).get("data") or {}}

    async def set_delivery_place(self, place: dict[str, Any]) -> dict[str, Any]:
        """设置发货地。"""
        if not place:
            raise SellerApiError("请填写发货地信息")
        res = await self.call_mtop(API_DELIVERY_PLACE_SET, place)
        logger.info(f"账号 {self.account_id} 发货地已设置")
        return {"success": True, "data": res.get("data") or {}}
