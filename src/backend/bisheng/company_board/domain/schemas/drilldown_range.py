"""A board report's half-open interval in Beijing civil time."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Literal


EARLIEST_REPORT_DATE = date(1000, 1, 2)


@dataclass(frozen=True)
class DrilldownWindow:
    value: str
    start: datetime | None
    end: datetime
    bucket: Literal["day", "month", "year", "auto"]

    @property
    def cutoff(self) -> date:
        return (self.end - timedelta(microseconds=1)).date()

    @property
    def plan_year(self) -> int:
        # At Beijing midnight the new year's interval can still be empty.
        return max(self.start.date(), self.cutoff).year if self.start else self.cutoff.year

    @property
    def utc_start(self) -> datetime | None:
        return self.start.astimezone(UTC).replace(tzinfo=None) if self.start else None

    @property
    def utc_end(self) -> datetime:
        return self.end.astimezone(UTC).replace(tzinfo=None)

    def contains_date(self, day: date) -> bool:
        return (self.start is None or self.start.date() <= day) and day <= self.cutoff

    def bucket_for(self, first_day: date | None) -> str:
        if self.bucket != "auto":
            return self.bucket
        start = self.start.date() if self.start else first_day
        months = (self.cutoff.year - start.year) * 12 + self.cutoff.month - start.month + 1 if start else 0
        return "year" if months > 24 else "month"
