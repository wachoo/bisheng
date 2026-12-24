"""Application boundary for external links and approved Dify embeds."""

import ipaddress
import re
import unicodedata
from datetime import datetime
from urllib.parse import parse_qsl, unquote, urlsplit
from uuid import uuid4

from loguru import logger
from sqlalchemy.exc import SQLAlchemyError

from bisheng.app_runtime.domain.repositories.remote_dify import RemoteDifyRepository
from bisheng.common.errcode.app_factory import (
    AppNotFoundError,
    AppStateConflictError,
    RemoteDifyInvalidUrlError,
)
from bisheng.common.errcode.permission import PermissionDeniedError
from bisheng.core.config.remote_dify import (
    MAX_REMOTE_DIFY_URL_LENGTH,
    credential_query_key,
    remote_dify_origin,
    remote_dify_path_segments,
)
from bisheng.core.config.secret_crypto import (
    CredentialConfigurationError,
    CredentialDecryptionError,
    get_keyring,
    is_legacy_secret_mode,
)
from bisheng.core.context.tenant import get_admin_scope_tenant_id, tenant_execution_scope
from bisheng.core.database import get_async_db_session
from bisheng.permission.application.business_authorization import check_business_action
from bisheng.user.application.runtime_identity import read_current_person_facts


def _query_keys(query: str) -> set[str]:
    keys = [key for key, _ in parse_qsl(query, keep_blank_values=True, errors="strict")]
    if ";" in query or len(set(keys)) != len(keys) or any(credential_query_key(key) for key in keys):
        raise ValueError("Invalid query keys")
    return set(keys)


def _is_public_ip(host: str) -> bool:
    # Classify literal addresses only. Never resolve user-provided hostnames here.
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return False


_SEALED = "share:v1:"
_MASK = "***"


def _share_query(query: str, allowed: tuple[str, ...], *, preview: bool) -> bool:
    # Only literal top-level parameters can use a share exception. No nested URLs or fragments.
    if not any(credential_query_key(k) for k, _ in parse_qsl(query, keep_blank_values=True, errors="strict")):
        return False
    seen = set()
    for field in query.split("&"):
        key, sep, value = field.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", key) or key.lower() in seen:
            raise ValueError()
        seen.add(key.lower())
        if credential_query_key(key):
            if key not in allowed:
                raise ValueError()
            if preview and value == _MASK:
                continue
        if not re.fullmatch(r"[A-Za-z0-9._~-]+={0,2}", value):
            raise ValueError()
    return True


def _classify(url: str, *, preview: bool = False) -> tuple[str, bool]:
    """Validate a browser link without fetching it. Only opted-in publish routes may be framed."""
    from bisheng.common.services.config_service import settings

    if not isinstance(url, str) or not url or len(url) > MAX_REMOTE_DIFY_URL_LENGTH:
        raise RemoteDifyInvalidUrlError()
    config = settings.remote_dify
    try:
        if any(c.isspace() or unicodedata.category(c).startswith("C") for c in url):
            raise ValueError()
        parts = urlsplit(url)
        origin = remote_dify_origin(parts)
        host = urlsplit(origin).hostname
        if not host or any(host == blocked or host.endswith("." + blocked) for blocked in config.disabled_hosts):
            raise ValueError()
        decoded = unquote(url, errors="strict")
        if (
            re.search(r"%(?![0-9a-fA-F]{2})", url)
            or re.search(r"%[0-9a-fA-F]{2}", decoded)
            or re.search(r"(?i)[?&#;=]\s*(?:javascript|vbscript|data):", decoded)
            or any(c in '<>"\\' or unicodedata.category(c).startswith("C") for c in decoded)
            or re.search(r"%2f", parts.path, re.IGNORECASE)
            or any(piece in {".", ".."} for piece in unquote(parts.path).split("/"))
        ):
            raise ValueError()
        # Fragments can carry both SPA query strings and OAuth credentials.
        if re.search(r"(?i)(?:^|[?&#;])[^?&#;=]*=(?:https?://)?[^/?&#\s]*:[^/?&#\s]*@", decoded):
            raise ValueError()
        if "#" not in url:
            for rule in settings.remote_links.trusted_share_sources:
                if (origin, parts.path) == (rule.origin, rule.path):
                    if _share_query(parts.query, rule.allowed_auth_params, preview=preview):
                        # Historical deployments use a public product key, unsuitable for new secrets.
                        if is_legacy_secret_mode():
                            raise ValueError()
                        return rule.open_mode, True
                    break
        query_keys = _query_keys(parts.query)
        if "=" in parts.fragment:
            _query_keys(parts.fragment.partition("?")[2] if "?" in parts.fragment else parts.fragment)
        for key in re.findall(r"(?:[?&#;])([^?&#;=]+)=", decoded):
            if credential_query_key(key):
                raise ValueError()
    except ValueError:
        # Parser errors may echo credentials. Keep the submitted URL out of logs and responses.
        raise RemoteDifyInvalidUrlError() from None

    source = next((item for item in config.sources if item.origin == origin), None)
    if not source or parts.fragment or query_keys.difference(source.allowed_query_keys):
        return "redirect", False
    # HTTPS workbenches cannot frame public HTTP IPs, even for a trusted Dify source.
    if parts.scheme == "http" and _is_public_ip(host):
        return "redirect", False
    try:
        segments = remote_dify_path_segments(parts.path)
    except ValueError:
        return "redirect", False
    mode = "embed" if "/" + "/".join(segments[:-1]) in source.webapp_path_prefixes else "redirect"
    return mode, False


