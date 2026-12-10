"""Approval writes participating in a caller-owned work unit."""

from functools import partial

from loguru import logger
from sqlmodel import select

from bisheng.approval.domain.models.approval_instance import (
    ApprovalException,
    ApprovalInstance,
    ApprovalOutbox,
    ApprovalTask,
)
from bisheng.approval.domain.repositories.approval_instance_repository import ApprovalInstanceRepository


class ApprovalTransaction:
    def __init__(self, session):
        self.session = session
        self._after_commit = []

    def defer(self, callback, *args, **kwargs):
        self._after_commit.append(partial(callback, *args, **kwargs))

    async def notify_committed(self):
        for callback in self._after_commit:
            try:
                await callback()
            except Exception:
                logger.exception("Approval notification or audit failed after commit")
        self._after_commit.clear()

    async def save(self, row):
        self.session.add(row)
        await self.session.flush()
        return row

    create_instance = update_instance = create_task = update_task = create_action_log = save
    create_exception = update_exception = create_outbox = update_outbox = save

    async def get_instance(self, instance_id):
        stmt = select(ApprovalInstance).where(ApprovalInstance.id == instance_id).with_for_update()
        return (await self.session.exec(stmt)).first()

    async def get_task(self, task_id):
        stmt = select(ApprovalTask).where(ApprovalTask.id == task_id).with_for_update()
        return (await self.session.exec(stmt)).first()

    async def get_exception(self, exception_id):
        return await self.session.get(ApprovalException, exception_id)

    async def get_outbox(self, outbox_id):
        stmt = select(ApprovalOutbox).where(ApprovalOutbox.id == outbox_id).with_for_update()
        return (await self.session.exec(stmt)).first()

    async def list_tasks(self, instance_id):
        stmt = (
            select(ApprovalTask)
            .where(ApprovalTask.instance_id == instance_id)
            .order_by(ApprovalTask.node_order, ApprovalTask.id)
            .with_for_update()
        )
        return list((await self.session.exec(stmt)).all())

    async def list_outbox(self, instance_id):
        stmt = (
            select(ApprovalOutbox)
            .where(ApprovalOutbox.instance_id == instance_id)
            .order_by(ApprovalOutbox.id)
            .with_for_update()
        )
        return list((await self.session.exec(stmt)).all())

    async def open_exceptions(self, instance_id):
        stmt = (
            select(ApprovalException)
            .where(
                ApprovalException.instance_id == instance_id,
                ApprovalException.status == "open",
            )
            .order_by(ApprovalException.id)
        )
        return list((await self.session.exec(stmt)).all())

    async def find_duplicate_active_instance(self, *, tenant_id, scenario_code, business_key, applicant_user_id):
        stmt = (
            select(ApprovalInstance)
            .where(
                ApprovalInstance.tenant_id == tenant_id,
                ApprovalInstance.scenario_code == scenario_code,
                ApprovalInstance.business_key == business_key,
                ApprovalInstance.applicant_user_id == applicant_user_id,
                ApprovalInstance.status.in_(ApprovalInstanceRepository._DUPLICATE_ACTIVE_STATUSES),
            )
            .order_by(ApprovalInstance.id.desc())
        )
        return (await self.session.exec(stmt)).first()
