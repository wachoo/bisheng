from collections import Counter
from datetime import date
from uuid import NAMESPACE_URL, uuid5

from bisheng.company_board.domain.repositories.catalog import load_catalog
from bisheng.company_board.domain.repositories.employee_construction import (
    query_employee_page,
    query_employee_release_dates,
)
from bisheng.company_board.domain.repositories.ledger import (
    app_release_names,
    list_ledger,
    plan_years,
    resolve_asset_first_publish,
)
from bisheng.company_board.domain.schemas.drilldown_range import DrilldownWindow
from bisheng.company_board.domain.services.asset_context import attach_asset_topics


async def publication_report(
    tenant, year, cutoff, *, window: DrilldownWindow | None, with_plans=True, employees_only=False
):
    """The directory is closing stock. Release rows are additions during the requested period."""
    departments, catalog = (
        await load_catalog(tenant, employees_only=True) if employees_only else await load_catalog(tenant)
    )
    resolved = await resolve_asset_first_publish(tenant, catalog=catalog)
    if window:
        for asset in catalog:
            created_at = asset.get("created_at")
            if created_at is not None:
                # Source CURRENT_TIMESTAMP columns are Beijing local. When the
                # source carries a clock time, today's future rows are outside the snapshot.
                stamp = created_at if created_at.tzinfo else created_at.replace(tzinfo=window.end.tzinfo)
                first = resolved.get(asset["id"])
                if stamp >= window.end and first and first[1] == stamp.date():
                    resolved.pop(asset["id"], None)
    start = window.start.date() if window and window.start else None
    if window is None:
        start = date(year, 1, 1)
    years = {year}
    if window and with_plans:
        years.update(await plan_years(tenant, start, cutoff))
    releases = {
        key: (dept, day)
        for key, (dept, day) in resolved.items()
        if day <= cutoff
        and (start is None or start <= day)
        and (not employees_only or key.startswith(("assistant:", "app:", "flow:")))
    }
    if with_plans:
        years.update(day.year for _, day in releases.values())
    assets = []
    for asset in catalog:
        dept, day = resolved.get(asset["id"], (None, None))
        asset["department_id"], asset["published_at"] = dept, day
        if window:
            asset["published_in_range"] = asset["id"] in releases
        if not window or (day and day <= cutoff):
            assets.append(asset)
    if not with_plans:
        return departments, assets, [], years

    rows = []
    for plan_year in sorted(years):
        rows.extend(await list_ledger(tenant, plan_year, cutoff, include_audits=False))
    registrations = {}
    for row in rows:
        if row["kind"] == "release" and row.get("asset_key"):
            key = row["asset_key"]
            old = registrations.get(key)
            if old is None or (row["effective_date"] or date.max, row["id"]) < (
                old["effective_date"] or date.max,
                old["id"],
            ):
                registrations[key] = row
    # Annual management plans keep their own identities. This projection emits each
    # asset exactly once even when an earlier audit supersedes a later registration.
    rows = [row for row in rows if row["kind"] != "release"]
    names = {asset["id"]: asset["name"] for asset in catalog}
    names.update(await app_release_names(tenant, releases.keys() - registrations.keys() - names.keys()))
    personal_names = {a["id"]: a["name"] for a in catalog if a.get("personal_skill")}
    for key, (department, day) in releases.items():
        row = registrations.get(key)
        # Keep the stored release anonymous. Only the current board knows the active Skill's name.
        if row and key in personal_names:
            row = {**row, "name": personal_names[key]}
        if row is None:
            row = {
                "id": str(uuid5(NAMESPACE_URL, f"bisheng:board:{tenant}:observed:{key}")),
                "revision": 1,
                "kind": "release",
                "name": names.get(key, key),
                "asset_key": key,
                "parent_id": None,
                "indicator": None,
                "target": None,
                "unit": None,
            }
        rows.append({**row, "year": day.year, "effective_date": day, "department_id": department})
    await attach_asset_topics(tenant, year, cutoff, assets, rows)
    return departments, assets, rows, years


def _current_employee_releases(rows, asset_ids):
    return (
        row
        for row in rows
        if row["kind"] == "release"
        and row["asset_key"].startswith(("assistant:", "flow:", "app:"))
        and row["asset_key"] in asset_ids
    )


async def employee_construction_months(tenant: int, window: DrilldownWindow, catalog: list[dict]) -> dict[str, int]:
    # Use the employee set already selected for the response if an asset goes online mid-request.
    asset_ids = {asset["id"] for asset in catalog if asset["kind"] == "employee"}
    facts = await query_employee_release_dates(tenant, window)
    if facts is None:
        _, current_assets, rows, _ = await publication_report(
            tenant, window.plan_year, window.cutoff, window=window, employees_only=True
        )
        facts = (
            (row["asset_key"], row["effective_date"])
            for row in _current_employee_releases(rows, {asset["id"] for asset in current_assets})
        )
    return dict(Counter(day.isoformat()[:7] for key, day in facts if key in asset_ids))


async def employee_construction(tenant, window, department, search, page, page_size, asset_type=None, topic=None):
    result = await query_employee_page(tenant, window, department, search, page, page_size, asset_type, topic)
    if result is not None:
        return result
    departments, assets, rows, _ = await publication_report(
        tenant, window.plan_year, window.cutoff, window=window, employees_only=True
    )
    department_names = {item["id"]: item["name"] for item in departments}
    topics = {row["id"]: row["name"] for row in rows if row["kind"] == "topic"}
    scene_topics = {row["id"]: row["parent_id"] for row in rows if row["kind"] == "scene"}
    assets_by_id = {asset["id"]: asset for asset in assets}
    needle = search.strip().casefold()
    matching = []
    for row in _current_employee_releases(rows, assets_by_id):
        key = row["asset_key"]
        prefix = key.partition(":")[0]
        if asset_type and prefix != asset_type:
            continue
        owner = row["department_id"]
        if department and department != ("unassigned" if owner is None else str(owner)):
            continue
        asset = assets_by_id[key]
        topic_id = asset.get("topic_id", scene_topics.get(row["parent_id"]))
        if topic and topic != topic_id:
            continue
        name = asset.get("name", row["name"])
        department_name = department_names.get(owner)
        topic_name = topics.get(topic_id)
        if needle and not any(needle in field.casefold() for field in (name, department_name, topic_name) if field):
            continue
        matching.append(
            {
                "asset_key": key,
                "name": name,
                "effective_date": row["effective_date"],
                "department_id": owner,
                "department_name": department_name,
                "topic_names": [topic_name] if topic_name else [],
            }
        )
    matching.sort(key=lambda r: (-r["effective_date"].toordinal(), r["asset_key"]))
    offset = (page - 1) * page_size
    return {"total": len(matching), "data": matching[offset : offset + page_size], "departments": departments}
