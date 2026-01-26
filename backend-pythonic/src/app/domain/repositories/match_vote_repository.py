"""
MatchVote Repository Interface

Interface para o repositório de votos de vinculação.
"""

from abc import abstractmethod
from typing import Optional, Sequence

from app.domain.entities.match_vote import MatchVote
from app.domain.repositories.base import BaseRepository


class MatchVoteRepository(BaseRepository[MatchVote]):
    """
    Interface do repositório de votos.
    
    Gerencia votos de jogadores para vincular partida customizada
    com jogo do histórico do LCU.
    """
    
    @abstractmethod
    async def get_by_match_id(self, match_id: int) -> Sequence[MatchVote]:
        """Busca todos os votos de uma partida."""
        ...
    
    @abstractmethod
    async def get_by_match_and_player(
        self,
        match_id: int,
        player_id: int,
    ) -> Optional[MatchVote]:
        """Busca voto de um jogador em uma partida específica."""
        ...
    
    @abstractmethod
    async def count_votes_for_game(
        self,
        match_id: int,
        lcu_game_id: int,
    ) -> int:
        """Conta votos para um game específico em uma partida."""
        ...
    
    @abstractmethod
    async def get_most_voted_game(
        self,
        match_id: int,
    ) -> Optional[tuple[int, int]]:
        """
        Retorna o game mais votado e sua contagem.
        
        Returns:
            Tuple (lcu_game_id, vote_count) ou None se não houver votos.
        """
        ...
    
    @abstractmethod
    async def delete_by_match_id(self, match_id: int) -> int:
        """
        Remove todos os votos de uma partida.
        
        Returns:
            Número de votos removidos.
        """
        ...
