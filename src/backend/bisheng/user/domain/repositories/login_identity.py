"""Read existing person accounts for identity-provider login."""

from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import select

from bisheng.core.database import get_async_db_session
from bisheng.user.domain.models.user import User


async def login_candidates_by_phone(phone: str) -> list[User]:
    # User is global. Include disabled accounts when detecting an ambiguous phone.
    async with get_async_db_session() as session:
        try:
            result = await session.exec(select(User).where(func.trim(User.phone_number) == phone).limit(2))
        except SQLAlchemyError:
            # The session rollback logger renders its exception, including bound phone parameters.
            raise RuntimeError("BIAM account lookup failed") from None
        return list(result.all())
