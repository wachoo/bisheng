"""BIAM browser redirects, callback binding, and single-use state."""

import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from bisheng.core.logger import _redact_sso_access_query
from bisheng.sso_sync.api.endpoints import biam_login
from bisheng.sso_sync.domain.services import biam_login_state


@pytest.fixture
def browser(monkeypatch):
    monkeypatch.setenv("BIAM_CLIENT_ID", "test-client")
    monkeypatch.setenv("BIAM_CLIENT_SECRET", "test-only")
    monkeypatch.setenv("BIAM_REDIRECT_URI", "https://testserver/oauth2")
    keys = {}

    async def save(key, value, ex):
        assert ex == 300
        keys[key] = value

    async def delete(key):
        return int(keys.pop(key, None) is not None)

    store = SimpleNamespace(async_connection=SimpleNamespace(set=save, delete=delete))
    monkeypatch.setattr(biam_login_state, "get_redis_client", AsyncMock(return_value=store))
    app = FastAPI()
    app.include_router(biam_login.router, prefix="/api/v1")
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


START = "/api/v1/user/biam/authorize"
CALLBACK = "/api/v1/user/biam/callback"


@pytest.mark.parametrize("entry", [START, START + "?from_portal=true"])
def test_authorization_requires_this_browser_and_is_single_use(browser, monkeypatch, entry):
    async def login(code, request, response):
        assert code == "provider-code"
        response.set_cookie("access_token_cookie", "local-session")
        return SimpleNamespace(status_code=200)

    finish = AsyncMock(side_effect=login)
    monkeypatch.setattr(biam_login.BiamLoginService, "complete_login", finish)
    start = browser.get(entry)
    query = parse_qs(urlsplit(start.headers["location"]).query)
    assert query["redirect_uri"] == ["https://testserver/oauth2"]
    assert query["response_type"] == ["code"]
    assert query["client_id"] == ["test-client"]
    assert query["state"] != ["STATE"]
    assert "test-only" not in start.headers["location"]
    binding = start.headers["set-cookie"]
    assert "__Host-biam_login=" in binding and "HttpOnly" in binding and "Secure" in binding
    args = {"state": query["state"][0], "code": "provider-code"}
    with TestClient(browser.app, base_url="https://testserver", follow_redirects=False) as other:
        assert other.get(CALLBACK, params=args).headers["location"] == "/?biam_error=state"
    original_cookie = browser.cookies.get("__Host-biam_login")
    result = browser.get(CALLBACK, params=args)
    assert result.status_code == 302
    assert result.headers["location"] == "/?biam_login=1"
    assert "no-store" in result.headers["cache-control"]
    assert result.headers["referrer-policy"] == "no-referrer"
    assert result.cookies["access_token_cookie"] == "local-session"
    replay = browser.get(CALLBACK, params=args, headers={"cookie": f"__Host-biam_login={original_cookie}"})
    assert replay.headers["location"] == "/?biam_error=state"
    finish.assert_awaited_once()


def test_group_portal_example_starts_fresh_authorization_once(browser, monkeypatch):
    finish = AsyncMock()
    monkeypatch.setattr(biam_login.BiamLoginService, "complete_login", finish)
    args = {"code": "discard-me", "state": "STATE"}
    # A user may have abandoned an ordinary browser-initiated login earlier.
    browser.get(START)
    first = browser.get(CALLBACK, params=args)
    assert first.headers["location"] == START + "?from_portal=true"
    browser.get(first.headers["location"])
    repeated = browser.get(CALLBACK, params=args)
    assert repeated.headers["location"] == "/?biam_error=state"
    finish.assert_not_awaited()


@pytest.mark.parametrize("path", [CALLBACK, "/api/v1/user/wecom/phone/authorize", "/api/v1/user/wecom/phone/callback"])
def test_uvicorn_callback_log_discards_query(path):
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        0,
        '%s - "%s %s HTTP/%s" %d',
        ("localhost", "GET", path + "?code=example&state=example", "1.1", 302),
        None,
    )
    assert _redact_sso_access_query(record)
    assert path in record.getMessage() and "example" not in record.getMessage()


def test_declined_consent_does_not_exchange_code(browser, monkeypatch):
    finish = AsyncMock()
    monkeypatch.setattr(biam_login.BiamLoginService, "complete_login", finish)
    state = parse_qs(urlsplit(browser.get(START).headers["location"]).query)["state"][0]
    result = browser.get(CALLBACK, params={"state": state, "error": "access_denied"})
    assert result.headers["location"] == "/?biam_error=upstream"
    assert "access_token_cookie" not in result.cookies
    finish.assert_not_awaited()


def test_disabled_or_unavailable_state_store_fails_closed(browser, monkeypatch):
    monkeypatch.setattr(biam_login_state, "get_redis_client", AsyncMock(side_effect=RedisConnectionError()))
    assert browser.get(START).headers["location"] == "/?biam_error=state"
    monkeypatch.delenv("BIAM_CLIENT_SECRET")
    assert browser.get("/api/v1/user/biam/availability").json()["data"] == {"enabled": False}
    assert browser.get(START).headers["location"] == "/?biam_error=config"
