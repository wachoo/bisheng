from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qs, urlsplit

import aiohttp
import httpx
import pytest
from fastapi import Request, Response
from sqlalchemy import text
from sqlalchemy.exc import StatementError

from bisheng.api.services.audit_log import AuditLogService
from bisheng.common.errcode.platform_auth import PlatformAuthError
from bisheng.common.errcode.tenant import NoTenantsAvailableError, TenantDisabledError
from bisheng.common.errcode.user import UserForbiddenError, UserNoRoleForLoginError
from bisheng.database.models.department import UserDepartmentDao
from bisheng.database.models.tenant import TenantDao, UserTenantDao
from bisheng.org_sync.domain.models.org_sync import OrgSyncConfig, encrypt_auth_config
from bisheng.role.application import effective_roles
from bisheng.sso_sync.api.endpoints import biam_login
from bisheng.sso_sync.domain.repositories import wecom_phone_binding
from bisheng.sso_sync.domain.services import biam_login_service as biam
from bisheng.sso_sync.domain.services import biam_login_state
from bisheng.sso_sync.domain.services import wecom_login_service as wecom
from bisheng.sso_sync.domain.services.wecom_login_state import WeComPhoneState
from bisheng.tenant.domain.services.user_tenant_sync_service import UserTenantSyncService
from bisheng.user.domain.models.user import User
from bisheng.user.domain.repositories import login_identity
from bisheng.user.domain.services import user as accounts
from bisheng.user.domain.services.account_identity_service import AccountIdentityService
from test.platform_auth.test_platform_api import app_for
from test.platform_auth.test_platform_api import runtime as _runtime

runtime = _runtime

SERVICE = biam.BiamLoginService
IDP = "https://biam.cggc.cn:1443/idp/oauth2"
PHONE = "13900000001"


@pytest.fixture(autouse=True)
def application(monkeypatch):
    monkeypatch.setenv("BIAM_CLIENT_ID", "test-app")
    monkeypatch.setenv("BIAM_CLIENT_SECRET", "fixture-secret")
    monkeypatch.setenv("BIAM_REDIRECT_URI", "https://platform.example/oauth2")


@pytest.fixture
def provider(monkeypatch):
    """Exercise the actual query construction without opening any connection."""
    replies = [{"access_token": "fixture-token"}, {"mobile": f" {PHONE} ", "loginName": "upstream-person"}]
    requests = []

    @asynccontextmanager
    async def request(_session, method, url, **options):
        requests.append((method, url, options))
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        yield SimpleNamespace(status=200, json=AsyncMock(return_value=reply))

    monkeypatch.setattr(aiohttp.ClientSession, "request", request)
    return requests, replies


@pytest.fixture
def request_response():
    return Request({"type": "http", "headers": [], "client": ("127.0.0.1", 9000)}), Response()


@pytest.mark.parametrize(
    "uri",
    [
        "",
        "https://app.example/callback",
        "https://app.example/oauth2?next=bad",
        "https://app.example/oauth2#where",
        "https://user@app.example/oauth2",
        "http://app.example/oauth2",
        "https://app.example:bad/oauth2",
    ],
)
def test_invalid_redirect_disables_login(monkeypatch, uri):
    monkeypatch.setenv("BIAM_REDIRECT_URI", uri)
    assert not SERVICE.configured()
    with pytest.raises(biam.BiamConfigError):
        SERVICE.build_authorize_url("state")


def test_registered_authorize_url_and_loopback_cookie(monkeypatch):
    assert SERVICE.secure_callback_cookie()
    url = SERVICE.build_authorize_url("one+time")
    assert url.partition("?")[0] == IDP + "/authorize"
    assert parse_qs(urlsplit(url).query) == {
        "client_id": ["test-app"],
        "response_type": ["code"],
        "redirect_uri": ["https://platform.example/oauth2"],
        "state": ["one+time"],
    }
    monkeypatch.setenv("BIAM_REDIRECT_URI", "http://127.0.0.1:3001/oauth2")
    assert SERVICE.configured() and not SERVICE.secure_callback_cookie()
    monkeypatch.delenv("BIAM_CLIENT_SECRET")
    assert not SERVICE.configured()


