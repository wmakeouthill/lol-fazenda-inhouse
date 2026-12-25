"""match_votes: número de jogo de 64 bits e o relato de cada voto

Revision ID: 012_match_votes_result
Revises: 011_players_loss_streak
"""
from typing import Sequence, Union

from alembic import op

revision: str = "012_match_votes_result"
down_revision: Union[str, None] = "011_players_loss_streak"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE match_votes ALTER COLUMN lcu_game_id TYPE BIGINT")
    op.execute("ALTER TABLE match_votes ADD COLUMN IF NOT EXISTS winner_team INTEGER")
    op.execute("ALTER TABLE match_votes ADD COLUMN IF NOT EXISTS weight INTEGER NOT NULL DEFAULT 1")
    op.execute("ALTER TABLE match_votes ADD COLUMN IF NOT EXISTS result JSON")


def downgrade() -> None:
    # nada apaga dado de jogador: as colunas ficam
    pass
