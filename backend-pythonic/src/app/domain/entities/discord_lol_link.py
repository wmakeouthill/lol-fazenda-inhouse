"""
DiscordLolLink Entity

Vinculação entre conta Discord e conta LoL.
"""

from typing import Optional

from sqlalchemy import Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class DiscordLolLink(Base):
    """
    Entidade DiscordLolLink - Vínculo Discord-LoL.
    
    Permite vincular uma conta Discord com uma conta
    de League of Legends para funcionalidades integradas.
    """
    
    __tablename__ = "discord_lol_links"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    discord_id: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, comment="ID do usuário Discord")
    discord_username: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="Username Discord")
    game_name: Mapped[str] = mapped_column(String(50), nullable=False, comment="Nome no LoL")
    tag_line: Mapped[str] = mapped_column(String(10), nullable=False, comment="Tag (ex: BR1)")
    summoner_name: Mapped[str] = mapped_column(String(100), nullable=False, comment="Nome completo (GameName#Tag)")
    region: Mapped[str] = mapped_column(String(10), default="br1", comment="Região")
    verified: Mapped[bool] = mapped_column(Boolean, default=False, comment="Se verificado")
    active: Mapped[bool] = mapped_column(Boolean, default=True, comment="Se ativo")
    
    @property
    def full_name(self) -> str:
        """Retorna nome completo formatado."""
        return f"{self.game_name}#{self.tag_line}"
    
    def verify(self) -> None:
        """Marca como verificado."""
        self.verified = True
    
    def deactivate(self) -> None:
        """Desativa o vínculo."""
        self.active = False
    
    def __repr__(self) -> str:
        return (
            f"<DiscordLolLink(discord_id='{self.discord_id}', "
            f"summoner_name='{self.summoner_name}')>"
        )
