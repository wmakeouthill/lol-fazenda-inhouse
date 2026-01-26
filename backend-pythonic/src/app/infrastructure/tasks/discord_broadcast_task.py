"""
Discord Broadcast Task

Tarefa que envia lista de usuários Discord via WebSocket periodicamente.
Permite que o frontend atualize a aba "Lobby Discord" em tempo real.
"""

import logging
from typing import Optional

from app.infrastructure.tasks.base import BackgroundTask
from app.infrastructure.config.settings import settings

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
            from app.interfaces.api.v1.discord_router import _get_discord_runtime
            from app.infrastructure.repositories.discord_config_repository_impl import (
                SQLAlchemyDiscordConfigRepository,
            )
            from app.infrastructure.database.session import AsyncSessionLocal
            from app.infrastructure.external.discord_service import BotStatus
            
            # Obtém guild_id do settings (ambiente)
            guild_id = settings.DISCORD_GUILD_ID
            
            if not guild_id:
                logger.debug("[DiscordBroadcast] Nenhum guild_id configurado")
                return
            
            async with AsyncSessionLocal() as session:
                config_repo = SQLAlchemyDiscordConfigRepository(session)
                
                # Obtém serviço Discord
                service = await _get_discord_runtime(config_repo)
                
                if service.status != BotStatus.CONNECTED:
                    logger.debug(f"[DiscordBroadcast] Bot Discord não conectado ({service.status})")
                    return
                
                # Obtém usuários online
                try:
                    users = await service.get_online_users(guild_id)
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
                    }
                    for user in users
                ]
                
                # Verifica se mudou (para não spammar)
                import hashlib
                import json
                users_json = json.dumps(users_data, sort_keys=True)
                users_hash = hashlib.md5(users_json.encode()).hexdigest()
                
                if users_hash == self._last_users_hash:
                    # Mesmo resultado, não envia
                    return
                
                self._last_users_hash = users_hash
                
                # Broadcast para todos os clientes
                message = WebSocketMessage(
                    type=WebSocketMessageType.DISCORD_USERS,
                    data={
                        "users": users_data,
                        "count": len(users_data),
                        "guildId": guild_id,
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
