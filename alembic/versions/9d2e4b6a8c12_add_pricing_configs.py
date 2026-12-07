"""add_pricing_configs

Revision ID: 9d2e4b6a8c12
Revises: 7c4f2a9b1e10
Create Date: 2026-12-07 21:46:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "9d2e4b6a8c12"
down_revision: Union[str, Sequence[str], None] = "7c4f2a9b1e10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "pricing_configs",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("monthly_price_cents", sa.Integer(), nullable=False),
        sa.Column("lifetime_price_cents", sa.Integer(), nullable=False),
        sa.Column("monthly_title", sa.String(length=80), nullable=False),
        sa.Column("lifetime_title", sa.String(length=80), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("pricing_configs")
