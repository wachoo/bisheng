from sqlalchemy import and_, func, or_, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased
from sqlmodel import select

from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.core.context.tenant import strict_tenant_filter
from bisheng.core.database.manager import get_async_db_session
from bisheng.database.models.department import Department, UserDepartment


async def primary_department(user_id):
    with strict_tenant_filter():
        async with get_async_db_session() as session:
            stmt = (
                select(Department.id)
                .join(UserDepartment, UserDepartment.department_id == Department.id)
                .where(
                    UserDepartment.user_id == user_id,
                    UserDepartment.is_primary == 1,
                    Department.is_deleted == 0,
                )
                .limit(2)
            )
            ids = (await session.exec(stmt)).all()
            return ids[0] if len(ids) == 1 else None


async def insert_events(events, *, exact_workbench_run=False):
    """Replay the same immutable business facts without replacing their first timestamps."""
    ids = [event.id for event in events]
    with strict_tenant_filter():
        for attempt in range(2):
            async with get_async_db_session() as session:
                workbench_files = [
                    fact
                    for fact in events
                    if fact.kind == "file"
                    and fact.output_source == "workbench"
                    and fact.terminal_message_id is not None
                ]
                if workbench_files:
                    roots = (
                        await session.exec(
                            select(BoardRuntimeEvent).where(
                                BoardRuntimeEvent.kind.in_(("employee","workbench-reply")),
                                BoardRuntimeEvent.output_source == "workbench",
                                BoardRuntimeEvent.terminal_message_id.in_(
                                    {file.terminal_message_id for file in workbench_files}
                                ),
                            )
                        )
                    ).all()
                    by_message = {}
                    for root in roots:
                        key = root.tenant_id, root.user_id, root.terminal_message_id
                        by_message.setdefault(key, {})[root.run_id] = root
                    for fact in workbench_files:
                        matches = by_message.get((fact.tenant_id, fact.user_id, fact.terminal_message_id), {})
                        root = matches.get(fact.run_id)
                        if root is None and len(matches) == 1 and not exact_workbench_run:
                            # Old files only retained the message. Attribute when it identifies one turn.
                            root = next(iter(matches.values()))
                        if root:
                            fact.asset_id, fact.department_id, fact.run_id = (
                                root.asset_id,
                                root.department_id,
                                root.run_id,
                            )
                present_ids = (
                    await session.exec(select(BoardRuntimeEvent.id).where(BoardRuntimeEvent.id.in_(ids)))
                ).all()
                previously_seen = []
                if present_ids:
                    previously_seen = (
                        await session.exec(
                            select(BoardRuntimeEvent)
                            .where(BoardRuntimeEvent.id.in_(present_ids))
                            .order_by(BoardRuntimeEvent.id)
                            .with_for_update()
                        )
                    ).all()
                known = {existing.id: existing for existing in previously_seen}
                for fact in events:
                    existing = known.get(fact.id)
                    if not existing or fact.kind not in {"file", "version", "version_member"}:
                        continue
                    if fact.output_source and not existing.output_source:
                        existing.output_source = fact.output_source
                        existing.output_category = fact.output_category or existing.output_category
                        existing.terminal_message_id = fact.terminal_message_id or existing.terminal_message_id
                    elif fact.output_source and not existing.output_category:
                        existing.output_category = fact.output_category
                    if fact.output_format and not existing.output_format:
                        existing.output_format = fact.output_format
                    if existing.asset_id == "workbench" and fact.output_source == "workbench" and fact.department_id:
                        existing.asset_id, existing.department_id, existing.run_id = (
                            fact.asset_id,
                            fact.department_id,
                            fact.run_id,
                        )
                    # A recovered but undated receipt supersedes the legacy registration timestamp.
                    priority = {True: 2, False: 1, None: 0}
                    incoming = priority[fact.output_time_known]
                    current = priority[existing.output_time_known]
                    if incoming > current or (incoming == current and fact.occurred_at < existing.occurred_at):
                        existing.occurred_at = fact.occurred_at
                        existing.output_time_known = fact.output_time_known
                        if fact.asset_id != "workbench" or existing.asset_id == "workbench":
                            existing.run_id = fact.run_id
                            existing.user_id = fact.user_id
                            existing.department_id = fact.department_id
                            existing.asset_id = fact.asset_id
                        existing.terminal_message_id = fact.terminal_message_id or existing.terminal_message_id
                    if fact.kind == "version_member" and existing.member_file_id is None:
                        existing.member_file_id = fact.member_file_id
                        existing.member_version_id = fact.member_version_id
                session.add_all([event for event in events if event.id not in known])
                try:
                    await session.commit()
                    return
                except IntegrityError:
                    await session.rollback()
                    if attempt:
                        raise


async def runtime_rows(start, end):
    event = BoardRuntimeEvent
    within = [event.occurred_at < end, event.kind.notin_(("workbench-segment", "workbench-round", "workbench-reply"))]
    if start is not None:
        within.append(event.occurred_at >= start)
    member = aliased(event)
    belongs_to_version = (
        select(member.id)
        .where(
            member.tenant_id == event.tenant_id,
            member.kind == "version_member",
            member.member_file_id == event.id,
            member.occurred_at < end,
        )
        .correlate(event)
        .exists()
    )
    with strict_tenant_filter():
        async with get_async_db_session() as session:
            # Very old manifests did not preserve their member identities.
            unresolved = (
                await session.exec(
                    select(event.id)
                    .where(
                        event.kind == "version_member",
                        event.member_file_id.is_(None),
                        event.occurred_at < end,
                    )
                    .limit(1)
                )
            ).first()
            files = ~belongs_to_version
            if start is not None:
                files = and_(files, or_(event.output_time_known.is_(None), event.output_time_known == true()))
            if unresolved is not None:
                files = and_(files, event.output_source.is_not(None))
            counts = (
                await session.exec(
                    select(
                        event.kind,
                        event.asset_id,
                        event.status,
                        event.department_id,
                        func.count(event.id),
                        func.count(event.active_seconds),
                        func.sum(event.active_seconds),
                    )
                    .where(*within, or_(event.kind != "file", files))
                    .group_by(event.kind, event.asset_id, event.status, event.department_id)
                )
            ).all()
            recent = (
                await session.exec(
                    select(event)
                    .where(*within, event.kind == "employee")
                    .order_by(event.occurred_at.desc(), event.id.desc())
                    .limit(30)
                )
            ).all()
            return counts, recent, unresolved is not None
