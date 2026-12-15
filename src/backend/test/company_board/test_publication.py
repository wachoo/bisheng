import unittest
from contextlib import asynccontextmanager
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from sqlalchemy import event, insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import Session
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.company_board.domain.models.feedback import BoardRating
from bisheng.company_board.domain.models.ledger import BoardLedger
from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.company_board.domain.models.supplement import BoardSupplement
from bisheng.company_board.domain.repositories import ledger
from bisheng.company_board.domain.repositories import publication as pub
from bisheng.company_board.domain.repositories.catalog import load_catalog
from bisheng.company_board.domain.services import boards, planning
from bisheng.company_board.domain.services.drilldown_range import resolve_drilldown_window
from bisheng.company_board.domain.services.publication_report import employee_construction, publication_report
from bisheng.database.models.app import App, AppDao
from bisheng.database.models.assistant import Assistant, AssistantStatus
from bisheng.database.models.audit_log import AuditLog
from bisheng.database.models.department import Department, UserDepartment
from bisheng.database.models.flow import Flow, FlowStatus, FlowType
from bisheng.knowledge.domain.models.department_knowledge_space import DepartmentKnowledgeSpace
from bisheng.knowledge.domain.models.knowledge import (
    AuthTypeEnum,
    Knowledge,
    KnowledgeDao,
    KnowledgeState,
    KnowledgeTypeEnum,
)
from bisheng.linsight.domain.models.linsight_skill import LinsightSkill, LinsightSkillDao
from bisheng.tool.domain.models.gpts_tools import GptsTools, GptsToolsDao, GptsToolsType, GptsToolsTypeRead


