from contextlib import asynccontextmanager
from datetime import date, datetime
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from bisheng.common.errcode.company_board import BoardLedgerInvalidError
from bisheng.company_board.domain.models.ledger import BoardLedger
from bisheng.company_board.domain.models.supplement import BoardSupplement
from bisheng.company_board.domain.repositories import space_attribution as rules
from bisheng.company_board.domain.services import knowledge_progress as progress
from bisheng.database.models.department import Department
from bisheng.knowledge.domain.models.department_knowledge_space import DepartmentKnowledgeSpace
from bisheng.knowledge.domain.models.knowledge import AuthTypeEnum, Knowledge
from bisheng.knowledge.domain.repositories import space_status as status


@pytest.fixture
async def db_scope(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        for model in (Department, BoardLedger, BoardSupplement, Knowledge, DepartmentKnowledgeSpace):
            await conn.run_sync(model.__table__.create)

    @asynccontextmanager
    async def session():
        async with AsyncSession(engine) as db:
            yield db

    monkeypatch.setattr(progress, "get_async_db_session", session)
    monkeypatch.setattr(progress, "knowledge_targets", AsyncMock(return_value=[]))
    monkeypatch.setattr(status, "get_async_db_session", session)
    async with session() as db:
        for ident, name, parent, tenant in [
            (1, "葛洲坝供应链公司", None, 1),
            (2, "计划", 1, 1),
            (3, "采购", 1, 1),
            (4, "子部门", 2, 1),
            (5, "外部", None, 2),
        ]:
            db.add(Department(id=ident, tenant_id=tenant, dept_id=str(ident), name=name, parent_id=parent))
        for ident, tenant, dept in [(11, 1, 4), (12, 1, 3), (13, 1, None), (14, 2, 5)]:
            db.add(
                Knowledge(
                    id=ident,
                    tenant_id=tenant,
                    name=str(ident),
                    type=3,
                    description="private",
                    auth_type=AuthTypeEnum.PRIVATE,
                    create_time=datetime(2026, 2, 1),
                )
            )
            if dept:
                db.add(
                    DepartmentKnowledgeSpace(
                        tenant_id=tenant, department_id=dept, space_id=ident, is_hidden=ident == 12
                    )
                )
        await db.commit()
    try:
        yield session
    finally:
        await engine.dispose()


async def test_bulk_department_rules_and_space_override(db_scope):
    feb, march = date(2026, 2, 1), date(2026, 3, 1)
    payload = {"topic": "one", "topic_name": "一", "knowledge_category_id": "a", "knowledge_category_name": "采购"}
    override = {
        **payload,
        "topic": "two",
        "topic_name": "二",
        "knowledge_category_id": "b",
        "knowledge_category_name": "档案",
    }
    async with db_scope() as db:
        assert await rules.write_rules(db, 1, 1, feb, "department", [2, 3], payload) == 2
        assert await rules.write_rules(db, 1, 1, feb, "department", [2, 3], payload) == 0
        assert await rules.write_rules(db, 1, 1, march, "space", [11], override) == 1
        for scope, ids in [("space", [12, 14]), ("department", [3, 4]), ("department", [3, 5])]:
            with pytest.raises(BoardLedgerInvalidError):
                await rules.write_rules(db, 1, 1, march, scope, ids, override)
    catalog = [{"id": f"knowledge:{ident}", "kind": "knowledge"} for ident in (11, 12, 13)]
    feb_counts = await progress.knowledge_progress(1, 2026, feb, catalog)
    assert {r["name"]: r["completed"] for r in feb_counts} == {"采购": 2, "其他": 1}
    march_counts = await progress.knowledge_progress(1, 2026, march, catalog)
    assert [row["knowledge_category_name"] for row in catalog] == ["档案", "采购", "其他"]
    assert sum(row["completed"] for row in march_counts) == 3
    async with db_scope() as db:
        assert await rules.write_rules(db, 1, 1, march, "space", [11], {}) == 1
    await progress.knowledge_progress(1, 2026, march, catalog)
    assert catalog[0]["knowledge_category_name"] == "采购"


async def test_inventory_projects_status_in_current_tenant_only(db_scope):
    rows = await status.space_status(1)
    assert [r["id"] for r in rows] == [11, 12]
    assert [r["id"] for r in await status.space_status(1, include_hidden=False)] == [11]
    assert rows[1]["is_hidden"] and rows[0]["department_name"] == "子部门"
    assert set(rows[0]) == {
        "id",
        "name",
        "state",
        "auth_type",
        "department_id",
        "department_name",
        "is_released",
        "is_hidden",
        "space_kind",
        "approval_enabled",
        "sensitive_check_enabled",
    }
    assert [r["id"] for r in await status.space_status(1, department_only=False)] == [11, 12, 13]
