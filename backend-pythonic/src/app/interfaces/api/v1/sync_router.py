"""
Sync Router

Endpoints para sincronização de estado entre frontend e backend.
Compatibilidade com Spring Backend.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.names import clean_name
from app.interfaces.api.v1.dependencies.admin import require_admin
from app.application.services.active_match_payload_builder import (
    build_active_match_payload,
)
from app.application.services.session_ownership_service import (
    is_custom_session_owner,
)
from app.domain.entities.queue_player import QueuePlayer
from app.infrastructure.database.session import get_session
from app.interfaces.api.v1.dependencies.services import get_match_service
from app.interfaces.grpc.event_emitter import grpc_event_emitter
from app.application.services.match_service import MatchService

router = APIRouter(prefix="/sync")

ACK_TYPE_TO_EVENT = {
    "match_found_acknowledged": "match.found",
    "draft_acknowledged": "draft.draft_started",
    "game_acknowledged": "game.started",
}


class CriticalEventAckRequest(BaseModel):
    type: Optional[str] = None
    eventType: Optional[str] = None
    matchId: int
    playerName: Optional[str] = None
    summonerName: Optional[str] = None
    customSessionId: Optional[str] = None


@router.get("/status")
async def get_sync_status(
    summonerName: str = Query(..., description="Nome do invocador"),
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    session: AsyncSession = Depends(get_session),
    match_service: MatchService = Depends(get_match_service),
) -> dict:
    """
    Retorna status de sincronização do jogador.
    
    Verifica se o jogador está na fila, em draft, ou em jogo.
    """
    try:
        status = "none"
        custom_session_id = str(x_custom_session_id or "").strip()
        if not custom_session_id:
            return {"status": status}
        
        summonerName = clean_name(summonerName)
        # Verifica se está em partida ativa (draft ou game)
        current_match = await match_service.get_current_match(summonerName)
        if current_match and is_custom_session_owner(
            current_match,
            summonerName,
            custom_session_id,
        ):
            raw_status = current_match.status
            if hasattr(raw_status, "value"):
                match_status = str(raw_status.value).upper()
            else:
                match_status = str(raw_status).upper()
            if "." in match_status:
                match_status = match_status.split(".")[-1]
            if match_status in ("DRAFT", "DRAFTING"):
                status = "in_draft"
            elif match_status in ("IN_PROGRESS", "GAME", "STARTED"):
                status = "in_game"
            elif match_status in ("MATCH_FOUND", "ACCEPTING", "ACCEPTED"):
                status = "match_found"
            else:
                # Qualquer partida ativa é relevante
                status = "in_match"
            match_payload = build_active_match_payload(current_match)
            response = {"status": status, "matchId": match_payload["matchId"]}
            response["match"] = match_payload
            return response
        
        # Verifica se está na fila
        result = await session.execute(
            select(QueuePlayer).where(
                func.lower(QueuePlayer.summoner_name) == func.lower(summonerName),
                QueuePlayer.custom_session_id == custom_session_id,
                QueuePlayer.active == True,
            )
        )
        queue_player = result.scalar_one_or_none()
        
        if queue_player:
            status = "in_queue"
        
        return {"status": status}
    except Exception as e:
        return {"status": "none", "error": str(e)}


@router.get("/check")
async def check_sync(
    identifier: Optional[str] = Query(None, description="Identificador do jogador"),
    summonerName: Optional[str] = Query(None, description="Nome do invocador"),
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    session: AsyncSession = Depends(get_session),
    match_service: MatchService = Depends(get_match_service),
) -> dict:
    """
    Endpoint de compatibilidade para verificar sincronização.
    
    Aceita tanto 'identifier' quanto 'summonerName' como parâmetro.
    """
    # Prefere summonerName, fallback para identifier
    name = summonerName if summonerName else identifier
    
    if not name:
        return {"status": "none", "error": "missing summoner identifier"}
    
    return await get_sync_status(
        summonerName=name,
        x_custom_session_id=x_custom_session_id,
        session=session,
        match_service=match_service,
    )


@router.post("/event", dependencies=[Depends(require_admin)])
async def receive_event(
    body: dict,
    session: AsyncSession = Depends(get_session),
) -> dict:
    """
    Recebe evento de sincronização.
    
    Usado para replicar eventos entre backends.
    """
    # Por enquanto, apenas retorna sucesso
    # Em produção, isso salvaria no EventInbox
    event_id = body.get("eventId", "")
    
    return {
        "success": True,
        "eventId": event_id,
    }


@router.post("/critical-event/ack")
async def acknowledge_critical_event(
    body: CriticalEventAckRequest,
) -> dict:
    """Confirma consumo de eventos criticos entregues via gRPC/Electron."""
    ack_type = body.eventType or body.type
    normalized_event_type = ACK_TYPE_TO_EVENT.get(ack_type or "")
    if not normalized_event_type:
        return {
            "success": False,
            "error": "unsupported ack type",
            "acknowledged": False,
        }

    custom_session_id = str(body.customSessionId or "").strip()
    if not custom_session_id:
        return {
            "success": False,
            "error": "missing customSessionId",
            "acknowledged": False,
        }

    acknowledged = await grpc_event_emitter.acknowledge_critical_event(
        custom_session_id=custom_session_id,
        event_type=normalized_event_type,
        match_id=body.matchId,
    )
    return {
        "success": True,
        "acknowledged": acknowledged,
        "eventType": normalized_event_type,
        "matchId": body.matchId,
    }
