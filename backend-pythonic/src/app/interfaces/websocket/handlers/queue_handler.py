"""
Queue Handler - Handler para eventos de fila.

Processa ações relacionadas à fila de matchmaking.
"""

from __future__ import annotations

import logging
from typing import Any, TYPE_CHECKING, Callable, Awaitable, TypeVar

from app.domain.names import normalize_identity
from app.application.services.queue_service import QueueService
from app.domain.enums import Lane
from app.domain.schemas.queue_schema import JoinQueueRequest
from app.infrastructure.database.session import AsyncSessionLocal
from app.infrastructure.repositories.player_repository_impl import SQLAlchemyPlayerRepository
from app.infrastructure.repositories.discord_lol_link_repository_impl import (
    SQLAlchemyDiscordLolLinkRepository,
)
from app.infrastructure.repositories.queue_player_repository_impl import (
    SQLAlchemyQueuePlayerRepository,
)
from app.infrastructure.config.settings import settings

from app.interfaces.websocket.handlers.base import BaseHandler, IncomingMessage

if TYPE_CHECKING:
    from app.interfaces.websocket.connection_manager import ConnectionManager

logger = logging.getLogger(__name__)
T = TypeVar("T")


class QueueHandler(BaseHandler):
    """
    Handler para eventos de fila.
    
    Ações suportadas:
    - queue.join: Entrar na fila
    - queue.leave: Sair da fila
    - queue.status: Consultar status da fila
    - queue.subscribe: Inscrever-se para atualizações
    - queue.unsubscribe: Cancelar inscrição
    """
    
    def __init__(
        self,
        connection_manager: ConnectionManager,
        queue_service: Any = None,  # QueueService quando disponível
    ):
        super().__init__(connection_manager)
        self._queue_service = queue_service

    async def _run_with_queue_service(
        self,
        action: Callable[[QueueService], Awaitable[T]],
    ) -> T:
        async with AsyncSessionLocal() as session:
            service = QueueService(
                SQLAlchemyPlayerRepository(session),
                SQLAlchemyQueuePlayerRepository(session),
                SQLAlchemyDiscordLolLinkRepository(session),
            )
            try:
                result = await action(service)
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise

    @property
    def domain(self) -> str:
        return "queue"
    
    async def handle(self, message: IncomingMessage) -> None:
        """Processa mensagem de fila."""
        action = message.action.removeprefix("queue.")
        
        match action:
            case "join":
                await self._handle_join(message)
            case "leave":
                await self._handle_leave(message)
            case "status":
                await self._handle_status(message)
            case "subscribe":
                await self._handle_subscribe(message)
            case "unsubscribe":
                await self._handle_unsubscribe(message)
            case _:
                await self.send_error(
                    message.connection_id,
                    f"Ação de fila desconhecida: {action}",
                )
    
    async def _handle_join(self, message: IncomingMessage) -> None:
        """Processa entrada na fila."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        summoner_name = message.summoner_name
        if not summoner_name:
            await self.send_error(
                message.connection_id,
                "Nome de invocador não informado",
            )
            return
        
        primary_lane_value = message.data.get("primaryLane") or message.data.get("primary_lane") or "fill"
        secondary_lane_value = message.data.get("secondaryLane") or message.data.get("secondary_lane") or "fill"
        try:
            primary_lane = Lane(primary_lane_value)
        except ValueError:
            primary_lane = Lane.FILL

        try:
            secondary_lane = Lane(secondary_lane_value)
        except ValueError:
            secondary_lane = Lane.FILL

        request = JoinQueueRequest(
            summonerName=summoner_name,
            primaryLane=primary_lane,
            secondaryLane=secondary_lane,
            region=message.data.get("region") or "br1",
        )

        require_discord = bool(
            settings.DISCORD_BOT_TOKEN
            or settings.DISCORD_GUILD_ID
            or settings.DISCORD_QUEUE_CHANNEL_ID
        )

        await self._run_with_queue_service(
            lambda service: service.join_queue(request, require_discord=require_discord)
        )
        state = await self._run_with_queue_service(lambda service: service.get_queue_state())
        position = next(
            (
                idx + 1
                for idx, p in enumerate(state.players)
                if normalize_identity(p.summoner_name) == normalize_identity(summoner_name)
            ),
            None,
        )

        logger.info(f"[WS] {summoner_name} entrou na fila")
        
        # Entra no grupo de notificações de fila
        await self._manager.join_group(message.connection_id, "queue")
        
        # Confirma para o cliente
        await self.send_to_connection(
            message.connection_id,
            WebSocketMessageType.QUEUE_PLAYER_JOINED,
            {
                "summonerName": summoner_name,
                "position": position,
                "queueSize": state.total_players,
            },
        )
        
        # Broadcast para todos na fila
        await self._manager.broadcast_to_group(
            "queue",
            self._create_message(
                WebSocketMessageType.QUEUE_UPDATE,
                {
                    "players": state.total_players,
                    "estimatedTime": state.average_wait_time_seconds,
                },
            ),
        )
    
    async def _handle_leave(self, message: IncomingMessage) -> None:
        """Processa saída da fila."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        summoner_name = message.summoner_name
        if not summoner_name:
            await self.send_error(
                message.connection_id,
                "Nome de invocador não informado",
            )
            return
        
        await self._run_with_queue_service(lambda service: service.leave_queue(summoner_name))
        state = await self._run_with_queue_service(lambda service: service.get_queue_state())
        logger.info(f"[WS] {summoner_name} saiu da fila")
        
        # Sai do grupo de notificações
        await self._manager.leave_group(message.connection_id, "queue")
        
        # Confirma para o cliente
        await self.send_to_connection(
            message.connection_id,
            WebSocketMessageType.QUEUE_PLAYER_LEFT,
            {"summonerName": summoner_name},
        )

        await self._manager.broadcast_to_group(
            "queue",
            self._create_message(
                WebSocketMessageType.QUEUE_UPDATE,
                {
                    "players": state.total_players,
                    "estimatedTime": state.average_wait_time_seconds,
                },
            ),
        )
    
    async def _handle_status(self, message: IncomingMessage) -> None:
        """Retorna status atual da fila."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        state = await self._run_with_queue_service(lambda service: service.get_queue_state())
        summoner_name = message.summoner_name
        my_position = None
        if summoner_name:
            my_position = next(
                (
                    idx + 1
                    for idx, p in enumerate(state.players)
                    if normalize_identity(p.summoner_name) == normalize_identity(summoner_name)
                ),
                None,
            )
        await self.send_to_connection(
            message.connection_id,
            WebSocketMessageType.QUEUE_UPDATE,
            {
                "players": state.total_players,
                "estimatedTime": state.average_wait_time_seconds,
                "myPosition": my_position,
            },
        )
    
    async def _handle_subscribe(self, message: IncomingMessage) -> None:
        """Inscreve conexão para atualizações de fila."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self._manager.join_group(message.connection_id, "queue")
        logger.debug(f"Conexão {message.connection_id} inscrita em atualizações de fila")
    
    async def _handle_unsubscribe(self, message: IncomingMessage) -> None:
        """Cancela inscrição de atualizações de fila."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        await self._manager.leave_group(message.connection_id, "queue")
        logger.debug(f"Conexão {message.connection_id} removida de atualizações de fila")
    
    def _create_message(self, msg_type: Any, data: dict):
        """Cria mensagem WebSocket."""
        from app.interfaces.websocket.connection_manager import WebSocketMessage
        return WebSocketMessage(type=msg_type, data=data)
    
    # === Métodos públicos para outros serviços ===
    
    async def notify_queue_pop(
        self,
        player_names: list[str],
        match_id: int,
        timeout_seconds: int = 30,
    ) -> None:
        """
        Notifica jogadores que a fila estourou (partida encontrada).
        
        Chamado pelo MatchmakingService quando forma uma partida.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        for name in player_names:
            await self.send_to_summoner(
                name,
                WebSocketMessageType.QUEUE_POP,
                {
                    "matchId": match_id,
                    "timeoutSeconds": timeout_seconds,
                    "players": player_names,
                },
            )
        
        logger.info(f"Queue pop notificado para {len(player_names)} jogadores")
    
    async def notify_queue_update(
        self,
        player_count: int,
        estimated_time_seconds: int,
    ) -> None:
        """
        Broadcast de atualização de fila para todos inscritos.
        
        Chamado periodicamente pelo QueueBroadcastTask.
        """
        from app.interfaces.websocket.connection_manager import WebSocketMessage, WebSocketMessageType
        
        await self._manager.broadcast_to_group(
            "queue",
            WebSocketMessage(
                type=WebSocketMessageType.QUEUE_UPDATE,
                data={
                    "players": player_count,
                    "estimatedTime": estimated_time_seconds,
                },
            ),
        )
