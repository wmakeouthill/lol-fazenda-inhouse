"""
Leaderboard Router

Endpoints para ranking de jogadores.
"""

from fastapi import APIRouter, Depends, Query

from app.application.services.player_service import PlayerService
from app.domain.schemas.player_schema import PlayerLeaderboardEntry
from app.interfaces.api.v1.dependencies.services import get_player_service

router = APIRouter()


@router.get("/leaderboard", response_model=list[PlayerLeaderboardEntry])
async def get_leaderboard(
    limit: int = Query(10, ge=1, le=100),
    sort_by: str = Query("wins", pattern="^(wins|win_rate|kda|matches)$"),
    service: PlayerService = Depends(get_player_service),
):
    """Retorna ranking de jogadores."""
    return await service.get_rankings(sort_by=sort_by, limit=limit)
