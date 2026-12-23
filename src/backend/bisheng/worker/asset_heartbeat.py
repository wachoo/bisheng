"""Periodic fan-out with explicit tenant binding and a single collector per tenant."""

import os

from loguru import logger

from bisheng.core.context.tenant import DEFAULT_TENANT_ID, get_current_tenant_id, tenant_execution_scope
from bisheng.worker._asyncio_utils import run_async_task
from bisheng.worker.main import bisheng_celery


async def _active():
    from bisheng.common.services.config_service import settings
    from bisheng.database.models.tenant import TenantDao

    if not settings.multi_tenant.enabled:
        return [DEFAULT_TENANT_ID]
    return await TenantDao.aget_active_ids()


@bisheng_celery.task(name="company_board.heartbeat_dispatch", ignore_result=True)
def dispatch():
    if os.getenv("BS_HEARTBEAT_ENABLED", "true").lower() == "false":
        return
    for tenant in run_async_task(_active):
        with tenant_execution_scope(tenant):
            inspect_assets.apply_async(
                args=[tenant], headers={"tenant_id": tenant}, queue="asset_heartbeat", expires=30
            )


async def _collect(tenant):
    from bisheng.company_board.domain.repositories.heartbeat import prune
    from bisheng.company_board.domain.services.heartbeat import collect, utcnow
    from bisheng.core.cache.redis_manager import get_redis_client

    redis = (await get_redis_client()).async_connection
    lock = redis.lock(f"board:pulse:{tenant}", timeout=600, blocking=False, thread_local=False)
    if not await lock.acquire():
        return
    try:
        await collect(tenant)
        now = utcnow()
        if await redis.set(f"board:pulse:retention:{tenant}", "1", nx=True, ex=86400):
            await prune(tenant, now)
    finally:
        if await lock.owned():
            await lock.release()


@bisheng_celery.task(name="company_board.heartbeat_collect", ignore_result=True)
def inspect_assets(tenant):
    if get_current_tenant_id() != tenant or tenant not in run_async_task(_active):
        logger.warning("Asset heartbeat task rejected for mismatched or inactive tenant")
        return
    with tenant_execution_scope(tenant):
        run_async_task(lambda: _collect(tenant))
