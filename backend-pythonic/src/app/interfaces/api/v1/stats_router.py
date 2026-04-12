"""
Stats Router

Endpoints para estatísticas gerais.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.services.match_history_service import MatchHistoryService
from app.application.services.player_stats_service import PlayerStatsService
from app.interfaces.api.v1.dependencies.services import get_match_history_service
from app.infrastructure.database.session import get_session
from app.infrastructure.external.riot_api_service import get_riot_api_service
from app.domain.entities.player import Player

logger = logging.getLogger(__name__)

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

        # favoriteChampionGames: pega do player_stats_draft (top 5 customs)
        fav_games: int | None = None
        if player.favorite_champion and player.player_stats_draft:
            for entry in player.player_stats_draft:
                if entry.get("championName") == player.favorite_champion:
                    fav_games = entry.get("gamesPlayed")
                    break

        data.append({
            "summonerName": player.summoner_name,
            "gameName": game_name,
            "tagLine": tag_line,
            "customLp": player.custom_lp,
            "customMmr": player.custom_mmr,
            "customPeakMmr": player.custom_peak_mmr,
            "customWins": player.custom_wins,
            "customLosses": player.custom_losses,
            "customGamesPlayed": player.custom_games_played,
            "customWinStreak": player.custom_win_streak,
            "customLossStreak": player.custom_loss_streak,
            "avgKills": player.avg_kills,
            "avgDeaths": player.avg_deaths,
            "avgAssists": player.avg_assists,
            "kdaRatio": player.kda_ratio,
            "favoriteChampion": player.favorite_champion,
            "favoriteChampionGames": fav_games,
            "playerStatsDraft": player.player_stats_draft,
            "profileIconUrl": player.profile_icon_url,
        })

    return {
        "success": True,
        "data": data,
        "total": len(data),
    }


@router.post("/stats/update-leaderboard")
async def update_leaderboard(
    session: AsyncSession = Depends(get_session),
):
    """
    Recalcula todas as estatísticas de todos os jogadores baseado nas
    custom_matches completadas (LP acumulado, W/L, KDA, campeão favorito).

    Equivalente ao Spring PlayerService.updateAllPlayersCustomStats().
    Não refaz ELO do zero — lê lp_changes já salvos por partida.
    """
    try:
        logger.info("🔄 Recalculando stats de todos os jogadores...")
        service = PlayerStatsService(session)
        updated = await service.update_all_players_custom_stats()
        await session.commit()
        logger.info("✅ %d jogadores atualizados", updated)
        return {
            "success": True,
            "message": "Estatísticas recalculadas com sucesso",
            "updatedPlayers": updated,
        }
    except Exception as exc:
        logger.exception("❌ Erro ao recalcular estatísticas do leaderboard")
        await session.rollback()
        return {"success": False, "error": str(exc)}


@router.post("/stats/update-champion-stats")
async def update_champion_stats(
    forceUpdate: bool = Query(default=False),
    session: AsyncSession = Depends(get_session),
):
    """
    Atualiza estatísticas de campeões de todos os jogadores.

    Fase 1 (básico): recalcula LP, W/L, KDA e campeão favorito das custom_matches.
    Fase 2 (champion): busca top 3 maestrias da Riot API e salva em mastery_champions.

    Equivalente ao Spring CompatibilityController.updateChampionStats().
    """
    try:
        logger.info("🔄 Atualizando champion stats (forceUpdate=%s)...", forceUpdate)
        service = PlayerStatsService(session)

        # Fase 1: stats básicas das custom_matches
        basic_updated = await service.update_all_players_custom_stats()
        await session.commit()
        logger.info("✅ basicStatsUpdated=%d", basic_updated)

        # Fase 2: maestria via Riot API para jogadores com PUUID
        result = await session.execute(
            select(Player).where(
                Player.deleted_at.is_(None),
                Player.puuid.isnot(None),
            )
        )
        players_with_puuid = list(result.scalars().all())

        riot_service = get_riot_api_service()
        champion_updated = 0

        for player in players_with_puuid:
            try:
                mastery_list = await riot_service.get_champion_mastery_top(
                    player.puuid,  # type: ignore[arg-type]
                    count=3,
                )
                player.mastery_champions = mastery_list or None

                # Se não há partidas custom, usa o campeão com mais maestria como favorito
                if not player.custom_games_played and mastery_list:
                    top_champ_id = mastery_list[0].get("championId")
                    if top_champ_id and not player.favorite_champion:
                        player.favorite_champion = str(top_champ_id)

                champion_updated += 1
            except Exception:
                logger.warning(
                    "[ChampionStats] Falha ao buscar maestria de %s — pulando",
                    player.summoner_name,
                )

        await session.commit()
        logger.info("✅ championStatsUpdated=%d", champion_updated)

        return {
            "success": True,
            "message": "Estatísticas de campeões atualizadas com sucesso",
            "basicStatsUpdated": basic_updated,
            "championStatsUpdated": champion_updated,
            "forceUpdate": forceUpdate,
        }
    except Exception as exc:
        logger.exception("❌ Erro ao atualizar champion stats")
        await session.rollback()
        return {"success": False, "error": str(exc)}
