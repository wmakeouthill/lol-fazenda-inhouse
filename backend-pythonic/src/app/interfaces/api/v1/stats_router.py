"""
Stats Router

Endpoints para estatísticas gerais.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.application.services.match_history_service import MatchHistoryService
from app.interfaces.api.v1.dependencies.services import get_match_history_service

router = APIRouter()


@router.get("/stats")
async def get_match_stats(
    summoner_name: Optional[str] = None,
    days: int = Query(30, ge=1, le=365),
    service: MatchHistoryService = Depends(get_match_history_service),
):
    """Retorna estatísticas gerais de partidas."""
    return await service.get_stats(summoner_name=summoner_name, days=days)
