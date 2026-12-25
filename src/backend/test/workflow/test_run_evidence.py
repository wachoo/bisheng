from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from redis.exceptions import RedisError

from bisheng.company_board.domain.services.heartbeat_state import evidence_for, valid_success
from bisheng.workflow.application import run_evidence
from test.workflow.memory_fixtures import import_worker_tasks


@pytest.fixture
def worker(monkeypatch):
    tasks = import_worker_tasks()
    flow = SimpleNamespace(
        name="test",
        tenant_id=7,
        status=2,
        flow_type=10,
        data={"nodes": [{"id": "published"}], "edges": [], "viewport": {}},
    )
    callback = Mock(unique_id="run")
    callback.get_workflow_data.return_value = {"nodes": [{"id": "published"}], "edges": []}
    callback.get_user_input.return_value = {"field": "private"}
    graph = Mock(workflow_id="wf", tenant_id=7)
    graph.run.return_value = (None, None)
    graph.status.return_value = "SUCCESS"
    graph.online_run_started_at = None
    monkeypatch.setattr(tasks, "_global_workflow", {})
    monkeypatch.setattr(tasks, "_online_memory_switch", lambda *_: False)
    monkeypatch.setattr(tasks, "_end_memory_turn", Mock())
    monkeypatch.setattr(tasks.FlowDao, "get_flow_by_id", lambda _: flow)
    monkeypatch.setattr(tasks, "Workflow", Mock(return_value=graph))
    monkeypatch.setattr(tasks, "RedisCallback", Mock(return_value=callback))
    monkeypatch.setattr(tasks.chat_credits, "billing_context", lambda **_: nullcontext())
    monkeypatch.setattr(tasks, "settings", Mock())
    monkeypatch.setattr(run_evidence, "get_redis_client", AsyncMock(return_value=callback.redis_client))
    from bisheng.core.context.tenant import tenant_execution_scope

    with tenant_execution_scope(7):
        yield SimpleNamespace(tasks=tasks, flow=flow, callback=callback, graph=graph, redis=callback.redis_client)


@pytest.mark.parametrize("wait_for_input", [True, False])
async def test_live_success_exempts_only_its_current_generation_and_round(worker, wait_for_input):
    if wait_for_input:
        worker.graph.status.return_value = "INPUT"
    worker.tasks._execute_workflow("run", "wf", "session", 42)
    if wait_for_input:
        worker.redis.set.assert_not_called()
        first_start = worker.graph.online_run_started_at
        worker.graph.status.side_effect = ["INPUT", "SUCCESS"]
        worker.tasks._continue_workflow("run", "wf", "session", 42)
        assert worker.graph.online_run_started_at == first_start
    worker.redis.set.assert_called_once()
    key, event = worker.redis.set.call_args.args
    assert worker.redis.set.call_args.kwargs == {"expiration": 300}
    assert event.status == "success" and "private" not in repr(event)
    worker.redis.amget = AsyncMock(return_value=[event])
    events = await run_evidence.recent_workflow_events(7, ["flow:wf", "assistant:wf"])
    worker.redis.amget.assert_awaited_once_with([key])
    fact = evidence_for(events)["flow:wf"]
    assert not await run_evidence.recent_workflow_events(8, ["flow:wf"])
    assert not await run_evidence.recent_workflow_events(7, ["flow:other"])
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    target = SimpleNamespace(effective_since=event.started_at - timedelta(seconds=1))
    assert valid_success(fact, None, target, now)
    assert not valid_success(fact, None, target, now + timedelta(minutes=5))
    target.effective_since = event.started_at
    assert not valid_success(fact, None, target, now)


@pytest.mark.parametrize("reason", ["preview", "offline", "no_session", "older_version", "debug"])
def test_non_live_execution_never_records(worker, reason):
    if reason == "offline":
        worker.flow.status = 1
    if reason == "older_version":
        worker.flow.data["nodes"] = [{"id": "new"}]
    worker.tasks._execute_workflow(
        "run",
        "wf",
        "" if reason == "no_session" else "session",
        42,
        skip_run_evidence=reason == "preview",
        memory_debug=reason == "debug",
    )
    worker.graph.run.assert_called_once()
    worker.redis.set.assert_not_called()


async def test_failed_terminal_or_cache_outage_cannot_supply_success(worker):
    worker.graph.status.return_value = "FAILED"
    worker.tasks._execute_workflow("run", "wf", "session", 42)
    assert worker.redis.set.call_args.args[1].status == "failed"
    worker.graph.status.return_value = "SUCCESS"
    worker.redis.set.side_effect = RedisError()
    worker.tasks._execute_workflow("run", "wf", "session", 42)
    assert worker.callback.set_workflow_status.call_args.args[0] == "SUCCESS"
    worker.redis.amget = AsyncMock(side_effect=RedisError())
    assert not await run_evidence.recent_workflow_events(7, ["flow:wf"])


@pytest.mark.parametrize("exit_type", ["run_error", "resume_error", "stop", "unexpected"])
def test_later_failed_terminal_replaces_success(worker, monkeypatch, exit_type):
    worker.tasks._execute_workflow("run", "wf", "session", 42)
    key, success = worker.redis.set.call_args.args
    assert success.status == "success"
    worker.graph.status.return_value = "INPUT"
    if exit_type == "run_error":
        worker.graph.run.side_effect = RuntimeError("failed")
    if exit_type == "unexpected":
        worker.graph.status.return_value = "unexpected"
    worker.tasks._execute_workflow("run", "wf", "session", 42)
    if exit_type == "resume_error":
        worker.graph.run.side_effect = RuntimeError("failed")
        worker.tasks._continue_workflow("run", "wf", "session", 42)
    if exit_type == "stop":
        monkeypatch.setattr(worker.tasks, "durable_workload_scope", lambda *_: nullcontext())
        worker.tasks.stop_workflow.run("run", "wf", "session", 42)
    last_key, failed = worker.redis.set.call_args.args
    assert last_key == key and failed.status == "failed"
    assert failed.id != success.id


async def test_scheduler_uses_completion_once_then_probes_again(worker, monkeypatch):
    from bisheng.company_board.domain.services import heartbeat
    from bisheng.company_board.domain.services.heartbeat_probes import ProbeResult, Target

    worker.tasks._execute_workflow("run", "wf", "session", 42)
    event = worker.redis.set.call_args.args[1]
    worker.redis.amget = AsyncMock(return_value=[event])
    key = "flow:wf"
    target = Target("current", "workflow-host", "service", event.started_at - timedelta(seconds=1))
    clock = event.occurred_at
    monkeypatch.setattr(heartbeat, "utcnow", lambda: clock)
    monkeypatch.setattr(heartbeat, "resolve_targets", AsyncMock(return_value={key: target}))
    monkeypatch.setattr(heartbeat, "probe", AsyncMock(return_value=ProbeResult(True, "reachable")))
    repo = SimpleNamespace(
        inventory=AsyncMock(return_value=[]),
        recent_events=AsyncMock(return_value=[]),
        snapshots=AsyncMock(return_value={}),
        persist=AsyncMock(),
    )
    monkeypatch.setattr(heartbeat, "repo", repo)
    await heartbeat.collect(7)
    heartbeat.probe.assert_not_awaited()
    pulse = repo.persist.await_args.args[1][key]
    assert (pulse.reason, pulse.event_id) == ("recent_success", event.id)
    repo.snapshots.return_value = {key: pulse}
    clock = pulse.due_at
    await heartbeat.collect(7)
    heartbeat.probe.assert_awaited_once_with(target)
