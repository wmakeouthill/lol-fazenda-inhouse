"""
SQLAlchemy DiscordConfig Repository

Implementação concreta do DiscordConfigRepository usando SQLAlchemy async.
"""

from typing import Any, Optional, Sequence, cast

from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.discord_config import DiscordConfig
from app.domain.repositories.discord_config_repository import DiscordConfigRepository


class SQLAlchemyDiscordConfigRepository(DiscordConfigRepository):
    """Implementação do repositório de configuração Discord com SQLAlchemy."""
    
    def __init__(self, session: AsyncSession):
        self._session = session
    
    async def get_by_id(self, id: int) -> Optional[DiscordConfig]:
        """Busca configuração pelo ID."""
        result = await self._session.execute(
            select(DiscordConfig).where(DiscordConfig.id == id)
        )
        return result.scalars().first()
    
    async def get_all(
        self,
        skip: int = 0,
        limit: int = 100,
    ) -> Sequence[DiscordConfig]:
        """Lista configurações com paginação."""
        result = await self._session.execute(
            select(DiscordConfig)
            .order_by(DiscordConfig.guild_name)
            .offset(skip)
            .limit(limit)
        )
        return result.scalars().all()
    
    async def add(self, entity: DiscordConfig) -> DiscordConfig:
        """Adiciona nova configuração."""
        self._session.add(entity)
        await self._session.flush()
        await self._session.refresh(entity)
        return entity
    
    async def update(self, entity: DiscordConfig) -> DiscordConfig:
        """Atualiza configuração."""
        await self._session.merge(entity)
        await self._session.flush()
        return entity
    
    async def delete(self, id: int) -> bool:
        """Remove configuração pelo ID."""
        config = await self.get_by_id(id)
        if not config:
            return False
        await self._session.delete(config)
        return True
    
    async def count(self) -> int:
        """Conta total de configurações."""
        result = await self._session.execute(
            select(func.count()).select_from(DiscordConfig)
        )
        return result.scalar() or 0
    
    async def get_by_guild_id(self, guild_id: str) -> Optional[DiscordConfig]:
        """Busca configuração pelo ID do servidor Discord."""
        result = await self._session.execute(
            select(DiscordConfig).where(DiscordConfig.guild_id == guild_id)
        )
        return result.scalars().first()
    
    async def get_active_configs(self) -> Sequence[DiscordConfig]:
        """Retorna todas as configurações ativas."""
        result = await self._session.execute(
            select(DiscordConfig)
            .where(DiscordConfig.is_active.is_(True))
            .order_by(DiscordConfig.guild_name)
        )
        return result.scalars().all()
    
    async def deactivate(self, guild_id: str) -> bool:
        """Desativa configuração de um servidor."""
        result = cast(CursorResult[Any], await self._session.execute(
            update(DiscordConfig)
            .where(DiscordConfig.guild_id == guild_id)
            .values(is_active=False)
        ))
        return (result.rowcount or 0) > 0
    
    async def upsert(self, config: DiscordConfig) -> DiscordConfig:
        """Insere ou atualiza configuração."""
        existing = await self.get_by_guild_id(config.guild_id)
        
        if existing:
            # Atualiza campos
            existing.guild_name = config.guild_name
            existing.queue_channel_id = config.queue_channel_id
            existing.matches_channel_id = config.matches_channel_id
            existing.bot_token = config.bot_token
            existing.is_active = config.is_active
            await self._session.flush()
            return existing
        else:
            # Insere novo
            return await self.add(config)
