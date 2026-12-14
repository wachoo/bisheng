"""Merge the session-deliveries evidence and client-package arch heads.

Revision ID: f122_merge_deliveries_heads
Revises: v310_f029_client_package_arch, f122_session_deliveries
Create Date: 2026-12-11
"""

from __future__ import annotations

from collections.abc import Sequence

revision: str = "f122_merge_deliveries_heads"
down_revision: str | Sequence[str] | None = (
    "v310_f029_client_package_arch",
    "f122_session_deliveries",
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
