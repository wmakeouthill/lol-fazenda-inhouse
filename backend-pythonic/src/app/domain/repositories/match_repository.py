"""
Match Repository Interface

Contrato para acesso a dados de partidas.
"""

from abc import abstractmethod
from datetime import datetime
from typing import Any, Optional, Sequence

from app.domain.entities.match import Match
from app.domain.enums.match_status import MatchStatus
from app.domain.repositories.base import BaseRepository


class MatchRepository(BaseRepository[Match]):
    """Interface do repositório de partidas."""

    @abstractmethod
    async def get_by_id_for_update(self, match_id: int) -> Optional[Match]:
        """Lê a partida travando a linha até o commit."""

    @abstractmethod
    async def commit(self) -> None:
        """Grava o que foi feito até aqui e solta a conexão."""
    
    @abstractmethod
    async def get_active(self) -> Sequence[Match]:
        """Lista partidas ativas (não finalizadas ou canceladas)."""
        ...
    
    @abstractmethod
    async def get_by_status(self, status: MatchStatus) -> Sequence[Match]:
        """Lista partidas por status."""
        ...
    
    @abstractmethod
    async def get_by_player(
        self,
        summoner_name: str,
        limit: int = 50,
    ) -> Sequence[Match]:
        """Lista partidas de um jogador."""
        ...
    
    @abstractmethod
    async def get_current_match_for_player(
        self,
        summoner_name: str,
    ) -> Optional[Match]:
        """Busca partida ativa do jogador (se houver)."""
        ...
    
    @abstractmethod
    async def get_by_date_range(
        self,
        start: datetime,
        end: datetime,
    ) -> Sequence[Match]:
        """Lista partidas em um período."""
        ...
    
    @abstractmethod
    async def get_stale_matches(
        self,
        older_than_minutes: int = 60,
    ) -> Sequence[Match]:
        """Lista partidas travadas (sem atualização por X minutos)."""
        ...
    
    @abstractmethod
    async def update_status(
        self,
        match_id: int,
        new_status: MatchStatus,
    ) -> Optional[Match]:
        """Atualiza status da partida."""
        ...
    
    @abstractmethod
    async def set_winner(
        self,
        match_id: int,
        winner_team: str,
    ) -> Optional[Match]:
        """Define time vencedor."""
        ...
    
    @abstractmethod
    async def count_by_status(self, status: MatchStatus) -> int:
        """Conta partidas por status."""
        ...
    
    @abstractmethod
    async def get_recent_lanes(
        self,
        player_ids: list[int],
        per_player: int,
    ) -> dict[int, list[tuple[str, str, str]]]:
        """
        (lane dada, 1ª pedida, 2ª pedida) das últimas partidas que começaram de cada jogador,
        a mais recente primeiro. Canceladas não contam.
        """
        ...

    @abstractmethod
    async def get_kda_history(
        self, summoner_names: Sequence[str], exclude_id: int
    ) -> list[list[dict[str, Any]]]:
        """
        Nome e KDA dos participantes de cada partida encerrada de quem está em `summoner_names`.
        """
        ...

    @abstractmethod
    async def get_recent(self, limit: int = 10) -> Sequence[Match]:
        """Lista partidas mais recentes (finalizadas)."""
        ...
