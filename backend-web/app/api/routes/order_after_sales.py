"""售后（订单操作）路由：改价 / 延长提醒收货 / 赔付 / 小法庭 / 退运费。

从 `orders.py` 拆出来，避免该文件继续膨胀（原文件已 900+ 行）。路由前缀与
鉴权方式保持一致，前端调用路径不变（`/api/v1/orders/...`）。

所有接口都走闲鱼 mtop（见 `common/services/refund_service.py`），
用账号 Cookie 直接鉴权，不依赖 Electron bridge。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from loguru import logger
from pydantic import BaseModel

from app.api import deps
from app.services.account_service import AccountService
from common.models.user import User
from common.schemas.common import ApiResponse
from common.utils.auth_scope import resolve_owner_scope

router = APIRouter(prefix="/orders", tags=["orders"])


# ==================== 请求模型 ====================


class PriceAdjustRenderRequest(BaseModel):
    cookie_id: str
    order_no: str


class PriceAdjustRequest(BaseModel):
    cookie_id: str
    order_no: str
    # 新的商品价格（元）
    modify_fee: float
    # 新的运费（元）；不传表示不改运费
    new_transport_fee: float | None = None


class DelayReceiveRequest(BaseModel):
    cookie_id: str
    order_nos: list[str]
    # 延长天数，闲鱼支持 3/5/7/10
    days: int


class RemindReceiveRequest(BaseModel):
    cookie_id: str
    order_nos: list[str]


class CompensateDetailRequest(BaseModel):
    cookie_id: str
    order_no: str
    service_code: str


class CompensatePayRequest(BaseModel):
    cookie_id: str
    order_no: str
    service_code: str
    # 赔付金额（分）
    amount: int | str
    auth_token: str


class CompensateRefuseRequest(BaseModel):
    cookie_id: str
    order_no: str
    service_code: str
    reason_choices: list[str]
    reason_desc: str = ""
    refuse_proofs: list[str] = []


class DisputeCreatePageRequest(BaseModel):
    cookie_id: str
    order_no: str
    refund_id: str = ""


class DisputeCreateRequest(BaseModel):
    cookie_id: str
    order_no: str
    text: str
    reason_text_id: str = ""
    reason_tag: str = ""
    reason_id: str = ""
    refund_id: str = ""
    apply_judge_type: str = ""
    image_list: list[str] = []


class DisputeConversationRequest(BaseModel):
    cookie_id: str
    order_no: str
    refund_id: str = ""
    dispute_id: str = ""


class DisputeMessageRequest(BaseModel):
    cookie_id: str
    conversation_id: str
    text: str = ""


class PostageRefundDetailRequest(BaseModel):
    cookie_id: str
    order_no: str
    refund_id: str
    refund_postage_type: str = ""
    default_reason: str = ""


class PostageRefundPayRequest(BaseModel):
    cookie_id: str
    order_no: str
    refund_id: str
    pay_type: str = "alipay"


class PostageRefundRefuseRequest(BaseModel):
    cookie_id: str
    order_no: str
    refund_id: str
    refuse_tag: str
    reason_desc: str = ""
    evidence_urls: list[str] = []


class RefundExecuteActionRequest(BaseModel):
    """执行服务端下发的操作按钮"""
    cookie_id: str
    # 来自退款详情 actions 里的一项（需含 click_event_data.mtop）
    action: dict
    # 退货地址（同意退货退款等需要选地址的操作才传）
    address_id: str | int | None = None
    address_type: str = ""


class RefundAgreeWithAddressRequest(BaseModel):
    cookie_id: str
    refund_id: str
    auth_token: str
    address_id: str | int


# ==================== 公共依赖 ====================


async def _load_account(owner_id: int | None, cookie_id: str, account_service: AccountService):
    """取账号并校验 Cookie。返回 (account, error_response)。"""
    account = await account_service.get_account_for_user(owner_id, cookie_id)
    if not account:
        return None, ApiResponse(success=False, message="账号不存在或无权操作")
    if not account.cookie:
        return None, ApiResponse(success=False, message="该账号未登录（Cookie为空），无法操作售后")
    return account, None


def _service(account):
    from common.services.refund_service import RefundService

    return RefundService(account.account_id, account.cookie)


async def _run(handler, action: str) -> ApiResponse:
    """统一执行售后调用并把闲鱼原始失败原因透传给前端。

    闲鱼的失败原因（如 `QUERY_DETAIL_ERROR`、`FAIL_SYS_SESSION_EXPIRED`）
    对排查很有价值，直接吞掉会让用户只看到笼统提示。
    """
    from common.services.xianyu_seller_mtop import SellerApiError

    try:
        result = await handler
        return ApiResponse(success=True, message=f"{action}成功", data=result)
    except SellerApiError as exc:
        return ApiResponse(success=False, message=str(exc), data={"ret": exc.ret})
    except Exception as exc:
        logger.error(f"{action}异常: {type(exc).__name__}: {exc}")
        return ApiResponse(success=False, message=f"{action}失败：{exc}")


# ==================== ⑤ 订单改价 ====================


@router.post("/price-adjust/render", response_model=ApiResponse)
async def price_adjust_render(
    request: PriceAdjustRenderRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取改价页数据（商品信息与当前价格）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(_service(account).get_adjust_price_render(request.order_no), "获取改价信息")


@router.post("/price-adjust", response_model=ApiResponse)
async def price_adjust(
    request: PriceAdjustRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """修改订单价格（卖家改价，买家按新价付款）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    handler = _service(account).adjust_order_price(
        request.order_no, request.modify_fee, request.new_transport_fee
    )
    return await _run(handler, "改价")


