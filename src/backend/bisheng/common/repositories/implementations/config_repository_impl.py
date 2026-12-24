from sqlmodel import Session, select
from sqlmodel.ext.asyncio.session import AsyncSession

from bisheng.common.models.config import Config, ConfigKeyEnum
from bisheng.common.repositories.implementations.base_repository_impl import BaseRepositoryImpl
from bisheng.common.repositories.interfaces.config_repository import ConfigRepository


class ConfigRepositoryImpl(BaseRepositoryImpl[Config, str], ConfigRepository):
    """System settings shared across all tenants."""

    def lock_by_key(self, key: str) -> Config | None:
        # Serialize first inserts on the existing settings row, before taking a gap lock.
        self.session.exec(select(Config.id).where(Config.key == ConfigKeyEnum.INIT_DB.value).with_for_update()).first()
        statement = select(Config).where(Config.key == key).with_for_update()
        return self.session.exec(statement).first()

    def persist_with_audit(self, audit, row: Config | None = None) -> None:
        if row is not None:
            self.session.add(row)
        self.session.add(audit)
        self.session.commit()

    def __init__(self, session: AsyncSession | Session):
        super().__init__(session, Config)
