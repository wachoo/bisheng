from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from bisheng.api.services import assistant as service
from bisheng.api.v1.assistant import router
from bisheng.assistant.domain.repositories import basic_info
from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.errcode.assistant import AssistantNameRepeatError, AssistantNotEditError, AssistantNotExistsError
from bisheng.common.errcode.http_error import UnAuthorizedError
from bisheng.database.models.assistant import Assistant, AssistantLink, AssistantStatus


@pytest.fixture
def assistant_tenant(tenant_context):
    tenant_context(3)


@pytest.fixture
async def api(monkeypatch, assistant_tenant):
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        for model in (Assistant, AssistantLink):
            await conn.run_sync(model.__table__.create)

    @asynccontextmanager
    async def session():
        async with AsyncSession(engine, expire_on_commit=False) as db:
            yield db

    auth, audit = AsyncMock(), Mock()
    user = SimpleNamespace(user_id=17, tenant_id=3)
    monkeypatch.setattr(basic_info, "get_async_db_session", session)
    monkeypatch.setattr(service, "require_business_action", auth)
    monkeypatch.setattr(service.AuditLogService, "update_build_assistant", audit)
    monkeypatch.setattr(service.AssistantService, "get_logo_share_link", Mock())
    monkeypatch.setattr(service.telemetry_service, "log_event", AsyncMock())

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[UserPayload.get_login_user] = lambda: user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield SimpleNamespace(client=client, session=session, auth=auth, audit=audit, user=user)
    await engine.dispose()


@pytest.mark.parametrize(("driver", "new_logo"), [("legacy", None), ("workstation", "icon/new.png")])
async def test_metadata_patch_preserves_configuration_and_links(api, driver, new_logo):
    async with api.session() as db:
        row = Assistant(
            id="sample",
            tenant_id=3,
            user_id=72,
            name="Before",
            desc="Old description",
            logo="icon/original.png",
            runtime_driver=driver,
            prompt="User prompt",
            system_prompt="System prompt",
            guide_word="Welcome",
            guide_question=["First question"],
            model_name="202",
            temperature=0.3,
            max_token=500,
            skill_ids=[4],
            knowledge_auth=True,
        )
        db.add(row)
        db.add_all(
            [
                Assistant(id="other-owner", tenant_id=3, user_id=73, name="After"),
                Assistant(id="other-tenant", tenant_id=4, user_id=72, name="After"),
            ]
        )
        db.add(AssistantLink(assistant_id=row.id, tenant_id=3, tool_id=7, flow_id="flow", knowledge_id=8))
        await db.commit()
        before = row.model_dump()
    payload = {"name": "After", "desc": ""}
    if new_logo:
        payload["logo"] = new_logo
    response = await api.client.patch("/api/v1/assistant/sample/basic-info", json=payload)
    assert response.json()["status_code"] == 200
    api.auth.assert_awaited_once_with(api.user, resource_type="assistant", resource_id="sample", action="edit")
    api.audit.assert_called_once()
    assert api.audit.call_args.args[0] is api.user
    assert api.audit.call_args.args[2] == "sample"
    async with api.session() as db:
        after = (await db.get(Assistant, "sample")).model_dump()
        assert after == {**before, **payload, "update_time": after["update_time"]}
        link = (await db.exec(select(AssistantLink))).one()
        assert (link.assistant_id, link.tool_id, link.flow_id, link.knowledge_id) == ("sample", 7, "flow", 8)


async def test_rejections_leave_the_assistant_unchanged(api):
    async with api.session() as db:
        db.add_all(
            [
                Assistant(id="draft", tenant_id=3, user_id=72, name="Draft"),
                Assistant(id="online", tenant_id=3, user_id=72, name="Online", status=AssistantStatus.ONLINE.value),
                Assistant(id="deleted", tenant_id=3, user_id=72, name="Deleted", is_delete=1),
            ]
        )
        await db.commit()
    payload = {"name": "Online", "desc": "New description"}
    for target, error in [
        ("online", AssistantNotEditError),
        ("draft", AssistantNameRepeatError),
        ("deleted", AssistantNotExistsError),
        ("missing", AssistantNotExistsError),
    ]:
        with pytest.raises(error):
            await api.client.patch(f"/api/v1/assistant/{target}/basic-info", json=payload)
    path = "/api/v1/assistant/draft/basic-info"
    invalid = await api.client.patch(path, json={**payload, "prompt": "overwrite"})
    assert invalid.status_code == 422
    api.auth.side_effect = UnAuthorizedError()
    with pytest.raises(UnAuthorizedError):
        await api.client.patch(path, json={"name": "Renamed", "desc": "New description"})
    api.audit.assert_not_called()
    async with api.session() as db:
        draft = await db.get(Assistant, "draft")
        assert (draft.name, draft.desc) == ("Draft", "")
