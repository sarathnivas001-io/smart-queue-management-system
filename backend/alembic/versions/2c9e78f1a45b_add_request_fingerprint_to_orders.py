"""add request_fingerprint to orders

Revision ID: 2c9e78f1a45b
Revises: 1ba8a0301782
Create Date: 2026-11-18 21:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2c9e78f1a45b'
down_revision: Union[str, Sequence[str], None] = '1ba8a0301782'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add request_fingerprint column to orders table."""
    op.add_column(
        'orders',
        sa.Column('request_fingerprint', sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    """Drop request_fingerprint column from orders table."""
    op.drop_column('orders', 'request_fingerprint')
