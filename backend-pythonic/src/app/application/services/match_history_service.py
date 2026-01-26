"""
Match History Service

Serviço para consultar histórico de partidas com paginação e filtros.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence

from sqlalchemy import cast, func, or_, select, String
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.match import Match
from app.domain.enums.match_status import MatchStatus


@dataclass
class MatchHistoryFilter:
    """Filtros para busca de histórico."""
    
    player_name: Optional[str] = None
    status: Optional[MatchStatus] = None
    winner_team: Optional[int] = None
    date_from: Optional[datetime] = None
    date_to: Optional[datetime] = None
    game_mode: Optional[str] = None
    min_duration: Optional[int] = None
    max_duration: Optional[int] = None


@dataclass
class MatchHistoryPage:
    """Página de resultados do histórico."""
    
    items: list[Match]
    total: int
    page: int
    page_size: int
    total_pages: int
    has_next: bool
    has_previous: bool


class MatchHistoryService:
    """
    Serviço para consultar histórico de partidas.
    
    Funcionalidades:
    - Paginação eficiente
    - Filtros combinados
    - Estatísticas agregadas
    - Busca por jogador
    """
    
    DEFAULT_PAGE_SIZE = 20
    MAX_PAGE_SIZE = 100
    
    def __init__(self, session: AsyncSession):
        self._session = session
    
    async def get_history(
        self,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
        filters: Optional[MatchHistoryFilter] = None,
    ) -> MatchHistoryPage:
        """
        Busca histórico de partidas com paginação.
        
        Args:
            page: Número da página (1-indexed)
            page_size: Tamanho da página
            filters: Filtros opcionais
            
        Returns:
            Página de resultados
        """
        # Valida parâmetros
        page = max(1, page)
        page_size = min(max(1, page_size), self.MAX_PAGE_SIZE)
        
        # Monta query base
        query = select(Match)
        count_query = select(func.count()).select_from(Match)
        
        # Aplica filtros
        if filters:
            query = self._apply_filters(query, filters)
            count_query = self._apply_filters(count_query, filters)
        
        # Conta total
        total_result = await self._session.execute(count_query)
        total = total_result.scalar() or 0
        
        # Calcula paginação
        total_pages = (total + page_size - 1) // page_size if total > 0 else 1
        offset = (page - 1) * page_size
        
        # Busca items
        query = query.order_by(Match.created_at.desc())
        query = query.offset(offset).limit(page_size)
        
        result = await self._session.execute(query)
        items = list(result.scalars().all())
        
        return MatchHistoryPage(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            has_next=page < total_pages,
            has_previous=page > 1,
        )
    
    async def get_player_history(
        self,
        summoner_name: str,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
        only_completed: bool = True,
    ) -> MatchHistoryPage:
        """
        Busca histórico de partidas de um jogador específico.
        
        Args:
            summoner_name: Nome do invocador
            page: Número da página
            page_size: Tamanho da página
            only_completed: Se True, retorna apenas partidas finalizadas
            
        Returns:
            Página de resultados
        """
        filters = MatchHistoryFilter(
            player_name=summoner_name,
            status=MatchStatus.COMPLETED if only_completed else None,
        )
        return await self.get_history(page, page_size, filters)
    
    async def get_recent_matches(
        self,
        limit: int = 10,
        hours: int = 24,
    ) -> Sequence[Match]:
        """
        Busca partidas recentes.
        
        Args:
            limit: Número máximo de partidas
            hours: Janela de tempo em horas
            
        Returns:
            Lista de partidas recentes
        """
        since = datetime.now(timezone.utc) - timedelta(hours=hours)
        
        result = await self._session.execute(
            select(Match)
            .where(
                Match.created_at >= since,
                Match.status == MatchStatus.COMPLETED.value,
            )
            .order_by(Match.completed_at.desc())
            .limit(limit)
        )
        return result.scalars().all()
    
    async def get_stats(
        self,
        summoner_name: Optional[str] = None,
        days: int = 30,
    ) -> dict:
        """
        Calcula estatísticas de partidas.
        
        Args:
            summoner_name: Filtrar por jogador (opcional)
            days: Janela de tempo em dias
            
        Returns:
            Dicionário com estatísticas
        """
        since = datetime.now(timezone.utc) - timedelta(days=days)
        
        # Query base para partidas completadas no período
        base_query = select(Match).where(
            Match.completed_at >= since,
            Match.status == MatchStatus.COMPLETED.value,
        )
        
        if summoner_name:
            # Filtra partidas com o jogador (cast JSON para texto)
            base_query = base_query.where(
                or_(
                    cast(Match.team1_players_json, String).ilike(f"%{summoner_name}%"),
                    cast(Match.team2_players_json, String).ilike(f"%{summoner_name}%"),
                )
            )
        
        result = await self._session.execute(base_query)
        matches = result.scalars().all()
        
        # Calcula estatísticas
        total_games = len(matches)
        
        if total_games == 0:
            return {
                "total_games": 0,
                "avg_duration_minutes": 0,
                "team1_wins": 0,
                "team2_wins": 0,
                "period_days": days,
            }
        
        team1_wins = sum(1 for m in matches if m.winner_team == 1)
        team2_wins = sum(1 for m in matches if m.winner_team == 2)
        
        durations = [m.duration for m in matches if m.duration]
        avg_duration = sum(durations) / len(durations) if durations else 0
        
        return {
            "total_games": total_games,
            "avg_duration_minutes": round(avg_duration / 60, 1),
            "team1_wins": team1_wins,
            "team2_wins": team2_wins,
            "team1_win_rate": round(team1_wins / total_games * 100, 1),
            "team2_win_rate": round(team2_wins / total_games * 100, 1),
            "period_days": days,
        }
    
    def _apply_filters(self, query, filters: MatchHistoryFilter):
        """Aplica filtros à query."""
        if filters.player_name:
            # Busca em ambos os times (cast JSON para texto)
            query = query.where(
                or_(
                    cast(Match.team1_players_json, String).ilike(f"%{filters.player_name}%"),
                    cast(Match.team2_players_json, String).ilike(f"%{filters.player_name}%"),
                )
            )
        
        if filters.status:
            query = query.where(Match.status == filters.status.value)
        
        if filters.winner_team:
            query = query.where(Match.winner_team == filters.winner_team)
        
        if filters.date_from:
            query = query.where(Match.created_at >= filters.date_from)
        
        if filters.date_to:
            query = query.where(Match.created_at <= filters.date_to)
        
        if filters.game_mode:
            query = query.where(Match.game_mode == filters.game_mode)
        
        if filters.min_duration:
            query = query.where(Match.duration >= filters.min_duration)
        
        if filters.max_duration:
            query = query.where(Match.duration <= filters.max_duration)
        
        return query


# Factory function
def get_match_history_service(session: AsyncSession) -> MatchHistoryService:
    """Factory para criar MatchHistoryService."""
    return MatchHistoryService(session)
