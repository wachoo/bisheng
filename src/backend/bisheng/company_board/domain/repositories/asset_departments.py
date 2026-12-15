from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import and_, case, func, literal, or_, union_all
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from bisheng.common.errcode.company_board import BoardLedgerConflictError, BoardLedgerInvalidError
from bisheng.common.errcode.http_error import NotFoundError
from bisheng.company_board.domain.models.supplement import BoardSupplement as Row
from bisheng.company_board.domain.repositories.publication_evidence import first_registrations
from bisheng.core.database.dialect_helpers import StrJoinKey
from bisheng.database.models.app import APP_STATE_DELETED, App
from bisheng.database.models.assistant import Assistant
from bisheng.database.models.department import Department, UserDepartment
from bisheng.database.models.flow import Flow, FlowType
from bisheng.knowledge.domain.models.department_knowledge_space import DepartmentKnowledgeSpace
from bisheng.knowledge.domain.models.knowledge import Knowledge, KnowledgeTypeEnum
from bisheng.linsight.domain.models.linsight_skill import LinsightSkill
from bisheng.tool.domain.const import ToolPresetType
from bisheng.tool.domain.models.gpts_tools import GptsTools, GptsToolsType

KIND = "asset-department"
ASSET_PREFIXES = {
    "employee": ("assistant", "flow", "app"),
    "knowledge": ("knowledge",),
    "skill": ("skill",),
    "tool": ("tool",),
}


def latest_department_rows(tenant, asset_keys=None):
    scope = [Row.tenant_id == tenant, Row.kind == KIND]
    if asset_keys is not None:
        scope.append(Row.parent_id.in_(asset_keys))
    latest = select(Row.id, func.max(Row.revision).label("revision")).where(*scope).group_by(Row.id).subquery()
    return (
        select(Row.parent_id.label("asset_key"), Row.name.label("department_ref"), Row.revision)
        .join(latest, and_(Row.id == latest.c.id, Row.revision == latest.c.revision))
        .where(*scope)
    )


async def department_overrides(db, tenant) -> dict[str, int]:
    assignments = latest_department_rows(tenant).subquery()
    query = (
        select(assignments.c.asset_key, Department.id)
        .select_from(assignments)
        .join(Department, StrJoinKey(Department.id) == assignments.c.department_ref)
        .where(*_active_department_scope(tenant))
    )
    return dict((await db.exec(query)).all())


def _active_department_scope(tenant):
    return Department.tenant_id == tenant, Department.is_deleted == 0, Department.status == "active"


async def _department_directory(db, tenant):
    query = (
        select(Department.id, Department.name, Department.parent_id)
        .where(*_active_department_scope(tenant))
        .order_by(Department.sort_order, Department.id)
    )
    return {ident: (name, parent) for ident, name, parent in (await db.exec(query)).all()}


async def assignment_department_names(db, tenant) -> dict[int, str]:
    return {ident: name for ident, (name, _) in (await _department_directory(db, tenant)).items()}


def _department_choices(directory):
    choices = []
    for ident, (name, parent) in directory.items():
        names = [name]
        seen = {ident}
        current = parent
        while current in directory and current not in seen:
            seen.add(current)
            name, current = directory[current]
            names.append(name)
        choices.append({"id": ident, "name": " / ".join(reversed(names)), "parent_id": parent})
    return choices


