"""
闲鱼售后（退款）服务

功能：
1. 退款详情查询（含服务端下发的可执行操作按钮）
2. 同意退款 / 拒绝退款
3. 拒绝原因选项查询

接口来源：从闲鱼卖家后台交易模块 bundle 挖出（公开 CDN，见
`.docs/AFTER_SALES_API_INVENTORY.md`）：
    https://g.alicdn.com/idle-pc/idle-seller-trade/0.0.26/js/main.js

## 重要：同意退款需要支付宝验证令牌

`refund.agree.refund` 的参数是 `{refundId, authToken}`，其中 `authToken`
**不是**退款接口返回的，而要先调 `mtop.idle.alipay.verify.url.query`
（参数 `bizId` + `scene='REFUND_PC'`）走支付宝实名验证拿到。

因此本服务把「同意退款」拆成两步：
- `prepare_agree_refund()` 取验证 URL（前端跳转/展示给卖家完成验证）
- `agree_refund(refund_id, auth_token)` 携带验证令牌提交

拒绝退款不需要 authToken，但需要拒绝原因 id（先从 `refund.refuse.render` 取）。
"""
from __future__ import annotations

import json
import re
from typing import Any

from loguru import logger

from common.services.xianyu_seller_mtop import (
    SellerApiError,
    SellerMtopClient,
)

API_REFUND_DETAIL = "mtop.taobao.idle.merchant.refund.detail"
API_REFUND_AGREE = "mtop.taobao.idle.merchant.refund.agree.refund"
API_REFUND_REFUSE = "mtop.taobao.idle.merchant.refund.refuse"
API_REFUND_REFUSE_RENDER = "mtop.taobao.idle.merchant.refund.refuse.render"
API_ALIPAY_VERIFY_URL = "mtop.idle.alipay.verify.url.query"
API_CONSIGN_PAGE_RENDER = "mtop.taobao.idle.logistics.merchant.consign.page.render"
API_CONSIGN_RESEND = "mtop.taobao.idle.logistics.merchant.consign.resend"
API_GUESS_MAILNO = "mtop.taobao.idle.logistics.guess.mailno"
API_ADD_MEMO = "mtop.taobao.idle.merchant.add.memo"
API_COMPLAIN_LIST = "mtop.taobao.idle.cco.shop.complain.list"
API_COMPLAIN_DETAIL = "mtop.taobao.idle.cco.shop.complain.detail"
API_COMPLAIN_SUBMIT_PROOF = "mtop.taobao.idle.cco.shop.complain.submit.proof"
API_COMPLAIN_SUBMIT_ACTIVE_PROOF = "mtop.taobao.idle.cco.shop.complain.submit.active.proof"
API_COMPLAIN_SUBMIT_PASSIVE_PROOF = "mtop.taobao.idle.cco.shop.complain.submit.passive.proof"
API_COMPLAIN_REFUSE = "mtop.taobao.idle.cco.shop.complain.refuse"

# ---- 订单改价 ----
API_ADJUST_PRICE_RENDER = "mtop.taobao.idle.trade.merchant.adjust.price.render"
API_ADJUST_PRICE_SUBMIT = "mtop.taobao.idle.trade.merchant.user.adjust.price"

# ---- 延长 / 提醒收货 ----
API_BATCH_DELAY_CONFIRM = "mtop.taobao.idle.trade.merchant.batch.delay.confirm"
API_BATCH_REMIND_CONFIRM = "mtop.taobao.idle.trade.merchant.batch.remind.confirm"

# ---- 赔付 ----
API_COMPENSATE_DETAIL = "mtop.taobao.idle.merchant.compensate.service.detail.query"
API_COMPENSATE_PAY = "mtop.taobao.idle.merchant.compensate.service.pay"
API_COMPENSATE_REFUSE = "mtop.taobao.idle.merchant.compensate.service.refuse"
API_COMPENSATE_REFUSE_RENDER = "mtop.taobao.idle.merchant.compensate.service.refuse.render"

# ---- 小法庭 / 纠纷 ----
API_DISPUTE_CREATE_PAGE = "mtop.taobao.idle.merchant.dispute.create.page"
API_DISPUTE_CREATE = "mtop.taobao.idle.merchant.dispute.create"
API_DISPUTE_CONVERSATION = "mtop.taobao.idle.shop.dispute.message.get.conversation"
API_DISPUTE_MESSAGE_SEND = "mtop.taobao.idle.shop.dispute.message.send"
API_DISPUTE_MESSAGE_HISTORY = "mtop.taobao.idle.shop.dispute.message.query.history"
API_DISPUTE_MESSAGE_UNREAD = "mtop.taobao.idle.shop.dispute.message.query.unread.list"
API_DISPUTE_MESSAGE_MARK_READ = "mtop.taobao.idle.shop.dispute.message.mark.read"

# ---- 退运费 ----
API_POSTAGE_REFUND_DETAIL = "mtop.taobao.idle.merchant.postage.refund.detail.query"
API_POSTAGE_REFUND_PAY = "mtop.taobao.idle.merchant.postage.refund.pay"
API_POSTAGE_REFUND_REFUSE = "mtop.taobao.idle.merchant.postage.refund.refuse"
API_POSTAGE_REFUND_REFUSE_REASON = "mtop.taobao.idle.merchant.postage.refund.refuse.reason.query"

# 延长收货的可选天数（与闲鱼页面一致）
DELAY_DAYS_OPTIONS = (3, 5, 7, 10)
# 改价/退运费金额单位为「分」，闲鱼要求以字符串提交
CENTS_PER_YUAN = 100

