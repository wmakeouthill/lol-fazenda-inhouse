"""
Discord Router

Endpoints para integração com Discord.
"""

import logging
import re
from datetime import datetime, timezone
from typing import Any, Optional, cast

from fastapi import APIRouter, Depends, Header, HTTPException, status

from app.interfaces.admin_access import AccessDenied, require_special_user, session_player
from app.domain.names import normalize_identity
from app.interfaces.api.v1.dependencies.names import summoner_name_header
from app.interfaces.api.v1.dependencies.admin import open_to_player, require_admin
from app.domain.entities.discord_config import DiscordConfig as DiscordConfigEntity
from app.domain.entities.discord_lol_link import DiscordLolLink
from app.application.services.discord_link_service import save_link
from app.domain.exceptions import DiscordError, DiscordLinkRefused
from app.infrastructure.external.discord_service import BOT_NOT_CONNECTED
from app.infrastructure.config.settings import settings
from app.infrastructure.external import (
    DiscordService,
    NullDiscordService,
)
from app.infrastructure.external.discord_setup import load_discord_setup
from app.interfaces.discord import runtime
from app.interfaces.discord.event_bridge import (
    list_spectators,
    move_to_match_channels,
    set_spectator_mute,
)
from app.interfaces.api.v1.dependencies.services import (
    get_discord_config_repository,
    get_discord_link_repository,
    get_match_service,
)
from app.infrastructure.repositories import (
    SQLAlchemyDiscordConfigRepository,
    SQLAlchemyDiscordLolLinkRepository,
)
from app.application.services.match_service import MatchService

router = APIRouter(dependencies=[Depends(require_admin)])

logger = logging.getLogger(__name__)

GUILD_ID_NOT_CONFIGURED = "guild_id não configurado"

# Cache para Discord users com TTL
_discord_users_cache: dict[str, Any] = {}
_discord_users_cache_time: dict[str, datetime] = {}
DISCORD_USERS_CACHE_TTL_SECONDS = 5  # Cache de 5 segundos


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
        except Exception as exc:
            logger.warning("[Discord] Não foi possível ler o lobby: %s", exc)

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


async def _resolve_guild_id(config_repo: SQLAlchemyDiscordConfigRepository) -> Optional[str]:
    return (await load_discord_setup(config_repo._session)).guild_id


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


@router.get("/status")
@open_to_player
async def get_discord_bot_status(
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
):
    """Status do bot. Só lê: quem liga o bot é o dono dele (E174)."""
    if not (await load_discord_setup(config_repo._session)).token:
        return {
            "is_connected": False,
            "isConnected": False,
            "status": "not_configured",
            "reason": "no_token",
        }

    service = runtime.current()
    if service.is_connected:
        info = await service.get_bot_info()
        return {"is_connected": True, "isConnected": True, **info, "problem": service.problem}
    return {"is_connected": False, "isConnected": False, "status": service.status.value}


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
):
    """
    Retorna usuários do canal de lobby monitorado.

    Mantém também os vínculos ativos para compatibilidade.
    
    Args:
        force_refresh: Se True, ignora cache e força busca no Discord
    """
    setup = await load_discord_setup(config_repo._session)
    guild_id = setup.guild_id
    queue_channel_id = setup.guilds[guild_id].lobby_voice_channel_id if guild_id else None

    # Sempre buscar links atualizados (são rápidos de consultar no DB)
    # pedido que o app não confirmou não é vínculo: a linha segue com o botão "Vincular" (D2)
    links = [link for link in await link_repo.get_active_links() if link.verified]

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

    service = runtime.current()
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
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
):
    """Atualiza configurações do Discord."""
    ids = (server_id, queue_channel_id, match_channel_id)
    if any(value and not re.fullmatch(r"[0-9]{17,20}", value) for value in ids):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="ID do Discord inválido: são de 17 a 20 números.",
        )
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
        existing_any.is_active = True
        updated = await config_repo.update(existing)
    else:
        updated = await config_repo.upsert(
            DiscordConfigEntity(
                guild_id=guild_id,
                queue_channel_id=queue_channel_id or settings.DISCORD_QUEUE_CHANNEL_ID,
                matches_channel_id=match_channel_id,
                is_active=True,
            )
        )

    await config_repo._session.commit()
    runtime.wake()

    return _config_to_payload(updated)


@router.delete("/link/{summoner_name}")
async def remove_discord_link(
    summoner_name: str,
    link_repo: SQLAlchemyDiscordLolLinkRepository = Depends(get_discord_link_repository),
):
    """Remove vínculo Discord de um jogador."""
    links = await link_repo.active_by_summoner(summoner_name)
    if not links:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vínculo não encontrado",
        )

    for link in links:  # o confirmado e os pedidos pendentes desta conta
        await link_repo.deactivate(cast(str, link.discord_id))
    await link_repo._session.commit()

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
    _discord_users_cache.clear()
    _discord_users_cache_time.clear()


