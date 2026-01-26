"""
Setting Entity

Armazenamento de configurações key-value.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.infrastructure.database.base import Base


class Setting(Base):
    """
    Entidade Setting - Configuração do sistema.
    
    Armazena configurações genéricas do sistema
    em formato key-value (value pode ser JSON).
    """
    
    __tablename__ = "settings"
    
    # Usa settings_key como nome da coluna para compatibilidade com schema do Spring
    key: Mapped[str] = mapped_column(
        "settings_key", String(191), primary_key=True, comment="Chave da configuração"
    )
    value: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True, comment="Valor (pode ser JSON)")
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        comment="Data de criação"
    )
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        onupdate=func.now(),
        comment="Última atualização"
    )
    
    def __repr__(self) -> str:
        return f"<Setting(key='{self.key}', value='{self.value[:50] if self.value else None}...')>"
