"""Join the deployed company board and assistant runtime migration histories."""

revision = "f122_merge_assistant_heads"
down_revision = ("f122_board_evidence", "assistant_runtime_driver")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
