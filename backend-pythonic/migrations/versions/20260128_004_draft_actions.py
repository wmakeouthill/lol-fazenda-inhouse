"""Add draft_actions table

Revision ID: 009_draft_actions
Revises: 008_match_acceptances
Create Date: 2026-01-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "009_draft_actions"
down_revision: Union[str, None] = "008_match_acceptances"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "draft_actions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("match_id", sa.Integer(), nullable=False),
        sa.Column("action_index", sa.Integer(), nullable=False),
        sa.Column("summoner_name", sa.String(100), nullable=False),
        sa.Column("action_type", sa.String(10), nullable=False),
        sa.Column("champion_id", sa.Integer(), nullable=False),
        sa.Column("response_body", postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("match_id", "action_index", name="uq_draft_actions_match_action"),
    )
    op.create_index("ix_draft_actions_match_id", "draft_actions", ["match_id"])


def downgrade() -> None:
    op.drop_index("ix_draft_actions_match_id", table_name="draft_actions")
    op.drop_table("draft_actions")
