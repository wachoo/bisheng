"""Effective-dated board attribution for knowledge spaces and their owning departments."""

import json
from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import and_, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from bisheng.common.errcode.company_board import BoardLedgerConflictError, BoardLedgerInvalidError
from bisheng.company_board.domain.models.supplement import BoardSupplement as Row
from bisheng.company_board.domain.repositories.asset_context import KIND as ASSET_KIND
from bisheng.company_board.domain.repositories.planning_departments import board_departments, validate_plan_departments
from bisheng.database.models.department import Department, UserDepartment
from bisheng.knowledge.domain.models.department_knowledge_space import DepartmentKnowledgeSpace as Binding
from bisheng.knowledge.domain.models.knowledge import Knowledge, KnowledgeTypeEnum

RULE = "space-attribution"


async def latest_rules(db, tenant, cutoff, kinds=(RULE,)):
    versions = (
        select(Row.id, func.max(Row.revision).label("revision"))
        .where(Row.tenant_id == tenant, Row.kind.in_(kinds), Row.business_date <= cutoff)
        .group_by(Row.id)
        .subquery()
    )
    rows = (
        await db.exec(
            select(Row)
            .join(versions, and_(Row.id == versions.c.id, Row.revision == versions.c.revision))
            .where(Row.tenant_id == tenant, Row.kind.in_(kinds))
        )
    ).all()
    return {row.parent_id: row for row in rows if row.payload != "{}"}


async def department_by_space(db, tenant):
    associations = (
        await db.exec(select(Binding.space_id, Binding.department_id).where(Binding.tenant_id == tenant))
    ).all()
    owners = (
        await db.exec(
            select(Knowledge.id, Knowledge.user_id).where(
                Knowledge.type == KnowledgeTypeEnum.SPACE.value,
                Knowledge.tenant_id == tenant,
                Knowledge.user_id.is_not(None),
            )
        )
    ).all()
    explicit = dict(associations)
    by_user = {}
    for ident, owner in owners:
        if owner and ident not in explicit:
            by_user.setdefault(owner, []).append(ident)
    if not explicit and not by_user:
        return {}
    tree = await board_departments(db, tenant)
    result = {ident: tree.resolve(dept) for ident, dept in explicit.items()}
    ordered = sorted(by_user)
    for offset in range(0, len(ordered), 500):
        query = (
            select(UserDepartment.user_id, func.min(Department.id))
            .join(Department, Department.id == UserDepartment.department_id)
            .where(
                UserDepartment.is_primary == 1,
                Department.is_deleted == 0,
                Department.tenant_id == tenant,
                UserDepartment.user_id.in_(ordered[offset : offset + 500]),
            )
            .group_by(UserDepartment.user_id)
            .having(func.count(Department.id) == 1)
        )
        for owner, dept in (await db.exec(query)).all():
            result.update((ident, tree.resolve(dept)) for ident in by_user[owner])
    return result


def selected_binding(bindings, ident, department_id):
    return (
        bindings.get(f"space:{ident}")
        or bindings.get(f"department:{department_id}")
        or bindings.get(f"knowledge:{ident}")
    )


async def effective_space_bindings(db, tenant, cutoff, created):
    if not created:
        return {}
    bindings = await latest_rules(db, tenant, cutoff, (RULE, ASSET_KIND))
    space_ids = [ident for ident, kind, _ in created if kind == KnowledgeTypeEnum.SPACE.value]
    departments = await department_by_space(db, tenant) if space_ids else {}
    for ident in space_ids:
        selected = selected_binding(bindings, ident, departments.get(ident))
        if selected:
            bindings[f"knowledge:{ident}"] = selected
    return bindings


async def list_space_choices(db, tenant):
    departments = await board_departments(db, tenant)
    associations = await department_by_space(db, tenant)
    spaces = (
        await db.exec(
            select(Knowledge.id, Knowledge.name)
            .where(Knowledge.tenant_id == tenant, Knowledge.type == KnowledgeTypeEnum.SPACE.value)
            .order_by(Knowledge.name, Knowledge.id)
        )
    ).all()
    return departments.options, [
        {"id": ident, "name": name, "department_id": associations.get(ident)} for ident, name in spaces
    ]


async def write_rules(db, tenant, actor, day, scope, ids, payload):
    ids = sorted(set(ids))
    if scope == "department":
        await validate_plan_departments(db, tenant, ids)
    else:
        found = (
            await db.exec(
                select(Knowledge.id)
                .where(
                    Knowledge.tenant_id == tenant,
                    Knowledge.type == KnowledgeTypeEnum.SPACE.value,
                    Knowledge.id.in_(ids),
                )
                .with_for_update()
            )
        ).all()
        if set(found) != set(ids):
            raise BoardLedgerInvalidError(msg="请选择当前租户的知识空间")
    keys = [f"{scope}:{ident}" for ident in ids]
    prior = (
        await db.exec(
            select(Row)
            .where(Row.tenant_id == tenant, Row.kind == RULE, Row.parent_id.in_(keys))
            .order_by(Row.id, Row.revision)
            .with_for_update()
        )
    ).all()
    latest = {row.parent_id: row for row in prior}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    changed = 0
    for key in keys:
        old = latest.get(key)
        if (old.payload if old else "{}") == raw:
            continue
        db.add(
            Row(
                tenant_id=tenant,
                id=str(uuid5(NAMESPACE_URL, f"board-space/{tenant}/{key}")),
                revision=old.revision + 1 if old else 1,
                kind=RULE,
                year=day.year,
                business_date=day,
                name=payload.get("topic_name", ""),
                parent_id=key,
                operator_id=actor,
                payload=raw,
                recorded_at=datetime.now(UTC).replace(tzinfo=None),
            )
        )
        changed += 1
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise BoardLedgerConflictError() from exc
    return changed
