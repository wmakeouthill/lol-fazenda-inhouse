"""
Queue Player Repository Interface

Contrato para acesso a dados da fila.
"""

from abc import abstractmethod
from typing import Optional, Sequence

from app.domain.entities.queue_player import QueuePlayer
from app.domain.enums.lane import Lane
from app.domain.repositories.base import BaseRepository


class QueuePlayerRepository(BaseRepository[QueuePlayer]):
    """Interface do repositório de jogadores na fila."""
    
    @abstractmethod
    async def get_by_summoner_name(
        self,
        summoner_name: str,
    ) -> Optional[QueuePlayer]:
        """Busca jogador na fila pelo nome."""
        ...
    
    @abstractmethod
    async def get_all_in_queue(self) -> Sequence[QueuePlayer]:
        """Lista todos os jogadores na fila (ordenados por tempo de entrada)."""
        ...
    
    @abstractmethod
    async def get_by_lane_preference(self, lane: Lane) -> Sequence[QueuePlayer]:
        """Lista jogadores que preferem uma lane específica."""
        ...
    
    @abstractmethod
    async def get_ready_players(self, count: int = 10) -> Sequence[QueuePlayer]:
        """Lista os N primeiros jogadores prontos para partida."""
        ...
    
    @abstractmethod
    async def is_in_queue(self, summoner_name: str) -> bool:
        """Verifica se jogador está na fila."""
        ...
    
    @abstractmethod
    async def remove_by_summoner_name(self, summoner_name: str) -> bool:
        """Remove jogador da fila pelo nome."""
        ...
    
    @abstractmethod
    async def remove_many(self, summoner_names: list[str]) -> int:
        """Remove múltiplos jogadores da fila."""
        ...
    
    @abstractmethod
    async def clear_all(self) -> int:
        """Limpa toda a fila."""
        ...
    
    @abstractmethod
    async def update_acceptance(
        self,
        summoner_name: str,
        accepted: bool,
    ) -> Optional[QueuePlayer]:
        """Atualiza status de aceitação do jogador."""
        ...
    
    @abstractmethod
    async def get_average_wait_time_seconds(self) -> float:
        """Calcula tempo médio de espera na fila."""
        ...

    @abstractmethod
    async def commit(self) -> None:
        """Grava o que foi feito na sessão da fila."""
        ...
