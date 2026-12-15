from datetime import date, datetime

from bisheng.company_board.domain.repositories.catalog import load_catalog
from bisheng.company_board.domain.repositories.ledger import list_ledger
from bisheng.company_board.domain.repositories.planning import plan_cutoff, read_plan, save_plan, support_is_current
from bisheng.company_board.domain.repositories.scene_links import legacy_scene_assets
from bisheng.company_board.domain.schemas.planning import Scene
from bisheng.company_board.domain.services.boards import require_access, tenant_for
from bisheng.company_board.domain.services.drilldown_range import BEIJING, annual_report_window
from bisheng.company_board.domain.services.knowledge_progress import knowledge_progress
from bisheng.company_board.domain.services.publication_report import employee_construction_months


async def plan_for(user, year):
    await require_access(user, "manage")
    tenant = tenant_for(user)
    plan = await read_plan(tenant, year)
    _, assets = await load_catalog(tenant)
    cutoff = plan_cutoff(year)
    scenes = [r for r in plan["items"] if r["kind"] == "scene"]
    if any("asset_keys" not in r for r in scenes):
        ledger = await list_ledger(tenant, year, cutoff)
        legacy = await legacy_scene_assets(tenant, cutoff, ledger, assets)
        for r in scenes:
            r.setdefault("asset_keys", sorted(legacy.get(r["id"], ())))
    for r in scenes:
        day = max(date(year, 1, 1), cutoff)
        r["support_department_ids"] = sorted({
            s["department"] for s in r["supports"]
            if support_is_current(s["start"], s["end"], day)
        })
    employee_months = await employee_construction_months(
        tenant, annual_report_window(year, datetime.now(BEIJING)), assets
    )
    return {
        **plan,
        "built": sum(employee_months.values()),
        "assets": [{k: a[k] for k in ("id", "kind", "name")} for a in assets],
        "knowledge_progress": await knowledge_progress(tenant, year, cutoff),
    }


async def update_plan(user, year, edit):
    await require_access(user, "manage")
    tenant = tenant_for(user)
    available, inherited = set(), set()
    if isinstance(edit, Scene) and edit.asset_keys is not None:
        _, assets = await load_catalog(tenant)
        available = {a["id"] for a in assets}
        if edit.id:
            cutoff = plan_cutoff(year)
            ledger = await list_ledger(tenant, year, cutoff)
            legacy = await legacy_scene_assets(tenant, cutoff, ledger, assets)
            inherited = legacy.get(str(edit.id), set())
    await save_plan(tenant, user.user_id, year, edit, available_assets=available, inherited_assets=inherited)