# ==================== ⑥ 延长 / 提醒收货 ====================


@router.post("/delay-receive", response_model=ApiResponse)
async def delay_receive(
    request: DelayReceiveRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """延长买家收货时间（批量）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    response = await _run(
        _service(account).delay_receive(request.order_nos, request.days), "延长收货"
    )
    # 批量接口可能部分成功：如实说明成功/失败数，避免用户以为全部生效
    if response.success and isinstance(response.data, dict):
        fail_count = response.data.get("fail_count") or 0
        success_count = response.data.get("success_count") or 0
        if fail_count:
            response.message = f"已延长 {success_count} 个订单的收货时间，{fail_count} 个失败"
    return response


@router.post("/remind-receive", response_model=ApiResponse)
async def remind_receive(
    request: RemindReceiveRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """提醒买家确认收货（批量）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    response = await _run(_service(account).remind_receive(request.order_nos), "提醒收货")
    if response.success and isinstance(response.data, dict):
        fail_count = response.data.get("fail_count") or 0
        success_count = response.data.get("success_count") or 0
        if fail_count:
            response.message = f"已提醒 {success_count} 个订单的买家，{fail_count} 个失败"
    return response


# ==================== ⑦ 赔付 ====================


@router.post("/compensate/detail", response_model=ApiResponse)
async def compensate_detail(
    request: CompensateDetailRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取赔付详情（服务信息与判定规则）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    handler = _service(account).get_compensate_detail(request.order_no, request.service_code)
    return await _run(handler, "获取赔付详情")


@router.post("/compensate/pay", response_model=ApiResponse)
async def compensate_pay(
    request: CompensatePayRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """支付赔付（不可逆的资金操作，需支付宝验证令牌）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    handler = _service(account).pay_compensate(
        request.order_no, request.service_code, request.amount, request.auth_token
    )
    return await _run(handler, "支付赔付")


@router.post("/compensate/refuse-reasons", response_model=ApiResponse)
async def compensate_refuse_reasons(
    request: CompensateDetailRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取拒绝赔付的原因选项。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    handler = _service(account).get_compensate_refuse_reasons(request.service_code)
    return await _run(handler, "获取拒绝原因")


@router.post("/compensate/refuse", response_model=ApiResponse)
async def compensate_refuse(
    request: CompensateRefuseRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """拒绝赔付（需上传凭证）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    handler = _service(account).refuse_compensate(
        request.order_no,
        request.service_code,
        request.reason_choices,
        request.reason_desc,
        request.refuse_proofs,
    )
    return await _run(handler, "拒绝赔付")


# ==================== ⑧ 小法庭 / 纠纷 ====================


@router.post("/dispute/create-page", response_model=ApiResponse)
async def dispute_create_page(
    request: DisputeCreatePageRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取发起小法庭的页面数据（可选原因、举证模板）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    handler = _service(account).get_dispute_create_page(request.order_no, request.refund_id)
    return await _run(handler, "获取小法庭页面")


@router.post("/dispute/create", response_model=ApiResponse)
async def dispute_create(
    request: DisputeCreateRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """发起小法庭（平台介入裁定）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    handler = _service(account).create_dispute(
        request.order_no,
        request.text,
        request.reason_text_id,
        request.reason_tag,
        request.reason_id,
        request.refund_id,
        request.apply_judge_type,
        request.image_list,
    )
    return await _run(handler, "发起小法庭")


@router.post("/dispute/conversation", response_model=ApiResponse)
async def dispute_conversation(
    request: DisputeConversationRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取纠纷会话 id。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    handler = _service(account).get_dispute_conversation_id(
        request.order_no, request.refund_id, request.dispute_id
    )
    return await _run(handler, "获取纠纷会话")


@router.post("/dispute/messages", response_model=ApiResponse)
async def dispute_messages(
    request: DisputeMessageRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取小法庭会话历史消息。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    handler = _service(account).get_dispute_messages(request.conversation_id)
    return await _run(handler, "获取会话消息")


@router.post("/dispute/send", response_model=ApiResponse)
async def dispute_send(
    request: DisputeMessageRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """在小法庭会话里发消息（举证/陈述）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    handler = _service(account).send_dispute_message(request.conversation_id, request.text)
    return await _run(handler, "发送消息")


# ==================== ⑨ 退运费 ====================


@router.post("/postage-refund/detail", response_model=ApiResponse)
async def postage_refund_detail(
    request: PostageRefundDetailRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取退运费详情。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    handler = _service(account).get_postage_refund_detail(
        request.order_no,
        request.refund_id,
        request.refund_postage_type,
        request.default_reason,
    )
    return await _run(handler, "获取退运费详情")


@router.post("/postage-refund/pay", response_model=ApiResponse)
async def postage_refund_pay(
    request: PostageRefundPayRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """支付退运费。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    handler = _service(account).pay_postage_refund(
        request.order_no, request.refund_id, request.pay_type
    )
    return await _run(handler, "支付退运费")


@router.post("/postage-refund/refuse-reasons", response_model=ApiResponse)
async def postage_refund_refuse_reasons(
    request: PostageRefundDetailRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取拒绝退运费的原因选项。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    handler = _service(account).get_postage_refuse_reasons(
        request.order_no,
        request.refund_id,
        request.refund_postage_type,
        request.default_reason,
    )
    return await _run(handler, "获取拒绝原因")


@router.post("/postage-refund/refuse", response_model=ApiResponse)
async def postage_refund_refuse(
    request: PostageRefundRefuseRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """拒绝退运费。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    handler = _service(account).refuse_postage_refund(
        request.order_no,
        request.refund_id,
        request.refuse_tag,
        request.reason_desc,
        request.evidence_urls,
    )
    return await _run(handler, "拒绝退运费")

@router.post("/refund/execute-action", response_model=ApiResponse)
async def refund_execute_action(
    request: RefundExecuteActionRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """执行服务端下发的操作按钮（含同意退货退款等需要退货地址的操作）。

    闲鱼是「服务端驱动」的：详情里的 bottomBar 给出当前允许的操作，每个按钮带
    `clickEvent.data.mtop`（含 apiName/apiVersion/params）。本接口按该机制提交，
    需要选退货地址的操作额外传 address_id。
    """
    from common.services.refund_service import RefundApiError, RefundService

    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error

    try:
        result = await RefundService(account.account_id, account.cookie).execute_action(
            request.action, request.address_id, request.address_type
        )
        return ApiResponse(success=True, message="操作已执行", data=result)
    except RefundApiError as exc:
        return ApiResponse(success=False, message=str(exc), data={"ret": exc.ret})
    except Exception as exc:
        logger.error(f"执行操作异常: {type(exc).__name__}: {exc}")
        return ApiResponse(success=False, message=f"执行操作失败：{exc}")


@router.post("/refund/agree-with-address", response_model=ApiResponse)
async def agree_refund_with_address(
    request: RefundAgreeWithAddressRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """同意退款并指定退货地址（用于「退货退款」场景）。

    退货地址来自退货地址库（`/orders/return-address/list`）。
    """
    from common.services.refund_service import RefundApiError, RefundService

    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error

    try:
        result = await RefundService(account.account_id, account.cookie).agree_refund_with_address(
            request.refund_id, request.auth_token, request.address_id
        )
        return ApiResponse(success=True, message="已同意退款（含退货地址）", data=result)
    except RefundApiError as exc:
        return ApiResponse(success=False, message=str(exc), data={"ret": exc.ret})
    except Exception as exc:
        logger.error(f"同意退款（含地址）异常: {type(exc).__name__}: {exc}")
        return ApiResponse(success=False, message=f"同意退款失败：{exc}")

