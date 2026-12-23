"""Read-only runtime input. Only the pulse tables may be changed here."""

from datetime import timedelta
from uuid import uuid4

from sqlalchemy import delete
from sqlmodel import select

from bisheng.company_board.domain.models.heartbeat import AssetPulse, PulseChange
from bisheng.company_board.domain.models.runtime_event import BoardRuntimeEvent as Event
from bisheng.company_board.domain.repositories.catalog import catalog_rows
from bisheng.core.context.tenant import strict_tenant_filter
from bisheng.core.database import get_async_db_session
from bisheng.core.database.tenant_filter import apply_strict_tenant_filter
from bisheng.knowledge.domain.models.knowledge import Knowledge, KnowledgeState
from bisheng.linsight.domain.models.linsight_skill import LinsightSkill


async def visible_skills(tenant, user_id, ids):
    async with get_async_db_session() as db:
        return set(
            (
                await db.exec(
                    select(LinsightSkill.id).where(
                        LinsightSkill.tenant_id == tenant,
                        LinsightSkill.enabled == 1,
                        LinsightSkill.owner_user_id.in_([0, user_id]),
                        LinsightSkill.id.in_(ids),
                    )
                )
            ).all()
        )


async def inventory(tenant):
    with strict_tenant_filter():
        async with get_async_db_session() as db:
            _, assets = await catalog_rows(db, tenant)
            excluded = set(
                (
                    await db.exec(
                        select(Knowledge.id).where(
                            Knowledge.tenant_id == tenant,
                            Knowledge.state.in_([KnowledgeState.UNPUBLISHED.value, KnowledgeState.COPYING.value]),
                        )
                    )
                ).all()
            )
    return [a for a in assets if a["kind"] != "knowledge" or int(a["id"].split(":")[1]) not in excluded]


async def snapshots(tenant, keys=None):
    if keys is not None and not keys:
        return {}
    query = select(AssetPulse).where(AssetPulse.tenant_id == tenant)
    if keys is not None:
        query = query.where(AssetPulse.asset_key.in_(keys))
    async with get_async_db_session() as db:
        return {r.asset_key: r for r in (await db.exec(query)).all()}


async def recent_events(tenant, now):
    async with get_async_db_session() as db:
        return (
            await db.exec(
                select(Event.id, Event.kind, Event.asset_id, Event.started_at, Event.occurred_at, Event.status).where(
                    Event.tenant_id == tenant,
                    Event.occurred_at > now - timedelta(minutes=5),
                    Event.occurred_at <= now,
                    Event.kind.in_(["employee", "tool", "knowledge", "skill"]),
                    Event.status.in_(["success", "failed", "cancelled", "entered"]),
                )
            )
        ).all()


async def history(tenant, key):
    async with get_async_db_session() as db:
        return (
            await db.exec(
                select(PulseChange)
                .where(PulseChange.tenant_id == tenant, PulseChange.asset_key == key)
                .order_by(PulseChange.occurred_at.desc())
                .limit(100)
            )
        ).all()


def change(row, when, previous, status, reason):
    return PulseChange(
        id=uuid4().hex,
        tenant_id=row.tenant_id,
        asset_key=row.asset_key,
        generation=row.generation,
        fingerprint=row.fingerprint,
        occurred_at=when,
        previous=previous,
        status=status,
        reason=reason,
    )


async def persist(tenant, updates, retired, started):
    """Compare timestamps under row lock, commit snapshot and timeline atomically."""
    with strict_tenant_filter():
        async with get_async_db_session() as db:
            keys = sorted(set(updates) | set(retired))
            for i in range(0, len(keys), 400):
                batch = keys[i : i + 400]
                rows = (
                    await db.exec(
                        select(AssetPulse)
                        .where(AssetPulse.tenant_id == tenant, AssetPulse.asset_key.in_(batch))
                        .order_by(AssetPulse.asset_key)
                        .with_for_update()
                    )
                ).all()
                existing = {r.asset_key: r for r in rows}
                for key in batch:
                    old = existing.get(key)
                    if old and old.attempted_at >= started:
                        continue
                    new = updates.get(key)
                    if not new:
                        if old:
                            db.add(change(old, started, old.status, "inactive", "inactive"))
                            await db.delete(old)
                        continue
                    if new.tenant_id != tenant or key != new.asset_key:
                        raise ValueError("heartbeat scope mismatch")
                    if not old or (old.status, old.generation, old.reason) != (new.status, new.generation, new.reason):
                        db.add(change(new, new.attempted_at, old.status if old else "pending", new.status, new.reason))
                    if old:
                        for field, value in new.model_dump().items():
                            setattr(old, field, value)
                    else:
                        db.add(new)
            await db.commit()


async def prune(tenant, now):
    async with get_async_db_session() as db:
        stmt = delete(PulseChange).where(
            PulseChange.tenant_id == tenant, PulseChange.occurred_at < now - timedelta(days=180)
        )
        await db.execute(apply_strict_tenant_filter(stmt, PulseChange.tenant_id))
        await db.commit()
