from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.schemas.api import resp_200
from bisheng.company_board.domain.services.asset_departments import list_assignments, read_assignment, save_assignment

router = APIRouter(prefix="/asset-departments")
AssetKey = Annotated[str, Path(min_length=3, max_length=96)]


class AssignmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: Annotated[int, Field(strict=True, gt=0, le=2_147_483_647)] | None
    revision: Annotated[int, Field(strict=True, ge=0)]


@router.get("")
async def list_asset_departments(
    kind: Literal["employee", "knowledge", "skill", "tool"],
    search: str = Query(default="", max_length=200),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    personal_only: bool = False,
    user: UserPayload = Depends(UserPayload.get_login_user),
):
    return resp_200(await list_assignments(user, kind, search, page, page_size, personal_only=personal_only))


@router.get("/{asset_key}")
async def get_asset_department(asset_key: AssetKey, user: UserPayload = Depends(UserPayload.get_login_user)):
    return resp_200(await read_assignment(user, asset_key))


@router.put("/{asset_key}")
async def put_asset_department(
    asset_key: AssetKey, body: AssignmentInput, user: UserPayload = Depends(UserPayload.get_login_user)
):
    return resp_200(await save_assignment(user, asset_key, body.department_id, body.revision))
