from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.ext.asyncio import create_async_engine
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from bisheng.chat_session.domain.session_subject import SessionSubject
from bisheng.common.board_observation import BoardObservation
from bisheng.company_board.domain.models.feedback import BoardRating
from bisheng.company_board.domain.models.ledger import BoardLedger
from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.company_board.domain.repositories import feedback, runtime, scene_usage, work_records, workbench_employees
from bisheng.company_board.domain.repositories.planning_departments import board_departments
from bisheng.company_board.domain.services import workbench_observation as observation
from bisheng.company_board.domain.services.scene_usage import reconcile_scenes
from bisheng.core.context.tenant import tenant_execution_scope
from bisheng.database.models.assistant import Assistant
from bisheng.database.models.department import Department, UserDepartment


@pytest.fixture
async def employee_db(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        for model in (BoardRuntimeEvent, BoardLedger, BoardRating, Department, UserDepartment, Assistant):
            await conn.run_sync(model.__table__.create)

    @asynccontextmanager
    async def session():
        async with AsyncSession(engine, expire_on_commit=False) as db:
            yield db

    for module in (workbench_employees, runtime, feedback, scene_usage, work_records):
        monkeypatch.setattr(module, "get_async_db_session", session)
    async with session() as db:
        db.add_all(
            [
                Department(id=1, tenant_id=1, dept_id="root", name="葛洲坝供应链公司"),
                Department(id=2, tenant_id=1, dept_id="hr", name="人资部", parent_id=1),
                Department(id=3, tenant_id=1, dept_id="sub", name="人才小组", parent_id=2),
                Department(id=4, tenant_id=2, dept_id="other", name="其他租户"),
                UserDepartment(id=11, user_id=11, department_id=2),
                UserDepartment(id=12, user_id=12, department_id=3),
                UserDepartment(id=13, user_id=12, department_id=4),
            ]
        )
        await db.commit()
    try:
        yield session
    finally:
        await engine.dispose()


def conversation(user):
    return SimpleNamespace(user_id=user, tenant_id=1, is_delete=False, api_subject_type=None, flow_type=15)


async def test_department_turns_duration_ratings_and_replay(employee_db):
    clock = BoardObservation("workbench", 11, clock=iter([0, 2, 7, 10]).__next__)
    clock.start()
    clock.on_tool_start(None, "", run_id="tool")
    clock.on_tool_end(None, run_id="tool")
    first = SessionSubject.natural_person(tenant_id=1, user_id=11)
    second = SessionSubject.natural_person(tenant_id=1, user_id=12)
    await observation.daily_receipt(first, conversation(11), 101, 100, "success", clock)
    await observation.daily_receipt(first, conversation(11), 101, 100, "success", None)
    await observation.daily_receipt(second, conversation(12), 202, 201, "success", None)
    await observation.daily_receipt(first, conversation(12), 999, 998, "success", None)
    captured = datetime.now(UTC).replace(tzinfo=None)
    for key, user, message_id in (("owned-file", 12, 202), ("foreign-file", 11, 202)):
        await runtime.insert_events(
            [
                BoardRuntimeEvent(
                    id=key,
                    run_id=key,
                    kind="file",
                    status="success",
                    tenant_id=1,
                    user_id=user,
                    asset_id="workbench",
                    output_source="workbench",
                    terminal_message_id=message_id,
                    occurred_at=captured,
                )
            ]
        )
    async with employee_db() as db:
        db.add(
            BoardRating(
                tenant_id=1, user_id=12, message_id=202, rating=2, rated_at=datetime.now(UTC).replace(tzinfo=None)
            )
        )
        await db.commit()
        rows = (
            await db.exec(
                select(BoardRuntimeEvent)
                .where(BoardRuntimeEvent.kind == "employee")
                .order_by(BoardRuntimeEvent.terminal_message_id)
            )
        ).all()
        assert (await db.get(BoardRuntimeEvent, "owned-file")).asset_id == "workbench-dept-2"
        assert (await db.get(BoardRuntimeEvent, "foreign-file")).asset_id == "workbench"
        assert [(r.asset_id, r.department_id, r.active_seconds) for r in rows] == [
            ("workbench-dept-2", 2, 5),
            ("workbench-dept-2", 2, None),
        ]
        assets = await workbench_employees.workbench_assets(db, 1, await board_departments(db, 1))
        assert [(a["id"], a["name"]) for a in assets] == [("assistant:workbench-dept-2", "人资部小助手")]
    end = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=1)
    rating = await feedback.satisfaction(1, None, end)
    assert (rating["successful"], rating["negative"], rating["positive_rate"]) == (2, 1, 0.5)
    hours = await work_records.work_hour_page(1, None, end, 0, 20)
    assert (hours["total"], hours["timed_runs"], hours["active_seconds"]) == (2, 1, 5)
    assert all(row["employee_name"] == "人资部小助手" for row in hours["data"])


