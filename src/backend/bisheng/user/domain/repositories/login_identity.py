"""Match and claim the phone number used for identity-provider login."""

from loguru import logger
from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import select

from bisheng.core.database import get_async_db_session
from bisheng.database.models.tenant import ROOT_TENANT_ID, Tenant
from bisheng.user.domain.models.user import User
from bisheng.user.domain.phone import complete_mobile


async def lock_phone_claims(session) -> bool:
    # Two first-time claims can both see no previous owner. Serialize the short
    # check/write transactions across replicas without requiring historical data
    # to already satisfy a unique constraint. All deployments have a root tenant.
    result = await session.exec(select(Tenant.id).where(Tenant.id == ROOT_TENANT_ID).with_for_update())
    return result.first() == ROOT_TENANT_ID


async def save_unique_phone(session, user: User, phone: str) -> str:
    # The caller owns the claim lock and the target user row lock, and has
    # validated the authenticated identity and its previous phone value.
    if complete_mobile(phone) != phone or not phone:
        return "unavailable"
    other = await session.exec(
        select(User.user_id).where(User.user_id != user.user_id, func.trim(User.phone_number) == phone).limit(1)
    )
    if other.first() is not None:
        return "conflict"
    if user.phone_number == phone:
        return "done"
    user.phone_number = phone
    session.add(user)
    await session.commit()
    return "done"


async def fill_directory_phone(user_id: int, source: str, external_id: str, phone: str) -> str:
    """Directory data can fill a missing number, but cannot reassign a login identity."""
    async with get_async_db_session() as session:
        try:
            if not await lock_phone_claims(session):
                return "unavailable"
            row = await session.exec(
                select(User)
                .where(
                    User.user_id == user_id, User.source == source, User.external_id == external_id, User.delete == 0
                )
                .with_for_update()
            )
            target = row.first()
            if target is None or target.external_id != external_id:
                return "unavailable"
            if complete_mobile(target.phone_number):
                return "already_bound"
            return await save_unique_phone(session, target, phone)
        except SQLAlchemyError:
            raise RuntimeError("Directory phone update failed") from None


async def save_account_phone(user_id: int, token_version: int, tenant_id: int, phone: str) -> str:
    """Write only the signed-in account in the same transaction as the uniqueness check."""
    async with get_async_db_session() as session:
        try:
            if not await lock_phone_claims(session):
                return "unavailable"
            status = await session.exec(select(Tenant.status).where(Tenant.id == tenant_id).with_for_update())
            if status.first() != "active":
                return "session"
            row = await session.exec(select(User).where(User.user_id == user_id).with_for_update())
            user = row.first()
            if user is None or user.delete or user.token_version != token_version:
                return "session"
            return await save_unique_phone(session, user, phone)
        except SQLAlchemyError:
            await session.rollback()
            logger.warning("Account phone update unavailable for user_id={}", user_id)
            return "unavailable"


async def login_candidates_by_phone(phone: str) -> list[User]:
    # User is global. Include disabled accounts when detecting an ambiguous phone.
    async with get_async_db_session() as session:
        try:
            result = await session.exec(select(User).where(func.trim(User.phone_number) == phone).limit(2))
        except SQLAlchemyError:
            # The session rollback logger renders its exception, including bound phone parameters.
            raise RuntimeError("BIAM account lookup failed") from None
        return list(result.all())
