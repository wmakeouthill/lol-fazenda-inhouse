"""
Base Handler - Classe base para handlers WebSocket.

Define interface comum e utilitários para handlers.
"""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Awaitable, TYPE_CHECKING

if TYPE_CHECKING:
    from app.interfaces.websocket.connection_manager import ConnectionManager

logger = logging.getLogger(__name__)


@dataclass
class IncomingMessage:
    """Mensagem recebida de um cliente WebSocket."""
    
    connection_id: str
    summoner_name: str | None
    action: str
    data: dict[str, Any]
    timestamp: datetime = field(default_factory=datetime.utcnow)


class BaseHandler(ABC):
    """
    Classe base para handlers WebSocket.
    
    Cada handler é responsável por um domínio específico
    (queue, match, draft, game, etc).
    """
    
    def __init__(self, connection_manager: ConnectionManager):
        self._manager = connection_manager
        self._lock = asyncio.Lock()
    
    @property
    @abstractmethod
    def domain(self) -> str:
        """Nome do domínio que este handler gerencia."""
        ...
    
    @abstractmethod
    async def handle(self, message: IncomingMessage) -> None:
        """
        Processa uma mensagem recebida.
        
        Args:
            message: Mensagem recebida do cliente
        """
        ...
    
    def can_handle(self, action: str) -> bool:
        """Verifica se este handler pode processar a ação."""
        return action.startswith(f"{self.domain}.")
    
    # === Utilitários ===
    
    async def send_to_connection(
        self,
        connection_id: str,
        message_type: Any,
        data: dict[str, Any],
    ) -> bool:
        """Envia mensagem para uma conexão específica."""
        from app.interfaces.websocket.connection_manager import WebSocketMessage
        return await self._manager.send_to_connection(
            connection_id,
            WebSocketMessage(type=message_type, data=data)
        )
    
    async def send_to_summoner(
        self,
        summoner_name: str,
        message_type: Any,
        data: dict[str, Any],
    ) -> bool:
        """Envia mensagem para um jogador específico."""
        from app.interfaces.websocket.connection_manager import WebSocketMessage
        return await self._manager.send_to_summoner(
            summoner_name,
            WebSocketMessage(type=message_type, data=data)
        )
    
    async def broadcast(
        self,
        message_type: Any,
        data: dict[str, Any],
    ) -> int:
        """Broadcast para todas as conexões."""
        from app.interfaces.websocket.connection_manager import WebSocketMessage
        return await self._manager.broadcast(
            WebSocketMessage(type=message_type, data=data)
        )
    
    async def broadcast_to_match(
        self,
        match_id: int,
        message_type: Any,
        data: dict[str, Any],
    ) -> int:
        """Broadcast para participantes de uma partida."""
        from app.interfaces.websocket.connection_manager import WebSocketMessage
        return await self._manager.broadcast_to_match(
            match_id,
            WebSocketMessage(type=message_type, data=data)
        )
    
    async def send_error(
        self,
        connection_id: str,
        error: str,
        details: dict[str, Any] | None = None,
    ) -> bool:
        """Envia mensagem de erro para uma conexão."""
        from app.interfaces.websocket.connection_manager import WebSocketMessageType
        return await self.send_to_connection(
            connection_id,
            WebSocketMessageType.ERROR,
            {"error": error, "details": details or {}},
        )


# Tipo para handlers de ação
ActionHandler = Callable[[IncomingMessage], Awaitable[None]]


class MessageRouter:
    """
    Router de mensagens WebSocket.
    
    Roteia mensagens para os handlers apropriados baseado na ação.
    """
    
    def __init__(self, connection_manager: ConnectionManager):
        self._manager = connection_manager
        self._handlers: dict[str, BaseHandler] = {}
        self._action_handlers: dict[str, ActionHandler] = {}
    
    def register_handler(self, handler: BaseHandler) -> None:
        """Registra um handler de domínio."""
        self._handlers[handler.domain] = handler
        logger.info(f"Handler registrado: {handler.domain}")
    
    def register_action(self, action: str, handler: ActionHandler) -> None:
        """Registra um handler para ação específica."""
        self._action_handlers[action] = handler
    
    async def route(self, message: IncomingMessage) -> None:
        """
        Roteia mensagem para o handler apropriado.
        
        Args:
            message: Mensagem recebida
        """
        action = message.action
        
        # Primeiro, tenta handler de ação específica
        if action in self._action_handlers:
            try:
                await self._action_handlers[action](message)
                return
            except Exception as e:
                logger.error(f"Erro em action handler '{action}': {e}")
                await self._send_error(message.connection_id, str(e))
                return
        
        # Depois, tenta handler de domínio
        domain = action.split(".")[0] if "." in action else action
        handler = self._handlers.get(domain)
        
        if handler:
            try:
                await handler.handle(message)
            except Exception as e:
                logger.error(f"Erro em handler '{domain}': {e}")
                await self._send_error(message.connection_id, str(e))
        else:
            logger.warning(f"Nenhum handler para ação: {action}")
            await self._send_error(
                message.connection_id,
                f"Ação desconhecida: {action}",
            )
    
    async def _send_error(self, connection_id: str, error: str) -> None:
        """Envia erro para conexão."""
        from app.interfaces.websocket.connection_manager import WebSocketMessage, WebSocketMessageType
        await self._manager.send_to_connection(
            connection_id,
            WebSocketMessage(
                type=WebSocketMessageType.ERROR,
                data={"error": error},
            )
        )
    
    def get_registered_domains(self) -> list[str]:
        """Retorna domínios registrados."""
        return list(self._handlers.keys())
    
    def get_registered_actions(self) -> list[str]:
        """Retorna ações registradas."""
        return list(self._action_handlers.keys())
