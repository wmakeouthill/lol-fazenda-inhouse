"""
History Router

Endpoints para histórico detalhado de partidas.
"""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.application.services.match_history_service import MatchHistoryFilter, MatchHistoryService
from app.domain.enums.match_status import MatchStatus
from app.domain.schemas.match_schema import MatchSummary
from app.interfaces.api.v1.dependencies.services import get_match_history_service

router = APIRouter()


class MatchHistoryPageResponse(BaseModel):
    """Resposta paginada de histórico de partidas."""

    items: list[MatchSummary]
    total: int
    page: int
    page_size: int
    total_pages: int
    has_next: bool
    has_previous: bool


def _parse_status(status_value: Optional[str]) -> Optional[MatchStatus]:
    if not status_value:
        return None
    try:
        return MatchStatus(status_value)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Status inválido",
        ) from exc


@router.get("/history", response_model=MatchHistoryPageResponse)
async def get_history(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    player_name: Optional[str] = None,
    status_filter: Optional[str] = Query(None, alias="status"),
    winner_team: Optional[int] = Query(None, ge=1, le=2),
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    game_mode: Optional[str] = None,
    min_duration: Optional[int] = Query(None, ge=0),
    max_duration: Optional[int] = Query(None, ge=0),
    service: MatchHistoryService = Depends(get_match_history_service),
):
    """Busca histórico de partidas com filtros."""
    filters = MatchHistoryFilter(
        player_name=player_name,
        status=_parse_status(status_filter),
        winner_team=winner_team,
        date_from=date_from,
        date_to=date_to,
        game_mode=game_mode,
        min_duration=min_duration,
        max_duration=max_duration,
    )
    page_data = await service.get_history(page=page, page_size=page_size, filters=filters)
    return {
        "items": page_data.items,
        "total": page_data.total,
        "page": page_data.page,
        "page_size": page_data.page_size,
        "total_pages": page_data.total_pages,
        "has_next": page_data.has_next,
        "has_previous": page_data.has_previous,
    }


@router.get("/history/player/{summoner_name}", response_model=MatchHistoryPageResponse)
async def get_player_history(
    summoner_name: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    only_completed: bool = True,
    service: MatchHistoryService = Depends(get_match_history_service),
):
    """Busca histórico de partidas de um jogador."""
    page_data = await service.get_player_history(
        summoner_name,
        page=page,
        page_size=page_size,
        only_completed=only_completed,
    )
    return {
        "items": page_data.items,
        "total": page_data.total,
        "page": page_data.page,
        "page_size": page_data.page_size,
        "total_pages": page_data.total_pages,
        "has_next": page_data.has_next,
        "has_previous": page_data.has_previous,
    }


@router.get("/history/recent", response_model=list[MatchSummary])
async def get_recent_matches(
    limit: int = Query(10, ge=1, le=100),
    hours: int = Query(24, ge=1, le=168),
    service: MatchHistoryService = Depends(get_match_history_service),
):
    """Retorna partidas recentes finalizadas."""
    return list(await service.get_recent_matches(limit=limit, hours=hours))
