"""
Champion Router

Endpoints para informações de campeões.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.interfaces.api.v1.dependencies.admin import require_admin
from app.infrastructure.external.champion_service import ChampionService, get_champion_service

NOT_FOUND_MESSAGE = "Campeão não encontrado"

router = APIRouter()


@router.get("/")
async def list_champions(
    search: Optional[str] = None,
    role: Optional[str] = None,
    service: ChampionService = Depends(get_champion_service),
):
    """Lista todos os campeões disponíveis."""
    if search:
        champions = await service.search(search)
    elif role:
        champions = await service.get_by_role(role)
    else:
        champions = await service.get_all()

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


@router.get("/popular")
async def get_popular_champions(limit: int = Query(10, ge=1, le=50)):
    """Retorna campeões mais jogados no sistema."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Popularidade de campeões ainda não implementada",
    )


@router.get("/{champion_id}")
async def get_champion(
    champion_id: int,
    service: ChampionService = Depends(get_champion_service),
):
    """Busca um campeão pelo ID."""
    champion = await service.get_by_id(champion_id)
    if not champion:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_MESSAGE)
    return {
        "id": champion.id,
        "key": champion.key,
        "name": champion.name,
        "title": champion.title,
        "tags": champion.tags,
        "image_url": champion.image_url,
        "splash_url": champion.splash_url,
    }


@router.get("/name/{champion_name}")
async def get_champion_by_name(
    champion_name: str,
    service: ChampionService = Depends(get_champion_service),
):
    """Busca um campeão pelo nome."""
    champion = await service.get_by_name(champion_name)
    if not champion:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_MESSAGE)
    return {
        "id": champion.id,
        "key": champion.key,
        "name": champion.name,
        "title": champion.title,
        "tags": champion.tags,
        "image_url": champion.image_url,
        "splash_url": champion.splash_url,
    }


@router.get("/{champion_id}/icon")
async def get_champion_icon(
    champion_id: int,
    service: ChampionService = Depends(get_champion_service),
):
    """Retorna URL do ícone do campeão."""
    champion = await service.get_by_id(champion_id)
    if not champion:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_MESSAGE)
    return {"champion_id": champion.id, "image_url": champion.image_url}


@router.post("/sync", dependencies=[Depends(require_admin)])
async def sync_champions_from_riot(
    service: ChampionService = Depends(get_champion_service),
):
    """Sincroniza lista de campeões da API da Riot."""
    count = await service.refresh_champions()
    return {"success": True, "count": count}


@router.get("/stats/{champion_id}")
async def get_champion_stats_in_matches(
    champion_id: int,
    period_days: int = Query(30, ge=1, le=365),
):
    """Retorna estatísticas do campeão nas partidas do sistema."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Estatísticas locais de campeão ainda não implementadas",
    )