async def test_task_clock_excludes_parking_and_stale_cross_tenant_sessions(employee_db, monkeypatch):
    monkeypatch.setattr(observation.MessageSessionDao, "async_get_one", AsyncMock(return_value=conversation(12)))
    version = SimpleNamespace(tenant_id=1, id="sv", user_id=12, session_id="chat", status="in_progress", api_meta=None)
    key = observation.run_key(1, "task", "sv")
    # A task may park for hours between two short working segments.
    now = datetime.now(UTC).replace(tzinfo=None)
    async with employee_db() as db:
        db.add_all(
            [
                BoardRuntimeEvent(
                    id=ident,
                    run_id=key,
                    user_id=12,
                    tenant_id=1,
                    asset_id="workbench-dept-2",
                    kind="workbench-segment",
                    status="ended",
                    active_seconds=secs,
                    started_at=at,
                    occurred_at=at + timedelta(seconds=secs),
                )
                for ident, secs, at in (("before", 7, now - timedelta(hours=3)), ("after", 5, now))
            ]
        )
        await db.commit()
    with tenant_execution_scope(1):
        await observation.task_receipt(version, SimpleNamespace(id=303))
        version.status = "completed"
        await observation.task_receipt(version, SimpleNamespace(id=303))
        await observation.task_receipt(version, SimpleNamespace(id=303))
        version.tenant_id = 2
        await observation.task_receipt(version, SimpleNamespace(id=304))
    async with employee_db() as db:
        terminals = (await db.exec(select(BoardRuntimeEvent).where(BoardRuntimeEvent.kind == "employee"))).all()
        assert [(r.run_id, r.terminal_message_id, r.active_seconds) for r in terminals] == [(key, 303, 12)]


async def test_open_api_task_is_excluded_even_with_personal_conversation(monkeypatch):
    from bisheng.linsight.domain.services.unattended_run import OPEN_API_CHANNEL

    monkeypatch.setattr(observation.MessageSessionDao, "async_get_one", AsyncMock(return_value=conversation(11)))
    version = SimpleNamespace(
        tenant_id=1,
        session_id="personal",
        user_id=11,
        api_meta={"channel": OPEN_API_CHANNEL, "run_id": "r", "thread_id": "t"},
    )
    with tenant_execution_scope(1):
        assert await observation.task_subject(version) is None


@pytest.mark.parametrize("meta", [None, {"run_id": "r"}, {"run_id": "r", "thread_id": "t"}])
async def test_active_task_stream_passes_outputs_through_and_saves_its_measurement(employee_db, monkeypatch, meta):
    monkeypatch.setattr(observation.MessageSessionDao, "async_get_one", AsyncMock(return_value=conversation(11)))
    ticks = iter([10, 12, 23, 28])
    monkeypatch.setattr(
        observation, "BoardObservation", lambda asset, user: BoardObservation(asset, user, clock=ticks.__next__)
    )

    class Agent:
        async def astream(self, data, *, config, **kwargs):
            (clock,) = config["callbacks"]
            clock.on_tool_start(None, "", run_id="wait")
            clock.on_tool_end(None, run_id="wait")
            yield data

    version = SimpleNamespace(
        tenant_id=1, id="live-sv", session_id="personal", user_id=11, status="completed", api_meta=meta
    )
    with tenant_execution_scope(1):
        assert [x async for x in observation.task_stream(Agent(), version, "saved answer", config={})] == [
            "saved answer"
        ]
        await observation.task_receipt(version, SimpleNamespace(id=307))
    async with employee_db() as db:
        row = await db.get(BoardRuntimeEvent, observation.run_key(1, "task", "live-sv"))
        assert (row.status, row.active_seconds, row.asset_id, row.terminal_message_id) == (
            "success",
            7,
            "workbench-dept-2",
            307,
        )


