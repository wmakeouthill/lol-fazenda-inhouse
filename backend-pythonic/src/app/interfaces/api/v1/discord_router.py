"""
Discord Router

Endpoints para integração com Discord.
"""

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, cast

from fastapi import APIRouter, Depends, Header, HTTPException, status

from app.interfaces.admin_access import AccessDenied, session_player
from app.interfaces.api.v1.dependencies.names import summoner_name_header
from app.interfaces.api.v1.dependencies.admin import open_to_player, require_admin
from app.domain.entities.discord_config import DiscordConfig as DiscordConfigEntity
from app.domain.entities.discord_lol_link import DiscordLolLink
from app.domain.exceptions import DiscordError
from app.infrastructure.config.settings import settings
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.external import (
    BotStatus,
    DiscordConfig as ExternalDiscordConfig,
    DiscordLolLink as ExternalDiscordLolLink,
    DiscordService,
    NullDiscordService,
    get_discord_service,
    get_null_discord_service,
)
from app.interfaces.api.v1.dependencies.services import (
    get_discord_config_repository,
    get_discord_link_repository,
    get_setting_repository,
    get_match_service,
)
from app.infrastructure.repositories import (
    SQLAlchemyDiscordConfigRepository,
    SQLAlchemyDiscordLolLinkRepository,
    SQLAlchemySettingRepository,
)
from app.application.services.match_service import MatchService

router = APIRouter(dependencies=[Depends(require_admin)])

logger = logging.getLogger(__name__)

GUILD_ID_NOT_CONFIGURED = "guild_id não configurado"

# Cache para Discord users com TTL
_discord_users_cache: dict[str, Any] = {}
_discord_users_cache_time: dict[str, datetime] = {}
DISCORD_USERS_CACHE_TTL_SECONDS = 5  # Cache de 5 segundos


def _summoner_name_parts(summoner_name: str) -> tuple[str, str, str]:
    """Quebra o summoner name em game_name, tag_line e nome completo."""
    if "#" in summoner_name:
        game_name, tag_line = summoner_name.split("#", 1)
        full_name = f"{game_name}#{tag_line}"
        return game_name, tag_line, full_name

    game_name = summoner_name.strip()
    tag_line = "BR1"
    return game_name, tag_line, f"{game_name}#{tag_line}"


# ============================================================================
# CALLBACKS PARA PERSISTÊNCIA DE VÍNCULOS DISCORD-LOL
# ============================================================================

async def _link_create_callback(
    discord_id: str,
    discord_username: str,
    summoner_name: str,
    verified: bool
) -> None:
    """Callback para criar vínculo no banco de dados."""
    game_name, tag_line, full_name = _summoner_name_parts(summoner_name)
    
    async with AsyncSessionLocal() as session:
        repo = SQLAlchemyDiscordLolLinkRepository(session)
        
        # Verificar se já existe
        existing = await repo.get_by_discord_id(discord_id)
        if existing:
            # Atualizar existente
            existing.discord_username = discord_username
            existing.game_name = game_name
            existing.tag_line = tag_line
            existing.summoner_name = full_name
            existing.verified = verified
            existing.active = True
            await repo.update(existing)
        else:
            # Criar novo
            link = DiscordLolLink(
                discord_id=discord_id,
                discord_username=discord_username,
                game_name=game_name,
                tag_line=tag_line,
                summoner_name=full_name,
                region="br1",
                verified=verified,
                active=True,
            )
            await repo.add(link)
        
        await session.commit()
    
    # Invalidar cache de users quando link é criado/atualizado
    _invalidate_discord_users_cache()
    logger.debug(f"[Discord] Link criado/atualizado: {discord_username} -> {full_name}, cache invalidado")


async def _link_delete_callback(discord_id: str) -> None:
    """Callback para desativar vínculo no banco de dados."""
    async with AsyncSessionLocal() as session:
        repo = SQLAlchemyDiscordLolLinkRepository(session)
        await repo.deactivate(discord_id)
        await session.commit()
    
    # Invalidar cache de users quando link é removido
    _invalidate_discord_users_cache()
    logger.debug(f"[Discord] Link removido: {discord_id}, cache invalidado")


