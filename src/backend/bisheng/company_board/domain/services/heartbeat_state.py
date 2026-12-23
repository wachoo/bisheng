"""One timestamped piece of evidence per current asset. Times are naive UTC in storage."""

from datetime import UTC, timedelta

from bisheng.company_board.domain.models.heartbeat import AssetPulse

INTERVAL = timedelta(minutes=5)
RECHECK = timedelta(seconds=30)
EXPIRES = timedelta(minutes=12)
CONFIRM_WINDOW = timedelta(seconds=90)


def _success(event):
    return event.status == "success" or (event.kind == "skill" and event.status == "entered")


def evidence_for(events):
    latest = {}
    for event in events:
        prefix = "assistant" if event.kind == "employee" else event.kind
        key = f"{prefix}:{event.asset_id}"
        previous = latest.get(key)
        # Equal database timestamps cannot establish that success followed an error.
        if not previous or (event.occurred_at, not _success(event)) > (previous.occurred_at, not _success(previous)):
            latest[key] = event
    return latest


def valid_success(event, old, target, now):
    if not event or not _success(event) or not now - INTERVAL < event.occurred_at <= now:
        return False
    if old and (
        old.generation != target.generation
        or old.fingerprint != target.fingerprint
        or event.occurred_at <= old.attempted_at
        or event.id == old.event_id
    ):
        return False
    # Without an activation boundary we cannot credit an earlier release.
    return (
        target.effective_since is not None
        and event.started_at is not None
        and target.effective_since < event.started_at <= event.occurred_at
    )


def expired(pulse, now):
    limit = CONFIRM_WINDOW if pulse.status == "checking" else EXPIRES
    return now - pulse.checked_at > limit


def decide(tenant, key, target, old, now, *, result=None, event=None):
    if old and (old.generation != target.generation or old.fingerprint != target.fingerprint):
        old = None
    at = event.occurred_at if event else now
    reachable = True if event else result.reachable
    since = None
    if reachable is True:
        status = "normal"
    elif reachable is None:
        status = "unknown"
    else:
        if old and not expired(old, now) and old.status in ("checking", "abnormal"):
            if old.status == "checking" and now < old.due_at:
                return old
            since, status = old.abnormal_since, "abnormal"
        else:
            since, status = now, "checking"
    return AssetPulse(
        tenant_id=tenant,
        asset_key=key,
        generation=target.generation,
        fingerprint=target.fingerprint,
        status=status,
        reason="recent_success" if event else result.reason,
        evidence_type="run" if event else target.scope,
        attempted_at=now,
        checked_at=at,
        abnormal_since=since,
        last_reachable_at=at if reachable else (old.last_reachable_at if old else None),
        due_at=now + (RECHECK if status == "checking" else INTERVAL),
        event_id=event.id if event else None,
        latency_ms=None if event else result.latency_ms,
        http_status=None if event else result.http_status,
    )


def iso(value):
    return value.replace(tzinfo=UTC).isoformat() if value else None


def present(row, now):
    stale = row and expired(row, now)
    return {
        "status": row.status if row and not stale else "unknown",
        "reason": ("stale" if stale else row.reason) if row else "pending",
        "evidence_type": row.evidence_type if row else "unknown",
        "checked_at": iso(row.checked_at) if row else None,
        "last_reachable_at": iso(row.last_reachable_at) if row else None,
        "abnormal_since": iso(row.abnormal_since) if row and not stale else None,
        "latency_ms": row.latency_ms if row else None,
        "http_status": row.http_status if row else None,
    }
