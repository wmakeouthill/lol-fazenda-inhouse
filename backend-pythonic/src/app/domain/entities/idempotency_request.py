"""
IdempotencyRequest Entity

Persistência de requisições idempotentes para ações críticas.
"""

from typing import Optional

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.dialects.postgresql import JSON
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.infrastructure.database.base import Base


class IdempotencyRequest(Base):
    """
    Entidade IdempotencyRequest.

    Garante que uma ação crítica seja processada uma única vez
    por escopo + chave de idempotência.
    """

    __tablename__ = "idempotency_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    key: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    status: Mapped[str] = mapped_column(String(20), nullable=False, default="in_progress")
    response_body: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    response_status: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    created_at: Mapped[Optional[DateTime]] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    locked_at: Mapped[Optional[DateTime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    def mark_completed(self, status_code: int, body: dict) -> None:
        self.status = "completed"
        self.response_status = status_code
        self.response_body = body

    def __repr__(self) -> str:
        return (
            f"<IdempotencyRequest(scope='{self.scope}', key='{self.key}', status='{self.status}')>"
        )
