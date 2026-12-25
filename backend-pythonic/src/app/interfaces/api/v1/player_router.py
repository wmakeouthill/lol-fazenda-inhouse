"""
Player Router

Endpoints para gerenciamento de jogadores.
"""

import logging
from contextlib import suppress
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from app.interfaces.api.v1.dependencies.admin import require_admin
from app.domain.exceptions import PlayerNotFoundError
from app.domain.names import normalize_identity
from app.interfaces.admin_access import AccessDenied, session_player
from app.interfaces.api.v1.dependencies.names import summoner_name_header
from app.application.services.player_service import PlayerService
from app.application.services.player_stats_service import merged_champion_cards
from app.infrastructure.external.riot_api_service import get_riot_api_service
from app.domain.schemas.player_schema import (
    PlayerCreate,
    PlayerResponse,
    PlayerStatsResponse,
    PlayerUpdate,
)
from app.infrastructure.external.champion_service import ChampionService, get_champion_service
from app.infrastructure.external.lcu_service import LcuService, get_lcu_service
from app.interfaces.api.v1.dependencies.services import get_player_repository, get_player_service
from app.infrastructure.repositories import SQLAlchemyPlayerRepository

logger = logging.getLogger(__name__)

_TIER_BASE = {
    "IRON": 800, "BRONZE": 1000, "SILVER": 1200, "GOLD": 1400,
    "PLATINUM": 1700, "EMERALD": 2000, "DIAMOND": 2300,
    "MASTER": 2600, "GRANDMASTER": 2900, "CHALLENGER": 3200,
}
_RANK_BONUS = {"IV": 0, "III": 50, "II": 100, "I": 150}


def _calculate_mmr(tier: str, rank: str, lp: int) -> int:
    base = _TIER_BASE.get(tier.upper(), 1200)
    bonus = _RANK_BONUS.get(rank.upper(), 0)
    return round(base + bonus + lp * 0.8)


def _read_mmr(tier: Optional[str], rank: Optional[str], lp: Optional[int]) -> Optional[int]:
    """MMR de um elo lido de verdade; sem leitura ou sem elo é "não sei" (E212)."""
    if str(tier or "").upper() not in _TIER_BASE:
        return None
    return _calculate_mmr(tier, rank or "", lp or 0)

from pydantic import BaseModel  # noqa: E402 — import local para evitar circular


class PlayerLoginData(BaseModel):
    """Payload enviado pelo Electron após login no LCU."""
    summoner_name: str
    puuid: Optional[str] = None
    summoner_id: Optional[str] = None
    profile_icon_id: Optional[int] = None
    summoner_level: Optional[int] = None
    # Ranked solo queue
    tier: Optional[str] = None       # "GOLD", "DIAMOND", etc.
    division: Optional[str] = None   # "I", "II", "III", "IV"
    lp: Optional[int] = None         # leaguePoints
    region: str = "br1"


router = APIRouter()


@router.post("/player/save-on-login")
async def save_player_on_login(
    data: PlayerLoginData,
    session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    service: PlayerService = Depends(get_player_service),
):
    """
    Chamado pelo Electron após login no LCU.
    Recebe dados do summoner + ranked e persiste current_mmr no banco.
    Se o PUUID recebido for inválido (< 50 chars ou ausente), tenta buscá-lo
    via Riot Account-V1 API pelo gameName#tagLine.
    Só com a sessão do app, e o nome gravado é o dela (E313).
    """
    # antes de gravar e de usar a chave da Riot
    try:
        summoner_name = session_player(session_id, data.summoner_name)
    except AccessDenied as denied:
        raise HTTPException(status_code=denied.status, detail=denied.message) from denied

    current_mmr = _read_mmr(data.tier, data.division, data.lp)

    # Validar/resolver PUUID: PUUIDs reais da Riot têm 78 chars
    puuid = data.puuid
    puuid_source = "lcu"
    if not puuid or len(puuid) < 50:
        # PUUID inválido ou ausente — tentar Riot Account API
        try:
            game_name, _, tag_line = summoner_name.partition("#")
            # sem a tag não há conta certa: a região no lugar dela acharia a de outra pessoa (E227)
            account = (
                await get_riot_api_service().get_account_by_riot_id(game_name, tag_line)
                if tag_line else None
            )
            if account and account.puuid:
                puuid = account.puuid
                puuid_source = "riot_api"
                logger.info("[SaveOnLogin] PUUID resolvido via Riot API: %s → %s", summoner_name, puuid[:20])
            else:
                logger.warning("[SaveOnLogin] PUUID não encontrado na Riot API para %s", summoner_name)
        except Exception:
            logger.warning("[SaveOnLogin] Falha ao buscar PUUID da Riot API para %s", summoner_name)

    logger.info(
        "[SaveOnLogin] %s tier=%s %s lp=%s → current_mmr=%s puuid_source=%s puuid_len=%s",
        summoner_name, data.tier, data.division, data.lp, current_mmr,
        puuid_source, len(puuid) if puuid else 0,
    )

    try:
        player = await service.create_or_update_on_login(
            summoner_name=summoner_name,
            current_mmr=current_mmr,
            summoner_id=data.summoner_id,
            puuid=puuid,
            profile_icon_id=data.profile_icon_id,
            region=data.region,
        )
        return {"success": True, "player": player.model_dump(), "current_mmr": player.current_mmr, "puuid_source": puuid_source}
    except Exception:
        logger.exception("[SaveOnLogin] Erro ao salvar %s", summoner_name)
        return {"success": False, "error": "Falha ao salvar dados do jogador"}


