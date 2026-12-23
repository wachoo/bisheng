"""Short-lived terminal facts for heartbeat checks. No user, content or usage rows."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from loguru import logger
from redis.exceptions import RedisError

from bisheng.core.cache.redis_manager import get_redis_client
from bisheng.database.models.flow import FlowStatus, FlowType
from bisheng.workflow.common.workflow import WorkflowStatus


@dataclass(frozen=True)
class WorkflowTerminal:
    tenant_id: int
    asset_id: str
    id: str
    started_at: datetime
    occurred_at: datetime
    status: str
    kind: str = "flow"


def _key(tenant, workflow_id):
    # A tenant's batch must share one Redis Cluster slot for MGET.
    return f"workflow:terminal:{{{tenant}}}:{workflow_id}"


def is_online_execution(flow, graph, chat_id):
    # Canvas tests and evaluations have no session. Queued older versions,
    # implicit previews and API overrides can differ from the live graph.
    data = getattr(flow, "data", None)
    return bool(
        chat_id
        and isinstance(data, dict)
        and data.get("nodes")
        and flow.status == FlowStatus.ONLINE.value
        and flow.flow_type == FlowType.WORKFLOW.value
        and graph == {"nodes": data["nodes"], "edges": data.get("edges")}
    )


def record_terminal(redis, workflow, status):
    started = getattr(workflow, "online_run_started_at", None)
    if not started or status not in (WorkflowStatus.SUCCESS.value, WorkflowStatus.FAILED.value):
        return
    event = WorkflowTerminal(
        workflow.tenant_id,
        workflow.workflow_id,
        uuid4().hex,
        started,
        datetime.now(UTC).replace(tzinfo=None, microsecond=0),
        status.lower(),
    )
    try:
        redis.set(_key(event.tenant_id, event.asset_id), event, expiration=300)
    except (RedisError, OSError, TypeError, ValueError, RuntimeError):
        # Optional evidence must never turn a completed task into a failure.
        logger.exception("Failed to cache workflow terminal evidence")


async def recent_workflow_events(tenant, asset_keys):
    ids = {key.removeprefix("flow:") for key in asset_keys if key.startswith("flow:")}
    if not ids:
        return []
    try:
        async with asyncio.timeout(1):
            redis = await get_redis_client()
            events = await redis.amget([_key(tenant, workflow_id) for workflow_id in ids])
    except (RedisError, OSError, TypeError, ValueError, RuntimeError, KeyError):
        # A cache miss or outage simply leaves the scheduled light probe due.
        logger.exception("Workflow terminal evidence unavailable")
        return []
    return [
        event
        for event in events or ()
        if isinstance(event, WorkflowTerminal) and event.tenant_id == tenant and event.asset_id in ids
    ]