async def test_public_registration_cannot_assign_an_sso_login_phone(monkeypatch):
    from bisheng.user.domain.models.user import UserCreate

    class ReachedInsert(Exception):
        pass

    async def inspect_insert(user, *, bootstrap):
        assert user.source == "local" and user.phone_number is None
        raise ReachedInsert

    monkeypatch.setattr(
        accounts,
        "settings",
        SimpleNamespace(
            get_from_db=lambda _: False,
            multi_tenant=SimpleNamespace(enabled=False),
        ),
    )
    monkeypatch.setattr(accounts.UserService, "_resolve_registration_tenant_id", AsyncMock(return_value=1))
    monkeypatch.setattr(accounts.UserService, "decrypt_md5_password_strict", lambda _: "hashed")
    monkeypatch.setattr(AccountIdentityService, "acreate_local", inspect_insert)
    user = UserCreate(user_name="employee", external_id="example", password="pw", source="wecom", phone_number=PHONE)
    with pytest.raises(ReachedInsert):
        await accounts.UserService.user_register(user)


@pytest.mark.parametrize(
    ("reply_index", "bad_reply"),
    [
        (0, {"errcode": "1001", "msg": "fixture-secret"}),
        (0, {}),
        (0, []),
        (0, aiohttp.ClientConnectionError("fixture-secret")),
        (1, {"errcode": "2001", "msg": "fixture-token"}),
        (1, {"mobile": "", "loginName": "employee"}),
        (1, {"mobile": PHONE, "loginName": None}),
    ],
)
async def test_rejected_provider_never_looks_up_an_account(
    provider, request_response, monkeypatch, reply_index, bad_reply
):
    _, replies = provider
    replies[reply_index] = bad_reply
    lookup = AsyncMock()
    monkeypatch.setattr(biam, "login_candidates_by_phone", lookup)
    with pytest.raises(biam.BiamUpstreamError) as error:
        await SERVICE.complete_login("fixture-code", *request_response)
    assert "fixture-" not in str(error.value)
    lookup.assert_not_awaited()


@pytest.mark.parametrize(
    ("rows", "error"),
    [
        ([], biam.BiamAccountError),
        ([(PHONE, 0), (PHONE, 0)], biam.BiamAccountError),
        ([(PHONE, 1), (PHONE, 0)], biam.BiamAccountError),
        ([(PHONE, 1)], UserForbiddenError),
        ([("+86" + PHONE, 0)], biam.BiamAccountError),
    ],
)
async def test_account_refusals_issue_no_session(rows, error, provider, request_response, monkeypatch):
    lookup = AsyncMock(return_value=[SimpleNamespace(phone_number=phone, delete=flag) for phone, flag in rows])
    monkeypatch.setattr(biam, "login_candidates_by_phone", lookup)
    finalizer = AsyncMock()
    monkeypatch.setattr(accounts.UserService, "complete_verified_login", finalizer)
    with pytest.raises(error):
        await SERVICE.complete_login("code", *request_response)
    lookup.assert_awaited_once_with(PHONE)
    finalizer.assert_not_awaited()


@pytest.fixture
async def user_table(async_db_session):
    # The common SQLite fixture predates these user columns; complete only its local schema.
    for column in [
        "disable_source VARCHAR(32)", "dsh_profile_version INTEGER NOT NULL DEFAULT 0",
        "account_rule_version INTEGER", "account_match_key VARCHAR(64)",
        "nickname_customized BOOLEAN", "legacy_sso_name VARCHAR(128)",
    ]:
        await async_db_session.execute(text(f"ALTER TABLE user ADD COLUMN {column}"))


