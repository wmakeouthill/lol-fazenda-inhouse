"""
SQLAlchemy EventInbox Repository

Implementação concreta do EventInboxRepository usando SQLAlchemy async.
"""

import time
from typing import Any, Optional, Sequence, cast

from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.event_inbox import EventInbox
from app.domain.repositories.event_inbox_repository import EventInboxRepository


class SQLAlchemyEventInboxRepository(EventInboxRepository):
    """Implementação do repositório de inbox de eventos com SQLAlchemy."""
    
    def __init__(self, session: AsyncSession):
        self._session = session
    
    async def get_by_id(self, id: int) -> Optional[EventInbox]:
        """Busca evento pelo ID interno."""
        result = await self._session.execute(
            select(EventInbox).where(EventInbox.id == id)
        )
        return result.scalars().first()
    
    async def get_all(
        self,
        skip: int = 0,
        limit: int = 100,
    ) -> Sequence[EventInbox]:
        """Lista eventos com paginação."""
        result = await self._session.execute(
            select(EventInbox)
            .order_by(EventInbox.timestamp.desc())
            .offset(skip)
            .limit(limit)
        )
        return result.scalars().all()
    
    async def add(self, entity: EventInbox) -> EventInbox:
        """Adiciona novo evento."""
        self._session.add(entity)
        await self._session.flush()
        await self._session.refresh(entity)
        return entity
    
    async def update(self, entity: EventInbox) -> EventInbox:
        """Atualiza evento."""
        await self._session.merge(entity)
        await self._session.flush()
        return entity
    
    async def delete(self, id: int) -> bool:
        """Remove evento pelo ID interno."""
        event = await self.get_by_id(id)
        if not event:
            return False
        await self._session.delete(event)
        return True
    
    async def count(self) -> int:
        """Conta total de eventos."""
        result = await self._session.execute(
            select(func.count()).select_from(EventInbox)
        )
        return result.scalar() or 0
    
    async def get_by_event_id(self, event_id: str) -> Optional[EventInbox]:
        """Busca evento pelo ID único."""
        result = await self._session.execute(
            select(EventInbox).where(EventInbox.event_id == event_id)
        )
        return result.scalars().first()
    
    async def exists(self, event_id: str) -> bool:
        """Verifica se evento já foi registrado."""
        result = await self._session.execute(
            select(func.count())
            .select_from(EventInbox)
            .where(EventInbox.event_id == event_id)
        )
        return (result.scalar() or 0) > 0
    
    async def get_unprocessed(
        self,
        event_type: Optional[str] = None,
        limit: int = 100,
    ) -> Sequence[EventInbox]:
        """Busca eventos não processados."""
        query = select(EventInbox).where(EventInbox.processed.is_(False))
        
        if event_type:
            query = query.where(EventInbox.event_type == event_type)
        
        query = query.order_by(EventInbox.timestamp).limit(limit)
        
        result = await self._session.execute(query)
        return result.scalars().all()
    
    async def mark_processed(self, event_id: str) -> bool:
        """Marca evento como processado."""
        result = cast(CursorResult[Any], await self._session.execute(
            update(EventInbox)
            .where(EventInbox.event_id == event_id)
            .values(processed=True)
        ))
        return (result.rowcount or 0) > 0
    
    async def get_by_match_id(self, match_id: int) -> Sequence[EventInbox]:
        """Busca todos os eventos relacionados a uma partida."""
        result = await self._session.execute(
            select(EventInbox)
            .where(EventInbox.match_id == match_id)
            .order_by(EventInbox.timestamp)
        )
        return result.scalars().all()
    
    async def cleanup_old_events(self, older_than_days: int = 30) -> int:
        """Remove eventos antigos já processados."""
        # Calcula timestamp de corte (X dias atrás em segundos Unix)
        cutoff_timestamp = int(time.time()) - (older_than_days * 24 * 60 * 60)
        
        result = cast(CursorResult[Any], await self._session.execute(
            delete(EventInbox).where(
                EventInbox.processed.is_(True),
                EventInbox.timestamp < cutoff_timestamp,
            )
        ))
        return result.rowcount or 0
