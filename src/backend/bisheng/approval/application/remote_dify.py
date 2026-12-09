"""Finish Dify approvals created before direct publication."""

from datetime import datetime, timedelta

from loguru import logger
from sqlalchemy.exc import DBAPIError, DisconnectionError
from sqlmodel import select

from bisheng.approval.domain.models.approval_instance import (
    ApprovalActionLog,
    ApprovalException,
    ApprovalExceptionType,
    ApprovalInstance,
    ApprovalInstanceStatus,
    ApprovalOutbox,
    ApprovalOutboxStatus,
    ApprovalTaskStatus,
)
from bisheng.approval.domain.repositories.approval_instance_repository import ApprovalInstanceRepository
from bisheng.approval.domain.repositories.approval_scenario_repository import ApprovalScenarioRepository
from bisheng.approval.domain.repositories.approval_transaction import ApprovalTransaction
from bisheng.common.errcode.approval import (
    ApprovalInstanceNotPendingError,
    ApprovalRequestPermissionDeniedError,
)
from bisheng.core.context.tenant import bypass_tenant_filter, tenant_execution_scope
from bisheng.core.database import get_async_db_session

SCENARIO_CODE = "app_publish_request"
FINAL_STATUSES = {"cancelled", "rejected", "withdrawn", "executed"}


def is_remote_dify_approval(instance):
    return (
        instance is not None
        and instance.scenario_code == SCENARIO_CODE
        and (instance.payload_snapshot or {}).get("release_target") == "remote_dify"
    )


async def finish_remote_dify_approval(repo, instance, outcome, *, withdrawing_user_id=None):
    from bisheng.approval.domain.services.approval_runtime_handler_factory import build_runtime_handler

    handler = await build_runtime_handler(instance.handler_key)
    await handler.finish_remote_dify(repo.session, instance, outcome, withdrawing_user_id=withdrawing_user_id)


async def withdraw_remote_dify_approval(
    *, instance_id, tenant_id, app_id, operator_user_id, operator_user_name=None, reason=None, ip_address=None
):
    from bisheng.approval.domain.services.approval_center_service import ApprovalCenterService

    with tenant_execution_scope(tenant_id):
        async with get_async_db_session() as session, session.begin():
            repo = ApprovalTransaction(session)
            instance = await repo.get_instance(instance_id)
            if (
                not is_remote_dify_approval(instance)
                or instance.tenant_id != tenant_id
                or instance.business_resource_id != app_id
                or instance.applicant_user_id != operator_user_id
            ):
                raise ApprovalRequestPermissionDeniedError()
            if instance.status != ApprovalInstanceStatus.PENDING:
                raise ApprovalInstanceNotPendingError()
            tasks = await repo.list_tasks(instance.id)
            await finish_remote_dify_approval(repo, instance, "withdrawn", withdrawing_user_id=operator_user_id)
            await mark_remote_dify_terminal(
                repo, instance, tasks, "withdrawn", operator_user_id, operator_user_name, detail={"reason": reason}
            )
        return await ApprovalCenterService._after_withdrawal(
            instance,
            tasks,
            operator_user_id=operator_user_id,
            operator_user_name=operator_user_name,
            ip_address=ip_address,
            reason=reason,
            return_detail=False,
        )


async def mark_remote_dify_terminal(repo, instance, tasks, status, operator_user_id, operator_user_name, *, detail):
    for task in tasks:
        if task.status == ApprovalTaskStatus.PENDING:
            task.status = ApprovalTaskStatus.CANCELLED
            task.acted_at = datetime.now()
    instance.status = status
    instance.current_node_name = None
    await repo.create_action_log(
        ApprovalActionLog(
            tenant_id=instance.tenant_id,
            instance_id=instance.id,
            action=status,
            operator_user_id=operator_user_id,
            operator_user_name=operator_user_name,
            detail=detail,
        )
    )


