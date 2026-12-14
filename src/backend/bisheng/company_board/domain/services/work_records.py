from datetime import UTC, datetime, time, timedelta
from typing import Literal

from bisheng.company_board.domain.repositories.work_records import deliverable_page, work_hour_page
from bisheng.company_board.domain.schemas.work_records import WorkRecordQuery
from bisheng.company_board.domain.services.activity_trends import BEIJING
from bisheng.company_board.domain.services.boards import require_access, tenant_for


def work_record_window(query: WorkRecordQuery, now: datetime):
    start = datetime.combine(query.start_date, time.min) - BEIJING if query.start_date else None
    end = now
    if query.end_date and query.end_date < (now + BEIJING).date():
        end = datetime.combine(query.end_date + timedelta(days=1), time.min) - BEIJING
    return start, end


async def read_work_records(user, query: WorkRecordQuery, kind: Literal["hours", "outputs"]):
    await require_access(user, "lead")
    start, end = work_record_window(query, datetime.now(UTC).replace(tzinfo=None))
    load = work_hour_page if kind == "hours" else deliverable_page
    return await load(
        tenant_for(user),
        start,
        end,
        (query.page - 1) * query.page_size,
        query.page_size,
        include_undated=query.start_date is None and query.end_date is None,
    )
