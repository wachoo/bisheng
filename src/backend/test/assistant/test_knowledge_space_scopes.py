"""F125: assistant knowledge_space_scopes migration, validation, persistence, and runtime drivers."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect

from bisheng.api.services.assistant_agent import AssistantAgent
from bisheng.api.v1.assistant import router
from bisheng.api.v1.schemas import AssistantUpdateReq
from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.errcode.knowledge import ResourceReferenceInvalidError
from bisheng.core.context.tenant import current_tenant_id, visible_tenant_ids
from bisheng.core.database.alembic.versions import v3_1_0_f125_assistant_space_scopes as migration
from bisheng.database.models.assistant import Assistant, AssistantLink
from bisheng.knowledge.domain.models.knowledge import Knowledge, KnowledgeDao, KnowledgeTypeEnum
from bisheng.knowledge.domain.services import space_flow_retrieval
from test.knowledge_unification import test_as_bindings as bindings

assistant_tenant = bindings.assistant_tenant
assistant_business = bindings.assistant_business


def test_migration_adds_and_drops_knowledge_space_scopes_idempotently():
    with create_engine("sqlite://").begin() as conn:
        conn.exec_driver_sql("CREATE TABLE assistant (id TEXT PRIMARY KEY)")
        conn.exec_driver_sql("INSERT INTO assistant (id) VALUES ('legacy')")
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            migration.upgrade()
            conn.exec_driver_sql(
                "INSERT INTO assistant (id, knowledge_space_scopes) VALUES ('scoped', :scopes)",
                {"scopes": json.dumps([{"space_id": 10, "type": "folder", "node_id": 42}])},
            )
            conn.exec_driver_sql(
                "INSERT INTO assistant (id, knowledge_space_scopes) VALUES ('empty', :scopes)",
                {"scopes": json.dumps([])},
            )
            rows = dict(conn.exec_driver_sql("SELECT id, knowledge_space_scopes FROM assistant").all())
            assert rows["legacy"] is None
            assert json.loads(rows["scoped"]) == [{"space_id": 10, "type": "folder", "node_id": 42}]
            assert json.loads(rows["empty"]) == []
            migration.downgrade()
            migration.downgrade()
            assert [c["name"] for c in inspect(conn).get_columns("assistant")] == ["id"]


@pytest.mark.parametrize(
    "scopes",
    [
        None,
        [],
        [{"space_id": 1, "type": "space"}],
        [{"space_id": 1, "type": "folder", "node_id": 42}, {"space_id": 1, "type": "file", "node_id": 63}],
    ],
)
def test_update_req_accepts_valid_knowledge_space_scopes(scopes):
    req = AssistantUpdateReq(id="assistant-a", model_name="1", knowledge_space_scopes=scopes)
    if scopes is None:
        assert req.knowledge_space_scopes is None
    else:
        assert len(req.knowledge_space_scopes) == len(scopes)


@pytest.mark.parametrize(
    "bad_scope",
    [
        {"space_id": 0, "type": "space"},
        {"space_id": -3, "type": "space"},
        {"space_id": True, "type": "space"},
        {"space_id": 1, "type": "unknown"},
        {"space_id": 1, "type": "folder"},
        {"space_id": 1, "type": "folder", "node_id": None},
        {"space_id": 1, "type": "folder", "node_id": 0},
        {"space_id": 1, "type": "folder", "node_id": True},
        {"space_id": 1, "type": "file"},
        {"space_id": 1, "type": "space", "node_id": 5},
        {"space_id": 1, "type": "space", "extra": "nope"},
    ],
)
def test_update_req_rejects_invalid_knowledge_space_scopes(bad_scope):
    with pytest.raises(ValidationError):
        AssistantUpdateReq(id="assistant-a", model_name="1", knowledge_space_scopes=[bad_scope])


@pytest.fixture
async def scoped_editor(assistant_business):
    ctx = assistant_business
    await bindings.seed(ctx)
    async with ctx.sessions() as session:
        session.add(
            Knowledge(
                id=30,
                tenant_id=101,
                name="qa-30",
                type=KnowledgeTypeEnum.QA.value,
                index_name="idx-30",
                model="1",
            )
        )
        session.add(Assistant(id="assistant-copy", tenant_id=101, name="copy", model_name="1", user_id=7))
        await session.execute(
            bindings.targets.insert(),
            [
                {"kind": "knowledge_space", "id": 30, "tenant_id": 101, "stage": "valid"},
            ],
        )
        await session.commit()

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[UserPayload.get_login_user] = lambda: ctx.user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:

        async def save(assistant_id="assistant-a", **fields):
            response = await client.put(
                "/api/v1/assistant",
                json={"id": assistant_id, "model_name": "1", "temperature": 1, **fields},
            )
            assert response.json()["status_code"] == 200
            return response.json()["data"]

        yield save, client, ctx


async def test_save_reedit_and_explicit_empty_scopes(scoped_editor):
    save, _client, ctx = scoped_editor
    scopes = [
        {"space_id": 10, "type": "folder", "node_id": 42},
        {"space_id": 10, "type": "file", "node_id": 63},
        {"space_id": 10, "type": "folder", "node_id": 42},
        {"space_id": 20, "type": "space"},
    ]
    data = await save(knowledge_list=[10, 20], knowledge_space_scopes=scopes)
    expected = [
        {"space_id": 10, "type": "folder", "node_id": 42},
        {"space_id": 10, "type": "file", "node_id": 63},
        {"space_id": 20, "type": "space"},
    ]
    assert data["knowledge_space_scopes"] == expected

    # Legacy client omitting knowledge_space_scopes (or sending null) retains existing scopes.
    assert (await save(prompt="Legacy edit"))["knowledge_space_scopes"] == expected
    assert (await save(knowledge_space_scopes=None))["knowledge_space_scopes"] == expected

    # Copy flow preserves all scopes identically on a new assistant.
    copied = await save(
        assistant_id="assistant-copy",
        knowledge_list=[10, 20],
        knowledge_space_scopes=data["knowledge_space_scopes"],
    )
    assert copied["knowledge_space_scopes"] == expected
    copied_row, copied_links, *_ = await bindings.inspect_business(ctx, "assistant-copy")
    assert copied_row.knowledge_space_scopes == expected
    assert [link.knowledge_id for link in copied_links] == [10, 20]

    # Explicit empty list overrides prior scopes and persists [].
    assert (await save(knowledge_list=[], knowledge_space_scopes=[]))["knowledge_space_scopes"] == []
    row, links, *_ = await bindings.inspect_business(ctx)
    assert row.knowledge_space_scopes == []
    assert [link.knowledge_id for link in links] == []


async def test_binding_conflicts_rejected_without_persisting(scoped_editor):
    save, _client, ctx = scoped_editor
    initial = [{"space_id": 10, "type": "folder", "node_id": 42}]
    await save(knowledge_list=[10], knowledge_space_scopes=initial)

    # Legacy client removing a scoped space without updating scopes -> conflict.
    with pytest.raises(ResourceReferenceInvalidError):
        await save(knowledge_list=[], name="ShouldNotSave")

    # Explicit scope referencing unbound space -> conflict.
    with pytest.raises(ResourceReferenceInvalidError):
        await save(knowledge_list=[10], knowledge_space_scopes=[{"space_id": 20, "type": "space"}], name="Unbound")

    # Explicit scope referencing a QA library instead of a knowledge space -> rejected.
    with pytest.raises(ResourceReferenceInvalidError):
        await save(knowledge_list=[10, 30], knowledge_space_scopes=[{"space_id": 30, "type": "space"}], name="NotSpace")

    row, links, *_ = await bindings.inspect_business(ctx)
    assert row.name == "original"
    assert row.knowledge_space_scopes == initial
    assert [link.knowledge_id for link in links] == [10]


@pytest.mark.parametrize("driver", ["legacy", "workstation"])
@pytest.mark.parametrize("knowledge_auth", [True, False])
async def test_runtime_drivers_pass_scopes_and_enforce_boundaries(driver, knowledge_auth):
    tenant_token = current_tenant_id.set(1)
    visible_token = visible_tenant_ids.set(frozenset({1}))
    rows = [
        SimpleNamespace(id=10, type=KnowledgeTypeEnum.SPACE.value, tenant_id=1, name="Space 10"),
        SimpleNamespace(id=20, type=KnowledgeTypeEnum.SPACE.value, tenant_id=1, name="Space 20"),
    ]
    links = (
        AssistantLink(assistant_id="a1", tenant_id=1, knowledge_id=10),
        AssistantLink(assistant_id="a1", tenant_id=1, knowledge_id=20),
    )
    expected_identity = 17 if knowledge_auth else 25
    expected_access = "per_user" if knowledge_auth else "shared"

    try:
        # 1. Legacy assistant (knowledge_space_scopes=None) searches all bound spaces without scopes kwarg.
        legacy_agent = AssistantAgent(
            Assistant(
                id="a1",
                user_id=25,
                tenant_id=1,
                runtime_driver=driver,
                knowledge_auth=knowledge_auth,
                knowledge_space_scopes=None,
            ),
            "session",
            17,
        )
        legacy_agent._source_links = links
        with (
            patch.object(KnowledgeDao, "get_list_by_ids", return_value=rows),
            patch(
                "bisheng.knowledge.domain.services.workflow_knowledge_authorization.aauthorized_knowledge_ids",
                AsyncMock(return_value=[]),
            ),
            patch.object(
                space_flow_retrieval,
                "build_space_knowledge_tool",
                return_value=SimpleNamespace(name="knowledge_space_retriever"),
            ) as build_tool,
        ):
            await legacy_agent.init_tools()
        build_tool.assert_called_once()
        kwargs = build_tool.call_args.kwargs
        assert kwargs["space_ids"] == [10, 20]
        assert kwargs["knowledge_space_scopes"] is None
        assert kwargs["identity_user_id"] == expected_identity
        assert kwargs["access_scope"] == expected_access

        # 2. Explicit empty list [] builds NO space tool even when space links exist.
        empty_agent = AssistantAgent(
            Assistant(
                id="a1",
                user_id=25,
                tenant_id=1,
                runtime_driver=driver,
                knowledge_auth=knowledge_auth,
                knowledge_space_scopes=[],
            ),
            "session",
            17,
        )
        empty_agent._source_links = links
        with (
            patch.object(KnowledgeDao, "get_list_by_ids", return_value=rows),
            patch(
                "bisheng.knowledge.domain.services.workflow_knowledge_authorization.aauthorized_knowledge_ids",
                AsyncMock(return_value=[]),
            ),
            patch.object(
                space_flow_retrieval,
                "build_space_knowledge_tool",
                return_value=SimpleNamespace(name="knowledge_space_retriever"),
            ) as build_tool,
        ):
            await empty_agent.init_tools()
        build_tool.assert_not_called()

        # 3. Explicit scopes pass only bound scoped spaces (exclude unbound 99 and extra bound 20).
        scoped_agent = AssistantAgent(
            Assistant(
                id="a1",
                user_id=25,
                tenant_id=1,
                runtime_driver=driver,
                knowledge_auth=knowledge_auth,
                knowledge_space_scopes=[
                    {"space_id": 10, "type": "folder", "node_id": 42},
                    {"space_id": 10, "type": "file", "node_id": 63},
                    {"space_id": 99, "type": "space"},
                ],
            ),
            "session",
            17,
        )
        scoped_agent._source_links = links
        with (
            patch.object(KnowledgeDao, "get_list_by_ids", return_value=rows),
            patch(
                "bisheng.knowledge.domain.services.workflow_knowledge_authorization.aauthorized_knowledge_ids",
                AsyncMock(return_value=[]),
            ),
            patch.object(
                space_flow_retrieval,
                "build_space_knowledge_tool",
                return_value=SimpleNamespace(name="knowledge_space_retriever"),
            ) as build_tool,
        ):
            await scoped_agent.init_tools()
        build_tool.assert_called_once()
        kwargs = build_tool.call_args.kwargs
        assert kwargs["space_ids"] == [10]
        assert kwargs["knowledge_space_scopes"] == [
            {"space_id": 10, "type": "folder", "node_id": 42},
            {"space_id": 10, "type": "file", "node_id": 63},
        ]
        assert kwargs["identity_user_id"] == expected_identity
        assert kwargs["access_scope"] == expected_access
    finally:
        visible_tenant_ids.reset(visible_token)
        current_tenant_id.reset(tenant_token)
