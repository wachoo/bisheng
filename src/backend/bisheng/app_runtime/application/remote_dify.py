"""Application boundary for approved Dify WebApp addresses."""

import re
import unicodedata
from datetime import datetime
from urllib.parse import parse_qsl, urlsplit

from loguru import logger
from sqlalchemy.exc import SQLAlchemyError

from bisheng.app_runtime.domain.repositories.remote_dify import RemoteDifyRepository
from bisheng.common.errcode.app_factory import (
    AppNotFoundError,
    AppStateConflictError,
    RemoteDifyInvalidUrlError,
    RemoteDifySourcesUnavailableError,
)
from bisheng.common.errcode.permission import PermissionDeniedError
from bisheng.core.config.remote_dify import (
    MAX_REMOTE_DIFY_URL_LENGTH,
    remote_dify_origin,
    remote_dify_path_segments,
    remote_dify_url_is_clean,
)
from bisheng.core.context.tenant import get_admin_scope_tenant_id, tenant_execution_scope
from bisheng.core.database import get_async_db_session
from bisheng.permission.application.business_authorization import check_business_action
from bisheng.user.application.runtime_identity import read_current_person_facts


def validate_remote_dify_url(url: str) -> str:
    from bisheng.common.services.config_service import settings

    if not settings.remote_dify.sources:
        raise RemoteDifySourcesUnavailableError()
    if not isinstance(url, str) or len(url) > MAX_REMOTE_DIFY_URL_LENGTH or not remote_dify_url_is_clean(url):
        raise RemoteDifyInvalidUrlError()
    if "#" in url or url.endswith("?"):
        raise RemoteDifyInvalidUrlError()
    try:
        parts = urlsplit(url)
        origin = remote_dify_origin(parts)
        remote_dify_path_segments(parts.path)
        if re.search(r"%(?![0-9a-fA-F]{2})", parts.query) or ";" in parts.query:
            raise ValueError("Ambiguous query encoding")
        pairs = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True, errors="strict")
    except ValueError:
        # Parser errors can contain the submitted address or query values.
        raise RemoteDifyInvalidUrlError() from None
    source = next((source for source in settings.remote_dify.sources if source.origin == origin), None)
    if source is None or not any(
        parts.path.rstrip("/").startswith(prefix + "/") for prefix in source.webapp_path_prefixes
    ):
        raise RemoteDifyInvalidUrlError()
    keys = {key for key, _ in pairs}
    if len(keys) != len(pairs) or keys.difference(source.allowed_query_keys):
        raise RemoteDifyInvalidUrlError()
    if any(char == "\\" or unicodedata.category(char).startswith("C") for _, value in pairs for char in value):
        raise RemoteDifyInvalidUrlError()
    return url


