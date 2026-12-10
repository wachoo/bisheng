"""Queries through a verified application for Dify configuration and releases."""

from sqlmodel import select

from bisheng.app_runtime.domain.models.remote_dify import RemoteDifyConfig, RemoteDifyRelease
from bisheng.database.models.app import APP_KIND_REMOTE_DIFY, App


class RemoteDifyRepository:
    @staticmethod
    async def get_app(session, app_id: str, *, lock: bool = False) -> App | None:
        statement = select(App).where(App.id == app_id, App.app_kind == APP_KIND_REMOTE_DIFY)
        if lock:
            statement = statement.with_for_update()
        return (await session.exec(statement)).first()

    @staticmethod
    async def get_config(session, app: App) -> RemoteDifyConfig | None:
        statement = select(RemoteDifyConfig).where(RemoteDifyConfig.app_id == app.id)
        row = (await session.exec(statement)).first()
        return row if row is not None and row.tenant_id == app.tenant_id else None

    @staticmethod
    async def get_release(session, app: App, release_id: str | None) -> RemoteDifyRelease | None:
        if release_id is None:
            return None
        statement = select(RemoteDifyRelease).where(
            RemoteDifyRelease.id == release_id,
            RemoteDifyRelease.app_id == app.id,
        )
        row = (await session.exec(statement)).first()
        return row if row is not None and row.tenant_id == app.tenant_id else None

    @classmethod
    async def delete_config(cls, session, app: App) -> None:
        row = await cls.get_config(session, app)
        if row is not None:
            await session.delete(row)
