"""Fix queue_players columns - rename is_ready to is_active and add acceptance_status

Revision ID: 004_fix_queue_players_columns
Revises: 003_rename_settings_key
Create Date: 2026-01-26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '004_fix_queue_players_columns'
down_revision: Union[str, None] = '003_rename_settings_key'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Renomeia is_ready para is_active (compatível com Spring)
    op.alter_column(
        'queue_players',
        'is_ready',
        new_column_name='is_active',
        existing_type=sa.Boolean(),
        existing_nullable=True,
    )
    
    # Adiciona coluna acceptance_status
    op.add_column(
        'queue_players',
        sa.Column('acceptance_status', sa.Integer(), nullable=True, server_default='0')
    )


def downgrade() -> None:
    # Remove acceptance_status
    op.drop_column('queue_players', 'acceptance_status')
    
    # Renomeia is_active de volta para is_ready
    op.alter_column(
        'queue_players',
        'is_active',
        new_column_name='is_ready',
        existing_type=sa.Boolean(),
        existing_nullable=True,
    )
