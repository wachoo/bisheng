"""Current health never borrows the selected historical reporting window."""

from collections import defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo

from loguru import logger
from sqlalchemy.exc import SQLAlchemyError

from bisheng.company_board.domain.repositories import heartbeat as repo
from bisheng.company_board.domain.repositories.catalog import personal_skill_name
from bisheng.company_board.domain.repositories.ledger import list_ledger
from bisheng.company_board.domain.repositories.scene_links import legacy_scene_links, managed_scene_assets
from bisheng.company_board.domain.services.asset_context import attach_asset_topics
from bisheng.company_board.domain.services.boards import require_access, tenant_for
from bisheng.company_board.domain.services.heartbeat import utcnow
from bisheng.company_board.domain.services.heartbeat_probes import resolve_targets
from bisheng.company_board.domain.services.heartbeat_state import iso, present
from bisheng.company_board.domain.services.monitoring import monthly_scope
from bisheng.knowledge.domain.models.knowledge import KnowledgeTypeEnum
from bisheng.permission.application.business_authorization import batch_check_business_visible


async def _current(tenant, assets, now, *, group_outages=False):
    targets = await resolve_targets(tenant, assets)
    stored = await repo.snapshots(tenant, list(targets) if len(targets) <= 100 else None)
    result = {
        key: present(row if (row := stored.get(key)) and row.generation == target.generation else None, now)
        for key, target in targets.items()
    }
    if group_outages:
        outages = {}
        for key, item in result.items():
            if item["status"] == "abnormal":
                item["outage_group"] = outages.setdefault(targets[key].fingerprint, str(len(outages) + 1))
    return result


async def health_view(user, board):
    await require_access(user, board)
    tenant = tenant_for(user)
    try:
        return await _snapshot(tenant)
    except SQLAlchemyError as exc:
        logger.warning("Heartbeat directory unavailable tenant={} error={}", tenant, type(exc).__name__)
        return {"unavailable": True}


async def _snapshot(tenant):
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    assets = await repo.inventory(tenant)
    records = await list_ledger(tenant, today.year, today, include_audits=False)
    await attach_asset_topics(tenant, today.year, today, assets, records)
    scoped, filters = monthly_scope(
        assets,
        records,
        {a["id"]: a["department_id"] for a in assets},
        today,
        "",
        "",
        "",
        "",
        await legacy_scene_links(tenant, today),
        await managed_scene_assets(tenant, today),
        include_skills=True,
    )
    topics = {s["id"]: s["topic_id"] for s in filters["scenes"]}
    now = utcnow()
    current = await _current(tenant, scoped, now, group_outages=True)
    # Only expose a snapshot-local group number. Fingerprints can encode private addresses.
    for asset in scoped:
        key = asset["id"]
        asset["entry_health"] = current[key]
        asset["topic_ids"] = sorted(
            {topics[s] for s in asset["scene_ids"]} | ({asset["topic_id"]} if asset.get("topic_id") else set())
        )
        if asset.get("personal_skill"):
            asset["name"] = personal_skill_name(int(key.partition(":")[2]))
        asset.pop("description", None)
    pending = {
        r["id"]
        for r in records
        if r["kind"] in ("release", "collection")
        and r.get("effective_date")
        and r["effective_date"] <= today
        and not r.get("asset_key")
    }
    return {"as_of": iso(now), "assets": scoped, "pending_count": len(pending), "filters": filters}


async def health_history(user, board, key):
    await require_access(user, board)
    tenant = tenant_for(user)
    if key not in {a["id"] for a in await repo.inventory(tenant)}:
        return {"items": []}
    return {
        "items": [
            {"previous": row.previous, "status": row.status, "reason": row.reason, "occurred_at": iso(row.occurred_at)}
            for row in await repo.history(tenant, key)
        ]
    }


async def summary(user, keys):
    """Management cards require their own business visibility, independent of board access."""
    tenant = tenant_for(user)
    requested = set(keys)
    assets = [a for a in await repo.inventory(tenant) if a["id"] in requested and not a.get("workbench_department")]
    groups = defaultdict(dict)
    for asset in assets:
        key = asset["id"]
        kind, _, ident = key.partition(":")
        if kind == "knowledge":
            kind = (
                "knowledge_space"
                if asset.get("knowledge_type") == KnowledgeTypeEnum.SPACE.value
                else "knowledge_library"
            )
        elif kind == "tool":
            ident = asset["context_key"].partition(":")[2]
        elif kind == "flow":
            kind = "workflow"
        groups[kind][key] = ident

    allowed = set()
    for kind, resources in groups.items():
        if kind == "skill":
            visible = await repo.visible_skills(tenant, user.user_id, [int(i) for i in resources.values()])
            personal = {asset["id"] for asset in assets if asset.get("personal_skill")}
            common = [v for key, v in resources.items() if key not in personal and int(v) in visible]
            access = await batch_check_business_visible(user, resource_type="linsight_skill", resource_ids=common)
            allowed.update(
                key
                for key, ident in resources.items()
                if int(ident) in visible and (key in personal or access.get(ident))
            )
        else:
            access = await batch_check_business_visible(user, resource_type=kind, resource_ids=resources.values())
            allowed.update(key for key, ident in resources.items() if access.get(ident))
    return await _current(tenant, [a for a in assets if a["id"] in allowed], utcnow())
