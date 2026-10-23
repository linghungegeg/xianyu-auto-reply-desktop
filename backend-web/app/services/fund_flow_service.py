"""
资金流水服务

提供资金流水的查询功能
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from common.utils.pagination import build_pagination_response
from common.utils.time_utils import safe_isoformat


class FundFlowService:
    """资金流水服务类"""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_fund_flows_paginated(
        self,
        user_id: Optional[int] = None,
        flow_type: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        """分页获取资金流水列表
        
        Args:
            user_id: 用户ID，None表示查询所有（管理员）
            flow_type: 流水类型筛选（income/expense），空字符串表示全部
            page: 页码
            page_size: 每页数量
            
        Returns:
            分页数据字典
        """
        page = max(1, int(page or 1))
        page_size = max(1, min(int(page_size or 20), 100))
        offset = (page - 1) * page_size

        params: dict[str, Any] = {"limit": page_size, "offset": offset}
        flow_filters: list[str] = []
        order_filters: list[str] = [
            "NOT EXISTS ("
            "SELECT 1 FROM xy_fund_flows ff2 "
            "WHERE ff2.user_id = ro.user_id AND instr(ff2.description, ro.order_no) > 0"
            ")"
        ]
        if user_id is not None:
            flow_filters.append("ff.user_id = :user_id")
            order_filters.append("ro.user_id = :user_id")
            params["user_id"] = user_id
        if flow_type:
            flow_filters.append("ff.type = :flow_type")
            params["flow_type"] = flow_type

        union_sql = self._build_union_sql(flow_filters, order_filters, include_orders=flow_type in {"", "income"})
        count_result = await self.session.execute(
            text(f"SELECT COUNT(*) FROM ({union_sql}) AS flow_rows"),
            params,
        )
        total = int(count_result.scalar_one() or 0)

        result = await self.session.execute(
            text(f"{union_sql} ORDER BY sort_time DESC, id DESC LIMIT :limit OFFSET :offset"),
            params,
        )
        rows = result.mappings().all()

        return build_pagination_response(
            [self._row_to_dict(row) for row in rows],
            total,
            page,
            page_size,
        )

    def _build_union_sql(
        self,
        flow_filters: list[str],
        order_filters: list[str],
        include_orders: bool,
    ) -> str:
        flow_where = f"WHERE {' AND '.join(flow_filters)}" if flow_filters else ""
        order_where = f"WHERE {' AND '.join(order_filters)}" if order_filters else ""
        flow_sql = f"""
            SELECT
                'fund_flow' AS source,
                ff.id AS id,
                ff.user_id AS user_id,
                ff.type AS type,
                ff.amount AS amount,
                ff.balance_before AS balance_before,
                ff.balance_after AS balance_after,
                ff.order_id AS order_id,
                ff.dock_record_id AS dock_record_id,
                ff.description AS description,
                ff.created_at AS created_at,
                ff.created_at AS sort_time,
                ro.order_no AS order_no,
                ro.payment_method AS payment_method,
                ro.status AS payment_status,
                ro.paid_at AS paid_at,
                ro.trade_no AS trade_no,
                u.username AS username
            FROM xy_fund_flows ff
            LEFT JOIN xy_users u ON u.id = ff.user_id
            LEFT JOIN xy_recharge_orders ro
                ON ff.user_id = ro.user_id AND instr(ff.description, ro.order_no) > 0
            {flow_where}
        """
        if not include_orders:
            return flow_sql

        order_sql = f"""
            SELECT
                'recharge_order' AS source,
                ro.id AS id,
                ro.user_id AS user_id,
                'income' AS type,
                ro.amount AS amount,
                NULL AS balance_before,
                NULL AS balance_after,
                ro.id AS order_id,
                NULL AS dock_record_id,
                ro.order_no AS description,
                ro.created_at AS created_at,
                COALESCE(ro.paid_at, ro.created_at) AS sort_time,
                ro.order_no AS order_no,
                ro.payment_method AS payment_method,
                ro.status AS payment_status,
                ro.paid_at AS paid_at,
                ro.trade_no AS trade_no,
                u.username AS username
            FROM xy_recharge_orders ro
            LEFT JOIN xy_users u ON u.id = ro.user_id
            {order_where}
        """
        return f"{flow_sql} UNION ALL {order_sql}"

    def _row_to_dict(self, row: Any) -> Dict[str, Any]:
        """将资金流水/充值订单合并记录转换为字典。"""
        return {
            "source": row.get("source"),
            "id": row.get("id"),
            "user_id": row.get("user_id"),
            "type": row.get("type"),
            "amount": row.get("amount"),
            "balance_before": row.get("balance_before"),
            "balance_after": row.get("balance_after"),
            "order_id": row.get("order_id"),
            "dock_record_id": row.get("dock_record_id"),
            "description": row.get("description"),
            "order_no": row.get("order_no"),
            "payment_method": row.get("payment_method"),
            "payment_status": row.get("payment_status"),
            "paid_at": safe_isoformat(row.get("paid_at")),
            "trade_no": row.get("trade_no"),
            "username": row.get("username"),
            "created_at": safe_isoformat(row.get("created_at")),
        }