async def _link_get_callback(discord_id: str) -> Optional[ExternalDiscordLolLink]:
    """Callback para buscar vínculo do banco de dados."""
    async with AsyncSessionLocal() as session:
        repo = SQLAlchemyDiscordLolLinkRepository(session)
        link = await repo.get_by_discord_id(discord_id)
        
        if not link or not cast(bool, link.active):
            return None
        
        return ExternalDiscordLolLink(
            discord_id=cast(str, link.discord_id),
            summoner_name=cast(str, link.summoner_name),
            verified=cast(bool, link.verified),
        )


async def _links_load_all_callback() -> list[ExternalDiscordLolLink]:
    """Callback para carregar todos os vínculos ativos do banco."""
    async with AsyncSessionLocal() as session:
        repo = SQLAlchemyDiscordLolLinkRepository(session)
        links = await repo.get_active_links()
        
        return [
            ExternalDiscordLolLink(
                discord_id=cast(str, link.discord_id),
                summoner_name=cast(str, link.summoner_name),
                verified=cast(bool, link.verified),
            )
            for link in links
        ]


def _config_to_payload(config: Optional[DiscordConfigEntity]) -> dict:
    if not config:
        return {
            "guild_id": settings.DISCORD_GUILD_ID or None,
            "guild_name": None,
            "queue_channel_id": settings.DISCORD_QUEUE_CHANNEL_ID or None,
            "matches_channel_id": None,
            "is_active": False,
            "is_configured": bool(
                settings.DISCORD_GUILD_ID
                and settings.DISCORD_QUEUE_CHANNEL_ID
                and settings.DISCORD_BOT_TOKEN
            ),
            "bot_token_set": bool(settings.DISCORD_BOT_TOKEN),
        }

    return {
        "guild_id": cast(str, config.guild_id),
        "guild_name": cast(Optional[str], config.guild_name),
        "queue_channel_id": cast(Optional[str], config.queue_channel_id),
        "matches_channel_id": cast(Optional[str], config.matches_channel_id),
        "is_active": cast(bool, config.is_active),
        "is_configured": config.is_configured,
        "bot_token_set": bool(cast(Optional[str], config.bot_token) or settings.DISCORD_BOT_TOKEN),
    }


def _link_to_payload(link: DiscordLolLink) -> dict:
    return {
        "discord_id": cast(str, link.discord_id),
        "discord_username": cast(Optional[str], link.discord_username),
        "game_name": cast(str, link.game_name),
        "tag_line": cast(str, link.tag_line),
        "summoner_name": cast(str, link.summoner_name),
        "region": cast(str, link.region),
        "verified": cast(bool, link.verified),
        "active": cast(bool, link.active),
    }


async def _get_lobby_users_payload(
    service: DiscordService | NullDiscordService,
    guild_id: Optional[str],
    links_by_discord_id: dict[str, DiscordLolLink],
) -> list[dict]:
    """
    Returns Discord users for the lobby table.

    Combines:
    1. Voice channel members (hasAppOpen=True, inChannel=True) — those physically in the lobby voice channel.
    2. Linked users not in voice (hasAppOpen=False, inChannel=False) — linked accounts not currently in the channel.

    This way, linked users always appear in the table regardless of whether they are
    currently sitting in the voice channel.
    """
    voice_users_by_id: dict[str, Any] = {}

    if guild_id and service.is_connected:
        try:
            voice_members = await service.get_lobby_members(guild_id)
            for u in voice_members:
                voice_users_by_id[str(u.id)] = u
        except Exception:
            pass

    result: list[dict] = []
    seen_ids: set[str] = set()

    # 1. Voice channel members (definitely online / active)
    for uid, user in voice_users_by_id.items():
        seen_ids.add(uid)
        linked = links_by_discord_id.get(uid)
        result.append({
            "id": uid,
            "username": user.username,
            "displayName": user.display_name,
            "avatarUrl": user.avatar_url,
            "discriminator": user.discriminator,
            "inChannel": True,
            "linkedNickname": (
                {
                    "gameName": cast(str, linked.game_name),
                    "tagLine": cast(str, linked.tag_line),
                }
                if linked is not None
                else None
            ),
            "hasAppOpen": True,  # in voice channel ⇒ app is definitely open
        })

    # 2. Linked users not currently in voice channel
    #    Check their real online status via presences intent (requires Privileged Gateway Intent
    #    "Presence Intent" enabled in Discord Developer Portal for the bot application).
    non_voice_ids = [uid for uid in links_by_discord_id if uid not in seen_ids]
    online_status: dict[str, bool] = {}
    if non_voice_ids and guild_id and service.is_connected:
        try:
            online_status = await service.get_members_online_status(guild_id, non_voice_ids)
        except Exception:
            online_status = {uid: False for uid in non_voice_ids}

    for uid in non_voice_ids:
        link = links_by_discord_id[uid]
        discord_username = cast(Optional[str], link.discord_username) or uid
        result.append({
            "id": uid,
            "username": discord_username,
            "displayName": discord_username,
            "avatarUrl": None,
            "discriminator": "0",
            "inChannel": False,
            "linkedNickname": {
                "gameName": cast(str, link.game_name),
                "tagLine": cast(str, link.tag_line),
            },
            "hasAppOpen": online_status.get(uid, False),
        })

    return result


