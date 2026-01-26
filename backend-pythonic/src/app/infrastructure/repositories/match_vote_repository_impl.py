"""
SQLAlchemy MatchVote Repository

Implementação concreta do MatchVoteRepository usando SQLAlchemy async.
"""

from typing import Any, Optional, Sequence, cast

from sqlalchemy import delete, func, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.match_vote import MatchVote
from app.domain.repositories.match_vote_repository import MatchVoteRepository


class SQLAlchemyMatchVoteRepository(MatchVoteRepository):
    """Implementação do repositório de votos com SQLAlchemy."""
    
    def __init__(self, session: AsyncSession):
        self._session = session
    
    async def get_by_id(self, id: int) -> Optional[MatchVote]:
        """Busca voto pelo ID."""
        result = await self._session.execute(
            select(MatchVote).where(MatchVote.id == id)
        )
        return result.scalars().first()
    
    async def get_all(
        self,
        skip: int = 0,
        limit: int = 100,
    ) -> Sequence[MatchVote]:
        """Lista votos com paginação."""
        result = await self._session.execute(
            select(MatchVote)
            .order_by(MatchVote.voted_at.desc())
            .offset(skip)
            .limit(limit)
        )
        return result.scalars().all()
    
    async def add(self, entity: MatchVote) -> MatchVote:
        """Adiciona novo voto."""
        self._session.add(entity)
        await self._session.flush()
        await self._session.refresh(entity)
        return entity
    
    async def update(self, entity: MatchVote) -> MatchVote:
        """Atualiza voto (raro, mas possível)."""
        await self._session.merge(entity)
        await self._session.flush()
        return entity
    
    async def delete(self, id: int) -> bool:
        """Remove voto pelo ID."""
        vote = await self.get_by_id(id)
        if not vote:
            return False
        await self._session.delete(vote)
        return True
    
    async def count(self) -> int:
        """Conta total de votos."""
        result = await self._session.execute(
            select(func.count()).select_from(MatchVote)
        )
        return result.scalar() or 0
    
    async def get_by_match_id(self, match_id: int) -> Sequence[MatchVote]:
        """Busca todos os votos de uma partida."""
        result = await self._session.execute(
            select(MatchVote)
            .where(MatchVote.match_id == match_id)
            .order_by(MatchVote.voted_at)
        )
        return result.scalars().all()
    
    async def get_by_match_and_player(
        self,
        match_id: int,
        player_id: int,
    ) -> Optional[MatchVote]:
        """Busca voto de um jogador em uma partida específica."""
        result = await self._session.execute(
            select(MatchVote).where(
                MatchVote.match_id == match_id,
                MatchVote.player_id == player_id,
            )
        )
        return result.scalars().first()
    
    async def count_votes_for_game(
        self,
        match_id: int,
        lcu_game_id: int,
    ) -> int:
        """Conta votos para um game específico em uma partida."""
        result = await self._session.execute(
            select(func.count())
            .select_from(MatchVote)
            .where(
                MatchVote.match_id == match_id,
                MatchVote.lcu_game_id == lcu_game_id,
            )
        )
        return result.scalar() or 0
    
    async def get_most_voted_game(
        self,
        match_id: int,
    ) -> Optional[tuple[int, int]]:
        """
        Retorna o game mais votado e sua contagem.
        
        Returns:
            Tuple (lcu_game_id, vote_count) ou None se não houver votos.
        """
        result = await self._session.execute(
            select(
                MatchVote.lcu_game_id,
                func.count(MatchVote.id).label("vote_count"),
            )
            .where(MatchVote.match_id == match_id)
            .group_by(MatchVote.lcu_game_id)
            .order_by(func.count(MatchVote.id).desc())
            .limit(1)
        )
        row = result.first()
        if row:
            return (row.lcu_game_id, row.vote_count)
        return None
    
    async def delete_by_match_id(self, match_id: int) -> int:
        """Remove todos os votos de uma partida."""
        result = cast(CursorResult[Any], await self._session.execute(
            delete(MatchVote).where(MatchVote.match_id == match_id)
        ))
        return result.rowcount or 0
