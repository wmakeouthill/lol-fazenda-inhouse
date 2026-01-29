"""
Match Router

Endpoints para gerenciamento de partidas.
"""

from typing import Optional, Any
import logging
from dataclasses import asdict, is_dataclass

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import cast, func, or_, select, String
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.services.match_service import MatchService
from app.application.services.match_vote_service import MatchVoteService
from app.application.services.match_acceptance_service import (
    MatchAcceptanceService,
    get_match_acceptance_service,
)
from app.domain.enums.match_status import MatchStatus
from app.domain.entities.match import Match
from app.domain.schemas.match_schema import (
    MatchCreate,
    MatchHistory,
    MatchResponse,
    MatchUpdate,
    MatchVoteCreate,
)
from app.domain.exceptions import (
    MatchNotFoundError,
    PlayerNotInMatchError,
    AcceptanceExpiredError,
    AcceptanceAlreadyProcessedError,
)
from app.interfaces.api.v1.dependencies.services import (
    get_match_service,
    get_vote_service,
    get_draft_service,
    get_idempotency_service,
)
from app.application.services.idempotency_service import (
    IdempotencyService,
    IdempotencyConflictError,
)
from app.infrastructure.database.session import get_session

router = APIRouter()
compat_router = APIRouter()
logger = logging.getLogger(__name__)


class MatchAcceptanceRequest(BaseModel):
    match_id: int = Field(..., alias="matchId")
    summoner_name: str = Field(..., alias="summonerName")

    model_config = {"populate_by_name": True}


@router.get("/", response_model=list[MatchResponse])
async def list_matches(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status_filter: Optional[str] = Query(None, alias="status"),
    service: MatchService = Depends(get_match_service),
):
    """Lista todas as partidas com paginação."""
    skip = (page - 1) * page_size
    status_enum: Optional[MatchStatus] = None
    if status_filter:
        try:
            status_enum = MatchStatus(status_filter)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Status inválido",
            ) from exc

    return await service.get_all(skip=skip, limit=page_size, status=status_enum)


@router.get("/active", response_model=list[MatchResponse])
async def get_active_matches(
    service: MatchService = Depends(get_match_service),
):
    """Retorna partidas ativas (não finalizadas)."""
    return await service.get_active()


@router.get("/{match_id}", response_model=MatchResponse)
async def get_match(
    match_id: int,
    service: MatchService = Depends(get_match_service),
):
    """Busca uma partida pelo ID."""
    return await service.get_by_id(match_id)


@router.post("/", response_model=MatchResponse, status_code=201)
async def create_match(
    match_data: MatchCreate,
    service: MatchService = Depends(get_match_service),
):
    """Cria uma nova partida manualmente."""
    return await service.create(match_data)


@router.put("/{match_id}", response_model=MatchResponse)
async def update_match(
    match_id: int,
    match_data: MatchUpdate,
    service: MatchService = Depends(get_match_service),
):
    """Atualiza uma partida."""
    return await service.update(match_id, match_data)


@router.post("/{match_id}/cancel")
async def cancel_match(
    match_id: int,
    reason: Optional[str] = None,
    service: MatchService = Depends(get_match_service),
):
    """Cancela uma partida."""
    return await service.cancel(match_id, reason=reason)


@router.delete("/{match_id}/cancel")
async def cancel_match_delete(
    match_id: int,
    reason: Optional[str] = None,
    service: MatchService = Depends(get_match_service),
):
    """Cancela uma partida (compatibilidade com DELETE)."""
    return await service.cancel(match_id, reason=reason)


@router.post("/{match_id}/vote", response_model=MatchResponse)
async def vote_match_result(
    match_id: int,
    vote: MatchVoteCreate,
    service: MatchService = Depends(get_match_service),
    vote_service: MatchVoteService = Depends(get_vote_service),
):
    """Vota no resultado de uma partida."""
    await vote_service.vote(match_id, vote.summoner_name, vote.lcu_game_id)
    return await service.get_by_id(match_id)


@router.get("/{match_id}/votes")
async def get_match_votes(
    match_id: int,
    vote_service: MatchVoteService = Depends(get_vote_service),
):
    """Retorna os votos de uma partida."""
    return await vote_service.get_vote_status(match_id)


@router.get("/{match_id}/history", response_model=MatchHistory)
async def get_match_history(
    match_id: int,
    service: MatchService = Depends(get_match_service),
):
    """Retorna histórico completo da partida (draft, eventos, etc)."""
    return await service.get_history(match_id)


