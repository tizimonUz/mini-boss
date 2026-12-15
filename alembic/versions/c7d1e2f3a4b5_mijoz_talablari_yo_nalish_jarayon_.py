"""mijoz talablari: bo'lim yo'nalishi, jarayonda, bichuvchi, sotuvchiga berish, valyuta ayirboshlash

Revision ID: c7d1e2f3a4b5
Revises: b3baa2dde679
Create Date: 2026-12-15 23:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'c7d1e2f3a4b5'
down_revision: Union[str, Sequence[str], None] = 'b3baa2dde679'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('stage_works', sa.Column('next_stage', sa.String(length=20), nullable=True))
    op.add_column('batches', sa.Column('worker_id', sa.Integer(), nullable=True))
    op.create_index(op.f('ix_batches_worker_id'), 'batches', ['worker_id'], unique=False)
    op.create_foreign_key('fk_batches_worker_id', 'batches', 'workers', ['worker_id'], ['id'])
    for t in ('stock_balances', 'stock_moves', 'sale_items'):
        op.add_column(t, sa.Column('seller_id', sa.Integer(), nullable=True))
        op.create_foreign_key(f'fk_{t}_seller_id', t, 'users', ['seller_id'], ['id'])
    op.create_table(
        'stage_takes',
        sa.Column('batch_id', sa.Integer(), nullable=False),
        sa.Column('stage', sa.String(length=20), nullable=False),
        sa.Column('worker_id', sa.Integer(), nullable=False),
        sa.Column('qty', sa.Integer(), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['batch_id'], ['batches.id']),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.ForeignKeyConstraint(['worker_id'], ['workers.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_stage_takes_batch_stage', 'stage_takes', ['batch_id', 'stage'], unique=False)
    op.create_index(op.f('ix_stage_takes_date'), 'stage_takes', ['date'], unique=False)
    op.create_table(
        'currency_exchanges',
        sa.Column('direction', sa.String(length=12), nullable=False),
        sa.Column('usd_amount', sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column('rate', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('uzs_amount', sa.BigInteger(), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('note', sa.String(length=500), nullable=True),
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('deleted_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['created_by'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_currency_exchanges_date'), 'currency_exchanges', ['date'], unique=False)


def downgrade() -> None:
    op.drop_table('currency_exchanges')
    op.drop_table('stage_takes')  # indekslari bilan birga (FK indeksini alohida o'chirib bo'lmaydi)
    for t in ('sale_items', 'stock_moves', 'stock_balances'):
        op.drop_constraint(f'fk_{t}_seller_id', t, type_='foreignkey')
        op.drop_column(t, 'seller_id')
    op.drop_constraint('fk_batches_worker_id', 'batches', type_='foreignkey')
    op.drop_index(op.f('ix_batches_worker_id'), table_name='batches')
    op.drop_column('batches', 'worker_id')
    op.drop_column('stage_works', 'next_stage')