def classify_remote_link(url: str, *, preview: bool = False) -> str:
    mode, protected = _classify(url, preview=preview)
    if preview and protected:
        # Encrypted snapshots must still fit the existing URL columns.
        _seal(url)
    return mode


def _unseal(value: str) -> str:
    if not isinstance(value, str):
        raise RemoteDifyInvalidUrlError()
    if not value.startswith(_SEALED):
        return value
    try:
        return get_keyring().decrypt(value[len(_SEALED) :])
    except CredentialConfigurationError:
        raise RemoteDifyInvalidUrlError() from None


def _masked_url(url: str) -> str:
    base, _, query = url.partition("?")
    fields = []
    for field in query.split("&"):
        key = field.partition("=")[0]
        fields.append(f"{key}={_MASK}" if credential_query_key(key) else field)
    return base + "?" + "&".join(fields)


def display_remote_link(value: str) -> str:
    if not value.startswith(_SEALED):
        return value
    try:
        return _masked_url(_unseal(value))
    except RemoteDifyInvalidUrlError:
        return ""


def _seal(url: str) -> str:
    try:
        sealed = _SEALED + get_keyring().encrypt(url).decode("ascii")
    except CredentialConfigurationError:
        raise RemoteDifyInvalidUrlError() from None
    if len(sealed) > MAX_REMOTE_DIFY_URL_LENGTH:
        raise RemoteDifyInvalidUrlError()
    return sealed


def store_remote_link(url: str, previous: str | None = None) -> str:
    if previous and previous.startswith(_SEALED):
        try:
            original, _ = read_remote_link(previous)
        except RemoteDifyInvalidUrlError:
            # Allow a new valid URL to replace an unreadable or revoked draft.
            original = None
        if original and url in (original, _masked_url(original)):
            # Keep repeated saves idempotent, but migrate drafts read through a retired key.
            try:
                get_keyring().decrypt_primary(previous[len(_SEALED) :])
            except CredentialDecryptionError:
                return _seal(original)
            return previous
    _, protected = _classify(url)
    return _seal(url) if protected else url


def read_remote_link(value: str) -> tuple[str, str]:
    """Recheck current policy on publication, resume, heartbeat and authorized launch."""
    url = _unseal(value)
    mode, protected = _classify(url)
    if protected != value.startswith(_SEALED):
        raise RemoteDifyInvalidUrlError()
    return url, mode


def heartbeat_remote_link(value: str) -> str:
    url, _ = read_remote_link(value)
    return url.partition("?")[0] if value.startswith(_SEALED) else url.partition("#")[0]


def validate_remote_dify_url(url: str) -> str:
    classify_remote_link(url)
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
        webapp_url = store_remote_link(webapp_url)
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
                "draft_url": display_remote_link(config.draft_url),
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
            read_remote_link(release.webapp_url)
            return display_remote_link(release.webapp_url)
        except RemoteDifyInvalidUrlError:
            # The editor can repair the draft even when the saved release origin is disabled.
            return None

    @classmethod
    async def patch(cls, app_id: str, login_user, changes: dict) -> dict:
        async with get_async_db_session() as session:
            app, config = await cls._admit(session, app_id, login_user, "metadata_edit", lock=True)
            if "webapp_url" in changes:
                config.draft_url = store_remote_link(changes["webapp_url"], config.draft_url)
            else:
                read_remote_link(config.draft_url)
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
                read_remote_link(release.webapp_url)
                config.current_release_id = release.id
                config.resume_token = uuid4().hex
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
    async def launch(cls, app_id: str, login_user, *, record_open, supports_redirect: bool = False) -> dict:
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
                try:
                    url, mode = read_remote_link(release.webapp_url)
                except RemoteDifyInvalidUrlError:
                    raise AppNotFoundError() from None
                if mode == "redirect" and not supports_redirect:
                    raise AppNotFoundError()
                result = {
                    "name": app.name,
                    "webapp_url": url,
                    "release_id": release.id,
                    "open_mode": mode,
                }
            try:
                await record_open(login_user.user_id, app_id)
            except SQLAlchemyError as exc:
                # Personal history is independent of whether the authorized release can open.
                logger.warning("Dify recent-use write failed for app_id={} ({})", app_id, type(exc).__name__)
            return result
