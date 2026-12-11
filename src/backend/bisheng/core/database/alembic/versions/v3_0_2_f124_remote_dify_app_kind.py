"""Distinguish hosted applications and remote Dify WebApps.

Revision ID: f124_remote_dify_app_kind
Revises: f122_merge_assistant_heads
"""

import sqlalchemy as sa
from alembic import op

from bisheng.core.database.alembic_helpers.online import column_exists

revision = "f124_remote_dify_app_kind"
down_revision = "f122_merge_assistant_heads"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not column_exists("app", "app_kind"):
        op.add_column("app", sa.Column("app_kind", sa.String(16), nullable=False, server_default="hosted"))


def downgrade() -> None:
    if column_exists("app", "app_kind"):
        op.drop_column("app", "app_kind")
