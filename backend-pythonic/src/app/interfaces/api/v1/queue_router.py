"""
Queue Router

Endpoints para gerenciamento da fila de matchmaking.
"""

from typing import Optional

import logging
import json
import time

import math
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status

from app.interfaces.api.v1.dependencies.admin import require_admin
from app.interfaces.api.v1.dependencies.names import required_summoner_name_header, summoner_name_header
from app.domain.names import normalize_identity
from app.application.services.active_match_payload_builder import (
    build_active_match_payload,
)
from app.application.services.session_ownership_service import (
    is_custom_session_owner,
)
from app.application.services.session_takeover_service import take_over_session
from app.domain.enums.match_status import MatchStatus
from app.infrastructure.cache.state_manager import state_manager
from app.domain.exceptions import DiscordLinkRequiredError
from app.domain.schemas.queue_schema import (
    JoinQueueRequest,
    QueuePlayerInfo,
    QueueStatusResponse,
)
from app.interfaces.api.v1.dependencies.services import (
    get_match_repository,
    get_match_service,
    get_match_vote_repository,
    get_queue_service,
    get_idempotency_service,
)
from app.application.services.queue_service import QueueService, publish_queue_events
from app.application.services.idempotency_service import (
    IdempotencyService,
    IdempotencyConflictError,
)
from app.application.services.match_service import MatchService
from app.application.services.match_vote_service import (
    decision_board,
    stalled_game,
    voted_players,
    waiting_reason,
)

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
    _x_summoner_name: Optional[str] = Depends(summoner_name_header),
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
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
    normalized_session_id = str(x_custom_session_id or "").strip()

    for index, player in enumerate(state.players, start=1):
        is_current = (
            bool(normalized_session_id)
            and str(player.custom_session_id or "").strip() == normalized_session_id
        )
        current_in_queue = current_in_queue or is_current

        players_info.append(
            QueuePlayerInfo(
                summonerName=player.summoner_name,
                position=index,
                waitTime=format_wait_time(player.wait_time_seconds),
                customLp=int(getattr(player, "custom_lp", 0) or 0),
                customMmr=int(
                    1000 if getattr(player, "custom_mmr", None) is None else player.custom_mmr
                ),
                primaryLane=player.primary_lane.value,
                secondaryLane=player.secondary_lane.value,
                isCurrentPlayer=is_current,
                joinTime=getattr(player, "joined_at", None),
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
    x_summoner_name: str = Depends(required_summoner_name_header),
    idempotency_key: str = Header(..., alias="Idempotency-Key", max_length=100),
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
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
    # Validar que o header corresponde ao request
    if normalize_identity(x_summoner_name) != normalize_identity(request.summoner_name):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Nome do invocador não corresponde ao header",
        )

    # Header sempre prevalece sobre o body — a sessao Electron/gRPC e a fonte
    # de verdade para roteamento de eventos (match_found, draft, etc.).
    # Sem custom_session_id persistido em queue_players, o GrpcEventEmitter
    # nao consegue rotear eventos para o cliente e os drop silencioso.
    header_session_id = str(x_custom_session_id or "").strip()
    if header_session_id:
        request.custom_session_id = header_session_id
    elif not request.custom_session_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reabra o aplicativo para entrar na fila: a sessão dele não foi enviada.",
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
        await service.join_queue(request)
    except DiscordLinkRequiredError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        import traceback
        logger.error(f"Unexpected error in join_queue: {exc}", exc_info=True)
        raise
    state = await service.get_queue_state()

    position = next(
        (idx + 1 for idx, p in enumerate(state.players)
         if normalize_identity(p.summoner_name) == normalize_identity(request.summoner_name)),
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
    await publish_queue_events(
        summoner_name=request.summoner_name,
        state=state,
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
    x_summoner_name: str = Depends(required_summoner_name_header),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key", max_length=100),
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    service: QueueService = Depends(get_queue_service),
    idempotency_service: IdempotencyService = Depends(get_idempotency_service),
) -> dict:
    """
    Remove jogador da fila de matchmaking.
    """
    # a tela sem Electron sai sem chave: aí não há o que repetir
    idempotency_result = None
    if idempotency_key:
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

    await service.leave_queue(x_summoner_name, custom_session_id=x_custom_session_id)
    result_payload = {
        "success": True,
        "message": f"Jogador {x_summoner_name} removido da fila",
    }

    if idempotency_result:
        await idempotency_service.complete(
            idempotency_result.request,
            status_code=status.HTTP_200_OK,
            response_body=result_payload,
        )
    await publish_queue_events(
        summoner_name=x_summoner_name,
        state=await service.get_queue_state(),
    )

    logger.info(
        "[Idempotency] completed queue.leave key=%s summoner=%s",
        idempotency_key,
        x_summoner_name,
    )

    return result_payload


@router.post(
    "/force-sync", dependencies=[Depends(require_admin)],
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
    summary="Botão de atualizar do jogador",
    description="Só leitura: a limpeza da fila é o /force-sync, da lista.",
)
async def refresh_queue() -> dict:
    """A tela relê a fila em seguida; aqui nada muda."""
    return {
        "success": True,
        "message": "Fila atualizada",
        "removed_stale": 0,
    }


@router.post(
    "/add-bot", dependencies=[Depends(require_admin)],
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
    x_summoner_name: Optional[str] = Depends(summoner_name_header),
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    match_service: MatchService = Depends(get_match_service),
    match_repository=Depends(get_match_repository),
    vote_repository=Depends(get_match_vote_repository),
):
    """
    Retorna partida ativa do jogador, se existir.
    
    Retorna 200 com null quando não há partida ativa.
    Isso evita poluição do console com erros 404.
    """
    player_name = summoner_name or x_summoner_name
    custom_session_id = str(x_custom_session_id or "").strip()
    if not player_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="summonerName é obrigatório",
        )
    if not custom_session_id:
        return None
    # mesmo PC e mesmo nome assumem a vaga; outra instalação não recebe nada (RF7)
    if not await take_over_session(player_name, custom_session_id):
        return None

    match = await match_service.get_current_match(player_name)
    if not match:
        # Retorna 200 com null (sem poluir console com 404)
        return None
    if not is_custom_session_owner(match, player_name, custom_session_id):
        return None

    payload = await _with_live_state(build_active_match_payload(match), match)
    if getattr(match.status, "value", match.status) == MatchStatus.IN_PROGRESS.value:
        # o placar volta ao reabrir o app (P24h); mesma sessão do pedido (E268)
        current = await match_repository.get_by_id(match.id)
        votes = await vote_repository.get_by_match_id(match.id)
        payload["decisionVotes"] = decision_board(current, votes)
        # E455: os relatos do LoL também voltam, como no aviso match_vote_progress
        voted = voted_players(current, votes)
        payload.update(votedPlayers=voted, votedCount=len(voted))
        stalled = stalled_game(current, votes)  # E465: o motivo volta ao reabrir
        if stalled is not None:
            payload.update(
                linkReason=waiting_reason(current, votes, stalled), linkGameId=stalled
            )
    return payload


async def _with_live_state(payload: dict, match) -> dict:
    """Soma ao retrato o que só está na memória: aceites e relógio."""
    match_status = getattr(match.status, "value", match.status)
    payload.setdefault("version", 0)
    payload["actionIndex"] = None

    if match_status == MatchStatus.ACCEPTING.value:
        acceptance = await state_manager.get_acceptance_state(match.id)
        if acceptance:
            accepted = [name for name, ok in acceptance.players.items() if ok is True]
            left = max(0, math.ceil((acceptance.expires_at - datetime.now(UTC)).total_seconds()))
            payload.update(
                acceptedPlayers=accepted,
                acceptedCount=len(accepted),
                pendingPlayers=acceptance.pending_players,
                secondsRemaining=left,
                timeRemaining=left,
            )
    elif match_status == MatchStatus.DRAFT.value:
        payload["actionIndex"] = payload.get("currentIndex", 0)
        draft = await state_manager.get_draft_state(match.id)
        if draft and draft.current_action_index == payload["actionIndex"]:
            payload["timeRemaining"] = draft.timer_remaining
            payload["timerSeconds"] = draft.timer_seconds

    return payload
