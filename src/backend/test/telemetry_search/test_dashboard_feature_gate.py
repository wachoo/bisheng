from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bisheng.common.errcode.http_error import NotFoundError, UnAuthorizedError
from bisheng.telemetry_search.domain.services import dashboard as boards


@pytest.mark.parametrize(
    "method,args",
    [
        ("update_dashboard_title", (7, "new")),
        ("delete_dashboard", (7,)),
        ("copy_dashboard", (7, "new")),
        ("set_default_dashboard", (7,)),
        ("get_dashboard_detail", (7, True)),
        ("query_component_data", (7, "1", None)),
        ("update_dashboard_status", (7, None)),
        ("update_dashboard", (SimpleNamespace(id=7),)),
    ],
)
async def test_closed_rejects_advanced_board(monkeypatch, method, args):
    monkeypatch.setattr(boards, "is_commercial", lambda: False)
    board = SimpleNamespace(id=7, dashboard_type=boards.DashboardType.CUSTOM.value)
    monkeypatch.setattr(boards.DashboardDao, "get_one", AsyncMock(return_value=board))
    check = AsyncMock()
    monkeypatch.setattr(boards, "require_business_action", check)
    with pytest.raises((NotFoundError, UnAuthorizedError)):
        await getattr(boards.DashboardService(), method)(*args)
    check.assert_not_awaited()


async def test_reopening_keeps_authorization(monkeypatch):
    board = SimpleNamespace(id=7, dashboard_type=boards.DashboardType.PRESET_OSS.value)
    check = AsyncMock(side_effect=UnAuthorizedError())
    monkeypatch.setattr(boards, "require_business_action", check)
    for enabled in (False, True):
        monkeypatch.setattr(boards, "is_commercial", lambda enabled=enabled: enabled)
        if enabled:
            board.dashboard_type = boards.DashboardType.CUSTOM.value
        with pytest.raises(UnAuthorizedError):
            await boards.DashboardService()._require_action(board, "visible")
    assert check.await_count == 2


async def test_basic_preview_rejects_advanced_dataset(monkeypatch):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def sessions():
        yield None

    monkeypatch.setattr(boards, "is_commercial", lambda: False)
    board = SimpleNamespace(id=9, dashboard_type=boards.DashboardType.PRESET_OSS.value)
    monkeypatch.setattr(boards.DashboardDao, "get_one", AsyncMock(return_value=board))
    monkeypatch.setattr(boards, "require_business_action", AsyncMock())
    monkeypatch.setattr(boards, "get_async_db_session", sessions)
    monkeypatch.setattr(
        boards.DashboardDatasetRepositoryImpl,
        "find_one",
        AsyncMock(return_value=SimpleNamespace(is_commercial_only=True)),
    )
    component = SimpleNamespace(dashboard_id=9, dataset_code="premium")
    with pytest.raises(NotFoundError):
        await boards.DashboardService().query_component_data(9, None, component)
