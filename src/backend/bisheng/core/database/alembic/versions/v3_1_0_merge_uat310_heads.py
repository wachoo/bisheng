"""Join the 3.0.2 delivery history and the 3.1 schema without replaying either."""

revision = "v310_merge_uat310_heads"
down_revision = ("f122_merge_deliveries_heads", "v310_merge_local_heads")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
