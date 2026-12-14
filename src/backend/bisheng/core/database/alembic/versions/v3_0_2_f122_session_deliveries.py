"""Store source and production-time evidence for G-Work file receipts."""

import sqlalchemy as sa
from alembic import op

from bisheng.core.database.alembic_helpers.online import column_exists

revision = "f122_session_deliveries"
down_revision = "f122_merge_assistant_heads"
branch_labels = None
depends_on = None

TABLE = "board_runtime_event"
FIELDS = {"output_source": sa.String(16), "output_format": sa.String(16), "output_time_known": sa.Boolean()}


def upgrade():
    for name, datatype in FIELDS.items():
        if not column_exists(TABLE, name):
            op.add_column(TABLE, sa.Column(name, datatype, nullable=True))


def downgrade():
    for name in reversed(FIELDS):
        if column_exists(TABLE, name):
            op.drop_column(TABLE, name)
