from datetime import date, datetime, timedelta
from typing import Literal

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.errcode.company_board import BoardLedgerInvalidError
from bisheng.common.errcode.http_error import UnAuthorizedError
from bisheng.company_board.domain.repositories.catalog import load_catalog
from bisheng.company_board.domain.repositories.feedback import satisfaction
from bisheng.company_board.domain.repositories.ledger import list_ledger, save_ledger
from bisheng.company_board.domain.repositories.planning_departments import department_scope
from bisheng.company_board.domain.schemas.drilldown_range import DrilldownWindow
from bisheng.company_board.domain.schemas.ledger import BoardKind, LedgerInput
from bisheng.company_board.domain.services.drilldown_range import BEIJING, annual_report_window
from bisheng.company_board.domain.services.publication_report import employee_construction_months, publication_report
from bisheng.core.context.tenant import get_current_tenant_id, strict_tenant_filter
from bisheng.database.models.role_access import WebMenuResource
from bisheng.user.domain.models.user import UserDao


async def board_request_scope():
    with department_scope():
        yield


def tenant_for(user: UserPayload) -> int:
    return get_current_tenant_id() or user.tenant_id


async def board_access(user: UserPayload) -> dict[str, bool]:
    if user.is_admin() or user.is_global_super:
        return {"lead": True, "monitor": True, "manage": True, "resolve": True}
    with strict_tenant_filter():
        identity = await UserDao.aget_user(user.user_id)
        if not identity:
            raise UnAuthorizedError.http_exception()
        _, menus = await user.get_roles_web_menu(identity)
    monitor = WebMenuResource.COMPANY_MONITORBOARD.value in menus
    return {
        "lead": WebMenuResource.COMPANY_LEADBOARD.value in menus,
        "monitor": monitor,
        "manage": monitor and WebMenuResource.COMPANY_BOARD_LEDGER.value in menus,
        "resolve": monitor and WebMenuResource.COMPANY_BOARD_FEEDBACK.value in menus,
    }


async def require_access(user: UserPayload, action: Literal["lead", "monitor", "manage", "resolve"]) -> dict[str, bool]:
    access = await board_access(user)
    if not access[action]:
        raise UnAuthorizedError.http_exception()
    return access


def reporting_period(year: int, month: int | None, now: datetime) -> tuple[datetime, datetime]:
    start = datetime(year, month or 1, 1)
    end = datetime(year, month + 1, 1) if month and month < 12 else datetime(year + 1, 1, 1)
    return start, min(end, now)


def strategic_totals(rows: list[dict], year: int, cutoff: date, knowledge=(), *, start: date | None = None) -> dict:
    goals = {r["indicator"]: r["target"] for r in rows if r["kind"] == "goal"}
    reached = [
        r
        for r in rows
        if r["effective_date"]
        and (start or date(year, 1, 1)) <= r["effective_date"] <= cutoff
        and r["effective_date"].year == year
    ]
    active_topics = {r["id"] for r in rows if r["kind"] == "topic"}
    planned_scenes = {r["id"] for r in rows if r["kind"] == "scene" and r["parent_id"] in active_topics}
    return {
        "scene_launched": len({r["id"] for r in reached if r["id"] in planned_scenes}),
        "knowledge_verified": sum(group["completed"] for group in knowledge),
        "employee_target": goals.get("employee"),
        "scene_target": goals.get("scene"),
        "knowledge_planned": sum(group["target"] for group in knowledge),
        "knowledge_categories": list(knowledge),
    }


