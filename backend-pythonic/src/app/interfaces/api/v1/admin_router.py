"""
Admin Router

Endpoints administrativos para gerenciamento do sistema.
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.tasks.matchmaking_orchestrator_task import MatchmakingOrchestratorTask
from app.interfaces.admin_access import is_secret_setting, redact, session_player
from app.interfaces.api.v1.dependencies.admin import open_to_player, require_admin
from app.interfaces.api.v1.dependencies.names import required_summoner_name_header, summoner_name_header
from app.application.services.match_service import MatchService
from app.application.services.match_simulation_service import MatchSimulationService
from app.application.services.queue_service import QueueService
from app.application.services.special_user_service import SpecialUserService
from app.application.services.unified_log_service import LogLevel, get_unified_log_service
from app.domain.entities.player import Player
from app.infrastructure.cache import memory_store
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.config.settings import settings
from app.infrastructure.database.session import get_session
from app.infrastructure.external.discord_setup import discord_is_configured
from app.infrastructure.repositories import (
    SQLAlchemyEventInboxRepository,
    SQLAlchemyPlayerRepository,
    SQLAlchemySettingRepository,
)
from app.interfaces.api.v1.dependencies.services import (
    get_event_inbox_repository,
    get_match_service,
    get_match_simulation_service,
    get_player_repository,
    get_queue_service,
    get_setting_repository,
    get_special_user_service,
)

logger = logging.getLogger(__name__)

# tudo aqui é da lista; a exceção leva @open_to_player
router = APIRouter(dependencies=[Depends(require_admin)])

MATCH_TEAM_VALUES = {"blue": 1, "1": 1, "red": 2, "2": 2}


class SettingUpdate(BaseModel):
    """Payload de atualização de configuração."""

    value: str


class SpecialUserConfigUpdate(BaseModel):
    """Payload de configuração de special user."""

    vote_weight: int = Field(..., alias="voteWeight", ge=1)
    allow_multiple_votes: bool = Field(False, alias="allowMultipleVotes")
    max_votes: int = Field(1, alias="maxVotes", ge=1)

    model_config = {"populate_by_name": True}


# === System ===

@router.get("/health/detailed")
async def get_detailed_health(
    session: AsyncSession = Depends(get_session),
):
    """Retorna health check detalhado com status de todos os serviços."""
    db_status = "connected"
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"

    discord_status = "not_configured"
    if db_status == "connected" and await discord_is_configured(session):
        discord_status = "configured"

    lcu_status = "enabled" if settings.LCU_GATEWAY_ENABLED else "disabled"

    return {
        "status": "ok" if db_status == "connected" else "degraded",
        "database": db_status,
        "cache": "in_memory",
        "discord": discord_status,
        "lcu": lcu_status,
    }


@router.get("/settings")
async def get_all_settings(
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
):
    """Lista todas as configurações do sistema."""
    settings_list = await setting_repo.get_all(limit=500)
    return [
        {
            "key": s.key,
            "value": redact(s.key, s.value),
            "configured": bool(s.value),
        }
        for s in settings_list
    ]


@router.put("/settings/{key}")
async def update_setting(
    key: str,
    payload: SettingUpdate | None = None,
    value: str | None = None,
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
):
    """Atualiza uma configuração do sistema."""
    final_value = payload.value if payload is not None else value
    if final_value is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Valor é obrigatório",
        )
    if is_secret_setting(key) and not final_value.strip():
        return {"key": key, "value": ""}  # em branco mantém o segredo atual
    updated = await setting_repo.set_value(key, final_value)
    return {"key": updated.key, "value": redact(updated.key, updated.value)}


@router.get("/special-user/{summoner_name}/status")
@open_to_player
async def get_special_user_status(
    summoner_name: str,
    special_user_service: SpecialUserService = Depends(get_special_user_service),
) -> bool:
    """Retorna se o jogador está marcado como special user."""
    return await special_user_service.is_admin(summoner_name)


@router.get("/special-user/{summoner_name}/config")
@open_to_player
async def get_special_user_config(
    summoner_name: str,
    special_user_service: SpecialUserService = Depends(get_special_user_service),
):
    """Retorna configuração efetiva de special user para o frontend."""
    config = await special_user_service.get_user_config(summoner_name)
    return config.to_dict()


@router.put("/special-user/{summoner_name}/config")
async def update_special_user_config(
    summoner_name: str,
    payload: SpecialUserConfigUpdate,
    special_user_service: SpecialUserService = Depends(get_special_user_service),
):
    """Atualiza configuração persistida de um special user."""
    if not await special_user_service.is_admin(summoner_name):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Somente special users podem ter configuração de voto personalizada",
        )

    config = await special_user_service.update_user_config(
        summoner_name,
        vote_weight=payload.vote_weight,
        allow_multiple_votes=payload.allow_multiple_votes,
        max_votes=payload.max_votes,
    )
    return config.to_dict()

@router.post("/special-user/{summoner_name}")
async def add_special_user(
    summoner_name: str,
    special_user_service: SpecialUserService = Depends(get_special_user_service),
):
    """Adiciona um usuário à lista de special users."""
    added = await special_user_service.add_special_user(summoner_name)
    return {
        "success": True,
        "summonerName": summoner_name,
        "added": added,
    }


@router.delete("/special-user/{summoner_name}")
async def remove_special_user(
    summoner_name: str,
    special_user_service: SpecialUserService = Depends(get_special_user_service),
):
    """Remove um usuário da lista de special users."""
    removed = await special_user_service.remove_special_user(summoner_name)
    return {
        "success": True,
        "summonerName": summoner_name,
        "removed": removed,
    }

@router.post("/add-bot")
async def add_bot_to_queue(
    queue_service: QueueService = Depends(get_queue_service),
):
    """Compatibilidade: adiciona bot à fila para testes."""
    result = await queue_service.add_bot_to_queue()
    return {
        "success": True,
        "botName": result.get("botName"),
        "message": "Bot adicionado à fila",
    }


@router.post("/reset-bot-counter")
async def reset_bot_counter(
    queue_service: QueueService = Depends(get_queue_service),
):
    """Zera a contagem usada no nome dos bots de teste."""
    await queue_service.reset_bot_counter()
    return {"success": True}


@router.post("/simulate-last-match")
async def simulate_last_match(
    lcu_match_data: dict,
    session: AsyncSession = Depends(get_session),
    x_summoner_name: str = Depends(required_summoner_name_header),
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    special_user_service: SpecialUserService = Depends(get_special_user_service),
    match_simulation_service: MatchSimulationService = Depends(get_match_simulation_service),
):
    """Simula uma partida in_progress a partir de uma partida real anterior do LCU."""
    if not await special_user_service.is_admin(x_summoner_name):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Somente special users/admin podem simular partidas",
        )

    simulation_result = await match_simulation_service.simulate_from_lcu_match(
        lcu_match_data,
        requested_by=x_summoner_name,
        requested_by_custom_session_id=x_custom_session_id,
    )

    await session.commit()

    recipients = simulation_result.game_started_payload.get("recipients", [])
    await event_bus.publish(
        "match.started",
        {
            "match_id": simulation_result.match.id,
            "matchId": simulation_result.match.id,
            "gameData": simulation_result.game_started_payload.get("gameData"),
            "status": simulation_result.game_started_payload.get("status"),
            "recipients": recipients,
        },
    )
    await event_bus.publish("game.started", simulation_result.game_started_payload)

    return simulation_result.response_body


# === Cache ===

@router.post("/cache/clear")
async def clear_cache(pattern: Optional[str] = None):
    """Limpa cache do Redis."""
    cleared = await memory_store.clear(pattern or "*")
    return {"cleared": cleared, "pattern": pattern or "*"}


@router.get("/cache/stats")
async def get_cache_stats():
    """Retorna estatísticas do cache Redis."""
    keys = await memory_store.keys("*")
    sample = keys[:20]
    return {
        "backend": "in_memory",
        "keys_count": len(keys),
        "sample_keys": sample,
    }


# === Players ===

@router.post("/players/import")
async def import_players_from_csv(
    file_path: str,
    player_repo: SQLAlchemyPlayerRepository = Depends(get_player_repository),
):
    """Importa jogadores de um arquivo CSV."""
    created = 0
    updated = 0
    content = await asyncio.to_thread(Path(file_path).read_text, encoding="utf-8")
    reader = csv.DictReader(io.StringIO(content))
    for row in reader:
        summoner_name = (row.get("summoner_name") or row.get("summonerName") or "").strip()
        if not summoner_name:
            continue

        existing = await player_repo.get_by_summoner_name(summoner_name)
        region = (row.get("region") or "br1").strip() or "br1"
        player = existing or Player(summoner_name=summoner_name)
        player.region = region

        mmr = (row.get("custom_mmr") or row.get("customMmr") or "").strip()
        lp = (row.get("custom_lp") or row.get("customLp") or "").strip()
        if lp:
            player.custom_lp = int(lp)
        if mmr:  # o elo é o MMR da linha menos o LP; sem MMR, fica o elo salvo (E295)
            player.current_mmr = int(mmr) - (player.custom_lp or 0)
        player.recalculate_custom_mmr()

        if existing:
            await player_repo.update(player)
            updated += 1
            continue

        await player_repo.add(player)
        created += 1

    return {"created": created, "updated": updated}


@router.post("/players/export")
async def export_players_to_csv(
    player_repo: SQLAlchemyPlayerRepository = Depends(get_player_repository),
):
    """Exporta jogadores para CSV."""
    players = await player_repo.get_all(skip=0, limit=10000)
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=[
            "summoner_name",
            "region",
            "custom_mmr",
            "custom_lp",
            "custom_wins",
            "custom_losses",
        ],
    )
    writer.writeheader()
    for player in players:
        writer.writerow(
            {
                "summoner_name": player.summoner_name,
                "region": player.region,
                "custom_mmr": player.custom_mmr,
                "custom_lp": player.custom_lp,
                "custom_wins": player.custom_wins,
                "custom_losses": player.custom_losses,
            }
        )

    return {"count": len(players), "csv": buffer.getvalue()}


@router.post("/players/reset-all-stats")
async def reset_all_player_stats(
    confirm: bool = False,
    player_repo: SQLAlchemyPlayerRepository = Depends(get_player_repository),
):
    """Reseta estatísticas de todos os jogadores (requer confirmação)."""
    if not confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Confirme com ?confirm=true",
        )

    processed = 0
    page = 0
    page_size = 200
    while True:
        players = await player_repo.get_all(skip=page * page_size, limit=page_size)
        if not players:
            break
        for player in players:
            player.custom_wins = 0
            player.custom_losses = 0
            player.custom_games_played = 0
            player.custom_lp = 0
            player.custom_peak_mmr = 0
            player.recalculate_custom_mmr()
            player.avg_kills = 0.0
            player.avg_deaths = 0.0
            player.avg_assists = 0.0
            player.kda_ratio = 0.0
            await player_repo.update(player)
            processed += 1
        page += 1

    return {"updated": processed}


# === LP e títulos (E260) ===

CHAMPIONSHIP_TITLES = [
    {
        "id": "campeao",
        "name": "Campeão",
        "description": "Vencedor de campeonato da casa",
        "defaultLp": 100,
    }
]


class AdjustLpRequest(BaseModel):
    summonerName: str
    lpAdjustment: int = Field(ge=-10000, le=10000)
    reason: str = Field("", max_length=200)


class AwardChampionshipRequest(BaseModel):
    summonerName: str
    championshipTitle: str = Field(min_length=1, max_length=100)
    lpBonus: int = Field(ge=1, le=10000)


async def _grant_lp(
    player_repo: SQLAlchemyPlayerRepository, summoner_name: str, delta: int, **record: str
) -> tuple[int, int]:
    """Soma LP e guarda o que foi dado, para o recálculo das estatísticas não apagar."""
    player = await player_repo.get_by_summoner_name(summoner_name)
    if not player:
        raise HTTPException(status_code=404, detail=f"Jogador {summoner_name} não encontrado")
    previous = player.custom_lp or 0
    # o ajuste não leva abaixo de zero; quem já estava abaixo não desce mais
    new = max(min(previous, 0), previous + delta)
    player.custom_lp = new
    player.add_championship_title(
        {**record, "lp": new - previous, "at": datetime.now(UTC).isoformat()}
    )
    player.recalculate_custom_mmr()
    await player_repo.update(player)
    return previous, new


@router.get("/championship-titles")
async def list_championship_titles() -> dict:
    return {"titles": CHAMPIONSHIP_TITLES}


@router.post("/adjust-player-lp")
async def adjust_player_lp(
    request: AdjustLpRequest,
    player_repo: SQLAlchemyPlayerRepository = Depends(get_player_repository),
) -> dict:
    if request.lpAdjustment == 0:
        raise HTTPException(status_code=400, detail="Informe um valor diferente de zero")
    previous, new = await _grant_lp(
        player_repo, request.summonerName, request.lpAdjustment, reason=request.reason
    )
    return {"success": True, "previousLp": previous, "newLp": new}


@router.post("/award-championship")
async def award_championship(
    request: AwardChampionshipRequest,
    player_repo: SQLAlchemyPlayerRepository = Depends(get_player_repository),
) -> dict:
    previous, new = await _grant_lp(
        player_repo, request.summonerName, request.lpBonus, title=request.championshipTitle
    )
    return {"success": True, "previousLp": previous, "newLp": new}


# === Matches ===

@router.post("/matches/force-end/{match_id}")
async def force_end_match(
    match_id: int,
    winner_team: Optional[str] = None,
    x_summoner_name: Optional[str] = Depends(summoner_name_header),
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    match_service: MatchService = Depends(get_match_service),
):
    """Força o encerramento de uma partida."""
    admin = session_player(x_custom_session_id, x_summoner_name)  # require_admin já conferiu
    if winner_team is None:
        logger.info("[Admin] partida %s cancelada por %s", match_id, admin)
        return await match_service.cancel(match_id, reason="forced_end", by_admin=True)

    winner = MATCH_TEAM_VALUES.get(winner_team.lower())
    if not winner:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="winner_team inválido (use blue/red/1/2)",
        )

    return await match_service.end_match(match_id, winner, declared_by=admin)


@router.post("/matches/cleanup-stale")
async def cleanup_stale_matches(
    match_service: MatchService = Depends(get_match_service),
):
    """Limpa partidas travadas ou abandonadas."""
    cleaned = await match_service.cleanup_stale()
    return {"cleaned": cleaned}


# === Queue ===

@router.post("/queue/clear")
async def clear_queue(
    queue_service: QueueService = Depends(get_queue_service),
):
    """Limpa a fila de jogadores."""
    cleared = await queue_service.clear_queue()
    return {"cleared": cleared}


@router.post("/queue/force-match")
async def force_create_match(
    summoner_names: list[str],
):
    """Força criação de partida com jogadores específicos."""
    if len(summoner_names) != 10:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Forneça exatamente 10 jogadores",
        )

    if len(set(summoner_names)) != 10:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Jogadores duplicados não são permitidos",
        )

    match = await MatchmakingOrchestratorTask().force(summoner_names)
    return {
        "match_id": match.id,
        "blue_team": match.team1_players,
        "red_team": match.team2_players,
    }


# === Logs ===

@router.get("/logs")
async def get_system_logs(
    level: str = Query("INFO", pattern="^(DEBUG|INFO|WARNING|ERROR)$"),
    limit: int = Query(100, ge=1, le=1000),
):
    """Retorna logs recentes do sistema."""
    log_service = get_unified_log_service()
    log_level = LogLevel(level.lower())
    logs = await log_service.get_logs(level=log_level, limit=limit)
    return [entry.to_dict() for entry in logs]


@router.get("/events")
async def get_event_inbox(
    processed: Optional[bool] = None,
    limit: int = Query(50, ge=1, le=200),
    event_repo: SQLAlchemyEventInboxRepository = Depends(get_event_inbox_repository),
):
    """Lista eventos do inbox."""
    if processed is None:
        events = await event_repo.get_all(limit=limit)
    elif processed is False:
        events = await event_repo.get_unprocessed(limit=limit)
    else:
        events = await event_repo.get_all(limit=limit)
        events = [e for e in events if e.processed is True]

    return [
        {
            "id": event.id,
            "event_id": event.event_id,
            "event_type": event.event_type,
            "match_id": event.match_id,
            "backend_id": event.backend_id,
            "payload": event.payload,
            "processed": event.processed,
            "timestamp": event.timestamp,
        }
        for event in events
    ]


# === Database ===

@router.post("/db/backup")
async def create_database_backup():
    """Cria backup do banco de dados."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Backup automático não implementado",
    )


@router.get("/db/stats")
async def get_database_stats():
    """Retorna estatísticas do banco de dados."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Estatísticas do banco não implementadas",
    )
