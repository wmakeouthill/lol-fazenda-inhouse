"""account_owners: dono de cada conta entre reinícios

Revision ID: 013_account_owners
Revises: 012_match_votes_result
"""
from typing import Sequence, Union

from alembic import op

revision: str = "013_account_owners"
down_revision: Union[str, None] = "012_match_votes_result"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE IF NOT EXISTS account_owners ("
        "summoner_key VARCHAR(120) PRIMARY KEY, "
        "owner VARCHAR(128) NOT NULL, "
        "evicted JSON NOT NULL, "
        "updated_at TIMESTAMP WITH TIME ZONE DEFAULT now())"
    )


def downgrade() -> None:
    # nada apaga dado de jogador: a tabela fica
    pass
