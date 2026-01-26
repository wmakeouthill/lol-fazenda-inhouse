"""
DiscordConfig Entity

Configuração do bot Discord para um servidor.
"""

from typing import Optional

from sqlalchemy import Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.database.base import Base


class DiscordConfig(Base):
    """
    Entidade DiscordConfig - Configuração do bot Discord.
    
    Armazena as configurações do bot para cada servidor
    Discord (guild).
    """
    
    __tablename__ = "discord_config"
    
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guild_id: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, comment="ID do servidor Discord")
    guild_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="Nome do servidor")
    queue_channel_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, comment="Canal de voz da fila")
    matches_channel_id: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, comment="Canal de notificações")
    bot_token: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="Token do bot (encriptado)")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, comment="Se bot está ativo")
    
    @property
    def is_configured(self) -> bool:
        """Verifica se está totalmente configurado."""
        return all([
            self.guild_id,
            self.queue_channel_id,
            self.bot_token,
        ])
    
    def __repr__(self) -> str:
        return f"<DiscordConfig(guild_id='{self.guild_id}', guild_name='{self.guild_name}')>"
