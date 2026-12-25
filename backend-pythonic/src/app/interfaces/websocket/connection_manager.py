"""
WebSocket Connection Manager

Gerencia conexões WebSocket para comunicação em tempo real.
Implementa o padrão Observer para broadcast de eventos.
"""

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Optional
from uuid import uuid4

from fastapi import WebSocket

from app.domain.session_identity import without_sessions
from app.interfaces.websocket.handlers.base import IncomingMessage


class WebSocketMessageType(str, Enum):
    """Tipos de mensagens WebSocket."""
    
    # Connection
    CONNECTED = "CONNECTED"
    DISCONNECTED = "DISCONNECTED"
    HEARTBEAT = "HEARTBEAT"
    ERROR = "ERROR"
    
    # Queue
    QUEUE_UPDATE = "queue_update"
    QUEUE_PLAYER_JOINED = "QUEUE_PLAYER_JOINED"
    QUEUE_PLAYER_LEFT = "QUEUE_PLAYER_LEFT"
    QUEUE_POP = "QUEUE_POP"
    
    # Match
    MATCH_CREATED = "MATCH_CREATED"
    MATCH_UPDATED = "MATCH_UPDATED"
    MATCH_CANCELLED = "MATCH_CANCELLED"
    MATCH_STARTED = "game_started"
    MATCH_ENDED = "MATCH_ENDED"
    MATCH_FOUND = "match_found"
    
    # Acceptance
    ACCEPT_REQUIRED = "ACCEPT_REQUIRED"
    PLAYER_ACCEPTED = "PLAYER_ACCEPTED"
    PLAYER_DECLINED = "PLAYER_DECLINED"
    ACCEPTANCE_TIMEOUT = "ACCEPTANCE_TIMEOUT"
    ALL_ACCEPTED = "ALL_ACCEPTED"
    ACCEPTANCE_TIMER = "acceptance_timer"
    ACCEPTANCE_PROGRESS = "acceptance_progress"
    
    # Draft
    DRAFT_STARTED = "DRAFT_STARTED"
    DRAFT_TURN = "DRAFT_TURN"
    DRAFT_PICK = "DRAFT_PICK"
    DRAFT_BAN = "DRAFT_BAN"
    DRAFT_TIMER = "DRAFT_TIMER"
    DRAFT_COMPLETE = "DRAFT_COMPLETE"
    DRAFT_UPDATE = "draft_update"
    DRAFT_UPDATED = "draft_updated"
    DRAFT_STARTED_EVENT = "draft_started"
    DRAFT_CONFIRMATION_UPDATE = "draft_confirmation_update"
    DRAFT_CONFIRMED = "draft_confirmed"
    
    # Vote
    VOTE_REQUIRED = "VOTE_REQUIRED"
    VOTE_CAST = "VOTE_CAST"
    VOTE_RESULT = "VOTE_RESULT"
    MATCH_VOTE_PROGRESS = "match_vote_progress"
    MATCH_VOTE_UPDATE = "match_vote_update"
    MATCH_LINKED = "match_linked"
    
    # Discord
    DISCORD_USERS = "discord_users"
    DISCORD_STATUS = "discord_status"


@dataclass
class WebSocketMessage:
    """Mensagem WebSocket estruturada."""
    
    type: WebSocketMessageType
    data: Any = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.utcnow)
    message_id: str = field(default_factory=lambda: str(uuid4()))
    
    def to_json(self) -> str:
        """Serializa para JSON."""
        return json.dumps({
            "type": self.type.value,
            "data": without_sessions(self.data),
            "timestamp": self.timestamp.isoformat(),
            "messageId": self.message_id,
        })


@dataclass
class Connection:
    """Representa uma conexão WebSocket."""
    
    websocket: WebSocket
    connection_id: str = field(default_factory=lambda: str(uuid4()))
    summoner_name: Optional[str] = None
    connected_at: datetime = field(default_factory=datetime.utcnow)
    subscriptions: set[str] = field(default_factory=set)
    
    async def send(self, message: WebSocketMessage) -> bool:
        """Envia mensagem para esta conexão."""
        try:
            await self.websocket.send_text(message.to_json())
            return True
        except Exception:
            return False


