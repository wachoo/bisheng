"""F029: store installer changelog shown to desktop clients.

Revision ID: v310_f029_client_package_changelog
Revises: v310_f029_client_package_drop_version_unique
Create Date: 2026-12-16

Changes:
  - ADD COLUMN changelog TEXT NULL on dsh_client_package

Why: administrators enter a multi-paragraph release note when editing an
installer; existing rows have no changelog and remain valid.
"""

import sqlalchemy as sa
from alembic import op

from bisheng.core.database.alembic_helpers.online import column_exists, table_exists

revision = "v310_f029_client_package_changelog"
down_revision = "v310_f029_client_package_drop_version_unique"
branch_labels = None
depends_on = None

TABLE = "dsh_client_package"


def upgrade():
    if not table_exists(TABLE):
        return
    if not column_exists(TABLE, "changelog"):
        op.add_column(TABLE, sa.Column("changelog", sa.Text(), nullable=True))


def downgrade():
    if not table_exists(TABLE):
        return
    if column_exists(TABLE, "changelog"):
        op.drop_column(TABLE, "changelog")
