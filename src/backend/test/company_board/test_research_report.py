import json
import unittest
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from bisheng.common.dependencies.user_deps import UserPayload
from bisheng.common.errcode.company_board import BoardLedgerConflictError
from bisheng.company_board.api.research_report import router
from bisheng.company_board.domain.models.supplement import BoardSupplement
from bisheng.company_board.domain.repositories.supplement import list_supplements, save_supplement
from bisheng.company_board.domain.schemas.research_report import ReportMetrics, ResearchReportInput
from bisheng.company_board.domain.schemas.supplement import SupplementInput
from bisheng.company_board.domain.services.research_report import read_report, write_report
from bisheng.core.context.tenant import current_tenant_id, set_current_tenant_id


def subject(name="复核课题"):
    return {"id": str(uuid4()), "name": name, "project": "年度科研项目", "ai": True, "start": "2024-02-01"}


def report(*, year=2024, revision=0, subjects=None, **metrics):
    return ResearchReportInput(year=year, revision=revision, subjects=subjects or [], metrics=metrics)


class ResearchReportTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tenant_token = set_current_tenant_id(3)
        self.user = SimpleNamespace(tenant_id=3, user_id=1, is_admin=lambda: True)
        self.engine = create_async_engine("sqlite+aiosqlite://")
        async with self.engine.begin() as conn:
            await conn.run_sync(BoardSupplement.__table__.create)
        self.stack = AsyncExitStack()

        @asynccontextmanager
        async def session():
            async with AsyncSession(self.engine, expire_on_commit=False) as db:
                yield db

        self.session = session
        for name in ("research_report", "supplement"):
            self.stack.enter_context(
                patch(f"bisheng.company_board.domain.repositories.{name}.get_async_db_session", session)
            )

    async def asyncTearDown(self):
        await self.stack.aclose()
        await self.engine.dispose()
        current_tenant_id.reset(self.tenant_token)

    async def seed_monthly_report(self, month, revision=1, subjects=(), **metrics):
        day = date(2024, month, 1)
        uid = uuid5(NAMESPACE_URL, f"bisheng/company-boards/research/3/{day.isoformat()}")
        common = {
            "tenant_id": 3,
            "revision": revision,
            "year": day.year,
            "business_date": day,
            "operator_id": 1,
            "recorded_at": datetime(2024, month, 1),
        }
        async with self.session() as db:
            db.add(
                BoardSupplement(
                    **common,
                    id=str(uid),
                    kind="research-report",
                    name="科研与经营",
                    payload=ReportMetrics(**metrics).model_dump_json(),
                )
            )
            db.add_all(
                BoardSupplement(
                    **common,
                    id=str(uuid5(uid, s["id"])),
                    kind="research-subject",
                    parent_id=str(uid),
                    name=s["name"],
                    payload=json.dumps(s),
                )
                for s in subjects
            )
            await db.commit()

    async def test_annual_revision_null_zero_subjects_and_tenant(self):
        line = subject()
        first = report(outstanding=8, spending="0", subjects=[line])
        for _ in range(2):
            saved = await write_report(self.user, first)
            self.assertEqual(saved["revision"], 1)
        self.assertEqual((saved["source"], saved["source_month"], saved["cutoff"]), ("annual", None, "2024-12-31"))
        self.assertEqual(saved["metrics"]["spending"], "0")
        self.assertIsNone(saved["metrics"]["budget"])
        self.assertNotIn("month", saved)
        self.assertEqual(saved["history"], [])
        self.assertEqual((await read_report(self.user, "lead", 2024, 12))["source"], "empty")
        self.assertEqual((await read_report(self.user, "lead", 2024))["subjects"][0]["id"], line["id"])
        following = await read_report(self.user, "lead", 2025)
        self.assertIsNone(following["metrics"]["outstanding"])
        self.assertEqual(following["subjects"][0]["id"], line["id"])
        self.assertEqual((await read_report(self.user, "lead", 2025, 1))["subjects"], [])
        updated = await write_report(self.user, report(revision=1, outstanding="6"))
        self.assertEqual(updated["revision"], 2)
        self.assertEqual((await read_report(self.user, "lead", 2024))["metrics"]["outstanding"], "6")
        self.assertEqual((await read_report(self.user, "lead", 2024))["subjects"], [])
        with self.assertRaises(BoardLedgerConflictError):
            await write_report(self.user, report(revision=1, outstanding="8"))
        self.assertEqual(await list_supplements(3, date(2024, 12, 31)), [])
        other = set_current_tenant_id(4)
        try:
            self.assertEqual((await read_report(self.user, "lead", 2024))["source"], "empty")
        finally:
            current_tenant_id.reset(other)

    async def test_annual_report_seeds_from_latest_month_and_preserves_monthly_history(self):
        old_subject, annual_subject = subject("历史课题"), subject("年度课题")
        await self.seed_monthly_report(5, outstanding=8, equivalent_days="1")
        await self.seed_monthly_report(5, revision=2, outstanding=9, equivalent_days="2")
        await self.seed_monthly_report(6, outstanding="5.2", equivalent_days="1.5", subjects=[old_subject])
        draft = await read_report(self.user, "manage", 2024)
        self.assertEqual((draft["source"], draft["source_month"], draft["revision"]), ("monthly", 6, 0))
        self.assertEqual(draft["subjects"], [old_subject])
        self.assertEqual(draft["metrics"]["outstanding"], "5.2")
        annual = await write_report(self.user, report(outstanding=10, equivalent_days="100", subjects=[annual_subject]))
        self.assertEqual(
            annual["history"],
            [
                {"month": 5, "equivalent_days": "2", "equivalent_value": None},
                {"month": 6, "equivalent_days": "1.5", "equivalent_value": None},
            ],
        )
        may = await read_report(self.user, "lead", 2024, 5)
        self.assertEqual((may["source"], may["revision"], may["metrics"]["outstanding"]), ("direct", 2, "9"))
        august = await read_report(self.user, "lead", 2024, 8)
        self.assertEqual((august["source_month"], august["metrics"]["outstanding"]), (6, "5.2"))
        self.assertEqual((await read_report(self.user, "lead", 2025))["subjects"][0]["id"], annual_subject["id"])
        self.assertEqual((await read_report(self.user, "lead", 2025, 1))["subjects"][0]["id"], old_subject["id"])

    async def test_annual_http_contract_and_legacy_month_read(self):
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[UserPayload.get_login_user] = lambda: self.user
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            payload = report(projects=3).model_dump(mode="json")
            endpoint = "/research-report"
            self.assertEqual((await client.put(endpoint, json={**payload, "month": 5})).status_code, 422)
            stored = await client.put(endpoint, json=payload)
            self.assertEqual((stored.status_code, stored.json()["data"]["source"]), (200, "annual"))
            annual = await client.get(endpoint, params={"board": "lead", "year": 2024})
            self.assertEqual(annual.json()["data"]["metrics"]["projects"], 3)
            month = await client.get(endpoint, params={"board": "lead", "year": 2024, "month": 5})
            self.assertIsNone(month.json()["data"]["metrics"]["projects"])

    async def test_legacy_fallback_ends_at_first_direct_report(self):
        project_id = uuid4()
        for kind, fields in [("project", {"ai": "yes", "budget": "20001.02"}), ("expense", {"amount": "3000.80"})]:
            await save_supplement(
                3,
                1,
                SupplementInput(
                    id=project_id if kind == "project" else uuid4(),
                    revision=0,
                    year=2024,
                    kind=kind,
                    name=kind,
                    parent_id=None if kind == "project" else str(project_id),
                    date=date(2024, 2, 1),
                    fields=fields,
                ),
                set(),
            )
        old = await read_report(self.user, "lead", 2024, 4)
        self.assertEqual(
            (old["source"], old["metrics"]["budget"], old["metrics"]["spending"]), ("legacy", "2.0001", "0.3001")
        )
        await write_report(self.user, report(spending="1.5"))
        later = await read_report(self.user, "lead", 2024)
        self.assertEqual(later["metrics"]["spending"], "1.5")
        self.assertIsNone(later["metrics"]["budget"])
        self.assertEqual((await read_report(self.user, "lead", 2024, 3))["metrics"]["spending"], "0.3001")

    def test_counts_amounts_and_repeated_subjects(self):
        row = subject()
        for invalid in [
            {"projects": 1, "ai_projects": 2},
            {"projects": 1, "active_ai_projects": 2},
            {"ai_projects": 1, "active_ai_projects": 2},
            {"budget": -1},
            {"subjects": [row, row]},
        ]:
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                report(**invalid)
