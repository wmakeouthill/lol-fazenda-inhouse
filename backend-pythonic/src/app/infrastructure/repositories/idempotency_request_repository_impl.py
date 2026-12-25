"""
SQLAlchemy IdempotencyRequest Repository
"""

from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.idempotency_request import IdempotencyRequest
from app.domain.repositories.idempotency_request_repository import (
    IdempotencyRequestRepository,
)


class SQLAlchemyIdempotencyRequestRepository(IdempotencyRequestRepository):
    """Implementação do repositório de idempotência usando SQLAlchemy async."""

    def __init__(self, session: AsyncSession):
        self._session = session

    async def get_by_id(self, id: int) -> Optional[IdempotencyRequest]:
        result = await self._session.execute(
            select(IdempotencyRequest).where(IdempotencyRequest.id == id)
        )
        return result.scalars().first()

    async def get_all(
        self,
        skip: int = 0,
        limit: int = 100,
    ) -> Sequence[IdempotencyRequest]:
        result = await self._session.execute(
            select(IdempotencyRequest)
            .offset(skip)
            .limit(limit)
        )
        return result.scalars().all()

    async def add(self, entity: IdempotencyRequest) -> IdempotencyRequest:
        # savepoint: a chave repetida desfaz só este INSERT e a sessão segue utilizável
        async with self._session.begin_nested():
            self._session.add(entity)
        await self._session.refresh(entity)
        return entity

    async def commit(self) -> None:
        await self._session.commit()

    async def update(self, entity: IdempotencyRequest) -> IdempotencyRequest:
        await self._session.merge(entity)
        await self._session.flush()
        return entity

    async def delete(self, id: int) -> bool:
        entity = await self.get_by_id(id)
        if not entity:
            return False
        await self._session.delete(entity)
        return True

    async def get_by_scope_key(self, scope: str, key: str) -> Optional[IdempotencyRequest]:
        result = await self._session.execute(
            select(IdempotencyRequest).where(
                IdempotencyRequest.scope == scope,
                IdempotencyRequest.key == key,
            )
        )
        return result.scalars().first()

    async def count(self) -> int:
        """Conta total de requisições de idempotência."""
        from sqlalchemy import func
        result = await self._session.execute(
            select(func.count()).select_from(IdempotencyRequest)
        )
        return result.scalar() or 0
