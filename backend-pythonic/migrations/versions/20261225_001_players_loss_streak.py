"""players: sequência de derrotas e índice da fila que as migrações não criavam

Revision ID: 011_players_loss_streak
Revises: 010_queue_players_session_id
"""
from typing import Sequence, Union

from alembic import op

revision: str = "011_players_loss_streak"
down_revision: Union[str, None] = "010_queue_players_session_id"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # "só se não existir": o banco de produção pode já ter sido completado à mão
    op.execute(
        "ALTER TABLE players ADD COLUMN IF NOT EXISTS "
        "custom_loss_streak INTEGER NOT NULL DEFAULT 0"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_queue_players_is_active ON queue_players (is_active)"
    )


def downgrade() -> None:
    # nada apaga dado de jogador: a coluna fica
    pass
