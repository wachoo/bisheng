from typing import Literal

from fastapi import APIRouter, Depends

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.schemas.api import resp_200
from bisheng.company_board.api.drilldown_range import report_month
from bisheng.company_board.domain.schemas.supplement import SupplementInput
from bisheng.company_board.domain.services import supplement

router = APIRouter()


@router.get("/registers")
async def registers(
    board: Literal["lead", "monitor", "manage"],
    period: tuple = Depends(report_month),
    user: UserPayload = Depends(UserPayload.get_login_user),
):
    return resp_200(await supplement.read(user, board, *period))


@router.put("/registers")
async def record(data: SupplementInput, user: UserPayload = Depends(UserPayload.get_login_user)):
    return resp_200(await supplement.save(user, data))
