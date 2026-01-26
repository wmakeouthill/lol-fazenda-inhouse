"""
EventInbox Entity

Caixa de eventos para processamento idempotente.
"""

from typing import Optional

from sqlalchemy import Boolean, Integer, String
from sqlalchemy.dialects.postgresql import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class EventInbox(Base):
    """
    Entidade EventInbox - Caixa de eventos.
    
    Garante processamento idempotente de eventos em
    ambiente multi-instância. Evita processar o mesmo
    evento mais de uma vez.
    """
    
    __tablename__ = "event_inbox"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, comment="ID único do evento")
    event_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True, comment="Tipo do evento")
    match_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="ID da partida relacionada")
    backend_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, comment="ID da instância backend")
    payload: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, comment="Dados do evento (JSON)")
    processed: Mapped[bool] = mapped_column(Boolean, default=False, index=True, comment="Se já foi processado")
    timestamp: Mapped[int] = mapped_column(Integer, nullable=False, comment="Timestamp Unix do evento")
    
    def mark_processed(self) -> None:
        """Marca evento como processado."""
        self.processed = True
    
    def __repr__(self) -> str:
        return (
            f"<EventInbox(event_id='{self.event_id}', "
            f"event_type='{self.event_type}', "
            f"processed={self.processed})>"
        )
