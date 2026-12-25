"""Lightweight tenant-scoped asset observations."""

import sqlalchemy as sa
from alembic import op

from bisheng.core.database.alembic_helpers.online import column_exists, index_exists, table_exists

revision = "f124_asset_pulse"
down_revision = "v310_f029_client_package_changelog"
branch_labels = None
depends_on = None


def _columns():
    return (
        sa.Column("tenant_id", sa.Integer, nullable=False),
        sa.Column("asset_key", sa.String(160), nullable=False),
        sa.Column("generation", sa.String(64), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(48), nullable=False),
    )


def upgrade():
    if table_exists("app_remote_dify_config") and not column_exists("app_remote_dify_config", "resume_token"):
        op.add_column("app_remote_dify_config", sa.Column("resume_token", sa.String(32)))
    if not table_exists("board_asset_pulse"):
        op.create_table(
            "board_asset_pulse",
            *_columns(),
            sa.Column("evidence_type", sa.String(16), nullable=False),
            sa.Column("attempted_at", sa.DateTime, nullable=False),
            sa.Column("checked_at", sa.DateTime, nullable=False),
            sa.Column("due_at", sa.DateTime, nullable=False),
            sa.Column("last_reachable_at", sa.DateTime),
            sa.Column("abnormal_since", sa.DateTime),
            sa.Column("latency_ms", sa.Integer),
            sa.Column("http_status", sa.Integer),
            sa.Column("event_id", sa.String(64)),
            sa.PrimaryKeyConstraint("tenant_id", "asset_key"),
        )
    if not table_exists("board_pulse_change"):
        op.create_table(
            "board_pulse_change",
            sa.Column("id", sa.String(32), primary_key=True),
            *_columns(),
            sa.Column("previous", sa.String(16), nullable=False),
            sa.Column("occurred_at", sa.DateTime, nullable=False),
        )
    if not index_exists("board_pulse_change", "ix_pulse_change_time"):
        op.create_index("ix_pulse_change_time", "board_pulse_change", ["tenant_id", "occurred_at"])


def downgrade():
    if table_exists("app_remote_dify_config") and column_exists("app_remote_dify_config", "resume_token"):
        op.drop_column("app_remote_dify_config", "resume_token")
    for name in ("board_pulse_change", "board_asset_pulse"):
        if table_exists(name):
            op.drop_table(name)
