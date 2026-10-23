from __future__ import annotations

import unittest
from datetime import datetime
from unittest.mock import patch

from common.services import risk_control_log_query_service as service


class _ExecuteResult:
    def __init__(self, *, rowcount: int | None = None, scalar_value: bool | None = None) -> None:
        self.rowcount = rowcount
        self._scalar_value = scalar_value

    def scalar(self):
        return self._scalar_value


class _Session:
    def __init__(self, results: list[_ExecuteResult]) -> None:
        self.results = results
        self.commits = 0
        self.statements = []

    async def execute(self, statement):
        self.statements.append(statement)
        return self.results.pop(0)

    async def commit(self) -> None:
        self.commits += 1


class _SessionContext:
    def __init__(self, session: _Session) -> None:
        self.session = session

    async def __aenter__(self) -> _Session:
        return self.session

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False


class RiskControlProcessingTests(unittest.IsolatedAsyncioTestCase):
    async def test_stale_processing_log_is_closed_before_conflict_check(self) -> None:
        session = _Session(
            [
                _ExecuteResult(rowcount=1),
                _ExecuteResult(scalar_value=False),
            ]
        )

        with patch.object(service, "async_session_maker", return_value=_SessionContext(session)):
            with patch.object(service, "get_beijing_now_naive", return_value=datetime(2026, 8, 15, 12, 0, 0)):
                result = await service.check_account_processing_risk_control_log(
                    "account-1",
                    stale_timeout_seconds=60,
                    max_attempts=1,
                )

        self.assertTrue(result.success)
        self.assertFalse(result.has_processing)
        self.assertEqual(session.commits, 1)
        self.assertIn("已结束1条超时风控任务", result.message)

    async def test_current_processing_log_still_blocks(self) -> None:
        session = _Session(
            [
                _ExecuteResult(rowcount=0),
                _ExecuteResult(scalar_value=True),
            ]
        )

        with patch.object(service, "async_session_maker", return_value=_SessionContext(session)):
            result = await service.check_account_processing_risk_control_log(
                "account-1",
                stale_timeout_seconds=600,
                max_attempts=1,
            )

        self.assertTrue(result.success)
        self.assertTrue(result.has_processing)
        self.assertEqual(session.commits, 0)
        self.assertEqual(result.message, "账号已有处理中的风控任务")


if __name__ == "__main__":
    unittest.main()
