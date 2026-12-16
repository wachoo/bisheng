"""F029: allow same-version installers with different content.

Revision ID: v310_f029_client_package_drop_version_unique
Revises: v310_f029_client_package_sha256_unique
Create Date: 2026-12-15

Changes:
  - DROP UNIQUE uq_dsh_client_package_platform_arch_version

Why: uploads are deduplicated by SHA-256 only. A rebuilt installer may reuse a
version label with different bytes; it must be stored as unpublished and only
publishing is blocked while another installer of the same platform/arch/version
remains published.
"""

from alembic import op

from bisheng.core.database.alembic_helpers.online import (
    table_exists,
    unique_constraint_exists,
)

revision = "v310_f029_client_package_drop_version_unique"
down_revision = "v310_f029_client_package_sha256_unique"
branch_labels = None
depends_on = None

TABLE = "dsh_client_package"
OLD_UNIQUE = "uq_dsh_client_package_platform_arch_version"


def upgrade():
    if not table_exists(TABLE):
        return
    if unique_constraint_exists(TABLE, OLD_UNIQUE):
        op.drop_constraint(OLD_UNIQUE, TABLE, type_="unique")


def downgrade():
    # Fails loudly when same platform/arch/version rows now coexist: resolve them
    # manually before rolling back, matching the arch migration's contract.
    if not table_exists(TABLE):
        return
    if not unique_constraint_exists(TABLE, OLD_UNIQUE):
        op.create_unique_constraint(OLD_UNIQUE, TABLE, ["platform", "arch", "version"])