class PublicationTest(unittest.IsolatedAsyncioTestCase):
    day = date(2026, 9, 20)

    async def asyncSetUp(self):
        self.engine = create_async_engine("sqlite+aiosqlite://")
        async with self.engine.begin() as conn:
            for model in (
                BoardLedger,
                BoardRating,
                DepartmentKnowledgeSpace,
                BoardRuntimeEvent,
                BoardSupplement,
                Department,
                UserDepartment,
                Assistant,
                Flow,
                Knowledge,
                GptsTools,
                GptsToolsType,
                LinsightSkill,
                App,
                AuditLog,
            ):
                await conn.run_sync(model.__table__.create)

        @asynccontextmanager
        async def session():
            async with AsyncSession(self.engine, expire_on_commit=False) as db:
                yield db

        self.session = session
        self.enterContext(patch.object(ledger, "get_async_db_session", session))
        self.enterContext(patch.object(pub, "shanghai_today", return_value=self.day))
        self.enterContext(patch("bisheng.knowledge.domain.models.knowledge.get_async_db_session", session))
        self.enterContext(patch("bisheng.linsight.domain.models.linsight_skill.get_async_db_session", session))
        listeners = [
            (Session, "do_orm_execute", pub.after_catalog_update),
            (AuditLog, "after_insert", pub.legacy_audit_inserted),
        ]
        for model in pub._STATUS_FIELDS:
            listeners.extend([(model, "after_insert", pub.inserted), (model, "after_update", pub.changed)])
        for args in listeners:
            if not event.contains(*args):
                self.addCleanup(lambda args=args: event.remove(*args) if event.contains(*args) else None)

    async def asyncTearDown(self):
        await self.engine.dispose()

    async def test_catalog_displays_mcp_title_without_changing_operation_identity(self):
        pub.install_publication_tracking()
        async with self.session() as db:
            db.add(GptsToolsType(id=7, name="询价服务", tenant_id=1))
            for ident, kind, extra in [
                (1, 2, '{"title":"物资询价","annotations":{"title":"旧标题"}}'),
                (2, 2, '{"annotations":{"title":"批量询价"}}'),
                (3, 2, "legacy"),
                (4, 0, '{"title":"内部配置"}'),
                (5, 1, "{}"),
            ]:
                db.add(
                    GptsTools(
                        id=ident,
                        type=7,
                        tenant_id=1,
                        is_preset=kind,
                        name=f"quote_{ident}",
                        tool_key=f"key_{ident}",
                        extra=extra,
                    )
                )
            await db.commit()
        with patch("bisheng.company_board.domain.repositories.catalog.get_async_db_session", self.session):
            _, assets = await load_catalog(1)
        self.assertEqual(
            {row["id"]: row["name"] for row in assets},
            {
                "tool:1": "物资询价",
                "tool:2": "批量询价",
                "tool:3": "quote_3",
                "tool:4": "quote_4",
                "tool:5": "quote_5",
            },
        )
        self.assertTrue(all(row["context_key"] == "toolset:7" for row in assets))
        from bisheng.company_board.domain.services.asset_context import attach_asset_topics

        rows = []
        with patch("bisheng.company_board.domain.repositories.asset_context.get_async_db_session", self.session):
            await attach_asset_topics(1, self.day.year, self.day, assets, rows)
        default = next(r["id"] for r in rows if r["name"] == "AI先锋行动")
        self.assertEqual(next(a["topic_id"] for a in assets if a["id"] == "tool:5"), default)

    async def releases(self, tenant=1):
        async with self.session() as db:
            return list(
                (
                    await db.exec(
                        select(BoardLedger)
                        .where(
                            BoardLedger.tenant_id == tenant,
                            BoardLedger.kind == "release",
                        )
                        .order_by(BoardLedger.id, BoardLedger.revision)
                    )
                ).all()
            )

    async def test_department_space_ownership_precedes_creator_and_release_owner(self):
        for module in ("catalog", "asset_context"):
            self.enterContext(
                patch(f"bisheng.company_board.domain.repositories.{module}.get_async_db_session", self.session)
            )
        self.enterContext(
            patch("bisheng.company_board.domain.services.asset_context.get_async_db_session", self.session)
        )
        async with self.session() as db:
            db.add_all(
                [
                    Department(id=1, tenant_id=1, dept_id="c", name="葛洲坝供应链公司"),
                    Department(id=2, tenant_id=1, dept_id="hr", name="人资部", parent_id=1),
                    Department(id=3, tenant_id=1, dept_id="it", name="信息部", parent_id=1),
                    Department(id=4, tenant_id=1, dept_id="staff", name="人事组", parent_id=2),
                    Department(id=5, tenant_id=1, dept_id="outside", name="其他单位"),
                    Department(id=6, tenant_id=2, dept_id="foreign", name="其他租户"),
                    Knowledge(
                        id=107,
                        name="本租户自建空间",
                        type=KnowledgeTypeEnum.SPACE.value,
                        tenant_id=1,
                        user_id=7,
                        create_time=datetime(2025, 6, 1),
                    ),
                    DepartmentKnowledgeSpace(space_id=107, department_id=6, created_by=7, tenant_id=2),
                    UserDepartment(id=1, user_id=7, department_id=3),
                ]
            )
            for ident, owner in ((102, 4), (105, 5)):
                db.add(
                    Knowledge(
                        id=ident,
                        name=f"空间{ident}",
                        type=KnowledgeTypeEnum.SPACE.value,
                        tenant_id=1,
                        user_id=7,
                        create_time=datetime(2025, 6, 1),
                    )
                )
                db.add(DepartmentKnowledgeSpace(space_id=ident, department_id=owner, created_by=7, tenant_id=1))
                db.add(
                    BoardLedger(
                        tenant_id=1,
                        id=str(ident),
                        revision=1,
                        kind="release",
                        year=2025,
                        name="首次发布",
                        asset_key=f"knowledge:{ident}",
                        department_id=3,
                        effective_date=date(2025, 7, 1),
                        operator_id=7,
                    )
                )
            await db.commit()
        _, catalog = await load_catalog(1)
        expected = {"knowledge:102": 2, "knowledge:105": None, "knowledge:107": 3}
        self.assertEqual({a["id"]: a["department_id"] for a in catalog}, expected)
        facts = await ledger.resolve_asset_first_publish(1, catalog=catalog)
        self.assertEqual(facts, {key: (dept, date(2025, 6, 1)) for key, dept in expected.items()})
        self.assertEqual(await ledger.release_departments(1, self.day), {"knowledge:102": 2, "knowledge:107": 3})
        window = resolve_drilldown_window("all", datetime(2026, 12, 8, tzinfo=ZoneInfo("Asia/Shanghai")))
        _, assets, rows, _ = await publication_report(1, 2026, window.cutoff, window=window)
        self.assertEqual({a["id"]: a["department_id"] for a in assets}, expected)
        self.assertEqual({r["asset_key"]: r["department_id"] for r in rows if r["kind"] == "release"}, expected)

    async def test_department_override_preserves_release_date_and_filters_employee_page(self):
        for module in ("catalog", "employee_construction", "asset_context"):
            self.enterContext(
                patch(f"bisheng.company_board.domain.repositories.{module}.get_async_db_session", self.session)
            )
        self.enterContext(
            patch("bisheng.company_board.domain.services.asset_context.get_async_db_session", self.session)
        )
        first_day = date(2026, 8, 20)
        async with self.session() as db:
            db.add_all(
                [
                    Department(id=1, tenant_id=1, dept_id="c", name="葛洲坝供应链公司"),
                    Department(id=2, tenant_id=1, dept_id="hr", name="人资部", parent_id=1),
                    Department(id=3, tenant_id=1, dept_id="it", name="信息部", parent_id=1),
                    Department(id=4, tenant_id=1, dept_id="it-sub", name="系统运维", parent_id=3),
                    Assistant(
                        id="department-override",
                        name="审核助手",
                        tenant_id=1,
                        user_id=7,
                        status=AssistantStatus.ONLINE.value,
                        create_time=datetime(2026, 8, 1),
                    ),
                    BoardLedger(
                        tenant_id=1,
                        id="historical-release",
                        revision=1,
                        kind="release",
                        year=2026,
                        name="首次发布",
                        asset_key="assistant:department-override",
                        department_id=2,
                        effective_date=first_day,
                        operator_id=7,
                    ),
                    BoardSupplement(
                        tenant_id=1,
                        id="override-release-department",
                        revision=1,
                        kind="asset-department",
                        year=2026,
                        parent_id="assistant:department-override",
                        business_date=self.day,
                        name="4",
                        payload="{}",
                        operator_id=7,
                        recorded_at=datetime(2026, 9, 20),
                    ),
                    Knowledge(
                        id=108,
                        name="部门知识空间",
                        tenant_id=1,
                        user_id=7,
                        type=KnowledgeTypeEnum.SPACE.value,
                        create_time=datetime(2026, 9, 1),
                    ),
                    DepartmentKnowledgeSpace(tenant_id=1, space_id=108, department_id=2, created_by=7),
                    BoardSupplement(
                        tenant_id=1,
                        id="override-space-department",
                        revision=1,
                        kind="asset-department",
                        year=2026,
                        parent_id="knowledge:108",
                        business_date=self.day,
                        name="4",
                        payload="{}",
                        operator_id=7,
                        recorded_at=datetime(2026, 9, 20),
                    ),
                ]
            )
            await db.commit()
        window = resolve_drilldown_window("all", datetime(2026, 12, 8, tzinfo=ZoneInfo("Asia/Shanghai")))
        facts = await ledger.resolve_asset_first_publish(1)
        self.assertEqual(facts["assistant:department-override"], (3, first_day))
        self.assertEqual(facts["knowledge:108"], (3, date(2026, 9, 1)))
        _, assets, _, _ = await publication_report(1, 2026, window.cutoff, window=window)
        self.assertEqual(next(asset for asset in assets if asset["id"] == "knowledge:108")["department_id"], 3)
        async with self.session() as db:
            original = (
                await db.exec(
                    select(DepartmentKnowledgeSpace).where(
                        DepartmentKnowledgeSpace.tenant_id == 1, DepartmentKnowledgeSpace.space_id == 108
                    )
                )
            ).one()
            self.assertEqual(original.department_id, 2)
        leaves = await employee_construction(1, window, "2", "", 1, 20)
        moved = await employee_construction(1, window, "3", "", 1, 20)
        self.assertEqual(leaves["total"], 0)
        self.assertEqual(moved["total"], 1)
        self.assertEqual(moved["data"][0]["effective_date"], first_day)
        self.assertEqual(moved["data"][0]["department_id"], 3)

    async def test_construction_cutoff_uses_first_publication_before_filtering_and_paging(self):
        now = datetime(2026, 12, 8, 12, tzinfo=ZoneInfo("Asia/Shanghai"))
        for module in (
            "catalog",
            "asset_context",
            "runtime",
            "scene_usage",
            "feedback",
            "scene_links",
            "planning",
            "supplement",
            "planning_departments",
            "employee_construction",
        ):
            self.enterContext(
                patch(f"bisheng.company_board.domain.repositories.{module}.get_async_db_session", self.session)
            )
        async with self.session() as db:
            db.add_all(
                [
                    Department(id=1, tenant_id=1, dept_id="root", name="葛洲坝供应链公司"),
                    BoardLedger(
                        tenant_id=1,
                        id="goal-25",
                        revision=1,
                        year=2025,
                        kind="goal",
                        indicator="employee",
                        name="员工",
                        effective_date=date(2025, 1, 1),
                        target=10,
                        operator_id=7,
                    ),
                    BoardLedger(
                        tenant_id=1,
                        id="goal-26",
                        revision=1,
                        year=2026,
                        kind="goal",
                        indicator="employee",
                        name="员工",
                        effective_date=date(2026, 1, 1),
                        target=20,
                        operator_id=7,
                    ),
                    BoardLedger(
                        tenant_id=1,
                        id="goal-26",
                        revision=2,
                        year=2026,
                        kind="goal",
                        indicator="employee",
                        name="员工",
                        effective_date=date(2026, 12, 1),
                        target=25,
                        operator_id=7,
                    ),
                    Department(id=2, tenant_id=1, dept_id="purchase", name="采购", parent_id=1),
                    Department(id=3, tenant_id=1, dept_id="group", name="组", parent_id=2),
                    UserDepartment(id=1, department_id=3, user_id=7),
                ]
            )
            for key, created in (
                ("A", "2025-02-02"),
                ("B", "2026-11-01"),
                ("C", "2026-11-03"),
                ("D", "2026-12-03"),
                ("E", "2026-12-01"),
                ("F", "2026-11-01"),
            ):
                db.add(
                    Assistant(
                        id=key,
                        name=f"员工{key}",
                        user_id=7,
                        tenant_id=1,
                        create_time=datetime.fromisoformat(created),
                        status=(AssistantStatus.OFFLINE if key == "E" else AssistantStatus.ONLINE).value,
                    )
                )
            for key, day in (("A", date(2025, 3, 1)), ("B", date(2026, 11, 15)), ("C", date(2026, 12, 3))):
                db.add(
                    BoardLedger(
                        tenant_id=1,
                        id=key,
                        revision=1,
                        year=day.year,
                        kind="release",
                        name=key,
                        asset_key=f"assistant:{key}",
                        effective_date=day,
                        operator_id=7,
                    )
                )
            db.add(
                BoardSupplement(
                    tenant_id=1,
                    id="watch-f",
                    revision=1,
                    kind="publication-watch",
                    year=2026,
                    parent_id="assistant:F",
                    name="F",
                    business_date=date(2026, 12, 5),
                    recorded_at=now.replace(tzinfo=None),
                    operator_id=7,
                    payload="{}",
                )
            )
            db.add(Assistant(id="other", name="其他租户", tenant_id=2, status=AssistantStatus.ONLINE.value))
            db.add(
                Assistant(
                    id="later",
                    name="尚未到查询时刻",
                    tenant_id=1,
                    status=AssistantStatus.ONLINE.value,
                    create_time=datetime(2026, 12, 8, 12, 1),
                )
            )
            for hour in (11, 12):
                db.add(
                    Knowledge(
                        id=hour,
                        name=f"知识库{hour}",
                        tenant_id=1,
                        user_id=7,
                        type=KnowledgeTypeEnum.NORMAL.value,
                        create_time=datetime(2026, 12, 8, hour),
                    )
                )
            await db.commit()

        async def page(value, department=None, search="", page=1, page_size=20):
            window = resolve_drilldown_window(value, now)
            return await employee_construction(1, window, department, search, page, page_size)

        for value, expected in (("all", "FDCBA"), ("year", "FDCB"), ("month:2026-11", "B"), ("month:2026-12", "FDC")):
            result = await page(value)
            self.assertEqual({r["asset_key"][-1] for r in result["data"]}, set(expected))
            self.assertEqual(result["total"], len(expected))
            self.assertTrue(all(r["department_id"] == 2 for r in result["data"]))
        window = resolve_drilldown_window("month:2026-11", now)
        _, catalog, rows, _ = await publication_report(1, 2026, window.cutoff, window=window)
        self.assertEqual({r["id"][-1] for r in catalog}, {"A", "B"})
        self.assertEqual([r["asset_key"] for r in rows if r["kind"] == "release"], ["assistant:B"])
        self.assertEqual((await page("all", "2", "员工D"))["total"], 1)
        self.assertEqual((await page("all", search="采购"))["total"], 5)
        self.assertEqual((await page("all", search="先锋"))["total"], 5)
        self.assertEqual((await page("all", department="unassigned"))["total"], 0)
        combined = []
        for p in range(1, 4):
            part = await page("all", page=p, page_size=2)
            self.assertEqual(part["total"], 5)
            combined.extend(r["asset_key"] for r in part["data"])
        self.assertEqual(combined, ["assistant:F", "assistant:C", "assistant:D", "assistant:B", "assistant:A"])

        from fastapi import FastAPI
        from httpx import ASGITransport, AsyncClient

        from bisheng.common.dependencies.user_deps import UserPayload
        from bisheng.company_board.api.router import router

        app = FastAPI()
        app.include_router(router, prefix="/api/v1")
        app.dependency_overrides[UserPayload.get_login_user] = lambda: SimpleNamespace(
            tenant_id=1, user_id=7, is_global_super=False, is_admin=lambda: True
        )
        self.enterContext(
            patch(
                "bisheng.company_board.api.drilldown_range.resolve_drilldown_window",
                side_effect=lambda value: resolve_drilldown_window(value, now),
            )
        )
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://board-test") as client:
            url = "/api/v1/company-boards/employee-construction"
            response = await client.get(url, params={"detail_range": "month:2026-12", "page": 2, "page_size": 2})
            self.assertEqual(response.status_code, 200, response.text)
            data = response.json()["data"]
            self.assertEqual((data["total"], [r["asset_key"] for r in data["data"]]), (3, ["assistant:D"]))
            self.enterContext(
                patch("bisheng.company_board.domain.services.knowledge_progress.get_async_db_session", self.session)
            )
            for value, target, completed in (("all", 35, 5), ("month:2026-11", 20, 1), ("month:2026-12", 25, 3)):
                report = await client.get(
                    "/api/v1/company-boards/overview", params={"board": "lead", "detail_range": value}
                )
                self.assertEqual(report.status_code, 200, report.text)
                strategy = report.json()["data"]["strategy"]
                self.assertEqual((strategy["employee_target"], strategy["employee_built"]), (target, completed))
                self.assertEqual(strategy["knowledge_verified"], 0 if value == "month:2026-11" else 1)
                if value == "all":
                    self.assertEqual(
                        [(r["year"], r["employee_target"]) for r in strategy["plans"]], [(2025, 10), (2026, 25)]
                    )
            self.assertEqual((await client.get(url, params={"page": 0})).status_code, 422)
            self.assertEqual((await client.get(url, params={"detail_range": "invalid"})).status_code, 422)
            with patch(
                "bisheng.company_board.domain.services.boards.board_access", AsyncMock(return_value={"lead": False})
            ):
                self.assertIn((await client.get(url)).status_code, (401, 403))

    def use_employee_report_sessions(self):
        for module in ("catalog", "employee_construction", "asset_context", "planning"):
            self.enterContext(
                patch(f"bisheng.company_board.domain.repositories.{module}.get_async_db_session", self.session)
            )
        services = "bisheng.company_board.domain.services"
        self.enterContext(patch(f"{services}.asset_context.get_async_db_session", self.session))
        self.enterContext(patch.object(planning, "knowledge_progress", AsyncMock(return_value=[])))
        self.enterContext(patch(f"{services}.knowledge_progress.knowledge_progress", AsyncMock(return_value=[])))
        self.enterContext(patch(f"{services}.runtime.read_runtime", AsyncMock(return_value={"usage": []})))
        self.enterContext(patch(f"{services}.boards.satisfaction", AsyncMock(return_value={})))
        self.enterContext(patch(f"{services}.scene_usage.read_scene_report", AsyncMock(return_value=([], [], []))))
        self.enterContext(
            patch(
                "bisheng.company_board.domain.repositories.scene_links.managed_scene_assets", AsyncMock(return_value=[])
            )
        )

    async def test_annual_employee_count_excludes_seven_historical_releases_before_paging(self):
        self.use_employee_report_sessions()
        async with self.session() as db:
            for i in range(31):
                key = f"agent-{i}"
                month = 11 if i < 12 else 12
                day = date(2025, month, 10)
                db.add(
                    Assistant(
                        id=key,
                        name=key,
                        tenant_id=1,
                        user_id=7,
                        status=AssistantStatus.OFFLINE.value if i < 3 else AssistantStatus.ONLINE.value,
                        create_time=datetime(2025, month, 1),
                        is_delete=int(12 <= i < 16),
                    )
                )
                db.add(
                    BoardLedger(
                        id=key,
                        tenant_id=1,
                        revision=1,
                        year=2025,
                        name=key,
                        asset_key=f"assistant:{key}",
                        kind="release",
                        effective_date=day,
                        operator_id=7,
                    )
                )
            await db.commit()
        user = UserPayload(user_id=7, user_role=[], tenant_id=1, is_global_super=True)
        for month, end, expected in [(11, "11-30", 9), (12, "12-31", 24)]:
            report = await boards.overview(user, "lead", 2025, month)
            strategy = report["strategy"]
            window = resolve_drilldown_window(f"dates:2025-01-01..2025-{end}")
            first = await employee_construction(1, window, None, "", 1, 20)
            second = await employee_construction(1, window, None, "", 2, 20)
            self.assertEqual(first["total"], expected)
            self.assertEqual(strategy["employee_built"], first["total"])
            self.assertEqual(len(first["data"]) + len(second["data"]), expected)
            self.assertEqual(sum(strategy["employee_built_months"].values()), expected)
        self.assertEqual(strategy["employee_built_months"], {"2025-11": 9, "2025-12": 15})
        self.assertEqual(len([row for row in report["ledger"] if row["kind"] == "release"]), 31)

    async def test_shared_annual_employee_count_matches_online_construction_detail(self):
        year = 2025
        online, offline = AssistantStatus.ONLINE.value, AssistantStatus.OFFLINE.value
        self.use_employee_report_sessions()
        async with self.session() as db:
            db.add_all(
                [
                    Assistant(
                        id=key,
                        name=key,
                        tenant_id=1,
                        user_id=7,
                        status=status,
                        create_time=created,
                        is_delete=deleted,
                    )
                    for key, status, created, deleted in (
                        ("published", online, datetime(2024, 12, 1), 0),
                        ("fallback", online, datetime(year, 6, 1), 0),
                        ("prior", online, datetime(2024, 11, 1), 0),
                        ("offline", offline, datetime(year, 3, 1), 0),
                        ("deleted", online, datetime(year, 3, 1), 1),
                    )
                ]
            )
            db.add_all(
                [
                    BoardLedger(
                        id=key,
                        tenant_id=1,
                        revision=1,
                        year=year,
                        name=key,
                        asset_key=f"assistant:{key}",
                        kind="release",
                        effective_date=date(year, month, 10),
                        operator_id=7,
                    )
                    for key, month in (("published", 2), ("offline", 3), ("deleted", 3))
                ]
            )
            await db.commit()

        user = UserPayload(user_id=7, user_role=[], tenant_id=1, is_global_super=True)
        window = resolve_drilldown_window("dates:2025-01-01..2025-12-31")
        detail = await employee_construction(1, window, None, "", 1, 10)
        plan = await planning.plan_for(user, year)
        overview = await boards.overview(user, "lead", year, None)

        built = detail["total"]
        strategy = overview["strategy"]
        stock = sum(asset["kind"] == "employee" for asset in overview["assets"])
        self.assertEqual(built, 2)
        self.assertEqual((plan["built"], strategy["employee_built"]), (built, built))
        self.assertEqual(strategy["employee_built_months"], {"2025-02": 1, "2025-06": 1})
        self.assertEqual(stock, 3)
        self.assertLessEqual(built, stock)

        async def stock_before_latest_release(*args, **kwargs):
            departments, assets, rows, years = await publication_report(*args, **kwargs)
            return departments, [asset for asset in assets if asset["id"] != "assistant:fallback"], rows, years

        with patch.object(boards, "publication_report", new=stock_before_latest_release):
            earlier_stock = await boards.overview(user, "lead", year, None)
        self.assertEqual(earlier_stock["strategy"]["employee_built"], 1)
        self.assertEqual(earlier_stock["strategy"]["employee_built_months"], {"2025-02": 1})

    async def test_employee_page_counts_online_matches_and_retains_first_release_history(self):
        now = datetime(2026, 12, 8, 12, tzinfo=ZoneInfo("Asia/Shanghai"))
        self.enterContext(
            patch("bisheng.company_board.domain.repositories.employee_construction.get_async_db_session", self.session)
        )
        async with self.session() as db:
            await db.execute(
                insert(Assistant.__table__),
                [
                    dict(
                        id=f"z{i:03d}",
                        name=f"公开员工{i}",
                        tenant_id=1,
                        user_id=7,
                        status=AssistantStatus.ONLINE.value,
                        create_time=datetime(2026, 11, 1),
                    )
                    for i in range(405)
                ],
            )
            db.add_all(
                [
                    Flow(
                        id="old",
                        tenant_id=1,
                        name="历史工作流",
                        user_id=7,
                        status=FlowStatus.OFFLINE.value,
                        flow_type=FlowType.WORKFLOW.value,
                    ),
                    Assistant(
                        id="deleted",
                        tenant_id=1,
                        name="已删除助手",
                        user_id=7,
                        status=AssistantStatus.OFFLINE.value,
                        is_delete=1,
                    ),
                    BoardLedger(
                        id="topic1", tenant_id=1, revision=1, year=2026, name="材料审核", kind="topic", operator_id=7
                    ),
                    BoardLedger(
                        id="scene1",
                        tenant_id=1,
                        revision=1,
                        year=2026,
                        name="审核",
                        parent_id="topic1",
                        kind="scene",
                        operator_id=7,
                    ),
                    BoardLedger(
                        id="offline",
                        tenant_id=1,
                        revision=1,
                        year=2026,
                        name="历史员工",
                        asset_key="flow:old",
                        kind="release",
                        parent_id="scene1",
                        effective_date=date(2026, 10, 1),
                        operator_id=7,
                    ),
                    BoardLedger(
                        id="deleted",
                        tenant_id=1,
                        revision=1,
                        year=2026,
                        name="已删除助手",
                        asset_key="assistant:deleted",
                        kind="release",
                        parent_id="scene1",
                        effective_date=date(2026, 12, 1),
                        operator_id=7,
                    ),
                    BoardSupplement(
                        id="bound",
                        tenant_id=1,
                        revision=1,
                        year=2026,
                        name="材料审核",
                        kind="asset-binding",
                        parent_id="assistant:z403",
                        business_date=date(2026, 11, 2),
                        recorded_at=datetime(2026, 11, 2),
                        operator_id=7,
                        payload='{"topic":"topic1","topic_name":"原材料审核"}',
                    ),
                    BoardSupplement(
                        id="bound",
                        tenant_id=1,
                        revision=2,
                        year=2026,
                        name="清空",
                        kind="asset-binding",
                        parent_id="assistant:z403",
                        business_date=date(2026, 12, 10),
                        recorded_at=datetime(2026, 12, 10),
                        operator_id=7,
                        payload='{"topic":null}',
                    ),
                ]
            )
            await db.commit()
        window = resolve_drilldown_window("all", now)
        with patch(
            "bisheng.company_board.domain.services.publication_report.publication_report",
            side_effect=AssertionError("employee pages must not materialize the full overview"),
        ):
            last = await employee_construction(1, window, None, "", 21, 20)
            self.assertEqual(
                (last["total"], [r["asset_key"] for r in last["data"]]),
                (405, [f"assistant:z{i:03d}" for i in range(400, 405)]),
            )
            for search, topic in (("审核", None), ("", "topic1")):
                later = await employee_construction(1, window, None, search, 2, 1, topic=topic)
                self.assertEqual((later["total"], later["data"]), (1, []))
                first = await employee_construction(1, window, None, search, 1, 1, topic=topic)
                self.assertEqual(first["data"][0]["asset_key"], "assistant:z403")

        with (
            patch("bisheng.company_board.domain.services.publication_report.query_employee_page", return_value=None),
            patch("bisheng.company_board.domain.repositories.catalog.get_async_db_session", self.session),
            patch("bisheng.company_board.domain.repositories.asset_context.get_async_db_session", self.session),
            patch("bisheng.company_board.domain.services.asset_context.get_async_db_session", self.session),
        ):
            fallback = await employee_construction(1, window, None, "", 21, 20)
            self.assertEqual(fallback, last)

        async with self.session() as db:
            flow = await db.get(Flow, "old")
            flow.status = FlowStatus.ONLINE.value
            await db.commit()
        october = resolve_drilldown_window("month:2026-10", now)
        republished = await employee_construction(1, october, None, "", 1, 20)
        self.assertEqual(republished["total"], 1)
        self.assertEqual(republished["data"][0]["asset_key"], "flow:old")
        self.assertEqual(republished["data"][0]["effective_date"], date(2026, 10, 1))

    async def test_new_assets_fulfil_year_plan_republish_and_rollback(self):
        pub.install_publication_tracking()
        pub.install_publication_tracking()
        async with self.session() as db:
            db.add_all(
                [
                    Department(id=1, tenant_id=1, dept_id="c1", name="葛洲坝供应链公司"),
                    Department(id=2, tenant_id=1, dept_id="d2", name="采购中心", parent_id=1),
                    Department(id=10, tenant_id=1, dept_id="d10", name="原部门", parent_id=2),
                    Department(id=11, tenant_id=1, dept_id="d11", name="外部单位"),
                    Department(id=20, tenant_id=2, dept_id="d20", name="其他租户部门"),
                    UserDepartment(id=1, user_id=7, department_id=20),
                    UserDepartment(id=2, user_id=7, department_id=10),
                    BoardLedger(
                        tenant_id=1,
                        id="plan",
                        revision=1,
                        kind="release",
                        year=2026,
                        parent_id="scene",
                        department_id=11,
                        name="计划助手",
                        asset_key="assistant:a",
                        operator_id=9,
                    ),
                    BoardLedger(
                        tenant_id=1,
                        id="lastyear",
                        revision=1,
                        kind="release",
                        year=2025,
                        name="旧年度计划",
                        asset_key="flow:w",
                        operator_id=9,
                    ),
                    Assistant(id="a", tenant_id=1, name="计划助手", user_id=7),
                    Flow(id="w", tenant_id=1, name="工作流", user_id=7, status=FlowStatus.OFFLINE.value),
                ]
            )
            await db.commit()
            assistant = await db.get(Assistant, "a")
            assistant.status = AssistantStatus.ONLINE.value
            await db.flush()
            await db.rollback()
            self.assertFalse(any(row.effective_date for row in await self.releases()))
            assistant = await db.get(Assistant, "a")
            assistant.status = AssistantStatus.ONLINE.value
            workflow = await db.get(Flow, "w")
            workflow.status = FlowStatus.ONLINE.value
            await db.commit()
            assistant.status = AssistantStatus.OFFLINE.value
            await db.commit()
            with patch.object(pub, "shanghai_today", return_value=date(2027, 3, 1)):
                assistant.status = AssistantStatus.ONLINE.value
                await db.commit()
        actual = {row.asset_key: row for row in await self.releases() if row.effective_date}
        self.assertEqual(len(await self.releases()), 4)
        self.assertEqual(
            (
                actual["assistant:a"].id,
                actual["assistant:a"].revision,
                actual["assistant:a"].parent_id,
                actual["assistant:a"].department_id,
            ),
            ("plan", 2, "scene", 11),
        )
        self.assertEqual((actual["flow:w"].department_id, actual["flow:w"].year), (10, 2026))
        self.assertTrue(all(r.effective_date == self.day for r in actual.values()))
        self.assertEqual(await ledger.release_info(1, date(2025, 12, 31)), {})
        self.assertEqual(
            await ledger.release_info(1, self.day), {"assistant:a": (None, self.day), "flow:w": (2, self.day)}
        )
        rows = await ledger.list_ledger(1, 2026, self.day)
        self.assertEqual({r["asset_key"]: r["department_id"] for r in rows}, {"assistant:a": None, "flow:w": 2})

    @staticmethod
    def application(ident, tenant=1):
        return App(id=ident, slug=ident, name="托管" + ident, owner_user_id=0, tenant_id=tenant, state="draft")

    @staticmethod
    def audit(app_id, when, tenant=1, action="app.release.online"):
        return AuditLog(
            operator_id=0,
            tenant_id=tenant,
            action=action,
            audit_metadata={"app_id": app_id},
            create_time=datetime.fromisoformat(when),
        )

    async def test_legacy_republish_oldest_confirmed_audit_and_unknown(self):
        async with self.session() as db:
            db.add_all(
                [
                    self.application("old"),
                    self.application("unknown"),
                    Assistant(id="legacy", tenant_id=1, name="已上架过", create_time=datetime(2024, 1, 1)),
                    Knowledge(id=401, tenant_id=1, name="存量已发布", state=KnowledgeState.PUBLISHED.value),
                    self.audit("old", "2024-06-03"),
                    self.audit("old", "2025-07-08"),
                    self.audit("old", "2023-01-01", tenant=2),
                    self.audit("old", "2023-01-01", action="app.release.failed"),
                ]
            )
            await db.commit()
        pub.install_publication_tracking()
        self.assertEqual(await ledger.release_info(1, date(2024, 12, 31)), {"app:old": (None, date(2024, 6, 3))})
        async with self.session() as db:
            assistant = await db.get(Assistant, "legacy")
            assistant.status = AssistantStatus.ONLINE.value
            for app_id in ("old", "unknown"):
                self.assertTrue(await AppDao.aupdate_state_cas(db, app_id, from_states=("draft",), to_state="online"))
            await db.commit()
            db.add_all([self.audit("old", "2026-09-20"), self.audit("unknown", "2026-09-20")])
            await db.commit()
        await KnowledgeDao.async_update_state(401, KnowledgeState.PUBLISHED)
        self.assertEqual(
            await ledger.release_info(1, self.day),
            {"app:old": (None, date(2024, 6, 3)), "assistant:legacy": (None, date(2024, 1, 1))},
        )
        rows = await ledger.list_ledger(1, 2024)
        self.assertEqual(
            [(r["asset_key"], r["name"], r["effective_date"]) for r in rows], [("app:old", "托管old", date(2024, 6, 3))]
        )
        self.assertEqual(await ledger.list_ledger(1, 2026), [])

    async def test_real_hosted_app_cas_failure_rollback_success_and_best_effort(self):
        pub.install_publication_tracking()
        async with self.session() as db:
            await AppDao.acreate(db, self.application("new"))
            await db.commit()
            self.assertFalse(await AppDao.aupdate_state_cas(db, "new", from_states=("stopped",), to_state="online"))
            await db.commit()
            self.assertTrue(await AppDao.aupdate_state_cas(db, "new", from_states=("draft",), to_state="online"))
            await db.rollback()
            self.assertEqual(await self.releases(), [])
            self.assertTrue(await AppDao.aupdate_state_cas(db, "new", from_states=("draft",), to_state="online"))
            await db.commit()
        self.assertEqual(await ledger.release_info(1, self.day), {"app:new": (None, self.day)})
        # Real database failure inside the observer, while the source tables work.
        async with self.engine.begin() as conn:
            await conn.run_sync(BoardLedger.__table__.drop)
        async with self.session() as db:
            await AppDao.acreate(db, self.application("degraded"))
            self.assertTrue(await AppDao.aupdate_state_cas(db, "degraded", from_states=("draft",), to_state="online"))
            await db.commit()
        async with self.session() as db:
            self.assertEqual((await db.get(App, "degraded")).state, "online")
        async with self.engine.begin() as conn:
            await conn.run_sync(BoardLedger.__table__.create)
        async with self.session() as db:
            self.assertTrue(await AppDao.aupdate_state_cas(db, "degraded", from_states=("online",), to_state="stopped"))
            with patch.object(pub, "shanghai_today", return_value=date(2027, 7, 1)):
                self.assertTrue(
                    await AppDao.aupdate_state_cas(db, "degraded", from_states=("stopped",), to_state="online")
                )
            await db.commit()
        self.assertEqual(
            await ledger.release_info(1, self.day), {"app:new": (None, self.day), "app:degraded": (None, self.day)}
        )

    async def test_real_knowledge_skill_updates_and_tool_visibility(self):
        async with self.session() as db:
            await db.exec(
                insert(LinsightSkill.__table__).values(
                    id=81,
                    tenant_id=1,
                    name="legacy-personal",
                    description="机密说明",
                    object_path="legacy/private",
                    owner_user_id=9,
                    create_time=datetime(2025, 2, 3),
                )
            )
            await db.commit()
        pub.install_publication_tracking()
        async with self.session() as db:
            db.add_all(
                [
                    Knowledge(id=1, tenant_id=1, name="公开库", state=KnowledgeState.UNPUBLISHED.value),
                    Knowledge(id=2, tenant_id=1, name="私有", type=KnowledgeTypeEnum.PRIVATE.value),
                    Knowledge(id=3, tenant_id=1, name="授权", auth_type=AuthTypeEnum.APPROVAL),
                    LinsightSkill(id=4, tenant_id=1, name="admin", description="", object_path="a", enabled=False),
                    LinsightSkill(
                        id=5,
                        tenant_id=1,
                        name="admin",
                        display_name="机密标题",
                        description="机密说明",
                        object_path="private/b",
                        owner_user_id=9,
                        created_by=9,
                        enabled=False,
                    ),
                    LinsightSkill(id=80, tenant_id=2, name="mine", description="", object_path="c", owner_user_id=9),
                    Department(id=90, tenant_id=1, dept_id="d90", name="葛洲坝供应链公司"),
                    Department(id=9, tenant_id=1, dept_id="d9", name="采购中心", parent_id=90),
                    Department(id=91, tenant_id=1, dept_id="d91", name="采购一部", parent_id=9),
                    UserDepartment(id=1, user_id=9, department_id=91),
                    GptsToolsType(id=6, tenant_id=1, name="租户工具组", is_shared=False),
                    GptsToolsType(id=7, tenant_id=2, name="其他租户组"),
                    GptsToolsType(id=8, tenant_id=1, name="已删除组", is_delete=1),
                    Flow(
                        id="hidden",
                        tenant_id=1,
                        name="非工作流",
                        flow_type=FlowType.WORKSTATION.value,
                        status=FlowStatus.ONLINE.value,
                    ),
                ]
            )
            await db.flush()
            for gid in (6, 7, 8):
                db.add(GptsTools(id=gid, tenant_id=1, name="子工具", tool_key=f"k{gid}", type=gid))
            await db.commit()
        for ident in (1, 2, 3, 1000, 1):
            await KnowledgeDao.async_update_state(ident, KnowledgeState.PUBLISHED)
        self.assertTrue(await LinsightSkillDao.set_enabled("admin", True))
        self.assertFalse(await LinsightSkillDao.set_owner_enabled(5, owner_user_id=8, enabled=True))
        self.assertTrue(await LinsightSkillDao.set_owner_enabled(5, owner_user_id=9, enabled=True))
        self.assertFalse(await LinsightSkillDao.set_enabled("missing", True))
        releases = {row.asset_key: row for row in await self.releases()}
        self.assertEqual(sorted(releases), ["knowledge:1", "skill:4", "skill:5", "tool:6"])
        self.assertEqual((releases["skill:5"].name, releases["skill:5"].operator_id), ("个人 Skill #5", 0))
        firsts = await ledger.release_info(1, self.day)
        self.assertEqual(firsts["skill:5"], (9, self.day))
        self.assertEqual(firsts["skill:81"], (9, date(2025, 2, 3)))
        with patch("bisheng.company_board.domain.repositories.catalog.get_async_db_session", self.session):
            _, assets = await load_catalog(1)
            skills = {asset["id"]: asset for asset in assets if asset["kind"] == "skill"}
            self.assertEqual(set(skills), {"skill:4", "skill:5", "skill:81"})
            self.assertEqual(skills["skill:4"]["name"], "admin")
            self.assertEqual(
                skills["skill:5"],
                {
                    "id": "skill:5",
                    "kind": "skill",
                    "name": "机密标题",
                    "description": None,
                    "created_at": skills["skill:5"]["created_at"],
                    "department_id": 9,
                    "department_name": "采购一部",
                    "personal_skill": True,
                },
            )
            with patch("bisheng.company_board.domain.services.publication_report.attach_asset_topics", AsyncMock()):
                _, _, report, _ = await publication_report(1, self.day.year, self.day, window=None)
            personal = next(row for row in report if row.get("asset_key") == "skill:5")
            self.assertEqual(personal["name"], "机密标题")
            self.assertNotIn("机密说明", str(personal))
            self.assertNotIn("private/b", str(personal))
            await LinsightSkillDao.set_owner_enabled(5, owner_user_id=9, enabled=False)
            _, assets = await load_catalog(1)
            self.assertNotIn("skill:5", {asset["id"] for asset in assets})

        with patch("bisheng.tool.domain.models.gpts_tools.get_async_db_session", self.session):
            valid = GptsToolsTypeRead(
                tenant_id=1,
                name="新登记工具组",
                children=[GptsTools(id=91, tenant_id=1, name="解析报价", tool_key="pending")],
            )
            await GptsToolsDao.insert_tool_type(valid)
            # The original DAO commits the group before its children. A child
            # batch with duplicate generated tool keys must yield no release.
            invalid = GptsToolsTypeRead(
                tenant_id=1,
                name="重复子工具",
                children=[GptsTools(id=i, tenant_id=1, name="重名工具", tool_key="pending") for i in (92, 93)],
            )
            with self.assertRaises(IntegrityError):
                await GptsToolsDao.insert_tool_type(invalid)
        self.assertEqual(
            sorted(row.asset_key for row in await self.releases()),
            ["knowledge:1", "skill:4", "skill:5", "tool:6", "tool:91"],
        )
