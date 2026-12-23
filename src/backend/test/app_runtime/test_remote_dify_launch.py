from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession


@pytest.fixture
async def launch_case(monkeypatch, request):
    from bisheng.app_runtime.application import remote_dify
    from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyConfig, RemoteDifyRelease
    from bisheng.common.services.config_service import settings
    from bisheng.core.config.remote_dify import RemoteDifyConf
    from bisheng.database.models.app import App
    from bisheng.database.models.audit_log import AuditLog
    from bisheng.permission.domain.services.permission_action_service import validate_permission_action

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(
            App.metadata.create_all,
            tables=[App.__table__, RemoteDifyConfig.__table__, RemoteDifyRelease.__table__, AuditLog.__table__],
        )

    @asynccontextmanager
    async def session_factory():
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session

    origin = getattr(request, "param", "https://dify.example.test:8443")
    published_url = f"{origin}/chat/approved"
    monkeypatch.setitem(
        settings.__dict__,
        "remote_dify",
        RemoteDifyConf(sources=[{"origin": origin, "webapp_path_prefixes": ["/chat/"]}]),
    )
    monkeypatch.setattr(remote_dify, "get_async_db_session", session_factory)
    async with session_factory() as session:
        session.add_all(
            [
                App(
                    id="remote",
                    app_kind="remote_dify",
                    slug="remote",
                    name="Dify",
                    state="online",
                    tenant_id=3,
                    owner_user_id=7,
                ),
                App(
                    id="foreign",
                    app_kind="remote_dify",
                    slug="foreign",
                    name="Dify",
                    state="online",
                    tenant_id=4,
                    owner_user_id=7,
                ),
                App(
                    id="stopped",
                    app_kind="remote_dify",
                    slug="stopped",
                    name="Dify",
                    state="stopped",
                    tenant_id=3,
                    owner_user_id=7,
                ),
                App(
                    id="hosted",
                    app_kind="hosted",
                    slug="hosted",
                    name="Hosted",
                    state="online",
                    tenant_id=3,
                    owner_user_id=7,
                ),
                RemoteDifyConfig(
                    app_id="remote", tenant_id=3, draft_url=f"{origin}/chat/draft", current_release_id="release"
                ),
                RemoteDifyRelease(
                    id="release",
                    app_id="remote",
                    tenant_id=3,
                    owner_user_id=7,
                    applicant_user_id=7,
                    kind="initial",
                    version_no=1,
                    webapp_url=published_url,
                    outcome="activated",
                ),
            ]
        )
        await session.commit()

    permitted = True
    recent = []

    async def current_facts(user_ids):
        return {7: {"state": "active", "tenant_id": 3}}

    async def check_user(user, *, resource_type, resource_id, action):
        return permitted and resource_type == "app" and validate_permission_action(action) == "visible"

    async def menu(user_id, key):
        assert key == "apps"

    async def record(user_id, app_id):
        recent.append((user_id, app_id))

    def revoke():
        nonlocal permitted
        permitted = False

    monkeypatch.setattr(remote_dify, "read_current_person_facts", current_facts)
    monkeypatch.setattr(remote_dify, "check_business_action", check_user)
    user = SimpleNamespace(user_id=7, user_name="test user", tenant_id=3, assert_effective_web_menu_contains=menu)
    yield remote_dify.RemoteDifyAppService, user, record, published_url, recent, revoke
    await engine.dispose()


async def test_launch_uses_frozen_release_in_active_tenant(launch_case):
    from bisheng.core.context.tenant import management_tenant_scope

    service, user, record, published_url, recent, _ = launch_case
    with management_tenant_scope(4):
        assert await service.launch("remote", user, record_open=record) == {
            "name": "Dify",
            "webapp_url": published_url,
            "release_id": "release",
            "open_mode": "embed",
        }
    assert recent == [(7, "remote")]


@pytest.mark.parametrize("launch_case", ["http://114.252.44.146:12345"], indirect=True)
async def test_public_http_release_requires_redirect_support_and_access(launch_case):
    from bisheng.common.errcode.app_factory import AppNotFoundError

    service, user, record, published_url, recent, revoke = launch_case
    with pytest.raises(AppNotFoundError):
        await service.launch("remote", user, record_open=record)
    assert recent == []
    result = await service.launch("remote", user, record_open=record, supports_redirect=True)
    assert result["open_mode"] == "redirect"
    assert result["webapp_url"] == published_url
    revoke()
    with pytest.raises(AppNotFoundError):
        await service.launch("remote", user, record_open=record, supports_redirect=True)
    assert recent == [(7, "remote")]


