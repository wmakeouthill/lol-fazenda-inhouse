"""
SQLAlchemy MatchAcceptance Repository
"""

from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.names import clean_name
from app.domain.entities.match_acceptance import MatchAcceptance
from app.domain.repositories.match_acceptance_repository import MatchAcceptanceRepository


class SQLAlchemyMatchAcceptanceRepository(MatchAcceptanceRepository):
    def __init__(self, session: AsyncSession):
        self._session = session

    async def get_by_id(self, id: int) -> Optional[MatchAcceptance]:
        result = await self._session.execute(
            select(MatchAcceptance).where(MatchAcceptance.id == id)
        )
        return result.scalars().first()

    async def get_all(self, skip: int = 0, limit: int = 100) -> Sequence[MatchAcceptance]:
        result = await self._session.execute(
            select(MatchAcceptance).offset(skip).limit(limit)
        )
        return result.scalars().all()

    async def add(self, entity: MatchAcceptance) -> MatchAcceptance:
        self._session.add(entity)
        await self._session.flush()
        await self._session.refresh(entity)
        return entity

    async def update(self, entity: MatchAcceptance) -> MatchAcceptance:
        await self._session.merge(entity)
        await self._session.flush()
        return entity

    async def delete(self, id: int) -> bool:
        entity = await self.get_by_id(id)
        if not entity:
            return False
        await self._session.delete(entity)
        return True

    async def get_by_match_player(
        self,
        match_id: int,
        summoner_name: str,
    ) -> Optional[MatchAcceptance]:
        result = await self._session.execute(
            select(MatchAcceptance).where(
                MatchAcceptance.match_id == match_id,
                MatchAcceptance.summoner_name == clean_name(summoner_name),
            )
        )
        return result.scalars().first()