@router.get("/player/current-details")
async def get_current_player_details(
    x_summoner_name: Optional[str] = Depends(summoner_name_header),
    session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    lcu_service: LcuService = Depends(get_lcu_service),
    service: PlayerService = Depends(get_player_service),
):
    """
    Retorna detalhes do jogador atual via LCU e salva/atualiza no banco.

    Equivalente ao Spring GET /api/player/current-details.
    Calcula current_mmr a partir do rank (Tier + Division + LP) e persiste
    só com a sessão do próprio jogador; sem ela, só lê (E313).
    """
    try:
        summoner = await lcu_service.get_current_summoner()
    except Exception:
        summoner = None

    # com nome no pedido, ele manda: o LoL da máquina do servidor pode ser de outra pessoa (E139)
    if summoner and x_summoner_name:
        if normalize_identity(summoner.display_name) != normalize_identity(x_summoner_name):
            summoner = None

    ranked_data: Optional[dict] = None
    if summoner:
        try:
            ranked_data = await lcu_service.get_ranked_stats()
        except Exception:
            pass

    # Extrair dados do summoner
    if summoner:
        game_name = summoner.display_name.split("#")[0] if "#" in summoner.display_name else summoner.display_name
        tag_line = summoner.display_name.split("#")[1] if "#" in summoner.display_name else ""
        summoner_name = summoner.display_name
        puuid = summoner.puuid or None
        summoner_id = str(summoner.summoner_id) if summoner.summoner_id else None
        profile_icon_id = summoner.profile_icon_id
    elif x_summoner_name:
        summoner_name = x_summoner_name
        game_name = x_summoner_name.split("#")[0] if "#" in x_summoner_name else x_summoner_name
        tag_line = x_summoner_name.split("#")[1] if "#" in x_summoner_name else ""
        puuid = None
        summoner_id = None
        profile_icon_id = None
    else:
        return {"success": False, "error": "LCU não conectado e X-Summoner-Name não fornecido"}

    # Extrair rank da fila solo do LCU
    tier, rank, lp = "UNRANKED", "", 0
    lcu_ranked_stats = None
    if ranked_data:
        queues = ranked_data.get("queues") or (ranked_data if isinstance(ranked_data, list) else [])
        for q in queues:
            if q.get("queueType") == "RANKED_SOLO_5x5":
                tier = q.get("tier") or "UNRANKED"
                rank = q.get("division") or q.get("rank") or ""
                lp = q.get("leaguePoints") or 0
                break
        lcu_ranked_stats = ranked_data

    current_mmr = _read_mmr(tier, rank, lp)

    logger.info(
        "[CurrentDetails] %s → tier=%s %s LP=%d → current_mmr=%s",
        summoner_name, tier, rank, lp, current_mmr,
    )

    dono = None
    with suppress(AccessDenied):
        dono = session_player(session_id, summoner_name)

    try:
        # sem o LoL de quem pediu não há elo: o cadastro que existe fica como está
        player = None
        if not summoner or not dono:
            with suppress(PlayerNotFoundError):
                player = await service.get_by_summoner_name(summoner_name)
        if dono and not player:
            player = await service.create_or_update_on_login(
                summoner_name=dono,
                current_mmr=current_mmr,
                summoner_id=summoner_id,
                puuid=puuid,
                profile_icon_id=profile_icon_id,
            )
    except Exception:
        logger.exception("[CurrentDetails] Erro ao salvar jogador %s", summoner_name)
        player = None

    return {
        "success": True,
        "player": {
            "summonerName": summoner_name,
            "gameName": game_name,
            "tagLine": tag_line,
            "puuid": puuid or "",
            "summonerId": summoner_id or "",
            "profileIconId": profile_icon_id or 29,
            "region": "br1",
            "currentMMR": player.current_mmr if player else current_mmr or 1200,
            "lcuRankedStats": lcu_ranked_stats,
        },
        "db": player.model_dump() if player else None,
        "source": "LCU" if summoner else "HEADER",
    }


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


@router.get("/player/all", dependencies=[Depends(require_admin)])
async def list_players_for_admin(
    player_repo: SQLAlchemyPlayerRepository = Depends(get_player_repository),
) -> dict:
    """Quem a tela de administrador pode escolher (E260)."""
    players = await player_repo.get_all(limit=1000)
    return {
        "success": True,
        "players": [
            {"summonerName": player.summoner_name, "customLp": player.custom_lp or 0}
            for player in players
        ],
    }


