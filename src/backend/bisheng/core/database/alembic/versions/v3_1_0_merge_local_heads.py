"""merge local and v3.1.0 heads

Revision ID: v310_merge_local_heads
Revises: f122_merge_assistant_heads, v310_group_name_index
Create Date: 2026-12-09 14:56:33.527308

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'v310_merge_local_heads'
down_revision: Union[str, Sequence[str], None] = ('f122_merge_assistant_heads', 'v310_group_name_index')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
