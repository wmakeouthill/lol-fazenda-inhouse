"""
Sync Router

Endpoints para sincronização de estado entre frontend e backend.
Compatibilidade com Spring Backend.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities.queue_player import QueuePlayer
from app.infrastructure.database.session import get_session

router = APIRouter(prefix="/sync")


@router.get("/status")
async def get_sync_status(
    summonerName: str = Query(..., description="Nome do invocador"),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """
    Retorna status de sincronização do jogador.
    
    Verifica se o jogador está na fila, em draft, ou em jogo.
    """
    try:
        status = "none"
        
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
        
        # TODO: Verificar se está em draft ou em jogo
        # Isso requer acesso ao DraftService e MatchService
        
        return {"status": status}
    except Exception as e:
        return {"status": "none", "error": str(e)}


@router.get("/check")
async def check_sync(
    identifier: Optional[str] = Query(None, description="Identificador do jogador"),
    summonerName: Optional[str] = Query(None, description="Nome do invocador"),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """
    Endpoint de compatibilidade para verificar sincronização.
    
    Aceita tanto 'identifier' quanto 'summonerName' como parâmetro.
    """
    # Prefere summonerName, fallback para identifier
    name = summonerName if summonerName else identifier
    
    if not name:
        return {"status": "none", "error": "missing summoner identifier"}
    
    return await get_sync_status(summonerName=name, session=session)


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
