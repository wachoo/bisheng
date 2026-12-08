"""Fill an empty phone on the exact account identified by WeCom."""

from loguru import logger
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import select

from bisheng.core.context.tenant import bypass_tenant_filter
from bisheng.core.database import get_async_db_session
from bisheng.database.models.tenant import ROOT_TENANT_ID
from bisheng.org_sync.domain.models.org_sync import OrgSyncConfig, decrypt_auth_config
from bisheng.sso_sync.domain.constants import WECOM_SOURCE
from bisheng.user.domain.models.user import User
from bisheng.user.domain.phone import complete_mobile
from bisheng.user.domain.repositories.login_identity import lock_phone_claims, save_unique_phone


async def bind_wecom_phone(
    *, config_id: int, corpid: str, agent_id: str, user_id: int, external_id: str, phone: str
) -> str:
    """Check the issued app and member while holding the phone claim transaction."""
    with bypass_tenant_filter():
        async with get_async_db_session() as session:
            try:
                if not await lock_phone_claims(session):
                    return "unavailable"
                config = (
                    await session.exec(
                        select(OrgSyncConfig)
                        .where(
                            OrgSyncConfig.id == config_id,
                            OrgSyncConfig.provider == WECOM_SOURCE,
                            OrgSyncConfig.tenant_id == ROOT_TENANT_ID,
                            OrgSyncConfig.status == "active",
                        )
                        .with_for_update()
                    )
                ).first()
                if config is None:
                    return "unavailable"
                auth = decrypt_auth_config(config.auth_config)
                if (auth.get("corpid") or "").strip() != corpid or str(
                    auth.get("agent_id") or ""
                ).strip() != agent_id:
                    return "unavailable"
                user = (
                    await session.exec(
                        select(User)
                        .where(
                            User.user_id == user_id,
                            User.external_id == external_id,
                            User.source == WECOM_SOURCE,
                            User.delete == 0,
                        )
                        .with_for_update()
                    )
                ).first()
                if user is None or user.external_id != external_id:
                    return "mismatch"
                existing = complete_mobile(user.phone_number)
                if existing and existing != phone:
                    return "conflict"
                return await save_unique_phone(session, user, phone)
            except SQLAlchemyError:
                # The session logs exceptions on rollback. Do not log parameters.
                await session.rollback()
                logger.warning("WeCom phone binding unavailable for user_id={}", user_id)
                return "unavailable"
