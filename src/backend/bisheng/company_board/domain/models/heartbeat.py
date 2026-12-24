"""Current observations and changes; UTC timestamps, no raw targets or user input."""

from datetime import datetime

from sqlalchemy import Index
from sqlmodel import Field, SQLModel


class AssetPulse(SQLModel, table=True):
    __tablename__ = "board_asset_pulse"

    tenant_id: int = Field(primary_key=True)
    asset_key: str = Field(primary_key=True, max_length=160)
    generation: str = Field(max_length=64)
    fingerprint: str = Field(max_length=64)
    status: str = Field(max_length=16)
    evidence_type: str = Field(max_length=16)
    reason: str = Field(max_length=48)
    attempted_at: datetime
    checked_at: datetime
    due_at: datetime
    last_reachable_at: datetime | None = None
    abnormal_since: datetime | None = None
    latency_ms: int | None = None
    http_status: int | None = None
    event_id: str | None = Field(default=None, max_length=64)


class PulseChange(SQLModel, table=True):
    __tablename__ = "board_pulse_change"
    __table_args__ = (Index("ix_pulse_change_time", "tenant_id", "occurred_at"),)

    id: str = Field(primary_key=True, max_length=32)
    tenant_id: int
    asset_key: str = Field(max_length=160)
    generation: str = Field(max_length=64)
    fingerprint: str = Field(max_length=64)
    previous: str = Field(max_length=16)
    status: str = Field(max_length=16)
    reason: str = Field(max_length=48)
    occurred_at: datetime
