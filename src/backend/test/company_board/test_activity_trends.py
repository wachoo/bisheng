import unittest
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy import create_engine
from sqlmodel import Session

from bisheng.company_board.domain.models.feedback import BoardRating
from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.company_board.domain.repositories import activity_trends as activity_repository
from bisheng.company_board.domain.repositories.activity_trends import trend_query
from bisheng.company_board.domain.services import activity_trends
from bisheng.company_board.domain.services.activity_trends import report_periods


class ActivityTrendsTest(unittest.TestCase):
    def test_employee_distribution_scopes_across_beijing_months_and_years(self):
        engine = create_engine("sqlite://")
        BoardRuntimeEvent.__table__.create(engine)
        BoardRating.__table__.create(engine)
        now = datetime(2026, 2, 8, 10)

        def run(message, occurred_at, *, status="success", kind="employee", tenant=1):
            return BoardRuntimeEvent(
                id=str(message),
                run_id=str(message),
                asset_id="employee",
                tenant_id=tenant,
                user_id=5,
                kind=kind,
                status=status,
                occurred_at=occurred_at,
                terminal_message_id=message,
            )

        with Session(engine) as session:
            missing_reply = run(8, datetime(2026, 2, 1))
            missing_reply.terminal_message_id = None
            session.add_all(
                [
                    run(1, datetime(2025, 12, 31, 15, 59)),
                    run(2, datetime(2025, 12, 31, 16)),
                    run(3, datetime(2026, 1, 31, 16)),
                    run(4, datetime(2026, 2, 1), status="failed"),
                    run(5, datetime(2026, 2, 1), tenant=2),
                    run(6, datetime(2026, 2, 1), kind="tool"),
                    run(7, now),
                    missing_reply,
                    BoardRating(tenant_id=1, user_id=5, message_id=2, rating=1, rated_at=datetime(2026, 1, 6)),
                    BoardRating(tenant_id=1, user_id=5, message_id=2, rating=2, rated_at=datetime(2026, 2, 2)),
                ]
            )
            session.commit()

            def counts(scope):
                start, end = activity_trends.employee_usage_period(scope, now)
                result = session.exec(activity_repository.employee_usage_query(1, start, end)).one()
                return result.successful, result.eligible_replies, result.rated_positive, result.rated_negative

            self.assertIsNone(activity_trends.employee_usage_period("all", now)[0])
            self.assertEqual(counts("all"), (4, 3, 0, 1))
            self.assertEqual(counts("year"), (3, 2, 0, 1))
            self.assertEqual(counts("2026-01"), (1, 1, 1, 0))
            self.assertEqual(counts("2026-02"), (2, 1, 0, 0))

    def test_windows_use_beijing_dates_and_historical_cutoff(self):
        now = datetime(2026, 3, 8, 10)
        periods = {key: (start, end) for key, start, end in report_periods(2026, 2, now)}
        self.assertEqual(periods[1], (datetime(2025, 12, 31, 16), datetime(2026, 1, 31, 16)))
        self.assertEqual(periods[0], (periods[1][0], periods[2][1]))
        self.assertEqual(periods[-1], (datetime(2025, 11, 30, 16), datetime(2026, 2, 28, 16)))
        self.assertEqual(report_periods(2026, 3, now)[2][2], now)

    def test_excludes_cross_tenant_rows_and_uses_period_end_for_feedback_and_version_members(self):
        engine = create_engine("sqlite://")
        BoardRuntimeEvent.__table__.create(engine)
        BoardRating.__table__.create(engine)
        start = datetime(2026, 1, 31, 20)
        after = datetime(2026, 2, 12)
        periods = [(1, start, datetime(2026, 2, 3)), (0, start, datetime(2026, 3, 1))]

        def fact(ident, kind, status="success", **kwargs):
            return BoardRuntimeEvent(
                id=ident,
                run_id=kwargs.pop("run_id", "root"),
                user_id=5,
                department_id=kwargs.pop("department_id", 8),
                asset_id="helper",
                tenant_id=kwargs.pop("tenant_id", 1),
                kind=kind,
                status=status,
                occurred_at=kwargs.pop("occurred_at", start),
                **kwargs,
            )

        with Session(engine) as session:
            session.add_all(
                [
                    fact("e1", "employee", terminal_message_id=10, active_seconds=2.0),
                    fact("e2", "employee", "failed", run_id="other", department_id=9, active_seconds=3.0),
                    fact("e3", "employee", "failed", run_id="private", tenant_id=2, active_seconds=700),
                    fact("outsider", "tool", department_id=91),
                    fact("f", "file", output_category="image"),
                    fact("f2", "file", output_category="image", occurred_at=datetime(2026, 2, 2)),
                    fact("v", "version", output_category="page", occurred_at=after),
                    fact("member", "version_member", member_file_id="f", member_version_id="v", occurred_at=after),
                    fact("member2", "version_member", member_file_id="f2", member_version_id="v", occurred_at=after),
                    fact("model", "model", "metered", input_tokens=15, output_tokens=8),
                    fact("incomplete", "model", "metered", input_tokens=900),
                    BoardRating(tenant_id=1, user_id=5, message_id=10, rated_at=start, rating=2),
                    BoardRating(tenant_id=1, user_id=5, message_id=10, rated_at=after, rating=1),
                ]
            )
            session.commit()
            query, _ = trend_query(1, periods, {8: 7, 9: 7})
            rows = {(r.period, r.kind): r for r in session.exec(query)}
        early, year = rows[1, "employee"], rows[0, "employee"]
        self.assertEqual(early.department_id, 7)
        self.assertIsNone(rows[1, "tool"].department_id)
        self.assertEqual(rows[1, "tool"].successful, 1)
        self.assertEqual(
            (early.successful, early.failed, early.timed, early.active_seconds, early.rounds), (1, 1, 2, 5, 1)
        )
        self.assertEqual((early.linked, early.negative, year.negative), (1, 1, 0))
        self.assertEqual((rows[1, "file"].successful, rows[1, "file"].output_category), (2, "image"))
        self.assertNotIn((0, "file"), rows)
        self.assertEqual(rows[0, "version"].output_category, "page")
        self.assertEqual(rows[0, "model"].tokens, 23)

    def test_attributes_latest_reply_vote_once_per_asset_without_changing_usage(self):
        engine = create_engine("sqlite://")
        BoardRuntimeEvent.__table__.create(engine)
        BoardRating.__table__.create(engine)
        start = datetime(2026, 11, 1)
        change = datetime(2026, 11, 15)
        periods = [(1, start, change), (0, start, datetime(2026, 12, 1))]

        def fact(ident, run, kind, asset, status="success", message=None, tenant=1):
            return BoardRuntimeEvent(
                id=ident,
                run_id=run,
                kind=kind,
                asset_id=asset,
                status=status,
                user_id=5,
                department_id=8,
                tenant_id=tenant,
                occurred_at=start,
                terminal_message_id=message,
            )

        with Session(engine) as session:
            session.add_all(
                [
                    fact("r1", "r1", "employee", "assistant", message=10),
                    fact("r2", "r2", "employee", "assistant", message=11),
                    fact("r3", "r3", "employee", "assistant", message=12),
                    fact("missing", "missing", "employee", "assistant"),
                    fact("failed", "failed", "employee", "assistant", status="failed", message=14),
                    fact("invalid", "r3", "employee", "assistant", message=13),
                    fact("k1", "r1", "knowledge", "library"),
                    fact("k2", "r1", "knowledge", "library"),
                    fact("k3", "r2", "knowledge", "library"),
                    fact("k4", "r3", "knowledge", "library"),
                    fact("k5", "r1", "knowledge", "other"),
                    fact("k6", "invalid", "knowledge", "invalid-root"),
                    fact("k7", "failed", "knowledge", "library"),
                    fact("k8", "missing", "knowledge", "library"),
                    fact("t1", "r1", "tool", "tool", "failed"),
                    fact("t2", "r2", "tool", "tool"),
                    fact("s1", "r1", "skill", "skill", "entered"),
                    fact("private", "r1", "skill", "skill", "entered", tenant=2),
                    BoardRating(tenant_id=1, user_id=5, message_id=10, rating=1, rated_at=start),
                    BoardRating(tenant_id=1, user_id=5, message_id=11, rating=2, rated_at=start),
                    BoardRating(tenant_id=1, user_id=5, message_id=10, rating=0, rated_at=change),
                    BoardRating(tenant_id=2, user_id=5, message_id=12, rating=1, rated_at=start),
                    BoardRating(tenant_id=1, user_id=6, message_id=12, rating=1, rated_at=start),
                    BoardRating(tenant_id=1, user_id=5, message_id=13, rating=2, rated_at=start),
                    BoardRating(tenant_id=1, user_id=5, message_id=14, rating=2, rated_at=start),
                ]
            )
            session.commit()
            query, _ = trend_query(1, periods, {8: 7})
            rows = {(r.period, r.kind, r.asset_id): r for r in session.exec(query)}

        def votes(period, kind, asset):
            row = rows[period, kind, asset]
            return row.eligible_replies, row.rated_positive, row.rated_negative

        self.assertEqual(rows[1, "knowledge", "library"].successful, 6)
        self.assertEqual(votes(1, "knowledge", "library"), (3, 1, 1))
        self.assertEqual(votes(0, "knowledge", "library"), (3, 0, 1))
        self.assertEqual(votes(1, "knowledge", "other"), (1, 1, 0))
        self.assertEqual(votes(1, "knowledge", "invalid-root"), (0, 0, 0))
        self.assertEqual(votes(1, "skill", "skill"), (1, 1, 0))
        self.assertEqual(votes(1, "tool", "tool"), (1, 0, 1))
        self.assertEqual(votes(1, "employee", "assistant"), (4, 1, 2))
        self.assertEqual(votes(0, "employee", "assistant"), (4, 0, 2))


