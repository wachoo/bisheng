from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.errcode.http_error import UnAuthorizedError
from bisheng.company_board.domain.repositories import asset_departments as repository
from bisheng.company_board.domain.services.boards import tenant_for
from bisheng.core.database import get_async_db_session


def can_assign_asset_department(user: UserPayload) -> bool:
    return user.is_global_super


def _assignment_tenant(user: UserPayload) -> int:
    if not can_assign_asset_department(user):
        raise UnAuthorizedError.http_exception()
    return tenant_for(user)


async def list_assignments(user: UserPayload, kind, search, page, page_size, *, personal_only: bool = False):
    tenant = _assignment_tenant(user)
    async with get_async_db_session() as db:
        return await repository.list_assets(
            db, tenant, kind, search.strip(), page, page_size, personal_only=personal_only
        )


async def read_assignment(user: UserPayload, asset_key: str):
    tenant = _assignment_tenant(user)
    async with get_async_db_session() as db:
        return await repository.read_asset(db, tenant, asset_key)


async def save_assignment(user: UserPayload, asset_key: str, department_id: int | None, revision: int):
    tenant = _assignment_tenant(user)
    async with get_async_db_session() as db:
        return await repository.assign_asset(db, tenant, user.user_id, asset_key, department_id, revision)
