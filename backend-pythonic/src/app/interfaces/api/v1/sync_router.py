"""
Sync Router

Endpoints para sincronização de estado entre frontend e backend.
Compatibilidade com Spring Backend.
"""

from typing import Optional
import json

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.queue_player import QueuePlayer
from app.infrastructure.database.session import get_session
from app.interfaces.api.v1.dependencies.services import get_match_service
from app.application.services.match_service import MatchService

router = APIRouter(prefix="/sync")


@router.get("/status")
async def get_sync_status(
    summonerName: str = Query(..., description="Nome do invocador"),
    session: AsyncSession = Depends(get_session),
    match_service: MatchService = Depends(get_match_service),
) -> dict:
    """
    Retorna status de sincronização do jogador.
    
    Verifica se o jogador está na fila, em draft, ou em jogo.
    """
    try:
        status = "none"
        
        # Verifica se está em partida ativa (draft ou game)
        current_match = await match_service.get_current_match(summonerName)
        if current_match:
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
            response = {"status": status, "matchId": current_match.id}

            match_payload = current_match.model_dump(by_alias=True)
            pick_ban_data = current_match.pick_ban_data or {}
            if isinstance(pick_ban_data, dict):
                match_payload.update(pick_ban_data)

            match_payload.setdefault("matchId", match_payload.get("id"))

            team1_value = match_payload.get("team1_players")
            team2_value = match_payload.get("team2_players")

            if isinstance(team1_value, str):
                try:
                    team1_value = json.loads(team1_value)
                except Exception:
                    team1_value = match_payload.get("team1_players")

            if isinstance(team2_value, str):
                try:
                    team2_value = json.loads(team2_value)
                except Exception:
                    team2_value = match_payload.get("team2_players")

            match_payload.setdefault("team1", team1_value)
            match_payload.setdefault("team2", team2_value)

            status_value = match_payload.get("status")
            if status_value is not None and hasattr(status_value, "value"):
                match_payload["status"] = status_value.value

            response["match"] = match_payload
            return response
        
        # Verifica se está na fila
        result = await session.execute(
            select(QueuePlayer).where(
                func.lower(QueuePlayer.summoner_name) == func.lower(summonerName),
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
        session=session,
        match_service=match_service,
    )


@router.post("/event")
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