async def test_phone_lookup_counts_disabled_duplicates_and_excludes_aliases(monkeypatch, async_db_session, user_table):
    async_db_session.add_all(
        [
            User(user_name="Alice", phone_number=f" {PHONE} ", password="x", delete=0),
            User(user_name="Bob", phone_number=PHONE, password="x", delete=1),
            User(user_name=PHONE, external_id=PHONE, phone_number="+86" + PHONE, password="x"),
        ]
    )
    await async_db_session.flush()

    @asynccontextmanager
    async def session():
        yield async_db_session

    monkeypatch.setattr(login_identity, "get_async_db_session", session)
    assert {u.user_name for u in await login_identity.login_candidates_by_phone(PHONE)} == {"Alice", "Bob"}


async def test_sql_parameters_stay_out_of_rollback_logs(monkeypatch):
    seen_by_session = []

    @asynccontextmanager
    async def session():
        try:
            failure = StatementError("driver failure", "SELECT ...", {"phone": PHONE}, ValueError())
            yield SimpleNamespace(exec=AsyncMock(side_effect=failure))
        except Exception as exc:
            seen_by_session.append(str(exc))
            raise

    monkeypatch.setattr(login_identity, "get_async_db_session", session)
    with pytest.raises(RuntimeError):
        await login_identity.login_candidates_by_phone(PHONE)
    assert seen_by_session == ["BIAM account lookup failed"]


@pytest.mark.parametrize(("raw", "safe"), [("1001", "1001"), ("private-message", "unknown")])
async def test_provider_log_only_identifies_stage_and_safe_error(raw, safe, monkeypatch, provider, request_response):
    _, replies = provider
    replies[0] = {"errcode": raw, "msg": "private provider message"}
    warn = MagicMock()
    monkeypatch.setattr(biam.logger, "warning", warn)
    with pytest.raises(biam.BiamUpstreamError):
        await SERVICE.complete_login("private-code", *request_response)
    warn.assert_called_once_with("BIAM {} failed with HTTP 200, errcode={}", "getToken", safe)


@pytest.fixture
def session_services(monkeypatch, runtime, request_response):
    service, _, _ = runtime
    request_response[0].scope["app"] = app_for(service)
    monkeypatch.setattr(service, "issue", AsyncMock(wraps=service.issue))
    user = User(user_id=7, user_name="Local Person", phone_number=PHONE, password="x")
    monkeypatch.setattr(biam, "login_candidates_by_phone", AsyncMock(return_value=[user]))
    monkeypatch.setattr(accounts, "settings", SimpleNamespace(multi_tenant=SimpleNamespace(enabled=True)))
    policy = SimpleNamespace(is_identity_admin=False, role_ids=[2])
    monkeypatch.setattr(effective_roles, "load_effective_roles", AsyncMock(return_value=policy))
    monkeypatch.setattr(accounts.DepartmentDao, "aget_user_admin_departments", AsyncMock(return_value=[]))
    monkeypatch.setattr(accounts.LoginUser, "is_home_tenant_admin", AsyncMock(return_value=False))
    monkeypatch.setattr(accounts.LoginUser, "user_has_workbench_or_admin_effective_menu", AsyncMock(return_value=True))
    monkeypatch.setattr(UserDepartmentDao, "aget_user_primary_department", AsyncMock(return_value=None))
    monkeypatch.setattr(
        UserTenantDao, "aget_user_tenants_with_details", AsyncMock(return_value=[{"tenant_id": 9, "status": "active"}])
    )
    monkeypatch.setattr(UserTenantDao, "aget_active_user_tenant", AsyncMock(return_value=SimpleNamespace(tenant_id=9)))
    monkeypatch.setattr(UserTenantDao, "aupdate_last_access_time", AsyncMock())
    monkeypatch.setattr(UserTenantSyncService, "sync_user", AsyncMock(return_value=SimpleNamespace(id=9)))
    monkeypatch.setattr(
        TenantDao, "aget_by_id", AsyncMock(return_value=SimpleNamespace(status="active", tenant_name="Test"))
    )
    monkeypatch.setattr(accounts.UserDao, "aget_token_version", AsyncMock(return_value=4))
    redis = SimpleNamespace(aget=AsyncMock(return_value=None))
    monkeypatch.setattr(accounts, "get_redis_client", AsyncMock(return_value=redis))
    monkeypatch.setattr(
        accounts.LoginUser, "init_login_user", AsyncMock(return_value=SimpleNamespace(is_global_super=False))
    )
    monkeypatch.setattr(AuditLogService, "user_login", MagicMock())
    monkeypatch.setattr(AuditLogService, "record", MagicMock())
    monkeypatch.setattr(accounts.telemetry_service, "log_event", AsyncMock())
    return service