async def _resolve_guild_id(
    config_repo: SQLAlchemyDiscordConfigRepository,
    setting_repo: Optional[SQLAlchemySettingRepository] = None,
) -> Optional[str]:
    if settings.DISCORD_GUILD_ID:
        return settings.DISCORD_GUILD_ID

    if setting_repo is None:
        setting_repo = SQLAlchemySettingRepository(config_repo._session)

    stored_guild_id = await setting_repo.get_value("discord_guild_id")
    if stored_guild_id:
        return stored_guild_id

    configs = await config_repo.get_active_configs()
    return cast(str, configs[0].guild_id) if configs else None


async def _resolve_config(
    config_repo: SQLAlchemyDiscordConfigRepository,
    guild_id: Optional[str],
) -> Optional[DiscordConfigEntity]:
    if guild_id:
        return await config_repo.get_by_guild_id(guild_id)

    if settings.DISCORD_GUILD_ID:
        return await config_repo.get_by_guild_id(settings.DISCORD_GUILD_ID)

    configs = await config_repo.get_active_configs()
    return configs[0] if configs else None


async def _get_discord_settings(
    setting_repo: SQLAlchemySettingRepository,
) -> dict:
    return {
        "token": await setting_repo.get_value("discord_token"),
        "guild_id": await setting_repo.get_value("discord_guild_id"),
        "queue_channel_id": await setting_repo.get_value("discord_channel_id"),
    }


def _merge_settings_config(
    guild_configs: dict[str, ExternalDiscordConfig],
    stored_guild_id: Optional[str],
    stored_queue_channel_id: Optional[str],
) -> None:
    if not stored_guild_id:
        return

    if stored_guild_id not in guild_configs:
        guild_configs[stored_guild_id] = ExternalDiscordConfig(
            guild_id=stored_guild_id,
            lobby_voice_channel_id=stored_queue_channel_id or None,
        )
        return

    existing_config = guild_configs[stored_guild_id]
    if not existing_config.lobby_voice_channel_id and stored_queue_channel_id:
        existing_config.lobby_voice_channel_id = stored_queue_channel_id


