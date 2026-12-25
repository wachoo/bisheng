"""Exercise the schedule, persistence and HTTP readers without a live target."""

from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI, HTTPException
from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel.ext.asyncio.session import AsyncSession

from bisheng.company_board.api import monitoring
from bisheng.company_board.domain.repositories import heartbeat as repo
from bisheng.company_board.domain.services import heartbeat as collector
from bisheng.company_board.domain.services import heartbeat_read as reader
from bisheng.company_board.domain.services.heartbeat_probes import ProbeResult, Target
from bisheng.core.context.tenant import tenant_execution_scope
from bisheng.core.database.alembic.versions import v3_1_0_f124_asset_pulse as migration


def upgrade(connection):
    connection.exec_driver_sql("CREATE TABLE app_remote_dify_config (app_id VARCHAR(36) PRIMARY KEY)")
    with Operations.context(MigrationContext.configure(connection)):
        migration.upgrade()
        migration.upgrade()
    assert "resume_token" in {c["name"] for c in inspect(connection).get_columns("app_remote_dify_config")}
    repo.Event.__table__.create(connection)


def downgrade(connection):
    with Operations.context(MigrationContext.configure(connection)):
        migration.downgrade()
    assert "board_asset_pulse" not in inspect(connection).get_table_names()
    assert "resume_token" not in {c["name"] for c in inspect(connection).get_columns("app_remote_dify_config")}


async def test_poll_shared_failure_run_recovery_authorized_http_and_retirement(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")

    @asynccontextmanager
    async def session():
        async with AsyncSession(engine, expire_on_commit=False) as db:
            yield db

    async with engine.begin() as connection:
        await connection.run_sync(upgrade)
    monkeypatch.setattr(repo, "get_async_db_session", session)
    now = datetime(2026, 12, 23, 1)
    assets = [{"kind": "employee", "id": "assistant:" + name, "name": name, "department_id": 1} for name in "abcd"]
    monkeypatch.setattr(repo, "inventory", AsyncMock(return_value=assets))
    active = now - timedelta(hours=1)
    versions = {}

    async def resolve(tenant, entries):
        return {a["id"]: Target(versions.get(a["id"], "one"), "private-target", "service", active) for a in entries}

    for module in (reader, collector):
        monkeypatch.setattr(module, "resolve_targets", resolve)
        monkeypatch.setattr(module, "utcnow", lambda: now)
    probe = AsyncMock(return_value=ProbeResult(False, "timeout"))
    monkeypatch.setattr(collector, "probe", probe)
    monkeypatch.delenv("BS_HEARTBEAT_REFERENCE_URL", raising=False)

    async def success(name):
        async with session() as db:
            db.add(
                repo.Event(
                    id=name,
                    tenant_id=1,
                    user_id=1,
                    run_id=name,
                    kind="employee",
                    asset_id=name,
                    status="success",
                    started_at=now - timedelta(seconds=2),
                    occurred_at=now,
                )
            )
            await db.commit()

    app = FastAPI()
    app.include_router(monitoring.router)
    user = SimpleNamespace(user_id=2, tenant_id=1)
    app.dependency_overrides[monitoring.UserPayload.get_login_user] = lambda: user
    for key, value in [
        ("require_access", None),
        ("list_ledger", []),
        ("attach_asset_topics", None),
        ("legacy_scene_links", []),
        ("managed_scene_assets", {}),
        ("batch_check_business_visible", {"a": True}),
    ]:
        monkeypatch.setattr(reader, key, AsyncMock(return_value=value))

    with tenant_execution_scope(1):
        await success("a")
        await collector.collect(1)
        pulses = await repo.snapshots(1)
        assert pulses["assistant:a"].evidence_type == "run"
        assert pulses["assistant:b"].status == "checking"
        await collector.collect(1)
        assert probe.await_count == 1
        now += timedelta(seconds=31)
        await success("b")
        await collector.collect(1)
        assert probe.await_count == 2
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            result = (await client.get("/health?board=monitor")).json()
            assert result["status_code"] == 200 and "private-target" not in str(result)
            rows = [a["entry_health"] for a in result["data"]["assets"]]
            assert [r["status"] for r in rows] == ["normal", "normal", "abnormal", "abnormal"]
            assert rows[2]["outage_group"] == rows[3]["outage_group"]
            changes = (await client.get("/health/history?board=lead&asset_key=assistant:b")).json()
            assert [r["status"] for r in changes["data"]["items"]] == ["normal", "checking"]
            body = {"keys": ["assistant:a", "assistant:b", "assistant:x"]}
            assert list((await client.post("/health/summary", json=body)).json()["data"]) == ["assistant:a"]
            assert (await client.post("/health/summary", json={"keys": ["app:a"] * 101})).status_code == 422
            assert (await client.get("/health?board=other")).status_code == 422
            assert probe.await_count == 2
            repo.inventory.side_effect = SQLAlchemyError("private")
            assert (await client.get("/health?board=lead")).json()["data"] == {"unavailable": True}
            reader.require_access.side_effect = HTTPException(403)
            assert (await client.get("/health?board=lead")).status_code == 403
            repo.inventory.side_effect = None
        now += timedelta(seconds=2)
        versions["assistant:c"] = "two"
        assets.pop()
        await collector.collect(1)
        assert (await repo.snapshots(1))["assistant:c"].status == "checking"
        assert (await repo.history(1, "assistant:d"))[0].status == "inactive"
        now += timedelta(seconds=31)
        probe.return_value = ProbeResult(True, "online")
        await collector.collect(1)
        assert (await repo.snapshots(1))["assistant:c"].status == "normal"
        await repo.prune(1, now + timedelta(days=181))
        assert not await repo.history(1, "assistant:c")
    with tenant_execution_scope(2):
        assert not await repo.snapshots(2)
    async with engine.begin() as connection:
        await connection.run_sync(downgrade)
    await engine.dispose()


def test_beat_dispatch_uses_bound_queue(monkeypatch):
    from bisheng.worker import asset_heartbeat as worker
    from bisheng.worker.config import beat_schedule

    assert beat_schedule["company-board-heartbeats"]["task"] == "company_board.heartbeat_dispatch"
    send = Mock()
    monkeypatch.setattr(worker.inspect_assets, "apply_async", send)
    monkeypatch.setattr(worker, "run_async_task", lambda fn: [7])
    monkeypatch.setenv("BS_HEARTBEAT_ENABLED", "false")
    worker.dispatch.run()
    send.assert_not_called()
    monkeypatch.setenv("BS_HEARTBEAT_ENABLED", "true")
    worker.dispatch.run()
    send.assert_called_once_with(args=[7], headers={"tenant_id": 7}, queue="asset_heartbeat", expires=30)
