"""Dated topic preferences and tombstones in the revision ledger."""
import json

from sqlmodel import select

from bisheng.company_board.domain.models.supplement import BoardSupplement

KIND = "topic-state"


async def topic_states(db, tenant, *, year=None, cutoff=None, topic=None):
    row = BoardSupplement
    query = select(row).where(row.tenant_id == tenant, row.kind == KIND)
    if year is not None:
        query = query.where(row.year == year)
    if topic:
        query = query.where(row.parent_id == topic)
    states, default_years = {}, {}
    for entry in await db.exec(query.order_by(row.revision)):
        payload = json.loads(entry.payload)
        if "default_for_year" in payload:
            default_years[entry.parent_id] = payload["default_for_year"]
        if cutoff is None or (entry.business_date is not None and entry.business_date <= cutoff):
            states[entry.parent_id] = payload
    # Default identity belongs to the plan year. Visibility and featured status are dated.
    for ident, default_year in default_years.items():
        states.setdefault(ident, {})["default_for_year"] = default_year
    return states