async def _get_discord_runtime(
    config_repo: SQLAlchemyDiscordConfigRepository,
) -> DiscordService | NullDiscordService:
    configs = await config_repo.get_active_configs()
    setting_repo = SQLAlchemySettingRepository(config_repo._session)
    stored_settings = await _get_discord_settings(setting_repo)
    token_source = "settings_db"
    token = stored_settings.get("token")
    if settings.DISCORD_BOT_TOKEN:
        token_source = "env"
        token = settings.DISCORD_BOT_TOKEN

    for config in configs:
        config_token = cast(Optional[str], config.bot_token)
        if config_token:
            token_source = "config_db"
            token = config_token
            break

    if not token:
        return get_null_discord_service()

    logger.info(
        "Discord token carregado (%s, %s chars)",
        token_source,
        len(token),
    )

    guild_configs: dict[str, ExternalDiscordConfig] = {
        cast(str, config.guild_id): ExternalDiscordConfig(
            guild_id=cast(str, config.guild_id),
            lobby_voice_channel_id=cast(Optional[str], config.queue_channel_id),
            notification_channel_id=cast(Optional[str], config.matches_channel_id),
        )
        for config in configs
    }

    if not guild_configs and settings.DISCORD_GUILD_ID:
        guild_configs[settings.DISCORD_GUILD_ID] = ExternalDiscordConfig(
            guild_id=settings.DISCORD_GUILD_ID,
            lobby_voice_channel_id=settings.DISCORD_QUEUE_CHANNEL_ID or None,
        )

    stored_guild_id = stored_settings.get("guild_id")
    stored_queue_channel_id = stored_settings.get("queue_channel_id")

    _merge_settings_config(
        guild_configs,
        stored_guild_id,
        stored_queue_channel_id,
    )

    try:
        service = await get_discord_service(token, guild_configs)
        if service.status != BotStatus.CONNECTED:
            await service.start()

        for cfg in guild_configs.values():
            service.set_guild_config(cfg)
        
        # Configurar callbacks de persistência apenas se ainda não foram configurados
        # (o get_discord_service retorna singleton, então só precisa configurar uma vez)
        if service._on_link_create_callback is None:
            service.set_link_callbacks(
                on_create=_link_create_callback,
                on_delete=_link_delete_callback,
                on_get=_link_get_callback,
                on_load_all=_links_load_all_callback,
            )
            
            # Carregar vínculos existentes do banco para o cache
            await service.load_links_from_db()
        
        return service
    except DiscordError:
        return get_null_discord_service()


@router.get("/status")
@open_to_player
async def get_discord_bot_status(
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
):
    """
    Verifica status do bot do Discord.
    
    NOTA: Se houver token configurado, o runtime é inicializado para refletir o status real.
    """
    setting_repo = SQLAlchemySettingRepository(config_repo._session)
    stored_settings = await _get_discord_settings(setting_repo)
    token = settings.DISCORD_BOT_TOKEN or stored_settings.get("token")
    
    # Sem token configurado - retornar status rapidamente
    if not token:
        return {
            "is_connected": False,
            "isConnected": False,
            "status": "not_configured",
            "reason": "no_token",
        }

    # Inicializa runtime (se possível) para status consistente
    try:
        service = await _get_discord_runtime(config_repo)
        if service.is_connected:
            info = await service.get_bot_info()
            return {
                "is_connected": True,
                "isConnected": True,
                **info,
            }
        return {
            "is_connected": False,
            "isConnected": False,
            "status": service.status.value,
        }
    except Exception:
        return {
            "is_connected": False,
            "isConnected": False,
            "status": "error",
            "reason": "runtime_error",
        }


@router.get("/config")
async def get_discord_config(
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
):
    """Retorna configurações do Discord (server, canais, etc)."""
    config = await _resolve_config(config_repo, None)
    return _config_to_payload(config)