async def test_consented_wecom_phone_unlocks_biam_for_the_same_account(
    provider, request_response, session_services, async_db_session, user_table, monkeypatch
):
    config = wecom.WeComLoginConfig(1, "corp", "test-secret", "agent")
    await async_db_session.execute(text("INSERT INTO tenant(id,tenant_code,tenant_name) VALUES(1,'root','Root')"))
    async_db_session.add(OrgSyncConfig(id=1, tenant_id=1, provider="wecom", config_name="test",
        auth_type="api_key", status="active",
        auth_config=encrypt_auth_config({"corpid": config.corpid, "agent_id": config.agent_id})))
    user = User(user_id=7, user_name="Existing member", source="wecom", external_id="wx-member", password="x")
    async_db_session.add(user)
    await async_db_session.commit()

    @asynccontextmanager
    async def session():
        yield async_db_session

    monkeypatch.setattr(wecom_phone_binding, "get_async_db_session", session)
    monkeypatch.setattr(login_identity, "get_async_db_session", session)
    monkeypatch.setattr(biam, "login_candidates_by_phone", login_identity.login_candidates_by_phone)
    assert not await login_identity.login_candidates_by_phone(PHONE)

    binding = WeComPhoneState(mode="qr", return_to="https://app.example/workspace/", api_origin="https://app.example",
        user_id=user.user_id, userid=user.external_id, config_id=config.config_id, corpid=config.corpid, agent_id=config.agent_id)
    monkeypatch.setattr(wecom.WeComLoginStateStore, "read_phone", AsyncMock(return_value=binding))
    monkeypatch.setattr(wecom.WeComLoginService, "_load_config", AsyncMock(return_value=config))
    monkeypatch.setattr(wecom.WeComOAuthClient, "_cached_token", AsyncMock(return_value="test-token"))

    def reply(request):
        if request.url.path == "/cgi-bin/auth/getuserinfo":
            return httpx.Response(200, json={"userid": "wx-member", "user_ticket": "ticket"})
        assert request.url.path == "/cgi-bin/auth/getuserdetail" and request.method == "POST"
        return httpx.Response(200, json={"userid": "wx-member", "mobile": PHONE})

    http_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: http_client(transport=httpx.MockTransport(reply), **kwargs))
    landing = await wecom.WeComLoginService.phone_callback(code="consented-code", state="one-use")
    assert parse_qs(urlsplit(landing).fragment)["flow"] == ["done"]

    result = await SERVICE.complete_login("biam-code", *request_response)
    assert result.status_code == 200
    session_services.issue.assert_awaited_once_with(user.user_id, 9, "bisheng-web", pending=True)


