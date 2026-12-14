"""F029: distinguish Intel and Apple Silicon macOS installers.

Revision ID: v310_f029_client_package_arch
Revises: f124_remote_dify_app_kind
Create Date: 2026-12-10

Changes:
  - ADD COLUMN arch VARCHAR(16) NOT NULL DEFAULT 'x64' on dsh_client_package
  - DROP UNIQUE uq_dsh_client_package_platform_version
  - CREATE UNIQUE uq_dsh_client_package_platform_arch_version (platform, arch, version)

Why: macOS ships separate Intel (x64) and Apple Silicon (arm64) builds, so
(platform, version) is no longer unique. Rows that already exist predate this
split and belong to the x64 build, which the server_default backfills.
"""

import sqlalchemy as sa
from alembic import op

from bisheng.core.database.alembic_helpers.online import (
    column_exists,
    table_exists,
    unique_constraint_exists,
)

revision = "v310_f029_client_package_arch"
down_revision = "f124_remote_dify_app_kind"
branch_labels = None
depends_on = None

TABLE = "dsh_client_package"
OLD_UNIQUE = "uq_dsh_client_package_platform_version"
NEW_UNIQUE = "uq_dsh_client_package_platform_arch_version"


def upgrade():
    # A fresh install gets the column and the new constraint from create_all.
    if not table_exists(TABLE):
        return
    if not column_exists(TABLE, "arch"):
        op.add_column(TABLE, sa.Column("arch", sa.String(16), nullable=False, server_default="x64"))
    if unique_constraint_exists(TABLE, OLD_UNIQUE):
        op.drop_constraint(OLD_UNIQUE, TABLE, type_="unique")
    if not unique_constraint_exists(TABLE, NEW_UNIQUE):
        op.create_unique_constraint(NEW_UNIQUE, TABLE, ["platform", "arch", "version"])


def downgrade():
    # Fails loudly if one platform+version already has both an x64 and an arm64
    # installer: those rows have to be resolved by hand before rolling back.
    if not table_exists(TABLE):
        return
    if unique_constraint_exists(TABLE, NEW_UNIQUE):
        op.drop_constraint(NEW_UNIQUE, TABLE, type_="unique")
    if not unique_constraint_exists(TABLE, OLD_UNIQUE):
        op.create_unique_constraint(OLD_UNIQUE, TABLE, ["platform", "version"])
    if column_exists(TABLE, "arch"):
        op.drop_column(TABLE, "arch")
