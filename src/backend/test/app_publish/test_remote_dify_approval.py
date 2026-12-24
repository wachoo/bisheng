"""F124 approval snapshots and authenticated remote release execution."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bisheng.app_publish.domain.services.app_publish_scenario_handler import AppPublishScenarioHandler


async def test_remote_execution_identity_supports_single_tenant_without_membership_row(monkeypatch):
    from bisheng.common.errcode.permission import PermissionDeniedError
    from bisheng.user.application import runtime_identity

    account = SimpleNamespace(user_id=101, user_name="Applicant", token_version=4, delete=0)
    monkeypatch.setattr(runtime_identity, "current_person_rows", AsyncMock(return_value=[(account, None)]))
    monkeypatch.setattr(runtime_identity.settings.multi_tenant, "enabled", False)
    init_user = AsyncMock(return_value=account)
    monkeypatch.setattr(runtime_identity.UserPayload, "init_login_user", init_user)

    assert await runtime_identity.resolve_current_person_in_tenant(101, 1) is account
    init_user.assert_awaited_once_with(user_id=101, user_name="Applicant", tenant_id=1, token_version=4)
    with pytest.raises(PermissionDeniedError):
        await runtime_identity.resolve_current_person_in_tenant(101, 2)


async def test_remote_approval_freezes_review_identifiers_without_url():
    request = SimpleNamespace(
        business_name="Dify application",
        business_resource_id="app-1",
        payload_snapshot={
            "release_target": "remote_dify",
            "release_id": "release-1",
            "release_kind": "iteration",
            "webapp_url": "https://dify.example/chat/not-for-the-generic-snapshot",
        },
    )

    detail = await AppPublishScenarioHandler().build_detail(request)

    assert detail["release_target"] == "remote_dify"
    assert detail["release_id"] == "release-1"
    assert "dify.example" not in repr(detail)
    assert "tier" not in detail


async def test_remote_callback_refuses_a_payload_without_a_persisted_approval(monkeypatch):
    from bisheng.approval.application import remote_dify
    from bisheng.common.errcode.approval import ApprovalRequestPermissionDeniedError

    async def missing_approval(instance_id, payload):
        assert instance_id == 7
        return False

    monkeypatch.setattr(remote_dify, "execute_remote_dify_callback", missing_approval)

    with pytest.raises(ApprovalRequestPermissionDeniedError):
        await AppPublishScenarioHandler().on_approved(7, {"release_target": "remote_dify", "release_id": "forged"})


APP_ID = "remote-test-app"
TENANT_ID = 1
APPLICANT_ID = 101
APPROVER_ID = 102
URL_A = "https://dify.example/chat/first"
URL_B = "https://dify.example/chat/second"


@pytest.fixture
async def publish_engine(tmp_path):
    """Use separate connections for the approval work unit and its policy reads."""
    from importlib import import_module

    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlmodel import SQLModel

    from .conftest import _METADATA_MODULES, _TABLES, _sqlite_ddl_quirks

    for module in (*_METADATA_MODULES, "bisheng.app_runtime.domain.models.remote_dify"):
        import_module(module)
    tables = [
        SQLModel.metadata.tables[name] for name in (*_TABLES, "app_remote_dify_config", "app_remote_dify_release")
    ]
    database = tmp_path / "remote_approval.sqlite3"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database.as_posix()}")
    with _sqlite_ddl_quirks(tables):
        async with engine.begin() as conn:
            await conn.run_sync(lambda sync_conn: SQLModel.metadata.create_all(sync_conn, tables=tables))
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def remote_release_app(publish_db, monkeypatch):
    from sqlmodel import select

    from bisheng.app_publish.domain.services import remote_dify_publish_service as publish
    from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyConfig
    from bisheng.approval.application import app_candidates, remote_dify
    from bisheng.approval.domain.models.approval_scenario import ApprovalNodeDefinition
    from bisheng.approval.domain.services import approval_gate
    from bisheng.approval.domain.services.approval_notification_service import ApprovalNotificationService
    from bisheng.approval.domain.services.approval_seed_service import seed_approval_scenarios_in_session
    from bisheng.common.errcode.permission import PermissionDeniedError
    from bisheng.common.services.config_service import settings
    from bisheng.core.config.remote_dify import RemoteDifyConf, RemoteDifySource
    from bisheng.database.models.app import App

    async with publish_db() as session:
        await seed_approval_scenarios_in_session(session, TENANT_ID)
        nodes = (await session.exec(select(ApprovalNodeDefinition))).all()
        for node in nodes:
            node.approver_config = {"approver_user_ids": [APPROVER_ID]}
        session.add(
            App(
                id=APP_ID,
                tenant_id=TENANT_ID,
                app_kind="remote_dify",
                owner_user_id=APPLICANT_ID,
                name="Remote Dify test",
                slug=APP_ID,
                state="draft",
            )
        )
        session.add(RemoteDifyConfig(app_id=APP_ID, tenant_id=TENANT_ID, draft_url=URL_A))
        await session.commit()

    applicant = SimpleNamespace(user_id=APPLICANT_ID, user_name="Applicant", tenant_id=TENANT_ID, is_global_super=False)
    permissions = {"approved_start", "release_submit", "management_read", "withdraw"}

    async def applicant_identity(user_id, tenant_id):
        assert (user_id, tenant_id) == (APPLICANT_ID, TENANT_ID)
        return applicant

    async def authorize(actor, app, operation, **kwargs):
        assert app.id == APP_ID
        assert getattr(actor, "user_id", None) == APPLICANT_ID
        if operation not in permissions:
            raise PermissionDeniedError(reason="test_permission_removed")

    async def administrator_ids(tenant_id):
        assert tenant_id == TENANT_ID
        return (APPROVER_ID,)

    async def quiet_notification(*args, **kwargs):
        pass

    dispatches = []

    async def record_dispatch(outbox_id):
        dispatches.append(outbox_id)

    monkeypatch.setattr(publish, "get_async_db_session", publish_db)
    monkeypatch.setattr(remote_dify, "get_async_db_session", publish_db)
    monkeypatch.setattr(publish, "resolve_current_person_in_tenant", applicant_identity)
    monkeypatch.setattr(publish.AppAuthorizationService, "authorize_loaded_app", authorize)
    monkeypatch.setattr(app_candidates, "administrator_ids", administrator_ids)
    monkeypatch.setattr(app_candidates.AppCandidateRepository, "eligible_ids", AsyncMock(return_value=[APPROVER_ID]))
    monkeypatch.setattr(ApprovalNotificationService, "notify_users", quiet_notification)
    monkeypatch.setattr(ApprovalNotificationService, "notify_admins", quiet_notification)
    monkeypatch.setattr(approval_gate, "AuditLogDao", SimpleNamespace(ainsert_v2=quiet_notification))
    monkeypatch.setattr(approval_gate.ApprovalGate, "_notify_admins_of_exception", staticmethod(quiet_notification))
    monkeypatch.setattr(remote_dify, "dispatch_remote_dify_outbox", record_dispatch)
    monkeypatch.setattr(
        settings,
        "remote_dify",
        RemoteDifyConf(sources=(RemoteDifySource(origin="https://dify.example", webapp_path_prefixes=("/chat",)),)),
    )
    return SimpleNamespace(applicant=applicant, permissions=permissions, dispatches=dispatches)


async def _submit_legacy(publish_db):
    """Seed rows written by the previous version using the shared approval engine."""
    from bisheng.app_publish.domain.repositories.remote_dify_publish_repository import RemoteDifyPublishRepository
    from bisheng.app_publish.domain.services.remote_dify_publish_service import _binding
    from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyRelease
    from bisheng.approval.domain.repositories.approval_transaction import ApprovalTransaction
    from bisheng.approval.domain.schemas.approval_center_schema import ApprovalGateRequest
    from bisheng.approval.domain.services.approval_gate import ApprovalGate
    from bisheng.approval.domain.services.approval_registry import ApprovalRegistry
    from bisheng.approval.domain.services.approval_runtime_handler_factory import build_runtime_handler

    scenario = "app_publish_request"
    registry = ApprovalRegistry.with_default_presets()
    registry.register_handler(scenario, await build_runtime_handler(scenario))
    async with publish_db() as session, session.begin():
        repo = RemoteDifyPublishRepository(session)
        app = await repo.get_app(APP_ID, TENANT_ID)
        config = await repo.get_config(app)
        latest = await repo.get_latest_release(app.id, TENANT_ID)
        release = RemoteDifyRelease(
            app_id=APP_ID,
            tenant_id=TENANT_ID,
            owner_user_id=APPLICANT_ID,
            applicant_user_id=APPLICANT_ID,
            kind="initial" if app.state == "draft" else "iteration",
            version_no=latest.version_no + 1 if latest else 1,
            webapp_url=config.draft_url,
            previous_release_id=config.current_release_id,
        )
        approval = await ApprovalGate(
            registry=registry, instance_repository=ApprovalTransaction(session)
        ).request_or_pass(
            ApprovalGateRequest(
                tenant_id=TENANT_ID,
                scenario_code=scenario,
                business_key=release.id,
                business_resource_type="app",
                business_resource_id=APP_ID,
                business_name=app.name,
                applicant_user_id=APPLICANT_ID,
                applicant_user_name="Applicant",
                payload_snapshot=_binding(release),
            )
        )
        release.approval_instance_id = approval.instance_id
        config.inflight_release_id = release.id
        await repo.save(release, config)
        return {
            "release_id": release.id,
            "approval_instance_id": approval.instance_id,
            "approval_status": approval.decision.value,
        }


async def _decide(approval, action="approve"):
    from bisheng.approval.domain.repositories.approval_instance_repository import ApprovalInstanceRepository
    from bisheng.approval.domain.services.approval_center_service import ApprovalCenterService

    tasks = await ApprovalInstanceRepository.list_tasks(approval["approval_instance_id"])
    assert len(tasks) == 1
    return await ApprovalCenterService.decide_task_api(
        task_id=tasks[0].id,
        action=action,
        operator_user_id=APPROVER_ID,
        operator_user_name="Approver",
        operator_tenant_id=TENANT_ID,
    )


async def _read_app(publish_db):
    from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyConfig, RemoteDifyRelease
    from bisheng.database.models.app import App

    async with publish_db() as session:
        app = await session.get(App, APP_ID)
        config = await session.get(RemoteDifyConfig, APP_ID)
        current = await session.get(RemoteDifyRelease, config.current_release_id) if config.current_release_id else None
        staged = await session.get(RemoteDifyRelease, config.staged_release_id) if config.staged_release_id else None
        return app.state, config, current, staged


async def test_approval_masks_trusted_share(publish_db, remote_release_app, monkeypatch):
    from bisheng.app_publish.domain.services.remote_dify_publish_service import RemoteDifyPublishService
    from bisheng.app_runtime.application.remote_dify import store_remote_link
    from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyConfig
    from bisheng.approval.domain.repositories.approval_instance_repository import ApprovalInstanceRepository
    from bisheng.common.services.config_service import settings
    from bisheng.core.config.remote_dify import RemoteLinksConf

    rule = {"origin": "https://portal.example", "path": "/share", "allowed_auth_params": ["auth"]}
    monkeypatch.setattr(settings, "remote_links", RemoteLinksConf(trusted_share_sources=[rule]))
    async with publish_db() as session:
        config = await session.get(RemoteDifyConfig, APP_ID)
        config.draft_url = store_remote_link("https://portal.example/share?auth=sample-only")
        await session.commit()

    one = await _submit_legacy(publish_db)
    instance = await ApprovalInstanceRepository.get_instance(one["approval_instance_id"])
    review = await RemoteDifyPublishService.read_review(instance)
    assert review == {"submitted_url": "https://portal.example/share?auth=***", "previous_url": None}
    assert "sample-only" not in repr(instance.payload_snapshot) + repr(instance.detail_snapshot)


async def test_remote_outbox_executes_only_human_approved_frozen_url(publish_db, remote_release_app):
    from bisheng.app_publish.domain.services.remote_dify_publish_service import RemoteDifyPublishService
    from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyConfig
    from bisheng.approval.domain.repositories.approval_instance_repository import ApprovalInstanceRepository
    from bisheng.common.errcode.app_factory import AppStateConflictError
    from bisheng.common.errcode.approval import ApprovalRequestAlreadyProcessedError
    from bisheng.worker.approval.tasks import _execute_approval_outbox_async

    one = await _submit_legacy(publish_db)
    assert one["approval_status"] == "pending"
    assert (await _read_app(publish_db))[0] == "draft"
    assert not remote_release_app.dispatches
    with pytest.raises(AppStateConflictError):
        await RemoteDifyPublishService.publish(APP_ID, remote_release_app.applicant)

    async with publish_db() as session:
        config = await session.get(RemoteDifyConfig, APP_ID)
        config.draft_url = URL_B
        await session.commit()
    instance = await ApprovalInstanceRepository.get_instance(one["approval_instance_id"])
    assert await RemoteDifyPublishService.read_review(instance) == {"submitted_url": URL_A, "previous_url": None}
    assert URL_A not in repr(instance.payload_snapshot) + repr(instance.detail_snapshot)

    from bisheng.approval.domain.services.approval_center_service import ApprovalCenterService
    from bisheng.common.errcode.approval import ApprovalRequestPermissionDeniedError

    (task,) = await ApprovalInstanceRepository.list_tasks(one["approval_instance_id"])
    with pytest.raises(ApprovalRequestPermissionDeniedError):
        await ApprovalCenterService.decide_task_api(
            task_id=task.id,
            action="approve",
            operator_user_id=APPLICANT_ID,
            operator_user_name="Applicant",
            operator_tenant_id=TENANT_ID,
            operator_is_admin=True,
        )
    result = await _decide(one)
    assert result["instance_status"] == "approved"
    with pytest.raises(ApprovalRequestAlreadyProcessedError):
        await _decide(one)
    assert len(remote_release_app.dispatches) == 1
    assert await _execute_approval_outbox_async(remote_release_app.dispatches[0])
    assert await _execute_approval_outbox_async(remote_release_app.dispatches[0])
    state, config, current, staged = await _read_app(publish_db)
    assert (state, current.webapp_url, config.draft_url) == ("online", URL_A, URL_B)
    assert config.inflight_release_id is None
    assert staged is None


async def test_remote_admin_retry_rechecks_applicant_and_stages_when_stopped(publish_db, remote_release_app):
    from sqlmodel import select

    from bisheng.app_publish.domain.services.remote_dify_publish_service import RemoteDifyPublishService
    from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyConfig
    from bisheng.approval.domain.models.approval_instance import ApprovalException
    from bisheng.approval.domain.services.approval_exception_service import ApprovalExceptionService
    from bisheng.database.models.app import App
    from bisheng.worker.approval.tasks import _execute_approval_outbox_async

    service = RemoteDifyPublishService
    one = await _submit_legacy(publish_db)
    await _decide(one)
    assert await _execute_approval_outbox_async(remote_release_app.dispatches.pop())
    async with publish_db() as session:
        config = await session.get(RemoteDifyConfig, APP_ID)
        config.draft_url = URL_B
        await session.commit()

    two = await _submit_legacy(publish_db)
    await _decide(two)
    remote_release_app.permissions.remove("release_submit")
    assert not await _execute_approval_outbox_async(remote_release_app.dispatches.pop())
    status = await service.get_status(APP_ID, remote_release_app.applicant)
    assert status["approval_status"] == "execute_failed"
    assert (await _read_app(publish_db))[2].webapp_url == URL_A

    async with publish_db() as session:
        exception = (
            await session.exec(
                select(ApprovalException).where(ApprovalException.instance_id == two["approval_instance_id"])
            )
        ).one()
        app = await session.get(App, APP_ID)
        app.state = "stopped"
        await session.commit()
    retry = await ApprovalExceptionService.retry_exception_api(
        exception_id=exception.id,
        action="retry",
        operator_user_id=APPROVER_ID,
        tenant_id=TENANT_ID,
    )
    assert retry["status"] == "open"

    remote_release_app.permissions.add("release_submit")
    retry = await ApprovalExceptionService.retry_exception_api(
        exception_id=exception.id,
        action="retry",
        operator_user_id=APPROVER_ID,
        tenant_id=TENANT_ID,
    )
    assert retry["status"] == "resolved"
    state, config, current, staged = await _read_app(publish_db)
    assert (state, current.webapp_url, staged.webapp_url) == ("stopped", URL_A, URL_B)
    assert config.inflight_release_id is None


@pytest.mark.parametrize("action", ["withdraw", "reject"])
async def test_remote_decision_releases_only_its_reservation(publish_db, remote_release_app, action):
    from bisheng.app_publish.domain.services.remote_dify_publish_service import RemoteDifyPublishService
    from bisheng.common.errcode.approval import ApprovalInstanceNotPendingError

    service = RemoteDifyPublishService
    release = await _submit_legacy(publish_db)
    if action == "withdraw":
        await service.withdraw(
            APP_ID, remote_release_app.applicant, expected_instance_id=release["approval_instance_id"]
        )
    else:
        await _decide(release, action)
    state, config, current, staged = await _read_app(publish_db)
    assert (state, config.inflight_release_id, current, staged) == ("draft", None, None, None)
    next_release = await service.publish(APP_ID, remote_release_app.applicant)
    with pytest.raises(ApprovalInstanceNotPendingError):
        await service.withdraw(
            APP_ID, remote_release_app.applicant, expected_instance_id=release["approval_instance_id"]
        )
    state, config, current, staged = await _read_app(publish_db)
    assert (state, config.inflight_release_id, current.id) == ("online", None, next_release["release_id"])


async def test_hosted_package_version_scope_excludes_remote_app(publish_db, remote_release_app):
    from bisheng.app_publish.domain.services.version_service import VersionService
    from bisheng.database.models.app import App

    hosted_id = "hosted-test-app"
    async with publish_db() as session:
        session.add(
            App(
                id=hosted_id,
                tenant_id=TENANT_ID,
                owner_user_id=APPLICANT_ID,
                name="Hosted test",
                slug=hosted_id,
                state="draft",
            )
        )
        await session.commit()

    assert await VersionService.get_app_scoped(APP_ID) is None
    hosted = await VersionService.get_app_scoped(hosted_id)
    assert hosted.id == hosted_id
    assert hosted.state == "draft"


async def test_remote_outbox_rejects_an_approved_flag_without_human_decision(publish_db, remote_release_app):
    from bisheng.approval.domain.models.approval_instance import ApprovalInstance, ApprovalOutbox
    from bisheng.common.errcode.approval import ApprovalRequestPermissionDeniedError
    from bisheng.worker.approval.tasks import _execute_approval_outbox_async

    result = await _submit_legacy(publish_db)
    async with publish_db() as session:
        instance = await session.get(ApprovalInstance, result["approval_instance_id"])
        instance.status = "approved"
        outbox = ApprovalOutbox(
            tenant_id=TENANT_ID,
            instance_id=instance.id,
            handler_key=instance.handler_key,
            payload_snapshot=instance.payload_snapshot,
        )
        session.add(outbox)
        await session.commit()

    with pytest.raises(ApprovalRequestPermissionDeniedError):
        await _execute_approval_outbox_async(outbox.id)
    state, config, current, _ = await _read_app(publish_db)
    assert (state, current, config.inflight_release_id) == ("draft", None, result["release_id"])


async def test_remote_route_recovery_refuses_pass_and_cancel_releases_reservation(publish_db, remote_release_app):
    from sqlmodel import select

    from bisheng.approval.domain.models.approval_instance import ApprovalException
    from bisheng.approval.domain.models.approval_scenario import ApprovalRouteRule, ApprovalScenario
    from bisheng.approval.domain.services.approval_exception_service import ApprovalExceptionService
    from bisheng.common.errcode.approval import ApprovalRequestPermissionDeniedError, ApprovalRetryNoFlowRouteError

    async with publish_db() as session:
        statement = (
            select(ApprovalRouteRule)
            .join(ApprovalScenario, ApprovalRouteRule.scenario_id == ApprovalScenario.id)
            .where(ApprovalScenario.scenario_code == "app_publish_request")
        )
        route = (await session.exec(statement)).one()
        route.route_type = "pass"
        await session.commit()

    result = await _submit_legacy(publish_db)
    assert result["approval_status"] == "exception"
    async with publish_db() as session:
        record = (
            await session.exec(
                select(ApprovalException).where(ApprovalException.instance_id == result["approval_instance_id"])
            )
        ).one()
        assert record.exception_type == "route_missing"

    with pytest.raises(ApprovalRetryNoFlowRouteError):
        await ApprovalExceptionService.retry_exception_api(
            exception_id=record.id, action="retry", operator_user_id=APPROVER_ID, tenant_id=TENANT_ID
        )
    with pytest.raises(ApprovalRequestPermissionDeniedError):
        await ApprovalExceptionService.retry_exception_api(
            exception_id=record.id, action="mark_manually_completed", operator_user_id=APPROVER_ID, tenant_id=TENANT_ID
        )
    assert not remote_release_app.dispatches
    await ApprovalExceptionService.cancel_exception_api(
        exception_id=record.id, operator_user_id=APPROVER_ID, tenant_id=TENANT_ID, reason="route repair"
    )
    state, config, current, _ = await _read_app(publish_db)
    assert (state, config.inflight_release_id, current) == ("draft", None, None)
