"""Deployment-wide G-WORK Desktop installers; bytes live in object storage."""

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Boolean, Column, String, UniqueConstraint, false
from sqlmodel import Field

from bisheng.common.models.base import SQLModelSerializable


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class DshClientPackage(SQLModelSerializable, table=True):
    """One uploaded installer. Deliberately has no tenant_id: the Desktop client is
    distributed for the whole deployment, not per tenant."""

    __tablename__ = "dsh_client_package"
    __table_args__ = (
        UniqueConstraint("platform", "arch", "version", name="uq_dsh_client_package_platform_arch_version"),
        UniqueConstraint("sha256", name="uq_dsh_client_package_sha256"),
    )

    id: str = Field(default_factory=lambda: uuid4().hex, primary_key=True, max_length=32)
    platform: str = Field(max_length=16, index=True)
    # macOS ships separate Intel and Apple Silicon builds, so one platform+version is
    # not unique on its own.
    arch: str = Field(sa_column=Column(String(16), nullable=False, server_default="x64"))
    version: str = Field(max_length=64)
    file_name: str = Field(max_length=255)
    object_key: str = Field(max_length=512)
    size: int
    # Lowercase SHA-256 of the stored installer bytes; null only for rows uploaded
    # before hashing was introduced.
    sha256: str | None = Field(default=None, max_length=64)
    published: bool = Field(default=False, sa_column=Column(Boolean, nullable=False, server_default=false()))
    created_at: datetime = Field(default_factory=now)
    published_at: datetime | None = Field(default=None)
