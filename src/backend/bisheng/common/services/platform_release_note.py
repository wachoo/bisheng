"""Platform version release note shared by the admin form and both SPAs.

The note is instance-wide and stored in the existing ``config`` table, so it
does not need a schema migration. Drafts are only visible to administrators;
the public runtime payload carries a published note only, and its revision
changes on every publish so clients can show each announcement once.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from loguru import logger
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from bisheng.common.errcode.http_error import UnAuthorizedError
from bisheng.common.errcode.server import SystemConfigInvalidError
from bisheng.common.models.config import Config
from bisheng.common.repositories.implementations.config_repository_impl import ConfigRepositoryImpl
from bisheng.core.database import get_sync_db_session
from bisheng.database.models.audit_log import AuditLog, EventType, ObjectType
from bisheng.database.models.org_snapshot import stamp_audit_logs

KEY = "platform_release_note"
MAX_VERSION = 64
MAX_TITLE = 120
MAX_CONTENT = 20000
FIELDS = {"version", "title", "content", "published"}


class ReleaseNoteState(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    revision: int = 0
    version: str
    title: str = ""
    content: str = ""
    published: bool = False
    published_at: str | None = None


def _current_version() -> str:
    from bisheng import __version__

    return __version__ or ""


def _default_state() -> ReleaseNoteState:
    return ReleaseNoteState(revision=0, version=_current_version(), title="", content="", published=False)


def _parse(row: Config | None) -> ReleaseNoteState:
    if row is None:
        return _default_state()
    try:
        return ReleaseNoteState.model_validate_json(row.value)
    except ValidationError:
        logger.error("Invalid platform release note preferences")
        raise SystemConfigInvalidError() from None


def _admin_details(state: ReleaseNoteState) -> dict:
    return {
        "revision": state.revision,
        "version": state.version,
        "title": state.title,
        "content": state.content,
        "published": state.published,
        "published_at": state.published_at,
        "current_version": _current_version(),
    }


def read() -> dict:
    with get_sync_db_session() as session:
        row = ConfigRepositoryImpl(session).find_one_sync(key=KEY)
        return _admin_details(_parse(row))


def runtime() -> dict | None:
    """Published note for the browser, or None when there is nothing to show."""
    try:
        with get_sync_db_session() as session:
            state = _parse(ConfigRepositoryImpl(session).find_one_sync(key=KEY))
    except (SQLAlchemyError, SystemConfigInvalidError) as exc:
        logger.error("Cannot read platform release note: {}", type(exc).__name__)
        return None
    if not state.published or not state.content:
        return None
    return {
        "revision": state.revision,
        "version": state.version,
        "title": state.title,
        "content": state.content,
        "published_at": state.published_at,
    }


def _normalize(data: dict) -> tuple[str, str, str, bool]:
    if not isinstance(data, dict) or set(data) - FIELDS:
        raise SystemConfigInvalidError()
    if not {"version", "content", "published"} <= data.keys():
        raise SystemConfigInvalidError()
    version, title, content, published = (
        data["version"],
        data.get("title", ""),
        data["content"],
        data["published"],
    )
    if (
        not isinstance(version, str)
        or not isinstance(title, str)
        or not isinstance(content, str)
        or type(published) is not bool
    ):
        raise SystemConfigInvalidError()
    version = version.strip()
    title = title.strip()
    content = content.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not version or len(version) > MAX_VERSION or len(title) > MAX_TITLE or len(content) > MAX_CONTENT:
        raise SystemConfigInvalidError()
    if published and not content:
        raise SystemConfigInvalidError()
    return version, title, content, published


def _is_admin(user) -> bool:
    checker = getattr(user, "is_admin", None)
    if callable(checker):
        return bool(checker())
    return bool(getattr(user, "is_global_super", False))


def _audit(user, note: str) -> AuditLog:
    row = AuditLog(
        operator_id=user.user_id,
        operator_name=user.user_name,
        group_ids=[],
        system_id="system",
        event_type=EventType.UPDATE_SYSTEM_SETTINGS.value,
        object_type=ObjectType.NONE.value,
        object_name=KEY,
        note=f"{KEY} {note}",
    )
    stamp_audit_logs([row])
    return row


def save(user, data: dict) -> dict:
    if not _is_admin(user):
        raise UnAuthorizedError()
    version, title, content, published = _normalize(data)
    with get_sync_db_session() as session:
        repo = ConfigRepositoryImpl(session)
        row = repo.lock_by_key(KEY)
        before = _parse(row)
        changed = (version, title, content) != (before.version, before.title, before.content)
        revision = before.revision
        published_at = before.published_at
        if published and (not before.published or changed):
            revision += 1
            published_at = datetime.now(UTC).isoformat()
        after = ReleaseNoteState(
            revision=revision,
            version=version,
            title=title,
            content=content,
            published=published,
            published_at=published_at,
        )
        changed_fields = sorted(
            field
            for field, old, new in (
                ("version", before.version, version),
                ("title", before.title, title),
                ("content", before.content, content),
                ("published", before.published, published),
            )
            if old != new
        )
        audit = _audit(
            user,
            json.dumps(
                {
                    "changed": changed_fields,
                    "revision": revision,
                    "published": published,
                    "result": "success",
                },
                ensure_ascii=False,
            ),
        )
        if row is None:
            row = Config(key=KEY)
        row.value = after.model_dump_json()
        repo.persist_with_audit(audit, row)
        return _admin_details(after)
