"""
Draft Router

Endpoints para gerenciamento do draft de campeões.
"""

from typing import Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.application.services.draft_service import DraftService
from app.application.services.idempotency_service import IdempotencyService
from app.domain.enums.draft_action_type import DraftActionType, TeamSide
from app.domain.exceptions import PlayerNotInMatchError
from app.domain.schemas.draft_schema import (
    DraftAction,
    DraftPlayerState,
    DraftState,
    DraftTeamState,
)
from app.infrastructure.external.champion_service import ChampionService
from app.interfaces.api.v1.dependencies.services import (
    get_draft_service,
    get_idempotency_service,
)
from app.infrastructure.external.champion_service import get_champion_service
import logging

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/{match_id}", response_model=DraftState)
async def get_draft_state(
    match_id: int,
    service: DraftService = Depends(get_draft_service),
):
    """Retorna o estado atual do draft de uma partida."""
    state = await service.get_draft_state(match_id)
    if not state:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft não encontrado")

    team1_players = [
        DraftPlayerState(
            summoner_name=p["summoner_name"],
            team=TeamSide.BLUE,
            position=index + 1,
            champion_id=p.get("champion_id"),
            champion_name=p.get("champion_name"),
            has_picked=p.get("has_picked", False),
            is_current_turn=False,
        )
        for index, p in enumerate(state.blue_picks)
    ]

    team2_players = [
        DraftPlayerState(
            summoner_name=p["summoner_name"],
            team=TeamSide.RED,
            position=index + 1,
            champion_id=p.get("champion_id"),
            champion_name=p.get("champion_name"),
            has_picked=p.get("has_picked", False),
            is_current_turn=False,
        )
        for index, p in enumerate(state.red_picks)
    ]

    blue_pick_ids = [
        int(p["champion_id"]) for p in state.blue_picks
        if p.get("champion_id") is not None
    ]
    red_pick_ids = [
        int(p["champion_id"]) for p in state.red_picks
        if p.get("champion_id") is not None
    ]

    return DraftState(
        match_id=state.match_id,
        phase=state.phase,
        current_team=state.current_team,
        current_action=state.current_action_index,
        timer_seconds=state.timer_seconds,
        team1=DraftTeamState(
            team=TeamSide.BLUE,
            bans=state.blue_bans,
            picks=blue_pick_ids,
            players=team1_players,
        ),
        team2=DraftTeamState(
            team=TeamSide.RED,
            bans=state.red_bans,
            picks=red_pick_ids,
            players=team2_players,
        ),
        unavailable_champions=state.unavailable_champions,
        action_history=[],
        is_complete=state.is_complete,
        started_at=None,
        completed_at=None,
    )


@router.post("/{match_id}/pick")
async def pick_champion(
    match_id: int,
    action: DraftAction,
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    service: DraftService = Depends(get_draft_service),
):
    """Seleciona um campeão no draft."""
    if action.match_id != match_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="match_id divergente")
    if action.action_type != DraftActionType.PICK:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="action_type inválido")
    return await service.process_pick(
        match_id=match_id,
        summoner_name=action.summoner_name,
        champion_id=action.champion_id,
        champion_name=action.champion_name,
        custom_session_id=x_custom_session_id,
    )


@router.post("/{match_id}/ban")
async def ban_champion(
    match_id: int,
    action: DraftAction,
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    service: DraftService = Depends(get_draft_service),
):
    """Bane um campeão no draft."""
    if action.match_id != match_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="match_id divergente")
    if action.action_type != DraftActionType.BAN:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="action_type inválido")
    return await service.process_ban(
        match_id=match_id,
        summoner_name=action.summoner_name,
        champion_id=action.champion_id,
        champion_name=action.champion_name,
        custom_session_id=x_custom_session_id,
    )


@router.post("/{match_id}/confirm-lane")
async def confirm_lane(match_id: int, summoner_name: str, lane: str):
    """Confirma a lane do jogador no draft."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Confirmação de lane ainda não implementada",
    )


@router.post("/{match_id}/swap-request")
async def request_swap(match_id: int, from_player: str, to_player: str):
    """Solicita troca de campeão com outro jogador."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Troca de campeão ainda não implementada",
    )


