"""订单地址、发货物流、发布辅助相关路由（P1-P3 补充）。

与 `order_after_sales.py` 同前缀 `/orders`，前端调用路径一致。分开是为了
避免单文件过长（售后路由文件已近 500 行）。

对应服务：`order_address_service.py`、`order_shipping_service.py`、
`publish_aux_service.py`。
"""
from __future__ import annotations

from typing import Any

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


class AddressModifyInfoRequest(BaseModel):
    cookie_id: str
    order_no: str


class AddressModifyDecisionRequest(BaseModel):
    cookie_id: str
    order_no: str
    deliver_id: str


class PrivacyAddressRequest(BaseModel):
    cookie_id: str
    order_no: str
    page_source: str = "order_list"


class ReturnAddressListRequest(BaseModel):
    cookie_id: str


class ReturnAddressDetailRequest(BaseModel):
    cookie_id: str
    contact_id: str


class ReturnAddressSaveRequest(BaseModel):
    cookie_id: str
    # 地址字段（contactName/mobilePhone/provinceName/cityName/districtName/...）
    address: dict[str, Any]


class DeliveryPlaceSetRequest(BaseModel):
    cookie_id: str
    place: dict[str, Any]


class ConsignOfflineRequest(BaseModel):
    cookie_id: str
    order_infos: Any
    mail_no: str
    cp_code: str
    address_id: str | int | None = None


class ConsignExcelRequest(BaseModel):
    cookie_id: str
    file_key: str


class LogisticsTrackRequest(BaseModel):
    cookie_id: str
    trade_id: str = ""
    mail_no: str = ""


class OrderTimelineRequest(BaseModel):
    cookie_id: str
    order_no: str


class ComplainTransferRequest(BaseModel):
    cookie_id: str
    payee: str
    complain_amount: Any
    complain_id: str


class OrderPayRequest(BaseModel):
    cookie_id: str
    order_id: str


class PublishAuxRequest(BaseModel):
    cookie_id: str
    params: dict[str, Any] = {}


class ComplainRevokeRequest(BaseModel):
    cookie_id: str
    complain_id: str


# ==================== 公共依赖 ====================


async def _load_account(owner_id: int | None, cookie_id: str, account_service: AccountService):
    account = await account_service.get_account_for_user(owner_id, cookie_id)
    if not account:
        return None, ApiResponse(success=False, message="账号不存在或无权操作")
    if not account.cookie:
        return None, ApiResponse(success=False, message="该账号未登录（Cookie为空），无法操作")
    return account, None


async def _run(handler, action: str) -> ApiResponse:
    """统一执行并把闲鱼原始失败原因透传给前端。"""
    from common.services.xianyu_seller_mtop import SellerApiError

    try:
        result = await handler
        return ApiResponse(success=True, message=f"{action}成功", data=result)
    except SellerApiError as exc:
        return ApiResponse(success=False, message=str(exc), data={"ret": exc.ret})
    except Exception as exc:
        logger.error(f"{action}异常: {type(exc).__name__}: {exc}")
        return ApiResponse(success=False, message=f"{action}失败：{exc}")


def _address_service(account):
    from common.services.order_address_service import OrderAddressService

    return OrderAddressService(account.account_id, account.cookie)


def _shipping_service(account):
    from common.services.order_shipping_service import OrderShippingService

    return OrderShippingService(account.account_id, account.cookie)


def _publish_aux_service(account):
    from common.services.publish_aux_service import PublishAuxService

    return PublishAuxService(account.account_id, account.cookie)


# ==================== P1 收货地址修改 ====================


@router.post("/address-modify/info", response_model=ApiResponse)
async def address_modify_info(
    request: AddressModifyInfoRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """查买家是否申请了修改收货地址（`modify_status=WAITING` 表示待处理）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _address_service(account).get_address_modify_info(request.order_no), "获取改地址申请"
    )


@router.post("/address-modify/agree", response_model=ApiResponse)
async def address_modify_agree(
    request: AddressModifyDecisionRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """同意买家修改收货地址（deliver_id 来自 info 接口）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _address_service(account).agree_address_modify(request.order_no, request.deliver_id),
        "同意修改地址",
    )


