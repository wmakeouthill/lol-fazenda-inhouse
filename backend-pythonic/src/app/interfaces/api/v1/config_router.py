"""
Config Router

Endpoints para configurações administrativas do sistema.
Compatível com endpoints do Spring ConfigController.
"""

import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.infrastructure.external.discord_service import token_is_rejected
from app.infrastructure.external.discord_setup import load_discord_setup
from app.infrastructure.repositories import SQLAlchemySettingRepository
from app.interfaces.admin_access import PLAYER_SETTING_KEYS, is_secret_setting, redact
from app.interfaces.api.v1.dependencies.admin import is_admin_request, open_to_player, require_admin
from app.interfaces.api.v1.dependencies.services import get_setting_repository
from app.interfaces.discord import runtime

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


def _refuse(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)


def _saved(what: str, overridden: bool) -> str:
    """Quem grava precisa saber quando o que vale é a variável de ambiente (E240)."""
    if overridden:
        return f"{what} gravado, mas o servidor usa o da variável de ambiente"
    return f"{what} configurado com sucesso"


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

    token = request.token.strip()
    if await token_is_rejected(token):
        raise _refuse("O Discord recusou este token. Nada foi gravado.")
    await setting_repo.set_value("discord_token", token)
    await setting_repo._session.commit()
    runtime.wake()

    setup = await load_discord_setup(setting_repo._session)
    return {
        "success": True,
        "message": _saved("Token do Discord", setup.token != token),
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

    channel_id = request.channelId.strip()
    guild_id = (request.guildId or "").strip()
    for value, name in ((channel_id, "do canal"), (guild_id, "do servidor")):
        if value and not re.fullmatch(r"[0-9]{17,20}", value):
            raise _refuse(f"ID {name} inválido: são de 17 a 20 números.")

    service = runtime.current()
    if service.is_connected:
        target = guild_id or (await load_discord_setup(setting_repo._session)).guild_id
        if target and not service.has_voice_channel(target, channel_id):
            raise _refuse("O bot não encontrou esse canal de voz nesse servidor.")

    # Salvar canal
    await setting_repo.set_value("discord_channel_id", channel_id)

    # Salvar guild se fornecido
    if guild_id:
        await setting_repo.set_value("discord_guild_id", guild_id)
    await setting_repo._session.commit()
    runtime.wake()

    setup = await load_discord_setup(setting_repo._session)
    used = setup.guilds[setup.guild_id].lobby_voice_channel_id if setup.guild_id else None
    return {
        "success": True,
        "message": _saved(
            "Canal do Discord",
            used != channel_id or bool(guild_id) and setup.guild_id != guild_id,
        ),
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
