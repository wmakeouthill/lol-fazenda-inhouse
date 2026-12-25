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

from app.domain.names import normalize_identity
from app.interfaces.api.v1.dependencies.admin import require_admin
from app.application.services.match_history_service import MatchHistoryService
from app.application.services.player_stats_service import PlayerStatsService, merged_champion_cards
from app.domain.schemas.custom_rank import resolve_custom_rank_camel_case_fields
from app.interfaces.api.v1.dependencies.services import get_match_history_service
from app.infrastructure.database.session import get_session, AsyncSessionLocal
from app.infrastructure.external.champion_service import get_champion_service
from app.infrastructure.external.riot_api_service import (
    get_riot_api_service,
    waits_on_rate_limit,
)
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
    stats_service = PlayerStatsService(session)
    resource_stats = await stats_service.build_match_resource_averages(
        [player.summoner_name for player in players]
    )

    def split_riot_id(value: str | None) -> tuple[Optional[str], Optional[str]]:
        if not value:
            return None, None
        if "#" in value:
            game_name, tag_line = value.split("#", 1)
            return game_name, tag_line
        return value, None

    champions = get_champion_service()
    await champions.load_if_numbered(*(
        name
        for player in players
        for name in [
            player.favorite_champion,
            *(card.get("championName") for card in player.player_stats_draft or []),
        ]
    ))

    data = []
    for player in players:
        game_name, tag_line = split_riot_id(player.summoner_name)
        resource_entry = resource_stats.get(normalize_identity(player.summoner_name), {})

        # favoriteChampionGames: pega do player_stats_draft (top 5 customs)
        cards = merged_champion_cards(player.player_stats_draft, champions)
        favorite = champions.name_of(None, player.favorite_champion) or None
        fav_games = next(
            (card["gamesPlayed"] for card in cards if card["championName"] == favorite), None
        )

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
            "avgGold": resource_entry.get("avg_gold", 0.0),
            "avgDamage": resource_entry.get("avg_damage", 0.0),
            "avgCs": resource_entry.get("avg_cs", 0.0),
            "avg_gold": resource_entry.get("avg_gold", 0.0),
            "avg_damage": resource_entry.get("avg_damage", 0.0),
            "avg_cs": resource_entry.get("avg_cs", 0.0),
            "favoriteChampion": favorite,
            "favoriteChampionGames": fav_games,
            "playerStatsDraft": cards or None,
            "profileIconUrl": player.profile_icon_url,
            **resolve_custom_rank_camel_case_fields(player.custom_mmr),
        })

    return {
        "success": True,
        "data": data,
        "total": len(data),
    }


@router.post("/stats/update-leaderboard", dependencies=[Depends(require_admin)])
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

@waits_on_rate_limit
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
        puuid = player.puuid or ""
        summoner = player.summoner_name

        # Se PUUID inválido (< 50 chars), tenta resolver via Riot Account API
        if len(puuid) < 50 and "#" in summoner:
            try:
                game_name, tag_line = summoner.split("#", 1)
                account = await riot_service.get_account_by_riot_id(game_name, tag_line)
                if account and account.puuid and len(account.puuid) >= 50:
                    async with AsyncSessionLocal() as session:
                        result = await session.execute(select(Player).where(Player.id == player.id))
                        db_p = result.scalar_one_or_none()
                        if db_p:
                            db_p.puuid = account.puuid
                            await session.commit()
                    puuid = account.puuid
                    logger.info("[BgTask] PUUID resolvido para %s: %s...", summoner, puuid[:20])
                else:
                    logger.warning("[BgTask] PUUID não resolvido para %s — pulando mastery", summoner)
                    await asyncio.sleep(1.0)
                    continue
            except Exception:
                logger.warning("[BgTask] Falha ao resolver PUUID de %s — pulando", summoner)
                await asyncio.sleep(1.0)
                continue

        try:
            # Mastery top 3
            mastery_list = await riot_service.get_champion_mastery_top(puuid, count=3)

            # Ranked champions das últimas 5 partidas solo ranked
            ranked_champs: list[dict] = []
            try:
                ranked_champs = await riot_service.get_ranked_champions_from_matches(puuid, count=5)
            except RiotApiError as re:
                logger.warning("[BgTask] ranked_champions falhou para %s: %s", summoner, re.status_code)
            except Exception:
                logger.warning("[BgTask] ranked_champions erro inesperado para %s", summoner)

            async with AsyncSessionLocal() as session:
                result = await session.execute(
                    select(Player).where(Player.id == player.id)
                )
                db_player = result.scalar_one_or_none()
                if db_player is None:
                    continue

                db_player.mastery_champions = mastery_list or None
                db_player.ranked_champions = ranked_champs or None

                # Se jogador não tem partidas custom, usa maestria como favorito
                if not db_player.custom_games_played and mastery_list:
                    top_champ_id = mastery_list[0].get("championId")
                    if top_champ_id and not db_player.favorite_champion:
                        db_player.favorite_champion = str(top_champ_id)

                await session.commit()

            champion_updated += 1
            logger.info("[BgTask] %s: mastery=%d ranked_champs=%d",
                        summoner, len(mastery_list or []), len(ranked_champs))

        except RiotApiError as e:
            if e.status_code == 404:
                logger.debug("[BgTask] PUUID não encontrado na Riot: %s", summoner)
            else:
                logger.warning("[BgTask] Riot API error %s para %s", e.status_code, summoner)
                errors += 1
        except Exception:
            logger.exception("[BgTask] Erro inesperado ao processar %s", summoner)
            errors += 1

        # Pausa entre jogadores para não estourar rate limit da janela de 2 min
        await asyncio.sleep(1.5)

    logger.info(
        "[BgTask] Concluído: %d atualizados, %d erros de %d total",
        champion_updated, errors, len(players),
    )


