"""Regression cases for the board-only repair, with real SQL transactions and fake telemetry."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, text
from sqlmodel import Session, select

from bisheng.core.context.tenant import tenant_execution_scope
from scripts import repair_board_tokens as repair

START = datetime(2026, 11, 30, 16)
NOW = datetime(2026, 12, 21)
BOARD, CALL = repair.BOARD, repair.CALL


class Telemetry:
    def __init__(self):
        self.events = []
        self.queries = 0
        self.partial = False

    def options(self, **kwargs):
        return self

    def search(self, *, index, body):
        assert index == "base_telemetry_events"
        filters = body["query"]["bool"]["filter"]
        tenant = filters[1]["term"]["user_context.tenant_id"]
        ids = filters[2]["terms"]["event_data.model_invoke_request_id"]
        assert len(ids) <= 250
        self.queries += 1
        hits = [
            {"_source": record}
            for record in self.events
            if record["user_context"]["tenant_id"] == tenant and record["event_data"]["model_invoke_request_id"] in ids
        ]
        return {
            "_shards": {"failed": 0},
            "timed_out": self.partial,
            "hits": {"total": {"value": len(hits)}, "hits": hits},
        }


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    BOARD.create(engine)
    CALL.create(engine)
    try:
        yield engine, Telemetry()
    finally:
        engine.dispose()


def seed(db, key, raw=(360, 548), final=(24, 70), tenant=1, model=7, at=START, user=None):
    engine, es = db
    user = key if user is None else user
    common = {"tenant_id": tenant, "user_id": user, "input_tokens": raw[0], "output_tokens": raw[1]}
    with engine.begin() as c:
        c.execute(
            BOARD.insert().values(
                **common, id=str(key), run_id="turn", asset_id="demo", kind="model", status="metered", occurred_at=at
            )
        )
        c.execute(
            CALL.insert().values(
                **common,
                request_id=str(key),
                source_type="assistant",
                source_id="demo",
                session_id="s",
                model_id=model,
                usage_month="2026-12",
                status="SUCCEEDED",
                usage_source="PROVIDER",
                ended_at=at,
                total_tokens=sum(raw),
                policy_version=1,
                event_version=1,
                quota_epoch=1,
            )
        )
    es.events.append(
        {
            "user_context": {"tenant_id": tenant, "user_id": user},
            "event_data": {
                "model_invoke_request_id": str(key),
                "model_invoke_app_type": "assistant",
                "model_invoke_app_id": "demo",
                "model_invoke_model_id": model,
                "model_invoke_status": "success",
                "model_invoke_end_time": int(at.replace(tzinfo=UTC).timestamp()),
                "model_invoke_is_stream": True,
                "model_invoke_input_token": final[0],
                "model_invoke_output_token": final[1],
                "model_invoke_total_token": sum(final),
            },
        }
    )


def command(db, path=None, *, mode=None, checksum=None, tenant=1, model=7):
    cli = ["--tenant-id", str(tenant), "--start", "2026-12-01", "--end", "2027-01-01"]
    if model:
        cli.extend(["--model-id", str(model)])
    if path:
        cli.extend(["--plan", str(path)])
    if mode:
        cli.extend([mode, "--sha256", checksum])
    args = repair.parse_args(cli)
    with tenant_execution_scope(tenant), Session(db[0]) as session, session.begin():
        return repair.run(args, session, db[1], NOW)


def tokens(db, table=BOARD):
    with db[0].connect() as c:
        return c.execute(
            select(table.c.input_tokens, table.c.output_tokens).order_by(table.c.user_id, table.c.tenant_id)
        ).all()


def test_cumulative_and_repeat_apply_idempotency_and_rollback_without_es(db, tmp_path):
    seed(db, 1)
    seed(db, 2, raw=(48, 140))
    seed(db, 3, raw=(48, 140), tenant=2, user=2)
    seed(db, 4, model=8)
    initial = tokens(db)
    assert command(db, model=None)["candidates"] == 3
    plan = tmp_path / "review.json"
    result = command(db, plan)
    assert result["candidates"] == 2 and result["before"] == 908 + 188 and result["after"] == 188
    assert result["stats"] == {"model_7_cumulative": 1, "model_7_repeated": 1, "other_model": 1}
    assert tokens(db) == initial
    with pytest.raises(FileExistsError):
        command(db, plan)
    sha = result["sha256"]
    assert command(db, plan, mode="--apply", checksum=sha)["updated"] == 2
    assert tokens(db) == [(24, 70), (24, 70), *initial[2:]]
    assert tokens(db, CALL) == initial
    db[1].events.clear()
    assert command(db, plan, mode="--apply", checksum=sha)["updated"] == 0
    assert command(db, plan, mode="--rollback", checksum=sha)["updated"] == 2
    assert command(db, plan, mode="--rollback", checksum=sha)["updated"] == 0
    assert tokens(db) == tokens(db, CALL) == initial


def test_match_only_when_unique_in_both_directions_even_across_interval_boundary(db):
    seed(db, 1)
    seed(db, 2, user=1, model=8, at=START - timedelta(seconds=1))
    seed(db, 3)
    seed(db, 4, user=3, at=START - timedelta(seconds=2))
    with db[0].begin() as c:
        c.execute(CALL.update().where(CALL.c.request_id == "3").values(ended_at=START - timedelta(seconds=1)))
    # Two calls match event 1. Call 3 has a second matching board row just outside the requested interval.
    result = command(db)
    assert result["stats"] == {"ambiguous": 2} and not db[1].queries


def test_skip_uncertain_and_missing_evidence(db):
    seed(db, 1, raw=(24, 70))
    seed(db, 2, raw=(200, 9), final=(100, 7))
    seed(db, 3, raw=(361, 548))
    for key in range(4, 10):
        seed(db, key)
    events = db[1].events
    events[3]["event_data"]["model_invoke_is_stream"] = False
    events[4]["event_data"]["model_invoke_total_token"] = 0
    events[5]["user_context"]["tenant_id"] = 2
    events.append(events[6])
    with db[0].begin() as c:
        c.execute(CALL.update().where(CALL.c.request_id == "8").values(usage_source="RECONCILED"))
        c.execute(CALL.update().where(CALL.c.request_id == "9").values(tenant_id=2))
    result = command(db)
    assert result["candidates"] == 0
    assert result["stats"] == {
        "model_7_uncertain": 2,
        "model_7_unchanged": 1,
        "model_7_missing_log": 1,
        "model_7_multiple_logs": 1,
        "model_7_not_verified_stream": 1,
        "model_7_invalid_receipt": 1,
        "no_call": 1,
        "unconfirmed_call": 1,
    }


def test_binding_plan_and_live_evidence(db, tmp_path):
    seed(db, 1)
    path = tmp_path / "batch"
    sha = command(db, path)["sha256"]
    for opts in ({"tenant": 2}, {"model": 8}):
        with pytest.raises(ValueError, match="Wrong"):
            command(db, path, mode="--apply", checksum=sha, **opts)
    original = path.read_bytes()
    plan = json.loads(original)
    plan["changes"][0]["after"] = [1, 1]
    path.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="checksum"):
        command(db, path, mode="--apply", checksum=sha)
    with pytest.raises(ValueError, match="evidence"):
        command(db, path, mode="--apply", checksum=repair.digest(path.read_bytes()))
    path.write_bytes(original)
    db[1].partial = True
    with pytest.raises(ValueError, match="Incomplete"):
        command(db, path, mode="--apply", checksum=sha)
    db[1].partial = False
    db[1].events.clear()
    with pytest.raises(ValueError, match="evidence"):
        command(db, path, mode="--apply", checksum=sha)
    assert tokens(db) == [(360, 548)]


def test_interrupt_rolls_back_prior_batches_and_retry_checks_current_values(db, tmp_path, monkeypatch):
    monkeypatch.setattr(repair, "BATCH", 1)
    seed(db, 1)
    seed(db, 2)
    path = tmp_path / "batch"
    sha = command(db, path)["sha256"]
    writes = 0

    def interrupt(conn, cursor, statement, params, context, many):
        nonlocal writes
        if statement.startswith("UPDATE"):
            writes += 1
            if writes == 2:
                raise KeyboardInterrupt

    event.listen(db[0], "before_cursor_execute", interrupt)
    with pytest.raises(KeyboardInterrupt):
        command(db, path, mode="--apply", checksum=sha)
    event.remove(db[0], "before_cursor_execute", interrupt)
    assert tokens(db) == [(360, 548)] * 2
    assert command(db, path, mode="--apply", checksum=sha)["updated"] == 2
    with db[0].begin() as c:
        c.execute(text("UPDATE board_runtime_event SET output_tokens=99 WHERE tenant_id=1 AND id='2'"))
    with pytest.raises(ValueError, match="Stored tokens"):
        command(db, path, mode="--rollback", checksum=sha)
    assert tokens(db) == [(24, 70), (24, 99)]


@pytest.mark.parametrize("late_neighbor", [False, True])
def test_concurrent_call_change_aborts_entire_batch(db, tmp_path, monkeypatch, late_neighbor):
    seed(db, 1)
    seed(db, 2)
    path = tmp_path / "batch"
    sha = command(db, path)["sha256"]
    original = repair.read_batch

    def changed(session, *args, lock=False):
        if lock:
            if late_neighbor:
                session.connection().execute(
                    BOARD.insert().values(
                        tenant_id=1,
                        user_id=1,
                        id="late",
                        run_id="turn",
                        asset_id="demo",
                        kind="model",
                        status="metered",
                        occurred_at=START + timedelta(microseconds=331337),
                        input_tokens=360,
                        output_tokens=548,
                    )
                )
            else:
                session.connection().execute(
                    CALL.update().where(CALL.c.tenant_id == 1, CALL.c.request_id == "1").values(status="CANCELLED")
                )
        return original(session, *args, lock=lock)

    monkeypatch.setattr(repair, "read_batch", changed)
    with pytest.raises(ValueError, match="while validating"):
        command(db, path, mode="--apply", checksum=sha)
    assert tokens(db) == [(360, 548)] * 2


@pytest.mark.parametrize(
    "extra",
    [
        ["--apply"],
        ["--rollback"],
        ["--plan", "unsafe.json"],
        ["--apply", "--model-id", "1", "--plan", "unsafe.json"],
        ["--rollback", "--apply", "--model-id", "1", "--plan", "unsafe.json", "--sha256", "fake"],
    ],
)
def test_require_explicit_scope_and_digest(extra):
    with pytest.raises(SystemExit):
        repair.parse_args(["--tenant-id", "1", "--start", "2026-12-01", "--end", "2027-01-01", *extra])


@pytest.mark.parametrize("n", [250, 500])
def test_bounded_round_trips_and_no_op(db, tmp_path, n):
    for key in range(n):
        seed(db, key)
    path = tmp_path / "batch"
    metrics = []

    def count(conn, cursor, statement, params, context, many):
        metrics.append(statement.split()[0])

    event.listen(db[0], "before_cursor_execute", count)
    sha = command(db, path)["sha256"]
    batches = n // 250
    assert metrics == ["SELECT", "SELECT"]
    assert db[1].queries == batches
    metrics.clear()
    assert command(db, path, mode="--apply", checksum=sha)["updated"] == n
    assert metrics.count("UPDATE") == batches and len(metrics) == 2 + 5 * batches
    assert db[1].queries == 2 * batches
    metrics.clear()
    assert command(db, path, mode="--apply", checksum=sha)["updated"] == 0
    assert metrics == ["SELECT"] * 2 * batches
    metrics.clear()
    assert command(db, path, mode="--rollback", checksum=sha)["updated"] == n
    assert len(metrics) == 5 * batches and db[1].queries == 2 * batches
    metrics.clear()
    db[1].events.clear()
    result = command(db)
    assert result["stats"] == {"model_7_missing_log": n}
    assert metrics == ["SELECT", "SELECT"] and db[1].queries == 3 * batches
    event.remove(db[0], "before_cursor_execute", count)


def test_check_source_and_terminal_times(db):
    for k in range(1, 11):
        seed(db, k, at=START + timedelta(seconds=1, microseconds=870000))
    events = db[1].events
    events[0]["event_data"]["model_invoke_app_id"] = "other"
    events[6]["event_data"]["model_invoke_end_time"] += 1
    with db[0].begin() as conn:
        conn.execute(CALL.update().where(CALL.c.tenant_id == 1, CALL.c.request_id == "2").values(source_id="other"))
        conn.execute(CALL.update().where(CALL.c.tenant_id == 1, CALL.c.request_id == "3").values(ended_at=START))
        conn.execute(
            CALL.update()
            .where(CALL.c.tenant_id == 1, CALL.c.request_id == "8")
            .values(ended_at=START + timedelta(seconds=2))
        )
        for n, mode, source in [
            (4, "daily_chat", "daily_chat"),
            (5, "linsight", "a" * 32),
            (6, "workflow", "workflow"),
            (9, "linsight", "linsight"),
            (10, "linsight", "unrelated"),
        ]:
            conn.execute(
                BOARD.update().where(BOARD.c.tenant_id == 1, BOARD.c.id == str(n)).values(output_source="workbench")
            )
            conn.execute(
                CALL.update()
                .where(CALL.c.tenant_id == 1, CALL.c.request_id == str(n))
                .values(source_type=mode, source_id=source, ended_at=START + timedelta(microseconds=10000))
            )
            events[n - 1]["event_data"].update(
                model_invoke_app_type=mode,
                model_invoke_app_id=mode,
                model_invoke_end_time=int(START.replace(tzinfo=UTC).timestamp()),
            )
    result = command(db)
    assert result["stats"] == {"model_7_not_verified_stream": 3, "unconfirmed_call": 3, "model_7_cumulative": 4}


def test_correction_cannot_be_matched_again_to_a_different_call(db, tmp_path):
    seed(db, 1)
    path = tmp_path / "batch"
    sha = command(db, path)["sha256"]
    seed(db, 2, user=1, raw=(24, 70), final=(12, 35))
    with db[0].begin() as conn:
        conn.execute(BOARD.update().where(BOARD.c.tenant_id == 1, BOARD.c.id == "2").values(status="failed"))
    assert command(db)["stats"] == {"target_collision": 1}
    with pytest.raises(ValueError, match="while validating"):
        command(db, path, mode="--apply", checksum=sha)
    assert tokens(db)[0] == (360, 548)
