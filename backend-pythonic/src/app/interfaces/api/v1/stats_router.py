"""
Stats Router

Endpoints para estatísticas gerais.
"""

import asyncio
import logging
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.services.match_history_service import MatchHistoryService
from app.application.services.player_stats_service import PlayerStatsService
from app.interfaces.api.v1.dependencies.services import get_match_history_service
from app.infrastructure.database.session import get_session, AsyncSessionLocal
from app.infrastructure.external.riot_api_service import get_riot_api_service
from app.domain.entities.player import Player
from app.domain.exceptions import RiotApiError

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
        logger.info("[Leaderboard] Recalculando stats de todos os jogadores...")
        service = PlayerStatsService(session)
        updated = await service.update_all_players_custom_stats()
        await session.commit()
        logger.info("[Leaderboard] %d jogadores atualizados", updated)
        return {
            "success": True,
            "message": "Estatísticas recalculadas com sucesso",
            "updatedPlayers": updated,
        }
    except Exception as exc:
        logger.exception("[Leaderboard] Erro ao recalcular estatísticas")
        await session.rollback()
        return {"success": False, "error": str(exc)}


# ---------------------------------------------------------------------------
# Background task: busca mastery da Riot API com retry e rate limiting
# ---------------------------------------------------------------------------

async def _fetch_riot_stats_background(force_update: bool) -> None:
    """
    Roda em background após update-champion-stats ser chamado.

    - Abre sua própria sessão DB (não reutiliza a sessão HTTP)
    - Para cada jogador com PUUID: busca top 3 maestrias via Riot API
    - Respeita rate limit: ~1 req/s entre jogadores para não estourar cota
    - Retry automático em 429 já está no RiotApiService._request()
    """
    logger.info("[BgTask] Iniciando busca de stats Riot para todos os jogadores...")
    riot_service = get_riot_api_service()

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Player).where(
                Player.deleted_at.is_(None),
                Player.puuid.isnot(None),
            )
        )
        players = list(result.scalars().all())

    logger.info("[BgTask] %d jogadores com PUUID para atualizar", len(players))
    champion_updated = 0
    errors = 0

    for player in players:
        puuid = player.puuid
        summoner = player.summoner_name
        try:
            mastery_list = await riot_service.get_champion_mastery_top(puuid, count=3)  # type: ignore[arg-type]

            async with AsyncSessionLocal() as session:
                # Recarrega o player nesta sessão para evitar detach
                result = await session.execute(
                    select(Player).where(Player.id == player.id)
                )
                db_player = result.scalar_one_or_none()
                if db_player is None:
                    continue

                db_player.mastery_champions = mastery_list or None

                # Se jogador não tem partidas custom, usa maestria como favorito
                if not db_player.custom_games_played and mastery_list:
                    top_champ_id = mastery_list[0].get("championId")
                    if top_champ_id and not db_player.favorite_champion:
                        db_player.favorite_champion = str(top_champ_id)

                await session.commit()

            champion_updated += 1
            logger.debug("[BgTask] mastery atualizada: %s", summoner)

        except RiotApiError as e:
            if e.status_code == 404:
                logger.debug("[BgTask] PUUID não encontrado na Riot: %s", summoner)
            else:
                logger.warning("[BgTask] Riot API error %s para %s", e.status_code, summoner)
                errors += 1
        except Exception:
            logger.exception("[BgTask] Erro inesperado ao processar %s", summoner)
            errors += 1

        # ~1 req/s — conservador para não estourar rate limit de 20 req/s
        # (evita acumular 429 quando há muitos jogadores)
        await asyncio.sleep(1.0)

    logger.info(
        "[BgTask] Concluído: %d atualizados, %d erros de %d total",
        champion_updated, errors, len(players),
    )


@router.post("/stats/update-champion-stats")
async def update_champion_stats(
    background_tasks: BackgroundTasks,
    forceUpdate: bool = Query(default=False),
    session: AsyncSession = Depends(get_session),
):
    """
    Fase 1 (síncrona): recalcula LP, W/L, KDA e campeão favorito das custom_matches.
    Fase 2 (background): busca top 3 maestrias da Riot API com rate limiting e retry.

    Retorna imediatamente após a Fase 1. A Fase 2 roda em background.
    Equivalente ao Spring CompatibilityController.updateChampionStats().
    """
    try:
        logger.info("[ChampionStats] Fase 1: stats das custom_matches...")
        stats_service = PlayerStatsService(session)
        basic_updated = await stats_service.update_all_players_custom_stats()
        await session.commit()
        logger.info("[ChampionStats] basicStatsUpdated=%d", basic_updated)
    except Exception as exc:
        logger.exception("[ChampionStats] Erro na Fase 1")
        await session.rollback()
        return {"success": False, "error": str(exc)}

    # Fase 2 em background — não bloqueia a resposta HTTP
    background_tasks.add_task(_fetch_riot_stats_background, forceUpdate)

    return {
        "success": True,
        "message": "Fase 1 concluída. Maestrias Riot sendo atualizadas em background.",
        "basicStatsUpdated": basic_updated,
        "riotUpdateStatus": "running_in_background",
        "forceUpdate": forceUpdate,
    }
