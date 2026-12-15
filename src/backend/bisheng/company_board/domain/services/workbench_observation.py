"""Department-level analytics for saved, natural-person workstation turns."""

from contextlib import aclosing
from contextvars import ContextVar
from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

from loguru import logger
from sqlalchemy.exc import SQLAlchemyError

from bisheng.chat_session.domain.session_subject import SessionSubject
from bisheng.common.board_observation import BoardObservation, observe_workbench_skill_reads
from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent
from bisheng.company_board.domain.repositories.runtime import insert_events
from bisheng.company_board.domain.repositories.workbench_employees import (
    current_task_round,
    has_other_rated_turn,
    has_recorded_task_round,
    task_active_time,
    workbench_asset_id,
    workbench_department,
)
from bisheng.core.context.tenant import get_current_tenant_id, tenant_execution_scope
from bisheng.database.models.flow import FlowType
from bisheng.database.models.session import MessageSessionDao

accepted_task_round = ContextVar("accepted_task_round", default=None)


def run_key(tenant, mode, identity):
    return sha256(f"board-workbench/{tenant}/{mode}/{identity}".encode()).hexdigest()[:32]


def owns_personal_workbench(subject, conversation):
    return (
        subject.subject_type == "user"
        and getattr(conversation, "tenant_id", None) == subject.tenant_id
        and subject.matches(conversation)
    )


async def daily_receipt(subject, conversation, message_id, question_id, status, clock, *, direct_run_id=None):
    if not message_id or not owns_personal_workbench(subject, conversation):
        return
    tenant, user = subject.tenant_id, subject.subject_id
    occurred = datetime.now(UTC).replace(tzinfo=None)
    seconds = clock.finish() if clock else None
    try:
        with tenant_execution_scope(tenant):
            department = await workbench_department(tenant, user)
            key = run_key(tenant, "daily", message_id)
            started_at = clock.started_at if clock else None
            if direct_run_id:
                key = run_key(tenant, "direct", direct_run_id)
                seconds, started_at = await task_active_time(tenant, key)
            asset = workbench_asset_id(department)
            events = [
                BoardRuntimeEvent(
                    id=key,
                    run_id=key,
                    kind="employee",
                    tenant_id=tenant,
                    user_id=user,
                    asset_id=asset,
                    department_id=department,
                    output_source="workbench",
                    status=status,
                    input_message_id=question_id,
                    terminal_message_id=message_id,
                    active_seconds=seconds,
                    started_at=started_at,
                    occurred_at=occurred,
                )
            ]
            if clock:
                events.extend(model_receipts(clock, key, tenant, user, department))
                events.extend(skill_receipts(clock, key, tenant, user, department))
            await insert_events(events)
    except Exception:
        # The saved answer and its independent delivery projection also work when
        # the optional board database context cannot initialize its connection.
        logger.exception("Could not record workstation turn {}", message_id)


async def personal_workbench(tenant, user, conversation_id):
    if not tenant or not user:
        return None
    subject = SessionSubject.natural_person(tenant_id=tenant, user_id=user)
    try:
        with tenant_execution_scope(tenant):
            conversation = await MessageSessionDao.async_get_one(conversation_id)
    except Exception:
        logger.exception("Could not verify workstation ownership for {}", conversation_id)
        return None
    if (
        conversation
        and conversation.flow_type == FlowType.WORKSTATION.value
        and owns_personal_workbench(subject, conversation)
    ):
        return subject, conversation
    return None


async def direct_segment(clock, subject, run_id):
    tenant, user = subject.tenant_id, subject.subject_id
    key = run_key(tenant, "direct", run_id)
    seconds = clock.finish()
    try:
        with tenant_execution_scope(tenant):
            department = await workbench_department(tenant, user)
            await insert_events(
                [
                    BoardRuntimeEvent(
                        id=clock.id,
                        tenant_id=tenant,
                        run_id=key,
                        user_id=user,
                        department_id=department,
                        asset_id=workbench_asset_id(department),
                        kind="workbench-segment",
                        status="ended",
                        output_source="workbench",
                        occurred_at=datetime.now(UTC).replace(tzinfo=None),
                        started_at=clock.started_at,
                        active_seconds=seconds,
                    ),
                    *model_receipts(clock, key, tenant, user, department),
                    *skill_receipts(clock, key, tenant, user, department),
                ]
            )
    except Exception:
        logger.exception("Could not record direct workstation timing for {}", run_id)


def model_receipts(clock, run_id, tenant, user, department):
    for (_, _, operation), (status, at) in clock.facts.items():
        if operation in clock.tokens:
            input_tokens, output_tokens = clock.tokens[operation]
            yield BoardRuntimeEvent(
                id=sha256(f"{run_id}:model:{operation}".encode()).hexdigest(),
                tenant_id=tenant,
                run_id=run_id,
                user_id=user,
                asset_id=workbench_asset_id(department),
                department_id=department,
                kind="model",
                status=status,
                output_source="workbench",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                occurred_at=at,
            )


def skill_receipts(clock, run_id, tenant, user, department):
    for (kind, asset_id, _), (status, at) in clock.facts.items():
        if kind == "skill" and status == "entered":
            yield BoardRuntimeEvent(
                id=sha256(f"{run_id}:skill:{asset_id}".encode()).hexdigest(),
                tenant_id=tenant,
                run_id=run_id,
                user_id=user,
                department_id=department,
                kind=kind,
                asset_id=asset_id,
                status=status,
                occurred_at=at,
                output_source="workbench",
            )


