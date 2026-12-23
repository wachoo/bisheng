from datetime import datetime, timedelta
from types import SimpleNamespace

from bisheng.company_board.domain.services.heartbeat_state import (
    decide,
    evidence_for,
    present,
    valid_success,
)

NOW = datetime(2026, 12, 22, 7, 10)
TARGET = SimpleNamespace(generation="v1", fingerprint="site", scope="site", effective_since=NOW - timedelta(days=1))


def check(old=None, reachable=False, seconds=0, target=TARGET):
    result = SimpleNamespace(reachable=reachable, reason="timeout", latency_ms=12, http_status=None)
    return decide(1, "tool:1", target, old, NOW + timedelta(seconds=seconds), result=result)


def test_failure_confirmation_recovery_and_unknown():
    first = check()
    assert first.status == "checking"
    assert first.due_at == NOW + timedelta(seconds=30)
    assert check(first, seconds=5).status == "checking"
    down = check(first, seconds=31)
    assert down.status == "abnormal" and down.abnormal_since == NOW
    assert check(down, True, 60).status == "normal"
    assert check(first, None, 31).status == "unknown"
    assert check(first, seconds=91).status == "checking"
    assert present(first, NOW + timedelta(seconds=91))["status"] == "unknown"
    assert present(down, NOW + timedelta(minutes=13))["reason"] == "stale"
    assert present(None, NOW)["status"] == "unknown"


def test_changed_target_and_real_success():
    old = check()
    changed = SimpleNamespace(**{**vars(TARGET), "generation": "v2"})
    assert check(old, seconds=30, target=changed).status == "checking"
    event = SimpleNamespace(
        id="r", started_at=NOW, occurred_at=NOW + timedelta(seconds=2), status="success", kind="tool"
    )
    assert valid_success(event, old, TARGET, NOW + timedelta(seconds=30))
    pulse = decide(1, "tool:1", TARGET, old, NOW + timedelta(seconds=30), event=event)
    assert pulse.status == "normal" and pulse.evidence_type == "run"
    assert pulse.checked_at == event.occurred_at
    assert not valid_success(event, pulse, TARGET, NOW + timedelta(seconds=31))
    assert not valid_success(event, old, changed, NOW + timedelta(seconds=30))
    assert not valid_success(event, None, TARGET, NOW + timedelta(minutes=6))
    event.started_at = TARGET.effective_since
    assert not valid_success(event, None, TARGET, NOW + timedelta(seconds=30))
    event.started_at = None
    assert not valid_success(event, None, TARGET, NOW + timedelta(seconds=30))
    event.status = "failed"
    assert not valid_success(event, old, TARGET, NOW + timedelta(seconds=30))


def test_real_events_are_typed_and_latest_failure_wins():
    event = SimpleNamespace(id="1", kind="employee", asset_id="a", status="success", started_at=NOW, occurred_at=NOW)
    error = SimpleNamespace(**{**vars(event), "status": "failed", "id": "2"})
    assert evidence_for([error, event])["assistant:a"].status == "failed"
    assert evidence_for([event, error])["assistant:a"].status == "failed"
    event.kind, event.status = "skill", "entered"
    assert valid_success(event, None, TARGET, NOW)
    event.kind = "tool"
    assert not valid_success(event, None, TARGET, NOW)
