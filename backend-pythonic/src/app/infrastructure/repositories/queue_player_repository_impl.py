"""
SQLAlchemy Queue Player Repository

Implementação concreta do QueuePlayerRepository usando SQLAlchemy async.
"""

from typing import Any, Optional, Sequence, cast

from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.names import clean_name
from app.domain.entities.queue_player import QueuePlayer
from app.domain.enums.lane import Lane
from app.domain.repositories.queue_player_repository import QueuePlayerRepository


class SQLAlchemyQueuePlayerRepository(QueuePlayerRepository):
    """Implementação do repositório de fila com SQLAlchemy."""
    
    def __init__(self, session: AsyncSession):
        self._session = session
    
    async def get_by_id(self, id: int) -> Optional[QueuePlayer]:
        """Busca entrada na fila pelo ID."""
        result = await self._session.execute(
            select(QueuePlayer).where(QueuePlayer.id == id)
        )
        return result.scalars().first()
    
    async def get_all(
        self,
        skip: int = 0,
        limit: int = 100,
    ) -> Sequence[QueuePlayer]:
        """Lista entradas na fila com paginação."""
        result = await self._session.execute(
            select(QueuePlayer)
            .order_by(QueuePlayer.join_time)
            .offset(skip)
            .limit(limit)
        )
        return result.scalars().all()
    
    async def add(self, entity: QueuePlayer) -> QueuePlayer:
        """Adiciona jogador à fila."""
        self._session.add(entity)
        await self._session.flush()
        await self._session.refresh(entity)
        return entity
    
    async def update(self, entity: QueuePlayer) -> QueuePlayer:
        """Atualiza entrada na fila."""
        await self._session.merge(entity)
        await self._session.flush()
        return entity
    
    async def delete(self, id: int) -> bool:
        """Remove entrada da fila pelo ID."""
        result = cast(CursorResult[Any], await self._session.execute(
            delete(QueuePlayer).where(QueuePlayer.id == id)
        ))
        return (result.rowcount or 0) > 0
    
    async def count(self) -> int:
        """Conta jogadores na fila."""
        result = await self._session.execute(
            select(func.count()).select_from(QueuePlayer)
        )
        return result.scalar() or 0
    
    async def get_by_summoner_name(
        self,
        summoner_name: str,
        active_only: bool = False,
    ) -> Optional[QueuePlayer]:
        """
        Busca jogador na fila pelo nome.
        
        Args:
            summoner_name: Nome do invocador
            active_only: Se True, retorna apenas se estiver ativo na fila
        """
        query = select(QueuePlayer).where(
            func.lower(QueuePlayer.summoner_name) == func.lower(clean_name(summoner_name))
        )
        if active_only:
            query = query.where(QueuePlayer.active.is_(True))
        
        result = await self._session.execute(query)
        return result.scalars().first()
    
    async def get_all_in_queue(self) -> Sequence[QueuePlayer]:
        """Lista todos os jogadores na fila (ordenados por tempo)."""
        result = await self._session.execute(
            select(QueuePlayer)
            .where(QueuePlayer.active.is_(True))
            .order_by(QueuePlayer.join_time)
        )
        return result.scalars().all()
    
    async def get_by_lane_preference(self, lane: Lane) -> Sequence[QueuePlayer]:
        """Lista jogadores que preferem uma lane específica."""
        result = await self._session.execute(
            select(QueuePlayer)
            .where(
                QueuePlayer.active.is_(True),
                (
                    (QueuePlayer.primary_lane == lane.value)
                    | (QueuePlayer.secondary_lane == lane.value)
                    | (QueuePlayer.primary_lane == Lane.FILL.value)
                    | (QueuePlayer.secondary_lane == Lane.FILL.value)
                ),
            )
            .order_by(QueuePlayer.join_time)
        )
        return result.scalars().all()
    
    async def get_ready_players(self, count: int = 10) -> Sequence[QueuePlayer]:
        """Trava os N primeiros jogadores prontos até o fim da transação."""
        result = await self._session.execute(
            select(QueuePlayer)
            .where(QueuePlayer.active.is_(True))
            .order_by(QueuePlayer.join_time)
            .limit(count)
            .with_for_update(skip_locked=True)
        )
        return result.scalars().all()
    
    async def is_in_queue(self, summoner_name: str) -> bool:
        """Verifica se jogador está na fila (apenas registros ativos)."""
        result = await self._session.execute(
            select(func.count())
            .select_from(QueuePlayer)
            .where(
                func.lower(QueuePlayer.summoner_name) == func.lower(clean_name(summoner_name)),
                QueuePlayer.active.is_(True)
            )
        )
        count = result.scalar() or 0
        return count > 0
    
    async def remove_by_summoner_name(self, summoner_name: str) -> bool:
        """Remove jogador da fila pelo nome."""
        result = cast(CursorResult[Any], await self._session.execute(
            delete(QueuePlayer).where(
                func.lower(QueuePlayer.summoner_name) == func.lower(clean_name(summoner_name))
            )
        ))
        return (result.rowcount or 0) > 0
    
    async def remove_many(self, summoner_names: list[str]) -> int:
        """Remove múltiplos jogadores da fila."""
        if not summoner_names:
            return 0
        
        # os dois lados minusculados pelo banco: o Python trata "İ" de outro jeito
        result = cast(CursorResult[Any], await self._session.execute(
            delete(QueuePlayer).where(
                func.lower(QueuePlayer.summoner_name).in_(
                    [func.lower(clean_name(name)) for name in summoner_names]
                )
            )
        ))
        return result.rowcount or 0
    
    async def clear_all(self) -> int:
        """Limpa toda a fila."""
        result = cast(CursorResult[Any], await self._session.execute(delete(QueuePlayer)))
        return result.rowcount or 0
    
    async def update_acceptance(
        self,
        summoner_name: str,
        accepted: bool,
    ) -> Optional[QueuePlayer]:
        """Atualiza status de aceitação."""
        await self._session.execute(
            update(QueuePlayer)
            .where(func.lower(QueuePlayer.summoner_name) == func.lower(clean_name(summoner_name)))
            .values(
                acceptance_status=1 if accepted else 2,
            )
        )
        return await self.get_by_summoner_name(summoner_name)
    
    async def get_average_wait_time_seconds(self) -> float:
        """Calcula tempo médio de espera na fila."""
        players = await self.get_all_in_queue()
        
        if not players:
            return 0.0
        
        total_wait = sum(p.wait_time_seconds for p in players)
        return total_wait / len(players)

    async def commit(self) -> None:
        await self._session.commit()
