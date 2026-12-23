from collections import Counter
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256

from loguru import logger
from sqlalchemy.exc import SQLAlchemyError

from bisheng.common.board_observation import BoardObservation
from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.company_board.domain.repositories.planning_departments import load_board_departments
from bisheng.company_board.domain.repositories.runtime import insert_events, primary_department, runtime_rows
from bisheng.company_board.domain.services.deliveries import (
    SessionDelivery,
    file_event_id,
    record_session_deliveries,
    session_delivery_events,
)
from bisheng.core.context.tenant import DEFAULT_TENANT_ID, get_current_tenant_id

BEIJING = timezone(timedelta(hours=8))


class WebAssistantObservation(BoardObservation):
    @classmethod
    async def begin(cls, asset_id, user_id):
        observation = cls(asset_id, user_id)
        try:
            observation.department_id = await primary_department(user_id)
        except SQLAlchemyError:
            # An unknown reporting dimension cannot prevent an authorized user from chatting.
            logger.exception("Company board could not determine request department")
        return observation

    async def persist(self, outcome, message_id):
        await save_observation(self, outcome, message_id, require_saved_files=True)


async def record_saved_assistant_reply(asset_id, user_id, message, file_times):
    """Capture deliveries from authenticated assistant sessions without Web run metrics."""
    if message.tenant_id and message.user_id == user_id:
        await record_session_deliveries(
            source="assistant",
            tenant_id=message.tenant_id,
            user_id=user_id,
            asset_id=asset_id,
            run_id=str(message.id),
            message_id=message.id,
            files=[SessionDelivery(path, produced_at=at) for path, at in file_times.items()],
        )


async def save_observation(observation, outcome, message_id, *, require_saved_files=False):
    seconds = observation.finish()
    common = {"user_id": observation.user_id, "department_id": observation.department_id, "run_id": observation.id}
    events = [
        BoardRuntimeEvent(
            id=observation.id,
            kind="employee",
            asset_id=observation.asset_id,
            status=outcome,
            terminal_message_id=message_id,
            input_message_id=observation.input_message_id,
            started_at=observation.started_at,
            active_seconds=seconds,
            occurred_at=datetime.now(UTC).replace(tzinfo=None),
            **common,
        )
    ]
    tenant = get_current_tenant_id() or DEFAULT_TENANT_ID
    facts = observation.facts.copy()
    draft_versions = set()
    if require_saved_files:
        saved_keys = {sha256(path.encode()).hexdigest() for path in observation.delivered_files}
        draft_versions = {
            asset for kind, asset, operation in facts if kind == "version_member" and operation not in saved_keys
        }
    for (kind, asset_id, operation), (status, at) in facts.items():
        if require_saved_files and (
            kind == "file"
            or (kind == "version" and operation in draft_versions)
            or (kind == "version_member" and asset_id in draft_versions)
        ):
            continue
        # A storage key identifies a file across replays. Tool operation IDs are local to each root request.
        if kind == "file":
            event_id = file_event_id(tenant, operation)
        elif kind == "version_member":
            event_id = sha256(f"{tenant}:{kind}:{asset_id}:{operation}".encode()).hexdigest()
        elif kind == "version":
            event_id = sha256(f"{tenant}:{kind}:{operation}".encode()).hexdigest()
        else:
            event_id = sha256(f"{observation.id}:{kind}:{asset_id}:{operation}".encode()).hexdigest()
        events.append(
            BoardRuntimeEvent(
                id=event_id,
                member_file_id=file_event_id(tenant, operation) if kind == "version_member" else None,
                member_version_id=sha256(f"{tenant}:version:{asset_id}".encode()).hexdigest()
                if kind == "version_member"
                else None,
                input_tokens=observation.tokens[operation][0] if kind == "model" else None,
                output_tokens=observation.tokens[operation][1] if kind == "model" else None,
                output_category=observation.categories.get(operation) if kind in {"file", "version"} else None,
                output_source="assistant" if require_saved_files and kind == "version" else None,
                kind=kind,
                asset_id=asset_id,
                status=status,
                occurred_at=at,
                started_at=observation.started_at if kind in ("tool", "knowledge", "skill") else None,
                **common,
            )
        )
    delivered = session_delivery_events(
        source="assistant",
        tenant_id=tenant,
        user_id=observation.user_id,
        asset_id=observation.asset_id,
        run_id=observation.id,
        message_id=message_id,
        department_id=observation.department_id,
        files=[SessionDelivery(path, produced_at=at) for path, at in observation.delivered_files.items()],
    )
    # The saved answer is the authoritative receipt when both routes saw the same file.
    events_by_id = {event.id: event for event in events}
    events_by_id.update((event.id, event) for event in delivered)
    try:
        await insert_events(list(events_by_id.values()))
    except SQLAlchemyError:
        # An unavailable analytics table must not interrupt a completed user conversation.
        logger.exception("Company board could not store assistant run {}", observation.id)


