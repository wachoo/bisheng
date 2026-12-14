"""Beijing calendar buckets for explicitly ranged fact queries (UTC-naive storage)."""

from datetime import datetime, time, timedelta


def calendar_buckets(window, earliest):
    start = window.utc_start if window.start is not None else earliest
    if start is None or start >= window.utc_end:
        return []
    offset = timedelta(hours=8)
    first = (start + offset).date()
    size = window.bucket_for(first)
    day = first
    result = []
    while day <= window.cutoff:
        if size == "year":
            key = str(day.year)
            following = day.replace(year=day.year + 1, month=1, day=1)
        elif size == "month":
            key = day.strftime("%Y-%m")
            following = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
        else:
            key = day.isoformat()
            following = day + timedelta(days=1)
        left = max(start, datetime.combine(day, time.min) - offset)
        right = min(window.utc_end, datetime.combine(following, time.min) - offset)
        result.append((key, day, left, right))
        day = following
    return result