class TrendResponseTest(unittest.IsolatedAsyncioTestCase):
    async def test_mysql_decimal_totals_have_numeric_api_types(self):
        counts = {
            "successful": 3,
            "failed": 1,
            "cancelled": 0,
            "entered": 0,
            "timed": 4,
            "linked": 3,
            "rounds": 4,
            "negative": 1,
            "eligible_replies": 3,
            "rated_positive": 2,
            "rated_negative": 1,
        }
        row = {key: Decimal(value) for key, value in counts.items()}
        row.update(
            period=0, kind="employee", asset_id="42", active_seconds=Decimal("2.5"), output_category=None, tokens=None
        )
        workflow_output = {**row, "kind": "file", "output_source": "workflow"}
        catalog = [{"id": "assistant:42"}, {"id": "flow:42"}]
        with (
            patch("bisheng.company_board.domain.services.boards.require_access", new_callable=AsyncMock),
            patch.object(activity_trends, "load_catalog", new_callable=AsyncMock, return_value=([], catalog)),
            patch.object(activity_trends, "grouped_trends", new_callable=AsyncMock, return_value=([row, workflow_output], None)),
        ):
            trends = await activity_trends.read_trends(SimpleNamespace(tenant_id=1), "lead", 2026, 11)
        output, delivery = trends["year"]["rows"]
        self.assertEqual(output["asset_id"], "assistant:42")
        self.assertEqual(delivery["asset_id"], "flow:42")
        self.assertNotIn("output_source", delivery)
        for key, value in counts.items():
            self.assertIs(type(output[key]), int, key)
            self.assertEqual(output[key], value)
        self.assertEqual(output["active_seconds"], 2.5)
        self.assertIsNone(output["tokens"])
