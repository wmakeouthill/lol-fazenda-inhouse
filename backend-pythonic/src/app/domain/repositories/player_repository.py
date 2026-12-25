"""
Player Repository Interface

Contrato para acesso a dados de jogadores.
"""

from abc import abstractmethod
from typing import Optional, Sequence

from app.domain.entities.player import Player
from app.domain.enums.player_state import PlayerState
from app.domain.repositories.base import BaseRepository


class PlayerRepository(BaseRepository[Player]):
    """Interface do repositório de jogadores."""
    
    @abstractmethod
    async def get_by_summoner_name(self, summoner_name: str) -> Optional[Player]:
        """Busca jogador pelo nome de invocador."""
        ...
    
    @abstractmethod
    async def get_by_summoner_names(self, names: list[str]) -> dict[str, Player]:
        """Vários jogadores de uma vez, por `normalize_identity`."""
        ...

    @abstractmethod
    async def get_by_puuid(self, puuid: str) -> Optional[Player]:
        """Busca jogador pelo PUUID."""
        ...
    
    @abstractmethod
    async def get_by_discord_id(self, discord_id: str) -> Optional[Player]:
        """Busca jogador pelo ID do Discord."""
        ...
    
    @abstractmethod
    async def get_by_state(self, state: PlayerState) -> Sequence[Player]:
        """Lista jogadores por estado."""
        ...
    
    @abstractmethod
    async def get_active(self) -> Sequence[Player]:
        """Lista jogadores ativos (não deletados)."""
        ...
    
    @abstractmethod
    async def search_by_name(
        self,
        search_term: str,
        limit: int = 10,
    ) -> Sequence[Player]:
        """Busca jogadores por termo de pesquisa no nome."""
        ...
    
    @abstractmethod
    async def get_top_by_wins(self, limit: int = 10) -> Sequence[Player]:
        """Lista jogadores com mais vitórias."""
        ...
    
    @abstractmethod
    async def get_top_by_win_rate(
        self,
        limit: int = 10,
        min_matches: int = 10,
    ) -> Sequence[Player]:
        """Lista jogadores com melhor taxa de vitória (mínimo de partidas)."""
        ...
    
    @abstractmethod
    async def exists_by_summoner_name(self, summoner_name: str) -> bool:
        """Verifica se jogador existe pelo nome."""
        ...
    
    @abstractmethod
    async def update_state(
        self,
        summoner_name: str,
        new_state: PlayerState,
    ) -> Optional[Player]:
        """Atualiza estado do jogador."""
        ...
    
    @abstractmethod
    async def bulk_update_state(
        self,
        summoner_names: list[str],
        new_state: PlayerState,
    ) -> int:
        """Atualiza estado de múltiplos jogadores."""
        ...