def summarize(counts, recent, board_departments):
    by_status = Counter()
    usage = Counter()
    departments = Counter()
    timed = 0
    active = 0.0
    for kind, asset_id, status, department, number, timed_count, seconds in counts:
        by_status[kind, status] += number
        if kind == "employee" and status in {"success", "failed"}:
            timed += timed_count
            active += float(seconds or 0)
        if (kind in {"employee", "knowledge", "tool"} and status == "success") or (
            kind == "skill" and status == "entered"
        ):
            prefix = "assistant" if kind == "employee" else kind
            usage[kind, f"{prefix}:{asset_id}"] += number
            owner = board_departments.resolve(department)
            if owner is not None:
                departments[owner] += number

    eligible = by_status["employee", "success"] + by_status["employee", "failed"]

    def measured(kind, status):
        return by_status[kind, status] if counts else None

    return {
        "scope": "已采集的 Web 助手与个人工作台会话",
        "observed_runs": eligible + by_status["employee", "cancelled"],
        "successful_tasks": measured("employee", "success"),
        "failed_tasks": measured("employee", "failed"),
        "active_seconds": round(active, 3) if timed else None,
        "timed_tasks": timed,
        "timing_coverage": None,
        "observed_timing_coverage": timed / eligible if eligible else None,
        "tool_success": measured("tool", "success"),
        "tool_failure": measured("tool", "failed"),
        "skill_calls": by_status.get(("skill", "entered")),
        "knowledge_success": measured("knowledge", "success"),
        "file_outputs": measured("file", "success"),
        "code_versions": measured("version", "success"),
        "deliverables": by_status["file", "success"] + by_status["version", "success"] if counts else None,
        "coverage_note": "统计正式 Web 助手及个人工作台已采集的会话。工作台按使用者所属部门的小助手归集。Skill 使用次数按已采集的助手对话轮次统计。"
        "交付物采集应用、工作流与个人工作台已保存的会话产物，已有项目版本按版本计。其他入口及全范围计时分母尚未采全。",
        "recent_runs": [
            {
                "id": row.run_id,
                "asset_id": f"assistant:{row.asset_id}",
                "status": row.status,
                "ended_at": row.occurred_at.replace(tzinfo=UTC).astimezone(BEIJING).isoformat(),
                "active_seconds": row.active_seconds,
            }
            for row in recent
        ],
        "usage": [
            {"kind": kind, "asset_id": asset, "count": number} for (kind, asset), number in sorted(usage.items())
        ],
        "department_usage": [
            {"department_id": department, "count": number} for department, number in departments.most_common()
        ],
    }


async def read_runtime(tenant_id, start, end, *, departments=None):
    if int(tenant_id) != (get_current_tenant_id() or DEFAULT_TENANT_ID):
        raise ValueError("Board tenant must match the request context")
    start_utc, end_utc = [
        (value if value.tzinfo else value.replace(tzinfo=BEIJING)).astimezone(UTC).replace(tzinfo=None)
        if value is not None
        else None
        for value in (start, end)
    ]
    counts, recent, unresolved = await runtime_rows(start_utc, end_utc)
    if departments is None:
        departments = await load_board_departments(tenant_id)
    result = summarize(counts, recent, departments)
    if unresolved:
        if not result["file_outputs"]:
            result["file_outputs"] = None
            result["deliverables"] = result["code_versions"] or None
        result["coverage_note"] += "部分早期版本清单缺少文件关联，已显示可确认记录。"
    return result