async def test_daily_personal_skill_usage_is_per_saved_turn_without_content(employee_db, monkeypatch, tmp_path):
    from bisheng.common.board_observation import observe_workbench_skill_reads
    from bisheng.company_board.domain.repositories import subjects
    from bisheng.company_board.domain.services.drilldown_range import BEIJING, resolve_drilldown_window
    from bisheng.linsight.domain.services.workspace_backend import WorkspaceBackend
    from bisheng.workstation.domain.services import direct_run_turn
    from bisheng.workstation.domain.services.run_projector_direct import DirectRunProjector

    monkeypatch.setattr(subjects, "get_async_db_session", employee_db)
    backend = WorkspaceBackend(svid="daily", minio=SimpleNamespace(bucket="bisheng"), file_dir=str(tmp_path))
    backend.skill_snapshot = [{"name": "mine", "skill_id": 9, "owner_user_id": 11, "tenant_id": 1}]
    monkeypatch.setattr(backend, "_skill_enabled", AsyncMock(return_value=True))
    backend._cache_write("skills/mine/SKILL.md", b"Private instructions")
    person = SessionSubject.natural_person(tenant_id=1, user_id=11)
    chat = conversation(11)
    chat.chat_id = "chat"
    seen = []
    for msg in (51, 52, 53):
        run = f"run-{msg}"
        projector = DirectRunProjector(
            run_id=run, conversation_id=chat.chat_id, user_id=11, sender="model", subject=person,
            conversation=chat, question_message_id=msg - 1,
        )
        turn = direct_run_turn.open_turn(chat.chat_id, run)
        try:
            turn.observation = BoardObservation("workbench", 11)
            turn.observation.start()
            with observe_workbench_skill_reads(1, turn.observation):
                if msg != 51:  # Merely mounting a skill is not usage.
                    for _ in range(2):
                        assert (await backend.aread("/skills/mine/SKILL.md")).file_data
                    seen.append(next(iter(turn.observation.facts.values()))[1])
            await projector._record_board_turn(SimpleNamespace(id=msg, user_id=11), error=None, stopped=False)
        finally:
            direct_run_turn.close_turn(run, turn)
    window = resolve_drilldown_window("all", datetime.now(BEIJING) + timedelta(seconds=1))
    for tenant, details, expected in [(1, False, 2), (1, True, 2), (2, True, 0)]:
        usage = await subjects.asset_activity(
            tenant, "skill:9", None, window.utc_end, "", details, "", "", 1, window
        )
        assert sum(row["entered"] or 0 for row in usage["series"]) == expected
        assert usage["last"] == (seen[-1] if expected else None)
        assert usage["known"] == bool(expected)
        assert not usage["rows"] and usage["latest"] is None
        assert "Private instructions" not in str(usage)


async def test_repeated_task_segments_project_each_skill_once_for_the_board(employee_db, monkeypatch, tmp_path):
    from bisheng.company_board.domain.repositories import subjects
    from bisheng.linsight.domain.services.workspace_backend import WorkspaceBackend

    monkeypatch.setattr(observation.MessageSessionDao, "async_get_one", AsyncMock(return_value=conversation(11)))
    monkeypatch.setattr(subjects, "get_async_db_session", employee_db)
    backend = WorkspaceBackend(svid="task", minio=SimpleNamespace(bucket="bisheng"), file_dir=str(tmp_path))
    # Old session snapshots did not store tenant_id.
    backend.skill_snapshot = [
        {"name": "html-report", "skill_id": 5, "owner_user_id": 0},
        {"name": "personal-report", "skill_id": 7, "owner_user_id": 11, "tenant_id": 1},
    ]
    monkeypatch.setattr(backend, "_skill_enabled_sync", lambda skill_id: True)
    backend._cache_write("skills/html-report/SKILL.md", b"Instructions")
    backend._cache_write("skills/html-report/examples.md", b"Examples")
    backend._cache_write("skills/personal-report/SKILL.md", b"Private instructions")

    class Agent:
        async def astream(self, *, config):
            assert backend.read("/skills/html-report/examples.md").file_data
            assert backend.read("/skills/html-report/SKILL.md").file_data
            assert backend.read("/skills/personal-report/SKILL.md").file_data
            yield "done"

    version = SimpleNamespace(
        tenant_id=1, id="skill-task", session_id="personal", user_id=11, api_meta={"run_id": "r", "thread_id": "t"}
    )
    with tenant_execution_scope(1):
        for _ in range(2):
            assert [x async for x in observation.task_stream(Agent(), version, config={})] == ["done"]

    async with employee_db() as db:
        rows = (await db.exec(select(BoardRuntimeEvent).where(BoardRuntimeEvent.kind == "skill"))).all()
        assert sorted((row.asset_id, row.status, row.department_id) for row in rows) == [
            ("5", "entered", 2),
            ("7", "entered", 2),
        ]
        assert {row.run_id for row in rows} == {observation.run_key(1, "task", version.id)}
    record = rows[0]
    start = record.occurred_at - timedelta(hours=1)
    end = record.occurred_at + timedelta(hours=1)
    usage = await subjects.asset_activity(1, "skill:7", start, end, "", False, "", "", 1)
    assert usage["known"] and usage["series"][0]["entered"] == 1


