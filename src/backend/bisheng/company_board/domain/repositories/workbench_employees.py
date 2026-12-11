from datetime import timedelta

from sqlalchemy import func, or_
from sqlmodel import select

from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent as Event
from bisheng.company_board.domain.repositories.planning_departments import board_departments
from bisheng.core.database import get_async_db_session
from bisheng.database.models.department import Department, UserDepartment


async def workbench_department(tenant, user_id):
    async with get_async_db_session() as db:
        query = (
            select(Department.id)
            .join(UserDepartment, Department.id == UserDepartment.department_id)
            .where(
                Department.tenant_id == tenant,
                Department.is_deleted == 0,
                UserDepartment.user_id == user_id,
                UserDepartment.is_primary == 1,
            )
            .limit(2)
        )
        ids = (await db.exec(query)).all()
        return (await board_departments(db, tenant)).resolve(ids[0]) if len(ids) == 1 else None


def workbench_asset_id(department):
    return f"workbench-dept-{department}" if department is not None else "workbench-unassigned"


async def workbench_assets(db, tenant, departments):
    firsts = (
        await db.exec(
            select(Event.asset_id, Event.department_id, func.min(Event.occurred_at))
            .where(Event.tenant_id == tenant, Event.kind == "employee", Event.output_source == "workbench")
            .group_by(Event.asset_id, Event.department_id)
        )
    ).all()
    names = {item["id"]: item["name"] for item in departments.options}
    return [
        {
            "id": f"assistant:{raw}",
            "kind": "employee",
            "workbench_department": True,
            "name": f"{names[dept]}小助手",
            "department_id": dept,
            "description": None,
            "created_at": first + timedelta(hours=8),
        }
        for raw, dept, first in firsts
        if dept in names and raw == workbench_asset_id(dept)
    ]


async def current_task_round(tenant, base):
    """A top-level follow-up starts its own round. A parked/resumed pass belongs to that same round."""
    async with get_async_db_session() as db:
        marker = (
            await db.exec(
                select(Event.id)
                .where(
                    Event.tenant_id == tenant,
                    Event.kind.in_(("workbench-round", "workbench-segment")),
                    Event.run_id == base,
                    Event.status == "continued",
                )
                .order_by(Event.id.desc())
                .limit(1)
            )
        ).first()
    return (marker.rsplit("-", 1)[1], marker) if marker else (base, None)


async def has_other_rated_turn(tenant, user, message_id, run_id):
    async with get_async_db_session() as db:
        query = (
            select(Event.id)
            .where(
                Event.tenant_id == tenant,
                Event.user_id == user,
                Event.kind == "employee",
                Event.output_source == "workbench",
                Event.terminal_message_id == message_id,
                Event.status == "success",
                Event.id != run_id,
            )
            .limit(1)
        )
        return (await db.exec(query)).first() is not None


async def has_recorded_task_round(tenant, user, run_id):
    async with get_async_db_session() as db:
        query = select(Event.id).where(
            Event.tenant_id == tenant,
            Event.user_id == user,
            Event.id == run_id,
            Event.kind == "employee",
            Event.output_source == "workbench",
        )
        return (await db.exec(query)).first() is not None


async def task_active_time(tenant, run_id, marker=None):
    async with get_async_db_session() as db:
        total, timed, seconds, first = (
            await db.exec(
                select(
                    func.count(Event.id),
                    func.count(Event.active_seconds),
                    func.sum(Event.active_seconds),
                    func.min(Event.started_at),
                ).where(
                    Event.tenant_id == tenant,
                    Event.kind == "workbench-segment",
                    or_(Event.run_id == run_id, Event.id == marker) if marker else Event.run_id == run_id,
                )
            )
        ).one()
        return (float(seconds) if total and total == timed else None), first
