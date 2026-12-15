"""Database selection of employee additions before topic enrichment."""

from types import SimpleNamespace

from sqlalchemy import Date, and_, func, literal, literal_column, or_, type_coerce, union, union_all
from sqlmodel import select

from bisheng.company_board.domain.models.ledger import BoardLedger as Ledger
from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent as Event
from bisheng.company_board.domain.repositories.asset_context import (
    binding_query,
    effective_topic,
    legacy_assignments,
    options_from_rows,
)
from bisheng.company_board.domain.repositories.asset_departments import latest_department_rows
from bisheng.company_board.domain.repositories.catalog import employee_sources
from bisheng.company_board.domain.repositories.planning_departments import board_departments
from bisheng.company_board.domain.repositories.publication_evidence import (
    first_registrations,
    first_release_day,
    publication_history,
)
from bisheng.company_board.domain.repositories.topic_state import topic_states
from bisheng.core.database import get_async_db_session
from bisheng.core.database.dialect_helpers import StrJoinKey
from bisheng.database.models.department import Department, UserDepartment


def employee_stock(tenant, tree, dialect):
    sources = []
    for _, prefix, source in employee_sources(tenant):
        # Kind-specific trailing columns (app kind, knowledge type, MCP extras) are
        # not part of the stock projection.
        ident, name, _, created, owner = source.selected_columns[:5]
        sources.append(
            source.with_only_columns(
                (literal(prefix + ":") + ident).label("asset_key"),
                name.label("name"),
                created.label("created"),
                owner.label("owner"),
                literal(None).label("dept"),
            )
        )
    first = func.min(Event.occurred_at)
    first_local = (
        func.datetime(first, "+8 hours") if dialect == "sqlite" else func.timestampadd(literal_column("HOUR"), 8, first)
    )
    sources.append(
        select(
            (literal("assistant:") + Event.asset_id).label("asset_key"),
            (Department.name + "小助手").label("name"),
            first_local.label("created"),
            literal(None).label("owner"),
            Event.department_id.label("dept"),
        )
        .join(Department, and_(Department.id == Event.department_id, Department.tenant_id == tenant))
        .where(
            Event.tenant_id == tenant,
            Event.kind == "employee",
            Event.output_source == "workbench",
            Event.department_id.in_([d["id"] for d in tree.options]),
            Event.asset_id == literal("workbench-dept-") + StrJoinKey(Event.department_id),
        )
        .group_by(Event.asset_id, Event.department_id, Department.name)
    )
    return union_all(*sources).cte("employee_stock")


def employee_additions(tenant, window, tree, dialect, *, department=None, asset_type=None):
    stock = employee_stock(tenant, tree, dialect)
    registered = first_registrations(tenant)
    observed = publication_history(tenant, dialect)

    def employee_keys(source):
        key = source.c.asset_key
        prefixes = (asset_type,) if asset_type else ("assistant", "flow", "app")
        return select(key).where(or_(*(key.startswith(prefix + ":") for prefix in prefixes)))

    keys = union(*(employee_keys(source) for source in (stock, registered, observed))).cte("employee_keys")
    members = (
        select(UserDepartment.user_id, func.min(Department.id).label("dept"))
        .join(Department, Department.id == UserDepartment.department_id)
        .where(Department.tenant_id == tenant, Department.is_deleted == 0, UserDepartment.is_primary == 1)
        .group_by(UserDepartment.user_id)
        .having(func.count(Department.id) == 1)
        .subquery()
    )
    assignments = latest_department_rows(tenant).subquery("employee_department_assignments")
    assigned = Department.__table__.alias("employee_assigned_department")
    owner = func.coalesce(assigned.c.id, registered.c.department_id, stock.c.dept, members.c.dept)
    created_day = type_coerce(func.date(stock.c.created), Date)
    first = first_release_day(registered.c.effective_date, observed.c.day, created_day)
    query = (
        select(
            keys.c.asset_key,
            func.coalesce(stock.c.name, registered.c.name, keys.c.asset_key).label("name"),
            first.label("effective_date"),
            owner.label("owner_unit"),
            registered.c.parent_id,
        )
        .select_from(keys)
        .join(stock, stock.c.asset_key == keys.c.asset_key)
        .outerjoin(registered, registered.c.asset_key == keys.c.asset_key)
        .outerjoin(observed, observed.c.asset_key == keys.c.asset_key)
        .outerjoin(members, members.c.user_id == stock.c.owner)
        .outerjoin(assignments, assignments.c.asset_key == keys.c.asset_key)
        .outerjoin(
            assigned,
            and_(
                assigned.c.tenant_id == tenant,
                assigned.c.is_deleted == 0,
                assigned.c.status == "active",
                StrJoinKey(assigned.c.id) == assignments.c.department_ref,
            ),
        )
        .where(
            first <= window.cutoff,
            or_(stock.c.created.is_(None), stock.c.created < window.end.replace(tzinfo=None), created_day != first),
        )
    )
    if window.start:
        query = query.where(first >= window.start.date())
    if department:
        if department == "unassigned":
            query = query.where(or_(owner.is_(None), owner.notin_(tree.by_id)))
        else:
            query = query.where(owner.in_([raw for raw, dept in tree.by_id.items() if dept == int(department)]))
    return query.subquery("employee_additions")


