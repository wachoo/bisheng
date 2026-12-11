from typing import Annotated

from fastapi import APIRouter, Depends, Query

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.schemas.api import resp_200
from bisheng.company_board.domain.schemas.work_records import WorkRecordQuery
from bisheng.company_board.domain.services.work_records import read_work_records

router = APIRouter()


@router.get("/work-hours")
async def work_hours(
    query: Annotated[WorkRecordQuery, Query()], user: UserPayload = Depends(UserPayload.get_login_user)
):
    return resp_200(await read_work_records(user, query, "hours"))


@router.get("/deliverables")
async def deliverables(
    query: Annotated[WorkRecordQuery, Query()], user: UserPayload = Depends(UserPayload.get_login_user)
):
    return resp_200(await read_work_records(user, query, "outputs"))
