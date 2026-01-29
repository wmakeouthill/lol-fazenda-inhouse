"""Add unique index for active queue players

Revision ID: 007_queue_players_unique_active
Revises: 006_idempotency_requests
Create Date: 2026-01-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "007_queue_players_unique_active"
down_revision: Union[str, None] = "006_idempotency_requests"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "uq_queue_players_active_summoner",
        "queue_players",
        ["summoner_name"],
        unique=True,
        postgresql_where=sa.text("is_active = true"),
    )


def downgrade() -> None:
    op.drop_index("uq_queue_players_active_summoner", table_name="queue_players")