class RemoteDifyAppService:
    @staticmethod
    async def create(login_user, *, name: str, description: str | None, logo: str | None, webapp_url: str) -> dict:
        from bisheng.app_runtime.domain.services.app_authorization_service import AppAuthorizationService
        from bisheng.app_runtime.domain.services.app_provision_service import AppProvisionService

        tenant_id = get_admin_scope_tenant_id() or login_user.tenant_id
        facts = (await read_current_person_facts([login_user.user_id])).get(login_user.user_id)
        if not facts or facts["state"] != "active" or facts["tenant_id"] != tenant_id:
            raise PermissionDeniedError(reason="remote_dify_creator_membership_required")
        webapp_url = validate_remote_dify_url(webapp_url)
        actor = await AppAuthorizationService.resolve_actor(login_user)
        with tenant_execution_scope(tenant_id):
            app_id = await AppProvisionService.create_draft(
                name=name,
                description=description,
                logo=logo,
                owner_user_id=login_user.user_id,
                tenant_id=tenant_id,
                actor=actor,
                remote_dify_url=webapp_url,
            )
        return {"id": app_id, "app_kind": "remote_dify", "app_state": "draft"}

    @classmethod
    async def detail(cls, app_id: str, login_user) -> dict:
        async with get_async_db_session() as session:
            app, config = await cls._admit(session, app_id, login_user, "content_read")
            current = await RemoteDifyRepository.get_release(session, app, config.current_release_id)
            payload = {
                "id": app.id,
                "app_kind": app.app_kind,
                "app_state": app.state,
                "name": app.name,
                "description": app.description,
                "logo": app.logo,
                "draft_url": config.draft_url,
                "effective_url": cls._effective_url(current),
                "current_release_id": config.current_release_id,
                "staged_release_id": config.staged_release_id,
            }
        return payload

    @staticmethod
    def _effective_url(release) -> str | None:
        if release is None:
            return None
        try:
            return validate_remote_dify_url(release.webapp_url)
        except (RemoteDifyInvalidUrlError, RemoteDifySourcesUnavailableError):
            # The editor can repair the draft even when the saved release origin is disabled.
            return None

    @classmethod
    async def patch(cls, app_id: str, login_user, changes: dict) -> dict:
        async with get_async_db_session() as session:
            app, config = await cls._admit(session, app_id, login_user, "metadata_edit", lock=True)
            config.draft_url = validate_remote_dify_url(changes.get("webapp_url", config.draft_url))
            for field in ("name", "description", "logo"):
                if field in changes:
                    setattr(app, field, changes[field])
            if changes:
                app.update_time = datetime.now()
            result = {"id": app.id, "app_kind": app.app_kind, "app_state": app.state}
            await session.commit()
        return result

    @classmethod
    async def set_online(cls, app_id: str, login_user, *, online: bool) -> dict:
        from bisheng.app_runtime.domain.constants import AppAuditAction
        from bisheng.app_runtime.domain.services.app_state_service import AppStateService

        source_state, target_state = ("stopped", "online") if online else ("online", "stopped")
        async with get_async_db_session() as session:
            app, config = await cls._admit(
                session, app_id, login_user, "approved_start" if online else "stop", lock=True
            )
            if app.state != source_state:
                raise AppStateConflictError()
            if online:
                release = await RemoteDifyRepository.get_release(
                    session, app, config.staged_release_id or config.current_release_id
                )
                if release is None or release.outcome not in {"activated", "staged"}:
                    raise AppStateConflictError(reason="no_approved_release")
                validate_remote_dify_url(release.webapp_url)
                config.current_release_id = release.id
                config.staged_release_id = None
            if not await AppStateService.transition_remote_dify(
                session, app_id, from_state=source_state, to_state=target_state
            ):
                raise AppStateConflictError()
            await AppStateService.audit_remote_dify_lifecycle(
                session,
                app,
                login_user,
                action=AppAuditAction.RESUME if online else AppAuditAction.STOP,
                state=target_state,
                release_id=config.current_release_id,
            )
            result = {"app_state": target_state, "current_release_id": config.current_release_id}
            await session.commit()
        return result

    @staticmethod
    async def _admit(session, app_id: str, login_user, operation: str, *, lock: bool = False):
        from bisheng.app_runtime.domain.services.app_authorization_service import AppAuthorizationService

        app = await RemoteDifyRepository.get_app(session, app_id, lock=lock)
        await AppAuthorizationService.authorize_loaded_app(login_user, app, operation)
        config = await RemoteDifyRepository.get_config(session, app)
        if config is None:
            raise AppNotFoundError()
        return app, config

    @classmethod
    async def launch(cls, app_id: str, login_user, *, record_open) -> dict:
        from fastapi import HTTPException

        from bisheng.common.errcode.http_error import UnAuthorizedError

        facts = (await read_current_person_facts([login_user.user_id])).get(login_user.user_id)
        if not facts or facts["state"] != "active" or facts["tenant_id"] != login_user.tenant_id:
            raise AppNotFoundError()
        with tenant_execution_scope(login_user.tenant_id):
            try:
                await login_user.assert_effective_web_menu_contains(login_user.user_id, "apps")
            except HTTPException as error:
                if error.status_code != UnAuthorizedError.Code:
                    raise
                raise AppNotFoundError() from None
            async with get_async_db_session() as session:
                app = await RemoteDifyRepository.get_app(session, app_id, lock=True)
                if app is None or app.tenant_id != login_user.tenant_id or app.state not in {"online", "stopped"}:
                    raise AppNotFoundError()
                if not await check_business_action(
                    login_user, resource_type="app", resource_id=app.id, action="visible"
                ):
                    raise AppNotFoundError()
                if app.state == "stopped":
                    raise AppStateConflictError(reason="stopped")
                config = await RemoteDifyRepository.get_config(session, app)
                if config is None:
                    raise AppNotFoundError()
                release = await RemoteDifyRepository.get_release(session, app, config.current_release_id)
                if release is None or release.outcome not in {"activated", "staged"}:
                    raise AppNotFoundError()
                url = cls._effective_url(release)
                if url is None:
                    raise AppNotFoundError()
                result = {"name": app.name, "webapp_url": url, "release_id": release.id}
            try:
                await record_open(login_user.user_id, app_id)
            except SQLAlchemyError as exc:
                # Personal history is independent of whether the authorized release can open.
                logger.warning("Dify recent-use write failed for app_id={} ({})", app_id, type(exc).__name__)
            return result
