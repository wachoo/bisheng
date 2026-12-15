"""F029: store installer SHA-256 for client update verification.

Revision ID: v310_f029_client_package_sha256
Revises: f122_merge_deliveries_heads
Create Date: 2026-12-15

Changes:
  - ADD COLUMN sha256 VARCHAR(64) NULL on dsh_client_package

Why: local G-WORK Desktop clients verify downloaded update installers against the
digest published by the API. Existing rows were uploaded before hashing existed,
so the column is nullable; new uploads always populate it.
"""

import sqlalchemy as sa
from alembic import op

from bisheng.core.database.alembic_helpers.online import column_exists, table_exists

revision = "v310_f029_client_package_sha256"
down_revision = "f122_merge_deliveries_heads"
branch_labels = None
depends_on = None

TABLE = "dsh_client_package"


def upgrade():
    # A fresh install gets the column from create_all at the model's current shape.
    if not table_exists(TABLE):
        return
    if not column_exists(TABLE, "sha256"):
        op.add_column(TABLE, sa.Column("sha256", sa.String(64), nullable=True))


def downgrade():
    if not table_exists(TABLE):
        return
    if column_exists(TABLE, "sha256"):
        op.drop_column(TABLE, "sha256")
