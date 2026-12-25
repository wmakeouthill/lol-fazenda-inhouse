"""
LCU Router

Endpoints para integração com o League Client Update (LCU).
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.interfaces.api.v1.dependencies.admin import require_admin, require_server_machine_or_admin
from app.infrastructure.external.lcu_service import LcuService, get_lcu_service

router = APIRouter(prefix="/lcu")


class LcuConfigureRequest(BaseModel):
    """Payload para configurar conexão LCU."""
    host: str = "127.0.0.1"
    port: int = 0
    protocol: str = "https"
    password: str = ""


async def _ensure_connected(service: LcuService) -> None:
    if not service.is_connected:
        await service.connect()


@router.post("/configure", dependencies=[Depends(require_server_machine_or_admin)])
async def configure_lcu(
    request: LcuConfigureRequest,
    service: LcuService = Depends(get_lcu_service),
):
    """
    Configura conexão com o LCU.
    
    Recebe host, porta, protocolo e senha do lockfile.
    Usado pelo Electron para passar as credenciais do cliente LoL.
    """
    try:
        # Configura o serviço com os novos parâmetros
        service.configure(
            host=request.host,
            port=request.port,
            protocol=request.protocol,
            password=request.password,
        )
        
        # Se tem porta válida, tenta conectar
        connected = False
        if request.port > 0:
            try:
                connected = await service.connect()
            except Exception:
                # Em dev, aceita mesmo se falhar conexão
                pass
        
        return {
            "success": True,
            "host": request.host,
            "port": request.port,
            "protocol": request.protocol,
            "connected": connected,
        }
    except Exception as e:
        return {
            "success": False,
            "error": str(e),
            "host": request.host,
            "port": request.port,
            "protocol": request.protocol,
        }


@router.get("/status")
async def get_lcu_status(
    service: LcuService = Depends(get_lcu_service),
):
    """Verifica se o cliente do LoL está conectado."""
    connected = False
    try:
        connected = await service.connect()
    except Exception:
        connected = False
    return {"connected": connected}


@router.get("/summoner")
async def get_current_summoner(
    service: LcuService = Depends(get_lcu_service),
):
    """Retorna dados do invocador logado no cliente."""
    await _ensure_connected(service)
    summoner = await service.get_current_summoner()
    if not summoner:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Summoner não encontrado")
    return summoner.__dict__


@router.get("/lobby")
async def get_lobby_info(
    service: LcuService = Depends(get_lcu_service),
):
    """Retorna informações do lobby atual."""
    await _ensure_connected(service)
    return await service.get_lobby()


@router.post("/lobby/create", dependencies=[Depends(require_admin)])
async def create_custom_lobby(
    lobby_name: str,
    password: str = "",
    service: LcuService = Depends(get_lcu_service),
):
    """Cria um lobby customizado."""
    await _ensure_connected(service)
    return await service.create_custom_lobby(name=lobby_name)


@router.post("/lobby/invite", dependencies=[Depends(require_admin)])
async def invite_to_lobby(
    summoner_names: list[str],
    service: LcuService = Depends(get_lcu_service),
):
    """Convida jogadores para o lobby."""
    await _ensure_connected(service)
    try:
        summoner_ids = [int(value) for value in summoner_names]
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Informe IDs numéricos de summoner",
        ) from exc
    return {"success": await service.invite_to_lobby(summoner_ids)}


@router.post("/lobby/start", dependencies=[Depends(require_admin)])
async def start_champ_select(
    service: LcuService = Depends(get_lcu_service),
):
    """Inicia a seleção de campeões."""
    await _ensure_connected(service)
    return {"success": await service.start_champ_select()}


@router.get("/champ-select")
async def get_champ_select_state(
    service: LcuService = Depends(get_lcu_service),
):
    """Retorna estado da seleção de campeões."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Estado de champ select ainda não disponível",
    )


@router.post("/champ-select/pick", dependencies=[Depends(require_admin)])
async def pick_champion_lcu(
    champion_id: int,
    service: LcuService = Depends(get_lcu_service),
):
    """Seleciona um campeão no cliente."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Pick via LCU ainda não implementado",
    )


@router.post("/champ-select/ban", dependencies=[Depends(require_admin)])
async def ban_champion_lcu(
    champion_id: int,
    service: LcuService = Depends(get_lcu_service),
):
    """Bane um campeão no cliente."""
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="Ban via LCU ainda não implementado",
    )


@router.get("/game")
async def get_game_status(
    service: LcuService = Depends(get_lcu_service),
):
    """Retorna status do jogo em andamento."""
    await _ensure_connected(service)
    live = await service.get_live_game()
    phase = await service.get_gameflow_phase()
    return {"phase": phase.value, "live_game": live}


@router.post("/reconnect", dependencies=[Depends(require_admin)])
async def reconnect_lcu(
    service: LcuService = Depends(get_lcu_service),
):
    """Força reconexão com o cliente do LoL."""
    await service.disconnect()
    connected = await service.connect()
    return {"connected": connected}
