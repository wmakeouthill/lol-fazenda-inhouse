"""
Match Router

Endpoints para gerenciamento de partidas.
"""

from typing import Optional, Any
import logging
import math
from dataclasses import asdict, is_dataclass

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import cast, func, or_, select, String
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.services.match_service import MatchService
from app.application.services.session_ownership_service import is_custom_session_owner
from app.application.services.match_vote_flow_service import MatchVoteFlowService
from app.application.services.match_vote_service import MatchVoteService
from app.application.services.match_acceptance_service import (
    MatchAcceptanceService,
    get_match_acceptance_service,
)
from app.application.services.special_user_service import SpecialUserService
from app.domain.entities.match import Match
from app.domain.enums.match_status import MatchStatus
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
    InvalidMatchStatusError,
    ValidationError,
)
from app.interfaces.api.v1.dependencies.services import (
    get_match_service,
    get_match_repository,
    get_vote_service,
    get_draft_service,
    get_idempotency_service,
    get_draft_confirmation_service,
    get_match_vote_flow_service,
    get_special_user_service,
)
from app.application.services.idempotency_service import (
    IdempotencyService,
    IdempotencyConflictError,
)
from app.application.services.draft_confirmation_service import DraftConfirmationService
from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.database.session import get_session, AsyncSessionLocal
from app.application.services.draft_persistence_service import DraftPersistenceService
from app.infrastructure.cache.state_manager import state_manager
from app.infrastructure.repositories.match_repository_impl import SQLAlchemyMatchRepository

router = APIRouter()
compat_router = APIRouter()
logger = logging.getLogger(__name__)


def _serialize_vote_counts(distribution: dict[int, float]) -> dict[str, int | float]:
    serialized: dict[str, int | float] = {}
    for game_id, weight in distribution.items():
        numeric_weight = float(weight)
        serialized[str(game_id)] = (
            int(numeric_weight)
            if numeric_weight.is_integer()
            else numeric_weight
        )
    return serialized


def _coerce_vote_count(value: float) -> int | float:
    numeric_value = float(value)
    return int(numeric_value) if numeric_value.is_integer() else numeric_value


def _resolve_match_player(match: Match, summoner_name: str) -> Optional[str]:
    normalized = summoner_name.strip().lower()
    for player_name in match.all_players:
        if player_name.strip().lower() == normalized:
            return player_name
    return None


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


async def _authorize_cancel_caller(
    match_id: int,
    summoner_name: Optional[str],
    custom_session_id: Optional[str],
    service: MatchService,
) -> None:
    """
    Valida que quem chama cancel e dono da sessao Electron do jogador
    correspondente na partida. Se summoner_name/session nao forem
    informados, assume-se fluxo administrativo e a chamada e permitida
    (o frontend de admin e protegido em outra camada).
    """
    normalized_name = (summoner_name or "").strip()
    normalized_session = (custom_session_id or "").strip()
    if not normalized_name or not normalized_session:
        return

    try:
        match = await service.get_by_id(match_id)
    except MatchNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc

    if not is_custom_session_owner(match, normalized_name, normalized_session):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="custom_session_id nao pertence ao jogador da partida",
        )


@router.post("/{match_id}/cancel")
async def cancel_match(
    match_id: int,
    reason: Optional[str] = None,
    x_summoner_name: Optional[str] = Header(None, alias="X-Summoner-Name"),
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    service: MatchService = Depends(get_match_service),
):
    """Cancela uma partida."""
    await _authorize_cancel_caller(
        match_id, x_summoner_name, x_custom_session_id, service
    )
    return await service.cancel(match_id, reason=reason)


@router.delete("/{match_id}/cancel")
async def cancel_match_delete(
    match_id: int,
    reason: Optional[str] = None,
    x_summoner_name: Optional[str] = Header(None, alias="X-Summoner-Name"),
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    service: MatchService = Depends(get_match_service),
):
    """Cancela uma partida (compatibilidade com DELETE)."""
    await _authorize_cancel_caller(
        match_id, x_summoner_name, x_custom_session_id, service
    )
    return await service.cancel(match_id, reason=reason)