@router.get("/users")
@open_to_player
async def get_discord_users(
    force_refresh: bool = False,  # Query param para forçar atualização
    link_repo: SQLAlchemyDiscordLolLinkRepository = Depends(get_discord_link_repository),
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
    setting_repo: SQLAlchemySettingRepository = Depends(get_setting_repository),
):
    """
    Retorna usuários do canal de lobby monitorado.

    Mantém também os vínculos ativos para compatibilidade.
    
    Args:
        force_refresh: Se True, ignora cache e força busca no Discord
    """
    config = await _resolve_config(config_repo, None)
    stored = await _get_discord_settings(setting_repo)

    guild_id = cast(Optional[str], config.guild_id) if config else None
    queue_channel_id = cast(Optional[str], config.queue_channel_id) if config else None

    if not guild_id:
        guild_id = stored.get("guild_id")
    if not queue_channel_id:
        queue_channel_id = stored.get("queue_channel_id")

    # Sempre buscar links atualizados (são rápidos de consultar no DB)
    links = await link_repo.get_active_links()

    if not guild_id or not queue_channel_id:
        # No channel configured — still show linked users from DB (no voice status)
        linked_users_payload = [
            {
                "id": cast(str, link.discord_id),
                "username": cast(Optional[str], link.discord_username) or cast(str, link.discord_id),
                "displayName": cast(Optional[str], link.discord_username) or cast(str, link.discord_id),
                "avatarUrl": None,
                "discriminator": "0",
                "inChannel": False,
                "linkedNickname": {
                    "gameName": cast(str, link.game_name),
                    "tagLine": cast(str, link.tag_line),
                },
                "hasAppOpen": False,
            }
            for link in links
        ]
        return {
            "users": linked_users_payload,
            "linkedUsers": [_link_to_payload(link) for link in links],
            "isConnected": False,
            "reason": "config_not_found",
        }

    # Chave do cache baseada em guild_id + queue_channel_id
    cache_key = f"{guild_id}:{queue_channel_id}"
    now = datetime.now(timezone.utc)
    
    # Verificar cache (se não for force_refresh)
    if not force_refresh and cache_key in _discord_users_cache:
        cache_time = _discord_users_cache_time.get(cache_key)
        if cache_time and (now - cache_time).total_seconds() < DISCORD_USERS_CACHE_TTL_SECONDS:
            logger.debug(f"[Discord] Retornando users do cache (TTL: {DISCORD_USERS_CACHE_TTL_SECONDS}s)")
            cached_data = _discord_users_cache[cache_key]
            return {
                "users": cached_data["users"],
                "linkedUsers": [_link_to_payload(link) for link in links],
                "isConnected": cached_data["isConnected"],
                "guildId": guild_id,
                "queueChannelId": queue_channel_id,
                "cached": True,  # Indicar que veio do cache
            }

    # Buscar dados atualizados do Discord
    links_by_discord_id = {
        cast(str, link.discord_id): link
        for link in links
    }

    service = await _get_discord_runtime(config_repo)
    users_payload = await _get_lobby_users_payload(
        service,
        guild_id,
        links_by_discord_id,
    )

    # Atualizar cache
    _discord_users_cache[cache_key] = {
        "users": users_payload,
        "isConnected": service.is_connected,
    }
    _discord_users_cache_time[cache_key] = now
    
    logger.debug(f"[Discord] Cache atualizado ({len(users_payload)} users)")

    return {
        "users": users_payload,
        "linkedUsers": [_link_to_payload(link) for link in links],
        "isConnected": service.is_connected,
        "guildId": guild_id,
        "queueChannelId": queue_channel_id,
        "cached": False,  # Indicar que são dados frescos
    }


@router.put("/config")
async def update_discord_config(
    server_id: Optional[str] = None,
    queue_channel_id: Optional[str] = None,
    match_channel_id: Optional[str] = None,
    log_channel_id: Optional[str] = None,
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
):
    """Atualiza configurações do Discord."""
    guild_id = server_id or settings.DISCORD_GUILD_ID
    if not guild_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="guild_id é obrigatório",
        )

    existing = await config_repo.get_by_guild_id(guild_id)
    if existing:
        existing_any = cast(Any, existing)
        if queue_channel_id is not None:
            existing_any.queue_channel_id = queue_channel_id
        if match_channel_id is not None:
            existing_any.matches_channel_id = match_channel_id
        if cast(Optional[str], existing_any.bot_token) is None and settings.DISCORD_BOT_TOKEN:
            existing_any.bot_token = settings.DISCORD_BOT_TOKEN
        existing_any.is_active = True
        updated = await config_repo.update(existing)
    else:
        updated = await config_repo.upsert(
            DiscordConfigEntity(
                guild_id=guild_id,
                queue_channel_id=queue_channel_id or settings.DISCORD_QUEUE_CHANNEL_ID,
                matches_channel_id=match_channel_id,
                bot_token=settings.DISCORD_BOT_TOKEN or None,
                is_active=True,
            )
        )

    service = await _get_discord_runtime(config_repo)
    service.set_guild_config(
        ExternalDiscordConfig(
            guild_id=cast(str, updated.guild_id),
            lobby_voice_channel_id=cast(Optional[str], updated.queue_channel_id),
            notification_channel_id=cast(Optional[str], updated.matches_channel_id),
        )
    )

    return _config_to_payload(updated)


@router.delete("/link/{summoner_name}")
async def remove_discord_link(
    summoner_name: str,
    link_repo: SQLAlchemyDiscordLolLinkRepository = Depends(get_discord_link_repository),
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
):
    """Remove vínculo Discord de um jogador."""
    link = await link_repo.get_by_summoner_name(summoner_name)
    if not link:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vínculo não encontrado",
        )

    await link_repo.deactivate(cast(str, link.discord_id))

    service = await _get_discord_runtime(config_repo)
    service.remove_link(cast(str, link.discord_id))
    
    # Invalidar cache de users quando link é removido
    _invalidate_discord_users_cache()

    return {"success": True}


