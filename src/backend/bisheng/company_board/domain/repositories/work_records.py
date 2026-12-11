from datetime import UTC

from sqlalchemy import and_, case, func, or_, true
from sqlmodel import select

from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.core.database import get_async_db_session
from bisheng.database.models.assistant import Assistant, AssistantStatus
from bisheng.database.models.department import Department
from bisheng.database.models.flow import Flow, FlowStatus, FlowType

# Select only the reportable fields; operational IDs and chat content stay in monitoring.
event = BoardRuntimeEvent.__table__
employee = Assistant.__table__


def _period(tenant, start, end):
    filters = [event.c.tenant_id == tenant, event.c.occurred_at < end]
    if start is not None:
        filters.append(event.c.occurred_at >= start)
    return filters


def _page(columns, filters, offset, limit, *, dates_first=False):
    directory = event.outerjoin(
        employee,
        and_(
            employee.c.tenant_id == event.c.tenant_id,
            employee.c.id == event.c.asset_id,
            employee.c.status == AssistantStatus.ONLINE.value,
            employee.c.is_delete == 0,
        ),
    )
    dept = Department.__table__
    private_worker = event.c.output_source == "workbench"
    directory = directory.outerjoin(
        dept, and_(private_worker, dept.c.tenant_id == event.c.tenant_id, dept.c.id == event.c.department_id)
    )
    name = case(
        (and_(private_worker, event.c.asset_id.like("workbench-dept-%")), dept.c.name + "小助手"),
        (and_(private_worker, event.c.asset_id == "workbench-unassigned"), "未归属部门小助手"),
        else_=employee.c.name,
    )
    if dates_first:
        workflow = Flow.__table__
        from_workflow = event.c.output_source == "workflow"
        directory = directory.outerjoin(
            workflow,
            and_(
                from_workflow,
                workflow.c.tenant_id == event.c.tenant_id,
                workflow.c.id == event.c.asset_id,
                workflow.c.flow_type == FlowType.WORKFLOW.value,
                workflow.c.status == FlowStatus.ONLINE.value,
            ),
        )
        name = case((from_workflow, workflow.c.name), else_=name)
    sort = [event.c.occurred_at.desc(), event.c.id.desc()]
    if dates_first:
        sort.insert(
            0, case((event.c.output_time_known == true(), 0), (event.c.output_time_known.is_(None), 0), else_=1)
        )
    return (
        select(name.label("employee_name"), *columns)
        .select_from(directory)
        .where(*filters)
        .order_by(*sort)
        .offset(offset)
        .limit(limit)
    )


async def _output_summary(session, tenant, start, end, *, include_undated):
    member = event.alias("version_member")
    members = [member.c.tenant_id == tenant, member.c.kind == "version_member", member.c.occurred_at < end]
    unresolved = await session.scalar(select(member.c.id).where(*members, member.c.member_file_id.is_(None)).limit(1))
    belongs = select(member.c.id).where(*members, member.c.member_file_id == event.c.id).correlate(event).exists()
    period = _period(tenant, start, end)
    if not include_undated:
        period.append(or_(event.c.output_time_known.is_(None), event.c.output_time_known == true()))
    standalone = and_(event.c.kind == "file", ~belongs)
    # An old unresolvable manifest cannot block newly verified session outputs.
    file_kinds = standalone if unresolved is None else and_(standalone, event.c.output_source.is_not(None))
    kinds = or_(event.c.kind == "version", file_kinds)
    filters = [*period, event.c.status == "success", kinds]
    types = (
        await session.execute(
            select(event.c.output_category, event.c.kind, func.count(event.c.id))
            .where(*filters)
            .group_by(event.c.output_category, event.c.kind)
        )
    ).all()
    categories = {}
    for category, _, count in types:
        categories[category] = categories.get(category, 0) + count
    total = sum(categories.values())
    confirmed = total if total or unresolved is None else None
    if confirmed == 0:
        # Match the overview: zero outputs is known when the period has reportable activity.
        activity = or_(event.c.kind.in_(["employee", "knowledge", "skill", "tool", "version", "model"]), standalone)
        if await session.scalar(select(event.c.id).where(*period, activity).limit(1)) is None:
            confirmed = None
    return {
        "total": total,
        "deliverables": confirmed,
        "categories": [{"category": category, "count": count} for category, count in categories.items()],
        "files_known": unresolved is None,
    }, filters


async def work_hour_page(tenant, start, end, offset, limit, *, include_undated=None):
    filters = [*_period(tenant, start, end), event.c.kind == "employee", event.c.status.in_(["success", "failed"])]
    summary = select(func.count(event.c.id), func.count(event.c.active_seconds), func.sum(event.c.active_seconds))
    columns = [event.c.occurred_at.label("ended_at"), event.c.status, event.c.active_seconds]
    async with get_async_db_session() as session:
        total, timed, seconds = (await session.execute(summary.where(*filters))).one()
        rows = (await session.execute(_page(columns, filters, offset, limit))).mappings().all()
        outputs, _ = await _output_summary(
            session, tenant, start, end, include_undated=(start is None if include_undated is None else include_undated)
        )
    return {
        "total": total,
        "timed_runs": timed,
        "active_seconds": float(seconds) if seconds is not None else None,
        "deliverables": outputs["deliverables"],
        "data": [{**row, "ended_at": row["ended_at"].replace(tzinfo=UTC).isoformat()} for row in rows],
    }


async def deliverable_page(tenant, start, end, offset, limit, *, include_undated=None):
    columns = [
        case(
            (event.c.output_time_known.is_(None), event.c.occurred_at),
            (event.c.output_time_known == true(), event.c.occurred_at),
        ).label("occurred_at"),
        event.c.kind,
        event.c.output_category.label("category"),
        event.c.output_source.label("source"),
        event.c.output_format.label("format"),
    ]
    async with get_async_db_session() as session:
        summary, filters = await _output_summary(
            session, tenant, start, end, include_undated=(start is None if include_undated is None else include_undated)
        )
        rows = (await session.execute(_page(columns, filters, offset, limit, dates_first=True))).mappings().all()
    return {
        **summary,
        "data": [
            {**row, "occurred_at": row["occurred_at"].replace(tzinfo=UTC).isoformat() if row["occurred_at"] else None}
            for row in rows
        ],
    }