async def test_completed_task_followup_has_its_own_hours_and_one_shared_rating(employee_db, monkeypatch):
    monkeypatch.setattr(observation.MessageSessionDao, "async_get_one", AsyncMock(return_value=conversation(11)))
    ticks = iter([0, 7, 50, 55, 340, 348])
    monkeypatch.setattr(
        observation, "BoardObservation", lambda asset, user: BoardObservation(asset, user, clock=ticks.__next__)
    )

    class Agent:
        async def astream(self, *, config):
            yield "done"

    version = SimpleNamespace(
        tenant_id=1, id="continued-sv", session_id="personal", user_id=11, status="completed", api_meta=None
    )
    msg = SimpleNamespace(id=308)
    with tenant_execution_scope(1):
        assert [x async for x in observation.task_stream(Agent(), version, config={})] == ["done"]
        await observation.task_receipt(version, msg)
        boundary = datetime.now(UTC).replace(tzinfo=None)
        context = observation.bind_task_round(version.id, None)
        try:
            await observation.remember_task_round(version)
            assert [x async for x in observation.task_stream(Agent(), version, config={})] == ["done"]
        finally:
            observation.accepted_task_round.reset(context)
        assert [x async for x in observation.task_stream(Agent(), version, config={})] == ["done"]
        await observation.task_receipt(version, msg)
        await observation.task_receipt(version, msg)
    async with employee_db() as db:
        db.add(
            BoardRating(
                tenant_id=1, user_id=11, message_id=308, rating=2, rated_at=datetime.now(UTC).replace(tzinfo=None)
            )
        )
        await db.commit()
    end = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=1)
    initial = await work_records.work_hour_page(1, None, boundary, 0, 20)
    followup = await work_records.work_hour_page(1, boundary, end, 0, 20)
    assert (initial["total"], initial["active_seconds"], followup["total"], followup["active_seconds"]) == (1, 7, 1, 13)
    rate = await feedback.satisfaction(1, None, end)
    assert (rate["successful"], rate["linked"], rate["negative"], rate["positive_rate"]) == (2, 1, 1, 0)
    followup_rate = await feedback.satisfaction(1, boundary, end)
    assert (followup_rate["successful"], followup_rate["linked"], followup_rate["negative"]) == (1, 0, 0)
    day = (end + timedelta(hours=8)).date()
    _, events = await scene_usage.scene_inputs(1, None, end)
    scene = SimpleNamespace(id="hr", kind="scene", name="人事", effective_date=day, department_id=2, parent_id=None)
    employee = "assistant:workbench-dept-2"
    (row,) = reconcile_scenes([scene], {employee: [("hr", day, None)]}, {"hr": {employee}}, events, day, day, day, day)
    assert (row["month"], row["month_evaluable"], row["month_negative"], row["month_positive_rate"]) == (2, 1, 1, 0)


