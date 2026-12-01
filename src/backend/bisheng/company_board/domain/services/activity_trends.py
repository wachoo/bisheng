from datetime import UTC, datetime, timedelta

from bisheng.company_board.domain.repositories.activity_trends import grouped_employee_usage, grouped_trends
from bisheng.company_board.domain.repositories.catalog import load_catalog

BEIJING = timedelta(hours=8)


def report_periods(year, month, now):
    starts = [datetime(year, m, 1) - BEIJING for m in range(1, month + 1)]
    next_month = datetime(year + int(month == 12), month % 12 + 1, 1) - BEIJING
    end = min(next_month, now)
    months = [
        (i + 1, start, min(finish, now))
        for i, (start, finish) in enumerate(zip(starts, [*starts[1:], next_month], strict=True))
    ]
    # Both the selected cutoff date and the starting date are inclusive in Beijing.
    last_day = (end + BEIJING - timedelta(microseconds=1)).date()
    start_90 = datetime.combine(last_day - timedelta(days=89), datetime.min.time()) - BEIJING
    return [*months, (0, starts[0], end), (-1, start_90, end)]


def employee_usage_period(scope, now):
    if scope == "all":
        return None, now
    if scope == "year":
        year = (now + BEIJING).year
        return datetime(year, 1, 1) - BEIJING, now
    year, month = map(int, scope.split("-"))
    return report_periods(year, month, now)[month - 1][1:]


async def read_employee_usage(user, scope):
    from bisheng.company_board.domain.services.boards import require_access, tenant_for

    await require_access(user, "lead")
    tenant = tenant_for(user)
    start, end = employee_usage_period(scope, datetime.now(UTC).replace(tzinfo=None))
    _, catalog = await load_catalog(tenant)
    visible = {row["id"] for row in catalog if row["kind"] == "employee"}
    rows = await grouped_employee_usage(tenant, start, end)
    return [
        {
            "asset_id": f"assistant:{row.asset_id}",
            "successful": int(row.successful),
            "eligible_replies": int(row.eligible_replies),
            "rated_positive": int(row.rated_positive),
            "rated_negative": int(row.rated_negative),
        }
        for row in rows
        if f"assistant:{row.asset_id}" in visible
    ]


async def read_trends(user, board, year, month):
    from bisheng.company_board.domain.services.boards import require_access, tenant_for

    await require_access(user, board)
    tenant = tenant_for(user)
    _, catalog = await load_catalog(tenant)
    visible = {row["id"] for row in catalog}
    periods = report_periods(year, month, datetime.now(UTC).replace(tzinfo=None))
    rows, unknown_since = await grouped_trends(tenant, periods)
    groups = {
        index: {"month": index, "rows": [], "files_known": unknown_since is None or unknown_since >= end}
        for index, _, end in periods
    }
    for row in rows:
        group = groups[row.pop("period")]
        prefix = "assistant" if row["kind"] in {"employee", "file", "version", "model"} else row["kind"]
        asset_id = f"{prefix}:{row['asset_id']}"
        row["asset_id"] = asset_id if asset_id in visible else None
        # MySQL returns SUM(CASE ...) as DECIMAL and the JSON encoder emits it
        # as a string. All counters are integers in the public trends contract.
        for counter in (
            "successful",
            "failed",
            "cancelled",
            "entered",
            "timed",
            "linked",
            "rounds",
            "negative",
            "eligible_replies",
            "rated_positive",
            "rated_negative",
        ):
            row[counter] = int(row[counter])
        row["active_seconds"] = float(row["active_seconds"] or 0)
        row["tokens"] = int(row["tokens"]) if row["tokens"] is not None else None
        group["rows"].append(row)
    return {"months": [groups[i] for i in range(1, month + 1)], "year": groups[0], "last90": groups[-1]}
