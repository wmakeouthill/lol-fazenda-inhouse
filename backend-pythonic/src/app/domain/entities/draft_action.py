"""
DraftAction Entity

Persistência de ações do draft (pick/ban).
"""

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.dialects.postgresql import JSON
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.infrastructure.database.base import Base


class DraftAction(Base):
    """Entidade DraftAction."""

    __tablename__ = "draft_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    action_index: Mapped[int] = mapped_column(Integer, nullable=False)
    summoner_name: Mapped[str] = mapped_column(String(100), nullable=False)
    action_type: Mapped[str] = mapped_column(String(10), nullable=False)
    champion_id: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[dict] = mapped_column(JSON, nullable=True)
    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    def __repr__(self) -> str:
        return (
            f"<DraftAction(match_id={self.match_id}, action_index={self.action_index}, summoner='{self.summoner_name}')>"
        )
