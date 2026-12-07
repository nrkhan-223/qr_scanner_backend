"""add_admin_and_entitlement_pricing

Revision ID: 7c4f2a9b1e10
Revises: 286a10cb5a32
Create Date: 2026-12-07 20:56:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "7c4f2a9b1e10"
down_revision: Union[str, Sequence[str], None] = "286a10cb5a32"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "users",
        sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "entitlements",
        sa.Column("amount_cents", sa.Integer(), nullable=True),
    )
    op.add_column(
        "entitlements",
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="BDT"),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("entitlements", "currency")
    op.drop_column("entitlements", "amount_cents")
    op.drop_column("users", "is_admin")