@router.post("/address-modify/refuse", response_model=ApiResponse)
async def address_modify_refuse(
    request: AddressModifyDecisionRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """拒绝买家修改收货地址。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _address_service(account).refuse_address_modify(request.order_no, request.deliver_id),
        "拒绝修改地址",
    )


@router.post("/privacy-address", response_model=ApiResponse)
async def privacy_address(
    request: PrivacyAddressRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取订单的隐私收货地址（脱敏展示）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _address_service(account).get_privacy_address(request.order_no, request.page_source),
        "获取隐私地址",
    )


# ==================== P2 退货地址库 ====================


@router.post("/return-address/list", response_model=ApiResponse)
async def return_address_list(
    request: ReturnAddressListRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取退货地址列表（同意退货退款时选它）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(_address_service(account).list_return_addresses(), "获取退货地址")


@router.post("/return-address/detail", response_model=ApiResponse)
async def return_address_detail(
    request: ReturnAddressDetailRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取单个退货地址详情。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _address_service(account).get_return_address(request.contact_id), "获取退货地址详情"
    )


@router.post("/return-address/add", response_model=ApiResponse)
async def return_address_add(
    request: ReturnAddressSaveRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """新增退货地址。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(_address_service(account).add_return_address(request.address), "新增退货地址")


@router.post("/return-address/update", response_model=ApiResponse)
async def return_address_update(
    request: ReturnAddressSaveRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """更新退货地址（address 里需含 contactId）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _address_service(account).update_return_address(request.address), "更新退货地址"
    )


@router.post("/return-address/delete", response_model=ApiResponse)
async def return_address_delete(
    request: ReturnAddressDetailRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """删除退货地址。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _address_service(account).delete_return_address(request.contact_id), "删除退货地址"
    )


@router.post("/return-address/set-default", response_model=ApiResponse)
async def return_address_set_default(
    request: ReturnAddressDetailRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """设为默认退货地址。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _address_service(account).set_default_return_address(request.contact_id),
        "设置默认退货地址",
    )


# ==================== P2 发货地 ====================


@router.post("/delivery-place/detail", response_model=ApiResponse)
async def delivery_place_detail(
    request: ReturnAddressListRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取默认发货地（部分账号可能无权限）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(_address_service(account).get_delivery_place(), "获取发货地")


@router.post("/delivery-place/set", response_model=ApiResponse)
async def delivery_place_set(
    request: DeliveryPlaceSetRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """设置发货地。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(_address_service(account).set_delivery_place(request.place), "设置发货地")


# ==================== P2 发货与物流 ====================


@router.post("/consign/offline", response_model=ApiResponse)
async def consign_offline(
    request: ConsignOfflineRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """线下发货（填快递单号）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _shipping_service(account).consign_offline(
            request.order_infos, request.mail_no, request.cp_code, request.address_id
        ),
        "线下发货",
    )


@router.post("/consign/excel", response_model=ApiResponse)
async def consign_excel(
    request: ConsignExcelRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """Excel 批量发货（异步处理）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _shipping_service(account).consign_excel_offline(request.file_key), "Excel 批量发货"
    )


@router.post("/logistics/track", response_model=ApiResponse)
async def logistics_track(
    request: LogisticsTrackRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """查物流轨迹（传订单号或快递单号任一）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _shipping_service(account).query_logistics(request.trade_id, request.mail_no),
        "查询物流",
    )


@router.post("/timeline", response_model=ApiResponse)
async def order_timeline(
    request: OrderTimelineRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取订单的退款时间线。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _shipping_service(account).get_refund_timeline(request.order_no), "获取退款时间线"
    )


@router.post("/full-info", response_model=ApiResponse)
async def order_full_info(
    request: OrderTimelineRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取订单完整信息。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(_shipping_service(account).get_order_full_info(request.order_no), "获取订单信息")


@router.post("/unconsign-detail", response_model=ApiResponse)
async def unconsign_detail(
    request: OrderTimelineRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取未发货订单详情。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _shipping_service(account).get_unconsign_detail(request.order_no), "获取未发货详情"
    )


# ==================== P2 投诉赔付转账 ====================


@router.post("/complain/transfer", response_model=ApiResponse)
async def complain_transfer(
    request: ComplainTransferRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """创建投诉赔付转账单，返回业务单号（随后调 pay 拉起支付宝）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _shipping_service(account).create_complain_transfer(
            request.payee, request.complain_amount, request.complain_id
        ),
        "创建赔付转账",
    )


@router.post("/pay", response_model=ApiResponse)
async def order_pay(
    request: OrderPayRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """对支付单发起支付，返回支付宝跳转地址。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(_shipping_service(account).pay_order(request.order_id), "发起支付")


# ==================== P3 发布辅助与投诉补充 ====================


@router.post("/publish/categories", response_model=ApiResponse)
async def publish_categories(
    request: PublishAuxRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取发布可选类目（三级类目树）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(_publish_aux_service(account).get_publish_categories(**request.params), "获取类目")


@router.post("/publish/brands", response_model=ApiResponse)
async def publish_brands(
    request: PublishAuxRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取指定类目下的品牌（params 需含 channelCategoryId）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(_publish_aux_service(account).get_publish_brands(**request.params), "获取品牌")


@router.post("/publish/models", response_model=ApiResponse)
async def publish_models(
    request: PublishAuxRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取指定品牌下的型号。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(_publish_aux_service(account).get_publish_models(**request.params), "获取型号")


@router.post("/complain/revoke", response_model=ApiResponse)
async def complain_revoke(
    request: ComplainRevokeRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """撤销投诉申请。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _publish_aux_service(account).revoke_complaint(request.complain_id), "撤销投诉"
    )


@router.post("/complain/return-money-page", response_model=ApiResponse)
async def complain_return_money_page(
    request: OrderTimelineRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取投诉退款页面数据（赔付金额等）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _publish_aux_service(account).get_complaint_return_money_page(request.order_no),
        "获取投诉退款信息",
    )


class OrderCountRequest(BaseModel):
    cookie_id: str
    query_type: str = "REFUND"


@router.post("/count", response_model=ApiResponse)
async def order_count(
    request: OrderCountRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取订单计数（如待处理退款数）。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _shipping_service(account).get_order_count(request.query_type), "获取订单计数"
    )


@router.post("/close-reasons", response_model=ApiResponse)
async def close_reasons(
    request: OrderTimelineRequest,
    current_user: User = Depends(deps.get_current_active_user),
    account_service: AccountService = Depends(deps.get_account_service),
) -> ApiResponse:
    """取关闭订单的原因选项。"""
    owner_id, _ = resolve_owner_scope(current_user)
    account, error = await _load_account(owner_id, request.cookie_id, account_service)
    if error:
        return error
    return await _run(
        _shipping_service(account).get_close_reasons(request.order_no), "获取关闭原因"
    )
