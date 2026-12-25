"""
SQLAlchemy Player Repository

Implementação concreta do PlayerRepository usando SQLAlchemy async.
"""

from typing import Any, Optional, Sequence, cast

from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.names import clean_name, normalize_identity
from app.domain.entities.discord_lol_link import DiscordLolLink
from app.domain.entities.player import Player
from app.domain.enums.player_state import PlayerState
from app.domain.repositories.player_repository import PlayerRepository


# o nome como se compara: cadastro antigo pode estar decomposto (E297, E302)
_NAME = func.lower(func.normalize(Player.summoner_name))


class SQLAlchemyPlayerRepository(PlayerRepository):
    """Implementação do repositório de jogadores com SQLAlchemy."""
    
    def __init__(self, session: AsyncSession):
        self._session = session
    
    async def get_by_id(self, id: int) -> Optional[Player]:
        """Busca jogador pelo ID."""
        result = await self._session.execute(
            select(Player).where(Player.id == id)
        )
        return result.scalars().first()
    
    async def get_all(
        self,
        skip: int = 0,
        limit: int = 100,
    ) -> Sequence[Player]:
        """Lista jogadores com paginação."""
        result = await self._session.execute(
            select(Player)
            .where(Player.deleted_at.is_(None))
            .order_by(Player.summoner_name)
            .offset(skip)
            .limit(limit)
        )
        return result.scalars().all()
    
    async def add(self, entity: Player) -> Player:
        """Adiciona novo jogador."""
        # savepoint: se outro pedido criou o jogador primeiro, a sessão segue utilizável
        async with self._session.begin_nested():
            self._session.add(entity)
        await self._session.refresh(entity)
        return entity
    
    async def update(self, entity: Player) -> Player:
        """Atualiza jogador."""
        merged = await self._session.merge(entity)
        await self._session.flush()
        await self._session.refresh(merged)
        return merged
    
    async def delete(self, id: int) -> bool:
        """Remove jogador (hard delete)."""
        player = await self.get_by_id(id)
        if not player:
            return False
        await self._session.delete(player)
        return True
    
    async def count(self) -> int:
        """Conta jogadores ativos."""
        result = await self._session.execute(
            select(func.count()).select_from(Player).where(Player.deleted_at.is_(None))
        )
        return result.scalar() or 0
    
    async def get_by_summoner_name(self, summoner_name: str) -> Optional[Player]:
        """Busca jogador pelo nome de invocador."""
        result = await self._session.execute(
            select(Player).where(
                _NAME == func.lower(clean_name(summoner_name)),
                Player.deleted_at.is_(None),
            )
        )
        return result.scalars().first()
    
    async def get_by_summoner_names(self, names: list[str]) -> dict[str, Player]:
        """Os cadastrados destes nomes numa consulta só, por `normalize_identity`."""
        result = await self._session.execute(
            select(Player).where(
                _NAME.in_([func.lower(clean_name(name)) for name in names]),
                Player.deleted_at.is_(None),
            )
        )
        return {normalize_identity(p.summoner_name): p for p in result.scalars()}

    async def get_by_puuid(self, puuid: str) -> Optional[Player]:
        """Busca jogador pelo PUUID."""
        result = await self._session.execute(
            select(Player).where(
                Player.puuid == puuid,
                Player.deleted_at.is_(None),
            )
        )
        return result.scalars().first()
    
    async def get_by_discord_id(self, discord_id: str) -> Optional[Player]:
        """Busca jogador pelo ID do Discord."""
        result = await self._session.execute(
            select(Player)
            .join(
                DiscordLolLink,
                _NAME == func.lower(func.normalize(DiscordLolLink.summoner_name)),
            )
            .where(
                DiscordLolLink.discord_id == discord_id,
                DiscordLolLink.active.is_(True),
                Player.deleted_at.is_(None),
            )
        )
        return result.scalars().first()
    
    async def get_by_state(self, state: PlayerState) -> Sequence[Player]:
        """Lista jogadores por estado."""
        result = await self._session.execute(
            select(Player).where(
                Player.state == state,
                Player.deleted_at.is_(None),
            )
        )
        return result.scalars().all()
    
    async def get_active(self) -> Sequence[Player]:
        """Lista jogadores ativos (não deletados)."""
        result = await self._session.execute(
            select(Player)
            .where(Player.deleted_at.is_(None))
            .order_by(Player.summoner_name)
        )
        return result.scalars().all()
    
    async def search_by_name(
        self,
        search_term: str,
        limit: int = 10,
    ) -> Sequence[Player]:
        """Busca jogadores por termo de pesquisa."""
        result = await self._session.execute(
            select(Player)
            .where(
                _NAME.contains(func.lower(search_term)),
                Player.deleted_at.is_(None),
            )
            .order_by(Player.summoner_name)
            .limit(limit)
        )
        return result.scalars().all()
    
    async def get_top_by_wins(self, limit: int = 10) -> Sequence[Player]:
        """Lista jogadores com mais vitórias."""
        result = await self._session.execute(
            select(Player)
            .where(Player.deleted_at.is_(None))
            .order_by(Player.wins.desc())
            .limit(limit)
        )
        return result.scalars().all()
    
    async def get_top_by_win_rate(
        self,
        limit: int = 10,
        min_matches: int = 10,
    ) -> Sequence[Player]:
        """Lista jogadores com melhor taxa de vitória."""
        result = await self._session.execute(
            select(Player)
            .where(
                Player.deleted_at.is_(None),
                (Player.wins + Player.losses) >= min_matches,
            )
            .order_by(
                (Player.wins * 1.0 / func.nullif(Player.wins + Player.losses, 0)).desc()
            )
            .limit(limit)
        )
        return result.scalars().all()
    
    async def exists_by_summoner_name(self, summoner_name: str) -> bool:
        """Verifica se jogador existe pelo nome."""
        result = await self._session.execute(
            select(func.count())
            .select_from(Player)
            .where(
                _NAME == func.lower(clean_name(summoner_name)),
                Player.deleted_at.is_(None),
            )
        )
        count = result.scalar() or 0
        return count > 0
    
    async def update_state(
        self,
        summoner_name: str,
        new_state: PlayerState,
    ) -> Optional[Player]:
        """Atualiza estado do jogador."""
        await self._session.execute(
            update(Player)
            .where(_NAME == func.lower(clean_name(summoner_name)))
            .values(state=new_state)
        )
        return await self.get_by_summoner_name(summoner_name)
    
    async def bulk_update_state(
        self,
        summoner_names: list[str],
        new_state: PlayerState,
    ) -> int:
        """Atualiza estado de múltiplos jogadores."""
        if not summoner_names:
            return 0
        
        # os dois lados minusculados pelo banco: o Python trata "İ" de outro jeito
        result = cast(CursorResult[Any], await self._session.execute(
            update(Player)
            .where(
                _NAME.in_(
                    [func.lower(clean_name(name)) for name in summoner_names]
                )
            )
            .values(state=new_state)
        ))
        return result.rowcount or 0