@waits_on_rate_limit
async def _resolve_puuids_background() -> None:
    """
    Percorre todos os jogadores com PUUID inválido (< 50 chars ou nulo) e
    tenta resolver via Riot Account-V1 API (gameName#tagLine).
    Roda em background — não bloqueia HTTP.
    """
    logger.info("[ResolvePuuids] Iniciando resolução de PUUIDs...")
    riot_service = get_riot_api_service()

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(Player).where(Player.deleted_at.is_(None))
        )
        all_players = list(result.scalars().all())

    resolved = 0
    skipped = 0
    errors = 0

    for player in all_players:
        current_puuid = player.puuid or ""
        if len(current_puuid) >= 50:
            skipped += 1
            continue  # PUUID já parece válido

        name = player.summoner_name
        if "#" in name:
            game_name, tag_line = name.split("#", 1)
        else:
            skipped += 1
            continue  # sem tagLine, não dá pra buscar

        try:
            account = await riot_service.get_account_by_riot_id(game_name, tag_line)
            if account and account.puuid and len(account.puuid) >= 50:
                async with AsyncSessionLocal() as session:
                    result = await session.execute(
                        select(Player).where(Player.id == player.id)
                    )
                    db_player = result.scalar_one_or_none()
                    if db_player:
                        db_player.puuid = account.puuid
                        await session.commit()
                resolved += 1
                logger.info("[ResolvePuuids] ✅ %s → puuid=%s...", name, account.puuid[:20])
            else:
                logger.warning("[ResolvePuuids] ⚠️  Riot API não encontrou PUUID para %s", name)
                errors += 1
        except RiotApiError as e:
            logger.warning("[ResolvePuuids] Riot API %s para %s", e.status_code, name)
            errors += 1
        except Exception:
            logger.exception("[ResolvePuuids] Erro inesperado para %s", name)
            errors += 1

        await asyncio.sleep(1.2)  # ~1 req/s para não estourar cota

    logger.info(
        "[ResolvePuuids] Concluído: %d resolvidos, %d já válidos, %d erros",
        resolved, skipped, errors,
    )


@router.post("/stats/resolve-puuids", dependencies=[Depends(require_admin)])
async def resolve_puuids(
    background_tasks: BackgroundTasks,
):
    """
    Resolve PUUIDs falsos/ausentes de todos os jogadores via Riot Account-V1 API.
    Necessário quando jogadores foram criados pela simulação (PUUIDs de 36 chars).
    Roda em background — retorna imediatamente.
    """
    background_tasks.add_task(_resolve_puuids_background)
    return {
        "success": True,
        "message": "Resolução de PUUIDs iniciada em background. Verifique os logs.",
    }


@router.post("/stats/update-champion-stats", dependencies=[Depends(require_admin)])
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
