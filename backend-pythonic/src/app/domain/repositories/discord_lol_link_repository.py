"""
DiscordLolLink Repository Interface

Interface para o repositório de vinculação Discord-LoL.
"""

from abc import abstractmethod
from typing import Optional, Sequence

from app.domain.entities.discord_lol_link import DiscordLolLink
from app.domain.repositories.base import BaseRepository


class DiscordLolLinkRepository(BaseRepository[DiscordLolLink]):
    """
    Interface do repositório de vínculos Discord-LoL.
    
    Gerencia a relação entre contas Discord e contas LoL.
    """
    
    @abstractmethod
    async def get_by_discord_id(self, discord_id: str) -> Optional[DiscordLolLink]:
        """Busca vínculo pelo ID do usuário Discord."""
        ...
    
    @abstractmethod
    async def get_by_summoner_name(self, summoner_name: str) -> Optional[DiscordLolLink]:
        """Busca vínculo pelo nome de invocador."""
        ...
    
    @abstractmethod
    async def active_by_summoner(self, summoner_name: str) -> Sequence[DiscordLolLink]:
        """Vínculos ativos desta conta LoL, confirmados ou não."""

    @abstractmethod
    async def lock_writes(self) -> None:
        """Uma gravação de vínculo por vez, até o fim da transação."""

    @abstractmethod
    async def get_active_links(self) -> Sequence[DiscordLolLink]:
        """Retorna todos os vínculos ativos."""
        ...
    
    @abstractmethod
    async def verify(self, discord_id: str) -> bool:
        """
        Marca vínculo como verificado.
        
        Returns:
            True se verificou, False se não encontrou.
        """
        ...
    
    @abstractmethod
    async def deactivate(self, discord_id: str) -> bool:
        """
        Desativa vínculo de um usuário.
        
        Returns:
            True se desativou, False se não encontrou.
        """
        ...
