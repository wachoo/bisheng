"""Persistence for deployment-wide G-WORK Desktop installers."""

from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select

from bisheng.common.errcode.dsh import DshClientPackageConflictError, DshClientPackageDuplicateError
from bisheng.core.database import get_async_db_session
from bisheng.dsh.domain.models.client_package import DshClientPackage, now


class DshClientPackageRepository:
    async def list(self, *, published_only: bool) -> list[DshClientPackage]:
        async with get_async_db_session() as session:
            statement = select(DshClientPackage).order_by(
                col(DshClientPackage.created_at).desc(), col(DshClientPackage.id).desc()
            )
            if published_only:
                statement = statement.where(col(DshClientPackage.published).is_(True))
            return list((await session.exec(statement)).all())

    async def get(self, package_id: str) -> DshClientPackage | None:
        async with get_async_db_session() as session:
            statement = select(DshClientPackage).where(DshClientPackage.id == package_id)
            return (await session.exec(statement)).one_or_none()

    async def get_by_sha256(self, sha256: str) -> DshClientPackage | None:
        async with get_async_db_session() as session:
            statement = select(DshClientPackage).where(col(DshClientPackage.sha256) == sha256)
            return (await session.exec(statement)).first()

    async def has_published_version_conflict(
        self, *, platform: str, arch: str, version: str, exclude_id: str | None = None
    ) -> bool:
        async with get_async_db_session() as session:
            statement = (
                select(DshClientPackage.id)
                .where(col(DshClientPackage.published).is_(True))
                .where(col(DshClientPackage.platform) == platform)
                .where(col(DshClientPackage.arch) == arch)
                .where(col(DshClientPackage.version) == version)
            )
            if exclude_id is not None:
                statement = statement.where(col(DshClientPackage.id) != exclude_id)
            return (await session.exec(statement)).first() is not None

    async def latest_published(self, *, platform: str, arch: str) -> DshClientPackage | None:
        async with get_async_db_session() as session:
            statement = (
                select(DshClientPackage)
                .where(col(DshClientPackage.published).is_(True))
                .where(col(DshClientPackage.platform) == platform)
                .where(col(DshClientPackage.arch) == arch)
                .order_by(col(DshClientPackage.created_at).desc(), col(DshClientPackage.id).desc())
                .limit(1)
            )
            return (await session.exec(statement)).first()

    async def create(self, **fields) -> DshClientPackage:
        async with get_async_db_session() as session:
            row = DshClientPackage(**fields)
            session.add(row)
            try:
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                if fields.get("sha256") and await self.get_by_sha256(fields["sha256"]) is not None:
                    raise DshClientPackageDuplicateError() from exc
                raise DshClientPackageConflictError() from exc
            await session.refresh(row)
            return row

    async def update_metadata(
        self, package_id: str, *, platform: str, arch: str, version: str, changelog: str | None
    ) -> DshClientPackage | None:
        async with get_async_db_session() as session:
            statement = select(DshClientPackage).where(DshClientPackage.id == package_id)
            row = (await session.exec(statement)).one_or_none()
            if row is None:
                return None
            row.platform = platform
            row.arch = arch
            row.version = version
            row.changelog = changelog
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return row

    async def set_published(self, package_id: str, published: bool) -> DshClientPackage | None:
        async with get_async_db_session() as session:
            statement = select(DshClientPackage).where(DshClientPackage.id == package_id)
            row = (await session.exec(statement)).one_or_none()
            if row is None:
                return None
            row.published = published
            row.published_at = now() if published else None
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return row

    async def delete(self, package_id: str) -> DshClientPackage | None:
        async with get_async_db_session() as session:
            statement = select(DshClientPackage).where(DshClientPackage.id == package_id)
            row = (await session.exec(statement)).one_or_none()
            if row is None:
                return None
            await session.delete(row)
            await session.commit()
            return row
