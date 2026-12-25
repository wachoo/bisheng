"""Scheduled observations. Request paths only read snapshots, never probe a URL."""

import asyncio
import os
from collections import defaultdict
from datetime import UTC, datetime

from loguru import logger

from bisheng.company_board.domain.repositories import heartbeat as repo
from bisheng.company_board.domain.services.heartbeat_probes import ProbeResult, probe, resolve_targets
from bisheng.company_board.domain.services.heartbeat_state import decide, evidence_for, valid_success
from bisheng.workflow.application.run_evidence import recent_workflow_events


def utcnow():
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


async def check_targets(groups):
    limits = defaultdict(lambda: asyncio.Semaphore(2))
    total = asyncio.Semaphore(20)
    results = {}

    async def run(fingerprint, target):
        async with limits[target.host or fingerprint], total:
            if asyncio.get_running_loop().time() < deadline:
                results[fingerprint] = (await probe(target), utcnow())

    # Bound a round so a single overloaded host cannot delay all other tenants.
    # Leave queued targets due. Already started probes have their own five-second limit.
    deadline = asyncio.get_running_loop().time() + 8
    await asyncio.gather(*(run(key, target) for key, target in groups.items()))
    # Optional operator-owned reference on the same network. A mass failure alone
    # cannot establish collector failure. Do not accept a URL from the caller.
    reference = os.environ.get("BS_HEARTBEAT_REFERENCE_URL")
    failed = [k for k, (result, _) in results.items() if result.reachable is False and groups[k].scope == "site"]
    if reference and failed:
        from bisheng.company_board.domain.services.heartbeat_probes import Target

        signal = await probe(Target("reference", "reference", "site", method="HEAD", payload=(reference,)))
        if signal.reachable is not True:
            for key in failed:
                results[key] = (ProbeResult(None, "collector_error"), results[key][1])
    return results


async def collect(tenant):
    started = utcnow()
    assets = await repo.inventory(tenant)
    targets = await resolve_targets(tenant, assets)
    stored = await repo.snapshots(tenant)
    retired = stored.keys() - targets.keys()
    due = {
        key: target
        for key, target in targets.items()
        if not (old := stored.get(key))
        or old.due_at <= started
        or (old.generation, old.fingerprint) != (target.generation, target.fingerprint)
    }
    if not due:
        if retired:
            await repo.persist(tenant, {}, retired, started)
        return

    events = evidence_for([*await repo.recent_events(tenant, started), *await recent_workflow_events(tenant, due)])
    groups = {
        target.fingerprint: target
        for key, target in sorted(due.items(), key=lambda kv: stored[kv[0]].due_at if kv[0] in stored else datetime.min)
        if not valid_success(events.get(key), stored.get(key), target, started)
    }
    results = await check_targets(groups)
    # A release can change or a new run can succeed while the request is in flight.
    current = await resolve_targets(tenant, await repo.inventory(tenant))
    finished = utcnow()
    latest = evidence_for([*await repo.recent_events(tenant, finished), *await recent_workflow_events(tenant, due)])
    updates = {}
    for key, target in due.items():
        if key not in current or current[key].generation != target.generation:
            continue
        old = stored.get(key)
        event = latest.get(key) or events.get(key)
        if valid_success(event, old, target, finished):
            updates[key] = decide(tenant, key, target, old, finished, event=event)
        elif target.fingerprint in results:
            result, observed = results[target.fingerprint]
            updates[key] = decide(tenant, key, target, old, observed, result=result)
    await repo.persist(tenant, updates, retired - current.keys(), started)
    incidents = defaultdict(int)
    for key, row in updates.items():
        if row.status == "abnormal" and (key not in stored or stored[key].status != "abnormal"):
            incidents[row.fingerprint] += 1
    for source, count in incidents.items():
        logger.warning("Asset heartbeat outage tenant={} source={} affected={}", tenant, source[:12], count)
    logger.info(
        "Asset heartbeat tenant={} assets={} due={} probes={} checked={}",
        tenant,
        len(assets),
        len(due),
        len(groups),
        len(updates),
    )
