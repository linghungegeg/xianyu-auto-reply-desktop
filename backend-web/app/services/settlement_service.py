"""
结算服务

功能：
1. 创建提现结算记录
2. 查询当前用户结算记录列表
"""
from __future__ import annotations

import hashlib
import hmac
import logging
from decimal import Decimal
from typing import Any, Dict

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from common.models.fund_flow import FundFlow
from common.models.settlement_record import SettlementRecord
from common.models.user_setting import UserSetting
from common.models.user import User
from common.models.system_setting import SystemSetting
from common.utils.pagination import (
    build_pagination_response,
    execute_paginated_with_filters,
)
from common.utils.time_utils import safe_isoformat

logger = logging.getLogger(__name__)

BALANCE_KEY = 'balance'
ALIPAY_ID_KEY = 'alipay_id'
ALIPAY_NAME_KEY = 'alipay_name'
WITHDRAW_NOTIFY_EMAIL_KEY = 'withdraw.notify_email'
WITHDRAW_MIN_AMOUNT_KEY = 'withdraw.min_amount'


class SettlementService:
    """结算服务"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_withdraw_record(self, user_id: int, amount: str) -> Dict[str, Any]:
        """创建提现记录，状态默认为待审核，并同步扣减余额与写入流水"""
        # 校验系统是否配置了提现通知邮箱
        notify_email = await self._get_withdraw_notify_email()
        if not notify_email:
            return {'success': False, 'message': '系统未配置提现通知邮箱，暂时无法提现，请联系管理员'}
        
        try:
            withdraw_amount = Decimal((amount or '').strip())
        except Exception:
            return {'success': False, 'message': '提现金额格式不正确'}

        if withdraw_amount <= Decimal('0'):
            return {'success': False, 'message': '提现金额必须大于0'}

        lock_stmt = select(UserSetting).where(
            UserSetting.user_id == user_id,
            UserSetting.key == BALANCE_KEY,
        ).with_for_update()
        balance_result = await self.session.execute(lock_stmt)
        balance_setting = balance_result.scalar_one_or_none()

        alipay_stmt = select(UserSetting).where(
            UserSetting.user_id == user_id,
            UserSetting.key == ALIPAY_ID_KEY,
        )
        alipay_result = await self.session.execute(alipay_stmt)
        alipay_setting = alipay_result.scalar_one_or_none()
        alipay_id = (alipay_setting.value if alipay_setting else '').strip()

        name_stmt = select(UserSetting).where(
            UserSetting.user_id == user_id,
            UserSetting.key == ALIPAY_NAME_KEY,
        )
        name_result = await self.session.execute(name_stmt)
        name_setting = name_result.scalar_one_or_none()
        alipay_name = (name_setting.value if name_setting else '').strip()

        if not alipay_id or not alipay_name:
            return {'success': False, 'message': '请先绑定支付宝账号和收款姓名'}

        try:
            balance_before = Decimal((balance_setting.value if balance_setting else '0').strip() or '0')
        except Exception:
            return {'success': False, 'message': '当前余额数据异常，请联系管理员处理'}

        if withdraw_amount > Decimal('10000'):
            return {'success': False, 'message': '单次提现金额不能超过10000元'}

        # 校验最低提现金额
        min_amount_stmt = select(SystemSetting).where(SystemSetting.key == WITHDRAW_MIN_AMOUNT_KEY)
        min_amount_result = await self.session.execute(min_amount_stmt)
        min_amount_setting = min_amount_result.scalar_one_or_none()
        min_amount_str = (min_amount_setting.value if min_amount_setting else '').strip()
        if min_amount_str:
            try:
                min_amount = Decimal(min_amount_str)
                if min_amount > Decimal('0') and withdraw_amount < min_amount:
                    return {'success': False, 'message': f'提现金额不能低于最低提现金额 ¥{min_amount}'}
            except Exception:
                pass

        if withdraw_amount > balance_before:
            return {'success': False, 'message': '提现金额不能大于当前余额'}

        balance_after = balance_before - withdraw_amount

        if balance_setting:
            balance_setting.value = str(balance_after)
        else:
            balance_setting = UserSetting(
                user_id=user_id,
                key=BALANCE_KEY,
                value=str(balance_after),
                description='用户余额',
            )
            self.session.add(balance_setting)

        record = SettlementRecord(
            user_id=user_id,
            alipay_id=alipay_id,
            alipay_name=alipay_name,
            payment_type='alipay',
            payment_qrcode=None,
            amount=str(withdraw_amount),
            status='pending_review',
            remark='用户发起提现申请',
        )
        self.session.add(record)
        await self.session.flush()

        flow = FundFlow(
            user_id=user_id,
            type='expense',
            amount=str(withdraw_amount),
            balance_before=str(balance_before),
            balance_after=str(balance_after),
            description=f'余额提现申请，结算记录ID: {record.id}',
        )
        self.session.add(flow)

        await self.session.commit()
        await self.session.refresh(record)

        logger.info(
            f"提现申请创建成功: 用户={user_id}, 金额={withdraw_amount}, "
            f"余额: {balance_before} -> {balance_after}, 结算记录ID={record.id}"
        )

        # 异步发送提现通知邮件（不阻塞主流程）
        try:
            import asyncio
            from app.services.email_service import send_withdraw_notification_email
            
            # 获取用户名
            user_result = await self.session.execute(
                select(User).where(User.id == user_id)
            )
            user = user_result.scalar_one_or_none()
            username = user.username if user else f"用户{user_id}"
            
            # 创建后台任务发送邮件
            asyncio.create_task(
                send_withdraw_notification_email(
                    user_id=user_id,
                    username=username,
                    amount=str(withdraw_amount),
                    alipay_id=alipay_id,
                    alipay_name=alipay_name,
                    record_id=record.id,
                    balance_after=str(balance_after),
                )
            )
            logger.info(f"提现通知邮件任务已创建: 用户={username}, 金额={withdraw_amount}")
        except Exception as e:
            # 邮件发送失败不影响提现主流程
            logger.warning(f"创建提现通知邮件任务失败: {e}")

        return {
            'success': True,
            'message': '提现申请已提交，等待审核',
            'data': {
                'id': record.id,
                'amount': record.amount,
                'status': record.status,
                'alipay_id': record.alipay_id,
                'alipay_name': record.alipay_name,
                'balance': str(balance_after),
                'created_at': safe_isoformat(record.created_at),
            },
        }

    async def get_settlement_records(self, user_id: int, page: int, page_size: int) -> Dict[str, Any]:
        """分页查询结算记录，按创建时间倒序"""
        page = max(page, 1)
        page_size = page_size if page_size in (10, 20, 50, 100) else 20

        records, total = await execute_paginated_with_filters(
            self.session,
            SettlementRecord,
            filters=[SettlementRecord.user_id == user_id],
            order_by=[desc(SettlementRecord.created_at), desc(SettlementRecord.id)],
            page=page,
            page_size=page_size,
        )

        items = [
            {
                'id': item.id,
                'alipay_id': item.alipay_id,
                'alipay_name': item.alipay_name,
                'payment_type': item.payment_type,
                'payment_qrcode': item.payment_qrcode,
                'amount': item.amount,
                'status': item.status,
                'remark': item.remark,
                'reject_reason': item.reject_reason,
                'created_at': safe_isoformat(item.created_at),
                'updated_at': safe_isoformat(item.updated_at),
            }
            for item in records
        ]

        return {
            'success': True,
            'data': build_pagination_response(items, total, page, page_size),
        }

    async def get_admin_settlement_records(
        self,
        page: int,
        page_size: int,
        status: str = '',
    ) -> Dict[str, Any]:
        """管理员分页查询全部提现记录"""
        page = max(page, 1)
        page_size = page_size if page_size in (10, 20, 50, 100) else 20
        offset = (page - 1) * page_size
        status_value = (status or '').strip()

        filters = []
        if status_value:
            filters.append(SettlementRecord.status == status_value)

        total_stmt = select(func.count()).select_from(SettlementRecord)
        data_stmt = (
            select(SettlementRecord, User.username)
            .join(User, User.id == SettlementRecord.user_id, isouter=True)
            .order_by(desc(SettlementRecord.created_at), desc(SettlementRecord.id))
            .limit(page_size)
            .offset(offset)
        )
        if filters:
            total_stmt = total_stmt.where(*filters)
            data_stmt = data_stmt.where(*filters)

        total = int((await self.session.execute(total_stmt)).scalar() or 0)
        rows = (await self.session.execute(data_stmt)).all()
        items = [
            {
                'id': record.id,
                'user_id': record.user_id,
                'username': username,
                'alipay_id': record.alipay_id,
                'alipay_name': record.alipay_name,
                'amount': record.amount,
                'status': record.status,
                'remark': record.remark,
                'reject_reason': record.reject_reason,
                'created_at': safe_isoformat(record.created_at),
                'updated_at': safe_isoformat(record.updated_at),
            }
            for record, username in rows
        ]

        return {
            'success': True,
            'data': build_pagination_response(items, total, page, page_size),
        }

    async def update_admin_settlement_status(
        self,
        record_id: int,
        status: str,
        remark: str = '',
        reject_reason: str = '',
    ) -> Dict[str, Any]:
        """管理员更新提现状态"""
        status_value = (status or '').strip()
        allowed_statuses = {'pending_review', 'approved', 'rejected', 'paid'}
        if status_value not in allowed_statuses:
            return {'success': False, 'message': '无效的提现状态'}

        stmt = select(SettlementRecord).where(SettlementRecord.id == record_id).with_for_update()
        result = await self.session.execute(stmt)
        record = result.scalar_one_or_none()
        if not record:
            return {'success': False, 'message': '提现记录不存在'}

        if record.status == 'paid' and status_value != 'paid':
            return {'success': False, 'message': '已打款记录不能回退状态'}

        if status_value == 'rejected' and not (reject_reason or '').strip():
            return {'success': False, 'message': '拒绝提现时必须填写拒绝原因'}

        record.status = status_value
        record.reject_reason = (reject_reason or '').strip() if status_value == 'rejected' else None
        admin_remark = (remark or '').strip()
        if admin_remark:
            record.remark = f"{record.remark or ''}\n{admin_remark}".strip()

        await self.session.commit()
        await self.session.refresh(record)

        return {
            'success': True,
            'message': '提现状态已更新',
            'data': {
                'id': record.id,
                'status': record.status,
                'reject_reason': record.reject_reason,
                'remark': record.remark,
                'updated_at': safe_isoformat(record.updated_at),
            },
        }

    async def _get_withdraw_notify_email(self) -> str:
        """获取提现通知邮箱配置"""
        stmt = select(SystemSetting).where(SystemSetting.key == WITHDRAW_NOTIFY_EMAIL_KEY)
        result = await self.session.execute(stmt)
        setting = result.scalar_one_or_none()
        return (setting.value if setting else '').strip()


async def get_withdraw_notify_email() -> str:
    """获取提现通知邮箱配置（独立函数，供邮件服务调用）"""
    from common.db.session import async_session_maker
    
    async with async_session_maker() as session:
        stmt = select(SystemSetting).where(SystemSetting.key == WITHDRAW_NOTIFY_EMAIL_KEY)
        result = await session.execute(stmt)
        setting = result.scalar_one_or_none()
        return (setting.value if setting else '').strip()


def generate_review_token(record_id: int, action: str) -> str:
    """生成提现审核令牌，用于校验邮件中的审核链接

    安全设计：
    - 使用运行期 JWT 密钥（security.jwt_secret_key，由数据库统一托管的强随机值，
      不存在于源码中）作为 HMAC 密钥，避免硬编码密钥被任何能读到源码的人伪造令牌；
    - 采用 HMAC-SHA256 签名，取前 32 个十六进制字符。

    Args:
        record_id: 结算记录ID
        action: 审核动作（approve/reject）

    Returns:
        令牌字符串
    """
    secret = get_settings().jwt_secret_key.encode()
    data = f"{record_id}:{action}".encode()
    return hmac.new(secret, data, hashlib.sha256).hexdigest()[:32]


def verify_review_token(record_id: int, action: str, token: str) -> bool:
    """校验提现审核令牌（使用常量时间比较，防止时序攻击）

    Args:
        record_id: 结算记录ID
        action: 审核动作
        token: 待校验的令牌

    Returns:
        是否校验通过
    """
    expected = generate_review_token(record_id, action)
    return hmac.compare_digest(expected, token or "")


async def review_withdraw_record(record_id: int, action: str, token: str, reject_reason: str = '') -> Dict[str, Any]:
    """审核提现记录（通过或拒绝）
    
    Args:
        record_id: 结算记录ID
        action: 审核动作（approve/reject）
        token: 审核令牌
    
    Returns:
        审核结果
    """
    from common.db.session import async_session_maker
    
    # 验证令牌
    if not verify_review_token(record_id, action, token):
        return {'success': False, 'message': '无效的审核令牌'}
    
    # 验证动作
    if action not in ('approve', 'reject'):
        return {'success': False, 'message': '无效的审核动作'}
    
    async with async_session_maker() as session:
        # 查询记录
        stmt = select(SettlementRecord).where(SettlementRecord.id == record_id)
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        
        if not record:
            return {'success': False, 'message': '结算记录不存在'}
        
        if record.status != 'pending_review':
            status_map = {
                'approved': '已通过',
                'rejected': '已拒绝',
                'paid': '已打款',
            }
            current_status = status_map.get(record.status, record.status)
            return {'success': False, 'message': f'该记录已处理，当前状态：{current_status}'}
        
        # 更新状态
        if action == 'approve':
            record.status = 'approved'
            record.remark = (record.remark or '') + '\n管理员已通过审核'
            message = '提现申请已通过审核'
        else:
            record.status = 'rejected'
            record.remark = (record.remark or '') + '\n管理员已拒绝审核'
            if reject_reason:
                record.reject_reason = reject_reason.strip()
            # 扣减流水在用户点击提现时已确定，拒绝不退还余额
            message = '提现申请已拒绝'
        
        await session.commit()
        logger.info(f"提现审核完成: 记录ID={record_id}, 动作={action}")
        
        return {
            'success': True,
            'message': message,
            'data': {
                'id': record.id,
                'status': record.status,
                'amount': record.amount,
            }
        }