# 闲鱼对订单备注的字符限制（从前端校验逻辑提取）：只允许中文、字母、数字、
# 空白与常见中英文标点，emoji 与其它特殊符号会被拒绝。
MEMO_ALLOWED_RE = re.compile(
    "^[\\u4e00-\\u9fa5a-zA-Z0-9\\s，。！？；：“”‘’（）【】《》、—.,:!?;'\"()\\[\\]<>/-]+$"
)
MEMO_MAX_LENGTH = 200

REQUEST_TIMEOUT = 25
MAX_TOKEN_RETRY = 1

REFERER = "https://seller.goofish.com/?site=COMMONPRO"




# 兼容旧引用：错误类型与调用方法名保持不变
RefundApiError = SellerApiError


class RefundService(SellerMtopClient):
    """闲鱼售后操作（退款 / 改单号 / 备注 / 投诉 / 赔付 / 小法庭 / 退运费）。

    mtop 调用与令牌重试逻辑在 `SellerMtopClient` 基类里。
    """


    # ==================== 退款详情 ====================

    async def get_refund_detail(self, order_id: str, refund_id: str) -> dict[str, Any]:
        """获取退款详情。

        响应是「渲染块」结构（`components` 数组，每块带 `render` 类型），
        与闲鱼后台页面一致。这里额外抽出对业务有用的字段，避免上层再解析。

        Returns:
            {
              refund_id, order_id, item_id, refund_status,
              components: [...],            # 原始渲染块，供前端按 render 类型展示
              actions: [{code, name, ...}], # 服务端下发的可执行操作
              basic: {...},                 # basicRefundInfo 块（金额/原因/状态）
              status_nodes: [...],          # 状态节点（申请→处理→结束）
            }
        """
        res = await self.call_mtop(
            API_REFUND_DETAIL, {"orderId": order_id, "refundId": refund_id}
        )
        payload = (res.get("data") or {}).get("data") or {}
        components = payload.get("components") or []

        def block(render: str) -> dict[str, Any]:
            for entry in components:
                if entry.get("render") == render:
                    data = entry.get("data")
                    return data if isinstance(data, dict) else {}
            return {}

        basic = block("basicRefundInfo")
        status_nodes = (block("nodeStatusInfo").get("nodeStatusList")) or []

        # bottomBar 是服务端下发的操作按钮：只在当前状态允许的操作才会出现，
        # 所以我们不自己判断「能否同意退款」，直接展示服务端给的按钮。
        actions = []
        for entry in components:
            if entry.get("render") != "bottomBar":
                continue
            for button in entry.get("data") or []:
                if not isinstance(button, dict):
                    continue
                click_event = button.get("clickEvent") or {}
                actions.append(
                    {
                        "code": button.get("code"),
                        "name": button.get("name"),
                        "click_event_type": click_event.get("type"),
                        "click_event_data": click_event.get("data") or {},
                    }
                )

        return {
            "refund_id": payload.get("refundId") or refund_id,
            "order_id": payload.get("orderId") or order_id,
            "item_id": payload.get("itemId") or "",
            "refund_status": payload.get("refundStatus") or "",
            "components": components,
            "actions": actions,
            "basic": basic,
            "status_nodes": status_nodes,
        }

    # ==================== 同意退款（两步） ====================

    async def prepare_agree_refund(self, refund_id: str) -> dict[str, Any]:
        """取同意退款所需的支付宝验证信息。

        闲鱼要求卖家先完成支付宝实名验证，验证通过后回传 token 才能提交同意。
        返回 `verify_url`（需卖家打开完成验证）与 `token`（验证通过后由
        `verify_token` 或回调提供）。

        Returns:
            { verify_url, token, module }
        """
        res = await self.call_mtop(
            API_ALIPAY_VERIFY_URL,
            {
                "bizId": refund_id,
                "scene": "REFUND_PC",
                "callBackUrl": f"{REFERER}#/seller-trade/refund-manage",
            },
        )
        module = (res.get("data") or {}).get("module") or {}
        return {
            "verify_url": module.get("verifyUrl") or "",
            "token": module.get("token") or "",
            "module": module,
        }

    async def agree_refund(self, refund_id: str, auth_token: str) -> dict[str, Any]:
        """同意退款（需先通过 prepare_agree_refund 拿到 auth_token）。

        这是不可逆的资金操作，调用方必须已获得用户明确确认。
        """
        if not refund_id:
            raise RefundApiError("缺少 refundId")
        if not auth_token:
            raise RefundApiError(
                "缺少支付宝验证令牌（authToken）。同意退款前需先完成支付宝实名验证，"
                "请调用 prepare_agree_refund 获取验证链接。"
            )
        res = await self.call_mtop(
            API_REFUND_AGREE, {"refundId": refund_id, "authToken": auth_token}
        )
        logger.info(f"账号 {self.account_id} 退款 {refund_id} 已同意")
        return {"success": True, "data": res.get("data") or {}}

    # ==================== 服务端下发的操作按钮（通用执行器） ====================
    #
    # 闲鱼的退款/投诉等页面是「服务端驱动」的：详情响应里的 bottomBar 给出当前
    # 允许的操作，每个按钮带 `clickEvent.data.mtop`，内含 `apiName` / `apiVersion`
    # / `params`。页面点按钮时用这套参数提交，需要选退货地址的按钮（如
    # `agreeRefundGoodsApply` 同意退货退款）再额外补 `addressId` + `addressType`。
    #
    # 见闲鱼页面代码：
    #   hO({api: W.apiName, v: W.apiVersion,
    #       data: {addressId: j, addressType: A, ...W.params}})
    #
    # 这里实现同样的机制——比硬编码「同意退款传什么」更可靠，因为参数由闲鱼
    # 自己给出，平台调整时无需改我们的代码。

    async def execute_action(
        self,
        action: dict[str, Any],
        address_id: str | int | None = None,
        address_type: str = "",
        extra_params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """执行服务端下发的操作按钮。

        Args:
            action: 来自 `get_refund_detail()` 返回的 `actions` 中的一项
                （需含 `click_event_data.mtop`）
            address_id: 退货地址 id（同意退货退款等需要选地址的操作才传）
            address_type: 地址类型（与 address_id 配套）
            extra_params: 额外业务参数（少数按钮需要）

        Returns:
            `{success, api, data}`
        """
        click_data = action.get("click_event_data") or {}
        mtop = click_data.get("mtop") or {}
        api_name = mtop.get("apiName") or ""
        if not api_name:
            raise RefundApiError(
                f"该操作（{action.get('name') or action.get('code')}）不是接口类操作，"
                "无法通过接口执行，请在闲鱼端处理"
            )

        data: dict[str, Any] = dict(mtop.get("params") or {})
        if extra_params:
            data.update(extra_params)
        if address_id not in (None, ""):
            # 闲鱼页面用 Number() 转换后提交
            try:
                data["addressId"] = int(address_id)
            except (TypeError, ValueError):
                data["addressId"] = address_id
            if address_type:
                data["addressType"] = address_type

        api_version = str(mtop.get("apiVersion") or "1.0")
        res = await self.call_mtop(
            api_name, data, extra_params={"v": api_version} if api_version != "1.0" else None
        )
        logger.info(
            f"账号 {self.account_id} 已执行操作 {action.get('code')}（{api_name}）"
        )
        return {
            "success": True,
            "api": api_name,
            "data": res.get("data") or {},
        }

    async def agree_refund_with_address(
        self,
        refund_id: str,
        auth_token: str,
        address_id: str | int,
        address_type: str = "",
    ) -> dict[str, Any]:
        """同意退款并指定退货地址（用于「退货退款」场景）。

        与 `agree_refund` 的区别：闲鱼对需要退货的退款单会要求选退货地址，
        提交时要带上 `addressId`（+ `addressType`）。地址来自退货地址库
        （`OrderAddressService.list_return_addresses`）。

        实测：`refund.agree.refund` 对「仅退款」单只接受 `{refundId, authToken}`；
        退货地址是「退货退款」场景的补充参数，多传不影响仅退款单的语义。
        """
        if not refund_id:
            raise RefundApiError("缺少 refundId")
        if not auth_token:
            raise RefundApiError(
                "缺少支付宝验证令牌（authToken）。同意退款前需先完成支付宝实名验证，"
                "请调用 prepare_agree_refund 获取验证链接。"
            )
        if address_id in (None, ""):
            raise RefundApiError("请选择退货地址（同意退货退款需指定退货地址）")

        data: dict[str, Any] = {"refundId": refund_id, "authToken": auth_token}
        try:
            data["addressId"] = int(address_id)
        except (TypeError, ValueError):
            data["addressId"] = address_id
        if address_type:
            data["addressType"] = address_type

        res = await self.call_mtop(API_REFUND_AGREE, data)
        logger.info(
            f"账号 {self.account_id} 退款 {refund_id} 已同意（退货地址 {address_id}）"
        )
        return {"success": True, "data": res.get("data") or {}}

    # ==================== 拒绝退款 ====================

    async def get_refuse_reasons(self, refund_id: str) -> dict[str, Any]:
        """取拒绝原因选项（refuse.render）。

        该接口要求传 `refuseReasonId`；传空串时闲鱼返回一级选项列表，
        选中某项后再传该项 id 可取二级选项。实测对已结束的退款会报
        `QUERY_RP3_REFUSE_RENDER_ERROR`，属正常业务拒绝。
        """
        res = await self.call_mtop(
            API_REFUND_REFUSE_RENDER, {"refundId": refund_id, "refuseReasonId": ""}
        )
        module = (res.get("data") or {}).get("module") or {}
        return {"module": module}

    async def refuse_refund(
        self,
        refund_id: str,
        refuse_reason_id: str,
        *,
        remark: str = "",
        negotiation_type: str | None = None,
    ) -> dict[str, Any]:
        """拒绝退款。

        Args:
            refund_id: 退款单号
            refuse_reason_id: 拒绝原因 id（来自 get_refuse_reasons）
            remark: 补充说明
            negotiation_type: 协商类型（可选，闲鱼页面在部分场景会带上）
        """
        if not refund_id:
            raise RefundApiError("缺少 refundId")
        if not refuse_reason_id:
            raise RefundApiError("请选择拒绝原因")

        data: dict[str, Any] = {
            "refundId": refund_id,
            "refuseReasonId": refuse_reason_id,
        }
        if remark:
            data["refuseRemark"] = remark
        if negotiation_type:
            data["negotiationType"] = negotiation_type

        res = await self.call_mtop(API_REFUND_REFUSE, data)
        logger.info(
            f"账号 {self.account_id} 退款 {refund_id} 已拒绝，原因={refuse_reason_id}"
        )
        return {"success": True, "data": res.get("data") or {}}

    # ==================== 修改物流单号 ====================

    async def get_consign_page(self, trade_id: str) -> dict[str, Any]:
        """取发货页数据（收件人、商品、支持的发货方式）。

        `supportConsignType` 会列出该订单允许的发货方式，例如
        `DUMMY_CONSIGN`（无物流）/`OFFLINE_CONSIGN`（线下物流）/`PICK_UP_CONSIGN`（自提）。
        改单号只在支持 `OFFLINE_CONSIGN` 时有意义。
        """
        res = await self.call_mtop(
            API_CONSIGN_PAGE_RENDER, {"tradeId": trade_id}, value_type="string"
        )
        data = res.get("data") or {}
        return {
            "buyer": data.get("buyerInfoVO") or {},
            "orders": data.get("bizOrderInfoList") or [],
            "support_consign_types": data.get("supportConsignType") or [],
        }

    async def guess_courier(self, mail_no: str) -> dict[str, Any]:
        """按快递单号反查物流公司。

        这样用户只需填单号，不必自己挑物流公司编码（cpCode）。
        """
        if not mail_no:
            raise RefundApiError("请填写快递单号")
        res = await self.call_mtop(API_GUESS_MAILNO, {"mailNo": mail_no})
        data = res.get("data") or {}
        return {
            "cp_code": data.get("cpCode") or "",
            "cp_name": data.get("cpName") or "",
            "brand_code": data.get("brandCode") or "",
            "union_code": data.get("unionCode") or "",
        }

    async def resend_consign(
        self,
        trade_id: str,
        mail_no: str,
        cp_code: str = "",
    ) -> dict[str, Any]:
        """修改物流单号（重新发货）。

        闲鱼要求「单号或物流公司有变化」才允许提交，因此这里要求至少提供单号。
        `cp_code` 为空时自动用 guess_courier 反查。

        Args:
            trade_id: 订单号
            mail_no: 新的快递单号
            cp_code: 物流公司编码；留空则按单号自动识别
        """
        if not trade_id:
            raise RefundApiError("缺少订单号")
        if not mail_no:
            raise RefundApiError("请填写新的快递单号")

        resolved_cp_code = cp_code
        cp_name = ""
        if not resolved_cp_code:
            courier = await self.guess_courier(mail_no)
            resolved_cp_code = courier["cp_code"]
            cp_name = courier["cp_name"]
            if not resolved_cp_code:
                raise RefundApiError(
                    f"无法根据单号 {mail_no} 识别物流公司，请手动指定物流公司编码"
                )

        res = await self.call_mtop(
            API_CONSIGN_RESEND,
            {"tradeId": trade_id, "mailNo": mail_no, "cpCode": resolved_cp_code},
        )
        logger.info(
            f"账号 {self.account_id} 订单 {trade_id} 物流单号已改为 {mail_no}"
            f"（{cp_name or resolved_cp_code}）"
        )
        return {
            "success": True,
            "mail_no": mail_no,
            "cp_code": resolved_cp_code,
            "cp_name": cp_name,
            "data": res.get("data") or {},
        }

    # ==================== 订单备注 ====================

    async def add_order_memo(
        self,
        order_id: str,
        memo: str,
        memo_group: str = "",
    ) -> dict[str, Any]:
        """写订单备注（卖家侧的备忘，买家看不到）。

        闲鱼对备注内容有字符限制：不允许 emoji 与特殊符号，只接受中文、字母、
        数字、空白与常见中英文标点。这里做一次前置校验，把闲鱼的拒绝提前到
        提交前，避免用户填完才报错。

        **空备注会被闲鱼拒绝**（`PARAM_INVALID::备注不能为空`），所以本接口只能
        写入或覆盖，无法清空备注。

        Args:
            order_id: 订单号
            memo: 备注内容（不可为空）
            memo_group: 备注分组，实测空串可用
        """
        if not order_id:
            raise RefundApiError("缺少订单号")

        stripped = (memo or "").strip()
        if not stripped:
            raise RefundApiError("备注内容不能为空")
        if not MEMO_ALLOWED_RE.fullmatch(stripped):
            raise RefundApiError(
                "备注内容含不支持的字符（emoji 或特殊符号），请改用中文、字母、"
                "数字与常见标点"
            )
        if len(stripped) > MEMO_MAX_LENGTH:
            raise RefundApiError(f"备注最多 {MEMO_MAX_LENGTH} 个字")

        res = await self.call_mtop(
            API_ADD_MEMO,
            {"orderId": order_id, "memo": stripped, "memoGroup": memo_group},
        )
        logger.info(f"账号 {self.account_id} 订单 {order_id} 备注已更新")
        return {"success": True, "memo": stripped, "data": res.get("data") or {}}

    # ==================== 投诉（举证 / 拒绝） ====================
    #
    # 投诉走 cco.shop.complain.* 一整套接口。三种举证接口按场景选择：
    #   sellerSubmitProof   卖家主动提交凭证
    #   submitActiveProof   主动举证（带二次确认，来自服务端下发的按钮）
    #   submitPassiveProof  被动举证（买家投诉后卖家应诉）
    # 页面按服务端下发的按钮 code 选择用哪个，这里保留同一套语义。
    #
    # **未实测的部分**：当前测试账号没有投诉单（complain.list 返回空），
    # 因此写操作（举证/拒绝）只做了参数结构核对，没有真实提交过。首次使用时
    # 请先在闲鱼端确认一次预期行为。

    async def list_complaints(
        self,
        page_num: int = 1,
        page_size: int = 20,
        order_id: str = "",
        complain_status: str = "",
    ) -> dict[str, Any]:
        """投诉列表。`complain_status` 留空表示全部。"""
        data: dict[str, Any] = {"pageNum": page_num, "pageSize": page_size}
        if order_id:
            data["orderId"] = order_id
        if complain_status:
            data["complainStatus"] = complain_status
        res = await self.call_mtop(API_COMPLAIN_LIST, data, value_type="string")
        payload = res.get("data") or {}
        return {
            "list": payload.get("list") or [],
            "status_count_map": payload.get("statusCountMap") or {},
        }

    async def get_complaint_detail(self, order_id: str) -> dict[str, Any]:
        """投诉详情（按订单号查）。"""
        if not order_id:
            raise RefundApiError("缺少订单号")
        res = await self.call_mtop(API_COMPLAIN_DETAIL, {"orderId": order_id})
        return {"detail": res.get("data") or {}}

    async def submit_complaint_proof(
        self,
        complain_id: str,
        proof_desc: str,
        proof_media_list: list[str] | None = None,
        *,
        mode: str = "seller",
    ) -> dict[str, Any]:
        """提交投诉举证。

        Args:
            complain_id: 投诉单号
            proof_desc: 举证说明
            proof_media_list: 凭证图片 URL 列表（闲鱼要求至少一张，否则报「请上传凭证」）
            mode: seller=主动提交 / active=主动举证 / passive=被动举证
        """
        api_map = {
            "seller": API_COMPLAIN_SUBMIT_PROOF,
            "active": API_COMPLAIN_SUBMIT_ACTIVE_PROOF,
            "passive": API_COMPLAIN_SUBMIT_PASSIVE_PROOF,
        }
        api = api_map.get(mode)
        if not api:
            raise RefundApiError(f"不支持的举证方式: {mode}")
        if not complain_id:
            raise RefundApiError("缺少投诉单号")
        media = proof_media_list or []
        if not media:
            raise RefundApiError("请上传凭证后再提交（闲鱼要求至少一张凭证图片）")

        res = await self.call_mtop(
            api,
            {
                "complainId": complain_id,
                "proofDesc": proof_desc or "",
                # 闲鱼前端把该字段序列化成字符串，照做以免被判格式非法
                "proofMediaList": json.dumps(media, ensure_ascii=False),
            },
        )
        logger.info(f"账号 {self.account_id} 投诉 {complain_id} 举证已提交（{mode}）")
        return {"success": True, "data": res.get("data") or {}}

    async def refuse_complaint(
        self,
        complain_id: str,
        proof_desc: str,
        proof_media_list: list[str] | None = None,
    ) -> dict[str, Any]:
        """拒绝投诉（需带凭证，与举证同一套要求）。"""
        if not complain_id:
            raise RefundApiError("缺少投诉单号")
        media = proof_media_list or []
        if not media:
            raise RefundApiError("请上传凭证后再拒绝投诉")

        res = await self.call_mtop(
            API_COMPLAIN_REFUSE,
            {
                "complainId": complain_id,
                "proofDesc": proof_desc or "",
                "proofMediaList": json.dumps(media, ensure_ascii=False),
            },
        )
        logger.info(f"账号 {self.account_id} 投诉 {complain_id} 已拒绝")
        return {"success": True, "data": res.get("data") or {}}

    # ==================== 订单改价 ====================
    #
    # 改价是两步：先 render 拿当前价格结构（含商品原价、运费），再提交新价。
    # 闲鱼要求「价格或运费至少有一项变化」且**价格不能为 0**（前端即如此校验）。
    # 金额单位是「分」，必须以字符串提交。

    async def get_adjust_price_render(self, order_id: str) -> dict[str, Any]:
        """取改价页数据：商品信息与当前价格（原价 / 运费 / 总价）。"""
        if not order_id:
            raise RefundApiError("缺少订单号")
        res = await self.call_mtop(API_ADJUST_PRICE_RENDER, {"orderId": order_id})
        module = (res.get("data") or {}).get("module") or {}
        return {
            "item": module.get("merchantItemVO") or {},
            "price": module.get("merchantPriceVO") or {},
        }

    async def adjust_order_price(
        self,
        order_id: str,
        modify_fee: float,
        new_transport_fee: float | None = None,
    ) -> dict[str, Any]:
        """修改订单价格（卖家改价，买家按新价付款）。

        Args:
            order_id: 订单号
            modify_fee: 新的商品价格（元）
            new_transport_fee: 新的运费（元）；不传表示不改运费
        """
        if not order_id:
            raise RefundApiError("缺少订单号")
        if modify_fee is None or modify_fee <= 0:
            raise RefundApiError("商品价格必须大于 0")

        data: dict[str, Any] = {
            "orderId": order_id,
            "modifyFee": str(round(modify_fee * CENTS_PER_YUAN)),
        }
        if new_transport_fee is not None:
            if new_transport_fee < 0:
                raise RefundApiError("运费不能为负数")
            data["newTransportFee"] = str(round(new_transport_fee * CENTS_PER_YUAN))

        res = await self.call_mtop(API_ADJUST_PRICE_SUBMIT, data)
        logger.info(
            f"账号 {self.account_id} 订单 {order_id} 价格已改为 {modify_fee} 元"
            + (f"，运费 {new_transport_fee} 元" if new_transport_fee is not None else "")
        )
        return {"success": True, "modify_fee": modify_fee, "data": res.get("data") or {}}

    # ==================== 延长 / 提醒收货 ====================
    #
    # 两个接口都是批量的，参数是 `orderIdList`。
    # 延长收货的 `delayTime` 单位是**秒**（闲鱼前端用 60*天*60*24 换算）。
    #
    # 重要：批量接口的 HTTP 层总是返回 SUCCESS，**逐单结果在
    # `module.successNum/failNum/failOrderInfos` 里**。若只看顶层 ret 就报成功，
    # 用户会以为操作生效了（实测：订单状态不匹配时 successNum=0 但顶层是 SUCCESS）。
    # 因此这里解析 module 并把失败原因如实返回。

    @staticmethod
    def _parse_batch_result(res: dict[str, Any], order_ids: list[str]) -> dict[str, Any]:
        """解析批量接口的逐单结果。"""
        module = (res.get("data") or {}).get("module") or {}
        success_num = int(module.get("successNum") or 0)
        fail_num = int(module.get("failNum") or 0)
        success_ids = module.get("successOrderIds") or []
        fail_infos = module.get("failOrderInfos") or []
        # 部分响应不带 module（如极少数场景），此时按整体成功处理
        if not module:
            return {
                "success": True,
                "success_count": len(order_ids),
                "fail_count": 0,
                "success_order_ids": list(order_ids),
                "failures": [],
            }
        return {
            "success": success_num > 0,
            "success_count": success_num,
            "fail_count": fail_num,
            "success_order_ids": success_ids,
            "failures": [
                {
                    "order_id": info.get("orderId"),
                    "error_code": info.get("errorCode"),
                    "error_msg": info.get("errorMsg"),
                }
                for info in fail_infos
                if isinstance(info, dict)
            ],
        }

    async def delay_receive(self, order_ids: list[str], days: int) -> dict[str, Any]:
        """延长买家收货时间。

        Args:
            order_ids: 订单号列表
            days: 延长天数（闲鱼页面提供 3/5/7/10）
        """
        cleaned = [str(x).strip() for x in (order_ids or []) if str(x).strip()]
        if not cleaned:
            raise RefundApiError("请选择要延长收货的订单")
        if days not in DELAY_DAYS_OPTIONS:
            raise RefundApiError(
                f"延长天数只支持 {'/'.join(str(d) for d in DELAY_DAYS_OPTIONS)} 天"
            )

        res = await self.call_mtop(
            API_BATCH_DELAY_CONFIRM,
            {"orderIdList": cleaned, "delayTime": days * 24 * 60 * 60},
        )
        parsed = self._parse_batch_result(res, cleaned)
        if not parsed["success"]:
            first = parsed["failures"][0] if parsed["failures"] else {}
            raise RefundApiError(
                f"延长收货失败：{first.get('error_msg') or '订单状态不匹配'}"
            )
        logger.info(
            f"账号 {self.account_id} 延长收货完成：成功 {parsed['success_count']}，"
            f"失败 {parsed['fail_count']}"
        )
        return {"success": True, "days": days, **parsed}

    async def remind_receive(self, order_ids: list[str]) -> dict[str, Any]:
        """提醒买家确认收货。"""
        cleaned = [str(x).strip() for x in (order_ids or []) if str(x).strip()]
        if not cleaned:
            raise RefundApiError("请选择要提醒收货的订单")

        res = await self.call_mtop(
            API_BATCH_REMIND_CONFIRM,
            {"orderIdList": cleaned, "remindAllOrder": False},
        )
        parsed = self._parse_batch_result(res, cleaned)
        if not parsed["success"]:
            first = parsed["failures"][0] if parsed["failures"] else {}
            raise RefundApiError(
                f"提醒收货失败：{first.get('error_msg') or '订单状态不匹配'}"
            )
        logger.info(
            f"账号 {self.account_id} 提醒收货完成：成功 {parsed['success_count']}，"
            f"失败 {parsed['fail_count']}"
        )
        return {"success": True, **parsed}

    # ==================== 赔付 ====================
    #
    # 赔付是「买家发起 → 卖家支付或拒绝」。支付同样需要支付宝实名验证令牌
    # （与同意退款同一套机制，见 prepare_agree_refund 的说明），所以 pay 也
    # 需要 authToken。拒绝需要上传凭证。

    async def get_compensate_detail(self, order_id: str, service_code: str) -> dict[str, Any]:
        """取赔付详情（服务信息、判定规则、赔付要素）。"""
        if not order_id or not service_code:
            raise RefundApiError("缺少订单号或赔付服务编码")
        res = await self.call_mtop(
            API_COMPENSATE_DETAIL,
            {"orderId": order_id, "serviceCode": service_code},
            value_type="string",
        )
        return {"detail": (res.get("data") or {}).get("module") or {}}

    async def pay_compensate(
        self,
        order_id: str,
        service_code: str,
        amount: int | str,
        auth_token: str,
    ) -> dict[str, Any]:
        """支付赔付（需支付宝实名验证令牌，不可逆的资金操作）。

        Args:
            order_id: 订单号
            service_code: 赔付服务编码（来自 get_compensate_detail）
            amount: 赔付金额（分，保持与闲鱼一致直接传整数）
            auth_token: 支付宝验证令牌（由 prepare_agree_refund 同款流程获取）
        """
        if not order_id or not service_code:
            raise RefundApiError("缺少订单号或赔付服务编码")
        if not auth_token:
            raise RefundApiError(
                "缺少支付宝验证令牌。支付赔付前需先完成支付宝实名验证"
                "（可复用同意退款的验证流程）。"
            )

        res = await self.call_mtop(
            API_COMPENSATE_PAY,
            {
                "amount": amount,
                "orderId": order_id,
                "serviceCode": service_code,
                "authToken": auth_token,
            },
            extra_params={"needLoginPC": "true"},
        )
        logger.info(f"账号 {self.account_id} 订单 {order_id} 赔付已支付，金额 {amount}")
        return {"success": True, "data": res.get("data") or {}}

    async def get_compensate_refuse_reasons(self, service_code: str) -> dict[str, Any]:
        """取拒绝赔付的原因选项。"""
        if not service_code:
            raise RefundApiError("缺少赔付服务编码")
        res = await self.call_mtop(
            API_COMPENSATE_REFUSE_RENDER, {"serviceCode": service_code}
        )
        return {"module": (res.get("data") or {}).get("module") or {}}

    async def refuse_compensate(
        self,
        order_id: str,
        service_code: str,
        reason_choices: list[str],
        reason_desc: str = "",
        refuse_proofs: list[str] | None = None,
    ) -> dict[str, Any]:
        """拒绝赔付（需上传凭证）。

        Args:
            reason_choices: 拒绝原因 id 列表（来自 get_compensate_refuse_reasons）
            reason_desc: 补充说明
            refuse_proofs: 凭证图片 URL 列表（闲鱼可访问）
        """
        if not order_id or not service_code:
            raise RefundApiError("缺少订单号或赔付服务编码")
        if not reason_choices:
            raise RefundApiError("请选择拒绝原因")
        proofs = refuse_proofs or []
        if not proofs:
            raise RefundApiError("请上传凭证后再拒绝赔付")

        res = await self.call_mtop(
            API_COMPENSATE_REFUSE,
            {
                "orderId": order_id,
                "serviceCode": service_code,
                "sellerRefuseReason": json.dumps(
                    {"reasonChoices": reason_choices, "reasonDesc": reason_desc},
                    ensure_ascii=False,
                ),
                "refuseProofs": json.dumps(proofs, ensure_ascii=False),
                "isManual": False,
            },
            extra_params={"needLoginPC": "true"},
        )
        logger.info(f"账号 {self.account_id} 订单 {order_id} 赔付已拒绝")
        return {"success": True, "data": res.get("data") or {}}

    # ==================== 小法庭 / 纠纷 ====================
    #
    # 卖家对退款有异议时可发起小法庭（平台介入裁定）。create 需要从
    # create.page 拿到的纠纷原因 id 与举证材料。

    async def get_dispute_create_page(
        self,
        order_id: str,
        refund_id: str = "",
        **extra: str,
    ) -> dict[str, Any]:
        """取发起小法庭的页面数据（可选纠纷原因、举证模板等）。"""
        if not order_id:
            raise RefundApiError("缺少订单号")
        data: dict[str, Any] = {"orderId": order_id}
        if refund_id:
            data["refundId"] = refund_id
        data.update({k: v for k, v in extra.items() if v})
        res = await self.call_mtop(API_DISPUTE_CREATE_PAGE, data)
        return {"page": res.get("data") or {}}

    async def create_dispute(
        self,
        order_id: str,
        text: str,
        reason_text_id: str = "",
        reason_tag: str = "",
        reason_id: str = "",
        refund_id: str = "",
        apply_judge_type: str = "",
        image_list: list[str] | None = None,
    ) -> dict[str, Any]:
        """发起小法庭（平台介入裁定）。

        Args:
            text: 诉求说明
            reason_text_id / reason_tag / reason_id: 纠纷原因（来自 create.page）
            image_list: 举证图片 URL 列表（须闲鱼可访问）
        """
        if not order_id:
            raise RefundApiError("缺少订单号")
        if not text.strip():
            raise RefundApiError("请填写诉求说明")

        data: dict[str, Any] = {
            "orderId": order_id,
            "text": text.strip(),
            # 闲鱼前端把图片列表序列化成字符串，照做
            "imageList": json.dumps(image_list or [], ensure_ascii=False),
        }
        if refund_id:
            data["refundId"] = refund_id
        if reason_text_id:
            data["reasonTextId"] = reason_text_id
        if reason_tag:
            data["reasonTag"] = reason_tag
        if reason_id:
            data["reasonId"] = reason_id
        if apply_judge_type:
            data["applyJudgeTypeN"] = apply_judge_type

        res = await self.call_mtop(API_DISPUTE_CREATE, data)
        logger.info(f"账号 {self.account_id} 订单 {order_id} 已发起小法庭")
        return {"success": True, "data": res.get("data") or {}}

    async def get_dispute_conversation_id(
        self,
        order_id: str,
        refund_id: str = "",
        dispute_id: str = "",
    ) -> dict[str, Any]:
        """取纠纷会话 id（后续收发消息用）。"""
        if not order_id:
            raise RefundApiError("缺少订单号")
        data: dict[str, Any] = {"orderId": order_id}
        if refund_id:
            data["refundId"] = refund_id
        if dispute_id:
            data["disputeId"] = dispute_id
        res = await self.call_mtop(API_DISPUTE_CONVERSATION, data)
        return {"conversation_id": (res.get("data") or {}).get("conversationId") or ""}

    async def send_dispute_message(self, conversation_id: str, text: str) -> dict[str, Any]:
        """在小法庭会话里发消息（举证/陈述）。"""
        if not conversation_id:
            raise RefundApiError("缺少会话 id")
        if not text.strip():
            raise RefundApiError("消息内容不能为空")
        res = await self.call_mtop(
            API_DISPUTE_MESSAGE_SEND,
            {"conversationId": conversation_id, "text": text.strip()},
        )
        logger.info(f"账号 {self.account_id} 小法庭会话 {conversation_id} 已发送消息")
        return {"success": True, "data": res.get("data") or {}}

    async def get_dispute_messages(self, conversation_id: str) -> dict[str, Any]:
        """取小法庭会话历史消息。"""
        if not conversation_id:
            raise RefundApiError("缺少会话 id")
        res = await self.call_mtop(
            API_DISPUTE_MESSAGE_HISTORY, {"conversationId": conversation_id}
        )
        return {"messages": (res.get("data") or {}).get("messages") or []}

    async def get_dispute_unread_messages(self, conversation_id: str) -> dict[str, Any]:
        """取某小法庭会话的未读消息。

        注意：该接口需要 `conversationId`，是「查某会话的未读」而不是
        「列出所有有未读的会话」——实测传空参数报
        `FAIL_SYS_BIZPARAM_MISSED::缺少业务参数conversationId`。
        """
        if not conversation_id:
            raise RefundApiError("缺少会话 id")
        res = await self.call_mtop(
            API_DISPUTE_MESSAGE_UNREAD, {"conversationId": conversation_id}
        )
        return {"messages": (res.get("data") or {}).get("result") or []}

    async def mark_dispute_read(self, conversation_id: str) -> dict[str, Any]:
        """把小法庭会话标记为已读。"""
        if not conversation_id:
            raise RefundApiError("缺少会话 id")
        res = await self.call_mtop(
            API_DISPUTE_MESSAGE_MARK_READ, {"conversationId": conversation_id}
        )
        return {"success": True, "data": res.get("data") or {}}

    # ==================== 退运费 ====================
    #
    # 买家申请退运费时卖家可支付或拒绝；拒绝原因需先查 refuse.reason.query。

    async def get_postage_refund_detail(
        self,
        order_id: str,
        refund_id: str,
        refund_postage_type: str = "",
        default_reason: str = "",
    ) -> dict[str, Any]:
        """取退运费详情。"""
        if not order_id or not refund_id:
            raise RefundApiError("缺少订单号或退款单号")
        data: dict[str, Any] = {"orderId": order_id, "refundId": refund_id}
        if refund_postage_type:
            data["refundPostageType"] = refund_postage_type
        if default_reason:
            data["defaultReason"] = default_reason
        res = await self.call_mtop(API_POSTAGE_REFUND_DETAIL, data)
        return {"detail": res.get("data") or {}}

    async def pay_postage_refund(
        self,
        order_id: str,
        refund_id: str,
        pay_type: str = "alipay",
    ) -> dict[str, Any]:
        """支付退运费。`pay_type` 闲鱼默认 alipay。"""
        if not order_id or not refund_id:
            raise RefundApiError("缺少订单号或退款单号")
        res = await self.call_mtop(
            API_POSTAGE_REFUND_PAY,
            {"orderId": order_id, "refundId": refund_id, "payType": pay_type},
            extra_params={"needLoginPC": "true", "ttid": "1@tbwang_mac_1.0.0#pc"},
        )
        logger.info(f"账号 {self.account_id} 订单 {order_id} 退运费已支付")
        return {"success": True, "data": res.get("data") or {}}

    async def get_postage_refuse_reasons(
        self,
        order_id: str,
        refund_id: str,
        refund_postage_type: str = "",
        default_reason: str = "",
    ) -> dict[str, Any]:
        """取拒绝退运费的原因选项。"""
        if not order_id or not refund_id:
            raise RefundApiError("缺少订单号或退款单号")
        data: dict[str, Any] = {"orderId": order_id, "refundId": refund_id}
        if refund_postage_type:
            data["refundPostageType"] = refund_postage_type
        if default_reason:
            data["defaultReason"] = default_reason
        res = await self.call_mtop(API_POSTAGE_REFUND_REFUSE_REASON, data)
        return {"module": (res.get("data") or {}).get("module") or {}}

    async def refuse_postage_refund(
        self,
        order_id: str,
        refund_id: str,
        refuse_tag: str,
        reason_desc: str = "",
        evidence_urls: list[str] | None = None,
    ) -> dict[str, Any]:
        """拒绝退运费。

        Args:
            refuse_tag: 拒绝原因标识（来自 get_postage_refuse_reasons）
            evidence_urls: 凭证图片 URL 列表（须闲鱼可访问）
        """
        if not order_id or not refund_id:
            raise RefundApiError("缺少订单号或退款单号")
        if not refuse_tag:
            raise RefundApiError("请选择拒绝原因")

        urls = evidence_urls or []
        evidence = (
            json.dumps(
                [{"url": url, "mediaTypeEnum": "IMAGE"} for url in urls],
                ensure_ascii=False,
            )
            if urls
            else ""
        )
        res = await self.call_mtop(
            API_POSTAGE_REFUND_REFUSE,
            {
                "orderId": order_id,
                "refundId": refund_id,
                "refuseTag": refuse_tag,
                "reasonDesc": reason_desc,
                "reasons": refuse_tag,
                "evidence": evidence,
            },
        )
        logger.info(f"账号 {self.account_id} 订单 {order_id} 退运费已拒绝")
        return {"success": True, "data": res.get("data") or {}}