async def test_biam_portal_callback_binds_verified_web_session(provider, request_response, session_services, monkeypatch):
    app = request_response[0].app
    app.include_router(biam_login.router, prefix="/api/v1")
    keys = {}
    store = SimpleNamespace(
        set=AsyncMock(side_effect=lambda key, value, ex: keys.setdefault(key, value)),
        delete=AsyncMock(side_effect=lambda key: int(keys.pop(key, None) is not None)),
    )
    redis = SimpleNamespace(async_connection=store)
    monkeypatch.setattr(biam_login_state, "get_redis_client", AsyncMock(return_value=redis))
    origin = "https://platform.example"
    callback = "/api/v1/user/biam/callback"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=origin) as client:
        portal = await client.get(callback, params={"code": "discarded", "state": "STATE"})
        assert portal.headers["location"] == "/api/v1/user/biam/authorize?from_portal=true"
        start = await client.get(portal.headers["location"])
        state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        assert state != "STATE"
        result = await client.get(callback, params={"code": "encoded+code", "state": state})
        assert result.status_code == 302 and result.headers["location"] == "/?biam_login=1"
        assert not keys and "__Host-biam_login" not in client.cookies
        cookie = next(c for c in result.headers.get_list("set-cookie") if c.startswith("access_token_cookie="))
        assert "HttpOnly" in cookie and "Secure" in cookie and "Max-Age=300" in cookie
        pending = (await client.get("/api/v1/auth/session")).json()["data"]
        assert pending["delivery_state"] == "PENDING_WEB_BIND"
        bound = await client.post(
            "/api/v1/auth/web-bootstrap", headers={"origin": origin, "x-csrf-token": pending["csrf_token"]}
        )
        sid = pending["session_id"]
        assert bound.json()["data"]["delivery_state"] == "BOUND"
        assert f"platform_refresh_{sid}" in client.cookies
        client.cookies.set("platform_session_hint", sid)
        session = (await client.get("/api/v1/auth/session")).json()["data"]
        assert session["session_id"] == sid and session["delivery_state"] == "BOUND"
        assert session["user"]["id"] == 7 and session["tenant"]["id"] == 9
    assert accounts.telemetry_service.log_event.await_args.kwargs["event_data"].method == "biam"
    AuditLogService.user_login.assert_called_once()
    requests, _ = provider
    assert requests == [
        (
            "POST",
            IDP + "/getToken",
            {
                "params": {
                    "code": "encoded+code",
                    "client_id": "test-app",
                    "client_secret": "fixture-secret",
                    "grant_type": "authorization_code",
                },
                "allow_redirects": False,
            },
        ),
        (
            "GET",
            IDP + "/getUserInfo",
            {"params": {"access_token": "fixture-token", "client_id": "test-app"}, "allow_redirects": False},
        ),
    ]


async def test_rejected_session_never_reports_login_success(provider, request_response, session_services, monkeypatch):
    session_services.issue.side_effect = PlatformAuthError("session_revoked")
    monkeypatch.setattr(biam_login, "consume_state", AsyncMock(return_value=True))
    response = await biam_login.callback(request_response[0], code="code", state="verified")
    assert response.headers["location"] == "/?biam_error=access"
    assert "access_token_cookie" not in response.headers["set-cookie"]
    AuditLogService.user_login.assert_not_called()
    accounts.telemetry_service.log_event.assert_not_awaited()


@pytest.mark.parametrize("case", ["role", "inactive", "history", "other_tenant", "disabled"])
async def test_existing_access_gates_precede_session(case, monkeypatch, provider, request_response, session_services):
    if case == "role":
        effective_roles.load_effective_roles.return_value.role_ids = []
        monkeypatch.setattr(accounts.DepartmentDao, "aget_user_admin_departments", AsyncMock(return_value=[]))
        monkeypatch.setattr(accounts.UserGroupDao, "aget_user_admin_group", AsyncMock(return_value=[]))
        result = await SERVICE.complete_login("code", *request_response)
        assert result.status_code == UserNoRoleForLoginError.Code
    else:
        if case == "inactive":
            monkeypatch.setattr(UserTenantDao, "aget_user_tenants_with_details", AsyncMock(return_value=[]))
        elif case == "history":
            monkeypatch.setattr(UserTenantDao, "aget_active_user_tenant", AsyncMock(return_value=None))
        elif case == "other_tenant":
            other_tenant = SimpleNamespace(tenant_id=8)
            monkeypatch.setattr(UserTenantDao, "aget_active_user_tenant", AsyncMock(return_value=other_tenant))
        else:
            monkeypatch.setattr(TenantDao, "aget_by_id", AsyncMock(return_value=SimpleNamespace(status="disabled")))
        with pytest.raises(TenantDisabledError if case == "disabled" else NoTenantsAvailableError):
            await SERVICE.complete_login("code", *request_response)
    assert "set-cookie" not in request_response[1].headers
    session_services.issue.assert_not_awaited()
