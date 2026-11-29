"""Select the conversation runtime when an assistant is created."""

import sqlalchemy as sa
from alembic import op

from bisheng.core.database.dialect_helpers import column_exists

revision = "assistant_runtime_driver"
down_revision = "assistant_managed_skills"
branch_labels = None
depends_on = None


def upgrade():
    if not column_exists(op.get_bind(), "assistant", "runtime_driver"):
        op.add_column("assistant", sa.Column("runtime_driver", sa.String(16), nullable=False, server_default="legacy"))


def downgrade():
    if column_exists(op.get_bind(), "assistant", "runtime_driver"):
        op.drop_column("assistant", "runtime_driver")