runtime.links_changed = _invalidate_discord_users_cache


@router.get("/voice-channels")
@open_to_player
async def get_voice_channels(
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
):
    """Lista canais de voz disponíveis."""
    guild_id = await _resolve_guild_id(config_repo)
    if not guild_id:
        return []

    service = runtime.current()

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
):
    """
    A confirmação do vínculo pelo app (D2): o Discord aberto neste PC e o jogador da sessão.

    Recusa (409) o que tiraria o vínculo confirmado de outra pessoa.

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

    try:
        action, full_name = await save_link(
            link_repo, discord_id, discord_username, player, confirmed=True
        )
    except DiscordLinkRefused as refused:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=refused.message) from refused
    await link_repo._session.commit()
    _invalidate_discord_users_cache()
    logger.info("[Discord] Vínculo confirmado pelo app (%s): %s → %s", action, discord_id, full_name)

    return {"action": action, "discord_id": discord_id, "summoner_name": full_name}


@router.post("/move-to-teams")
async def move_players_to_team_channels(
    match_id: int,
    config_repo: SQLAlchemyDiscordConfigRepository = Depends(get_discord_config_repository),
    link_repo: SQLAlchemyDiscordLolLinkRepository = Depends(get_discord_link_repository),
    match_service: MatchService = Depends(get_match_service),
):
    """Move os jogadores para os canais de voz da partida."""
    guild_id = await _resolve_guild_id(config_repo)
    if not guild_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=GUILD_ID_NOT_CONFIGURED,
        )

    match = await match_service.get_by_id(match_id)
    try:
        results, missing = await move_to_match_channels(guild_id, match, link_repo)
    except DiscordError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    return {"results": results, "missing_links": missing}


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

    service = runtime.current()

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

    service = runtime.current()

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

    service = runtime.current()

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


# ----------------------------------------------------------------------------
# Espectadores da partida (docs/specs/mutar-espectadores.md)
# ----------------------------------------------------------------------------

async def _match_actor(
    match_id: int,
    match_service: MatchService,
    session_id: Optional[str],
    claimed_name: Optional[str],
) -> str:
    """Um dos 10 da partida ou quem está em special_users, pelo jogador da sessão."""
    try:
        player = session_player(session_id, claimed_name)
        match = await match_service.get_by_id(match_id)  # 404 se não existe
        ten = {normalize_identity(n) for n in [*match.team1_players, *match.team2_players]}
        if normalize_identity(player) not in ten:
            await require_special_user(session_id, claimed_name)
    except AccessDenied as denied:
        raise HTTPException(status_code=denied.status, detail=denied.message) from denied
    return player


def _spectator_error(error: DiscordError) -> HTTPException:
    """503 quando vale tentar de novo mais tarde; 409 quando o pedido não cabe."""
    message = str(error)
    later = message == BOT_NOT_CONNECTED or "demorou" in message
    return HTTPException(status_code=503 if later else 409, detail=message)


@router.get("/match/{match_id}/spectators")
@open_to_player
async def get_match_spectators(
    match_id: int,
    session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    claimed_name: Optional[str] = Depends(summoner_name_header),
    match_service: MatchService = Depends(get_match_service),
):
    await _match_actor(match_id, match_service, session_id, claimed_name)
    try:
        spectators = await list_spectators(match_id)
    except DiscordError as error:
        raise _spectator_error(error) from error
    return {"success": True, "spectators": spectators, "count": len(spectators)}


async def _change_mute(
    match_id: int,
    discord_id: str,
    muted: bool,
    match_service: MatchService,
    session_id: Optional[str],
    claimed_name: Optional[str],
) -> dict:
    actor = await _match_actor(match_id, match_service, session_id, claimed_name)
    try:
        await set_spectator_mute(match_id, discord_id, muted, actor)
    except DiscordError as error:
        raise _spectator_error(error) from error
    return {"success": True, "message": "Espectador mutado" if muted else "Espectador liberado"}


@router.post("/match/{match_id}/spectator/{discord_id}/mute")
@open_to_player
async def mute_spectator(
    match_id: int,
    discord_id: str,
    session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    claimed_name: Optional[str] = Depends(summoner_name_header),
    match_service: MatchService = Depends(get_match_service),
):
    return await _change_mute(match_id, discord_id, True, match_service, session_id, claimed_name)


@router.post("/match/{match_id}/spectator/{discord_id}/unmute")
@open_to_player
async def unmute_spectator(
    match_id: int,
    discord_id: str,
    session_id: Optional[str] = Header(None, alias="X-Custom-Session-Id"),
    claimed_name: Optional[str] = Depends(summoner_name_header),
    match_service: MatchService = Depends(get_match_service),
):
    return await _change_mute(match_id, discord_id, False, match_service, session_id, claimed_name)
