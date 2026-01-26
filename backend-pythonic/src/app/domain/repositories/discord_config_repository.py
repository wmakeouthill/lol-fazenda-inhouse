"""
DiscordConfig Repository Interface

Interface para o repositório de configuração do Discord.
"""

from abc import abstractmethod
from typing import Optional, Sequence

from app.domain.entities.discord_config import DiscordConfig
from app.domain.repositories.base import BaseRepository


class DiscordConfigRepository(BaseRepository[DiscordConfig]):
    """
    Interface do repositório de configuração do Discord.
    
    Gerencia configurações do bot Discord por servidor (guild).
    """
    
    @abstractmethod
    async def get_by_guild_id(self, guild_id: str) -> Optional[DiscordConfig]:
        """Busca configuração pelo ID do servidor Discord."""
        ...
    
    @abstractmethod
    async def get_active_configs(self) -> Sequence[DiscordConfig]:
        """Retorna todas as configurações ativas."""
        ...
    
    @abstractmethod
    async def deactivate(self, guild_id: str) -> bool:
        """
        Desativa configuração de um servidor.
        
        Returns:
            True se desativou, False se não encontrou.
        """
        ...
    
    @abstractmethod
    async def upsert(self, config: DiscordConfig) -> DiscordConfig:
        """
        Insere ou atualiza configuração.
        
        Se já existir config para o guild_id, atualiza.
        Caso contrário, insere nova.
        """
        ...