def direct_model_usage(clock, chunk):
    """Some streaming providers emit the usage receipt on a final empty chunk."""
    usage = getattr(chunk, "usage_metadata", None)
    if isinstance(usage, dict) and all(
        type(usage.get(key)) is int and usage[key] >= 0 for key in ("input_tokens", "output_tokens")
    ):
        clock.tokens["direct"] = usage["input_tokens"], usage["output_tokens"]
        clock.record("model", clock.asset_id, "metered", "direct")


async def task_subject(version):
    tenant = get_current_tenant_id()
    if not tenant or tenant != version.tenant_id or version.api_meta:
        return None
    subject = SessionSubject.natural_person(tenant_id=tenant, user_id=version.user_id)
    conversation = await MessageSessionDao.async_get_one(version.session_id)
    return (
        subject
        if (conversation and conversation.flow_type == FlowType.WORKSTATION.value and subject.matches(conversation))
        else None
    )


def bind_task_round(version_id, token):
    token = token or f"{datetime.now(UTC):%Y%m%d%H%M%S%f}-{uuid4().hex}"
    return accepted_task_round.set((version_id, token))


def accepted_marker(tenant, version_id):
    current = accepted_task_round.get()
    if current is None or current[0] != version_id:
        return None
    token = current[1]
    key = run_key(tenant, "task-continuation", f"{version_id}/{token}")
    return key, f"{token[:20]}-{key}"


async def remember_task_round(version):
    """Persist the accepted identity and recognize a completed redelivery under the worker lock."""
    marker = accepted_marker(version.tenant_id, version.id)
    if marker is None:
        return False
    try:
        subject = await task_subject(version)
        if subject:
            if await has_recorded_task_round(subject.tenant_id, subject.subject_id, marker[0]):
                return True
            await insert_events(
                [
                    BoardRuntimeEvent(
                        id=marker[1],
                        tenant_id=subject.tenant_id,
                        user_id=subject.subject_id,
                        run_id=run_key(version.tenant_id, "task", version.id),
                        asset_id="workbench",
                        kind="workbench-round",
                        output_source="workbench",
                        status="continued",
                        occurred_at=datetime.now(UTC).replace(tzinfo=None),
                    )
                ]
            )
    except (SQLAlchemyError, ValueError):
        logger.exception("Could not persist accepted workstation round for {}", version.id)
    return False


async def task_round(tenant, version_id):
    return accepted_marker(tenant, version_id) or await current_task_round(tenant, run_key(tenant, "task", version_id))


async def task_stream(agent, version, *args, config, **kwargs):
    """Time only active worker segments. A parked task can resume on another worker."""
    try:
        subject = await task_subject(version)
    except (SQLAlchemyError, ValueError):
        logger.exception("Could not verify workstation task ownership for {}", version.id)
        subject = None
    clock = None
    if subject:
        clock = BoardObservation("workbench", version.user_id)
        clock.start()
        config = {**config, "callbacks": [*(config.get("callbacks") or []), clock]}
    try:
        with observe_workbench_skill_reads(version.tenant_id, clock):
            async with aclosing(agent.astream(*args, config=config, **kwargs)) as stream:
                async for chunk in stream:
                    yield chunk
    finally:
        if clock:
            seconds = clock.finish()
            tenant, user = subject.tenant_id, subject.subject_id
            try:
                with tenant_execution_scope(tenant):
                    department = await workbench_department(tenant, user)
                    key, _ = await task_round(tenant, version.id)
                    await insert_events(
                        [
                            BoardRuntimeEvent(
                                id=clock.id,
                                tenant_id=tenant,
                                run_id=key,
                                user_id=user,
                                department_id=department,
                                asset_id=workbench_asset_id(department),
                                kind="workbench-segment",
                                status="ended",
                                output_source="workbench",
                                occurred_at=datetime.now(UTC).replace(tzinfo=None),
                                started_at=clock.started_at,
                                active_seconds=seconds,
                            ),
                            *model_receipts(clock, key, tenant, user, department),
                            *skill_receipts(clock, key, tenant, user, department),
                        ]
                    )
            except (SQLAlchemyError, ValueError):
                logger.exception("Could not record workstation task timing for {}", version.id)


async def task_receipt(version, message):
    status = {
        "completed": "success",
        "failed": "failed",
        "sop_generation_failed": "failed",
        "terminated": "cancelled",
    }.get(version.status)
    if not status or not message or not message.id:
        return
    try:
        subject = await task_subject(version)
        if not subject:
            return
        tenant, user = subject.tenant_id, subject.subject_id
        with tenant_execution_scope(tenant):
            department = await workbench_department(tenant, user)
            key, marker = await task_round(tenant, version.id)
            seconds, started_at = await task_active_time(tenant, key, marker)
            shared = marker is not None and await has_other_rated_turn(tenant, user, message.id, key)
            terminal = BoardRuntimeEvent(
                id=key,
                tenant_id=tenant,
                run_id=key,
                user_id=user,
                department_id=department,
                asset_id=workbench_asset_id(department),
                kind="employee",
                status=status,
                output_source="workbench",
                occurred_at=datetime.now(UTC).replace(tzinfo=None),
                terminal_message_id=None if shared else message.id,
                output_category="shared-reply" if shared else None,
                active_seconds=seconds,
                started_at=started_at,
            )
            events = [terminal]
            if shared:
                events.append(
                    BoardRuntimeEvent(
                        id=sha256(f"{key}:reply".encode()).hexdigest(),
                        tenant_id=tenant,
                        run_id=key,
                        user_id=user,
                        department_id=department,
                        asset_id=terminal.asset_id,
                        kind="workbench-reply",
                        status=status,
                        output_source="workbench",
                        occurred_at=terminal.occurred_at,
                        terminal_message_id=message.id,
                    )
                )
            await insert_events(events)
    except (SQLAlchemyError, ValueError):
        logger.exception("Could not record workstation task {}", version.id)
