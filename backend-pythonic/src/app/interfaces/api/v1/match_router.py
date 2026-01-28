"""
Match Router

Endpoints para gerenciamento de partidas.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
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
)
from app.infrastructure.database.session import get_session

router = APIRouter()
compat_router = APIRouter()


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
    acceptance_service: MatchAcceptanceService = Depends(get_match_acceptance_service),
):
    """Aceita partida encontrada (compatibilidade frontend)."""
    try:
        return await acceptance_service.accept(payload.match_id, payload.summoner_name)
    except MatchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PlayerNotInMatchError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except (AcceptanceExpiredError, AcceptanceAlreadyProcessedError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/decline")
async def decline_match(
    payload: MatchAcceptanceRequest,
    acceptance_service: MatchAcceptanceService = Depends(get_match_acceptance_service),
):
    """Recusa partida encontrada (compatibilidade frontend)."""
    try:
        return await acceptance_service.decline(payload.match_id, payload.summoner_name)
    except MatchNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PlayerNotInMatchError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except (AcceptanceExpiredError, AcceptanceAlreadyProcessedError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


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
