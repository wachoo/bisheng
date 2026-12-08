"""Account settings writes an authenticated employee's own phone immediately."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.user.api import phone as api
from bisheng.user.domain.models.user import User, UserDao
from bisheng.user.domain.repositories import login_identity

PATH = "/api/v1/user/phone"
NUMBER = "+8613900000001"


@pytest.fixture
async def env(monkeypatch, async_db_session):
    for key in ("BIAM_CLIENT_ID", "BIAM_CLIENT_SECRET", "BIAM_REDIRECT_URI"):
        monkeypatch.delenv(key, raising=False)
    await async_db_session.execute(text("INSERT INTO tenant(id,tenant_code,tenant_name) VALUES (1,'root','root')"))
    for column in ["disable_source VARCHAR(32)", "dsh_profile_version INTEGER NOT NULL DEFAULT 0"]:
        await async_db_session.execute(text(f"ALTER TABLE user ADD COLUMN {column}"))
    user = User(user_name="person", source="local", password="fixture", phone_number=None)
    colleague = User(user_name="colleague", source="wecom", password="fixture", phone_number="13800000001")
    async_db_session.add_all([user, colleague])
    await async_db_session.flush()

    @asynccontextmanager
    async def db():
        yield async_db_session

    actor = SimpleNamespace(user_id=user.user_id, token_version=0, tenant_id=1)
    monkeypatch.setattr(login_identity, "get_async_db_session", db)
    monkeypatch.setattr(UserDao, "aget_user", AsyncMock(return_value=user))
    app = FastAPI()
    app.include_router(api.router, prefix="/api/v1")
    app.dependency_overrides[UserPayload.get_login_user] = lambda: actor
    with TestClient(app, base_url="https://testserver", follow_redirects=False) as client:
        client.cookies.set("access_token_cookie", "authenticated-test-session")
        yield SimpleNamespace(client=client, db=async_db_session, user=user, colleague=colleague, actor=actor)


async def test_read_save_edit_and_repeat_without_biam(env):
    assert env.client.get(PATH).json()["data"] == {"phone_number": None}
    for number in ("13800000002", NUMBER, NUMBER):
        response = env.client.put(PATH, json={"phone_number": number}, headers={"origin": "https://testserver"})
        assert response.status_code == 200
        assert response.json()["data"] == {"phone_number": number}
        assert "location" not in response.headers and "set-cookie" not in response.headers
        assert response.headers["cache-control"] == "no-store"
        await env.db.refresh(env.user)
        assert env.user.phone_number == number
        assert env.client.get(PATH).json()["data"]["phone_number"] == number
    assert env.client.post(PATH + "/verify", json={"phone_number": NUMBER}).status_code == 404


@pytest.mark.parametrize("disabled", [True, False])
@pytest.mark.parametrize("original", [None, "13800000001"])
async def test_occupied_phone_is_rejected_without_changing_either_account(env, disabled, original):
    env.user.phone_number = original
    env.colleague.delete = int(disabled)
    await env.db.flush()
    res = env.client.put(PATH, json={"phone_number": env.colleague.phone_number})
    assert res.status_code == 409
    await env.db.refresh(env.user)
    await env.db.refresh(env.colleague)
    assert env.user.phone_number == original and env.colleague.phone_number == "13800000001"


@pytest.mark.parametrize(
    "case, status",
    [
        ("disabled", 401),
        ("missing_cookie", 401),
        ("anonymous", 401),
        ("version", 401),
        ("tenant", 401),
        ("different_origin", 403),
        ("subdomain", 403),
        ("invalid", 400),
        ("impersonate", 422),
    ],
)
async def test_refused_requests_do_not_write(env, case, status):
    data = {"phone_number": NUMBER}
    headers = {}
    if case == "disabled":
        env.user.delete = 1
    elif case == "missing_cookie":
        env.client.cookies.delete("access_token_cookie")
    elif case == "anonymous":
        env.actor.user_id = 0
    elif case == "version":
        env.user.token_version += 1
    elif case == "tenant":
        await env.db.execute(text("UPDATE tenant SET status='disabled' WHERE id=1"))
    elif case == "different_origin":
        headers = {"origin": "https://foreign.example"}
    elif case == "subdomain":
        headers = {"sec-fetch-site": "same-site"}
    elif case == "invalid":
        data["phone_number"] = "139****001"
    elif case == "impersonate":
        data["user_id"] = env.colleague.user_id
    await env.db.flush()
    assert env.client.put(PATH, json=data, headers=headers).status_code == status
    await env.db.refresh(env.user)
    assert env.user.phone_number is None
