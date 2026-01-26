"""
SQLAlchemy Setting Repository

Implementação concreta do SettingRepository usando SQLAlchemy async.
"""

from typing import Any, Optional, Sequence, cast

from sqlalchemy import delete, func, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.setting import Setting
from app.domain.repositories.setting_repository import SettingRepository


class SQLAlchemySettingRepository(SettingRepository):
    """Implementação do repositório de configurações com SQLAlchemy."""
    
    def __init__(self, session: AsyncSession):
        self._session = session
    
    def get_by_id(self, id: int) -> Optional[Setting]:  # noqa: ARG002
        """Não aplicável - Setting usa key como PK."""
        # Este método existe por compatibilidade com BaseRepository
        # Para Setting, use get_by_key()
        return None
    
    async def get_all(
        self,
        skip: int = 0,
        limit: int = 100,
    ) -> Sequence[Setting]:
        """Lista configurações com paginação."""
        result = await self._session.execute(
            select(Setting)
            .order_by(Setting.key)
            .offset(skip)
            .limit(limit)
        )
        return result.scalars().all()
    
    async def add(self, entity: Setting) -> Setting:
        """Adiciona nova configuração."""
        self._session.add(entity)
        await self._session.flush()
        await self._session.refresh(entity)
        return entity
    
    async def update(self, entity: Setting) -> Setting:
        """Atualiza configuração."""
        await self._session.merge(entity)
        await self._session.flush()
        return entity
    
    def delete(self, id: int) -> bool:  # noqa: ARG002
        """Não aplicável - use delete_by_key()."""
        return False
    
    async def count(self) -> int:
        """Conta total de configurações."""
        result = await self._session.execute(
            select(func.count()).select_from(Setting)
        )
        return result.scalar() or 0
    
    async def get_by_key(self, key: str) -> Optional[Setting]:
        """Busca configuração pela chave."""
        result = await self._session.execute(
            select(Setting).where(Setting.key == key)
        )
        return result.scalars().first()
    
    async def get_value(self, key: str, default: Optional[str] = None) -> Optional[str]:
        """Retorna apenas o valor de uma configuração."""
        setting = await self.get_by_key(key)
        return setting.value if setting else default
    
    async def set_value(self, key: str, value: str) -> Setting:
        """Define valor de uma configuração (upsert)."""
        existing = await self.get_by_key(key)
        
        if existing:
            existing.value = value
            await self._session.flush()
            return existing
        else:
            setting = Setting(key=key, value=value)
            return await self.add(setting)
    
    async def delete_by_key(self, key: str) -> bool:
        """Remove configuração pela chave."""
        result = cast(CursorResult[Any], await self._session.execute(
            delete(Setting).where(Setting.key == key)
        ))
        return (result.rowcount or 0) > 0
    
    async def get_by_prefix(self, prefix: str) -> Sequence[Setting]:
        """Busca configurações que começam com um prefixo."""
        result = await self._session.execute(
            select(Setting)
            .where(Setting.key.like(f"{prefix}%"))
            .order_by(Setting.key)
        )
        return result.scalars().all()