class ConnectionManager:
    """
    Gerenciador de conexões WebSocket.
    
    Thread-safe para uso com asyncio.
    Suporta grupos/salas para broadcast segmentado.
    """
    
    def __init__(self):
        # connection_id -> Connection
        self._connections: dict[str, Connection] = {}
        
        # summoner_name -> connection_id (para lookup rápido)
        self._summoner_connections: dict[str, str] = {}
        
        # group_name -> set[connection_id]
        self._groups: dict[str, set[str]] = {}
        
        # Lock para operações concorrentes
        self._lock = asyncio.Lock()
        
        # Event handlers
        self._handlers: dict[str, list[Callable]] = {}

        # Message router + handlers (imports locais para evitar circular)
        from app.interfaces.websocket.handlers import (
            DraftHandler,
            GameHandler,
            MatchHandler,
            MessageRouter,
            QueueHandler,
        )

        self._router = MessageRouter(self)
        self._router.register_handler(QueueHandler(self))
        self._router.register_handler(MatchHandler(self))
        self._router.register_handler(DraftHandler(self))
        self._router.register_handler(GameHandler(self))
    
    @property
    def connection_count(self) -> int:
        """Número de conexões ativas."""
        return len(self._connections)
    
    async def connect(
        self,
        websocket: WebSocket,
        summoner_name: Optional[str] = None,
    ) -> Connection:
        """
        Aceita e registra uma nova conexão WebSocket.
        
        Args:
            websocket: Conexão WebSocket do FastAPI
            summoner_name: Nome do invocador (opcional)
            
        Returns:
            Connection registrada
        """
        await websocket.accept()
        
        connection = Connection(
            websocket=websocket,
            summoner_name=summoner_name,
        )
        
        async with self._lock:
            self._connections[connection.connection_id] = connection
            
            if summoner_name:
                # Remove conexão anterior do mesmo usuário
                if summoner_name in self._summoner_connections:
                    old_conn_id = self._summoner_connections[summoner_name]
                    await self._remove_connection(old_conn_id)
                
                self._summoner_connections[summoner_name] = connection.connection_id
        
        # Envia confirmação
        await connection.send(WebSocketMessage(
            type=WebSocketMessageType.CONNECTED,
            data={
                "connectionId": connection.connection_id,
                "summonerName": summoner_name,
            }
        ))
        
        return connection

    async def handle_connection_after_accept(self, websocket: WebSocket) -> None:
        """
        Loop principal de uma conexão WebSocket JÁ ACEITA.
        Usado quando websocket.accept() já foi chamado externamente.
        """
        summoner_name = websocket.query_params.get("summonerName")
        connection = await self._register_connection(websocket, summoner_name=summoner_name)

        try:
            while True:
                raw = await websocket.receive_text()
                
                try:
                    payload = json.loads(raw)
                except json.JSONDecodeError:
                    continue

                # Handle ping/pong heartbeat
                msg_type = payload.get("type", "")
                if msg_type == "ping":
                    await connection.send(WebSocketMessage(
                        type=WebSocketMessageType.HEARTBEAT,
                        data={"pong": True, "ts": payload.get("ts")},
                    ))
                    continue

                action = payload.get("action")
                data = payload.get("data", {})

                if not action:
                    continue

                msg = IncomingMessage(
                    connection_id=connection.connection_id,
                    summoner_name=connection.summoner_name,
                    action=action,
                    data=data,
                )

                await self._router.route(msg)

        except Exception:
            pass
        finally:
            await self.disconnect(connection.connection_id)

    async def _register_connection(
        self,
        websocket: WebSocket,
        summoner_name: Optional[str] = None,
    ) -> Connection:
        """
        Registra uma conexão WebSocket já aceita.
        """
        connection = Connection(
            websocket=websocket,
            summoner_name=summoner_name,
        )
        
        async with self._lock:
            self._connections[connection.connection_id] = connection
            
            if summoner_name:
                # Remove conexão anterior do mesmo usuário
                if summoner_name in self._summoner_connections:
                    old_conn_id = self._summoner_connections[summoner_name]
                    await self._remove_connection(old_conn_id)
                
                self._summoner_connections[summoner_name] = connection.connection_id
        
        # Envia confirmação
        await connection.send(WebSocketMessage(
            type=WebSocketMessageType.CONNECTED,
            data={
                "connectionId": connection.connection_id,
                "summonerName": summoner_name,
            }
        ))
        
        return connection

    async def handle_connection(self, websocket: WebSocket) -> None:
        """
        Loop principal de uma conexão WebSocket.
        Recebe mensagens JSON e roteia para handlers.
        """
        summoner_name = websocket.query_params.get("summonerName")
        connection = await self.connect(websocket, summoner_name=summoner_name)

        try:
            while True:
                raw = await websocket.receive_text()
                
                try:
                    payload = json.loads(raw)
                except json.JSONDecodeError:
                    continue

                # Handle ping/pong heartbeat
                msg_type = payload.get("type", "")
                if msg_type == "ping":
                    await connection.send(WebSocketMessage(
                        type=WebSocketMessageType.HEARTBEAT,
                        data={"pong": True, "ts": payload.get("ts")},
                    ))
                    continue

                action = payload.get("action")
                data = payload.get("data", {})

                if not action:
                    # Pode ser uma mensagem sem action (heartbeat, etc)
                    continue

                message = IncomingMessage(
                    connection_id=connection.connection_id,
                    summoner_name=connection.summoner_name,
                    action=str(action),
                    data=data if isinstance(data, dict) else {},
                )

                await self._router.route(message)
        except Exception:
            pass
        finally:
            await self.disconnect(connection.connection_id)

    async def disconnect_all(self) -> None:
        """Fecha todas as conexões ativas."""
        async with self._lock:
            connection_ids = list(self._connections.keys())

        for connection_id in connection_ids:
            await self.disconnect(connection_id)
    
    async def disconnect(self, connection_id: str) -> None:
        """Remove uma conexão."""
        async with self._lock:
            await self._remove_connection(connection_id)
    
    async def _remove_connection(self, connection_id: str) -> None:
        """Remove conexão internamente (deve ser chamado com lock)."""
        connection = self._connections.pop(connection_id, None)
        if not connection:
            return
        
        # Remove do mapeamento de summoner
        if connection.summoner_name:
            self._summoner_connections.pop(connection.summoner_name, None)
        
        # Remove de todos os grupos
        for group_members in self._groups.values():
            group_members.discard(connection_id)
        
        # Tenta fechar WebSocket
        try:
            await connection.websocket.close()
        except Exception:
            pass
    
    # === Grupos ===
    
    async def join_group(self, connection_id: str, group: str) -> None:
        """Adiciona conexão a um grupo."""
        async with self._lock:
            if group not in self._groups:
                self._groups[group] = set()
            self._groups[group].add(connection_id)
            
            if connection_id in self._connections:
                self._connections[connection_id].subscriptions.add(group)
    
    async def leave_group(self, connection_id: str, group: str) -> None:
        """Remove conexão de um grupo."""
        async with self._lock:
            if group in self._groups:
                self._groups[group].discard(connection_id)
            
            if connection_id in self._connections:
                self._connections[connection_id].subscriptions.discard(group)
    
    async def join_match(self, connection_id: str, match_id: int) -> None:
        """Atalho para entrar no grupo de uma partida."""
        await self.join_group(connection_id, f"match:{match_id}")
    
    async def leave_match(self, connection_id: str, match_id: int) -> None:
        """Atalho para sair do grupo de uma partida."""
        await self.leave_group(connection_id, f"match:{match_id}")
    
    # === Envio de Mensagens ===
    
    async def send_to_connection(
        self,
        connection_id: str,
        message: WebSocketMessage,
    ) -> bool:
        """Envia mensagem para uma conexão específica."""
        connection = self._connections.get(connection_id)
        if not connection:
            return False
        return await connection.send(message)
    
    async def send_to_summoner(
        self,
        summoner_name: str,
        message: WebSocketMessage,
    ) -> bool:
        """Envia mensagem para um jogador específico."""
        connection_id = self._summoner_connections.get(summoner_name)
        if not connection_id:
            return False
        return await self.send_to_connection(connection_id, message)
    
    async def broadcast(self, message: WebSocketMessage) -> int:
        """
        Envia mensagem para todas as conexões.
        
        Returns:
            Número de envios bem-sucedidos
        """
        tasks = [
            conn.send(message)
            for conn in self._connections.values()
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        return sum(1 for r in results if r is True)
    
    async def broadcast_to_group(
        self,
        group: str,
        message: WebSocketMessage,
    ) -> int:
        """
        Envia mensagem para todas as conexões de um grupo.
        
        Returns:
            Número de envios bem-sucedidos
        """
        connection_ids = self._groups.get(group, set())
        tasks = [
            self.send_to_connection(conn_id, message)
            for conn_id in connection_ids
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        return sum(1 for r in results if r is True)
    
    async def broadcast_to_match(
        self,
        match_id: int,
        message: WebSocketMessage,
    ) -> int:
        """Atalho para broadcast para grupo de partida."""
        return await self.broadcast_to_group(f"match:{match_id}", message)
    
    # === Conveniência ===
    
    async def notify_queue_update(self, queue_data: dict) -> int:
        """Notifica atualização da fila para todos."""
        return await self.broadcast(WebSocketMessage(
            type=WebSocketMessageType.QUEUE_UPDATE,
            data=queue_data,
        ))
    
    async def notify_match_update(self, match_id: int, match_data: dict) -> int:
        """Notifica atualização de partida para participantes."""
        return await self.broadcast_to_match(match_id, WebSocketMessage(
            type=WebSocketMessageType.MATCH_UPDATED,
            data=match_data,
        ))
    
    async def notify_draft_turn(
        self,
        match_id: int,
        summoner_name: str,
        action_type: str,
        timer_seconds: int,
    ) -> int:
        """Notifica vez de alguém no draft."""
        return await self.broadcast_to_match(match_id, WebSocketMessage(
            type=WebSocketMessageType.DRAFT_TURN,
            data={
                "matchId": match_id,
                "summonerName": summoner_name,
                "actionType": action_type,
                "timerSeconds": timer_seconds,
            },
        ))
    
    async def notify_draft_pick(
        self,
        match_id: int,
        summoner_name: str,
        champion_id: int,
        champion_name: str,
    ) -> int:
        """Notifica pick no draft."""
        return await self.broadcast_to_match(match_id, WebSocketMessage(
            type=WebSocketMessageType.DRAFT_PICK,
            data={
                "matchId": match_id,
                "summonerName": summoner_name,
                "championId": champion_id,
                "championName": champion_name,
            },
        ))
    
    # === Info ===
    
    def get_connection_info(self, connection_id: str) -> Optional[dict]:
        """Retorna informações de uma conexão."""
        conn = self._connections.get(connection_id)
        if not conn:
            return None
        
        return {
            "connectionId": conn.connection_id,
            "summonerName": conn.summoner_name,
            "connectedAt": conn.connected_at.isoformat(),
            "subscriptions": list(conn.subscriptions),
        }
    
    def get_all_connections_info(self) -> list[dict]:
        """Retorna informações de todas as conexões."""
        infos: list[dict] = []
        for conn_id in self._connections:
            info = self.get_connection_info(conn_id)
            if info is not None:
                infos.append(info)
        return infos
    
    def get_group_members(self, group: str) -> list[str]:
        """Retorna summoner names dos membros de um grupo."""
        connection_ids = self._groups.get(group, set())
        members: list[str] = []
        for cid in connection_ids:
            connection = self._connections.get(cid)
            if connection and connection.summoner_name:
                members.append(connection.summoner_name)
        return members


# Singleton global
ws_manager = ConnectionManager()
