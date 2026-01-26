"""
WebSocket Handlers - Handlers específicos por domínio.

Organiza o processamento de mensagens WebSocket por tipo/domínio.
"""

from app.interfaces.websocket.handlers.base import BaseHandler, MessageRouter
from app.interfaces.websocket.handlers.queue_handler import QueueHandler
from app.interfaces.websocket.handlers.match_handler import MatchHandler
from app.interfaces.websocket.handlers.draft_handler import DraftHandler
from app.interfaces.websocket.handlers.game_handler import GameHandler

__all__ = [
    "BaseHandler",
    "MessageRouter",
    "QueueHandler",
    "MatchHandler",
    "DraftHandler",
    "GameHandler",
]
