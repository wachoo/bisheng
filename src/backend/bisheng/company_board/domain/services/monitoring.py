from collections import defaultdict
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from bisheng.common.errcode.http_error import NotFoundError
from bisheng.company_board.domain.repositories.catalog import EXTERNAL_EXECUTION_OBSERVATION, load_catalog
from bisheng.company_board.domain.repositories.feedback import feedback_snapshot
from bisheng.company_board.domain.repositories.ledger import list_ledger, plan_years, resolve_asset_first_publish
from bisheng.company_board.domain.repositories.monitoring import monthly_terminals, own_excerpts, run_receipt
from bisheng.company_board.domain.repositories.planning_departments import load_board_departments
from bisheng.company_board.domain.repositories.scene_links import legacy_scene_links, managed_scene_assets
from bisheng.company_board.domain.services.asset_context import attach_asset_topics
from bisheng.company_board.domain.services.boards import reporting_period, require_access, tenant_for


def iso_utc(value):
    return value.replace(tzinfo=UTC).isoformat() if value else None


def asset_key(kind, identifier):
    return f"{'assistant' if kind == 'employee' else kind}:{identifier}"


def monthly_scope(
    assets, records, ownership, cutoff, topic, scene, department, kind, reused=(), managed=None, *, include_skills=False
):
    topics = {row["id"]: row["name"] for row in records if row["kind"] == "topic"}
    scenes = {row["id"]: row for row in records if row["kind"] == "scene" and row["parent_id"] in topics}
    connections = defaultdict(set)
    managed = managed or {}
    for scene_id, asset_keys in managed.items():
        if scene_id in scenes:
            for key in asset_keys:
                connections[key].add(scene_id)
    for row in records:
        if (
            row["kind"] == "release"
            and row["parent_id"] in scenes
            and row["parent_id"] not in managed
            and row["effective_date"]
            and row["effective_date"] <= cutoff
        ):
            connections[row["asset_key"]].add(row["parent_id"])
    for link in reused:
        if link["parent_id"] in scenes and link["parent_id"] not in managed and link["date"] <= cutoff:
            expiry = link["fields"].get("end")
            if not expiry or expiry >= cutoff.isoformat():
                connections[link["fields"]["asset"]].add(link["parent_id"])
    matches = []
    for asset in assets:
        if asset["kind"] == "skill" and not include_skills:
            continue
        asset_scenes = sorted(connections[asset["id"]])
        topic_scenes = [key for key in asset_scenes if not topic or scenes[key]["parent_id"] == topic]
        if (topic and topic != asset.get("topic_id") and not topic_scenes) or (scene and scene not in topic_scenes):
            continue
        owner = ownership.get(asset["id"])
        if department and (owner is None or department != str(owner)):
            continue
        if kind and asset["kind"] != kind:
            continue
        matches.append({**asset, "department_id": owner, "scene_ids": topic_scenes})
    filters = {
        "topics": [{"id": key, "name": value} for key, value in topics.items()],
        "scenes": [
            {"id": key, "name": row["name"], "topic_id": row["parent_id"]}
            for key, row in scenes.items()
            if not topic or row["parent_id"] == topic
        ],
    }
    return matches, filters


def add_terminal_stats(scoped, known, events):
    assets = {row["id"]: row for row in scoped if row.get("execution_observation") != EXTERNAL_EXECUTION_OBSERVATION}
    observed = {asset_key(kind, ident) for kind, ident in known}
    days = defaultdict(lambda: {"success": 0, "failed": 0})
    for row in scoped:
        row.update(monitored=row["id"] in assets and row["id"] in observed, success=0, failed=0, last=None)
    for kind, ident, status, day, count, last in events:
        row = assets.get(asset_key(kind, ident))
        if row is not None:
            row[status] += count
            row["last"] = max(row["last"] or last, last)
            days[day][status] += count
    for row in scoped:
        row["last"] = iso_utc(row["last"])
    return [{"day": day, **values} for day, values in sorted(days.items())]