@router.post("/users/refresh")
async def refresh_discord_users_cache():
    """Invalida cache de Discord users para forçar atualização."""
    _invalidate_discord_users_cache()
    logger.info("[Discord] Cache de users invalidado manualmente")
    return {"success": True, "message": "Cache invalidado"}


def _invalidate_discord_users_cache():
    """Invalida todo o cache de Discord users."""
    global _discord_users_cache, _discord_users_cache_time
    _discord_users_cache.clear()
    _discord_users_cache_time.clear()


@router.get("/voice-channels")
@open_to_player
async def get_voice_channels(
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
):
    """Lista canais de voz disponíveis."""
    guild_id = await _resolve_guild_id(config_repo)
    if not guild_id:
        return []

    service = await _get_discord_runtime(config_repo)
    if service.status == BotStatus.DISCONNECTED:
        await service.start()

    try:
        channels = await service.get_voice_channels(guild_id)
    except DiscordError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return [
        {
            "id": channel.id,
            "name": channel.name,
            "guild_id": channel.guild_id,
            "member_count": channel.member_count,
            "members": [
                {
                    "id": member.id,
                    "username": member.username,
                    "display_name": member.display_name,
                    "avatar_url": member.avatar_url,
                    "discriminator": member.discriminator,
                }
                for member in channel.members
            ],
        }
        for channel in channels
    ]


@router.post("/auto-link")
@open_to_player
async def auto_link_discord_summoner(
    discord_id: str,
    discord_username: str,
    x_summoner_name: Optional[str] = Depends(summoner_name_header),
    x_custom_session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    link_repo: SQLAlchemyDiscordLolLinkRepository = Depends(get_discord_link_repository),
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
):
    """
    Vincula automaticamente uma conta Discord a um summoner via IPC do cliente Discord.

    Chamado pelo Electron quando detecta o usuário logado no Discord (via Discord IPC)
    e o summoner logado no LoL (via LCU). Faz upsert — cria se não existe, atualiza se
    o summoner mudou, não faz nada se já está correto.

    Retorna:
        action: "created" | "updated" | "unchanged"
    """
    # a conta vinculada é a do jogador da sessão, não a que o pedido disser
    try:
        player = session_player(x_custom_session_id, x_summoner_name)
    except AccessDenied as denied:
        raise HTTPException(status_code=denied.status, detail=denied.message) from denied
    if not re.fullmatch(r"[0-9]{17,20}", discord_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="ID do Discord inválido: são de 17 a 20 números.",
        )
    game_name, tag_line, full_name = _summoner_name_parts(player)

    existing = await link_repo.get_by_discord_id(discord_id)

    if existing:
        is_same = (
            cast(str, existing.summoner_name).lower() == full_name.lower()
            and cast(bool, existing.active)
        )
        if is_same:
            return {
                "action": "unchanged",
                "discord_id": discord_id,
                "summoner_name": full_name,
            }

        existing.discord_username = discord_username
        existing.game_name = game_name
        existing.tag_line = tag_line
        existing.summoner_name = full_name
        existing.active = True
        await link_repo.update(existing)
        await link_repo._session.commit()

        # Sincroniza cache do bot Discord em memória
        service = await _get_discord_runtime(config_repo)
        service.add_link(
            ExternalDiscordLolLink(
                discord_id=discord_id,
                summoner_name=full_name,
                verified=cast(bool, existing.verified),
            )
        )
        _invalidate_discord_users_cache()
        logger.info("[Discord] Auto-link atualizado: %s → %s", discord_id, full_name)

        return {
            "action": "updated",
            "discord_id": discord_id,
            "summoner_name": full_name,
        }

    # Cria novo vínculo
    link = DiscordLolLink(
        discord_id=discord_id,
        discord_username=discord_username,
        game_name=game_name,
        tag_line=tag_line,
        summoner_name=full_name,
        region="br1",
        verified=False,  # Não verificou via Riot API — pode ser validado depois
        active=True,
    )
    await link_repo.add(link)
    await link_repo._session.commit()

    service = await _get_discord_runtime(config_repo)
    service.add_link(
        ExternalDiscordLolLink(
            discord_id=discord_id,
            summoner_name=full_name,
            verified=False,
        )
    )
    _invalidate_discord_users_cache()
    logger.info("[Discord] Auto-link criado: %s → %s", discord_id, full_name)

    return {
        "action": "created",
        "discord_id": discord_id,
        "summoner_name": full_name,
    }


