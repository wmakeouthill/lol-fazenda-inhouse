"""
MatchAcceptance Entity

Persistência da aceitação/recusa de jogadores por partida.
"""

from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.infrastructure.database.base import Base


class MatchAcceptance(Base):
    """
    Entidade MatchAcceptance.

    Representa a decisão de um jogador (aceitou/recusou) para uma partida.
    """

    __tablename__ = "match_acceptances"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    summoner_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    accepted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    def __repr__(self) -> str:
        return (
            f"<MatchAcceptance(match_id={self.match_id}, summoner='{self.summoner_name}', accepted={self.accepted})>"
        )
