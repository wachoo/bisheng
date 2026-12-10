from contextlib import asynccontextmanager
from datetime import date

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.errcode.base import BaseErrorCode
from bisheng.company_board.api.router import router
from bisheng.company_board.domain.models.ledger import BoardLedger
from bisheng.company_board.domain.models.supplement import BoardSupplement
from bisheng.database.models.app import App
from bisheng.database.models.assistant import Assistant
from bisheng.database.models.department import Department, UserDepartment
from bisheng.database.models.flow import Flow
from bisheng.knowledge.domain.models.department_knowledge_space import DepartmentKnowledgeSpace
from bisheng.knowledge.domain.models.knowledge import Knowledge
from bisheng.linsight.domain.models.linsight_skill import LinsightSkill
from bisheng.tool.domain.const import ToolPresetType
from bisheng.tool.domain.models.gpts_tools import GptsTools, GptsToolsType


@pytest.fixture
async def asset_client(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        for model in (
            Department,
            UserDepartment,
            BoardLedger,
            BoardSupplement,
            Assistant,
            Flow,
            App,
            Knowledge,
            DepartmentKnowledgeSpace,
            LinsightSkill,
            GptsToolsType,
            GptsTools,
        ):
            await conn.run_sync(model.__table__.create)

    @asynccontextmanager
    async def session():
        async with AsyncSession(engine) as db:
            yield db

    async with session() as db:
        db.add_all(
            [
                Department(id=10, dept_id="company", name="葛洲坝供应链公司", tenant_id=1),
                Department(id=11, dept_id="buying", name="采购", parent_id=10, tenant_id=1),
                Department(id=12, dept_id="planning", name="计划", parent_id=11, tenant_id=1),
                Department(id=13, dept_id="retired", name="停用", parent_id=11, tenant_id=1, status="inactive"),
                Department(id=14, dept_id="standalone", name="跨板块部门", tenant_id=1),
                Department(id=15, dept_id="removed-dept", name="已删除部门", tenant_id=1, is_deleted=1),
                Department(id=20, dept_id="other", name="外部租户", tenant_id=2),
                UserDepartment(id=1, user_id=44, department_id=11, is_primary=1),
                UserDepartment(id=2, user_id=45, department_id=12, is_primary=1),
                UserDepartment(id=3, user_id=46, department_id=14, is_primary=1),
                Assistant(id="draft", tenant_id=1, name="测试员工", user_id=44),
                Assistant(id="external", tenant_id=2, name="外部员工", user_id=44),
                Assistant(id="removed", tenant_id=1, name="删除员工", is_delete=1),
                Flow(id="flow-draft", tenant_id=1, name="测试工作流"),
                App(id="app-draft", slug="app-draft", tenant_id=1, name="测试应用", owner_user_id=46, state="draft"),
                Knowledge(id=1, tenant_id=1, name="测试知识库", type=0),
                Knowledge(id=2, tenant_id=1, name="测试知识空间", type=3),
                DepartmentKnowledgeSpace(id=1, tenant_id=1, department_id=12, space_id=2),
                LinsightSkill(
                    id=1, tenant_id=1, name="test-public", description="private detail", object_path="public"
                ),
                LinsightSkill(
                    id=2,
                    tenant_id=1,
                    name="test-personal",
                    description="private detail",
                    object_path="personal",
                    owner_user_id=45,
                    enabled=False,
                ),
                GptsToolsType(id=1, tenant_id=1, name="工具组"),
                GptsTools(id=1, tenant_id=1, name="测试工具", tool_key="test-tool", type=1),
                GptsToolsType(id=2, tenant_id=1, name="MCP", is_preset=ToolPresetType.MCP.value),
                GptsTools(
                    id=2,
                    tenant_id=1,
                    name="mcp-test",
                    tool_key="mcp-test",
                    type=2,
                    is_preset=ToolPresetType.MCP.value,
                    extra='{"title":"测试 MCP"}',
                ),
            ]
        )
        await db.commit()

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")

    @app.exception_handler(BaseErrorCode)
    async def business_error(request, exc):
        return JSONResponse(exc.return_resp_instance().model_dump())

    actor = UserPayload(user_id=1, user_role=[], tenant_id=1, is_global_super=True)
    app.dependency_overrides[UserPayload.get_login_user] = lambda: actor

    def switch_actor(user):
        nonlocal actor
        actor = user

    # Patch only the database connection. HTTP routing and transaction behavior are real.
    import bisheng.company_board.domain.services.asset_departments as service

    monkeypatch.setattr(service, "get_async_db_session", session)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        yield client, switch_actor, session
    await engine.dispose()


PATH = "/api/v1/company-boards/asset-departments"
ACCESS = "/api/v1/company-boards/access"


async def test_inventory_contains_unpublished_and_personal_assets(asset_client):
    client, _, _ = asset_client
    for kind, expected in {
        "employee": {"assistant:draft", "flow:flow-draft", "app:app-draft"},
        "knowledge": {"knowledge:1", "knowledge:2"},
        "skill": {"skill:1", "skill:2"},
        "tool": {"tool:1", "tool:2"},
    }.items():
        response = await client.get(PATH, params={"kind": kind})
        assert response.status_code == 200
        data = response.json()["data"]
        assert {item["id"] for item in data["items"]} == expected
        assert data["total"] == len(expected)
        assert [department["id"] for department in data["departments"]] == [10, 11, 12, 14]
        assert all("description" not in item and "object_path" not in item for item in data["items"])

    first_page = (await client.get(PATH, params={"kind": "employee", "search": "测试", "page_size": 1})).json()["data"]
    second_page = (
        await client.get(PATH, params={"kind": "employee", "search": "测试", "page": 2, "page_size": 1})
    ).json()["data"]
    assert first_page["total"] == second_page["total"] == 3
    assert len(first_page["items"]) == len(second_page["items"]) == 1
    assert first_page["items"][0]["id"] != second_page["items"][0]["id"]
    for key in ("skill:2", "knowledge:2"):
        item = (await client.get(f"{PATH}/{key}")).json()["data"]["item"]
        assert item["department_id"] == 12
        assert item["override_department_id"] is None
    tool = (await client.get(f"{PATH}/tool:2")).json()["data"]["item"]
    assert tool["name"] == "测试 MCP"


async def test_write_keeps_source_owner_and_rejects_stale_changes(asset_client):
    from bisheng.company_board.domain.repositories.asset_departments import department_overrides

    client, _, session = asset_client
    path = f"{PATH}/assistant:draft"
    before = (await client.get(path)).json()["data"]["item"]
    assert (before["department_id"], before["override_department_id"], before["revision"]) == (11, None, 0)
    for invalid in (13, 15, 20, 999):
        result = await client.put(path, json={"department_id": invalid, "revision": 0})
        assert result.json()["status_code"] == 17101
    result = await client.put(path, json={"department_id": 12, "revision": 0})
    assert result.json()["data"] == {"override_department_id": 12, "revision": 1}
    saved = (await client.get(path)).json()["data"]["item"]
    assert (saved["department_id"], saved["override_department_id"], saved["revision"]) == (12, 12, 1)
    async with session() as db:
        assert (await db.get(Assistant, "draft")).user_id == 44
        assert await department_overrides(db, 1) == {"assistant:draft": 12}
        assert await department_overrides(db, 2) == {}
    stale = await client.put(path, json={"department_id": None, "revision": 0})
    assert stale.json()["status_code"] == 17102
    cleared = await client.put(path, json={"department_id": None, "revision": 1})
    assert cleared.json()["data"] == {"override_department_id": None, "revision": 2}
    after = (await client.get(path)).json()["data"]["item"]
    assert (after["department_id"], after["override_department_id"], after["revision"]) == (11, None, 2)


async def test_personal_skill_settings_only_list_owner_metadata(asset_client):
    client, switch_actor, session = asset_client
    async with session() as db:
        db.add(
            LinsightSkill(
                id=3,
                tenant_id=2,
                name="test-personal-external",
                owner_user_id=45,
                description="external private detail",
                object_path="external",
            )
        )
        await db.commit()
    params = {"kind": "skill", "personal_only": True, "search": "test-", "page_size": 1}
    response = await client.get(PATH, params=params)
    data = response.json()["data"]
    assert data["total"] == 1
    assert data["items"] == [
        {
            "id": "skill:2",
            "kind": "skill",
            "name": "test-personal",
            "department_id": 12,
            "override_department_id": None,
            "revision": 0,
        }
    ]
    switch_actor(UserPayload(user_id=9, user_role=[1], tenant_id=1, is_global_super=False))
    assert (await client.get(PATH, params=params)).status_code == 403


async def test_admin_departments_include_active_units_outside_company_reporting_tree(asset_client):
    from bisheng.company_board.domain.repositories.asset_departments import department_overrides

    client, switch_actor, session = asset_client
    standalone = (await client.get(f"{PATH}/app:app-draft")).json()["data"]["item"]
    assert (standalone["department_id"], standalone["override_department_id"]) == (14, None)
    result = await client.put(f"{PATH}/assistant:draft", json={"department_id": 14, "revision": 0})
    assert result.json()["data"] == {"override_department_id": 14, "revision": 1}
    async with session() as db:
        assert await department_overrides(db, 1) == {"assistant:draft": 14}

    switch_actor(UserPayload(user_id=1, user_role=[], tenant_id=2, is_global_super=True))
    other = (await client.get(f"{PATH}/assistant:external")).json()["data"]
    assert [department["id"] for department in other["departments"]] == [20]
    result = await client.put(f"{PATH}/assistant:external", json={"department_id": 20, "revision": 0})
    assert result.json()["data"] == {"override_department_id": 20, "revision": 1}
    async with session() as db:
        assert await department_overrides(db, 2) == {"assistant:external": 20}


async def test_admin_automatic_department_uses_first_release_after_creator_moves(asset_client):
    client, _, session = asset_client
    async with session() as db:
        db.add(
            BoardLedger(
                tenant_id=1,
                id="first-release",
                revision=1,
                kind="release",
                year=2026,
                name="测试员工",
                department_id=12,
                asset_key="assistant:draft",
                effective_date=date(2026, 1, 1),
                operator_id=0,
            )
        )
        await db.commit()
    path = f"{PATH}/assistant:draft"
    item = (await client.get(path)).json()["data"]["item"]
    assert (item["department_id"], item["override_department_id"]) == (12, None)
    assert (await client.put(path, json={"department_id": 11, "revision": 0})).json()["data"]["revision"] == 1
    item = (await client.get(path)).json()["data"]["item"]
    assert (item["department_id"], item["override_department_id"]) == (11, 11)


async def test_admin_search_finds_mcp_tools_by_display_title(asset_client):
    client, _, _ = asset_client
    result = await client.get(PATH, params={"kind": "tool", "search": "测试 mc", "page_size": 1})
    data = result.json()["data"]
    assert data["total"] == 1
    assert [row["id"] for row in data["items"]] == ["tool:2"]


@pytest.mark.parametrize(
    "key", ["flow:flow-draft", "app:app-draft", "knowledge:1", "knowledge:2", "skill:1", "skill:2", "tool:1", "tool:2"]
)
async def test_assigns_each_supported_asset_type(asset_client, key):
    client, _, _ = asset_client
    result = await client.put(f"{PATH}/{key}", json={"department_id": 12, "revision": 0})
    assert result.json()["data"] == {"override_department_id": 12, "revision": 1}


async def test_routes_restrict_admin_visibility_and_write(asset_client):
    client, switch_actor, _ = asset_client
    assert (await client.get(ACCESS)).json()["data"]["assign_asset_department"] is True
    for key in ("assistant:external", "assistant:removed", "assistant:workbench-dept-11", "skill:01"):
        path = f"{PATH}/{key}"
        assert (await client.get(path)).status_code == 404
        assert (await client.put(path, json={"department_id": 12, "revision": 0})).status_code == 404
    switch_actor(UserPayload(user_id=9, user_role=[1], tenant_id=1, is_global_super=False))
    assert (await client.get(ACCESS)).json()["data"]["assign_asset_department"] is False
    assert (await client.get(PATH, params={"kind": "skill"})).status_code == 403
    assert (await client.get(f"{PATH}/assistant:draft")).status_code == 403
    assert (await client.put(f"{PATH}/assistant:draft", json={"department_id": 12, "revision": 0})).status_code == 403
