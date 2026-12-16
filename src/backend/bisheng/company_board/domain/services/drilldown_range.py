import calendar
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from bisheng.company_board.domain.schemas.drilldown_range import EARLIEST_REPORT_DATE, DrilldownWindow

BEIJING = ZoneInfo("Asia/Shanghai")


def annual_report_window(year: int, end: datetime) -> DrilldownWindow:
    start = datetime(year, 1, 1, tzinfo=BEIJING)
    end_of_year = datetime(year + 1, 1, 1, tzinfo=BEIJING)
    return DrilldownWindow("year", start, min(end, end_of_year), "month")


def resolve_drilldown_window(value: str, now: datetime | None = None) -> DrilldownWindow:
    now = now or datetime.now(BEIJING)
    if now.utcoffset() is None:
        raise ValueError("now must include a time zone")
    now = now.astimezone(BEIJING)
    if value == "all":
        return DrilldownWindow(value, None, now, "auto")
    if value == "year":
        return annual_report_window(now.year, now)
    if re.fullmatch(r"month:[0-9]{4}-[0-9]{2}", value):
        first = date.fromisoformat(value[6:] + "-01")
        last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
        bucket = "day"
    elif re.fullmatch(r"dates:[0-9]{4}-[0-9]{2}-[0-9]{2}\.\.[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        first, last = map(date.fromisoformat, value[6:].split(".."))
        bucket = "day" if (first.year, first.month) == (last.year, last.month) else "auto"
    else:
        raise ValueError("Unknown detail_range")
    if first < EARLIEST_REPORT_DATE:
        raise ValueError("detail_range starts before the earliest report date")
    if last < first or first > now.date() or (value.startswith("dates:") and last > now.date()):
        raise ValueError("detail_range must be ordered and cannot select a future date")
    start = datetime.combine(first, time.min, BEIJING)
    end = now if last >= now.date() else datetime.combine(last + timedelta(days=1), time.min, BEIJING)
    return DrilldownWindow(value, start, end, bucket)
