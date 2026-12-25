"""
Riot Router

Endpoints para integração com a API da Riot Games.
"""

from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status

from app.infrastructure.external.riot_api_service import Region, RiotApiService, get_riot_api_service
from app.interfaces.admin_access import AccessDenied, session_player
from app.interfaces.api.v1.dependencies.names import summoner_name_header


async def _require_app_session(
    session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    claimed_name: Optional[str] = Depends(summoner_name_header),
) -> None:
    """Daqui sai a chave da Riot do servidor: só para quem está com o app aberto (E309)."""
    try:
        session_player(session_id, claimed_name)
    except AccessDenied as denied:
        raise HTTPException(status_code=denied.status, detail=denied.message) from denied


# /api: o que a tela e o proxy alcançam (E216); a sessão vale para toda rota, inclusive as novas
router = APIRouter(prefix="/api/riot", dependencies=[Depends(_require_app_session)])


def _parse_region(region: str) -> Region:
    try:
        return Region(region.lower())
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Região inválida",
        ) from exc


@router.get("/summoner/puuid/{puuid}")
async def get_summoner_by_puuid(
    puuid: str,
    region: str = "br1",
    service: RiotApiService = Depends(get_riot_api_service),
):
    """Busca dados de um invocador pelo PUUID."""
    summoner = await service.get_summoner_by_puuid(puuid, _parse_region(region))
    if not summoner:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Summoner não encontrado")
    return summoner.__dict__


@router.get("/account/{game_name}/{tag_line}")
async def get_account_by_riot_id(
    game_name: str,
    tag_line: str,
    service: RiotApiService = Depends(get_riot_api_service),
):
    """Busca conta pelo Riot ID (gameName#tagLine)."""
    account = await service.get_account_by_riot_id(game_name, tag_line)
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conta não encontrada")
    return account.__dict__


@router.get("/ranked/{puuid}")
async def get_ranked_stats(
    puuid: str,
    region: str = "br1",
    service: RiotApiService = Depends(get_riot_api_service),
):
    """Busca estatísticas ranqueadas do jogador."""
    ranked = await service.get_ranked_info(puuid, _parse_region(region))
    return [r.__dict__ for r in ranked]


@router.get("/mastery/{summoner_id}")
async def get_champion_masteries(
    summoner_id: str,
    region: str = "br1",
    top: int = 10,
):
    """Busca maestria de campeões do invocador."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Maestrias ainda não implementadas",
    )


@router.get("/match-history/{puuid}")
async def get_match_history(
    puuid: str,
    region: str = "americas",
    count: int = 10,
    service: RiotApiService = Depends(get_riot_api_service),
):
    """Busca histórico de partidas recentes."""
    return await service.get_match_history(puuid, count=count)


@router.get("/match/{match_id}")
async def get_match_details(
    match_id: str,
    region: str = "americas",
    service: RiotApiService = Depends(get_riot_api_service),
):
    """Busca detalhes de uma partida específica."""
    match = await service.get_match_details(match_id)
    if not match:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Partida não encontrada")
    return match


@router.get("/status")
async def get_api_status():
    """Verifica status da conexão com a API da Riot."""
    return {"status": "unknown"}


@router.get("/rate-limits")
async def get_rate_limits():
    """Retorna informações sobre rate limits da API."""
    return {"limits": [{"requests": n, "window_seconds": s} for n, s in RiotApiService.RATE_LIMITS]}