async def dispatch_remote_dify_outbox(outbox_id):
    from bisheng.worker.approval.tasks import execute_approval_outbox

    try:
        execute_approval_outbox.delay(outbox_id)
    except Exception:
        logger.exception("Remote Dify approval outbox dispatch failed outbox_id={}", outbox_id)
        await execute_remote_dify_outbox(outbox_id, dispatch_failed=True)


async def execute_remote_dify_callback(instance_id, payload):
    instance = await ApprovalInstanceRepository.get_instance(instance_id)
    if not is_remote_dify_approval(instance) or instance.payload_snapshot != payload:
        return False
    outboxes = await ApprovalInstanceRepository.list_outbox(instance.id)
    return len(outboxes) == 1 and await execute_remote_dify_outbox(outboxes[0].id) is True


async def _has_human_approval(repo, instance):
    if not instance.flow_version_id or not instance.route_rule_id:
        return False
    nodes = await ApprovalScenarioRepository.list_node_definitions(instance.tenant_id, instance.flow_version_id)
    if not nodes:
        return False
    stmt = select(ApprovalActionLog).where(
        ApprovalActionLog.tenant_id == instance.tenant_id,
        ApprovalActionLog.instance_id == instance.id,
        ApprovalActionLog.action == "approved",
        ApprovalActionLog.operator_user_id > 0,
    )
    human_decisions = {
        ((log.detail or {}).get("task_id"), log.operator_user_id)
        for log in (await repo.session.exec(stmt)).all()
    }
    tasks = await repo.list_tasks(instance.id)
    for node in nodes:
        assigned = [
            task
            for task in tasks
            if task.tenant_id == instance.tenant_id
            and task.flow_version_id == instance.flow_version_id
            and task.node_code == node.node_code
        ]
        approved = [
            task
            for task in assigned
            if task.status == ApprovalTaskStatus.APPROVED
            and (task.id, task.approver_user_id) in human_decisions
            and task.acted_at is not None
        ]
        if not approved or (node.node_mode == "and" and len(approved) != len(assigned)):
            return False
    return True