async def overview(
    user: UserPayload,
    board: BoardKind,
    year: int | None,
    month: int | None,
    detail_window: DrilldownWindow | None = None,
) -> dict:
    from bisheng.company_board.domain.repositories.scene_links import managed_scene_assets
    from bisheng.company_board.domain.services.knowledge_progress import knowledge_progress
    from bisheng.company_board.domain.services.runtime import read_runtime
    from bisheng.company_board.domain.services.scene_usage import read_scene_report

    access = await require_access(user, board)
    tenant_id = tenant_for(user)
    now = datetime.now(BEIJING).replace(tzinfo=None)
    if detail_window:
        start = detail_window.start.replace(tzinfo=None) if detail_window.start else None
        end = detail_window.end.replace(tzinfo=None)
        year = detail_window.plan_year
        month = detail_window.start.month if detail_window.value.startswith("month:") else None
    else:
        start, end = reporting_period(year, month, now)
    # End is exclusive. For a completed month Jan 1 00:00 belongs to the next report.
    cutoff = (end - timedelta(microseconds=1)).date()
    departments, assets, rows, years = await publication_report(
        tenant_id, year, cutoff, window=detail_window, with_plans=board == "lead" or access["manage"]
    )
    employee_months = {}
    employee_years = {}
    if board == "lead":
        employee_months = await employee_construction_months(
            tenant_id, detail_window or annual_report_window(year, end.replace(tzinfo=BEIJING)), assets
        )
        for month_key, count in employee_months.items():
            plan_year = int(month_key[:4])
            employee_years[plan_year] = employee_years.get(plan_year, 0) + count
    # Asset details are shared by both boards, including monitor-only accounts.
    knowledge = []
    plans = []
    if board == "lead" or any(asset["kind"] == "knowledge" for asset in assets):
        for plan_year in sorted(years):
            if detail_window:
                from_day = max(start.date(), date(plan_year, 1, 1)) if start else date(plan_year, 1, 1)
                to_day = min(cutoff, date(plan_year, 12, 31))
                groups = await knowledge_progress(
                    tenant_id, plan_year, cutoff, assets, start_date=from_day, end_date=to_day, end_time=end
                )
                groups = [{**group, "year": plan_year} for group in groups]
            else:
                from_day = date(plan_year, 1, 1)
                groups = await knowledge_progress(tenant_id, plan_year, cutoff, assets)
            knowledge.extend(groups)
            plan_rows = [row for row in rows if row["year"] == plan_year]
            plans.append(
                {
                    "year": plan_year,
                    "employee_built": employee_years.get(plan_year, 0),
                    **strategic_totals(plan_rows, plan_year, cutoff, groups, start=from_day),
                }
            )
    strategy = None
    if board == "lead":
        strategy = strategic_totals(rows, year, cutoff, knowledge)
        strategy["employee_built"] = sum(employee_months.values())
        strategy["employee_built_months"] = employee_months
        if detail_window:
            for key in ("scene_launched", "employee_target", "scene_target"):
                values = [plan[key] for plan in plans if plan[key] is not None]
                strategy[key] = sum(values) if values else None
            strategy["plans"] = plans
    runtime = await read_runtime(tenant_id, start, end)
    # No prompts, file contents or private feedback are returned to the company aggregate.
    visible_assets = {a["id"] for a in assets}
    runtime["usage"] = [item for item in runtime["usage"] if item["asset_id"] in visible_assets]
    runtime["detail_access"] = access["resolve"] or access["manage"]
    if not runtime["detail_access"]:
        runtime["recent_runs"] = []
    scene_links = await managed_scene_assets(tenant_id, cutoff)
    scene_usage, scene_service, effective_links = await read_scene_report(
        tenant_id, start or end, end, scene_links, assets, monthly_only=board == "monitor", detail_window=detail_window
    )
    return {
        "year": year,
        **({"detail_range": detail_window.value} if detail_window else {}),
        "scene_usage": scene_usage,
        "scene_service": scene_service,
        **({"scene_asset_links": effective_links} if board == "lead" or access["manage"] else {}),
        "month": month,
        "cutoff": cutoff,
        "catalog_as_of": cutoff if detail_window else now.date(),
        "departments": departments,
        "assets": assets,
        "ledger": rows,
        "strategy": strategy,
        "runtime": runtime,
        "satisfaction": await satisfaction(
            tenant_id, start - timedelta(hours=8) if start else None, end - timedelta(hours=8)
        )
        if board == "lead"
        else None,
    }


async def ledger_for(user: UserPayload, year: int):
    await require_access(user, "manage")
    return await list_ledger(tenant_for(user), year)


async def record_entry(user: UserPayload, data: LedgerInput, entry_id: str | None = None, revision: int = 0):
    await require_access(user, "manage")
    if data.kind == "collection":
        raise BoardLedgerInvalidError(msg="请在知识接入计划维护分类目标。请在知识库选择业务分类。")
    if data.kind == "release":
        raise BoardLedgerInvalidError(msg="资产首次上线由系统记录。")
    if data.kind == "goal" and data.indicator == "knowledge":
        raise BoardLedgerInvalidError(msg="知识集目标由计划清单去重计算。历史数值目标仅供查阅。")
    tenant_id = tenant_for(user)
    if data.asset_key:
        _, assets = await load_catalog(tenant_id)
        if not any(
            a["id"] == data.asset_key and (data.kind != "collection" or a["kind"] == "knowledge") for a in assets
        ):
            raise BoardLedgerInvalidError(msg="所选资产不在当前租户的有效目录内")
    return await save_ledger(tenant_id, user.user_id, data, entry_id, revision)
