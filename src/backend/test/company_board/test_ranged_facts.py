from datetime import UTC, date, datetime

from sqlalchemy import create_engine
from sqlmodel import Session

from bisheng.company_board.domain.drilldown_buckets import calendar_buckets
from bisheng.company_board.domain.models.feedback import BoardRating
from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.company_board.domain.repositories.activity_trends import trend_query
from bisheng.company_board.domain.services.drilldown_range import resolve_drilldown_window


def test_all_range_calendar_uses_first_dated_event_and_keeps_years_distinct():
    now = datetime(2026, 12, 8, 0, tzinfo=UTC)
    window = resolve_drilldown_window("all", now)
    bins = calendar_buckets(window, datetime(2023, 12, 31, 16))
    assert [key for key, *_ in bins] == ["2024", "2025", "2026"]
    assert bins[0][1] == date(2024, 1, 1)
    assert bins[-1][-1] == now.replace(tzinfo=None)
    assert calendar_buckets(window, None) == []
    november = resolve_drilldown_window("month:2026-11", now)
    days = calendar_buckets(november, None)
    assert len(days) == 30
    assert days[0][2] == datetime(2026, 10, 31, 16)
    assert days[-1][3] == datetime(2026, 11, 30, 16)


def test_all_range_uses_one_snapshot_for_files_versions_and_votes():
    engine = create_engine("sqlite://")
    BoardRuntimeEvent.__table__.create(engine)
    BoardRating.__table__.create(engine)
    november = datetime(2026, 11, 12)
    december = datetime(2026, 12, 4)
    end = datetime(2026, 12, 8)
    boundary = datetime(2026, 11, 30, 16)
    periods = [(1, None, boundary), (2, boundary, end), (0, None, end), (-2, None, end)]

    def fact(key, kind, moment, **fields):
        return BoardRuntimeEvent(
            id=key,
            run_id=key,
            kind=kind,
            status="success",
            tenant_id=1,
            user_id=5,
            asset_id="example",
            occurred_at=moment,
            **fields,
        )

    with Session(engine) as session:
        session.add_all(
            [
                fact("reply", "employee", november, terminal_message_id=42),
                BoardRating(tenant_id=1, user_id=5, message_id=42, rating=2, rated_at=december),
                fact("file", "file", november),
                fact("version", "version", december),
                fact("member", "version_member", december, member_file_id="file", member_version_id="version"),
                fact("undated", "file", december, output_time_known=False),
            ]
        )
        session.commit()
        query, _ = trend_query(1, periods, {}, snapshot_end=end, include_undated=True)
        rows = {(r.period, r.kind): r for r in session.exec(query)}
        assert rows[1, "employee"].rated_negative == rows[0, "employee"].rated_negative == 1
        assert (1, "file") not in rows and (2, "file") not in rows
        assert rows[-2, "file"].successful == rows[0, "file"].successful == 1
        assert rows[2, "version"].successful == rows[0, "version"].successful == 1
        month, _ = trend_query(1, [(0, november, boundary)], {}, snapshot_end=boundary)
        early = {r.kind: r for r in session.exec(month)}
        assert early["file"].successful == 1
        assert early["employee"].rated_negative == 0
