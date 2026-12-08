"""Exercise settings form -> registered BIAM callback -> existing account row."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.sso_sync.api.endpoints import biam_login, biam_phone
from bisheng.sso_sync.domain.services import biam_phone_settings
from bisheng.user.domain.models.user import User

GET = "/api/v1/user/phone"
START = GET + "/verify"
CALLBACK = "/api/v1/user/biam/callback"
PHONE = "+8613900000001"


@pytest.fixture
async def environment(monkeypatch, async_db_session):
    await async_db_session.execute(text("INSERT INTO tenant(id,tenant_code,tenant_name) VALUES(1,'root','root')"))
    for column in ["disable_source VARCHAR(32)", "dsh_profile_version INTEGER NOT NULL DEFAULT 0"]:
        await async_db_session.execute(text(f"ALTER TABLE user ADD COLUMN {column}"))
    user = User(user_name="person", source="local", password="fixture", phone_number="123456")
    async_db_session.add(user)
    await async_db_session.flush()
    actor = SimpleNamespace(user_id=user.user_id, token_version=user.token_version)
    app = FastAPI()
    app.include_router(biam_login.router, prefix="/api/v1")
    app.include_router(biam_phone.router, prefix="/api/v1")
    app.dependency_overrides[UserPayload.get_login_user] = lambda: actor
    monkeypatch.setattr(biam_phone.UserDao, "aget_user", AsyncMock(return_value=user))
    monkeypatch.setenv("BIAM_CLIENT_ID", "fixture")
    monkeypatch.setenv("BIAM_CLIENT_SECRET", "fixture")
    monkeypatch.setenv("BIAM_REDIRECT_URI", "https://testserver/oauth2")
    rows = {}

    async def put(key, value, ex):
        assert ex == 300
        assert PHONE not in value and "123456" not in value
        rows[key] = value

    async def consume(script, nkeys, key):
        return rows.pop(key, None)

    mock_redis = SimpleNamespace(async_connection=SimpleNamespace(set=put, eval=consume))
    monkeypatch.setattr(biam_phone_settings, "get_redis_client", AsyncMock(return_value=mock_redis))

    @asynccontextmanager
    async def db():
        yield async_db_session

    monkeypatch.setattr(biam_phone_settings, "get_async_db_session", db)
    monkeypatch.setattr(
        biam_phone, "AuthJwt", lambda req: SimpleNamespace(get_subject=lambda: {"user_id": actor.user_id})
    )
    policy = AsyncMock(return_value=None)
    monkeypatch.setattr(biam_phone, "_apply_token_version_and_visible", policy)
    proof = AsyncMock(return_value=PHONE)
    monkeypatch.setattr(biam_phone.BiamLoginService, "verified_phone", proof)
    login = AsyncMock(side_effect=AssertionError("settings verification must never log in"))
    monkeypatch.setattr(biam_login.BiamLoginService, "complete_login", login)
    with TestClient(app, base_url="https://testserver", follow_redirects=False) as client:
        client.cookies.set("access_token_cookie", "original-session")
        yield SimpleNamespace(client=client, actor=actor, user=user, policy=policy, proof=proof, db=async_db_session)


def start(env):
    res = env.client.post(START, json={"phone_number": PHONE}, headers={"Origin": "https://testserver"})
    assert res.status_code == 200
    url = res.json()["data"]["authorize_url"]
    assert PHONE not in url
    parsed = parse_qs(urlsplit(url).query)
    assert parsed["redirect_uri"] == ["https://testserver/oauth2"]
    assert "__Host-biam_phone" in res.headers["set-cookie"]
    return parsed["state"][0]


def complete(env, state, code="fixture-code", **kwargs):
    res = env.client.get(CALLBACK, params={"state": state, "code": code, **kwargs})
    assert res.status_code == 302
    assert "access_token_cookie" not in res.headers.get("set-cookie", "")
    return parse_qs(urlsplit(res.headers["location"]).query)["phone_result"][0]


async def test_settings_verification_updates_existing_account_once(environment):
    env = environment
    assert env.client.get(GET).json()["data"] == {"phone_number": "123456", "biam_enabled": True}
    state = start(env)
    assert env.user.phone_number == "123456"
    assert complete(env, state) == "updated"
    await env.db.refresh(env.user)
    assert env.user.phone_number == PHONE
    assert complete(env, state) == "expired"
    env.proof.assert_awaited_once_with("fixture-code")


@pytest.mark.parametrize(
    "case",
    [
        "missing_session",
        "other_session",
        "stale_session",
        "cancelled",
        "mismatch",
        "different_user",
        "changed",
        "disabled",
        "duplicate",
        "wrong_browser",
    ],
)
async def test_phone_refusals_never_overwrite_account(environment, case):
    env = environment
    state = start(env)
    expect = "session"
    if case == "missing_session":
        env.client.cookies.delete("access_token_cookie")
    elif case == "other_session":
        env.client.cookies.set("access_token_cookie", "another")
    elif case == "stale_session":
        env.policy.return_value = object()
    elif case == "cancelled":
        expect = case
    elif case == "mismatch":
        expect, env.proof.return_value = case, PHONE[3:]
    elif case == "different_user":
        env.actor.user_id += 1
    elif case == "changed":
        expect, env.user.phone_number = case, "765432"
    elif case == "disabled":
        env.user.delete = 1
    elif case == "duplicate":
        expect = "conflict"
        env.db.add(User(user_name="old", password="fixture", delete=1, phone_number=" " + PHONE))
    elif case == "wrong_browser":
        expect = "expired"
        env.client.cookies.delete("__Host-biam_phone")
    await env.db.flush()
    before = env.user.phone_number
    assert complete(env, state, error="access_denied" if case == "cancelled" else "") == expect
    await env.db.refresh(env.user)
    assert env.user.phone_number == before


def test_request_requires_same_origin_and_complete_phone(environment):
    env = environment
    assert (
        env.client.post(START, json={"phone_number": PHONE}, headers={"Origin": "https://foreign.example"}).status_code
        == 403
    )
    assert env.client.post(START, json={"phone_number": "139****001"}).status_code == 400
    assert env.user.phone_number == "123456"


def test_fixed_provider_state_cannot_turn_phone_change_into_login(environment):
    env = environment
    start(env)
    assert complete(env, "STATE") == "expired"
    assert "__Host-biam_phone" not in env.client.cookies
    env.proof.assert_not_awaited()
    retry = env.client.get(CALLBACK, params={"state": "STATE", "code": "fresh-portal-code"})
    assert retry.headers["location"] == "/api/v1/user/biam/authorize?from_portal=true"


async def test_session_revoked_while_exchanging_code_cannot_save(environment):
    env = environment
    state = start(env)
    env.policy.side_effect = [None, object()]
    assert complete(env, state) == "session"
    env.proof.assert_awaited_once()
    await env.db.refresh(env.user)
    assert env.user.phone_number == "123456"


async def test_disabled_tenant_cannot_finish_pending_change(environment):
    env = environment
    state = start(env)
    await env.db.execute(text("UPDATE tenant SET status='disabled' WHERE id=1"))
    assert complete(env, state) == "session"
    await env.db.refresh(env.user)
    assert env.user.phone_number == "123456"
