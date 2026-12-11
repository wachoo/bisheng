from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.schemas.api import resp_200
from bisheng.company_board.domain.schemas.drilldown_range import DrilldownWindow
from bisheng.company_board.domain.schemas.ledger import BoardKind, LedgerEdit, LedgerInput
from bisheng.company_board.domain.services.asset_departments import can_assign_asset_department
from bisheng.company_board.domain.services.boards import (
    board_access,
    board_request_scope,
    ledger_for,
    overview,
    record_entry,
    require_access,
    tenant_for,
)
from bisheng.company_board.domain.services.drilldown_range import resolve_drilldown_window
from bisheng.company_board.domain.services.publication_report import employee_construction

from .asset_context import router as asset_context_router
from .asset_departments import router as asset_departments_router
from .drilldown_range import parse_detail_range
from .feedback import router as feedback_router
from .monitoring import router as monitoring_router
from .planning import router as planning_router
from .representatives import router as representatives_router
from .subjects import router as subjects_router
from .supplement import router as supplement_router
from .trends import router as trends_router
from .work_records import router as work_records_router

router = APIRouter(prefix="/company-boards", tags=["Company boards"], dependencies=[Depends(board_request_scope)])
router.include_router(asset_context_router)
router.include_router(asset_departments_router)
router.include_router(planning_router)
router.include_router(representatives_router)
router.include_router(feedback_router)
router.include_router(monitoring_router)
router.include_router(subjects_router)
router.include_router(supplement_router)
router.include_router(trends_router)
router.include_router(work_records_router)


@router.get("/access")
async def get_access(user: UserPayload = Depends(UserPayload.get_login_user)):
    access = await board_access(user)
    return resp_200({**access, "assign_asset_department": can_assign_asset_department(user)})


@router.get("/overview")
async def get_overview(
    board: BoardKind,
    year: int | None = Query(default=None, ge=2000, le=2100),
    month: int | None = Query(default=None, ge=1, le=12),
    user: UserPayload = Depends(UserPayload.get_login_user),
    detail_window: DrilldownWindow | None = Depends(parse_detail_range),
):
    if detail_window is None and year is None:
        raise HTTPException(status_code=422, detail="year is required when detail_range is omitted")
    return resp_200(await overview(user, board, year, month, detail_window))


@router.get("/employee-construction")
async def get_employee_construction(
    department: str | None = Query(default=None, pattern=r"^(?:[0-9]+|unassigned)$"),
    search: str = Query(default="", max_length=200),
    asset_type: Literal["assistant", "flow", "app"] | None = None,
    topic: str | None = Query(default=None, max_length=36),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200),
    user: UserPayload = Depends(UserPayload.get_login_user),
    detail_window: DrilldownWindow | None = Depends(parse_detail_range),
):
    await require_access(user, "lead")
    return resp_200(
        await employee_construction(
            tenant_for(user),
            detail_window or resolve_drilldown_window("all"),
            department,
            search,
            page,
            page_size,
            asset_type,
            topic,
        )
    )


@router.get("/ledger")
async def get_ledger(year: int = Query(ge=2000, le=2100), user: UserPayload = Depends(UserPayload.get_login_user)):
    return resp_200(await ledger_for(user, year))


@router.post("/ledger")
async def create_entry(body: LedgerInput, user: UserPayload = Depends(UserPayload.get_login_user)):
    return resp_200(await record_entry(user, body))


@router.put("/ledger/{entry_id}")
async def edit_entry(entry_id: str, body: LedgerEdit, user: UserPayload = Depends(UserPayload.get_login_user)):
    return resp_200(await record_entry(user, body, entry_id, body.revision))
