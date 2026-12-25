"""
SQLAlchemy DiscordLolLink Repository

Implementação concreta do DiscordLolLinkRepository usando SQLAlchemy async.
"""

from typing import Any, Optional, Sequence, cast

from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.names import normalize_identity
from app.domain.entities.discord_lol_link import DiscordLolLink
from app.domain.repositories.discord_lol_link_repository import DiscordLolLinkRepository


class SQLAlchemyDiscordLolLinkRepository(DiscordLolLinkRepository):
    """Implementação do repositório de vínculos Discord-LoL com SQLAlchemy."""
    
    def __init__(self, session: AsyncSession):
        self._session = session
    
    async def get_by_id(self, id: int) -> Optional[DiscordLolLink]:
        """Busca vínculo pelo ID."""
        result = await self._session.execute(
            select(DiscordLolLink).where(DiscordLolLink.id == id)
        )
        return result.scalars().first()
    
    async def get_all(
        self,
        skip: int = 0,
        limit: int = 100,
    ) -> Sequence[DiscordLolLink]:
        """Lista vínculos com paginação."""
        result = await self._session.execute(
            select(DiscordLolLink)
            .order_by(DiscordLolLink.summoner_name)
            .offset(skip)
            .limit(limit)
        )
        return result.scalars().all()
    
    async def add(self, entity: DiscordLolLink) -> DiscordLolLink:
        """Adiciona novo vínculo."""
        self._session.add(entity)
        await self._session.flush()
        await self._session.refresh(entity)
        return entity
    
    async def update(self, entity: DiscordLolLink) -> DiscordLolLink:
        """Atualiza vínculo."""
        await self._session.merge(entity)
        await self._session.flush()
        return entity
    
    async def delete(self, id: int) -> bool:
        """Remove vínculo pelo ID."""
        link = await self.get_by_id(id)
        if not link:
            return False
        await self._session.delete(link)
        return True
    
    async def count(self) -> int:
        """Conta total de vínculos."""
        result = await self._session.execute(
            select(func.count()).select_from(DiscordLolLink)
        )
        return result.scalar() or 0
    
    async def get_by_discord_id(self, discord_id: str) -> Optional[DiscordLolLink]:
        """Busca vínculo pelo ID do usuário Discord."""
        result = await self._session.execute(
            select(DiscordLolLink).where(DiscordLolLink.discord_id == discord_id)
        )
        return result.scalars().first()
    
    async def get_by_summoner_name(self, summoner_name: str) -> Optional[DiscordLolLink]:
        """O vínculo que vale para esta conta: ativo e confirmado pelo app (D2, E180)."""
        links = await self.active_by_summoner(summoner_name)
        return next((link for link in links if link.verified), None)

    async def active_by_summoner(self, summoner_name: str) -> Sequence[DiscordLolLink]:
        # comparado em Python: o lower() do banco não segue a regra única de nome, e são
        # poucas dezenas de vínculos
        wanted = normalize_identity(summoner_name)
        return [
            link for link in await self.get_active_links()
            if normalize_identity(link.summoner_name) == wanted
        ]

    async def lock_writes(self) -> None:
        await self._session.execute(
            select(func.pg_advisory_xact_lock(func.hashtext(DiscordLolLink.__tablename__)))
        )

    async def get_active_links(self) -> Sequence[DiscordLolLink]:
        """Retorna todos os vínculos ativos."""
        result = await self._session.execute(
            select(DiscordLolLink)
            .where(DiscordLolLink.active.is_(True))
            .order_by(DiscordLolLink.summoner_name)
        )
        return result.scalars().all()
    
    async def verify(self, discord_id: str) -> bool:
        """Marca vínculo como verificado."""
        result = cast(CursorResult[Any], await self._session.execute(
            update(DiscordLolLink)
            .where(DiscordLolLink.discord_id == discord_id)
            .values(verified=True)
        ))
        return (result.rowcount or 0) > 0
    
    async def deactivate(self, discord_id: str) -> bool:
        """Desativa vínculo de um usuário."""
        result = cast(CursorResult[Any], await self._session.execute(
            update(DiscordLolLink)
            .where(DiscordLolLink.discord_id == discord_id)
            .values(active=False)
        ))
        return (result.rowcount or 0) > 0
