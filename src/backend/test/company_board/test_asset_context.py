import json
import unittest
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from bisheng.common.errcode.company_board import BoardLedgerConflictError, BoardLedgerInvalidError
from bisheng.common.errcode.http_error import UnAuthorizedError
from bisheng.company_board.domain.models.ledger import BoardLedger
from bisheng.company_board.domain.models.supplement import BoardSupplement
from bisheng.company_board.domain.repositories import asset_context as repo
from bisheng.company_board.domain.repositories import asset_projection, ledger, supplement
from bisheng.company_board.domain.repositories.planning import category_key
from bisheng.company_board.domain.services import asset_context as service
from bisheng.company_board.domain.services.knowledge_progress import system_other_category_id
from bisheng.core.context.tenant import current_tenant_id, set_current_tenant_id
from bisheng.database.models.assistant import Assistant
from bisheng.database.models.audit_log import AuditLog
from bisheng.knowledge.domain.models.knowledge import Knowledge, KnowledgeTypeEnum
from bisheng.linsight.domain.models.linsight_skill import LinsightSkill


class AssetContextTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.token = set_current_tenant_id(3)
        self.engine = create_async_engine("sqlite+aiosqlite://")
        async with self.engine.begin() as db:
            for model in (BoardLedger, BoardSupplement, Assistant, Knowledge, AuditLog, LinsightSkill):
                await db.run_sync(model.__table__.create)

        @asynccontextmanager
        async def session():
            async with AsyncSession(self.engine, expire_on_commit=False) as db:
                yield db

        self.session = session
        self.stack = AsyncExitStack()
        for module in (repo, ledger, service, supplement):
            self.stack.enter_context(patch.object(module, "get_async_db_session", session))
        self.auth = self.stack.enter_context(patch.object(service, "require_business_action", new_callable=AsyncMock))
        self.category = str(uuid4())
        self.targets = self.stack.enter_context(patch.object(service, "knowledge_targets", new_callable=AsyncMock))
        self.targets.return_value = [{"id": self.category, "name": "采购标准"}]
        self.user = SimpleNamespace(user_id=17, tenant_id=3, is_global_super=False)
        self.day = service.today()
        self.topic, self.scene = str(uuid4()), str(uuid4())
        self.key = "assistant:sample"
        self.published = [{"id": self.key, "kind": "employee", "name": "采购助手"}]
        self.stack.enter_context(
            patch.object(asset_projection, "load_catalog", AsyncMock(return_value=([], self.published)))
        )
        async with session() as db:
            db.add(Knowledge(id=42, tenant_id=3, name="采购制度", type=0))
            db.add(Assistant(id="sample", user_id=17, tenant_id=3, name="采购助手"))
            for kind, ident, name, parent in (
                ("topic", self.topic, "供应链", None),
                ("scene", self.scene, "比价", self.topic),
            ):
                db.add(
                    BoardLedger(
                        id=ident,
                        kind=kind,
                        name=name,
                        parent_id=parent,
                        year=self.day.year,
                        revision=1,
                        tenant_id=3,
                        operator_id=12,
                    )
                )
            await db.commit()

    async def asyncTearDown(self):
        await self.stack.aclose()
        await self.engine.dispose()
        current_tenant_id.reset(self.token)

    def form(self, **extra):
        return service.AssetContextInput(year=self.day.year, **{"revision": 0, **extra})

    async def test_default_without_plan_and_optional_fields_resolved_after_publish(self):
        plan = await ledger.list_ledger(3, self.day.year)
        await service.attach_asset_topics(3, self.day.year, self.day, self.published, plan)
        default = repo.topic_id(3, self.day.year, "AI先锋行动")
        self.assertEqual(self.published[0]["topic_id"], default)
        self.assertEqual(next(t["name"] for t in plan if t["id"] == default), "AI先锋行动")
        self.assertEqual(await repo.latest_bindings(3), {})
        before = await service.read_asset_context(self.user, 3, self.key, self.day.year)
        self.assertEqual((before["topic"], before["revision"]), (default, 0))
        for _ in range(2):
            self.assertEqual(
                await service.save_asset_context(self.user, 3, self.key, self.form(topic=self.topic)), {"revision": 1}
            )
        self.auth.assert_awaited_with(self.user, resource_type="assistant", resource_id="sample", action="edit")
        self.assertEqual(await supplement.list_supplements(3, self.day), [])
        with self.assertRaises(BoardLedgerConflictError):
            await service.save_asset_context(self.user, 3, self.key, self.form())

    async def test_builtin_tool_uses_default_topic_despite_legacy_assignment(self):
        plan = await ledger.list_ledger(3, self.day.year)
        builtin = {"kind": "tool", "id": "tool:7", "context_key": "toolset:2", "builtin_tool": True}
        custom = {"kind": "tool", "id": "tool:8", "context_key": "toolset:3"}
        old = {asset["id"]: {"topic": self.topic, "topic_name": "供应链"} for asset in (builtin, custom)}
        with patch.object(service, "legacy_assignments", return_value=old):
            await service.attach_asset_topics(3, self.day.year, self.day, [builtin, custom], plan)
        self.assertEqual(builtin["topic_id"], repo.topic_id(3, self.day.year, "AI先锋行动"))
        self.assertEqual(custom["topic_id"], self.topic)

    async def test_deleted_topic_hides_from_pickers_and_preserves_asset_and_history(self):
        from bisheng.company_board.domain.repositories import planning
        from bisheng.company_board.domain.schemas.planning import Topic

        tenant, year = 3, self.day.year
        key = repo.topic_id(tenant, year, "重点建设")
        with patch.object(planning, "get_async_db_session", self.session):
            await planning.save_plan(tenant, 17, year, Topic(kind="topic", name="重点建设", is_featured=True))
            rows = await ledger.list_ledger(tenant, year)
            self.assertTrue(next(r for r in rows if r["id"] == key)["is_featured"])
            await service.save_asset_context(self.user, tenant, self.key, self.form(topic=key))
            async with self.session() as db:
                base = await planning.heads(db, BoardLedger, tenant, year, ("topic",))
                related = await planning.heads(db, BoardSupplement, tenant, year, planning.CHILD_KINDS, parent=key)
            current = planning.version([r for r in base if r.id == key] + related)
            await planning.save_plan(
                tenant, 17, year, Topic(kind="topic", id=key, name="重点建设", version=current, delete=True)
            )
        opts = await service.read_asset_context(self.user, tenant, self.key, year)
        self.assertEqual(opts["topic"], opts["default_topic"])
        self.assertNotIn(key, {t["id"] for t in opts["topics"]})
        with self.assertRaises(BoardLedgerInvalidError):
            await service.save_asset_context(self.user, tenant, self.key, self.form(topic=key, revision=1))
        prior = await ledger.list_ledger(tenant, year, self.day - timedelta(days=1))
        self.assertIn(key, {r["id"] for r in prior})
        rows = await ledger.list_ledger(tenant, year)
        await service.attach_asset_topics(tenant, year, self.day, self.published, rows)
        self.assertNotIn(key, {r["id"] for r in rows})
        self.assertEqual(self.published[0]["topic_id"], opts["default_topic"])

    async def test_knowledge_category_options_validation_and_history(self):
        key = "knowledge:42"
        original = {
            "topic": self.topic,
            "topic_name": "供应链",
            "scenes": [self.scene],
            "profile": {"direction": "成本"},
            "case_name": "报价",
            "case_fields": {"input": "报价单"},
        }
        await repo.write_binding(3, key, 17, 0, self.day - timedelta(days=1), original)
        options = await service.options(3, self.day.year)
        other_id = system_other_category_id(3)
        self.assertEqual(
            options["categories"], [{"id": self.category, "name": "采购标准"}, {"id": other_id, "name": "其他"}]
        )
        self.targets.assert_awaited_with(3, self.day.year)
        with self.assertRaises(BoardLedgerInvalidError):
            await service.save_asset_context(self.user, 3, key, self.form(revision=1, knowledge_category_id=uuid4()))
        form = self.form(topic=self.topic, revision=1, knowledge_category_id=self.category)
        self.assertEqual(await service.save_asset_context(self.user, 3, key, form), {"revision": 2})
        new = await service.read_asset_context(self.user, 3, key, self.day.year)
        self.assertEqual((new["knowledge_category_id"], new["knowledge_category_name"]), (self.category, "采购标准"))
        binding = (await repo.latest_bindings(3, key=key))[key]
        self.assertEqual(
            json.loads(binding.payload),
            {**original, "knowledge_category_id": self.category, "knowledge_category_name": "采购标准"},
        )
        self.assertEqual(
            json.loads((await repo.latest_bindings(3, self.day - timedelta(days=1)))[key].payload), original
        )
        with self.assertRaises(BoardLedgerInvalidError):
            await service.save_asset_context(
                self.user, 3, self.key, self.form(topic=self.topic, knowledge_category_id=self.category)
            )
        await service.save_asset_context(
            self.user, 3, key, self.form(revision=2, topic=self.topic, knowledge_category_id=None)
        )
        cleared = json.loads((await repo.latest_bindings(3, key=key))[key].payload)
        self.assertIsNone(cleared["knowledge_category_id"])
        self.assertNotIn("knowledge_category_name", cleared)
        context = await service.read_asset_context(self.user, 3, key, self.day.year)
        self.assertIsNone(context["knowledge_category_id"])
        self.assertIsNone(context["knowledge_category_name"])
        with self.assertRaises(UnAuthorizedError):
            await service.save_asset_context(self.user, 4, key, form)

    async def test_space_and_library_bindings_use_the_stored_resource_type(self):
        async with self.session() as db:
            db.add(Knowledge(id=43, tenant_id=3, name="Space", type=KnowledgeTypeEnum.SPACE.value))
            db.add(Knowledge(id=44, tenant_id=3, name="QA", type=KnowledgeTypeEnum.QA.value))
            await db.commit()
        for ident, resource in ((43, "knowledge_space"), (42, "knowledge_library"), (44, "knowledge_library")):
            key = f"knowledge:{ident}"
            form = self.form(topic=self.topic, knowledge_category_id=self.category)
            await service.save_asset_context(self.user, 3, key, form)
            self.auth.assert_awaited_with(self.user, resource_type=resource, resource_id=ident, action="edit")
            context = await service.read_asset_context(self.user, 3, key, self.day.year)
            self.auth.assert_awaited_with(self.user, resource_type=resource, resource_id=ident, action="edit")
            self.assertEqual((context["topic"], context["knowledge_category_id"]), (self.topic, self.category))
        self.auth.side_effect = UnAuthorizedError()
        with self.assertRaises(UnAuthorizedError):
            await service.save_asset_context(self.user, 3, "knowledge:43", self.form(revision=1))
        self.assertEqual((await repo.latest_bindings(3))["knowledge:43"].revision, 1)

    async def test_ineligible_knowledge_is_rejected_before_authorization(self):
        async with self.session() as db:
            db.add(Knowledge(id=43, tenant_id=4, name="Other tenant", type=KnowledgeTypeEnum.SPACE.value))
            db.add(Knowledge(id=44, tenant_id=3, name="Private", type=KnowledgeTypeEnum.PRIVATE.value))
            await db.commit()
        for key in ("knowledge:43", "knowledge:44", "knowledge:45", "knowledge:042"):
            with self.assertRaises(UnAuthorizedError):
                await service.save_asset_context(self.user, 3, key, self.form(topic=self.topic))
        self.auth.assert_not_awaited()
        self.assertEqual(await repo.latest_bindings(3), {})

    async def test_knowledge_default_is_available_without_annual_plan(self):
        self.targets.return_value = []
        key = "knowledge:42"
        default_id = system_other_category_id(3)
        options = await service.options(3, self.day.year)
        self.assertEqual(options["default_knowledge_category_id"], default_id)
        self.assertEqual(options["categories"], [{"id": default_id, "name": "其他"}])
        other_tenant = await service.options(4, self.day.year)
        self.assertEqual(other_tenant["default_knowledge_category_id"], system_other_category_id(4))

        context = await service.read_asset_context(self.user, 3, key, self.day.year)
        self.assertEqual(context["default_knowledge_category_id"], default_id)
        self.assertEqual((context["knowledge_category_id"], context["knowledge_category_name"]), (default_id, "其他"))
        self.assertEqual(await repo.latest_bindings(3, key=key), {})

        await service.save_asset_context(self.user, 3, key, self.form(topic=self.topic))
        context = await service.read_asset_context(self.user, 3, key, self.day.year)
        self.assertEqual(context["knowledge_category_id"], default_id)
        binding = (await repo.latest_bindings(3, key=key))[key]
        self.assertNotIn("knowledge_category_id", json.loads(binding.payload))

        form = self.form(revision=1, topic=self.topic, knowledge_category_id=default_id)
        self.auth.side_effect = UnAuthorizedError()
        with self.assertRaises(UnAuthorizedError):
            await service.read_asset_context(self.user, 3, key, self.day.year)
        with self.assertRaises(UnAuthorizedError):
            await service.save_asset_context(self.user, 3, key, form)
        self.auth.assert_awaited_with(self.user, resource_type="knowledge_library", resource_id=42, action="edit")
        self.assertEqual((await repo.latest_bindings(3, key=key))[key].revision, 1)

        self.auth.side_effect = None
        self.assertEqual(await service.save_asset_context(self.user, 3, key, form), {"revision": 2})
        binding = (await repo.latest_bindings(3, key=key))[key]
        self.assertEqual(json.loads(binding.payload)["knowledge_category_id"], default_id)
        annual_id = category_key(3, "其他")
        self.targets.return_value = [{"id": annual_id, "name": "其他"}]
        context = await service.read_asset_context(self.user, 3, key, self.day.year)
        self.assertEqual(context["knowledge_category_id"], annual_id)

    async def test_knowledge_default_reuses_assignable_annual_other_category(self):
        other_id = str(uuid4())
        self.targets.return_value = [
            {"id": str(uuid4()), "name": "历史分类", "assignable": False},
            {"id": other_id, "name": "其他", "assignable": True},
        ]
        options = await service.options(3, self.day.year)
        self.assertEqual(options["categories"], [{"id": other_id, "name": "其他"}])
        self.assertEqual(options["default_knowledge_category_id"], other_id)
        context = await service.read_asset_context(self.user, 3, "knowledge:42", self.day.year)
        self.assertEqual(context["knowledge_category_id"], other_id)

    async def test_knowledge_default_keeps_renamed_annual_category_selectable(self):
        renamed = {"id": category_key(3, "其他"), "name": "通用制度"}
        self.targets.return_value = [renamed]
        options = await service.options(3, self.day.year)
        default_id = options["default_knowledge_category_id"]
        self.assertNotEqual(default_id, renamed["id"])
        self.assertEqual(options["categories"], [renamed, {"id": default_id, "name": "其他"}])
        self.assertEqual(await service.options(3, self.day.year), options)
        other_named_category = {"id": category_key(3, "其他/1"), "name": "其他/1"}
        self.targets.return_value = [renamed, other_named_category]
        self.assertEqual((await service.options(3, self.day.year))["default_knowledge_category_id"], default_id)

    async def test_legacy_verified_library_can_clear_its_displayed_category(self):

        async with self.session() as db:
            db.add(
                BoardLedger(
                    id="old-plan",
                    tenant_id=3,
                    revision=1,
                    kind="collection",
                    year=self.day.year,
                    name="旧接入计划",
                    asset_key="knowledge:42",
                    effective_date=self.day,
                    operator_id=17,
                )
            )
            await db.commit()
        read = await service.read_asset_context(self.user, 3, "knowledge:42", self.day.year)
        self.assertEqual(read["knowledge_category_id"], category_key(3, "未归类"))
        await service.save_asset_context(
            self.user,
            3,
            "knowledge:42",
            service.AssetContextInput(
                year=self.day.year, revision=read["revision"], topic=read["topic"], knowledge_category_id=None
            ),
        )
        read = await service.read_asset_context(self.user, 3, "knowledge:42", self.day.year)
        self.assertIsNone(read["knowledge_category_id"])

    async def test_asset_http_roundtrip_without_board_menu(self):
        from fastapi import FastAPI
        from httpx import ASGITransport, AsyncClient

        from bisheng.common.dependencies.user_deps import UserPayload
        from bisheng.company_board.api.asset_context import router

        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[UserPayload.get_login_user] = lambda: self.user
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            options = (await client.get("/asset-context/options")).json()["data"]
            self.assertIn({"id": self.category, "name": "采购标准"}, options["categories"])
            self.assertEqual(options["default_knowledge_category_id"], system_other_category_id(3))
            path = "/asset-context/" + self.key
            request = {"year": self.day.year, "revision": 0, "topic": self.topic}
            self.assertEqual((await client.put(path, json={**request, "case_name": "多余字段"})).status_code, 422)
            for _ in range(2):
                self.assertEqual((await client.put(path, json=request)).json()["data"]["revision"], 1)
            self.assertEqual((await client.get(path)).json()["data"]["topic"], self.topic)

    async def test_invalid_topic_cross_tenant_and_readonly_asset(self):
        with self.assertRaises(BoardLedgerInvalidError):
            await service.save_asset_context(self.user, 3, self.key, self.form(topic=self.scene))
        self.auth.reset_mock()
        with self.assertRaises(UnAuthorizedError):
            await service.save_asset_context(self.user, 4, self.key, self.form(topic=self.topic))
        self.auth.assert_not_awaited()
        self.auth.side_effect = UnAuthorizedError()
        with self.assertRaises(UnAuthorizedError):
            await service.save_asset_context(self.user, 3, self.key, self.form(topic=self.topic))
        self.assertEqual(await repo.latest_bindings(3), {})

    async def test_only_the_tenant_skill_can_be_reassigned_by_a_tenant_admin(self):
        async with self.session() as db:
            db.add(LinsightSkill(id=27, tenant_id=3, name="standards", description="采购标准", object_path="test"))
            db.add(
                LinsightSkill(
                    id=28, tenant_id=3, name="personal", description="个人", object_path="test", owner_user_id=17
                )
            )
            await db.commit()

        with patch.object(service, "check_tenant_admin", new_callable=AsyncMock) as check_admin:
            check_admin.return_value = False
            with self.assertRaises(UnAuthorizedError):
                await service.save_asset_context(self.user, 3, "skill:27", self.form(topic=self.topic))
            check_admin.return_value = True
            self.assertEqual(
                await service.save_asset_context(self.user, 3, "skill:27", self.form(topic=self.topic)),
                {"revision": 1},
            )
            context = await service.read_asset_context(self.user, 3, "skill:27", self.day.year)
            self.assertEqual(context["topic"], self.topic)
            with self.assertRaises(UnAuthorizedError):
                await service.save_asset_context(self.user, 3, "skill:28", self.form(topic=self.topic))
            with self.assertRaises(UnAuthorizedError):
                await service.save_asset_context(self.user, 4, "skill:27", self.form(topic=self.topic))

    def test_case_revisions_do_not_move_usage_and_switch_closes_the_previous_scene(self):
        import json
        from datetime import date

        def version(day, scenes, revision):
            return SimpleNamespace(
                parent_id=self.key,
                business_date=date(2026, 3, day),
                revision=revision,
                payload=json.dumps({"scenes": scenes}),
            )

        revisions = [version(1, ["A"], 1), version(8, ["A"], 2), version(12, ["B"], 3), version(12, ["C"], 4)]
        ranges = [
            (scene, first.business_date.day, end.day if end else None)
            for _, scene, first, end in asset_projection.scene_intervals(revisions)
        ]
        self.assertEqual(ranges, [("A", 1, 11), ("C", 12, None)])
