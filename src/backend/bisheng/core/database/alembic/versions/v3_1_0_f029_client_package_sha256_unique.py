"""F029: deduplicate uploaded installers by SHA-256.

Revision ID: v310_f029_client_package_sha256_unique
Revises: v310_f029_client_package_sha256
Create Date: 2026-12-15

Changes:
  - CREATE UNIQUE uq_dsh_client_package_sha256 on dsh_client_package (sha256)

Why: the stored installer digest is the content identity. Re-uploading the same
installer under another version/name must be rejected; legacy rows with NULL
digests remain allowed by the unique constraint.
"""

from alembic import op

from bisheng.core.database.alembic_helpers.online import (
    table_exists,
    unique_constraint_exists,
)

revision = "v310_f029_client_package_sha256_unique"
down_revision = "v310_f029_client_package_sha256"
branch_labels = None
depends_on = None

TABLE = "dsh_client_package"
UNIQUE = "uq_dsh_client_package_sha256"


def upgrade():
    if not table_exists(TABLE):
        return
    if not unique_constraint_exists(TABLE, UNIQUE):
        op.create_unique_constraint(UNIQUE, TABLE, ["sha256"])


def downgrade():
    if not table_exists(TABLE):
        return
    if unique_constraint_exists(TABLE, UNIQUE):
        op.drop_constraint(UNIQUE, TABLE, type_="unique")
