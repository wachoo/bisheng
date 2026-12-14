"""Annual category targets and observed knowledge-library connections."""

import json
from collections import Counter
from datetime import date, datetime, time, timedelta
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import and_, func
from sqlmodel import select

from bisheng.company_board.domain.models.ledger import BoardLedger
from bisheng.company_board.domain.models.supplement import BoardSupplement
from bisheng.company_board.domain.repositories.planning import category_key, knowledge_targets
from bisheng.company_board.domain.repositories.space_attribution import effective_space_bindings
from bisheng.core.database import get_async_db_session
from bisheng.knowledge.domain.models.knowledge import Knowledge, KnowledgeTypeEnum


def system_other_category_id(tenant):
    return str(uuid5(NAMESPACE_URL, f"knowledge-category-default/{tenant}"))


def default_knowledge_category(tenant, targets):
    name = "其他"
    for target in targets:
        if target.get("assignable", True) and target["name"].strip() == name:
            return {"id": target["id"], "name": target["name"]}

    return {"id": system_other_category_id(tenant), "name": name}


async def existing_libraries(db, tenant, keys):
    # Resolve typed asset keys against the integer primary key. String joins to
    # CONCAT/CAST inherit the SQL session collation on MySQL installations.
    ids = set()
    for key in keys:
        if key and key.startswith("knowledge:"):
            suffix = key.removeprefix("knowledge:")
            if suffix.isascii() and suffix.isdecimal() and len(suffix) <= 19:
                ident = int(suffix)
                if 0 < ident <= 2**63 - 1 and str(ident) == suffix:
                    ids.add(ident)
    found = set()
    ordered = sorted(ids)
    for start in range(0, len(ordered), 500):
        query = select(Knowledge.id).where(
            Knowledge.tenant_id == tenant,
            Knowledge.type.in_([KnowledgeTypeEnum.NORMAL.value, KnowledgeTypeEnum.QA.value]),
            Knowledge.id.in_(ordered[start : start + 500]),
        )
        found.update(f"knowledge:{ident}" for ident in (await db.exec(query)).all())
    return found


async def legacy_connections(db, tenant, cutoff, asset_key=None):
    # Old plans recorded a verified library explicitly. Keep that evidence without
    # changing the records or asking operators to enter the same connection again.
    versions = (
        select(BoardLedger.id, func.max(BoardLedger.revision).label("rev"))
        .where(BoardLedger.tenant_id == tenant, BoardLedger.kind == "collection", BoardLedger.year <= cutoff.year)
        .group_by(BoardLedger.id)
        .subquery()
    )
    query = (
        select(BoardLedger.id, BoardLedger.asset_key, BoardLedger.effective_date)
        .join(versions, and_(versions.c.id == BoardLedger.id, versions.c.rev == BoardLedger.revision))
        .where(BoardLedger.tenant_id == tenant, BoardLedger.effective_date <= cutoff)
        .order_by(BoardLedger.effective_date, BoardLedger.id)
    )
    if asset_key:
        query = query.where(BoardLedger.asset_key == asset_key)
    rows = (await db.exec(query)).all()
    valid = await existing_libraries(db, tenant, (row[1] for row in rows))
    rows = [row for row in rows if row[1] in valid]
    if not rows:
        return []
    metadata = (
        select(BoardSupplement.parent_id, BoardSupplement.payload)
        .where(
            BoardSupplement.tenant_id == tenant,
            BoardSupplement.kind == "collection-meta",
            BoardSupplement.business_date <= cutoff,
            BoardSupplement.parent_id.in_([row[0] for row in rows]),
        )
        .order_by(BoardSupplement.business_date, BoardSupplement.revision)
    )
    names = {parent: json.loads(raw).get("category") for parent, raw in (await db.exec(metadata)).all()}
    return [(asset, day, names.get(ident) or "未归类") for ident, asset, day in rows]


async def knowledge_progress(tenant, year, cutoff, catalog=(), *, start_date=None, end_date=None, end_time=None):
    """Count each library or space by its creation date, classified as of cutoff."""
    targets = await knowledge_targets(tenant, year, cutoff)
    default = default_knowledge_category(tenant, targets)
    names = {row["id"]: row["name"] for row in targets}
    names[default["id"]] = default["name"]
    catalog_by_id = {asset["id"]: asset for asset in catalog if asset["kind"] == "knowledge"}
    start = start_date or date(year, 1, 1)
    through = min(cutoff, end_date or cutoff)
    end = datetime.combine(through + timedelta(days=1), time.min)
    if end_time is not None:
        end = min(end, end_time)
    query = select(Knowledge.id, Knowledge.type, Knowledge.create_time).where(
        Knowledge.tenant_id == tenant,
        Knowledge.type.in_([KnowledgeTypeEnum.NORMAL.value, KnowledgeTypeEnum.QA.value, KnowledgeTypeEnum.SPACE.value]),
        Knowledge.create_time < end,
    )
    if not catalog_by_id:
        query = query.where(Knowledge.create_time >= datetime.combine(start, time.min))
    async with get_async_db_session() as db:
        created = (await db.exec(query)).all()
        legacy = await legacy_connections(db, tenant, cutoff) if created else []
        bindings = await effective_space_bindings(db, tenant, cutoff, created)
    categories = {key: (category_key(tenant, name), name) for key, _, name in legacy}
    counts = Counter()
    for ident, _, created_at in created:
        key = f"knowledge:{ident}"
        category, name = categories.get(key, (None, None))
        if binding := bindings.get(key):
            meta = json.loads(binding.payload)
            if "knowledge_category_id" in meta:
                category, name = meta["knowledge_category_id"], meta.get("knowledge_category_name")
        if not category or category == system_other_category_id(tenant):
            category, name = default["id"], default["name"]
        name = names.get(category) or name or default["name"]
        names[category] = name
        if key in catalog_by_id:
            catalog_by_id[key].update(knowledge_category_id=category, knowledge_category_name=name)
        if start <= created_at.date() <= through:
            counts[category] += 1
    result = [{**row, "completed": counts.pop(row["id"], 0)} for row in targets]
    result.extend(
        {"id": key, "name": names[key], "target": 0, "planned_date": None, "completed": count}
        for key, count in sorted(counts.items(), key=lambda item: names[item[0]])
    )
    return result
