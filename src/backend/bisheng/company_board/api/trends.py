from fastapi import APIRouter, Depends, Query

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.schemas.api import resp_200
from bisheng.company_board.api.drilldown_range import report_month
from bisheng.company_board.domain.schemas.ledger import BoardKind
from bisheng.company_board.domain.services.activity_trends import read_employee_usage, read_trends

router = APIRouter()


@router.get("/employee-usage")
async def employee_usage(
    scope: str = Query(pattern=r"^(all|year|(20[0-9]{2}|2100)-(0[1-9]|1[0-2]))$", default="all"),
    user: UserPayload = Depends(UserPayload.get_login_user),
):
    return resp_200(await read_employee_usage(user, scope))


@router.get("/trends")
async def trends(
    board: BoardKind,
    period: tuple = Depends(report_month),
    user: UserPayload = Depends(UserPayload.get_login_user),
):
    return resp_200(await read_trends(user, board, *period))
