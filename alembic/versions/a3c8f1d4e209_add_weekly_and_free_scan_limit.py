"""add_weekly_and_free_scan_limit

Revision ID: a3c8f1d4e209
Revises: 9d2e4b6a8c12
Create Date: 2026-12-07 23:15:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a3c8f1d4e209"
down_revision: Union[str, Sequence[str], None] = "9d2e4b6a8c12"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "pricing_configs",
        sa.Column("weekly_price_cents", sa.Integer(), nullable=False, server_default="6900"),
    )
    op.add_column(
        "pricing_configs",
        sa.Column("free_title", sa.String(length=80), nullable=False, server_default="Free"),
    )
    op.add_column(
        "pricing_configs",
        sa.Column("weekly_title", sa.String(length=80), nullable=False, server_default="Weekly Pro"),
    )
    op.add_column(
        "pricing_configs",
        sa.Column("free_max_scans", sa.Integer(), nullable=False, server_default="10"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("pricing_configs", "free_max_scans")
    op.drop_column("pricing_configs", "weekly_title")
    op.drop_column("pricing_configs", "free_title")
    op.drop_column("pricing_configs", "weekly_price_cents")
