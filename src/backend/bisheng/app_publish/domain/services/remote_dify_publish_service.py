"""Direct Dify releases and lifecycle support for existing approvals."""

from contextlib import contextmanager

from bisheng.app_publish.domain.repositories.remote_dify_publish_repository import RemoteDifyPublishRepository
from bisheng.app_runtime.domain.constants import AppAuditAction
from bisheng.app_runtime.domain.services.app_authorization_service import AppAuthorizationService
from bisheng.app_runtime.domain.services.app_state_service import AppStateService
from bisheng.approval.application.execution_source import get_business_approval
from bisheng.common.errcode.app_factory import AppNotFoundError, AppStateConflictError
from bisheng.common.errcode.approval import ApprovalRequestPermissionDeniedError
from bisheng.common.errcode.permission import PermissionDeniedError
from bisheng.core.context.tenant import get_current_tenant_id, tenant_execution_scope
from bisheng.core.database import get_async_db_session
from bisheng.open_api.application.runtime_authorization import without_open_api_identity
from bisheng.permission.application.identity import reset_current_permission_actor, set_current_permission_actor
from bisheng.user.application.runtime_identity import resolve_current_person_in_tenant

SCENARIO_CODE = "app_publish_request"
RELEASE_TARGET = "remote_dify"


def matches_binding(instance, release):
    return (
        release is not None
        and instance.scenario_code == SCENARIO_CODE
        and instance.business_resource_type == "app"
        and instance.business_resource_id == release.app_id
        and instance.tenant_id == release.tenant_id
        and instance.business_key == release.id
        and instance.id == release.approval_instance_id
        and instance.applicant_user_id == release.applicant_user_id
        and all(instance.payload_snapshot.get(key) == value for key, value in _binding(release).items())
    )


def _binding(release):
    return {
        "release_target": RELEASE_TARGET,
        "app_id": release.app_id,
        "release_id": release.id,
        "release_kind": release.kind,
        "tenant_id": release.tenant_id,
        "owner_user_id": release.owner_user_id,
        "self_review_user_id": release.applicant_user_id,
        "version_no": release.version_no,
    }


def _operation(kind: str) -> str:
    return "approved_start" if kind == "initial" else "release_submit"


@contextmanager
def _applicant_scope(tenant_id):
    with tenant_execution_scope(tenant_id), without_open_api_identity():
        actor_token = set_current_permission_actor(None)
        try:
            yield
        finally:
            reset_current_permission_actor(actor_token)


def _status(release, instance_id, status, user_id):
    return {
        "release_id": release.id,
        "approval_instance_id": instance_id,
        "approval_status": status,
        "release_kind": release.kind,
        "is_applicant": release.applicant_user_id == user_id,
        "outcome": release.outcome,
    }


def _published(state, config, release):
    return {
        "app_state": state,
        "current_release_id": config.current_release_id,
        "staged_release_id": config.staged_release_id,
        "release_id": release.id,
    }


async def _apply_release(repository, app, config, release) -> str:
    state = app.state
    if release.kind == "initial":
        if state != "draft" or not await AppStateService.transition_remote_dify(
            repository.session, app.id, from_state="draft", to_state="online"
        ):
            raise AppStateConflictError()
        state = "online"
    if state == "online":
        config.current_release_id = release.id
        release.outcome = "activated"
    elif state == "stopped":
        config.staged_release_id = release.id
        release.outcome = "staged"
    else:
        raise AppStateConflictError()
    config.inflight_release_id = None
    await repository.save(config, release)
    return state


