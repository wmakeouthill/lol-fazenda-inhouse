"""
Discord Event Bridge

Conecta eventos do event_bus com ações do Discord:
- match.all_accepted  → cria canais temporários de time e move os jogadores
- game.ended          → move todos dos canais para o lobby e deleta os canais
- match.cancelled     → idem ao game.ended
"""

from __future__ import annotations

import logging
from typing import Optional, cast

from app.infrastructure.cache.concurrency import event_bus
from app.infrastructure.config.settings import settings
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.external import (
    BotStatus,
    DiscordConfig as ExternalDiscordConfig,
    get_discord_service,
    get_null_discord_service,
)
from app.infrastructure.repositories import (
    SQLAlchemyDiscordConfigRepository,
    SQLAlchemyDiscordLolLinkRepository,
    SQLAlchemyMatchRepository,
    SQLAlchemySettingRepository,
)

logger = logging.getLogger(__name__)

_BRIDGES_REGISTERED = False


def register_discord_event_bridges() -> None:
    global _BRIDGES_REGISTERED
    if _BRIDGES_REGISTERED:
        return

    event_bus.subscribe("match.all_accepted", _handle_match_all_accepted)

    # Finalização normal — publicado pelo match_completion_service e game_monitoring_service
    event_bus.subscribe("game.ended", _handle_game_ended)
    # Publicado pelo game_monitoring_task após confirmar fim via LCU
    event_bus.subscribe("game.completed", _handle_game_ended)

    # Cancelamento pode acontecer em fases diferentes — cada uma publica um evento diferente:
    # "match.cancelled"  → cancelado durante aceitação/pendente
    # "draft.cancelled"  → cancelado durante o draft
    # "game.cancelled"   → cancelado com partida em andamento
    event_bus.subscribe("match.cancelled", _handle_match_cancelled)
    event_bus.subscribe("draft.cancelled", _handle_match_cancelled)
    event_bus.subscribe("game.cancelled", _handle_match_cancelled)
    event_bus.subscribe("game.timeout", _handle_match_cancelled)

    _BRIDGES_REGISTERED = True
    logger.info("[DiscordBridge] Bridges de eventos Discord registrados")


# ---------------------------------------------------------------------------
# Helpers internos (mesmo padrão do discord_servicer.py)
# ---------------------------------------------------------------------------

async def _get_discord_runtime():
    """Obtém instância ativa do DiscordService."""
    async with AsyncSessionLocal() as session:
        config_repo = SQLAlchemyDiscordConfigRepository(session)
        setting_repo = SQLAlchemySettingRepository(session)
        configs = await config_repo.get_active_configs()

        token: Optional[str] = await setting_repo.get_value("discord_token")
        if settings.DISCORD_BOT_TOKEN:
            token = settings.DISCORD_BOT_TOKEN

        for config in configs:
            config_token = cast(Optional[str], config.bot_token)
            if config_token:
                token = config_token
                break

        if not token:
            return get_null_discord_service()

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

        try:
            service = await get_discord_service(token, guild_configs)
            if service.status == BotStatus.DISCONNECTED:
                await service.start()
            for cfg in guild_configs.values():
                service.set_guild_config(cfg)
            return service
        except Exception:
            return get_null_discord_service()


async def _resolve_guild_id() -> Optional[str]:
    if settings.DISCORD_GUILD_ID:
        return settings.DISCORD_GUILD_ID

    async with AsyncSessionLocal() as session:
        setting_repo = SQLAlchemySettingRepository(session)
        stored = await setting_repo.get_value("discord_guild_id")
        if stored:
            return stored

        config_repo = SQLAlchemyDiscordConfigRepository(session)
        configs = await config_repo.get_active_configs()
        return cast(str, configs[0].guild_id) if configs else None


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

async def _handle_match_all_accepted(data: dict) -> None:
    """Cria canais temporários de time e move os jogadores para cada um."""
    match_id = data.get("match_id") or data.get("matchId")
    if match_id is None:
        return

    try:
        guild_id = await _resolve_guild_id()
        if not guild_id:
            logger.debug("[DiscordBridge] guild_id não configurado — ignorando criação de canais")
            return

        service = await _get_discord_runtime()
        if not service.is_connected:
            logger.debug("[DiscordBridge] Discord não conectado — ignorando criação de canais")
            return

        async with AsyncSessionLocal() as session:
            match_repo = SQLAlchemyMatchRepository(session)
            match = await match_repo.get_by_id(match_id)
            if not match:
                logger.warning("[DiscordBridge] Partida %s não encontrada", match_id)
                return

            link_repo = SQLAlchemyDiscordLolLinkRepository(session)

            blue_ids: list[str] = []
            red_ids: list[str] = []

            for summoner_name in match.team1_players:
                link = await link_repo.get_by_summoner_name(summoner_name)
                if link and cast(bool, link.active):
                    blue_ids.append(cast(str, link.discord_id))

            for summoner_name in match.team2_players:
                link = await link_repo.get_by_summoner_name(summoner_name)
                if link and cast(bool, link.active):
                    red_ids.append(cast(str, link.discord_id))

        blue_channel_id, red_channel_id = await service.create_match_channels(guild_id, match_id)
        logger.info(
            "[DiscordBridge] Canais criados: match=%s blue=%s red=%s",
            match_id, blue_channel_id, red_channel_id,
        )

        results = await service.move_match_players_to_channels(
            guild_id, match_id, blue_ids, red_ids
        )
        moved = sum(1 for ok in results.values() if ok)
        logger.info(
            "[DiscordBridge] %s/%s jogadores movidos para canais da partida %s",
            moved, len(results), match_id,
        )

    except Exception as exc:
        logger.error(
            "[DiscordBridge] Erro ao criar canais para match %s: %s",
            match_id, exc, exc_info=True,
        )


async def _handle_game_ended(data: dict) -> None:
    """Quando o jogo termina: move todos dos canais para lobby e deleta os canais."""
    match_id = data.get("match_id") or data.get("matchId")
    if match_id is None:
        return
    await _cleanup_match_channels(match_id)


async def _handle_match_cancelled(data: dict) -> None:
    """Quando a partida é cancelada: move todos dos canais para lobby e deleta os canais."""
    match_id = data.get("match_id") or data.get("matchId")
    logger.info("[DiscordBridge] _handle_match_cancelled chamado: match_id=%s reason=%s", match_id, data.get("reason"))
    if match_id is None:
        return
    await _cleanup_match_channels(match_id)


async def _cleanup_match_channels(match_id: int) -> None:
    """Move TODOS os membros dos canais temporários para o lobby e os deleta."""
    try:
        guild_id = await _resolve_guild_id()
        if not guild_id:
            logger.warning("[DiscordBridge] Cleanup abortado: guild_id não configurado (match=%s)", match_id)
            return

        service = await _get_discord_runtime()
        if not service.is_connected:
            logger.warning("[DiscordBridge] Cleanup abortado: Discord não conectado (match=%s)", match_id)
            return

        logger.info("[DiscordBridge] Iniciando cleanup match=%s guild=%s", match_id, guild_id)
        moved = await service.cleanup_match_channels(guild_id, match_id)
        logger.info(
            "[DiscordBridge] Cleanup match=%s: %s membros movidos para lobby, canais deletados",
            match_id, moved,
        )

    except Exception as exc:
        logger.error(
            "[DiscordBridge] Erro ao limpar canais da partida %s: %s",
            match_id, exc, exc_info=True,
        )