async def execute_remote_dify_outbox(
    outbox_id,
    *,
    retry_exception_id=None,
    retry_operator_id=None,
    dispatch_failed=False,
) -> bool | None:
    """Return None for an outbox owned by another approval scenario."""
    from bisheng.approval.domain.services.approval_notification_service import ApprovalNotificationService
    from bisheng.approval.domain.services.approval_outbox_service import ApprovalOutboxService
    from bisheng.approval.domain.services.approval_runtime_handler_factory import build_runtime_handler

    with bypass_tenant_filter():
        candidate = await ApprovalInstanceRepository.get_outbox(outbox_id)
        instance = await ApprovalInstanceRepository.get_instance(candidate.instance_id) if candidate else None
    if not is_remote_dify_approval(instance):
        return None

    with tenant_execution_scope(instance.tenant_id):
        async with get_async_db_session() as session, session.begin():
            repo = ApprovalTransaction(session)
            locked = await repo.get_instance(instance.id)
            outbox = await repo.get_outbox(outbox_id)
            if (
                not is_remote_dify_approval(locked)
                or outbox is None
                or locked.id != outbox.instance_id
                or locked.tenant_id != outbox.tenant_id
                or locked.handler_key != outbox.handler_key
                or locked.handler_key != SCENARIO_CODE
                or outbox.payload_snapshot != locked.payload_snapshot
            ):
                raise ApprovalRequestPermissionDeniedError()
            if locked.status == ApprovalInstanceStatus.EXECUTED and outbox.status == ApprovalOutboxStatus.SUCCESS:
                return True
            if locked.status in FINAL_STATUSES:
                return False
            exceptions = await repo.open_exceptions(locked.id)
            failure = next(
                (row for row in exceptions if row.exception_type == ApprovalExceptionType.EXECUTE_FAILED), None
            )
            if retry_exception_id is not None:
                if (
                    locked.status != ApprovalInstanceStatus.EXECUTE_FAILED
                    or outbox.status != ApprovalOutboxStatus.FAILED
                    or failure is None
                    or failure.id != retry_exception_id
                ):
                    return False
            elif locked.status != ApprovalInstanceStatus.APPROVED or outbox.status != ApprovalOutboxStatus.PENDING:
                return False
            if not await _has_human_approval(repo, locked):
                raise ApprovalRequestPermissionDeniedError()

            error_summary = "Remote Dify approval delivery failed" if dispatch_failed else None
            if error_summary is None:
                try:
                    async with session.begin_nested():
                        handler = await build_runtime_handler(locked.handler_key)
                        await handler.apply_remote_dify(session, locked)
                except (DBAPIError, DisconnectionError):
                    raise
                except Exception as exc:
                    error_summary = f"Remote Dify publication failed ({type(exc).__name__})"
                    logger.warning(
                        "Remote Dify publication failed instance_id={} error={}", locked.id, type(exc).__name__
                    )

            if error_summary is None:
                outbox.status = ApprovalOutboxStatus.SUCCESS
                outbox.error_summary = None
                locked.status = ApprovalInstanceStatus.EXECUTED
                if failure is not None:
                    failure.status = "resolved"
                    failure.resolved_action = "retry_execute_failed"
                    failure.resolved_by_user_id = retry_operator_id
                    failure.resolved_at = datetime.now()
                repo.defer(
                    ApprovalOutboxService._write_handler_audit_log,
                    outbox=outbox,
                    instance=locked,
                    action="approval.handler.success",
                    reason=None,
                    extra_metadata={"business_result": "success"},
                )
            else:
                outbox.status = ApprovalOutboxStatus.FAILED
                outbox.retry_count += 1
                outbox.error_summary = error_summary
                locked.status = ApprovalInstanceStatus.EXECUTE_FAILED
                if failure is None:
                    failure = ApprovalException(
                        tenant_id=locked.tenant_id,
                        instance_id=locked.id,
                        exception_type=ApprovalExceptionType.EXECUTE_FAILED,
                    )
                failure.detail = {"error_summary": error_summary}
                session.add(failure)
                repo.defer(
                    ApprovalNotificationService.notify_admins,
                    tenant_id=locked.tenant_id,
                    applicant_user_id=locked.applicant_user_id,
                    action_code="approval_execute_failed",
                    business_name=locked.business_name,
                    instance_id=locked.id,
                )
                repo.defer(
                    ApprovalOutboxService._write_handler_audit_log,
                    outbox=outbox,
                    instance=locked,
                    action="approval.handler.failed",
                    reason=error_summary,
                )
        await repo.notify_committed()
    return error_summary is None


async def remote_dify_outboxes_for_redelivery(limit=100):
    from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyRelease

    statement = (
        select(ApprovalOutbox.id)
        .join(ApprovalInstance, ApprovalOutbox.instance_id == ApprovalInstance.id)
        .join(RemoteDifyRelease, RemoteDifyRelease.approval_instance_id == ApprovalInstance.id)
        .where(
            ApprovalOutbox.tenant_id == ApprovalInstance.tenant_id,
            RemoteDifyRelease.tenant_id == ApprovalInstance.tenant_id,
            ApprovalOutbox.handler_key == SCENARIO_CODE,
            ApprovalOutbox.status == ApprovalOutboxStatus.PENDING,
            ApprovalInstance.status == ApprovalInstanceStatus.APPROVED,
            ApprovalOutbox.create_time <= datetime.now() - timedelta(minutes=1),
        )
        .order_by(ApprovalOutbox.id)
        .limit(limit)
    )
    with bypass_tenant_filter():
        async with get_async_db_session() as session:
            return list((await session.exec(statement)).all())


