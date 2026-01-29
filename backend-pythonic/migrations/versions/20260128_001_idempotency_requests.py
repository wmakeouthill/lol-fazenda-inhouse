"""Add idempotency_requests table

Revision ID: 006_idempotency_requests
Revises: 005_seed_special_users
Create Date: 2026-01-28
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "006_idempotency_requests"
down_revision: Union[str, None] = "005_seed_special_users"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "idempotency_requests",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("scope", sa.String(50), nullable=False, comment="Escopo da ação"),
        sa.Column("key", sa.String(100), nullable=False, comment="Idempotency-Key"),
        sa.Column("payload_hash", sa.String(64), nullable=False, comment="Hash do payload"),
        sa.Column("status", sa.String(20), nullable=False, server_default="in_progress"),
        sa.Column("response_body", postgresql.JSON(astext_type=sa.Text()), nullable=True),
        sa.Column("response_status", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("scope", "key", name="uq_idempotency_scope_key"),
    )
    op.create_index(
        "ix_idempotency_requests_scope",
        "idempotency_requests",
        ["scope"],
    )
    op.create_index(
        "ix_idempotency_requests_key",
        "idempotency_requests",
        ["key"],
    )
    op.create_index(
        "ix_idempotency_requests_created_at",
        "idempotency_requests",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_idempotency_requests_created_at", table_name="idempotency_requests")
    op.drop_index("ix_idempotency_requests_key", table_name="idempotency_requests")
    op.drop_index("ix_idempotency_requests_scope", table_name="idempotency_requests")
    op.drop_table("idempotency_requests")
