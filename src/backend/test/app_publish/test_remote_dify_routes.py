"""F124 direct publication and Workbench launch on an isolated database."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.orm import Session
from sqlmodel import select

from .test_remote_dify_approval import (
    APP_ID,
    TENANT_ID,
    URL_A,
)
from .test_remote_dify_approval import (
    publish_engine as _approval_publish_engine,
)
from .test_remote_dify_approval import (
    remote_release_app as remote_release_app,
)

remote_base_publish_engine = _approval_publish_engine


@pytest.fixture(name="publish_engine")
async def publish_engine_with_board_tracking(remote_base_publish_engine):
    from bisheng.company_board.domain.models.ledger import BoardLedger
    from bisheng.company_board.domain.models.supplement import BoardSupplement
    from bisheng.company_board.domain.repositories.publication import after_catalog_update, inserted
    from bisheng.database.models.app import App

    async with remote_base_publish_engine.begin() as conn:
        await conn.run_sync(BoardLedger.__table__.create)
        await conn.run_sync(BoardSupplement.__table__.create)

    catalog_listener = (Session, "do_orm_execute", after_catalog_update)
    insert_listener = (App, "after_insert", inserted)
    owned_listeners = []
    for listener, options in ((catalog_listener, {"retval": True}), (insert_listener, {})):
        if not event.contains(*listener):
            event.listen(*listener, **options)
            owned_listeners.append(listener)
    try:
        yield remote_base_publish_engine
    finally:
        for listener in owned_listeners:
            event.remove(*listener)


@pytest.mark.parametrize("trusted_share", [False, True], ids=["ordinary", "trusted-share"])
async def test_remote_dify_http_lifecycle(publish_db, remote_release_app, monkeypatch, trusted_share):
    from bisheng.app_publish.api.endpoints.remote_dify import router as publish_router
    from bisheng.app_runtime.api.endpoints.remote_dify import router as configuration_router
    from bisheng.app_runtime.application import remote_dify as configuration
    from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyRelease
    from bisheng.approval.domain.models.approval_instance import ApprovalInstance, ApprovalOutbox
    from bisheng.common.dependencies.user_deps import UserPayload
    from bisheng.common.errcode.base import BaseErrorCode
    from bisheng.common.middleware.remote_dify import RemoteDifyNoStoreMiddleware
    from bisheng.common.services.config_service import settings
    from bisheng.company_board.domain.models.ledger import BoardLedger
    from bisheng.core.config.remote_dify import RemoteDifyConf, RemoteDifySource, RemoteLinksConf
    from bisheng.database.models.audit_log import AuditLog
    from bisheng.workstation.api.endpoints.remote_dify import router as launch_router
    from bisheng.workstation.domain.services import remote_dify as workbench

    remote_release_app.permissions.update({"content_read", "metadata_edit", "stop"})
    remote_release_app.permissions.difference_update({"approved_start", "release_submit"})
    applicant = remote_release_app.applicant
    applicant.assert_effective_web_menu_contains = AsyncMock()
    actor = applicant
    visible = True
    url_b = "http://workflow.example/workflow/approved"
    url_c = "http://portal.example/docs?page=1#/desktop/doc"

    if trusted_share:
        origin = "http://portal.example:38080"
        path = "/next-chats/share"
        monkeypatch.delenv("BS_SECRET_KEYS_FILE", raising=False)
        auth = uuid4().hex
        url_c = f"{origin}{path}?shared_id=sample&from=chat&auth={auth}&theme=light"
        masked = url_c.replace(auth, "***")
        policy = RemoteLinksConf(
            trusted_share_sources=[{"origin": origin, "path": path, "allowed_auth_params": ["auth"]}]
        )
        monkeypatch.setattr(settings, "remote_links", policy)

    async def request_user():
        return actor

    async def check_visible(user, *, resource_type, resource_id, action):
        assert (resource_type, resource_id, action) == ("app", APP_ID, "visible")
        return visible

    async def current_person(user_ids):
        return {
            user_id: {"name": applicant.user_name, "state": "active", "tenant_id": TENANT_ID} for user_id in user_ids
        }

    history = AsyncMock()
    monkeypatch.setattr(configuration, "get_async_db_session", publish_db)
    monkeypatch.setattr(configuration, "check_business_action", check_visible)
    monkeypatch.setattr(configuration, "read_current_person_facts", current_person)
    monkeypatch.setattr(workbench, "_record_open", history)
    monkeypatch.setattr(
        settings,
        "remote_dify",
        RemoteDifyConf(
            sources=(
                RemoteDifySource(origin="https://dify.example", webapp_path_prefixes=("/chat",)),
                RemoteDifySource(origin="http://workflow.example", webapp_path_prefixes=("/workflow",)),
            )
        ),
    )
    api = FastAPI()
    api.add_middleware(RemoteDifyNoStoreMiddleware)
    api.include_router(configuration_router, prefix="/api/v1")
    api.include_router(publish_router, prefix="/api/v1/remote-dify-apps")
    api.include_router(launch_router, prefix="/api/v1")
    api.dependency_overrides[UserPayload.get_login_user] = request_user

    @api.exception_handler(BaseErrorCode)
    async def application_error(_request, exc):
        return JSONResponse({"status_code": exc.Code})

    management = f"/api/v1/remote-dify-apps/{APP_ID}"
    launch = f"/api/v1/workbench/remote-dify/{APP_ID}/launch"
    ledger_query = select(BoardLedger).where(
        BoardLedger.tenant_id == TENANT_ID, BoardLedger.kind == "release", BoardLedger.asset_key == f"app:{APP_ID}"
    )
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test.example") as client:
        first_launch = await client.post(launch)
        assert first_launch.json()["status_code"] != 200
        assert first_launch.headers["Cache-Control"] == "no-store"
        assert (await client.post(management + "/publish")).json()["status_code"] != 200
        remote_release_app.permissions.add("approved_start")
        first = (await client.post(management + "/publish")).json()["data"]
        assert first["app_state"] == "online"
        assert first["current_release_id"] == first["release_id"]
        async with publish_db() as session:
            first_publication = (await session.exec(ledger_query)).one()
            assert first_publication.effective_date is not None
        assert (await client.post(management + "/publish")).json()["data"] == first
        assert (await client.get(management)).json()["data"]["publish_status"] is None
        online = await client.post(launch)
        assert online.json()["data"]["open_mode"] == "embed"
        assert online.json().get("data", {}).get("webapp_url") == URL_A, online.json()
        assert online.headers["Cache-Control"] == "no-store"
        history.assert_awaited_once_with(applicant.user_id, APP_ID)

        edit = await client.patch(management, json={"webapp_url": url_b})
        assert edit.json()["status_code"] == 200
        assert (await client.post(launch)).json()["data"]["webapp_url"] == URL_A
        remote_release_app.permissions.remove("metadata_edit")
        iteration = (await client.post(management + "/publish")).json()["data"]
        assert iteration["app_state"] == "online"
        assert iteration["release_id"] != first["release_id"]
        assert (await client.post(launch)).json()["data"]["webapp_url"] == url_b
        assert (await client.post(management + "/stop")).json()["data"]["app_state"] == "stopped"
        monkeypatch.setattr(settings, "remote_dify", RemoteDifyConf())
        preview = await client.post("/api/v1/remote-dify-apps/preview", json={"webapp_url": url_c})
        assert preview.json()["data"] == {"open_mode": "redirect"}
        assert preview.headers["Cache-Control"] == "no-store"
        remote_release_app.permissions.add("metadata_edit")
        assert (await client.patch(management, json={"webapp_url": url_c})).json()["status_code"] == 200
        if trusted_share:
            detail = (await client.get(management)).json()["data"]
            assert auth not in repr(detail) and detail["draft_url"] == masked
            preview = await client.post("/api/v1/remote-dify-apps/preview", json={"webapp_url": masked})
            assert preview.json()["data"] == {"open_mode": "redirect"}
            changed = await client.patch(management, json={"webapp_url": masked.replace("sample", "changed")})
            assert changed.json()["status_code"] == 16117
            edit = await client.patch(management, json={"webapp_url": masked, "description": "updated"})
            assert edit.json()["status_code"] == 200
        staged = (await client.post(management + "/publish")).json()["data"]
        assert staged["app_state"] == "stopped"
        assert staged["current_release_id"] == iteration["release_id"]
        assert staged["staged_release_id"] == staged["release_id"]
        assert (await client.post(management + "/publish")).json()["data"] == staged
        assert "webapp_url" not in (await client.post(launch)).text
        assert (await client.post(management + "/resume")).json()["data"]["app_state"] == "online"
        assert "webapp_url" not in (await client.post(launch)).text
        launch += "?supports_redirect=true"
        if trusted_share:
            detail = (await client.get(management)).json()["data"]
            assert auth not in repr(detail) and detail["effective_url"] == masked
            monkeypatch.setattr(settings, "remote_links", RemoteLinksConf())
            assert "webapp_url" not in (await client.post(launch)).text
            assert (await client.post(management + "/publish")).json()["status_code"] == 16117
            monkeypatch.setattr(settings, "remote_links", policy)
        response = await client.post(launch)
        assert response.headers["Cache-Control"] == "no-store"
        opened = response.json()["data"]
        assert opened["webapp_url"] == url_c
        assert opened["open_mode"] == "redirect"
        monkeypatch.setattr(settings, "remote_dify", RemoteDifyConf(disabled_hosts=["portal.example"]))
        assert "webapp_url" not in (await client.post(launch)).text
        assert (await client.post(management + "/publish")).json()["status_code"] == 16117
        monkeypatch.setattr(settings, "remote_dify", RemoteDifyConf())

        visible = False
        denied = await client.post(launch)
        assert denied.json()["status_code"] != 200
        assert "webapp_url" not in denied.text
        visible = True
        actor = SimpleNamespace(user_id=applicant.user_id, tenant_id=2)
        denied = await client.post(launch)
        assert denied.json()["status_code"] != 200
        assert "webapp_url" not in denied.text

    async with publish_db() as session:
        assert not (await session.exec(select(ApprovalInstance))).all()
        assert not (await session.exec(select(ApprovalOutbox))).all()
        releases = (await session.exec(select(RemoteDifyRelease).order_by(RemoteDifyRelease.version_no))).all()
        stored = releases[-1].webapp_url
        if trusted_share:
            from bisheng.company_board.domain.services.heartbeat_probes import _target

            target = _target(
                TENANT_ID, {"id": f"app:{APP_ID}"}, {"release_id": staged["release_id"], "webapp_url": stored}
            )
            assert (target.method, target.payload) == ("HEAD", (origin + path,))
        assert [(item.webapp_url, item.approval_instance_id) for item in releases] == [
            (URL_A, None),
            (url_b, None),
            (url_c, None),
        ]
        events = (await session.exec(select(AuditLog).where(AuditLog.action == "app.publish"))).all()
        assert {event.audit_metadata["release_id"] for event in events} == {item.id for item in releases}
        assert all("webapp_url" not in event.audit_metadata for event in events)
        if trusted_share:
            assert auth not in repr(events)
        publication = (await session.exec(ledger_query)).one()
        assert (publication.id, publication.revision, publication.effective_date) == (
            first_publication.id,
            first_publication.revision,
            first_publication.effective_date,
        )


async def test_create_share_stores_ordinary_url_without_keyring(publish_db, monkeypatch, tmp_path):
    from bisheng.app_runtime.api.endpoints.remote_dify import router
    from bisheng.app_runtime.application import remote_dify
    from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyConfig
    from bisheng.app_runtime.domain.services import app_provision_service as provision
    from bisheng.app_runtime.domain.services.app_authorization_service import AppAuthorizationService
    from bisheng.common.dependencies.user_deps import UserPayload
    from bisheng.common.errcode.app_factory import RemoteDifyInvalidUrlError
    from bisheng.common.services.config_service import ConfigService, settings
    from bisheng.core.config.remote_dify import RemoteLinksConf

    user = SimpleNamespace(user_id=101, tenant_id=TENANT_ID)
    facts = {user.user_id: {"state": "active", "tenant_id": TENANT_ID}}
    monkeypatch.setattr(remote_dify, "read_current_person_facts", AsyncMock(return_value=facts))
    monkeypatch.setattr(AppAuthorizationService, "resolve_actor", AsyncMock(return_value=user))
    monkeypatch.setattr(provision, "get_async_db_session", publish_db)
    monkeypatch.setattr(provision.AppProvisionService, "_project_owner", AsyncMock())
    monkeypatch.setattr(settings, "remote_links", RemoteLinksConf())
    api = FastAPI()
    api.include_router(router, prefix="/api/v1")
    api.dependency_overrides[UserPayload.get_app_creator_user] = lambda: user
    auth = uuid4().hex
    url = f"http://10.201.190.78:38080/next-chats/share?shared_id=demo&from=chat&auth={auth}&theme=light"
    body = {"name": "Office assistant", "webapp_url": url}
    async with AsyncClient(transport=ASGITransport(app=api), base_url="http://test.example") as client:
        with pytest.raises(RemoteDifyInvalidUrlError):
            await client.post("/api/v1/remote-dify-apps", json=body)
        config = tmp_path / "config.yaml"
        config.write_text(
            """database_url: sqlite://
redis_url: redis://localhost:6379/1
celery_redis_url: redis://localhost:6379/2
"""
        )
        monkeypatch.delenv("BS_SECRET_KEYS_FILE", raising=False)
        monkeypatch.setenv(
            "BS_REMOTE_LINKS_TRUSTED_SOURCES",
            '[{"origin":"http://10.201.190.78:38080","path":"/next-chats/share","allowed_auth_params":["auth"]}]',
        )
        policy = ConfigService.load_settings_from_yaml(str(config)).remote_links
        monkeypatch.setattr(settings, "remote_links", policy)
        response = await client.post("/api/v1/remote-dify-apps", json=body)
        assert response.json()["status_code"] == 200 and auth not in response.text
    async with publish_db() as session:
        row = (await session.exec(select(RemoteDifyConfig))).one()
        assert row.app_id == response.json()["data"]["id"] and row.draft_url == url
