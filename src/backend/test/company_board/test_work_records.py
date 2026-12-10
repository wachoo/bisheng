from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Column, Integer, MetaData, String, Table
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.company_board.api.work_records import router
from bisheng.company_board.domain.models.feedback import BoardRating
from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.company_board.domain.repositories import activity_trends
from bisheng.company_board.domain.repositories import work_records as repository
from bisheng.company_board.domain.schemas.work_records import WorkRecordQuery
from bisheng.company_board.domain.services import work_records as service
from bisheng.database.models.department import Department
from bisheng.database.models.flow import Flow


@pytest.fixture
async def records(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")
    sessions = async_sessionmaker(engine)
    directory = Table(
        repository.employee.name,
        MetaData(),
        Column("id", String, primary_key=True),
        Column("tenant_id", Integer),
        Column("name", String),
        Column("status", Integer),
        Column("is_delete", Integer),
    )
    async with engine.begin() as conn:
        await conn.run_sync(BoardRuntimeEvent.__table__.create)
        await conn.run_sync(BoardRating.__table__.create)
        await conn.run_sync(Department.__table__.create)
        await conn.run_sync(Flow.__table__.create)
        await conn.run_sync(directory.create)
        await conn.execute(
            directory.insert(),
            [
                {"id": "employee", "tenant_id": 1, "name": "采购助手", "status": 2, "is_delete": 0},
                {"id": "other-employee", "tenant_id": 2, "name": "其他租户资产", "status": 2, "is_delete": 0},
            ],
        )
    monkeypatch.setattr(repository, "get_async_db_session", sessions)
    try:
        yield sessions
    finally:
        await engine.dispose()


def event(key, kind, at, *, status="success", tenant=1, asset="employee", **values):
    return BoardRuntimeEvent(
        id=key,
        run_id=key,
        kind=kind,
        status=status,
        tenant_id=tenant,
        asset_id=asset,
        user_id=1,
        occurred_at=at,
        **values,
    )


def test_beijing_date_range():
    now = datetime(2026, 12, 1, 17)
    assert service.work_record_window(WorkRecordQuery(), now) == (None, now)
    assert service.work_record_window(WorkRecordQuery(start_date=date(2026, 1, 1), end_date=date(2026, 1, 1)), now) == (
        datetime(2025, 12, 31, 16),
        datetime(2026, 1, 1, 16),
    )
    assert service.work_record_window(WorkRecordQuery(end_date=date.max), now) == (None, now)


async def test_details_through_http_with_paging_cutoff_and_tenant_isolation(records, monkeypatch):
    at = datetime(2026, 1, 1)
    previous = datetime(2025, 12, 31, 15, 59)
    later = datetime(2026, 1, 1, 16)
    async with records.begin() as session:
        session.add_all(
            [
                event("earlier", "employee", previous, active_seconds=40),
                event("a", "employee", at, status="failed", active_seconds=0),
                event("b", "employee", at, active_seconds=4.8),
                event("c", "employee", at, asset="other-employee"),
                event("d", "employee", at, status="cancelled", active_seconds=10),
                event("private", "employee", at, tenant=2, active_seconds=100),
                event("file", "file", at, output_category="image"),
                event("version", "version", later, output_category="page"),
                event("manifest", "version_member", later, member_file_id="file"),
            ]
        )
    app = FastAPI()
    app.include_router(router)
    user = SimpleNamespace(tenant_id=1)
    app.dependency_overrides[UserPayload.get_login_user] = lambda: user
    access = AsyncMock()
    monkeypatch.setattr(service, "require_access", access)
    params = {"start_date": "2026-01-01", "end_date": "2026-01-01", "page_size": 2}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        result = (await client.get("/work-hours", params=params)).json()["data"]
        assert (result["total"], result["timed_runs"], result["active_seconds"], result["deliverables"]) == (
            3,
            2,
            4.8,
            1,
        )
        assert [(r["employee_name"], r["active_seconds"]) for r in result["data"]] == [(None, None), ("采购助手", 4.8)]
        assert result["data"][1]["ended_at"] == "2026-01-01T00:00:00+00:00"
        assert set(result["data"][0]) == {"employee_name", "active_seconds", "status", "ended_at"}
        second = (await client.get("/work-hours", params={**params, "page": 2})).json()["data"]
        assert len(second["data"]) == 1 and second["data"][0]["active_seconds"] == 0
        assert (await client.get("/work-hours")).json()["data"]["active_seconds"] == 44.8
        output = (await client.get("/deliverables", params=params)).json()["data"]
        assert output["total"] == output["deliverables"] == 1
        assert output["categories"] == [{"category": "image", "count": 1}]
        assert output["data"][0]["kind"] == "file"
        cumulative = (await client.get("/deliverables")).json()["data"]
        assert cumulative["total"] == 1 and cumulative["data"][0]["kind"] == "version"
        assert (await client.get("/work-hours", params={**params, "start_date": "2026-02-01"})).status_code == 422
        assert (await client.get("/deliverables", params={"page_size": 101})).status_code == 422
        assert (await client.get("/work-hours", params={"start_date": "not-a-date"})).status_code == 422
    access.assert_awaited_with(user, "lead")


async def test_unknown_and_zero_and_unresolved_manifest(records):
    at = datetime(2025, 10, 1)
    end = datetime(2025, 11, 1)
    empty = await repository.work_hour_page(1, None, end, 0, 20)
    assert empty["active_seconds"] is None and empty["deliverables"] is None
    async with records.begin() as session:
        session.add(event("zero", "employee", at, active_seconds=0))
    measured = await repository.work_hour_page(1, None, end, 0, 20)
    assert measured["active_seconds"] == 0 and measured["deliverables"] == 0
    async with records.begin() as session:
        session.add_all([event("old", "version_member", at), event("v", "version", at), event("f", "file", at)])
    uncertain = await repository.deliverable_page(1, None, end, 0, 20)
    assert uncertain["deliverables"] == 1 and uncertain["files_known"] is False
    assert uncertain["total"] == 1 and uncertain["data"][0]["kind"] == "version"


async def test_delivery_time_is_beijing_bucketed_and_undated_only_in_all_range(records):
    cutoff = datetime(2026, 1, 1, 16)
    at = datetime(2025, 12, 31, 15, 59)
    async with records.begin() as session:
        session.add_all(
            [
                event("known", "file", at, output_source="workflow", output_category="word", output_time_known=True),
                event("undated", "file", at, output_source="workbench", output_category="pdf", output_time_known=False),
            ]
        )
    all_records = await repository.deliverable_page(1, None, cutoff, 0, 20)
    assert all_records["deliverables"] == 2
    entries = {row["source"]: row for row in all_records["data"]}
    assert entries["workflow"]["occurred_at"] == "2025-12-31T15:59:00+00:00"
    assert entries["workbench"]["occurred_at"] is None
    december = await repository.deliverable_page(1, datetime(2025, 11, 30, 16), datetime(2025, 12, 31, 16), 0, 20)
    assert december["deliverables"] == 1 and december["data"][0]["category"] == "word"


async def test_verified_outputs_survive_unresolvable_old_manifest(records):
    at = datetime(2025, 12, 1)
    end = datetime(2026, 1, 1)
    async with records.begin() as session:
        session.add_all(
            [
                event("old-member", "version_member", at),
                event("old-file", "file", at, output_category="document"),
                event("verified", "file", at, output_source="workbench", output_category="pdf", output_time_known=True),
            ]
        )
    output = await repository.deliverable_page(1, at, end, 0, 20)
    assert output["deliverables"] == 1 and output["files_known"] is False
    assert output["categories"] == [{"category": "pdf", "count": 1}]
    trend, unknown = activity_trends.trend_query(1, [(1, at, end)], {})
    async with records() as session:
        rows = (await session.execute(trend)).mappings().all()
        assert (await session.scalar(unknown)) == at
    assert [(row["output_category"], row["successful"]) for row in rows] == [("pdf", 1)]
