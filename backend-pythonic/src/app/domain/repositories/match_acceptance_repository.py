"""
MatchAcceptance Repository Interface
"""

from abc import abstractmethod
from typing import Optional

from app.domain.entities.match_acceptance import MatchAcceptance
from app.domain.repositories.base import BaseRepository


class MatchAcceptanceRepository(BaseRepository[MatchAcceptance]):
    @abstractmethod
    async def get_by_match_player(
        self,
        match_id: int,
        summoner_name: str,
    ) -> Optional[MatchAcceptance]:
        """Busca decisão de um jogador para uma partida."""
        ...
