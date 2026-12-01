from datetime import UTC

from sqlalchemy import and_, func, or_
from sqlmodel import select

from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.core.database import get_async_db_session
from bisheng.database.models.assistant import Assistant, AssistantStatus

# Select only the reportable fields; operational IDs and chat content stay in monitoring.
event = BoardRuntimeEvent.__table__
employee = Assistant.__table__


def _period(tenant, start, end):
    filters = [event.c.tenant_id == tenant, event.c.occurred_at < end]
    if start is not None:
        filters.append(event.c.occurred_at >= start)
    return filters


def _page(columns, filters, offset, limit):
    directory = event.outerjoin(
        employee,
        and_(
            employee.c.tenant_id == event.c.tenant_id,
            employee.c.id == event.c.asset_id,
            employee.c.status == AssistantStatus.ONLINE.value,
            employee.c.is_delete == 0,
        ),
    )
    return (
        select(employee.c.name.label("employee_name"), *columns)
        .select_from(directory)
        .where(*filters)
        .order_by(event.c.occurred_at.desc(), event.c.id.desc())
        .offset(offset)
        .limit(limit)
    )


async def _output_summary(session, tenant, start, end):
    member = event.alias("version_member")
    members = [member.c.tenant_id == tenant, member.c.kind == "version_member", member.c.occurred_at < end]
    unresolved = await session.scalar(select(member.c.id).where(*members, member.c.member_file_id.is_(None)).limit(1))
    belongs = select(member.c.id).where(*members, member.c.member_file_id == event.c.id).correlate(event).exists()
    period = _period(tenant, start, end)
    # Only standalone files count. An old unresolvable manifest makes file totals unknown;
    # version receipts are still individually verifiable.
    standalone = and_(event.c.kind == "file", ~belongs)
    kinds = event.c.kind == "version"
    if unresolved is None:
        kinds = or_(kinds, standalone)
    filters = [*period, event.c.status == "success", kinds]
    types = (
        await session.execute(
            select(event.c.output_category, func.count(event.c.id)).where(*filters).group_by(event.c.output_category)
        )
    ).all()
    categories = [{"category": category, "count": count} for category, count in types]
    total = sum(row["count"] for row in categories)
    confirmed = total if unresolved is None else None
    if confirmed == 0:
        # Match the overview: zero outputs is known when the period has reportable activity.
        activity = or_(event.c.kind.in_(["employee", "knowledge", "skill", "tool", "version", "model"]), standalone)
        if await session.scalar(select(event.c.id).where(*period, activity).limit(1)) is None:
            confirmed = None
    return {
        "total": total,
        "deliverables": confirmed,
        "categories": categories,
        "files_known": unresolved is None,
    }, filters


async def work_hour_page(tenant, start, end, offset, limit):
    filters = [*_period(tenant, start, end), event.c.kind == "employee", event.c.status.in_(["success", "failed"])]
    summary = select(func.count(event.c.id), func.count(event.c.active_seconds), func.sum(event.c.active_seconds))
    columns = [event.c.occurred_at.label("ended_at"), event.c.status, event.c.active_seconds]
    async with get_async_db_session() as session:
        total, timed, seconds = (await session.execute(summary.where(*filters))).one()
        rows = (await session.execute(_page(columns, filters, offset, limit))).mappings().all()
        outputs, _ = await _output_summary(session, tenant, start, end)
    return {
        "total": total,
        "timed_runs": timed,
        "active_seconds": float(seconds) if seconds is not None else None,
        "deliverables": outputs["deliverables"],
        "data": [{**row, "ended_at": row["ended_at"].replace(tzinfo=UTC).isoformat()} for row in rows],
    }


async def deliverable_page(tenant, start, end, offset, limit):
    columns = [event.c.occurred_at, event.c.kind, event.c.output_category.label("category")]
    async with get_async_db_session() as session:
        summary, filters = await _output_summary(session, tenant, start, end)
        rows = (await session.execute(_page(columns, filters, offset, limit))).mappings().all()
    return {
        **summary,
        "data": [{**row, "occurred_at": row["occurred_at"].replace(tzinfo=UTC).isoformat()} for row in rows],
    }