async def read_scope(tenant, year, cutoff, topic, scene, department, kind, detail_window=None):
    years = (
        [year]
        if detail_window is None
        else await plan_years(tenant, detail_window.start.date() if detail_window.start else None, cutoff)
    )
    records = []
    for plan_year in years:
        records.extend(await list_ledger(tenant, plan_year, cutoff, include_audits=False))
    _, catalog = await load_catalog(tenant)
    firsts = await resolve_asset_first_publish(tenant, catalog=catalog)
    catalog = [asset for asset in catalog if asset["id"] in firsts and firsts[asset["id"]][1] <= cutoff]
    await attach_asset_topics(tenant, year, cutoff, catalog, records)
    ownership = {key: value[0] for key, value in firsts.items()}
    reused = await legacy_scene_links(tenant, cutoff)
    managed = await managed_scene_assets(tenant, cutoff)
    return monthly_scope(catalog, records, ownership, cutoff, topic, scene, department, kind, reused, managed)


def monitoring_window(year, month, detail_window):
    if detail_window is not None:
        return detail_window.utc_start, detail_window.utc_end, detail_window.cutoff
    now = datetime.now(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)
    start, end = reporting_period(year, month, now)
    cutoff = (end - timedelta(microseconds=1)).date()
    return start - timedelta(hours=8), end - timedelta(hours=8), cutoff


async def read_monitoring(user, board, year, month, topic, scene, department, kind, detail_window=None):
    await require_access(user, board)
    tenant = tenant_for(user)
    start, end, cutoff = monitoring_window(year, month, detail_window)
    scope, filters = await read_scope(tenant, year, cutoff, topic, scene, department, kind, detail_window)
    known, series = await monthly_terminals(tenant, start, end, detail_window)
    return {"filters": filters, "assets": scope, "days": add_terminal_stats(scope, known, series)}


async def read_issues(
    user, year, month, topic, scene, department, kind, stage, search, run_id, offset, limit, detail_window=None
):
    access = await require_access(user, "monitor")
    tenant = tenant_for(user)
    start, end, cutoff = monitoring_window(year, month, detail_window)
    assets, _ = await read_scope(tenant, year, cutoff, topic, scene, department, kind, detail_window)
    employees = {
        row["id"].removeprefix("assistant:"): row["name"] for row in assets if row["id"].startswith("assistant:")
    }
    # An aggregate-only viewer cannot probe questions, names or run IDs through filtered counts.
    can_read = access["resolve"]
    if (search or run_id) and not can_read:
        await require_access(user, "resolve")
    result = await feedback_snapshot(
        tenant,
        start,
        end,
        can_read,
        offset,
        limit,
        employees=employees,
        stage=stage,
        search=search,
        run_id=run_id,
    )
    for row in result["rows"]:
        row["opened_at"] = iso_utc(row["opened_at"])
        row["resolved_at"] = iso_utc(row["resolved_at"])
    return {**result, "details": can_read}


async def read_run(user, run_id, year, month, detail_window=None):
    access = await require_access(user, "monitor")
    if not access["resolve"] and not access["manage"]:
        await require_access(user, "resolve")
    tenant = tenant_for(user)
    _, end, _ = monitoring_window(year, month, detail_window)
    row = await run_receipt(tenant, run_id, end)
    if row is None:
        raise NotFoundError.http_exception()
    source, output = await own_excerpts(tenant, user.user_id, row)
    issue = None
    if access["resolve"]:
        feedback = await feedback_snapshot(tenant, row.occurred_at, end, True, 0, 1, run_id=run_id)
        if feedback["rows"]:
            issue = {"comment": feedback["rows"][0]["comment"]}
    return {
        "id": row.run_id,
        "started_at": iso_utc(getattr(row, "started_at", None)),
        "source": source,
        "output": output,
        "own": user.user_id == row.user_id,
        "issue": issue,
        "asset_id": asset_key("employee", row.asset_id),
        "ended_at": iso_utc(row.occurred_at),
        "status": row.status,
        "active_seconds": row.active_seconds,
        "department_id": (await load_board_departments(tenant)).resolve(row.department_id),
    }
