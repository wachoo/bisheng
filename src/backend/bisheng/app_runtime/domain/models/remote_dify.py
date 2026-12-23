"""Dify WebApp drafts and immutable URL snapshots bound to approval releases."""

from datetime import datetime

from sqlalchemy import Column, DateTime, String, UniqueConstraint, text
from sqlmodel import Field

from bisheng.common.models.base import SQLModelSerializable
from bisheng.core.config.remote_dify import MAX_REMOTE_DIFY_URL_LENGTH
from bisheng.utils import generate_uuid


class RemoteDifyConfig(SQLModelSerializable, table=True):
    __tablename__ = "app_remote_dify_config"

    app_id: str = Field(primary_key=True, max_length=36)
    tenant_id: int = Field(index=True)
    draft_url: str = Field(sa_column=Column(String(MAX_REMOTE_DIFY_URL_LENGTH), nullable=False))
    inflight_release_id: str | None = Field(default=None, max_length=36)
    current_release_id: str | None = Field(default=None, max_length=36)
    resume_token: str | None = Field(default=None, max_length=32)
    staged_release_id: str | None = Field(default=None, max_length=36)


class RemoteDifyRelease(SQLModelSerializable, table=True):
    __tablename__ = "app_remote_dify_release"
    __table_args__ = (
        UniqueConstraint("app_id", "version_no", name="uk_remote_dify_release_version"),
        UniqueConstraint("approval_instance_id", name="uk_remote_dify_release_approval"),
    )

    id: str = Field(default_factory=generate_uuid, primary_key=True, max_length=36)
    app_id: str = Field(max_length=36)
    tenant_id: int = Field(index=True)
    owner_user_id: int
    applicant_user_id: int
    kind: str = Field(max_length=16)
    version_no: int
    webapp_url: str = Field(sa_column=Column(String(MAX_REMOTE_DIFY_URL_LENGTH), nullable=False))
    previous_release_id: str | None = Field(default=None, max_length=36)
    approval_instance_id: int | None = None
    outcome: str | None = Field(default=None, max_length=16)
    create_time: datetime | None = Field(
        default=None, sa_column=Column(DateTime, nullable=False, server_default=text("CURRENT_TIMESTAMP"))
    )
