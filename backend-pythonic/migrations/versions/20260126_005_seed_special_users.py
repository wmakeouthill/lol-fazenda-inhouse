"""Add default special users seed

Revision ID: 005_seed_special_users
Revises: 004_fix_queue_players_columns
Create Date: 2026-01-26

Garante que system.special_users tenha valor padrão com FZD Ratoso#fzd
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "005_seed_special_users"
down_revision: Union[str, None] = "004_fix_queue_players_columns"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Insere special_users com valor padrão em formato JSON array."""
    # Remove chave antiga se existir
    op.execute("DELETE FROM settings WHERE settings_key = 'system.special_users'")
    
    # Insere com formato correto (JSON array)
    op.execute("""
        INSERT INTO settings (settings_key, value, created_at, updated_at)
        VALUES ('special_users', '["FZD Ratoso#fzd"]', NOW(), NOW())
        ON CONFLICT (settings_key) DO UPDATE
        SET value = CASE 
            WHEN settings.value IS NULL OR settings.value = '' OR settings.value = '[]'
            THEN '["FZD Ratoso#fzd"]'
            ELSE settings.value
        END,
        updated_at = NOW()
    """)


def downgrade() -> None:
    """Remove seed de special_users."""
    op.execute("""
        DELETE FROM settings 
        WHERE settings_key = 'special_users' 
        AND value = '["FZD Ratoso#fzd"]'
    """)
