"""user grants (extra rights approved by a broker admin), requests and their messages

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('grants', sa.JSON(), nullable=False, server_default='[]'))
    # users who could already see everything keep it (nobody loses access with this upgrade)
    op.execute("""UPDATE users SET grants='["server_health","logs","alerts_ack"]'
                  WHERE role_id IN (SELECT id FROM roles WHERE name IN ('VIEWER','OPERATOR'))""")
    op.create_table('requests',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('username', sa.String(length=64), nullable=False),
        sa.Column('broker_id', sa.Integer(), nullable=True),
        sa.Column('to_role', sa.String(length=32), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('permission', sa.String(length=32), nullable=True),
        sa.Column('subject', sa.String(length=200), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['broker_id'], ['brokers.id'], name=op.f('fk_requests_broker_id_brokers'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_requests_user_id_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_requests')),
        sqlite_autoincrement=True)
    with op.batch_alter_table('requests', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_requests_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_requests_broker_id'), ['broker_id'], unique=False)
    op.create_table('request_messages',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('request_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=True),
        sa.Column('username', sa.String(length=64), nullable=False),
        sa.Column('subject', sa.String(length=200), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['request_id'], ['requests.id'], name=op.f('fk_request_messages_request_id_requests'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_request_messages_user_id_users'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_request_messages')),
        sqlite_autoincrement=True)
    with op.batch_alter_table('request_messages', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_request_messages_request_id'), ['request_id'], unique=False)


def downgrade() -> None:
    op.drop_table('request_messages')
    op.drop_table('requests')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('grants')