def _source(tenant, prefix):
    """Select source identities only, including valid offline, private and disabled assets."""
    extra = literal(None)
    if prefix == "assistant":
        model, name, owner = Assistant, Assistant.name, Assistant.user_id
        conditions = [Assistant.is_delete == 0]
    elif prefix == "flow":
        model, name, owner = Flow, Flow.name, Flow.user_id
        conditions = [Flow.flow_type == FlowType.WORKFLOW.value, Flow.is_delete == 0, Flow.creation_state == "READY"]
    elif prefix == "app":
        model, name, owner = App, App.name, App.owner_user_id
        conditions = [App.state != APP_STATE_DELETED]
    elif prefix == "knowledge":
        model, name, owner = Knowledge, Knowledge.name, Knowledge.user_id
        extra = Knowledge.type
        conditions = [
            Knowledge.type.in_(
                (KnowledgeTypeEnum.NORMAL.value, KnowledgeTypeEnum.QA.value, KnowledgeTypeEnum.SPACE.value)
            )
        ]
    elif prefix == "skill":
        model = LinsightSkill
        name = func.coalesce(func.nullif(LinsightSkill.display_name, ""), LinsightSkill.name)
        owner = func.coalesce(func.nullif(LinsightSkill.owner_user_id, 0), LinsightSkill.created_by)
        conditions = []
    else:
        model, name, owner = GptsTools, GptsTools.name, GptsTools.user_id
        extra = case((GptsTools.is_preset == ToolPresetType.MCP.value, GptsTools.extra))
        conditions = [
            GptsTools.is_delete == 0,
            GptsToolsType.tenant_id == tenant,
            GptsToolsType.is_delete == 0,
            GptsToolsType.creation_state == "READY",
        ]
    query = select(
        literal(prefix).label("prefix"),
        model.id.label("ident"),
        name.label("name"),
        owner.label("owner"),
        extra.label("extra"),
    )
    if prefix == "tool":
        query = query.join(GptsToolsType, GptsToolsType.id == GptsTools.type)
    return model.id, query.where(model.tenant_id == tenant, *conditions)


def _asset_ident(prefix, ident):
    if prefix in ASSET_PREFIXES["employee"]:
        return ident
    if ident.isascii() and ident.isdecimal() and len(ident) <= 10:
        number = int(ident)
        if 0 < number <= 2_147_483_647 and str(number) == ident:
            return number
    return None


async def _asset_by_key(db, tenant, key, *, lock=False):
    prefix, _, ident = key.partition(":")
    kind = next((kind for kind, prefixes in ASSET_PREFIXES.items() if prefix in prefixes), None)
    if not kind or not ident or (ident := _asset_ident(prefix, ident)) is None:
        raise NotFoundError.http_exception()
    column, query = _source(tenant, prefix)
    query = query.where(column == ident)
    row = (await db.exec(query.with_for_update() if lock else query)).first()
    if row is None or f"{row.prefix}:{row.ident}" != key:
        raise NotFoundError.http_exception()
    return kind, row


def _display_name(row):
    if row.prefix == "tool" and row.extra is not None:
        from bisheng.company_board.domain.repositories.catalog import mcp_display_name

        return mcp_display_name(row.extra, row.name)
    return row.name


async def _assignment_items(db, tenant, kind, rows, departments):
    if not rows:
        return []
    keys = [f"{row.prefix}:{row.ident}" for row in rows]
    revisions = {key: (ref, rev) for key, ref, rev in (await db.exec(latest_department_rows(tenant, keys))).all()}
    owners = {row.owner for row in rows if row.owner}
    by_owner = {}
    if owners:
        query = (
            select(UserDepartment.user_id, func.min(Department.id))
            .join(Department, Department.id == UserDepartment.department_id)
            .where(
                *_active_department_scope(tenant),
                UserDepartment.is_primary == 1,
                UserDepartment.user_id.in_(owners),
            )
            .group_by(UserDepartment.user_id)
            .having(func.count(Department.id) == 1)
        )
        by_owner = dict((await db.exec(query)).all())
    space_ids = {row.ident for row in rows if kind == "knowledge" and row.extra == KnowledgeTypeEnum.SPACE.value}
    by_space = {}
    if space_ids:
        binding = DepartmentKnowledgeSpace
        query = select(binding.space_id, binding.department_id).where(
            binding.tenant_id == tenant, binding.space_id.in_(space_ids)
        )
        by_space = dict((await db.exec(query)).all())
    release_keys = [key for key, row in zip(keys, rows, strict=True) if kind != "skill" and row.ident not in space_ids]
    by_release = {}
    if release_keys:
        first = first_registrations(tenant, asset_keys=release_keys)
        query = select(first.c.asset_key, first.c.department_id).where(first.c.department_id.is_not(None))
        by_release = dict((await db.exec(query)).all())

    valid = {str(ident): ident for ident in departments}
    result = []
    for key, row in zip(keys, rows, strict=True):
        ref, revision = revisions.get(key, ("0", 0))
        override = valid.get(ref)
        inferred = by_release.get(key, by_space.get(row.ident, by_owner.get(row.owner)))
        if inferred not in departments:
            inferred = None
        result.append(
            {
                "id": key,
                "kind": kind,
                "name": _display_name(row),
                "department_id": override if override is not None else inferred,
                "override_department_id": override,
                "revision": revision,
            }
        )
    return result


