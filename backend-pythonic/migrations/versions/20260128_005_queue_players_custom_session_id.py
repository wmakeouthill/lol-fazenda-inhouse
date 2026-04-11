"""Add custom session id to queue players

Revision ID: 010_queue_players_custom_session_id
Revises: 009_draft_actions
Create Date: 2026-01-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "010_queue_players_custom_session_id"
down_revision: Union[str, None] = "009_draft_actions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "queue_players",
        sa.Column("custom_session_id", sa.String(length=255), nullable=True),
    )
    op.create_index(
        "ix_queue_players_custom_session_id",
        "queue_players",
        ["custom_session_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_queue_players_custom_session_id", table_name="queue_players")
    op.drop_column("queue_players", "custom_session_id")
