"""Phone settings for the signed-in platform account."""

from bisheng.user.domain.models.user import UserDao
from bisheng.user.domain.phone import complete_mobile
from bisheng.user.domain.repositories.login_identity import save_account_phone


class InactiveAccountError(Exception):
    """The signed-in account can no longer read its phone settings."""


async def read_current_account_phone(user_id: int, token_version: int) -> str | None:
    user = await UserDao.aget_user(user_id) if user_id > 0 else None
    if user is None or user.delete or user.token_version != token_version:
        raise InactiveAccountError()
    return user.phone_number


async def update_current_account_phone(
    user_id: int, token_version: int, tenant_id: int, value: str
) -> tuple[str, str | None]:
    phone = complete_mobile(value)
    if phone is None:
        return "invalid", None
    return await save_account_phone(user_id, token_version, tenant_id, phone), phone
