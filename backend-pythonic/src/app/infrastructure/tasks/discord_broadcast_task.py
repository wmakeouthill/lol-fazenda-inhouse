"""
Discord Broadcast Task

Tarefa que envia lista de usuários Discord via WebSocket periodicamente.
Permite que o frontend atualize a aba "Lobby Discord" em tempo real.
"""

import logging
from typing import Optional

from app.infrastructure.tasks.base import BackgroundTask
logger = logging.getLogger(__name__)


class DiscordBroadcastTask(BackgroundTask):
    """
    Tarefa de broadcast dos usuários online no Discord.
    
    Executa a cada 5 segundos e envia a lista de usuários
    do canal monitorado para todos os clientes conectados.
    """
    
    DEFAULT_INTERVAL = 5.0
    
    def __init__(
        self,
        interval_seconds: float = DEFAULT_INTERVAL,
    ):
        super().__init__(
            name="discord_broadcast",
            interval_seconds=interval_seconds,
        )
        self._last_users_hash: Optional[str] = None
    
    async def execute(self) -> None:
        """Envia lista de usuários Discord via WebSocket."""
        try:
            # Import lazy para evitar ciclos
            from app.interfaces.websocket.connection_manager import (
                ws_manager,
                WebSocketMessage,
                WebSocketMessageType,
            )
            
            # Obtém serviço Discord
            from app.interfaces.api.v1.discord_router import _get_discord_runtime, _resolve_config, _get_discord_settings
            from app.infrastructure.repositories.discord_config_repository_impl import (
                SQLAlchemyDiscordConfigRepository,
            )
            from app.infrastructure.repositories.setting_repository_impl import (
                SQLAlchemySettingRepository,
            )
            from app.infrastructure.repositories.discord_lol_link_repository_impl import (
                SQLAlchemyDiscordLolLinkRepository,
            )
            from app.infrastructure.database.session import AsyncSessionLocal
            from app.infrastructure.external.discord_service import BotStatus
            
            async with AsyncSessionLocal() as session:
                config_repo = SQLAlchemyDiscordConfigRepository(session)
                config = await _resolve_config(config_repo, None)

                link_repo = SQLAlchemyDiscordLolLinkRepository(session)
                links = await link_repo.get_active_links()
                links_by_discord_id = {
                    str(link.discord_id): link
                    for link in links
                }

                setting_repo = SQLAlchemySettingRepository(session)
                stored = await _get_discord_settings(setting_repo)

                if config and config.queue_channel_id:
                    guild_id = str(config.guild_id)
                    queue_channel_id = str(config.queue_channel_id)
                else:
                    guild_id = stored.get("guild_id")
                    queue_channel_id = stored.get("queue_channel_id")

                if not guild_id or not queue_channel_id:
                    logger.debug("[DiscordBroadcast] Configuração de lobby não encontrada")
                    return
                
                # Obtém serviço Discord
                service = await _get_discord_runtime(config_repo)
                
                if service.status != BotStatus.CONNECTED:
                    logger.debug(f"[DiscordBroadcast] Bot Discord não conectado ({service.status})")
                    return
                
                # Obtém usuários online
                try:
                    users = await service.get_lobby_members(guild_id)
                except Exception as e:
                    logger.debug(f"[DiscordBroadcast] Erro ao obter usuários: {e}")
                    return
                
                # Converte para formato do frontend
                users_data = [
                    {
                        "id": str(user.id),
                        "username": user.username,
                        "displayName": user.display_name,
                        "avatarUrl": user.avatar_url,
                        "discriminator": user.discriminator,
                        "inChannel": True,
                        "linkedNickname": (
                            {
                                "gameName": str(links_by_discord_id[str(user.id)].game_name),
                                "tagLine": str(links_by_discord_id[str(user.id)].tag_line),
                            }
                            if str(user.id) in links_by_discord_id
                            else None
                        ),
                        "hasAppOpen": str(user.id) in links_by_discord_id,
                    }
                    for user in users
                ]
                
                # Broadcast para todos os clientes
                message = WebSocketMessage(
                    type=WebSocketMessageType.DISCORD_USERS,
                    data={
                        "users": users_data,
                        "count": len(users_data),
                        "guildId": guild_id,
                        "queueChannelId": str(queue_channel_id),
                    },
                )
                
                sent_count = await ws_manager.broadcast(message)
                if sent_count > 0:
                    logger.info(
                        f"[DiscordBroadcast] Enviou {len(users_data)} usuários "
                        f"para {sent_count} clientes"
                    )
                    
        except Exception as e:
            logger.warning(f"[DiscordBroadcast] Erro no broadcast: {e}")