async def test_preparation_failure_and_followup_files_keep_accepted_round_identity(employee_db, monkeypatch):
    from bisheng.company_board.domain.services.deliveries import (
        SessionDelivery,
        file_event_id,
        record_session_deliveries,
    )
    from bisheng.linsight.domain import task_exec as te
    from bisheng.linsight.worker import encode_queue_item, parse_queue_item

    version = SimpleNamespace(
        id="multi-round", tenant_id=1, user_id=11, session_id="chat", status="completed", api_meta=None
    )
    msg = SimpleNamespace(id=770)
    task = te.LinsightWorkflowTask()
    monkeypatch.setattr(te.MessageSessionDao, "async_get_one", AsyncMock(return_value=conversation(11)))
    monkeypatch.setattr(te, "ensure_linsight_permission_runtime", AsyncMock())
    monkeypatch.setattr(te.LinsightSessionVersionDao, "get_by_id", AsyncMock(return_value=version))
    monkeypatch.setattr(te, "LinsightStateMessageManager", lambda _: AsyncMock())
    monkeypatch.setattr(type(te.settings), "aget_all_config", AsyncMock(return_value={}))

    @asynccontextmanager
    async def lock():
        yield

    task._acquire_session_run_lock = lock
    task._get_session_model = AsyncMock(return_value=version)
    for name in (
        "_restore_tenant_context",
        "_start_termination_monitor",
        "_ensure_session_pseudo_task",
        "_ingest_pending_attachments",
        "_init_file_directory",
        "_cleanup_resources",
        "_terminate_unfinished_tasks",
        "_persist_report_citations",
    ):
        setattr(task, name, AsyncMock(return_value=None))
    task._get_round_llm = AsyncMock(side_effect=RuntimeError("model setup failed"))

    async def persist(model):
        await observation.task_receipt(model, msg)
        return msg

    monkeypatch.setattr(te.linsight_execute_utils, "persist_task_turn_message", persist)

    async def finish(model, question):
        model.status = "completed"
        model.output_result = {
            "final_files": [
                {
                    "file_name": "result.pdf",
                    "object_path": f"/formal/{question}.pdf",
                    "produced_at": datetime.now(UTC).isoformat(),
                }
            ]
        }
        await task._persist_completed_task_turn(model)

    with tenant_execution_scope(1):
        await finish(version, "initial")
        # The accepted queue item is replayed with its original token, even if no model ever started.
        failed = parse_queue_item(encode_queue_item(version.id, continue_question="fail"))
        for _ in range(2):
            await task.async_continue(version.id, "fail", 1, turn_token=failed["turn_token"])
        task._get_round_llm.assert_awaited_once()
        async with employee_db() as db:
            db.add(Department(id=5, tenant_id=1, dept_id="finance", name="财务部", parent_id=1))
            (await db.get(UserDepartment, 11)).department_id = 5
            await db.commit()
        task._continue_workflow = finish
        followup = parse_queue_item(encode_queue_item(version.id, continue_question="followup"))
        assert followup["turn_token"] != failed["turn_token"]
        for _ in range(2):
            await task.async_continue(version.id, "followup", 1, turn_token=followup["turn_token"])
        # Legacy session-version files cannot choose among multiple rounds sharing this reply.
        await record_session_deliveries(
            source="workbench",
            tenant_id=1,
            user_id=11,
            asset_id="workbench",
            run_id=version.id,
            message_id=msg.id,
            files=[SessionDelivery(object_path="/formal/legacy.pdf", filename="legacy.pdf")],
        )

    async with employee_db() as db:
        records = (await db.exec(select(BoardRuntimeEvent))).all()
    runs = [r for r in records if r.kind == "employee"]
    assert len(runs) == 3
    assert sorted((r.status, r.department_id) for r in runs) == [("failed", 2), ("success", 2), ("success", 5)]
    assert all(r.active_seconds is None for r in runs)
    files = {r.id: r for r in records if r.kind == "file"}
    assert len(files) == 3
    for filename, dept in (("initial", 2), ("followup", 5), ("legacy", None)):
        file = files[file_event_id(1, sha256(f"/formal/{filename}.pdf".encode()).hexdigest())]
        assert file.terminal_message_id == msg.id
        if dept:
            owner = next(r for r in runs if r.department_id == dept and r.status == "success")
            assert (file.run_id, file.asset_id, file.department_id) == (owner.run_id, owner.asset_id, dept)
        else:
            assert (file.run_id, file.asset_id, file.department_id) == (version.id, "workbench", None)
