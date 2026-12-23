"""F125: add nullable knowledge_space_scopes JSON column to assistant.

Rollback note: before downgrading in production, back up scoped assistants and
disable/unpublish assistants with non-null knowledge_space_scopes so they do not
fall back to whole-space retrieval after the column is dropped.
"""

import sqlalchemy as sa
from alembic import op

from bisheng.core.database.alembic_helpers.online import column_exists
from bisheng.core.database.dialect_helpers import JsonType

revision = "f125_assistant_space_scopes"
down_revision = "f124_asset_pulse"
branch_labels = None
depends_on = None


def upgrade():
    if not column_exists("assistant", "knowledge_space_scopes"):
        op.add_column("assistant", sa.Column("knowledge_space_scopes", JsonType, nullable=True))


def downgrade():
    if column_exists("assistant", "knowledge_space_scopes"):
        op.drop_column("assistant", "knowledge_space_scopes")