@router.post("/{match_id}/swap-accept")
async def accept_swap(match_id: int, swap_id: str):
    """Aceita uma solicitação de troca."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Aceite de troca ainda não implementado",
    )


@router.post("/{match_id}/randomize")
async def randomize_pick(
    match_id: int,
    summoner_name: str,
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    service: DraftService = Depends(get_draft_service),
):
    """Sorteia um campeão aleatório para quem está na vez."""
    try:
        return await service.randomize(match_id, summoner_name, x_custom_session_id)
    except PlayerNotInMatchError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc


@router.get("/{match_id}/available-champions")
async def get_available_champions(
    match_id: int,
    service: DraftService = Depends(get_draft_service),
    champion_service: ChampionService = Depends(get_champion_service),
):
    """Retorna campeões disponíveis para pick/ban."""
    available = await service.get_available_champions(match_id)
    if available:
        return available

    champions = await champion_service.get_all()
    return [
        {
            "id": c.id,
            "key": c.key,
            "name": c.name,
            "title": c.title,
            "tags": c.tags,
            "image_url": c.image_url,
            "splash_url": c.splash_url,
        }
        for c in champions
    ]


@router.get("/{match_id}/timer")
async def get_draft_timer(
    match_id: int,
    service: DraftService = Depends(get_draft_service),
):
    """Retorna o tempo restante da ação atual do draft."""
    return {"match_id": match_id, "timer_seconds": await service.get_timer(match_id)}


class ChangePickRequest(BaseModel):
    """Request para edição de pick no modal de confirmação."""
    playerId: str = Field(..., alias="playerId")
    championId: int = Field(..., alias="championId", ge=1)
    confirmed: Optional[bool] = Field(True, description="Se a edição foi confirmada")
    
    model_config = {"populate_by_name": True}


@router.post("/{match_id}/changePick")
async def change_pick(
    match_id: int,
    payload: ChangePickRequest,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key", max_length=100),
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    service: DraftService = Depends(get_draft_service),
    idempotency_service: IdempotencyService = Depends(get_idempotency_service),
):
    """
    Edita um pick já realizado no modal de confirmação.
    
    Atualiza a ação do draft e recalcula dados (picks/bans, unavailable champions).
    """
    from app.application.services.idempotency_service import IdempotencyConflictError
    
    try:
        idempotency_result = await idempotency_service.begin(
            scope="draft.changePick",
            key=idempotency_key,
            payload={
                "action": "draft.changePick",
                "match_id": match_id,
                "player_id": payload.playerId,
                "champion_id": payload.championId,
            },
        )
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    if idempotency_result.is_replay and idempotency_result.response_body is not None:
        logger.info(
            "[Idempotency] replay draft.changePick key=%s match_id=%s player=%s champion_id=%s",
            idempotency_key,
            match_id,
            payload.playerId,
            payload.championId,
        )
        if idempotency_result.response_status is not None:
            response.status_code = idempotency_result.response_status
        return idempotency_result.response_body

    try:
        result = await service.change_pick(
            match_id=match_id,
            summoner_name=payload.playerId,
            champion_id=payload.championId,
            custom_session_id=x_custom_session_id,
        )
    except PlayerNotInMatchError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except Exception as exc:
        logger.error(
            f"[DraftChangePick] Erro ao editar pick: match_id={match_id} "
            f"player={payload.playerId} champion_id={payload.championId} error={exc}",
            exc_info=True
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Erro ao editar pick: {str(exc)}"
        ) from exc

    response_body = result

    await idempotency_service.complete(
        idempotency_result.request,
        status_code=status.HTTP_200_OK,
        response_body=response_body,
    )

    logger.info(
        "[Idempotency] completed draft.changePick key=%s match_id=%s player=%s champion_id=%s",
        idempotency_key,
        match_id,
        payload.playerId,
        payload.championId,
    )

    return response_body
