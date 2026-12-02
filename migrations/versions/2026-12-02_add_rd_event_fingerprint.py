"""add_rd_event_fingerprint

Revision ID: 4f8a038cabd7
Revises: a7618ca1ab8b
Create Date: 2026-12-02 15:41:05.776158

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4f8a038cabd7'
down_revision: Union[str, Sequence[str], None] = 'a7618ca1ab8b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add a unique business fingerprint to rd_event for idempotent event creation."""
    with op.batch_alter_table('rd_event', schema=None) as batch_op:
        batch_op.add_column(sa.Column('fingerprint', sa.String(length=64), nullable=True))
        batch_op.create_unique_constraint(batch_op.f('rd_event_fingerprint_key'), ['fingerprint'])


def downgrade() -> None:
    """Remove the rd_event fingerprint."""
    with op.batch_alter_table('rd_event', schema=None) as batch_op:
        batch_op.drop_constraint(batch_op.f('rd_event_fingerprint_key'), type_='unique')
        batch_op.drop_column('fingerprint')
