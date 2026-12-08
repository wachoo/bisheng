"""Fill an empty phone on the exact account identified by WeCom."""

from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import select

from bisheng.common.errcode.sso_sync import WeComSsoUpstreamError
from bisheng.core.context.tenant import bypass_tenant_filter
from bisheng.core.database import get_async_db_session
from bisheng.database.models.tenant import ROOT_TENANT_ID
from bisheng.org_sync.domain.models.org_sync import OrgSyncConfig, decrypt_auth_config
from bisheng.sso_sync.domain.constants import WECOM_SOURCE
from bisheng.sso_sync.domain.services.wecom_login_state import WeComPhoneState
from bisheng.user.domain.models.user import User
from bisheng.user.domain.phone import complete_mobile
from bisheng.user.domain.repositories.login_identity import lock_phone_claims, save_unique_phone


async def bind_verified_phone(binding: WeComPhoneState, phone: str) -> str:
    with bypass_tenant_filter():
        async with get_async_db_session() as session:
            try:
                if not await lock_phone_claims(session):
                    return "unavailable"
                config = (
                    await session.exec(
                        select(OrgSyncConfig)
                        .where(
                            OrgSyncConfig.id == binding.config_id,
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
                if (auth.get("corpid") or "").strip() != binding.corpid or str(
                    auth.get("agent_id") or ""
                ).strip() != binding.agent_id:
                    return "unavailable"
                user = (
                    await session.exec(
                        select(User)
                        .where(
                            User.user_id == binding.user_id,
                            User.external_id == binding.userid,
                            User.source == WECOM_SOURCE,
                            User.delete == 0,
                        )
                        .with_for_update()
                    )
                ).first()
                if user is None or user.external_id != binding.userid:
                    return "mismatch"
                existing = complete_mobile(user.phone_number)
                if existing and existing != phone:
                    return "conflict"
                return await save_unique_phone(session, user, phone)
            except SQLAlchemyError:
                # The session logs exceptions on rollback. Do not log parameters.
                raise WeComSsoUpstreamError(detail="phone binding could not be saved") from None
