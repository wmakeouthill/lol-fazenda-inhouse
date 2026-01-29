"""
Queue Router

Endpoints para gerenciamento da fila de matchmaking.
"""

from typing import Optional

import logging
import json
import time

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status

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
    get_idempotency_service,
)
from app.application.services.queue_service import QueueService
from app.application.services.idempotency_service import (
    IdempotencyService,
    IdempotencyConflictError,
)
from app.application.services.match_service import MatchService

router = APIRouter(prefix="/queue")
logger = logging.getLogger(__name__)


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
    response: Response,
    x_summoner_name: str = Header(..., alias="X-Summoner-Name"),
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    require_discord: bool = Query(
        bool(settings.DISCORD_BOT_TOKEN or settings.DISCORD_GUILD_ID or settings.DISCORD_QUEUE_CHANNEL_ID),
        description="Validar vínculo Discord",
    ),
    service: QueueService = Depends(get_queue_service),
    idempotency_service: IdempotencyService = Depends(get_idempotency_service),
) -> dict:
    """
    Adiciona jogador à fila de matchmaking.
    
    Validações:
    - Jogador não pode estar em outra partida
    - Jogador não pode já estar na fila
    - Deve estar conectado ao Discord (se configurado)
    """
    # region agent log
    try:
        with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "sessionId": "debug-session",
                        "runId": "pre-fix",
                        "hypothesisId": "H2",
                        "location": "backend/queue_router.py:100",
                        "message": "join_queue entered",
                        "data": {
                            "summoner_name": request.summoner_name,
                            "has_idempotency_key": bool(idempotency_key),
                        },
                        "timestamp": int(time.time() * 1000),
                    }
                )
                + "\n"
            )
    except Exception:
        # Logging must not break request handling
        pass
    # endregion
    # Validar que o header corresponde ao request
    if x_summoner_name.lower() != request.summoner_name.lower():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nome do invocador não corresponde ao header",
        )
    
    payload = {
        "action": "queue.join",
        "summoner_name": request.summoner_name,
        "region": request.region,
        "primary_lane": request.primary_lane.value,
        "secondary_lane": request.secondary_lane.value,
    }

    try:
        idempotency_result = await idempotency_service.begin(
            scope="queue.join",
            key=idempotency_key,
            payload=payload,
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if idempotency_result.is_replay and idempotency_result.response_body is not None:
        logger.info(
            "[Idempotency] replay queue.join key=%s summoner=%s",
            idempotency_key,
            request.summoner_name,
        )
        if response is not None and idempotency_result.response_status is not None:
            response.status_code = idempotency_result.response_status
        return idempotency_result.response_body

    try:
        await service.join_queue(request, require_discord=require_discord)
    except DiscordLinkRequiredError as exc:
        # region agent log
        try:
            with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "sessionId": "debug-session",
                            "runId": "pre-fix",
                            "hypothesisId": "H3",
                            "location": "backend/queue_router.py:155",
                            "message": "DiscordLinkRequiredError in join_queue",
                            "data": {
                                "summoner_name": request.summoner_name,
                            },
                            "timestamp": int(time.time() * 1000),
                        }
                    )
                    + "\n"
                )
        except Exception:
            pass
        # endregion
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        # region agent log
        try:
            import traceback
            with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as f:
                f.write(
                    json.dumps(
                        {
                            "sessionId": "debug-session",
                            "runId": "post-fix",
                            "hypothesisId": "H5",
                            "location": "backend/queue_router.py:180",
                            "message": "Unexpected exception in join_queue",
                            "data": {
                                "summoner_name": request.summoner_name,
                                "exception_type": type(exc).__name__,
                                "exception_message": str(exc),
                                "traceback": traceback.format_exc(),
                            },
                            "timestamp": int(time.time() * 1000),
                        }
                    )
                    + "\n"
                )
        except Exception:
            pass
        # endregion
        logger.error(f"Unexpected error in join_queue: {exc}", exc_info=True)
        raise
    state = await service.get_queue_state()

    position = next(
        (idx + 1 for idx, p in enumerate(state.players)
         if p.summoner_name.lower() == request.summoner_name.lower()),
        None,
    )

    result_payload = {
        "success": True,
        "message": f"Jogador {request.summoner_name} adicionado à fila",
        "position": position,
    }

    await idempotency_service.complete(
        idempotency_result.request,
        status_code=status.HTTP_201_CREATED,
        response_body=result_payload,
    )

    logger.info(
        "[Idempotency] completed queue.join key=%s summoner=%s",
        idempotency_key,
        request.summoner_name,
    )

    return result_payload


@router.post(
    "/leave",
    summary="Sair da fila de matchmaking",
    description="Remove o jogador da fila de matchmaking.",
)
async def leave_queue(
    response: Response,
    x_summoner_name: str = Header(..., alias="X-Summoner-Name"),
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    service: QueueService = Depends(get_queue_service),
    idempotency_service: IdempotencyService = Depends(get_idempotency_service),
) -> dict:
    """
    Remove jogador da fila de matchmaking.
    """
    payload = {
        "action": "queue.leave",
        "summoner_name": x_summoner_name,
    }

    try:
        idempotency_result = await idempotency_service.begin(
            scope="queue.leave",
            key=idempotency_key,
            payload=payload,
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if idempotency_result.is_replay and idempotency_result.response_body is not None:
        logger.info(
            "[Idempotency] replay queue.leave key=%s summoner=%s",
            idempotency_key,
            x_summoner_name,
        )
        if response is not None and idempotency_result.response_status is not None:
            response.status_code = idempotency_result.response_status
        return idempotency_result.response_body

    await service.leave_queue(x_summoner_name)
    result_payload = {
        "success": True,
        "message": f"Jogador {x_summoner_name} removido da fila",
    }

    await idempotency_service.complete(
        idempotency_result.request,
        status_code=status.HTTP_200_OK,
        response_body=result_payload,
    )

    logger.info(
        "[Idempotency] completed queue.leave key=%s summoner=%s",
        idempotency_key,
        x_summoner_name,
    )

    return result_payload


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