@router.get("/{summoner_name}", response_model=PlayerResponse)
async def get_player(
    summoner_name: str,
    service: PlayerService = Depends(get_player_service),
):
    """Busca um jogador pelo nome de invocador."""
    return await service.get_by_summoner_name(summoner_name)


@router.post("/", dependencies=[Depends(require_admin)], response_model=PlayerResponse, status_code=201)
async def create_player(
    player_data: PlayerCreate,
    service: PlayerService = Depends(get_player_service),
):
    """Cria um novo jogador."""
    return await service.create(player_data)


@router.put("/{summoner_name}", dependencies=[Depends(require_admin)], response_model=PlayerResponse)
async def update_player(
    summoner_name: str,
    player_data: PlayerUpdate,
    service: PlayerService = Depends(get_player_service),
):
    """Atualiza os dados de um jogador."""
    return await service.update(summoner_name, player_data)


@router.delete("/{summoner_name}", dependencies=[Depends(require_admin)])
async def delete_player(
    summoner_name: str,
    service: PlayerService = Depends(get_player_service),
):
    """Remove um jogador (soft delete)."""
    await service.soft_delete(summoner_name)
    return {"success": True}


@router.get("/{summoner_name}/stats", response_model=PlayerStatsResponse)
async def get_player_stats(
    summoner_name: str,
    service: PlayerService = Depends(get_player_service),
):
    """Retorna estatísticas detalhadas do jogador."""
    return await service.get_stats(summoner_name)


@router.get("/player/stats/{summoner_name:path}")  # o Riot ID pode trazer "/" (E245)
async def get_player_stats_for_draft(
    summoner_name: str,
    service: PlayerService = Depends(get_player_service),
    champion_svc: ChampionService = Depends(get_champion_service),
):
    """
    Retorna dados do jogador para o modal de draft (player stats).
    Lê player_stats_draft, mastery_champions e ranked_champions direto do banco
    e enriquece com championId/championName/tier que o frontend precisa.
    """
    try:
        # Usar sessão do service para buscar o player direto
        # a regra de nome da fila; nome parecido nunca serve (E242)
        player = await service._player_repo.get_by_summoner_name(summoner_name)
        if not player:
            return {"success": False, "error": f"Sem dados para o jogador '{summoner_name}'"}

        # --- Enriquecer player_stats_draft com championId ---
        # Banco armazena {championName, gamesPlayed, wins, losses, winRate}
        # Frontend precisa de championId para exibir imagens
        if player.player_stats_draft or player.favorite_champion:
            await champion_svc.get_all()
        enriched_draft = []
        for item in merged_champion_cards(player.player_stats_draft, champion_svc):
            item_copy = dict(item)
            if not item_copy.get("championId"):
                champ_name = item_copy.get("championName", "")
                champ = await champion_svc.get_by_key(champ_name)
                if champ is None:
                    champ = await champion_svc.get_by_name(champ_name)
                item_copy["championId"] = champ.id if champ else 0
            enriched_draft.append(item_copy)

        # --- Enriquecer mastery_champions com championName ---
        # Riot API retorna {championId, championLevel, championPoints, ...} sem nome
        enriched_mastery = []
        for item in (player.mastery_champions or []):
            item_copy = dict(item)
            if not item_copy.get("championName"):
                champ_id = item_copy.get("championId")
                if champ_id:
                    champ = await champion_svc.get_by_id(int(champ_id))
                    item_copy["championName"] = champ.name if champ else f"Champion {champ_id}"
                else:
                    item_copy["championName"] = "Desconhecido"
            enriched_mastery.append(item_copy)

        # --- Enriquecer ranked_champions com championId e tier ---
        # Banco armazena {championName, gamesPlayed, wins, losses, winRate}
        # A fila usada é sempre RANKED_SOLO (queue 420)
        enriched_ranked = []
        for item in (player.ranked_champions or []):
            item_copy = dict(item)
            if not item_copy.get("championId"):
                champ_name = item_copy.get("championName", "")
                champ = await champion_svc.get_by_key(champ_name)
                if champ is None:
                    champ = await champion_svc.get_by_name(champ_name)
                item_copy["championId"] = champ.id if champ else 0
            if not item_copy.get("tier"):
                item_copy["tier"] = "RANKED_SOLO_5x5"
            enriched_ranked.append(item_copy)

        return {
            "success": True,
            "summonerName": player.summoner_name,
            "playerStatsDraft": enriched_draft,
            "masteryChampions": enriched_mastery,
            "rankedChampions": enriched_ranked,
            "customGamesPlayed": player.custom_games_played,
            "customWins": player.custom_wins,
            "customLosses": player.custom_losses,
            "kdaRatio": player.kda_ratio,
            "favoriteChampion": champion_svc.name_of(None, player.favorite_champion) or None,
        }
    except Exception:
        logger.exception("[DraftStats] Erro ao buscar stats de %s", summoner_name)
        return {"success": False, "error": "Erro interno ao buscar estatísticas"}


@router.post("/{summoner_name}/reset-stats", dependencies=[Depends(require_admin)])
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
