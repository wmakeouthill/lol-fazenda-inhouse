"""
Stats Router

Endpoints para estatísticas gerais.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.services.match_history_service import MatchHistoryService
from app.interfaces.api.v1.dependencies.services import get_match_history_service
from app.infrastructure.database.session import get_session
from app.domain.entities.player import Player

router = APIRouter()


@router.get("/stats")
async def get_match_stats(
    summoner_name: Optional[str] = None,
    days: int = Query(30, ge=1, le=365),
    service: MatchHistoryService = Depends(get_match_history_service),
):
    """Retorna estatísticas gerais de partidas."""
    return await service.get_stats(summoner_name=summoner_name, days=days)


@router.get("/stats/participants-leaderboard")
async def get_participants_leaderboard(
    limit: int = Query(200, ge=1, le=1000),
    session: AsyncSession = Depends(get_session),
):
    """Leaderboard compatível com frontend legado."""
    result = await session.execute(
        select(Player)
        .where(Player.deleted_at.is_(None))
        .order_by(Player.custom_lp.desc(), Player.custom_mmr.desc())
        .limit(limit)
    )
    players = list(result.scalars().all())

    def split_riot_id(value: str | None) -> tuple[Optional[str], Optional[str]]:
        if not value:
            return None, None
        if "#" in value:
            game_name, tag_line = value.split("#", 1)
            return game_name, tag_line
        return value, None

    data = []
    for player in players:
        game_name, tag_line = split_riot_id(player.summoner_name)
        data.append({
            "summonerName": player.summoner_name,
            "gameName": game_name,
            "tagLine": tag_line,
            "customLp": player.custom_lp,
            "customMmr": player.custom_mmr,
            "customWins": player.custom_wins,
            "customLosses": player.custom_losses,
            "customGamesPlayed": player.custom_games_played,
            "avgKills": player.avg_kills,
            "avgDeaths": player.avg_deaths,
            "avgAssists": player.avg_assists,
            "kdaRatio": player.kda_ratio,
            "favoriteChampion": player.favorite_champion,
            "favoriteChampionGames": None,
            "profileIconUrl": player.profile_icon_url,
        })

    return {
        "success": True,
        "data": data,
        "total": len(data),
    }