@router.post("/move-to-teams")
async def move_players_to_team_channels(
    match_id: int,
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
    link_repo: SQLAlchemyDiscordLolLinkRepository = Depends(get_discord_link_repository),
    match_service: MatchService = Depends(get_match_service),
):
    """Move jogadores para canais de voz dos times."""
    guild_id = await _resolve_guild_id(config_repo)
    if not guild_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=GUILD_ID_NOT_CONFIGURED,
        )

    match = await match_service.get_by_id(match_id)

    blue_ids: list[str] = []
    red_ids: list[str] = []
    missing: list[str] = []

    for summoner_name in match.team1_players:
        link = await link_repo.get_by_summoner_name(summoner_name)
        if link and cast(bool, link.active):
            blue_ids.append(cast(str, link.discord_id))
        else:
            missing.append(summoner_name)

    for summoner_name in match.team2_players:
        link = await link_repo.get_by_summoner_name(summoner_name)
        if link and cast(bool, link.active):
            red_ids.append(cast(str, link.discord_id))
        else:
            missing.append(summoner_name)

    service = await _get_discord_runtime(config_repo)
    if service.status == BotStatus.DISCONNECTED:
        await service.start()

    try:
        results = await service.move_teams_to_channels(guild_id, blue_ids, red_ids)
    except DiscordError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return {
        "results": results,
        "missing_links": missing,
    }


@router.post("/move-to-lobby")
async def move_players_to_lobby(
    match_id: int,
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
    link_repo: SQLAlchemyDiscordLolLinkRepository = Depends(get_discord_link_repository),
    match_service: MatchService = Depends(get_match_service),
):
    """Move jogadores de volta para o lobby."""
    guild_id = await _resolve_guild_id(config_repo)
    if not guild_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=GUILD_ID_NOT_CONFIGURED,
        )

    match = await match_service.get_by_id(match_id)

    moved: dict[str, bool] = {}
    missing: list[str] = []

    service = await _get_discord_runtime(config_repo)
    if service.status == BotStatus.DISCONNECTED:
        await service.start()

    for summoner_name in match.team1_players + match.team2_players:
        link = await link_repo.get_by_summoner_name(summoner_name)
        if not link or not cast(bool, link.active):
            missing.append(summoner_name)
            continue
        try:
            discord_id = cast(str, link.discord_id)
            moved[discord_id] = await service.move_to_lobby(guild_id, discord_id)
        except DiscordError:
            moved[cast(str, link.discord_id)] = False

    return {
        "results": moved,
        "missing_links": missing,
    }


@router.post("/send-message")
async def send_discord_message(
    channel_id: str,
    message: str,
    embed: bool = False,
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
):
    """Envia mensagem para um canal do Discord."""
    guild_id = await _resolve_guild_id(config_repo)
    if not guild_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=GUILD_ID_NOT_CONFIGURED,
        )

    service = await _get_discord_runtime(config_repo)
    if service.status == BotStatus.DISCONNECTED:
        await service.start()

    payload = None
    if embed:
        payload = {
            "title": "Mensagem",
            "description": message,
        }

    try:
        success = await service.send_message(guild_id, channel_id, message, payload)
    except DiscordError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return {"success": success}


@router.get("/users/online")
@open_to_player
async def get_online_discord_users(
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
):
    """Lista usuários online no Discord do servidor."""
    guild_id = await _resolve_guild_id(config_repo)
    if not guild_id:
        return []

    service = await _get_discord_runtime(config_repo)
    if service.status == BotStatus.DISCONNECTED:
        await service.start()

    try:
        users = await service.get_online_users(guild_id)
    except DiscordError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return [
        {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "avatar_url": user.avatar_url,
            "discriminator": user.discriminator,
        }
        for user in users
    ]
