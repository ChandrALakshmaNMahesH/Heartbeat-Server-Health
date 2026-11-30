"""requests: a message from an admin to one person (to_user_id)

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('requests', schema=None) as batch_op:
        batch_op.add_column(sa.Column('to_user_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_requests_to_user_id'), ['to_user_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('requests', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_requests_to_user_id'))
        batch_op.drop_column('to_user_id')
