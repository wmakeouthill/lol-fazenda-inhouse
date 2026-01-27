"""
Queue Router

Endpoints para gerenciamento da fila de matchmaking.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status

from app.infrastructure.config.settings import settings
from app.domain.exceptions import DiscordLinkRequiredError
from app.domain.schemas.queue_schema import (
    JoinQueueRequest,
    QueuePlayerInfo,
    QueueStatusResponse,
)
from app.interfaces.api.v1.dependencies.services import (
    get_match_service,
    get_queue_service,
)
from app.application.services.queue_service import QueueService
from app.application.services.match_service import MatchService

router = APIRouter(prefix="/queue")


@router.get(
    "/status",
    response_model=QueueStatusResponse,
    response_model_by_alias=True,
    summary="Status da fila de matchmaking",
    description="Retorna informações sobre a fila: jogadores, tempo médio, etc.",
)
async def get_queue_status(
    x_summoner_name: Optional[str] = Header(None, alias="X-Summoner-Name"),
    service: QueueService = Depends(get_queue_service),
) -> QueueStatusResponse:
    """
    Obtém status atual da fila de matchmaking.
    
    - **players_in_queue**: Número de jogadores na fila
    - **average_wait_time**: Tempo médio de espera em segundos
    - **estimated_match_time**: Estimativa para próxima partida
    - **is_current_player_in_queue**: Se o jogador atual está na fila
    """
    state = await service.get_queue_state()

    def format_wait_time(seconds: int) -> str:
        minutes, secs = divmod(max(0, seconds), 60)
        return f"{minutes:02d}:{secs:02d}"

    players_info: list[QueuePlayerInfo] = []
    current_in_queue = False

    for index, player in enumerate(state.players, start=1):
        is_current = (
            x_summoner_name is not None
            and player.summoner_name.lower() == x_summoner_name.lower()
        )
        current_in_queue = current_in_queue or is_current

        players_info.append(
            QueuePlayerInfo(
                summonerName=player.summoner_name,
                position=index,
                waitTime=format_wait_time(player.wait_time_seconds),
                customLp=0,
                customMmr=0,
                primaryLane=player.primary_lane.value,
                secondaryLane=player.secondary_lane.value,
                isCurrentPlayer=is_current,
            )
        )

    return QueueStatusResponse(
        playersInQueue=state.total_players,
        playersInQueueList=players_info,
        averageWaitTime=state.average_wait_time_seconds,
        estimatedMatchTime=0,
        isActive=True,
        isCurrentPlayerInQueue=current_in_queue,
    )


@router.post(
    "/join",
    status_code=status.HTTP_201_CREATED,
    summary="Entrar na fila de matchmaking",
    description="Adiciona o jogador à fila de matchmaking.",
)
async def join_queue(
    request: JoinQueueRequest,
    x_summoner_name: str = Header(..., alias="X-Summoner-Name"),
    require_discord: bool = Query(
        bool(settings.DISCORD_BOT_TOKEN or settings.DISCORD_GUILD_ID or settings.DISCORD_QUEUE_CHANNEL_ID),
        description="Validar vínculo Discord",
    ),
    service: QueueService = Depends(get_queue_service),
) -> dict:
    """
    Adiciona jogador à fila de matchmaking.
    
    Validações:
    - Jogador não pode estar em outra partida
    - Jogador não pode já estar na fila
    - Deve estar conectado ao Discord (se configurado)
    """
    # Validar que o header corresponde ao request
    if x_summoner_name.lower() != request.summoner_name.lower():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nome do invocador não corresponde ao header",
        )
    
    try:
        await service.join_queue(request, require_discord=require_discord)
    except DiscordLinkRequiredError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    state = await service.get_queue_state()

    position = next(
        (idx + 1 for idx, p in enumerate(state.players)
         if p.summoner_name.lower() == request.summoner_name.lower()),
        None,
    )

    return {
        "success": True,
        "message": f"Jogador {request.summoner_name} adicionado à fila",
        "position": position,
    }


@router.post(
    "/leave",
    summary="Sair da fila de matchmaking",
    description="Remove o jogador da fila de matchmaking.",
)
async def leave_queue(
    x_summoner_name: str = Header(..., alias="X-Summoner-Name"),
    service: QueueService = Depends(get_queue_service),
) -> dict:
    """
    Remove jogador da fila de matchmaking.
    """
    await service.leave_queue(x_summoner_name)
    return {
        "success": True,
        "message": f"Jogador {x_summoner_name} removido da fila",
    }


@router.post(
    "/force-sync",
    summary="Força sincronização da fila (Admin)",
    description="Sincroniza cache Redis com banco de dados.",
)
async def force_sync_queue(
    service: QueueService = Depends(get_queue_service),
) -> dict:
    """
    Força sincronização do cache da fila com o banco.
    
    Uso administrativo apenas.
    """
    removed = await service.cleanup_stale_entries()
    return {
        "success": True,
        "message": "Fila sincronizada",
        "removed_stale": removed,
    }


@router.post(
    "/refresh",
    summary="Alias para sincronização da fila",
    description="Compatibilidade com frontend legado.",
)
async def refresh_queue(
    service: QueueService = Depends(get_queue_service),
) -> dict:
    """Alias de /force-sync para compatibilidade."""
    removed = await service.cleanup_stale_entries()
    return {
        "success": True,
        "message": "Fila sincronizada",
        "removed_stale": removed,
    }


@router.post(
    "/add-bot",
    summary="Adicionar bot à fila",
    description="Adiciona um bot na fila para testes de matchmaking.",
)
async def add_bot_to_queue(
    service: QueueService = Depends(get_queue_service),
) -> dict:
    """Adiciona bot à fila para testes."""
    result = await service.add_bot_to_queue()
    return {
        "success": True,
        "botName": result.get("botName"),
        "message": "Bot adicionado à fila",
    }


@router.get(
    "/my-active-match",
    summary="Busca partida ativa do jogador",
    description="Retorna draft/jogo em andamento para restaurar estado do app.",
)
async def get_my_active_match(
    summoner_name: Optional[str] = Query(None, alias="summonerName"),
    x_summoner_name: Optional[str] = Header(None, alias="X-Summoner-Name"),
    match_service: MatchService = Depends(get_match_service),
):
    """
    Retorna partida ativa do jogador, se existir.
    
    Retorna 200 com null quando não há partida ativa.
    Isso evita poluição do console com erros 404.
    """
    player_name = summoner_name or x_summoner_name
    if not player_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="summonerName é obrigatório",
        )

    match = await match_service.get_current_match(player_name)
    if not match:
        # Retorna 200 com null (sem poluir console com 404)
        return None

    response = match.model_dump(by_alias=True)
    pick_ban_data = match.pick_ban_data or {}
    if isinstance(pick_ban_data, dict):
        response.update(pick_ban_data)

    response.setdefault("matchId", response.get("id"))
    response.setdefault("team1", response.get("team1_players"))
    response.setdefault("team2", response.get("team2_players"))

    status_value = response.get("status")
    if status_value is not None and hasattr(status_value, "value"):
        response["status"] = status_value.value

    return response