async def topic_plan(db, tenant, window):
    """Only the topic/scene definitions needed for attribution. Do not load annual releases or KPI plans."""
    revisions = select(Ledger.id, func.max(Ledger.revision).label("revision")).where(
        Ledger.tenant_id == tenant,
        Ledger.kind.in_(("topic", "scene")),
        Ledger.year <= window.plan_year,
        or_(Ledger.kind == "scene", Ledger.effective_date.is_(None), Ledger.effective_date <= window.cutoff),
    )
    if window.start:
        revisions = revisions.where(Ledger.year >= window.start.year)
    revisions = revisions.group_by(Ledger.id).subquery()
    query = (
        select(Ledger.id, Ledger.name, Ledger.parent_id, Ledger.kind)
        .join(revisions, and_(Ledger.id == revisions.c.id, Ledger.revision == revisions.c.revision))
        .where(Ledger.tenant_id == tenant)
        .order_by(Ledger.year, Ledger.kind, Ledger.name, Ledger.id)
    )
    return [dict(row._mapping) for row in (await db.exec(query)).all()]


async def query_employee_release_dates(tenant, window):
    async with get_async_db_session() as db:
        dialect = db.get_bind().dialect.name
        if dialect not in {"sqlite", "mysql"}:
            return None
        tree = await board_departments(db, tenant)
        facts = employee_additions(tenant, window, tree, dialect)
        return (await db.exec(select(facts.c.asset_key, facts.c.effective_date))).all()


async def query_employee_page(tenant, window, department, search, page, page_size, asset_type, topic):
    async with get_async_db_session() as db:
        dialect = db.get_bind().dialect.name
        if dialect not in {"sqlite", "mysql"}:
            return None  # Text-only JSON engines retain the portable historical projection.
        tree = await board_departments(db, tenant)
        names = {d["id"]: d["name"] for d in tree.options}
        result = {"total": 0, "data": [], "departments": tree.options}
        if department and department != "unassigned" and department not in {str(d) for d in names}:
            return result
        facts = employee_additions(tenant, window, tree, dialect, department=department, asset_type=asset_type)
        ordered = select(facts).order_by(facts.c.effective_date.desc(), facts.c.asset_key)
        offset = (page - 1) * page_size
        needle = search.strip().casefold()
        filtered = bool(needle or topic)
        if not filtered:
            result["total"] = (await db.exec(select(func.count()).select_from(facts))).one()
            if offset >= result["total"]:
                return result
            ordered = ordered.offset(offset).limit(page_size)
        states = await topic_states(db, tenant, cutoff=window.cutoff)
        plan = [r for r in await topic_plan(db, tenant, window) if not states.get(r["id"], {}).get("deleted")]
        opts = options_from_rows(tenant, window.plan_year, plan, states)
        old = await legacy_assignments(tenant, window.plan_year, window.cutoff, plan, session=db)
        topic_names = {r["id"]: r["name"] for r in opts["topics"]}
        scene_topics = {r["id"]: r["topic"] for r in opts["scenes"]}
        default = effective_topic(None, opts)
        selection = ordered.subquery()
        bindings = binding_query(tenant, window.cutoff).subquery()
        page_query = (
            select(selection, bindings.c.payload)
            .outerjoin(bindings, selection.c.asset_key == bindings.c.parent_id)
            .order_by(selection.c.effective_date.desc(), selection.c.asset_key)
        )
        stream = await db.stream(page_query.execution_options(yield_per=200))
        try:
            async for batch in stream.partitions(200):
                for row in batch:
                    current = scene_topics.get(row.parent_id)
                    label = topic_names.get(current)
                    prior = old.get(row.asset_key)
                    if row.payload:
                        current, label = effective_topic(SimpleNamespace(tenant_id=tenant, payload=row.payload), opts)
                    elif prior and (prior["case_name"] or not label):
                        current, label = prior["topic"], prior["topic_name"]
                    elif not label:
                        current, label = default
                    department_id = tree.resolve(row.owner_unit)
                    dept_name = names.get(department_id)
                    if topic and topic != current:
                        continue
                    if needle and not any(
                        needle in value.casefold() for value in (row.name, dept_name, label) if value
                    ):
                        continue
                    if filtered:
                        result["total"] += 1
                        if not offset < result["total"] <= offset + page_size:
                            continue
                    result["data"].append(
                        {
                            "asset_key": row.asset_key,
                            "name": row.name,
                            "effective_date": row.effective_date,
                            "department_id": department_id,
                            "department_name": dept_name,
                            "topic_names": [label] if label else [],
                        }
                    )
        finally:
            await stream.close()
        return result