class RemoteDifyPublishService:
    @staticmethod
    async def publish(app_id, login_user):
        """Publish a saved URL with the existing app publish action."""
        from bisheng.app_runtime.application.remote_dify import validate_remote_dify_url
        from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyRelease

        actor = await AppAuthorizationService.resolve_actor(login_user)
        tenant_id = get_current_tenant_id() or actor.tenant_id
        if actor.subject_type != "user" or actor.subject_id != login_user.user_id:
            raise PermissionDeniedError(reason="remote_dify_person_required")
        async with get_async_db_session() as session, session.begin():
            repository = RemoteDifyPublishRepository(session)
            app = await repository.get_app(app_id, tenant_id, lock=True)
            if app is None or app.state not in {"draft", "online", "stopped"}:
                raise AppNotFoundError()
            await AppAuthorizationService.authorize_loaded_app(actor, app, "approved_start")
            kind = "initial" if app.state == "draft" else "iteration"
            config = await repository.get_config(app)
            if config is None:
                raise AppNotFoundError()
            if config.inflight_release_id is not None:
                raise AppStateConflictError(reason="pending_approval")
            url = validate_remote_dify_url(config.draft_url)
            previous_release = await repository.get_release(app.id, tenant_id, config.current_release_id)
            if kind == "iteration" and previous_release is None:
                raise AppStateConflictError()
            next_release = previous_release
            if app.state == "stopped" and config.staged_release_id:
                next_release = await repository.get_release(app.id, tenant_id, config.staged_release_id)
            if (
                kind == "iteration"
                and next_release is not None
                and next_release.outcome in {"activated", "staged"}
                and next_release.webapp_url == url
            ):
                return _published(app.state, config, next_release)
            latest_release = await repository.get_latest_release(app.id, tenant_id)
            release = RemoteDifyRelease(
                app_id=app.id,
                tenant_id=tenant_id,
                owner_user_id=app.owner_user_id,
                applicant_user_id=actor.subject_id,
                kind=kind,
                version_no=(latest_release.version_no + 1) if latest_release else 1,
                webapp_url=url,
                previous_release_id=previous_release.id if previous_release else None,
            )
            state = await _apply_release(repository, app, config, release)
            await AppStateService.audit_remote_dify_lifecycle(
                session, app, login_user, action=AppAuditAction.PUBLISH, state=state, release_id=release.id
            )
            return _published(state, config, release)

    @staticmethod
    async def get_status(app_id, login_user):
        actor = await AppAuthorizationService.resolve_actor(login_user)
        tenant_id = get_current_tenant_id() or actor.tenant_id
        async with get_async_db_session() as session:
            repository = RemoteDifyPublishRepository(session)
            app = await repository.get_app(app_id, tenant_id)
            if app is None:
                raise AppNotFoundError()
            await AppAuthorizationService.authorize_loaded_app(actor, app, "management_read")
            release = await repository.get_latest_release(app.id, tenant_id)
            if release is None or release.approval_instance_id is None:
                return None
            approval = await get_business_approval(release.approval_instance_id)
            if approval is None or not matches_binding(approval, release):
                return None
            return _status(release, approval.id, approval.status, actor.subject_id)

    @staticmethod
    async def withdraw(app_id, login_user, *, expected_instance_id, reason=None, ip_address=None):
        from bisheng.approval.application.remote_dify import withdraw_remote_dify_approval

        actor = await AppAuthorizationService.resolve_actor(login_user)
        if actor.subject_type != "user" or actor.subject_id != login_user.user_id:
            raise PermissionDeniedError(reason="remote_dify_person_required")
        return await withdraw_remote_dify_approval(
            instance_id=expected_instance_id,
            tenant_id=get_current_tenant_id() or actor.tenant_id,
            app_id=app_id,
            operator_user_id=actor.subject_id,
            operator_user_name=login_user.user_name,
            reason=reason,
            ip_address=ip_address,
        )

    @staticmethod
    async def read_review(instance):
        """Only called after the task, request or administrator detail read guard."""
        from bisheng.app_runtime.application.remote_dify import display_remote_link

        with tenant_execution_scope(instance.tenant_id):
            async with get_async_db_session() as session:
                repository = RemoteDifyPublishRepository(session)
                release = await repository.get_release(
                    instance.business_resource_id, instance.tenant_id, instance.business_key
                )
                if not matches_binding(instance, release):
                    return None
                previous = await repository.get_release(release.app_id, release.tenant_id, release.previous_release_id)
                return {
                    "submitted_url": display_remote_link(release.webapp_url),
                    "previous_url": display_remote_link(previous.webapp_url) if previous else None,
                }

    @staticmethod
    async def apply_approval(session, instance):
        from bisheng.app_runtime.application.remote_dify import validate_remote_dify_url

        repository = RemoteDifyPublishRepository(session)
        app = await repository.get_app(instance.business_resource_id, instance.tenant_id, lock=True)
        if app is None or app.state not in {"draft", "online", "stopped"}:
            raise AppNotFoundError()
        config, release = await RemoteDifyPublishService._reserved_release(repository, app, instance)
        with _applicant_scope(instance.tenant_id):
            identity = await resolve_current_person_in_tenant(release.applicant_user_id, release.tenant_id)
            actor = await AppAuthorizationService.resolve_actor(identity)
            if (
                actor.subject_type != "user"
                or actor.subject_id != release.applicant_user_id
                or actor.tenant_id != release.tenant_id
            ):
                raise PermissionDeniedError(reason="remote_dify_applicant_changed")
            await AppAuthorizationService.authorize_loaded_app(actor, app, _operation(release.kind))
            validate_remote_dify_url(release.webapp_url)
            await _apply_release(repository, app, config, release)

    @staticmethod
    async def finish_without_publish(session, instance, outcome, *, withdrawing_user_id=None):
        repository = RemoteDifyPublishRepository(session)
        app = await repository.get_app(instance.business_resource_id, instance.tenant_id, lock=True)
        if app is None:
            raise AppNotFoundError()
        config, release = await RemoteDifyPublishService._reserved_release(repository, app, instance)
        if withdrawing_user_id is not None:
            with _applicant_scope(instance.tenant_id):
                identity = await resolve_current_person_in_tenant(withdrawing_user_id, instance.tenant_id)
                await AppAuthorizationService.authorize_loaded_app(identity, app, "withdraw")
        config.inflight_release_id = None
        release.outcome = outcome
        await repository.save(config, release)

    @staticmethod
    async def _reserved_release(repository, app, instance):
        config = await repository.get_config(app)
        release = await repository.get_release(app.id, app.tenant_id, instance.business_key)
        if (
            not matches_binding(instance, release)
            or config is None
            or config.inflight_release_id != release.id
            or release.outcome is not None
        ):
            raise ApprovalRequestPermissionDeniedError()
        return config, release