@router.post("/{match_id}/remake")
async def remake_match(
    match_id: int,
    service: MatchService = Depends(get_match_service),
):
    """Solicita remake de uma partida."""
    return await service.remake(match_id)


@router.post("/accept")
async def accept_match(
    payload: MatchAcceptanceRequest,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    acceptance_service: MatchAcceptanceService = Depends(get_match_acceptance_service),
    idempotency_service: IdempotencyService = Depends(get_idempotency_service),
):
    """Aceita partida encontrada (compatibilidade frontend)."""
    try:
        idempotency_result = await idempotency_service.begin(
            scope="match.accept",
            key=idempotency_key,
            payload={
                "action": "match.accept",
                "match_id": payload.match_id,
                "summoner_name": payload.summoner_name,
            },
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if idempotency_result.is_replay and idempotency_result.response_body is not None:
        logger.info(
            "[Idempotency] replay match.accept key=%s match_id=%s summoner=%s",
            idempotency_key,
            payload.match_id,
            payload.summoner_name,
        )
        if idempotency_result.response_status is not None:
            response.status_code = idempotency_result.response_status
        return idempotency_result.response_body

    try:
        result = await acceptance_service.accept(payload.match_id, payload.summoner_name)
    except MatchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PlayerNotInMatchError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except (AcceptanceExpiredError, AcceptanceAlreadyProcessedError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    response_body = asdict(result) if is_dataclass(result) else result
    await idempotency_service.complete(
        idempotency_result.request,
        status_code=status.HTTP_200_OK,
        response_body=response_body,
    )
    logger.info(
        "[Idempotency] completed match.accept key=%s match_id=%s summoner=%s",
        idempotency_key,
        payload.match_id,
        payload.summoner_name,
    )
    return result


@router.post("/decline")
async def decline_match(
    payload: MatchAcceptanceRequest,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    acceptance_service: MatchAcceptanceService = Depends(get_match_acceptance_service),
    idempotency_service: IdempotencyService = Depends(get_idempotency_service),
):
    """Recusa partida encontrada (compatibilidade frontend)."""
    try:
        idempotency_result = await idempotency_service.begin(
            scope="match.decline",
            key=idempotency_key,
            payload={
                "action": "match.decline",
                "match_id": payload.match_id,
                "summoner_name": payload.summoner_name,
            },
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if idempotency_result.is_replay and idempotency_result.response_body is not None:
        logger.info(
            "[Idempotency] replay match.decline key=%s match_id=%s summoner=%s",
            idempotency_key,
            payload.match_id,
            payload.summoner_name,
        )
        if idempotency_result.response_status is not None:
            response.status_code = idempotency_result.response_status
        return idempotency_result.response_body

    try:
        result = await acceptance_service.decline(payload.match_id, payload.summoner_name)
    except MatchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PlayerNotInMatchError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except (AcceptanceExpiredError, AcceptanceAlreadyProcessedError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    response_body = asdict(result) if is_dataclass(result) else result
    await idempotency_service.complete(
        idempotency_result.request,
        status_code=status.HTTP_200_OK,
        response_body=response_body,
    )
    logger.info(
        "[Idempotency] completed match.decline key=%s match_id=%s summoner=%s",
        idempotency_key,
        payload.match_id,
        payload.summoner_name,
    )
    return result


class DraftActionRequest(BaseModel):
    """Request para ação de draft."""
    matchId: int = Field(..., alias="matchId")
    playerId: str = Field(..., alias="playerId")
    championId: int = Field(..., alias="championId", ge=1)
    action: str = Field(..., description="Tipo da ação: 'ban' ou 'pick'")
    actionIndex: Optional[int] = Field(None, alias="actionIndex", description="Índice da ação (0-19)")
    confirmed: Optional[bool] = Field(False, description="Se a ação foi confirmada")
    
    model_config = {"populate_by_name": True}


@router.post("/draft-action")
async def process_draft_action(
    payload: DraftActionRequest,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    draft_service_instance = Depends(get_draft_service),
    idempotency_service: IdempotencyService = Depends(get_idempotency_service),
):
    """Processa ação de draft (pick ou ban) - compatibilidade frontend."""
    import logging
    logger = logging.getLogger(__name__)
    
    logger.info(
        f"[DraftAction] Recebida requisição: match_id={payload.matchId} "
        f"player={payload.playerId} champion_id={payload.championId} action={payload.action}"
    )
    
    from app.domain.enums.draft_action_type import DraftActionType
    from app.domain.exceptions import (
        DraftNotFoundError,
        InvalidDraftActionError,
        NotYourTurnError,
        ChampionNotAvailableError,
    )
    
    try:
        idempotency_result = await idempotency_service.begin(
            scope="draft.action",
            key=idempotency_key,
            payload={
                "action": "draft.action",
                "match_id": payload.matchId,
                "player_id": payload.playerId,
                "champion_id": payload.championId,
                "action_type": payload.action,
                "action_index": payload.actionIndex,
            },
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if idempotency_result.is_replay and idempotency_result.response_body is not None:
        logger.info(
            "[Idempotency] replay draft.action key=%s match_id=%s player=%s action_index=%s",
            idempotency_key,
            payload.matchId,
            payload.playerId,
            payload.actionIndex,
        )
        if idempotency_result.response_status is not None:
            response.status_code = idempotency_result.response_status
        return idempotency_result.response_body

    try:
        # Converter action string para enum
        if payload.action.lower() == "ban":
            action_type = DraftActionType.BAN
        elif payload.action.lower() == "pick":
            action_type = DraftActionType.PICK
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Tipo de ação inválido: {payload.action}. Use 'ban' ou 'pick'"
            )
        
        # Processar ação
        logger.info(
            f"[DraftAction] Processando ação: match_id={payload.matchId} "
            f"player={payload.playerId} champion_id={payload.championId} action_type={action_type.value}"
        )
        
        result = await draft_service_instance.process_action(
            match_id=payload.matchId,
            summoner_name=payload.playerId,
            action_type=action_type,
            champion_id=payload.championId,
            action_index=payload.actionIndex,
        )

        logger.info(
            f"[DraftAction] Ação processada com sucesso: match_id={payload.matchId} "
            f"action_index={result.action_index} next_action_index={result.next_action_index}"
        )

        result_payload = {
            "success": True,
            "matchId": payload.matchId,
            "actionIndex": result.action_index,
            "nextActionIndex": result.next_action_index,
            "isComplete": result.is_complete,
        }

        await idempotency_service.complete(
            idempotency_result.request,
            status_code=status.HTTP_200_OK,
            response_body=result_payload,
        )

        logger.info(
            "[Idempotency] completed draft.action key=%s match_id=%s player=%s action_index=%s",
            idempotency_key,
            payload.matchId,
            payload.playerId,
            payload.actionIndex,
        )

        return result_payload
    except DraftNotFoundError as exc:
        logger.error(f"[DraftAction] Draft não encontrado: {exc}")
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (InvalidDraftActionError, NotYourTurnError, ChampionNotAvailableError) as exc:
        logger.warning(
            f"[DraftAction] Erro de validação: match_id={payload.matchId} "
            f"player={payload.playerId} error={exc}"
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        logger.error(
            f"[DraftAction] Erro ao processar ação de draft: match_id={payload.matchId} "
            f"player={payload.playerId} error={exc}",
            exc_info=True
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Erro interno ao processar ação: {str(exc)}"
        ) from exc


@compat_router.get("/matches/custom/{summoner_name}")
async def get_custom_matches(
    summoner_name: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(10, ge=1, le=100),
    service: MatchService = Depends(get_match_service),
    session: AsyncSession = Depends(get_session),
):
    """Retorna partidas customizadas do jogador (compatibilidade frontend)."""
    matches = await service.get_player_matches(summoner_name, limit=offset + limit)
    sliced = matches[offset:offset + limit]

    # Usar cast para text + LIKE porque JSON.contains não funciona com texto no PostgreSQL
    count_result = await session.execute(
        select(func.count()).select_from(Match).where(
            or_(
                cast(Match.team1_players_json, String).ilike(f"%{summoner_name}%"),
                cast(Match.team2_players_json, String).ilike(f"%{summoner_name}%"),
            )
        )
    )
    total = count_result.scalar() or 0

    return {
        "success": True,
        "matches": [m.model_dump(by_alias=True) for m in sliced],
        "total": total,
    }


@compat_router.get("/matches/custom/{summoner_name}/count")
async def get_custom_matches_count(
    summoner_name: str,
    session: AsyncSession = Depends(get_session),
):
    """Retorna contagem de partidas customizadas do jogador."""
    # Usar cast para text + LIKE porque JSON.contains não funciona com texto no PostgreSQL
    count_result = await session.execute(
        select(func.count()).select_from(Match).where(
            or_(
                cast(Match.team1_players_json, String).ilike(f"%{summoner_name}%"),
                cast(Match.team2_players_json, String).ilike(f"%{summoner_name}%"),
            )
        )
    )
    total = count_result.scalar() or 0
    return {
        "success": True,
        "count": total,
    }
