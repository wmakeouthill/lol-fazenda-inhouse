"""
WebSocket Module

Gerenciamento de conexões WebSocket para comunicação em tempo real.
"""

from app.interfaces.websocket.connection_manager import (
    Connection,
    ConnectionManager,
    WebSocketMessage,
    WebSocketMessageType,
    ws_manager,
)
from app.interfaces.websocket.handlers import (
    BaseHandler,
    MessageRouter,
    QueueHandler,
    MatchHandler,
    DraftHandler,
    GameHandler,
)

__all__ = [
    # Connection Manager
    "Connection",
    "ConnectionManager",
    "WebSocketMessage",
    "WebSocketMessageType",
    "ws_manager",
    # Handlers
    "BaseHandler",
    "MessageRouter",
    "QueueHandler",
    "MatchHandler",
    "DraftHandler",
    "GameHandler",
]
