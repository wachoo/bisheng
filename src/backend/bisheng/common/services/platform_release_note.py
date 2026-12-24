"""Platform version release note shared by the admin form and both SPAs.

Notes are stored by version in the existing ``config`` table, so they need no
schema migration and stay traceable across releases. Drafts are only visible
to administrators; the public runtime payload carries the active published
version only, and its revision changes when that published snapshot changes.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from loguru import logger
from pydantic import BaseModel, ConfigDict, Field, ValidationError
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


class ReleaseNoteEntry(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    version: str
    title: str = ""
    content: str = ""
    updated_at: str


class ReleaseNoteState(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    revision: int = 0
    active_version: str | None = None
    published_title: str = ""
    published_content: str = ""
    published_at: str | None = None
    notes: list[ReleaseNoteEntry] = Field(default_factory=list)


class _LegacyReleaseNoteState(BaseModel):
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
    return ReleaseNoteState()


def _parse(row: Config | None) -> ReleaseNoteState:
    if row is None:
        return _default_state()
    try:
        raw = json.loads(row.value)
    except (TypeError, ValueError):
        logger.error("Invalid platform release note preferences")
        raise SystemConfigInvalidError() from None
    try:
        if isinstance(raw, dict) and "notes" in raw:
            return ReleaseNoteState.model_validate(raw)
        legacy = _LegacyReleaseNoteState.model_validate(raw)
    except ValidationError:
        logger.error("Invalid platform release note preferences")
        raise SystemConfigInvalidError() from None
    notes = []
    if legacy.title or legacy.content:
        notes.append(
            ReleaseNoteEntry(
                version=legacy.version,
                title=legacy.title,
                content=legacy.content,
                updated_at=datetime.now(UTC).isoformat(),
            )
        )
    published = legacy.published and bool(legacy.content)
    return ReleaseNoteState(
        revision=legacy.revision,
        active_version=legacy.version if published else None,
        published_title=legacy.title if published else "",
        published_content=legacy.content if published else "",
        published_at=legacy.published_at if published else None,
        notes=notes,
    )


def _admin_details(state: ReleaseNoteState) -> dict:
    notes = [
        {
            "version": note.version,
            "title": note.title,
            "content": note.content,
            "updated_at": note.updated_at,
            "active": note.version == state.active_version,
            "pending": note.version == state.active_version
            and (note.title != state.published_title or note.content != state.published_content),
        }
        for note in state.notes
    ]
    return {
        "revision": state.revision,
        "active_version": state.active_version,
        "published_at": state.published_at,
        "current_version": _current_version(),
        "notes": notes,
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
    if not state.active_version or not state.published_content:
        return None
    return {
        "revision": state.revision,
        "version": state.active_version,
        "title": state.published_title,
        "content": state.published_content,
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
        now = datetime.now(UTC).isoformat()
        notes = list(before.notes)
        index = next((i for i, note in enumerate(notes) if note.version == version), None)
        changed_fields = []
        if index is None:
            notes.insert(0, ReleaseNoteEntry(version=version, title=title, content=content, updated_at=now))
            changed_fields.append("version")
        else:
            old = notes[index]
            if old.title != title:
                changed_fields.append("title")
            if old.content != content:
                changed_fields.append("content")
            notes[index] = ReleaseNoteEntry(
                version=version,
                title=title,
                content=content,
                updated_at=now if old.title != title or old.content != content else old.updated_at,
            )

        revision = before.revision
        active_version = before.active_version
        published_title = before.published_title
        published_content = before.published_content
        published_at = before.published_at
        if published and (
            active_version != version
            or published_title != title
            or published_content != content
        ):
            revision += 1
            active_version = version
            published_title = title
            published_content = content
            published_at = now
        if before.active_version != active_version:
            changed_fields.append("active_version")
        if before.published_title != published_title:
            changed_fields.append("published_title")
        if before.published_content != published_content:
            changed_fields.append("published_content")
        if before.published_at != published_at:
            changed_fields.append("published_at")

        after = ReleaseNoteState(
            revision=revision,
            active_version=active_version,
            published_title=published_title,
            published_content=published_content,
            published_at=published_at,
            notes=notes,
        )
        audit = _audit(
            user,
            json.dumps(
                {
                    "changed": sorted(set(changed_fields)),
                    "revision": revision,
                    "published": published,
                    "active_version": active_version,
                    "note_version": version,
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
