"""match_votes: a escolha à mão (azul, vermelho, cancelar) ao lado do relato do LoL

Revision ID: 014_match_votes_choice
Revises: 013_account_owners
"""
from typing import Sequence, Union

from alembic import op

revision: str = "014_match_votes_choice"
down_revision: Union[str, None] = "013_account_owners"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE match_votes ALTER COLUMN lcu_game_id DROP NOT NULL")
    op.execute("ALTER TABLE match_votes ADD COLUMN IF NOT EXISTS choice VARCHAR(10)")
    op.execute("ALTER TABLE match_votes ADD COLUMN IF NOT EXISTS choice_weight INTEGER")
    # quantas vezes a escolha mudou: a soma é a revisão do placar, que só cresce
    op.execute(
        "ALTER TABLE match_votes ADD COLUMN IF NOT EXISTS choice_changes INTEGER NOT NULL DEFAULT 0"
    )


def downgrade() -> None:
    # nada apaga dado de jogador: as colunas ficam
    pass