@router.post("/{match_id}/vote")
async def vote_match_result_v2(
    match_id: int,
    vote: MatchVoteCreate,
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    vote_flow_service: MatchVoteFlowService = Depends(get_match_vote_flow_service),
):
    """Registra voto de vinculacao com partida do LCU."""
    try:
        flow_result = await vote_flow_service.submit_vote(
            match_id=match_id,
            summoner_name=vote.summoner_name,
            lcu_game_id=vote.lcu_game_id,
            custom_session_id=x_custom_session_id,
        )
    except MatchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PlayerNotInMatchError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    vote_result = flow_result.vote_result
    return {
        "success": True,
        "matchId": match_id,
        "lcuGameId": vote.lcu_game_id,
        "voteCount": _coerce_vote_count(vote_result.current_weighted_votes),
        "requiredVotes": vote_result.required_votes,
        "voteWeight": _coerce_vote_count(vote_result.vote_weight),
        "voterName": flow_result.voter_name,
        "specialUserVote": flow_result.vote_weight > 1,
        "hasConsensus": vote_result.has_consensus,
        "shouldLink": flow_result.should_link,
        "linked": flow_result.linked,
        "matchStatus": flow_result.match.status,
    }


@router.post("/{match_id}/vote-legacy")
async def vote_match_result(
    match_id: int,
    vote: MatchVoteCreate,
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    vote_flow_service: MatchVoteFlowService = Depends(get_match_vote_flow_service),
):
    """Registra voto de vinculação com partida do LCU."""
    return await vote_match_result_v2(
        match_id=match_id,
        vote=vote,
        x_custom_session_id=x_custom_session_id,
        vote_flow_service=vote_flow_service,
    )

    match = await match_repo.get_by_id(match_id)
    if not match:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Partida {match_id} não encontrada",
        )

    player_name = _resolve_match_player(match, vote.summoner_name)
    if player_name is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invocador {vote.summoner_name} não está nesta partida",
        )

    if await vote_service.get_session(match_id) is None:
        await vote_service.create_session(match_id, match.all_players)

    vote_weight = await special_user_service.get_vote_weight(player_name)

    try:
        result = await vote_service.vote(
            match_id,
            player_name,
            vote.lcu_game_id,
            vote_weight=vote_weight,
        )
    except MatchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PlayerNotInMatchError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    vote_counts = _serialize_vote_counts(result.vote_distribution)
    required_votes = max(1, math.ceil(result.total_players * 0.6))
    vote_count = _coerce_vote_count(result.current_weighted_votes)
    event_payload = {
        "matchId": match_id,
        "team1": match.team1_players,
        "team2": match.team2_players,
        "recipients": match.all_players,
        "playerName": player_name,
        "voterName": player_name,
        "lcuGameId": vote.lcu_game_id,
        "voteCounts": vote_counts,
        "voteCount": vote_count,
        "requiredVotes": required_votes,
        "voteWeight": _coerce_vote_count(result.vote_weight),
        "specialUserVote": vote_weight > 1,
        "votedPlayers": result.voted_players,
        "hasConsensus": result.has_consensus,
        "shouldLink": False,
        "linked": False,
    }
    await event_bus.publish("match_vote_update", event_payload)
    await event_bus.publish("match_vote_progress", event_payload)

    return {
        "success": True,
        "matchId": match_id,
        "lcuGameId": vote.lcu_game_id,
        "voteCount": vote_count,
        "requiredVotes": required_votes,
        "voteWeight": _coerce_vote_count(result.vote_weight),
        "voterName": player_name,
        "specialUserVote": vote_weight > 1,
        "hasConsensus": result.has_consensus,
        "shouldLink": False,
        "linked": False,
        "matchStatus": match.status,
    }


