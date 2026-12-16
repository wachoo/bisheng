from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from bisheng.api.services import assistant as service
from bisheng.api.v1.assistant import router
from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.errcode.http_error import UnAuthorizedError
from bisheng.common.errcode.linsight import SkillNotFoundError
from bisheng.linsight.domain.services.user_skills import UserSkillsService
from test.knowledge_unification import test_as_bindings as bindings

assistant_tenant = bindings.assistant_tenant
assistant_business = bindings.assistant_business


@pytest.fixture
async def editor(assistant_business, monkeypatch):
    ctx = assistant_business
    await bindings.seed(ctx)
    records = AsyncMock(return_value=[(SimpleNamespace(id=7), True), (SimpleNamespace(id=8), True)])
    monkeypatch.setattr(UserSkillsService, "records", records)
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[UserPayload.get_login_user] = lambda: ctx.user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:

        async def save(**fields):
            response = await client.put(
                "/api/v1/assistant", json={"id": "assistant-a", "model_name": "1", "temperature": 1, **fields}
            )
            assert response.json()["status_code"] == 200
            return response.json()["data"]["skill_ids"]

        yield save, records


async def test_edit_existing_assistant_skill_selection(editor, assistant_business):
    save, records = editor
    assert await save(skill_ids=[]) == []
    records.assert_not_awaited()
    assert await save(skill_ids=[8, 7, 8]) == [8, 7]
    records.assert_awaited_once()
    records.reset_mock()
    records.return_value = []
    assert await save(prompt="Revised") == [8, 7]
    assert await save(skill_ids=None) == [8, 7]
    assert await save(skill_ids=[7]) == [7]
    assert await save(skill_ids=[]) == []
    records.assert_not_awaited()
    row, links, *_ = await bindings.inspect_business(assistant_business)
    assert row.skill_ids == []
    assert [link.knowledge_id for link in links] == [10]


async def test_rejected_skill_change_does_not_save_other_edits(editor, assistant_business, monkeypatch):
    save, records = editor
    await save(skill_ids=[7])
    with pytest.raises(SkillNotFoundError):
        await save(skill_ids=[9], name="Rejected")
    records.reset_mock()
    monkeypatch.setattr(service, "require_business_action", AsyncMock(side_effect=UnAuthorizedError()))
    with pytest.raises(UnAuthorizedError):
        await save(skill_ids=[8], name="Denied")
    records.assert_not_awaited()
    row, *_ = await bindings.inspect_business(assistant_business)
    assert (row.name, row.skill_ids) == ("original", [7])
