from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bisheng.company_board.api.drilldown_range import parse_detail_range
from bisheng.company_board.domain.services.drilldown_range import resolve_drilldown_window

BEIJING = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 12, 8, 12, tzinfo=BEIJING)


def test_all_year_month_beijing_boundaries_and_cutoff():
    all_time = resolve_drilldown_window("all", NOW)
    assert all_time.start is None and all_time.cutoff == date(2026, 12, 8)
    assert all_time.bucket_for(date(2024, 12, 1)) == "year"
    assert all_time.bucket_for(date(2025, 1, 1)) == "month"
    annual = resolve_drilldown_window("year", NOW)
    assert annual.start == datetime(2026, 1, 1, tzinfo=BEIJING)
    assert annual.end == NOW
    nov = resolve_drilldown_window("month:2026-11", NOW.astimezone(UTC))
    dec = resolve_drilldown_window("month:2026-12", NOW)
    assert nov.utc_start == datetime(2026, 10, 31, 16)
    assert nov.utc_end == dec.utc_start == datetime(2026, 11, 30, 16)
    assert nov.cutoff == date(2026, 11, 30) and dec.utc_end == datetime(2026, 12, 8, 4)
    assert not nov.contains_date(date(2026, 12, 1)) and dec.contains_date(date(2026, 12, 1))
    custom = resolve_drilldown_window("dates:2026-11-29..2026-12-02", NOW)
    assert custom.utc_end == datetime(2026, 12, 2, 16)
    assert (custom.end - custom.start).days == 4


@pytest.mark.parametrize(
    "value",
    [
        "",
        "month:0001-01",
        "month:1000-01",
        "dates:0001-01-01..0001-01-02",
        "dates:1000-01-01..1000-01-03",
        "month:2026-13",
        "month:2026-1",
        "month:2027-01",
        "dates:2026-11-29..2026-11-28",
        "dates:2026-02-29..2026-03-01",
        "dates:2026-12-09..2026-12-11",
        "month:9999-12",
        "other",
    ],
)
def test_bad_explicit_window_returns_422(value, monkeypatch):
    app = FastAPI()
    app.get("/window")(parse_detail_range)
    monkeypatch.setattr(
        "bisheng.company_board.api.drilldown_range.resolve_drilldown_window",
        lambda value: resolve_drilldown_window(value, NOW),
    )
    assert TestClient(app).get("/window", params={"detail_range": value}).status_code == 422


def test_timezone_required_and_empty_current_window_at_midnight():
    with pytest.raises(ValueError):
        resolve_drilldown_window("year", NOW.replace(tzinfo=None))
    midnight = datetime(2026, 1, 1, tzinfo=BEIJING)
    window = resolve_drilldown_window("year", midnight)
    assert window.start == window.end
    assert window.plan_year == 2026
    assert not window.contains_date(midnight.date())
