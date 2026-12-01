"""Aggregate tenant-scoped Web facts without exposing users, messages or request IDs."""

from collections import defaultdict

from sqlalchemy import DateTime, Integer, and_, case, distinct, func, literal, null, or_, text, union_all
from sqlmodel import select

from bisheng.company_board.domain.models.feedback import BoardRating
from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.company_board.domain.repositories.planning_departments import load_board_departments
from bisheng.core.database import get_async_db_session


def beijing_day(occurred_at, dialect):
    if dialect == "sqlite":
        return func.date(occurred_at, "+8 hours")
    elif dialect in {"mysql", "mariadb"}:
        return func.date(func.convert_tz(occurred_at, "+00:00", "+08:00"))
    else:
        return func.date(occurred_at + text("INTERVAL '8 hours'"))


def _latest_reply_rating(tenant_id, reply, user_id, cutoff, *correlated):
    rating = BoardRating.__table__.alias("rating")
    return (
        select(rating.c.id)
        .where(
            rating.c.tenant_id == tenant_id,
            rating.c.message_id == reply,
            rating.c.user_id == user_id,
            rating.c.rated_at < cutoff,
        )
        .order_by(rating.c.rated_at.desc(), rating.c.id.desc())
        .limit(1)
        .correlate(*correlated)
        .scalar_subquery()
    )


def employee_usage_query(tenant_id, start, end):
    events = BoardRuntimeEvent.__table__.alias("employee_run")
    rating = BoardRating.__table__.alias("last_rating")
    run = events.c
    latest_rating = _latest_reply_rating(tenant_id, run.terminal_message_id, run.user_id, end, events)
    query = (
        select(
            run.asset_id,
            func.count(run.id).label("successful"),
            *_reply_counts(run.terminal_message_id, rating.c.rating),
        )
        .select_from(events.outerjoin(rating, and_(rating.c.tenant_id == tenant_id, rating.c.id == latest_rating)))
        .where(run.tenant_id == tenant_id, run.kind == "employee", run.status == "success", run.occurred_at < end)
        .group_by(run.asset_id)
    )
    if start is not None:
        query = query.where(run.occurred_at >= start)
    return query


def _reply_counts(reply, rating):
    # Repeated use of the same asset in a reply contributes a single rating sample.
    return (
        func.count(distinct(reply)).label("eligible_replies"),
        func.count(distinct(case((rating == 1, reply)))).label("rated_positive"),
        func.count(distinct(case((rating == 2, reply)))).label("rated_negative"),
    )


async def grouped_employee_usage(tenant_id, start, end):
    async with get_async_db_session() as session:
        return (await session.exec(employee_usage_query(tenant_id, start, end))).all()


def trend_query(tenant_id, periods, department_ids):
    # Each period has its own cutoff for reclassified files and changed feedback.
    period = union_all(
        *(
            select(
                literal(key, Integer).label("period"),
                literal(start, DateTime).label("start_at"),
                literal(end, DateTime).label("cutoff"),
            )
            for key, start, end in periods
        )
    ).subquery()
    ev = BoardRuntimeEvent.__table__.alias("ev")
    member = BoardRuntimeEvent.__table__.alias("member")
    root = BoardRuntimeEvent.__table__.alias("root_run")
    last = BoardRating.__table__.alias("last_rating")
    m, e, r, p = member.c, ev.c, root.c, period.c
    members = defaultdict(list)
    for raw_id, direct_id in department_ids.items():
        members[direct_id].append(raw_id)
    # Group before DISTINCT rounds and sums so sibling teams share one department row.
    department = case(*[(e.department_id.in_(ids), key) for key, ids in members.items()]) if members else null()

    child_use = or_(
        and_(e.kind.in_(["knowledge", "tool"]), e.status == "success"),
        and_(e.kind == "skill", e.status == "entered"),
    )
    reply = case(
        (and_(e.kind == "employee", e.status == "success"), e.terminal_message_id), else_=r.terminal_message_id
    )
    latest_rating = _latest_reply_rating(tenant_id, reply, e.user_id, p.cutoff, period, ev, root)
    belongs = (
        select(m.id)
        .where(m.tenant_id == tenant_id, m.kind == "version_member", m.member_file_id == e.id, m.occurred_at < p.cutoff)
        .correlate(period, ev)
        .exists()
    )
    eligible = e.status.in_(["success", "failed"])
    timed = and_(eligible, e.kind == "employee")
    replied = and_(timed, e.terminal_message_id.is_not(None))
    metered = and_(e.kind == "model", e.status == "metered", e.input_tokens.is_not(None), e.output_tokens.is_not(None))
    output_category = case((e.kind.in_(["file", "version"]), e.output_category))
    query = (
        select(
            p.period,
            e.kind,
            e.asset_id,
            department.label("department_id"),
            output_category.label("output_category"),
            func.sum(case((e.status == "success", 1), else_=0)).label("successful"),
            func.sum(case((e.status == "failed", 1), else_=0)).label("failed"),
            func.sum(case((e.status == "cancelled", 1), else_=0)).label("cancelled"),
            func.sum(case((e.status == "entered", 1), else_=0)).label("entered"),
            func.count(case((timed, e.active_seconds))).label("timed"),
            func.sum(case((timed, e.active_seconds), else_=0)).label("active_seconds"),
            func.count(case((e.status == "success", e.terminal_message_id))).label("linked"),
            func.count(distinct(case((replied, e.run_id)))).label("rounds"),
            func.sum(case((metered, e.input_tokens + e.output_tokens))).label("tokens"),
            func.count(case((and_(e.kind == "employee", last.c.rating == 2), e.terminal_message_id))).label("negative"),
            *_reply_counts(reply, last.c.rating),
        )
        .select_from(
            period.join(ev, and_(e.tenant_id == tenant_id, e.occurred_at >= p.start_at, e.occurred_at < p.cutoff))
        )
        .outerjoin(
            root,
            and_(
                child_use,
                r.id == e.run_id,
                r.run_id == e.run_id,
                r.tenant_id == e.tenant_id,
                r.user_id == e.user_id,
                r.kind == "employee",
                r.status == "success",
                r.occurred_at < p.cutoff,
            ),
        )
        .outerjoin(last, and_(last.c.tenant_id == tenant_id, last.c.id == latest_rating))
        .where(
            e.kind.in_(["employee", "knowledge", "skill", "tool", "file", "version", "model"]),
            or_(e.kind != "file", ~belongs),
        )
        .group_by(p.period, e.kind, e.asset_id, department, output_category)
    )
    unknown = select(func.min(m.occurred_at)).where(
        m.tenant_id == tenant_id, m.kind == "version_member", m.member_file_id.is_(None)
    )
    return query, unknown


async def grouped_trends(tenant_id, periods):
    departments = await load_board_departments(tenant_id)
    async with get_async_db_session() as session:
        query, unknown = trend_query(tenant_id, periods, departments.by_id)
        result = (await session.exec(query)).all()
        first_unknown = (await session.exec(unknown)).one()
    return [dict(row._mapping) for row in result], first_unknown
