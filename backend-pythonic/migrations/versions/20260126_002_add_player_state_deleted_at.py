"""Add player state and deleted_at

Revision ID: 002_add_player_state_deleted_at
Revises: 001_initial
Create Date: 2026-01-26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "002_add_player_state_deleted_at"
down_revision: Union[str, None] = "001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add state and deleted_at columns to players."""
    with op.batch_alter_table("players") as batch_op:
        batch_op.add_column(
            sa.Column(
                "state",
                sa.String(20),
                nullable=False,
                server_default="idle",
                comment="Estado atual do jogador",
            )
        )
        batch_op.add_column(
            sa.Column(
                "deleted_at",
                sa.DateTime(timezone=True),
                nullable=True,
                comment="Data de exclusão (soft delete)",
            )
        )


def downgrade() -> None:
    """Remove state and deleted_at columns from players."""
    with op.batch_alter_table("players") as batch_op:
        batch_op.drop_column("deleted_at")
        batch_op.drop_column("state")