@router.get("/{match_id}/votes")
async def get_match_votes(
    match_id: int,
    vote_service: MatchVoteService = Depends(get_vote_service),
):
    """Retorna contagem atual de votos por lcuGameId."""
    status_payload = await vote_service.get_vote_status(match_id)
    if not status_payload:
        return {}
    return _serialize_vote_counts(status_payload.get("distribution", {}))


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
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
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
        result = await acceptance_service.accept(
            payload.match_id,
            payload.summoner_name,
            custom_session_id=x_custom_session_id,
        )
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
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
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
        result = await acceptance_service.decline(
            payload.match_id,
            payload.summoner_name,
            custom_session_id=x_custom_session_id,
        )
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
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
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
            custom_session_id=x_custom_session_id,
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
    player_filter = _custom_matches_player_filter(summoner_name)
    result = await session.execute(
        select(Match)
        .where(Match.status == MatchStatus.COMPLETED.value, player_filter)
        .order_by(Match.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    matches = result.scalars().all()

    # Usar cast para text + LIKE porque JSON.contains não funciona com texto no PostgreSQL
    count_result = await session.execute(
        select(func.count()).select_from(Match).where(
            Match.status == MatchStatus.COMPLETED.value,
            player_filter,
        )
    )
    total = count_result.scalar() or 0

    return {
        "success": True,
        "matches": [
            _serialize_custom_match(service._to_response(match))
            for match in matches
        ],
        "total": total,
        "pagination": {
            "offset": offset,
            "limit": limit,
            "total": total,
        },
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
            Match.status == MatchStatus.COMPLETED.value,
            _custom_matches_player_filter(summoner_name),
        )
    )
    total = count_result.scalar() or 0
    return {
        "success": True,
        "count": total,
    }


def _custom_matches_player_filter(summoner_name: str):
    return or_(
        cast(Match.team1_players_json, String).ilike(f"%{summoner_name}%"),
        cast(Match.team2_players_json, String).ilike(f"%{summoner_name}%"),
    )


def _serialize_custom_match(match: MatchResponse) -> dict[str, Any]:
    payload = match.model_dump(by_alias=True)
    payload["matchId"] = match.id
    payload["createdAt"] = match.created_at
    payload["completedAt"] = match.completed_at
    payload["winnerTeam"] = (
        "team1" if match.winner_team == 1 else "team2" if match.winner_team == 2 else None
    )
    payload["gameMode"] = match.game_mode
    payload["lpChanges"] = match.lp_changes
    payload["mmrChanges"] = match.mmr_changes
    payload["participantsData"] = match.participants_data
    payload["pickBanData"] = match.pick_ban_data
    return payload


class ConfirmFinalDraftRequest(BaseModel):
    """Request para confirmação final do draft."""
    playerId: str = Field(..., alias="playerId")
    
    model_config = {"populate_by_name": True}


@router.post("/{match_id}/confirm-final-draft")
async def confirm_final_draft(
    match_id: int,
    payload: ConfirmFinalDraftRequest,
    response: Response,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    confirmation_service: DraftConfirmationService = Depends(get_draft_confirmation_service),
    idempotency_service: IdempotencyService = Depends(get_idempotency_service),
):
    """
    Confirma o draft final para um jogador.
    
    Quando todos os 10 jogadores confirmarem, a partida transiciona para IN_PROGRESS.
    """
    # #region agent log
    try:
        import json, time as _time
        with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as _f:
            _f.write(json.dumps({
                "sessionId": "debug-session",
                "runId": "pre-fix",
                "hypothesisId": "H1",
                "location": "match_router.confirm_final_draft:503",
                "message": "confirm_final_draft called",
                "data": {
                    "matchId": match_id,
                    "playerId": payload.playerId,
                    "hasIdempotencyKey": bool(idempotency_key),
                },
                "timestamp": int(_time.time() * 1000),
            }) + "\n")
    except Exception:
        pass
    # #endregion agent log

    # Fluxo sem Idempotency-Key (compatibilidade)
    if not idempotency_key:
        logger.warning(
            "[Idempotency] confirm-final-draft sem Idempotency-Key. match_id=%s player=%s",
            match_id,
            payload.playerId,
        )
        try:
            result = await confirmation_service.confirm(
                match_id,
                payload.playerId,
                custom_session_id=x_custom_session_id,
            )
        except MatchNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except InvalidMatchStatusError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

        response_body = {
            "success": True,
            "confirmations": result.confirmations,
            "confirmedCount": result.confirmed_count,
            "totalPlayers": result.total_players,
            "allConfirmed": result.all_confirmed,
            "confirmationData": result.confirmation_data,
            "gameData": result.game_data,
            "message": (
                "Todos confirmaram! Iniciando partida..."
                if result.all_confirmed
                else (
                    "Confirmado! Aguardando outros jogadores..."
                )
            ),
        }
        return response_body

    # Fluxo com Idempotency-Key (preferencial)
    try:
        idempotency_result = await idempotency_service.begin(
            scope="draft.confirm",
            key=idempotency_key,
            payload={
                "action": "draft.confirm",
                "match_id": match_id,
                "player_id": payload.playerId,
            },
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if idempotency_result.is_replay and idempotency_result.response_body is not None:
        logger.info(
            "[Idempotency] replay draft.confirm key=%s match_id=%s player=%s",
            idempotency_key,
            match_id,
            payload.playerId,
        )
        # #region agent log
        try:
            import json, time as _time
            with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as _f:
                _f.write(json.dumps({
                    "sessionId": "debug-session",
                    "runId": "pre-fix",
                    "hypothesisId": "H2",
                    "location": "match_router.confirm_final_draft:520",
                    "message": "idempotency replay",
                    "data": {
                        "matchId": match_id,
                        "playerId": payload.playerId,
                    },
                    "timestamp": int(_time.time() * 1000),
                }) + "\n")
        except Exception:
            pass
        # #endregion agent log
        if idempotency_result.response_status is not None:
            response.status_code = idempotency_result.response_status
        return idempotency_result.response_body

    try:
        result = await confirmation_service.confirm(
            match_id,
            payload.playerId,
            custom_session_id=x_custom_session_id,
        )
    except MatchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except InvalidMatchStatusError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    response_body = {
        "success": True,
        "confirmations": result.confirmations,
        "confirmedCount": result.confirmed_count,
        "totalPlayers": result.total_players,
        "allConfirmed": result.all_confirmed,
        "confirmationData": result.confirmation_data,
        "gameData": result.game_data,
        "message": (
            "Todos confirmaram! Iniciando partida..."
            if result.all_confirmed
            else "Confirmado! Aguardando outros jogadores..."
        ),
    }
    # #region agent log
    try:
        import json, time as _time
        with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as _f:
            _f.write(json.dumps({
                "sessionId": "debug-session",
                "runId": "pre-fix",
                "hypothesisId": "H3",
                "location": "match_router.confirm_final_draft:536",
                "message": "confirm_final_draft result",
                "data": {
                    "matchId": match_id,
                    "playerId": payload.playerId,
                    "confirmedCount": result.confirmed_count,
                    "totalPlayers": result.total_players,
                    "allConfirmed": result.all_confirmed,
                },
                "timestamp": int(_time.time() * 1000),
            }) + "\n")
    except Exception:
        pass
    # #endregion agent log

    await idempotency_service.complete(
        idempotency_result.request,
        status_code=status.HTTP_200_OK,
        response_body=response_body,
    )
    
    logger.info(
        "[Idempotency] completed draft.confirm key=%s match_id=%s player=%s confirmed=%d/%d",
        idempotency_key,
        match_id,
        payload.playerId,
        result.confirmed_count,
        result.total_players,
    )
    
    return response_body


@router.get("/{match_id}/confirmation-status")
async def get_confirmation_status(
    match_id: int,
    confirmation_service: DraftConfirmationService = Depends(get_draft_confirmation_service),
):
    """
    Retorna status atual de confirmação do draft.
    
    Retorna lista de jogadores que confirmaram e se todos já confirmaram.
    """
    try:
        result = await confirmation_service.get_status(match_id)
    except MatchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return {
        "confirmations": result.confirmations,
        "confirmedCount": result.confirmed_count,
        "totalPlayers": result.total_players,
        "allConfirmed": result.all_confirmed,
        "confirmationData": result.confirmation_data,
        "gameData": result.game_data,
    }


@router.get("/{match_id}/draft-session")
async def get_draft_session(match_id: int):
    """
    Retorna uma foto completa da sessão de draft para sincronização do frontend.
    
    Compatível com o fluxo Angular atual, que espera:
    - actions/phases
    - currentAction/currentIndex
    - timeRemaining/timerSeconds
    - teams/players com picks/bans
    """
    # #region agent log
    try:
        import json, time as _time
        with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as _f:
            _f.write(json.dumps({
                "sessionId": "debug-session",
                "runId": "pre-fix",
                "hypothesisId": "DS1",
                "location": "match_router.get_draft_session:640",
                "message": "get_draft_session called",
                "data": {"matchId": match_id},
                "timestamp": int(_time.time() * 1000),
            }) + "\n")
    except Exception:
        pass
    # #endregion agent log

    async with AsyncSessionLocal() as session:
        persistence_service = DraftPersistenceService(session)
        pick_ban_data = await persistence_service.get_pick_ban_data(match_id)

        if not pick_ban_data:
            return {"exists": False}

        # Garantir consistência de phases/actions (similar ao event_bridge)
        if "phases" not in pick_ban_data or not pick_ban_data.get("phases"):
            if "actions" in pick_ban_data and pick_ban_data["actions"]:
                pick_ban_data["phases"] = list(pick_ban_data["actions"])
            else:
                pick_ban_data["phases"] = []

        if "actions" not in pick_ban_data or not pick_ban_data.get("actions"):
            if "phases" in pick_ban_data and pick_ban_data["phases"]:
                pick_ban_data["actions"] = list(pick_ban_data["phases"])
            else:
                pick_ban_data["actions"] = []

    def _sync_current_action_fields(action_index: int | None) -> None:
        if action_index is None:
            return
        actions = pick_ban_data.get("actions") or pick_ban_data.get("phases") or []
        current_action = next((a for a in actions if a.get("index") == action_index), None)
        if current_action:
            pick_ban_data["currentPlayer"] = current_action.get("byPlayer")
            pick_ban_data["currentActionType"] = current_action.get("type")
            pick_ban_data["currentPhase"] = current_action.get("phase")
            team_value = current_action.get("team")
            if team_value == 1:
                pick_ban_data["currentTeam"] = "blue"
            elif team_value == 2:
                pick_ban_data["currentTeam"] = "red"
        elif action_index >= len(actions):
            pick_ban_data["currentPlayer"] = None

    # Enriquecer com estado volátil do draft (timer, ação atual)
    draft_state = await state_manager.get_draft_state(match_id)
    if draft_state:
        pick_ban_data["timeRemaining"] = draft_state.timer_remaining
        pick_ban_data["timerSeconds"] = draft_state.timer_seconds
        pick_ban_data["currentAction"] = draft_state.current_action_index
        pick_ban_data["currentIndex"] = draft_state.current_action_index
        _sync_current_action_fields(draft_state.current_action_index)

    # #region agent log
    try:
        import json, time as _time
        with open(r"d:\lol-fazenda-inhouse\.cursor\debug.log", "a", encoding="utf-8") as _f:
            _f.write(json.dumps({
                "sessionId": "debug-session",
                "runId": "pre-fix",
                "hypothesisId": "DS2",
                "location": "match_router.get_draft_session:678",
                "message": "get_draft_session returning",
                "data": {
                    "matchId": match_id,
                    "hasDraftState": draft_state is not None,
                    "currentAction": pick_ban_data.get("currentAction"),
                    "phasesCount": len(pick_ban_data.get("phases", [])),
                },
                "timestamp": int(_time.time() * 1000),
            }) + "\n")
    except Exception:
        pass
    # #endregion agent log

    return pick_ban_data
