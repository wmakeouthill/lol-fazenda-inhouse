"""
Config Router

Endpoints para configurações administrativas do sistema.
Compatível com endpoints do Spring ConfigController.
"""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.infrastructure.repositories import SQLAlchemySettingRepository
from app.interfaces.admin_access import PLAYER_SETTING_KEYS, is_secret_setting, redact
from app.interfaces.api.v1.dependencies.admin import is_admin_request, open_to_player, require_admin
from app.interfaces.api.v1.dependencies.services import get_setting_repository

router = APIRouter(dependencies=[Depends(require_admin)])

STATUS_NOT_CONFIGURED = "não configurado"


# === Request/Response Models ===

class DiscordTokenRequest(BaseModel):
    """Payload para configurar token do Discord."""
    token: str


class DiscordChannelRequest(BaseModel):
    """Payload para configurar canal do Discord."""
    channelId: str
    guildId: str | None = None


class RiotApiKeyRequest(BaseModel):
    """Payload para configurar chave da API da Riot."""
    apiKey: str


class SettingValueRequest(BaseModel):
    """Payload para atualizar uma configuração."""
    value: str


# === Endpoints ===

@router.post("/discord-token")
async def set_discord_token(
    request: DiscordTokenRequest,
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
) -> dict[str, Any]:
    """
    Configura token do Discord.
    
    Equivalente ao POST /api/config/discord-token do Spring.
    """
    if not request.token or not request.token.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Token do Discord é obrigatório",
        )

    await setting_repo.set_value("discord_token", request.token.strip())

    return {
        "success": True,
        "message": "Token do Discord configurado com sucesso",
    }


@router.post("/discord-channel")
async def set_discord_channel(
    request: DiscordChannelRequest,
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
) -> dict[str, Any]:
    """
    Configura canal do Discord.
    
    Equivalente ao POST /api/config/discord-channel do Spring.
    """
    if not request.channelId or not request.channelId.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="ID do canal é obrigatório",
        )

    # Salvar canal
    await setting_repo.set_value("discord_channel_id", request.channelId.strip())

    # Salvar guild se fornecido
    guild_id = request.guildId
    if guild_id and guild_id.strip():
        await setting_repo.set_value("discord_guild_id", guild_id.strip())

    return {
        "success": True,
        "message": "Canal do Discord configurado com sucesso",
        "channelId": request.channelId,
        "guildId": guild_id,
    }


@router.post("/riot-api-key")
async def set_riot_api_key(
    request: RiotApiKeyRequest,
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
) -> dict[str, Any]:
    """
    Configura chave da API da Riot.
    
    Equivalente ao POST /api/config/riot-api-key do Spring.
    """
    if not request.apiKey or not request.apiKey.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chave da API da Riot é obrigatória",
        )

    await setting_repo.set_value("riot_api_key", request.apiKey.strip())

    return {
        "success": True,
        "message": "Chave da API da Riot configurada com sucesso",
    }


@router.get("/status")
async def get_config_status(
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
) -> dict[str, Any]:
    """
    Obtém status das configurações.
    
    Equivalente ao GET /api/config/status do Spring.
    """
    discord_token = await setting_repo.get_by_key("discord_token")
    riot_api_key = await setting_repo.get_by_key("riot_api_key")
    discord_channel = await setting_repo.get_by_key("discord_channel_id")

    return {
        "discordToken": "configurado" if discord_token and discord_token.value else STATUS_NOT_CONFIGURED,
        "riotApiKey": "configurado" if riot_api_key and riot_api_key.value else STATUS_NOT_CONFIGURED,
        "discordChannel": "configurado" if discord_channel and discord_channel.value else STATUS_NOT_CONFIGURED,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/settings")
@open_to_player
async def get_all_settings(
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
    admin: bool = Depends(is_admin_request),
) -> dict[str, Any]:
    """
    Obtém todas as configurações.
    
    Equivalente ao GET /api/config/settings do Spring.
    """
    settings_list = await setting_repo.get_all(limit=500)
    visible = [s for s in settings_list if admin or s.key in PLAYER_SETTING_KEYS]

    return {
        "settings": {s.key: redact(s.key, s.value) for s in visible},
        "configured": [s.key for s in visible if s.value],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.put("/setting/{key}")
async def update_setting(
    key: str,
    request: SettingValueRequest,
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
) -> dict[str, Any]:
    """
    Atualiza uma configuração específica.
    
    Equivalente ao PUT /api/config/setting/{key} do Spring.
    """
    if request.value is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Valor é obrigatório",
        )

    # em branco mantém o segredo atual
    if request.value.strip() or not is_secret_setting(key):
        await setting_repo.set_value(key, request.value)

    return {
        "success": True,
        "message": "Configuração atualizada com sucesso",
        "key": key,
        "value": redact(key, request.value),
    }


@router.delete("/setting/{key}")
async def delete_setting(
    key: str,
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
) -> dict[str, Any]:
    """
    Remove uma configuração.
    
    Equivalente ao DELETE /api/config/setting/{key} do Spring.
    """
    setting = await setting_repo.get_by_key(key)
    if not setting:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Configuração não encontrada",
        )

    await setting_repo.delete_by_key(key)

    return {
        "success": True,
        "message": "Configuração removida com sucesso",
        "key": key,
    }
