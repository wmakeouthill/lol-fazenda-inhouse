"""
AccountOwner Entity

Em qual instalação do app cada conta está, para o reinício não esquecer (E357).
"""

from sqlalchemy import JSON, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.infrastructure.database.base import Base


class AccountOwner(Base):
    __tablename__ = "account_owners"

    summoner_key: Mapped[str] = mapped_column(String(120), primary_key=True)
    owner: Mapped[str] = mapped_column(String(128), nullable=False)
    evicted: Mapped[list] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