async def _search_tool_page(db, query, search, offset, page_size):
    # MCP titles live inside provider metadata. Stream candidate rows and match only their names.
    needle = search.casefold()
    count = 0
    rows = []
    candidates = await db.stream(query.execution_options(yield_per=100))
    try:
        async for row in candidates:
            if (
                row.extra is not None
                and needle not in _display_name(row).casefold()
                and needle not in row.name.casefold()
                and needle != f"tool:{row.ident}"
            ):
                continue
            if offset <= count < offset + page_size:
                rows.append(row)
            count += 1
    finally:
        await candidates.close()
    return rows, count


async def list_assets(db, tenant, kind, search, page, page_size, *, personal_only=False):
    sources = []
    search_prefix, separator, search_ident = search.partition(":")
    tool_title_search = kind == "tool" and bool(search)
    for prefix in ASSET_PREFIXES[kind]:
        column, query = _source(tenant, prefix)
        if prefix == "skill" and personal_only:
            query = query.where(LinsightSkill.owner_user_id != 0)
        if search:
            filters = [query.selected_columns.name.icontains(search, autoescape=True)]
            exact_id = _asset_ident(prefix, search_ident) if separator and search_prefix == prefix else None
            if exact_id is not None:
                filters.append(column == exact_id)
            if tool_title_search:
                filters.append(and_(GptsTools.is_preset == ToolPresetType.MCP.value, GptsTools.extra.is_not(None)))
            query = query.where(or_(*filters))
        sources.append(query)
    inventory = (union_all(*sources) if len(sources) > 1 else sources[0]).subquery()
    query = select(
        inventory.c.prefix, inventory.c.ident, inventory.c.name, inventory.c.owner, inventory.c.extra
    ).order_by(inventory.c.name, inventory.c.prefix, inventory.c.ident)
    offset = (page - 1) * page_size
    if tool_title_search:
        rows, count = await _search_tool_page(db, query, search, offset, page_size)
    else:
        count = (await db.exec(select(func.count()).select_from(inventory))).one()
        rows = (await db.exec(query.offset(offset).limit(page_size))).all() if count else []
    departments = await _department_directory(db, tenant)
    return {
        "items": await _assignment_items(db, tenant, kind, rows, departments),
        "total": count,
        "departments": _department_choices(departments),
    }


async def read_asset(db, tenant, key):
    kind, row = await _asset_by_key(db, tenant, key)
    departments = await _department_directory(db, tenant)
    items = await _assignment_items(db, tenant, kind, [row], departments)
    return {"item": items[0], "departments": _department_choices(departments)}


async def assign_asset(db, tenant, actor, key, department, revision):
    await _asset_by_key(db, tenant, key, lock=True)
    if department is not None:
        target = (
            select(Department.id)
            .where(Department.id == department, *_active_department_scope(tenant))
            .with_for_update()
        )
        if (await db.exec(target)).first() is None:
            raise BoardLedgerInvalidError(msg="请选择当前租户的有效部门")
    prior = (await db.exec(latest_department_rows(tenant, [key]))).first()
    if revision != (prior.revision if prior is not None else 0):
        raise BoardLedgerConflictError()
    # Store the decimal reference in the revision row for SQL reporting on both databases.
    requested = str(department or 0)
    if requested != (prior.department_ref if prior is not None else "0"):
        now = datetime.now(UTC).replace(tzinfo=None)
        revision += 1
        db.add(
            Row(
                tenant_id=tenant,
                id=str(uuid5(NAMESPACE_URL, f"board-department/{tenant}/{key}")),
                revision=revision,
                kind=KIND,
                year=now.year,
                name=requested,
                parent_id=key,
                operator_id=actor,
                payload="{}",
                recorded_at=now,
            )
        )
        try:
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            raise BoardLedgerConflictError() from exc
    return {"revision": revision, "override_department_id": department}
