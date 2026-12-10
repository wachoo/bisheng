import unittest
from contextlib import asynccontextmanager
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.company_board.domain.repositories import monitoring as repo
from bisheng.company_board.domain.repositories import subjects
from bisheng.company_board.domain.repositories.planning_departments import BoardDepartments
from bisheng.company_board.domain.services import monitoring
from bisheng.company_board.domain.services.monitoring import add_terminal_stats, monthly_scope
from bisheng.company_board.domain.services.runtime import summarize
from bisheng.core.context.tenant import current_tenant_id


class MonitoringTest(unittest.IsolatedAsyncioTestCase):
    def test_external_apps_remain_in_catalog_without_terminal_observation(self):
        now = datetime(2026, 12, 8)
        assets = [
            {"id": "assistant:native"},
            {"id": "assistant:unknown"},
            {"id": "app:dify", "execution_observation": "external"},
        ]
        daily = add_terminal_stats(
            assets,
            [("employee", "native"), ("app", "dify")],
            [("employee", "native", "success", 8, 1, now), ("app", "dify", "success", 8, 9, now)],
        )
        self.assertEqual(len(assets), 3)
        self.assertEqual([row["monitored"] for row in assets], [True, False, False])
        self.assertEqual(daily, [{"day": 8, "success": 1, "failed": 0}])

    async def test_department_run_list_and_usage_match_and_keep_unassigned_in_company_total(self):
        engine = create_async_engine("sqlite+aiosqlite://")
        self.addAsyncCleanup(engine.dispose)
        departments = BoardDepartments([], {15: 15, 16: 15, 17: 15, 18: 18})
        start, end = datetime(2026, 1, 1), datetime(2026, 1, 2)
        raw_ids = [15, 16, 17, 18, 1, 2, None]
        async with engine.begin() as conn:
            await conn.run_sync(BoardRuntimeEvent.__table__.create)

        @asynccontextmanager
        async def session():
            async with AsyncSession(engine, expire_on_commit=False) as db:
                yield db

        async with session() as db:
            for index, raw_id in enumerate(raw_ids):
                db.add(BoardRuntimeEvent(id=str(index), run_id=str(index), user_id=2, tenant_id=1,
                                         kind="employee", asset_id="app", status="success", department_id=raw_id,
                                         occurred_at=start))
            await db.commit()
        counts = [("employee", "app", "success", raw, 1, 0, None) for raw in raw_ids]
        summary = summarize(counts, [], departments)
        self.assertEqual(summary["successful_tasks"], 7)
        self.assertEqual(summary["department_usage"], [
            {"department_id": 15, "count": 3}, {"department_id": 18, "count": 1},
        ])
        with patch.object(subjects, "get_async_db_session", session), patch.object(
            subjects, "load_board_departments", AsyncMock(return_value=departments)
        ):
            for selected, expected in [("15", 3), ("18", 1), ("16", 0), ("2", 0), ("unassigned", 0), ("", 7)]:
                activity = await subjects.asset_activity(1, "assistant:app", start, end, selected, True, "", "", 1)
                self.assertEqual(activity["total"], expected, selected)
                self.assertEqual(activity["series"][0]["success"], expected, selected)
                self.assertEqual(len(activity["rows"]), expected, selected)
        with patch.object(repo, "get_async_db_session", session), patch.object(
            monitoring, "load_board_departments", AsyncMock(return_value=departments)
        ), patch.object(monitoring, "require_access", AsyncMock(return_value={"resolve": False, "manage": True})):
            viewer = SimpleNamespace(tenant_id=1, user_id=99)
            for run_id, expected in [("1", 15), ("3", 18), ("4", None)]:
                receipt = await monitoring.read_run(viewer, run_id, 2026, 1)
                self.assertEqual(receipt["department_id"], expected)

    def test_reuse_and_release_deduplicate_and_honor_end_date(self):
        assets = [{"id": "tool:1", "kind": "tool", "name": "A"}]
        records = [
            {"kind": "topic", "id": "t", "name": "T"},
            {"kind": "scene", "id": "s", "parent_id": "t", "name": "S"},
            {"kind": "scene", "id": "s2", "parent_id": "t", "name": "S2"},
            {"kind": "release", "asset_key": "tool:1", "parent_id": "s", "effective_date": date(2025, 1, 1)},
        ]
        links = [
            {"date": date(2026, 1, 1), "parent_id": i, "fields": {"end": "2026-01-20", "asset": "tool:1"}}
            for i in ["s", "s2"]
        ]

        def scope(cutoff, scene, managed=None):
            return monthly_scope(assets, records, {"tool:1": 17}, cutoff, "t", scene, "17", "tool", links, managed)[0]

        self.assertEqual(scope(date(2026, 1, 20), "")[0]["scene_ids"], ["s", "s2"])
        self.assertEqual(scope(date(2026, 1, 21), "s2"), [])
        self.assertEqual(len(scope(date(2026, 1, 1), "s")), 1)
        reassigned = {"s": [], "s2": ["tool:1"]}
        self.assertEqual(scope(date(2026, 1, 20), "s", reassigned), [])
        self.assertEqual(scope(date(2026, 1, 21), "s2", reassigned)[0]["scene_ids"], ["s2"])

    async def test_beijing_days_status_coverage_and_tenant(self):
        engine = create_async_engine("sqlite+aiosqlite://")
        self.addAsyncCleanup(engine.dispose)
        token = current_tenant_id.set(1)
        self.addCleanup(current_tenant_id.reset, token)
        async with engine.begin() as conn:
            await conn.run_sync(BoardRuntimeEvent.__table__.create)

        @asynccontextmanager
        async def session():
            async with AsyncSession(engine, expire_on_commit=False) as db:
                yield db

        async with session() as db:
            for i, (asset, status, moment) in enumerate(
                [
                    ("1", "success", datetime(2025, 12, 31, 16)),
                    ("1", "failed", datetime(2026, 1, 1, 16)),
                    ("2", "success", datetime(2025, 12, 30)),
                    ("3", "entered", datetime(2026, 1, 1)),
                    ("4", "cancelled", datetime(2026, 1, 1)),
                    ("5", "success", datetime(2026, 1, 31, 16)),
                ]
            ):
                db.add(
                    BoardRuntimeEvent(
                        id=str(i),
                        run_id=str(i),
                        user_id=2,
                        tenant_id=1,
                        kind="tool",
                        asset_id=asset,
                        status=status,
                        occurred_at=moment,
                    )
                )
            await db.commit()
        with patch.object(repo, "get_async_db_session", session):
            known, series = await repo.monthly_terminals(1, datetime(2025, 12, 31, 16), datetime(2026, 1, 31, 16))
            assets = [{"id": f"tool:{n}"} for n in range(1, 6)]
            daily = add_terminal_stats(assets, known, series)
            self.assertEqual(daily, [{"day": 1, "success": 1, "failed": 0}, {"day": 2, "success": 0, "failed": 1}])
            self.assertEqual([a["monitored"] for a in assets], [True, True, False, True, False])
            self.assertEqual((assets[0]["success"], assets[0]["failed"]), (1, 1))
            self.assertEqual(await repo.monthly_terminals(2, datetime(2025, 12, 31), datetime(2026, 1, 31)), ([], []))

    async def test_other_users_excerpts_are_never_fetched(self):
        with patch.object(repo, "get_async_db_session", side_effect=AssertionError("queried private messages")):
            self.assertEqual(await repo.own_excerpts(1, 2, SimpleNamespace(user_id=3)), (None, None))
        self.assertEqual(repo.visible_text('{"content":"public","reasoning_content":"internal"}', True), "public")
        self.assertIsNone(repo.visible_text('{"reasoning_content":"internal"}', True))