async def cancel_remote_dify_exception(instance, *, exception_id, operator_user_id, reason, ip_address=None):
    from bisheng.approval.domain.services.approval_exception_service import ApprovalExceptionService

    operator_name = await ApprovalExceptionService._lookup_user_name(operator_user_id)
    instance, exceptions = await _cancel(
        instance,
        operator_user_id=operator_user_id,
        operator_user_name=operator_name,
        reason=reason,
        exception_id=exception_id,
    )
    exception = next(row for row in exceptions if row.id == exception_id)
    await ApprovalExceptionService._write_audit_log(
        action="approval.exception.cancel",
        tenant_id=instance.tenant_id,
        operator_user_id=operator_user_id,
        operator_tenant_id=instance.tenant_id,
        exception_id=exception_id,
        instance_id=instance.id,
        exception_type=exception.exception_type,
        reason=reason,
        ip_address=ip_address,
    )
    await ApprovalExceptionService._notify_user(
        sender=operator_user_id,
        receiver_user_id=instance.applicant_user_id,
        action_code="approval_exception_cancelled",
        business_name=instance.business_name,
        instance_id=instance.id,
        scenario_code=instance.scenario_code,
        reason=reason,
    )
    return {"exception_id": exception_id, "instance_id": instance.id, "status": "cancelled"}


async def cancel_remote_dify_by_business(instance, *, operator_user_id, operator_user_name, reason):
    from bisheng.approval.domain.services.approval_center_service import ApprovalCenterService

    instance, cancelled = await _cancel(
        instance,
        operator_user_id=operator_user_id,
        operator_user_name=operator_user_name,
        reason=reason,
    )
    if cancelled is None:
        return instance
    await ApprovalCenterService._write_audit_log(
        tenant_id=instance.tenant_id,
        operator_user_id=operator_user_id,
        operator_tenant_id=instance.tenant_id,
        action="approval.request.cancel",
        target_id=str(instance.id),
        reason=reason,
        metadata={"instance_id": instance.id, "scenario_code": instance.scenario_code},
        operator_name=operator_user_name,
        object_name=instance.business_name,
    )
    if cancelled:
        await ApprovalCenterService._send_approval_notify(
            sender=operator_user_id,
            receiver_user_ids=cancelled,
            action_code="approval_instance_cancelled",
            business_name=instance.business_name,
            instance_id=instance.id,
            scenario_code=instance.scenario_code,
            reason=reason,
        )
    return instance


async def _cancel(instance, *, operator_user_id, operator_user_name, reason, exception_id=None):
    with tenant_execution_scope(instance.tenant_id):
        async with get_async_db_session() as session, session.begin():
            repo = ApprovalTransaction(session)
            locked = await repo.get_instance(instance.id)
            if not is_remote_dify_approval(locked):
                raise ApprovalRequestPermissionDeniedError()
            if locked.status in FINAL_STATUSES:
                if exception_id is None:
                    return locked, None
                raise ApprovalRequestPermissionDeniedError()
            exceptions = await repo.open_exceptions(locked.id)
            if exception_id is not None and (
                locked.status not in {ApprovalInstanceStatus.EXCEPTION, ApprovalInstanceStatus.EXECUTE_FAILED}
                or exception_id not in {row.id for row in exceptions}
            ):
                raise ApprovalRequestPermissionDeniedError()
            await repo.list_outbox(locked.id)
            tasks = await repo.list_tasks(locked.id)
            await finish_remote_dify_approval(repo, locked, "cancelled")
            await mark_remote_dify_terminal(
                repo,
                locked,
                tasks,
                "cancelled",
                operator_user_id,
                operator_user_name,
                detail={"reason": reason, "exception_id": exception_id},
            )
            for exception in exceptions:
                exception.status = "resolved"
                exception.resolved_by_user_id = operator_user_id
                exception.resolved_action = "cancel"
                exception.resolved_at = datetime.now()
    if exception_id is not None:
        return locked, exceptions
    return locked, sorted({task.approver_user_id for task in tasks} - {operator_user_id})
