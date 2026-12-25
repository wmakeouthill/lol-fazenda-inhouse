"""
SQLAlchemy Match Repository

Implementação concreta do MatchRepository usando SQLAlchemy async.
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Sequence

from sqlalchemy import cast, ColumnElement, func, literal_column, or_, select, String, text, update
from sqlalchemy.dialects.postgresql import JSON, JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.match import Match
from app.domain.enums.match_status import MatchStatus
from app.domain.names import clean_name, stored_name
from app.domain.repositories.match_repository import MatchRepository


def player_name_filter(summoner_name: str) -> ColumnElement[bool]:
    """Partidas com o nome em um dos times. O JSON guarda "ã" como \\u00e3: só o jsonb o desfaz."""
    pattern = f"%{clean_name(summoner_name)}%"
    return or_(
        cast(cast(Match.team1_players_json, JSONB), String).ilike(pattern),
        cast(cast(Match.team2_players_json, JSONB), String).ilike(pattern),
    )


# o participants_data de uma partida tem dezenas de KB: só estes quatro campos saem do banco
_PARTICIPANTS_KDA = literal_column("""(
    select json_agg(row_to_json(p))
    from json_to_recordset(case when json_typeof(custom_matches.participants_data) = 'array'
                                then custom_matches.participants_data else '[]'::json end)
         as p("summonerName" text, kills text, deaths text, assists text)
)""", JSON)


class SQLAlchemyMatchRepository(MatchRepository):
    """Implementação do repositório de partidas com SQLAlchemy."""
    
    # Status considerados "ativos" (partida em andamento)
    ACTIVE_STATUSES = tuple(
        status.value for status in MatchStatus.get_active_statuses()
    )
    
    def __init__(self, session: AsyncSession):
        self._session = session
    
    async def get_by_id(self, id: int) -> Optional[Match]:
        """Busca partida pelo ID."""
        result = await self._session.execute(
            select(Match).where(Match.id == id)
        )
        return result.scalars().first()
    
    async def get_by_id_for_update(self, match_id: int) -> Optional[Match]:
        result = await self._session.execute(
            select(Match)
            .where(Match.id == match_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalars().first()

    async def commit(self) -> None:
        await self._session.commit()

    async def get_all(
        self,
        skip: int = 0,
        limit: int = 100,
    ) -> Sequence[Match]:
        """Lista partidas com paginação."""
        result = await self._session.execute(
            select(Match)
            .order_by(Match.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        return result.scalars().all()
    
    async def add(self, entity: Match) -> Match:
        """Adiciona nova partida."""
        self._session.add(entity)
        await self._session.flush()
        await self._session.refresh(entity)
        return entity
    
    async def update(self, entity: Match) -> Match:
        """Atualiza partida."""
        await self._session.merge(entity)
        await self._session.flush()
        return entity
    
    async def delete(self, id: int) -> bool:
        """Remove partida (hard delete)."""
        match = await self.get_by_id(id)
        if not match:
            return False
        await self._session.delete(match)
        return True
    
    async def count(self) -> int:
        """Conta total de partidas."""
        result = await self._session.execute(
            select(func.count()).select_from(Match)
        )
        return result.scalar() or 0
    
    async def get_active(self) -> Sequence[Match]:
        """Lista partidas ativas."""
        result = await self._session.execute(
            select(Match)
            .where(Match.status.in_(self.ACTIVE_STATUSES))
            .order_by(Match.created_at.desc())
        )
        return result.scalars().all()
    
    async def get_by_status(self, status: MatchStatus) -> Sequence[Match]:
        """Lista partidas por status."""
        result = await self._session.execute(
            select(Match)
            .where(Match.status == status.value)
            .order_by(Match.created_at.desc())
        )
        return result.scalars().all()
    
    async def get_kda_history(
        self, summoner_names: Sequence[str], exclude_id: int
    ) -> list[list[dict[str, Any]]]:
        result = await self._session.execute(
            select(_PARTICIPANTS_KDA)
            .select_from(Match)
            .where(
                Match.status == MatchStatus.COMPLETED.value,
                Match.winner_team.isnot(None),
                Match.id != exclude_id,
                or_(*map(player_name_filter, summoner_names)),
            )
        )
        return [participants or [] for participants in result.scalars()]

    async def get_by_player(
        self,
        summoner_name: str,
        limit: int = 50,
    ) -> Sequence[Match]:
        """Lista partidas de um jogador."""
        result = await self._session.execute(
            select(Match)
            .where(
                player_name_filter(summoner_name)
            )
            .order_by(Match.created_at.desc())
            .limit(limit)
        )
        return result.scalars().all()
    
    async def get_current_match_for_player(
        self,
        summoner_name: str,
    ) -> Optional[Match]:
        """Busca partida ativa do jogador."""
        result = await self._session.execute(
            select(Match)
            .where(
                Match.status.in_(self.ACTIVE_STATUSES),
                player_name_filter(summoner_name),
            )
            .order_by(Match.created_at.desc())
        )
        # o ilike também traz "Joana#BR1" para "Ana#BR1": confere o nome inteiro
        return next(
            (
                match
                for match in result.scalars()
                if stored_name(match.all_players, summoner_name) is not None
            ),
            None,
        )
    
    async def get_by_date_range(
        self,
        start: datetime,
        end: datetime,
    ) -> Sequence[Match]:
        """Lista partidas em um período."""
        result = await self._session.execute(
            select(Match)
            .where(
                Match.created_at >= start,
                Match.created_at <= end,
            )
            .order_by(Match.created_at.desc())
        )
        return result.scalars().all()
    
    async def get_stale_matches(
        self,
        older_than_minutes: int = 60,
    ) -> Sequence[Match]:
        """Lista partidas travadas."""
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=older_than_minutes)
        
        result = await self._session.execute(
            select(Match)
            .where(
                Match.status.in_(self.ACTIVE_STATUSES),
                Match.created_at < cutoff,
            )
        )
        return result.scalars().all()
    
    async def update_status(
        self,
        match_id: int,
        new_status: MatchStatus,
    ) -> Optional[Match]:
        """Atualiza status da partida."""
        await self._session.execute(
            update(Match)
            .where(Match.id == match_id)
            .values(status=new_status.value)
        )
        return await self.get_by_id(match_id)
    
    async def set_winner(
        self,
        match_id: int,
        winner_team: str,
    ) -> Optional[Match]:
        """Define time vencedor."""
        await self._session.execute(
            update(Match)
            .where(Match.id == match_id)
            .values(
                winner_team=winner_team,
                status=MatchStatus.COMPLETED.value,
                completed_at=datetime.now(timezone.utc),
            )
        )
        return await self.get_by_id(match_id)
    
    async def count_by_status(self, status: MatchStatus) -> int:
        """Conta partidas por status."""
        result = await self._session.execute(
            select(func.count())
            .select_from(Match)
            .where(Match.status == status.value)
        )
        return result.scalar() or 0
    
    async def get_recent_lanes(
        self,
        player_ids: list[int],
        per_player: int,
    ) -> dict[int, list[tuple[str, str, str]]]:
        """Uma consulta só para os dez, sobre o que cada partida já guarda."""
        # shortcut: varre todas as partidas iniciadas; índice quando o histórico pesar
        result = await self._session.execute(
            text("""
                select player_id, assigned, first_lane, second_lane from (
                    select p->>'playerId' as player_id,
                           p->>'assignedLane' as assigned,
                           p->>'primaryLane' as first_lane,
                           p->>'secondaryLane' as second_lane,
                           row_number() over (
                               partition by p->>'playerId' order by m.id desc
                           ) as age
                    from custom_matches m
                    cross join lateral json_array_elements(
                        case when json_typeof(m.participants_data) = 'array'
                        then m.participants_data else '[]'::json end
                    ) as p
                    where m.status in ('in_progress', 'completed')
                      and p->>'playerId' = any(:ids)
                      -- partida simulada pelo administrador: ninguém jogou nela (E339)
                      and p->'metadata'->>'simulated' is distinct from 'true'
                ) as recent
                where age <= :per_player
                order by age
            """),
            {"ids": [str(i) for i in player_ids], "per_player": per_player},
        )
        history: dict[int, list[tuple[str, str, str]]] = {}
        for row in result:
            history.setdefault(int(row.player_id), []).append(
                (row.assigned, row.first_lane, row.second_lane)
            )
        return history

    async def get_recent(self, limit: int = 10) -> Sequence[Match]:
        """Lista partidas finalizadas mais recentes."""
        result = await self._session.execute(
            select(Match)
            .where(Match.status == MatchStatus.COMPLETED.value)
            .order_by(Match.completed_at.desc())
            .limit(limit)
        )
        return result.scalars().all()
