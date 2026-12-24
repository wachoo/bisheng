"""Platform-wide preferences. Deployment flags remain the upper bound."""

import json
import os

from loguru import logger
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from bisheng.common.errcode.http_error import UnAuthorizedError
from bisheng.common.errcode.server import CommercialFeaturesConflictError, SystemConfigInvalidError
from bisheng.common.models.config import Config
from bisheng.common.repositories.implementations.config_repository_impl import ConfigRepositoryImpl
from bisheng.core.database import get_sync_db_session
from bisheng.database.models.audit_log import AuditLog, EventType, ObjectType
from bisheng.database.models.org_snapshot import stamp_audit_logs

KEY = "commercial_features"
OPTIONS = {"controls", "dashboard"}


class Preferences(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    revision: int = Field(ge=0)
    controls: bool
    dashboard: bool


def _gateway_supported() -> bool:
    return os.getenv("BISHENG_PRO") == "true"


def workbench_supported() -> bool:
    # Review must continue even when administrators hide the settings.
    return _gateway_supported() or os.getenv("BISHENG_WORKBENCH_CONTENT_SAFETY") == "true"


def supported() -> dict[str, bool]:
    return {
        "controls": workbench_supported(),
        "dashboard": os.getenv("BISHENG_DASHBOARD_PRO") == "true",
    }


def _parse(row: Config | None) -> Preferences:
    if row is None:
        return Preferences(revision=0, controls=False, dashboard=True)
    try:
        return Preferences.model_validate_json(row.value)
    except ValidationError:
        logger.error("Invalid commercial feature preferences")
        raise SystemConfigInvalidError() from None


def _details(prefs: Preferences) -> dict:
    caps = supported()
    return {
        "revision": prefs.revision,
        "supported": caps,
        "gateway_supported": _gateway_supported(),
        "enabled": {key: allowed and getattr(prefs, key) for key, allowed in caps.items()},
    }


def read() -> dict:
    with get_sync_db_session() as session:
        return _details(_parse(ConfigRepositoryImpl(session).find_one_sync(key=KEY)))


def runtime() -> dict[str, bool]:
    enabled = supported()
    if any(enabled.values()):
        try:
            enabled = read()["enabled"]
        except (SQLAlchemyError, SystemConfigInvalidError) as exc:
            logger.error("Cannot read commercial features: {}", type(exc).__name__)
            enabled = dict.fromkeys(OPTIONS, False)
    return {
        "commercial_controls": enabled["controls"] and _gateway_supported(),
        "workbench_controls": enabled["controls"],
        "dashboard_pro": enabled["dashboard"],
    }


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


def _update(repo: ConfigRepositoryImpl, user, data: dict) -> dict:
    if not user.is_global_super:
        raise UnAuthorizedError()
    keys = data.keys() - {"revision"}
    if (
        not keys
        or not keys <= OPTIONS
        or type(data.get("revision")) is not int
        or data["revision"] < 0
        or any(type(data[k]) is not bool or not supported()[k] for k in keys)
    ):
        raise SystemConfigInvalidError()
    row = repo.lock_by_key(KEY)
    before = _parse(row)
    if before.revision != data["revision"]:
        raise CommercialFeaturesConflictError()
    after = before.model_copy(update={**data, "revision": before.revision + 1})
    audit = _audit(
        user,
        json.dumps(
            {
                "changed": sorted(keys),
                "before": _details(before)["enabled"],
                "after": _details(after)["enabled"],
                "result": "success",
            }
        ),
    )
    if row is None:
        row = Config(key=KEY)
    row.value = after.model_dump_json()
    repo.persist_with_audit(audit, row)
    return _details(after)


def save(user, data: dict) -> dict:
    try:
        with get_sync_db_session() as session:
            try:
                return _update(ConfigRepositoryImpl(session), user, data)
            except IntegrityError:
                session.rollback()
                # Two first-time writers can race on the unique settings key.
                if data.get("revision") == 0 and ConfigRepositoryImpl(session).find_one_sync(key=KEY):
                    raise CommercialFeaturesConflictError() from None
                raise
    except Exception as exc:
        note = f"fields={sorted(OPTIONS.intersection(data))} result={type(exc).__name__}"
        try:
            with get_sync_db_session() as session:
                ConfigRepositoryImpl(session).persist_with_audit(_audit(user, note))
        except Exception:
            logger.error("Commercial settings audit failed operator={} {}", user.user_id, note)
        raise
