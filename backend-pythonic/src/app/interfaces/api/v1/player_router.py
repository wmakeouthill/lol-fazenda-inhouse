"""
Player Router

Endpoints para gerenciamento de jogadores.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query

from app.application.services.player_service import PlayerService
from app.domain.schemas.player_schema import (
    PlayerCreate,
    PlayerResponse,
    PlayerStats,
    PlayerUpdate,
)
from app.interfaces.api.v1.dependencies.services import get_player_service

router = APIRouter()


@router.get("/", response_model=list[PlayerResponse])
async def list_players(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    search: Optional[str] = None,
    active_only: bool = True,
    service: PlayerService = Depends(get_player_service),
):
    """Lista todos os jogadores com paginação."""
    skip = (page - 1) * page_size
    if search:
        return await service.search(search, limit=page_size)
    return await service.get_all(skip=skip, limit=page_size, active_only=active_only)


@router.get("/{summoner_name}", response_model=PlayerResponse)
async def get_player(
    summoner_name: str,
    service: PlayerService = Depends(get_player_service),
):
    """Busca um jogador pelo nome de invocador."""
    return await service.get_by_summoner_name(summoner_name)


@router.post("/", response_model=PlayerResponse, status_code=201)
async def create_player(
    player_data: PlayerCreate,
    service: PlayerService = Depends(get_player_service),
):
    """Cria um novo jogador."""
    return await service.create(player_data)


@router.put("/{summoner_name}", response_model=PlayerResponse)
async def update_player(
    summoner_name: str,
    player_data: PlayerUpdate,
    service: PlayerService = Depends(get_player_service),
):
    """Atualiza os dados de um jogador."""
    return await service.update(summoner_name, player_data)


@router.delete("/{summoner_name}")
async def delete_player(
    summoner_name: str,
    service: PlayerService = Depends(get_player_service),
):
    """Remove um jogador (soft delete)."""
    await service.soft_delete(summoner_name)
    return {"success": True}


@router.get("/{summoner_name}/stats", response_model=PlayerStats)
async def get_player_stats(
    summoner_name: str,
    service: PlayerService = Depends(get_player_service),
):
    """Retorna estatísticas detalhadas do jogador."""
    return await service.get_stats(summoner_name)


@router.post("/{summoner_name}/reset-stats")
async def reset_player_stats(
    summoner_name: str,
    service: PlayerService = Depends(get_player_service),
):
    """Reseta as estatísticas do jogador (admin only)."""
    return await service.reset_stats(summoner_name)


@router.get("/rankings/top")
async def get_top_players(
    limit: int = Query(10, ge=1, le=100),
    sort_by: str = Query("wins", pattern="^(wins|win_rate|kda|matches)$"),
    service: PlayerService = Depends(get_player_service),
):
    """Retorna ranking dos melhores jogadores."""
    return await service.get_rankings(sort_by=sort_by, limit=limit)


@router.post("/player/refresh-by-display-name")
async def refresh_player_by_display_name(
    payload: dict,
    service: PlayerService = Depends(get_player_service),
):
    """Compatibilidade: atualiza dados do jogador por Riot ID (gameName#tagLine)."""
    display_name = payload.get("displayName") or payload.get("display_name")
    if not display_name:
        return {
            "success": False,
            "message": "displayName é obrigatório",
        }

    try:
        player = await service.get_by_summoner_name(display_name)
    except Exception:
        return {
            "success": False,
            "message": "Jogador não encontrado",
        }

    return {
        "success": True,
        "data": player,
        "message": "Dados do jogador retornados",
    }