async def test_launch_hides_unknown_cross_tenant_hosted_and_unauthorized_apps(launch_case):
    from bisheng.common.errcode.app_factory import AppNotFoundError, AppStateConflictError

    service, user, record, _, recent, revoke = launch_case
    for app_id in ["foreign", "hosted", "unknown"]:
        with pytest.raises(AppNotFoundError):
            await service.launch(app_id, user, record_open=record)
    with pytest.raises(AppStateConflictError) as stopped:
        await service.launch("stopped", user, record_open=record)
    assert stopped.value.kwargs["reason"] == "stopped"
    revoke()
    for app_id in ["remote", "stopped"]:
        with pytest.raises(AppNotFoundError):
            await service.launch(app_id, user, record_open=record)
    assert recent == []


async def test_launch_succeeds_when_recent_use_cannot_be_written(launch_case):
    service, user, _, published_url, _, _ = launch_case

    async def failed_history(user_id, app_id):
        raise OperationalError("recent history insert", {}, OSError("database unavailable"))

    assert (await service.launch("remote", user, record_open=failed_history))["webapp_url"] == published_url


async def test_resume_activates_staged_release_and_audits_the_transition(launch_case, monkeypatch):
    from sqlmodel import select

    from bisheng.app_runtime.application import remote_dify
    from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyConfig, RemoteDifyRelease
    from bisheng.app_runtime.domain.services.app_authorization_service import AppAuthorizationService
    from bisheng.core.context.tenant import tenant_execution_scope
    from bisheng.database.models.audit_log import AuditLog

    service, user, record, _, _, _ = launch_case
    staged_url = "https://dify.example.test:8443/chat/staged"
    actions = []

    async def record_permission(actor, app, operation):
        actions.append(operation)

    monkeypatch.setattr(AppAuthorizationService, "authorize_loaded_app", record_permission)
    with tenant_execution_scope(user.tenant_id):
        assert await service.set_online("remote", user, online=False) == {
            "app_state": "stopped",
            "current_release_id": "release",
        }
        async with remote_dify.get_async_db_session() as session:
            config = await session.get(RemoteDifyConfig, "remote")
            config.staged_release_id = "staged-release"
            session.add(
                RemoteDifyRelease(
                    id="staged-release",
                    app_id="remote",
                    tenant_id=3,
                    owner_user_id=7,
                    applicant_user_id=7,
                    kind="iteration",
                    version_no=2,
                    webapp_url=staged_url,
                    previous_release_id="release",
                    outcome="staged",
                )
            )
            await session.commit()
        assert await service.set_online("remote", user, online=True) == {
            "app_state": "online",
            "current_release_id": "staged-release",
        }
        assert (await service.launch("remote", user, record_open=record))["webapp_url"] == staged_url
        async with remote_dify.get_async_db_session() as session:
            config = await session.get(RemoteDifyConfig, "remote")
            assert config.staged_release_id is None
            audit = (await session.exec(select(AuditLog).order_by(AuditLog.action))).all()
            assert [(row.action, row.audit_metadata["release_id"]) for row in audit] == [
                ("app.resume", "staged-release"),
                ("app.stop", "release"),
            ]
            assert all(staged_url not in str(row.audit_metadata) for row in audit)
    assert actions == ["stop", "approved_start"]


def test_launch_route_is_no_store_on_dependency_failure():
    from bisheng.common.dependencies.user_deps import UserPayload
    from bisheng.common.middleware.remote_dify import RemoteDifyNoStoreMiddleware
    from bisheng.workstation.api.endpoints.remote_dify import router

    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.add_middleware(RemoteDifyNoStoreMiddleware)

    async def reject_session():
        raise HTTPException(401, "Session required")

    app.dependency_overrides[UserPayload.get_login_user] = reject_session
    response = TestClient(app).post("/api/v1/workbench/remote-dify/example/launch")
    assert response.status_code == 401
    assert response.headers["Cache-Control"] == "no-store"
    assert "webapp_url" not in response.json()
    assert TestClient(app).get("/other").headers.get("Cache-Control") is None


def test_remote_dify_internal_error_does_not_return_submitted_url():
    from bisheng.common.middleware.remote_dify import RemoteDifyNoStoreMiddleware

    app = FastAPI()
    app.add_middleware(RemoteDifyNoStoreMiddleware)

    @app.post("/api/v1/remote-dify-apps")
    async def failed_save():
        raise OperationalError(
            "insert remote draft", {"draft_url": "https://dify.example.test/chat/private"}, OSError()
        )

    response = TestClient(app).post("/api/v1/remote-dify-apps")
    assert response.status_code == 500
    assert response.headers["Cache-Control"] == "no-store"
    assert "dify.example.test" not in response.text
