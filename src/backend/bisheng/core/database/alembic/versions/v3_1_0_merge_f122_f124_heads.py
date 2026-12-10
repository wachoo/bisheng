"""Join the F122 delivery, F124 application and 3.1 migration histories."""

revision = "v310_merge_f122_f124"
down_revision = ("f122_session_deliveries", "f124_remote_dify_app_kind", "v310_merge_local_heads")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
