"""Tenant-scoped storage for the F124 reservation and its immutable URL version."""

from sqlmodel import select

from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyConfig, RemoteDifyRelease
from bisheng.database.models.app import App


class RemoteDifyPublishRepository:
    def __init__(self, session):
        self.session = session

    async def get_app(self, app_id, tenant_id, *, lock=False):
        stmt = select(App).where(App.id == app_id, App.tenant_id == tenant_id, App.app_kind == "remote_dify")
        return (await self.session.exec(stmt.with_for_update() if lock else stmt)).first()

    async def get_config(self, app):
        stmt = select(RemoteDifyConfig).where(
            RemoteDifyConfig.app_id == app.id,
            RemoteDifyConfig.tenant_id == app.tenant_id,
        )
        return (await self.session.exec(stmt)).first()

    async def get_release(self, app_id, tenant_id, release_id):
        if release_id is None:
            return None
        stmt = select(RemoteDifyRelease).where(
            RemoteDifyRelease.id == release_id,
            RemoteDifyRelease.app_id == app_id,
            RemoteDifyRelease.tenant_id == tenant_id,
        )
        return (await self.session.exec(stmt)).first()

    async def get_latest_release(self, app_id, tenant_id):
        stmt = (
            select(RemoteDifyRelease)
            .where(RemoteDifyRelease.app_id == app_id, RemoteDifyRelease.tenant_id == tenant_id)
            .order_by(RemoteDifyRelease.version_no.desc())
            .limit(1)
        )
        return (await self.session.exec(stmt)).first()

    async def save(self, *rows):
        self.session.add_all(rows)
        await self.session.flush()
