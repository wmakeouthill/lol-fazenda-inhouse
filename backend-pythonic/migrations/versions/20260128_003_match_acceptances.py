"""Add match_acceptances table

Revision ID: 008_match_acceptances
Revises: 007_queue_players_unique_active
Create Date: 2026-01-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "008_match_acceptances"
down_revision: Union[str, None] = "007_queue_players_unique_active"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "match_acceptances",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("match_id", sa.Integer(), nullable=False),
        sa.Column("summoner_name", sa.String(100), nullable=False),
        sa.Column("accepted", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("match_id", "summoner_name", name="uq_match_acceptances_match_player"),
    )
    op.create_index("ix_match_acceptances_match_id", "match_acceptances", ["match_id"])
    op.create_index("ix_match_acceptances_summoner_name", "match_acceptances", ["summoner_name"])


def downgrade() -> None:
    op.drop_index("ix_match_acceptances_summoner_name", table_name="match_acceptances")
    op.drop_index("ix_match_acceptances_match_id", table_name="match_acceptances")
    op.drop_table("match_acceptances")
