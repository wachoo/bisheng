from typing import Annotated, Literal

from pydantic import BaseModel, Field

from fastapi import APIRouter, Depends, Query

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.schemas.api import resp_200
from bisheng.company_board.api.drilldown_range import report_month
from bisheng.company_board.domain.schemas.ledger import BoardKind
from bisheng.company_board.domain.services import heartbeat_read, monitoring

router = APIRouter()
AssetFilter = Literal["", "employee", "knowledge", "tool"]


class HealthKeys(BaseModel):
    keys: list[Annotated[str, Field(min_length=3, max_length=160)]] = Field(min_length=1, max_length=100)


@router.get("/health")
async def asset_health(board: BoardKind, user: UserPayload = Depends(UserPayload.get_login_user)):
    return resp_200(await heartbeat_read.health_view(user, board))


@router.get("/health/history")
async def asset_health_history(
    board: BoardKind, asset_key: str = Query(min_length=3, max_length=160),
    user: UserPayload = Depends(UserPayload.get_login_user),
):
    return resp_200(await heartbeat_read.health_history(user, board, asset_key))


@router.post("/health/summary")
async def asset_health_summary(body: HealthKeys, user: UserPayload = Depends(UserPayload.get_login_user)):
    return resp_200(await heartbeat_read.summary(user, body.keys))


@router.get("/monitoring")
async def monitoring_view(
    board: BoardKind,
    period: tuple = Depends(report_month),
    topic: str = Query("", max_length=36),
    scene: str = Query("", max_length=36),
    department: str = Query("", max_length=16),
    kind: AssetFilter = "",
    user: UserPayload = Depends(UserPayload.get_login_user),
):
    year, month, detail_window = period
    return resp_200(
        await monitoring.read_monitoring(user, board, year, month, topic, scene, department, kind, detail_window)
    )


@router.get("/monitoring/feedback")
async def issues(
    period: tuple = Depends(report_month),
    topic: str = Query("", max_length=36),
    scene: str = Query("", max_length=36),
    department: str = Query("", max_length=16),
    kind: AssetFilter = "",
    stage: Literal["pending", "closed"] = "pending",
    search: str = Query("", max_length=160),
    run_id: str = Query("", max_length=32),
    offset: int = Query(0, ge=0),
    limit: int = Query(12, ge=1, le=50),
    user: UserPayload = Depends(UserPayload.get_login_user),
):
    year, month, detail_window = period
    return resp_200(
        await monitoring.read_issues(
            user,
            year,
            month,
            topic,
            scene,
            department,
            kind,
            stage,
            search.strip(),
            run_id,
            offset,
            limit,
            detail_window,
        )
    )


@router.get("/monitoring/runs/{run_id}")
async def run_receipt(
    run_id: str,
    period: tuple = Depends(report_month),
    user: UserPayload = Depends(UserPayload.get_login_user),
):
    return resp_200(await monitoring.read_run(user, run_id, *period))
